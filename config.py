"""
config.py — barcha sozlamalar shu yerda.
Maxfiy qiymatlar (token, admin id) kod ichida EMAS, hosting sozlamalarida (env) turadi.
"""
import os

# --- MAJBURIY (hostingda to'ldiriladi) ---
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")            # @BotFather bergan token
ADMIN_ID = int(os.environ.get("ADMIN_ID", "0") or "0") # Sizning Telegram ID raqamingiz
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")  # Google AI Studio kaliti

# Mini App (frontend) manzili — GitHub Pages linki
WEBAPP_URL = os.environ.get("WEBAPP_URL", "https://example.github.io/talaba-bot/")

# Backend ning ochiq manzili (Render bergan URL) — webhook uchun
BASE_URL = os.environ.get("BASE_URL", "")              # masalan https://talaba-bot.onrender.com
# Maxfiy so'z: faqat A-Z, a-z, 0-9, _ va - belgilari, 20+ belgi.
# Standart qiymat YO'Q: kodi ochiq repoda turgan so'z bilan har kim soxta xabar yubora oladi.
WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET", "")

# --- TO'LOV ---
CARD_NUMBER = os.environ.get("CARD_NUMBER", "0000 0000 0000 0000")
CARD_OWNER = os.environ.get("CARD_OWNER", "ISM FAMILIYA")

# --- NARX ---
PRICE_PER_PAGE = int(os.environ.get("PRICE_PER_PAGE", "500"))  # har bet 500 so'm
MIN_PAGES = 5
MAX_PAGES = 60
MAX_SLIDES = 25   # slayd uchun: 1 bet = 1 slayd, 25 dan ortiq yasalmaydi

# Referal: do'st taklif qilganga qancha bonus
REFERRAL_BONUS = int(os.environ.get("REFERRAL_BONUS", "1000"))

# --- AI MODEL ---
# Oddiy ish (referat, esse) uchun tez model; kurs ishi/uzun ish uchun kuchli model.
# Eslatma: model nomi o'zgarsa, shu env larni yangilang.
# gemini-2.0-flash 2026-yil 1-iyunda o'chirilgan. "gemini-flash-latest" Google'ning
# eng yangi Flash modeliga avtomatik yo'naladi. Kuchli (Pro) model kerak bo'lsa,
# AI Studio'dagi aniq nomini Render'da MODEL_COMPLEX ga yozing.
MODEL_SIMPLE = os.environ.get("MODEL_SIMPLE", "gemini-flash-latest")
MODEL_COMPLEX = os.environ.get("MODEL_COMPLEX", "gemini-flash-latest")

# Bitta buyurtma uchun eng ko'p kutish (soniya). Oshsa — pul qaytariladi.
GEN_TIMEOUT = int(os.environ.get("GEN_TIMEOUT", "900"))

# Tashkilot nomi (titul varaqda)
ORG_NAME = os.environ.get("ORG_NAME", "")
CITY = os.environ.get("CITY", "Nukus")

# Ma'lumotlar bazasi
# Render'da DATABASE_URL (Neon Postgres) MAJBURIY — aks holda har qayta ishga
# tushishda balanslar o'chib ketadi. DB_PATH faqat kompyuterda sinash uchun.
DATABASE_URL = os.environ.get("DATABASE_URL", "")
DB_PATH = os.environ.get("DB_PATH", "data.db")
