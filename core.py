"""Umumiy obyektlar: bot, dispatcher, baza, sozlamalar va umumiy holatlar."""
import asyncio
import logging
import os

from aiogram import BaseMiddleware, Bot, Dispatcher
from aiogram.types import (InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, Message, ReplyKeyboardMarkup,
                           WebAppInfo)

from db import DB

TOKEN = os.environ["BOT_TOKEN"]
DB_PATH = os.getenv("DB_PATH", "data/bot.db")
WEBAPP_URL = os.getenv("WEBAPP_URL", "").rstrip("/")  # masalan https://xxx.up.railway.app
ADMIN_KEY = os.getenv("ADMIN_KEY", "")
FREE_DAILY = int(os.getenv("FREE_DAILY", "0"))  # 0 = cheksiz
REF_BONUS = int(os.getenv("REF_BONUS", "5"))
PORT = int(os.getenv("PORT", "8080"))
ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()}

logging.basicConfig(level=logging.INFO)
bot = Bot(TOKEN)
dp = Dispatcher()
db = DB(DB_PATH)
gate = asyncio.Semaphore(5)  # Gemini'ga bir vaqtda 5 so'rov; qolgani navbatda kutadi

pending: dict[int, str] = {}      # uid -> vazifa kaliti (s3, p1, a12, d5.2)
timers: dict[int, asyncio.Task] = {}
quizzes: dict[int, dict] = {}
waiting: dict[int, tuple] = {}    # uid -> ("classname",) | ("assign", id) | ("plan", id)
tts_cache: dict[str, str] = {}    # kalit -> telegram file_id


def B(text, data):
    return InlineKeyboardButton(text=text, callback_data=data)


def K(*rows):
    return InlineKeyboardMarkup(inline_keyboard=[list(r) for r in rows])


def is_private(m: Message) -> bool:
    return m.chat.type == "private"


# Pastki doimiy menyu: asosiy menyu va bo'limlar (har bo'limda "Asosiy menyu" tugmasi)
BACK = "⬅️ Asosiy menyu"
MENUS = {
    "main": [["🎤 Gapirish", "✍️ Yozish"],
             ["🧪 Grammatika", "🔤 Lug'at"],
             ["📱 Ilovani ochish"],
             ["📈 Statistikam", "🔁 Takrorlash"],
             ["📅 Haftalik reja", "👥 Taklif"],
             ["👩‍🏫 Sinflar", "⭐ Tarif"]],
    "speak": [["🎯 Mashq (ovoz)", "⏱ Monolog"], ["📝 Vazifalarim"], [BACK]],
    "write": [["✍️ Matn tekshirish", "📖 Qoidalar"], [BACK]],
    "gram": [["🧪 Mavzuli test", "📚 Xatolarim"], ["📖 Qoidalar kutubxonasi", "📤 Eksport"], [BACK]],
    "vocab": [["🔤 Lug'at kartochkalari", "🌅 Kunning so'zi"], [BACK]],
}
# bo'lim tugmasi -> (menyu kaliti, bo'lim xabari)
SECTIONS = {"🎤 Gapirish": ("speak", "🎤 Gapirish bo'limi. Mashq turini tanlang:"),
            "✍️ Yozish": ("write", "✍️ Yozish bo'limi. Arabcha matn yuboring yoki tanlang:"),
            "🧪 Grammatika": ("gram", "🧪 Grammatika bo'limi. Tanlang:"),
            "🔤 Lug'at": ("vocab", "🔤 Lug'at bo'limi. Tanlang:")}
MENU_TEXTS = {t for rows in MENUS.values() for r in rows for t in r}


def menu_kb(private=True, which="main"):
    """Shaxsiy chatda pastki doimiy tugmalar; guruhda hech narsa."""
    if not private:
        return None
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text=t) for t in r] for r in MENUS[which]],
                               resize_keyboard=True, is_persistent=True, input_field_placeholder="Bo'limni tanlang")


def app_kb():
    if not WEBAPP_URL:
        return None
    return K([InlineKeyboardButton(text="📱 Ilovani ochish", web_app=WebAppInfo(url=WEBAPP_URL + "/app"))])


class Seen(BaseMiddleware):
    async def __call__(self, handler, event, data):
        u = data.get("event_from_user")
        if u and not u.is_bot:
            data["is_new"] = await db.touch_user(u.id, u.full_name, u.username)
        return await handler(event, data)


dp.message.outer_middleware(Seen())
dp.callback_query.outer_middleware(Seen())
