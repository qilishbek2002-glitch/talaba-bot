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

# Token bo'lmasa ham import/test uchun to'xtab qolmasin.
# Soxta tokenni kodga matn qilib YOZMAYMIZ: GitHub uni "ochiq qolgan token" deb ogohlantiradi.
_TOKEN = config.BOT_TOKEN or ("1" * 10 + ":" + "x" * 35)
bot = Bot(_TOKEN,
          default=DefaultBotProperties(parse_mode=ParseMode.MARKDOWN))
dp = Dispatcher()

# Fon vazifalarini xotirada ushlab turamiz (aks holda Python ularni o'chirib yuborishi mumkin)
_bg_tasks = set()


def spawn(coro):
    task = asyncio.create_task(coro)
    _bg_tasks.add(task)
    task.add_done_callback(_bg_tasks.discard)
    return task


def menu_kb(uid: int, lang: str) -> ReplyKeyboardMarkup:
    """Ilova tugmasi. Balans manzilga yoziladi, shuning uchun balans o'zgarganda
    tugmani YANGILAB yuboramiz (aks holda ilova eski balansni ko'rsatadi)."""
    bal = db.get_balance(uid)
    base = config.WEBAPP_URL
    sep = "&" if "?" in base else "?"
    app_url = f"{base}{sep}t={int(time.time())}&bal={bal}"
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=texts.t(lang, "open_app"),
                                  web_app=WebAppInfo(url=app_url))]],
        resize_keyboard=True,
    )


async def notify_admin(text: str, **kw):
    """Adminga oddiy matn (Markdown emas: ism yoki @username dagi _ belgisi xabarni buzmasin)."""
    if not config.ADMIN_ID:
        return
    try:
        await bot.send_message(config.ADMIN_ID, text, parse_mode=None, **kw)
    except Exception as e:
        print("ADMIN NOTIFY ERROR:", e)


