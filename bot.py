"""Arabcha ovozli xabarlarning grammatikasini tekshiruvchi Telegram bot.
Shaxsiy chatda ham, guruhda ham ishlaydi. Uzunlik va xabar soni cheklanmagan.

O'rnatish:  pip install -U aiogram google-genai
Muhit o'zgaruvchilari:  BOT_TOKEN, GEMINI_API_KEY
Ishga tushirish:  python bot.py
"""
import asyncio
import io
import logging
import os

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import Message
from google import genai
from google.genai import types

MODEL = "gemini-3.8-flash"
EDIT_INTERVAL = 3.0  # guruhda Telegram limiti uchun
PARALLEL = 5  # bir vaqtda Gemini'ga ketadigan so'rovlar; ortiqchasi navbatda kutadi

PROMPT = """Sen arab tili (fusha) grammatikasi o'qituvchisisan.
Audiodagi nutqni tingla va faqat o'zbek tilida (lotin yozuvida) tushuntir.

Qoidalar:
- Eshitganingni aynan yoz. Xatoni yozib olish paytida o'zing to'g'rilama.
- Nahv, sarf va i'rob (oxirgi harakatlar) xatolarini tekshir.
- Gap oxirida to'xtash (vaqf) tufayli harakat tushishi xato emas.
- Aniq eshitilmagan joyni xato dema, "aniq eshitilmadi" deb yoz.
- Xato bo'lmasa, shuni ayt, xato o'ylab topma.
- Audio arabcha bo'lmasa yoki bo'sh bo'lsa, qayta yuborishni so'ra.
- Markdown belgilarini ishlatma.

Javob shakli:
🎧 Siz aytdingiz: ...
✅ To'g'ri varianti: ... (harakatlari bilan)
📌 Xatolar: har biri uchun: xato -> to'g'risi, qaysi qoida, nega, bitta misol.
🇺🇿 Tarjimasi: ...
"""

logging.basicConfig(level=logging.INFO)
bot = Bot(os.environ["BOT_TOKEN"])
dp = Dispatcher()
client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
gate = asyncio.Semaphore(PARALLEL)


@dp.message(CommandStart())
async def start(message: Message):
    await message.reply(
        "Assalomu alaykum! Arabcha ovozli xabar yuboring, grammatikasini tekshiraman. "
        "Guruhda ham ishlayman."
    )


@dp.message(F.voice)
async def check_voice(message: Message):
    status = await message.reply("⏳ Tekshirilmoqda...")
    try:
        buffer = io.BytesIO()
        await bot.download(message.voice, destination=buffer)

        async with gate:
            stream = await client.aio.models.generate_content_stream(
                model=MODEL,
                contents=[types.Part.from_bytes(data=buffer.getvalue(), mime_type="audio/ogg")],
                config=types.GenerateContentConfig(
                    system_instruction=PROMPT,
                    thinking_config=types.ThinkingConfig(thinking_level="low"),
                ),
            )

            text, last_edit, shown = "", 0.0, ""
            loop = asyncio.get_running_loop()
            async for chunk in stream:
                text += chunk.text or ""
                part = text[:4000].strip()
                if part and part != shown and loop.time() - last_edit > EDIT_INTERVAL:
                    await status.edit_text(part)
                    shown, last_edit = part, loop.time()

        text = text.strip()
        if not text:
            await status.edit_text("Javob olinmadi, qayta yuboring.")
            return
        if text[:4000].strip() != shown:
            await status.edit_text(text[:4000])
        for i in range(4000, len(text), 4000):
            await message.reply(text[i:i + 4000])
    except Exception:
        logging.exception("Tekshirishda xato")
        await status.edit_text("Xatolik yuz berdi. Birozdan keyin qayta urinib ko'ring.")


if __name__ == "__main__":
    asyncio.run(dp.start_polling(bot))
