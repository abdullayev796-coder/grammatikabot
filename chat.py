"""💬 AI suhbatdosh: rolli arabcha suhbat (ovoz yoki matn), xatolar daftarga tushadi."""
import asyncio
import io
import logging
import re

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import BufferedInputFile, CallbackQuery, Message

import ai
import content as C
from core import B, FREE_DAILY, K, bot, db, gate, is_private, reward, say_reward, tts_cache

router = Router()
AR = re.compile(r"[؀-ۿ]")
MAX_TURNS = 6

SCENARIOS = {
    "shop": ("🛒", "Do'konda", "Sen arabcha do'kondor (bozorchi)san. Talaba xaridor: nimadir sotib olmoqchi, narx so'raydi."),
    "doctor": ("🩺", "Shifokorda", "Sen shifokorsan. Talaba bemor: shikoyatlarini aytadi, sen savol berib maslahat berasan."),
    "job": ("💼", "Ish suhbati", "Sen ish beruvchisan va talaba bilan oddiy ish suhbati o'tkazasan (tajriba, qiziqishlar)."),
    "rest": ("🍽", "Restoranda", "Sen ofitsiantsan. Talaba restoranda buyurtma beradi."),
    "hotel": ("🏨", "Mehmonxonada", "Sen mehmonxona administratorisan. Talaba xona band qilmoqchi."),
    "way": ("🧭", "Yo'l so'rash", "Sen shahar aholisisan. Talaba yo'lni so'raydi (bekat, bank, masjid, kasalxona)."),
    "friend": ("🤝", "Yangi do'st", "Sen talaba bilan endigina tanishgan arab do'stisan: oila, o'qish, hobbi haqida suhbat."),
    "airport": ("✈️", "Aeroportda", "Sen aeroport xodimisan. Talaba reys, bagaj va hujjatlar haqida so'raydi."),
}

chats: dict[int, dict] = {}   # uid -> {"sc","hist","n","errs"}


def scenarios_kb():
    ks = list(SCENARIOS)
    rows = [[B(f"{SCENARIOS[k][0]} {SCENARIOS[k][1]}", f"ch:{k}") for k in ks[i:i + 2]] for i in range(0, len(ks), 2)]
    return K(*rows)


async def do_chat(m: Message, uid: int):
    if not is_private(m):
        return await m.answer("Suhbatdosh shaxsiy chatda ishlaydi.")
    chats.pop(uid, None)
    await m.answer("💬 AI suhbatdosh\nVaziyatni tanlang. Men rol o'ynayman, siz arabcha (ovoz yoki matn) javob berasiz. "
                   f"{MAX_TURNS} ta almashinuvdan keyin natija beraman.", reply_markup=scenarios_kb())


@router.message(Command("suhbat"))
async def cmd_chat(m: Message):
    await do_chat(m, m.from_user.id)


async def speak(m: Message, text: str):
    try:
        async with gate:
            wav = await ai.tts(text[:600])
        mp3 = await asyncio.to_thread(ai.wav_to_mp3, wav)
        if mp3:
            await m.answer_voice(BufferedInputFile(mp3, "suhbat.mp3"))
        else:
            await m.answer_document(BufferedInputFile(wav, "suhbat.wav"))
    except Exception:
        logging.warning("suhbat tts xatosi")


def stop_kb():
    return K([B("⏹ Suhbatni tugatish", "chx:end")])


@router.callback_query(F.data.startswith("ch:"))
async def on_start(cb: CallbackQuery):
    await cb.answer()
    uid, k = cb.from_user.id, cb.data[3:]
    if k not in SCENARIOS:
        return
    try:
        async with gate:
            o = await ai.chat_open(SCENARIOS[k][2])
    except Exception:
        logging.exception("suhbat boshlash")
        return await cb.message.answer("Suhbatni boshlab bo'lmadi, birozdan keyin urinib ko'ring.")
    chats[uid] = {"sc": k, "hist": [("a", o.reply)], "n": 0, "errs": []}
    await cb.message.answer(f"{SCENARIOS[k][0]} {SCENARIOS[k][1]}\n\n{o.reply}\n🇺🇿 {o.reply_uz}\n\n"
                            "🎙 Ovozli xabar yoki arabcha matn bilan javob bering.", reply_markup=stop_kb())
    await speak(cb.message, o.reply)


async def turn(m: Message, voice=None, text=None):
    uid = m.from_user.id
    st = chats.get(uid)
    if not st:
        return
    if not await db.use_check(uid, FREE_DAILY):
        chats.pop(uid, None)
        return await m.reply("🔒 Bugungi bepul tekshiruvlar tugadi. /taklif orqali bonus oling.")
    status = await m.reply("⏳ …")
    try:
        audio = None
        if voice:
            buf = io.BytesIO()
            await bot.download(voice, destination=buf)
            audio = buf.getvalue()
        last = st["n"] + 1 >= MAX_TURNS
        async with gate:
            t = await ai.chat_turn(SCENARIOS[st["sc"]][2], st["hist"], audio=audio, text=text, closing=last)
    except Exception:
        logging.exception("suhbat xatosi")
        return await status.edit_text("Xatolik. Qayta yuboring.")
    if not t.is_arabic:
        return await status.edit_text("Arabcha gapiring yoki yozing 🙂")
    st["n"] += 1
    st["hist"] += [("u", t.heard), ("a", t.reply)]
    st["errs"] += t.errors
    L = [f"🗣 Siz: {t.heard}", f"💡 {t.tip}", ""]
    if t.errors:
        L += [f"• ❌ {e.wrong} → ✅ {e.right}" for e in t.errors[:3]] + [""]
    L += [f"🤖 {t.reply}", f"🇺🇿 {t.reply_uz}", f"({st['n']}/{MAX_TURNS})"]
    await status.edit_text("\n".join(L), reply_markup=None if st["n"] >= MAX_TURNS else stop_kb())
    if st["n"] >= MAX_TURNS:
        return await finish(m, uid)
    await speak(m, t.reply)


async def finish(m: Message, uid: int):
    st = chats.pop(uid, None)
    if not st or st["n"] == 0:
        return await m.answer("Suhbat tugadi.")
    if st["errs"]:
        await db.add_mistakes(uid, None, st["errs"])
    codes = ("chat",) if st["n"] >= MAX_TURNS else ()
    await m.answer(f"🏁 Suhbat tugadi!\nAlmashinuvlar: {st['n']} · Topilgan xatolar: {len(st['errs'])}"
                   + ("\n📚 Xatolar daftarga qo'shildi." if st["errs"] else "\n🎉 Xatosiz!"),
                   reply_markup=K([B("🔄 Yangi suhbat", "chx:new")]))
    await say_reward(m, await reward(uid, 5 + 3 * st["n"], codes))


@router.callback_query(F.data == "chx:end")
async def on_end(cb: CallbackQuery):
    await cb.answer()
    await finish(cb.message, cb.from_user.id)


@router.callback_query(F.data == "chx:new")
async def on_new(cb: CallbackQuery):
    await cb.answer()
    await do_chat(cb.message, cb.from_user.id)


async def on_voice(m: Message):
    await turn(m, voice=m.voice)


async def on_text(m: Message):
    if len(AR.findall(m.text)) < 2:
        return await m.reply("Arabcha yozing yoki ovozli xabar yuboring 🙂")
    await turn(m, text=m.text)
