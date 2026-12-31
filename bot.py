import os
import re
import io
import json
import html
import base64
import asyncio
import logging
import tempfile
import threading
import urllib.request
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, wait
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from telegram import Update, InputFile
from telegram.constants import ChatAction
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    filters,
    ContextTypes,
)

from PIL import Image, ImageOps, ImageFilter, ImageEnhance, ImageDraw, ImageFont

try:
    import feedparser
except Exception:
    feedparser = None

try:
    from google import genai
except Exception:
    genai = None

try:
    import edge_tts
except Exception:
    edge_tts = None

try:
    from gtts import gTTS
except Exception:
    gTTS = None

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
LOGGER = logging.getLogger("AlgerBot")

TELEGRAM_TOKEN = (os.environ.get("TELEGRAM_TOKEN") or "").strip().strip('"').strip("'")
GEMINI_API_KEY = (os.environ.get("GEMINI_API_KEY") or "").strip().strip('"').strip("'")

if not TELEGRAM_TOKEN:
    raise RuntimeError("TELEGRAM_TOKEN missing in Render Environment")

GEMINI_CLIENT = None
if GEMINI_API_KEY and genai is not None:
    try:
        GEMINI_CLIENT = genai.Client(api_key=GEMINI_API_KEY)
    except Exception as exc:
        LOGGER.error("Gemini SDK init failed: %s", exc)

CHAT_MEMORY = {}
VOICE_CHATS = set()
MAX_HISTORY_MESSAGES = 6

# ================== SOURCES ==================

NEWS_FEEDS = [
    ("APS", "https://www.aps.dz/ar/economie?format=feed&type=rss"),
    ("TSA", "https://www.tsa-algerie.com/feed/"),
    ("الشروق", "https://www.echoroukonline.com/feed"),
    ("النهار", "https://www.ennaharonline.com/feed"),
]

DZ_STUDY = (
    "site:eddirasa.com OR site:dzexams.com OR site:ency-education.com OR "
    "site:onefd.edu.dz OR site:education.gov.dz OR site:univ-alger.dz"
)

WORLD_STUDY = (
    "site:khanacademy.org OR site:britannica.com OR site:coursera.org OR "
    "site:edx.org OR site:openclassrooms.com OR site:ocw.mit.edu OR "
    "site:ted.com OR site:udemy.com"
)

TECH_SITES = (
    "site:developer.mozilla.org OR site:stackoverflow.com OR site:w3schools.com OR "
    "site:geeksforgeeks.org OR site:docs.python.org OR site:github.com OR "
    "site:freecodecamp.org OR site:openai.com OR site:deepmind.google OR "
    "site:huggingface.co OR site:developer.android.com"
)

TRUSTED_GLOBAL = (
    "site:reuters.com OR site:bbc.com OR site:aljazeera.net OR site:france24.com OR "
    "site:dw.com OR site:who.int OR site:un.org OR site:wikipedia.org OR "
    "site:nasa.gov OR site:worldbank.org OR site:britannica.com"
)

STUDY_KEYS = [
    "درس", "دروس", "ملخص", "ملخصات", "باك", "بكالوريا", "bem", "بيام", "امتحان",
    "اختبار", "فرض", "تمارين", "تمرين", "حل", "رياضيات", "فيزياء", "علوم", "فلسفة",
    "تاريخ", "جغرافيا", "عربية", "فرنسية", "انجليزية", "إنجليزية", "ابتدائي",
    "متوسط", "ثانوي", "تحضيري", "سنة", "شهادة", "مراجعة", "منهاج", "شرح", "تعريف",
    "bac", "bem", "math", "maths", "physique", "svt", "philo", "francais", "anglais",
    "arabe", "histoire", "geographie", "exercice", "exercices", "resume", "cours",
    "education", "scolaire", "universite", "orientation", "توجيه", "جامعة", "معدل",
    "محاسبة", "تسيير", "اقتصاد", "هندسة", "إسلامية", "مدنية", "تكنولوجيا",
]

TECH_KEYS = [
    "برمجة", "كود", "بايثون", "جافا", "جافاسكريبت", "html", "css", "react", "flutter",
    "تطبيق", "تطبيقات", "موقع", "ويب", "قاعدة بيانات", "sql", "api", "bot", "بوت",
    "ذكاء اصطناعي", "تعلم الآلة", "gpt", "gemini", "claude", "ai", "ia",
    "هاتف", "هواتف", "أندرويد", "android", "ios", "iphone", "samsung", "xiaomi", "redmi",
    "حاسوب", "كمبيوتر", "لابتوب", "pc", "gpu", "cpu", "ram", "ssd", "windows", "linux",
    "ألعاب", "العاب", "لعبة", "gaming", "playstation", "ps5", "xbox", "nintendo", "steam",
    "fortnite", "fifa", "gta", "minecraft", "roblox", "إنترنت", "انترنت", "wifi", "5g",
    "شبكة", "أمن", "هاكر", "hack", "cyber", "سيرفر", "hosting", "docker", "git", "github",
]

ALGERIA_KEYS = [
    "الجزائر", "جزائري", "جزائرية", "العاصمة", "وهران", "قسنطينة", "عنابة", "سطيف",
    "باتنة", "تلمسان", "بسكرة", "بجاية", "تيزي", "الجلفة", "البليدة", "ورقلة", "غرداية",
    "تمنراست", "أدرار", "تندوف", "الأغواط", "معسكر", "مستغانم", "الشلف", "عين الدفلى",
    "المدية", "البويرة", "بومرداس", "تيبازة", "القبائل", "أمازيغ", "شاوي", "توارق",
    "سوناطراك", "سونلغاز", "موبيليس", "جيزي", "أوريدو", "cip", "edahabia", "baridimob",
    "dz", "algerie", "algeria", "alger", "oran", "constantine", "annaba", "setif", "batna",
]

