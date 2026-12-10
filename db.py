"""SQLite baza (faqat standart kutubxona). Railway'da DB_PATH=/data/bot.db va Volume ulang."""
import asyncio
import os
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
 ref_by INT, bonus INT DEFAULT 0, daily_word INT DEFAULT 1, weekly INT DEFAULT 1, srs INT DEFAULT 1);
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
 PRIMARY KEY(user_id, word_id));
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
CREATE TABLE IF NOT EXISTS plan_days(plan_id INT, day INT, title TEXT, lesson TEXT, topic TEXT, prompt TEXT,
 sent INT DEFAULT 0, PRIMARY KEY(plan_id, day));
"""


INTERVALS = [1, 3, 7, 14]  # kun: takrorlash oraliqlari (oraliq takrorlash)
# Eski bazalarga yangi ustunlarni qo'shish: (jadval, ustun, tavsif)
MIGRATIONS = [("users", "srs", "INT DEFAULT 1"), ("mistakes", "times", "INT DEFAULT 1"),
              ("mistakes", "box", "INT DEFAULT 0"), ("mistakes", "due", "INT"),
              ("vocab", "box", "INT DEFAULT 0"), ("vocab", "due", "INT")]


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
        r = await self.one("SELECT known, box FROM vocab WHERE user_id=? AND word_id=?", uid, wid)
        now = int(time.time())
        if not r or not r["known"]:  # yangi so'z
            known, box, due = (1, 0, now + 86400) if ok else (0, 0, None)
        elif ok:
            known, box = 1, (r["box"] or 0) + 1
            due = None if box >= 4 else now + INTERVALS[box] * 86400
        else:
            known, box, due = 1, 0, now + 86400
        await self.run("INSERT OR REPLACE INTO vocab(user_id,word_id,known,ts,box,due) VALUES(?,?,?,?,?,?)",
                       uid, wid, known, now, box, due)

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
            "SELECT DISTINCT date(ts+18000,'unixepoch') d FROM attempts WHERE user_id=? ORDER BY d DESC LIMIT 400", uid)]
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
