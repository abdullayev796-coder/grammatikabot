"""Arab tili grammatikasi boti: ovozli xabarni tekshiradi, xatolar daftari, test, TTS, monolog taymeri,
lug'at, statistika, referal, sinflar (o'qituvchi), Mini App va admin panel.

Muhit o'zgaruvchilari: BOT_TOKEN, GEMINI_API_KEY (majburiy)
Ixtiyoriy: DB_PATH, WEBAPP_URL, ADMIN_KEY, FREE_DAILY, REF_BONUS, PORT
"""
import asyncio
import io
import logging
import os
import random
import secrets
import time
from datetime import datetime

from aiogram import BaseMiddleware, Bot, Dispatcher, F
from aiogram.exceptions import TelegramForbiddenError
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (BotCommand, BufferedInputFile, CallbackQuery, InlineKeyboardButton,
                           InlineKeyboardMarkup, Message, WebAppInfo)

import ai
import content as C
from card import make_card
from db import DB, TZ
from web import start_web

TOKEN = os.environ["BOT_TOKEN"]
DB_PATH = os.getenv("DB_PATH", "data/bot.db")
WEBAPP_URL = os.getenv("WEBAPP_URL", "").rstrip("/")  # masalan https://xxx.up.railway.app
ADMIN_KEY = os.getenv("ADMIN_KEY", "")
FREE_DAILY = int(os.getenv("FREE_DAILY", "0"))  # 0 = cheksiz
REF_BONUS = int(os.getenv("REF_BONUS", "5"))
PORT = int(os.getenv("PORT", "8080"))

logging.basicConfig(level=logging.INFO)
bot = Bot(TOKEN)
dp = Dispatcher()
db = DB(DB_PATH)
gate = asyncio.Semaphore(5)  # Gemini'ga bir vaqtda 5 so'rov; qolgani navbatda kutadi

pending: dict[int, str] = {}      # uid -> vazifa kaliti (s3, p1, a12)
timers: dict[int, asyncio.Task] = {}
quizzes: dict[int, dict] = {}
waiting: dict[int, tuple] = {}    # uid -> ("classname",) | ("assign", class_id)
tts_cache: dict[str, str] = {}    # kalit -> telegram file_id


# ---------- yordamchilar ----------
def B(text, data):
    return InlineKeyboardButton(text=text, callback_data=data)


def K(*rows):
    return InlineKeyboardMarkup(inline_keyboard=[list(r) for r in rows])


class Seen(BaseMiddleware):
    async def __call__(self, handler, event, data):
        u = data.get("event_from_user")
        if u and not u.is_bot:
            data["is_new"] = await db.touch_user(u.id, u.full_name, u.username)
        return await handler(event, data)


dp.message.outer_middleware(Seen())
dp.callback_query.outer_middleware(Seen())


def is_private(m: Message) -> bool:
    return m.chat.type == "private"


def menu_kb(private=True):
    rows = [[B("🎯 Mashq", "m:task"), B("⏱ Monolog", "m:p2")],
            [B("📚 Xatolarim", "m:mis"), B("🔤 Lug'at", "m:vocab")],
            [B("📊 Statistika", "m:stats"), B("👥 Taklif", "m:ref")]]
    if WEBAPP_URL and private:
        rows.append([InlineKeyboardButton(text="📱 Ilovani ochish", web_app=WebAppInfo(url=WEBAPP_URL + "/app"))])
    return K(*rows)


HELP = """🎙 Arabcha ovozli xabar yuboring — grammatikasini tekshirib, xatolarni tushuntiraman.
Guruhga qo'shsangiz, u yerdagi ovozli xabarlarni ham tekshiraman.

/mashq — savol berib, javobingizni baholayman
/monolog — 1 daqiqa tayyorlanish + 2 daqiqa gapirish
/xatolarim — xatolar daftari va test
/lugat, /soz — lug'at kartochkalari, kunning so'zi
/stats — mezonlar bo'yicha o'sishingiz
/taklif — do'stni taklif qilish
/sinf_yarat, /sinflarim — o'qituvchilar uchun
/vazifalar, /qoshilish KOD — o'quvchilar uchun
/haftalik, /kunlik — xabarnomalarni yoqish/o'chirish"""


async def resolve_task(key):
    """Vazifa kaliti -> (foydalanuvchiga ko'rsatiladigan matn, AI uchun matn)."""
    if not key:
        return None
    kind, ident = key[0], key[1:]
    try:
        if kind == "s":
            ar, uz = C.SHORT[int(ident)]
            return f"📝 {ar}\n({uz})", f"Savol: {ar} ({uz})"
        if kind == "p":
            ar, uz, pts = C.CARDS[int(ident)]
            return f"📝 {ar}\n({uz})", f"Monolog mavzusi: {ar} ({uz}). Reja: {'; '.join(pts)}"
        if kind == "a":
            r = await db.one("SELECT prompt FROM assignments WHERE id=?", int(ident))
            if r:
                return f"📝 {r['prompt']}", f"O'qituvchi vazifasi: {r['prompt']}"
    except (ValueError, IndexError):
        pass
    return None


