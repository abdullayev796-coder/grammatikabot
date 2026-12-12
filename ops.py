"""Texnik xizmatlar (faqat adminlar uchun):
  - bot xatolari haqida ADMIN_IDS'ga Telegram xabari (bir xil xato 10 daqiqada bir marta);
  - bazaning kunlik zaxira nusxasi (siqilgan fayl) va /zaxira, /holat buyruqlari.
Hammasi ADMIN_IDS o'zgaruvchisi to'ldirilgan bo'lsagina ishlaydi."""
import asyncio
import gzip
import logging
import os
import tempfile
import time
from datetime import datetime

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import BufferedInputFile, Message

from core import ADMIN_IDS, bot, db
from db import TZ

router = Router()
log = logging.getLogger("ops")
THROTTLE = 600            # bir xil xato haqida xabar oralig'i (soniya)
MAX_FILE = 48 * 1024 * 1024  # Telegram botlari uchun fayl chegarasi ~50 MB
_seen: dict[str, float] = {}
_loop: asyncio.AbstractEventLoop | None = None
_tasks: set = set()


async def notify_admins(text: str):
    for uid in ADMIN_IDS:
        try:
            await bot.send_message(uid, text[:3800])
        except Exception as e:  # xabar yuborilmasa, xatoni qaytadan shu yerga yubormaymiz
            log.warning("adminga xabar yuborilmadi (%s): %s", uid, e)


class AdminLogHandler(logging.Handler):
    """ERROR darajadagi har bir log yozuvini (logging.exception ham) adminga yuboradi."""

    def emit(self, record: logging.LogRecord):
        if record.levelno < logging.ERROR or not ADMIN_IDS or _loop is None or record.name.startswith(("ops", "aiohttp.access")):
            return
        try:
            text = self.format(record)
            sig = f"{record.name}|{record.getMessage()[:80]}|{record.exc_info[0].__name__ if record.exc_info else ''}"
        except Exception:
            return
        now = time.time()
        if now - _seen.get(sig, 0) < THROTTLE:
            return
        _seen[sig] = now
        for k in [k for k, t in _seen.items() if now - t > 3600]:
            _seen.pop(k, None)
        t = _loop.create_task(notify_admins("⚠️ Bot xatosi\n\n" + text[-3500:]))
        _tasks.add(t)
        t.add_done_callback(_tasks.discard)


def install(loop: asyncio.AbstractEventLoop):
    """main() ichida, ishlayotgan event loop bilan chaqiriladi."""
    global _loop
    _loop = loop
    h = AdminLogHandler(level=logging.ERROR)
    h.setFormatter(logging.Formatter("%(name)s: %(message)s"))
    logging.getLogger().addHandler(h)
    if ADMIN_IDS:
        t = loop.create_task(startup_note())
        _tasks.add(t)
        t.add_done_callback(_tasks.discard)


async def startup_note():
    if time.time() - _seen.get("startup", 0) > THROTTLE:  # qayta-qayta ishga tushsa xabar bermaydi
        _seen["startup"] = time.time()
        await notify_admins("🟢 Bot ishga tushdi.")


# ---------------- zaxira ----------------
def _snapshot() -> bytes:
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "bot.db")
        db.backup_to(p)
        with open(p, "rb") as f:
            return gzip.compress(f.read(), 6)


async def send_backup(to=None):
    """Bazaning izchil nusxasini adminlarga fayl qilib yuboradi."""
    targets = [to] if to else list(ADMIN_IDS)
    if not targets:
        return log.warning("ADMIN_IDS bo'sh: zaxira yuborilmadi")
    data = await asyncio.to_thread(_snapshot)
    name = f"bot-{datetime.now(TZ):%Y%m%d-%H%M}.db.gz"
    if len(data) > MAX_FILE:
        return await notify_admins(f"⚠️ Baza zaxirasi {len(data) // 1048576} MB — Telegram orqali yuborib bo'lmaydi. "
                                   "Railway Volume'dan qo'lda nusxa oling.")
    cap = (f"💾 Baza zaxirasi ({len(data) // 1024} KB). Tiklash: faylni oching (gunzip) va Railway Volume'dagi "
           "/data/bot.db o'rniga qo'ying.")
    for uid in targets:
        try:
            await bot.send_document(uid, BufferedInputFile(data, name), caption=cap)
        except Exception as e:
            log.warning("zaxira yuborilmadi (%s): %s", uid, e)


@router.message(Command("zaxira"))
async def cmd_backup(m: Message):
    if m.from_user.id not in ADMIN_IDS:
        return
    await m.answer("⏳ Zaxira tayyorlanmoqda…")
    await send_backup(m.from_user.id)


@router.message(Command("holat"))
async def cmd_status(m: Message):
    if m.from_user.id not in ADMIN_IDS:
        return
    d = datetime.now(TZ).strftime("%Y-%m-%d")
    u = (await db.one("SELECT COUNT(*) n FROM users"))["n"]
    act = (await db.one("SELECT COUNT(DISTINCT user_id) n FROM activity WHERE day=?", d))["n"]
    a = (await db.one("SELECT COUNT(*) n FROM attempts WHERE ts>=?", int(time.time()) - 86400))["n"]
    subs = (await db.one("SELECT COUNT(*) n FROM subs WHERE expires>?", int(time.time())))["n"]
    size = os.path.getsize(os.getenv("DB_PATH", "data/bot.db")) // 1024 if os.path.exists(os.getenv("DB_PATH", "data/bot.db")) else 0
    await m.answer(f"📊 Holat\n\nFoydalanuvchilar: {u}\nBugun faol: {act}\nOxirgi 24 soatda tekshiruv: {a}\n"
                   f"Faol o'qituvchi obunalari: {subs}\nBaza hajmi: {size} KB")
