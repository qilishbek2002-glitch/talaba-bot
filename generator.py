"""
generator.py — Gemini bilan ilmiy matn/slayd yaratadi va slaydga bepul rasm topadi.

- Oddiy ish (referat, esse, 10-15 bet)   -> MODEL_SIMPLE (tez, arzon)
- Murakkab/uzun ish (kurs ishi, 20+ bet) -> MODEL_COMPLEX (kuchli)
Model nomlari config dan (env) olinadi — kelajakda o'zgarsa, faqat env ni yangilash kifoya.

Rasmlar: Openverse (kalitsiz, bepul) dan mavzuga mos rasm yuklanadi.
"""

import json
import math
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


# O'lchangan: bizning Word formatida (TNR 14, 1.5 interval) 1 bet ≈ 230 so'z.
# Biroz ortig'i bilan so'raymiz — bet soni kam chiqmasin.
WORDS_PER_PAGE = 230
LEAF_WORDS = 700          # bitta so'rovda AI ishonchli yozadigan hajm
SERVICE_PAGES = 3         # titul + reja + adabiyotlar


def _words_for_pages(pages: int) -> int:
    content_pages = max(1, int(pages) - SERVICE_PAGES)
    return max(400, content_pages * WORDS_PER_PAGE)


def _pick_model(order: dict) -> str:
    t = order.get("type")
    pages = int(order.get("pages", 10))
    if t == "kurs" or pages >= 20:
        return config.MODEL_COMPLEX
    return config.MODEL_SIMPLE


def _call(model_name: str, prompt: str, json_mode: bool) -> str:
    """Geminiga so'rov; vaqtinchalik xatoda (limit, 503) kutib qayta urinadi."""
    if _client is None:
        raise RuntimeError("GEMINI_API_KEY o'rnatilmagan")
    cfg = genai_types.GenerateContentConfig(
        response_mime_type="application/json" if json_mode else "text/plain",
        max_output_tokens=8192,
        temperature=0.8,
    )
    last = None
    for wait in (0, 5, 15, 30):
        if wait:
            time.sleep(wait)
        try:
            resp = _client.models.generate_content(model=model_name, contents=prompt, config=cfg)
            text = (resp.text or "").strip()
            if text:
                return text
            last = RuntimeError("bo'sh javob")
        except Exception as e:
            last = e
            msg = str(e)
            # Qayta urinishga arzimaydigan xatolar
            if any(k in msg for k in ("API key", "PERMISSION", "INVALID_ARGUMENT", "NOT_FOUND")):
                break
    raise last


def _gemini_json(model_name: str, prompt: str) -> dict:
    """Geminidan JSON javob oladi, qavslardan tozalaydi."""
    text = _call(model_name, prompt, json_mode=True)
    # ```json ... ``` bo'lsa tozalash
    text = re.sub(r"^```(json)?", "", text).strip()
    text = re.sub(r"```$", "", text).strip()
    return json.loads(text)


# ---------- MATNLI ISH (Word) — ikki bosqichli ----------
#
# 1) Reja (outline): bet soniga qarab yetarlicha bo'lim/kichik bo'lim.
# 2) Har bir bo'lim alohida yoziladi (parallel), qisqa chiqsa — to'ldiriladi.
# Shu tufayli 50 betlik buyurtma rostdan ~50 bet bo'ladi.

TYPE_LABEL = {"referat": "referat", "mustaqil": "mustaqil ish",
              "kurs": "kurs ishi", "esse": "esse"}

ROMAN = ["I", "II", "III", "IV", "V", "VI"]


def _wc(text: str) -> int:
    return len(re.findall(r"\S+", text or ""))


