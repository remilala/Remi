import asyncio
import os
import secrets
import time
from collections import defaultdict, deque
from urllib.parse import unquote
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
load_dotenv()

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from market import (get_market_overview, get_watchlist_quotes, get_stock_detail,
                    normalize_symbol)
from radar import (init_db, get_recent_news, search_news, SOURCE_STATUS, get_watchlist, add_watchlist,
                   remove_watchlist, fetch_stock_news)
from brain import chat_with_remi, analyze_stock_briefing
from feedback import save_feedback, list_feedback, to_markdown, KINDS

# Hanya folder static yang dipublikasikan (sebelumnya server.py ikut bisa diunduh)
STATIC_DIR = Path(__file__).parent / "static"
PASSWORD = os.getenv("REMI_PASSWORD", "").strip()
MAX_WATCHLIST = 30
AI_LIMIT_PER_MINUTE = 10          # per pengguna
MAX_WRONG_PASSWORD = 5            # per pengguna, per 5 menit
ON_RAILWAY = any(key.startswith("RAILWAY_") for key in os.environ)
_hits = defaultdict(deque)
_wrong = defaultdict(deque)
_fb_hits = defaultdict(deque)
FEEDBACK_LIMIT = 3                # per pengguna, per 10 menit


@asynccontextmanager
async def lifespan(_app):
    init_db()
    yield


app = FastAPI(title="REMI Financial Terminal", lifespan=lifespan, docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def client_ip(request: Request) -> str:
    # Di Railway semua request lewat proxy; IP asli pengguna ada di X-Real-IP.
    # Tanpa ini, semua teman berbagi satu jatah batas yang sama.
    if ON_RAILWAY and request.headers.get("x-real-ip"):
        return request.headers["x-real-ip"]
    return request.client.host if request.client else "?"


def _recent(queue: deque, window: int) -> deque:
    now = time.monotonic()
    while queue and now - queue[0] > window:
        queue.popleft()
    return queue


def require_password(request: Request):
    """Hanya fitur analis AI yang dikunci. Tanpa REMI_PASSWORD, analis terbuka."""
    if not PASSWORD:
        return
    wrong = _recent(_wrong[client_ip(request)], 300)
    if len(wrong) >= MAX_WRONG_PASSWORD:
        raise HTTPException(429, "Terlalu banyak password salah. Coba lagi 5 menit.")
    given = unquote(request.headers.get("x-remi-password", ""))
    if not secrets.compare_digest(given.encode(), PASSWORD.encode()):
        wrong.append(time.monotonic())
        raise HTTPException(401, "Password salah.")


def rate_limit(request: Request):
    """Lindungi kuota API AI dari spam."""
    queue = _recent(_hits[client_ip(request)], 60)
    if len(queue) >= AI_LIMIT_PER_MINUTE:
        raise HTTPException(429, "Terlalu banyak permintaan, tunggu sebentar.")
    queue.append(time.monotonic())


class ChatReq(BaseModel):
    message: str = Field(min_length=1, max_length=1000)


class FeedbackReq(BaseModel):
    kind: str = Field(default="saran", max_length=20)
    message: str = Field(min_length=5, max_length=1000)
    contact: str = Field(default="", max_length=100)
    website: str = Field(default="", max_length=200)   # kolom jebakan untuk bot; manusia tidak melihatnya


class WatchlistReq(BaseModel):
    symbol: str = Field(min_length=1, max_length=12)


@app.get("/")
async def serve_dashboard():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/dashboard")
async def dashboard_data():
    symbols = await asyncio.to_thread(get_watchlist)
    quotes, market = await asyncio.gather(
        asyncio.to_thread(get_watchlist_quotes, symbols),
        asyncio.to_thread(get_market_overview),
    )
    return {"market": market, "watchlist": quotes, "locked": bool(PASSWORD)}


@app.get("/api/news")
async def news_data(region: str = "ALL", sentiment: str = "ALL", topic: str = "ALL",
                    sector: str = "ALL", q: str = "", limit: int = 40):
    return await asyncio.to_thread(
        search_news, region, sentiment, topic, sector, q[:100], max(1, min(limit, 400)))


@app.get("/api/sources")
async def source_status():
    return {"sources": list(SOURCE_STATUS.values())}


@app.post("/api/feedback")
async def api_feedback(req: FeedbackReq, request: Request):
    if req.website:                       # bot: pura-pura berhasil
        return {"status": "ok"}
    queue = _recent(_fb_hits[client_ip(request)], 600)
    if len(queue) >= FEEDBACK_LIMIT:
        raise HTTPException(429, "Masukan terkirim terlalu sering, coba lagi sebentar lagi.")
    queue.append(time.monotonic())
    await asyncio.to_thread(save_feedback, req.kind, req.message, req.contact)
    return {"status": "ok"}


@app.get("/api/feedback")
async def read_feedback(request: Request, format: str = "json"):
    """Hanya pemilik: wajib REMI_PASSWORD terpasang dan dikirim lewat header X-Remi-Password."""
    if not PASSWORD:
        raise HTTPException(403, "Atur REMI_PASSWORD dulu untuk membaca masukan.")
    require_password(request)
    rows = await asyncio.to_thread(list_feedback)
    if format == "md":
        return PlainTextResponse(to_markdown(rows))
    return {"items": rows}


@app.post("/api/unlock")
async def api_unlock(request: Request):
    require_password(request)
    return {"status": "ok"}


@app.get("/api/stock/{symbol}")
async def inspect_stock(symbol: str, request: Request):
    require_password(request)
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
              "nasdaq": "Nasdaq", "gold": "Emas COMEX (USD)", "btc": "Bitcoin (USD)"}
    return "\n".join(
        f"- {label}: {data[key]['price']:,.2f} ({data[key]['pct']:+}%, data {data[key]['market_date']})"
        for key, label in labels.items() if key in data
    )


@app.post("/api/chat")
async def api_chat(req: ChatReq, request: Request):
    require_password(request)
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
