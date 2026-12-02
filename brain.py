import os
import json
from urllib.parse import urlunparse
from google import genai
from google.genai import types
from openai import OpenAI

def make_url(parts: list, path: str) -> str:
    return urlunparse(("https", "".join(parts), path, "", "", ""))

gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
groq_key = os.getenv("GROQ_API_KEY", "").strip()
openrouter_key = os.getenv("OPENROUTER_API_KEY", "").strip()

gemini_client = genai.Client(api_key=gemini_key) if gemini_key else None

groq_client = OpenAI(
    api_key=groq_key,
    base_url=make_url(["api.", "groq.", "com"], "/openai/v1")
) if groq_key else None

openrouter_client = OpenAI(
    api_key=openrouter_key,
    base_url=make_url(["openrouter.", "ai"], "/api/v1")
) if openrouter_key else None

GROQ_FREE_MODELS = [
    ("Groq Llama 3.3 70B", "llama-3.3-70b-versatile"),
    ("Groq Llama 3.1 8B", "llama-3.1-8b-instant"),
]

GEMINI_FREE_MODELS = [
    ("Gemini 3.1 Flash Lite", "gemini-3.1-flash-lite"),
    ("Gemini 2.5 Flash", "gemini-2.5-flash"),
    ("Gemini 2.5 Flash Lite", "gemini-2.5-flash-lite"),
    ("Gemini 2.0 Flash", "gemini-2.0-flash"),
]

MARKET_KEYWORDS = [
    "ihsg", "saham", "rupiah", "bank indonesia", "suku bunga", "bi rate",
    "ojk", "inflasi", "ekonomi", "investasi", "emas", "dividen", "bursa",
    "bei", "bank", "kredit", "apbn", "pajak", "ekspor", "impor", "migas",
    "fed", "wall street", "nasdaq", "dow", "s&p", "inflation", "oil", "gold"
]

def call_llm_with_fallback(prompt: str, json_mode: bool = False) -> tuple[str, str]:
    providers = []

    if groq_client:
        for label, model_id in GROQ_FREE_MODELS:
            providers.append((label, "groq", model_id))

    if gemini_client:
        for label, model_id in GEMINI_FREE_MODELS:
            providers.append((label, "gemini", model_id))

    if openrouter_client:
        providers.append(("OpenRouter Free", "openrouter", "openrouter/free"))

    for label, p_type, model_id in providers:
        try:
            if p_type == "groq":
                kwargs = {
                    "model": model_id,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.2,
                }
                if json_mode:
                    kwargs["response_format"] = {"type": "json_object"}
                res = groq_client.chat.completions.create(**kwargs)
                return res.choices[0].message.content.strip(), label

            elif p_type == "gemini":
                config = types.GenerateContentConfig(temperature=0.2)
                if json_mode:
                    config.response_mime_type = "application/json"
                res = gemini_client.models.generate_content(
                    model=model_id,
                    contents=prompt,
                    config=config
                )
                return res.text.strip(), label

            elif p_type == "openrouter":
                res = openrouter_client.chat.completions.create(
                    model=model_id,
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0.2
                )
                return res.choices[0].message.content.strip(), label

        except Exception:
            print(f"[Fallback] {label} skip/limit -> lanjut model berikutnya...")
            continue

    raise RuntimeError("Semua provider AI sedang limit atau belum dikonfigurasi.")


def local_keyword_fallback(articles: list) -> list:
    results = []
    for idx, art in enumerate(articles):
        text_check = f"{art['title']} {art['summary']}".lower()
        if any(kw in text_check for kw in MARKET_KEYWORDS):
            summary_clean = art["summary"] if art["summary"] else art["title"]
            results.append({
                "index": idx,
                "penting": True,
                "judul_id": art["title"],
                "poin": [summary_clean[:160] + "..."],
                "sentimen": "Netral",
                "sektor": "Pasar & Ekonomi",
                "model_used": "Local Radar (AI Limit)"
            })
    return results


