"""Qo'shimcha funksiyalar: grammatika testlari, oraliq takrorlash (SRS), haftalik reja,
qoidalar kutubxonasi, eksport (HTML/PDF uchun va Anki)."""
import asyncio
import html
import json
import logging
import time
from datetime import date, datetime, timedelta
from types import SimpleNamespace as NS

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import BufferedInputFile, CallbackQuery, Message

import ai
import content as C
import pay
from core import B, K, bot, db, gate, pending, reward, say_reward, waiting
from db import TZ

router = Router()
ex_sessions: dict[int, dict] = {}
KIND_TYPE = {"fill": "nahw", "irob": "irob", "conj": "sarf"}
WD = ["Du", "Se", "Ch", "Pa", "Ju", "Sh", "Ya"]
TOPIC_TITLES = {k: v[0] for k, v in C.TOPICS.items()}


# =====================================================================
# 1) Matnli grammatika testlari
# =====================================================================
async def do_topics(m: Message, uid: int = 0):
    await m.answer("🧪 Grammatika testi — mavzuni tanlang.\n5 ta savol: bo'sh joyni to'ldirish, i'rob, fe'l tuslash. "
                   "Xato javoblar xatolar daftariga tushadi.",
                   reply_markup=K(*[[B(t, f"tx:{k}")] for k, (t, _) in C.TOPICS.items()]))


@router.message(Command("test"))
async def cmd_topics(m: Message):
    await do_topics(m)


@router.callback_query(F.data.startswith("tx:"))
async def on_tx(cb: CallbackQuery):
    await cb.answer()
    key, uid = cb.data[3:], cb.from_user.id
    if key not in C.TOPICS:
        return
    st = await cb.message.answer("⏳ Savollar tayyorlanmoqda…")
    try:
        async with gate:
            qs = await ai.make_exercises(*C.TOPICS[key])
    except Exception:
        logging.exception("mashq tuzish xatosi")
        qs = []
    if not qs:
        return await st.edit_text("Savollarni tayyorlab bo'lmadi, birozdan keyin qayta urinib ko'ring.")
    ex_sessions[uid] = {"topic": key, "qs": qs, "i": 0, "ok": 0, "added": 0}
    await st.delete()
    await ask_ex(cb.message, uid)


async def ask_ex(m: Message, uid: int):
    z = ex_sessions[uid]
    q = z["qs"][z["i"]]
    rows = [[B(f"{'ABCD'[j]}) {o}", f"ta:{z['i']}:{j}")] for j, o in enumerate(q["options"])]
    await m.answer(f"🧪 {TOPIC_TITLES[z['topic']]} · {z['i'] + 1}/{len(z['qs'])}\n\n{q['instruction']}\n\n{q['sentence']}",
                   reply_markup=K(*rows))


@router.callback_query(F.data.startswith("ta:"))
async def on_ta(cb: CallbackQuery):
    uid = cb.from_user.id
    _, i, j = cb.data.split(":")
    z = ex_sessions.get(uid)
    if not z or int(i) != z["i"]:
        return await cb.answer("Bu savol allaqachon yopilgan", show_alert=True)
    q, j = z["qs"][z["i"]], int(j)
    ok = j == q["answer"]
    right = q["sentence"].replace("___", q["options"][q["answer"]])
    await cb.answer()
    if ok:
        z["ok"] += 1
        verdict = "✅ To'g'ri!"
    else:
        wrong = q["sentence"].replace("___", q["options"][j])
        await db.add_mistakes(uid, None, [NS(type=KIND_TYPE.get(q["kind"], "nahw"), wrong=wrong, right=right,
                                             rule=q["rule"], explanation=q["explanation"])])
        z["added"] += 1
        verdict = f"❌ Noto'g'ri. To'g'ri javob:\n{right}"
    await cb.message.edit_text(f"{cb.message.text}\n\n{verdict}\n📖 {q['rule']}\n💡 {q['explanation']}")
    await say_reward(cb.message, await reward(uid, C.XP["test_ok" if ok else "test_bad"]))
    z["i"] += 1
    if z["i"] < len(z["qs"]):
        return await ask_ex(cb.message, uid)
    ex_sessions.pop(uid, None)
    if z["ok"] == len(z["qs"]):
        await say_reward(cb.message, await reward(uid, 0, ("perfect_test",)))
    extra = f"\n📚 {z['added']} ta xato daftarga qo'shildi, 1 kundan keyin takrorlashga chiqadi." if z["added"] else ""
    await cb.message.answer(f"🏁 Natija: {z['ok']}/{len(z['qs'])}{extra}",
                            reply_markup=K([B("🔁 Yana shu mavzu", f"tx:{z['topic']}")], [B("🧪 Boshqa mavzu", "m:tx")]))


