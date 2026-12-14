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
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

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
    # 1 bet ≈ 250 so'z (14pt, 1.5 oraliq). Titul, reja va adabiyotlar ~3 bet oladi.
    return max(400, (int(pages) - 3) * 250)


def _pick_model(order: dict) -> str:
    t = order.get("type")
    pages = int(order.get("pages", 10))
    if t == "kurs" or pages >= 20:
        return config.MODEL_COMPLEX
    return config.MODEL_SIMPLE


def _call(model_name: str, prompt: str, as_json: bool) -> str:
    """Geminiga so'rov. Vaqtinchalik xatoda (limit, server band) 3 marta qayta urinadi."""
    if _client is None:
        raise RuntimeError("GEMINI_API_KEY o'rnatilmagan")
    cfg = genai_types.GenerateContentConfig(
        response_mime_type="application/json" if as_json else "text/plain",
    )
    last = None
    for attempt in range(3):
        try:
            resp = _client.models.generate_content(
                model=model_name, contents=prompt, config=cfg)
            text = (resp.text or "").strip()
            if not text:
                raise RuntimeError("Gemini bo'sh javob qaytardi")
            return text
        except Exception as e:  # 429 / 503 va h.k.
            last = e
            time.sleep(5 * (attempt + 1) ** 2)  # 5s, 20s, 45s
    raise last


def _gemini_json(model_name: str, prompt: str) -> dict:
    """Geminidan JSON javob oladi, qavslardan tozalaydi."""
    text = _call(model_name, prompt, as_json=True)
    text = re.sub(r"^```(json)?", "", text).strip()
    text = re.sub(r"```$", "", text).strip()
    return json.loads(text)


def _with_fallback(fn, model_name, prompt):
    try:
        return fn(model_name, prompt)
    except Exception:
        if model_name == config.MODEL_SIMPLE:
            raise
        return fn(config.MODEL_SIMPLE, prompt)


# ---------- MATNLI ISH (Word) ----------
# Uzun ishni BITTA so'rovda yozib bo'lmaydi (model javobi uzunligi cheklangan:
# 30 betlik ish kesilib qoladi yoki JSON buziladi). Shuning uchun:
#   1) avval reja (bo'limlar) olinadi,  2) har bo'lim alohida yoziladi.

TYPE_LABEL = {"referat": "referat", "mustaqil": "mustaqil ish",
              "kurs": "kurs ishi", "esse": "esse"}


