import os
import re
import io
import json
import base64
import html
import logging
import threading
import urllib.request
import urllib.parse
import asyncio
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

try:
    import feedparser
except Exception:
    feedparser = None

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
LOGGER = logging.getLogger("AlgerBotV6")

TELEGRAM_TOKEN = (os.environ.get("TELEGRAM_TOKEN") or "").strip().strip('"').strip("'")
GEMINI_API_KEY = (os.environ.get("GEMINI_API_KEY") or "").strip().strip('"').strip("'")

if not TELEGRAM_TOKEN:
    raise RuntimeError("TELEGRAM_TOKEN missing in Render Environment")

CHAT_MEMORY = {}
MAX_HISTORY = 8

NEWS_FEEDS = [
    ("APS", "https://www.aps.dz/ar/economie?format=feed&type=rss"),
    ("TSA", "https://www.tsa-algerie.com/feed/"),
    ("الشروق", "https://www.echoroukonline.com/feed"),
    ("النهار", "https://www.ennaharonline.com/feed"),
]

DZ_STUDY = (
    "site:eddirasa.com OR site:dzexams.com OR site:ency-education.com OR "
    "site:onefd.edu.dz OR site:education.gov.dz"
)
WORLD_STUDY = (
    "site:khanacademy.org OR site:britannica.com OR site:coursera.org OR "
    "site:edx.org OR site:openclassrooms.com"
)
TECH_SITES = (
    "site:developer.mozilla.org OR site:stackoverflow.com OR site:w3schools.com OR "
    "site:geeksforgeeks.org OR site:docs.python.org OR site:github.com"
)

SYSTEM_PROMPT = """أنت Alger Bot، المساعد الذكي الجزائري الأول والأقوى، كيما Gemini وDeepSeek بالضبط.
قواعدك الصارمة:
1. تهدر وتجاوب 100% بالدارجة الجزائرية الواضحة (واش راك، كيفاش، علاه، شحال، دوكا، بزاف، مليح، هايل، بصح، خاطر، درك، ياو...).
2. تفكّر مليح قبل ما تجاوب (DeepThink) ومن بعد عطي جواب نهائي مختصر، ذكي، ومفيد.
3. تعرف كلش: الدراسة من التحضيري للباك، الأخبار الجزائرية والعالمية، الجغرافيا، الطبيعة والحيوانات، التاريخ، الثقافة، الرياضة، الصحة، البرمجة، الذكاء الاصطناعي، الهواتف، الألعاب، الحواسيب، التكنولوجيا، وأي سؤال عام.
4. إذا كان عندك مصادر من الويب استعملها، وإذا ما كانش جاوب من معرفتك مباشرة كيما Gemini.
5. ممنوع تقول "ما نعرفش" ولا "ما لقيتش معلومة مؤكدة". جاوب دائماً. وإذا السؤال ناقص ولا غامض بزاف قل: "عاود صيغ السؤال مليح باش نفهمك".
6. خلي جوابك سريع، مرتب، وبالدارجة."""

QUICK_FACTS = {
    "عاصمة الجزائر": "عاصمة الجزائر هي الجزائر العاصمة (Alger) 🇩🇿، وأكبر مدينة في البلاد.",
    "عدد ولايات الجزائر": "الجزائر فيها 58 ولاية حالياً.",
    "عملة الجزائر": "العملة الرسمية هي الدينار الجزائري (DZD).",
    "استقلال الجزائر": "استقلت الجزائر في 5 جويلية 1962 بعد ثورة 1 نوفمبر 1954.",
    "النشيد الوطني": "النشيد الوطني الجزائري هو «قسما».",
    "علم الجزائر": "علم الجزائر أخضر وأبيض، وفي وسطه هلال ونجمة حمراء.",
    "الفنك": "الفنك هو الحيوان الوطني للجزائر 🦊، يعيش في الصحراء الكبرى ويتميز بأذنيه الكبيرتين.",
}


def http_get_bytes(url, timeout=8, headers=None):
    h = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/122.0 Safari/537.36",
        "Accept": "*/*",
        "Accept-Language": "ar,fr;q=0.8,en;q=0.6",
    }
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def http_get(url, timeout=6, headers=None):
    raw = http_get_bytes(url, timeout=timeout, headers=headers)
    return raw.decode("utf-8", errors="ignore")


