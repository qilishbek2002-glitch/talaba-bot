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
    {{"heading": "Kirish", "body": "matn (xatboshilar \\n bilan ajratilgan)"}},
    {{"heading": "bo'lim nomi", "body": "matn"}}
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
    # Rasmlarni yuklab, image_path qo'shish
    for sl in data["slides"]:
        q = sl.get("image_query") or data["title"]
        sl["image_path"] = fetch_image(q)
    return data


# ---------- BEPUL RASM (Openverse, kalitsiz) ----------

def fetch_image(query: str) -> str | None:
    if not query:
        return None
    try:
        url = "https://api.openverse.org/v1/images/?" + urllib.parse.urlencode({
            "q": query, "page_size": 1, "license_type": "all",
            "mature": "false",
        })
        with httpx.Client(timeout=15) as client:
            r = client.get(url, headers={"User-Agent": "TalabaBot/1.0"})
            r.raise_for_status()
            results = r.json().get("results", [])
            if not results:
                return None
            img_url = results[0].get("url") or results[0].get("thumbnail")
            if not img_url:
                return None
            img = client.get(img_url, headers={"User-Agent": "TalabaBot/1.0"})
            img.raise_for_status()
            suffix = ".jpg"
            fd, path = tempfile.mkstemp(suffix=suffix)
            with os.fdopen(fd, "wb") as f:
                f.write(img.content)
            return path
    except Exception:
        return None


# ---------- UMUMIY ----------

def generate(order: dict) -> dict:
    """Turga qarab matn yoki slayd yaratadi."""
    if order.get("type") in ("slayd", "canva"):
        return generate_slides(order)
    return generate_document(order)
