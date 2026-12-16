"""
main.py — aiogram bot + aiohttp API (bitta web xizmatda, webhook rejimi).

Ishlashi:
- /start -> Mini App ochadigan tugma
- Mini App (frontend) fetch orqali shu API ga murojaat qiladi:
    POST /api/me     -> balans, til, karta, narx
    POST /api/order  -> buyurtma: balansdan yechadi, faylni tayyorlab, chatga yuboradi
    POST /api/topup  -> to'ldirish so'rovi: adminga tasdiq tugmasi bilan yuboradi
- Admin "Tasdiqlash/Rad etish" tugmalari bilan to'lovni boshqaradi
- Telegram initData imzosi HMAC bilan tekshiriladi (xavfsizlik)
"""

import asyncio
import hashlib
import hmac
import json
import os
import tempfile
import time
import urllib.parse

# Bot username (Login Widget uchun) — ishga tushganda to'ldiriladi
BOT_USERNAME = ""

from aiohttp import web

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import CommandStart, Command, CommandObject
from aiogram.types import (
    Message, WebAppInfo, FSInputFile,
    ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove,
    InlineKeyboardMarkup, InlineKeyboardButton, LoginUrl,
    CallbackQuery,
)

import config
import db
import texts
import generator
import docmaker

# Token bo'lmasa ham import/test uchun to'xtab qolmasin (format bo'yicha vaqtinchalik)
_TOKEN = config.BOT_TOKEN or "0000000000:AAaaAAaaAAaaAAaaAAaaAAaaAAaaAAaa012"
bot = Bot(_TOKEN,
          default=DefaultBotProperties(parse_mode=ParseMode.MARKDOWN))
dp = Dispatcher()


# ---------------- TELEGRAM initData TEKSHIRISH ----------------

def _calc_hash(items, token: str) -> str:
    data_check = "\n".join(f"{k}={v}" for k, v in sorted(items, key=lambda x: x[0]))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    return hmac.new(secret, data_check.encode(), hashlib.sha256).hexdigest()


def validate_init_data(init_data: str):
    """Mini App dan kelgan initData imzosini tekshiradi. To'g'ri bo'lsa user dict qaytaradi."""
    if not init_data:
        print("AUTH: initData bo'sh")
        return None
    if not config.BOT_TOKEN:
        print("AUTH: BOT_TOKEN yo'q")
        return None
    try:
        parsed = dict(urllib.parse.parse_qsl(init_data, keep_blank_values=True))
    except Exception as e:
        print("AUTH: parse xato:", e)
        return None
    received = parsed.pop("hash", None)
    if not received:
        print("AUTH: hash yo'q, kalitlar:", list(parsed.keys()))
        return None

    token = config.BOT_TOKEN.strip()
    items_all = list(parsed.items())
    items_nosig = [(k, v) for k, v in parsed.items() if k != "signature"]
    ok = (hmac.compare_digest(_calc_hash(items_all, token), received)
          or hmac.compare_digest(_calc_hash(items_nosig, token), received))

    if not ok:
        print(f"AUTH FAIL: initData_len={len(init_data)} token_len={len(token)} "
              f"keys={sorted(parsed.keys())} recv={received[:10]} "
              f"calc_all={_calc_hash(items_all, token)[:10]}")
        return None

    print("AUTH OK")
    try:
        return json.loads(parsed.get("user", "{}"))
    except Exception:
        return {}


# ---------------- TELEGRAM LOGIN WIDGET (brauzer uchun) ----------------

def validate_login_widget(d: dict):
    """telegram.org Login Widget ma'lumotini tekshiradi (initData'dan boshqa algoritm)."""
    if not config.BOT_TOKEN or not isinstance(d, dict):
        return None
    recv = d.get("hash")
    if not recv:
        return None
    pairs = [f"{k}={d[k]}" for k in sorted(d) if k != "hash" and d[k] is not None]
    data_check = "\n".join(pairs)
    secret = hashlib.sha256(config.BOT_TOKEN.strip().encode()).digest()
    calc = hmac.new(secret, data_check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calc, str(recv)):
        return None
    try:
        return {
            "id": int(d["id"]),
            "username": d.get("username", "") or "",
            "first_name": d.get("first_name", "") or "",
            "last_name": d.get("last_name", "") or "",
        }
    except Exception:
        return None


# ---------------- SESSIYA (imzolangan cookie) ----------------

SESSION_DAYS = 30