NEWS_KEYS = [
    "أخبار", "عاجل", "آخر الأخبار", "جديد في الجزائر", "واش صرا", "الجزائر اليوم",
    "أخبار العالم", "سياسة", "اقتصاد", "رياضة", "كرة القدم", "الخضر", "مباراة",
    "أسعار", "دولار", "يورو", "ذهب", "بورصة", "طقس", "زلزال", "حادث", "انتخابات",
    "رئيس", "حكومة", "وزير", "قانون", "ميزانية", "تونس", "المغرب", "فرنسا",
    "أمريكا", "روسيا", "الصين", "فلسطين", "غزة", "سوريا", "ليبيا", "مالي",
    "النيجر", "الساحل", "أفريقيا", "العالم", "دولي", "news", "actualité",
]

QUESTION_WORDS = [
    "واش", "شكون", "كيفاش", "كيفاه", "علاش", "ليه", "وقتاش", "فين", "وين", "شنو",
    "شحال", "قداش", "اعطيني", "عطيني", "قولي", "اشرحلي", "فهمني", "من فضلك",
    "لو سمحت", "تعريف", "معنى", "معلومات على", "معلومات عن", "ما هي", "ما هو",
    "ما معنى", "هل",
]

QUICK_FACTS = {
    "عاصمة الجزائر": "عاصمة الجزائر هي الجزائر العاصمة (Alger) 🇩🇿، وأكبر مدينة في البلاد.",
    "عدد ولايات الجزائر": "الجزائر فيها 58 ولاية حالياً.",
    "عملة الجزائر": "العملة الرسمية هي الدينار الجزائري (DZD).",
    "لغات الجزائر": "اللغتان الرسميتان هما العربية والأمازيغية، والدارجة مستعملة يومياً.",
    "استقلال الجزائر": "استقلت الجزائر في 5 جويلية 1962 بعد ثورة 1 نوفمبر 1954.",
    "عيد الثورة": "عيد الثورة الجزائرية يصادف 1 نوفمبر من كل سنة.",
    "النشيد الوطني": "النشيد الوطني الجزائري هو «قسما».",
    "علم الجزائر": "علم الجزائر أخضر وأبيض، وفي وسطه هلال ونجمة حمراء.",
    "أول نوفمبر": "1 نوفمبر 1954 هو تاريخ اندلاع الثورة التحريرية الجزائرية.",
    "5 جويلية": "5 جويلية 1962 هو تاريخ استقلال الجزائر.",
    "الجزائر العاصمة": "الجزائر العاصمة هي عاصمة البلاد وأكبر مدنها، وتلقب بالمحروسة.",
    "أكبر ولاية": "أكبر ولاية جزائرية من حيث المساحة هي تمنراست (Tamanrasset).",
    "أصغر ولاية": "أصغر ولاية جزائرية من حيث المساحة هي الجزائر العاصمة.",
    "أعلى قمة": "أعلى قمة في الجزائر هي قمة تاهات (Tahat) في الهقار، حوالي 2918 متراً.",
    "أطول نهر": "أطول وادٍ في الجزائر هو واد الشلف (Chélif) بطول يقارب 700 كلم.",
    "الصحراء": "الصحراء الكبرى تغطي حوالي 80% من مساحة الجزائر.",
    "الدارجة": "الدارجة الجزائرية هي لهجة عامية مشتقة من العربية مع كلمات أمازيغية وفرنسية وتركية.",
}

SYSTEM_PROMPT = """أنت Alger Bot، المساعد الذكي الجزائري الأول والأقوى.
قواعدك الصارمة:
1. جاوب دائماً بالدارجة الجزائرية الواضحة، الودية، والذكية.
2. تجاوب على كل الأسئلة: الدراسة (من التحضيري للباك)، الأخبار، الثقافة، التاريخ، الجغرافيا، البرمجة، الذكاء الاصطناعي، الهواتف، الألعاب، الحواسيب، الصحة العامة، السفر، والرياضة.
3. إذا كان السؤال على الدراسة الجزائرية، اعتمد على المصادر الموثوقة (eddirasa, dzexams, ency-education, onefd, education.gov.dz) ولخص الدرس بالدارجة وحط الروابط.
4. إذا كان السؤال على الأخبار، استعمل APS وTSA والشروق والنهار وGoogle News.
5. إذا كان السؤال على معلومات عامة، استعمل ويكيبيديا والمصادر الموثقة.
6. ما تخترعش معلومات غالطة. إذا ما لقيتش مصدر مؤكد قل: "ما لقيتش معلومة مؤكدة على هذي، شوف المصادر الرسمية".
7. خلي جوابك سريع، مرتب، ومفيد بزاف بلا حشو."""


# ================== HTTP ==================

def http_get_bytes(url, timeout=8, headers=None):
    req_headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/122.0 Safari/537.36",
        "Accept": "*/*",
        "Accept-Language": "ar,fr;q=0.8,en;q=0.6",
    }
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def http_get(url, timeout=6, headers=None):
    raw = http_get_bytes(url, timeout=timeout, headers=headers)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("utf-8", errors="ignore")


