"""CEFR Speaking: Part 1.1, 1.2, 2, 3 — savol, taymer, ovozli javobni baholash (bot.py ovoz oqimi orqali)."""
import asyncio
import random
import time

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

import cefr_data as D
from core import B, K, pending, timers

router = Router()


def key(part, idx):
    return f"c{part}.{idx}"


def parse(k):
    """'c12.3' -> ('12', 3) yoki None"""
    try:
        part, idx = k[1:].split(".")
        if part in D.PARTS and 0 <= int(idx) < len(D.PARTS[part][2]):
            return part, int(idx)
    except (ValueError, AttributeError):
        pass
    return None


def task_for(k):
    """resolve_task uchun: (ko'rsatiladigan matn, AI uchun matn)"""
    p = parse(k)
    if not p:
        return None
    return D.show(*p)


def menu_kb():
    rows = [[B(f"{D.PARTS[p][0]} · {D.PARTS[p][1]}", f"cf:{p}")] for p in D.PARTS]
    return K(*rows, [B("🎲 Tasodifiy part", "cf:r")])


async def do_cefr(m: Message, uid: int):
    if m.chat.type != "private":
        return await m.answer("CEFR Speaking shaxsiy chatda ishlaydi. Menga shaxsiy xabar yozing 🙂")
    await m.answer("🎓 CEFR Speaking\nPartni tanlang. Har birida 15 ta savol bor.\n"
                   "Savol chiqadi → taymerni boshlang → 🎙 ovozli xabar yuboring, men baholab beraman.\n\n"
                   "ℹ️ Part 1.2 da rasmlar matn bilan tasvirlangan.", reply_markup=menu_kb())


@router.message(Command("cefr", "speaking"))
async def cmd_cefr(m: Message):
    await do_cefr(m, m.from_user.id)


async def show_q(m: Message, uid: int, part: str, idx: int | None = None):
    bank = D.PARTS[part][2]
    idx = random.randrange(len(bank)) if idx is None else idx
    text, _ = D.show(part, idx)
    pending[uid] = key(part, idx)
    prep, speak = D.PARTS[part][3], D.PARTS[part][4]
    note = (f"\n\n⏱ {prep} soniya tayyorlanish, {speak} soniya gapirish." if prep >= 10
            else f"\n\n⏱ {speak} soniya ichida javob bering.")
    await m.answer(f"{text}{note}\n({idx + 1}/{len(bank)})",
                   reply_markup=K([B("▶️ Taymerni boshlash", f"cft:{part}.{idx}")],
                                  [B("🎲 Boshqa savol", f"cfn:{part}"), B("⬅️ Partlar", "cf:menu")]))


@router.callback_query(F.data.startswith("cf:"))
async def on_cf(cb: CallbackQuery):
    await cb.answer()
    v = cb.data[3:]
    if v == "menu":
        return await cb.message.answer("🎓 Partni tanlang:", reply_markup=menu_kb())
    if v == "r":
        v = random.choice(list(D.PARTS))
    if v in D.PARTS:
        await show_q(cb.message, cb.from_user.id, v)


@router.callback_query(F.data.startswith("cfn:"))
async def on_cfn(cb: CallbackQuery):
    await cb.answer()
    part = cb.data[4:]
    if part in D.PARTS:
        await show_q(cb.message, cb.from_user.id, part)


def fmt(s):
    s = int(s)
    return f"{s // 60}:{s % 60:02d}"


async def run_timer(m: Message, part: str, idx: int):
    name, _, _, prep, speak = D.PARTS[part]
    body = D.show(part, idx)[0]
    msg = await m.answer("⏱ Boshlanmoqda…")
    try:
        for label, secs in (("🧠 Tayyorlanish", prep), ("🎙 Gapirish", speak)):
            if label.startswith("🎙"):
                await m.answer("🎙 Endi gapiring! Ovozli xabar yuboring.")
            end = time.monotonic() + secs
            while (left := end - time.monotonic()) > 0:
                try:
                    await msg.edit_text(f"{name} · {label}\n⏱ {fmt(left)}\n\n{body}")
                except Exception:
                    pass
                await asyncio.sleep(min(5 if secs <= 60 else 10, left))
        await msg.edit_text(f"⏰ Vaqt tugadi!\n\n{body}")
        await m.answer("Ovozli xabarni hali yubormagan bo'lsangiz, hozir yuboring 🎙")
    except asyncio.CancelledError:
        return


@router.callback_query(F.data.startswith("cft:"))
async def on_cft(cb: CallbackQuery):
    await cb.answer()
    uid = cb.from_user.id
    p = parse("c" + cb.data[4:])
    if not p:
        return
    if (t := timers.pop(uid, None)) and not t.done():
        t.cancel()
    pending[uid] = key(*p)
    timers[uid] = asyncio.create_task(run_timer(cb.message, *p))
