import os
import re
import sqlite3
import requests
import feedparser
from urllib.parse import urlunparse
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import pytz

WIB = pytz.timezone("Asia/Jakarta")
DB_PATH = os.getenv("DB_PATH", "remi_memory.db")
if os.path.dirname(DB_PATH):
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

def build_rss_url(host_parts: list, path: str, query: str = "") -> str:
    return urlunparse(("https", "".join(host_parts), path, "", query, ""))

RSS_FEEDS = [
    # INDONESIA (ID)
    ("CNBC Market", "ID", build_rss_url(["www.", "cnbcindonesia.", "com"], "/market/rss")),
    ("CNBC News", "ID", build_rss_url(["www.", "cnbcindonesia.", "com"], "/news/rss")),
    ("Detik Finance", "ID", build_rss_url(["news.", "google.", "com"], "/rss/search", "q=site:://detik.com+ekonomi+OR+saham+OR+rupiah&hl=id&gl=ID&ceid=ID:id")),
    ("Kontan", "ID", build_rss_url(["news.", "google.", "com"], "/rss/search", "q=site:kontan.co.id+saham+OR+ekonomi&hl=id&gl=ID&ceid=ID:id")),
    ("Bisnis ID", "ID", build_rss_url(["news.", "google.", "com"], "/rss/headlines/section/topic/BUSINESS", "hl=id&gl=ID&ceid=ID:id")),

    # GLOBAL / WALL STREET (GLOBAL)
    ("CNBC US Finance", "GLOBAL", build_rss_url(["search.", "cnbc.", "com"], "/rs/search/combinedcms/view.xml", "partnerId=wrss01&id=10000664")),
    ("MarketWatch", "GLOBAL", build_rss_url(["feeds.", "content.", "dowjones.", "io"], "/public/rss/mw_topstories")),
    ("Global Markets", "GLOBAL", build_rss_url(["news.", "google.", "com"], "/rss/headlines/section/topic/BUSINESS", "hl=en-US&gl=US&ceid=US:en")),
]

SPAM_KEYWORDS = [
    "zodiak", "ramalan", "sinopsis", "artis", "seleb",
    "resep", "wisata", "viral tiktok", "drama korea", "drakor",
    "horoscope", "celebrity", "recipe"
]

def clean_html(raw_html: str) -> str:
    clean = re.sub(r"<[^>]+>", " ", raw_html or "")
    return re.sub(r"\s+", " ", clean).strip()

def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("CREATE TABLE IF NOT EXISTS seen_links (link TEXT PRIMARY KEY)")
    c.execute("""
        CREATE TABLE IF NOT EXISTS important_news (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source TEXT,
            region TEXT DEFAULT 'ID',
            title TEXT,
            summary_points TEXT,
            sentiment TEXT,
            sector TEXT,
            link TEXT UNIQUE,
            model_used TEXT,
            published_wib TEXT
        )
    """)
    try:
        c.execute("ALTER TABLE important_news ADD COLUMN region TEXT DEFAULT 'ID'")
    except sqlite3.OperationalError:
        pass

    c.execute("CREATE TABLE IF NOT EXISTS watchlist (symbol TEXT PRIMARY KEY)")
    for default_sym in ["BBCA", "BBRI", "BMRI", "ANTM"]:
        c.execute("INSERT OR IGNORE INTO watchlist (symbol) VALUES (?)", (default_sym,))
    conn.commit()
    conn.close()

def mark_links_seen(articles: list):
    if not articles:
        return
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    for art in articles:
        link = art.get("link", "").strip()
        if link:
            c.execute("INSERT OR IGNORE INTO seen_links (link) VALUES (?)", (link,))
    conn.commit()
    conn.close()

