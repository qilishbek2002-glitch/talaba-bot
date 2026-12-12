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

import datetime
import os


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
               org_name: str = "", card_owner: str = "") -> str:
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

    # ---- TITUL VARAQ ----
    # Tilga oid so'zlar: Gemini "labels" bergan bo'lsa shundan, bo'lmasa o'zbekcha zaxira
    labels = content.get("labels") or {}

    def L(key, default):
        v = labels.get(key)
        return v.strip() if isinstance(v, str) and v.strip() else default

    doc_type_label = L("type", {
        "referat": "REFERAT",
        "mustaqil": "MUSTAQIL ISH",
        "kurs": "KURS ISHI",
        "esse": "ESSE",
    }.get(order.get("type"), order.get("type", "").upper()))

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _set_cell_font(p, (org_name or "O'ZBEKISTON RESPUBLIKASI OLIY TA'LIM MUASSASASI"),
                   size=14, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER)

    for _ in range(6):
        doc.add_paragraph()

    p = doc.add_paragraph()
    _set_cell_font(p, doc_type_label, size=28, bold=True,
                   align=WD_ALIGN_PARAGRAPH.CENTER)

    p = doc.add_paragraph()
    _set_cell_font(p, L("topic", "Mavzu") + ": " + content.get("title", order.get("topic", "")),
                   size=18, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER)

    p = doc.add_paragraph()
    _set_cell_font(p, L("subject", "Fan") + ": " + order.get("subject", ""),
                   size=14, align=WD_ALIGN_PARAGRAPH.CENTER)

    for _ in range(8):
        doc.add_paragraph()

    # Bajardi (agar ism bo'lsa)
    student = (order.get("student_name") or "").strip()
    if student:
        p = doc.add_paragraph()
        _set_cell_font(p, L("author", "Bajardi") + ": " + student, size=14,
                       align=WD_ALIGN_PARAGRAPH.RIGHT)

    p = doc.add_paragraph()
    _set_cell_font(p, "Nukus — " + str(datetime.date.today().year),
                   size=14, align=WD_ALIGN_PARAGRAPH.CENTER)

    doc.add_page_break()

    # ---- REJA ----
    plan = content.get("plan") or []
    if plan:
        p = doc.add_paragraph()
        _set_cell_font(p, L("plan", "REJA"), size=16, bold=True,
                       align=WD_ALIGN_PARAGRAPH.CENTER)
        doc.add_paragraph()
        for item in plan:
            pp = doc.add_paragraph()
            _set_cell_font(pp, item, size=14)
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
        # Rasm (agar shu bo'limga biriktirilgan bo'lsa)
        img_path = section.get("image_path")
        if img_path and os.path.exists(img_path):
            try:
                pic_p = doc.add_paragraph()
                pic_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                pic_p.add_run().add_picture(img_path, width=Cm(12))
                pic_p.paragraph_format.space_before = Pt(6)
                pic_p.paragraph_format.space_after = Pt(10)
            except Exception:
                pass

    # ---- ADABIYOTLAR ----
    refs = content.get("references") or []
    if refs:
        doc.add_page_break()
        rp = doc.add_paragraph()
        _set_cell_font(rp, L("references", "FOYDALANILGAN ADABIYOTLAR"), size=15, bold=True,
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
                s.shapes.add_picture(img_path, Inches(8.3), Inches(1.6),
                                     width=Inches(4.3))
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
    build_docx(order_word, mock_word, "/home/claude/talaba_bot/test_referat.docx")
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
    build_pptx(order_slide, mock_slide, "/home/claude/talaba_bot/test_slayd.pptx")
    print("PPTX OK -> test_slayd.pptx")
