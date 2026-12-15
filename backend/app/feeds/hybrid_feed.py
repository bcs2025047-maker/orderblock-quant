import asyncio
from datetime import date, datetime, timedelta, timezone
import os
import time

from fyers_apiv3 import fyersModel

from app.data.sync_service import is_nse_market_hours, sync_state
from app.feeds.base import MarketFeedAdapter, MarketTick
from app.feeds.fyers_feed import FyersFeedAdapter

IST = timezone(timedelta(hours=5, minutes=30))
QUOTA_ERROR_CODES = {-360}
AUTH_ERROR_CODES = {-8, -15, -16, -17, -18, 401}


class HybridFyersFeedAdapter(MarketFeedAdapter):
    """
    ₹0 2-Tier NSE F&O Feed Adapter:
    - Tier 1 (first 100 symbols): Real-time FYERS DataSocket WebSocket.
    - Tier 2 (remaining symbols): Batched FYERS Quotes REST poller (50/req, every 60s),
      gated to NSE market hours, paused during SYNC 3D, and quota-safe on -360.
    """

    MAX_WS_SYMBOLS = FyersFeedAdapter.MAX_STANDARD_SYMBOLS  # 100
    QUOTES_BATCH_SIZE = 50

    def __init__(
        self,
        client_id: str | None = None,
        access_token: str | None = None,
        poll_interval_sec: float | None = None,
    ):
        self._ws_adapter = FyersFeedAdapter(
            client_id=client_id, access_token=access_token
        )
        default_interval = float(os.getenv("HYBRID_POLL_INTERVAL_SEC", "60.0"))
        self.poll_interval_sec = max(
            15.0, float(default_interval if poll_interval_sec is None else poll_interval_sec)
        )
        self._rest_client = fyersModel.FyersModel(
            client_id=self._ws_adapter.client_id,
            token=self._ws_adapter.access_token,
            is_async=False,
            log_path="",
        )
        self._poll_task: asyncio.Task | None = None
        self._running = False
        self.tier1_symbols: list[str] = []
        self.tier2_symbols: list[str] = []

    def _quote_item_to_tick(self, item: dict) -> MarketTick | None:
        if item.get("s") != "ok":
            return None
        sym = item.get("n")
        v = item.get("v") or {}
        ltp = float(v.get("lp") or 0.0)
        if not sym or ltp <= 0.0:
            return None

        now_sec = int(time.time())
        try:
            ts = int(v.get("tt") or now_sec)
            if ts <= 0:
                ts = now_sec
        except (ValueError, TypeError):
            ts = now_sec

        # Map Quotes API payload into FYERS SymbolUpdate format so _normalize() stays single-source
        synthetic_msg = {
            "type": "if" if sym.endswith("-INDEX") else "sf",
            "symbol": sym,
            "ltp": ltp,
            "vol_traded_today": int(v.get("volume") or 0),
            "open_price": float(v.get("open_price") or ltp),
            "high_price": float(v.get("high_price") or ltp),
            "low_price": float(v.get("low_price") or ltp),
            "prev_close_price": float(v.get("prev_close_price") or ltp),
            "last_traded_time": ts,
            "exch_feed_time": ts,
            "bid_price": float(v.get("bid") or ltp),
            "ask_price": float(v.get("ask") or ltp),
            "ch": float(v.get("ch") or 0.0),
            "chp": float(v.get("chp") or 0.0),
            "avg_trade_price": float(v.get("atp") or ltp),
            "tot_buy_qty": int(v.get("tot_buy_qty") or 0),
            "tot_sell_qty": int(v.get("tot_sell_qty") or 0),
        }
        return self._ws_adapter._normalize(synthetic_msg)

    async def _sleep_or_cancel(self, seconds: float) -> bool:
        try:
            await asyncio.sleep(seconds)
            return True
        except asyncio.CancelledError:
            return False

    async def _poll_loop(
        self, symbols: list[str], tick_queue: asyncio.Queue[MarketTick]
    ) -> None:
        chunks = [
            symbols[i : i + self.QUOTES_BATCH_SIZE]
            for i in range(0, len(symbols), self.QUOTES_BATCH_SIZE)
        ]
        print(
            f"[HYBRID POLLER] Started for {len(symbols)} Tier-2 symbols "
            f"({len(chunks)} batches every {self.poll_interval_sec:.0f}s, NSE hours only)"
        )

        quota_exhausted_day: date | None = None
        paused_logged = False

        while self._running:
            today_ist = datetime.now(IST).date()

            # 1. Zero REST requests outside 09:15–15:30 IST (Mon–Fri)
            if not is_nse_market_hours():
                if not paused_logged:
                    print("[HYBRID POLLER] Market closed — pausing Tier-2 REST polling.")
                    paused_logged = True
                if not await self._sleep_or_cancel(60.0):
                    break
                continue
            paused_logged = False

            # 2. If FYERS -360 daily limit was hit today, stay silent until tomorrow's reset
            if quota_exhausted_day == today_ist:
                if not await self._sleep_or_cancel(300.0):
                    break
                continue

            # 3. Yield to SYNC 3D so Quotes + History never combine past FYERS' 50 req/min cap
            if sync_state.get("running"):
                if not await self._sleep_or_cancel(5.0):
                    break
                continue

            cycle_start = time.monotonic()
            stop_poller = False

            for chunk in chunks:
                if not self._running or not is_nse_market_hours() or sync_state.get("running"):
                    break

                try:
                    resp = await asyncio.to_thread(
                        self._rest_client.quotes, {"symbols": ",".join(chunk)}
                    )
                    if isinstance(resp, dict) and resp.get("s") == "ok":
                        for item in resp.get("d", []):
                            tick = self._quote_item_to_tick(item)
                            if tick is not None:
                                try:
                                    tick_queue.put_nowait(tick)
                                except asyncio.QueueFull:
                                    pass
                    else:
                        code = resp.get("code") if isinstance(resp, dict) else None
                        msg = str(resp.get("message") or "") if isinstance(resp, dict) else str(resp)
                        low = msg.lower()
                        print(f"[HYBRID POLLER WARN] {code}: {msg}")

                        if code in QUOTA_ERROR_CODES or "5,000 requests/day" in low or "plan limit" in low:
                            quota_exhausted_day = today_ist
                            print("[HYBRID POLLER] Daily FYERS quota hit — sleeping until next IST day.")
                            break

                        if code in AUTH_ERROR_CODES or "authenticate" in low or "expired" in low:
                            print("[HYBRID POLLER] FYERS token invalid — stopping Tier-2 poller.")
                            stop_poller = True
                            break

                        if code in (429, -429) or "rate limit" in low:
                            if not await self._sleep_or_cancel(10.0):
                                stop_poller = True
                                break
                except asyncio.CancelledError:
                    stop_poller = True
                    break
                except Exception as exc:
                    print(f"[HYBRID POLLER ERR] {exc}")

                if self._running and not stop_poller and quota_exhausted_day != today_ist:
                    if not await self._sleep_or_cancel(1.5):
                        stop_poller = True
                        break

            if stop_poller:
                break

            elapsed = time.monotonic() - cycle_start
            sleep_for = max(1.0, self.poll_interval_sec - elapsed)
            if not await self._sleep_or_cancel(sleep_for):
                break

    async def start(
        self, symbols: list[str], tick_queue: asyncio.Queue[MarketTick]
    ) -> None:
        self._running = True
        self.tier1_symbols = symbols[: self.MAX_WS_SYMBOLS]
        self.tier2_symbols = symbols[self.MAX_WS_SYMBOLS :]

        if self.tier1_symbols:
            await self._ws_adapter.start(self.tier1_symbols, tick_queue)

        if self.tier2_symbols:
            self._poll_task = asyncio.create_task(
                self._poll_loop(self.tier2_symbols, tick_queue)
            )

    async def stop(self) -> None:
        self._running = False
        if self._poll_task:
            self._poll_task.cancel()
            try:
                await self._poll_task
            except asyncio.CancelledError:
                pass
            self._poll_task = None
        await self._ws_adapter.stop()