# =====================================================================
# 2) Oraliq takrorlash (SRS)
# =====================================================================
async def do_review(m: Message, uid: int):
    mc, wc = await db.due_counts(uid)
    if not mc and not wc:
        return await m.answer("🎉 Bugun takrorlash kerak narsa yo'q. Yangi xato yoki so'zlar 1 kundan keyin "
                              "avtomatik chiqadi (1 → 3 → 7 → 14 kun).")
    rows = []
    if mc:
        rows.append([B(f"🧪 Xatolarni takrorlash ({mc})", "quiz:due")])
    if wc:
        rows.append([B(f"🔤 So'zlarni takrorlash ({wc})", "vd")])
    await m.answer(f"🔁 Bugungi takrorlash: {mc} xato, {wc} so'z.\n"
                   "To'g'ri topsangiz, keyingi takror uzoqroqqa suriladi; xato qilsangiz, ertaga qaytadi.",
                   reply_markup=K(*rows))


@router.message(Command("takrorlash"))
async def cmd_review(m: Message):
    await do_review(m, m.from_user.id)


async def review_word(msg: Message, uid: int):
    r = await db.one("SELECT word_id FROM vocab WHERE user_id=? AND known=1 AND due IS NOT NULL AND due<=? "
                     "ORDER BY due LIMIT 1", uid, int(time.time()))
    if not r:
        return await msg.edit_text("🎉 So'zlar takrorlandi!", reply_markup=K([B("🔁 Takrorlash", "m:rev")]))
    i = r["word_id"]
    await msg.edit_text(f"🔁 Takrorlash\n\n{C.WORDS[i][1]}",
                        reply_markup=K([B("👁 Tarjimasi", f"rs:{i}")], [B("🗣 Eshitish", f"wtts:{i}")]))


@router.callback_query(F.data == "vd")
async def on_vd(cb: CallbackQuery):
    await cb.answer()
    await review_word(cb.message, cb.from_user.id)


@router.callback_query(F.data.startswith("rs:"))
async def on_rs(cb: CallbackQuery):
    await cb.answer()
    i = int(cb.data[3:])
    await cb.message.edit_text(f"{C.WORDS[i][1]}\n— {C.WORDS[i][2]}", reply_markup=K(
        [B("✅ Esladim", f"rk:{i}:1"), B("❌ Esdan chiqibdi", f"rk:{i}:0")]))


@router.callback_query(F.data.startswith("rk:"))
async def on_rk(cb: CallbackQuery):
    await cb.answer()
    _, i, k = cb.data.split(":")
    await db.srs_vocab(cb.from_user.id, int(i), k == "1")
    await say_reward(cb.message, await reward(cb.from_user.id, C.XP["review_ok" if k == "1" else "review_bad"]))
    await review_word(cb.message, cb.from_user.id)


async def build_srs(uid: int):
    mc, wc = await db.due_counts(uid)
    if not mc and not wc:
        return None, None
    return (f"🔔 Takrorlash vaqti!\n\nBugun: {mc} xato, {wc} so'z. 5 daqiqa yetadi 💪",
            K([B("▶️ Boshlash", "m:rev")]))


