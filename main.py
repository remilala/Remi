import os
import asyncio
import uvicorn
import discord
from discord.ext import commands, tasks
from datetime import datetime, time
import pytz
from dotenv import load_dotenv

load_dotenv()

from radar import init_db, fetch_fresh_articles, save_important_news
from brain import analyze_news_batch
from market import get_market_overview
from web.server import app

WIB = pytz.timezone("Asia/Jakarta")
NYC = pytz.timezone("America/New_York")

raw_channel = os.getenv("DISCORD_CHANNEL_ID", "").strip()
CHANNEL_ID = int(raw_channel) if raw_channel.isdigit() else 0
DISCORD_TOKEN = os.getenv("DISCORD_TOKEN", "").strip()

intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix="!", intents=intents)

async def publish_market_close(region: str):
    data = await asyncio.to_thread(get_market_overview)
    now_wib = datetime.now(WIB)
    date_tag = now_wib.strftime("%Y-%m-%d")
    time_wib = now_wib.strftime("%H:%M WIB")
    channel = bot.get_channel(CHANNEL_ID) if (DISCORD_TOKEN and CHANNEL_ID) else None

    if region == "ID":
        ihsg = data.get("ihsg")
        usdidr = data.get("usdidr")
        if not ihsg:
            return
        is_up = ihsg["pct"] >= 0
        status_txt = "MENGUAT (PLUS)" if is_up else "MELEMAH (MINUS)"
        sentimen = "Bullish" if is_up else "Bearish"
        kurs_txt = f"Rp {usdidr['price']:,.0f}" if usdidr else "-"

        title = f"[MARKET CLOSE ID] IHSG Ditutup {status_txt} {ihsg['pct']:+}% di Level {ihsg['price']:,.2f}"
        poin = [
            f"IHSG ditutup di {ihsg['price']:,.2f} ({ihsg['change']:+} poin / {ihsg['pct']:+}%)",
            f"Nilai tukar Rupiah berada di kisaran {kurs_txt} per Dolar AS"
        ]
        art = {
            "source": "IDX Close Recap",
            "region": "ID",
            "title": title,
            "link": f"#idx-close-{date_tag}",
            "published_wib": time_wib
        }
        analysis = {
            "judul_id": title,
            "poin": poin,
            "sentimen": sentimen,
            "sektor": "IHSG & Makro RI",
            "model_used": "Market Close Auto"
        }
        save_important_news(art, analysis)
        if channel:
            ikon = "🟢" if is_up else "🔴"
            await channel.send(f"{ikon} **{title}**\n• {poin[0]}\n• {poin[1]}")

    elif region == "GLOBAL":
        sp = data.get("sp500")
        nq = data.get("nasdaq")
        gold = data.get("gold")
        if not sp:
            return
        is_up = sp["pct"] >= 0
        status_txt = "HIJAU (PLUS)" if is_up else "MERAH (MINUS)"
        sentimen = "Bullish" if is_up else "Bearish"
        nq_txt = f"{nq['price']:,.2f} ({nq['pct']:+}%)" if nq else "-"
        gold_txt = f"${gold['price']:,.1f} ({gold['pct']:+}%)" if gold else "-"

        title = f"[MARKET CLOSE US] Wall Street Ditutup {status_txt} — S&P 500 {sp['pct']:+}%"
        poin = [
            f"S&P 500 ditutup di {sp['price']:,.2f} ({sp['pct']:+}%) | Nasdaq di {nq_txt}",
            f"Harga Emas Dunia (COMEX) berada di level {gold_txt}"
        ]
        art = {
            "source": "Wall Street Close",
            "region": "GLOBAL",
            "title": title,
            "link": f"#us-close-{date_tag}",
            "published_wib": time_wib
        }
        analysis = {
            "judul_id": title,
            "poin": poin,
            "sentimen": sentimen,
            "sektor": "Wall Street & Global",
            "model_used": "Market Close Auto"
        }
        save_important_news(art, analysis)
        if channel:
            ikon = "🟢" if is_up else "🔴"
            await channel.send(f"{ikon} **{title}**\n• {poin[0]}\n• {poin[1]}")

