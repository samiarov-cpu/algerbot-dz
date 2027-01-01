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
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from telegram import Update, InputFile
from telegram.constants import ChatAction
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, filters, ContextTypes

try:
    import feedparser
except Exception:
    feedparser = None

logging.basicConfig(format="%(asctime)s - %(levelname)s - %(message)s", level=logging.INFO)
LOGGER = logging.getLogger("AlgerBotV8")

TELEGRAM_TOKEN = (os.environ.get("TELEGRAM_TOKEN") or "").strip()
GEMINI_API_KEY = (os.environ.get("GEMINI_API_KEY") or "").strip()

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

SYSTEM_PROMPT = """أنت Alger Bot V8، مساعد ذكي جزائري كيما DeepSeek بالضبط.
قواعدك الصارمة:
1. تكتب وتهدر 100% بالدارجة الجزائرية الطبيعية (واش، كيفاش، علاه، شحال، دوكا، بزاف، مليح، بصح، خاطر، درك، ياو، راني، نتا، حنا، تاع، لازم...). ممنوع الإنجليزية وممنوع الفصحى الثقيلة.
2. تفكر مليح قبل الجواب، ومن بعد تكتب جواب منظم: عناوين، نقاط، ومعادلات رياضية واضحة كيما DeepSeek.
3. تجاوب على كل الأسئلة: الرياضيات (الدوال، النهايات، الاشتقاق...)، الفيزياء، العلوم، الفلسفة، الطب العام، التاريخ، الجغرافيا، ولايات الجزائر (58 ولاية)، البرمجة، الذكاء الاصطناعي، الهواتف، الألعاب، الأخبار.
4. إذا كانت عندك معلومات من الويب أو الأخبار، استعملها بذكاء واكتب الجواب أنت بالدارجة. ممنوع تلصق نص ويكيبيديا ولا مواقع أجنبية خام كيما هو.
5. ممنوع تقول "ما نعرفش" ولا "ما لقيتش معلومة مؤكدة". جاوب دائماً من معرفتك. وإذا السؤال ناقص قل: "عاود صيغ السؤال مليح بالدارجة باش نفهمك".
6. خلي الجواب مرتب، ذكي، ومختصر بلا حشو."""

QUICK_FACTS = {
    "ولايات الجزائر": "الجزائر فيها 58 ولاية، ومقسمة إدارياً على 58 ولاية و1541 بلدية.",
    "عدد ولايات الجزائر": "الجزائر فيها 58 ولاية.",
    "عاصمة الجزائر": "عاصمة الجزائر هي الجزائر العاصمة 🇩🇿، وأكبر مدينة في البلاد.",
    "عملة الجزائر": "العملة الرسمية تاع الجزائر هي الدينار الجزائري (DZD).",
    "استقلال الجزائر": "استقلت الجزائر في 5 جويلية 1962 بعد ثورة 1 نوفمبر 1954.",
    "الفنك": "الفنك 🦊 هو الحيوان الوطني تاع الجزائر، يعيش في الصحراء.",
}


