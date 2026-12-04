import time
import requests
from urllib.parse import urlunparse
from datetime import datetime
import pytz

WIB = pytz.timezone("Asia/Jakarta")
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    )
}

_CACHE = {}

def resolve_yahoo_ticker(raw_symbol: str) -> tuple[str, str, str]:
    clean = raw_symbol.upper().strip()
    if clean.endswith(".US"):
        base = clean[:-3]
        return f"{base}.US", base, "USD"
    base = clean.replace(".JK", "")
    return base, f"{base}.JK", "IDR"

def fetch_yahoo_chart(yahoo_symbol: str):
    now = time.time()
    if yahoo_symbol in _CACHE and (now - _CACHE[yahoo_symbol]["ts"] < 30):
        return _CACHE[yahoo_symbol]["data"]

    try:
        host = "".join(["query1.", "finance.", "yahoo.", "com"])
        url = urlunparse(("https", host, f"/v8/finance/chart/{yahoo_symbol}", "", "", ""))
        resp = requests.get(url, params={"interval": "1d", "range": "5d"}, headers=HEADERS, timeout=8)
        resp.raise_for_status()
        payload = resp.json()

        res_data = payload["chart"]["result"][0]
        meta = res_data["meta"]
        quote = res_data["indicators"]["quote"][0]
        price = float(meta["regularMarketPrice"])

        closes = [round(float(c), 2) for c in quote.get("close", []) if c is not None]
        highs = [h for h in quote.get("high", []) if h is not None]
        lows = [l for l in quote.get("low", []) if l is not None]

        if len(closes) >= 2:
            prev = closes[-2] if abs(closes[-1] - price) < 0.01 else closes[-1]
        else:
            prev = float(meta.get("previousClose") or meta.get("chartPreviousClose") or price)

        change = price - prev
        pct = (change / prev * 100) if prev else 0.0

        first_close = closes[0] if closes else prev
        pct_5d = ((price - first_close) / first_close * 100) if first_close else 0.0

        spark = closes if len(closes) >= 2 else [prev, round(price, 2)]

        data = {
            "price": round(price, 2),
            "change": round(change, 2),
            "pct": round(pct, 2),
            "high_5d": round(max(highs), 2) if highs else round(price, 2),
            "low_5d": round(min(lows), 2) if lows else round(price, 2),
            "pct_5d": round(pct_5d, 2),
            "sparkline": spark
        }
        _CACHE[yahoo_symbol] = {"ts": now, "data": data}
        return data
    except Exception as e:
        print(f"[Market Fetch Error {yahoo_symbol}] {e}")
        return None

def get_market_overview():
    result = {}
    tickers = [
        ("sp500", "^GSPC"),
        ("ihsg", "^JKSE"),
        ("usdidr", "IDR=X"),
        ("gold", "GC=F"),
        ("nasdaq", "^IXIC")
    ]
    for key, sym in tickers:
        data = fetch_yahoo_chart(sym)
        if data:
            result[key] = data
    result["updated_at"] = datetime.now(WIB).strftime("%H:%M:%S WIB")
    return result

def get_watchlist_quotes(symbols: list):
    quotes = []
    for sym in symbols:
        disp_sym, yf_sym, curr = resolve_yahoo_ticker(sym)
        data = fetch_yahoo_chart(yf_sym)
        if data:
            quotes.append({
                "symbol": disp_sym,
                "currency": curr,
                "price": data["price"],
                "pct": data["pct"],
                "sparkline": data.get("sparkline", [])
            })
    return quotes

def get_stock_detail(symbol: str):
    disp_sym, yf_sym, curr = resolve_yahoo_ticker(symbol)
    data = fetch_yahoo_chart(yf_sym)
    if data:
        data["symbol"] = disp_sym
        data["currency"] = curr
    return data
