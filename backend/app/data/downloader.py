import argparse
import time
from datetime import datetime, timedelta

import duckdb
from fyers_apiv3 import fyersModel

from app.config.universe import (
    DATA_DIR,
    INDICES,
    NIFTY_FNO_UNIVERSE,
    safe_symbol_filename,
)
from app.feeds.fyers_auth import load_access_token

RESOLUTION_MAP = {
    "5": "5m",
    "60": "1h",
    "D": "1d",
}


def fetch_symbol_history(
    fyers: fyersModel.FyersModel,
    symbol: str,
    resolution: str,
    days: int,
    throttle_sec: float = 1.3,
) -> list[tuple[str, int, float, float, float, float, int]]:
    """Fetch historical candles in 90-day chunks (FYERS intraday max is 100 days/call)."""
    end_dt = datetime.now()
    start_dt = end_dt - timedelta(days=days)
    chunk_days = 90 if resolution != "D" else 360

    dedup: dict[int, tuple[str, int, float, float, float, float, int]] = {}
    cursor = start_dt

    while cursor < end_dt:
        chunk_end = min(cursor + timedelta(days=chunk_days), end_dt)
        payload = {
            "symbol": symbol,
            "resolution": resolution,
            "date_format": "1",
            "range_from": cursor.strftime("%Y-%m-%d"),
            "range_to": chunk_end.strftime("%Y-%m-%d"),
            "cont_flag": "1",
        }
        res = fyers.history(data=payload)
        time.sleep(throttle_sec)

        if res.get("s") == "ok" and res.get("candles"):
            for ts, o, h, l, c, vol in res["candles"]:
                ts_int = int(ts)
                dedup[ts_int] = (
                    symbol,
                    ts_int,
                    float(o),
                    float(h),
                    float(l),
                    float(c),
                    int(vol),
                )
        elif res.get("s") not in ("ok", "no_data"):
            print(f"  [WARN] {symbol} ({resolution}) {cursor.date()}..{chunk_end.date()}: {res}")

        cursor = chunk_end + timedelta(days=1)

    return [dedup[k] for k in sorted(dedup)]