def fetch_fresh_articles(max_age_minutes=30, ignore_seen=False, max_items=20):
    fresh = []
    now_utc = datetime.now(timezone.utc)
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    for source, region, url in RSS_FEEDS:
        try:
            resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=8)
            feed = feedparser.parse(resp.content)
            for entry in feed.entries[:10]:
                link = entry.get("link", "").strip()
                title = clean_html(entry.get("title", ""))
                summary = clean_html(entry.get("summary", ""))

                if not link or not title:
                    continue

                if not ignore_seen:
                    c.execute("SELECT 1 FROM seen_links WHERE link = ?", (link,))
                    if c.fetchone():
                        continue

                if any(bad in title.lower() for bad in SPAM_KEYWORDS):
                    c.execute("INSERT OR IGNORE INTO seen_links (link) VALUES (?)", (link,))
                    continue

                pub_str = entry.get("published", "") or entry.get("updated", "")
                if pub_str:
                    try:
                        pub_dt = parsedate_to_datetime(pub_str)
                        if pub_dt.tzinfo is None:
                            pub_dt = pub_dt.replace(tzinfo=timezone.utc)
                        age_min = (now_utc - pub_dt).total_seconds() / 60.0
                        pub_wib = pub_dt.astimezone(WIB).strftime("%H:%M WIB")
                    except Exception:
                        age_min = 5.0
                        pub_wib = datetime.now(WIB).strftime("%H:%M WIB")
                else:
                    age_min = 5.0
                    pub_wib = datetime.now(WIB).strftime("%H:%M WIB")

                if ignore_seen or (-5 <= age_min <= max_age_minutes):
                    fresh.append({
                        "source": source,
                        "region": region,
                        "title": title,
                        "summary": summary[:350],
                        "link": link,
                        "age_minutes": max(0.1, round(age_min, 1)),
                        "published_wib": pub_wib
                    })
        except Exception as e:
            print(f"[RSS Error {source}] {e}")

    conn.commit()
    conn.close()
    fresh.sort(key=lambda x: x["age_minutes"])
    return fresh[:max_items]

def fetch_stock_news(symbol: str, limit=4) -> list:
    clean = symbol.upper().strip()
    if clean.endswith(".US"):
        base = clean[:-3]
        query = f"q={base}+stock+market&hl=en-US&gl=US&ceid=US:en"
    else:
        base = clean.replace(".JK", "")
        query = f"q=saham+{base}+indonesia&hl=id&gl=ID&ceid=ID:id"

    url = build_rss_url(["news.", "google.", "com"], "/rss/search", query)
    headlines = []
    try:
        resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=8)
        feed = feedparser.parse(resp.content)
        for entry in feed.entries[:limit]:
            title = clean_html(entry.get("title", ""))
            if title:
                headlines.append(title)
    except Exception as e:
        print(f"[Stock News Error {clean}] {e}")
    return headlines

def save_important_news(art: dict, analysis: dict) -> bool:
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    final_title = analysis.get("judul_id") or art["title"]
    c.execute(
        "SELECT 1 FROM important_news WHERE link = ? OR title = ? OR title = ?",
        (art["link"], art["title"], final_title)
    )
    if c.fetchone():
        conn.close()
        return False

    points_str = " | ".join(analysis.get("poin", []))
    region = art.get("region", "ID")

    c.execute("""
        INSERT INTO important_news 
        (source, region, title, summary_points, sentiment, sector, link, model_used, published_wib)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        art["source"], region, final_title, points_str,
        analysis.get("sentimen", "Netral"), analysis.get("sektor", "Umum"),
        art["link"], analysis.get("model_used", "AI"), art["published_wib"]
    ))
    conn.commit()
    conn.close()
    return True

def get_recent_news(limit=40):
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    c = conn.cursor()
    c.execute("SELECT * FROM important_news ORDER BY id DESC LIMIT ?", (limit,))
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows

def get_watchlist():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT symbol FROM watchlist ORDER BY symbol ASC")
    syms = [r[0] for r in c.fetchall()]
    conn.close()
    return syms

def add_watchlist(symbol: str):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("INSERT OR IGNORE INTO watchlist (symbol) VALUES (?)", (symbol.upper().strip(),))
    conn.commit()
    conn.close()

def remove_watchlist(symbol: str):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("DELETE FROM watchlist WHERE symbol = ?", (symbol.upper().strip(),))
    conn.commit()
    conn.close()
