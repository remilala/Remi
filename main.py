import asyncio
import os
from datetime import datetime, time
from zoneinfo import ZoneInfo

import discord
import uvicorn
from discord.ext import commands, tasks
from dotenv import load_dotenv

load_dotenv()  # harus sebelum import modul lain yang membaca env

from radar import (init_db, fetch_fresh_articles, save_important_news, mark_links_seen,
                   get_recent_news)
from brain import analyze_news_batch, format_price
from market import get_market_overview, get_stock_detail
from web.server import app

# zoneinfo, BUKAN pytz: pytz di datetime.time memakai offset LMT (+07:07) sehingga jadwal meleset
WIB = ZoneInfo("Asia/Jakarta")
NYC = ZoneInfo("America/New_York")

raw_channel = os.getenv("DISCORD_CHANNEL_ID", "").strip()
CHANNEL_ID = int(raw_channel) if raw_channel.isdigit() else 0
DISCORD_TOKEN = os.getenv("DISCORD_TOKEN", "").strip()

intents = discord.Intents.default()
intents.message_content = True  # aktifkan juga "Message Content Intent" di Developer Portal
bot = commands.Bot(
    command_prefix="!", intents=intents,
    allowed_mentions=discord.AllowedMentions.none(),  # judul berita tidak bisa ping @everyone
)


async def send_to_channel(message: str):
    if not (DISCORD_TOKEN and CHANNEL_ID and bot.is_ready()):
        return
    channel = bot.get_channel(CHANNEL_ID)
    if channel is None:
        print(f"[Discord] Channel {CHANNEL_ID} tidak ditemukan / bot tidak punya akses")
        return
    try:
        await channel.send(message[:2000])
    except discord.DiscordException as e:
        print(f"[Discord Send Error] {e}")


async def publish_market_close(region: str):
    data = await asyncio.to_thread(get_market_overview)
    now_wib = datetime.now(WIB)
    index = data.get("ihsg" if region == "ID" else "sp500")
    today = datetime.now(WIB if region == "ID" else NYC).date().isoformat()

    # Hari libur bursa / data basi: tanggal data bukan hari ini -> jangan kirim recap
    if not index or index.get("stale") or index.get("market_date") != today:
        print(f"[Close Recap {region}] dilewati (libur bursa atau data belum tersedia)")
        return

    is_up = index["pct"] >= 0

    if region == "ID":
        usdidr = data.get("usdidr")
        kurs = format_price(usdidr["price"], "IDR") if usdidr else "-"
        status = "MENGUAT" if is_up else "MELEMAH"
        title = f"[MARKET CLOSE ID] IHSG Ditutup {status} {index['pct']:+}% di Level {index['price']:,.2f}"
        points = [
            f"IHSG ditutup di {index['price']:,.2f} ({index['change']:+} poin / {index['pct']:+}%)",
            f"Nilai tukar Rupiah di kisaran {kurs} per Dolar AS",
        ]
        source, sector, slug = "IDX Close Recap", "IHSG & Makro RI", "idx"
    else:
        nasdaq, gold = data.get("nasdaq"), data.get("gold")
        nq_txt = f"{nasdaq['price']:,.2f} ({nasdaq['pct']:+}%)" if nasdaq else "-"
        gold_txt = f"${gold['price']:,.1f} ({gold['pct']:+}%)" if gold else "-"
        status = "HIJAU" if is_up else "MERAH"
        title = f"[MARKET CLOSE US] Wall Street Ditutup {status} — S&P 500 {index['pct']:+}%"
        points = [
            f"S&P 500 ditutup di {index['price']:,.2f} ({index['pct']:+}%) | Nasdaq {nq_txt}",
            f"Harga emas COMEX di level {gold_txt}",
        ]
        source, sector, slug = "Wall Street Close", "Wall Street & Global", "us"

    art = {
        "source": source, "region": "ID" if region == "ID" else "AMERIKA", "title": title,
        "link": f"#{slug}-close-{today}",
        "published_wib": now_wib.strftime("%H:%M WIB"),
        "published_at": now_wib.isoformat(timespec="seconds"),
    }
    analysis = {
        "judul_id": title, "poin": points, "sentimen": "Bullish" if is_up else "Bearish",
        "sektor": sector, "model_used": "Market Close Auto",
    }
    if await asyncio.to_thread(save_important_news, art, analysis):  # cegah kirim ganda
        icon = "🟢" if is_up else "🔴"
        await send_to_channel(f"{icon} **{title}**\n• {points[0]}\n• {points[1]}")


# 16:30 WIB: setelah post-trading IDX selesai (16:15) dan data Yahoo yang tertunda sudah masuk
@tasks.loop(time=time(hour=16, minute=30, tzinfo=WIB))
async def idx_close_loop():
    if datetime.now(WIB).weekday() < 5:
        await publish_market_close("ID")


@tasks.loop(time=time(hour=16, minute=20, tzinfo=NYC))
async def us_close_loop():
    if datetime.now(NYC).weekday() < 5:
        await publish_market_close("GLOBAL")