# 1. Jadwal Rekap Penutupan IHSG (16:15 WIB, Senin-Jumat)
@tasks.loop(time=time(hour=16, minute=15, tzinfo=WIB))
async def idx_close_loop():
    if datetime.now(WIB).weekday() < 5:
        await publish_market_close("ID")

# 2. Jadwal Rekap Penutupan Wall Street US (16:05 Waktu New York, Senin-Jumat)
@tasks.loop(time=time(hour=16, minute=5, tzinfo=NYC))
async def us_close_loop():
    if datetime.now(NYC).weekday() < 5:
        await publish_market_close("GLOBAL")

@bot.event
async def on_ready():
    print(f"[REMI DISCORD ONLINE] {bot.user}")

@bot.command(name="ihsg")
async def check_ihsg(ctx):
    data = await asyncio.to_thread(get_market_overview)
    ihsg = data.get("ihsg")
    usdidr = data.get("usdidr")
    if ihsg:
        ikon = "🟢" if ihsg["change"] >= 0 else "🔴"
        kurs_txt = f"Rp {usdidr['price']:,.0f}" if usdidr else "-"
        await ctx.send(f"{ikon} **IHSG Terkini:** `{ihsg['price']:,.2f}` (`{ihsg['pct']:+}%`) | **USD/IDR:** `{kurs_txt}`")
    else:
        await ctx.send("Gagal mengambil data pasar saat ini.")

async def background_news_radar():
    print("[REMI RADAR] Mode Kilat aktif...")
    first_run = True

    while True:
        try:
            if first_run:
                print("[REMI RADAR] Menyapu berita terbaru 2 jam terakhir...")
                articles = await asyncio.to_thread(fetch_fresh_articles, 120, True, 16)
                first_run = False
            else:
                articles = await asyncio.to_thread(fetch_fresh_articles, 20, False, 16)

            if articles:
                print(f"[REMI RADAR] Mengevaluasi {len(articles)} kandidat berita...")
                results = await asyncio.to_thread(analyze_news_batch, articles)
                channel = bot.get_channel(CHANNEL_ID) if (DISCORD_TOKEN and CHANNEL_ID) else None

                saved_count = 0
                for res in reversed(results):
                    if res.get("penting") and saved_count < 6:
                        idx = res.get("index", 0)
                        if idx < len(articles):
                            art = articles[idx]
                            if save_important_news(art, res):
                                saved_count += 1
                                print(f"[RADAR HIT] {art['title']} ({res.get('sentimen')})")

                                if channel:
                                    poin_text = "\n".join([f"• {p}" for p in res.get("poin", [])])
                                    msg = (
                                        f"**[REMI RADAR • {art['age_minutes']} mnt lalu]**\n"
                                        f"### {art['title']}\n"
                                        f"{poin_text}\n"
                                        f"**Sentimen:** `{res.get('sentimen')}` | **Sektor:** `{res.get('sektor')}`\n"
                                        f"<{art['link']}>"
                                    )
                                    await channel.send(msg)
        except Exception as e:
            print(f"[Radar Loop Error] {e}")

        await asyncio.sleep(60)

async def main():
    init_db()
    if not idx_close_loop.is_running():
        idx_close_loop.start()
    if not us_close_loop.is_running():
        us_close_loop.start()

    port = int(os.getenv("PORT", 8000))
    config = uvicorn.Config(app, host="0.0.0.0", port=port, log_level="info")
    server = uvicorn.Server(config)

    task_list = [
        server.serve(),
        background_news_radar()
    ]

    if DISCORD_TOKEN:
        task_list.append(bot.start(DISCORD_TOKEN))
    else:
        print("[INFO] Mode Web Terminal + Radar + Auto-Close Recap Aktif")

    await asyncio.gather(*task_list)

if __name__ == "__main__":
    asyncio.run(main())