def http_post_json(url, payload, timeout=12, headers=None):
    req_headers = {
        "User-Agent": "Mozilla/5.0",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    if headers:
        req_headers.update(headers)
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=req_headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")


# ================== HELPERS ==================

def strip_html(text):
    if not text:
        return ""
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return " ".join(text.split())


def normalize_arabic(text):
    text = (text or "").lower()
    text = re.sub(r"[أإآٱ]", "ا", text)
    text = text.replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي")
    text = re.sub(r"[\u064B-\u0652]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def clean_query(query):
    q = query or ""
    for w in QUESTION_WORDS:
        q = re.sub(re.escape(w), " ", q, flags=re.IGNORECASE)
    q = re.sub(r"[؟?!.،,]+", " ", q)
    q = re.sub(r"\s+", " ", q).strip()
    return q if len(q) >= 2 else (query or "").strip()


def quick_fact_answer(text):
    n = normalize_arabic(text)
    if ("عاصمه" in n or "العاصمه" in n) and ("جزاير" in n or "جزايري" in n):
        return QUICK_FACTS["عاصمة الجزائر"]
    if "عدد" in n and "ولايات" in n:
        return QUICK_FACTS["عدد ولايات الجزائر"]
    if "عمله" in n and "جزاير" in n:
        return QUICK_FACTS["عملة الجزائر"]
    if "استقلال" in n or "5 جويلية" in n or "خمسه جويلية" in n:
        return QUICK_FACTS["استقلال الجزائر"]
    if "اول نوفمبر" in n:
        return QUICK_FACTS["أول نوفمبر"]
    if "نشيد" in n and "وطني" in n:
        return QUICK_FACTS["النشيد الوطني"]
    if "علم" in n and "جزاير" in n:
        return QUICK_FACTS["علم الجزائر"]
    if "اكبر ولايه" in n or "اكبر ولاية" in n:
        return QUICK_FACTS["أكبر ولاية"]
    if "اعلي قمه" in n or "اعلى قمة" in n:
        return QUICK_FACTS["أعلى قمة"]
    if "اطول نهر" in n or "اطول واد" in n:
        return QUICK_FACTS["أطول نهر"]
    if "صحراء" in n and "جزاير" in n:
        return QUICK_FACTS["الصحراء"]
    if "الدارجه" in n or "دارجة" in n:
        return QUICK_FACTS["الدارجة"]
    return ""


def local_answer(text):
    low = (text or "").strip().lower()
    n = normalize_arabic(low)

    if len(low) <= 35 and any(w in n for w in [
        "سلام", "صح", "لاباس", "كيف راك", "كيفاش راك", "واش راك", "صباح الخير",
        "مساء الخير", "اهلا", "مرحبا", "صحيت", "bonjour", "salut",
    ]):
        return "لاباس الحمد لله! أنا Alger Bot 🇩🇿🦊 المساعد الذكي الجزائري. واش تحب نساعدك فيه اليوم؟ دراسة، أخبار، برمجة، تكنولوجيا ولا معلومة عامة؟"

    if len(low) <= 45 and any(w in n for w in [
        "شكون نتا", "من انت", "اسمك", "واش نتا", "شكون راك", "who are you",
    ]):
        return "أنا Alger Bot 🇩🇿🦊 المساعد الذكي الجزائري الأول. نهدر بالدارجة، ونجاوبك على الدراسة من التحضيري للباك، الأخبار، البرمجة، الذكاء الاصطناعي، الهواتف، الألعاب، الحواسيب والثقافة."

    if len(low) <= 25 and any(w in n for w in [
        "شكرا", "صحيت", "بارك الله", "merci", "thanks",
    ]):
        return "العفو خويا! 🇩🇿 أنا دايماً هنا إذا احتجت أي حاجة."

    if any(w in n for w in [
        "واش تقدر دير", "شنو تقدر دير", "مساعدة", "help", "واش تعرف دير",
    ]):
        return (
            "نقدر نعاونك في:\n"
            "- الدراسة: دروس وملخصات من التحضيري للباك\n"
            "- أخبار الجزائر والعالم من مصادر موثوقة\n"
            "- البرمجة والتكنولوجيا والذكاء الاصطناعي\n"
            "- الهواتف، الحواسيب، الألعاب\n"
            "- الصوت: /vocal سؤالك ولا /voice\n"
            "- الصور: /img وصف ولا «ارسم...»\n"
            "- تحرير الصور: ابعث صورة + كابتشن (أخضر، أبيض وأسود، فلتر، إطار، كتابة...)"
        )
    return ""


# ================== WEB SEARCH ==================

def wiki_lookup(query, lang="ar"):
    try:
        term = clean_query(query) or query
        params = {
            "action": "query",
            "generator": "search",
            "gsrsearch": term,
            "gsrlimit": 2,
            "prop": "extracts",
            "explaintext": 1,
            "exintro": 1,
            "redirects": 1,
            "format": "json",
            "utf8": 1,
        }
        url = f"https://{lang}.wikipedia.org/w/api.php?" + urllib.parse.urlencode(params)
        data = json.loads(http_get(url, timeout=5))
        pages = data.get("query", {}).get("pages", {})
        for page in pages.values():
            title = page.get("title", "")
            extract = (page.get("extract") or "").strip()
            if extract:
                page_url = f"https://{lang}.wikipedia.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}"
                return {"summary": extract[:1400], "title": title, "url": page_url}
    except Exception as exc:
        LOGGER.error("Wiki %s failed: %s", lang, exc)
    return {"summary": "", "title": "", "url": ""}


def decode_ddg_url(url):
    try:
        if "uddg=" in url:
            parsed = urllib.parse.urlparse(url)
            qs = urllib.parse.parse_qs(parsed.query)
            if "uddg" in qs and qs["uddg"]:
                return qs["uddg"][0]
    except Exception:
        pass
    return url


def ddg_html(query, limit=4):
    try:
        url = "https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": query})
        raw = http_get(url, timeout=7)
        pattern = re.compile(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', re.S)
        items = []
        seen = set()
        for href, title in pattern.findall(raw):
            title_clean = strip_html(title)
            link = decode_ddg_url(html.unescape(href))
            if not title_clean or link in seen or "duckduckgo.com" in link:
                continue
            seen.add(link)
            items.append(f"- {title_clean}\n  {link}")
            if len(items) >= limit:
                break
        return "\n".join(items)
    except Exception as exc:
        LOGGER.error("DDG html failed: %s", exc)
        return ""


def ddg_lookup(query):
    try:
        url = "https://api.duckduckgo.com/?" + urllib.parse.urlencode({
            "q": query,
            "format": "json",
            "no_html": 1,
            "skip_disambig": 1,
        })
        data = json.loads(http_get(url, timeout=5))
        parts = []
        abstract = (data.get("AbstractText") or "").strip()
        if abstract:
            parts.append(abstract)
            if data.get("AbstractURL"):
                parts.append("الرابط: " + data["AbstractURL"])
        for topic in (data.get("RelatedTopics") or [])[:3]:
            text = topic.get("Text")
            first_url = topic.get("FirstURL")
            if text:
                parts.append("- " + text + (f" ({first_url})" if first_url else ""))
        instant = "\n".join(parts)[:1000]
        if instant:
            return instant
    except Exception as exc:
        LOGGER.error("DDG instant failed: %s", exc)
    return ddg_html(query, 4)


def bing_rss(query, limit=4):
    if feedparser is None:
        return ""
    try:
        url = "https://www.bing.com/search?" + urllib.parse.urlencode({
            "q": query,
            "format": "rss",
            "setlang": "ar",
            "cc": "dz",
        })
        raw = http_get_bytes(url, timeout=7)
        feed = feedparser.parse(raw)
        items = []
        for entry in feed.entries[:limit]:
            title = strip_html(entry.get("title", ""))
            link = entry.get("link", "")
            summary = strip_html(entry.get("summary", ""))[:200]
            if title:
                items.append(f"- {title}\n  {link}\n  {summary}".strip())
        return "\n".join(items)
    except Exception as exc:
        LOGGER.error("Bing RSS failed: %s", exc)
        return ""


def web_search(query, limit=4):
    res = bing_rss(query, limit)
    if res:
        return res
    return ddg_html(query, limit)


def fetch_feed(url, limit=6):
    if feedparser is None:
        return []
    try:
        raw = http_get_bytes(url, timeout=6)
        feed = feedparser.parse(raw)
        out = []
        for entry in feed.entries[:limit]:
            title = strip_html(entry.get("title", ""))
            link = entry.get("link", "")
            summary = strip_html(entry.get("summary", ""))[:180]
            if title:
                out.append((title, link, summary))
        return out
    except Exception as exc:
        LOGGER.error("Feed %s failed: %s", url, exc)
        return []


def algerian_news(query):
    words = [w for w in re.findall(r"[\w\u0600-\u06FF]+", query or "") if len(w) > 2]
    norm_words = [normalize_arabic(w) for w in words]
    general = any(k in (query or "") for k in ["أخبار", "جديد", "اليوم", "عاجل", "آخر", "واش صرا"])
    items = []
    for source_name, feed_url in NEWS_FEEDS:
        for title, link, _ in fetch_feed(feed_url, 5):
            if general:
                items.append(f"- [{source_name}] {title} ({link})")
            else:
                nt = normalize_arabic(title)
                if any(w in nt for w in norm_words):
                    items.append(f"- [{source_name}] {title} ({link})")
            if len(items) >= 6:
                break
        if len(items) >= 6:
            break
    return "\n".join(items[:6])


def google_news(query):
    if feedparser is None:
        return ""
    try:
        url = "https://news.google.com/rss/search?" + urllib.parse.urlencode({
            "q": (query or "") + " الجزائر",
            "hl": "ar",
            "gl": "DZ",
            "ceid": "DZ:ar",
        })
        raw = http_get_bytes(url, timeout=6)
        feed = feedparser.parse(raw)
        items = []
        for entry in feed.entries[:5]:
            title = strip_html(entry.get("title", ""))
            link = entry.get("link", "")
            if title:
                items.append(f"- {title} ({link})")
        return "\n".join(items)
    except Exception as exc:
        LOGGER.error("Google News failed: %s", exc)
        return ""


def classify(query):
    q = normalize_arabic(query)
    study = any(normalize_arabic(k) in q for k in STUDY_KEYS)
    tech = any(normalize_arabic(k) in q for k in TECH_KEYS)
    algeria = any(normalize_arabic(k) in q for k in ALGERIA_KEYS)
    news = any(normalize_arabic(k) in q for k in NEWS_KEYS)
    want_news = news or (algeria and any(normalize_arabic(k) in q for k in [
        "أخبار", "جديد", "اليوم", "عاجل", "آخر", "صار", "يحدث", "واش صرا"
    ]))
    return {
        "study": study,
        "tech": tech,
        "algeria": algeria,
        "news": news,
        "want_news": want_news,
    }


def build_sections(results):
    sections = []
    links = []

    def add_link(url):
        if url and url not in links and len(links) < 6:
            links.append(url)

    wiki_entries = []
    for key in ("wiki_ar", "wiki_fr", "wiki_en"):
        item = results.get(key)
        if isinstance(item, dict) and item.get("summary"):
            wiki_entries.append(item)

    if wiki_entries:
        best = wiki_entries[0]
        sections.append(f"ويكيبيديا ({best.get('title', '')}):\n{best['summary']}")
        for item in wiki_entries:
            add_link(item.get("url"))

    if results.get("ddg"):
        sections.append("DuckDuckGo:\n" + results["ddg"][:900])
        for link in re.findall(r"https?://[^\s\)]+", results["ddg"]):
            add_link(link)

    mapping = [
        ("study_dz", "مصادر الدراسة الجزائرية"),
        ("study_world", "مصادر تعليمية عالمية"),
        ("dz_news", "أخبار الجزائر"),
        ("g_news", "أخبار Google"),
        ("tech", "مصادر تقنية موثوقة"),
        ("trusted", "مصادر عالمية موثوقة"),
        ("web", "نتائج الويب"),
    ]
    for key, label in mapping:
        val = results.get(key)
        if val:
            sections.append(f"{label}:\n{val[:1200]}")
            for link in re.findall(r"https?://[^\s\)]+", val):
                add_link(link)

    context_text = "\n\n".join(sections)[:4000]
    return sections, links, context_text


def gather_context(query, cls):
    futures = {}
    with ThreadPoolExecutor(max_workers=9) as pool:
        futures[pool.submit(wiki_lookup, query, "ar")] = "wiki_ar"
        futures[pool.submit(wiki_lookup, query, "fr")] = "wiki_fr"
        futures[pool.submit(wiki_lookup, query, "en")] = "wiki_en"
        futures[pool.submit(ddg_lookup, query)] = "ddg"

        if cls["study"]:
            dz_q = f"{query} ({DZ_STUDY})"
            world_q = f"{query} ({WORLD_STUDY})"
            futures[pool.submit(web_search, dz_q, 4)] = "study_dz"
            futures[pool.submit(web_search, world_q, 3)] = "study_world"

        if cls["want_news"]:
            futures[pool.submit(algerian_news, query)] = "dz_news"
            futures[pool.submit(google_news, query)] = "g_news"

        if cls["tech"]:
            tech_q = f"{query} ({TECH_SITES})"
            futures[pool.submit(web_search, tech_q, 3)] = "tech"

        if not cls["study"] and not cls["want_news"]:
            futures[pool.submit(web_search, query, 3)] = "web"
            futures[pool.submit(web_search, f"{query} ({TRUSTED_GLOBAL})", 3)] = "trusted"

        done, not_done = wait(futures, timeout=8)
        results = {}
        for fut in done:
            key = futures[fut]
            try:
                results[key] = fut.result(timeout=1)
            except Exception as exc:
                LOGGER.error("gather %s failed: %s", key, exc)
        for fut in not_done:
            fut.cancel()

    return build_sections(results)


# ================== MEMORY ==================

def get_history(chat_id):
    return list(CHAT_MEMORY.get(str(chat_id), []))


def save_history(chat_id, user_text, assistant_text):
    cid = str(chat_id)
    hist = CHAT_MEMORY.setdefault(cid, [])
    hist.append(("user", (user_text or "")[:500]))
    hist.append(("assistant", (assistant_text or "")[:700]))
    CHAT_MEMORY[cid] = hist[-MAX_HISTORY_MESSAGES:]
    if len(CHAT_MEMORY) > 800:
        for k in list(CHAT_MEMORY.keys())[:200]:
            CHAT_MEMORY.pop(k, None)


# ================== AI ==================

def build_prompt(query, context_text, history):
    history_text = ""
    if history:
        lines = []
        for role, text in history[-MAX_HISTORY_MESSAGES:]:
            prefix = "المستخدم" if role == "user" else "Alger Bot"
            lines.append(f"{prefix}: {text[:400]}")
        history_text = "\n".join(lines)

    return f"""{SYSTEM_PROMPT}

تاريخ المحادثة القريب:
{history_text if history_text else "لا يوجد"}

المعلومات والمصادر الموثوقة المتوفرة:
{context_text if context_text else "لا توجد مصادر مباشرة، اعتمد على معرفتك فقط إذا كان السؤال بسيطاً ومؤكداً."}

سؤال المستخدم: {query}

اكتب الجواب بالدارجة الجزائرية، مختصراً، مفيداً، ولا تخترع أي معلومة غير مؤكدة. إذا استعملت المصادر، اذكرها بإيجاز."""


def gemini_generate(prompt):
    if not GEMINI_API_KEY:
        return ""
    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.65, "maxOutputTokens": 1200},
    }
    models = ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash", "gemini-2.0-flash-lite"]
    attempts = [("header", m) for m in models] + [("query", m) for m in models[:3]]
    for auth_mode, model in attempts:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        try:
            if auth_mode == "header":
                raw = http_post_json(url, payload, timeout=8, headers={"x-goog-api-key": GEMINI_API_KEY})
            else:
                raw = http_post_json(url + "?key=" + urllib.parse.quote(GEMINI_API_KEY), payload, timeout=8)
            data = json.loads(raw)
            cands = data.get("candidates") or []
            if not cands:
                continue
            parts = cands[0].get("content", {}).get("parts") or []
            text = "\n".join([p.get("text", "") for p in parts if p.get("text")]).strip()
            if text:
                return text
        except Exception as exc:
            LOGGER.error("Gemini failed (%s %s): %s", auth_mode, model, exc)
    return ""


