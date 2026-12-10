import asyncio
import time
from typing import Any

from fyers_apiv3.FyersWebsocket import data_ws

from app.feeds.base import MarketFeedAdapter, MarketTick
from app.feeds.fyers_auth import load_access_token


class FyersFeedAdapter(MarketFeedAdapter):
    MAX_STANDARD_SYMBOLS = 100

    def __init__(self, client_id: str | None = None, access_token: str | None = None):
        if client_id and access_token:
            self.client_id = client_id
            self.access_token = access_token
        else:
            self.client_id, self.access_token = load_access_token()

        self._ws: data_ws.FyersDataSocket | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._queue: asyncio.Queue[MarketTick] | None = None
        self._symbols: list[str] = []

    def _normalize(self, msg: dict[str, Any]) -> MarketTick | None:
        # 'sf' = equity/F&O symbol update, 'if' = index update
        if msg.get("type") not in ("sf", "if") or "symbol" not in msg:
            return None

        return MarketTick(
            symbol=msg["symbol"],
            ltp=float(msg.get("ltp", 0.0)),
            volume=int(msg.get("vol_traded_today", 0)),
            oi=int(msg.get("oi", 0)),
            timestamp=int(msg.get("exch_feed_time", time.time())),
            high=float(msg.get("high_price", 0.0)),
            low=float(msg.get("low_price", 0.0)),
            open=float(msg.get("open_price", 0.0)),
            prev_close=float(msg.get("prev_close_price", 0.0)),
        )

    def _on_message(self, message: dict[str, Any]) -> None:
        tick = self._normalize(message)
        if tick and self._loop and self._queue:
            self._loop.call_soon_threadsafe(self._queue.put_nowait, tick)

    def _on_error(self, message: Any) -> None:
        print(f"[FYERS WS ERROR] {message}")

    def _on_close(self, message: Any) -> None:
        print(f"[FYERS WS CLOSED] {message}")

    def _on_connect(self) -> None:
        print(f"[FYERS WS CONNECTED] Subscribing to {len(self._symbols)} symbols...")
        if self._ws:
            self._ws.subscribe(symbols=self._symbols, data_type="SymbolUpdate")
            self._ws.keep_running()

    async def start(
        self, symbols: list[str], tick_queue: asyncio.Queue[MarketTick]
    ) -> None:
        if len(symbols) > self.MAX_STANDARD_SYMBOLS:
            raise ValueError(
                f"Standard plan supports max {self.MAX_STANDARD_SYMBOLS} symbols per user."
            )

        self._symbols = symbols
        self._queue = tick_queue
        self._loop = asyncio.get_running_loop()

        self._ws = data_ws.FyersDataSocket(
            access_token=f"{self.client_id}:{self.access_token}",
            log_path="",
            litemode=False,
            write_to_file=False,
            reconnect=True,
            reconnect_retry=10,
            on_connect=self._on_connect,
            on_close=self._on_close,
            on_error=self._on_error,
            on_message=self._on_message,
        )
        # connect() starts FYERS' internal socket thread
        self._ws.connect()

    async def stop(self) -> None:
        if self._ws:
            self._ws.close_connection()
            self._ws = None