def _clean_body(text: str, heading: str) -> str:
    """Markdown belgilarini va AI qaytarib yozgan sarlavhani olib tashlaydi."""
    t = (text or "").replace("\r", "")
    t = re.sub(r"^\s*#+\s*", "", t, flags=re.M)          # ### sarlavha
    t = t.replace("**", "").replace("__", "")
    t = re.sub(r"^\s*[-*•]\s+", "", t, flags=re.M)        # ro'yxat belgilari
    lines = [ln.strip() for ln in t.split("\n")]
    # Birinchi qator sarlavhaning o'zi bo'lsa — tashlaymiz
    if lines and heading and lines[0].strip(" .:").lower() == heading.strip(" .:").lower():
        lines = lines[1:]
    paras, cur = [], []
    for ln in lines:
        if ln:
            cur.append(ln)
        elif cur:
            paras.append(" ".join(cur)); cur = []
    if cur:
        paras.append(" ".join(cur))
    return "\n".join(p for p in paras if p)


def _outline(order: dict, lang: str, type_label: str, n_body: int, chapters: bool) -> dict:
    extra = (order.get("extra") or "").strip()
    extra_line = f"Qo'shimcha talab: {extra}\n" if extra else ""
    if chapters:
        n_ch = 2 if n_body <= 6 else 3
        struct = (f"Asosiy qism {n_ch} ta BOBdan iborat bo'lsin, jami {n_body} ta kichik bo'lim "
                  f"(masalan 1.1, 1.2, 2.1 ...). BOB nomi: \"I BOB. ...\" ko'rinishida.")
    else:
        struct = (f"Asosiy qism {n_body} ta bo'limdan iborat bo'lsin (raqamlangan: 1., 2., ...). "
                  f"Boblar kerak emas: \"chapters\" ichida bitta element, uning title qiymati \"\" (bo'sh).")
    prompt = f"""Sen tajribali ilmiy rahbar va akademik matn muallifisan.
Quyidagi mavzuda "{type_label}" uchun BATAFSIL REJA tuz. Hammasini {lang} yoz.

Fan: {order.get('subject','')}
Mavzu: {order.get('topic','')}
{extra_line}
Tuzilma: Kirish, asosiy qism, Xulosa.
{struct}
- Har bir kichik bo'lim uchun "brief": unda nimalar yoritilishi (2-3 gap, aniq faktlar, misollar, tushunchalar).
  Bo'limlar bir-birini takrorlamasin, mantiqiy ketma-ketlikda bo'lsin.
- Har bir kichik bo'lim uchun rasm qidiruv so'zi INGLIZ tilida (image_query).
- "references": 8-12 ta haqiqiy, mavzuga mos manba (kitob, darslik, maqola, rasmiy sayt),
  muallif, nomi, nashriyot/shahar, yil. To'qib chiqarilgan manba yozma.
- "labels" — titul varaq so'zlari AYNAN {lang}: type = "{type_label}" so'zining tarjimasi KATTA HARFLARDA;
  subject = "Fan"; topic = "Mavzu"; author = "Bajardi"; plan = "Reja" (KATTA);
  references = "Foydalanilgan adabiyotlar" (KATTA); intro = "Kirish"; conclusion = "Xulosa".
Faqat JSON qaytar:
{{
  "title": "mavzu nomi",
  "labels": {{"type":"","subject":"","topic":"","author":"","plan":"","references":"","intro":"","conclusion":""}},
  "intro_brief": "kirishda nimalar yoritiladi",
  "chapters": [
    {{"title": "I BOB. ...", "subsections": [
        {{"heading": "1.1. ...", "brief": "...", "image_query": "english keywords"}}
    ]}}
  ],
  "conclusion_brief": "xulosada nimalar",
  "references": ["..."]
}}"""
    try:
        return _gemini_json(_pick_model(order), prompt)
    except Exception:
        return _gemini_json(config.MODEL_SIMPLE, prompt)


