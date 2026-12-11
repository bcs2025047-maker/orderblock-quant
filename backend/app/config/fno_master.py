import csv
from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import requests

from app.config.universe import DATA_DIR

IST = timezone(timedelta(hours=5, minutes=30))

NSE_FO_CSV_URL = "https://public.fyers.in/sym_details/NSE_FO.csv"
NSE_CM_CSV_URL = "https://public.fyers.in/sym_details/NSE_CM.csv"
UNIVERSE_CACHE = DATA_DIR / "fno_universe.json"

TIER1_WS_LIMIT = 100

CORE_INDICES = [
    "NSE:NIFTY50-INDEX",
    "NSE:NIFTYBANK-INDEX",
    "NSE:FINNIFTY-INDEX",
]

# Priority heavyweights guaranteed a Tier-1 WebSocket slot first
PRIORITY_EQUITIES = [
    "NSE:RELIANCE-EQ", "NSE:HDFCBANK-EQ", "NSE:ICICIBANK-EQ", "NSE:INFY-EQ",
    "NSE:TCS-EQ", "NSE:BHARTIARTL-EQ", "NSE:SBIN-EQ", "NSE:LT-EQ",
    "NSE:AXISBANK-EQ", "NSE:KOTAKBANK-EQ", "NSE:ITC-EQ", "NSE:BAJFINANCE-EQ",
    "NSE:HINDUNILVR-EQ", "NSE:M&M-EQ", "NSE:MARUTI-EQ", "NSE:SUNPHARMA-EQ",
    "NSE:NTPC-EQ", "NSE:TATAMOTORS-EQ", "NSE:HCLTECH-EQ", "NSE:TITAN-EQ",
    "NSE:ADANIENT-EQ", "NSE:ADANIPORTS-EQ", "NSE:POWERGRID-EQ", "NSE:TATASTEEL-EQ",
    "NSE:ULTRACEMCO-EQ", "NSE:BAJAJFINSV-EQ", "NSE:ONGC-EQ", "NSE:COALINDIA-EQ",
    "NSE:TRENT-EQ", "NSE:BEL-EQ", "NSE:JSWSTEEL-EQ", "NSE:ASIANPAINT-EQ",
    "NSE:TECHM-EQ", "NSE:WIPRO-EQ", "NSE:HINDALCO-EQ", "NSE:GRASIM-EQ",
    "NSE:DRREDDY-EQ", "NSE:CIPLA-EQ", "NSE:EICHERMOT-EQ", "NSE:BAJAJ-AUTO-EQ",
    "NSE:APOLLOHOSP-EQ", "NSE:SBILIFE-EQ", "NSE:HDFCLIFE-EQ", "NSE:SHRIRAMFIN-EQ",
    "NSE:INDUSINDBK-EQ", "NSE:BPCL-EQ", "NSE:NESTLEIND-EQ", "NSE:HEROMOTOCO-EQ",
    "NSE:HAL-EQ", "NSE:DLF-EQ", "NSE:VBL-EQ", "NSE:ZOMATO-EQ",
    "NSE:JIOFIN-EQ", "NSE:CHOLAFIN-EQ", "NSE:BANKBARODA-EQ", "NSE:PNB-EQ",
    "NSE:PFC-EQ", "NSE:RECLTD-EQ", "NSE:SIEMENS-EQ", "NSE:ABB-EQ",
    "NSE:DIVISLAB-EQ", "NSE:LUPIN-EQ", "NSE:INDIGO-EQ", "NSE:VEDL-EQ",
    "NSE:GAIL-EQ", "NSE:IOC-EQ", "NSE:BHEL-EQ", "NSE:CANBK-EQ",
    "NSE:TVSMOTOR-EQ", "NSE:PIDILITIND-EQ", "NSE:HAVELLS-EQ", "NSE:GODREJCP-EQ",
    "NSE:AMBUJACEM-EQ", "NSE:DABUR-EQ", "NSE:DMART-EQ", "NSE:NAUKRI-EQ",
    "NSE:CGPOWER-EQ", "NSE:CUMMINSIND-EQ", "NSE:PERSISTENT-EQ", "NSE:COFORGE-EQ",
    "NSE:DIXON-EQ", "NSE:POLYCAB-EQ", "NSE:MAXHEALTH-EQ", "NSE:FORTIS-EQ",
    "NSE:INDHOTEL-EQ", "NSE:AUROPHARMA-EQ", "NSE:MUTHOOTFIN-EQ", "NSE:SBICARD-EQ",
    "NSE:IDFCFIRSTB-EQ", "NSE:FEDERALBNK-EQ", "NSE:AUBANK-EQ", "NSE:ASHOKLEY-EQ",
    "NSE:LTIM-EQ", "NSE:MOTHERSON-EQ", "NSE:INDUSTOWER-EQ", "NSE:JINDALSTEL-EQ",
    "NSE:TATAPOWER-EQ",
]