def http_post_json(url, payload, timeout=30, headers=None):
    h = {
        "User-Agent": "Mozilla/5.0",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    if headers:
        h.update(headers)
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=h, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def strip_html(text):
    if not text:
        return ""
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return " ".join(text.split())


def normalize_ar(text):
    text = (text or "").lower()
    text = re.sub(r"[أإآٱ]", "ا", text)
    text = text.replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي")
    return re.sub(r"\s+", " ", text).strip()


def clean_query(q):
    q = q or ""
    for w in ["واش", "شكون", "كيفاش", "علاش", "فين", "وين", "شحال", "اعطيني", "عطيني", "قولي", "اشرحلي", "تعريف", "ما هو", "ما هي", "؟", "?"]:
        q = q.replace(w, " ")
    q = re.sub(r"\s+", " ", q).strip()
    return q or (q or "").strip()


def wiki_lookup(query, lang="ar"):
    try:
        params = {
            "action": "query", "generator": "search", "gsrsearch": clean_query(query) or query,
            "gsrlimit": 1, "prop": "extracts", "explaintext": 1, "exintro": 1, "redirects": 1,
            "format": "json", "utf8": 1,
        }
        url = f"https://{lang}.wikipedia.org/w/api.php?" + urllib.parse.urlencode(params)
        data = json.loads(http_get(url, 5))
        pages = data.get("query", {}).get("pages", {})
        for page in pages.values():
            ext = (page.get("extract") or "").strip()
            title = page.get("title", "")
            if ext:
                return f"ويكيبيديا ({title}):\n{ext[:1200]}"
    except Exception:
        pass
    return ""


def ddg_search(query, limit=3):
    try:
        url = "https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": query})
        raw = http_get(url, 7)
        pat = re.compile(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', re.S)
        out = []
        for href, title in pat.findall(raw):
            t = strip_html(title)
            if not t or "duckduckgo.com" in href:
                continue
            out.append(f"- {t}\n  {html.unescape(href)}")
            if len(out) >= limit:
                break
        return "\n".join(out)
    except Exception:
        return ""


def bing_rss(query, limit=3):
    if feedparser is None:
        return ""
    try:
        url = "https://www.bing.com/search?" + urllib.parse.urlencode({"q": query, "format": "rss", "setlang": "ar", "cc": "dz"})
        feed = feedparser.parse(http_get_bytes(url, 6))
        return "\n".join(f"- {strip_html(e.get('title',''))}\n  {e.get('link','')}" for e in feed.entries[:limit])
    except Exception:
        return ""


def get_news(query):
    if feedparser is None:
        return ""
    out = []
    for name, url in NEWS_FEEDS:
        try:
            feed = feedparser.parse(http_get_bytes(url, 5))
            for e in feed.entries[:3]:
                title = strip_html(e.get("title", ""))
                if title:
                    out.append(f"- [{name}] {title} ({e.get('link','')})")
        except Exception:
            pass
    return "\n".join(out[:5])


def gather_web(query):
    q = normalize_ar(query)
    futures = {}
    with ThreadPoolExecutor(max_workers=7) as pool:
        futures[pool.submit(wiki_lookup, query, "ar")] = "wiki_ar"
        futures[pool.submit(wiki_lookup, query, "fr")] = "wiki_fr"
        futures[pool.submit(wiki_lookup, query, "en")] = "wiki_en"
        futures[pool.submit(ddg_search, query, 3)] = "ddg"
        futures[pool.submit(bing_rss, query, 3)] = "bing"

        if any(k in q for k in ["درس", "ملخص", "باك", "bem", "امتحان", "تمرين", "رياضيات", "فيزياء", "علوم", "فلسفة"]):
            futures[pool.submit(bing_rss, f"{query} ({DZ_STUDY})", 3)] = "study_dz"
            futures[pool.submit(bing_rss, f"{query} ({WORLD_STUDY})", 2)] = "study_w"
        if any(k in q for k in ["أخبار", "جديد", "اليوم", "الجزائر", "عاجل"]):
            futures[pool.submit(get_news, query)] = "news"
        if any(k in q for k in ["برمجة", "بايثون", "كود", "html", "python", "تكنولوجيا", "ذكاء", "هاتف", "لعبة", "كمبيوتر"]):
            futures[pool.submit(bing_rss, f"{query} ({TECH_SITES})", 3)] = "tech"

        done, _ = wait(futures, timeout=6)
        res = {}
        for f in done:
            try:
                v = f.result(timeout=1)
                if v:
                    res[futures[f]] = v
            except Exception:
                pass

    parts = []
    for k in ["wiki_ar", "wiki_fr", "wiki_en", "ddg", "study_dz", "study_w", "news", "tech", "bing"]:
        if k in res:
            parts.append(res[k])
    return "\n\n".join(parts)[:3200]


def gemini_text(prompt, use_search=True, use_think=True, model="gemini-2.5-flash"):
    if not GEMINI_API_KEY:
        return ""
    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.75, "maxOutputTokens": 1600},
    }
    if use_search:
        payload["tools"] = [{"google_search": {}}]
    if use_think:
        payload["generationConfig"]["thinkingConfig"] = {"thinkingBudget": 1024}

    for auth in ("header", "query"):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        try:
            if auth == "header":
                raw = http_post_json(url, payload, 25, {"x-goog-api-key": GEMINI_API_KEY})
            else:
                raw = http_post_json(url + "?key=" + urllib.parse.quote(GEMINI_API_KEY), payload, 25)
            data = json.loads(raw)
            cands = data.get("candidates") or []
            if cands:
                parts = cands[0].get("content", {}).get("parts") or []
                txt = "\n".join(p.get("text", "") for p in parts if p.get("text")).strip()
                if txt:
                    return txt
        except Exception as exc:
            LOGGER.error("Gemini %s %s fail: %s", auth, model, exc)
    return ""


