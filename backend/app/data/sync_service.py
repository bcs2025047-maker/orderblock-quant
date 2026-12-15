from datetime import datetime, timedelta, timezone
import gc
from pathlib import Path
import time

import duckdb

from app.config.universe import DATA_DIR, safe_symbol_filename
from app.feeds.fyers_auth import get_fyers_client

IST = timezone(timedelta(hours=5, minutes=30))

TF_MAP = (
    ("5m", "5"),
    ("1h", "60"),
    ("1d", "D"),
)

AUTH_ERROR_CODES = {-8, -15, -16, -17, -18, 401}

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


def _is_auth_error(resp: dict) -> bool:
    code = resp.get("code")
    msg = str(resp.get("message") or "").lower()
    return (
        code in AUTH_ERROR_CODES
        or "authenticate" in msg
        or "expired" in msg
        or "invalid token" in msg
    )


def _is_rate_limit(resp: dict) -> bool:
    code = resp.get("code")
    msg = str(resp.get("message") or "").lower()
    return code in (429, -429) or "rate limit" in msg or "limit reached" in msg


def run_incremental_sync(symbols: list[str], days: int = 3) -> dict:
    """Fetch the last `days` of 5m/1h/1d candles for `symbols` and merge into Parquet."""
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
        date_to = now.strftime("%Y-%m-%d")
        date_from = (now - timedelta(days=max(1, days))).strftime("%Y-%m-%d")

        candles_merged = 0
        files_written = 0
        logged_errors = 0

        for idx, sym in enumerate(symbols, start=1):
            fname = f"{safe_symbol_filename(sym)}.parquet"
            for tf_name, resolution in TF_MAP:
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
                    time.sleep(2.5)
                    resp = fyers.history(payload)

                if isinstance(resp, dict) and resp.get("s") == "ok" and resp.get("candles"):
                    merged = _merge_parquet(
                        DATA_DIR / tf_name / fname, sym, resp["candles"]
                    )
                    if merged > 0:
                        candles_merged += merged
                        files_written += 1
                else:
                    if isinstance(resp, dict) and _is_auth_error(resp):
                        err_msg = (
                            f"FYERS auth rejected ({resp.get('code')}): "
                            f"{resp.get('message')} — re-authenticate via CONNECT FYERS"
                        )
                        print(f"[SYNC ABORT] {err_msg}")
                        sync_state["last_error"] = err_msg
                        raise RuntimeError(err_msg)

                    if logged_errors < 5:
                        print(f"[SYNC WARN] {sym} ({tf_name}) -> {resp}")
                        logged_errors += 1
                    if sync_state["last_error"] is None and isinstance(resp, dict):
                        sync_state["last_error"] = (
                            f"{sym} ({tf_name}): code={resp.get('code')} "
                            f"s={resp.get('s')} msg={resp.get('message')}"
                        )

                time.sleep(0.38)

            sync_state["completed"] = idx
            sync_state["candles_merged"] = candles_merged
            sync_state["files_written"] = files_written

            if idx % 25 == 0:
                gc.collect()

        if candles_merged > 0:
            sync_state["last_error"] = None
            sync_state["last_synced_at"] = datetime.now(IST).isoformat()
        elif sync_state["last_error"] is None:
            sync_state["last_error"] = "FYERS returned 0 candles for all symbols."

        print(
            f"[SYNC DONE] symbols={len(symbols)} files={files_written} "
            f"candles={candles_merged} dir={DATA_DIR}"
        )
        return dict(sync_state)
    except Exception as exc:
        sync_state["last_error"] = str(exc)
        raise
    finally:
        sync_state["running"] = False
        gc.collect()