import asyncio
from datetime import datetime, timedelta

from fyers_apiv3 import fyersModel

from app.feeds.base import MarketTick
from app.feeds.fyers_auth import load_access_token
from app.feeds.fyers_feed import FyersFeedAdapter


def test_historical_candles() -> None:
    client_id, token = load_access_token()
    fyers = fyersModel.FyersModel(
        client_id=client_id, token=token, is_async=False, log_path=""
    )
    end_date = datetime.now().strftime("%Y-%m-%d")
    start_date = (datetime.now() - timedelta(days=5)).strftime("%Y-%m-%d")

    res = fyers.history(
        data={
            "symbol": "NSE:RELIANCE-EQ",
            "resolution": "5",
            "date_format": "1",
            "range_from": start_date,
            "range_to": end_date,
            "cont_flag": "1",
        }
    )
    candles = res.get("candles", [])
    print(f"Fetched {len(candles)} 5m candles for RELIANCE. Latest: {candles[-1] if candles else None}")


async def test_live_socket() -> None:
    queue: asyncio.Queue[MarketTick] = asyncio.Queue()
    feed = FyersFeedAdapter()
    symbols = ["NSE:NIFTY50-INDEX", "NSE:RELIANCE-EQ", "NSE:SBIN-EQ", "NSE:HDFCBANK-EQ"]

    await feed.start(symbols, queue)
    try:
        # Print first 5 ticks (during market hours) or time out after 10s
        for _ in range(5):
            tick = await asyncio.wait_for(queue.get(), timeout=10.0)
            print(f"[TICK] {tick.symbol} | LTP: {tick.ltp} | Vol: {tick.volume} | OI: {tick.oi}")
    except asyncio.TimeoutError:
        print("No live ticks in 10s (expected outside NSE market hours 9:15-15:30 IST).")
    finally:
        await feed.stop()


if __name__ == "__main__":
    test_historical_candles()
    asyncio.run(test_live_socket())