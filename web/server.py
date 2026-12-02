import asyncio
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from pathlib import Path

from market import get_market_overview, get_watchlist_quotes, get_stock_detail
from radar import get_recent_news, get_watchlist, add_watchlist, remove_watchlist, fetch_stock_news
from brain import chat_with_remi, analyze_stock_briefing

app = FastAPI(title="REMI Financial Terminal")
WEB_DIR = Path(__file__).parent

app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")

class ChatReq(BaseModel):
    message: str

class WatchlistReq(BaseModel):
    symbol: str

@app.get("/", response_class=HTMLResponse)
async def serve_dashboard():
    return (WEB_DIR / "index.html").read_text(encoding="utf-8")

@app.get("/api/dashboard")
async def dashboard_data():
    news = get_recent_news(20)
    watchlist_syms = get_watchlist()
    quotes, market = await asyncio.gather(
        asyncio.to_thread(get_watchlist_quotes, watchlist_syms),
        asyncio.to_thread(get_market_overview)
    )
    return {
        "market": market,
        "watchlist": quotes,
        "news": news
    }

@app.get("/api/stock/{symbol}")
async def inspect_stock(symbol: str):
    detail, news_list = await asyncio.gather(
        asyncio.to_thread(get_stock_detail, symbol),
        asyncio.to_thread(fetch_stock_news, symbol, 4)
    )
    if not detail:
        return {"briefing": f"Gagal mengambil data pasar untuk {symbol.upper()}.", "model": "Error"}

    briefing, model_used = await asyncio.to_thread(analyze_stock_briefing, detail, news_list)
    return {"briefing": briefing, "model": model_used}

@app.post("/api/watchlist/add")
async def api_add_watch(req: WatchlistReq):
    add_watchlist(req.symbol)
    return {"status": "ok"}

@app.post("/api/watchlist/remove")
async def api_remove_watch(req: WatchlistReq):
    remove_watchlist(req.symbol)
    return {"status": "ok"}

@app.post("/api/chat")
async def api_chat(req: ChatReq):
    recent = get_recent_news(5)
    context = "\n".join([
        f"- [{n['published_wib']}] {n['title']}: {n['summary_points']}"
        for n in recent
    ])
    reply, model_used = await asyncio.to_thread(chat_with_remi, req.message, context)
    return {"reply": reply, "model": model_used}