# =====================================================================
# 3) Haftalik reja (avtomatik) va o'qituvchi rejasi
# =====================================================================
def plan_text(title, focus, days, start: date):
    L = [f"📅 {title}", "", "🎯 Bu haftaning yo'nalishlari:"]
    L += [f"{i}. {f['title']} — {f['why']}" for i, f in enumerate(focus, 1)]
    L += ["", "Reja:"]
    for d in days:
        dt = start + timedelta(days=d["day"] - 1)
        L.append(f"{d['day']}-kun ({WD[dt.weekday()]} {dt:%d.%m}): {d['title']}")
    return "\n".join(L)


async def save_plan(kind, owner, plan, start: date, active: int) -> int:
    pid = await db.run("INSERT INTO plans(kind,owner_id,title,focus,start,active,ts) VALUES(?,?,?,?,?,?,?)",
                       kind, owner, plan.title[:100], json.dumps([f.model_dump() for f in plan.focus], ensure_ascii=False),
                       str(start), active, int(time.time()))
    for n, d in enumerate(plan.days, 1):
        topic = d.topic if d.topic in C.TOPICS else "irob"
        await db.run("INSERT INTO plan_days(plan_id,day,title,lesson,topic,prompt) VALUES(?,?,?,?,?,?)",
                     pid, n, d.title[:120], d.lesson[:1500], topic, d.prompt[:400])
    return pid


async def plan_overview(pid: int):
    p = await db.one("SELECT * FROM plans WHERE id=?", pid)
    days = await db.all("SELECT day,title FROM plan_days WHERE plan_id=? ORDER BY day", pid)
    return plan_text(p["title"], json.loads(p["focus"]), days, date.fromisoformat(p["start"]))


async def mistakes_context(uid: int):
    rows = await db.all("SELECT type,wrong,right,rule,times FROM mistakes WHERE user_id=? ORDER BY ts DESC LIMIT 10", uid)
    if len(rows) < 3:
        return None
    return "O'quvchining oxirgi xatolari:\n" + "\n".join(
        f"- tur={r['type']} | {r['wrong']} -> {r['right']} | qoida: {r['rule']} | {r['times']} marta" for r in rows)


async def do_plan(m: Message, uid: int):
    p = await db.one("SELECT id FROM plans WHERE kind='user' AND owner_id=? AND active=1 ORDER BY id DESC LIMIT 1", uid)
    text = (await plan_overview(p["id"]) + "\n\nHar kuni 09:00 da shu kunning darsi va mashqi keladi.") if p else (
        "Hali haftalik rejangiz yo'q. Har yakshanba xatolaringizga qarab reja o'zim tuzaman, "
        "yoki hoziroq tuzishni so'rang (kamida 3 ta xato kerak).")
    await m.answer(text, reply_markup=K([B("🔄 Hozir yangi reja tuzish", "plan:new")]))


@router.message(Command("reja"))
async def cmd_plan(m: Message):
    await do_plan(m, m.from_user.id)


@router.callback_query(F.data == "plan:new")
async def on_plan_new(cb: CallbackQuery):
    await cb.answer()
    uid = cb.from_user.id
    ctx = await mistakes_context(uid)
    if not ctx:
        return await cb.message.answer("Reja tuzish uchun kamida 3 ta xato kerak. Ovozli yoki matnli javob "
                                       "yuboring yoki 🧪 Grammatika testidan o'ting.")
    st = await cb.message.answer("⏳ Shaxsiy reja tuzilmoqda…")
    try:
        async with gate:
            plan = await ai.make_plan(ctx, TOPIC_TITLES)
    except Exception:
        logging.exception("reja xatosi")
        return await st.edit_text("Rejani tuzib bo'lmadi, birozdan keyin urinib ko'ring.")
    pid = await save_plan("user", uid, plan, datetime.now(TZ).date(), 1)
    await st.edit_text(await plan_overview(pid) + "\n\nBugungi dars tez orada keladi, keyingilari har kuni 09:00 da.")


