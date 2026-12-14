"""
docmaker.py — AI matndan chiroyli Word (.docx) va PowerPoint (.pptx) fayl yasaydi.

generator.py quyidagi ko'rinishdagi ma'lumot beradi (content dict):

Word uchun (referat/mustaqil ish/kurs ishi/esse):
{
  "title": "Mavzu nomi",
  "plan": ["1. Kirish", "2. ...", "3. Xulosa"],
  "sections": [
      {"heading": "Kirish", "body": "uzun matn..."},
      ...
  ],
  "references": ["1. Muallif. Kitob. 2024", ...]
}

Slayd uchun (slayd/canva):
{
  "title": "Mavzu nomi",
  "slides": [
      {"title": "Slayd sarlavhasi", "bullets": ["punkt 1", "punkt 2"], "image_path": "/tmp/x.jpg" yoki None},
      ...
  ]
}
"""

from docx import Document
from docx.shared import Pt, Cm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.section import WD_SECTION
from docx.oxml.ns import qn

from pptx import Presentation
from pptx.util import Inches, Pt as PptPt, Emu
from pptx.dml.color import RGBColor as PptColor
from pptx.enum.text import PP_ALIGN

from docx.oxml import OxmlElement

import datetime
import os


# Titul va sarlavhalar ish tiliga mos bo'lsin (ilgari hammasi o'zbekcha edi).
# Qoraqalpoq va turkman so'zlarini bir tekshirib chiqing.
LABELS = {
    "uz": {"org": "O'ZBEKISTON RESPUBLIKASI OLIY TA'LIM MUASSASASI", "topic": "Mavzu",
           "subject": "Fan", "by": "Bajardi", "plan": "REJA",
           "refs": "FOYDALANILGAN ADABIYOTLAR",
           "types": {"referat": "REFERAT", "mustaqil": "MUSTAQIL ISH",
                     "kurs": "KURS ISHI", "esse": "ESSE"}},
    "kaa": {"org": "ÓZBEKSTAN RESPUBLIKASÍ JOQARÍ BILIMLENDIRIW MEKEMESI", "topic": "Tema",
            "subject": "Pán", "by": "Orınlaǵan", "plan": "JOBA",
            "refs": "PAYDALANÍLǴAN ÁDEBIYATLAR",
            "types": {"referat": "REFERAT", "mustaqil": "ÓZBETINSHE JUMÍS",
                      "kurs": "KURS JUMÍSÍ", "esse": "ESSE"}},
    "ru": {"org": "ВЫСШЕЕ УЧЕБНОЕ ЗАВЕДЕНИЕ РЕСПУБЛИКИ УЗБЕКИСТАН", "topic": "Тема",
           "subject": "Предмет", "by": "Выполнил(а)", "plan": "ПЛАН",
           "refs": "СПИСОК ИСПОЛЬЗОВАННОЙ ЛИТЕРАТУРЫ",
           "types": {"referat": "РЕФЕРАТ", "mustaqil": "САМОСТОЯТЕЛЬНАЯ РАБОТА",
                     "kurs": "КУРСОВАЯ РАБОТА", "esse": "ЭССЕ"}},
    "kk": {"org": "ӨЗБЕКСТАН РЕСПУБЛИКАСЫНЫҢ ЖОҒАРЫ ОҚУ ОРНЫ", "topic": "Тақырып",
           "subject": "Пән", "by": "Орындаған", "plan": "ЖОСПАР",
           "refs": "ПАЙДАЛАНЫЛҒАН ӘДЕБИЕТТЕР",
           "types": {"referat": "РЕФЕРАТ", "mustaqil": "ӨЗІНДІК ЖҰМЫС",
                     "kurs": "КУРСТЫҚ ЖҰМЫС", "esse": "ЭССЕ"}},
    "ky": {"org": "ӨЗБЕКСТАН РЕСПУБЛИКАСЫНЫН ЖОГОРКУ ОКУУ ЖАЙЫ", "topic": "Тема",
           "subject": "Сабак", "by": "Аткарган", "plan": "ПЛАН",
           "refs": "КОЛДОНУЛГАН АДАБИЯТТАР",
           "types": {"referat": "РЕФЕРАТ", "mustaqil": "ӨЗ АЛДЫНЧА ИШ",
                     "kurs": "КУРСТУК ИШ", "esse": "ЭССЕ"}},
    "en": {"org": "HIGHER EDUCATION INSTITUTION OF THE REPUBLIC OF UZBEKISTAN",
           "topic": "Topic", "subject": "Subject", "by": "Completed by",
           "plan": "CONTENTS", "refs": "REFERENCES",
           "types": {"referat": "REPORT", "mustaqil": "INDEPENDENT WORK",
                     "kurs": "COURSE WORK", "esse": "ESSAY"}},
    "tk": {"org": "ÖZBEGISTAN RESPUBLIKASYNYŇ ÝOKARY OKUW MEKDEBI", "topic": "Tema",
           "subject": "Ders", "by": "Ýerine ýetiren", "plan": "MEÝILNAMA",
           "refs": "PEÝDALANYLAN EDEBIÝATLAR",
           "types": {"referat": "REFERAT", "mustaqil": "GARAŞSYZ IŞ",
                     "kurs": "KURS IŞI", "esse": "ESSE"}},
}


