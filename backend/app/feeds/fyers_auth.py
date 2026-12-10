import json
import os
import webbrowser
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from dotenv import load_dotenv
from fyers_apiv3 import fyersModel

load_dotenv()

TOKEN_FILE = Path(__file__).resolve().parents[2] / "token.json"


def generate_access_token() -> str:
    client_id = os.environ["FYERS_CLIENT_ID"]
    secret_key = os.environ["FYERS_SECRET_KEY"]
    redirect_uri = os.environ["FYERS_REDIRECT_URI"]

    session = fyersModel.SessionModel(
        client_id=client_id,
        secret_key=secret_key,
        redirect_uri=redirect_uri,
        response_type="code",
        grant_type="authorization_code",
    )

    auth_url = session.generate_authcode()
    print(f"\nOpening FYERS login URL:\n{auth_url}\n")
    webbrowser.open(auth_url)

    redirected_url = input(
        "After logging in, paste the full redirected browser URL here:\n> "
    ).strip()

    parsed = urlparse(redirected_url)
    auth_code_list = parse_qs(parsed.query).get("auth_code")
    if not auth_code_list:
        raise ValueError("Could not find 'auth_code' in the pasted URL.")

    session.set_token(auth_code_list[0])
    response = session.generate_token()

    if response.get("s") != "ok":
        raise RuntimeError(f"Token generation failed: {response}")

    access_token = response["access_token"]
    payload = {
        "date": datetime.now().strftime("%Y-%m-%d"),
        "client_id": client_id,
        "access_token": access_token,
    }
    TOKEN_FILE.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"\nToken saved to {TOKEN_FILE}")
    return access_token


def load_access_token() -> tuple[str, str]:
    if not TOKEN_FILE.exists():
        raise FileNotFoundError("token.json not found. Run fyers_auth.py first.")
    data = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
    return data["client_id"], data["access_token"]


if __name__ == "__main__":
    token = generate_access_token()
    client_id = os.environ["FYERS_CLIENT_ID"]
    fyers = fyersModel.FyersModel(
        client_id=client_id, token=token, is_async=False, log_path=""
    )
    profile = fyers.get_profile()
    print("Connected Profile:", profile.get("data", {}).get("name"), "| Status:", profile.get("s"))