def render(a, overall, prev, task_text):
    L = []
    if task_text:
        L += [task_text, ""]
    L += [f"🎧 Siz aytdingiz:\n{a.transcript}", "", f"✅ To'g'ri varianti:\n{a.corrected}", "",
          f"🇺🇿 {a.translation}", ""]
    delta = f" ({prev} → {overall}, {overall - prev:+d})" if prev is not None else ""
    L.append(f"📊 Ball: {overall}/100{delta} · Daraja: {C.level_of(overall)}")
    L.append(" · ".join(f"{C.CRIT_UZ[k]} {getattr(a.scores, k)}" for k in C.CRIT))
    L.append("")
    if a.errors:
        L.append(f"📌 Xatolar ({len(a.errors)}):")
        for i, e in enumerate(a.errors, 1):
            L += [f"{i}) [{C.TYPE_UZ[e.type]}] ❌ {e.wrong} → ✅ {e.right}", f"   📖 {e.rule}",
                  f"   💡 {e.explanation}", f"   📎 {e.example}", ""]
    else:
        L += ["🎉 Xato topilmadi!", ""]
    L.append(f"💬 {a.summary}")
    return "\n".join(L)


def result_kb(aid, has_task):
    first = [B("🗣 Namunani eshitish", f"tts:{aid}")]
    if has_task:
        first.append(B("🔁 Qayta urinish", f"retry:{aid}"))
    return K(first, [B("🖼 Natija kartasi", f"card:{aid}"), B("📚 Xatolarim", "m:mis")],
             [B("👍", f"fb:{aid}:1"), B("👎", f"fb:{aid}:0")])


async def send_long(m: Message, status: Message, text: str, markup):
    chunks, cur = [], ""
    for line in text.split("\n"):
        if len(cur) + len(line) + 1 > 3800:
            chunks.append(cur)
            cur = ""
        cur += line + "\n"
    chunks = [c.strip() for c in chunks + [cur] if c.strip()]
    await status.edit_text(chunks[0], reply_markup=markup if len(chunks) == 1 else None)
    for i, c in enumerate(chunks[1:], 1):
        await m.reply(c, reply_markup=markup if i == len(chunks) - 1 else None)


async def send_voice_or_file(m: Message, wav: bytes, name: str, cache_key: str):
    if cache_key in tts_cache:
        return await m.answer_voice(tts_cache[cache_key])
    mp3 = await asyncio.to_thread(ai.wav_to_mp3, wav)
    if mp3:
        sent = await m.answer_voice(BufferedInputFile(mp3, f"{name}.mp3"))
        if getattr(sent, "voice", None):
            tts_cache[cache_key] = sent.voice.file_id
    else:  # lameenc o'rnatilmagan bo'lsa WAV fayl sifatida
        await m.answer_document(BufferedInputFile(wav, f"{name}.wav"))


# ---------- start, yordam ----------
@dp.message(CommandStart())
async def start(m: Message, command: CommandObject, is_new: bool = False):
    arg, uid, note = command.args or "", m.from_user.id, ""
    if arg.startswith("ref_") and is_new:
        try:
            ref = int(arg[4:])
        except ValueError:
            ref = 0
        if ref and ref != uid and await db.one("SELECT id FROM users WHERE id=?", ref):
            await db.run("UPDATE users SET ref_by=? WHERE id=?", ref, uid)
            await db.run("UPDATE users SET bonus=bonus+? WHERE id IN (?,?)", REF_BONUS, ref, uid)
            if FREE_DAILY > 0:
                note = f"\n\n🎁 Taklif bonusi: +{REF_BONUS} tekshiruv!"
            try:
                await bot.send_message(ref, f"🎉 {m.from_user.full_name} havolangiz orqali qo'shildi. "
                                            f"+{REF_BONUS} bonus.")
            except Exception:
                pass
    elif arg.startswith("join_"):
        await join_class(m, arg[5:])
    await m.answer("Assalomu alaykum! 👋\n\n" + HELP + note, reply_markup=menu_kb(is_private(m)))


@dp.message(Command("yordam", "help"))
async def help_cmd(m: Message):
    await m.answer(HELP, reply_markup=menu_kb(is_private(m)))


@dp.callback_query(F.data.startswith("m:"))
async def on_menu(cb: CallbackQuery):
    await cb.answer()
    fn = {"task": do_task, "p2": do_p2, "mis": do_mistakes, "vocab": do_vocab, "stats": do_stats,
          "ref": do_ref}[cb.data[2:]]
    await fn(cb.message, cb.from_user.id)


# ---------- ovozli xabarni tekshirish ----------
@dp.message(F.voice)
async def on_voice(m: Message):
    uid = m.from_user.id
    if not await db.use_check(uid, FREE_DAILY):
        return await m.reply("🔒 Bugungi bepul tekshiruvlar tugadi. Do'st taklif qilib bonus oling (/taklif) "
                             "yoki ertaga davom eting.")
    key = pending.get(uid) if is_private(m) else None
    task = await resolve_task(key)
    if key and not task:
        key = None
    status = await m.reply("⏳ Tinglanmoqda...")
    try:
        buf = io.BytesIO()
        await bot.download(m.voice, destination=buf)
        async with gate:
            a = await ai.analyze(buf.getvalue(), task[1] if task else None)
    except Exception:
        logging.exception("tahlil xatosi")
        return await status.edit_text("Xatolik yuz berdi. Birozdan keyin qayta urinib ko'ring.")
    if not a.is_arabic:
        return await status.edit_text("Arabcha nutq eshitilmadi. Aniqroq, arabcha gapirib qayta yuboring.")
    overall = round(sum(getattr(a.scores, k) for k in C.CRIT) / len(C.CRIT))
    prev = None
    if key:
        prev = await db.one("SELECT overall FROM attempts WHERE user_id=? AND task_key=? ORDER BY id DESC LIMIT 1",
                            uid, key)
    asg = int(key[1:]) if key and key[0] == "a" else None
    kind = "group" if not is_private(m) else ("task" if key else "free")
    aid = await db.add_attempt(uid, m.chat.id, kind, key, asg, overall, a)
    await db.add_mistakes(uid, aid, a.errors)
    if key:
        pending.pop(uid, None)
    text = render(a, overall, prev["overall"] if prev else None, task[0] if task else None)
    await send_long(m, status, text, result_kb(aid, bool(key)))