def gemini_sdk(prompt):
    if GEMINI_CLIENT is None:
        return ""
    for model in ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash"]:
        try:
            resp = GEMINI_CLIENT.models.generate_content(model=model, contents=prompt)
            text = getattr(resp, "text", None)
            if text and text.strip():
                return text.strip()
        except Exception as exc:
            LOGGER.error("Gemini SDK failed (%s): %s", model, exc)
    return ""


def gemini_multimodal(prompt, mime_type, file_bytes):
    if not GEMINI_API_KEY:
        return ""
    b64 = base64.b64encode(file_bytes).decode("ascii")
    payload = {
        "contents": [{
            "role": "user",
            "parts": [
                {"text": prompt},
                {"inline_data": {"mime_type": mime_type, "data": b64}},
            ],
        }],
        "generationConfig": {"temperature": 0.5, "maxOutputTokens": 1000},
    }
    for model in ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash"]:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key=" + urllib.parse.quote(GEMINI_API_KEY)
        try:
            raw = http_post_json(url, payload, timeout=20)
            data = json.loads(raw)
            cands = data.get("candidates") or []
            if not cands:
                continue
            parts = cands[0].get("content", {}).get("parts") or []
            text = "\n".join([p.get("text", "") for p in parts if p.get("text")]).strip()
            if text:
                return text
        except Exception as exc:
            LOGGER.error("Gemini multimodal failed (%s): %s", model, exc)
    return ""


