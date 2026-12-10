"""Umumiy obyektlar: bot, dispatcher, baza, sozlamalar va umumiy holatlar."""
import asyncio
import logging
import os

from aiogram import BaseMiddleware, Bot, Dispatcher
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message, WebAppInfo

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


def menu_kb(private=True):
    rows = [[B("🎯 Mashq (ovoz)", "m:task"), B("⏱ Monolog", "m:p2")],
            [B("🧪 Grammatika testi", "m:tx"), B("🔁 Takrorlash", "m:rev")],
            [B("📚 Xatolarim", "m:mis"), B("📖 Qoidalar", "m:rules")],
            [B("🔤 Lug'at", "m:vocab"), B("📅 Haftalik reja", "m:plan")],
            [B("📊 Statistika", "m:stats"), B("👥 Taklif", "m:ref")]]
    if WEBAPP_URL and private:
        rows.append([InlineKeyboardButton(text="📱 Ilovani ochish", web_app=WebAppInfo(url=WEBAPP_URL + "/app"))])
    return K(*rows)


class Seen(BaseMiddleware):
    async def __call__(self, handler, event, data):
        u = data.get("event_from_user")
        if u and not u.is_bot:
            data["is_new"] = await db.touch_user(u.id, u.full_name, u.username)
        return await handler(event, data)


dp.message.outer_middleware(Seen())
dp.callback_query.outer_middleware(Seen())