def make_session(uid: int) -> str:
    exp = int(time.time()) + SESSION_DAYS * 24 * 3600
    payload = f"{uid}.{exp}"
    sig = hmac.new(config.SESSION_SECRET.encode(), payload.encode(),
                   hashlib.sha256).hexdigest()[:32]
    return f"{payload}.{sig}"


def read_session(request):
    tok = request.cookies.get("sid", "")
    try:
        uid_s, exp_s, sig = tok.split(".")
        payload = f"{uid_s}.{exp_s}"
        good = hmac.new(config.SESSION_SECRET.encode(), payload.encode(),
                        hashlib.sha256).hexdigest()[:32]
        if not hmac.compare_digest(sig, good):
            return None
        if int(exp_s) < int(time.time()):
            return None
        return int(uid_s)
    except Exception:
        return None


def _set_session_cookie(resp, uid: int):
    # SameSite=None + Secure: brauzerда ham, Telegram ichidagi oynada ham ishlaydi
    resp.set_cookie("sid", make_session(uid), max_age=SESSION_DAYS * 24 * 3600,
                    httponly=True, secure=True, samesite="None", path="/")


# ---------------- BOT HANDLERLAR ----------------

def site_base() -> str:
    return (config.BASE_URL or config.WEBAPP_URL or "").rstrip("/")


def open_app_kb(bal: int = 0, lang: str = "uz") -> InlineKeyboardMarkup:
    """Saytga kirish tugmasi — Telegram Login URL: sayt allaqachon kirilgan holda ochiladi."""
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
        text="🌐 Saytga kirish",
        login_url=LoginUrl(url=f"{site_base()}/auth/telegram", request_write_access=True),
    )]])


@dp.message(CommandStart())
async def cmd_start(msg: Message, command: CommandObject):
    uid = msg.from_user.id
    is_new = db.ensure_user(uid, msg.from_user.username or "",
                            msg.from_user.full_name or "")

    # Referal: /start ref<id> -> taklif qilgan odamga bonus
    args = (command.args or "").strip()
    if is_new and args.startswith("ref"):
        try:
            ref_id = int(args[3:])
        except ValueError:
            ref_id = 0
        if ref_id and ref_id != uid and db.get_user(ref_id):
            if db.set_referrer(uid, ref_id):
                db.add_balance(ref_id, config.REFERRAL_BONUS)
                try:
                    await bot.send_message(
                        ref_id,
                        f"🎉 Yangi do'st qo'shildi!\n"
                        f"+{config.REFERRAL_BONUS} so'm balansingizga qo'shildi.\n"
                        f"Balansingiz: {db.get_balance(ref_id)} so'm")
                except Exception:
                    pass

    lang = (db.get_user(uid) or {}).get("lang", "uz")
    bal = db.get_balance(uid)

    # Asosiy xabar — eski Mini App tugmasini olib tashlaymiz
    gift = ""
    if config.FREE_FIRST_PAGES > 0 and db.free_available(uid):
        gift = f"\n🎁 Birinchi ishingiz {config.FREE_FIRST_PAGES} betgacha *BEPUL*!"
    await msg.answer(
        texts.t(lang, "start") + f"\n\n💰 Balansingiz: {bal} so'm" + gift,
        reply_markup=ReplyKeyboardRemove(),
    )

    # Saytga kirish tugmasi (bossa — sayt kirilgan holda ochiladi)
    try:
        await msg.answer(
            "👇 Saytga kirish uchun tugmani bosing:\n"
            f"{site_base()}",
            reply_markup=open_app_kb(bal, lang),
            parse_mode=None,
        )
    except Exception as e:
        print("start button xato:", e)

    # Referal havola - ALOHIDA, oddiy matn (link ichidagi _ Markdown'ni buzmasligi uchun)
    try:
        me = await bot.get_me()
        ref_link = f"https://t.me/{me.username}?start=ref{uid}"
        await msg.answer(
            f"👥 Do'st taklif qiling — har bir do'st uchun "
            f"{config.REFERRAL_BONUS} so'm bonus!\n"
            f"Sizning havolangiz:\n{ref_link}",
            parse_mode=None,
        )
    except Exception:
        pass