def _labels(order: dict) -> dict:
    return LABELS.get(order.get("language", "uz"), LABELS["uz"])


def _add_page_numbers(section):
    """Pastki o'rtada bet raqami (Word o'zi hisoblaydi)."""
    p = section.footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run()
    for tag, text in (("begin", None), (None, "PAGE"), ("end", None)):
        if tag:
            el = OxmlElement("w:fldChar")
            el.set(qn("w:fldCharType"), tag)
        else:
            el = OxmlElement("w:instrText")
            el.set(qn("xml:space"), "preserve")
            el.text = text
        run._r.append(el)
    section.different_first_page_header_footer = True  # titulda raqam yo'q


# ---------- WORD ----------

def _set_cell_font(paragraph, text, size=14, bold=False, align=None,
                   color=None, font="Times New Roman"):
    run = paragraph.add_run(text)
    run.font.name = font
    run.font.size = Pt(size)
    run.font.bold = bold
    if color:
        run.font.color.rgb = RGBColor(*color)
    # Kirill/lotin uchun ham shrift
    r = run._element
    r.rPr.rFonts.set(qn('w:eastAsia'), font)
    if align is not None:
        paragraph.alignment = align
    return run


def build_docx(order: dict, content: dict, out_path: str,
               org_name: str = "", city: str = "Nukus") -> str:
    """
    order: {"type","subject","topic","student_name","language","pages","extra"}
    """
    doc = Document()

    # Standart shrift (butun hujjat)
    style = doc.styles['Normal']
    style.font.name = 'Times New Roman'
    style.font.size = Pt(14)
    style.element.rPr.rFonts.set(qn('w:eastAsia'), 'Times New Roman')

    # Varaq o'lchami
    sec = doc.sections[0]
    sec.top_margin = Cm(2)
    sec.bottom_margin = Cm(2)
    sec.left_margin = Cm(3)
    sec.right_margin = Cm(1.5)
    _add_page_numbers(sec)
    L = _labels(order)

    # ---- TITUL VARAQ ----
    doc_type_label = L["types"].get(order.get("type"), (order.get("type") or "").upper())

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _set_cell_font(p, (org_name or L["org"]),
                   size=14, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER)

    for _ in range(6):
        doc.add_paragraph()

    p = doc.add_paragraph()
    _set_cell_font(p, doc_type_label, size=28, bold=True,
                   align=WD_ALIGN_PARAGRAPH.CENTER)

    p = doc.add_paragraph()
    _set_cell_font(p, L["topic"] + ": " + content.get("title", order.get("topic", "")),
                   size=18, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER)

    p = doc.add_paragraph()
    _set_cell_font(p, L["subject"] + ": " + order.get("subject", ""),
                   size=14, align=WD_ALIGN_PARAGRAPH.CENTER)

    for _ in range(8):
        doc.add_paragraph()

    # Bajardi (agar ism bo'lsa)
    student = (order.get("student_name") or "").strip()
    if student:
        p = doc.add_paragraph()
        _set_cell_font(p, L["by"] + ": " + student, size=14,
                       align=WD_ALIGN_PARAGRAPH.RIGHT)

    p = doc.add_paragraph()
    _set_cell_font(p, f"{city} — {datetime.date.today().year}",
                   size=14, align=WD_ALIGN_PARAGRAPH.CENTER)

    doc.add_page_break()

    # ---- REJA ----
    plan = content.get("plan") or []
    if plan:
        p = doc.add_paragraph()
        _set_cell_font(p, L["plan"], size=16, bold=True,
                       align=WD_ALIGN_PARAGRAPH.CENTER)
        doc.add_paragraph()
        for i, item in enumerate(plan, 1):
            pp = doc.add_paragraph()
            item = str(item).lstrip("0123456789. ")
            _set_cell_font(pp, f"{i}. {item}", size=14)
            pp.paragraph_format.space_after = Pt(6)
        doc.add_page_break()

    # ---- BO'LIMLAR ----
    for section in content.get("sections", []):
        heading = section.get("heading", "")
        body = section.get("body", "")
        if heading:
            hp = doc.add_paragraph()
            _set_cell_font(hp, heading, size=15, bold=True)
            hp.paragraph_format.space_before = Pt(12)
            hp.paragraph_format.space_after = Pt(6)
        for para in str(body).split("\n"):
            para = para.strip()
            if not para:
                continue
            bp = doc.add_paragraph()
            _set_cell_font(bp, para, size=14, align=WD_ALIGN_PARAGRAPH.JUSTIFY)
            bp.paragraph_format.first_line_indent = Cm(1.25)
            bp.paragraph_format.line_spacing = 1.5
            bp.paragraph_format.space_after = Pt(6)
        # Rasm (foydalanuvchi "Rasm qo'shish"ni belgilagan bo'lsa)
        img_path = section.get("image_path")
        if img_path and os.path.exists(img_path):
            try:
                pic_p = doc.add_paragraph()
                pic_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                pic = pic_p.add_run().add_picture(img_path, width=Cm(12))
                max_h = Cm(12)  # juda baland rasm butun betni egallamasin
                if pic.height > max_h:
                    ratio = max_h / pic.height
                    pic.height = max_h
                    pic.width = int(pic.width * ratio)
                pic_p.paragraph_format.space_before = Pt(6)
                credit = (section.get("image_credit") or "").strip()
                if credit:  # litsenziya muallifni ko'rsatishni talab qiladi
                    cp = doc.add_paragraph()
                    _set_cell_font(cp, credit, size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
                pic_p.paragraph_format.space_after = Pt(10)
            except Exception:
                pass

    # ---- ADABIYOTLAR ----
    refs = content.get("references") or []
    if refs:
        doc.add_page_break()
        rp = doc.add_paragraph()
        _set_cell_font(rp, L["refs"], size=15, bold=True,
                       align=WD_ALIGN_PARAGRAPH.CENTER)
        doc.add_paragraph()
        for i, ref in enumerate(refs, 1):
            ref = str(ref).lstrip("0123456789. ")
            rr = doc.add_paragraph()
            _set_cell_font(rr, f"{i}. {ref}", size=14)
            rr.paragraph_format.space_after = Pt(4)

    doc.save(out_path)
    return out_path


# ---------- POWERPOINT ----------

# Rang palitrasi (ko'k-zamonaviy)
BG = PptColor(0x0F, 0x17, 0x2A)        # to'q ko'k fon
ACCENT = PptColor(0x3B, 0x82, 0xF6)    # yorqin ko'k
LIGHT = PptColor(0xF8, 0xFA, 0xFC)     # oq matn
MUTED = PptColor(0xCB, 0xD5, 0xE1)     # kulrang matn


def _fill_bg(slide, color):
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = color


def build_pptx(order: dict, content: dict, out_path: str,
               org_name: str = "") -> str:
    prs = Presentation()
    prs.slide_width = Inches(13.333)   # 16:9
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    SW = prs.slide_width
    SH = prs.slide_height

    # ---- TITUL SLAYD ----
    s = prs.slides.add_slide(blank)
    _fill_bg(s, BG)
    # Accent chiziq
    bar = s.shapes.add_shape(1, Inches(0), Inches(3.3), SW, Inches(0.08))
    bar.fill.solid(); bar.fill.fore_color.rgb = ACCENT; bar.line.fill.background()

    tb = s.shapes.add_textbox(Inches(0.8), Inches(2.4), SW - Inches(1.6), Inches(1.6))
    tf = tb.text_frame; tf.word_wrap = True
    p = tf.paragraphs[0]; p.alignment = PP_ALIGN.CENTER
    r = p.add_run(); r.text = content.get("title", order.get("topic", ""))
    r.font.size = PptPt(40); r.font.bold = True; r.font.color.rgb = LIGHT
    r.font.name = "Arial"

    sub = s.shapes.add_textbox(Inches(0.8), Inches(3.5), SW - Inches(1.6), Inches(1.2))
    stf = sub.text_frame; stf.word_wrap = True
    sp = stf.paragraphs[0]; sp.alignment = PP_ALIGN.CENTER
    parts = []
    if order.get("subject"):
        parts.append(order["subject"])
    if (order.get("student_name") or "").strip():
        parts.append(order["student_name"])
    sr = sp.add_run(); sr.text = "  •  ".join(parts) if parts else (org_name or "")
    sr.font.size = PptPt(18); sr.font.color.rgb = MUTED; sr.font.name = "Arial"

    # ---- KONTENT SLAYDLAR ----
    for sl in content.get("slides", []):
        s = prs.slides.add_slide(blank)
        _fill_bg(s, BG)

        img_path = sl.get("image_path")
        has_img = img_path and os.path.exists(img_path)

        # Sarlavha
        title_w = Inches(7.2) if has_img else (SW - Inches(1.6))
        tb = s.shapes.add_textbox(Inches(0.7), Inches(0.5), title_w, Inches(1.1))
        tf = tb.text_frame; tf.word_wrap = True
        p = tf.paragraphs[0]
        r = p.add_run(); r.text = sl.get("title", "")
        r.font.size = PptPt(30); r.font.bold = True; r.font.color.rgb = ACCENT
        r.font.name = "Arial"

        # Punktlar
        box = s.shapes.add_textbox(Inches(0.8), Inches(1.8), title_w - Inches(0.2),
                                   SH - Inches(2.3))
        bf = box.text_frame; bf.word_wrap = True
        first = True
        for bullet in sl.get("bullets", []):
            para = bf.paragraphs[0] if first else bf.add_paragraph()
            first = False
            run = para.add_run(); run.text = "•  " + str(bullet)
            run.font.size = PptPt(20); run.font.color.rgb = LIGHT
            run.font.name = "Arial"
            para.space_after = PptPt(12)

        # Rasm (o'ngda)
        if has_img:
            try:
                pic = s.shapes.add_picture(img_path, Inches(8.3), Inches(1.6),
                                           width=Inches(4.3))
                max_h = Inches(5.0)  # rasm slayddan chiqib ketmasin
                if pic.height > max_h:
                    ratio = max_h / pic.height
                    pic.height = max_h
                    pic.width = int(pic.width * ratio)
                credit = (sl.get("image_credit") or "").strip()
                if credit:  # litsenziya muallifni ko'rsatishni talab qiladi
                    cb = s.shapes.add_textbox(Inches(8.3), pic.top + pic.height + Inches(0.05),
                                              Inches(4.3), Inches(0.5))
                    cb.text_frame.word_wrap = True
                    cr = cb.text_frame.paragraphs[0].add_run()
                    cr.text = credit
                    cr.font.size = PptPt(9); cr.font.color.rgb = MUTED; cr.font.name = "Arial"
            except Exception:
                pass

    prs.save(out_path)
    return out_path


# ---------- TEST (mock) ----------
if __name__ == "__main__":
    mock_word = {
        "title": "Sun'iy intellektning zamonaviy jamiyatdagi o'rni",
        "plan": ["1. Kirish", "2. Sun'iy intellekt tushunchasi",
                 "3. Amaliy qo'llanilishi", "4. Xulosa"],
        "sections": [
            {"heading": "Kirish",
             "body": "Sun'iy intellekt bugungi kunda hayotimizning ajralmas qismiga aylandi. "
                     "Ushbu ishda uning asosiy tushunchalari va qo'llanilishi ko'rib chiqiladi."},
            {"heading": "Sun'iy intellekt tushunchasi",
             "body": "Sun'iy intellekt — bu inson aqliga xos vazifalarni bajara oladigan "
                     "kompyuter tizimlari. U mashinali o'rganish asosida ishlaydi.\n"
                     "Hozirgi kunda u tibbiyot, ta'lim va sanoatda keng qo'llaniladi."},
            {"heading": "Xulosa",
             "body": "Xulosa qilib aytganda, sun'iy intellekt kelajak texnologiyasidir."},
        ],
        "references": ["Russell S. Artificial Intelligence. 2021",
                       "Goodfellow I. Deep Learning. 2016"],
    }
    order_word = {"type": "referat", "subject": "Informatika",
                  "topic": mock_word["title"], "student_name": "Xojaniyazov Qilichbek",
                  "language": "uz", "pages": 10, "extra": ""}
    build_docx(order_word, mock_word, "test_referat.docx")
    print("Word OK -> test_referat.docx")

    mock_slide = {
        "title": "Sun'iy intellekt",
        "slides": [
            {"title": "Sun'iy intellekt nima?",
             "bullets": ["Inson aqliga xos vazifalar", "Mashinali o'rganish", "Katta ma'lumot"],
             "image_path": None},
            {"title": "Qo'llanilishi",
             "bullets": ["Tibbiyot", "Ta'lim", "Sanoat", "Transport"],
             "image_path": None},
        ],
    }
    order_slide = {"type": "slayd", "subject": "Informatika",
                   "topic": mock_slide["title"], "student_name": "",
                   "language": "uz", "pages": 10, "extra": ""}
    build_pptx(order_slide, mock_slide, "test_slayd.pptx")
    print("PPTX OK -> test_slayd.pptx")