async def weekly_plans():
    """Yakshanba kechqurun: har faol o'quvchiga keyingi hafta uchun reja tuzib yuboradi."""
    start = datetime.now(TZ).date() + timedelta(days=1)
    rows = await db.all("SELECT DISTINCT u.id FROM users u JOIN mistakes x ON x.user_id=u.id "
                        "WHERE u.weekly=1 AND x.ts>=?", int(time.time()) - 21 * 86400)
    for r in rows:
        try:
            ctx = await mistakes_context(r["id"])
            if not ctx:
                continue
            async with gate:
                plan = await ai.make_plan(ctx, TOPIC_TITLES)
            pid = await save_plan("user", r["id"], plan, start, 1)
            await bot.send_message(r["id"], await plan_overview(pid) +
                                   "\n\nDushanba ertalabdan har kuni 09:00 da shu kunning darsi va mashqi keladi 💪")
        except Exception:
            logging.exception("haftalik reja xatosi")
        await asyncio.sleep(0.3)


async def send_plan_days():
    """Har kuni 09:00 dan keyin: bugungi reja kunini yuboradi (bir marta)."""
    today = datetime.now(TZ).date()
    plans = await db.all("SELECT * FROM plans WHERE active=1 AND start<=? AND start>=?",
                         str(today), str(today - timedelta(days=6)))
    for p in plans:
        day = (today - date.fromisoformat(p["start"])).days + 1
        d = await db.one("SELECT * FROM plan_days WHERE plan_id=? AND day=? AND sent=0", p["id"], day)
        if not d:
            continue
        if p["kind"] == "class" and not await pay.class_active(p["owner_id"]):
            continue  # o'qituvchi obunasi tugagan: sinf rejasi to'xtaydi
        await db.run("UPDATE plan_days SET sent=1 WHERE plan_id=? AND day=?", p["id"], day)
        if p["kind"] == "user":
            targets = [p["owner_id"]]
            aid = None
        else:
            targets = [r["user_id"] for r in await db.all("SELECT user_id FROM members WHERE class_id=?", p["owner_id"])]
            aid = await db.run("INSERT INTO assignments(class_id,prompt,ts) VALUES(?,?,?)",
                               p["owner_id"], d["prompt"], int(time.time()))
        speak = B("🎙 Gapirish vazifasi", f"asg:{aid}" if aid else f"pd:{p['id']}.{day}")
        text = f"📅 {p['title']} · {day}-kun\n\n{d['title']}\n\n{d['lesson']}"
        kb = K([B(f"🧪 {TOPIC_TITLES[d['topic']]} testi", f"tx:{d['topic']}")], [speak])
        for uid in targets:
            try:
                await bot.send_message(uid, text, reply_markup=kb)
            except Exception:
                pass
            await asyncio.sleep(0.05)


@router.callback_query(F.data.startswith("pd:"))
async def on_pd(cb: CallbackQuery):
    pid, day = cb.data[3:].split(".")
    r = await db.one("SELECT d.prompt FROM plan_days d JOIN plans p ON p.id=d.plan_id "
                     "WHERE d.plan_id=? AND d.day=? AND p.kind='user' AND p.owner_id=?", int(pid), int(day), cb.from_user.id)
    if not r:
        return await cb.answer("Bu vazifa sizniki emas", show_alert=True)
    await cb.answer()
    pending[cb.from_user.id] = f"d{pid}.{day}"
    await cb.message.answer(f"📝 {r['prompt']}\n\n🎙 Ovozli xabar yoki arabcha matn bilan javob bering.")


# ---- o'qituvchi: sinf uchun 7 kunlik reja ----
@router.callback_query(F.data.startswith("clp:"))
async def on_clp(cb: CallbackQuery):
    c = await db.one("SELECT * FROM classes WHERE id=? AND teacher_id=?", int(cb.data[4:]), cb.from_user.id)
    if not c:
        return await cb.answer("Bu sinf sizniki emas", show_alert=True)
    await cb.answer()
    if not await pay.gate_teacher(cb.message, cb.from_user.id):
        return
    waiting[cb.from_user.id] = ("plan", c["id"])
    await cb.message.answer(f"«{c['name']}» uchun 7 kunlik reja mavzusini yozing.\n"
                            "Masalan: «Kaana va uning opalari, boshlang'ich daraja»")


