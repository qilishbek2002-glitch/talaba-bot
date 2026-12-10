# 🎓 Talaba AI boti — o'rnatish yo'riqnomasi

Bu bot talabalarga **referat, mustaqil ish, kurs ishi, esse, slayd** yasab beradi.
Hammasi **bepul** ishlaydi: frontend GitHub Pages'da, backend Render'da.

---

## 📁 Papka tuzilishi
```
talaba_bot/
 ├─ webapp/        ← Mini App (interfeys) — GitHub Pages'ga
 │   ├─ index.html
 │   ├─ style.css
 │   └─ app.js
 ├─ backend/       ← bot + server — Render'ga
 │   ├─ main.py, bot mantiqi
 │   ├─ generator.py (AI matn)
 │   ├─ docmaker.py (Word/Slayd)
 │   ├─ db.py, texts.py, config.py
 │   ├─ requirements.txt
 │   └─ .env.example
 └─ render.yaml
```

---

## 1-QADAM. Bot ochish (@BotFather)
1. Telegramda **@BotFather** ga kiring → `/newbot`.
2. Bot nomi va username bering. **Maslahat:** username'ga `slayd`, `referat` kabi so'z qo'shing (qidiruvda chiqishi uchun), masalan `slayd_referat_bot`.
3. Bergan **tokenni** saqlang (hech kimga bermang!).
4. `/setmenubutton` → botni tanlang → Mini App URL (3-qadamdan keyin qo'yasiz).

## 2-QADAM. O'z Telegram ID raqamingizni oling
- **@userinfobot** ga kiring → sizga ID raqamingizni beradi. Shu — `ADMIN_ID`.

## 3-QADAM. Frontend (Mini App) — GitHub Pages
1. GitHub'da yangi repo oching, masalan `talaba-bot`.
2. `webapp/` ichidagi 3 faylni (`index.html`, `style.css`, `app.js`) repoga yuklang.
3. Repo → **Settings → Pages** → Branch: `main`, papka: `/root` → Save.
4. Bir-ikki daqiqada sizga link beradi:
   `https://qilishbek2002-glitch.github.io/talaba-bot/` — bu **WEBAPP_URL**.

## 4-QADAM. Backend — Render.com (bepul)
1. `backend/` papkasini alohida GitHub repoga yuklang (yoki shu repoda).
2. **render.com** → Sign up (GitHub bilan) → **New → Web Service** → repo'ni tanlang.
3. Sozlama: Root Directory = `backend`, Build = `pip install -r requirements.txt`, Start = `python main.py`.
4. **Environment** bo'limiga quyidagilarni qo'ying (`.env.example` dagidek):

| Kalit | Qiymat |
|---|---|
| `BOT_TOKEN` | BotFather tokeni |
| `ADMIN_ID` | sizning ID |
| `GEMINI_API_KEY` | Google AI Studio kaliti (aistudio.google.com/apikey) |
| `WEBAPP_URL` | GitHub Pages linki (3-qadam) |
| `BASE_URL` | Render bergan link, masalan `https://talaba-bot.onrender.com` |
| `WEBHOOK_SECRET` | o'zingiz o'ylab topgan maxfiy so'z |
| `CARD_NUMBER` | karta raqamingiz |
| `CARD_OWNER` | karta egasi (ism-familiya) |

5. **Deploy** bosing. Tayyor bo'lgach Render link beradi — uni `BASE_URL` ga qo'ying va qayta deploy qiling.

## 5-QADAM. Ulash
1. `webapp/app.js` ning 3-qatoridagi `const API = "..."` ni **Render linkingizga** o'zgartiring.
2. @BotFather → `/setmenubutton` → **WEBAPP_URL** (GitHub Pages linki) ni qo'ying.
3. Botga `/start` yozing → "Ilovani ochish" tugmasi chiqadi → interfeys ochiladi.

---

## 💳 To'lov qanday ishlaydi
1. Talaba ilovada "To'ldirish" bosadi → summani kiritadi.
2. Sizga (admin) tasdiq tugmasi bilan xabar keladi.
3. Talaba kartangizga pul o'tkazadi, chek rasmini botga yuboradi (sizga keladi).
4. Siz **✅ Tasdiqlash** bossangiz — balansiga qo'shiladi.
5. Endi talaba ish buyurtma qila oladi, narx balansdan yechiladi.

## 📊 Admin buyruqlari
- `/admin` — foydalanuvchilar, buyurtmalar, tushum statistikasi.

---

## ⚠️ Muhim xavfsizlik
- `BOT_TOKEN`, `GEMINI_API_KEY` ni **GitHub ga yuklamang!** Faqat Render Environment'ga yozing.
- `.env.example` — faqat namuna. Haqiqiy qiymatlar yozilgan faylni repoga qo'ymang.

## 💡 Eslatmalar
- Render bepul tarifi 15 daqiqa ishlatilmasa "uxlaydi" — birinchi xabar sekin kelishi mumkin. Buni oldini olish uchun **cron-job.org** (bepul) da har 10 daqiqada `BASE_URL` ga so'rov yuborib turing.
- Gemini model nomi o'zgarsa — Render'da `MODEL_SIMPLE` / `MODEL_COMPLEX` ni yangilang.