def _write_leaf(order, lang, type_label, plan_text, heading, brief, target, model) -> str:
    base = f"""Sen akademik matn muallifisan. "{type_label}" yozyapsan. Hammasini {lang} yoz.
Fan: {order.get('subject','')}
Mavzu: {order.get('topic','')}

Ishning to'liq rejasi (kontekst uchun):
{plan_text}

HOZIR faqat shu bo'limni yoz: "{heading}"
Unda yoritiladi: {brief}

Talablar:
- Hajm: kamida {target} so'z. Bu juda muhim — qisqa yozma.
- Ilmiy-ommabop uslub, aniq faktlar, tushunchalar, misollar, sabab-oqibat tahlili.
- 120-180 so'zli xatboshilar, ular orasida bo'sh qator.
- Sarlavhani yozma, markdown (#, **, -) ishlatma, ro'yxat qilma — faqat oddiy matn.
- Boshqa bo'limlarning mavzusini takrorlama, "ushbu bo'limda..." kabi suv gaplar yozma.
{('Qo`shimcha talab: ' + order.get('extra','')) if (order.get('extra') or '').strip() else ''}"""
    text = _clean_body(_call(model, base, json_mode=False), heading)
    # Qisqa chiqsa — 2 martagacha davom ettiramiz
    for _ in range(2):
        have = _wc(text)
        if have >= int(target * 0.85):
            break
        need = target - have
        tail = " ".join(text.split()[-120:])
        more = f"""Quyidagi akademik matnni davom ettir ({lang}). Bo'lim: "{heading}" ({brief}).
Yana kamida {need} so'z yoz: yangi faktlar, misollar, tahlil qo'sh, avvalgisini takrorlama.
Sarlavha, markdown, ro'yxat ishlatma; 120-180 so'zli xatboshilar, orasida bo'sh qator.
Matnning oxiri (shu joydan davom et): ...{tail}"""
        try:
            add = _clean_body(_call(model, more, json_mode=False), heading)
        except Exception:
            break
        if _wc(add) < 30:
            break
        text = text + "\n" + add
    return text