# Ilovadan kelgan ma'lumot (sendData) -> login tekshiruvi kerak emas, doim ishlaydi
@dp.message(F.web_app_data)
async def on_web_app_data(msg: Message):
    uid = msg.from_user.id
    db.ensure_user(uid, msg.from_user.username or "", msg.from_user.full_name or "")
    lang = (db.get_user(uid) or {}).get("lang", "uz")
    try:
        data = json.loads(msg.web_app_data.data)
    except Exception:
        return
    action = data.get("action")

    if action == "topup":
        try:
            amount = int(data.get("amount", 0))
        except Exception:
            amount = 0
        if amount < 1000:
            await msg.answer("Kamida 1000 so'm.")
            return
        pay_id = db.create_payment(uid, amount)
        if config.ADMIN_ID:
            akb = InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text="✅ Tasdiqlash", callback_data=f"pay:ok:{pay_id}"),
                InlineKeyboardButton(text="❌ Rad etish", callback_data=f"pay:no:{pay_id}"),
            ]])
            txt = (f"💳 To'ldirish so'rovi #{pay_id}\n"
                   f"Foydalanuvchi: {msg.from_user.full_name} "
                   f"(@{msg.from_user.username or '—'})\n"
                   f"ID: `{uid}`\nSumma: *{amount} so'm*")
            try:
                await bot.send_message(config.ADMIN_ID, txt, reply_markup=akb)
            except Exception:
                pass
        info = texts.t(lang, "topup_info", card=config.CARD_NUMBER,
                       owner=config.CARD_OWNER, amount=amount)
        await msg.answer(info)
        return

    if action == "order":
        order = {
            "type": data.get("type"),
            "subject": data.get("subject", ""),
            "topic": data.get("topic", ""),
            "student_name": data.get("student_name", ""),
            "language": data.get("language", "uz"),
            "extra": data.get("extra", ""),
            "images": bool(data.get("images")),
        }
        try:
            pages = int(data.get("pages", 0))
        except Exception:
            pages = 0
        if pages < config.MIN_PAGES or pages > config.MAX_PAGES:
            await msg.answer("Bet soni noto'g'ri.")
            return
        order["pages"] = pages
        if not order["topic"]:
            await msg.answer("Mavzu kiritilmagan.")
            return
        price = pages * config.PRICE_PER_PAGE
        bal = db.get_balance(uid)
        if bal < price:
            await msg.answer(texts.t(lang, "insufficient", price=price, balance=bal))
            return
        if not db.deduct_balance(uid, price):
            await msg.answer(texts.t(lang, "insufficient", price=price, balance=bal))
            return
        order_id = db.create_order(uid, order, price)
        asyncio.create_task(process_order(uid, order, price, lang, order_id))
        return


@dp.message(Command("balance"))
async def cmd_balance(msg: Message):
    lang = (db.get_user(msg.from_user.id) or {}).get("lang", "uz")
    await msg.answer(texts.t(lang, "balance", balance=db.get_balance(msg.from_user.id)))


@dp.message(Command("admin"))
async def cmd_admin(msg: Message):
    if msg.from_user.id != config.ADMIN_ID:
        return
    s = db.stats()
    await msg.answer(f"📊 *Admin panel*\n\n"
                     f"👥 Foydalanuvchilar: {s['users']}\n"
                     f"📄 Buyurtmalar: {s['orders']}\n"
                     f"💵 Umumiy tushum: {s['income']} so'm")


# Chek rasmi -> adminga uzatish (foydalanuvchi to'lov qilgach chek yuboradi)
@dp.message(F.photo)
async def on_receipt(msg: Message):
    if config.ADMIN_ID:
        cap = (f"🧾 Chek keldi\n"
               f"Foydalanuvchi: {msg.from_user.full_name} "
               f"(@{msg.from_user.username or '—'})\n"
               f"ID: `{msg.from_user.id}`")
        try:
            await bot.send_photo(config.ADMIN_ID, msg.photo[-1].file_id, caption=cap)
        except Exception:
            pass
    lang = (db.get_user(msg.from_user.id) or {}).get("lang", "uz")
    await msg.answer(texts.t(lang, "topup_sent"))


