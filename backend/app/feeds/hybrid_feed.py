import asyncio
import time

from fyers_apiv3 import fyersModel

from app.feeds.base import MarketFeedAdapter, MarketTick
from app.feeds.fyers_feed import FyersFeedAdapter


class HybridFyersFeedAdapter(MarketFeedAdapter):
    """
    ₹0 2-Tier NSE F&O Feed Adapter:
      - Tier 1 (first 100 symbols): Real-time FYERS DataSocket WebSocket.
      - Tier 2 (remaining symbols): Batched FYERS Quotes REST poller (50/req, every 20s).
    """

    MAX_WS_SYMBOLS = FyersFeedAdapter.MAX_STANDARD_SYMBOLS  # 100
    QUOTES_BATCH_SIZE = 50

    def __init__(
        self,
        client_id: str | None = None,
        access_token: str | None = None,
        poll_interval_sec: float = 20.0,
    ):
        self._ws_adapter = FyersFeedAdapter(
            client_id=client_id, access_token=access_token
        )
        self.poll_interval_sec = max(5.0, float(poll_interval_sec))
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

    async def _poll_loop(
        self, symbols: list[str], tick_queue: asyncio.Queue[MarketTick]
    ) -> None:
        chunks = [
            symbols[i : i + self.QUOTES_BATCH_SIZE]
            for i in range(0, len(symbols), self.QUOTES_BATCH_SIZE)
        ]
        print(
            f"[HYBRID POLLER] Started for {len(symbols)} Tier-2 symbols "
            f"({len(chunks)} batches every {self.poll_interval_sec:.0f}s)"
        )

        while self._running:
            cycle_start = time.monotonic()
            for chunk in chunks:
                if not self._running:
                    break
                try:
                    resp = await asyncio.to_thread(
                        self._rest_client.quotes, {"symbols": ",".join(chunk)}
                    )
                    if resp.get("s") == "ok":
                        for item in resp.get("d", []):
                            tick = self._quote_item_to_tick(item)
                            if tick is not None:
                                try:
                                    tick_queue.put_nowait(tick)
                                except asyncio.QueueFull:
                                    pass
                    else:
                        print(f"[HYBRID POLLER WARN] {resp.get('code')}: {resp.get('message')}")
                except Exception as exc:
                    print(f"[HYBRID POLLER ERR] {exc}")

                if self._running:
                    await asyncio.sleep(1.3)

            elapsed = time.monotonic() - cycle_start
            sleep_for = max(1.0, self.poll_interval_sec - elapsed)
            try:
                await asyncio.sleep(sleep_for)
            except asyncio.CancelledError:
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