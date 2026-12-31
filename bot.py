import os
import json
import logging
import threading
import urllib.request
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
import feedparser
from google import genai
from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, filters, ContextTypes

logging.basicConfig(level=logging.INFO)

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")

client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None

NEWS_SOURCES = [
    "https://www.aps.dz/ar/economie?format=feed&type=rss",
    "https://www.tsa-algerie.com/feed/",
    "https://www.echoroukonline.com/feed",
    "https://www.ennaharonline.com/feed",
]

STUDY_SITES = "site:eddirasa.com OR site:ency-education.com OR site:dzexams.com OR site:onefd.edu.dz"
STUDY_KEYWORDS = [
    "درس", "دروس", "ملخص", "ملخصات", "باك", "بكالوريا", "bem", "بيام",
    "امتحان", "اختبار", "فرض", "تمارين", "حل", "رياضيات", "فيزياء", "علوم",
    "فلسفة", "تاريخ", "جغرافيا", "عربية", "فرنسية", "انجليزية", "إنجليزية",
    "ابتدائي", "متوسط", "ثانوي", "تحضيري", "سنة", "شهادة", "مراجعة", "منهاج"
]

SYSTEM_PROMPT = """أنت Alger Bot، المساعد الذكي الجزائري الأول.
قواعدك:
1. تهدر بالدارجة الجزائرية بطريقة ودية، ذكية، وواضحة يفهمها كل جزائري.
2. إذا سقساك على الدراسة (تحضيري، ابتدائي، متوسط، ثانوي، باك، BEM)، لخص الدرس بالدارجة وحط الروابط إن وجدت.
3. ما تخترعش معلومات غالطة. إذا ما تعرفش قل "ما عنديش معلومة مؤكدة على هذي".
4. تعطي الأخبار من APS وTSA والشروق والنهار.
5. تفهم في البرمجة، التكنولوجيا، الهواتف، الحواسيب، والثقافة الجزائرية.
6. خلي جوابك قصير، سريع، ومفيد بزاف."""

def bing_rss_search(query, limit=3):
    url = "https://www.bing.com/search?q=" + urllib.parse.quote(query) + "&format=rss&setlang=ar"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=4) as resp:
            feed = feedparser.parse(resp.read())
        out = []
        for entry in feed.entries[:limit]:
            out.append(f"- {entry.get('title','')} ({entry.get('link','')})")
        return "\n".join(out)
    except Exception as e:
        logging.error(f"Search error: {e}")
        return ""

def get_news(query):
    words = [w for w in query.split() if len(w) > 2]
    results = []
    for url in NEWS_SOURCES:
        try:
            feed = feedparser.parse(url)
            for entry in feed.entries[:3]:
                title = entry.get("title", "")
                if any(w in title for w in words):
                    results.append(f"- {title} ({entry.link})")
        except Exception as e:
            logging.error(f"RSS error: {e}")
    return "\n".join(results[:3])

def get_sources(query):
    q_lower = query.lower()
    if any(k in q_lower for k in STUDY_KEYWORDS):
        res = bing_rss_search(f"({STUDY_SITES}) {query}", 3)
        if res:
            return "مصادر الدراسة:\n" + res
    res_news = get_news(query)
    if res_news:
        return "أخبار:\n" + res_news
    res_web = bing_rss_search(query + " الجزائر", 2)
    return ("مصادر:\n" + res_web) if res_web else ""

def ask_gemini(prompt):
    if not client:
        return ""
    for m in ["gemini-2.0-flash", "gemini-1.5-flash"]:
        try:
            response = client.models.generate_content(model=m, contents=prompt)
            if response and response.text:
                return response.text
        except Exception as e:
            logging.error(f"Gemini error ({m}): {e}")
    return ""

def ask_free_ai(user_text, sources):
    url = "https://text.pollinations.ai/openai"
    full_prompt = f"{SYSTEM_PROMPT}\n\nمعلومات من المصادر:\n{sources}\n\nسؤال المستخدم: {user_text}"
    payload = json.dumps({
        "model": "openai",
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": full_prompt}
        ]
    }).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"}
    )
    try:
        with urllib.request.urlopen(req, timeout=18) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data["choices"][0]["message"]["content"]
    except Exception as e:
        logging.error(f"Free AI error: {e}")
        return ""

def get_answer(user_text):
    sources = get_sources(user_text)
    prompt = f"{SYSTEM_PROMPT}\n\nالمصادر:\n{sources}\n\nسؤال المستخدم: {user_text}"
    ans = ask_gemini(prompt)
    if ans:
        return ans
    ans2 = ask_free_ai(user_text, sources)
    if ans2:
        return ans2
    return "راني هنا! عاود سقسيني بالدارجة على أي حاجة."

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "سلام! أنا Alger Bot 🇩🇿🦊\n"
        "المساعد الذكي الجزائري: دروس من التحضيري للباك، أخبار موثوقة، برمجة وتكنولوجيا.\n"
        "اكتبلي أي سؤال بالدارجة!"
    )

async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("سقسيني على دروس، أخبار، برمجة، ولا تكنولوجيا بالدارجة.")

async def reply(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return
    user_text = update.message.text
    await update.message.chat.send_action(action=ChatAction.TYPING)
    answer = get_answer(user_text)
    for i in range(0, len(answer), 4000):
        await update.message.reply_text(answer[i:i+4000])

class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"AlgerBot 24/7 Running")
    def log_message(self, format, *args):
        pass

def run_health_server():
    port = int(os.environ.get("PORT", 10000))
    HTTPServer(("0.0.0.0", port), HealthHandler).serve_forever()

threading.Thread(target=run_health_server, daemon=True).start()
app = ApplicationBuilder().token(TELEGRAM_TOKEN).build()
app.add_handler(CommandHandler("start", start))
app.add_handler(CommandHandler("help", help_cmd))
app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, reply))
logging.info("AlgerBot started...")
app.run_polling()