async def class_plan_from_text(m: Message, cid: int, goal: str):
    c = await db.one("SELECT * FROM classes WHERE id=? AND teacher_id=?", cid, m.from_user.id)
    if not c or not await pay.has_sub(m.from_user.id):
        return
    st = await m.answer("⏳ Reja tuzilmoqda…")
    try:
        async with gate:
            plan = await ai.make_plan(f"O'qituvchi mavzusi/maqsadi: {goal}\nSinf: {c['name']}", TOPIC_TITLES)
    except Exception:
        logging.exception("sinf rejasi xatosi")
        return await st.edit_text("Rejani tuzib bo'lmadi, qayta urinib ko'ring.")
    pid = await save_plan("class", cid, plan, datetime.now(TZ).date() + timedelta(days=1), 0)
    await st.edit_text(await plan_overview(pid) + "\n\nTasdiqlasangiz, ertadan har kuni 09:00 da o'quvchilarga dars, "
                                                  "mashq va gapirish vazifasi yuboriladi.",
                       reply_markup=K([B("✅ Boshlash", f"cpk:{pid}"), B("❌ Bekor qilish", f"cpx:{pid}")]))


async def _own_plan(cb: CallbackQuery, pid: int):
    p = await db.one("SELECT p.*, c.name cname FROM plans p JOIN classes c ON c.id=p.owner_id "
                     "WHERE p.id=? AND p.kind='class' AND c.teacher_id=?", pid, cb.from_user.id)
    if not p:
        await cb.answer("Bu reja sizniki emas", show_alert=True)
    return p


@router.callback_query(F.data.startswith("cpk:"))
async def on_cpk(cb: CallbackQuery):
    p = await _own_plan(cb, int(cb.data[4:]))
    if not p:
        return
    await cb.answer()
    await db.run("UPDATE plans SET active=1 WHERE id=?", p["id"])
    await cb.message.edit_text(f"✅ Reja tasdiqlandi. {p['start']} dan har kuni 09:00 da yuboriladi.")
    for r in await db.all("SELECT user_id FROM members WHERE class_id=?", p["owner_id"]):
        try:
            await bot.send_message(r["user_id"], f"📅 «{p['cname']}» sinfi uchun yangi 7 kunlik reja: {p['title']}\n"
                                                 f"Boshlanishi: {p['start']}. Har kuni 09:00 da dars va mashq keladi.")
        except Exception:
            pass
        await asyncio.sleep(0.05)


@router.callback_query(F.data.startswith("cpx:"))
async def on_cpx(cb: CallbackQuery):
    p = await _own_plan(cb, int(cb.data[4:]))
    if not p:
        return
    await cb.answer()
    await db.run("DELETE FROM plan_days WHERE plan_id=?", p["id"])
    await db.run("DELETE FROM plans WHERE id=?", p["id"])
    await cb.message.edit_text("Reja bekor qilindi.")


# =====================================================================
# 4) Qoidalar kutubxonasi
# =====================================================================
def norm(s: str) -> str:
    return " ".join((s or "").lower().split())[:120]


async def rule_body(uid: int, mid: int):
    m = await db.one("SELECT rule, wrong, right FROM mistakes WHERE id=? AND user_id=?", mid, uid)
    if not m:
        return None, None
    key = norm(m["rule"])
    r = await db.one("SELECT body FROM rules WHERE key=?", key)
    if r:
        return m["rule"], r["body"]
    async with gate:
        body = await ai.rule_lesson(m["rule"], m["wrong"], m["right"])
    await db.run("INSERT OR REPLACE INTO rules(key,title,body,ts) VALUES(?,?,?,?)", key, m["rule"], body, int(time.time()))
    return m["rule"], body