@bot.event
async def on_ready():
    print(f"[REMI DISCORD ONLINE] {bot.user}")


@bot.command(name="ihsg", help="IHSG dan kurs terkini")
async def check_ihsg(ctx):
    data = await asyncio.to_thread(get_market_overview)
    ihsg, usdidr = data.get("ihsg"), data.get("usdidr")
    if not ihsg:
        await ctx.send("Gagal mengambil data pasar saat ini.")
        return
    icon = "🟢" if ihsg["change"] >= 0 else "🔴"
    kurs = format_price(usdidr["price"], "IDR") if usdidr else "-"
    await ctx.send(f"{icon} **IHSG:** `{ihsg['price']:,.2f}` (`{ihsg['pct']:+}%`) | **USD/IDR:** `{kurs}`")


@bot.command(name="saham", help="Harga saham, contoh: !saham BBCA atau !saham NVDA.US")
async def check_stock(ctx, symbol: str = ""):
    data = await asyncio.to_thread(get_stock_detail, symbol)
    if not data:
        await ctx.send("Format: `!saham BBCA` atau `!saham NVDA.US` (kode tidak ditemukan).")
        return
    icon = "🟢" if data["pct"] >= 0 else "🔴"
    await ctx.send(
        f"{icon} **{data['symbol']}** `{format_price(data['price'], data['currency'])}` "
        f"(`{data['pct']:+}%` hari ini | `{data['pct_5d']:+}%` 5D)"
    )


@bot.command(name="berita", help="5 berita penting terakhir")
async def latest_news(ctx):
    rows = await asyncio.to_thread(get_recent_news, 5)
    if not rows:
        await ctx.send("Belum ada berita.")
        return
    lines = [f"• `{r['published_wib']}` {r['title']} ({r['sentiment']})" for r in rows]
    await ctx.send("\n".join(lines)[:2000])


async def background_news_radar():
    print("[REMI RADAR] Mode Kilat aktif...")
    if DISCORD_TOKEN:  # beri waktu bot login agar hit pertama tidak hilang
        try:
            await asyncio.wait_for(bot.wait_until_ready(), timeout=30)
        except Exception as e:
            print(f"[REMI RADAR] Discord belum siap, lanjut tanpa menunggu ({type(e).__name__})")

    max_age = 120  # sapuan pertama: 2 jam terakhir
    while True:
        try:
            articles = await asyncio.to_thread(fetch_fresh_articles, max_age, 20)
            max_age = 30
            if articles:
                print(f"[REMI RADAR] Mengevaluasi {len(articles)} kandidat berita...")
                results = await asyncio.to_thread(analyze_news_batch, articles)

                # Urut dari yang terlama supaya yang terbaru tampil paling atas
                for res in sorted(results, key=lambda r: r["index"], reverse=True):
                    if not res.get("penting"):
                        continue
                    art = articles[res["index"]]
                    if not await asyncio.to_thread(save_important_news, art, res):
                        continue
                    print(f"[RADAR HIT] {art['title']} ({res.get('sentimen')})")
                    points = "\n".join(f"• {p}" for p in res.get("poin", []))
                    await send_to_channel(
                        f"**[REMI RADAR • {art['age_minutes']} mnt lalu]**\n"
                        f"### {res.get('judul_id') or art['title']}\n"
                        f"{points}\n"
                        f"**Sentimen:** `{res.get('sentimen')}` | **Sektor:** `{res.get('sektor')}`\n"
                        f"<{art['link']}>"
                    )
                # Ditandai setelah tersimpan, agar berita tidak hilang jika proses gagal
                await asyncio.to_thread(mark_links_seen, articles)
        except Exception as e:
            print(f"[Radar Loop Error] {type(e).__name__}: {e}")

        # Jeda diatur lewat env RADAR_INTERVAL (detik); makin pendek makin boros kuota AI
        await asyncio.sleep(max(60, int(os.getenv("RADAR_INTERVAL", "120"))))


async def run_discord():
    try:
        await bot.start(DISCORD_TOKEN)
    except Exception as e:  # token salah tidak boleh mematikan web & radar
        print(f"[Discord Error] {type(e).__name__}: {e}")


async def main():
    init_db()
    idx_close_loop.start()
    us_close_loop.start()

    port = int(os.getenv("PORT", 8000))
    server = uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=port, log_level="info"))

    background = [asyncio.create_task(background_news_radar())]
    if DISCORD_TOKEN:
        background.append(asyncio.create_task(run_discord()))
    else:
        print("[INFO] Mode Web Terminal + Radar + Auto-Close Recap Aktif")

    try:
        await server.serve()  # selesai saat Ctrl+C
    finally:
        idx_close_loop.cancel()
        us_close_loop.cancel()
        for task in background:
            task.cancel()
        if DISCORD_TOKEN:
            await bot.close()
        await asyncio.gather(*background, return_exceptions=True)


if __name__ == "__main__":
    asyncio.run(main())
