import os
import re
import html
import calendar
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

import feedparser
import requests

WIB = ZoneInfo("Asia/Jakarta")
DB_PATH = os.getenv("DB_PATH", "remi_memory.db")
if os.path.dirname(DB_PATH):
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

GOOGLE_NEWS = "https://news.google.com/rss"
ID_PARAMS = "hl=id&gl=ID&ceid=ID:id"
US_PARAMS = "hl=en-US&gl=US&ceid=US:en"


def google_search(query: str, params: str = ID_PARAMS) -> str:
    return f"{GOOGLE_NEWS}/search?q={quote_plus(query)}&{params}"


ANTARA = "https://www.antaranews.com/rss"

RSS_FEEDS = [
    # INDONESIA (ID)
    ("CNBC Market", "ID", "https://www.cnbcindonesia.com/market/rss"),
    ("CNBC News", "ID", "https://www.cnbcindonesia.com/news/rss"),
    ("Antara Ekonomi", "ID", google_search("site:antaranews.com ekonomi when:1d")),
    ("Antara Bursa", "ID", f"{ANTARA}/ekonomi-bursa.xml"),
    ("Antara Finansial", "ID", f"{ANTARA}/ekonomi-finansial.xml"),
    ("Antara Bisnis", "ID", f"{ANTARA}/ekonomi-bisnis.xml"),
    ("Detik Finance", "ID", google_search("site:detik.com ekonomi OR saham OR rupiah when:1d")),
    ("Kontan", "ID", google_search("site:kontan.co.id saham OR ekonomi when:1d")),
    ("Bisnis ID", "ID", f"{GOOGLE_NEWS}/headlines/section/topic/BUSINESS?{ID_PARAMS}"),
    ("Regulator RI", "ID", google_search('"Bank Indonesia" OR OJK OR "suku bunga" when:1d')),
    ("Emiten", "ID", google_search("emiten OR IPO OR dividen BEI when:1d")),
    ("Komoditas RI", "ID", google_search('"batu bara" OR nikel OR CPO harga when:1d')),
    # ASIA
    ("CNBC Asia", "ASIA", "https://www.cnbc.com/id/19832390/device/rss/rss.html"),
    ("CNA", "ASIA", google_search("site:channelnewsasia.com business OR markets when:1d", US_PARAMS)),
    ("Pasar Asia", "ASIA", google_search('"Asian markets" OR Nikkei OR "Hang Seng" when:1d', US_PARAMS)),
    ("China", "ASIA", google_search('China economy OR yuan OR PBOC when:1d', US_PARAMS)),
    ("Jepang & Korea", "ASIA", google_search('"Bank of Japan" OR yen OR KOSPI when:1d', US_PARAMS)),
    ("India", "ASIA", google_search('India economy OR Sensex OR RBI when:1d', US_PARAMS)),
    ("ASEAN", "ASIA", google_search('Singapore OR Malaysia OR Thailand OR Vietnam economy stocks when:1d', US_PARAMS)),
    # EROPA
    ("ECB", "EROPA", "https://www.ecb.europa.eu/rss/press.html"),
    ("Zona Euro", "EROPA", google_search('ECB OR eurozone economy when:1d', US_PARAMS)),
    ("Bursa Eropa", "EROPA", google_search('"European stocks" OR STOXX OR DAX OR FTSE when:1d', US_PARAMS)),
    ("Inggris", "EROPA", google_search('"Bank of England" OR "UK economy" when:1d', US_PARAMS)),
    ("Jerman & Prancis", "EROPA", google_search('Germany OR France economy markets when:1d', US_PARAMS)),
    ("Eropa Lainnya", "EROPA", google_search('Switzerland OR Italy OR Spain OR Nordic economy when:1d', US_PARAMS)),
    # AMERIKA
    ("CNBC US Finance", "AMERIKA",
     "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=10000664"),
    ("CNBC Top News", "AMERIKA",
     "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100003114"),
    ("CNBC Investing", "AMERIKA",
     "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=15839069"),
    ("MarketWatch", "AMERIKA", "https://feeds.content.dowjones.io/public/rss/mw_topstories"),
    ("WSJ Markets", "AMERIKA", "https://feeds.content.dowjones.io/public/rss/RSSMarketsMain"),
    ("Federal Reserve", "AMERIKA", "https://www.federalreserve.gov/feeds/press_all.xml"),
    ("Amerika Latin & Kanada", "AMERIKA",
     google_search('Brazil OR Mexico OR Canada economy markets when:1d', US_PARAMS)),
    # GLOBAL (lintas benua)
    ("Global Markets", "GLOBAL", f"{GOOGLE_NEWS}/headlines/section/topic/BUSINESS?{US_PARAMS}"),
    ("BBC Business", "GLOBAL", "https://feeds.bbci.co.uk/news/business/rss.xml"),
    ("Minyak & Komoditas", "GLOBAL", google_search('OPEC OR "oil prices" OR "gold prices" when:1d', US_PARAMS)),
    ("IMF & Bank Dunia", "GLOBAL", google_search('IMF OR "World Bank" OR WTO economy when:1d', US_PARAMS)),
    ("Timur Tengah & Afrika", "GLOBAL",
     google_search('"Middle East" OR Africa economy markets when:1d', US_PARAMS)),
    ("Australia", "GLOBAL", google_search('Australia economy OR RBA OR ASX when:1d', US_PARAMS)),
    ("CoinDesk", "GLOBAL", google_search("site:coindesk.com when:1d", US_PARAMS)),
    ("Cointelegraph", "GLOBAL", "https://cointelegraph.com/rss"),
]

