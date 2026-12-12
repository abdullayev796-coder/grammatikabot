"""O'rganish va rag'bat: diktant, tarjima mashqi, matn o'qish, qiyin so'zlar,
kunlik maqsad, nishonlar va haftalik reyting."""
import asyncio
import difflib
import logging
import random
import re
import time
from datetime import datetime
from types import SimpleNamespace as NS

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import BufferedInputFile, CallbackQuery, Message

import ai
import content as C
from core import B, K, db, gate, reward, say_reward, tts_cache, waiting, pending
from db import TZ

router = Router()
dictations: dict[int, dict] = {}   # uid -> {"text", "tr"}
reads: dict[int, dict] = {}        # uid -> matn o'qish seansi
hard_last: dict[int, int] = {}     # uid -> oxirgi ko'rsatilgan qiyin so'z


# =====================================================================
# Arabcha matnlarni solishtirish (diktant uchun)
# =====================================================================
_MARKS = re.compile(r"[ً-ٰٟـۖ-ۭ]")  # harakatlar, tatvil, kichik belgilar
_ALEF = re.compile("[أإآٱ]")


def norm_word(w: str) -> str:
    """Harakat va tinish belgilarisiz, alif va ya shakllari bir xil ko'rinishda."""
    w = _ALEF.sub("ا", _MARKS.sub("", w)).replace("ى", "ي")
    return re.sub(r"[^ء-ي]", "", w)


def words_of(s: str) -> list[str]:
    return [w for w in s.split() if norm_word(w)]


def compare(target: str, typed: str):
    """Qaytaradi: (hammasi to'g'rimi, [(yozilgan, to'g'risi)], o'xshashlik foizi).
    "" yozilgan = so'z tushirib qoldirilgan; "" to'g'risi = ortiqcha so'z."""
    tw, uw = words_of(target), words_of(typed)
    tn, un = [norm_word(w) for w in tw], [norm_word(w) for w in uw]
    sm = difflib.SequenceMatcher(None, tn, un, autojunk=False)
    pairs = []
    for op, a1, a2, b1, b2 in sm.get_opcodes():
        if op == "equal":
            continue
        pairs.append((" ".join(uw[b1:b2]), " ".join(tw[a1:a2])))
    ok = tn == un
    pct = round(sm.ratio() * 100) if tn or un else 0
    return ok, pairs, pct


def pair_mistakes(pairs):
    """Faqat almashtirilgan so'zlarni (ikkalasi ham bor) xatolar daftari uchun tayyorlaydi."""
    out = []
    for wrong, right in pairs:
        if wrong and right:
            out.append(NS(type="imlo", wrong=wrong, right=right, rule="Eshitib yozish (diktant)",
                          explanation=f"Diktantda «{wrong}» deb yozdingiz, to'g'ri yozilishi «{right}»."))
    return out


# =====================================================================
# Ovoz yuborish (diktant uchun)
# =====================================================================
async def send_audio(m: Message, text: str, key: str, caption=None, markup=None):
    if key in tts_cache:
        return await m.answer_voice(tts_cache[key], caption=caption, reply_markup=markup)
    wav = await ai.tts(text)
    mp3 = await asyncio.to_thread(ai.wav_to_mp3, wav)
    if mp3:
        sent = await m.answer_voice(BufferedInputFile(mp3, "diktant.mp3"), caption=caption, reply_markup=markup)
        if getattr(sent, "voice", None):
            tts_cache[key] = sent.voice.file_id
    else:
        await m.answer_document(BufferedInputFile(wav, "diktant.wav"), caption=caption, reply_markup=markup)


# =====================================================================
# 1) Diktant
# =====================================================================
async def do_dictation(m: Message, uid: int):
    st = await m.answer("🎧 Diktant tayyorlanmoqda…")
    try:
        async with gate:
            d = await ai.make_dictation()
        dictations[uid] = {"text": d.sentence.strip(), "tr": d.translation, "n": time.time()}
        waiting[uid] = ("dict",)
        await send_audio(m, d.sentence, f"dk{uid}_{int(time.time())}",
                         caption="🎧 Eshiting va eshitganingizni arabcha YOZING (harakatlar shart emas).",
                         markup=K([B("🔁 Qayta eshitish", "dk:again"), B("🏳️ Javobni ko'rsat", "dk:give")]))
        await st.delete()
    except Exception:
        logging.exception("diktant xatosi")
        await st.edit_text("Diktantni tayyorlab bo'lmadi, birozdan keyin qayta urinib ko'ring.")


