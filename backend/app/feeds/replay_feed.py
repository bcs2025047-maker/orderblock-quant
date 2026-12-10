import asyncio
from datetime import datetime, timezone, timedelta

import duckdb

from app.config.universe import DATA_DIR
from app.feeds.base import MarketFeedAdapter, MarketTick

IST = timezone(timedelta(hours=5, minutes=30))


class ReplayFeedAdapter(MarketFeedAdapter):
    """
    Replays recorded 5m Parquet candles deterministically as intra-bar MarketTicks.
    Supports:
      - speed = 1.0  -> real-time pacing
      - speed = 60.0 -> 1 hour replayed in 1 minute
      - speed = 0.0  -> maximum throughput (benchmarking / instant warm-up)
    """

    def __init__(self, session_date: str | None = None, speed: float = 60.0):
        self.session_date = session_date  # 'YYYY-MM-DD' in IST; None = latest available date
        self.speed = speed
        self._running = False
        self._task: asyncio.Task | None = None
        self.ticks_emitted: int = 0

    def _load_session_bars(self, symbols: list[str]) -> tuple[str, list[tuple]]:
        glob_path = (DATA_DIR / "5m" / "*.parquet").as_posix()

        if self.session_date is None:
            res = duckdb.sql(
                f"""
                SELECT strftime(to_timestamp(MAX(timestamp) + 19800), '%Y-%m-%d')
                FROM read_parquet('{glob_path}')
                """
            ).limit(1).fetchall()
            if not res or not res[0][0]:
                raise RuntimeError("No 5m Parquet files found. Run downloader.py first.")
            target_date = res[0][0]
        else:
            target_date = self.session_date

        # Convert IST trading date bounds to UTC epoch seconds
        day_start = datetime.strptime(target_date, "%Y-%m-%d").replace(tzinfo=IST)
        day_end = day_start + timedelta(days=1)
        ts_start = int(day_start.timestamp())
        ts_end = int(day_end.timestamp())

        symbol_list = ", ".join(f"'{s}'" for s in symbols)
        where_sym = f"AND symbol IN ({symbol_list})" if symbols else ""

        rows = duckdb.sql(
            f"""
            SELECT symbol, timestamp, open, high, low, close, volume
            FROM read_parquet('{glob_path}')
            WHERE timestamp >= {ts_start} AND timestamp < {ts_end}
            {where_sym}
            ORDER BY timestamp ASC, symbol ASC
            """
        ).fetchall()

        return target_date, rows

    async def _replay_loop(
        self, symbols: list[str], tick_queue: asyncio.Queue[MarketTick]
    ) -> None:
        target_date, rows = self._load_session_bars(symbols)
        print(f"[REPLAY] Loaded {len(rows)} 5m bars for session {target_date} (speed={self.speed}x)")

        # Track running intraday session OHLC & cumulative volume per symbol
        session_state: dict[str, dict[str, float | int]] = {}
        last_ts: int | None = None

        for symbol, ts, o, h, l, c, vol in rows:
            if not self._running:
                break

            if last_ts is not None and ts > last_ts and self.speed > 0:
                delay = (ts - last_ts) / self.speed
                await asyncio.sleep(min(delay, 2.0))
            last_ts = ts

            st = session_state.get(symbol)
            if st is None:
                st = {"open": o, "high": h, "low": l, "vol": 0, "prev_close": o}
                session_state[symbol] = st

            # Deterministic 4-tick intra-bar path: bullish visits Low first, bearish visits High first
            if c >= o:
                path = [(o, 0.15, 0), (l, 0.25, 75), (h, 0.35, 180), (c, 0.25, 295)]
            else:
                path = [(o, 0.15, 0), (h, 0.25, 75), (l, 0.35, 180), (c, 0.25, 295)]

            for price, vol_frac, offset_sec in path:
                if not self._running:
                    break
                st["high"] = max(st["high"], price)
                st["low"] = min(st["low"], price)
                st["vol"] = int(st["vol"]) + int(vol * vol_frac)

                tick = MarketTick(
                    symbol=symbol,
                    ltp=float(price),
                    volume=int(st["vol"]),
                    oi=0,
                    timestamp=int(ts) + offset_sec,
                    high=float(st["high"]),
                    low=float(st["low"]),
                    open=float(st["open"]),
                    prev_close=float(st["prev_close"]),
                )
                await tick_queue.put(tick)
                self.ticks_emitted += 1

        print(f"[REPLAY] Session {target_date} complete. Total ticks emitted: {self.ticks_emitted}")

    async def start(
        self, symbols: list[str], tick_queue: asyncio.Queue[MarketTick]
    ) -> None:
        self._running = True
        self._task = asyncio.create_task(self._replay_loop(symbols, tick_queue))

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None