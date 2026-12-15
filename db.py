"""SQLite baza (faqat standart kutubxona). Railway'da DB_PATH=/data/bot.db va Volume ulang."""
import asyncio
import os
import json
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone

from content import CRIT

TZ = timezone(timedelta(hours=5))  # Toshkent vaqti

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS users(
 id INTEGER PRIMARY KEY, name TEXT, username TEXT, joined INT, last_seen INT,
 ref_by INT, bonus INT DEFAULT 0, daily_word INT DEFAULT 1, weekly INT DEFAULT 1, srs INT DEFAULT 1,
 goal INT DEFAULT 20, goal_day TEXT);
CREATE TABLE IF NOT EXISTS attempts(
 id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INT, chat_id INT, ts INT, kind TEXT,
 task_key TEXT, assignment_id INT, overall INT, nahw INT, sarf INT, irob INT,
 talaffuz INT, ravonlik INT, transcript TEXT, corrected TEXT, model_answer TEXT,
 translation TEXT, summary TEXT);
CREATE INDEX IF NOT EXISTS ix_att_user ON attempts(user_id, ts);
CREATE INDEX IF NOT EXISTS ix_att_task ON attempts(user_id, task_key);
CREATE TABLE IF NOT EXISTS mistakes(
 id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INT, attempt_id INT, ts INT, type TEXT,
 wrong TEXT, right TEXT, rule TEXT, explanation TEXT,
 asked INT DEFAULT 0, correct INT DEFAULT 0, mastered INT DEFAULT 0, times INT DEFAULT 1,
 box INT DEFAULT 0, due INT);
CREATE INDEX IF NOT EXISTS ix_mis_user ON mistakes(user_id);
CREATE TABLE IF NOT EXISTS feedback(attempt_id INT, user_id INT, vote INT, ts INT, PRIMARY KEY(attempt_id, user_id));
CREATE TABLE IF NOT EXISTS vocab(user_id INT, word_id INT, known INT, ts INT, box INT DEFAULT 0, due INT,
 fails INT DEFAULT 0, PRIMARY KEY(user_id, word_id));
CREATE TABLE IF NOT EXISTS classes(id INTEGER PRIMARY KEY AUTOINCREMENT, teacher_id INT, name TEXT, code TEXT UNIQUE, ts INT);
CREATE TABLE IF NOT EXISTS members(class_id INT, user_id INT, ts INT, PRIMARY KEY(class_id, user_id));
CREATE TABLE IF NOT EXISTS assignments(id INTEGER PRIMARY KEY AUTOINCREMENT, class_id INT, prompt TEXT, ts INT);
CREATE TABLE IF NOT EXISTS usage(user_id INT, day TEXT, n INT, PRIMARY KEY(user_id, day));
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS subs(user_id INTEGER PRIMARY KEY, expires INT, trial INT DEFAULT 0, ts INT);
CREATE TABLE IF NOT EXISTS payments(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INT, plan TEXT, amount INT,
 currency TEXT, charge_id TEXT UNIQUE, ts INT, refunded INT DEFAULT 0);
CREATE TABLE IF NOT EXISTS rules(key TEXT PRIMARY KEY, title TEXT, body TEXT, ts INT);
CREATE TABLE IF NOT EXISTS plans(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, owner_id INT, title TEXT,
 focus TEXT, start TEXT, active INT DEFAULT 1, ts INT);
CREATE TABLE IF NOT EXISTS activity(user_id INT, day TEXT, n INT DEFAULT 0, xp INT DEFAULT 0, PRIMARY KEY(user_id, day));
CREATE TABLE IF NOT EXISTS badges(user_id INT, code TEXT, ts INT, PRIMARY KEY(user_id, code));
CREATE TABLE IF NOT EXISTS promos(code TEXT PRIMARY KEY, days INT, max_uses INT, used INT DEFAULT 0, ts INT);
CREATE TABLE IF NOT EXISTS promo_uses(code TEXT, user_id INT, ts INT, PRIMARY KEY(code, user_id));
CREATE TABLE IF NOT EXISTS cefr_model(key TEXT PRIMARY KEY, data TEXT, ts INT);
CREATE TABLE IF NOT EXISTS cefr_img(key TEXT PRIMARY KEY, png BLOB, ts INT);
CREATE TABLE IF NOT EXISTS duels(
 id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT UNIQUE, creator INT, opponent INT, title TEXT, qs TEXT,
 c_score INT, o_score INT, ts INT, done INT DEFAULT 0);