@router.message(Command("diktant"))
async def cmd_dictation(m: Message):
    await do_dictation(m, m.from_user.id)


@router.callback_query(F.data == "dk:again")
async def on_dk_again(cb: CallbackQuery):
    z = dictations.get(cb.from_user.id)
    if not z:
        return await cb.answer("Diktant tugagan. Yangisini boshlang: /diktant", show_alert=True)
    await cb.answer("Ovoz tayyorlanmoqda…")
    waiting[cb.from_user.id] = ("dict",)
    try:
        await send_audio(cb.message, z["text"], f"dkr{z['n']}")
    except Exception:
        logging.exception("diktant ovozi")


@router.callback_query(F.data == "dk:give")
async def on_dk_give(cb: CallbackQuery):
    z = dictations.pop(cb.from_user.id, None)
    waiting.pop(cb.from_user.id, None)
    if not z:
        return await cb.answer("Diktant tugagan", show_alert=True)
    await cb.answer()
    await cb.message.answer(f"✅ To'g'ri yozilishi:\n{z['text']}\n\n🇺🇿 {z['tr']}",
                            reply_markup=K([B("🎧 Yana diktant", "dk:new")]))


@router.callback_query(F.data == "dk:new")
async def on_dk_new(cb: CallbackQuery):
    await cb.answer()
    await do_dictation(cb.message, cb.from_user.id)


async def check_dictation(m: Message, text: str):
    """Foydalanuvchi diktant javobini yozganda (bot.on_text chaqiradi)."""
    uid = m.from_user.id
    z = dictations.get(uid)
    if not z:
        return await m.answer("Diktant topilmadi. Yangisini boshlang: /diktant")
    if len(re.findall(r"[؀-ۿ]", text)) < 2:
        waiting[uid] = ("dict",)
        return await m.answer("Arabcha yozing, iltimos. Eshitganingizni arab harflarida yozing.")
    dictations.pop(uid, None)
    ok, pairs, pct = compare(z["text"], text)
    if ok:
        L = [f"✅ Ajoyib! Hammasi to'g'ri ({pct}%).", "", z["text"], f"🇺🇿 {z['tr']}"]
        xp, extra = C.XP["dict_ok"], ("dictation",)
    else:
        L = [f"📝 Natija: {pct}%", "", "❌ Xatolar:"]
        L += [f"• {w or '—'} → {r or '—'}" for w, r in pairs]
        L += ["", f"✅ To'g'ri yozilishi:\n{z['text']}", f"🇺🇿 {z['tr']}"]
        ms = pair_mistakes(pairs)
        if ms:
            await db.add_mistakes(uid, None, ms)
            L += ["", f"📚 {len(ms)} ta xato daftarga qo'shildi, 1 kundan keyin takrorlashga chiqadi."]
        xp, extra = C.XP["dict_bad"], ()
    await m.answer("\n".join(L), reply_markup=K([B("🎧 Yana diktant", "dk:new"), B("🗣 Eshitish", "dk:hear")]))
    dictations[uid] = {**z, "done": True}  # "Eshitish" tugmasi uchun saqlab turamiz
    await say_reward(m, await reward(uid, xp, extra))


@router.callback_query(F.data == "dk:hear")
async def on_dk_hear(cb: CallbackQuery):
    z = dictations.get(cb.from_user.id)
    if not z:
        return await cb.answer("Ovoz endi mavjud emas", show_alert=True)
    await cb.answer("Ovoz tayyorlanmoqda…")
    try:
        await send_audio(cb.message, z["text"], f"dkr{z['n']}")
    except Exception:
        logging.exception("diktant ovozi")