@dp.callback_query(F.data.startswith("fb:"))
async def on_feedback(cb: CallbackQuery):
    _, aid, vote = cb.data.split(":")
    await db.run("INSERT OR REPLACE INTO feedback(attempt_id,user_id,vote,ts) VALUES(?,?,?,?)",
                 int(aid), cb.from_user.id, int(vote), int(time.time()))
    await cb.answer("Rahmat! 🙏")
    rows = [r for r in cb.message.reply_markup.inline_keyboard if not r[0].callback_data.startswith("fb:")]
    await cb.message.edit_reply_markup(reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@dp.callback_query(F.data.startswith("tts:"))
async def on_tts(cb: CallbackQuery):
    a = await db.one("SELECT model_answer, corrected FROM attempts WHERE id=?", int(cb.data[4:]))
    if not a:
        return await cb.answer("Topilmadi", show_alert=True)
    await cb.answer("Ovoz tayyorlanmoqda…")
    text = (a["model_answer"] or a["corrected"] or "")[:900]
    try:
        key = "t" + cb.data[4:]
        wav = b"" if key in tts_cache else await ai.tts(text)
        await send_voice_or_file(cb.message, wav, "namuna", key)
    except Exception:
        logging.exception("tts xatosi")
        await cb.message.answer("Ovozni tayyorlab bo'lmadi, keyinroq urinib ko'ring.")


@dp.callback_query(F.data.startswith("card:"))
async def on_card(cb: CallbackQuery):
    a = await db.one("SELECT * FROM attempts WHERE id=? AND user_id=?", int(cb.data[5:]), cb.from_user.id)
    if not a:
        return await cb.answer("Faqat o'z natijangiz kartasini olasiz", show_alert=True)
    await cb.answer()
    png = await asyncio.to_thread(make_card, cb.from_user.full_name, a["overall"], a,
                                  datetime.fromtimestamp(a["ts"], TZ).strftime("%Y-%m-%d"))
    await cb.message.answer_photo(BufferedInputFile(png, "natija.png"),
                                  caption="Natijangizni ulashing! 🚀")


@dp.callback_query(F.data.startswith("retry:"))
async def on_retry(cb: CallbackQuery):
    a = await db.one("SELECT task_key, overall FROM attempts WHERE id=? AND user_id=?", int(cb.data[6:]), cb.from_user.id)
    if not a or not a["task_key"]:
        return await cb.answer("Bu xabar uchun vazifa yo'q", show_alert=True)
    await cb.answer()
    if a["task_key"][0] == "p":
        return await show_p2(cb.message, cb.from_user.id, int(a["task_key"][1:]))
    pending[cb.from_user.id] = a["task_key"]
    task = await resolve_task(a["task_key"])
    await cb.message.answer(f"🔁 Qayta urinish (oxirgi ball: {a['overall']})\n\n{task[0]}\n\n🎙 Ovozli xabar yuboring.")


# ---------- mashq va monolog (Part 2) ----------
async def do_task(m: Message, uid: int, idx: int | None = None):
    if not is_private(m):
        return await m.answer("Mashq shaxsiy chatda ishlaydi. Menga shaxsiy xabar yozing 🙂")
    idx = random.randrange(len(C.SHORT)) if idx is None else idx
    pending[uid] = f"s{idx}"
    ar, uz = C.SHORT[idx]
    await m.answer(f"🎯 Savol:\n\n{ar}\n({uz})\n\n🎙 Ovozli xabar bilan javob bering.",
                   reply_markup=K([B("🎲 Boshqa savol", "task:new")]))


@dp.message(Command("mashq"))
async def cmd_task(m: Message):
    await do_task(m, m.from_user.id)


@dp.callback_query(F.data == "task:new")
async def on_task_new(cb: CallbackQuery):
    await cb.answer()
    await do_task(cb.message, cb.from_user.id)


def card_text(idx):
    ar, uz, pts = C.CARDS[idx]
    return f"📝 {ar}\n({uz})\n\nNimalar haqida gapirish mumkin:\n" + "\n".join(f"• {p}" for p in pts)


async def show_p2(m: Message, uid: int, idx: int | None = None):
    idx = random.randrange(len(C.CARDS)) if idx is None else idx
    await m.answer(card_text(idx) + "\n\n⏱ 1 daqiqa tayyorlanish, keyin 2 daqiqa gapirish.",
                   reply_markup=K([B("▶️ Taymerni boshlash", f"p2:{idx}")], [B("🎲 Boshqa mavzu", "p2n")]))


async def do_p2(m: Message, uid: int):
    if not is_private(m):
        return await m.answer("Monolog shaxsiy chatda ishlaydi. Menga shaxsiy xabar yozing 🙂")
    await show_p2(m, uid)


@dp.message(Command("monolog", "part2"))
async def cmd_p2(m: Message):
    await do_p2(m, m.from_user.id)


@dp.callback_query(F.data == "p2n")
async def on_p2n(cb: CallbackQuery):
    await cb.answer()
    await show_p2(cb.message, cb.from_user.id)


def fmt_t(s):
    s = int(s)
    return f"{s // 60}:{s % 60:02d}"


async def run_timer(m: Message, idx: int):
    body = card_text(idx)
    msg = await m.answer("⏱ Boshlanmoqda…")
    try:
        for label, secs in (("🧠 Tayyorlanish vaqti", 60), ("🎙 Gapirish vaqti", 120)):
            if label.startswith("🎙"):
                await m.answer("🎙 Endi gapiring! Ovozli xabar yuboring.")
            end = time.monotonic() + secs
            while (left := end - time.monotonic()) > 0:
                try:
                    await msg.edit_text(f"{label}\n⏱ {fmt_t(left)}\n\n{body}")
                except Exception:
                    pass
                await asyncio.sleep(min(10, left))
        await msg.edit_text(f"⏰ Vaqt tugadi!\n\n{body}")
        await m.answer("Ovozli xabarni hali yubormagan bo'lsangiz, hozir yuboring 🎙")
    except asyncio.CancelledError:
        return


@dp.callback_query(F.data.startswith("p2:"))
async def on_p2(cb: CallbackQuery):
    await cb.answer()
    uid, idx = cb.from_user.id, int(cb.data[3:])
    if (t := timers.pop(uid, None)) and not t.done():
        t.cancel()
    pending[uid] = f"p{idx}"
    timers[uid] = asyncio.create_task(run_timer(cb.message, idx))


# ---------- xatolar daftari va test ----------
async def do_mistakes(m: Message, uid: int):
    s = await db.stats(uid)
    if not s["mistakes"]:
        return await m.answer("📚 Xatolar daftari hozircha bo'sh. Ovozli xabar yuboring 🎙")
    tot = s["mistakes"]
    L = ["📚 Xatolar daftari", f"Turli xatolar: {tot} · O'zlashtirilgan: {s['mastered']} · Takrorlash kerak: {tot - s['mastered']}"]
    top = s["top_errors"][0]
    total_hits = sum(e["n"] for e in s["top_errors"])
    L += ["", f"🔥 Eng ko'p takrorlanadigan tur: {C.TYPE_UZ[top['type']]} — {int(top['n'])} marta ({round(top['n'] * 100 / total_hits)}%)",
          "Turlar: " + " · ".join(f"{C.TYPE_UZ[e['type']]} {int(e['n'])}" for e in s["top_errors"])]
    last = await db.all("SELECT type,wrong,right FROM mistakes WHERE user_id=? ORDER BY id DESC LIMIT 5", uid)
    L += ["", "Oxirgilari:"] + [f"• ❌ {x['wrong']} → ✅ {x['right']} ({C.TYPE_UZ[x['type']]})" for x in last]
    await m.answer("\n".join(L), reply_markup=K([B("🧪 Test qilish", "quiz:all")],
                                                [B(f"🎯 {C.TYPE_UZ[top['type']]} bo'yicha test", "quiz:top")]))


@dp.message(Command("xatolarim"))
async def cmd_mis(m: Message):
    await do_mistakes(m, m.from_user.id)


@dp.callback_query(F.data.startswith("quiz:"))
async def on_quiz(cb: CallbackQuery):
    await cb.answer()
    uid, m = cb.from_user.id, cb.message
    cond, args = "", [uid]
    if cb.data == "quiz:top":
        t = await db.one("SELECT type FROM mistakes WHERE user_id=? GROUP BY type ORDER BY COUNT(*) DESC LIMIT 1", uid)
        if t:
            cond, args = " AND type=?", [uid, t["type"]]
    rows = await db.all(f"SELECT * FROM mistakes WHERE user_id=? AND mastered=0{cond} "
                        "ORDER BY correct ASC, asked ASC, RANDOM() LIMIT 5", *args)
    if not rows:
        return await m.answer("Test uchun xato qolmadi — hammasi o'zlashtirilgan! 🎉")
    st = await m.answer("🧪 Test tayyorlanmoqda...")
    try:
        qs = await ai.make_quiz(rows)
    except Exception:
        logging.exception("quiz xatosi")
        return await st.edit_text("Test tuzib bo'lmadi, keyinroq urinib ko'ring.")
    if not qs:
        return await st.edit_text("Test tuzib bo'lmadi, keyinroq urinib ko'ring.")
    quizzes[uid] = {"qs": qs, "i": 0, "ok": 0}
    await st.delete()
    await ask_q(m, uid)


async def ask_q(m: Message, uid: int):
    z = quizzes[uid]
    q = z["qs"][z["i"]]
    rows = [[B(f"{'ABCD'[j]}) {o}", f"qa:{z['i']}:{j}")] for j, o in enumerate(q["options"])]
    await m.answer(f"🧪 Savol {z['i'] + 1}/{len(z['qs'])}\n\n{q['question']}", reply_markup=K(*rows))


@dp.callback_query(F.data.startswith("qa:"))
async def on_qa(cb: CallbackQuery):
    uid = cb.from_user.id
    _, i, j = cb.data.split(":")
    z = quizzes.get(uid)
    if not z or int(i) != z["i"]:
        return await cb.answer("Bu savol allaqachon yopilgan", show_alert=True)
    q = z["qs"][z["i"]]
    ok = int(j) == q["answer"]
    z["ok"] += ok
    await db.run("UPDATE mistakes SET asked=asked+1, correct=correct+?, "
                 "mastered=CASE WHEN correct+?>=2 THEN 1 ELSE mastered END WHERE id=?", int(ok), int(ok), q["mistake_id"])
    await cb.answer()
    verdict = "✅ To'g'ri!" if ok else f"❌ Noto'g'ri. To'g'ri javob: {q['options'][q['answer']]}"
    await cb.message.edit_text(f"{cb.message.text}\n\n{verdict}\n💡 {q['explanation']}")
    z["i"] += 1
    if z["i"] < len(z["qs"]):
        return await ask_q(cb.message, uid)
    quizzes.pop(uid, None)
    await cb.message.answer(f"🏁 Natija: {z['ok']}/{len(z['qs'])}\n2 marta to'g'ri topilgan xatolar "
                            "«o'zlashtirilgan» bo'ladi.", reply_markup=K([B("🧪 Yana test", "quiz:all")],
                                                                       [B("📚 Xatolarim", "m:mis")]))


# ---------- lug'at ----------
async def do_vocab(m: Message, uid: int):
    await m.answer("🔤 Mavzuni tanlang:", reply_markup=K(*[[B(t, f"vt:{k}")] for k, (t, _) in C.VOCAB.items()]))


@dp.message(Command("lugat"))
async def cmd_vocab(m: Message):
    await do_vocab(m, m.from_user.id)


async def vocab_card(msg: Message, uid: int, theme: str):
    ids = C.theme_ids(theme)
    known = {r["word_id"] for r in await db.all("SELECT word_id FROM vocab WHERE user_id=? AND known=1", uid)}
    left = [i for i in ids if i not in known]
    if not left:
        return await msg.edit_text("🎉 Mavzudagi hamma so'zni bildingiz!",
                                   reply_markup=K([B("🔄 Qaytadan boshlash", f"vr:{theme}")], [B("🔤 Mavzular", "m:vocab")]))
    i = random.choice(left)
    await msg.edit_text(f"🔤 {C.VOCAB[theme][0]} · {len(ids) - len(left)}/{len(ids)} bilaman\n\n{C.WORDS[i][1]}",
                        reply_markup=K([B("👁 Tarjimasi", f"vs:{i}")], [B("🗣 Eshitish", f"wtts:{i}")]))


@dp.callback_query(F.data.startswith("vt:"))
async def on_vt(cb: CallbackQuery):
    await cb.answer()
    await vocab_card(cb.message, cb.from_user.id, cb.data[3:])


@dp.callback_query(F.data.startswith("vr:"))
async def on_vr(cb: CallbackQuery):
    await cb.answer()
    ids = C.theme_ids(cb.data[3:])
    await db.run(f"DELETE FROM vocab WHERE user_id=? AND word_id IN ({','.join('?' * len(ids))})", cb.from_user.id, *ids)
    await vocab_card(cb.message, cb.from_user.id, cb.data[3:])


@dp.callback_query(F.data.startswith("vs:"))
async def on_vs(cb: CallbackQuery):
    await cb.answer()
    i = int(cb.data[3:])
    _, ar, uz = C.WORDS[i]
    await cb.message.edit_text(f"{ar}\n— {uz}", reply_markup=K(
        [B("✅ Bildim", f"vk:{i}:1"), B("🔁 Yana ko'rsat", f"vk:{i}:0")], [B("🗣 Eshitish", f"wtts:{i}")]))


@dp.callback_query(F.data.startswith("vk:"))
async def on_vk(cb: CallbackQuery):
    await cb.answer()
    _, i, k = cb.data.split(":")
    await db.run("INSERT OR REPLACE INTO vocab(user_id,word_id,known,ts) VALUES(?,?,?,?)",
                 cb.from_user.id, int(i), int(k), int(time.time()))
    await vocab_card(cb.message, cb.from_user.id, C.WORDS[int(i)][0])


@dp.callback_query(F.data.startswith("wtts:"))
async def on_wtts(cb: CallbackQuery):
    i = int(cb.data[5:])
    await cb.answer("Ovoz tayyorlanmoqda…")
    try:
        key = f"w{i}"
        wav = b"" if key in tts_cache else await ai.tts(C.WORDS[i][1])
        await send_voice_or_file(cb.message, wav, "soz", key)
    except Exception:
        logging.exception("tts xatosi")
        await cb.message.answer("Ovozni tayyorlab bo'lmadi, keyinroq urinib ko'ring.")


def word_of_day():
    return datetime.now(TZ).date().toordinal() % len(C.WORDS)


@dp.message(Command("soz"))
async def cmd_word(m: Message):
    i = word_of_day()
    await m.answer(f"🌅 Kunning so'zi\n\n{C.WORDS[i][1]}\n— {C.WORDS[i][2]}", reply_markup=K([B("🗣 Eshitish", f"wtts:{i}")]))


@dp.message(Command("kunlik", "haftalik"))
async def cmd_toggle(m: Message, command: CommandObject):
    col, label = ("daily_word", "Kunning so'zi") if command.command == "kunlik" else ("weekly", "Haftalik xulosa")
    r = await db.one(f"SELECT {col} v FROM users WHERE id=?", m.from_user.id)
    new = 0 if r["v"] else 1
    await db.run(f"UPDATE users SET {col}=? WHERE id=?", new, m.from_user.id)
    state = "yoqildi ✅" if new else "o'chirildi ⛔️"
    await m.answer(f"{label}: {state}")


# ---------- statistika ----------
def trend(vals):
    v = [x for x in vals if x is not None]
    return " ↗" if len(v) > 1 and v[-1] > v[-2] else (" ↘" if len(v) > 1 and v[-1] < v[-2] else "")


async def do_stats(m: Message, uid: int):
    s = await db.stats(uid)
    if not s["total"]:
        return await m.answer("Hali tekshiruv yo'q. Ovozli xabar yuboring 🎙")
    fmt = lambda k: " → ".join("–" if v is None else str(v) for v in s["weekly"][k]) + trend(s["weekly"][k])
    L = ["📊 Statistika", f"Jami: {s['total']} tekshiruv · O'rtacha: {s['avg']} · 🔥 Seriya: {s['streak']} kun", "",
         "Mezonlar (4 hafta oldin → shu hafta):"]
    L += [f"{C.CRIT_UZ[k]}: {fmt(k)}" for k in C.CRIT] + [f"Umumiy: {fmt('overall')}",
          "Tekshiruvlar: " + " → ".join(map(str, s["counts"]))]
    if s["top_errors"]:
        t = s["top_errors"][0]
        L += ["", f"🔥 Eng ko'p xato: {C.TYPE_UZ[t['type']]} ({int(t['n'])} marta)"]
    rows = [[B("📚 Xatolarim", "m:mis")]]
    if WEBAPP_URL and is_private(m):
        rows.append([InlineKeyboardButton(text="📱 Batafsil", web_app=WebAppInfo(url=WEBAPP_URL + "/app"))])
    await m.answer("\n".join(L), reply_markup=K(*rows))


@dp.message(Command("stats"))
async def cmd_stats(m: Message):
    await do_stats(m, m.from_user.id)


# ---------- referal ----------
async def do_ref(m: Message, uid: int):
    me = await bot.me()
    n = (await db.one("SELECT COUNT(*) n FROM users WHERE ref_by=?", uid))["n"]
    u = await db.one("SELECT bonus FROM users WHERE id=?", uid)
    bonus = f"\n🎁 Bonus balansi: {u['bonus']} tekshiruv" if FREE_DAILY > 0 else ""
    await m.answer(f"👥 Do'stingizni taklif qiling: ikkalangizga +{REF_BONUS} bonus tekshiruv.\n\n"
                   f"Havolangiz:\nhttps://t.me/{me.username}?start=ref_{uid}\n\nTaklif qilganlar: {n}{bonus}")


@dp.message(Command("taklif"))
async def cmd_ref(m: Message):
    await do_ref(m, m.from_user.id)


# ---------- sinflar (o'qituvchi/o'quvchi) ----------
async def create_class(m: Message, name: str):
    code = secrets.token_hex(3).upper()
    cid = await db.run("INSERT INTO classes(teacher_id,name,code,ts) VALUES(?,?,?,?)",
                       m.from_user.id, name[:60], code, int(time.time()))
    me = await bot.me()
    await m.answer(f"✅ Sinf yaratildi: {name[:60]}\n\nO'quvchilar shu havola orqali qo'shiladi:\n"
                   f"https://t.me/{me.username}?start=join_{code}\n\nKod: {code} (yoki /qoshilish {code})",
                   reply_markup=K([B("👩‍🏫 Sinf paneli", f"cls:{cid}")]))


@dp.message(Command("sinf_yarat"))
async def cmd_class_new(m: Message, command: CommandObject):
    if not is_private(m):
        return await m.answer("Sinfni shaxsiy chatda yarating.")
    if command.args:
        return await create_class(m, command.args.strip())
    waiting[m.from_user.id] = ("classname",)
    await m.answer("Sinf nomini yuboring (masalan: Arab tili A1 guruhi):")


async def join_class(m: Message, code: str):
    c = await db.one("SELECT * FROM classes WHERE code=?", code.strip().upper())
    if not c:
        return await m.answer("Bunday sinf kodi topilmadi.")
    await db.run("INSERT OR IGNORE INTO members(class_id,user_id,ts) VALUES(?,?,?)", c["id"], m.from_user.id, int(time.time()))
    await m.answer(f"✅ «{c['name']}» sinfiga qo'shildingiz. Vazifalar: /vazifalar")
    try:
        await bot.send_message(c["teacher_id"], f"👤 {m.from_user.full_name} «{c['name']}» sinfiga qo'shildi.")
    except Exception:
        pass


@dp.message(Command("qoshilish"))
async def cmd_join(m: Message, command: CommandObject):
    if not command.args:
        return await m.answer("Kodni yozing: /qoshilish KOD")
    await join_class(m, command.args)


@dp.message(Command("sinflarim"))
async def cmd_classes(m: Message):
    rows = await db.all("SELECT c.id, c.name, (SELECT COUNT(*) FROM members WHERE class_id=c.id) n "
                        "FROM classes c WHERE teacher_id=? ORDER BY id DESC", m.from_user.id)
    if not rows:
        return await m.answer("Sinfingiz yo'q. Yaratish: /sinf_yarat Sinf nomi")
    await m.answer("👩‍🏫 Sinflaringiz:", reply_markup=K(*[[B(f"{r['name']} · {r['n']} o'quvchi", f"cls:{r['id']}")] for r in rows]))


async def own_class(cb: CallbackQuery, cid: int):
    c = await db.one("SELECT * FROM classes WHERE id=? AND teacher_id=?", cid, cb.from_user.id)
    if not c:
        await cb.answer("Bu sinf sizniki emas", show_alert=True)
    return c


@dp.callback_query(F.data.startswith("cls:"))
async def on_cls(cb: CallbackQuery):
    c = await own_class(cb, int(cb.data[4:]))
    if not c:
        return
    await cb.answer()
    me = await bot.me()
    n = (await db.one("SELECT COUNT(*) n FROM members WHERE class_id=?", c["id"]))["n"]
    await cb.message.answer(f"👩‍🏫 {c['name']}\nO'quvchilar: {n}\nHavola: https://t.me/{me.username}?start=join_{c['code']}",
                            reply_markup=K([B("📊 Natijalar", f"clr:{c['id']}"), B("📋 Vazifalar holati", f"clt:{c['id']}")],
                                           [B("📝 Vazifa berish", f"cla:{c['id']}")]))


@dp.callback_query(F.data.startswith("clr:"))
async def on_clr(cb: CallbackQuery):
    c = await own_class(cb, int(cb.data[4:]))
    if not c:
        return
    await cb.answer()
    rows = await db.all(
        "SELECT u.name, COUNT(a.id) n, ROUND(AVG(a.overall)) avg, MAX(a.ts) last FROM members mb "
        "JOIN users u ON u.id=mb.user_id LEFT JOIN attempts a ON a.user_id=u.id "
        "WHERE mb.class_id=? GROUP BY u.id ORDER BY avg DESC", c["id"])
    if not rows:
        return await cb.message.answer("Hali o'quvchi yo'q.")
    L = [f"📊 {c['name']} — natijalar", ""]
    for i, r in enumerate(rows, 1):
        last = datetime.fromtimestamp(r["last"], TZ).strftime("%d.%m") if r["last"] else "–"
        L.append(f"{i}. {r['name']}: {int(r['avg']) if r['avg'] is not None else '–'} ball · {r['n']} mashq · oxirgi: {last}")
    await cb.message.answer("\n".join(L))


@dp.callback_query(F.data.startswith("clt:"))
async def on_clt(cb: CallbackQuery):
    c = await own_class(cb, int(cb.data[4:]))
    if not c:
        return
    await cb.answer()
    members = await db.all("SELECT u.id, u.name FROM members mb JOIN users u ON u.id=mb.user_id WHERE mb.class_id=?", c["id"])
    asg = await db.all("SELECT id, prompt FROM assignments WHERE class_id=? ORDER BY id DESC LIMIT 5", c["id"])
    if not asg:
        return await cb.message.answer("Hali vazifa berilmagan.")
    L = [f"📋 {c['name']} — vazifalar", ""]
    for a in asg:
        best = {r["user_id"]: r["b"] for r in await db.all(
            "SELECT user_id, MAX(overall) b FROM attempts WHERE assignment_id=? GROUP BY user_id", a["id"])}
        L.append(f"📝 {a['prompt'][:80]}\n   Topshirdi: {len(best)}/{len(members)}")
        L += [f"   ✅ {u['name']}: {best[u['id']]}" for u in members if u["id"] in best]
        miss = [u["name"] for u in members if u["id"] not in best]
        if miss:
            L.append("   ⏳ Topshirmagan: " + ", ".join(miss))
        L.append("")
    await cb.message.answer("\n".join(L)[:4000])


@dp.callback_query(F.data.startswith("cla:"))
async def on_cla(cb: CallbackQuery):
    c = await own_class(cb, int(cb.data[4:]))
    if not c:
        return
    await cb.answer()
    waiting[cb.from_user.id] = ("assign", c["id"])
    await cb.message.answer(f"«{c['name']}» uchun vazifa matnini yuboring (arabcha yoki o'zbekcha):")


@dp.message(F.text & ~F.text.startswith("/"))
async def on_text(m: Message):
    if not is_private(m):
        return
    w = waiting.pop(m.from_user.id, None)
    if not w:
        return
    if w[0] == "classname":
        return await create_class(m, m.text.strip())
    cid, uid = w[1], m.from_user.id
    c = await db.one("SELECT * FROM classes WHERE id=? AND teacher_id=?", cid, uid)
    if not c:
        return
    aid = await db.run("INSERT INTO assignments(class_id,prompt,ts) VALUES(?,?,?)", cid, m.text.strip()[:500], int(time.time()))
    members = await db.all("SELECT user_id FROM members WHERE class_id=?", cid)
    sent = 0
    for r in members:
        try:
            await bot.send_message(r["user_id"], f"📝 Yangi vazifa — {c['name']}\n\n{m.text.strip()[:500]}",
                                   reply_markup=K([B("🎙 Javob berish", f"asg:{aid}")]))
            sent += 1
        except Exception:
            pass
        await asyncio.sleep(0.05)
    await m.answer(f"✅ Vazifa {sent}/{len(members)} o'quvchiga yuborildi.")


@dp.message(Command("vazifalar"))
async def cmd_tasks(m: Message):
    rows = await db.all("SELECT a.id, a.prompt, c.name FROM assignments a JOIN members mb ON mb.class_id=a.class_id "
                        "JOIN classes c ON c.id=a.class_id WHERE mb.user_id=? ORDER BY a.id DESC LIMIT 8", m.from_user.id)
    if not rows:
        return await m.answer("Vazifa yo'q. Sinfga qo'shilish: o'qituvchi havolasi yoki /qoshilish KOD")
    await m.answer("📝 Vazifalaringiz:", reply_markup=K(*[[B(f"{r['name']}: {r['prompt'][:35]}", f"asg:{r['id']}")] for r in rows]))


@dp.callback_query(F.data.startswith("asg:"))
async def on_asg(cb: CallbackQuery):
    aid = int(cb.data[4:])
    ok = await db.one("SELECT a.prompt FROM assignments a JOIN members mb ON mb.class_id=a.class_id "
                      "WHERE a.id=? AND mb.user_id=?", aid, cb.from_user.id)
    if not ok:
        return await cb.answer("Bu vazifa sizga tegishli emas", show_alert=True)
    await cb.answer()
    pending[cb.from_user.id] = f"a{aid}"
    await cb.message.answer(f"📝 {ok['prompt']}\n\n🎙 Ovozli xabar bilan javob bering.")


# ---------- jadval bo'yicha xabarlar ----------
async def broadcast(rows, build):
    for r in rows:
        try:
            text, kb = await build(r["id"])
            if text:
                await bot.send_message(r["id"], text, reply_markup=kb)
        except TelegramForbiddenError:
            await db.run("UPDATE users SET daily_word=0, weekly=0 WHERE id=?", r["id"])
        except Exception:
            logging.exception("broadcast")
        await asyncio.sleep(0.05)


async def build_daily(uid):
    i = word_of_day()
    return f"🌅 Kunning so'zi\n\n{C.WORDS[i][1]}\n— {C.WORDS[i][2]}", K([B("🗣 Eshitish", f"wtts:{i}")], [B("🎯 Mashq", "m:task")])


async def build_weekly(uid):
    s = await db.week_summary(uid)
    if not s["n"]:
        return "📅 Haftalik xulosa\n\nBu hafta mashq qilmadingiz 😴 Kuniga 5 daqiqa ham foyda beradi.", K([B("🎯 Mashq", "m:task")])
    L = ["📅 Haftalik xulosa", "", f"Bu hafta: {s['n']} mashq · o'rtacha {s['avg']} ball"]
    if s["prev"] is not None:
        d = s["avg"] - s["prev"]
        L.append(f"O'tgan haftaga nisbatan: {d:+d} ball {'↗' if d > 0 else '↘' if d < 0 else '→'}")
    L.append(f"🔥 Seriya: {s['streak']} kun")
    if s["top"]:
        L.append(f"🎯 Diqqat: eng ko'p xato — {C.TYPE_UZ[s['top']]}")
    return "\n".join(L), K([B("📚 Xatolarim", "m:mis"), B("📊 Statistika", "m:stats")])


async def scheduler():
    while True:
        try:
            now = datetime.now(TZ)
            if 8 <= now.hour < 12 and await db.meta_get("daily") != now.strftime("%Y-%m-%d"):
                await db.meta_set("daily", now.strftime("%Y-%m-%d"))
                await broadcast(await db.all("SELECT id FROM users WHERE daily_word=1"), build_daily)
            if now.weekday() == 6 and now.hour >= 18 and await db.meta_get("weekly") != now.strftime("%G-%V"):
                await db.meta_set("weekly", now.strftime("%G-%V"))
                rows = await db.all("SELECT DISTINCT u.id FROM users u JOIN attempts a ON a.user_id=u.id "
                                    "WHERE u.weekly=1 AND a.ts>=?", int(time.time()) - 14 * 86400)
                await broadcast(rows, build_weekly)
        except Exception:
            logging.exception("scheduler")
        await asyncio.sleep(300)


async def main():
    await bot.set_my_commands([
        BotCommand(command="mashq", description="Savolga ovoz bilan javob"),
        BotCommand(command="monolog", description="Monolog: 1 daq tayyorlanish + 2 daq gapirish"),
        BotCommand(command="xatolarim", description="Xatolar daftari va test"),
        BotCommand(command="lugat", description="Lug'at kartochkalari"),
        BotCommand(command="soz", description="Kunning so'zi"),
        BotCommand(command="stats", description="Statistika"),
        BotCommand(command="taklif", description="Do'stni taklif qilish"),
        BotCommand(command="sinf_yarat", description="O'qituvchi: sinf yaratish"),
        BotCommand(command="vazifalar", description="O'quvchi: vazifalarim"),
        BotCommand(command="yordam", description="Yordam"),
    ])
    runner = await start_web(db, TOKEN, ADMIN_KEY, PORT)
    sched = asyncio.create_task(scheduler())
    try:
        await dp.start_polling(bot)
    finally:
        sched.cancel()
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