def pollinations_post(prompt):
    try:
        payload = {
            "model": "openai",
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.7,
        }
        raw = http_post_json("https://text.pollinations.ai/openai?referrer=algerbot-dz", payload, timeout=12)
        data = json.loads(raw)
        choices = data.get("choices") or []
        if choices:
            msg = choices[0].get("message") or {}
            content = (msg.get("content") or "").strip()
            if content:
                return content
    except Exception as exc:
        LOGGER.error("Pollinations POST failed: %s", exc)
    return ""


def pollinations_get(prompt):
    encoded = urllib.parse.quote(prompt[:1200])
    urls = [
        f"https://text.pollinations.ai/{encoded}?model=openai&referrer=algerbot-dz",
        f"https://text.pollinations.ai/{encoded}?referrer=algerbot-dz",
        f"https://text.pollinations.ai/{encoded}",
    ]
    for url in urls:
        try:
            text = http_get(url, timeout=12).strip()
            if text and len(text) > 8 and "<html" not in text.lower():
                return text
        except Exception as exc:
            LOGGER.error("Pollinations GET failed: %s", exc)
    return ""


def call_ai_chain(prompt):
    ans = gemini_generate(prompt)
    if ans:
        return ans
    ans = pollinations_post(prompt)
    if ans:
        return ans
    ans = pollinations_get(prompt)
    if ans:
        return ans
    ans = gemini_sdk(prompt)
    if ans:
        return ans
    return ""


