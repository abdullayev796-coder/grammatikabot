"""Veb qism: Telegram Mini App (/app) va admin panel (/admin). aiohttp'da, bot bilan bir jarayonda."""
import base64
import csv
import hashlib
import hmac
import html
import io
import json
import secrets
import time
from datetime import datetime, timedelta
from urllib.parse import parse_qsl

from content import CRIT_UZ, TYPE_UZ
from db import TZ


def verify_init_data(init_data: str, token: str, max_age: int = 86400):
    """Telegram WebApp initData imzosini tekshiradi. To'g'ri bo'lsa user dict, aks holda None."""
    try:
        pairs = dict(parse_qsl(init_data, keep_blank_values=True))
        got = pairs.pop("hash", "")
        check = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
        secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
        calc = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        if not got or not hmac.compare_digest(calc, got):
            return None
        if time.time() - int(pairs.get("auth_date", 0)) > max_age:
            return None
        return json.loads(pairs["user"])
    except Exception:
        return None


def bars_svg(pairs, w=720, h=150):
    mx = max([v for _, v in pairs] + [1])
    bw = w / len(pairs)
    rects = []
    for i, (d, v) in enumerate(pairs):
        bh = v / mx * (h - 34)
        rects.append(f'<rect x="{i * bw + 2:.1f}" y="{h - 20 - bh:.1f}" width="{bw - 4:.1f}" height="{bh:.1f}" '
                     f'fill="#2a9d8f"><title>{d}: {v}</title></rect>')
    return (f'<svg viewBox="0 0 {w} {h}" width="100%" role="img" aria-label="Kunlik faollik">{"".join(rects)}'
            f'<text x="2" y="{h - 4}" font-size="11" fill="#888">{pairs[0][0]}</text>'
            f'<text x="{w - 2}" y="{h - 4}" font-size="11" fill="#888" text-anchor="end">{pairs[-1][0]}</text></svg>')


async def admin_data(db) -> dict:
    now = int(time.time())
    d = {}
    d["users"] = (await db.one("SELECT COUNT(*) n FROM users"))["n"]
    d["attempts"] = (await db.one("SELECT COUNT(*) n, ROUND(AVG(overall)) a FROM attempts"))
    d["active7"] = (await db.one("SELECT COUNT(DISTINCT user_id) n FROM attempts WHERE ts>=?", now - 7 * 86400))["n"]
    fb = await db.all("SELECT vote, COUNT(*) n FROM feedback GROUP BY vote")
    d["up"] = sum(r["n"] for r in fb if r["vote"] == 1)
    d["down"] = sum(r["n"] for r in fb if r["vote"] == 0)
    per_day = {r["d"]: r["n"] for r in await db.all(
        "SELECT date(ts+18000,'unixepoch') d, COUNT(*) n FROM attempts WHERE ts>=? GROUP BY d", now - 30 * 86400)}
    today = datetime.now(TZ).date()
    d["days"] = [((today - timedelta(days=i)).strftime("%m-%d"),
                  per_day.get(str(today - timedelta(days=i)), 0)) for i in range(29, -1, -1)]
    d["subs_active"] = (await db.one("SELECT COUNT(*) n FROM subs WHERE expires>? AND trial=0", now))["n"]
    d["trials"] = (await db.one("SELECT COUNT(*) n FROM subs WHERE expires>? AND trial=1", now))["n"]
    d["revenue"] = await db.all("SELECT currency, COUNT(*) n, SUM(amount) s FROM payments WHERE refunded=0 GROUP BY currency")
    d["errors"] = await db.all("SELECT type, SUM(times) n FROM mistakes GROUP BY type ORDER BY n DESC")
    d["top_users"] = await db.all(
        "SELECT u.id, u.name, u.username, COUNT(a.id) n, ROUND(AVG(a.overall)) avg, MAX(a.ts) last "
        "FROM users u LEFT JOIN attempts a ON a.user_id=u.id GROUP BY u.id ORDER BY n DESC LIMIT 50")
    return d


