import os
import re
import io
import json
import base64
import html
import logging
import asyncio
import threading
import urllib.request
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, wait
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from telegram import Update, InputFile
from telegram.constants import ChatAction
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, filters, ContextTypes

try:
    import feedparser
except Exception:
    feedparser = None

logging.basicConfig(format="%(asctime)s - %(levelname)s - %(message)s", level=logging.INFO)
LOGGER = logging.getLogger("AlgerBot")

TELEGRAM_TOKEN = (os.environ.get("TELEGRAM_TOKEN") or "").strip()
GEMINI_API_KEY = (os.environ.get("GEMINI_API_KEY") or "").strip()

if not TELEGRAM_TOKEN:
    raise RuntimeError("TELEGRAM_TOKEN missing")

CHAT_MEMORY = {}
MAX_HISTORY = 8

NEWS_FEEDS = [
    ("APS", "https://www.aps.dz/ar/economie?format=feed&type=rss"),
    ("TSA", "https://www.tsa-algerie.com/feed/"),
    ("الشروق", "https://www.echoroukonline.com/feed"),
    ("النهار", "https://www.ennaharonline.com/feed"),
]

DZ_STUDY = "site:eddirasa.com OR site:dzexams.com OR site:ency-education.com OR site:onefd.edu.dz OR site:education.gov.dz"
WORLD_STUDY = "site:khanacademy.org OR site:britannica.com OR site:coursera.org OR site:edx.org OR site:openclassrooms.com"
TECH_SITES = "site:developer.mozilla.org OR site:stackoverflow.com OR site:w3schools.com OR site:docs.python.org OR site:github.com"

SYSTEM_PROMPT = """أنت Alger Bot، المساعد الذكي الجزائري الأول والأقوى، كيما Gemini وDeepSeek بالضبط.
1. تهدر وتجاوب 100% بالدارجة الجزائرية الواضحة.
2. تفكّر مليح قبل الجواب وتعطي جواب مختصر ومفيد.
3. تعرف كلش: الدراسة، الأخبار، الجغرافيا، الطبيعة، الثقافة، البرمجة، الذكاء الاصطناعي، الهواتف، الألعاب، الحواسيب.
4. إذا عندك مصادر من الويب استعملها، وإلا جاوب من معرفتك مباشرة كيما Gemini.
5. ممنوع تقول "ما نعرفش" ولا "ما لقيتش". جاوب دائماً. وإذا السؤال غامض قل: "عاود صيغ السؤال مليح باش نفهمك".
"""

QUICK_FACTS = {
    "عاصمة الجزائر": "عاصمة الجزائر هي الجزائر العاصمة 🇩🇿.",
    "عدد ولايات الجزائر": "الجزائر فيها 58 ولاية.",
    "عملة الجزائر": "الدينار الجزائري (DZD).",
    "استقلال الجزائر": "5 جويلية 1962.",
    "الفنك": "الفنك هو الحيوان الوطني للجزائر 🦊.",
}

def http_get_bytes(url, timeout=10, headers=None):
    h = {"User-Agent": "Mozilla/5.0", "Accept": "*/*", "Accept-Language": "ar,fr;q=0.8,en;q=0.6"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()

def http_get(url, timeout=8, headers=None):
    return http_get_bytes(url, timeout, headers).decode("utf-8", errors="ignore")

def http_post_json(url, payload, timeout=30, headers=None):
    h = {"User-Agent": "Mozilla/5.0", "Content-Type": "application/json", "Accept": "application/json"}
    if headers:
        h.update(headers)
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=h, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="ignore")

def strip_html(t):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", t or "")).split())

def normalize_ar(t):
    t = (t or "").lower()
    t = re.sub(r"[أإآٱ]", "ا", t).replace("ى", "ي").replace("ة", "ه")
    return re.sub(r"\s+", " ", t).strip()

def clean_query(q):
    for w in ["واش", "شكون", "كيفاش", "علاش", "فين", "وين", "شحال", "اعطيني", "عطيني", "قولي", "اشرحلي", "تعريف", "ما هو", "ما هي", "؟", "?"]:
        q = q.replace(w, " ")
    return re.sub(r"\s+", " ", q).strip() or q