# Admin tasdiq / rad
@dp.callback_query(F.data.startswith("pay:"))
async def on_pay_decision(cb: CallbackQuery):
    if cb.from_user.id != config.ADMIN_ID:
        await cb.answer("Faqat admin uchun", show_alert=True)
        return
    _, action, pay_id = cb.data.split(":")
    pay = db.get_payment(int(pay_id))
    if not pay or pay["status"] != "pending":
        await cb.answer("Allaqachon ko'rib chiqilgan yoki topilmadi", show_alert=True)
        return

    user_id = pay["user_id"]
    amount = pay["amount"]
    lang = (db.get_user(user_id) or {}).get("lang", "uz")

    if action == "ok":
        db.add_balance(user_id, amount)
        db.set_payment_status(int(pay_id), "approved")
        bal = db.get_balance(user_id)
        try:
            await bot.send_message(user_id, texts.t(lang, "topup_approved",
                                                    amount=amount, balance=bal),
                                   reply_markup=open_app_kb(bal, lang))
        except Exception:
            pass
        await cb.message.edit_text(cb.message.text + f"\n\n✅ TASDIQLANDI (+{amount})")
    else:
        db.set_payment_status(int(pay_id), "rejected")
        try:
            await bot.send_message(user_id, texts.t(lang, "topup_rejected"))
        except Exception:
            pass
        await cb.message.edit_text(cb.message.text + "\n\n❌ RAD ETILDI")
    await cb.answer()


# ---------------- BUYURTMANI TAYYORLASH (fon rejimida) ----------------

