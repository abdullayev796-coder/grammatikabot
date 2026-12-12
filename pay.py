"""Pullik xizmatlar: o'qituvchi tarifi (sinflar, vazifa berish, natijalar, sinf rejasi).
O'quvchilar uchun hamma narsa bepul. To'lov: Telegram Stars (hisob kerak emas) va, token kiritilsa, Payme/Click.

Muhit o'zgaruvchilari (hammasi ixtiyoriy):
  PAY_TOKEN        BotFather -> Payments orqali olingan Payme/Click tokeni (bo'lsa so'm tugmalari chiqadi)
  TRIAL_DAYS       birinchi o'qituvchi amalida beriladigan bepul sinov kunlari (default 7, 0 = sinovsiz)
  STARS_1M/3M/12M  Stars narxlari (default 300 / 750 / 2500)
  UZS_1M/3M/12M    so'm narxlari (default 59000 / 149000 / 499000)
  ADMIN_IDS        admin Telegram ID'lari, vergul bilan (/grant va /refund uchun)
  SUPPORT_CONTACT  to'lov bo'yicha murojaat (masalan @admin)
"""
import logging
import os
import time
from datetime import datetime

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, LabeledPrice, Message, PreCheckoutQuery

from core import ADMIN_IDS, B, K, bot, db
from db import TZ

PAY_TOKEN = os.getenv("PAY_TOKEN", "")
TRIAL_DAYS = int(os.getenv("TRIAL_DAYS", "7"))
SUPPORT = os.getenv("SUPPORT_CONTACT", "admin")


def _i(name, default):
    """Raqamli o'zgaruvchi. "35000 SO'M" yoki "35 000" kabi yozilsa ham, faqat raqamlar olinadi."""
    digits = "".join(ch for ch in os.getenv(name, "") if ch.isdigit())
    return int(digits) if digits else int(default)


# kod: (kun, nomi, Stars narxi, so'm narxi)
PLANS = {
    "1m": (30, "1 oy", _i("STARS_1M", 300), _i("UZS_1M", 59000)),
    "3m": (90, "3 oy", _i("STARS_3M", 750), _i("UZS_3M", 149000)),
    "12m": (365, "12 oy", _i("STARS_12M", 2500), _i("UZS_12M", 499000)),
}
router = Router()


def uzs(n: int) -> str:
    return f"{n:,}".replace(",", " ") + " so'm"


def fdate(ts: int) -> str:
    return datetime.fromtimestamp(ts, TZ).strftime("%Y-%m-%d")


# ---------------- obuna holati ----------------
async def has_sub(uid: int) -> bool:
    r = await db.one("SELECT expires FROM subs WHERE user_id=?", uid)
    return bool(r and r["expires"] > time.time())


async def teacher_ok(uid: int):
    """(ruxsat bormi, xabar). Birinchi marta bo'lsa, bepul sinov boshlanadi."""
    r = await db.one("SELECT expires FROM subs WHERE user_id=?", uid)
    now = int(time.time())
    if r:
        return r["expires"] > now, ""
    if TRIAL_DAYS <= 0:
        return False, ""
    await db.run("INSERT OR IGNORE INTO subs(user_id,expires,trial,ts) VALUES(?,?,1,?)",
                 uid, now + TRIAL_DAYS * 86400, now)
    return True, f"🎁 {TRIAL_DAYS} kunlik bepul sinov boshlandi. Tariflar: /premium"


async def class_active(cid: int) -> bool:
    r = await db.one("SELECT s.expires FROM classes c LEFT JOIN subs s ON s.user_id=c.teacher_id WHERE c.id=?", cid)
    return bool(r and r["expires"] and r["expires"] > time.time())


async def paywall(m: Message):
    await m.answer("🔒 Sinflar, vazifa berish, o'quvchilar natijasi va sinf rejasi — o'qituvchi tarifida.\n"
                   "O'quvchilar uchun hamma narsa bepul va cheksiz.",
                   reply_markup=K([B("⭐ Tariflarni ko'rish", "m:prem")]))


