"""Telegram Mini App uchun JSON API. Har bir funksiya: (user, query, body) -> dict.
Foydalanuvchi web.py'da initData imzosi bilan tekshirilgandan keyin keladi."""
import asyncio
import base64
import json
import logging
import random
import re
import secrets
import time
from datetime import date, datetime, timedelta

from aiogram.types import LabeledPrice

import ai
import content as C
import extra
import pay
import cefr
import chat
import duel
import cefr_data as CD
import learn
from core import FREE_DAILY, bot, db, gate, pending, reward
from card import make_card
from db import TZ

AR = re.compile(r"[؀-ۿ]")
_me = {}


async def bot_username() -> str:
    if "u" not in _me:
        _me["u"] = (await bot.me()).username
    return _me["u"]


# ---------------- bosh sahifa ----------------
async def home(user, q, body):
    uid = user["id"]
    s = await db.stats(uid)
    mc, wc = await db.due_counts(uid)
    recent = await db.all("SELECT id, overall, corrected, ts, kind FROM attempts WHERE user_id=? "
                          "ORDER BY id DESC LIMIT 6", uid)
    teacher = await db.one("SELECT 1 x FROM classes WHERE teacher_id=? LIMIT 1", uid)
    have = {r["code"] for r in await db.all("SELECT code FROM badges WHERE user_id=?", uid)}
    return {
        "name": user.get("first_name", ""), "total": s["total"], "avg": s["avg"],
        "level": C.level_of(s["avg"]) if s["avg"] is not None else None, "streak": s["streak"],
        "criteria": {k: {"name": C.CRIT_UZ[k], "values": s["weekly"][k]} for k in C.CRIT},
        "overall_weekly": s["weekly"]["overall"], "counts": s["counts"],
        "errors": [{"type": e["type"], "name": C.TYPE_UZ.get(e["type"], e["type"]), "n": int(e["n"])}
                   for e in s["top_errors"]],
        "mistakes": s["mistakes"], "mastered": s["mastered"], "due": {"mistakes": mc, "words": wc},
        "recent": [{"id": r["id"], "overall": r["overall"], "text": (r["corrected"] or "")[:120], "kind": r["kind"],
                    "date": datetime.fromtimestamp(r["ts"], TZ).strftime("%d.%m")} for r in recent],
        "is_teacher": bool(teacher), "goal": await db.goal_today(uid), "week_xp": await db.week_xp(uid),
        "goals": C.GOALS, "hard": len(await db.hard_words(uid, 99)),
        "badges": [{"code": c, "emoji": e, "title": t, "desc": d,
                    "have": c in have} for c, (e, t, d) in C.BADGES.items()],
    }


# ---------------- xatolar daftari ----------------
async def mistakes(user, q, body):
    uid, t = user["id"], q.get("type")
    args, cond = [uid], ""
    if t in C.TYPE_UZ:
        cond, args = " AND type=?", [uid, t]
    now = int(time.time())
    rows = await db.all(f"SELECT id,type,wrong,right,rule,explanation,times,mastered,due FROM mistakes "
                        f"WHERE user_id=?{cond} ORDER BY mastered, times DESC, id DESC LIMIT 200", *args)
    counts = {r["type"]: int(r["n"]) for r in await db.all(
        "SELECT type, COUNT(*) n FROM mistakes WHERE user_id=? GROUP BY type", uid)}
    return {"items": [{**r, "type_name": C.TYPE_UZ.get(r["type"], r["type"]),
                       "is_due": (not r["mastered"]) and (r["due"] or 0) <= now} for r in rows],
            "counts": counts, "types": {k: v for k, v in C.TYPE_UZ.items()}}


# ---------------- takrorlash (SRS) ----------------
async def review(user, q, body):
    uid, now = user["id"], int(time.time())
    ms = await db.all("SELECT id,type,wrong,right,rule,explanation FROM mistakes WHERE user_id=? AND mastered=0 "
                      "AND COALESCE(due,0)<=? ORDER BY COALESCE(due,0) LIMIT 15", uid, now)
    ws = await db.all("SELECT word_id FROM vocab WHERE user_id=? AND known=1 AND due IS NOT NULL AND due<=? "
                      "ORDER BY due LIMIT 15", uid, now)
    return {"mistakes": [{**m, "type_name": C.TYPE_UZ.get(m["type"], m["type"])} for m in ms],
            "words": [{"id": w["word_id"], "ar": C.WORDS[w["word_id"]][1], "uz": C.WORDS[w["word_id"]][2]}
                      for w in ws if w["word_id"] < len(C.WORDS)]}


async def review_answer(user, q, body):
    uid, kind, ok = user["id"], body.get("kind"), bool(body.get("ok"))
    try:
        i = int(body.get("id"))
    except (TypeError, ValueError):
        return {"error": "bad id"}
    if kind == "m":
        if not await db.one("SELECT id FROM mistakes WHERE id=? AND user_id=?", i, uid):
            return {"error": "not found"}
        await db.srs_mistake(i, ok)
    elif kind == "w":
        if not 0 <= i < len(C.WORDS):
            return {"error": "bad id"}
        await db.srs_vocab(uid, i, ok)
    else:
        return {"error": "bad kind"}
    mc, wc = await db.due_counts(uid)
    return {"ok": True, "due": {"mistakes": mc, "words": wc},
            "reward": await reward(uid, C.XP["review_ok" if ok else "review_bad"])}