# =====================================================================
# 2) Tarjima mashqi (javob: ovoz yoki matn; baholash bot.run_check orqali)
# =====================================================================
async def do_translate(m: Message, uid: int, idx: int | None = None):
    idx = random.randrange(len(C.TRANS)) if idx is None else idx
    pending[uid] = f"t{idx}"
    uz, _ = C.TRANS[idx]
    await m.answer(f"🔁 Arabchaga tarjima qiling:\n\n«{uz}»\n\n🎙 Ovozli xabar yoki arabcha matn bilan javob bering.",
                   reply_markup=K([B("🎲 Boshqa gap", "tr:new")]))


@router.message(Command("tarjima"))
async def cmd_translate(m: Message):
    await do_translate(m, m.from_user.id)


@router.callback_query(F.data == "tr:new")
async def on_tr_new(cb: CallbackQuery):
    await cb.answer()
    await do_translate(cb.message, cb.from_user.id)


# =====================================================================
# 3) Matn o'qish
# =====================================================================
async def do_reading(m: Message, uid: int):
    st = await m.answer("📖 Matn tayyorlanmoqda…")
    try:
        async with gate:
            r = await ai.make_reading()
    except Exception:
        logging.exception("o'qish xatosi")
        return await st.edit_text("Matnni tayyorlab bo'lmadi, birozdan keyin qayta urinib ko'ring.")
    reads[uid] = {**r, "i": 0, "ok": 0}
    await st.edit_text(f"📖 {r['title']}\n\n{r['text']}\n\nMatnni o'qing, so'ng savollarga o'ting.",
                       reply_markup=K([B("❓ Savollarga o'tish", "rd:go")], [B("👁 Tarjimasi", "rd:tr")]))


@router.message(Command("oqish"))
async def cmd_reading(m: Message):
    await do_reading(m, m.from_user.id)


@router.callback_query(F.data == "rd:tr")
async def on_rd_tr(cb: CallbackQuery):
    z = reads.get(cb.from_user.id)
    if not z:
        return await cb.answer("Matn tugagan. /oqish", show_alert=True)
    await cb.answer()
    await cb.message.answer(f"🇺🇿 {z['translation']}")


async def ask_read(m: Message, uid: int):
    z = reads[uid]
    q = z["questions"][z["i"]]
    rows = [[B(f"{'ABC'[j]}) {o}", f"ra:{z['i']}:{j}")] for j, o in enumerate(q["options"])]
    await m.answer(f"❓ {z['i'] + 1}/{len(z['questions'])}\n\n{q['question']}", reply_markup=K(*rows))


@router.callback_query(F.data == "rd:go")
async def on_rd_go(cb: CallbackQuery):
    if cb.from_user.id not in reads:
        return await cb.answer("Matn tugagan. /oqish", show_alert=True)
    await cb.answer()
    await ask_read(cb.message, cb.from_user.id)


@router.callback_query(F.data.startswith("ra:"))
async def on_ra(cb: CallbackQuery):
    uid = cb.from_user.id
    _, i, j = cb.data.split(":")
    z = reads.get(uid)
    if not z or int(i) != z["i"]:
        return await cb.answer("Bu savol allaqachon yopilgan", show_alert=True)
    q, j = z["questions"][z["i"]], int(j)
    ok = j == q["answer"]
    z["ok"] += ok
    await cb.answer()
    verdict = "✅ To'g'ri!" if ok else f"❌ Noto'g'ri. To'g'ri javob: {q['options'][q['answer']]}"
    await cb.message.edit_text(f"{cb.message.text}\n\n{verdict}\n💡 {q['explanation']}")
    await say_reward(cb.message, await reward(uid, C.XP["read_ok" if ok else "read_bad"]))
    z["i"] += 1
    if z["i"] < len(z["questions"]):
        return await ask_read(cb.message, uid)
    reads.pop(uid, None)
    n = len(z["questions"])
    if z["ok"] == n:
        await say_reward(cb.message, await reward(uid, 0, ("reading",)))
    await cb.message.answer(f"🏁 Natija: {z['ok']}/{n}", reply_markup=K([B("📖 Yana matn", "rd:new")]))


@router.callback_query(F.data == "rd:new")
async def on_rd_new(cb: CallbackQuery):
    await cb.answer()
    await do_reading(cb.message, cb.from_user.id)


