import asyncio
import os
from datetime import datetime, timedelta, timezone
import json
import time
from typing import Literal

import duckdb
from fastapi import WebSocket

from app.config.fno_master import load_fno_universe
from app.config.universe import DATA_DIR, INDICES, NIFTY_FNO_UNIVERSE
from app.engine.quant_engine import QuantEngine
from app.feeds.base import MarketFeedAdapter, MarketTick
from app.feeds.hybrid_feed import HybridFyersFeedAdapter
from app.feeds.replay_feed import ReplayFeedAdapter

IST = timezone(timedelta(hours=5, minutes=30))
FeedMode = Literal["replay", "live"]


class StreamManager:
    """
    Coordinates the active MarketFeedAdapter (FYERS 2-Tier Hybrid Live or DuckDB Replay),
    feeds ticks into QuantEngine, and fans out real-time snapshots over WebSockets.
    """

    def __init__(self) -> None:
        self.symbols: list[str] = self._discover_symbols()
        self.engine: QuantEngine = QuantEngine(self.symbols)
        self._broadcast_interval: float = max(
    0.5, float(os.getenv("BROADCAST_INTERVAL", "2.0"))
)
        self.mode: FeedMode = "replay"
        self.session_date: str | None = None
        self.replay_speed: float = 30.0
        self.status: str = "idle"
        self.last_error: str | None = None

        self._feed: MarketFeedAdapter | None = None
        self._queue: asyncio.Queue[MarketTick] = asyncio.Queue(maxsize=25000)
        self._consumer_task: asyncio.Task | None = None
        self._broadcast_task: asyncio.Task | None = None
        self._lock = asyncio.Lock()

        self._scanner_clients: set[WebSocket] = set()
        self._chart_clients: dict[str, set[WebSocket]] = {}

    def _discover_symbols(self) -> list[str]:
        try:
            master = load_fno_universe(auto_refresh=True)
            if master.get("symbols"):
                return list(master["symbols"])
        except Exception:
            pass

        glob_path = (DATA_DIR / "5m" / "*.parquet").as_posix()
        try:
            rows = duckdb.sql(
                f"SELECT DISTINCT symbol FROM read_parquet('{glob_path}') ORDER BY symbol"
            ).fetchall()
            found = [r[0] for r in rows if r and r[0]]
            if found:
                return found
        except Exception:
            pass
        return INDICES + NIFTY_FNO_UNIVERSE[:10]

    def list_available_sessions(self) -> list[str]:
        glob_path = (DATA_DIR / "5m" / "*.parquet").as_posix()
        try:
            rows = duckdb.sql(
                f"""
                SELECT DISTINCT strftime(to_timestamp(timestamp + 19800), '%Y-%m-%d') AS d
                FROM read_parquet('{glob_path}')
                ORDER BY d DESC
                LIMIT 60
                """
            ).fetchall()
            return [r[0] for r in rows if r and r[0]]
        except Exception:
            return []

    async def start(
        self,
        mode: FeedMode = "replay",
        session_date: str | None = None,
        speed: float = 30.0,
    ) -> dict:
        async with self._lock:
            await self._stop_unlocked()

            self.symbols = self._discover_symbols()
            self.engine = QuantEngine(self.symbols)
            self._queue = asyncio.Queue(maxsize=25000)
            self.mode = mode
            self.replay_speed = speed
            self.last_error = None

            if mode == "replay":
                sessions = self.list_available_sessions()
                if not sessions:
                    self.status = "error"
                    self.last_error = "No 5m Parquet sessions found. Run downloader.py first."
                    raise RuntimeError(self.last_error)

                target_date = session_date if (session_date in sessions) else sessions[0]
                self.session_date = target_date
                day_start_ts = int(
                    datetime.strptime(target_date, "%Y-%m-%d").replace(tzinfo=IST).timestamp()
                )
                await asyncio.to_thread(self.engine.warmup_from_parquet, before_ts=day_start_ts)
                self._feed = ReplayFeedAdapter(session_date=target_date, speed=speed)
            else:
                self.session_date = datetime.now(IST).strftime("%Y-%m-%d")
                await asyncio.to_thread(self.engine.warmup_from_parquet, before_ts=None)
                try:
                    self._feed = HybridFyersFeedAdapter()
                except Exception as exc:
                    self.status = "error"
                    self.last_error = f"FYERS auth failed: {exc}"
                    raise RuntimeError(self.last_error) from exc

            await self._feed.start(self.symbols, self._queue)
            self.status = "running"

            self._consumer_task = asyncio.create_task(self._consume_loop())
            self._broadcast_task = asyncio.create_task(self._broadcast_loop())
            return self.get_state_summary()

    async def stop(self) -> None:
        async with self._lock:
            await self._stop_unlocked()

    async def _stop_unlocked(self) -> None:
        self.status = "stopped"
        for task in (self._consumer_task, self._broadcast_task):
            if task and not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        self._consumer_task = None
        self._broadcast_task = None

        if self._feed:
            await self._feed.stop()
            self._feed = None

    async def _consume_loop(self) -> None:
        try:
            while True:
                tick = await self._queue.get()
                self.engine.process_tick(tick)
                # Drain burst up to 128 queued ticks per loop turn across 221 F&O stocks
                for _ in range(127):
                    if self._queue.empty():
                        break
                    self.engine.process_tick(self._queue.get_nowait())
        except asyncio.CancelledError:
            return

    async def _broadcast_loop(self) -> None:
        """Push compact leaderboard + active chart snapshots only when data changes."""
        last_scanner_data: str | None = None
        last_chart_data: dict[str, str] = {}
        try:
            while True:
                await asyncio.sleep(self._broadcast_interval)

                if self._scanner_clients:
                    data = self.engine.get_leaderboard()
                    data_key = json.dumps(data, separators=(",", ":"))
                    if data_key != last_scanner_data:
                        last_scanner_data = data_key
                        meta_json = json.dumps(
                            self.get_state_summary(), separators=(",", ":")
                        )
                        payload = (
                            f'{{"type":"leaderboard","meta":{meta_json},"data":{data_key}}}'
                        )
                        await self._fanout(self._scanner_clients, payload)
                else:
                    last_scanner_data = None

                if self._chart_clients:
                    active_syms = set(self._chart_clients.keys())
                    for stale in list(last_chart_data.keys()):
                        if stale not in active_syms:
                            last_chart_data.pop(stale, None)

                    for symbol, clients in list(self._chart_clients.items()):
                        if not clients:
                            continue
                        snap = self.engine.get_symbol_snapshot(symbol, max_bars=120)
                        if snap is None:
                            continue
                        data_key = json.dumps(snap, separators=(",", ":"))
                        if data_key != last_chart_data.get(symbol):
                            last_chart_data[symbol] = data_key
                            meta_json = json.dumps(
                                self.get_state_summary(), separators=(",", ":")
                            )
                            payload = (
                                f'{{"type":"chart_snapshot","meta":{meta_json},"data":{data_key}}}'
                            )
                            await self._fanout(clients, payload)
                else:
                    last_chart_data.clear()
        except asyncio.CancelledError:
            return
    async def _fanout(self, clients: set[WebSocket], text_payload: str) -> None:
        dead: list[WebSocket] = []
        for ws in list(clients):
            try:
                await ws.send_text(text_payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            clients.discard(ws)

    def register_scanner(self, ws: WebSocket) -> None:
        self._scanner_clients.add(ws)

    def unregister_scanner(self, ws: WebSocket) -> None:
        self._scanner_clients.discard(ws)

    def register_chart(self, symbol: str, ws: WebSocket) -> None:
        self._chart_clients.setdefault(symbol, set()).add(ws)

    def unregister_chart(self, symbol: str, ws: WebSocket) -> None:
        bucket = self._chart_clients.get(symbol)
        if bucket:
            bucket.discard(ws)
            if not bucket:
                self._chart_clients.pop(symbol, None)

    def get_state_summary(self) -> dict:
        return {
            "mode": self.mode,
            "status": self.status,
            "session_date": self.session_date,
            "replay_speed": self.replay_speed,
            "symbol_count": len(self.symbols),
            "scanner_clients": len(self._scanner_clients),
            "server_ts": int(time.time()),
            "last_error": self.last_error,
        }