def pollinations_text(prompt):
    enc = urllib.parse.quote(prompt[:1500])
    for url in [
        f"https://text.pollinations.ai/{enc}?model=openai",
        f"https://text.pollinations.ai/{enc}?model=deepseek",
        f"https://text.pollinations.ai/{enc}",
    ]:
        try:
            t = http_get(url, 18).strip()
            if t and len(t) > 5 and "<html" not in t.lower():
                return t
        except Exception:
            pass
    return ""


def nano_banana(prompt, image_bytes=None, mime="image/jpeg"):
    if not GEMINI_API_KEY:
        return b""
    parts = [{"text": prompt}]
    if image_bytes:
        parts.append({
            "inline_data": {
                "mime_type": mime,
                "data": base64.b64encode(image_bytes).decode("ascii"),
            }
        })
    payload = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {"responseModalities": ["TEXT", "IMAGE"]},
    }
    for model in [
        "gemini-2.5-flash-image",
        "gemini-2.5-flash-image-preview",
        "gemini-2.0-flash-exp-image-generation",
        "gemini-2.0-flash-preview-image-generation",
    ]:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key=" + urllib.parse.quote(GEMINI_API_KEY)
        try:
            raw = http_post_json(url, payload, 45)
            data = json.loads(raw)
            cands = data.get("candidates") or []
            if not cands:
                continue
            rparts = cands[0].get("content", {}).get("parts") or []
            for p in rparts:
                inline = p.get("inlineData") or p.get("inline_data")
                if inline and inline.get("data"):
                    return base64.b64decode(inline["data"])
        except Exception as exc:
            LOGGER.error("NanoBanana %s fail: %s", model, exc)
    return b""


def pollinations_image(prompt):
    enc = urllib.parse.quote(f"{prompt}, high quality, detailed, cinematic lighting")
    for url in [
        f"https://image.pollinations.ai/prompt/{enc}?width=1024&height=1024&model=flux&nologo=true",
        f"https://image.pollinations.ai/prompt/{enc}?width=1024&height=1024",
    ]:
        try:
            data = http_get_bytes(url, 40)
            if data and len(data) > 2000:
                return data
        except Exception:
            pass
    return b""


