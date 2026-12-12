"""
generator.py — Gemini bilan ilmiy matn/slayd yaratadi va slaydga bepul rasm topadi.

- Oddiy ish (referat, esse, 10-15 bet)   -> MODEL_SIMPLE (tez, arzon)
- Murakkab/uzun ish (kurs ishi, 20+ bet) -> MODEL_COMPLEX (kuchli)
Model nomlari config dan (env) olinadi — kelajakda o'zgarsa, faqat env ni yangilash kifoya.

Rasmlar: Openverse (kalitsiz, bepul) dan mavzuga mos rasm yuklanadi.
"""

import json
import os
import re
import tempfile
import urllib.parse

import httpx

import config

# Gemini (yangi SDK: google-genai)
from google import genai
from google.genai import types as genai_types

_client = genai.Client(api_key=config.GEMINI_API_KEY) if config.GEMINI_API_KEY else None


LANG_NAME = {
    "uz": "o'zbek tilida (lotin)",
    "kaa": "qoraqalpoq tilida (lotin)",
    "kk": "qozoq tilida",
    "ru": "rus tilida (русский язык)",
    "ky": "qirg'iz tilida",
    "en": "ingliz tilida (English)",
    "tk": "turkman tilida",
}


def _words_for_pages(pages: int) -> int:
    # Taxminan 1 bet ≈ 250 so'z (14pt, 1.5 oraliq)
    return max(300, int(pages) * 250)


def _pick_model(order: dict) -> str:
    t = order.get("type")
    pages = int(order.get("pages", 10))
    if t == "kurs" or pages >= 20:
        return config.MODEL_COMPLEX
    return config.MODEL_SIMPLE


def _gemini_json(model_name: str, prompt: str) -> dict:
    """Geminidan JSON javob oladi, qavslardan tozalaydi."""
    if _client is None:
        raise RuntimeError("GEMINI_API_KEY o'rnatilmagan")
    resp = _client.models.generate_content(
        model=model_name,
        contents=prompt,
        config=genai_types.GenerateContentConfig(
            response_mime_type="application/json",
        ),
    )
    text = (resp.text or "").strip()
    # ```json ... ``` bo'lsa tozalash
    text = re.sub(r"^```(json)?", "", text).strip()
    text = re.sub(r"```$", "", text).strip()
    return json.loads(text)


# ---------- MATNLI ISH (Word) ----------

def generate_document(order: dict) -> dict:
    lang = LANG_NAME.get(order.get("language", "uz"), "o'zbek tilida")
    words = _words_for_pages(order.get("pages", 10))
    type_label = {
        "referat": "referat", "mustaqil": "mustaqil ish",
        "kurs": "kurs ishi", "esse": "esse",
    }.get(order.get("type"), "referat")
    extra = (order.get("extra") or "").strip()
    extra_line = f"Qo'shimcha talab: {extra}\n" if extra else ""

    prompt = f"""Sen tajribali o'qituvchi va ilmiy matn mualliflisan.
Quyidagi mavzuda to'liq "{type_label}" yoz. Hammasini {lang} yoz.

Fan: {order.get('subject','')}
Mavzu: {order.get('topic','')}
Hajm: taxminan {words} so'z ({order.get('pages',10)} bet).
{extra_line}
Talablar:
- Matn ilmiy, mazmunli, mavzuga to'liq mos bo'lsin.
- Kamida 3-5 ta bo'lim (kirish, asosiy bo'limlar, xulosa).
- Har bo'lim bir necha xatboshidan iborat, "suv" (bo'sh gaplar) bo'lmasin.
- Har bo'lim uchun rasm qidiruv so'zini INGLIZ tilida ber (image_query).
- "labels" obyektida titul varaq so'zlarini AYNAN {lang} ber (o'zbekcha emas!):
  type = ishning turi nomi (bu "{type_label}" so'zini {lang} tarjimasi) KATTA HARFLARDA;
  subject = "Fan" so'zi; topic = "Mavzu" so'zi; author = "Bajardi" so'zi;
  plan = "Reja" so'zi KATTA; references = "Foydalanilgan adabiyotlar" iborasi KATTA.
- Faqat quyidagi JSON formatda javob ber, boshqa hech narsa yozma:

{{
  "title": "mavzu nomi",
  "labels": {{"type":"ISH TURI","subject":"Fan","topic":"Mavzu","author":"Bajardi","plan":"REJA","references":"FOYDALANILGAN ADABIYOTLAR"}},
  "plan": ["Kirish", "bo'lim 1 nomi", "bo'lim 2 nomi", "Xulosa"],
  "sections": [
    {{"heading": "Kirish", "body": "matn (xatboshilar \\n bilan ajratilgan)", "image_query": "english keyword"}},
    {{"heading": "bo'lim nomi", "body": "matn", "image_query": "english keyword"}}
  ],
  "references": ["manba 1", "manba 2", "manba 3"]
}}"""

    model_name = _pick_model(order)
    try:
        data = _gemini_json(model_name, prompt)
    except Exception:
        # Zaxira: oddiy modelda qayta urinish
        data = _gemini_json(config.MODEL_SIMPLE, prompt)

    data.setdefault("title", order.get("topic", ""))
    data.setdefault("labels", {})
    data.setdefault("plan", [])
    data.setdefault("sections", [])
    data.setdefault("references", [])
    # Rasm faqat foydalanuvchi belgilagan bo'lsa — o'rtadagi bo'limlarga (ko'pi bilan 3 ta)
    if bool(order.get("images")):
        secs = data["sections"]
        middle = secs[1:-1] if len(secs) > 2 else secs
        for sec in middle[:3]:
            q = sec.get("image_query") or data.get("title")
            sec["image_path"] = fetch_image(q)
    return data


