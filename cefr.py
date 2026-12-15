"""CEFR Speaking: Part 1.1, 1.2, 2, 3 — savol, taymer, ovozli javobni baholash (bot.py ovoz oqimi orqali)."""
import asyncio
import json
import logging
import random
import time

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import BufferedInputFile, CallbackQuery, InputMediaPhoto, Message

import ai
import cefr_data as D
import content as C
from core import B, K, db, gate, pending, reward, say_reward, timers, tts_cache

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
    return K(*rows, [B("🎲 Tasodifiy part", "cf:r"), B("🎓 Mock imtihon", "cfx:start")], [B("📊 Natijalarim", "cf:stats")])


async def do_cefr(m: Message, uid: int):
    if m.chat.type != "private":
        return await m.answer("CEFR Speaking shaxsiy chatda ishlaydi. Menga shaxsiy xabar yozing 🙂")
    await m.answer("🎓 CEFR Speaking\nPartni tanlang. Har birida 15 ta savol bor.\n"
                   "Savol chiqadi → taymerni boshlang → 🎙 ovozli xabar yuboring, men baholab beraman.\n\n"
                   "ℹ️ Part 1.2 da rasmlar matn bilan tasvirlangan.", reply_markup=menu_kb())


@router.message(Command("cefr", "speaking"))
async def cmd_cefr(m: Message):
    await do_cefr(m, m.from_user.id)


mocks: dict[int, dict] = {}
ORDER = ["11", "12", "2", "3"]


async def show_q(m: Message, uid: int, part: str, idx: int | None = None, header: str = ""):
    bank = D.PARTS[part][2]
    idx = random.randrange(len(bank)) if idx is None else idx
    text, _ = D.show(part, idx)
    pending[uid] = key(part, idx)
    prep, speak = D.PARTS[part][3], D.PARTS[part][4]
    note = (f"\n\n⏱ {prep} soniya tayyorlanish, {speak} soniya gapirish." if prep >= 10
            else f"\n\n⏱ {speak} soniya ichida javob bering.")
    k = f"{part}.{idx}"
    rows = [[B("▶️ Taymerni boshlash", f"cft:{k}")]]
    if part == "12":
        rows.append([B("🖼 Rasmlarni ko'rish", f"cfi:{k}")])
    rows.append([B("💡 Namuna javob", f"cfm:{k}")])
    if header:
        rows.append([B("⏹ Mock'ni to'xtatish", "cfx:stop")])
    else:
        rows.append([B("🎲 Boshqa savol", f"cfn:{part}"), B("⬅️ Partlar", "cf:menu")])
    await m.answer(f"{header}{text}{note}\n({idx + 1}/{len(bank)})", reply_markup=K(*rows))


@router.callback_query(F.data.startswith("cf:"))
async def on_cf(cb: CallbackQuery):
    await cb.answer()
    v = cb.data[3:]
    if v == "menu":
        return await cb.message.answer("🎓 Partni tanlang:", reply_markup=menu_kb())
    if v == "stats":
        return await do_stats(cb.message, cb.from_user.id)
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


# ---------- namunaviy javob ----------
async def model_answer(part, idx):
    key = f"{part}.{idx}"
    r = await db.one("SELECT data FROM cefr_model WHERE key=?", key)
    if r:
        return json.loads(r["data"])
    async with gate:
        d = await ai.make_model_answer(D.show(part, idx)[1])
    await db.run("INSERT OR REPLACE INTO cefr_model(key,data,ts) VALUES(?,?,?)", key, json.dumps(d, ensure_ascii=False), int(time.time()))
    return d


@router.callback_query(F.data.startswith("cfm:"))
async def on_cfm(cb: CallbackQuery):
    p = parse("c" + cb.data[4:])
    if not p:
        return await cb.answer()
    await cb.answer("Namuna tayyorlanmoqda…")
    try:
        d = await model_answer(*p)
    except Exception:
        logging.exception("cefr namuna")
        return await cb.message.answer("Namunani tayyorlab bo'lmadi, keyinroq urinib ko'ring.")
    await cb.message.answer("💡 Namunaviy javob:\n\n" + d["ar"] + "\n\n🇺🇿 " + d["uz"] + "\n\n✅ Maslahatlar:\n" +
                            "\n".join(f"• {t}" for t in d["tips"]),
                            reply_markup=K([B("🔊 Eshitish", f"cfv:{cb.data[4:]}")]))


@router.callback_query(F.data.startswith("cfv:"))
async def on_cfv(cb: CallbackQuery):
    p = parse("c" + cb.data[4:])
    if not p:
        return await cb.answer()
    await cb.answer("Ovoz tayyorlanmoqda…")
    key = "cm" + cb.data[4:]
    try:
        if key in tts_cache:
            return await cb.message.answer_voice(tts_cache[key])
        d = await model_answer(*p)
        async with gate:
            wav = await ai.tts(d["ar"][:900])
        mp3 = await asyncio.to_thread(ai.wav_to_mp3, wav)
        if mp3:
            sent = await cb.message.answer_voice(BufferedInputFile(mp3, "namuna.mp3"))
            if getattr(sent, "voice", None):
                tts_cache[key] = sent.voice.file_id
        else:
            await cb.message.answer_document(BufferedInputFile(wav, "namuna.wav"))
    except Exception:
        logging.exception("cefr tts")
        await cb.message.answer("Ovozni tayyorlab bo'lmadi.")