# Porsi per putaran: Indonesia diutamakan, lalu benua lain bergiliran
REGION_ORDER = ["ID", "ASIA", "ID", "EROPA", "AMERIKA", "ID", "ASIA", "GLOBAL"]
REGIONS = ("ID", "ASIA", "EROPA", "AMERIKA", "GLOBAL")
GOOGLE_DELAY = 1.0   # detik antar permintaan ke Google News
SOURCE_STATUS = {}   # diisi radar, ditampilkan di web

TOPICS = {
    "saham": ["saham", "ihsg", "bursa", "emiten", "ipo", "dividen", "stock", "stocks", "shares",
              "wall street", "nasdaq", "nikkei", "hang seng", "kospi", "sensex", "stoxx", "dax", "ftse"],
    "bank_sentral": ["bank indonesia", "bi rate", "suku bunga", "the fed", "federal reserve", "ecb",
                     "boj", "pboc", "rbi", "bank of england", "rba", "bank sentral", "interest rate", "central bank"],
    "komoditas": ["emas", "minyak", "batu bara", "batubara", "nikel", "cpo", "sawit", "tembaga",
                  "komoditas", "gold", "oil"],
    "mata_uang": ["rupiah", "dolar", "yen", "yuan", "rupee", "won", "kurs", "valas", "mata uang"],
    "kripto": ["bitcoin", "btc", "kripto", "crypto", "ethereum"],
}
TOPIC_PATTERNS = {
    key: re.compile(r"(?<!\w)(" + "|".join(map(re.escape, words)) + r")(?!\w)", re.I)
    for key, words in TOPICS.items()
}

SPAM_KEYWORDS = [
    "zodiak", "ramalan bintang", "sinopsis", "artis", "seleb", "selebriti", "selebgram",
    "resep", "wisata", "viral tiktok", "drama korea", "drakor",
    "horoscope", "celebrity", "recipe",
]
# \b agar "artis" tidak ikut membuang kata lain yang hanya mengandung potongannya
SPAM_PATTERN = re.compile(r"\b(" + "|".join(map(re.escape, SPAM_KEYWORDS)) + r")\b", re.I)

DEFAULT_WATCHLIST = ["BBCA", "BBRI", "BMRI", "ANTM"]


def clean_html(raw_html: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw_html or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


@contextmanager
def db():
    """Koneksi SQLite yang selalu commit/rollback dan ditutup."""
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def _report_db():
    """Catat di log lokasi database & isinya, untuk memastikan data bertahan antar deploy."""
    path = os.path.abspath(DB_PATH)
    volume = os.getenv("RAILWAY_VOLUME_MOUNT_PATH", "")
    exists = os.path.isfile(path)
    count = 0
    if exists:
        try:
            with db() as conn:
                count = conn.execute("SELECT COUNT(*) FROM important_news").fetchone()[0]
        except sqlite3.OperationalError:
            pass
    print(f"[DB] DB_PATH={DB_PATH!r} -> {path} | file lama: {'ada' if exists else 'TIDAK ADA'} "
          f"| berita tersimpan: {count} | volume: {volume or '-'}")
    if volume and not path.startswith(volume.rstrip("/") + "/"):
        print("[DB] PERINGATAN: database di LUAR volume, data akan hilang saat deploy!")


def init_db():
    _report_db()
    with db() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE IF NOT EXISTS seen_links (link TEXT PRIMARY KEY)")
        conn.execute("""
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
                published_wib TEXT,
                published_at TEXT
            )
        """)
        columns = {r["name"] for r in conn.execute("PRAGMA table_info(important_news)")}
        if "region" not in columns:
            conn.execute("ALTER TABLE important_news ADD COLUMN region TEXT DEFAULT 'ID'")
        if "published_at" not in columns:
            conn.execute("ALTER TABLE important_news ADD COLUMN published_at TEXT")

        # Watchlist default hanya diisi SEKALI, supaya emiten yang dihapus tidak muncul lagi.
        has_table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='watchlist'"
        ).fetchone()
        if not has_table:
            conn.execute("CREATE TABLE watchlist (symbol TEXT PRIMARY KEY)")
            conn.executemany("INSERT INTO watchlist (symbol) VALUES (?)",
                             [(s,) for s in DEFAULT_WATCHLIST])