def analyze_news_batch(articles: list) -> list:
    if not articles:
        return []

    articles_text = ""
    for idx, art in enumerate(articles):
        articles_text += f"[{idx}] [{art.get('region','ID')}] ({art['source']} - {art['age_minutes']}m lalu) {art['title']} | {art['summary']}\n"

    prompt = f"""
Kamu adalah Remi, AI analis keuangan Indonesia & global yang tajam dan objektif.
Evaluasi daftar berita terbaru berikut (ada yang dari Indonesia [ID] dan ada yang dari pasar Global/US [GLOBAL]).
Pilih HANYA berita yang penting bagi pasar modal/ekonomi (IHSG, Wall Street, saham, BI/The Fed, suku bunga, Rupiah/Dolar, komoditas emas/minyak, atau kebijakan fiskal).
Jika berita berasal dari [GLOBAL] dan berbahasa Inggris, terjemahkan judul & poin ringkasannya ke Bahasa Indonesia yang ringkas dan profesional.

Daftar Berita:
{articles_text}

Balas HANYA dalam format JSON object valid dengan struktur:
{{
  "hasil": [
    {{
      "index": 0,
      "penting": true,
      "judul_id": "Judul berita dalam Bahasa Indonesia",
      "poin": ["poin inti 1", "poin inti 2"],
      "sentimen": "Bullish/Bearish/Netral",
      "sektor": "Sektor terdampak"
    }}
  ]
}}
"""
    try:
        raw_text, used_model = call_llm_with_fallback(prompt, json_mode=True)
        clean_text = raw_text.replace("```json", "").replace("```", "").strip()
        start_idx = clean_text.find("{")
        end_idx = clean_text.rfind("}") + 1
        if start_idx != -1 and end_idx > start_idx:
            clean_text = clean_text[start_idx:end_idx]

        data = json.loads(clean_text)
        results = data.get("hasil", [])
        for r in results:
            r["model_used"] = used_model
            if not r.get("penting"):
                idx = r.get("index", 0)
                if idx < len(articles):
                    print(f"[RADAR SKIP] {articles[idx]['title']}")
        return results
    except Exception as e:
        print(f"[Brain Fallback Mode] Seluruh AI limit ({e}), memakai Local Keyword Filter...")
        return local_keyword_fallback(articles)


def analyze_stock_briefing(stock_data: dict, news_list: list) -> tuple[str, str]:
    sym = stock_data.get("symbol", "EMITEN")
    curr = stock_data.get("currency", "IDR")
    p_fmt = f"${stock_data['price']:,.2f}" if curr == "USD" else f"Rp {stock_data['price']:,.0f}"
    l_fmt = f"${stock_data['low_5d']:,.2f}" if curr == "USD" else f"Rp {stock_data['low_5d']:,.0f}"
    h_fmt = f"${stock_data['high_5d']:,.2f}" if curr == "USD" else f"Rp {stock_data['high_5d']:,.0f}"
    news_txt = "\n".join([f"- {t}" for t in news_list]) if news_list else "Tidak ada berita spesifik terbaru."

    prompt = f"""
Kamu adalah Remi, analis riset saham. Berikan bedah cepat & tajam dalam Bahasa Indonesia untuk saham **{sym}** berdasarkan data asli berikut:

Data Pasar ({sym}):
- Harga Terkini: {p_fmt}
- Perubahan Hari Ini: {stock_data['pct']:+}%
- Tren 5 Hari Terakhir: {stock_data['pct_5d']:+}%
- Rentang 5 Hari (Low - High): {l_fmt} – {h_fmt}

Berita Terbaru Terkait {sym}:
{news_txt}

Format jawaban singkat maksimal 4 baris (gunakan bullet point):
1. Kondisi Harga & Momentum (berdasarkan angka di atas)
2. Sentimen Berita (berdasarkan headline di atas, terjemahkan ke Bahasa Indonesia jika berbahasa Inggris, jangan mengarang berita)
3. Area Pantauan Kunci (Support {l_fmt} / Resistance {h_fmt})
"""
    try:
        return call_llm_with_fallback(prompt, json_mode=False)
    except Exception:
        fallback_msg = (
            f"📊 **{sym}** di {p_fmt} ({stock_data['pct']:+}% hari ini | {stock_data['pct_5d']:+}% 5D).\n"
            f"• Range 5D: {l_fmt} – {h_fmt}\n"
            f"• Berita: {news_list[0] if news_list else 'Belum ada berita baru.'}"
        )
        return fallback_msg, "Local Data"


def chat_with_remi(user_message: str, context_news: str = "") -> tuple[str, str]:
    prompt = f"""
Kamu adalah Remi, asisten AI keuangan Indonesia yang cerdas, lugas, dan membantu.
Konteks berita keuangan terbaru yang kamu tangkap hari ini:
{context_news if context_news else "Belum ada berita baru."}

Pertanyaan/Pesan User:
{user_message}

Jawab dengan bahasa Indonesia yang santai namun berbasis data, singkat, dan langsung ke inti.
"""
    try:
        return call_llm_with_fallback(prompt, json_mode=False)
    except Exception:
        return "Semua kuota API AI lagi penuh sebentar, tapi radar beritaku tetap jalan pakai filter lokal! Coba chat lagi beberapa menit ya.", "Local Backup"