def admin_html(d: dict) -> str:
    e = html.escape
    fmt = lambda ts: datetime.fromtimestamp(ts, TZ).strftime("%Y-%m-%d %H:%M") if ts else "–"
    rows = "".join(
        f"<tr><td>{e(str(u['name'] or ''))}</td><td>{e('@' + u['username']) if u['username'] else ''}</td>"
        f"<td>{u['n']}</td><td>{int(u['avg']) if u['avg'] is not None else '–'}</td><td>{fmt(u['last'])}</td></tr>"
        for u in d["top_users"])
    errs = "".join(f"<li>{e(TYPE_UZ.get(x['type'], x['type']))}: <b>{x['n']}</b></li>" for x in d["errors"]) or "<li>–</li>"
    a = d["attempts"]
    revenue = " · ".join(f"{int(r['s'] or 0) // (100 if r['currency'] != 'XTR' else 1)} {'⭐' if r['currency'] == 'XTR' else r['currency']} ({r['n']})"
                         for r in d["revenue"]) or "–"
    return f"""<!doctype html><html lang="uz"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Admin panel</title>
<style>:root{{color-scheme:light dark}}body{{font:15px system-ui;max-width:900px;margin:0 auto;padding:16px}}
.g{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}}
.c{{border:1px solid #8884;border-radius:10px;padding:12px}}.c b{{display:block;font-size:26px}}
table{{width:100%;border-collapse:collapse}}td,th{{padding:6px 8px;border-bottom:1px solid #8883;text-align:left}}
.w{{overflow-x:auto}}a{{color:#2a9d8f}}</style></head><body>
<h1>Admin panel</h1>
<div class="g"><div class="c">Foydalanuvchilar<b>{d['users']}</b></div>
<div class="c">Tekshiruvlar<b>{a['n']}</b></div>
<div class="c">7 kunda faol<b>{d['active7']}</b></div>
<div class="c">O'rtacha ball<b>{int(a['a']) if a['a'] is not None else '–'}</b></div>
<div class="c">Baho 👍 / 👎<b>{d['up']} / {d['down']}</b></div>
<div class="c">Pullik obunalar<b>{d['subs_active']}</b><small>sinovda: {d['trials']}</small></div>
<div class="c">Daromad<b style="font-size:18px">{revenue}</b></div></div>
<h2>Faollik (30 kun)</h2>{bars_svg(d['days'])}
<h2>Xato turlari</h2><ul>{errs}</ul>
<h2>Excel'ga yuklash</h2>
<p><a href="/admin/users.csv">users.csv</a> · <a href="/admin/attempts.csv">attempts.csv</a>
 · <a href="/admin/mistakes.csv">mistakes.csv</a> · <a href="/admin/payments.csv">payments.csv</a></p>
<h2>Faol foydalanuvchilar</h2><div class="w"><table><tr><th>Ism</th><th>Username</th><th>Tekshiruv</th>
<th>O'rtacha</th><th>Oxirgi faollik</th></tr>{rows}</table></div></body></html>"""


CSV_QUERIES = {
    "users": ("SELECT u.id,u.name,u.username,datetime(u.joined+18000,'unixepoch') joined,"
              "datetime(u.last_seen+18000,'unixepoch') last_seen,u.ref_by,u.bonus,"
              "(SELECT COUNT(*) FROM attempts a WHERE a.user_id=u.id) attempts,"
              "(SELECT ROUND(AVG(overall)) FROM attempts a WHERE a.user_id=u.id) avg_score FROM users u"),
    "attempts": ("SELECT id,user_id,datetime(ts+18000,'unixepoch') time,kind,task_key,assignment_id,overall,"
                 "nahw,sarf,irob,talaffuz,ravonlik,transcript,corrected,summary FROM attempts ORDER BY id"),
    "payments": ("SELECT id,user_id,plan,amount,currency,charge_id,datetime(ts+18000,'unixepoch') time,refunded "
                 "FROM payments ORDER BY id"),
    "mistakes": ("SELECT id,user_id,attempt_id,datetime(ts+18000,'unixepoch') time,type,wrong,right,rule,"
                 "explanation,times,asked,correct,mastered FROM mistakes ORDER BY id"),
}


def to_csv(rows: list[dict]) -> bytes:
    buf = io.StringIO()
    if rows:
        w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    return ("﻿" + buf.getvalue()).encode("utf-8")  # BOM: Excel arabcha/o'zbekchani to'g'ri ochadi


def check_basic(header: str, key: str) -> bool:
    try:
        scheme, b64 = header.split(" ", 1)
        user, _, pw = base64.b64decode(b64).decode().partition(":")
        return scheme.lower() == "basic" and secrets.compare_digest(pw.encode(), key.encode())
    except Exception:
        return False


