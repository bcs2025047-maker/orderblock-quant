from datetime import datetime, timedelta, timezone
import gc
from pathlib import Path
import time

import duckdb

from app.config.universe import DATA_DIR, safe_symbol_filename
from app.feeds.fyers_auth import get_fyers_client

IST = timezone(timedelta(hours=5, minutes=30))

AUTH_ERROR_CODES = {-8, -15, -16, -17, -18, 401}
QUOTA_ERROR_CODES = {-360}

sync_state: dict = {
    "running": False,
    "completed": 0,
    "total": 0,
    "candles_merged": 0,
    "files_written": 0,
    "last_synced_at": None,
    "last_error": None,
}


def is_nse_market_hours(now: datetime | None = None) -> bool:
    now = now or datetime.now(IST)
    if now.weekday() >= 5:
        return False
    mins = now.hour * 60 + now.minute
    return (9 * 60 + 15) <= mins <= (15 * 60 + 30)


def _merge_parquet(path: Path, symbol: str, candles: list[list]) -> int:
    """Merge new FYERS candles into existing Parquet without duplicating timestamps."""
    if not candles:
        return 0

    path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    try:
        con.execute(
            """
            CREATE TABLE incoming (
                symbol VARCHAR, timestamp BIGINT,
                open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, volume BIGINT
            )
            """
        )
        rows = [
            (
                symbol,
                int(c[0]),
                float(c[1]),
                float(c[2]),
                float(c[3]),
                float(c[4]),
                int(c[5]),
            )
            for c in candles
        ]
        con.executemany("INSERT INTO incoming VALUES (?, ?, ?, ?, ?, ?, ?)", rows)

        if path.exists():
            sql = f"""
                SELECT symbol, timestamp, open, high, low, close, volume
                FROM (
                    SELECT *, 1 AS prio FROM incoming
                    UNION ALL
                    SELECT *, 2 AS prio FROM read_parquet('{path.as_posix()}')
                )
                QUALIFY ROW_NUMBER() OVER (PARTITION BY timestamp ORDER BY prio ASC) = 1
                ORDER BY timestamp ASC
            """
        else:
            sql = "SELECT * FROM incoming ORDER BY timestamp ASC"

        tmp = path.with_suffix(".tmp.parquet")
        con.execute(f"COPY ({sql}) TO '{tmp.as_posix()}' (FORMAT PARQUET)")
        tmp.replace(path)
        return len(rows)
    finally:
        con.close()


def _resample_5m_to_1h(path_5m: Path, path_1h: Path) -> None:
    """Derive NSE 1h candles (9:15, 10:15, ...) locally from 5m Parquet (0 API calls)."""
    if not path_5m.exists():
        return
    path_1h.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    try:
        sql = f"""
            SELECT
                ANY_VALUE(symbol) AS symbol,
                (CAST(FLOOR((timestamp - 2700) / 3600.0) AS BIGINT) * 3600 + 2700) AS timestamp,
                ARG_MIN(open, timestamp) AS open,
                MAX(high) AS high,
                MIN(low) AS low,
                ARG_MAX(close, timestamp) AS close,
                CAST(SUM(volume) AS BIGINT) AS volume
            FROM read_parquet('{path_5m.as_posix()}')
            GROUP BY 2
            ORDER BY 2 ASC
        """
        tmp = path_1h.with_suffix(".tmp.parquet")
        con.execute(f"COPY ({sql}) TO '{tmp.as_posix()}' (FORMAT PARQUET)")
        tmp.replace(path_1h)
    finally:
        con.close()


def _is_fatal_error(resp: dict) -> str | None:
    code = resp.get("code")
    msg = str(resp.get("message") or "")
    low = msg.lower()
    if code in QUOTA_ERROR_CODES or "5,000 requests/day" in low or "plan limit" in low:
        return f"FYERS daily quota exhausted ({code}): {msg}"
    if code in AUTH_ERROR_CODES or "authenticate" in low or "expired" in low:
        return f"FYERS auth rejected ({code}): {msg} — click CONNECT FYERS"
    return None


def _is_rate_limit(resp: dict) -> bool:
    code = resp.get("code")
    msg = str(resp.get("message") or "").lower()
    return code in (429, -429) or "rate limit" in msg


def run_incremental_sync(symbols: list[str], days: int = 3) -> dict:
    """Fetch 5m (and 1d once/day) candles within FYERS 50 req/min & 5,000/day limits."""
    if sync_state["running"]:
        return dict(sync_state)

    sync_state.update(
        {
            "running": True,
            "completed": 0,
            "total": len(symbols),
            "candles_merged": 0,
            "files_written": 0,
            "last_error": None,
        }
    )

    try:
        fyers = get_fyers_client()
        now = datetime.now(IST)
        today_str = now.strftime("%Y-%m-%d")
        date_to = today_str
        date_from = (now - timedelta(days=max(1, days))).strftime("%Y-%m-%d")

        candles_merged = 0
        files_written = 0
        logged_errors = 0

        for idx, sym in enumerate(symbols, start=1):
            fname = f"{safe_symbol_filename(sym)}.parquet"
            path_5m = DATA_DIR / "5m" / fname
            path_1h = DATA_DIR / "1h" / fname
            path_1d = DATA_DIR / "1d" / fname

            # Always fetch 5m; only fetch 1d if missing or not yet updated today
            need_1d = (
                not path_1d.exists()
                or datetime.fromtimestamp(path_1d.stat().st_mtime, tz=IST).strftime("%Y-%m-%d")
                != today_str
            )
            fetch_list = [("5m", "5", path_5m)]
            if need_1d:
                fetch_list.append(("1d", "D", path_1d))

            for tf_name, resolution, target_path in fetch_list:
                payload = {
                    "symbol": sym,
                    "resolution": resolution,
                    "date_format": "1",
                    "range_from": date_from,
                    "range_to": date_to,
                    "cont_flag": "1",
                }
                resp = fyers.history(payload)

                if isinstance(resp, dict) and _is_rate_limit(resp):
                    time.sleep(5.0)
                    resp = fyers.history(payload)

                if isinstance(resp, dict):
                    fatal = _is_fatal_error(resp)
                    if fatal:
                        print(f"[SYNC ABORT] {fatal}")
                        sync_state["last_error"] = fatal
                        raise RuntimeError(fatal)

                if isinstance(resp, dict) and resp.get("s") == "ok" and resp.get("candles"):
                    merged = _merge_parquet(target_path, sym, resp["candles"])
                    if merged > 0:
                        candles_merged += merged
                        files_written += 1
                else:
                    if logged_errors < 5:
                        print(f"[SYNC WARN] {sym} ({tf_name}) -> {resp}")
                        logged_errors += 1

                time.sleep(1.30)  # Stays safely under 50 req/min Data API limit

            if path_5m.exists():
                _resample_5m_to_1h(path_5m, path_1h)

            sync_state["completed"] = idx
            sync_state["candles_merged"] = candles_merged
            sync_state["files_written"] = files_written

            if idx % 25 == 0:
                gc.collect()

        if candles_merged > 0:
            sync_state["last_error"] = None
            sync_state["last_synced_at"] = datetime.now(IST).isoformat()
        elif sync_state["last_error"] is None:
            sync_state["last_error"] = "FYERS returned 0 candles."

        print(
            f"[SYNC DONE] symbols={len(symbols)} files={files_written} "
            f"candles={candles_merged}"
        )
        return dict(sync_state)
    except Exception as exc:
        sync_state["last_error"] = str(exc)
        raise
    finally:
        sync_state["running"] = False
        gc.collect()