# ---------- Part 1.2 rasmlari ----------
async def images(idx, only_cached=False):
    """[(a_bytes, b_bytes)] yoki None. Yetishmasa AI yaratadi va bazada saqlaydi."""
    out = []
    x = D.P12[idx]
    for side, desc in (("a", x[1]), ("b", x[3])):
        key = f"12.{idx}.{side}"
        r = await db.one("SELECT png FROM cefr_img WHERE key=?", key)
        if r:
            out.append(r["png"])
            continue
        if only_cached:
            return None
        async with gate:
            png = await ai.make_image(desc)
        await db.run("INSERT OR REPLACE INTO cefr_img(key,png,ts) VALUES(?,?,?)", key, png, int(time.time()))
        out.append(png)
    return out


@router.callback_query(F.data.startswith("cfi:"))
async def on_cfi(cb: CallbackQuery):
    p = parse("c" + cb.data[4:])
    if not p or p[0] != "12":
        return await cb.answer()
    await cb.answer("Rasmlar tayyorlanmoqda… (bir marta, 20-30 soniya)")
    try:
        a, b = await images(p[1])
    except Exception:
        logging.exception("cefr rasm")
        return await cb.message.answer("Rasmlarni yaratib bo'lmadi. Matnli tavsifdan foydalaning.")
    x = D.P12[p[1]]
    await cb.message.answer_media_group([
        InputMediaPhoto(media=BufferedInputFile(a, "a.png"), caption=f"A: {x[1]}"),
        InputMediaPhoto(media=BufferedInputFile(b, "b.png"), caption=f"B: {x[3]}")])


# ---------- natijalar ----------
def bar(v, n=10):
    k = round(v / 100 * n)
    return "█" * k + "░" * (n - k)


async def do_stats(m: Message, uid: int):
    st = await db.cefr_stats(uid)
    if not st["parts"]:
        return await m.answer("📊 Hali CEFR natijangiz yo'q. Biror partdan savol tanlab, ovozli javob bering.")
    L = ["📊 CEFR Speaking natijalaringiz", ""]
    allv, pron = [], []
    for code in ORDER:
        d = st["parts"].get(code)
        name = D.PARTS[code][0]
        if not d:
            L.append(f"{name}: —")
            continue
        allv.append(d["avg"])
        if d["pron"] is not None:
            pron.append(d["pron"])
        L.append(f"{name}: {bar(d['avg'])} {d['avg']} ({C.level_of(d['avg'])}) · {d['n']} urinish · eng yaxshi {d['best']}")
    if allv:
        L += ["", f"🎯 O'rtacha: {round(sum(allv) / len(allv))} → daraja {C.level_of(round(sum(allv) / len(allv)))}"]
    if pron:
        L.append(f"🗣 Talaffuz (harakat va makhraj): {round(sum(pron) / len(pron))}/100")
    weak = min((c for c in ORDER if c in st["parts"]), key=lambda c: st["parts"][c]["avg"])
    L += ["", f"💡 Eng zaif part: {D.PARTS[weak][0]} — shuni ko'proq mashq qiling."]
    L.append("📈 Oxirgi: " + " → ".join(str(r["overall"]) for r in st["recent"]))
    await m.answer("\n".join(L))


@router.message(Command("cefrnatija"))
async def cmd_stats(m: Message):
    await do_stats(m, m.from_user.id)


# ---------- mock imtihon ----------
@router.callback_query(F.data == "cfx:start")
async def on_mock_start(cb: CallbackQuery):
    await cb.answer()
    uid = cb.from_user.id
    mocks[uid] = {"i": 0, "res": []}
    await cb.message.answer("🎓 CEFR Speaking MOCK imtihon\n4 ta part ketma-ket: 1.1 → 1.2 → 2 → 3.\n"
                            "Har partda savol chiqadi, taymerni boshlab ovozli javob bering. Oxirida umumiy daraja aytiladi.")
    await show_q(cb.message, uid, ORDER[0], header="🎓 Mock 1/4 · ")


@router.callback_query(F.data == "cfx:stop")
async def on_mock_stop(cb: CallbackQuery):
    await cb.answer("To'xtatildi")
    mocks.pop(cb.from_user.id, None)
    await cb.message.answer("Mock to'xtatildi. Istasangiz /cefr dan qayta boshlang.")


@router.callback_query(F.data == "cfx:next")
async def on_mock_next(cb: CallbackQuery):
    await cb.answer()
    uid = cb.from_user.id
    st = mocks.get(uid)
    if not st:
        return
    await show_q(cb.message, uid, ORDER[st["i"]], header=f"🎓 Mock {st['i'] + 1}/4 · ")


async def after_check(m: Message, uid: int, key: str, overall: int):
    """bot.run_check dan chaqiriladi: mock davom etsa keyingi partga o'tkazadi."""
    st = mocks.get(uid)
    p = parse(key) if key else None
    if not st or not p or p[0] != ORDER[st["i"]]:
        return
    st["res"].append((p[0], overall))
    st["i"] += 1
    if st["i"] < len(ORDER):
        return await m.answer(f"✅ {D.PARTS[p[0]][0]} qabul qilindi ({overall}). Keyingi: {D.PARTS[ORDER[st['i']]][0]}",
                              reply_markup=K([B("▶️ Keyingi part", "cfx:next")]))
    mocks.pop(uid, None)
    avg = round(sum(v for _, v in st["res"]) / len(st["res"]))
    L = ["🎓 MOCK natijasi", ""] + [f"{D.PARTS[c][0]}: {bar(v)} {v}" for c, v in st["res"]]
    L += ["", f"🎯 Umumiy ball: {avg}/100 → CEFR daraja: {C.level_of(avg)}"]
    weak = min(st["res"], key=lambda x: x[1])
    L.append(f"💡 Eng zaif: {D.PARTS[weak[0]][0]}")
    await m.answer("\n".join(L))
    await say_reward(m, await reward(uid, 25, ("mock",)))
