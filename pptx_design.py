"""
pptx_design.py — zamonaviy, "editorial" uslubdagi taqdimot yasovchi.

Tuzilma ("sendvich"): to'q titul -> (reja) -> oq kontent slaydlar -> to'q xulosa -> rahmat.
Kontent layoutlari: cards, image_text, steps, statement — ketma-ket takrorlanmaydi.
Rang: mavzuga mos palitra (generator tanlaydi), shriftlar: Cambria (sarlavha) + Calibri (matn).

content (generator.generate_slides dan):
{
  "title", "subtitle", "palette",
  "labels": {"agenda","conclusion","thanks","author"},
  "agenda": [..],
  "slides": [{"kicker","title","layout","points":[{"title","text"}],"statement","image_path"}],
  "conclusion": [..],
  "title_image": "/tmp/x.jpg" | None
}
Eski format (slides[].bullets) ham qabul qilinadi.
"""
import os
import tempfile

from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR

HEAD = "Cambria"
BODY = "Calibri"
SW, SH = 13.333, 7.5

# dark: titul/xulosa foni, accent: asosiy urg'u, accent2: ikkinchi urg'u,
# tint: kartochka foni, ink: matn, muted: ikkinchi darajali matn
PALETTES = {
    "midnight":   dict(dark="161D45", accent="4652C7", accent2="F2A541", tint="EEF0FB"),
    "forest":     dict(dark="17362A", accent="2E7D50", accent2="B5CC5E", tint="EDF5EE"),
    "ocean":      dict(dark="0B2A3C", accent="1C7293", accent2="5CC2C9", tint="E8F3F6"),
    "terracotta": dict(dark="3A211B", accent="B5513F", accent2="E0A848", tint="F8EFEB"),
    "berry":      dict(dark="3B1A2C", accent="8E3B62", accent2="E39BB6", tint="F7EDF2"),
    "teal":       dict(dark="0E3836", accent="0F8A8A", accent2="F29E4C", tint="E6F4F3"),
    "cherry":     dict(dark="2E0B12", accent="A3122A", accent2="E8B04B", tint="FAEDEF"),
    "graphite":   dict(dark="1F252D", accent="3E5C76", accent2="E07A5F", tint="EEF1F4"),
}
INK = "1F2430"
MUTED = "5B6475"
LIGHT_TXT = "D4DAE8"
WHITE = "FFFFFF"


def _c(h):
    return RGBColor.from_string(h)


# ---------------- primitivlar ----------------

def _bg(s, color):
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = _c(color)


def _shape(s, kind, x, y, w, h, fill=None, line=None, line_w=1.5, radius=None):
    sh = s.shapes.add_shape(kind, Inches(x), Inches(y), Inches(w), Inches(h))
    if fill:
        sh.fill.solid()
        sh.fill.fore_color.rgb = _c(fill)
    else:
        sh.fill.background()
    if line:
        sh.line.color.rgb = _c(line)
        sh.line.width = Pt(line_w)
    else:
        sh.line.fill.background()
    sh.shadow.inherit = False
    if radius is not None and kind == MSO_SHAPE.ROUNDED_RECTANGLE:
        sh.adjustments[0] = radius
    return sh


def _text(s, x, y, w, h, text, size, color=INK, font=BODY, bold=False, italic=False,
          align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, line_spacing=None):
    tb = s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = anchor
    p = tf.paragraphs[0]
    p.alignment = align
    if line_spacing:
        p.line_spacing = line_spacing
    r = p.add_run()
    r.text = text or ""
    f = r.font
    f.name, f.size, f.bold, f.italic = font, Pt(size), bold, italic
    f.color.rgb = _c(color)
    return tb


def _rich(s, x, y, w, h, parts, anchor=MSO_ANCHOR.TOP, align=PP_ALIGN.LEFT):
    """parts: [(text, size, color, font, bold, space_after_pt)] — har biri alohida xatboshi."""
    tb = s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = anchor
    first = True
    for text, size, color, font, bold, after in parts:
        if not text:
            continue
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        p.alignment = align
        p.space_after = Pt(after)
        r = p.add_run()
        r.text = text
        r.font.name, r.font.size, r.font.bold = font, Pt(size), bold
        r.font.color.rgb = _c(color)
    return tb