# ---------------- lug'at ----------------
async def vocab(user, q, body):
    known = {r["word_id"] for r in await db.all("SELECT word_id FROM vocab WHERE user_id=? AND known=1", user["id"])}
    return {"themes": [{"key": k, "title": t, "total": len(C.theme_ids(k)),
                        "known": len([i for i in C.theme_ids(k) if i in known])} for k, (t, _) in C.VOCAB.items()]}


async def vocab_cards(user, q, body):
    theme = q.get("theme", "")
    if theme == "hard":
        hw = [h["word_id"] for h in await db.hard_words(user["id"], 15) if h["word_id"] < len(C.WORDS)]
        return {"title": "🔥 Qiyin so'zlar", "hard": True,
                "cards": [{"id": i, "ar": C.WORDS[i][1], "uz": C.WORDS[i][2]} for i in hw]}
    if theme not in C.VOCAB:
        return {"error": "bad theme"}
    known = {r["word_id"] for r in await db.all("SELECT word_id FROM vocab WHERE user_id=? AND known=1", user["id"])}
    left = [i for i in C.theme_ids(theme) if i not in known]
    random.shuffle(left)
    return {"title": C.VOCAB[theme][0], "cards": [{"id": i, "ar": C.WORDS[i][1], "uz": C.WORDS[i][2]} for i in left[:10]]}


# ---------------- yozma tekshiruv ----------------
async def check(user, q, body):
    uid = user["id"]
    text = str(body.get("text", "")).strip()[:1500]
    task = None
    if body.get("translate") is not None:
        try:
            uz, ar = C.TRANS[int(body["translate"])]
            task = (f"Tarjima vazifasi: «{uz}» gapini arabchaga tarjima qilish. Namunaviy javob: {ar} "
                    "(boshqa to'g'ri variantlar ham qabul qilinadi)")
        except (ValueError, TypeError, IndexError):
            task = None
    if len(AR.findall(text)) < 3:
        return {"error": "Kamida bitta arabcha gap yozing."}
    if not await db.use_check(uid, FREE_DAILY):
        return {"error": "Bugungi bepul tekshiruvlar tugadi. Do'st taklif qilib bonus oling (botda /taklif)."}
    try:
        async with gate:
            a = await ai.analyze_text(text, task)
    except Exception:
        logging.exception("miniapp tekshiruv xatosi")
        return {"error": "Tekshirib bo'lmadi, birozdan keyin qayta urinib ko'ring."}
    if not a.is_arabic:
        return {"error": "Arabcha matn topilmadi."}
    vals = [getattr(a.scores, k) for k in C.CRIT if getattr(a.scores, k) is not None]
    overall = round(sum(vals) / len(vals))
    aid = await db.add_attempt(uid, uid, "text", None, None, overall, a)
    await db.add_mistakes(uid, aid, a.errors)
    return {"id": aid, "overall": overall, "level": C.level_of(overall),
            "reward": await reward(uid, C.XP["check"]),
            "scores": [{"name": C.CRIT_UZ[k], "value": getattr(a.scores, k)} for k in C.CRIT
                       if getattr(a.scores, k) is not None],
            "transcript": a.transcript, "corrected": a.corrected, "translation": a.translation, "summary": a.summary,
            "errors": [{"type": C.TYPE_UZ.get(e.type, e.type), "wrong": e.wrong, "right": e.right, "rule": e.rule,
                        "explanation": e.explanation, "example": e.example} for e in a.errors]}


# ---------------- haftalik reja ----------------
async def plan(user, q, body):
    p = await db.one("SELECT * FROM plans WHERE kind='user' AND owner_id=? AND active=1 ORDER BY id DESC LIMIT 1",
                     user["id"])
    if not p:
        return {"plan": None}
    start, today = date.fromisoformat(p["start"]), datetime.now(TZ).date()
    days = await db.all("SELECT day,title,lesson,topic,prompt FROM plan_days WHERE plan_id=? ORDER BY day", p["id"])
    out = []
    for d in days:
        dt = date.fromordinal(start.toordinal() + d["day"] - 1)
        out.append({**d, "topic_title": C.TOPICS.get(d["topic"], ("",))[0], "date": dt.strftime("%d.%m"),
                    "today": dt == today, "past": dt < today})
    return {"plan": {"title": p["title"], "focus": json.loads(p["focus"] or "[]"), "days": out,
                     "starts_in": max(0, (start - today).days)}}


