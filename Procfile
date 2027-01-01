import os
import io
import telebot
from PIL import Image
from gtts import gTTS
from google import genai
from google.genai import types

# مفاتيح التشغيل (ضعها هنا أو في إعدادات الاستضافة)
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "ضع_توكن_تيليغرام_هنا")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "ضع_مفتاح_جيميني_هنا")

bot = telebot.TeleBot(TELEGRAM_TOKEN)
client = genai.Client(api_key=GEMINI_API_KEY)

# تعليمات الشخصية: دارجة جزائرية 100% فقط وذكاء خارق
SYSTEM_PROMPT = """
أنت ذكاء اصطناعي خارق جزائري (Alger Bot DZ).
قواعدك الصارمة:
1. تتكلم بالدارجة الجزائرية 100% فقط، في كل المواضيع مهما كانت صعبة أو تقنية. ممنوع تتكلم بالفصحى أو أي لغة أخرى إلا إذا طلب المستخدم ترجمة.
2. ذكاؤك عالي جداً: تحل أي مشكل برمجي، دراسي، تقني، أو حياتي بدقة متناهية.
3. ممنوع تقول "لا أعرف" أو "ما نقدرش"؛ دايماً تلقى الحل أو تشرح بأسلوب ذكي ومفهوم.
4. أسلوبك جزائري أصيل، محترم، وخفيف الظل.
"""

# تخزين محادثات المستخدمين ليتذكر البوت السياق مثل المحادثة الحقيقية
user_chats = {}

def get_chat(chat_id):
    if chat_id not in user_chats:
        user_chats[chat_id] = client.chats.create(
            model='gemini-2.5-flash',
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                temperature=0.7,
            )
        )
    return user_chats[chat_id]

@bot.message_handler(commands=['start', 'help'])
def send_welcome(message):
    user_chats.pop(message.chat.id, None) # بداية محادثة جديدة
    msg = (
        "أهلاً بيك خويا العزيز! 🇩🇿🔥\n"
        "أنا درك ذكاء اصطناعي متكامل ونهدر **غير بالدارجة الجزائرية برك**:\n\n"
        "💬 **سقسيني على أي حاجة**: نجاوبك ونتفكر هضرتنا.\n"
        "🎨 **ارسم أو عدّل تصويرة**: اكتب `/img` ومعاها واش حاب ترسم (مثال: `/img أسد في صحراء الجزائر`).\n"
        "🖼️ **ابعتلي تصويرة**: نقدر نشوفها ونفهمها ونعدلها ولا نجاوبك عليها.\n"
        "🎙️ **فوكال (صوت)**: ابعتلي فوكال نفهمك، ولا اكتب `/voice` ومعاها النص نرجعهولك فوكال!"
    )
    bot.reply_to(message, msg, parse_mode="Markdown")

# 1. ميزة توليد الصور (Nano Banana / Gemini Image)
@bot.message_handler(commands=['img', 'image'])
def generate_image(message):
    prompt = message.text.replace('/img', '').replace('/image', '').strip()
    if not prompt:
        bot.reply_to(message, "اكتبلي واش حاب نرسملك مور الأمر `/img` خويا، مثال:\n`/img سيارة رياضية في وهران`", parse_mode="Markdown")
        return

    bot.send_chat_action(message.chat.id, 'upload_photo')
    wait_msg = bot.reply_to(message, "دقيقة خويا راني نرسم فيها بالذكاء الاصطناعي... 🎨⏳")

    try:
        # ترجمة الوصف للإنجليزية في الخلفية لنتيجة خارقة مع إبقاء الرد جزائري
        trans = client.models.generate_content(
            model='gemini-2.5-flash',
            contents=f"Translate this image prompt to detailed English for image generation: {prompt}"
        ).text

        result = client.models.generate_images(
            model='imagen-3.0-generate-002',
            prompt=trans,
            config=types.GenerateImagesConfig(
                number_of_images=1,
                output_mime_type="image/jpeg",
            )
        )

        for generated_image in result.generated_images:
            image_bytes = io.BytesIO(generated_image.image.image_bytes)
            bot.send_photo(message.chat.id, image_bytes, caption=f"هاهي التصويرة تاعك خويا! 🔥\n({prompt})")
        
        bot.delete_message(message.chat.id, wait_msg.message_id)

    except Exception as e:
        bot.edit_message_text("سمحلي خويا، صرا مشكل في توليد الصورة، عاود جرب وصف واحد آخر.", message.chat.id, wait_msg.message_id)
        print(f"Image Gen Error: {e}")