def mark_links_seen(articles: list):
    links = [(a.get("link", "").strip(),) for a in articles if a.get("link", "").strip()]
    if links:
        with db() as conn:
            conn.executemany("INSERT OR IGNORE INTO seen_links (link) VALUES (?)", links)


def _entry_datetime(entry):
    """Waktu terbit (UTC). feedparser sudah menangani format RSS maupun Atom."""
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if not parsed:
        return None
    return datetime.fromtimestamp(calendar.timegm(parsed), tz=timezone.utc)


def _download_feed(url: str):
    resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=8)
    resp.raise_for_status()
    return feedparser.parse(resp.content)


def _title_words(title: str) -> frozenset:
    title = re.sub(r"\s+[-|]\s+[^-|]{2,40}$", "", title)   # buang " - Nama Media"
    return frozenset(re.findall(r"\w+", title.lower()))


def _is_similar(words: frozenset, others: list) -> bool:
    return any(len(words & o) / len(words | o) >= 0.75 for o in others if words | o)


def _read_source(feed_info):
    source, region, url = feed_info
    try:
        entries = _download_feed(url).entries[:15]
        error = "" if entries else "feed kosong"
    except Exception as e:
        print(f"[RSS Error {source}] {e}")
        code = getattr(getattr(e, "response", None), "status_code", None)
        entries, error = [], f"HTTP {code}" if code else type(e).__name__
    dates = [d for d in map(_entry_datetime, entries) if d]
    newest = min(((datetime.now(timezone.utc) - d).total_seconds() / 60 for d in dates), default=None)
    SOURCE_STATUS[source] = {
        "source": source, "region": region, "items": len(entries), "error": error,
        "newest_minutes": None if newest is None else max(0, round(newest)),
    }
    return source, region, entries


def _download_all() -> list:
    """Google News diminta satu per satu berjeda agar tidak ditolak; sumber lain bersamaan."""
    google = [f for f in RSS_FEEDS if f[2].startswith(GOOGLE_NEWS)]
    others = [f for f in RSS_FEEDS if f not in google]
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = pool.map(_read_source, others)     # langsung berjalan di latar
        slow = []
        for feed_info in google:
            slow.append(_read_source(feed_info))
            time.sleep(GOOGLE_DELAY)
        return list(results) + slow


def fetch_fresh_articles(max_age_minutes=30, max_items=20):
    now_utc = datetime.now(timezone.utc)
    candidates = []

    # Unduh semua feed dulu, baru sentuh database (agar DB tidak terkunci)
    downloaded = _download_all()

    for source, region, entries in downloaded:
        for entry in entries:
            link = entry.get("link", "").strip()
            title = clean_html(entry.get("title", ""))
            if not link.startswith(("http://", "https://")) or not title:
                continue
            if SPAM_PATTERN.search(title):
                continue

            # Tanpa tanggal valid kita tidak bisa memastikan beritanya baru -> lewati
            pub_dt = _entry_datetime(entry)
            if pub_dt is None:
                continue
            age_min = (now_utc - pub_dt).total_seconds() / 60.0
            if not -5 <= age_min <= max_age_minutes:
                continue

            local = pub_dt.astimezone(WIB)
            candidates.append({
                "source": source,
                "region": region,
                "title": title,
                "summary": clean_html(entry.get("summary", ""))[:350],
                "link": link,
                "age_minutes": max(0.1, round(age_min, 1)),
                "published_wib": local.strftime("%H:%M WIB"),
                "published_at": local.isoformat(timespec="seconds"),
            })

    candidates.sort(key=lambda a: a["age_minutes"])
    queues = {region: [] for region in REGIONS}
    with db() as conn:
        known = [_title_words(r["title"]) for r in conn.execute(
            "SELECT title FROM important_news ORDER BY id DESC LIMIT 200")]
        for art in candidates:
            if conn.execute("SELECT 1 FROM seen_links WHERE link = ?", (art["link"],)).fetchone():
                continue
            words = _title_words(art["title"])
            if _is_similar(words, known):   # berita kembar: tidak perlu dikirim ke AI
                continue
            known.append(words)
            queues[art["region"]].append(art)

    fresh = []
    while len(fresh) < max_items and any(queues.values()):
        for region in REGION_ORDER:
            if queues[region] and len(fresh) < max_items:
                fresh.append(queues[region].pop(0))
    return fresh