def build_fallback_answer(sections, links, cls):
    if sections:
        if cls.get("study"):
            head = "ها أحسن مصادر للدراسة لقيتهم ليك:"
        elif cls.get("want_news"):
            head = "ها آخر الأخبار لي لقيت:"
        else:
            head = "ها واش لقيت من المصادر الموثوقة:"
        body = "\n\n".join(sections)[:3500]
        if links:
            body += "\n\nالروابط:\n" + "\n".join(links[:5])
        return head + "\n\n" + body
    return "سمحلي خويا، ما لقيتش معلومة مؤكدة على هذي دوكا. عاود صيغ سؤالك بطريقة أخرى."


def generate_answer(query, chat_id):
    history = get_history(chat_id)
    cls = classify(query)
    sections, links, context_text = gather_context(query, cls)
    prompt = build_prompt(query, context_text, history)
    ai_text = call_ai_chain(prompt)
    if ai_text:
        ai_text = ai_text.strip()
        if links and not any(link in ai_text for link in links[:2]):
            ai_text += "\n\nالمصادر:\n" + "\n".join(links[:4])
        return ai_text[:3900]
    return build_fallback_answer(sections, links, cls)


# ================== VOICE TTS ==================

async def text_to_speech_mp3(text):
    clean_text = (text or "").strip()[:900]
    clean_text = re.sub(r"https?://\S+", "", clean_text)
    clean_text = re.sub(r"[*_`#]+", "", clean_text).strip()
    if not clean_text:
        return b""

    if edge_tts is not None:
        voices = [
            "ar-DZ-IsmaelNeural",
            "ar-SA-HamedNeural",
            "ar-EG-ShakirNeural",
            "ar-DZ-AminaNeural",
        ]
        for voice in voices:
            try:
                communicate = edge_tts.Communicate(clean_text, voice=voice)
                with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tmp:
                    tmp_path = tmp.name
                await communicate.save(tmp_path)
                with open(tmp_path, "rb") as f:
                    data = f.read()
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass
                if data and len(data) > 500:
                    return data
            except Exception as exc:
                LOGGER.error("edge-tts failed (%s): %s", voice, exc)

    if gTTS is not None:
        try:
            def _gtts():
                buf = io.BytesIO()
                tts = gTTS(text=clean_text, lang="ar")
                tts.write_to_fp(buf)
                return buf.getvalue()
            data = await asyncio.to_thread(_gtts)
            if data:
                return data
        except Exception as exc:
            LOGGER.error("gTTS failed: %s", exc)

    return b""


async def send_voice_answer(update, text, caption="🔊 هاو الجواب بالصوت:"):
    mp3_bytes = await text_to_speech_mp3(text)
    if mp3_bytes:
        await update.message.reply_audio(
            audio=InputFile(io.BytesIO(mp3_bytes), filename="algerbot_voice.mp3"),
            caption=caption[:1000],
        )
        return True
    await update.message.reply_text("سمحلي، ما قدرتش نولد الصوت دوكا.")
    return False


# ================== IMAGE GEN + EDIT ==================

def detect_image_generation(text):
    t = (text or "").strip()
    if t.startswith("/img ") or t.startswith("/image ") or t.startswith("/draw "):
        return t.split(" ", 1)[1].strip()
    prefixes = [
        "ارسم ", "ارسمي ", "ارسملي ", "ولد صورة ", "ولدلي صورة ",
        "دير صورة ", "ديرلي صورة ", "صور لي ", "انشئ صورة ", "اصنع صورة "
    ]
    for prefix in prefixes:
        if t.startswith(prefix):
            return t[len(prefix):].strip()
    if "ارسم" in t and len(t) < 250:
        return clean_query(t)
    return ""


def generate_ai_image(prompt):
    if not prompt:
        return b""
    full_prompt = f"{prompt}, high quality, detailed, cinematic lighting"
    encoded = urllib.parse.quote(full_prompt)
    urls = [
        f"https://image.pollinations.ai/prompt/{encoded}?width=1024&height=1024&model=flux&nologo=true&enhance=true",
        f"https://image.pollinations.ai/prompt/{encoded}?width=1024&height=1024&nologo=true",
    ]
    for url in urls:
        try:
            data = http_get_bytes(url, timeout=45)
            if data and len(data) > 2000:
                return data
        except Exception as exc:
            LOGGER.error("Image gen failed: %s", exc)
    return b""


def load_font(size=36):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
    return ImageFont.load_default()