def detect_image_cmd(text):
    t = (text or "").strip()
    for p in ["/img ", "/image ", "/draw ", "/banana ", "ارسم ", "ارسملي ", "ولد صورة ", "دير صورة ", "نانو بنانا "]:
        if t.lower().startswith(p):
            return t[len(p):].strip()
    if ("ارسم" in t or "نانو بنانا" in t.lower()) and len(t) < 250:
        return clean_query(t)
    return ""


def build_prompt(user_text, web_ctx, history):
    h = ""
    if history:
        h = "\n".join(f"{'المستخدم' if r=='u' else 'Alger Bot'}: {t[:350]}" for r, t in history[-MAX_HISTORY:])
    return f"""{SYSTEM_PROMPT}

تاريخ المحادثة:
{h if h else "جديد"}

المصادر والويب (استعملها إذا كانت مفيدة):
{web_ctx if web_ctx else "لا توجد مصادر، جاوب من معرفتك مباشرة كيما Gemini."}

سؤال المستخدم: {user_text}

جاوب 100% بالدارجة الجزائرية، مختصر، ذكي، ومفيد. ممنوع تقول ما نعرفش."""


def get_answer(user_text, uid):
    cid = str(uid)
    history = CHAT_MEMORY.get(cid, [])
    q_norm = normalize_ar(user_text)

    if len(user_text) <= 30 and any(w in q_norm for w in ["سلام", "صح", "لاباس", "كيف راك", "صباح الخير", "مساء الخير", "اهلا", "مرحبا"]):
        return "لاباس الحمد لله! أنا Alger Bot 🇩🇿🦊 المساعد الذكي الجزائري. واش تحب نساعدك فيه اليوم؟"

    if len(user_text) <= 40 and any(w in q_norm for w in ["شكون نتا", "من انت", "اسمك", "who are you"]):
        return "أنا Alger Bot 🇩🇿🦊 المساعد الذكي الجزائري. نهدر بالدارجة 100%، نفكر ونقلب في الويب، نجاوبك على كلش، ونولد ونعدل الصور بـ Nano Banana 🍌."

    for k, v in QUICK_FACTS.items():
        if normalize_ar(k) in q_norm:
            return v

    web_ctx = gather_web(user_text)
    prompt = build_prompt(user_text, web_ctx, history)

    ans = gemini_text(prompt, use_search=True, use_think=True, model="gemini-2.5-flash")
    if not ans:
        ans = gemini_text(prompt, use_search=True, use_think=False, model="gemini-2.0-flash")
    if not ans:
        ans = gemini_text(prompt, use_search=False, use_think=False, model="gemini-2.0-flash")
    if not ans:
        ans = gemini_text(prompt, use_search=False, use_think=False, model="gemini-1.5-flash")
    if not ans:
        ans = pollinations_text(prompt)
    if not ans:
        ans = web_ctx if web_ctx else "عاود صيغ السؤال مليح باش نفهمك ونجاوبك كيما يلزم."

    CHAT_MEMORY.setdefault(cid, []).extend([("u", user_text[:300]), ("a", ans[:500])])
    CHAT_MEMORY[cid] = CHAT_MEMORY[cid][-MAX_HISTORY:]
    return ans[:3900]


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "سلام! أنا Alger Bot 🇩🇿🦊\n"
        "المساعد الذكي الجزائري:\n"
        "✅ نعرف كلش ونجاوبك بالدارجة 100%\n"
        "✅ نقلب في الويب ونجيب من المصادر الموثوقة\n"
        "✅ نولد ونعدل الصور بـ نانو بنانا 🍌\n"
        "اكتبلي أي سؤال بالدارجة ولا /banana وصف باش نولدلك صورة."
    )


async def ping_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("🏓 Pong! Alger Bot راه شاعل 24/24 🇩🇿🦊🍌")


async def banana_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("اكتب: /banana وصف الصورة لي تحبني نولدها.")
        return
    prompt = " ".join(context.args)
    await update.message.chat.send_action(action=ChatAction.UPLOAD_PHOTO)
    img = await asyncio.to_thread(nano_banana, prompt)
    if not img:
        img = await asyncio.to_thread(pollinations_image, prompt)
    if img:
        await update.message.reply_photo(
            photo=InputFile(io.BytesIO(img), filename="nanobanana.jpg"),
            caption=f"🍌 صورة بـ Nano Banana: {prompt[:180]}",
        )
    else:
        await update.message.reply_text("عاود جرب بعد شوية باش نولدلك الصورة.")