def refresh_fno_universe() -> dict:
    """
    Download FYERS public NSE_FO + NSE_CM symbol masters and build the exact
    live NSE F&O equity universe + F&O lot sizes, split into Tier-1 (WS) & Tier-2 (Poller).
    """
    fo_resp = requests.get(NSE_FO_CSV_URL, timeout=30)
    fo_resp.raise_for_status()
    cm_resp = requests.get(NSE_CM_CSV_URL, timeout=30)
    cm_resp.raise_for_status()

    # 1. Extract every active equity-futures underlying and its lot size from NSE_FO.csv
    fo_lot_sizes: dict[str, int] = {}
    for row in csv.reader(io.StringIO(fo_resp.text)):
        if len(row) < 14:
            continue
        ticker = row[9].strip()
        if not (ticker.startswith("NSE:") and ticker.endswith("FUT")):
            continue
        underlying = row[13].strip().upper()
        if not underlying:
            continue
        try:
            lot = max(1, int(float(row[3])))
        except (ValueError, TypeError):
            lot = 1
        fo_lot_sizes.setdefault(underlying, lot)

    # 2. Map each F&O underlying to its exact NSE cash -EQ symbol from NSE_CM.csv
    cm_eq_map: dict[str, str] = {}
    for row in csv.reader(io.StringIO(cm_resp.text)):
        if len(row) < 14:
            continue
        ticker = row[9].strip()
        if not (ticker.startswith("NSE:") and ticker.endswith("-EQ")):
            continue
        underlying = row[13].strip().upper()
        if underlying in fo_lot_sizes:
            cm_eq_map[underlying] = ticker

    active_eq_set = set(cm_eq_map.values())
    lot_by_ticker = {cm_eq_map[u]: fo_lot_sizes[u] for u in cm_eq_map}

    # 3. Order: Core Indices -> Priority Liquid Heavyweights -> Remaining F&O alphabetically
    ordered: list[str] = list(CORE_INDICES)
    seen = set(ordered)

    for sym in PRIORITY_EQUITIES:
        if sym in active_eq_set and sym not in seen:
            ordered.append(sym)
            seen.add(sym)

    for sym in sorted(active_eq_set):
        if sym not in seen:
            ordered.append(sym)
            seen.add(sym)

    tier1_ws = ordered[:TIER1_WS_LIMIT]
    tier2_poll = ordered[TIER1_WS_LIMIT:]

    payload = {
        "updated_at": datetime.now(IST).isoformat(),
        "total_symbols": len(ordered),
        "tier1_ws_count": len(tier1_ws),
        "tier2_poll_count": len(tier2_poll),
        "symbols": ordered,
        "tier1_ws": tier1_ws,
        "tier2_poll": tier2_poll,
        "lot_sizes": lot_by_ticker,
    }

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    UNIVERSE_CACHE.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def load_fno_universe(auto_refresh: bool = True) -> dict:
    if UNIVERSE_CACHE.exists():
        try:
            data = json.loads(UNIVERSE_CACHE.read_text(encoding="utf-8"))
            if data.get("symbols") and len(data["symbols"]) >= 100:
                return data
        except Exception:
            pass
    if auto_refresh:
        return refresh_fno_universe()
    raise RuntimeError("fno_universe.json missing. Run `python -m app.config.fno_master`.")


if __name__ == "__main__":
    info = refresh_fno_universe()
    print(
        f"[FNO MASTER OK] Total: {info['total_symbols']} symbols "
        f"| Tier-1 WebSocket: {info['tier1_ws_count']} "
        f"| Tier-2 Quotes Poller: {info['tier2_poll_count']} "
        f"| Saved to {UNIVERSE_CACHE}"
    )