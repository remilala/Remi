import asyncio
import base64
import os
import secrets
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
load_dotenv()

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from market import (get_market_overview, get_watchlist_quotes, get_stock_detail,
                    normalize_symbol)
from radar import (init_db, get_recent_news, get_watchlist, add_watchlist,
                   remove_watchlist, fetch_stock_news)
from brain import chat_with_remi, analyze_stock_briefing

# Hanya folder static yang dipublikasikan (sebelumnya server.py ikut bisa diunduh)
STATIC_DIR = Path(__file__).parent / "static"
PASSWORD = os.getenv("REMI_PASSWORD", "").strip()
MAX_WATCHLIST = 30
AI_LIMIT_PER_MINUTE = 10
_hits = defaultdict(deque)


@asynccontextmanager
async def lifespan(_app):
    init_db()
    yield


app = FastAPI(title="REMI Financial Terminal", lifespan=lifespan, docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def _authorized(header: str) -> bool:
    try:
        scheme, encoded = header.split(" ", 1)
        password = base64.b64decode(encoded).decode().split(":", 1)[1]
    except Exception:
        return False
    return scheme.lower() == "basic" and secrets.compare_digest(password.encode(), PASSWORD.encode())


@app.middleware("http")
async def password_gate(request: Request, call_next):
    if PASSWORD and not _authorized(request.headers.get("authorization", "")):
        return Response(status_code=401, headers={"WWW-Authenticate": 'Basic realm="REMI"'})
    return await call_next(request)


def rate_limit(request: Request):
    """Lindungi kuota API AI dari spam."""
    queue = _hits[request.client.host if request.client else "?"]
    now = time.monotonic()
    while queue and now - queue[0] > 60:
        queue.popleft()
    if len(queue) >= AI_LIMIT_PER_MINUTE:
        raise HTTPException(429, "Terlalu banyak permintaan, tunggu sebentar.")
    queue.append(now)


class ChatReq(BaseModel):
    message: str = Field(min_length=1, max_length=1000)


class WatchlistReq(BaseModel):
    symbol: str = Field(min_length=1, max_length=12)


@app.get("/")
async def serve_dashboard():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/dashboard")
async def dashboard_data():
    news, symbols = await asyncio.gather(
        asyncio.to_thread(get_recent_news, 60),
        asyncio.to_thread(get_watchlist),
    )
    quotes, market = await asyncio.gather(
        asyncio.to_thread(get_watchlist_quotes, symbols),
        asyncio.to_thread(get_market_overview),
    )
    return {"market": market, "watchlist": quotes, "news": news}


@app.get("/api/stock/{symbol}")
async def inspect_stock(symbol: str, request: Request):
    clean = normalize_symbol(symbol)
    if not clean:
        raise HTTPException(400, "Kode saham tidak valid.")
    rate_limit(request)
    detail, headlines = await asyncio.gather(
        asyncio.to_thread(get_stock_detail, clean),
        asyncio.to_thread(fetch_stock_news, clean, 4),
    )
    if not detail:
        raise HTTPException(404, f"Data pasar {clean} tidak tersedia.")
    briefing, model = await asyncio.to_thread(analyze_stock_briefing, detail, headlines)
    return {"briefing": briefing, "model": model, "quote": detail}


@app.post("/api/watchlist/add")
async def api_add_watch(req: WatchlistReq):
    clean = normalize_symbol(req.symbol)
    if not clean:
        raise HTTPException(400, "Format salah. Contoh: BBCA atau NVDA.US")
    current = await asyncio.to_thread(get_watchlist)
    if clean not in current and len(current) >= MAX_WATCHLIST:
        raise HTTPException(400, f"Watchlist maksimal {MAX_WATCHLIST} emiten.")
    if not await asyncio.to_thread(get_stock_detail, clean):
        raise HTTPException(404, f"{clean} tidak ditemukan. Saham US pakai akhiran .US")
    await asyncio.to_thread(add_watchlist, clean)
    return {"status": "ok", "symbol": clean}


@app.post("/api/watchlist/remove")
async def api_remove_watch(req: WatchlistReq):
    await asyncio.to_thread(remove_watchlist, req.symbol)
    return {"status": "ok"}


def _market_context() -> str:
    data = get_market_overview()
    labels = {"ihsg": "IHSG", "usdidr": "USD/IDR", "sp500": "S&P 500",
              "nasdaq": "Nasdaq", "gold": "Emas COMEX (USD)"}
    return "\n".join(
        f"- {label}: {data[key]['price']:,.2f} ({data[key]['pct']:+}%, data {data[key]['market_date']})"
        for key, label in labels.items() if key in data
    )


@app.post("/api/chat")
async def api_chat(req: ChatReq, request: Request):
    rate_limit(request)
    recent, market = await asyncio.gather(
        asyncio.to_thread(get_recent_news, 10),
        asyncio.to_thread(_market_context),
    )
    context = "\n".join(
        f"- [{n['published_wib']}] {n['title']} ({n['sentiment']}): {n['summary_points']}"
        for n in recent
    )
    reply, model = await asyncio.to_thread(chat_with_remi, req.message, context, market)
    return {"reply": reply, "model": model}
