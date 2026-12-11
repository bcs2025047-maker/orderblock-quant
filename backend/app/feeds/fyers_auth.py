from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys
from urllib.parse import parse_qs, urlparse
import webbrowser

from dotenv import load_dotenv
from fyers_apiv3 import fyersModel
from sqlalchemy import text

BACKEND_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = BACKEND_DIR / ".env"
TOKEN_FILE = BACKEND_DIR / "token.json"
IST = timezone(timedelta(hours=5, minutes=30))

load_dotenv(ENV_FILE)


def _get_credentials() -> tuple[str, str, str]:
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
    return client_id, secret_key, redirect_uri


def _last_630am_ist(now: datetime) -> datetime:
    """FYERS daily access tokens expire every morning at 06:30 AM IST."""
    reset = now.replace(hour=6, minute=30, second=0, microsecond=0)
    return reset if now >= reset else reset - timedelta(days=1)


def _extract_auth_code(raw_input: str) -> str:
    text_in = raw_input.strip()
    if "auth_code=" in text_in:
        parsed = urlparse(text_in)
        code = parse_qs(parsed.query).get("auth_code", [""])[0]
        if code:
            return code.strip()
    return text_in


def _db_save_token(access_token: str, updated_at: str) -> None:
    """Persist token to SQLAlchemy DB (Neon PostgreSQL in prod, SQLite locally)."""
    try:
        from app.journal.database import SessionLocal

        with SessionLocal() as db:
            db.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS fyers_tokens (
                        id INTEGER PRIMARY KEY,
                        access_token TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    )
                    """
                )
            )
            db.execute(text("DELETE FROM fyers_tokens WHERE id = 1"))
            db.execute(
                text(
                    "INSERT INTO fyers_tokens (id, access_token, updated_at) "
                    "VALUES (1, :tok, :ts)"
                ),
                {"tok": access_token, "ts": updated_at},
            )
            db.commit()
    except Exception as exc:
        print(f"[AUTH DB WARN] Could not save token to DB: {exc}")


def _db_load_token() -> dict | None:
    try:
        from app.journal.database import SessionLocal

        with SessionLocal() as db:
            row = db.execute(
                text("SELECT access_token, updated_at FROM fyers_tokens WHERE id = 1")
            ).fetchone()
            if row and row[0] and row[1]:
                return {"access_token": row[0], "updated_at": row[1]}
    except Exception:
        return None
    return None


def _read_stored_token() -> dict | None:
    # Prefer DB (survives Render restarts), fallback to local token.json
    db_tok = _db_load_token()
    if db_tok:
        return db_tok
    if TOKEN_FILE.exists():
        try:
            data = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
            if data.get("access_token") and data.get("updated_at"):
                return data
        except Exception:
            return None
    return None


def _build_session() -> fyersModel.SessionModel:
    client_id, secret_key, redirect_uri = _get_credentials()
    if not client_id or not secret_key:
        raise RuntimeError(
            "Set FYERS_CLIENT_ID, FYERS_SECRET_KEY, and FYERS_REDIRECT_URI in environment."
        )
    return fyersModel.SessionModel(
        client_id=client_id,
        secret_key=secret_key,
        redirect_uri=redirect_uri,
        response_type="code",
        grant_type="authorization_code",
    )


def get_auth_url() -> str:
    """Return the FYERS v3 OAuth login URL for browser or 1-click UI login."""
    return _build_session().generate_authcode()


def exchange_auth_code(raw_code_or_url: str) -> dict:
    """Exchange a FYERS auth_code for today's access_token and persist to DB + token.json."""
    auth_code = _extract_auth_code(raw_code_or_url)
    if not auth_code:
        raise RuntimeError("Empty auth_code provided.")

    session = _build_session()
    session.set_token(auth_code)
    resp = session.generate_token()
    if resp.get("s") != "ok" or not resp.get("access_token"):
        raise RuntimeError(f"FYERS token generation failed: {resp}")

    now = datetime.now(IST)
    updated_iso = now.isoformat()
    payload = {
        "access_token": resp["access_token"],
        "updated_at": updated_iso,
        "date": now.strftime("%Y-%m-%d"),
    }

    _db_save_token(payload["access_token"], updated_iso)
    try:
        TOKEN_FILE.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    except Exception:
        pass
    return payload


def is_token_valid_today() -> bool:
    data = _read_stored_token()
    if not data:
        return False
    try:
        updated_at = datetime.fromisoformat(data["updated_at"])
        if updated_at.tzinfo is None:
            updated_at = updated_at.replace(tzinfo=IST)
        return updated_at >= _last_630am_ist(datetime.now(IST))
    except Exception:
        return False


def ensure_valid_token() -> str:
    """Return today's valid FYERS access_token or raise a clear daily-login prompt."""
    if not is_token_valid_today():
        raise RuntimeError(
            "FYERS token expired (daily 06:30 AM IST SEBI reset). "
            "Re-authenticate via CONNECT FYERS or `python -m app.feeds.fyers_auth`."
        )
    data = _read_stored_token()
    assert data is not None
    return data["access_token"]


def load_access_token() -> tuple[str, str]:
    client_id, _, _ = _get_credentials()
    if not client_id:
        raise RuntimeError("FYERS_CLIENT_ID missing in environment.")
    return client_id, ensure_valid_token()


def get_fyers_client() -> fyersModel.FyersModel:
    client_id, token = load_access_token()
    return fyersModel.FyersModel(
        client_id=client_id,
        token=token,
        is_async=False,
        log_path="",
    )


def authenticate() -> str:
    """Interactive CLI login fallback."""
    auth_url = get_auth_url()
    print("\n1. Opening FYERS login URL in your browser (or copy-paste it manually):")
    print(f"   {auth_url}\n")
    try:
        webbrowser.open(auth_url)
    except Exception:
        pass

    raw = input("2. After login, paste the FULL redirected URL (or auth_code) here: ")
    payload = exchange_auth_code(raw)
    profile = get_fyers_client().get_profile()
    name = profile.get("data", {}).get("name", "Unknown")
    print(f"[AUTH OK] Logged in as {name} | Saved to DB & {TOKEN_FILE.name}")
    return payload["access_token"]


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--check":
        tok = ensure_valid_token()
        print(f"[AUTH CHECK OK] Active token valid for today ({tok[:16]}...)")
    else:
        authenticate()