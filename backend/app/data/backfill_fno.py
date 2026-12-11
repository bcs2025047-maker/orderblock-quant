
import argparse
from datetime import datetime, timedelta, timezone
import time

from app.config.fno_master import load_fno_universe
from app.config.universe import DATA_DIR, safe_symbol_filename
from app.data.sync_service import TF_MAP, _merge_parquet
from app.feeds.fyers_auth import get_fyers_client

IST = timezone(timedelta(hours=5, minutes=30))


def _has_all_parquets(symbol: str) -> bool:
    fname = f"{safe_symbol_filename(symbol)}.parquet"
    return all(
        (DATA_DIR / tf / fname).exists() and (DATA_DIR / tf / fname).stat().st_size > 200
        for tf, _ in TF_MAP
    )


def backfill_universe(days: int = 85, force: bool = False, delay: float = 1.30) -> None:
    master = load_fno_universe(auto_refresh=True)
    symbols: list[str] = master["symbols"]
    fyers = get_fyers_client()

    now = datetime.now(IST)
    date_to = now.strftime("%Y-%m-%d")
    date_from = (now - timedelta(days=days)).strftime("%Y-%m-%d")

    todo = symbols if force else [s for s in symbols if not _has_all_parquets(s)]
    skipped = len(symbols) - len(todo)
    print(
        f"[BACKFILL] Universe: {len(symbols)} | Already cached: {skipped} "
        f"| Downloading: {len(todo)} ({days}d, ~{len(todo) * 3 * delay / 60:.1f} min)"
    )

    ok_count = 0
    for idx, sym in enumerate(todo, start=1):
        fname = f"{safe_symbol_filename(sym)}.parquet"
        sym_candles = 0

        for tf_name, resolution in TF_MAP:
            for attempt in range(3):
                resp = fyers.history(
                    {
                        "symbol": sym,
                        "resolution": resolution,
                        "date_format": "1",
                        "range_from": date_from,
                        "range_to": date_to,
                        "cont_flag": "1",
                    }
                )
                if resp.get("s") == "ok":
                    candles = resp.get("candles") or []
                    if candles:
                        sym_candles += _merge_parquet(
                            DATA_DIR / tf_name / fname, sym, candles
                        )
                    break

                code = resp.get("code")
                msg = str(resp.get("message", ""))
                if code in (-429, 429) or "rate" in msg.lower():
                    wait_s = 15 * (attempt + 1)
                    print(f"  [RATE LIMIT] {sym} ({tf_name}) -> pausing {wait_s}s...")
                    time.sleep(wait_s)
                    continue
                print(f"  [SKIP {tf_name}] {sym}: {code} {msg}")
                break

            time.sleep(delay)

        ok_count += 1
        if idx % 10 == 0 or idx == len(todo):
            print(f"[BACKFILL] {idx}/{len(todo)} done | Last: {sym} ({sym_candles} candles)")

    print(f"[BACKFILL COMPLETE] Processed {ok_count}/{len(todo)} new symbols.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Resumable 221-stock NSE F&O Parquet backfiller")
    parser.add_argument("--days", type=int, default=85)
    parser.add_argument("--force", action="store_true", help="Re-fetch even if Parquet exists")
    parser.add_argument("--delay", type=float, default=1.30, help="Seconds between REST calls")
    args = parser.parse_args()
    backfill_universe(days=args.days, force=args.force, delay=args.delay)