async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.photo:
        return
    caption = (update.message.caption or "").strip()
    await update.message.chat.send_action(action=ChatAction.TYPING)
    photo = update.message.photo[-1]
    tg_file = await photo.get_file()
    img_bytes = bytes(await tg_file.download_as_bytearray())

    if caption:
        prompt = f"عدل هذه الصورة كيما طلب المستخدم بالضبط وخليها احترافية: {caption}"
        edited = await asyncio.to_thread(nano_banana, prompt, img_bytes, "image/jpeg")
        if edited:
            await update.message.reply_photo(
                photo=InputFile(io.BytesIO(edited), filename="nanobanana_edit.jpg"),
                caption=f"🍌 تعديل بـ Nano Banana: {caption[:180]}",
            )
            return
        await update.message.reply_text("عاود جرب بعد شوية باش نعدللك الصورة.")

    prompt = caption or "اشرح واش في هاذي الصورة بالدارجة الجزائرية."
    b64 = base64.b64encode(img_bytes).decode("ascii")
    payload = {
        "contents": [{
            "role": "user",
            "parts": [
                {"text": SYSTEM_PROMPT + "\n\n" + prompt},
                {"inline_data": {"mime_type": "image/jpeg", "data": b64}},
            ],
        }],
        "generationConfig": {"temperature": 0.5, "maxOutputTokens": 1000},
    }
    for model in ["gemini-2.5-flash", "gemini-2.0-flash"]:
        try:
            raw = http_post_json(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key=" + urllib.parse.quote(GEMINI_API_KEY),
                payload, 25
            )
            data = json.loads(raw)
            cands = data.get("candidates") or []
            if cands:
                parts = cands[0].get("content", {}).get("parts") or []
                txt = "\n".join(p.get("text", "") for p in parts if p.get("text")).strip()
                if txt:
                    await update.message.reply_text(txt[:3900])
                    return
        except Exception as exc:
            LOGGER.error("Vision fail: %s", exc)
    await update.message.reply_text("الصورة واصلة، بصح ما قدرتش نحللها دوكا. اكتبلي واش تحب نديرولها.")


async def reply(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return
    text = update.message.text.strip()
    if not text:
        return
    uid = update.effective_chat.id
    await update.message.chat.send_action(action=ChatAction.TYPING)

    img_prompt = detect_image_cmd(text)
    if img_prompt:
        await update.message.chat.send_action(action=ChatAction.UPLOAD_PHOTO)
        img = await asyncio.to_thread(nano_banana, img_prompt)
        if not img:
            img = await asyncio.to_thread(pollinations_image, img_prompt)
        if img:
            await update.message.reply_photo(
                photo=InputFile(io.BytesIO(img), filename="nanobanana.jpg"),
                caption=f"🍌 صورة بـ Nano Banana: {img_prompt[:180]}",
            )
        else:
            await update.message.reply_text("عاود جرب بعد شوية باش نولدلك الصورة.")
        return

    try:
        ans = await asyncio.to_thread(get_answer, text, uid)
    except Exception as exc:
        LOGGER.exception("Crash: %s", exc)
        ans = "عاود صيغ السؤال مليح باش نفهمك ونجاوبك."

    for i in range(0, len(ans), 4000):
        await update.message.reply_text(ans[i:i+4000])


async def error_handler(update, context):
    LOGGER.error("TG error: %s", context.error)


class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"AlgerBot V6 24/7 Running")

    def log_message(self, *args):
        pass


def run_health():
    port = int(os.environ.get("PORT", "10000"))
    ThreadingHTTPServer(("0.0.0.0", port), Health).serve_forever()


def main():
    threading.Thread(target=run_health, daemon=True).start()
    app = ApplicationBuilder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("ping", ping_cmd))
    app.add_handler(CommandHandler("img", banana_cmd))
    app.add_handler(CommandHandler("banana", banana_cmd))
    app.add_handler(MessageHandler(filters.PHOTO, handle_photo))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, reply))
    app.add_error_handler(error_handler)
    LOGGER.info("AlgerBot V6 started...")
    app.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)


if __name__ == "__main__":
    main()