# ---------- SLAYD (PowerPoint) ----------

def generate_slides(order: dict) -> dict:
    lang = LANG_NAME.get(order.get("language", "uz"), "o'zbek tilida")
    n = max(5, min(int(order.get("pages", 10)), 25))  # slaydlar soni
    extra = (order.get("extra") or "").strip()
    extra_line = f"Qo'shimcha talab: {extra}\n" if extra else ""

    prompt = f"""Sen taqdimot (slayd) mutaxassisisan.
Quyidagi mavzu bo'yicha {n} ta slaydli taqdimot tayyorla. Hammasini {lang} yoz.

Fan: {order.get('subject','')}
Mavzu: {order.get('topic','')}
{extra_line}
Talablar:
- Har slaydda qisqa sarlavha va 3-5 ta qisqa punkt (gap emas, tezis).
- Birinchi slayd — kirish, oxirgisi — xulosa.
- Har slayd uchun rasm qidiruv so'zini INGLIZ tilida ber (image_query).
- Faqat quyidagi JSON formatda javob ber:

{{
  "title": "mavzu nomi",
  "slides": [
    {{"title": "slayd sarlavhasi", "bullets": ["punkt1","punkt2","punkt3"], "image_query": "english keyword"}}
  ]
}}"""

    model_name = _pick_model(order)
    try:
        data = _gemini_json(model_name, prompt)
    except Exception:
        data = _gemini_json(config.MODEL_SIMPLE, prompt)

    data.setdefault("title", order.get("topic", ""))
    data.setdefault("slides", [])
    # Rasm faqat foydalanuvchi belgilagan bo'lsa (vaqtni tejash uchun ko'pi bilan 10 ta)
    want_images = bool(order.get("images"))
    for i, sl in enumerate(data["slides"]):
        if want_images and i < 10:
            q = sl.get("image_query") or data["title"]
            sl["image_path"] = fetch_image(q)
        else:
            sl["image_path"] = None
    return data


# ---------- BEPUL RASM (Openverse, kalitsiz) ----------

def fetch_image(query: str) -> str | None:
    """Openverse'dan mavzuga mos rasm yuklaydi va JPEG'ga aylantiradi.
    Thumbnail'ni afzal ko'radi (Openverse serveri JPEG beradi) va bir nechta
    natijani sinaydi — biri ishlamasa keyingisiga o'tadi."""
    if not query:
        return None
    from io import BytesIO
    try:
        from PIL import Image
    except Exception:
        Image = None

    ua = {"User-Agent": "TalabaBot/1.0 (student document helper)"}
    try:
        url = "https://api.openverse.org/v1/images/?" + urllib.parse.urlencode({
            "q": query, "page_size": 6, "license_type": "all", "mature": "false",
        })
        with httpx.Client(timeout=12, follow_redirects=True) as client:
            r = client.get(url, headers=ua)
            r.raise_for_status()
            results = r.json().get("results", []) or []
            for item in results:
                img_src = item.get("thumbnail") or item.get("url")
                if not img_src:
                    continue
                try:
                    ir = client.get(img_src, headers=ua)
                    ir.raise_for_status()
                    fd, path = tempfile.mkstemp(suffix=".jpg")
                    os.close(fd)
                    if Image is not None:
                        im = Image.open(BytesIO(ir.content)).convert("RGB")
                        im.thumbnail((1280, 1280))
                        im.save(path, "JPEG", quality=85)
                    else:
                        with open(path, "wb") as f:
                            f.write(ir.content)
                    return path
                except Exception:
                    continue
    except Exception:
        return None
    return None


# ---------- UMUMIY ----------

def generate(order: dict) -> dict:
    """Turga qarab matn yoki slayd yaratadi."""
    if order.get("type") in ("slayd", "canva"):
        return generate_slides(order)
    return generate_document(order)