APP_HTML = """<!doctype html><html lang="uz"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><title>Mening natijam</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
body{margin:0;padding:16px;font:15px system-ui;background:var(--tg-theme-bg-color,#fff);color:var(--tg-theme-text-color,#111)}
.g{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}
.c{background:var(--tg-theme-secondary-bg-color,#f2f2f2);border-radius:12px;padding:10px;text-align:center}
.c b{display:block;font-size:24px}h3{margin:20px 0 8px}
.r{display:flex;align-items:center;gap:8px;margin:6px 0}.r span:first-child{width:76px}
.bar{flex:1;height:10px;border-radius:5px;background:#8882;overflow:hidden}.bar i{display:block;height:100%;background:#2a9d8f}
.s{opacity:.7;font-size:13px}.a{padding:8px 0;border-bottom:1px solid #8883}
</style></head><body><div id="app">Yuklanmoqda…</div>
<script>
const tg=window.Telegram.WebApp;tg.ready();tg.expand();
const E=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
fetch('/api/me',{headers:{'X-Init-Data':tg.initData}}).then(r=>r.ok?r.json():Promise.reject()).then(d=>{
 const crit=Object.entries(d.criteria).map(([k,v])=>{const last=[...v.values].filter(x=>x!==null).pop()??0;
  return `<div class="r"><span>${E(v.name)}</span><div class="bar"><i style="width:${last}%"></i></div><span>${last}</span></div>
  <div class="s" style="margin-left:84px">${v.values.map(x=>x??'–').join(' → ')}</div>`}).join('');
 const errs=d.errors.map(e=>`<div class="a">${E(e.name)} — <b>${e.n}</b></div>`).join('')||'<div class="s">Hali xato yo\\'q</div>';
 const rec=d.recent.map(a=>`<div class="a"><b>${a.overall}</b> · ${E(a.date)}<div class="s">${E(a.corrected)}</div></div>`).join('')||'<div class="s">Hali tekshiruv yo\\'q</div>';
 document.getElementById('app').innerHTML=`<h2>${E(d.name)}</h2>
 <div class="g"><div class="c">Tekshiruv<b>${d.total}</b></div><div class="c">O'rtacha<b>${d.avg??'–'}</b></div><div class="c">Seriya 🔥<b>${d.streak}</b></div></div>
 <h3>Mezonlar (4 hafta: eski → yangi)</h3>${crit}<h3>Xato turlari</h3>${errs}
 <h3>Oxirgi mashqlar</h3>${rec}`;
}).catch(()=>{document.getElementById('app').textContent='Ilovani Telegram ichidan oching.'});
</script></body></html>"""


async def build_me(db, user: dict) -> dict:
    from content import CRIT
    s = await db.stats(user["id"])
    recent = await db.all("SELECT overall, corrected, ts FROM attempts WHERE user_id=? ORDER BY id DESC LIMIT 8", user["id"])
    return {
        "name": user.get("first_name", ""), "total": s["total"], "avg": s["avg"], "streak": s["streak"],
        "criteria": {k: {"name": CRIT_UZ[k], "values": s["weekly"][k]} for k in CRIT},
        "errors": [{"name": TYPE_UZ.get(x["type"], x["type"]), "n": x["n"]} for x in s["top_errors"]],
        "recent": [{"overall": r["overall"], "corrected": (r["corrected"] or "")[:140],
                    "date": datetime.fromtimestamp(r["ts"], TZ).strftime("%Y-%m-%d")} for r in recent],
    }


async def start_web(db, token: str, admin_key: str, port: int):
    from aiohttp import web

    async def health(_):
        return web.Response(text="ok")

    async def app_page(_):
        return web.Response(text=APP_HTML, content_type="text/html")

    async def api_me(req):
        user = verify_init_data(req.headers.get("X-Init-Data", ""), token)
        if not user:
            return web.json_response({"error": "auth"}, status=401)
        return web.json_response(await build_me(db, user))

    def guard(handler):
        async def wrapped(req):
            if not admin_key:
                raise web.HTTPNotFound()
            if not check_basic(req.headers.get("Authorization", ""), admin_key):
                raise web.HTTPUnauthorized(headers={"WWW-Authenticate": 'Basic realm="admin"'})
            return await handler(req)
        return wrapped

    async def admin_page(_):
        return web.Response(text=admin_html(await admin_data(db)), content_type="text/html")

    async def admin_csv(req):
        name = req.match_info["name"]
        if name not in CSV_QUERIES:
            raise web.HTTPNotFound()
        data = to_csv(await db.all(CSV_QUERIES[name]))
        return web.Response(body=data, content_type="text/csv", charset="utf-8",
                            headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})

    app = web.Application()
    app.add_routes([web.get("/", health), web.get("/health", health), web.get("/app", app_page),
                    web.get("/api/me", api_me), web.get("/admin", guard(admin_page)),
                    web.get("/admin/{name}.csv", guard(admin_csv))])
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", port).start()
    return runner
