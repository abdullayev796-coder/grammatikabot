"""⚔️ Duel: do'st bilan bir xil 5 savollik grammatika testi, kim ko'p to'g'ri topsa g'olib."""
import asyncio
import json
import logging
import random
import time

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

import ai
import content as C
from core import B, K, bot, db, gate, is_private, reward, say_reward

router = Router()
play: dict[int, dict] = {}   # uid -> {"code","i","ok"}
N = 5


async def do_duel(m: Message, uid: int):
    if not is_private(m):
        return await m.answer("Duel shaxsiy chatda ishlaydi.")
    keys = random.sample(list(C.TOPICS), min(6, len(C.TOPICS)))
    rows = [[B(C.TOPICS[k][0], f"du:{k}")] for k in keys]
    await m.answer("⚔️ Duel\nMavzuni tanlang. 5 ta savol tayyorlanadi, avval siz yechasiz, keyin do'stingizga havola yuborasiz. "
                   "U ham xuddi shu savollarni yechadi, kim ko'p topsa — g'olib.", reply_markup=K(*rows))


@router.message(Command("duel"))
async def cmd_duel(m: Message):
    await do_duel(m, m.from_user.id)


@router.callback_query(F.data.startswith("du:"))
async def on_topic(cb: CallbackQuery):
    await cb.answer("Savollar tayyorlanmoqda…")
    uid, k = cb.from_user.id, cb.data[3:]
    if k not in C.TOPICS:
        return
    title, hint = C.TOPICS[k]
    try:
        async with gate:
            qs = await ai.make_exercises(title, hint, N + 1)
    except Exception:
        logging.exception("duel savollari")
        return await cb.message.answer("Savollarni tayyorlab bo'lmadi, qayta urinib ko'ring.")
    qs = qs[:N]
    if len(qs) < 3:
        return await cb.message.answer("Savollar yetarli chiqmadi, qayta urinib ko'ring.")
    code = await db.duel_new(uid, title, qs)
    await ask(cb.message, uid, code, 0, 0)


async def load(code):
    d = await db.one("SELECT * FROM duels WHERE code=?", code)
    return (d, json.loads(d["qs"])) if d else (None, None)


async def ask(m: Message, uid: int, code: str, i: int, ok: int):
    d, qs = await load(code)
    play[uid] = {"code": code, "i": i, "ok": ok}
    q = qs[i]
    rows = [[B(f"{'ABCD'[j]}) {o}", f"dq:{code}:{i}:{j}")] for j, o in enumerate(q["options"])]
    await m.answer(f"⚔️ {d['title']} · {i + 1}/{len(qs)}\n{q['instruction']}\n\n{q['sentence']}", reply_markup=K(*rows))


@router.callback_query(F.data.startswith("dq:"))
async def on_answer(cb: CallbackQuery):
    _, code, i, j = cb.data.split(":")
    uid, i, j = cb.from_user.id, int(i), int(j)
    st = play.get(uid)
    if not st or st["code"] != code or st["i"] != i:
        return await cb.answer("Bu savol yopilgan", show_alert=True)
    d, qs = await load(code)
    q = qs[i]
    right = j == q["answer"]
    st["ok"] += right
    st["i"] += 1
    await cb.answer("✅ To'g'ri!" if right else f"❌ To'g'ri javob: {q['options'][q['answer']]}", show_alert=False)
    try:
        await cb.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    if st["i"] < len(qs):
        return await ask(cb.message, uid, code, st["i"], st["ok"])
    play.pop(uid, None)
    await finish(cb.message, uid, d, st["ok"], len(qs))


async def link_for(code):
    me = (await bot.get_me()).username
    return f"https://t.me/{me}?start=duel_{code}"


async def settle(uid: int, d, ok: int, n: int) -> dict:
    """Duel yakunini hisoblaydi (bot va ilova uchun umumiy)."""
    code = d["code"]
    if uid == d["creator"] and d["c_score"] is None:
        await db.run("UPDATE duels SET c_score=? WHERE code=?", ok, code)
        return {"role": "creator", "score": ok, "n": n, "link": await link_for(code)}
    await db.run("UPDATE duels SET o_score=?, done=1 WHERE code=?", ok, code)
    c = d["c_score"]
    win = uid if ok > c else (d["creator"] if c > ok else None)
    rw = await reward(uid, 8 + 2 * ok, ("duel_win",) if win == uid else ())
    try:
        await bot.send_message(d["creator"], f"⚔️ Duel natijasi ({d['title']})\nSiz: {c}/{n} · Raqib: {ok}/{n}\n"
                               + ("🤝 Durang!" if win is None else "🏆 Siz yutdingiz!" if win == d["creator"] else "😔 Yutqazdingiz."))
        r = await reward(d["creator"], 8 + 2 * c, ("duel_win",) if win == d["creator"] else ())
        if r["badges"] or r["goal_done"]:
            from core import reward_lines
            await bot.send_message(d["creator"], "\n".join(reward_lines(r)))
    except Exception:
        pass
    return {"role": "opponent", "score": ok, "c": c, "n": n, "result": "draw" if win is None else ("win" if win == uid else "lose"),
            "reward": rw}


async def finish(m: Message, uid: int, d, ok: int, n: int):
    r = await settle(uid, d, ok, n)
    if r["role"] == "creator":
        return await m.answer(f"Natijangiz: {ok}/{n}\n\nEndi do'stingizni chaqiring 👇\n{r['link']}",
                              reply_markup=K([B("📨 Havolani ulashish", "dux:share:" + d["code"])]))
    res = {"draw": "🤝 Durang!", "win": "🏆 Siz yutdingiz!", "lose": "😔 Bu safar yutqazdingiz."}[r["result"]]
    await m.answer(f"⚔️ Duel natijasi\nSiz: {ok}/{n} · Raqib: {r['c']}/{n}\n{res}")
    await say_reward(m, r["reward"])


@router.callback_query(F.data.startswith("dux:share:"))
async def on_share(cb: CallbackQuery):
    await cb.answer()
    code = cb.data[10:]
    me = (await bot.get_me()).username
    await cb.message.answer(f"Do'stingizga shu havolani yuboring:\nhttps://t.me/{me}?start=duel_{code}")


async def join(m: Message, code: str):
    """/start duel_<kod> dan chaqiriladi."""
    uid = m.from_user.id
    d, qs = await load(code)
    if not d:
        return await m.answer("Bu duel topilmadi.")
    if d["creator"] == uid:
        return await m.answer("Bu sizning duelingiz. Havolani do'stingizga yuboring 🙂")
    if d["c_score"] is None:
        return await m.answer("Duel hali tayyor emas. Do'stingiz savollarni tugatsin.")
    if d["done"] or (d["opponent"] and d["opponent"] != uid):
        return await m.answer("Bu duelda raqib allaqachon topilgan.")
    await db.run("UPDATE duels SET opponent=? WHERE code=? AND opponent IS NULL", uid, code)
    await m.answer(f"⚔️ Duel: {d['title']}\nRaqibingiz {d['c_score']}/{len(qs)} topgan. Boshladik!")
    await ask(m, uid, code, 0, 0)
