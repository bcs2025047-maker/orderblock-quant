import asyncio
from datetime import datetime, timedelta, timezone

import duckdb

from app.config.universe import DATA_DIR, INDICES, NIFTY_FNO_UNIVERSE
from app.engine.quant_engine import QuantEngine
from app.feeds.base import MarketTick
from app.feeds.replay_feed import ReplayFeedAdapter

IST = timezone(timedelta(hours=5, minutes=30))


def get_latest_session_date_and_start_ts() -> tuple[str, int]:
    glob_path = (DATA_DIR / "5m" / "*.parquet").as_posix()
    res = duckdb.sql(
        f"""
        SELECT strftime(to_timestamp(MAX(timestamp) + 19800), '%Y-%m-%d')
        FROM read_parquet('{glob_path}')
        """
    ).limit(1).fetchall()
    date_str = res[0][0]
    start_ts = int(datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=IST).timestamp())
    return date_str, start_ts


async def main() -> None:
    symbols = INDICES + NIFTY_FNO_UNIVERSE[:10]
    session_date, session_start_ts = get_latest_session_date_and_start_ts()

    print(f"Initializing QuantEngine for {len(symbols)} symbols (compiling Numba kernels)...")
    engine = QuantEngine(symbols)

    warm_rows = engine.warmup_from_parquet(before_ts=session_start_ts)
    print(f"Warmed up {warm_rows:,} historical bars strictly before {session_date} (zero lookahead).")

    queue: asyncio.Queue[MarketTick] = asyncio.Queue()
    replay = ReplayFeedAdapter(session_date=session_date, speed=0.0)
    await replay.start(symbols, queue)

    assert replay._task is not None
    await replay._task

    while not queue.empty():
        engine.process_tick(queue.get_nowait())

    board = engine.get_leaderboard()
    tel = board["telemetry"]

    print("\n=== ENGINE LATENCY TELEMETRY ===")
    print(
        f"Ticks: {tel['ticks']:,} | p50: {tel['p50_us']} us | "
        f"p95: {tel['p95_us']} us | p99: {tel['p99_us']} us (< 20,000 us target)"
    )

    print("\n=== MARKET X-RAY: BULLISH ===")
    for r in board["bullish"][:5]:
        print(
            f"  {r['symbol']:<18} Score: {r['score']:>5.1f} | LTP: {r['ltp']:>8.2f} ({r['change_pct']:+.2f}%) | "
            f"CHOP: {r['chop']:>4.1f} | ADX: {r['adx']:>4.1f} | OBs: {r['active_ob_count']} | MTF: {r['mtf_confluence']} | Sweep: {r['latest_sweep']}"
        )

    print("\n=== MARKET X-RAY: BEARISH ===")
    for r in board["bearish"][:5]:
        print(
            f"  {r['symbol']:<18} Score: {r['score']:>5.1f} | LTP: {r['ltp']:>8.2f} ({r['change_pct']:+.2f}%) | "
            f"CHOP: {r['chop']:>4.1f} | ADX: {r['adx']:>4.1f} | OBs: {r['active_ob_count']} | MTF: {r['mtf_confluence']} | Sweep: {r['latest_sweep']}"
        )

    print("\n=== MARKET X-RAY: CHOPPY (Zero-Filtered) ===")
    for r in board["choppy"][:5]:
        print(
            f"  {r['symbol']:<18} Score: {r['score']:>5.1f} | LTP: {r['ltp']:>8.2f} | CHOP: {r['chop']:>4.1f} | ADX: {r['adx']:>4.1f}"
        )

    # Inspect one symbol's active zones
    snap = engine.get_symbol_snapshot("NSE:RELIANCE-EQ")
    if snap:
        print(f"\n=== RELIANCE-EQ ACTIVE ZONES ===")
        for ob in snap["order_blocks_5m"][-3:]:
            print(
                f"  [{ob['timeframe']} {ob['direction']} | {ob['status']}] "
                f"{ob['zone_low']} - {ob['zone_high']} | FVG: {ob['has_fvg']} | Parents: {ob['confluence_parents']}"
            )
        print(f"  Liquidity Pools: {[(p['kind'], p['price']) for p in snap['liquidity_pools']]}")
        print(f"  Recent Sweeps:   {[(s['direction'], s['pool_kind'], s['level_price']) for s in snap['liquidity_sweeps']]}")


if __name__ == "__main__":
    asyncio.run(main())