async def process_order(user_id: int, order: dict, price: int, lang: str, order_id: int,
                        used_free: bool = False):
    loop = asyncio.get_running_loop()
    try:
        await bot.send_message(user_id, texts.t(lang, "order_received"))
        content = await loop.run_in_executor(None, generator.generate, order)

        is_slide = order.get("type") in ("slayd", "canva")
        suffix = ".pptx" if is_slide else ".docx"
        fd, out_path = tempfile.mkstemp(suffix=suffix)
        os.close(fd)

        if is_slide:
            await loop.run_in_executor(
                None, docmaker.build_pptx, order, content, out_path, config.ORG_NAME)
        else:
            await loop.run_in_executor(
                None, docmaker.build_docx, order, content, out_path,
                config.ORG_NAME, config.CARD_OWNER)

        safe_topic = "".join(c for c in order.get("topic", "ish")
                             if c.isalnum() or c in " _-")[:40].strip() or "ish"
        fname = f"{safe_topic}{suffix}"

        # Faylni bazaga saqlaymiz (saytdan yuklab olish / Fayllarim uchun)
        mime = ("application/vnd.openxmlformats-officedocument.presentationml.presentation"
                if is_slide else
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
        try:
            with open(out_path, "rb") as f:
                blob = f.read()
            db.save_order_file(order_id, fname, mime, blob)
        except Exception as se:
            print("FILE SAVE ERROR:", se)

        await bot.send_message(user_id, texts.t(lang, "order_ready"))
        await bot.send_document(user_id, FSInputFile(out_path, filename=fname))
        db.set_order_status(order_id, "done")
        try:
            os.remove(out_path)
        except Exception:
            pass
        # Yangi balans + yangilangan tugma
        bal_now = db.get_balance(user_id)
        await bot.send_message(
            user_id, f"💰 Yangi balansingiz: {bal_now} so'm",
            reply_markup=open_app_kb(bal_now, lang))
    except Exception as e:
        if price > 0:
            db.add_balance(user_id, price)  # pulni qaytarish
        if used_free:
            db.reset_free(user_id)          # bepul imkoniyatni qaytarish
        db.set_order_status(order_id, "error")
        bal_now = db.get_balance(user_id)
        try:
            await bot.send_message(
                user_id,
                texts.t(lang, "order_error") + f"\n💰 Balansingiz: {bal_now} so'm",
                reply_markup=open_app_kb(bal_now, lang))
        except Exception:
            pass
        print("ORDER ERROR:", e)


# ---------------- API ENDPOINTLAR (sessiya asosida) ----------------

def _me_payload(u: dict) -> dict:
    return {
        "id": u["user_id"],
        "name": u.get("full_name", "") or "",
        "balance": int(u["balance"]),
        "lang": u.get("lang", "uz"),
        "price_per_page": config.PRICE_PER_PAGE,
        "min_pages": config.MIN_PAGES,
        "max_pages": config.MAX_PAGES,
        "card": config.CARD_NUMBER,
        "card_owner": config.CARD_OWNER,
        "free_pages": config.FREE_FIRST_PAGES if db.free_available(u["user_id"]) else 0,
    }


async def api_pubconfig(request):
    """Login sahifasi uchun ochiq sozlamalar (maxfiy emas)."""
    return web.json_response({
        "bot_username": BOT_USERNAME or config.BOT_USERNAME or "",
        "price_per_page": config.PRICE_PER_PAGE,
        "min_pages": config.MIN_PAGES,
        "max_pages": config.MAX_PAGES,
    })


async def api_login(request):
    """Kirish: Telegram Login Widget (brauzer) yoki Mini App initData (Telegram ichida)."""
    try:
        data = await request.json()
    except Exception:
        data = {}
    user = None
    if data.get("initData"):
        user = validate_init_data(data["initData"])
    elif data.get("tg"):
        user = validate_login_widget(data["tg"])
    if not user or not user.get("id"):
        return web.json_response({"ok": False, "error": "auth"}, status=401)
    uid = int(user["id"])
    db.ensure_user(uid, user.get("username", "") or "",
                   ((user.get("first_name", "") or "") + " " +
                    (user.get("last_name", "") or "")).strip())
    u = db.get_user(uid)
    resp = web.json_response({"ok": True, "user": _me_payload(u)})
    _set_session_cookie(resp, uid)
    return resp


async def auth_telegram(request):
    """Botdagi 'Saytga kirish' (Login URL) tugmasi shu yerga keladi — tekshirib, kirgizadi."""
    data = dict(request.query)
    user = validate_login_widget(data)
    resp = web.Response(status=302, headers={"Location": "/"})
    if user and user.get("id"):
        uid = int(user["id"])
        db.ensure_user(uid, user.get("username", "") or "",
                       ((user.get("first_name", "") or "") + " " +
                        (user.get("last_name", "") or "")).strip())
        _set_session_cookie(resp, uid)
    else:
        print("AUTH URL: tekshiruvdan o'tmadi")
    return resp


async def api_logout(request):
    resp = web.json_response({"ok": True})
    resp.del_cookie("sid", path="/")
    return resp


async def api_me(request):
    uid = read_session(request)
    u = db.get_user(uid) if uid else None
    if not u:
        return web.json_response({"ok": False, "error": "auth"}, status=401)
    return web.json_response({"ok": True, "user": _me_payload(u)})


async def api_order(request):
    uid = read_session(request)
    if not uid or not db.get_user(uid):
        return web.json_response({"ok": False, "error": "auth"}, status=401)
    try:
        data = await request.json()
    except Exception:
        data = {}
    src = data.get("order", data)
    order = {
        "type": src.get("type"),
        "subject": src.get("subject", ""),
        "topic": (src.get("topic", "") or "").strip(),
        "student_name": src.get("student_name", ""),
        "language": src.get("language", "uz"),
        "extra": src.get("extra", ""),
        "images": bool(src.get("images")),
    }
    lang = order["language"]
    try:
        pages = int(src.get("pages", 0))
    except Exception:
        pages = 0
    if pages < config.MIN_PAGES or pages > config.MAX_PAGES:
        return web.json_response({"ok": False, "error": "pages"}, status=400)
    order["pages"] = pages
    if not order["topic"]:
        return web.json_response({"ok": False, "error": "topic"}, status=400)

    # Birinchi ish bepul (FREE_FIRST_PAGES betgacha) — atomik band qilamiz
    used_free = False
    free_pages = 0
    if config.FREE_FIRST_PAGES > 0 and db.free_available(uid) and db.claim_free(uid):
        used_free = True
        free_pages = config.FREE_FIRST_PAGES

    price = max(0, pages - free_pages) * config.PRICE_PER_PAGE
    bal = db.get_balance(uid)
    if price > 0 and (bal < price or not db.deduct_balance(uid, price)):
        if used_free:
            db.reset_free(uid)
        return web.json_response(
            {"ok": False, "error": "balance", "price": price, "balance": bal}, status=402)

    order_id = db.create_order(uid, order, price)
    asyncio.create_task(process_order(uid, order, price, lang, order_id, used_free))
    return web.json_response({"ok": True, "order_id": order_id, "price": price,
                              "free_used": used_free,
                              "balance": db.get_balance(uid)})


async def api_topup(request):
    uid = read_session(request)
    if not uid or not db.get_user(uid):
        return web.json_response({"ok": False, "error": "auth"}, status=401)
    try:
        data = await request.json()
    except Exception:
        data = {}
    try:
        amount = int(data.get("amount", 0))
    except Exception:
        amount = 0
    if amount < 1000:
        return web.json_response({"ok": False, "error": "amount"}, status=400)

    pay_id = db.create_payment(uid, amount)
    u = db.get_user(uid)
    lang = (u or {}).get("lang", "uz")

    if config.ADMIN_ID:
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✅ Tasdiqlash", callback_data=f"pay:ok:{pay_id}"),
            InlineKeyboardButton(text="❌ Rad etish", callback_data=f"pay:no:{pay_id}"),
        ]])
        txt = (f"💳 To'ldirish so'rovi #{pay_id}\n"
               f"Foydalanuvchi: {(u or {}).get('full_name','')}\n"
               f"ID: `{uid}`\n"
               f"Summa: *{amount} so'm*\n\n"
               f"Chekni kutib, tekshirib tasdiqlang.")
        try:
            await bot.send_message(config.ADMIN_ID, txt, reply_markup=kb)
        except Exception:
            pass

    info = texts.t(lang, "topup_info", card=config.CARD_NUMBER,
                   owner=config.CARD_OWNER, amount=amount)
    return web.json_response({"ok": True, "info": info, "payment_id": pay_id})