def generate_document(order: dict) -> dict:
    lang = LANG_NAME.get(order.get("language", "uz"), "o'zbek tilida")
    type_label = TYPE_LABEL.get(order.get("type"), "referat")
    pages = int(order.get("pages", 10))
    total = _words_for_pages(pages)

    n_leaves = max(4, math.ceil(total / LEAF_WORDS))
    n_body = max(2, n_leaves - 2)
    chapters = order.get("type") == "kurs" or n_body >= 6

    ol = _outline(order, lang, type_label, n_body, chapters)
    labels = ol.get("labels") or {}

    def lab(k, d):
        v = labels.get(k)
        return v.strip() if isinstance(v, str) and v.strip() else d

    # Rejadan barglar (leaves) ro'yxati
    leaves = []
    intro_h = lab("intro", "Kirish")
    concl_h = lab("conclusion", "Xulosa")
    leaves.append({"chapter": "", "heading": intro_h, "brief": ol.get("intro_brief", ""), "kind": "intro"})
    for ci, ch in enumerate(ol.get("chapters") or []):
        ch_title = (ch.get("title") or "").strip() if chapters else ""
        for ss in ch.get("subsections") or []:
            leaves.append({"chapter": ch_title, "heading": (ss.get("heading") or "").strip(),
                           "brief": ss.get("brief", ""), "image_query": ss.get("image_query", ""),
                           "kind": "body"})
    leaves.append({"chapter": "", "heading": concl_h, "brief": ol.get("conclusion_brief", ""), "kind": "concl"})
    body_n = sum(1 for l in leaves if l["kind"] == "body") or 1

    # So'z taqsimoti: kirish/xulosa ~7%, qolgani asosiy bo'limlarga teng
    edge = max(250, int(total * 0.07))
    per_body = max(300, int((total - 2 * edge) / body_n))
    for l in leaves:
        l["target"] = edge if l["kind"] != "body" else per_body

    # Reja matni (kontekst va "REJA" sahifasi uchun)
    plan, plan_lines, last_ch = [], [], None
    for l in leaves:
        if l["chapter"] and l["chapter"] != last_ch:
            plan.append(l["chapter"]); plan_lines.append(l["chapter"]); last_ch = l["chapter"]
        indent = l["kind"] == "body" and bool(l["chapter"])
        plan.append(("\t" if indent else "") + l["heading"])
        plan_lines.append(("   " if indent else "") + l["heading"])
    plan.append(lab("references", "Foydalanilgan adabiyotlar").capitalize())
    plan_text = "\n".join(plan_lines)

    model = _pick_model(order)

    def work(l):
        try:
            return _write_leaf(order, lang, type_label, plan_text,
                               l["heading"], l["brief"], l["target"], model)
        except Exception as e:
            print("LEAF ERROR:", l["heading"], e)
            try:
                return _write_leaf(order, lang, type_label, plan_text,
                                   l["heading"], l["brief"], l["target"], config.MODEL_SIMPLE)
            except Exception as e2:
                print("LEAF ERROR 2:", e2)
                return ""

    with ThreadPoolExecutor(max_workers=3) as ex:
        bodies = list(ex.map(work, leaves))

    if sum(1 for b in bodies if b) < max(2, len(leaves) // 2):
        raise RuntimeError("Matn yaratilmadi (AI javob bermadi)")

    sections = []
    for l, body in zip(leaves, bodies):
        sections.append({"chapter": l["chapter"], "heading": l["heading"], "body": body,
                         "kind": l["kind"], "image_query": l.get("image_query", "")})

    data = {"title": ol.get("title") or order.get("topic", ""), "labels": labels,
            "plan": plan, "sections": sections, "references": ol.get("references") or []}
    print(f"DOC: {pages} bet so'raldi, ~{sum(_wc(s['body']) for s in sections)} so'z yozildi "
          f"(maqsad {total}), {len(sections)} bo'lim")

    # Rasm faqat foydalanuvchi belgilagan bo'lsa — asosiy bo'limlarga (ko'pi bilan 3 ta)
    if bool(order.get("images")):
        body_secs = [s for s in sections if s["kind"] == "body"]
        step = max(1, len(body_secs) // 3)
        for sec in body_secs[::step][:3]:
            sec["image_path"], sec["image_credit"] = fetch_image_credit(
                sec.get("image_query") or data["title"])
    return data


# ---------- SLAYD (PowerPoint) ----------

PALETTE_NAMES = ["midnight", "forest", "ocean", "terracotta", "berry", "teal", "cherry", "graphite"]
LAYOUTS = ["cards", "image_text", "steps", "statement"]


def _fix_layouts(slides, want_images):
    """Layoutlarni tartibga soladi: rasmsiz bo'lsa image_text yo'q, ketma-ket takrorlanmaydi,
    'statement' kamdan-kam."""
    pool = ["cards", "steps", "image_text"] if want_images else ["cards", "steps"]
    prev, since_stmt = None, 99
    for i, sl in enumerate(slides):
        lay = sl.get("layout") if sl.get("layout") in LAYOUTS else "cards"
        if lay == "image_text" and not want_images:
            lay = "cards"
        if lay == "statement" and (since_stmt < 4 or not (sl.get("statement") or "").strip()):
            lay = "cards"
        if lay == prev:
            lay = next((p for p in pool if p != prev), "cards")
        if lay == "steps" and len(sl.get("points") or []) < 3:
            lay = "cards"
        since_stmt = 0 if lay == "statement" else since_stmt + 1
        sl["layout"] = lay
        prev = lay
    return slides


def generate_slides(order: dict) -> dict:
    lang = LANG_NAME.get(order.get("language", "uz"), "o'zbek tilida")
    n = max(5, min(int(order.get("pages", 10)), 25))  # jami slaydlar soni
    agenda = n >= 7
    m = max(1, n - 3 - (1 if agenda else 0))          # kontent slaydlar
    want_images = bool(order.get("images"))
    extra = (order.get("extra") or "").strip()
    extra_line = f"Qo'shimcha talab: {extra}\n" if extra else ""

    prompt = f"""Sen kuchli taqdimot dizayneri va mavzu bo'yicha mutaxassissan.
Quyidagi mavzuda talabalar uchun professional taqdimot mazmunini tayyorla. Hammasini {lang} yoz.

Fan: {order.get('subject','')}
Mavzu: {order.get('topic','')}
{extra_line}
Kerak: aynan {m} ta KONTENT slayd (titul, reja, xulosa, rahmat slaydlarini men o'zim qo'shaman).
Har bir kontent slayd — bitta aniq fikr. Slaydlar mantiqiy ketma-ketlikda, takrorlanmasin.

Har slayd uchun "layout" tanla:
- "cards": 3 ta (yoki 2-4) teng muhim jihat/tur/sabab
- "steps": 3-4 bosqichli jarayon, tarix yoki ketma-ketlik (yillar, qadamlar)
- "image_text": rasm bilan yaxshi tushuntiriladigan mavzu (3 ta punkt)
- "statement": bitta kuchli asosiy fikr yoki muhim fakt (butun taqdimotda ko'pi bilan 1-2 ta)
Layoutlarni almashtirib ishlat, ketma-ket bir xil bo'lmasin.

Matn qoidalari (juda muhim — slaydga sig'ishi kerak):
- "title": 3-7 so'z, oxirida nuqta yo'q.
- "kicker": 1-2 so'zli bo'lim yorlig'i (masalan "Tarix", "Asosiy tushuncha").
- "points": har birida "title" (1-4 so'z) va "text" (10-20 so'z, aniq fakt yoki tushuntirish).
- "statement": 12-25 so'z (faqat statement layoutda), points'da 1 ta qo'shimcha izoh.
- "image_query": INGLIZ tilida 2-4 so'z, aniq vizual narsa (masalan "solar panels field").
- Aniq raqamlar, yillar, misollar keltir; umumiy "suv" gaplar yozma.

Shuningdek:
- "subtitle": titul uchun 4-9 so'zli izoh.
- "agenda": {m} ta qisqa (2-5 so'z) reja bandi — kontent slaydlar tartibida.
- "conclusion": 3 ta xulosa, har biri 10-18 so'z.
- "palette": mavzu kayfiyatiga mos bittasi: {", ".join(PALETTE_NAMES)}
  (tabiat/ekologiya/qishloq — forest; dengiz/suv/texnologiya — ocean yoki teal; tarix/madaniyat — terracotta;
   tibbiyot/biologiya — teal; adabiyot/san'at — berry; huquq/iqtisod/siyosat — midnight yoki graphite).
- "labels" AYNAN {lang}: agenda="Reja", conclusion="Xulosa", thanks="E'tiboringiz uchun rahmat!", author="Tayyorladi".
- "title_image_query": titul uchun INGLIZ tilida 2-4 so'z.

Faqat JSON:
{{
  "title": "...", "subtitle": "...", "palette": "...", "title_image_query": "...",
  "labels": {{"agenda": "", "conclusion": "", "thanks": "", "author": ""}},
  "agenda": ["..."],
  "slides": [
    {{"kicker": "...", "title": "...", "layout": "cards",
      "points": [{{"title": "...", "text": "..."}}], "statement": "", "image_query": "..."}}
  ],
  "conclusion": ["..."]
}}"""

    try:
        data = _gemini_json(_pick_model(order), prompt)
    except Exception:
        data = _gemini_json(config.MODEL_SIMPLE, prompt)

    data.setdefault("title", order.get("topic", ""))
    slides = [sl for sl in (data.get("slides") or []) if isinstance(sl, dict)]
    data["slides"] = _fix_layouts(slides, want_images)
    if (data.get("palette") or "").lower() not in PALETTE_NAMES:
        data["palette"] = PALETTE_NAMES[sum(map(ord, order.get("topic", "x"))) % len(PALETTE_NAMES)]

    # Rasmlar (faqat belgilangan bo'lsa): titul + image_text slaydlar, ko'pi bilan 8 ta
    data["title_image"] = None
    for sl in data["slides"]:
        sl["image_path"] = None
    if want_images:
        data["title_image"], data["title_image_credit"] = fetch_image_credit(
            data.get("title_image_query") or data["title"])
        budget = 7
        for sl in data["slides"]:
            if sl["layout"] == "image_text" and budget > 0:
                sl["image_path"], sl["image_credit"] = fetch_image_credit(
                    sl.get("image_query") or data["title"])
                budget -= 1
                if not sl["image_path"]:
                    sl["layout"] = "cards"
    return data


# ---------- RASMLAR: Pexels (real foto) -> zaxira Openverse ----------

def _save_image(content: bytes):
    """Baytlarni JPEG faylga saqlaydi; (path, kengligi) qaytaradi."""
    from io import BytesIO
    from PIL import Image
    im = Image.open(BytesIO(content)).convert("RGB")
    w = im.size[0]
    im.thumbnail((1800, 1800))
    fd, path = tempfile.mkstemp(suffix=".jpg")
    os.close(fd)
    im.save(path, "JPEG", quality=88)
    return path, w


def _pexels(query: str):
    """Pexels'dan gorizontal real foto. (path, credit) yoki (None, None)."""
    if not config.PEXELS_API_KEY or not query:
        return None, None
    try:
        with httpx.Client(timeout=15, follow_redirects=True) as client:
            r = client.get("https://api.pexels.com/v1/search",
                           params={"query": query, "orientation": "landscape",
                                   "per_page": 5, "size": "large"},
                           headers={"Authorization": config.PEXELS_API_KEY})
            r.raise_for_status()
            for ph in r.json().get("photos") or []:
                src = (ph.get("src") or {})
                url = src.get("large2x") or src.get("large") or src.get("original")
                if not url:
                    continue
                try:
                    ir = client.get(url)
                    ir.raise_for_status()
                    path, _ = _save_image(ir.content)
                    who = (ph.get("photographer") or "").strip()
                    return path, (f"Foto: {who} / Pexels" if who else "Foto: Pexels")
                except Exception:
                    continue
    except Exception as e:
        print("PEXELS XATO:", e)
    return None, None


def _pixabay(query: str):
    """Pixabay'dan gorizontal real foto. (path, credit) yoki (None, None)."""
    if not config.PIXABAY_API_KEY or not query:
        return None, None
    try:
        with httpx.Client(timeout=15, follow_redirects=True) as client:
            r = client.get("https://pixabay.com/api/", params={
                "key": config.PIXABAY_API_KEY, "q": query[:100], "image_type": "photo",
                "orientation": "horizontal", "safesearch": "true", "per_page": 5,
                "min_width": 1000})
            r.raise_for_status()
            for hit in r.json().get("hits") or []:
                url = hit.get("largeImageURL") or hit.get("webformatURL")
                if not url:
                    continue
                try:
                    ir = client.get(url)
                    ir.raise_for_status()
                    path, _ = _save_image(ir.content)
                    who = (hit.get("user") or "").strip()
                    return path, (f"Foto: {who} / Pixabay" if who else "Foto: Pixabay")
                except Exception:
                    continue
    except Exception as e:
        print("PIXABAY XATO:", e)
    return None, None


def _wikimedia(query: str):
    """Wikimedia Commons (kalitsiz): aniq joy, shaxs, tarixiy mavzular uchun kuchli.
    (path, credit) yoki (None, None)."""
    if not query:
        return None, None
    ua = {"User-Agent": "TalabaAI/1.0 (https://talaba-bot-6n8k.onrender.com; student helper)"}
    try:
        with httpx.Client(timeout=15, follow_redirects=True) as client:
            r = client.get("https://commons.wikimedia.org/w/api.php", headers=ua, params={
                "action": "query", "format": "json", "generator": "search",
                "gsrsearch": f"{query} filetype:bitmap", "gsrnamespace": 6, "gsrlimit": 8,
                "prop": "imageinfo", "iiprop": "url|size|extmetadata", "iiurlwidth": 1600})
            r.raise_for_status()
            pages = sorted((r.json().get("query") or {}).get("pages", {}).values(),
                           key=lambda p: p.get("index", 99))
            for pg in pages:
                ii = (pg.get("imageinfo") or [{}])[0]
                w, h = ii.get("width", 0), ii.get("height", 0)
                if w < 900 or h == 0 or w / h < 1.1:          # kichik yoki tik rasm — o'tkazamiz
                    continue
                url = ii.get("thumburl") or ii.get("url")
                if not url:
                    continue
                try:
                    ir = client.get(url, headers=ua)
                    ir.raise_for_status()
                    path, _ = _save_image(ir.content)
                    meta = ii.get("extmetadata") or {}
                    artist = re.sub(r"<[^>]+>", "", (meta.get("Artist") or {}).get("value", "")).strip()
                    lic = (meta.get("LicenseShortName") or {}).get("value", "").strip()
                    artist = artist[:40]
                    credit = "Foto: " + (artist + " / " if artist else "") + "Wikimedia Commons"
                    if lic:
                        credit += f" ({lic})"
                    return path, credit
                except Exception:
                    continue
    except Exception as e:
        print("WIKIMEDIA XATO:", e)
    return None, None


def _openverse(query: str):
    """Zaxira: Openverse (kalitsiz). (path, credit) yoki (None, None)."""
    if not query:
        return None, None
    ua = {"User-Agent": "TalabaBot/1.0 (student document helper)"}
    try:
        url = "https://api.openverse.org/v1/images/?" + urllib.parse.urlencode({
            "q": query, "page_size": 8, "license_type": "all", "mature": "false",
            "aspect_ratio": "wide",
        })
        with httpx.Client(timeout=12, follow_redirects=True) as client:
            r = client.get(url, headers=ua)
            r.raise_for_status()
            fallback = None
            for item in r.json().get("results", []) or []:
                credit = (f"Foto: {item.get('creator')} / Openverse" if item.get("creator")
                          else "Foto: Openverse")
                for img_src in (item.get("url"), item.get("thumbnail")):
                    if not img_src:
                        continue
                    try:
                        ir = client.get(img_src, headers=ua)
                        ir.raise_for_status()
                        if len(ir.content) > 15_000_000:
                            continue
                        path, w = _save_image(ir.content)
                        if w >= 900:
                            return path, credit
                        if fallback is None:
                            fallback = (path, credit)
                        break
                    except Exception:
                        continue
            if fallback:
                return fallback
    except Exception as e:
        print("OPENVERSE XATO:", e)
    return None, None


def fetch_image_credit(query: str):
    """Real foto qidirish tartibi: Pixabay -> Pexels -> Wikimedia Commons -> Openverse.
    Kaliti yo'q manbalar o'z-o'zidan o'tkazib yuboriladi. (path, credit) qaytaradi."""
    for src in (_pixabay, _pexels, _wikimedia, _openverse):
        path, credit = src(query)
        if path:
            return path, credit
    return None, None


def fetch_image(query: str):
    """Eski interfeys: faqat fayl yo'li."""
    return fetch_image_credit(query)[0]


# ---------- UMUMIY ----------

def generate(order: dict) -> dict:
    """Turga qarab matn yoki slayd yaratadi."""
    if order.get("type") in ("slayd", "canva"):
        return generate_slides(order)
    return generate_document(order)
