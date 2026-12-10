from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = BACKEND_DIR / "data" / "candles"

# Top 50 high-liquidity NSE F&O stocks (FYERS Spot format)
NIFTY_FNO_UNIVERSE: list[str] = [
    "NSE:RELIANCE-EQ",
    "NSE:HDFCBANK-EQ",
    "NSE:ICICIBANK-EQ",
    "NSE:SBIN-EQ",
    "NSE:INFY-EQ",
    "NSE:TCS-EQ",
    "NSE:BHARTIARTL-EQ",
    "NSE:LT-EQ",
    "NSE:ITC-EQ",
    "NSE:AXISBANK-EQ",
    "NSE:KOTAKBANK-EQ",
    "NSE:BAJFINANCE-EQ",
    "NSE:MARUTI-EQ",
    "NSE:M&M-EQ",
    "NSE:SUNPHARMA-EQ",
    "NSE:TITAN-EQ",
    "NSE:TATAMOTORS-EQ",
    "NSE:TATASTEEL-EQ",
    "NSE:NTPC-EQ",
    "NSE:POWERGRID-EQ",
    "NSE:ADANIENT-EQ",
    "NSE:ADANIPORTS-EQ",
    "NSE:HINDALCO-EQ",
    "NSE:JSWSTEEL-EQ",
    "NSE:TRENT-EQ",
    "NSE:BEL-EQ",
    "NSE:HAL-EQ",
    "NSE:DLF-EQ",
    "NSE:INDUSINDBK-EQ",
    "NSE:BANKBARODA-EQ",
    "NSE:PNB-EQ",
    "NSE:CANBK-EQ",
    "NSE:PFC-EQ",
    "NSE:RECLTD-EQ",
    "NSE:BHEL-EQ",
    "NSE:COALINDIA-EQ",
    "NSE:ONGC-EQ",
    "NSE:BPCL-EQ",
    "NSE:WIPRO-EQ",
    "NSE:HCLTECH-EQ",
    "NSE:TECHM-EQ",
    "NSE:DRREDDY-EQ",
    "NSE:CIPLA-EQ",
    "NSE:APOLLOHOSP-EQ",
    "NSE:ULTRACEMCO-EQ",
    "NSE:GRASIM-EQ",
    "NSE:ASIANPAINT-EQ",
    "NSE:BAJAJ-AUTO-EQ",
    "NSE:EICHERMOT-EQ",
    "NSE:HEROMOTOCO-EQ",
]

INDICES: list[str] = [
    "NSE:NIFTY50-INDEX",
    "NSE:NIFTYBANK-INDEX",
]


def safe_symbol_filename(symbol: str) -> str:
    """Convert 'NSE:M&M-EQ' -> 'NSE_M_M-EQ' for safe Windows filenames."""
    return symbol.replace(":", "_").replace("&", "_")