def write_parquet_duckdb(
    rows: list[tuple[str, int, float, float, float, float, int]],
    out_path: str,
) -> None:
    con = duckdb.connect(":memory:")
    con.execute(
        """
        CREATE TABLE candles (
            symbol VARCHAR,
            timestamp BIGINT,
            open DOUBLE,
            high DOUBLE,
            low DOUBLE,
            close DOUBLE,
            volume BIGINT
        )
        """
    )
    con.executemany("INSERT INTO candles VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
    con.execute(
        f"COPY candles TO '{out_path}' (FORMAT PARQUET, COMPRESSION SNAPPY)"
    )
    con.close()


def download_dataset(symbols: list[str], resolutions: list[str], days: int) -> None:
    client_id, token = load_access_token()
    fyers = fyersModel.FyersModel(
        client_id=client_id, token=token, is_async=False, log_path=""
    )

    for res in resolutions:
        tf_name = RESOLUTION_MAP[res]
        out_dir = DATA_DIR / tf_name
        out_dir.mkdir(parents=True, exist_ok=True)
        print(f"\n=== Downloading {tf_name} candles ({days} days) for {len(symbols)} symbols ===")

        for idx, symbol in enumerate(symbols, start=1):
            rows = fetch_symbol_history(fyers, symbol, res, days)
            if not rows:
                print(f"[{idx}/{len(symbols)}] {symbol}: no data returned")
                continue

            out_path = out_dir / f"{safe_symbol_filename(symbol)}.parquet"
            write_parquet_duckdb(rows, out_path.as_posix())
            print(f"[{idx}/{len(symbols)}] {symbol}: saved {len(rows)} rows -> {out_path.name}")

    # Verify with DuckDB
    for res in resolutions:
        tf_name = RESOLUTION_MAP[res]
        glob_path = (DATA_DIR / tf_name / "*.parquet").as_posix()
        try:
            summary = duckdb.sql(
                f"""
                SELECT
                    COUNT(DISTINCT symbol) AS symbols,
                    COUNT(*) AS total_candles,
                    to_timestamp(MIN(timestamp)) AS earliest,
                    to_timestamp(MAX(timestamp)) AS latest
                FROM read_parquet('{glob_path}')
                """
            ).limit(1).fetchall()[0]
            print(
                f"\n[DuckDB Check | {tf_name}] Symbols: {summary[0]} | "
                f"Rows: {summary[1]} | Range: {summary[2]} -> {summary[3]}"
            )
        except Exception as exc:
            print(f"[DuckDB Check | {tf_name}] Skipped: {exc}")

from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
from urllib.parse import parse_qs, urlparse
import webbrowser

from dotenv import load_dotenv
from fyers_apiv3 import fyersModel
import requests

BACKEND_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = BACKEND_DIR / ".env"
TOKEN_FILE = BACKEND_DIR / "token.json"
REFRESH_URL = "https://api-t1.fyers.in/api/v3/validate-refresh-token"
IST = timezone(timedelta(hours=5, minutes=30))

load_dotenv(ENV_FILE)


def _get_credentials() -> tuple[str, str, str, str]:
    client_id = (
        os.getenv("FYERS_CLIENT_ID") or os.getenv("FYERS_APP_ID") or ""
    ).strip()
    secret_key = (
        os.getenv("FYERS_SECRET_KEY") or os.getenv("FYERS_SECRET_ID") or ""
    ).strip()
    redirect_uri = (
        os.getenv("FYERS_REDIRECT_URI")
        or "https://trade.fyers.in/api-login/redirect-uri/index.html"
    ).strip()
    pin = os.getenv("FYERS_PIN", "").strip()
    return client_id, secret_key, redirect_uri, pin


def _last_630am_ist(now: datetime) -> datetime:
    """FYERS daily access tokens expire every morning at 06:30 AM IST."""
    reset = now.replace(hour=6, minute=30, second=0, microsecond=0)
    return reset if now >= reset else reset - timedelta(days=1)


def _extract_auth_code(raw_input: str) -> str:
    """Accept either the full redirected URL or a raw auth_code string."""
    text = raw_input.strip()
    if "auth_code=" in text:
        parsed = urlparse(text)
        qs = parse_qs(parsed.query)
        code = qs.get("auth_code", [""])[0]
        if code:
            return code.strip()
    return text


def _save_token_payload(access_token: str, refresh_token: str = "") -> dict:
    existing: dict = {}
    if TOKEN_FILE.exists():
        try:
            existing = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
        except Exception:
            existing = {}

    now = datetime.now(IST)
    payload = {
        "access_token": access_token,
        "refresh_token": refresh_token or existing.get("refresh_token", ""),
        "updated_at": now.isoformat(),
        "date": now.strftime("%Y-%m-%d"),
    }
    TOKEN_FILE.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def refresh_access_token(refresh_token: str | None = None) -> str:
    """Silently exchange the 15-day refresh_token + 4-digit FYERS_PIN for a new daily access_token."""
    client_id, secret_key, _, pin = _get_credentials()
    if not refresh_token and TOKEN_FILE.exists():
        data = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
        refresh_token = data.get("refresh_token", "")

    if not all([client_id, secret_key, refresh_token, pin]):
        raise RuntimeError(
            "Missing FYERS_CLIENT_ID, FYERS_SECRET_KEY, FYERS_PIN, or refresh_token. "
            "Add FYERS_PIN to backend/.env and run `python -m app.feeds.fyers_auth` once."
        )

    app_id_hash = hashlib.sha256(
        f"{client_id}:{secret_key}".encode("utf-8")
    ).hexdigest()

    resp = requests.post(
        REFRESH_URL,
        headers={"Content-Type": "application/json"},
        json={
            "grant_type": "refresh_token",
            "appIdHash": app_id_hash,
            "refresh_token": refresh_token,
            "pin": pin,
        },
        timeout=15,
    )
    body = resp.json()

    if body.get("s") != "ok" or not body.get("access_token"):
        raise RuntimeError(
            f"FYERS silent refresh failed ({body.get('code')}): {body.get('message')}. "
            "Run `python -m app.feeds.fyers_auth` to re-authenticate manually."
        )

    _save_token_payload(
        access_token=body["access_token"],
        refresh_token=body.get("refresh_token") or refresh_token,
    )
    print("[AUTH] FYERS access_token silently refreshed for today.")
    return body["access_token"]


def ensure_valid_token(force_refresh: bool = False) -> str:
    """
    Return a valid FYERS access_token for today's trading session.
    Automatically refreshes after 06:30 AM IST if refresh_token + FYERS_PIN are available.
    """
    if not TOKEN_FILE.exists():
        raise RuntimeError(
            "token.json not found. Run `python -m app.feeds.fyers_auth` once to log in."
        )

    data = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
    now = datetime.now(IST)
    cutoff = _last_630am_ist(now)

    if not force_refresh and data.get("access_token"):
        updated_raw = data.get("updated_at")
        if updated_raw:
            try:
                updated_at = datetime.fromisoformat(updated_raw)
                if updated_at.tzinfo is None:
                    updated_at = updated_at.replace(tzinfo=IST)
                if updated_at >= cutoff:
                    return data["access_token"]
            except ValueError:
                pass

    return refresh_access_token(data.get("refresh_token"))


def load_access_token() -> str:
    """Backward-compatible wrapper returning today's valid access_token."""
    return ensure_valid_token()


def get_fyers_client(force_refresh: bool = False) -> fyersModel.FyersModel:
    """Return an authenticated FYERS v3 REST client using today's valid token."""
    client_id, _, _, _ = _get_credentials()
    if not client_id:
        raise RuntimeError("FYERS_CLIENT_ID missing in backend/.env.")
    token = ensure_valid_token(force_refresh=force_refresh)
    return fyersModel.FyersModel(
        client_id=client_id,
        token=token,
        is_async=False,
        log_path="",
    )


def authenticate() -> str:
    """Run one-time interactive FYERS v3 browser login (valid for 15 days via refresh_token)."""
    client_id, secret_key, redirect_uri, _ = _get_credentials()
    if not client_id or not secret_key:
        raise RuntimeError(
            "Set FYERS_CLIENT_ID, FYERS_SECRET_KEY, and FYERS_REDIRECT_URI in backend/.env."
        )

    session = fyersModel.SessionModel(
        client_id=client_id,
        secret_key=secret_key,
        redirect_uri=redirect_uri,
        response_type="code",
        grant_type="authorization_code",
    )
    auth_url = session.generate_authcode()

    print("\n1. Opening FYERS login URL in your browser (or copy-paste it manually):")
    print(f"   {auth_url}\n")
    try:
        webbrowser.open(auth_url)
    except Exception:
        pass

    raw = input("2. After login, paste the FULL redirected URL (or auth_code) here: ")
    auth_code = _extract_auth_code(raw)
    if not auth_code:
        raise RuntimeError("Empty auth_code provided.")

    session.set_token(auth_code)
    resp = session.generate_token()
    if resp.get("s") != "ok" or not resp.get("access_token"):
        raise RuntimeError(f"FYERS token generation failed: {resp}")

    payload = _save_token_payload(
        access_token=resp["access_token"],
        refresh_token=resp.get("refresh_token", ""),
    )

    fyers = fyersModel.FyersModel(
        client_id=client_id,
        token=payload["access_token"],
        is_async=False,
        log_path="",
    )
    profile = fyers.get_profile()
    name = profile.get("data", {}).get("name", "Unknown")
    has_refresh = bool(payload.get("refresh_token"))
    print(
        f"[AUTH OK] Logged in as {name} | Saved to {TOKEN_FILE.name} "
        f"| refresh_token captured: {has_refresh}"
    )
    return payload["access_token"]


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg == "--check":
        tok = ensure_valid_token()
        print(f"[AUTH CHECK OK] Active token ready ({tok[:16]}...)")
    elif arg == "--refresh":
        tok = ensure_valid_token(force_refresh=True)
        print(f"[AUTH REFRESH OK] New token ready ({tok[:16]}...)")
    else:
        authenticate()


def main() -> None:
    parser = argparse.ArgumentParser(description="Download NSE historical candles to Parquet.")
    parser.add_argument("--limit", type=int, default=15, help="Number of F&O stocks to download (max 50).")
    parser.add_argument("--days", type=int, default=30, help="Lookback calendar days.")
    parser.add_argument(
        "--resolutions",
        nargs="+",
        default=["5", "60", "D"],
        choices=["5", "60", "D"],
        help="FYERS resolutions to fetch.",
    )
    args = parser.parse_args()

    selected = INDICES + NIFTY_FNO_UNIVERSE[: args.limit]
    download_dataset(selected, args.resolutions, args.days)


if __name__ == "__main__":
    main()
    