CREATE TABLE IF NOT EXISTS plan_days(plan_id INT, day INT, title TEXT, lesson TEXT, topic TEXT, prompt TEXT,
 sent INT DEFAULT 0, PRIMARY KEY(plan_id, day));
"""


INTERVALS = [1, 3, 7, 14]  # kun: takrorlash oraliqlari (oraliq takrorlash)
# Eski bazalarga yangi ustunlarni qo'shish: (jadval, ustun, tavsif)
MIGRATIONS = [("users", "srs", "INT DEFAULT 1"), ("mistakes", "times", "INT DEFAULT 1"),
              ("mistakes", "box", "INT DEFAULT 0"), ("mistakes", "due", "INT"),
              ("vocab", "box", "INT DEFAULT 0"), ("vocab", "due", "INT"), ("vocab", "fails", "INT DEFAULT 0"),
              ("users", "goal", "INT DEFAULT 20"), ("users", "goal_day", "TEXT")]


def today() -> str:
    return datetime.now(TZ).strftime("%Y-%m-%d")


class DB:
    def __init__(self, path: str):
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.c = sqlite3.connect(path, check_same_thread=False)
        self.c.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        self.c.executescript(SCHEMA)
        self._migrate()

    def _migrate(self):
        for t, col, decl in MIGRATIONS:
            if col not in {r["name"] for r in self.c.execute(f"PRAGMA table_info({t})")}:
                self.c.execute(f"ALTER TABLE {t} ADD COLUMN {col} {decl}")
                if (t, col) == ("vocab", "due"):  # eski "bildim" so'zlar ertaga takrorlanadi
                    self.c.execute("UPDATE vocab SET due=ts+86400 WHERE known=1")
        self.c.commit()

    def _run(self, sql, args, mode):
        with self.lock:
            cur = self.c.execute(sql, args)
            if mode == "all":
                res = [dict(r) for r in cur.fetchall()]
            elif mode == "one":
                r = cur.fetchone()
                res = dict(r) if r else None
            else:
                res = cur.lastrowid
            self.c.commit()
            return res

    async def all(self, sql, *args):
        return await asyncio.to_thread(self._run, sql, args, "all")

    async def one(self, sql, *args):
        return await asyncio.to_thread(self._run, sql, args, "one")

    async def run(self, sql, *args):
        return await asyncio.to_thread(self._run, sql, args, "w")

    # ---- foydalanuvchilar ----
    async def touch_user(self, uid, name, username) -> bool:
        now = int(time.time())
        if await self.one("SELECT id FROM users WHERE id=?", uid):
            await self.run("UPDATE users SET name=?, username=?, last_seen=? WHERE id=?", name, username, now, uid)
            return False
        await self.run("INSERT INTO users(id,name,username,joined,last_seen) VALUES(?,?,?,?,?)",
                       uid, name, username, now, now)
        return True

    async def use_check(self, uid, free_daily) -> bool:
        """free_daily=0 -> cheksiz. Aks holda kunlik limit, so'ng bonus."""
        if free_daily <= 0:
            return True
        d = today()
        r = await self.one("SELECT n FROM usage WHERE user_id=? AND day=?", uid, d)
        if (r["n"] if r else 0) < free_daily:
            await self.run("INSERT INTO usage(user_id,day,n) VALUES(?,?,1) "
                           "ON CONFLICT(user_id,day) DO UPDATE SET n=n+1", uid, d)
            return True
        u = await self.one("SELECT bonus FROM users WHERE id=?", uid)
        if u and u["bonus"] > 0:
            await self.run("UPDATE users SET bonus=bonus-1 WHERE id=?", uid)
            return True
        return False

    async def meta_get(self, k):
        r = await self.one("SELECT v FROM meta WHERE k=?", k)
        return r["v"] if r else None

    async def meta_set(self, k, v):
        await self.run("INSERT INTO meta(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", k, v)

    # ---- tahlil natijalari ----
    async def add_attempt(self, uid, chat_id, kind, task_key, assignment_id, overall, a) -> int:
        s = a.scores
        return await self.run(
            "INSERT INTO attempts(user_id,chat_id,ts,kind,task_key,assignment_id,overall,nahw,sarf,irob,"
            "talaffuz,ravonlik,transcript,corrected,model_answer,translation,summary) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            uid, chat_id, int(time.time()), kind, task_key, assignment_id, overall,
            s.nahw, s.sarf, s.irob, s.talaffuz, s.ravonlik,
            a.transcript, a.corrected, a.model_answer, a.translation, a.summary)

    async def add_mistakes(self, uid, attempt_id, errors):
        """Bir xil xato takrorlansa yangi qator ochilmaydi: times oshadi va yana "o'zlashtirilmagan" bo'ladi."""
        now = int(time.time())
        for e in errors:
            old = await self.one("SELECT id FROM mistakes WHERE user_id=? AND wrong=? AND right=?", uid, e.wrong, e.right)
            if old:
                await self.run("UPDATE mistakes SET times=times+1, ts=?, attempt_id=?, mastered=0, correct=0, "
                               "box=0, due=? WHERE id=?", now, attempt_id, now + 86400, old["id"])
            else:
                await self.run("INSERT INTO mistakes(user_id,attempt_id,ts,type,wrong,right,rule,explanation,due) "
                               "VALUES(?,?,?,?,?,?,?,?,?)", uid, attempt_id, now, e.type, e.wrong, e.right, e.rule,
                               e.explanation, now + 86400)

    # ---- oraliq takrorlash (1 -> 3 -> 7 -> 14 kun, keyin "o'zlashtirilgan") ----
    async def srs_mistake(self, mid, ok):
        r = await self.one("SELECT box FROM mistakes WHERE id=?", mid)
        if not r:
            return
        now = int(time.time())
        if ok:
            box = (r["box"] or 0) + 1
            mast = 1 if box >= 4 else 0
            due = None if mast else now + INTERVALS[box] * 86400
        else:
            box, mast, due = 0, 0, now + 86400
        await self.run("UPDATE mistakes SET asked=asked+1, correct=correct+?, box=?, due=?, mastered=? WHERE id=?",
                       int(ok), box, due, mast, mid)

    async def srs_vocab(self, uid, wid, ok):
        r = await self.one("SELECT known, box, fails FROM vocab WHERE user_id=? AND word_id=?", uid, wid)
        now = int(time.time())
        fails = (r["fails"] or 0) if r else 0
        # xato qilingan so'z "qiyin" bo'lib boradi; to'g'ri javob qiyinlikni kamaytiradi
        fails = max(0, fails - 1) if ok else fails + 1
        if not r or not r["known"]:  # yangi so'z
            known, box, due = (1, 0, now + 86400) if ok else (0, 0, None)
        elif ok:
            known, box = 1, (r["box"] or 0) + 1
            due = None if box >= 4 else now + INTERVALS[box] * 86400
        else:
            known, box, due = 1, 0, now + 86400
        await self.run("INSERT OR REPLACE INTO vocab(user_id,word_id,known,ts,box,due,fails) VALUES(?,?,?,?,?,?,?)",
                       uid, wid, known, now, box, due, fails)

    async def hard_words(self, uid, limit=15):
        """Ko'p adashilgan so'zlar (fails>=2), eng qiyini birinchi."""
        return await self.all("SELECT word_id, fails FROM vocab WHERE user_id=? AND fails>=2 "
                              "ORDER BY fails DESC, ts LIMIT ?", uid, limit)

    # ---- faollik, kunlik maqsad, reyting ----
    async def bump(self, uid, xp) -> dict:
        """Bugungi faollikka xp qo'shadi. Qaytaradi: {xp, before, goal} (bugungi jami, avvalgisi, maqsad)."""
        d = today()
        before = await self.one("SELECT xp FROM activity WHERE user_id=? AND day=?", uid, d)
        await self.run("INSERT INTO activity(user_id,day,n,xp) VALUES(?,?,1,?) "
                       "ON CONFLICT(user_id,day) DO UPDATE SET n=n+1, xp=xp+excluded.xp", uid, d, xp)
        u = await self.one("SELECT goal FROM users WHERE id=?", uid)
        b = before["xp"] if before else 0
        return {"xp": b + xp, "before": b, "goal": (u["goal"] if u and u["goal"] else 20)}

    async def goal_today(self, uid) -> dict:
        a = await self.one("SELECT xp FROM activity WHERE user_id=? AND day=?", uid, today())
        u = await self.one("SELECT goal FROM users WHERE id=?", uid)
        return {"xp": a["xp"] if a else 0, "goal": (u["goal"] if u and u["goal"] else 20)}

    async def week_xp(self, uid) -> int:
        since = (datetime.now(TZ).date() - timedelta(days=6)).strftime("%Y-%m-%d")
        r = await self.one("SELECT COALESCE(SUM(xp),0) s FROM activity WHERE user_id=? AND day>=?", uid, since)
        return r["s"]

    async def leaderboard(self, uid, class_id=None, limit=10) -> dict:
        """Oxirgi 7 kunlik xp bo'yicha reyting. class_id berilsa faqat sinf a'zolari (+o'qituvchi chiqmaydi)."""
        since = (datetime.now(TZ).date() - timedelta(days=6)).strftime("%Y-%m-%d")
        flt, args = "", [since]
        if class_id:
            flt = "AND a.user_id IN (SELECT user_id FROM members WHERE class_id=?)"
            args.append(class_id)
        rows = await self.all(f"SELECT a.user_id id, u.name, SUM(a.xp) xp FROM activity a LEFT JOIN users u ON u.id=a.user_id "
                              f"WHERE a.day>=? {flt} GROUP BY a.user_id HAVING xp>0 ORDER BY xp DESC, a.user_id", *args)
        rank = next((i for i, r in enumerate(rows, 1) if r["id"] == uid), None)
        return {"top": rows[:limit], "rank": rank, "total": len(rows),
                "me": next((r["xp"] for r in rows if r["id"] == uid), 0)}

    async def set_goal(self, uid, goal):
        await self.run("UPDATE users SET goal=? WHERE id=?", goal, uid)

    # ---- nishonlar ----
    async def check_badges(self, uid, extra=()) -> list[str]:
        """Shartlarga qarab yangi nishonlarni beradi; yangi olinganlar kodlarini qaytaradi."""
        have = {r["code"] for r in await self.all("SELECT code FROM badges WHERE user_id=?", uid)}
        att = await self.one("SELECT COUNT(*) n, COALESCE(MAX(overall),0) best FROM attempts WHERE user_id=?", uid)
        words = (await self.one("SELECT COUNT(*) n FROM vocab WHERE user_id=? AND known=1", uid))["n"]
        mast = (await self.one("SELECT COUNT(*) n FROM mistakes WHERE user_id=? AND mastered=1", uid))["n"]
        streak = (await self.stats(uid))["streak"]
        earned = {"first": att["n"] >= 1, "checks10": att["n"] >= 10, "checks50": att["n"] >= 50,
                  "streak3": streak >= 3, "streak7": streak >= 7, "streak30": streak >= 30,
                  "words25": words >= 25, "words100": words >= 100, "mastered10": mast >= 10,
                  "b1": att["best"] >= 45, "b2": att["best"] >= 60, "c1": att["best"] >= 75}
        for e in extra:
            earned[e] = True
        new = [c for c, ok in earned.items() if ok and c not in have]
        now = int(time.time())
        for c in new:
            await self.run("INSERT OR IGNORE INTO badges(user_id,code,ts) VALUES(?,?,?)", uid, c, now)
        return new

    # ---- CEFR ----
    async def cefr_stats(self, uid) -> dict:
        """{part: {n, avg, best, last, talaffuz}} va oxirgi 10 ta urinish."""
        rows = await self.all("SELECT task_key,overall,talaffuz,ts FROM attempts WHERE user_id=? AND task_key LIKE 'c%' "
                              "ORDER BY ts", uid)
        parts, recent = {}, []
        for r in rows:
            try:
                part = r["task_key"][1:].split(".")[0]
            except Exception:
                continue
            d = parts.setdefault(part, {"n": 0, "sum": 0, "best": 0, "last": 0, "pron": []})
            d["n"] += 1
            d["sum"] += r["overall"]
            d["best"] = max(d["best"], r["overall"])
            d["last"] = r["overall"]
            if r["talaffuz"] is not None:
                d["pron"].append(r["talaffuz"])
            recent.append({"part": part, "overall": r["overall"], "ts": r["ts"]})
        out = {}
        for k, d in parts.items():
            out[k] = {"n": d["n"], "avg": round(d["sum"] / d["n"]), "best": d["best"], "last": d["last"],
                      "pron": round(sum(d["pron"]) / len(d["pron"])) if d["pron"] else None}
        return {"parts": out, "recent": recent[-10:]}

    async def kv_get(self, table, key):
        r = await self.one(f"SELECT * FROM {table} WHERE key=?", key)
        return r

    # ---- duel ----
    async def duel_new(self, creator, title, qs) -> str:
        import secrets
        code = secrets.token_hex(3)
        await self.run("INSERT INTO duels(code,creator,title,qs,ts) VALUES(?,?,?,?,?)",
                       code, creator, title, json.dumps(qs, ensure_ascii=False), int(time.time()))
        return code

    # ---- promokodlar ----
    async def promo_redeem(self, uid, code):
        """Qaytaradi: (kunlar, None) yoki (None, xato matni)."""
        code = code.strip().upper()
        p = await self.one("SELECT * FROM promos WHERE code=?", code)
        if not p:
            return None, "Bunday promokod topilmadi."
        if await self.one("SELECT 1 x FROM promo_uses WHERE code=? AND user_id=?", code, uid):
            return None, "Bu promokodni allaqachon ishlatgansiz."
        if p["max_uses"] and p["used"] >= p["max_uses"]:
            return None, "Bu promokod limiti tugagan."
        await self.run("INSERT INTO promo_uses(code,user_id,ts) VALUES(?,?,?)", code, uid, int(time.time()))
        await self.run("UPDATE promos SET used=used+1 WHERE code=?", code)
        return p["days"], None

    # ---- zaxira ----
    def backup_to(self, path):
        """Ishlayotgan bazaning izchil nusxasi (sqlite backup API)."""
        with self.lock:
            dst = sqlite3.connect(path)
            try:
                self.c.backup(dst)
            finally:
                dst.close()

    async def due_counts(self, uid):
        now = int(time.time())
        m = await self.one("SELECT COUNT(*) n FROM mistakes WHERE user_id=? AND mastered=0 AND COALESCE(due,0)<=?", uid, now)
        w = await self.one("SELECT COUNT(*) n FROM vocab WHERE user_id=? AND known=1 AND due IS NOT NULL AND due<=?", uid, now)
        return m["n"], w["n"]

    # ---- statistika ----
    async def stats(self, uid) -> dict:
        now = time.time()
        rows = await self.all("SELECT ts,overall,nahw,sarf,irob,talaffuz,ravonlik FROM attempts "
                              "WHERE user_id=? AND ts>=? ORDER BY ts", uid, now - 28 * 86400)
        weeks = [[] for _ in range(4)]
        for r in rows:
            weeks[3 - min(3, int((now - r["ts"]) // (7 * 86400)))].append(r)

        def avg(rs, k):
            v = [x[k] for x in rs if x[k] is not None]
            return round(sum(v) / len(v)) if v else None

        weekly = {k: [avg(w, k) for w in weeks] for k in CRIT + ["overall"]}
        tot = await self.one("SELECT COUNT(*) n, ROUND(AVG(overall)) a FROM attempts WHERE user_id=?", uid)
        days = [r["d"] for r in await self.all(
            "SELECT d FROM (SELECT DISTINCT date(ts+18000,'unixepoch') d FROM attempts WHERE user_id=? "
            "UNION SELECT day d FROM activity WHERE user_id=? AND xp>0) ORDER BY d DESC LIMIT 400", uid, uid)]
        streak, cur = 0, datetime.now(TZ).date()
        if days and days[0] == str(cur - timedelta(days=1)):
            cur -= timedelta(days=1)
        for d in days:
            if d == str(cur):
                streak += 1
                cur -= timedelta(days=1)
            else:
                break
        errs = await self.all("SELECT type, SUM(times) n FROM mistakes WHERE user_id=? GROUP BY type ORDER BY n DESC", uid)
        mis = await self.one("SELECT COUNT(*) n, COALESCE(SUM(mastered),0) m FROM mistakes WHERE user_id=?", uid)
        return {"total": tot["n"], "avg": int(tot["a"]) if tot["a"] is not None else None, "streak": streak,
                "weekly": weekly, "counts": [len(w) for w in weeks], "top_errors": errs,
                "mistakes": mis["n"], "mastered": mis["m"]}

    async def week_summary(self, uid) -> dict:
        now = time.time()
        a = await self.one("SELECT COUNT(*) n, ROUND(AVG(overall)) a FROM attempts WHERE user_id=? AND ts>=?",
                           uid, now - 7 * 86400)
        b = await self.one("SELECT ROUND(AVG(overall)) a FROM attempts WHERE user_id=? AND ts>=? AND ts<?",
                           uid, now - 14 * 86400, now - 7 * 86400)
        t = await self.one("SELECT type, COUNT(*) n FROM mistakes WHERE user_id=? AND ts>=? "
                           "GROUP BY type ORDER BY n DESC LIMIT 1", uid, now - 7 * 86400)
        st = await self.stats(uid)
        return {"n": a["n"], "avg": int(a["a"]) if a["a"] is not None else None,
                "prev": int(b["a"]) if b["a"] is not None else None,
                "top": t["type"] if t else None, "streak": st["streak"]}