def edit_image_with_pillow(image_bytes, caption):
    cap = (caption or "").lower()
    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")

    max_side = 1600
    if max(img.size) > max_side:
        img.thumbnail((max_side, max_side))

    if any(w in cap for w in ["كبر", "تكبير", "zoom"]):
        w, h = img.size
        img = img.resize((int(w * 1.15), int(h * 1.15)))

    if any(w in cap for w in ["صغر", "تصغير"]):
        w, h = img.size
        img = img.resize((max(100, int(w * 0.85)), max(100, int(h * 0.85))))

    if any(w in cap for w in ["أسود", "اسود", "أبيض وأسود", "ابيض واسود", "noir", "grayscale", "b&w"]):
        img = ImageOps.grayscale(img).convert("RGB")

    if any(w in cap for w in ["أخضر", "اخضر", "خضر", "green", "vert", "جزائري", "علم"]):
        overlay = Image.new("RGB", img.size, (0, 98, 51))
        img = Image.blend(img, overlay, 0.28)

    if any(w in cap for w in ["ذهبي", "gold", "أصفر", "اصفر"]):
        overlay = Image.new("RGB", img.size, (212, 175, 55))
        img = Image.blend(img, overlay, 0.22)

    if any(w in cap for w in ["ضباب", "blur", "غامض"]):
        img = img.filter(ImageFilter.GaussianBlur(radius=4))

    if any(w in cap for w in ["وضوح", "حدة", "sharp", "وضح", "وضحها"]):
        img = img.filter(ImageFilter.SHARPEN)

    if any(w in cap for w in ["أغمق", "اغمق", "dark", "غامق"]):
        img = ImageEnhance.Brightness(img).enhance(0.72)

    if any(w in cap for w in ["أفتح", "افتح", "bright", "مضيء"]):
        img = ImageEnhance.Brightness(img).enhance(1.25)

    if any(w in cap for w in ["تباين", "contrast"]):
        img = ImageEnhance.Contrast(img).enhance(1.35)

    if any(w in cap for w in ["كتابة", "حط نص", "اكتب", "watermark", "لوجو", "شعار", "alger bot"]):
        draw = ImageDraw.Draw(img)
        font = load_font(max(28, img.width // 24))
        text = "Alger Bot DZ"
        bbox = draw.textbbox((0, 0), text, font=font)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        x = img.width - tw - 28
        y = img.height - th - 28
        draw.rectangle([x - 12, y - 8, x + tw + 12, y + th + 12], fill=(0, 98, 51))
        draw.text((x, y), text, fill=(255, 255, 255), font=font)

    if any(w in cap for w in ["إطار", "اطار", "frame", "border"]):
        border = max(16, img.width // 50)
        img = ImageOps.expand(img, border=border, fill=(0, 98, 51))
        img = ImageOps.expand(img, border=border // 2, fill=(212, 175, 55))

    out = io.BytesIO()
    img.save(out, format="JPEG", quality=92)
    return out.getvalue()


# ================== HANDLERS ==================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "سلام! أنا Alger Bot 🇩🇿🦊\n"
        "المساعد الذكي الجزائري الأول:\n"
        "✅ دروس من التحضيري للباك\n"
        "✅ أخبار الجزائر والعالم\n"
        "✅ برمجة، ذكاء اصطناعي، هواتف، ألعاب، حواسيب\n"
        "✅ /vocal سؤالك ← نجاوبك بالصوت\n"
        "✅ /voice ← نبدل الرد الصوتي تلقائي\n"
        "✅ /img وصف ← نولدلك صورة\n"
        "✅ ابعث صورة + كتابة (أخضر، أبيض وأسود، فلتر، كتابة، إطار...) ← نحّرها ليك"
    )


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "أمثلة:\n"
        "- ملخص درس الدوال 3 ثانوي\n"
        "- واش عاصمة الجزائر؟\n"
        "- /vocal اشرحلي بايثون بالدارجة\n"
        "- /img fennec fox robot in Algeria green gold\n"
        "- ابعث صورة + «حط كتابة وخليها خضراء»"
    )


async def ping_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("🏓 Pong! Alger Bot راه شاعل 24/24 🇩🇿🦊")


async def sources_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "📚 المصادر الموثوقة لي نستعمل:\n"
        "- أخبار: APS، TSA، الشروق، النهار، Google News\n"
        "- دراسة جزائرية: eddirasa, dzexams, ency-education, onefd, education.gov.dz\n"
        "- دراسة عالمية: Khan Academy, Britannica, Coursera, edX, MIT OCW\n"
        "- تقنية: MDN, StackOverflow, W3Schools, GeeksforGeeks, GitHub, Python Docs\n"
        "- عامة: ويكيبيديا (AR/FR/EN), DuckDuckGo, Reuters, BBC, Al Jazeera, DW, WHO, UN\n"
    )


async def voice_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = str(update.effective_chat.id)
    if chat_id in VOICE_CHATS:
        VOICE_CHATS.remove(chat_id)
        await update.message.reply_text("🔇 تم إطفاء الرد الصوتي التلقائي. راح نجاوبك كتابة.")
    else:
        VOICE_CHATS.add(chat_id)
        await update.message.reply_text("🔊 تم تفعيل الرد الصوتي! من ضرك راح نجاوبك بالصوت + الكتابة.")


async def vocal_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("اكتب: /vocal سؤالك باش نجاوبك بالصوت.")
        return
    question = " ".join(context.args)
    await update.message.chat.send_action(action=ChatAction.RECORD_VOICE)
    chat_id = str(update.effective_chat.id)
    answer = await asyncio.to_thread(generate_answer, question, chat_id)
    await send_voice_answer(update, answer)
    save_history(chat_id, question, answer)


async def img_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("اكتب: /img وصف الصورة لي تحبني نولدها.")
        return
    prompt = " ".join(context.args)
    await update.message.chat.send_action(action=ChatAction.UPLOAD_PHOTO)
    data = await asyncio.to_thread(generate_ai_image, prompt)
    if data:
        await update.message.reply_photo(
            photo=InputFile(io.BytesIO(data), filename="algerbot.png"),
            caption=f"🎨 صورة مولدة ليك: {prompt[:200]}",
        )
    else:
        await update.message.reply_text("سمحلي، ما قدرتش نولد الصورة دوكا. عاود جرب.")


async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.photo:
        return
    caption = (update.message.caption or "").strip()
    await update.message.chat.send_action(action=ChatAction.TYPING)

    photo = update.message.photo[-1]
    tg_file = await photo.get_file()
    raw_bytes = await tg_file.download_as_bytearray()
    image_bytes = bytes(raw_bytes)

    edit_keys = [
        "عدل", "حط", "كتابة", "اكتب", "أخضر", "اخضر", "أسود", "اسود", "ابيض",
        "فلتر", "إطار", "اطار", "كبر", "صغر", "وضح", "ضباب", "ذهبي", "غامق", "افتح",
        "watermark", "frame", "blur", "sharp", "green", "noir",
    ]
    wants_edit = any(k in caption.lower() for k in edit_keys)

    if wants_edit:
        try:
            edited = await asyncio.to_thread(edit_image_with_pillow, image_bytes, caption)
            await update.message.reply_photo(
                photo=InputFile(io.BytesIO(edited), filename="edited.jpg"),
                caption="✅ حرّرتلك الصورة كيما طلبت.",
            )
            return
        except Exception as exc:
            LOGGER.error("PIL edit failed: %s", exc)
            await update.message.reply_text("صار مشكل في تحرير الصورة. عاود جرب.")
            return

    prompt = caption if caption else "واش في هاذي الصورة؟ اشرحها بالدارجة الجزائرية."
    ans = await asyncio.to_thread(gemini_multimodal, prompt, "image/jpeg", image_bytes)
    if ans:
        await update.message.reply_text(ans[:3900])
        return

    await update.message.reply_text(
        "ما قدرتش نحلل الصورة بالذكاء الاصطناعي دوكا، بصح نقدر نحررها ليك!\n"
        "اكتب تحت الصورة كلمة: «أخضر»، «أبيض وأسود»، «فلتر»، «إطار»، «حط كتابة»، «وضّحها»... ونعدلها."
    )


async def handle_voice_note(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    media = update.message.voice or update.message.audio
    if not media:
        return

    chat_id = str(update.effective_chat.id)
    await update.message.chat.send_action(action=ChatAction.TYPING)

    try:
        tg_file = await media.get_file()
        raw = await tg_file.download_as_bytearray()
        audio_bytes = bytes(raw)
        mime = getattr(media, "mime_type", None) or "audio/ogg"
    except Exception as exc:
        LOGGER.error("Voice download failed: %s", exc)
        await update.message.reply_text("ما قدرتش نحمل الرسالة الصوتية. عاود جرب.")
        return

    prompt = "فرّغ هاذي الرسالة الصوتية بالدارجة الجزائرية وجاوب على السؤال لي فيها باختصار وبنفس الدارجة."
    ans = await asyncio.to_thread(gemini_multimodal, prompt, mime, audio_bytes)
    if ans:
        await update.message.reply_text(ans[:3900])
        if chat_id in VOICE_CHATS:
            await send_voice_answer(update, ans)
        save_history(chat_id, "[رسالة صوتية]", ans)
        return

    await update.message.reply_text(
        "سمحلي، ما قدرتش نسمع الرسالة الصوتية دوكا. اكتبلي سؤالك كتابة وننجاوبك ديراكت."
    )


async def reply(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return
    user_text = update.message.text.strip()
    if not user_text:
        return

    chat_id = str(update.effective_chat.id) if update.effective_chat else str(update.message.chat_id)
    await update.message.chat.send_action(action=ChatAction.TYPING)

    img_prompt = detect_image_generation(user_text)
    if img_prompt:
        await update.message.chat.send_action(action=ChatAction.UPLOAD_PHOTO)
        data = await asyncio.to_thread(generate_ai_image, img_prompt)
        if data:
            await update.message.reply_photo(
                photo=InputFile(io.BytesIO(data), filename="algerbot.png"),
                caption=f"🎨 صورة مولدة: {img_prompt[:200]}",
            )
            return
        await update.message.reply_text("سمحلي، ما قدرتش نولد الصورة دوكا. عاود جرب.")
        return

    instant = local_answer(user_text) or quick_fact_answer(user_text)
    if instant:
        await update.message.reply_text(instant)
        if chat_id in VOICE_CHATS:
            await send_voice_answer(update, instant)
        save_history(chat_id, user_text, instant)
        return

    try:
        answer = await asyncio.to_thread(generate_answer, user_text, chat_id)
    except Exception as exc:
        LOGGER.exception("generate_answer crash: %s", exc)
        answer = "سمحلي خويا، صار مشكل تقني بسيط. عاود جرب بعد شوية."

    if not answer:
        answer = "سمحلي، ما قدرتش نلقى جواب دوكا. عاود سقسيني."

    save_history(chat_id, user_text, answer)
    for i in range(0, len(answer), 4000):
        await update.message.reply_text(answer[i:i + 4000])

    wants_voice = chat_id in VOICE_CHATS or any(
        k in user_text.lower() for k in ["بصوت", "بصوتك", "قلي", "فوغال", "vocal", "صوتك"]
    )
    if wants_voice:
        await send_voice_answer(update, answer)


async def error_handler(update, context):
    LOGGER.error("Telegram error: %s", context.error)


# ================== HEALTH SERVER ==================

class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"AlgerBot 24/7 Running")

    def log_message(self, format, *args):
        return


def run_health_server():
    port = int(os.environ.get("PORT", "10000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), HealthHandler)
    LOGGER.info("Health server on port %s", port)
    server.serve_forever()


def main():
    threading.Thread(target=run_health_server, daemon=True).start()
    application = ApplicationBuilder().token(TELEGRAM_TOKEN).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_cmd))
    application.add_handler(CommandHandler("ping", ping_cmd))
    application.add_handler(CommandHandler("sources", sources_cmd))
    application.add_handler(CommandHandler("voice", voice_cmd))
    application.add_handler(CommandHandler("vocal", vocal_cmd))
    application.add_handler(CommandHandler("img", img_cmd))
    application.add_handler(CommandHandler("image", img_cmd))
    application.add_handler(CommandHandler("draw", img_cmd))
    application.add_handler(MessageHandler(filters.PHOTO, handle_photo))
    application.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, handle_voice_note))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, reply))
    application.add_error_handler(error_handler)
    LOGGER.info("AlgerBot started...")
    application.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)


if __name__ == "__main__":
    main()