def fetch_stock_news(symbol: str, limit=4) -> list:
    clean = symbol.upper().strip()
    if clean.endswith(".US"):
        url = google_search(f"{clean[:-3]} stock when:14d", US_PARAMS)
    else:
        url = google_search(f"saham {clean.removesuffix('.JK')} when:14d")

    try:
        feed = _download_feed(url)
        titles = [clean_html(e.get("title", "")) for e in feed.entries[:limit]]
        return [t for t in titles if t]
    except Exception as e:
        print(f"[Stock News Error {clean}] {e}")
        return []


def save_important_news(art: dict, analysis: dict) -> bool:
    final_title = analysis.get("judul_id") or art["title"]
    published_at = art.get("published_at") or datetime.now(WIB).isoformat(timespec="seconds")
    with db() as conn:
        if conn.execute(
            "SELECT 1 FROM important_news WHERE link = ? OR title = ? OR title = ?",
            (art["link"], art["title"], final_title),
        ).fetchone():
            return False
        cur = conn.execute("""
            INSERT OR IGNORE INTO important_news
            (source, region, title, summary_points, sentiment, sector, link,
             model_used, published_wib, published_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            art["source"], analysis.get("wilayah") or art.get("region", "ID"), final_title,
            " | ".join(str(p) for p in analysis.get("poin", [])),
            analysis.get("sentimen", "Netral"), analysis.get("sektor", "Umum"),
            art["link"], analysis.get("model_used", "AI"),
            art["published_wib"], published_at,
        ))
        return cur.rowcount == 1


# Terbaru menurut jam TERBIT (bukan urutan disimpan); semua published_at memakai zona WIB
NEWEST_FIRST = "ORDER BY COALESCE(published_at, '') DESC, id DESC"


def get_recent_news(limit=60):
    with db() as conn:
        rows = conn.execute(
            f"SELECT * FROM important_news {NEWEST_FIRST} LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


def _in_region(row_region: str, wanted: str) -> bool:
    if wanted == "ALL":
        return True
    if wanted == "GLOBAL":          # GLOBAL = semua berita luar negeri
        return row_region != "ID"
    return row_region == wanted


def search_news(region="ALL", sentiment="ALL", topic="ALL", sector="ALL", q="", limit=40):
    """Cari di arsip (maks. 3000 berita terakhir). Hitungan sentimen mengabaikan filter sentimen."""
    with db() as conn:
        rows = [dict(r) for r in conn.execute(f"SELECT * FROM important_news {NEWEST_FIRST} LIMIT 3000")]

    sectors = sorted({r["sector"] for r in rows[:200] if r["sector"]})
    words = q.lower().split()
    pattern = TOPIC_PATTERNS.get(topic)
    counts = {"BULLISH": 0, "NETRAL": 0, "BEARISH": 0}
    matches = []
    for row in rows:
        text = f"{row['title']} {row['summary_points']} {row['sector']}"
        if not _in_region(row["region"] or "ID", region):
            continue
        if sector != "ALL" and row["sector"] != sector:
            continue
        if pattern and not pattern.search(text):
            continue
        haystack = f"{text} {row['source']}".lower()
        if not all(word in haystack for word in words):
            continue
        mood = (row["sentiment"] or "").upper()
        mood = mood if mood in counts else "NETRAL"
        counts[mood] += 1
        if sentiment in ("ALL", mood):
            matches.append(row)
    return {"items": matches[:limit], "total": len(matches), "counts": counts, "sectors": sectors}


def get_watchlist():
    with db() as conn:
        return [r["symbol"] for r in conn.execute("SELECT symbol FROM watchlist ORDER BY symbol")]


def add_watchlist(symbol: str):
    with db() as conn:
        conn.execute("INSERT OR IGNORE INTO watchlist (symbol) VALUES (?)", (symbol,))


def remove_watchlist(symbol: str):
    with db() as conn:
        conn.execute("DELETE FROM watchlist WHERE symbol = ?", (symbol.upper().strip(),))