async def gate_teacher(m: Message, uid: int) -> bool:
    ok, note = await teacher_ok(uid)
    if ok:
        if note:
            await m.answer(note)
        return True
    await paywall(m)
    return False


async def status_text(uid: int) -> str:
    r = await db.one("SELECT expires, trial FROM subs WHERE user_id=?", uid)
    now = time.time()
    if not r:
        return (f"Holat: obuna yo'q. Birinchi o'qituvchi amalida {TRIAL_DAYS} kunlik bepul sinov boshlanadi."
                if TRIAL_DAYS > 0 else "Holat: obuna yo'q.")
    left = int((r["expires"] - now) // 86400)
    if r["expires"] <= now:
        return f"Holat: ❌ muddati tugagan ({fdate(r['expires'])})."
    kind = "🎁 bepul sinov" if r["trial"] else "✅ obuna faol"
    return f"Holat: {kind}, {fdate(r['expires'])} gacha ({left + 1} kun)."


async def activate(uid: int, plan: str, amount: int, currency: str, charge_id: str) -> int:
    """To'lovni yozadi va obunani uzaytiradi. Bir xil charge_id ikki marta hisoblanmaydi."""
    now = int(time.time())
    r = await db.one("SELECT expires FROM subs WHERE user_id=?", uid)
    if await db.one("SELECT 1 x FROM payments WHERE charge_id=?", charge_id):
        return r["expires"] if r else now
    exp = (max(now, r["expires"]) if r else now) + PLANS[plan][0] * 86400
    await db.run("INSERT INTO payments(user_id,plan,amount,currency,charge_id,ts) VALUES(?,?,?,?,?,?)",
                 uid, plan, amount, currency, charge_id, now)
    await db.run("INSERT INTO subs(user_id,expires,trial,ts) VALUES(?,?,0,?) "
                 "ON CONFLICT(user_id) DO UPDATE SET expires=excluded.expires, trial=0", uid, exp, now)
    return exp


# ---------------- /premium va to'lov ----------------
async def do_premium(m: Message, uid: int):
    L = ["⭐ O'qituvchi tarifi", "",
         "Nimalar kiradi: sinflar (o'quvchilar soni cheksiz), vazifa berish, o'quvchilar natijasi va "
         "topshirmaganlar ro'yxati, sinf uchun 7 kunlik reja.",
         "O'quvchilar uchun hamma narsa bepul va cheksiz.", "", await status_text(uid), "",
         "Narxlar:"]
    rows = []
    for code, (days, name, stars, som) in PLANS.items():
        L.append(f"• {name}: {stars} ⭐" + (f" yoki {uzs(som)}" if PAY_TOKEN else ""))
        rows.append([B(f"{name} · {stars} ⭐", f"buy:{code}:xtr")])
        if PAY_TOKEN:
            rows.append([B(f"{name} · {uzs(som)}", f"buy:{code}:uzs")])
    L += ["", "Savol yoki muammo: /paysupport"]
    await m.answer("\n".join(L), reply_markup=K(*rows))


@router.message(Command("premium", "tarif", "obuna"))
async def cmd_premium(m: Message):
    await do_premium(m, m.from_user.id)


@router.callback_query(F.data.startswith("buy:"))
async def on_buy(cb: CallbackQuery):
    _, code, cur = cb.data.split(":")
    if code not in PLANS or (cur == "uzs" and not PAY_TOKEN) or cur not in ("xtr", "uzs"):
        return await cb.answer("Bu tarif mavjud emas", show_alert=True)
    await cb.answer()
    days, name, stars, som = PLANS[code]
    title = f"O'qituvchi tarifi — {name}"
    desc = f"Sinflar, vazifalar, natijalar va sinf rejasi — {days} kun."
    payload = f"sub:{code}:{cb.from_user.id}"
    if cur == "xtr":
        await bot.send_invoice(chat_id=cb.from_user.id, title=title, description=desc, payload=payload,
                               currency="XTR", prices=[LabeledPrice(label=title, amount=stars)])
    else:
        await bot.send_invoice(chat_id=cb.from_user.id, title=title, description=desc, payload=payload,
                               provider_token=PAY_TOKEN, currency="UZS",
                               prices=[LabeledPrice(label=title, amount=som * 100)])


def valid_payment(payload: str, currency: str, amount: int, uid: int) -> bool:
    try:
        kind, code, owner = payload.split(":")
        days, name, stars, som = PLANS[code]
        if kind != "sub" or int(owner) != uid:
            return False
        return (currency == "XTR" and amount == stars) or (currency == "UZS" and bool(PAY_TOKEN) and amount == som * 100)
    except Exception:
        return False


@router.pre_checkout_query()
async def on_pre_checkout(q: PreCheckoutQuery):
    ok = valid_payment(q.invoice_payload, q.currency, q.total_amount, q.from_user.id)
    await q.answer(ok=ok, error_message=None if ok else "To'lov ma'lumotlari mos kelmadi. Qaytadan urinib ko'ring.")


@router.message(F.successful_payment)
async def on_paid(m: Message):
    sp = m.successful_payment
    try:
        _, code, _ = sp.invoice_payload.split(":")
        exp = await activate(m.from_user.id, code, sp.total_amount, sp.currency, sp.telegram_payment_charge_id)
    except Exception:
        logging.exception("to'lovni yozishda xato: %s", sp)
        return await m.answer(f"To'lov qabul qilindi, lekin obunani yoqishda xato bo'ldi. "
                              f"Iltimos {SUPPORT} ga yozing va shu raqamni yuboring: {sp.telegram_payment_charge_id}")
    await m.answer(f"✅ To'lov qabul qilindi. Rahmat!\nO'qituvchi tarifi {fdate(exp)} gacha faol.\n\n"
                   "Sinf yaratish: /sinfyarat · Sinflarim: /sinflarim")


@router.message(Command("paysupport"))
async def cmd_paysupport(m: Message):
    await m.answer(f"To'lov bilan bog'liq savollar va qaytarish (refund) uchun: {SUPPORT}.\n"
                   "Murojaatda ismingiz va to'lov vaqtini yozing. Telegram Stars to'lovlari "
                   "texnik muammo bo'lsa qaytariladi.")


# ---------------- admin ----------------
@router.message(Command("grant"))
async def cmd_grant(m: Message, command: CommandObject):
    if m.from_user.id not in ADMIN_IDS:
        return
    try:
        uid, days = (int(x) for x in (command.args or "").split())
    except ValueError:
        return await m.answer("Format: /grant FOYDALANUVCHI_ID KUN")
    now = int(time.time())
    r = await db.one("SELECT expires FROM subs WHERE user_id=?", uid)
    exp = max(now, r["expires"] if r else 0) + days * 86400
    await db.run("INSERT INTO subs(user_id,expires,trial,ts) VALUES(?,?,0,?) "
                 "ON CONFLICT(user_id) DO UPDATE SET expires=excluded.expires, trial=0", uid, exp, now)
    await m.answer(f"✅ {uid}: {days} kun qo'shildi, {fdate(exp)} gacha.")
    try:
        await bot.send_message(uid, f"🎁 O'qituvchi tarifingiz {fdate(exp)} gacha uzaytirildi.")
    except Exception:
        pass


async def grant_days(uid: int, days: int) -> int:
    """O'qituvchi tarifiga kun qo'shadi (promokod va /grant uchun). Qaytaradi: yangi tugash vaqti."""
    now = int(time.time())
    r = await db.one("SELECT expires FROM subs WHERE user_id=?", uid)
    exp = max(now, r["expires"] if r else 0) + days * 86400
    await db.run("INSERT INTO subs(user_id,expires,trial,ts) VALUES(?,?,0,?) "
                 "ON CONFLICT(user_id) DO UPDATE SET expires=excluded.expires, trial=0", uid, exp, now)
    return exp


# ---------------- promokodlar ----------------
@router.message(Command("promo"))
async def cmd_promo(m: Message, command: CommandObject):
    code = (command.args or "").strip()
    if not code:
        return await m.answer("Promokodingiz bo'lsa: /promo KOD\nUnga o'qituvchi tarifining bepul kunlari beriladi.")
    days, err = await db.promo_redeem(m.from_user.id, code)
    if err:
        return await m.answer("❌ " + err)
    exp = await grant_days(m.from_user.id, days)
    await m.answer(f"🎁 Promokod qabul qilindi! O'qituvchi tarifi {days} kunga uzaytirildi: {fdate(exp)} gacha.")


@router.message(Command("promokod"))
async def cmd_promo_new(m: Message, command: CommandObject):
    """Admin: /promokod KOD KUN [LIMIT] - yangi promokod yaratadi. /promokod - ro'yxat."""
    if m.from_user.id not in ADMIN_IDS:
        return
    args = (command.args or "").split()
    if not args:
        rows = await db.all("SELECT * FROM promos ORDER BY ts DESC LIMIT 20")
        return await m.answer("🎁 Promokodlar:\n" + ("\n".join(
            f"{r['code']} — {r['days']} kun, ishlatilgan {r['used']}/{r['max_uses'] or '∞'}" for r in rows) or "yo'q") +
            "\n\nYangi: /promokod KOD KUN [LIMIT]")
    try:
        code, days = args[0].upper(), int(args[1])
        limit = int(args[2]) if len(args) > 2 else 0
        assert 1 <= days <= 365 and code.isalnum() and 3 <= len(code) <= 20
    except (ValueError, IndexError, AssertionError):
        return await m.answer("Format: /promokod KOD KUN [LIMIT]\nKod: 3-20 ta harf/raqam, kun: 1-365.")
    await db.run("INSERT INTO promos(code,days,max_uses,ts) VALUES(?,?,?,?) "
                 "ON CONFLICT(code) DO UPDATE SET days=excluded.days, max_uses=excluded.max_uses", code, days, limit, int(time.time()))
    await m.answer(f"✅ Promokod {code}: {days} kun, limit {limit or 'cheksiz'}.\nFoydalanuvchilar: /promo {code}")


@router.message(Command("refund"))
async def cmd_refund(m: Message, command: CommandObject):
    if m.from_user.id not in ADMIN_IDS:
        return
    p = await db.one("SELECT * FROM payments WHERE charge_id=?", (command.args or "").strip())
    if not p or p["refunded"]:
        return await m.answer("To'lov topilmadi yoki allaqachon qaytarilgan.")
    if p["currency"] != "XTR":
        return await m.answer("So'mdagi to'lovni Payme/Click kabinetidan qaytaring, keyin /grant bilan muddatni to'g'rilang.")
    try:
        await bot.refund_star_payment(user_id=p["user_id"], telegram_payment_charge_id=p["charge_id"])
    except Exception as e:
        logging.exception("refund xatosi")
        return await m.answer(f"Qaytarib bo'lmadi: {e}")
    s = await db.one("SELECT expires FROM subs WHERE user_id=?", p["user_id"])
    if s:
        await db.run("UPDATE subs SET expires=? WHERE user_id=?",
                     max(int(time.time()), s["expires"] - PLANS[p["plan"]][0] * 86400), p["user_id"])
    await db.run("UPDATE payments SET refunded=1 WHERE id=?", p["id"])
    await m.answer(f"✅ {p['amount']} ⭐ qaytarildi, obuna muddati kamaytirildi.")


# ---------------- tugash haqida eslatma ----------------
async def expiry_warnings():
    now = int(time.time())
    rows = await db.all("SELECT user_id, expires FROM subs WHERE expires>? AND expires<=? AND "
                        "EXISTS(SELECT 1 FROM classes WHERE teacher_id=subs.user_id)", now, now + 3 * 86400)
    for r in rows:
        key = f"warn:{r['user_id']}"
        if await db.meta_get(key) == str(r["expires"]):
            continue
        await db.meta_set(key, str(r["expires"]))
        try:
            await bot.send_message(r["user_id"], f"⏳ O'qituvchi tarifingiz {fdate(r['expires'])} da tugaydi. "
                                                 "Tugagach sinflaringiz saqlanadi, lekin vazifa berish va natijalarni "
                                                 "ko'rish to'xtaydi.", reply_markup=K([B("⭐ Uzaytirish", "m:prem")]))
        except Exception:
            pass
