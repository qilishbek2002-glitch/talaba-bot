"""
config.py — barcha sozlamalar shu yerda.
Maxfiy qiymatlar (token, admin id) kod ichida EMAS, hosting sozlamalarida (env) turadi.
"""
import os

# --- MAJBURIY (hostingda to'ldiriladi) ---
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")            # @BotFather bergan token
ADMIN_ID = int(os.environ.get("ADMIN_ID", "0") or "0") # Sizning Telegram ID raqamingiz
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")  # Google AI Studio kaliti
PEXELS_API_KEY = os.environ.get("PEXELS_API_KEY", "")    # pexels.com/api — real fotosuratlar (ixtiyoriy)
PIXABAY_API_KEY = os.environ.get("PIXABAY_API_KEY", "")  # pixabay.com/api/docs — real fotosuratlar (ixtiyoriy)

# Mini App (frontend) manzili — GitHub Pages linki
WEBAPP_URL = os.environ.get("WEBAPP_URL", "https://example.github.io/talaba-bot/")

# Backend ning ochiq manzili (Render bergan URL) — webhook uchun
BASE_URL = os.environ.get("BASE_URL", "")              # masalan https://talaba-bot.onrender.com
WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET", "talaba_secret_123")

# Sayt sessiyasi uchun maxfiy kalit (cookie imzolash). Berilmasa — tokendan hosil qilinadi.
SESSION_SECRET = os.environ.get("SESSION_SECRET", "") or ("sess-" + (BOT_TOKEN or "dev"))
# Bot username (Telegram Login Widget uchun). Berilmasa — ishga tushganda getMe bilan olinadi.
BOT_USERNAME = os.environ.get("BOT_USERNAME", "")

# --- TO'LOV ---
CARD_NUMBER = os.environ.get("CARD_NUMBER", "0000 0000 0000 0000")
CARD_OWNER = os.environ.get("CARD_OWNER", "ISM FAMILIYA")

# --- NARX ---
PRICE_PER_PAGE = int(os.environ.get("PRICE_PER_PAGE", "500"))  # har bet 500 so'm
MIN_PAGES = 5
MAX_PAGES = 60

# Birinchi ish bepul: shuncha betgacha (0 = o'chirilgan)
FREE_FIRST_PAGES = int(os.environ.get("FREE_FIRST_PAGES", "10"))

# Referal: do'st taklif qilganga qancha bonus
REFERRAL_BONUS = int(os.environ.get("REFERRAL_BONUS", "1000"))

# --- AI MODEL ---
# Oddiy ish (referat, esse) uchun tez model; kurs ishi/uzun ish uchun kuchli model.
# Eslatma: model nomi o'zgarsa, shu env larni yangilang.
MODEL_SIMPLE = os.environ.get("MODEL_SIMPLE", "gemini-2.0-flash")
MODEL_COMPLEX = os.environ.get("MODEL_COMPLEX", "gemini-2.5-pro")

# Tashkilot nomi (titul varaqda)
ORG_NAME = os.environ.get("ORG_NAME", "")

# Ma'lumotlar bazasi
DB_PATH = os.environ.get("DB_PATH", "data.db")