def pay_kb(pay_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Tasdiqlash", callback_data=f"pay:ok:{pay_id}"),
        InlineKeyboardButton(text="❌ Rad etish", callback_data=f"pay:no:{pay_id}"),
    ]])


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
        # Bonus DARHOL berilmaydi: soxta akkauntlar bilan bepul pul yig'ib bo'lmasin.
        # Do'st birinchi marta balansini to'ldirganda beriladi (on_pay_decision).
        if ref_id and ref_id != uid and db.get_user(ref_id):
            if db.set_referrer(uid, ref_id):
                try:
                    await bot.send_message(
                        ref_id,
                        f"🎉 Yangi do'st qo'shildi!\n"
                        f"U birinchi marta balansini to'ldirganda sizga "
                        f"+{config.REFERRAL_BONUS} so'm bonus beriladi.",
                        parse_mode=None)
                except Exception:
                    pass

    lang = (db.get_user(uid) or {}).get("lang", "uz")
    bal = db.get_balance(uid)

    # Asosiy xabar (Markdown)
    await msg.answer(
        texts.t(lang, "start") + f"\n\n💰 Balansingiz: {bal} so'm",
        reply_markup=menu_kb(uid, lang),
    )

    # Referal havola - ALOHIDA, oddiy matn (link ichidagi _ Markdown'ni buzmasligi uchun)
    try:
        me = await bot.get_me()
        ref_link = f"https://t.me/{me.username}?start=ref{uid}"
        await msg.answer(
            f"👥 Do'st taklif qiling — har bir do'st uchun "
            f"{config.REFERRAL_BONUS} so'm bonus!\n"
            f"(do'stingiz birinchi marta to'lov qilganda)\n"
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
        if amount > 2_000_000:
            await msg.answer("Eng ko'pi 2 000 000 so'm.")
            return
        pay_id = db.create_payment(uid, amount)
        await notify_admin(
            f"💳 To'ldirish so'rovi #{pay_id}\n"
            f"Foydalanuvchi: {msg.from_user.full_name} "
            f"(@{msg.from_user.username or '—'})\n"
            f"ID: {uid}\nSumma: {amount} so'm\n\n"
            f"Chek rasmi kelgach, shu raqamli so'rov bilan birga keladi.")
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
        max_pages = config.MAX_SLIDES if order["type"] in ("slayd", "canva") else config.MAX_PAGES
        if pages < config.MIN_PAGES or pages > max_pages:
            await msg.answer(f"Bet soni {config.MIN_PAGES}–{max_pages} oralig'ida bo'lsin.")
            return
        order["pages"] = pages
        if not order["topic"]:
            await msg.answer("Mavzu kiritilmagan.")
            return
        price = pages * config.PRICE_PER_PAGE
        if not db.deduct_balance(uid, price):
            await msg.answer(texts.t(lang, "insufficient", price=price,
                                     balance=db.get_balance(uid)))
            return
        order_id = db.create_order(uid, order, price)
        spawn(process_order(uid, order, price, lang, order_id))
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
    pend = db.pending_payments(10)
    lines = [f"#{p['id']}: {p['amount']} so'm, ID {p['user_id']}" for p in pend]
    await msg.answer(f"📊 Admin panel\n\n"
                     f"👥 Foydalanuvchilar: {s['users']}\n"
                     f"📄 Buyurtmalar: {s['orders']}\n"
                     f"💵 Umumiy tushum: {s['income']} so'm\n\n"
                     f"⏳ Kutilayotgan to'lovlar: {len(pend)}\n" + "\n".join(lines),
                     parse_mode=None)


# Chek rasmi -> adminga uzatish (foydalanuvchi to'lov qilgach chek yuboradi)
@dp.message(F.photo)
async def on_receipt(msg: Message):
    uid = msg.from_user.id
    lang = (db.get_user(uid) or {}).get("lang", "uz")
    pay = db.last_pending_payment(uid)
    if not pay:
        await msg.answer("Avval ilovada “+ To'ldirish” tugmasini bosib, summani yuboring. "
                         "Keyin chek rasmini shu yerga yuboring.", parse_mode=None)
        return
    if config.ADMIN_ID:
        # Chek rasmi to'lov raqami va tugmalar bilan BIRGA keladi —
        # admin qaysi chek qaysi so'rovga tegishli ekanini adashtirmaydi
        cap = (f"🧾 Chek: so'rov #{pay['id']}\n"
               f"Summa: {pay['amount']} so'm\n"
               f"Foydalanuvchi: {msg.from_user.full_name} "
               f"(@{msg.from_user.username or '—'})\n"
               f"ID: {uid}\n\n"
               f"Kartaga shu summa kelganini tekshirib, keyin tasdiqlang.")
        try:
            await bot.send_photo(config.ADMIN_ID, msg.photo[-1].file_id, caption=cap,
                                 parse_mode=None, reply_markup=pay_kb(pay["id"]))
        except Exception as e:
            print("RECEIPT FORWARD ERROR:", e)
    await msg.answer(texts.t(lang, "topup_sent"))


# Admin tasdiq / rad
@dp.callback_query(F.data.startswith("pay:"))
async def on_pay_decision(cb: CallbackQuery):
    if cb.from_user.id != config.ADMIN_ID:
        await cb.answer("Faqat admin uchun", show_alert=True)
        return
    _, action, pay_id = cb.data.split(":")
    # Bitta so'rovda: faqat "kutilayotgan" to'lov o'zgaradi -> ikki marta bosilsa ham
    # pul ikki marta qo'shilmaydi
    pay = db.decide_payment(int(pay_id), approve=(action == "ok"))
    if not pay:
        await cb.answer("Allaqachon ko'rib chiqilgan yoki topilmadi", show_alert=True)
        return
    await cb.answer()

    user_id = pay["user_id"]
    amount = pay["amount"]
    lang = (db.get_user(user_id) or {}).get("lang", "uz")

    if action == "ok":
        mark = f"\n\n✅ TASDIQLANDI (+{amount})"
        try:
            await bot.send_message(user_id, texts.t(lang, "topup_approved", amount=amount,
                                                    balance=db.get_balance(user_id)),
                                   reply_markup=menu_kb(user_id, lang))
        except Exception:
            pass
        # Referal bonusi: do'st birinchi marta to'laganda
        ref_id = db.claim_referral_bonus(user_id, config.REFERRAL_BONUS)
        if ref_id:
            ref_lang = (db.get_user(ref_id) or {}).get("lang", "uz")
            try:
                await bot.send_message(
                    ref_id, f"🎉 Do'stingiz to'lov qildi! +{config.REFERRAL_BONUS} so'm bonus.\n"
                            f"Balansingiz: {db.get_balance(ref_id)} so'm",
                    parse_mode=None, reply_markup=menu_kb(ref_id, ref_lang))
            except Exception:
                pass
    else:
        mark = "\n\n❌ RAD ETILDI"
        try:
            await bot.send_message(user_id, texts.t(lang, "topup_rejected"))
        except Exception:
            pass

    try:
        if cb.message.photo:
            await cb.message.edit_caption(caption=(cb.message.caption or "") + mark,
                                          parse_mode=None)
        else:
            await cb.message.edit_text((cb.message.text or "") + mark, parse_mode=None)
    except Exception as e:
        print("EDIT ADMIN MSG ERROR:", e)


# ---------------- BUYURTMANI TAYYORLASH (fon rejimida) ----------------

def _make_file(order: dict, out_path: str) -> None:
    """Sekin ish (AI + fayl yasash) — alohida oqimda bajariladi."""
    content = generator.generate(order)
    try:
        if order.get("type") in ("slayd", "canva"):
            docmaker.build_pptx(order, content, out_path, config.ORG_NAME)
        else:
            docmaker.build_docx(order, content, out_path, config.ORG_NAME, config.CITY)
    finally:
        # Slayd rasmlari vaqtinchalik fayllar — diskni to'ldirmasin
        for sl in content.get("slides", []) or []:
            if sl.get("image_path"):
                try:
                    os.remove(sl["image_path"])
                except Exception:
                    pass


async def process_order(user_id: int, order: dict, price: int, lang: str, order_id: int):
    loop = asyncio.get_running_loop()
    is_slide = order.get("type") in ("slayd", "canva")
    suffix = ".pptx" if is_slide else ".docx"
    fd, out_path = tempfile.mkstemp(suffix=suffix)
    os.close(fd)
    try:
        db.set_order_status(order_id, "processing")
        await bot.send_message(user_id, texts.t(lang, "order_received"))
        # Cheksiz kutib qolmaslik uchun vaqt chegarasi
        await asyncio.wait_for(loop.run_in_executor(None, _make_file, order, out_path),
                               timeout=config.GEN_TIMEOUT)

        safe_topic = "".join(c for c in order.get("topic", "ish")
                             if c.isalnum() or c in " _-")[:40].strip() or "ish"
        fname = f"{safe_topic}{suffix}"

        await bot.send_message(user_id, texts.t(lang, "order_ready"))
        await bot.send_document(user_id, FSInputFile(out_path, filename=fname))
        db.set_order_status(order_id, "done")
        await bot.send_message(user_id, f"💰 Yangi balansingiz: {db.get_balance(user_id)} so'm",
                               reply_markup=menu_kb(user_id, lang))
    except Exception as e:
        refunded = db.fail_order(order_id)  # pul faqat bir marta qaytadi
        print(f"ORDER ERROR #{order_id}:", repr(e))
        if refunded:
            try:
                await bot.send_message(
                    user_id,
                    texts.t(lang, "order_error") + f"\n💰 Balansingiz: {db.get_balance(user_id)} so'm",
                    reply_markup=menu_kb(user_id, lang))
            except Exception:
                pass
        await notify_admin(f"⚠️ Buyurtma #{order_id} xato bilan tugadi "
                           f"({order.get('type')}, {order.get('pages')} bet). "
                           f"Pul qaytarildi: {'ha' if refunded else 'yo‘q'}.\n"
                           f"Xato: {type(e).__name__}: {str(e)[:300]}")
    finally:
        try:
            os.remove(out_path)
        except Exception:
            pass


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
    max_pages = config.MAX_SLIDES if order.get("type") in ("slayd", "canva") else config.MAX_PAGES
    if pages < config.MIN_PAGES or pages > max_pages or not order.get("topic"):
        return _cors(web.json_response({"ok": False, "error": "pages"}, status=400))
    order["pages"] = pages

    price = pages * config.PRICE_PER_PAGE
    bal = db.get_balance(uid)
    if not db.deduct_balance(uid, price):
        return _cors(web.json_response(
            {"ok": False, "error": "balance", "price": price, "balance": bal}, status=402))

    order_id = db.create_order(uid, order, price)
    # Fon rejimida tayyorlash
    spawn(process_order(uid, order, price, lang, order_id))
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
    if amount < 1000 or amount > 2_000_000:
        return _cors(web.json_response({"ok": False, "error": "amount"}, status=400))

    pay_id = db.create_payment(uid, amount)
    lang = (db.get_user(uid) or {}).get("lang", "uz")

    await notify_admin(f"💳 To'ldirish so'rovi #{pay_id}\n"
                       f"Foydalanuvchi: {user.get('first_name','')} "
                       f"(@{user.get('username','—')})\n"
                       f"ID: {uid}\nSumma: {amount} so'm\n\n"
                       f"Chek rasmi kelgach, tugmalar bilan birga keladi.")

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
    # Telegram har so'rovda maxfiy so'zni sarlavhada yuboradi. Usiz kelgan so'rov soxta:
    # aks holda har kim "admin tasdiqladi" degan soxta xabar yuborib balans qo'sha oladi.
    got = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not config.WEBHOOK_SECRET or not hmac.compare_digest(got, config.WEBHOOK_SECRET):
        return web.Response(status=403)
    from aiogram.types import Update
    update = Update.model_validate(await request.json(), context={"bot": bot})
    # Telegramga darhol javob qaytaramiz, xabarni fonda ishlaymiz
    spawn(dp.feed_update(bot, update))
    return web.Response()


async def stale_orders_loop():
    """Har 5 daqiqada: server qayta ishga tushgani sabab osilib qolgan buyurtmalar
    pulini qaytaradi va foydalanuvchiga xabar beradi."""
    while True:
        try:
            for r in db.refund_stale_orders(config.GEN_TIMEOUT + 300):
                lang = (db.get_user(r["user_id"]) or {}).get("lang", "uz")
                try:
                    await bot.send_message(r["user_id"], texts.t(lang, "order_error"),
                                           reply_markup=menu_kb(r["user_id"], lang))
                except Exception:
                    pass
                await notify_admin(f"↩️ Osilib qolgan buyurtma #{r['id']} uchun "
                                   f"{r['price']} so'm qaytarildi.")
        except Exception as e:
            print("STALE ORDERS ERROR:", e)
        await asyncio.sleep(300)


async def on_startup(app):
    db.init()
    if config.BASE_URL:
        if not config.WEBHOOK_SECRET:
            raise RuntimeError("WEBHOOK_SECRET o'rnatilmagan (Render → Environment)")
        url = f"{config.BASE_URL}/webhook"
        await bot.set_webhook(url, secret_token=config.WEBHOOK_SECRET,
                              drop_pending_updates=False)
        print("Webhook o'rnatildi:", url)
    else:
        print("BASE_URL yo'q — webhook o'rnatilmadi (sinov rejimi)")
    spawn(stale_orders_loop())


def build_app():
    app = web.Application()
    # Mini App frontend shu serverdan (GitHub Pages kerak emas)
    app.router.add_get("/", serve_index)
    app.router.add_get("/style.css", serve_css)
    app.router.add_get("/app.js", serve_js)
    app.router.add_get("/healthz", health)
    app.router.add_post("/webhook", handle_webhook)
    app.router.add_post("/api/me", api_me)
    app.router.add_post("/api/order", api_order)
    app.router.add_post("/api/topup", api_topup)
    app.router.add_route("OPTIONS", "/api/{tail:.*}", api_options)
    app.on_startup.append(on_startup)
    return app


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    web.run_app(build_app(), host="0.0.0.0", port=port)