def _badge(s, x, y, d, label, fill, color=WHITE, size=None):
    o = _shape(s, MSO_SHAPE.OVAL, x, y, d, d, fill=fill)
    tf = o.text_frame
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    r = p.add_run()
    r.text = str(label)
    r.font.name, r.font.bold = HEAD, True
    r.font.size = Pt(size or max(12, int(d * 30)))
    r.font.color.rgb = _c(color)
    return o


def _fit(text, steps):
    """steps: [(max_chars, size), ...] — matn uzunligiga qarab shrift o'lchami."""
    n = len(text or "")
    for mx, sz in steps:
        if n <= mx:
            return sz
    return steps[-1][1]


def _picture(s, path, x, y, w, h, rounded=False):
    """Rasmni joy nisbatiga qirqib (cover), kerak bo'lsa burchaklarini yumaloqlab qo'yadi."""
    if not path or not os.path.exists(path):
        return False
    try:
        from PIL import Image, ImageDraw
        im = Image.open(path).convert("RGB")
        target = w / h
        iw, ih = im.size
        if iw / ih > target:
            nw = int(ih * target)
            im = im.crop(((iw - nw) // 2, 0, (iw - nw) // 2 + nw, ih))
        else:
            nh = int(iw / target)
            im = im.crop((0, (ih - nh) // 2, iw, (ih - nh) // 2 + nh))
        px_w = min(1600, im.size[0])
        im = im.resize((px_w, int(px_w / target)))
        if rounded:
            im = im.convert("RGBA")
            mask = Image.new("L", im.size, 0)
            rad = int(im.size[0] * 0.035)
            ImageDraw.Draw(mask).rounded_rectangle([0, 0, im.size[0] - 1, im.size[1] - 1], rad, fill=255)
            im.putalpha(mask)
            fd, out = tempfile.mkstemp(suffix=".png")
            os.close(fd)
            im.save(out, "PNG")
        else:
            fd, out = tempfile.mkstemp(suffix=".jpg")
            os.close(fd)
            im.save(out, "JPEG", quality=88)
        s.shapes.add_picture(out, Inches(x), Inches(y), Inches(w), Inches(h))
        return True
    except Exception as e:
        print("RASM XATO:", e)
        return False


def _footer(s, P, topic, idx, total, dark=False):
    col = LIGHT_TXT if dark else MUTED
    _text(s, 0.7, 6.98, 9.0, 0.3, topic, 10, col)
    _text(s, 11.13, 6.98, 1.5, 0.3, f"{idx} / {total}", 10, col, align=PP_ALIGN.RIGHT)


def _head(s, P, kicker, title, w=11.9, x=0.7):
    if kicker:
        _text(s, x, 0.62, w, 0.35, kicker.upper(), 12, P["accent"], bold=True)
    size = _fit(title, [(38, 32), (60, 28), (90, 24), (999, 22)])
    _text(s, x, 0.98, w, 1.25, title, size, INK, font=HEAD, bold=True, anchor=MSO_ANCHOR.TOP)


def _deco_circles(s, P):
    _shape(s, MSO_SHAPE.OVAL, 9.2, -1.6, 6.0, 6.0, fill=P["accent"])
    _shape(s, MSO_SHAPE.OVAL, 11.1, 4.3, 3.3, 3.3, fill=P["accent2"])
    _shape(s, MSO_SHAPE.OVAL, 8.15, 3.55, 2.1, 2.1, line=P["accent2"], line_w=2.25)


# ---------------- slayd turlari ----------------

def _slide_title(prs, P, c, order):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    _bg(s, P["dark"])
    has_img = _picture(s, c.get("title_image"), 6.67, 0, 6.67, 7.5)
    if has_img and c.get("title_image_credit"):
        cw = min(6.2, 0.3 + 0.068 * len(c["title_image_credit"]))
        _shape(s, MSO_SHAPE.ROUNDED_RECTANGLE, 6.85, 7.05, cw, 0.3, fill=P["dark"], radius=0.5)
        _text(s, 6.95, 7.09, cw - 0.2, 0.24, c["title_image_credit"], 9, LIGHT_TXT)
    if not has_img:
        _deco_circles(s, P)
    tw = 5.5 if has_img else 7.4
    subj = (order.get("subject") or "").strip()
    if subj:
        _text(s, 0.8, 1.45, tw, 0.4, subj.upper(), 13, P["accent2"], bold=True)
    title = c.get("title") or order.get("topic", "")
    size = _fit(title, [(30, 44), (55, 38), (85, 32), (999, 28)])
    _text(s, 0.8, 1.95, tw, 3.0, title, size, WHITE, font=HEAD, bold=True)
    sub = (c.get("subtitle") or "").strip()
    if sub:
        _text(s, 0.8, 5.05, tw, 0.9, sub, 17, LIGHT_TXT)
    name = (order.get("student_name") or "").strip()
    if name:
        lab = (c.get("labels") or {}).get("author") or "Tayyorladi"
        _text(s, 0.8, 6.3, tw, 0.4, f"{lab}: {name}", 14, LIGHT_TXT)


def _slide_agenda(prs, P, c, items, idx, total, topic):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    _bg(s, WHITE)
    _shape(s, MSO_SHAPE.RECTANGLE, 0, 0, 4.4, 7.5, fill=P["tint"])
    lab = (c.get("labels") or {}).get("agenda") or "Reja"
    _text(s, 0.8, 2.7, 3.2, 1.2, lab, 44, P["dark"], font=HEAD, bold=True)
    items = items[:10]
    two = len(items) > 6
    cols = [items[:(len(items) + 1) // 2], items[(len(items) + 1) // 2:]] if two else [items]
    col_w = 3.6 if two else 7.4
    n_rows = max(len(col) for col in cols) or 1
    row_h = min(0.95, 5.6 / n_rows)
    k = 0
    for ci, col in enumerate(cols):
        x0 = 5.0 + ci * 3.95
        for ri, it in enumerate(col):
            k += 1
            y = 0.95 + ri * row_h + (5.6 - n_rows * row_h) / 2
            _badge(s, x0, y, 0.5, k, P["accent"], size=15)
            fs = _fit(it, [(30, 18), (50, 16), (999, 15)]) if two else _fit(it, [(45, 20), (70, 18), (999, 16)])
            _text(s, x0 + 0.7, y - 0.02, col_w - 0.7, row_h, it, fs, INK, anchor=MSO_ANCHOR.TOP)
    _footer(s, P, topic, idx, total)


def _slide_cards(prs, P, sl, idx, total, topic):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    _bg(s, WHITE)
    _head(s, P, sl.get("kicker"), sl.get("title", ""))
    pts = (sl.get("points") or [])[:4] or [{"title": sl.get("title", ""), "text": ""}]
    n = len(pts)
    gap = 0.35
    cw = (11.93 - gap * (n - 1)) / n
    y, ch = 2.5, 3.75
    small = n >= 4
    for i, pt in enumerate(pts):
        x = 0.7 + i * (cw + gap)
        _shape(s, MSO_SHAPE.ROUNDED_RECTANGLE, x, y, cw, ch, fill=P["tint"], radius=0.06)
        _badge(s, x + 0.35, y + 0.35, 0.62, i + 1, P["accent"], size=18)
        t = pt.get("title", "")
        _text(s, x + 0.35, y + 1.2, cw - 0.7, 0.95, t,
              _fit(t, [(22, 17 if small else 20), (40, 16 if small else 18), (999, 15 if small else 16)]),
              INK, font=HEAD, bold=True)
        body = pt.get("text", "")
        _text(s, x + 0.35, y + 2.15, cw - 0.7, ch - 2.4, body,
              _fit(body, [(110, 15 if not small else 14), (999, 14 if not small else 13)]), MUTED)
    _footer(s, P, topic, idx, total)


def _slide_image_text(prs, P, sl, idx, total, topic, right=True):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    _bg(s, WHITE)
    ix = 7.2 if right else 0.7
    tx = 0.7 if right else 6.63
    if _picture(s, sl.get("image_path"), ix, 0.7, 5.43, 6.05, rounded=True) and sl.get("image_credit"):
        cw = min(5.05, 0.3 + 0.068 * len(sl["image_credit"]))
        _shape(s, MSO_SHAPE.ROUNDED_RECTANGLE, ix + 0.18, 6.38, cw, 0.28, fill=P["dark"], radius=0.5)
        _text(s, ix + 0.28, 6.42, cw - 0.2, 0.22, sl["image_credit"], 9, LIGHT_TXT)
    tw = 6.0
    if sl.get("kicker"):
        _text(s, tx, 0.7, tw, 0.35, sl["kicker"].upper(), 12, P["accent"], bold=True)
    t = sl.get("title", "")
    _text(s, tx, 1.06, tw, 1.5, t, _fit(t, [(32, 30), (55, 26), (999, 22)]), INK, font=HEAD, bold=True)
    pts = (sl.get("points") or [])[:4]
    if pts:
        top, bottom = 2.75, 6.75
        rh = (bottom - top) / len(pts)
        for i, pt in enumerate(pts):
            y = top + i * rh
            _shape(s, MSO_SHAPE.OVAL, tx, y + 0.1, 0.2, 0.2, fill=P["accent"])
            body = pt.get("text", "")
            _rich(s, tx + 0.42, y, tw - 0.42, rh - 0.1, [
                (pt.get("title", ""), 17, INK, BODY, True, 3),
                (body, _fit(body, [(90, 15), (999, 14)]), MUTED, BODY, False, 0),
            ])
    _footer(s, P, topic, idx, total)


def _slide_steps(prs, P, sl, idx, total, topic):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    _bg(s, WHITE)
    _head(s, P, sl.get("kicker"), sl.get("title", ""))
    pts = (sl.get("points") or [])[:4] or [{"title": sl.get("title", ""), "text": ""}]
    n = len(pts)
    seg = 11.93 / n
    cy = 3.05
    d = 0.95
    if n > 1:
        first_c = 0.7 + seg / 2
        last_c = 0.7 + seg * (n - 0.5)
        _shape(s, MSO_SHAPE.RECTANGLE, first_c, cy + d / 2 - 0.025, last_c - first_c, 0.05, fill=P["accent2"])
    for i, pt in enumerate(pts):
        cx = 0.7 + seg * (i + 0.5)
        _badge(s, cx - d / 2, cy, d, i + 1, P["accent"], size=24)
        w = seg - 0.4
        t = pt.get("title", "")
        _text(s, cx - w / 2, cy + 1.25, w, 0.8, t, _fit(t, [(22, 19), (40, 17), (999, 15)]),
              INK, font=HEAD, bold=True, align=PP_ALIGN.CENTER)
        body = pt.get("text", "")
        _text(s, cx - w / 2, cy + 2.1, w, 1.7, body, _fit(body, [(90, 15), (999, 14)]),
              MUTED, align=PP_ALIGN.CENTER)
    _footer(s, P, topic, idx, total)


def _slide_statement(prs, P, sl, idx, total, topic):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    _bg(s, P["tint"])
    if sl.get("kicker"):
        _text(s, 1.6, 0.8, 10, 0.35, sl["kicker"].upper(), 12, P["accent"], bold=True)
    _text(s, 0.75, 0.85, 1.2, 1.6, "“", 120, P["accent"], font=HEAD, bold=True)
    st = (sl.get("statement") or sl.get("title") or "").strip()
    _text(s, 1.6, 1.75, 10.2, 3.3, st, _fit(st, [(70, 36), (120, 30), (180, 26), (999, 22)]),
          INK, font=HEAD, italic=True, anchor=MSO_ANCHOR.MIDDLE)
    pts = sl.get("points") or []
    sub = (pts[0].get("text") or pts[0].get("title")) if pts else ""
    if sub:
        _shape(s, MSO_SHAPE.OVAL, 1.6, 5.47, 0.2, 0.2, fill=P["accent"])
        _text(s, 2.0, 5.35, 9.8, 1.0, sub, 16, MUTED)
    _footer(s, P, topic, idx, total)


def _slide_conclusion(prs, P, c, points, idx, total, topic):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    _bg(s, P["dark"])
    lab = (c.get("labels") or {}).get("conclusion") or "Xulosa"
    _text(s, 0.8, 0.75, 11.7, 1.0, lab, 38, WHITE, font=HEAD, bold=True)
    points = [p for p in points if p][:4]
    if points:
        top, bottom = 2.1, 6.6
        rh = (bottom - top) / len(points)
        for i, t in enumerate(points):
            y = top + i * rh
            _badge(s, 0.8, y, 0.6, i + 1, P["accent2"], color=P["dark"], size=18)
            _text(s, 1.7, y + 0.02, 10.8, rh - 0.1, t, _fit(t, [(80, 20), (130, 18), (999, 16)]),
                  LIGHT_TXT)
    _footer(s, P, topic, idx, total, dark=True)


def _slide_thanks(prs, P, c, order):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    _bg(s, P["dark"])
    _deco_circles(s, P)
    lab = (c.get("labels") or {}).get("thanks") or "E'tiboringiz uchun rahmat!"
    _text(s, 0.8, 2.3, 7.6, 2.0, lab, _fit(lab, [(25, 46), (40, 40), (999, 34)]), WHITE,
          font=HEAD, bold=True, anchor=MSO_ANCHOR.BOTTOM)
    _text(s, 0.8, 4.55, 7.4, 1.0, c.get("title") or order.get("topic", ""), 17, LIGHT_TXT)
    name = (order.get("student_name") or "").strip()
    if name:
        _text(s, 0.8, 6.3, 7.4, 0.4, name, 14, P["accent2"], bold=True)


# ---------------- asosiy ----------------

def _normalize(sl):
    """Eski formatni (bullets) yangisiga keltiradi."""
    if not sl.get("points"):
        pts = []
        for b in sl.get("bullets") or []:
            b = str(b)
            if ":" in b and len(b.split(":", 1)[0]) <= 40:
                h, t = b.split(":", 1)
                pts.append({"title": h.strip(), "text": t.strip()})
            else:
                pts.append({"title": b.strip(), "text": ""})
        sl["points"] = pts
    sl["points"] = [{"title": str(p.get("title", "")).strip(), "text": str(p.get("text", "")).strip()}
                    for p in sl["points"] if isinstance(p, dict)]
    return sl


def build_pptx(order: dict, content: dict, out_path: str, org_name: str = "") -> str:
    prs = Presentation()
    prs.slide_width = Inches(SW)
    prs.slide_height = Inches(SH)
    P = PALETTES.get((content.get("palette") or "").lower()) or PALETTES["midnight"]
    topic = content.get("title") or order.get("topic", "")
    slides = [_normalize(dict(sl)) for sl in content.get("slides") or []]
    agenda = content.get("agenda") or [sl.get("title", "") for sl in slides]
    use_agenda = len(slides) >= 3 and agenda
    concl = content.get("conclusion") or []

    total = 1 + (1 if use_agenda else 0) + len(slides) + (1 if concl else 0) + 1
    _slide_title(prs, P, content, order)
    idx = 1
    if use_agenda:
        idx += 1
        _slide_agenda(prs, P, content, [str(a) for a in agenda], idx, total, topic)
    img_right = True
    for sl in slides:
        idx += 1
        lay = sl.get("layout", "cards")
        if lay == "image_text" and sl.get("image_path") and os.path.exists(sl["image_path"]):
            _slide_image_text(prs, P, sl, idx, total, topic, right=img_right)
            img_right = not img_right
        elif lay == "steps":
            _slide_steps(prs, P, sl, idx, total, topic)
        elif lay == "statement":
            _slide_statement(prs, P, sl, idx, total, topic)
        else:
            _slide_cards(prs, P, sl, idx, total, topic)
    if concl:
        idx += 1
        _slide_conclusion(prs, P, content, [str(x) for x in concl], idx, total, topic)
    _slide_thanks(prs, P, content, order)
    prs.save(out_path)
    return out_path