async def api_files(request):
    uid = read_session(request)
    if not uid:
        return web.json_response({"ok": False, "error": "auth"}, status=401)
    files = db.list_user_files(uid)
    return web.json_response({"ok": True, "files": [
        {"id": f["id"], "type": f.get("type"), "topic": f.get("topic"),
         "fname": f.get("fname"), "created": f.get("created")}
        for f in files]})


async def download_file(request):
    uid = read_session(request)
    if not uid:
        return web.Response(status=401, text="Kirish kerak")
    try:
        oid = int(request.match_info["order_id"])
    except Exception:
        return web.Response(status=400)
    res = db.get_order_file(oid, uid)
    if not res:
        return web.Response(status=404, text="Fayl topilmadi")
    fname, mime, blob = res
    disp = "attachment; filename*=UTF-8''" + urllib.parse.quote(fname or "fayl")
    return web.Response(body=blob, headers={
        "Content-Type": mime,
        "Content-Disposition": disp,
        "Cache-Control": "no-store",
    })


async def health(request):
    return web.Response(text="Talaba bot ishlayapti ✅")


# ---------------- MINI APP (frontend) shu serverdan ----------------
import pathlib
FRONTEND_DIR = pathlib.Path(__file__).resolve().parent


def _nocache(resp: web.Response) -> web.Response:
    resp.headers["Cache-Control"] = "no-store, max-age=0"
    return resp


async def serve_index(request):
    return _nocache(web.FileResponse(FRONTEND_DIR / "index.html"))


async def serve_css(request):
    return _nocache(web.FileResponse(FRONTEND_DIR / "style.css"))


async def serve_js(request):
    return _nocache(web.FileResponse(FRONTEND_DIR / "app.js"))


# ---------------- WEBHOOK & ISHGA TUSHIRISH ----------------

async def handle_webhook(request):
    if request.match_info.get("secret") != config.WEBHOOK_SECRET:
        return web.Response(status=403)
    update = await request.json()
    from aiogram.types import Update
    await dp.feed_update(bot, Update(**update))
    return web.Response()


async def on_startup(app):
    global BOT_USERNAME
    db.init()
    # Bot username (Login Widget uchun)
    if not BOT_USERNAME:
        try:
            me = await bot.get_me()
            BOT_USERNAME = me.username or ""
            print("Bot username:", BOT_USERNAME)
        except Exception as e:
            print("getMe xato:", e)
    if config.BASE_URL:
        url = f"{config.BASE_URL}/webhook/{config.WEBHOOK_SECRET}"
        await bot.set_webhook(url, drop_pending_updates=True)
        print("Webhook o'rnatildi:", url)
    else:
        print("BASE_URL yo'q — webhook o'rnatilmadi (sinov rejimi)")


def build_app():
    app = web.Application()
    # Mini App frontend shu serverdan (GitHub Pages kerak emas)
    app.router.add_get("/", serve_index)
    app.router.add_get("/style.css", serve_css)
    app.router.add_get("/app.js", serve_js)
    app.router.add_get("/healthz", health)
    app.router.add_post("/webhook/{secret}", handle_webhook)
    # Sayt API
    app.router.add_get("/api/pubconfig", api_pubconfig)
    app.router.add_post("/api/login", api_login)
    app.router.add_get("/auth/telegram", auth_telegram)
    app.router.add_post("/api/logout", api_logout)
    app.router.add_get("/api/me", api_me)
    app.router.add_post("/api/order", api_order)
    app.router.add_post("/api/topup", api_topup)
    app.router.add_get("/api/files", api_files)
    app.router.add_get("/download/{order_id}", download_file)
    app.on_startup.append(on_startup)
    return app


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    web.run_app(build_app(), host="0.0.0.0", port=port)