def wiki_lookup(q, lang="ar"):
    try:
        params = {"action": "query", "generator": "search", "gsrsearch": clean_query(q) or q, "gsrlimit": 1,
                  "prop": "extracts", "explaintext": 1, "exintro": 1, "redirects": 1, "format": "json", "utf8": 1}
        data = json.loads(http_get(f"https://{lang}.wikipedia.org/w/api.php?" + urllib.parse.urlencode(params), 5))
        for p in data.get("query", {}).get("pages", {}).values():
            if p.get("extract"):
                return f"ويكيبيديا ({p.get('title','')}):\n{p['extract'][:1000]}"
    except Exception:
        pass
    return ""

def ddg_search(q, limit=3):
    try:
        raw = http_get("https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": q}), 6)
        out = []
        for href, title in re.findall(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', raw, re.S):
            t = strip_html(title)
            if t and "duckduckgo.com" not in href:
                out.append(f"- {t}\n  {html.unescape(href)}")
            if len(out) >= limit:
                break
        return "\n".join(out)
    except Exception:
        return ""

def bing_rss(q, limit=3):
    if feedparser is None:
        return ""
    try:
        url = "https://www.bing.com/search?" + urllib.parse.urlencode({"q": q, "format": "rss", "setlang": "ar", "cc": "dz"})
        feed = feedparser.parse(http_get_bytes(url, 6))
        return "\n".join(f"- {strip_html(e.get('title',''))}\n  {e.get('link','')}" for e in feed.entries[:limit])
    except Exception:
        return ""

def get_news(q):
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

def gather_web(q):
    qn = normalize_ar(q)
    jobs = {}
    pool = ThreadPoolExecutor(max_workers=6)
    try:
        jobs[pool.submit(wiki_lookup, q, "ar")] = "wiki"
        jobs[pool.submit(ddg_search, q, 3)] = "ddg"
        jobs[pool.submit(bing_rss, q, 3)] = "bing"
        if any(k in qn for k in ["درس", "ملخص", "باك", "bem", "امتحان", "تمرين", "رياضيات", "فيزياء"]):
            jobs[pool.submit(bing_rss, f"{q} ({DZ_STUDY})", 3)] = "study_dz"
            jobs[pool.submit(bing_rss, f"{q} ({WORLD_STUDY})", 2)] = "study_w"
        if any(k in qn for k in ["أخبار", "جديد", "اليوم", "الجزائر", "عاجل"]):
            jobs[pool.submit(get_news, q)] = "news"
        if any(k in qn for k in ["برمجة", "بايثون", "كود", "html", "python", "تكنولوجيا", "ذكاء", "هاتف", "لعبة"]):
            jobs[pool.submit(bing_rss, f"{q} ({TECH_SITES})", 3)] = "tech"

        done, _ = wait(list(jobs.keys()), timeout=6)
        res = []
        for f in done:
            try:
                v = f.result(timeout=1)
                if v:
                    res.append(v)
            except Exception:
                pass
        return "\n\n".join(res)[:3000]
    finally:
        pool.shutdown(wait=False)

def gemini_text(prompt, use_search=True, use_think=True, model="gemini-2.5-flash"):
    if not GEMINI_API_KEY:
        return ""
    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.75, "maxOutputTokens": 1500},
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
                txt = "\n".join(p.get("text", "") for p in (cands[0].get("content", {}).get("parts") or []) if p.get("text")).strip()
                if txt:
                    return txt
        except Exception as e:
            LOGGER.error("Gemini %s fail: %s", auth, e)
    return ""

def pollinations_text(prompt):
    enc = urllib.parse.quote(prompt[:1400])
    for url in [f"https://text.pollinations.ai/{enc}?model=openai", f"https://text.pollinations.ai/{enc}"]:
        try:
            t = http_get(url, 18).strip()
            if t and len(t) > 5 and "<html" not in t.lower():
                return t
        except Exception:
            pass
    return ""

# ================== ترجمة وتوسيع وصف الصورة ==================

def translate_to_english(text):
    try:
        url = "https://translate.googleapis.com/translate_a/single?" + urllib.parse.urlencode({
            "client": "gtx", "sl": "auto", "tl": "en", "dt": "t", "q": text
        })
        data = json.loads(http_get(url, 6))
        if data and isinstance(data[0], list):
            return "".join(part[0] for part in data[0] if part and part[0]).strip()
    except Exception as e:
        LOGGER.error("Translate fail: %s", e)
    return text

