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

from aiohttp import web

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import CommandStart, Command, CommandObject
from aiogram.types import (
    Message, WebAppInfo, FSInputFile,
    ReplyKeyboardMarkup, KeyboardButton,
    InlineKeyboardMarkup, InlineKeyboardButton,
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


# ---------------- BOT HANDLERLAR ----------------

def open_app_kb(bal: int, lang: str) -> ReplyKeyboardMarkup:
    """Ilovani ochadigan tugma — URL ichida DOIM yangi balans bo'ladi."""
    base = config.WEBAPP_URL
    sep = "&" if "?" in base else "?"
    app_url = f"{base}{sep}t={int(time.time())}&bal={bal}"
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(
            text=texts.t(lang, "open_app"),
            web_app=WebAppInfo(url=app_url),
        )]],
        resize_keyboard=True,
    )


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

    # Har safar noyob manzil (keshsiz) + balansni manzilga qo'shamiz
    kb = open_app_kb(bal, lang)

    # Asosiy xabar (Markdown)
    await msg.answer(
        texts.t(lang, "start") + f"\n\n💰 Balansingiz: {bal} so'm",
        reply_markup=kb,
    )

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

async def process_order(user_id: int, order: dict, price: int, lang: str, order_id: int):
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
        db.add_balance(user_id, price)  # pulni qaytarish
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


# ---------------- API ENDPOINTLAR ----------------

def _cors(resp: web.Response) -> web.Response:
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Methods"] = "POST, OPTIONS"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
    return resp


async def api_options(request):
    return _cors(web.Response())


async def api_me(request):
    data = await request.json()
    user = validate_init_data(data.get("initData", ""))
    if not user:
        return _cors(web.json_response({"ok": False, "error": "auth"}, status=401))
    uid = user["id"]
    db.ensure_user(uid, user.get("username", ""),
                   (user.get("first_name", "") + " " + user.get("last_name", "")).strip())
    u = db.get_user(uid)
    return _cors(web.json_response({
        "ok": True,
        "balance": u["balance"],
        "lang": u["lang"],
        "price_per_page": config.PRICE_PER_PAGE,
        "min_pages": config.MIN_PAGES,
        "max_pages": config.MAX_PAGES,
        "card": config.CARD_NUMBER,
        "card_owner": config.CARD_OWNER,
    }))


async def api_order(request):
    data = await request.json()
    user = validate_init_data(data.get("initData", ""))
    if not user:
        return _cors(web.json_response({"ok": False, "error": "auth"}, status=401))
    uid = user["id"]
    order = data.get("order", {})

    # Til xotirada ham saqlansin
    lang = order.get("language", "uz")

    try:
        pages = int(order.get("pages", 0))
    except Exception:
        pages = 0
    if pages < config.MIN_PAGES or pages > config.MAX_PAGES:
        return _cors(web.json_response({"ok": False, "error": "pages"}, status=400))

    price = pages * config.PRICE_PER_PAGE
    bal = db.get_balance(uid)
    if bal < price:
        return _cors(web.json_response(
            {"ok": False, "error": "balance", "price": price, "balance": bal}, status=402))

    if not db.deduct_balance(uid, price):
        return _cors(web.json_response(
            {"ok": False, "error": "balance", "price": price, "balance": bal}, status=402))

    order_id = db.create_order(uid, order, price)
    # Fon rejimida tayyorlash
    asyncio.create_task(process_order(uid, order, price, lang, order_id))
    return _cors(web.json_response({"ok": True, "price": price,
                                    "balance": db.get_balance(uid)}))


async def api_topup(request):
    data = await request.json()
    user = validate_init_data(data.get("initData", ""))
    if not user:
        return _cors(web.json_response({"ok": False, "error": "auth"}, status=401))
    uid = user["id"]
    try:
        amount = int(data.get("amount", 0))
    except Exception:
        amount = 0
    if amount < 1000:
        return _cors(web.json_response({"ok": False, "error": "amount"}, status=400))

    pay_id = db.create_payment(uid, amount)
    lang = (db.get_user(uid) or {}).get("lang", "uz")

    # Adminga tasdiq tugmasi bilan yuborish
    if config.ADMIN_ID:
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✅ Tasdiqlash", callback_data=f"pay:ok:{pay_id}"),
            InlineKeyboardButton(text="❌ Rad etish", callback_data=f"pay:no:{pay_id}"),
        ]])
        txt = (f"💳 To'ldirish so'rovi #{pay_id}\n"
               f"Foydalanuvchi: {user.get('first_name','')} "
               f"(@{user.get('username','—')})\n"
               f"ID: `{uid}`\n"
               f"Summa: *{amount} so'm*\n\n"
               f"Chekni kutib, tekshirib tasdiqlang.")
        try:
            await bot.send_message(config.ADMIN_ID, txt, reply_markup=kb)
        except Exception:
            pass

    # Foydalanuvchiga karta ma'lumoti
    info = texts.t(lang, "topup_info", card=config.CARD_NUMBER,
                   owner=config.CARD_OWNER, amount=amount)
    return _cors(web.json_response({"ok": True, "info": info, "payment_id": pay_id}))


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
    db.init()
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
    app.router.add_post("/api/me", api_me)
    app.router.add_post("/api/order", api_order)
    app.router.add_post("/api/topup", api_topup)
    app.router.add_route("OPTIONS", "/api/{tail:.*}", api_options)
    app.on_startup.append(on_startup)
    return app


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    web.run_app(build_app(), host="0.0.0.0", port=port)