# =====================================================================
# 4) Qiyin so'zlar
# =====================================================================
async def do_hard(m: Message, uid: int):
    rows = await db.hard_words(uid, 10)
    if not rows:
        return await m.answer("🔥 Qiyin so'zlar yo'q. Lug'at mashqida ko'p adashgan so'zlaringiz shu yerga tushadi "
                              "va to'g'ri topgan sari ro'yxatdan chiqadi.")
    L = [f"🔥 Qiyin so'zlaringiz ({len(rows)}):", ""]
    L += [f"{C.WORDS[r['word_id']][1]} — {C.WORDS[r['word_id']][2]}  (xato: {r['fails']})" for r in rows]
    await m.answer("\n".join(L), reply_markup=K([B("🧠 Mashq qilish", "hw:go")]))


@router.message(Command("qiyin"))
async def cmd_hard(m: Message):
    await do_hard(m, m.from_user.id)


async def hard_next(msg: Message, uid: int):
    rows = await db.hard_words(uid, 12)
    rows = [r for r in rows if r["word_id"] != hard_last.get(uid)] or rows
    if not rows:
        hard_last.pop(uid, None)
        return await msg.edit_text("🎉 Qiyin so'zlar qolmadi! Barakalla.")
    i = random.choice(rows[:5])["word_id"]
    hard_last[uid] = i
    await msg.edit_text(f"🔥 Qiyin so'z\n\n{C.WORDS[i][1]}",
                        reply_markup=K([B("👁 Tarjimasi", f"hs:{i}")], [B("🗣 Eshitish", f"wtts:{i}")]))


@router.callback_query(F.data == "hw:go")
async def on_hw_go(cb: CallbackQuery):
    await cb.answer()
    await hard_next(cb.message, cb.from_user.id)


@router.callback_query(F.data.startswith("hs:"))
async def on_hs(cb: CallbackQuery):
    await cb.answer()
    i = int(cb.data[3:])
    await cb.message.edit_text(f"{C.WORDS[i][1]}\n— {C.WORDS[i][2]}", reply_markup=K(
        [B("✅ Esladim", f"hk:{i}:1"), B("❌ Esdan chiqdi", f"hk:{i}:0")]))


@router.callback_query(F.data.startswith("hk:"))
async def on_hk(cb: CallbackQuery):
    await cb.answer()
    _, i, k = cb.data.split(":")
    await db.srs_vocab(cb.from_user.id, int(i), k == "1")
    await say_reward(cb.message, await reward(cb.from_user.id, C.XP["review_ok" if k == "1" else "review_bad"]))
    await hard_next(cb.message, cb.from_user.id)


# =====================================================================
# 5) Kunlik maqsad, nishonlar, reyting
# =====================================================================
def bar(x: int, total: int, n: int = 10) -> str:
    f = min(n, round(n * x / total)) if total else 0
    return "▰" * f + "▱" * (n - f)


async def progress_text(uid: int) -> str:
    g = await db.goal_today(uid)
    st = await db.stats(uid)
    have = {r["code"] for r in await db.all("SELECT code FROM badges WHERE user_id=?", uid)}
    L = [f"🎯 Bugungi maqsad: {g['xp']}/{g['goal']} ball", bar(g["xp"], g["goal"]),
         f"🔥 Seriya: {st['streak']} kun · ⭐ Haftalik ball: {await db.week_xp(uid)}", "",
         f"🏅 Nishonlaringiz ({len(have)}/{len(C.BADGES)}):"]
    for code, (emo, title, desc) in C.BADGES.items():
        L.append(f"{emo} {title}" if code in have else f"🔒 {title} — {desc}")
    L += ["", "Maqsadni o'zgartirish (kunlik ball):"]
    return "\n".join(L)


def goal_kb(cur: int):
    return K([B(f"{'✅ ' if g == cur else ''}{g}", f"goal:{g}") for g in C.GOALS])


async def do_progress(m: Message, uid: int):
    g = await db.goal_today(uid)
    await m.answer(await progress_text(uid), reply_markup=goal_kb(g["goal"]))


@router.message(Command("nishonlar", "maqsad"))
async def cmd_progress(m: Message, command: CommandObject):
    if command.command == "maqsad" and command.args and command.args.strip().isdigit():
        g = int(command.args.strip())
        if g in C.GOALS:
            await db.set_goal(m.from_user.id, g)
    await do_progress(m, m.from_user.id)