@router.callback_query(F.data.startswith("rl:"))
async def on_rl(cb: CallbackQuery):
    await cb.answer("Dars tayyorlanmoqda…")
    try:
        title, body = await rule_body(cb.from_user.id, int(cb.data[3:]))
    except Exception:
        logging.exception("qoida xatosi")
        return await cb.message.answer("Darsni tayyorlab bo'lmadi, keyinroq urinib ko'ring.")
    if not body:
        return await cb.message.answer("Qoida topilmadi.")
    await cb.message.answer(f"📖 {title}\n\n{body}", reply_markup=K([B("📖 Barcha qoidalarim", "m:rules"),
                                                                    B("🧪 Grammatika testi", "m:tx")]))


@router.callback_query(F.data.startswith("rls:"))
async def on_rls(cb: CallbackQuery):
    await cb.answer()
    rows = await db.all("SELECT MIN(id) id, rule FROM mistakes WHERE user_id=? AND attempt_id=? "
                        "GROUP BY lower(rule) LIMIT 6", cb.from_user.id, int(cb.data[4:]))
    if not rows:
        return await cb.message.answer("Bu tahlilda xato yo'q 🎉")
    await cb.message.answer("📖 Qaysi qoidani o'qimoqchisiz?",
                            reply_markup=K(*[[B(r["rule"][:45], f"rl:{r['id']}")] for r in rows]))


async def do_rules(m: Message, uid: int):
    rows = await db.all("SELECT MIN(id) id, rule, SUM(times) n FROM mistakes WHERE user_id=? "
                        "GROUP BY lower(rule) ORDER BY n DESC LIMIT 8", uid)
    if not rows:
        return await m.answer("Qoidalar kutubxonasi xatolaringiz asosida to'ladi. Avval ovozli/matnli javob yuboring "
                              "yoki 🧪 Grammatika testidan o'ting.")
    await m.answer("📖 Sizga kerak bo'ladigan qoidalar (xatolaringiz soni bo'yicha):",
                   reply_markup=K(*[[B(f"{r['rule'][:38]} · {int(r['n'])}", f"rl:{r['id']}")] for r in rows]))


@router.message(Command("qoidalar"))
async def cmd_rules(m: Message):
    await do_rules(m, m.from_user.id)


# =====================================================================
# 5) Eksport: chop etish uchun HTML (PDF qilib saqlanadi) va Anki
# =====================================================================
TYPE_UZ = C.TYPE_UZ


def build_html(name: str, day: str, mistakes: list[dict], words: list[tuple]) -> str:
    e = html.escape
    mrows = "".join(
        f"<tr><td>{e(TYPE_UZ.get(x['type'], x['type']))}</td><td class='ar bad'>{e(x['wrong'])}</td>"
        f"<td class='ar ok'>{e(x['right'])}</td><td>{e(x['rule'] or '')}<br><small>{e(x['explanation'] or '')}</small></td>"
        f"<td>{x['times']}</td></tr>" for x in mistakes)
    wrows = "".join(f"<tr><td class='ar'>{e(ar)}</td><td>{e(uz)}</td></tr>" for ar, uz in words)
    return f"""<!doctype html><html lang="uz"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Xatolar daftari — {e(name)}</title>
<style>
body{{font:15px/1.5 system-ui,Arial;max-width:900px;margin:0 auto;padding:20px;color:#111}}
h1{{margin:0}}.s{{color:#666;margin-bottom:16px}}
table{{width:100%;border-collapse:collapse;margin:8px 0 24px}}td,th{{border:1px solid #ccc;padding:6px 8px;text-align:left;vertical-align:top}}
th{{background:#f0f0f0}}.ar{{direction:rtl;text-align:right;font:22px/1.6 "Amiri","Noto Naskh Arabic","Traditional Arabic","Segoe UI",Arial}}
.bad{{color:#b42318}}.ok{{color:#067647}}small{{color:#555}}
button{{padding:8px 14px;border:0;border-radius:8px;background:#2a9d8f;color:#fff;font-size:15px;cursor:pointer}}
@media print{{button{{display:none}}}}</style></head><body>
<h1>📚 Xatolar daftari</h1><div class="s">{e(name)} · {e(day)} · <button onclick="window.print()">🖨 PDF qilib saqlash / chop etish</button></div>
<h2>Xatolar ({len(mistakes)})</h2>
<table><tr><th>Tur</th><th>Xato</th><th>To'g'ri</th><th>Qoida va izoh</th><th>Marta</th></tr>{mrows or '<tr><td colspan=5>Hozircha yo`q</td></tr>'}</table>
<h2>O'rganilgan so'zlar ({len(words)})</h2>
<table><tr><th>Arabcha</th><th>Tarjima</th></tr>{wrows or '<tr><td colspan=2>Hozircha yo`q</td></tr>'}</table>
</body></html>"""