# 2. ميزة تحويل النص إلى فوكال (رسالة صوتية)
@bot.message_handler(commands=['voice'])
def text_to_voice(message):
    text = message.text.replace('/voice', '').strip()
    if not text:
        bot.reply_to(message, "اكتبلي واش حاب نقول في الفوكال مور `/voice` خويا.")
        return

    bot.send_chat_action(message.chat.id, 'record_voice')
    try:
        # توليد رد بالدارجة أولاً ثم تحويله لصوت
        chat = get_chat(message.chat.id)
        reply_text = chat.send_message(text).text

        tts = gTTS(text=reply_text, lang='ar')
        voice_io = io.BytesIO()
        tts.write_to_fp(voice_io)
        voice_io.seek(0)

        bot.send_voice(message.chat.id, voice_io, caption="تفضل خويا، اسمع الفوكال 🎧")
    except Exception as e:
        bot.reply_to(message, "ما قدرتش ندير الفوكال درك، عاود جرب من فضلك.")
        print(f"TTS Error: {e}")

# 3. استقبال وفهم الصور (تحليل الصور أو تعديلها بالوصف)
@bot.message_handler(content_types=['photo'])
def handle_photo(message):
    bot.send_chat_action(message.chat.id, 'typing')
    try:
        file_info = bot.get_file(message.photo[-1].file_id)
        downloaded_file = bot.download_file(file_info.file_path)
        image = Image.open(io.BytesIO(downloaded_file))

        caption = message.caption if message.caption else "واش كاين في هاد التصويرة؟ اشرحلي بالتفصيل بالدارجة الجزائرية."

        response = client.models.generate_content(
            model='gemini-2.5-flash',
            contents=,
            config=types.GenerateContentConfig(system_instruction=SYSTEM_PROMPT)
        )
        bot.reply_to(message, response.text)
    except Exception as e:
        bot.reply_to(message, "ما قدرتش نقرا التصويرة خويا، عاود ابعتها.")
        print(f"Photo Error: {e}")

# 4. استقبال الفوكال (الرسائل الصوتية) والرد عليها بالدارجة
@bot.message_handler(content_types=['voice', 'audio'])
def handle_voice(message):
    bot.send_chat_action(message.chat.id, 'typing')
    try:
        file_info = bot.get_file(message.voice.file_id if message.voice else message.audio.file_id)
        downloaded_file = bot.download_file(file_info.file_path)

        response = client.models.generate_content(
            model='gemini-2.5-flash',
            contents=[
                types.Part.from_bytes(data=downloaded_file, mime_type='audio/ogg'),
                "اسمع هاد الفوكال وجاوب مولاه بالدارجة الجزائرية فقط وبذكاء."
            ],
            config=types.GenerateContentConfig(system_instruction=SYSTEM_PROMPT)
        )
        bot.reply_to(message, response.text)
    except Exception as e:
        bot.reply_to(message, "الصوت ما كانش واضح مليح خويا، عاود ابعتلي فوكال واحد آخر.")
        print(f"Voice Error: {e}")

# 5. الدردشة الذكية المستمرة (تتذكر المحادثة)
@bot.message_handler(func=lambda message: True)
def chat_all(message):
    bot.send_chat_action(message.chat.id, 'typing')
    try:
        chat = get_chat(message.chat.id)
        response = chat.send_message(message.text)
        bot.reply_to(message, response.text)
    except Exception as e:
        bot.reply_to(message, "صرا ضغط صغير، عاود ابعت رسالتك خويا درك نجاوبك.")
        print(f"Chat Error: {e}")

print("Alger Bot DZ راهو خدام بكل القوة...")
bot.infinity_polling()