def enhance_image_prompt(user_prompt):
    p = (user_prompt or "").strip()
    en = translate_to_english(p)
    low = en.lower()
    extras = []
    if "fox" in low or "فوكس" in p:
        extras.append("cute 3D white and green fennec fox robot mascot, glowing cyan eyes, Algerian flag badge, futuristic, Pixar style")
    if "robot" in low or "روبوت" in p:
        extras.append("robot, mechanical details, glowing lights")
    if "انمي" in p or "anime" in low:
        extras.append("anime style, studio ghibli, vibrant colors")
    base = en
    if extras:
        base = f"{en}, {', '.join(extras)}"
    return f"{base}, ultra detailed, 8k, cinematic lighting, masterpiece, best quality"

def nano_banana(prompt, img_bytes=None, mime="image/jpeg"):
    if not GEMINI_API_KEY:
        return b""
    parts = [{"text": prompt}]
    if img_bytes:
        parts.append({"inline_data": {"mime_type": mime, "data": base64.b64encode(img_bytes).decode("ascii")}})
    payload = {"contents": [{"role": "user", "parts": parts}], "generationConfig": {"responseModalities": ["TEXT", "IMAGE"]}}
    for model in ["gemini-2.5-flash-image", "gemini-2.5-flash-image-preview", "gemini-2.0-flash-exp-image-generation"]:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key=" + urllib.parse.quote(GEMINI_API_KEY)
        try:
            raw = http_post_json(url, payload, 45)
            data = json.loads(raw)
            cands = data.get("candidates") or []
            if not cands:
                continue
            for p in (cands[0].get("content", {}).get("parts") or []):
                inline = p.get("inlineData") or p.get("inline_data")
                if inline and inline.get("data"):
                    return base64.b64decode(inline["data"])
        except Exception as e:
            LOGGER.error("NanoBanana %s fail: %s", model, e)
    return b""

def pollinations_image(prompt):
    en_prompt = enhance_image_prompt(prompt)
    enc = urllib.parse.quote(en_prompt)
    urls = [
        f"https://image.pollinations.ai/prompt/{enc}?width=1024&height=1024&model=flux&nologo=true&seed=42",
        f"https://image.pollinations.ai/prompt/{enc}?width=1024&height=1024&model=flux",
    ]
    for url in urls:
        try:
            data = http_get_bytes(url, 45)
            if data and len(data) > 2000:
                return data
        except Exception as e:
            LOGGER.error("Pollinations img fail: %s", e)
    return b""

def detect_image_cmd(text):
    t = (text or "").strip()
    for p in ["/img ", "/image ", "/draw ", "/banana ", "ارسم ", "ارسملي ", "ولد صورة ", "دير صورة ", "نانو بنانا "]:
        if t.lower().startswith(p):
            return t[len(p):].strip()
    if ("ارسم" in t or "نانو بنانا" in t.lower()) and len(t) < 250:
        return clean_query(t)
    return ""

def get_answer(user_text, uid):
    cid = str(uid)
    history = CHAT_MEMORY.get(cid, [])
    qn = normalize_ar(user_text)

    if len(user_text) <= 30 and any(w in qn for w in ["سلام", "صح", "لاباس", "كيف راك", "صباح الخير", "مساء الخير", "اهلا", "مرحبا"]):
        return "لاباس الحمد لله! أنا Alger Bot 🇩🇿🦊 واش تحب نساعدك فيه اليوم؟"
    if len(user_text) <= 40 and any(w in qn for w in ["شكون نتا", "من انت", "اسمك", "who are you"]):
        return "أنا Alger Bot 🇩🇿🦊 المساعد الذكي الجزائري. نهدر بالدارجة 100%، نقلب في الويب، ونجاوبك على كلش، ونولد الصور بـ Nano Banana 🍌."
    for k, v in QUICK_FACTS.items():
        if normalize_ar(k) in qn:
            return v

    web_ctx = gather_web(user_text)
    hist_txt = "\n".join(f"{'المستخدم' if r=='u' else 'Alger Bot'}: {t[:300]}" for r, t in history[-MAX_HISTORY:])
    prompt = f"{SYSTEM_PROMPT}\n\nتاريخ المحادثة:\n{hist_txt or 'جديد'}\n\nالمصادر:\n{web_ctx or 'جاوب من معرفتك مباشرة.'}\n\nسؤال المستخدم: {user_text}\n\nجاوب 100% بالدارجة، مختصر ومفيد، وممنوع تقول ما نعرفش."

    ans = gemini_text(prompt, True, True, "gemini-2.5-flash") or gemini_text(prompt, True, False, "gemini-2.0-flash") or gemini_text(prompt, False, False, "gemini-2.0-flash") or pollinations_text(prompt)
    if not ans:
        ans = web_ctx or "عاود صيغ السؤال مليح باش نفهمك ونجاوبك."

    CHAT_MEMORY.setdefault(cid, []).extend([("u", user_text[:250]), ("a", ans[:450])])
    CHAT_MEMORY[cid] = CHAT_MEMORY[cid][-MAX_HISTORY:]
    return ans[:3900]

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "سلام! أنا Alger Bot 🇩🇿🦊\n"
        "المساعد الذكي الجزائري:\n"
        "✅ نعرف كلش ونجاوبك بالدارجة 100%\n"
        "✅ نقلب في الويب ونجيب من المصادر الموثوقة\n"
        "✅ نولد ونعدل الصور بـ Nano Banana 🍌\n"
        "اكتبلي أي سؤال ولا /banana وصف."
    )