def build_anki(mistakes: list[dict], words: list[tuple]) -> str:
    """Anki: File > Import. Maydonlar tab bilan ajratilgan, 3-ustun - teglar."""
    def f(s):
        return (s or "").replace("\t", " ").replace("\r", "").replace("\n", "<br>")
    L = ["#separator:tab", "#html:true", "#tags column:3"]
    for x in mistakes:
        front = f"❌ <span dir='rtl'>{f(x['wrong'])}</span><br><small>To'g'ri shaklni eslang ({f(TYPE_UZ.get(x['type'], x['type']))})</small>"
        back = f"✅ <span dir='rtl'>{f(x['right'])}</span><br>{f(x['rule'])}<br><small>{f(x['explanation'])}</small>"
        L.append(f"{front}\t{back}\txato {x['type']}")
    for ar, uz in words:
        L.append(f"<span dir='rtl' style='font-size:28px'>{f(ar)}</span>\t{f(uz)}\tlugat")
    return "\n".join(L) + "\n"


async def export_data(uid: int):
    ms = await db.all("SELECT type,wrong,right,rule,explanation,times FROM mistakes WHERE user_id=? "
                      "ORDER BY times DESC, id DESC LIMIT 500", uid)
    ws = [(C.WORDS[r["word_id"]][1], C.WORDS[r["word_id"]][2]) for r in await db.all(
        "SELECT word_id FROM vocab WHERE user_id=? AND known=1 ORDER BY ts", uid) if r["word_id"] < len(C.WORDS)]
    return ms, ws


async def do_export(m: Message, uid: int):
    await m.answer("📤 Xatolar daftari va o'rgangan so'zlaringizni yuklab oling:",
                   reply_markup=K([B("📄 Chop etish / PDF uchun (HTML)", "exp:html")],
                                  [B("🃏 Anki kartochkalari", "exp:anki")]))


@router.message(Command("eksport"))
async def cmd_export(m: Message):
    await do_export(m, m.from_user.id)


@router.callback_query(F.data.startswith("exp:"))
async def on_export(cb: CallbackQuery):
    await cb.answer()
    uid = cb.from_user.id
    ms, ws = await export_data(uid)
    if not ms and not ws:
        return await cb.message.answer("Eksport qilish uchun hali ma'lumot yo'q.")
    day = datetime.now(TZ).strftime("%Y-%m-%d")
    if cb.data == "exp:html":
        data = build_html(cb.from_user.full_name, day, ms, ws).encode("utf-8")
        await cb.message.answer_document(BufferedInputFile(data, f"xatolar_daftari_{day}.html"),
                                         caption="Faylni brauzerda oching va «PDF qilib saqlash» tugmasini bosing "
                                                 "(yoki Ctrl+P → PDF sifatida saqlash).")
    else:
        data = build_anki(ms, ws).encode("utf-8")
        await cb.message.answer_document(BufferedInputFile(data, f"anki_kartochkalar_{day}.txt"),
                                         caption="Anki'da: File → Import → shu faylni tanlang. "
                                                 "Kartochkalar «Basic» turida qo'shiladi.")
