import asyncio
import time

from app.feeds.base import MarketTick
from app.feeds.replay_feed import ReplayFeedAdapter


async def main() -> None:
    queue: asyncio.Queue[MarketTick] = asyncio.Queue()
    # speed=0.0 replays as fast as possible to benchmark throughput
    replay = ReplayFeedAdapter(session_date=None, speed=0.0)
    symbols = ["NSE:RELIANCE-EQ", "NSE:HDFCBANK-EQ", "NSE:SBIN-EQ", "NSE:NIFTY50-INDEX"]

    t0 = time.perf_counter()
    await replay.start(symbols, queue)

    # Wait for replay task to finish producing all ticks
    assert replay._task is not None
    await replay._task
    elapsed = time.perf_counter() - t0

    sample_ticks: list[MarketTick] = []
    while not queue.empty():
        tick = queue.get_nowait()
        if len(sample_ticks) < 5:
            sample_ticks.append(tick)

    for tick in sample_ticks:
        print(f"[REPLAY TICK] {tick.symbol} | LTP: {tick.ltp} | CumVol: {tick.volume} | TS: {tick.timestamp}")

    rate = replay.ticks_emitted / max(elapsed, 1e-6)
    print(f"\nReplayed {replay.ticks_emitted} ticks in {elapsed*1000:.2f} ms ({rate:,.0f} ticks/sec)")


if __name__ == "__main__":
    asyncio.run(main())