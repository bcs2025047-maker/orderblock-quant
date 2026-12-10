from abc import ABC, abstractmethod
from dataclasses import dataclass
import asyncio


@dataclass(slots=True)
class MarketTick:
    symbol: str
    ltp: float
    volume: int
    oi: int
    timestamp: int
    high: float
    low: float
    open: float
    prev_close: float


class MarketFeedAdapter(ABC):
    @abstractmethod
    async def start(self, symbols: list[str], tick_queue: asyncio.Queue[MarketTick]) -> None:
        """Start streaming normalized MarketTick objects into tick_queue."""

    @abstractmethod
    async def stop(self) -> None:
        """Gracefully close the underlying feed."""