def generate_document(order: dict) -> dict:
    lang = LANG_NAME.get(order.get("language", "uz"), "o'zbek tilida")
    pages = int(order.get("pages", 10))
    words = _words_for_pages(pages)
    type_label = TYPE_LABEL.get(order.get("type"), "referat")
    extra = (order.get("extra") or "").strip()
    extra_line = f"Qo'shimcha talab: {extra}\n" if extra else ""
    n_sections = max(3, min(12, pages // 3 + 1))  # kirish va xulosa bilan
    model_name = _pick_model(order)

    # 1) REJA
    plan_prompt = f"""Sen tajribali o'qituvchi va ilmiy matn muallifisan.
"{type_label}" uchun reja tuz. Hammasini {lang} yoz.

Fan: {order.get('subject','')}
Mavzu: {order.get('topic','')}
{extra_line}
Talablar:
- Aniq {n_sections} ta bo'lim: birinchisi kirish, oxirgisi xulosa.
- Har bo'lim uchun 2-4 ta qisqa "points" (bo'limda nima yoritiladi).
- Har bo'lim uchun rasm qidiruv so'zini INGLIZ tilida ber (image_query).
- "references": 5-8 ta haqiqiy, mashhur darslik, qonun yoki ilmiy manba.
  O'ylab topilgan kitob yoki havola (URL) yozma.
- Faqat JSON:
{{"title": "...", "sections": [{{"heading": "...", "points": ["..."], "image_query": "english keyword"}}], "references": ["..."]}}"""
    outline = _with_fallback(_gemini_json, model_name, plan_prompt)
    sections = outline.get("sections") or []
    if not sections:
        raise RuntimeError("Reja bo'sh keldi")

    # Kirish va xulosa qisqaroq, asosiy bo'limlar uzunroq
    weights = [0.6 if i in (0, len(sections) - 1) else 1.0 for i in range(len(sections))]
    unit = words / sum(weights)
    all_headings = "; ".join(s.get("heading", "") for s in sections)

    # 2) HAR BO'LIM
    def write_section(i: int) -> dict:
        sec = sections[i]
        target = int(unit * weights[i])
        points = "; ".join(sec.get("points") or [])
        prompt = f"""Sen tajribali o'qituvchi va ilmiy matn muallifisan.
"{type_label}" ning bitta bo'limini yoz. Hammasini {lang} yoz.

Fan: {order.get('subject','')}
Ishning mavzusi: {order.get('topic','')}
Butun ish rejasi: {all_headings}
Hozir yoziladigan bo'lim: {sec.get('heading','')}
Bu bo'limda yoritilsin: {points}
{extra_line}Hajm: taxminan {target} so'z.
Talablar:
- Faqat shu bo'lim matnini yoz, sarlavhasiz, markdown belgilarisiz (*, #).
- Xatboshilarni bo'sh qator bilan ajrat. Boshqa bo'limlarni takrorlama.
- Ilmiy, aniq, "suv"siz yoz."""
        body = _with_fallback(lambda m, p: _call(m, p, as_json=False), model_name, prompt)
        body = re.sub(r"[*#]+", "", body)
        return {"heading": sec.get("heading", ""), "body": body,
                "image_query": sec.get("image_query") or ""}

    # Bir vaqtda 3 ta bo'lim (bepul limitdan oshib ketmaslik uchun)
    with ThreadPoolExecutor(max_workers=3) as ex:
        written = list(ex.map(write_section, range(len(sections))))

    title = outline.get("title") or order.get("topic", "")
    # Rasm faqat foydalanuvchi belgilagan bo'lsa — o'rtadagi bo'limlarga (ko'pi bilan 3 ta)
    if order.get("images"):
        middle = written[1:-1] if len(written) > 2 else written
        for sec in middle[:3]:
            sec["image_path"], sec["image_credit"] = fetch_image(sec.get("image_query") or title)

    return {
        "title": title,
        "plan": [s.get("heading", "") for s in sections],
        "sections": written,
        "references": outline.get("references") or [],
    }


# ---------- SLAYD (PowerPoint) ----------

def generate_slides(order: dict) -> dict:
    lang = LANG_NAME.get(order.get("language", "uz"), "o'zbek tilida")
    n = max(5, min(int(order.get("pages", 10)), config.MAX_SLIDES))  # slaydlar soni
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

    data = _with_fallback(_gemini_json, _pick_model(order), prompt)

    data.setdefault("title", order.get("topic", ""))
    data.setdefault("slides", [])
    # Rasm faqat foydalanuvchi belgilagan bo'lsa (vaqtni tejash uchun ko'pi bilan 10 ta)
    want_images = bool(order.get("images"))
    for i, sl in enumerate(data["slides"]):
        if want_images and i < 10:
            q = sl.get("image_query") or data["title"]
            sl["image_path"], sl["image_credit"] = fetch_image(q)
        else:
            sl["image_path"], sl["image_credit"] = None, None
    return data


# ---------- BEPUL RASM (Openverse, kalitsiz) ----------

def fetch_image(query: str):
    """Openverse'dan mavzuga mos rasm yuklaydi va JPEG'ga aylantiradi.
    (rasm_fayl_yo'li, muallif_matni) yoki (None, None) qaytaradi.
    Faqat tijoratda ishlatish mumkin bo'lgan rasmlar (biz pulga sotamiz).
    Bir nechta natijani sinaydi — biri ishlamasa keyingisiga o'tadi."""
    if not query:
        return None, None
    from io import BytesIO
    try:
        from PIL import Image
    except Exception:
        Image = None

    ua = {"User-Agent": "TalabaBot/1.0 (student document helper)"}
    try:
        url = "https://api.openverse.org/v1/images/?" + urllib.parse.urlencode({
            "q": query, "page_size": 6, "license_type": "commercial", "mature": "false",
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
                    credit = (item.get("attribution") or "")[:200]
                    return path, credit
                except Exception:
                    continue
    except Exception:
        return None, None
    return None, None


# ---------- UMUMIY ----------

def generate(order: dict) -> dict:
    """Turga qarab matn yoki slayd yaratadi."""
    if order.get("type") in ("slayd", "canva"):
        return generate_slides(order)
    return generate_document(order)