# ---------------- tarif va to'lov ----------------
async def premium(user, q, body):
    uid = user["id"]
    r = await db.one("SELECT expires, trial FROM subs WHERE user_id=?", uid)
    now = time.time()
    status = {"active": bool(r and r["expires"] > now), "trial": bool(r and r["trial"]),
              "expires": datetime.fromtimestamp(r["expires"], TZ).strftime("%Y-%m-%d") if r else None,
              "days_left": max(0, int((r["expires"] - now) // 86400) + 1) if r and r["expires"] > now else 0}
    return {"status": status, "trial_days": pay.TRIAL_DAYS, "uzs_enabled": bool(pay.PAY_TOKEN),
            "plans": [{"code": c, "name": n, "days": d, "stars": st, "uzs": som}
                      for c, (d, n, st, som) in pay.PLANS.items()]}


async def invoice(user, q, body):
    code, cur = body.get("plan"), body.get("cur")
    if code not in pay.PLANS or cur not in ("xtr", "uzs") or (cur == "uzs" and not pay.PAY_TOKEN):
        return {"error": "Bu tarif mavjud emas"}
    days, name, stars, som = pay.PLANS[code]
    title = f"O'qituvchi tarifi — {name}"
    kw = dict(title=title, description=f"Sinflar, vazifalar, natijalar va sinf rejasi — {days} kun.",
              payload=f"sub:{code}:{user['id']}")
    if cur == "xtr":
        link = await bot.create_invoice_link(currency="XTR", prices=[LabeledPrice(label=title, amount=stars)], **kw)
    else:
        link = await bot.create_invoice_link(currency="UZS", provider_token=pay.PAY_TOKEN,
                                             prices=[LabeledPrice(label=title, amount=som * 100)], **kw)
    return {"url": link}


# ---------------- sinflar ----------------
async def classes(user, q, body):
    uid = user["id"]
    out = {"bot": await bot_username(), "teaching": None, "locked": False, "joined": []}
    mine = await db.all("SELECT id, name, code FROM classes WHERE teacher_id=? ORDER BY id DESC", uid)
    if mine:
        if not await pay.has_sub(uid):
            out["locked"] = True
            out["teaching"] = [{"id": c["id"], "name": c["name"]} for c in mine]
        else:
            res = []
            for c in mine:
                members = await db.all(
                    "SELECT u.name, COUNT(a.id) n, ROUND(AVG(a.overall)) avg, MAX(a.ts) last FROM members mb "
                    "JOIN users u ON u.id=mb.user_id LEFT JOIN attempts a ON a.user_id=u.id "
                    "WHERE mb.class_id=? GROUP BY u.id ORDER BY avg DESC", c["id"])
                alist = []
                for a in await db.all("SELECT id, prompt FROM assignments WHERE class_id=? ORDER BY id DESC LIMIT 5", c["id"]):
                    done = (await db.one("SELECT COUNT(DISTINCT user_id) n FROM attempts WHERE assignment_id=?", a["id"]))["n"]
                    alist.append({"id": a["id"], "prompt": a["prompt"], "done": done})
                asg = (await db.one("SELECT COUNT(*) n FROM assignments WHERE class_id=?", c["id"]))["n"]
                cp = await db.one("SELECT id,title,active,start FROM plans WHERE kind='class' AND owner_id=? "
                                  "ORDER BY id DESC LIMIT 1", c["id"])
                res.append({"id": c["id"], "name": c["name"], "code": c["code"], "assignments": asg, "asg": alist,
                            "plan": dict(cp) if cp else None,
                            "link": f"https://t.me/{out['bot']}?start=join_{c['code']}",
                            "members": [{"name": m["name"], "n": m["n"], "avg": int(m["avg"]) if m["avg"] is not None else None,
                                         "last": datetime.fromtimestamp(m["last"], TZ).strftime("%d.%m") if m["last"] else None}
                                        for m in members]})
            out["teaching"] = res
    rows = await db.all(
        "SELECT c.id cid, c.name, a.id aid, a.prompt, EXISTS(SELECT 1 FROM attempts t WHERE t.user_id=? AND "
        "t.assignment_id=a.id) done FROM members m JOIN classes c ON c.id=m.class_id "
        "LEFT JOIN assignments a ON a.class_id=c.id WHERE m.user_id=? ORDER BY a.id DESC", uid, uid)
    by = {}
    for r in rows:
        c = by.setdefault(r["cid"], {"name": r["name"], "assignments": []})
        if r["aid"] and len(c["assignments"]) < 5:
            c["assignments"].append({"id": r["aid"], "prompt": r["prompt"], "done": bool(r["done"])})
    out["joined"] = list(by.values())
    return out


# ---------------- o'qituvchi: sinf yaratish, vazifa berish ----------------
_bg: set = set()


async def class_new(user, q, body):
    uid, name = user["id"], str(body.get("name", "")).strip()[:60]
    if len(name) < 2:
        return {"error": "Sinf nomini yozing (kamida 2 belgi)."}
    ok, note = await pay.teacher_ok(uid)
    if not ok:
        return {"error": "paywall"}
    code = secrets.token_hex(3).upper()
    cid = await db.run("INSERT INTO classes(teacher_id,name,code,ts) VALUES(?,?,?,?)", uid, name, code, int(time.time()))
    return {"id": cid, "name": name, "code": code, "link": f"https://t.me/{await bot_username()}?start=join_{code}",
            "note": note}


async def class_join(user, q, body):
    code = str(body.get("code", "")).strip().upper()
    c = await db.one("SELECT * FROM classes WHERE code=?", code)
    if not c:
        return {"error": "Bunday sinf kodi topilmadi."}
    await db.run("INSERT OR IGNORE INTO members(class_id,user_id,ts) VALUES(?,?,?)", c["id"], user["id"], int(time.time()))
    return {"ok": True, "name": c["name"]}


async def _notify(c, aid, prompt):
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🎙 Javob berish", callback_data=f"asg:{aid}")]])
    for r in await db.all("SELECT user_id FROM members WHERE class_id=?", c["id"]):
        try:
            await bot.send_message(r["user_id"], f"📝 Yangi vazifa — {c['name']}\n\n{prompt}", reply_markup=kb)
        except Exception:
            pass
        await asyncio.sleep(0.05)


async def assign_new(user, q, body):
    uid, prompt = user["id"], str(body.get("prompt", "")).strip()[:500]
    c = await db.one("SELECT * FROM classes WHERE id=? AND teacher_id=?", body.get("class_id"), uid)
    if not c:
        return {"error": "Bu sinf sizniki emas."}
    if len(prompt) < 3:
        return {"error": "Vazifa matnini yozing."}
    ok, note = await pay.teacher_ok(uid)
    if not ok:
        return {"error": "paywall"}
    aid = await db.run("INSERT INTO assignments(class_id,prompt,ts) VALUES(?,?,?)", c["id"], prompt, int(time.time()))
    n = (await db.one("SELECT COUNT(*) n FROM members WHERE class_id=?", c["id"]))["n"]
    t = asyncio.create_task(_notify(c, aid, prompt))
    _bg.add(t)
    t.add_done_callback(_bg.discard)
    return {"id": aid, "members": n, "note": note}


async def assign_delete(user, q, body):
    a = await db.one("SELECT a.id FROM assignments a JOIN classes c ON c.id=a.class_id WHERE a.id=? AND c.teacher_id=?",
                     body.get("id"), user["id"])
    if not a:
        return {"error": "Topilmadi"}
    await db.run("DELETE FROM assignments WHERE id=?", a["id"])
    return {"ok": True}


# ---------------- reja tuzish ----------------
def _plan_view(p, days):
    start = date.fromisoformat(p["start"])
    return {"id": p["id"], "title": p["title"], "start": start.strftime("%d.%m"),
            "focus": json.loads(p["focus"] or "[]"),
            "days": [{"day": d["day"], "title": d["title"],
                      "date": date.fromordinal(start.toordinal() + d["day"] - 1).strftime("%d.%m")} for d in days]}


async def plan_new(user, q, body):
    """Shaxsiy haftalik reja: oxirgi xatolarga qarab (kamida 3 ta xato kerak)."""
    uid = user["id"]
    ctx = await extra.mistakes_context(uid)
    if not ctx:
        return {"error": "Reja tuzish uchun kamida 3 ta xato kerak. Matn yozib tekshiring yoki grammatika testidan o'ting."}
    try:
        async with gate:
            plan_ = await ai.make_plan(ctx, extra.TOPIC_TITLES)
    except Exception:
        logging.exception("miniapp reja xatosi")
        return {"error": "Rejani tuzib bo'lmadi, birozdan keyin qayta urinib ko'ring."}
    await db.run("UPDATE plans SET active=0 WHERE kind='user' AND owner_id=?", uid)
    await extra.save_plan("user", uid, plan_, datetime.now(TZ).date(), 1)
    return {"ok": True}


async def class_plan_new(user, q, body):
    """O'qituvchi: sinf uchun 7 kunlik reja loyihasi (tasdiqlanmaguncha yuborilmaydi)."""
    uid, goal = user["id"], str(body.get("goal", "")).strip()[:300]
    c = await db.one("SELECT * FROM classes WHERE id=? AND teacher_id=?", body.get("class_id"), uid)
    if not c:
        return {"error": "Bu sinf sizniki emas."}
    if len(goal) < 3:
        return {"error": "Reja mavzusini yozing (masalan: Kaana va uning opalari)."}
    ok, note = await pay.teacher_ok(uid)
    if not ok:
        return {"error": "paywall"}
    try:
        async with gate:
            plan_ = await ai.make_plan(f"O'qituvchi mavzusi/maqsadi: {goal}\nSinf: {c['name']}", extra.TOPIC_TITLES)
    except Exception:
        logging.exception("miniapp sinf rejasi xatosi")
        return {"error": "Rejani tuzib bo'lmadi, qayta urinib ko'ring."}
    pid = await extra.save_plan("class", c["id"], plan_, datetime.now(TZ).date() + timedelta(days=1), 0)
    p = await db.one("SELECT * FROM plans WHERE id=?", pid)
    days = await db.all("SELECT day,title FROM plan_days WHERE plan_id=? ORDER BY day", pid)
    return {"plan": _plan_view(p, days), "note": note}


async def _notify_plan(p, cname):
    for r in await db.all("SELECT user_id FROM members WHERE class_id=?", p["owner_id"]):
        try:
            await bot.send_message(r["user_id"], f"📅 «{cname}» sinfi uchun yangi 7 kunlik reja: {p['title']}\n"
                                                 f"Boshlanishi: {p['start']}. Har kuni 09:00 da dars va mashq keladi.")
        except Exception:
            pass
        await asyncio.sleep(0.05)


async def class_plan_confirm(user, q, body):
    p = await db.one("SELECT p.*, c.name cname FROM plans p JOIN classes c ON c.id=p.owner_id "
                     "WHERE p.id=? AND p.kind='class' AND c.teacher_id=?", body.get("plan_id"), user["id"])
    if not p:
        return {"error": "Reja topilmadi."}
    if not body.get("ok"):
        await db.run("DELETE FROM plan_days WHERE plan_id=?", p["id"])
        await db.run("DELETE FROM plans WHERE id=?", p["id"])
        return {"ok": True, "cancelled": True}
    if not await pay.has_sub(user["id"]):
        return {"error": "paywall"}
    await db.run("UPDATE plans SET active=0 WHERE kind='class' AND owner_id=?", p["owner_id"])
    await db.run("UPDATE plans SET active=1 WHERE id=?", p["id"])
    t = asyncio.create_task(_notify_plan(p, p["cname"]))
    _bg.add(t)
    t.add_done_callback(_bg.discard)
    return {"ok": True}


# ---------------- grammatika testlari ----------------
_tests: dict = {}  # uid -> {sid, topic, qs}


async def test_topics(user, q, body):
    return {"topics": [{"key": k, "title": t} for k, (t, _) in C.TOPICS.items()]}


async def test_start(user, q, body):
    uid, key = user["id"], body.get("topic")
    if key not in C.TOPICS:
        return {"error": "Mavzu topilmadi"}
    if not await db.use_check(uid, FREE_DAILY):
        return {"error": "Bugungi bepul tekshiruvlar tugadi. Do'st taklif qilib bonus oling (botda /taklif)."}
    try:
        async with gate:
            qs = await ai.make_exercises(*C.TOPICS[key])
    except Exception:
        logging.exception("miniapp test xatosi")
        qs = []
    if not qs:
        return {"error": "Savollarni tayyorlab bo'lmadi, birozdan keyin qayta urinib ko'ring."}
    sid = secrets.token_hex(4)
    _tests[uid] = {"sid": sid, "topic": key, "qs": qs}
    return {"sid": sid, "title": C.TOPICS[key][0],
            "questions": [{"instruction": x["instruction"], "sentence": x["sentence"], "options": x["options"]} for x in qs]}


async def test_answer(user, q, body):
    uid, z = user["id"], _tests.get(user["id"])
    try:
        i, j = int(body.get("i")), int(body.get("j"))
    except (TypeError, ValueError):
        return {"error": "bad"}
    if not z or z["sid"] != body.get("sid") or not 0 <= i < len(z["qs"]):
        return {"error": "Sessiya tugagan. Testni qaytadan boshlang."}
    x = z["qs"][i]
    ok = j == x["answer"]
    right = x["sentence"].replace("___", x["options"][x["answer"]])
    added = False
    if not ok and 0 <= j < len(x["options"]):
        wrong = x["sentence"].replace("___", x["options"][j])
        from types import SimpleNamespace as NS
        await db.add_mistakes(uid, None, [NS(type=extra.KIND_TYPE.get(x["kind"], "nahw"), wrong=wrong, right=right,
                                             rule=x["rule"], explanation=x["explanation"])])
        added = True
    z["ok"] = z.get("ok", 0) + ok
    z["n"] = z.get("n", 0) + 1
    extra_codes = ("perfect_test",) if z["n"] == len(z["qs"]) and z["ok"] == z["n"] else ()
    return {"ok": ok, "answer": x["answer"], "right": right, "rule": x["rule"], "explanation": x["explanation"],
            "added": added, "reward": await reward(uid, C.XP["test_ok" if ok else "test_bad"], extra_codes)}


# ---------------- tarjima, diktant, o'qish ----------------
_dicts, _reads = {}, {}


async def translate(user, q, body):
    i = random.randrange(len(C.TRANS))
    return {"idx": i, "uz": C.TRANS[i][0]}


async def dict_start(user, q, body):
    uid = user["id"]
    try:
        async with gate:
            d = await ai.make_dictation()
            wav = await ai.tts(d.sentence)
    except Exception:
        logging.exception("miniapp diktant xatosi")
        return {"error": "Diktantni tayyorlab bo'lmadi, birozdan keyin qayta urinib ko'ring."}
    mp3 = await asyncio.to_thread(ai.wav_to_mp3, wav)
    audio = f"data:audio/mpeg;base64,{base64.b64encode(mp3).decode()}" if mp3 else \
        f"data:audio/wav;base64,{base64.b64encode(wav).decode()}"
    sid = secrets.token_hex(4)
    _dicts[uid] = {"sid": sid, "text": d.sentence.strip(), "tr": d.translation}
    return {"sid": sid, "audio": audio}


async def dict_check(user, q, body):
    uid, z = user["id"], _dicts.get(user["id"])
    given = str(body.get("text", "")).strip()[:500]
    if not z or z["sid"] != body.get("sid"):
        return {"error": "Sessiya tugagan. Yangi diktant oling."}
    if len(AR.findall(given)) < 2:
        return {"error": "Arabcha yozing."}
    allok, diffs, pct = learn.compare(z["text"], given)
    codes = ("dictation",) if allok else ()
    if not allok:
        ms = learn.pair_mistakes(diffs)
        if ms:
            await db.add_mistakes(uid, None, ms)
    _dicts.pop(uid, None)
    return {"ok": allok, "pct": pct, "text": z["text"], "tr": z["tr"],
            "diffs": [{"wrong": w, "right": r} for w, r in diffs],
            "reward": await reward(uid, C.XP["dict_ok"] if allok else C.XP["dict_bad"], codes)}


async def dict_give(user, q, body):
    z = _dicts.pop(user["id"], None)
    return {"text": z["text"], "tr": z["tr"]} if z else {"error": "Sessiya tugagan."}


async def read_start(user, q, body):
    uid = user["id"]
    try:
        async with gate:
            r = await ai.make_reading()
    except Exception:
        logging.exception("miniapp o'qish xatosi")
        return {"error": "Matnni tayyorlab bo'lmadi, birozdan keyin qayta urinib ko'ring."}
    sid = secrets.token_hex(4)
    _reads[uid] = {"sid": sid, "qs": r["questions"], "ok": 0, "n": 0}
    return {"sid": sid, "title": r["title"], "text": r["text"], "translation": r["translation"],
            "questions": [{"question": x["question"], "options": x["options"]} for x in r["questions"]]}


async def read_answer(user, q, body):
    uid, z = user["id"], _reads.get(user["id"])
    try:
        i, j = int(body.get("i")), int(body.get("j"))
    except (TypeError, ValueError):
        return {"error": "bad"}
    if not z or z["sid"] != body.get("sid") or not 0 <= i < len(z["qs"]):
        return {"error": "Sessiya tugagan."}
    x = z["qs"][i]
    ok = j == x["answer"]
    z["ok"] += ok
    z["n"] += 1
    codes = ("reading",) if z["n"] == len(z["qs"]) and z["ok"] == z["n"] else ()
    return {"ok": ok, "answer": x["answer"], "explanation": x["explanation"],
            "reward": await reward(uid, C.XP["read_ok" if ok else "read_bad"], codes)}


# ---------------- reyting, maqsad, karta, promokod ----------------
async def leaderboard(user, q, body):
    uid = user["id"]
    cid = None
    if q.get("class"):
        try:
            cid = int(q["class"])
        except ValueError:
            return {"error": "bad"}
        if not await db.one("SELECT 1 x FROM members WHERE class_id=? AND user_id=?", cid, uid):
            return {"error": "Bu sinf sizniki emas"}
    lb = await db.leaderboard(uid, cid)
    cls = await db.all("SELECT c.id, c.name FROM classes c JOIN members m ON m.class_id=c.id WHERE m.user_id=?", uid)
    return {"top": [{"name": learn.short_name(r["name"]), "xp": int(r["xp"]), "me": r["id"] == uid} for r in lb["top"]],
            "rank": lb["rank"], "total": lb["total"], "me": lb["me"],
            "classes": [{"id": c["id"], "name": c["name"]} for c in cls]}


async def goal_set(user, q, body):
    try:
        g = int(body.get("goal"))
    except (TypeError, ValueError):
        return {"error": "bad"}
    if g not in C.GOALS:
        return {"error": "bad"}
    await db.set_goal(user["id"], g)
    return {"goal": await db.goal_today(user["id"])}


async def card_send(user, q, body):
    uid = user["id"]
    try:
        aid = int(body.get("id"))
    except (TypeError, ValueError):
        return {"error": "bad"}
    a = await db.one("SELECT * FROM attempts WHERE id=? AND user_id=?", aid, uid)
    if not a:
        return {"error": "Topilmadi"}
    from aiogram.types import BufferedInputFile
    png = await asyncio.to_thread(make_card, user.get("first_name", ""), a["overall"], a,
                                  datetime.fromtimestamp(a["ts"], TZ).strftime("%Y-%m-%d"))
    await bot.send_photo(uid, BufferedInputFile(png, "natija.png"), caption="Natijangizni ulashing! 🚀")
    return {"ok": True}


async def promo_use(user, q, body):
    code = str(body.get("code", "")).strip()[:40]
    if not code:
        return {"error": "Kodni kiriting"}
    days, err = await db.promo_redeem(user["id"], code)
    if err:
        return {"error": err}
    exp = await pay.grant_days(user["id"], days)
    return {"ok": True, "days": days, "until": datetime.fromtimestamp(exp, TZ).strftime("%d.%m.%Y")}


# ---------------- CEFR Speaking ----------------
async def cefr_parts(user, q, body):
    return {"parts": [{"code": c, "name": v[0], "desc": v[1], "n": len(v[2]), "prep": v[3], "speak": v[4]}
                      for c, v in CD.PARTS.items()]}


async def cefr_q(user, q, body):
    part = q.get("part", "")
    if part not in CD.PARTS:
        return {"error": "bad"}
    n = len(CD.PARTS[part][2])
    try:
        idx = int(q["idx"]) % n if q.get("idx") not in (None, "") else random.randrange(n)
    except ValueError:
        return {"error": "bad"}
    name, desc, _, prep, speak = CD.PARTS[part]
    return {"part": part, "idx": idx, "n": n, "name": name, "desc": desc, "prep": prep, "speak": speak,
            "text": CD.show(part, idx)[0].split("\n\n", 1)[1]}


async def cefr_stats(user, q, body):
    st = await db.cefr_stats(user["id"])
    parts = []
    for c, v in CD.PARTS.items():
        d = st["parts"].get(c)
        parts.append({"code": c, "name": v[0], "desc": v[1], **(d or {"n": 0, "avg": None, "best": None, "last": None, "pron": None})})
    return {"parts": parts, "recent": [r["overall"] for r in st["recent"]]}


async def cefr_model(user, q, body):
    part = q.get("part", "")
    try:
        idx = int(q.get("idx"))
        assert part in CD.PARTS and 0 <= idx < len(CD.PARTS[part][2])
    except (TypeError, ValueError, AssertionError):
        return {"error": "bad"}
    try:
        return await cefr.model_answer(part, idx)
    except Exception:
        logging.exception("miniapp cefr namuna")
        return {"error": "Namunani tayyorlab bo'lmadi, keyinroq urinib ko'ring."}


async def cefr_img(user, q, body):
    try:
        idx = int(body.get("idx"))
        assert 0 <= idx < len(CD.P12)
    except (TypeError, ValueError, AssertionError):
        return {"error": "bad"}
    try:
        a, b = await cefr.images(idx)
    except Exception:
        logging.exception("miniapp cefr rasm")
        return {"error": "Rasmlarni yaratib bo'lmadi. Matnli tavsifdan foydalaning."}
    enc = lambda x: "data:image/png;base64," + base64.b64encode(x).decode()
    return {"a": enc(a), "b": enc(b)}


async def cefr_send(user, q, body):
    uid = user["id"]
    k = cefr.key(str(body.get("part")), body.get("idx"))
    t = cefr.task_for(k)
    if not t:
        return {"error": "bad"}
    pending[uid] = k
    try:
        await bot.send_message(uid, f"🎓 {t[0]}\n\n🎙 Ovozli xabar yuboring, men baholab beraman.")
    except Exception:
        logging.exception("cefr send")
        return {"error": "Botga yuborib bo'lmadi. Botda /start bosing."}
    return {"ok": True}


# ---------------- AI suhbatdosh (ilova) ----------------
_chats, _duels = {}, {}


async def _audio(text):
    """Javobni ovozga aylantiradi (data URL) yoki None."""
    try:
        async with gate:
            wav = await ai.tts(text[:600])
        mp3 = await asyncio.to_thread(ai.wav_to_mp3, wav)
        return (f"data:audio/mpeg;base64,{base64.b64encode(mp3).decode()}" if mp3
                else f"data:audio/wav;base64,{base64.b64encode(wav).decode()}")
    except Exception:
        logging.warning("miniapp tts xatosi")
        return None


async def chat_list(user, q, body):
    return {"scenarios": [{"key": k, "emoji": v[0], "title": v[1]} for k, v in chat.SCENARIOS.items()],
            "max": chat.MAX_TURNS}


async def chat_start(user, q, body):
    uid, k = user["id"], body.get("sc")
    if k not in chat.SCENARIOS:
        return {"error": "bad"}
    try:
        async with gate:
            o = await ai.chat_open(chat.SCENARIOS[k][2])
    except Exception:
        logging.exception("miniapp suhbat")
        return {"error": "Suhbatni boshlab bo'lmadi, birozdan keyin urinib ko'ring."}
    _chats[uid] = {"sc": k, "hist": [("a", o.reply)], "n": 0, "errs": []}
    return {"reply": o.reply, "reply_uz": o.reply_uz, "audio": await _audio(o.reply),
            "title": f"{chat.SCENARIOS[k][0]} {chat.SCENARIOS[k][1]}"}


async def chat_finish(uid):
    st = _chats.pop(uid, None)
    if not st or st["n"] == 0:
        return None
    if st["errs"]:
        await db.add_mistakes(uid, None, st["errs"])
    codes = ("chat",) if st["n"] >= chat.MAX_TURNS else ()
    return {"n": st["n"], "errors": len(st["errs"]), "reward": await reward(uid, 5 + 3 * st["n"], codes)}


async def chat_turn(user, q, body):
    uid, st = user["id"], _chats.get(user["id"])
    text = str(body.get("text", "")).strip()[:500]
    if not st:
        return {"error": "Suhbat tugagan. Yangisini boshlang."}
    if len(AR.findall(text)) < 2:
        return {"error": "Arabcha yozing."}
    if not await db.use_check(uid, FREE_DAILY):
        _chats.pop(uid, None)
        return {"error": "Bugungi bepul tekshiruvlar tugadi. Botda /taklif orqali bonus oling."}
    last = st["n"] + 1 >= chat.MAX_TURNS
    try:
        async with gate:
            t = await ai.chat_turn(chat.SCENARIOS[st["sc"]][2], st["hist"], text=text, closing=last)
    except Exception:
        logging.exception("miniapp suhbat navbati")
        return {"error": "Xatolik. Qayta yuboring."}
    if not t.is_arabic:
        return {"error": "Arabcha yozing."}
    st["n"] += 1
    st["hist"] += [("u", t.heard), ("a", t.reply)]
    st["errs"] += t.errors
    out = {"heard": t.heard, "tip": t.tip, "reply": t.reply, "reply_uz": t.reply_uz, "n": st["n"], "max": chat.MAX_TURNS,
           "errors": [{"wrong": e.wrong, "right": e.right} for e in t.errors[:3]], "audio": await _audio(t.reply)}
    if last:
        out["done"] = await chat_finish(uid)
    return out


async def chat_end(user, q, body):
    return {"done": await chat_finish(user["id"])}


# ---------------- duel (ilova) ----------------
def _qview(qs, i):
    x = qs[i]
    return {"i": i, "n": len(qs), "instruction": x["instruction"], "sentence": x["sentence"], "options": x["options"]}


async def duel_topics(user, q, body):
    keys = random.sample(list(C.TOPICS), min(6, len(C.TOPICS)))
    mine = await db.all("SELECT code,title,c_score,o_score,creator,done FROM duels WHERE creator=? OR opponent=? "
                        "ORDER BY id DESC LIMIT 8", user["id"], user["id"])
    return {"topics": [{"key": k, "title": C.TOPICS[k][0]} for k in keys],
            "mine": [{"code": d["code"], "title": d["title"], "role": "creator" if d["creator"] == user["id"] else "opponent",
                      "c": d["c_score"], "o": d["o_score"], "done": bool(d["done"])} for d in mine]}


async def duel_new(user, q, body):
    uid, k = user["id"], body.get("topic")
    if k not in C.TOPICS:
        return {"error": "bad"}
    title, hint = C.TOPICS[k]
    try:
        async with gate:
            qs = (await ai.make_exercises(title, hint, duel.N + 1))[:duel.N]
    except Exception:
        logging.exception("miniapp duel")
        return {"error": "Savollarni tayyorlab bo'lmadi, qayta urinib ko'ring."}
    if len(qs) < 3:
        return {"error": "Savollar yetarli chiqmadi, qayta urinib ko'ring."}
    code = await db.duel_new(uid, title, qs)
    _duels[uid] = {"code": code, "i": 0, "ok": 0}
    return {"code": code, "title": title, "q": _qview(qs, 0)}


async def duel_join(user, q, body):
    uid, code = user["id"], str(body.get("code", "")).strip().lower()[:12]
    d, qs = await duel.load(code)
    if not d:
        return {"error": "Bu duel topilmadi."}
    if d["creator"] == uid:
        return {"error": "Bu sizning duelingiz. Kodni do'stingizga yuboring."}
    if d["c_score"] is None:
        return {"error": "Duel hali tayyor emas."}
    if d["done"] or (d["opponent"] and d["opponent"] != uid):
        return {"error": "Bu duelda raqib allaqachon topilgan."}
    await db.run("UPDATE duels SET opponent=? WHERE code=? AND opponent IS NULL", uid, code)
    _duels[uid] = {"code": code, "i": 0, "ok": 0}
    return {"code": code, "title": d["title"], "creator_score": d["c_score"], "q": _qview(qs, 0)}


async def duel_answer(user, q, body):
    uid, st = user["id"], _duels.get(user["id"])
    try:
        i, j = int(body.get("i")), int(body.get("j"))
    except (TypeError, ValueError):
        return {"error": "bad"}
    if not st or st["code"] != body.get("code") or st["i"] != i:
        return {"error": "Bu savol yopilgan."}
    d, qs = await duel.load(st["code"])
    x = qs[i]
    right = j == x["answer"]
    st["ok"] += right
    st["i"] += 1
    out = {"ok": right, "answer": x["answer"]}
    if st["i"] < len(qs):
        out["next"] = _qview(qs, st["i"])
        return out
    _duels.pop(uid, None)
    out["result"] = await duel.settle(uid, d, st["ok"], len(qs))
    return out


ROUTES = {
    ("GET", "/api/home"): home, ("GET", "/api/mistakes"): mistakes, ("GET", "/api/review"): review,
    ("POST", "/api/review/answer"): review_answer, ("GET", "/api/vocab"): vocab, ("GET", "/api/vocab/cards"): vocab_cards,
    ("POST", "/api/check"): check, ("GET", "/api/plan"): plan, ("GET", "/api/premium"): premium,
    ("POST", "/api/invoice"): invoice, ("GET", "/api/classes"): classes,
    ("POST", "/api/class/new"): class_new, ("POST", "/api/class/join"): class_join,
    ("POST", "/api/plan/new"): plan_new, ("POST", "/api/class/plan"): class_plan_new,
    ("POST", "/api/class/plan/confirm"): class_plan_confirm,
    ("POST", "/api/assign"): assign_new, ("POST", "/api/assign/delete"): assign_delete,
    ("GET", "/api/test/topics"): test_topics, ("POST", "/api/test/start"): test_start,
    ("POST", "/api/test/answer"): test_answer,
    ("GET", "/api/translate"): translate, ("POST", "/api/dict/start"): dict_start,
    ("POST", "/api/dict/check"): dict_check, ("POST", "/api/dict/give"): dict_give,
    ("POST", "/api/read/start"): read_start, ("POST", "/api/read/answer"): read_answer,
    ("GET", "/api/leaderboard"): leaderboard, ("POST", "/api/goal"): goal_set,
    ("GET", "/api/cefr"): cefr_parts, ("GET", "/api/cefr/q"): cefr_q, ("POST", "/api/cefr/send"): cefr_send,
    ("GET", "/api/cefr/stats"): cefr_stats, ("GET", "/api/cefr/model"): cefr_model, ("POST", "/api/cefr/img"): cefr_img,
    ("GET", "/api/chat"): chat_list, ("POST", "/api/chat/start"): chat_start, ("POST", "/api/chat/turn"): chat_turn,
    ("POST", "/api/chat/end"): chat_end,
    ("GET", "/api/duel"): duel_topics, ("POST", "/api/duel/new"): duel_new, ("POST", "/api/duel/join"): duel_join,
    ("POST", "/api/duel/answer"): duel_answer,
    ("POST", "/api/card"): card_send, ("POST", "/api/promo"): promo_use,
}
