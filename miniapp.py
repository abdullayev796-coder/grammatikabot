"""Telegram Mini App uchun JSON API. Har bir funksiya: (user, query, body) -> dict.
Foydalanuvchi web.py'da initData imzosi bilan tekshirilgandan keyin keladi."""
import asyncio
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
from core import FREE_DAILY, bot, db, gate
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
        "is_teacher": bool(teacher),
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
    return {"ok": True, "due": {"mistakes": mc, "words": wc}}


# ---------------- lug'at ----------------
async def vocab(user, q, body):
    known = {r["word_id"] for r in await db.all("SELECT word_id FROM vocab WHERE user_id=? AND known=1", user["id"])}
    return {"themes": [{"key": k, "title": t, "total": len(C.theme_ids(k)),
                        "known": len([i for i in C.theme_ids(k) if i in known])} for k, (t, _) in C.VOCAB.items()]}


async def vocab_cards(user, q, body):
    theme = q.get("theme", "")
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
    if len(AR.findall(text)) < 3:
        return {"error": "Kamida bitta arabcha gap yozing."}
    if not await db.use_check(uid, FREE_DAILY):
        return {"error": "Bugungi bepul tekshiruvlar tugadi. Do'st taklif qilib bonus oling (botda /taklif)."}
    try:
        async with gate:
            a = await ai.analyze_text(text)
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
    return {"ok": ok, "answer": x["answer"], "right": right, "rule": x["rule"], "explanation": x["explanation"],
            "added": added}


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
}