async def ping_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("🏓 Pong! Alger Bot راه شاعل 24/24 🇩🇿🦊🍌")

async def banana_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("اكتب: /banana وصف الصورة.")
        return
    prompt = " ".join(context.args)
    await update.message.chat.send_action(action=ChatAction.UPLOAD_PHOTO)
    en_prompt = enhance_image_prompt(prompt)
    img = await asyncio.to_thread(nano_banana, en_prompt) or await asyncio.to_thread(pollinations_image, prompt)
    if img:
        await update.message.reply_photo(photo=InputFile(io.BytesIO(img), filename="nanobanana.jpg"), caption=f"🍌 صورة ليك: {prompt[:180]}")
    else:
        await update.message.reply_text("عاود جرب باش نولدلك الصورة.")

async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.photo:
        return
    caption = (update.message.caption or "").strip()
    await update.message.chat.send_action(action=ChatAction.TYPING)
    tg_file = await update.message.photo[-1].get_file()
    img_bytes = bytes(await tg_file.download_as_bytearray())

    if caption:
        en_caption = translate_to_english(caption)
        prompt = f"Edit this image as requested, keep it professional and high quality: {en_caption}"
        edited = await asyncio.to_thread(nano_banana, prompt, img_bytes, "image/jpeg")
        if edited:
            await update.message.reply_photo(photo=InputFile(io.BytesIO(edited), filename="edited.jpg"), caption=f"🍌 تعديل ليك: {caption[:180]}")
            return

    prompt = caption or "Describe what is in this image in Algerian Darja."
    b64 = base64.b64encode(img_bytes).decode("ascii")
    payload = {
        "contents": [{"role": "user", "parts": [{"text": SYSTEM_PROMPT + "\n\n" + prompt}, {"inline_data": {"mime_type": "image/jpeg", "data": b64}}]}],
        "generationConfig": {"temperature": 0.5, "maxOutputTokens": 1000},
    }
    for model in ["gemini-2.5-flash", "gemini-2.0-flash"]:
        try:
            raw = http_post_json(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key=" + urllib.parse.quote(GEMINI_API_KEY), payload, 25)
            data = json.loads(raw)
            cands = data.get("candidates") or []
            if cands:
                txt = "\n".join(p.get("text", "") for p in (cands[0].get("content", {}).get("parts") or []) if p.get("text")).strip()
                if txt:
                    await update.message.reply_text(txt[:3900])
                    return
        except Exception:
            pass
    await update.message.reply_text("الصورة واصلة، بصح ما قدرتش نحللها دوكا.")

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
        en_prompt = enhance_image_prompt(img_prompt)
        img = await asyncio.to_thread(nano_banana, en_prompt) or await asyncio.to_thread(pollinations_image, img_prompt)
        if img:
            await update.message.reply_photo(photo=InputFile(io.BytesIO(img), filename="nanobanana.jpg"), caption=f"🍌 صورة ليك: {img_prompt[:180]}")
        else:
            await update.message.reply_text("عاود جرب باش نولدلك الصورة.")
        return

    try:
        ans = await asyncio.to_thread(get_answer, text, uid)
    except Exception as e:
        LOGGER.exception("Crash: %s", e)
        ans = "عاود صيغ السؤال مليح باش نفهمك."

    for i in range(0, len(ans), 4000):
        await update.message.reply_text(ans[i:i+4000])

async def error_handler(update, context):
    LOGGER.error("TG error: %s", context.error)

class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"AlgerBot 24/7 Running")
    def log_message(self, *args):
        pass

def run_health():
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "10000"))), Health).serve_forever()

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
    LOGGER.info("AlgerBot started...")
    app.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)

if __name__ == "__main__":
    main()