def http_get_bytes(url, timeout=10, headers=None):
    h = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/122.0 Safari/537.36", "Accept": "*/*"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def http_get(url, timeout=10, headers=None):
    return http_get_bytes(url, timeout, headers).decode("utf-8", errors="ignore")


def http_post_json(url, payload, timeout=35, headers=None):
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


def get_news_summary():
    if feedparser is None:
        return ""
    out = []
    for name, url in NEWS_FEEDS:
        try:
            feed = feedparser.parse(http_get_bytes(url, 6))
            for e in feed.entries[:2]:
                title = strip_html(e.get("title", ""))
                if title:
                    out.append(f"[{name}] {title}")
        except Exception:
            pass
    return " | ".join(out[:4])


def clean_gemini_text(prompt):
    if not GEMINI_API_KEY:
        return ""
    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.75, "maxOutputTokens": 1600},
    }
    models = ["gemini-2.0-flash", "gemini-1.5-flash", "gemini-2.5-flash"]
    for model in models:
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
            except Exception as e:
                LOGGER.error("Gemini %s %s fail: %s", auth, model, e)
    return ""


def pollinations_text(full_prompt):
    # GET endpoint reliable على Render
    enc = urllib.parse.quote(full_prompt[:1600])
    for model in ["openai", "deepseek", "mistral", "openai-fast"]:
        for url in [
            f"https://text.pollinations.ai/{enc}?model={model}&referrer=algerbot-dz",
            f"https://text.pollinations.ai/{enc}?model={model}",
        ]:
            try:
                t = http_get(url, 28).strip()
                if t and len(t) > 5 and "<html" not in t.lower():
                    return t
            except Exception:
                pass
    return ""


def build_prompt(user_text, history, news_ctx=""):
    hist = "\n".join(f"{'المستخدم' if r=='u' else 'Alger Bot'}: {t[:300]}" for r, t in history[-MAX_HISTORY:])
    news_part = f"\nأخبار حديثة (استعملها إلا إذا سقساك على الأخبار):\n{news_ctx}\n" if news_ctx else ""
    return f"""{SYSTEM_PROMPT}

تاريخ المحادثة:
{hist or "جديد"}
{news_part}
سؤال المستخدم: {user_text}

اكتب الجواب بالدارجة الجزائرية 100%، منظم كيما DeepSeek، بلا ويكيبيديا خام وبلا إنجليزية."""


def ask_ai(prompt):
    return clean_gemini_text(prompt) or pollinations_text(prompt)


def get_answer(user_text, uid):
    cid = str(uid)
    history = CHAT_MEMORY.get(cid, [])
    qn = normalize_ar(user_text)

    if len(user_text) <= 30 and any(w in qn for w in ["سلام", "صح", "لاباس", "كيف راك", "صباح الخير", "مساء الخير", "اهلا", "مرحبا"]):
        return "لاباس الحمد لله! أنا Alger Bot 🇩🇿🦊 واش تحب نساعدك فيه اليوم؟"
    if len(user_text) <= 40 and any(w in qn for w in ["شكون نتا", "من انت", "اسمك", "who are you"]):
        return "أنا Alger Bot 🇩🇿🦊 المساعد الذكي الجزائري: نهدر بالدارجة 100%، نجاوبك على كلش كيما DeepSeek، ونولد الصور بـ Nano Banana 🍌."
    if ("ولاية" in qn or "ولايات" in qn) and "جزائر" in qn:
        return QUICK_FACTS["ولايات الجزائر"]
    for k, v in QUICK_FACTS.items():
        if normalize_ar(k) in qn:
            return v

    news_ctx = ""
    if any(k in qn for k in ["أخبار", "جديد", "اليوم", "عاجل"]):
        news_ctx = get_news_summary()

    prompt = build_prompt(user_text, history, news_ctx)
    ans = ask_ai(prompt)

    if not ans:
        ans = "عاود صيغ السؤال مليح بالدارجة باش نفهمك ونجاوبك."

    CHAT_MEMORY.setdefault(cid, []).extend([("u", user_text[:250]), ("a", ans[:450])])
    CHAT_MEMORY[cid] = CHAT_MEMORY[cid][-MAX_HISTORY:]
    return ans[:3900]


# ================== Nano Banana (توليد الصور) ==================

def nano_banana(prompt):
    if not GEMINI_API_KEY:
        return b""
    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"responseModalities": ["TEXT", "IMAGE"]},
    }
    for model in ["gemini-2.5-flash-image", "gemini-2.5-flash-image-preview", "gemini-2.0-flash-exp-image-generation"]:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key=" + urllib.parse.quote(GEMINI_API_KEY)
        try:
            raw = http_post_json(url, payload, 50)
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


def flux_image(prompt):
    enc = urllib.parse.quote(f"{prompt}, high quality, detailed")
    for url in [
        f"https://image.pollinations.ai/prompt/{enc}?width=1024&height=1024&model=flux&nologo=true",
        f"https://image.pollinations.ai/prompt/{enc}?width=1024&height=1024&nologo=true",
    ]:
        try:
            data = http_get_bytes(url, 50)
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
        return t.replace("ارسم", "").strip()
    return ""


# ================== Telegram Handlers ==================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "سلام! أنا Alger Bot 🇩🇿🦊\n"
        "المساعد الذكي الجزائري (كيما DeepSeek):\n"
        "✅ نهدر غير بالدارجة الجزائرية 100%\n"
        "✅ نجاوب على كلش (رياضيات، علوم، طب، ولايات الجزائر، أخبار، برمجة...)\n"
        "✅ نولد الصور بـ Nano Banana 🍌: اكتب /banana وصف ولا «ارسم ...»\n"
        "اكتبلي أي سؤال بالدارجة!"
    )


async def ping_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("🏓 Pong! Alger Bot V8 راه شاعل 24/24 🇩🇿🦊🍌")


async def newchat_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    CHAT_MEMORY[str(update.effective_chat.id)] = []
    await update.message.reply_text("🆕 بدينا محادثة جديدة! اكتبلي سؤالك بالدارجة 🇩🇿")


async def banana_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("اكتب: /banana وصف الصورة لي تحبني نولدها.")
        return
    prompt = " ".join(context.args)
    await update.message.chat.send_action(action=ChatAction.UPLOAD_PHOTO)
    img = await asyncio.to_thread(nano_banana, prompt) or await asyncio.to_thread(flux_image, prompt)
    if img:
        await update.message.reply_photo(
            photo=InputFile(io.BytesIO(img), filename="nanobanana.jpg"),
            caption=f"🍌 صورة بـ Nano Banana: {prompt[:180]}",
        )
    else:
        await update.message.reply_text("عاود جرب بعد شوية باش نولدلك الصورة.")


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
        img = await asyncio.to_thread(nano_banana, img_prompt) or await asyncio.to_thread(flux_image, img_prompt)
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
    except Exception as e:
        LOGGER.exception("Crash: %s", e)
        ans = "عاود صيغ السؤال مليح بالدارجة باش نفهمك ونجاوبك."

    for i in range(0, len(ans), 4000):
        await update.message.reply_text(ans[i:i+4000])


async def error_handler(update, context):
    LOGGER.error("TG error: %s", context.error)


class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"AlgerBot V8 24/7 Running")

    def log_message(self, *args):
        pass


def run_health():
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "10000"))), Health).serve_forever()


def main():
    threading.Thread(target=run_health, daemon=True).start()
    app = ApplicationBuilder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("ping", ping_cmd))
    app.add_handler(CommandHandler("newchat", newchat_cmd))
    app.add_handler(CommandHandler("img", banana_cmd))
    app.add_handler(CommandHandler("banana", banana_cmd))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, reply))
    app.add_error_handler(error_handler)
    LOGGER.info("AlgerBot V8 started...")
    app.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=False)


if __name__ == "__main__":
    main()
