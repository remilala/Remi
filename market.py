import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import quote
from zoneinfo import ZoneInfo

import requests

WIB = ZoneInfo("Asia/Jakarta")
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    )
}
CACHE_TTL = 30
_CACHE = {}

# BBCA, BBCA.JK, NVDA.US, BRK.B.US
SYMBOL_PATTERN = re.compile(r"^[A-Z0-9]{1,6}(?:\.JK|(?:[.-][A-Z])?\.US)?$")

OVERVIEW_TICKERS = {
    "ihsg": "^JKSE",
    "usdidr": "IDR=X",
    "sp500": "^GSPC",   # indeks S&P 500 asli (ES=F adalah kontrak futures)
    "nasdaq": "^IXIC",
    "gold": "GC=F",
    "btc": "BTC-USD",   # cadangan; harga live BTC diambil browser dari Coinbase
}


def normalize_symbol(raw: str):
    """Kembalikan simbol baku (BBCA / NVDA.US) atau None jika tidak valid."""
    clean = (raw or "").upper().strip()
    if not SYMBOL_PATTERN.match(clean):
        return None
    return clean.removesuffix(".JK")


def resolve_yahoo_ticker(symbol: str) -> tuple[str, str, str]:
    if symbol.endswith(".US"):
        return symbol, symbol[:-3].replace(".", "-"), "USD"
    return symbol, f"{symbol}.JK", "IDR"


def parse_chart(payload: dict) -> dict:
    result = payload["chart"]["result"][0]
    meta = result["meta"]
    quote_data = result["indicators"]["quote"][0]
    price = float(meta["regularMarketPrice"])
    offset = int(meta.get("gmtoffset") or 0)

    def local_date(ts):
        return datetime.fromtimestamp(ts + offset, tz=timezone.utc).date()

    stamps = result.get("timestamp") or []
    market_ts = meta.get("regularMarketTime") or (stamps[-1] if stamps else time.time())
    market_date = local_date(market_ts)

    # Satu bar per tanggal (Yahoo kadang mengirim bar ganda untuk hari berjalan)
    bars = {}
    for ts, close, high, low in zip(stamps, quote_data.get("close", []),
                                    quote_data.get("high", []), quote_data.get("low", [])):
        if close is not None:
            bars[local_date(ts)] = (float(close), float(high or close), float(low or close))

    past = [bars[d][0] for d in sorted(bars) if d < market_date]
    prev = past[-1] if past else float(meta.get("previousClose")
                                       or meta.get("chartPreviousClose") or price)
    change = price - prev
    base_5d = past[-5] if len(past) >= 5 else (past[0] if past else prev)

    recent = [bars[d] for d in sorted(bars)][-5:]
    highs = [b[1] for b in recent] + [price]
    lows = [b[2] for b in recent] + [price]

    return {
        "price": round(price, 2),
        "change": round(change, 2),
        "pct": round(change / prev * 100, 2) if prev else 0.0,
        "high_5d": round(max(highs), 2),
        "low_5d": round(min(lows), 2),
        "pct_5d": round((price - base_5d) / base_5d * 100, 2) if base_5d else 0.0,
        "sparkline": [round(c, 2) for c in (past[-19:] + [price])],
        "market_date": market_date.isoformat(),
    }


def fetch_yahoo_chart(yahoo_symbol: str):
    """Data pasar dengan cache 30 detik; jika Yahoo gagal, pakai data terakhir."""
    now = time.time()
    cached = _CACHE.get(yahoo_symbol)
    if cached and now - cached["ts"] < CACHE_TTL:
        return dict(cached["data"]) if cached["data"] else None

    try:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(yahoo_symbol)}"
        resp = requests.get(url, params={"interval": "1d", "range": "1mo"},
                            headers=HEADERS, timeout=8)
        resp.raise_for_status()
        data = parse_chart(resp.json())
    except Exception as e:
        print(f"[Market Fetch Error {yahoo_symbol}] {e}")
        data = {**cached["data"], "stale": True} if cached and cached["data"] else None

    _CACHE[yahoo_symbol] = {"ts": now, "data": data}
    return dict(data) if data else None


def _fetch_many(symbols: list) -> list:
    if not symbols:
        return []
    with ThreadPoolExecutor(max_workers=8) as pool:
        return list(pool.map(fetch_yahoo_chart, symbols))


def get_market_overview():
    values = _fetch_many(list(OVERVIEW_TICKERS.values()))
    result = {key: data for key, data in zip(OVERVIEW_TICKERS, values) if data}
    result["updated_at"] = datetime.now(WIB).strftime("%H:%M:%S WIB")
    return result


def get_watchlist_quotes(symbols: list):
    resolved = [resolve_yahoo_ticker(s) for s in symbols]
    values = _fetch_many([r[1] for r in resolved])
    # Emiten yang gagal diambil tetap ditampilkan (price None) supaya bisa dihapus
    return [{
        "symbol": disp,
        "currency": curr,
        "price": data["price"] if data else None,
        "pct": data["pct"] if data else None,
        "sparkline": data["sparkline"] if data else [],
    } for (disp, _, curr), data in zip(resolved, values)]


def get_stock_detail(symbol: str):
    clean = normalize_symbol(symbol)
    if not clean:
        return None
    disp_sym, yf_sym, curr = resolve_yahoo_ticker(clean)
    data = fetch_yahoo_chart(yf_sym)
    if data:
        data["symbol"] = disp_sym
        data["currency"] = curr
    return data