@router.callback_query(F.data.startswith("goal:"))
async def on_goal(cb: CallbackQuery):
    g = int(cb.data[5:])
    if g not in C.GOALS:
        return await cb.answer()
    await db.set_goal(cb.from_user.id, g)
    await cb.answer(f"Kunlik maqsad: {g} ball")
    await cb.message.edit_text(await progress_text(cb.from_user.id), reply_markup=goal_kb(g))


def short_name(name: str | None) -> str:
    parts = (name or "Foydalanuvchi").split()
    return parts[0][:14] + (f" {parts[1][0]}." if len(parts) > 1 and parts[1] else "")


async def leaderboard_text(uid: int, class_id: int = 0) -> str:
    lb = await db.leaderboard(uid, class_id or None)
    title = "🏆 Haftalik reyting (oxirgi 7 kun)" if not class_id else "🏆 Sinf reytingi (oxirgi 7 kun)"
    if not lb["top"]:
        return f"{title}\n\nHali hech kim ball to'plamagan. Birinchi bo'ling! 🚀"
    medals = ["🥇", "🥈", "🥉"]
    L = [title, ""]
    for i, r in enumerate(lb["top"], 1):
        mark = medals[i - 1] if i <= 3 else f"{i}."
        me = " ← siz" if r["id"] == uid else ""
        L.append(f"{mark} {short_name(r['name'])} — {r['xp']}{me}")
    if lb["rank"] and lb["rank"] > len(lb["top"]):
        L += ["…", f"{lb['rank']}. Siz — {lb['me']}"]
    elif not lb["rank"]:
        L += ["", "Siz hali bu hafta ball to'plamadingiz. Bitta mashq qiling!"]
    L += ["", "Ball: tekshiruv 10, diktant 6, to'g'ri javob 2-3."]
    return "\n".join(L)


async def do_leaderboard(m: Message, uid: int):
    classes = await db.all("SELECT c.id, c.name FROM classes c JOIN members mb ON mb.class_id=c.id "
                           "WHERE mb.user_id=? ORDER BY c.id DESC LIMIT 3", uid)
    rows = [[B(f"👥 {c['name'][:24]}", f"lb:{c['id']}")] for c in classes]
    rows.append([B("🌍 Umumiy", "lb:0")])
    await m.answer(await leaderboard_text(uid), reply_markup=K(*rows))


@router.message(Command("reyting"))
async def cmd_leaderboard(m: Message):
    await do_leaderboard(m, m.from_user.id)


@router.callback_query(F.data.startswith("lb:"))
async def on_lb(cb: CallbackQuery):
    cid = int(cb.data[3:])
    if cid and not await db.one("SELECT 1 x FROM members WHERE class_id=? AND user_id=?", cid, cb.from_user.id):
        return await cb.answer("Bu sinf sizniki emas", show_alert=True)
    await cb.answer()
    await cb.message.edit_text(await leaderboard_text(cb.from_user.id, cid), reply_markup=cb.message.reply_markup)


async def goal_reminders(send):
    """Kechqurun: bugun maqsadiga yetmagan faol foydalanuvchilarga eslatma. send(uid, text)."""
    today = datetime.now(TZ).strftime("%Y-%m-%d")
    since = datetime.fromtimestamp(time.time() - 2 * 86400, TZ).strftime("%Y-%m-%d")
    rows = await db.all("SELECT DISTINCT u.id, u.goal FROM users u JOIN activity a ON a.user_id=u.id "
                        "WHERE u.srs=1 AND a.day>=? AND (u.goal_day IS NULL OR u.goal_day!=?)", since, today)
    for r in rows:
        g = await db.goal_today(r["id"])
        await db.run("UPDATE users SET goal_day=? WHERE id=?", today, r["id"])
        if g["xp"] >= g["goal"]:
            continue
        st = await db.stats(r["id"])
        tail = f" {st['streak']} kunlik seriyangiz saqlanib qolsin!" if st["streak"] else ""
        await send(r["id"], f"🎯 Bugungi maqsad: {g['xp']}/{g['goal']} ball.{tail}\nBitta qisqa mashq qiling 💪")
        await asyncio.sleep(0.05)
