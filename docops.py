"""PDF editing operations on PyMuPDF documents (no GUI code, so everything here is testable).

Coordinates: page rectangles/points passed in and out are in PyMuPDF "page space": the same space as
annotations and text extraction (unrotated, origin top-left). `displayed_to_page()` converts rectangles
measured on a rotated page as the user sees it.
"""
import datetime
import os
import re

import pymupdf

# ───────────────────────────── helpers ─────────────────────────────

UNICODE_FONTS = [
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "Fonts", "arial.ttf"),
    os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "Fonts", "Nirmala.ttf"),
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]
PAGE_SIZES = {"A3": (842, 1191), "A4": (595, 842), "A5": (420, 595), "Letter": (612, 792), "Legal": (612, 1008),
              "Tabloid": (792, 1224)}


def unicode_font():
    return next((f for f in UNICODE_FONTS if os.path.exists(f)), None)


def is_latin1(text):
    try:
        text.encode("latin-1")
        return True
    except UnicodeEncodeError:
        return False


def parse_ranges(text, count):
    """'1-3, 5, 8-' → [0, 1, 2, 4, 7, …]  (0-based, in the order given)."""
    pages = []
    for part in re.split(r"[,\s]+", text.strip()):
        if not part:
            continue
        m = re.fullmatch(r"(\d*)\s*-\s*(\d*)|(\d+)", part)
        if not m:
            raise ValueError(f"“{part}” isn't a page number or range (use e.g. 1-3, 5).")
        if m.group(3):
            a = b = int(m.group(3))
        else:
            a = int(m.group(1)) if m.group(1) else 1
            b = int(m.group(2)) if m.group(2) else count
        if a < 1 or b > count or a > b:
            raise ValueError(f"Pages must be between 1 and {count}.")
        pages.extend(range(a - 1, b))
    if not pages:
        raise ValueError("Enter the pages, e.g. 1-3, 5.")
    return pages


def displayed_to_page(page, rect):
    """A rectangle measured on the displayed (rotated) page → page space."""
    r = pymupdf.Rect(rect) * page.derotation_matrix
    r.normalize()
    return r


def page_to_displayed(page, rect):
    r = pymupdf.Rect(rect) * page.rotation_matrix
    r.normalize()
    return r


def hex_to_rgb(color):
    """'#RRGGBB' or an (r, g, b) tuple of 0-255/0-1 values → (r, g, b) in 0-1; None stays None."""
    if color is None:
        return None
    if isinstance(color, str):
        c = color.lstrip("#")
        return tuple(int(c[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return tuple(v / 255 if max(color) > 1 else v for v in color)


def _text_font_args(text):
    """Font arguments for insert_text/insert_textbox: base-14 Helvetica for Latin-1, otherwise a system font."""
    if is_latin1(text):
        return {"fontname": "helv"}
    f = unicode_font()
    return {"fontname": "uni", "fontfile": f} if f else {"fontname": "helv"}


# ───────────────────────────── pages ─────────────────────────────

def rotate_pages(doc, indices, delta):
    for i in set(indices):
        p = doc[i]
        p.set_rotation((p.rotation + delta) % 360)


def delete_pages(doc, indices):
    idx = sorted(set(indices))
    if len(idx) >= len(doc):
        raise ValueError("A document needs at least one page.")
    doc.delete_pages(idx)


def insert_blank(doc, at, size=None, like=None):
    """Insert a blank page before index `at` (len(doc) appends). `size` is a name or (w, h) in points."""
    if size is None and like is not None and 0 <= like < len(doc):
        r = doc[like].rect
        size = (r.width, r.height)
    if isinstance(size, str):
        size = PAGE_SIZES[size]
    w, h = size or PAGE_SIZES["A4"]
    return doc.new_page(pno=at, width=w, height=h)


def duplicate_pages(doc, indices):
    for i in sorted(set(indices), reverse=True):
        doc.fullcopy_page(i, i + 1)


def move_pages(doc, indices, dest):
    """Move pages to before original index `dest` (len(doc) = end), keeping their order."""
    idx = sorted(set(indices))
    n = len(doc)
    rest = [i for i in range(n) if i not in idx]
    pos = len([i for i in rest if i < dest])
    doc.select(rest[:pos] + idx + rest[pos:])


def reverse_pages(doc):
    doc.select(list(range(len(doc) - 1, -1, -1)))


def extract_pages(doc, indices, path):
    out = pymupdf.open()
    for i in indices:
        out.insert_pdf(doc, from_page=i, to_page=i)
    out.save(path, garbage=3, deflate=True)
    out.close()


def insert_pages_from(doc, other_path, at, indices=None, password=None):
    """Copy pages of another PDF into doc before index `at`. Returns the number of pages added."""
    src = pymupdf.open(other_path)
    if src.needs_pass and not src.authenticate(password or ""):
        raise PermissionError(f"{os.path.basename(other_path)} is password protected.")
    indices = list(range(len(src))) if indices is None else list(indices)
    for k, i in enumerate(indices):
        doc.insert_pdf(src, from_page=i, to_page=i, start_at=at + k)
    src.close()
    return len(indices)


def crop_pages(doc, indices, left=0, top=0, right=0, bottom=0):
    """Shrink the visible area by margins (points, measured on the displayed page)."""
    for i in set(indices):
        p = doc[i]
        r = p.rect
        new = pymupdf.Rect(left, top, r.width - right, r.height - bottom)
        if new.is_empty or new.width < 10 or new.height < 10:
            raise ValueError("The crop margins leave no page.")
        inside = displayed_to_page(p, new)                    # page space: origin at the current cropbox
        cb, mb = p.cropbox, p.mediabox
        dx, dy = cb.x0 - mb.x0, cb.y0 - mb.y0
        p.set_cropbox(pymupdf.Rect(inside.x0 + dx, inside.y0 + dy, inside.x1 + dx, inside.y1 + dy))


def merge_files(paths, out_path, passwords=None, bookmarks=True):
    """Combine PDFs (and images) into one file, with a bookmark per source. Returns pages per input."""
    out = pymupdf.open()
    marks, counts = [], []
    for p in paths:
        src = pymupdf.open(p)
        if not src.is_pdf:                                          # image → one-page PDF
            src = pymupdf.open("pdf", src.convert_to_pdf())
        if src.needs_pass and not src.authenticate((passwords or {}).get(p, "")):
            raise PermissionError(f"{os.path.basename(p)} is password protected.")
        start = len(out)
        own = src.get_toc()
        out.insert_pdf(src)
        counts.append(len(src))
        marks.append((os.path.splitext(os.path.basename(p))[0], start + 1, [[l + 1, t, pg + start] for l, t, pg in own]))
        src.close()
    if bookmarks and len(paths) > 1:
        toc = []
        for title, page, children in marks:
            toc.append([1, title, page])
            toc += children
        out.set_toc(toc)
    out.save(out_path, garbage=3, deflate=True)
    out.close()
    return counts


def split_document(doc, out_dir, base, mode="every", n=1, ranges=None):
    """Split into several files. mode: 'every' (n pages each), 'ranges' ([(a, b)] 0-based inclusive),
    'bookmarks' (one file per top-level bookmark). Returns the written paths."""
    total = len(doc)
    if mode == "every":
        parts = [(a, min(a + n, total) - 1) for a in range(0, total, max(1, n))]
    elif mode == "ranges":
        parts = list(ranges)
    elif mode == "bookmarks":
        tops = [pg - 1 for lvl, t, pg in doc.get_toc() if lvl == 1]
        if not tops:
            raise ValueError("This document has no bookmarks to split by.")
        parts = [(tops[i], (tops[i + 1] - 1 if i + 1 < len(tops) else total - 1)) for i in range(len(tops))]
    else:
        raise ValueError(mode)
    os.makedirs(out_dir, exist_ok=True)
    written = []
    for a, b in parts:
        name = f"{base}_{a + 1}-{b + 1}.pdf" if a != b else f"{base}_{a + 1}.pdf"
        path = os.path.join(out_dir, name)
        part = pymupdf.open()
        part.insert_pdf(doc, from_page=a, to_page=b)
        part.save(path, garbage=3, deflate=True)
        part.close()
        written.append(path)
    return written


def images_to_pdf(paths, out_path, page_size="fit", margin=0, landscape_auto=True):
    """Create a PDF with one image per page. page_size: 'fit' (page = image), or a name in PAGE_SIZES."""
    out = pymupdf.open()
    for p in paths:
        img = pymupdf.open(p)
        r = img[0].rect
        if page_size == "fit":
            w, h = r.width, r.height
        else:
            w, h = PAGE_SIZES[page_size]
            if landscape_auto and r.width > r.height:
                w, h = h, w
        page = out.new_page(width=w, height=h)
        page.insert_image(pymupdf.Rect(margin, margin, w - margin, h - margin), filename=p, keep_proportion=True)
        img.close()
    out.save(out_path, garbage=3, deflate=True)
    out.close()


def new_blank_pdf(path, pages=1, size="A4"):
    d = pymupdf.open()
    for _ in range(pages):
        insert_blank(d, len(d), size)
    d.save(path)
    d.close()


# ───────────────────────────── templates ─────────────────────────────

TEMPLATES = ["Letter", "Invoice", "Meeting Minutes", "Fax Cover Sheet"]


def _label(page, x, y, text, size=10, bold=False, color=(0.25, 0.25, 0.25)):
    page.insert_text((x, y), text, fontsize=size, color=color, fontname="hebo" if bold else "helv")


def _field(page, x0, y0, x1, y1, name, multiline=False):
    w = pymupdf.Widget()
    w.rect = pymupdf.Rect(x0, y0, x1, y1)
    w.field_name = name
    w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
    w.field_flags = pymupdf.PDF_TX_FIELD_IS_MULTILINE if multiline else 0
    w.text_fontsize = 11
    w.border_color = (0.75, 0.75, 0.75)
    w.fill_color = (0.97, 0.98, 1)
    page.add_widget(w)


def new_from_template(path, name, size="A4"):
    """A one-page PDF with fillable fields, laid out like a common business document."""
    if name not in TEMPLATES:
        raise ValueError(f"Unknown template: {name}")
    d = pymupdf.open()
    pg = d.new_page(width=PAGE_SIZES[size][0], height=PAGE_SIZES[size][1])
    W, H, m = pg.rect.width, pg.rect.height, 56
    right = W - m

    def rule(y):
        pg.draw_line((m, y), (right, y), color=(0.7, 0.7, 0.7), width=0.8)

    def row(y, label, field, x_field=m + 90, x_end=right, h=20):
        _label(pg, m, y + 14, label)
        _field(pg, x_field, y, x_end, y + h, field)

    if name == "Letter":
        _field(pg, m, m, right, m + 22, "sender_name")
        _field(pg, m, m + 28, right, m + 62, "sender_address", True)
        rule(m + 72)
        row(m + 90, "Date", "date", x_end=m + 250)
        _field(pg, m, m + 128, m + 280, m + 190, "recipient_address", True)
        row(m + 210, "Subject", "subject")
        _field(pg, m, m + 250, right, H - 150, "body", True)
        _label(pg, m, H - 120, "Yours sincerely,", 11, False, (0, 0, 0))
        pg.draw_line((m, H - 70), (m + 200, H - 70), color=(0.4, 0.4, 0.4), width=0.8)
        _field(pg, m, H - 96, m + 200, H - 74, "sign_name")
    elif name == "Invoice":
        _label(pg, m, m + 10, "INVOICE", 26, True, (0.1, 0.2, 0.45))
        _label(pg, right - 260, m + 14, "Invoice no.")
        _field(pg, right - 170, m, right, m + 20, "invoice_no")
        _label(pg, right - 260, m + 44, "Date")
        _field(pg, right - 170, m + 30, right, m + 50, "invoice_date")
        _label(pg, m, m + 76, "Bill to", 10, True)
        _field(pg, m, m + 84, m + 240, m + 146, "bill_to", True)
        y = m + 170
        pg.draw_rect((m, y, right, y + 22), color=None, fill=(0.1, 0.2, 0.45))
        for x, t in ((m + 6, "Description"), (right - 230, "Qty"), (right - 170, "Price"), (right - 90, "Amount")):
            _label(pg, x, y + 15, t, 10, True, (1, 1, 1))
        for i in range(8):
            yy = y + 26 + i * 26
            _field(pg, m, yy, right - 240, yy + 22, f"item{i + 1}_desc")
            _field(pg, right - 235, yy, right - 180, yy + 22, f"item{i + 1}_qty")
            _field(pg, right - 175, yy, right - 100, yy + 22, f"item{i + 1}_price")
            _field(pg, right - 95, yy, right, yy + 22, f"item{i + 1}_amount")
        yy = y + 26 + 8 * 26 + 10
        _label(pg, right - 170, yy + 14, "Total", 11, True, (0, 0, 0))
        _field(pg, right - 95, yy, right, yy + 22, "total")
        _label(pg, m, yy + 50, "Notes", 10, True)
        _field(pg, m, yy + 58, right, yy + 120, "notes", True)
    elif name == "Meeting Minutes":
        _label(pg, m, m + 8, "Meeting minutes", 22, True, (0.1, 0.2, 0.45))
        rule(m + 20)
        row(m + 36, "Meeting", "meeting")
        row(m + 64, "Date and time", "when")
        row(m + 92, "Location", "where")
        row(m + 120, "Attendees", "attendees", h=44)
        _label(pg, m, m + 190, "Agenda", 11, True, (0, 0, 0))
        _field(pg, m, m + 198, right, m + 300, "agenda", True)
        _label(pg, m, m + 322, "Discussion and decisions", 11, True, (0, 0, 0))
        _field(pg, m, m + 330, right, m + 520, "discussion", True)
        _label(pg, m, m + 542, "Action items (who, what, by when)", 11, True, (0, 0, 0))
        _field(pg, m, m + 550, right, H - m, "actions", True)
    else:
        _label(pg, m, m + 8, "FAX COVER SHEET", 24, True, (0.1, 0.2, 0.45))
        rule(m + 20)
        for i, (lab, key) in enumerate((("To", "to"), ("Fax / phone", "to_fax"), ("From", "from"),
                                        ("Fax / phone", "from_fax"), ("Date", "date"), ("Pages", "pages"),
                                        ("Subject", "subject"))):
            row(m + 36 + i * 30, lab, key)
        _label(pg, m, m + 270, "Message", 11, True, (0, 0, 0))
        _field(pg, m, m + 280, right, m + 520, "message", True)
    d.save(path)
    d.close()


# ───────────────────────────── content: watermark, header/footer, numbers ─────────────────────────────

def _put_text(page, displayed_rect, text, fontsize, color, align=0, overlay=True, opacity=1.0):
    """Write text into a rectangle of the displayed page (upright, even on rotated pages)."""
    rect = displayed_to_page(page, displayed_rect)
    page.insert_textbox(rect, text, fontsize=fontsize, color=color, align=align, rotate=page.rotation,
                        overlay=overlay, fill_opacity=opacity, stroke_opacity=opacity, **_text_font_args(text))


def add_text_watermark(doc, text, pages=None, fontsize=60, color=(0.75, 0.75, 0.75), opacity=0.4, angle=45,
                       behind=False):
    """Diagonal text across the middle of each page."""
    pages = range(len(doc)) if pages is None else pages
    args = _text_font_args(text)
    font = pymupdf.Font(fontfile=args["fontfile"]) if "fontfile" in args else pymupdf.Font("helv")
    width = font.text_length(text, fontsize)
    for i in pages:
        p = doc[i]
        cp = pymupdf.Point(p.rect.width / 2, p.rect.height / 2) * p.derotation_matrix      # centre in page space
        origin = pymupdf.Point(cp.x - width / 2, cp.y + fontsize / 3)
        turn = (angle - p.rotation) % 360
        p.insert_text(origin, text, fontsize=fontsize, color=color, fill_opacity=opacity, stroke_opacity=opacity,
                      morph=(cp, pymupdf.Matrix(turn)), overlay=not behind, **args)


def add_image_watermark(doc, image_path, pages=None, scale=0.5, behind=False):
    pages = range(len(doc)) if pages is None else pages
    probe = pymupdf.open(image_path)[0].rect
    for i in pages:
        p = doc[i]
        w = p.rect.width * scale
        h = w * probe.height / probe.width
        cx, cy = p.rect.width / 2, p.rect.height / 2
        p.insert_image(displayed_to_page(p, pymupdf.Rect(cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)),
                       filename=image_path, overlay=not behind, rotate=p.rotation, keep_proportion=True)


def _tokens(text, page_no, total, name):
    return (text.replace("{page}", str(page_no)).replace("{pages}", str(total))
            .replace("{date}", datetime.date.today().strftime("%d %b %Y")).replace("{name}", name))


def add_header_footer(doc, header=("", "", ""), footer=("", "", ""), pages=None, fontsize=10, margin=36,
                      color=(0, 0, 0), start=1, name=""):
    """header/footer are (left, centre, right) strings; {page} {pages} {date} {name} are replaced."""
    pages = list(range(len(doc))) if pages is None else list(pages)
    total = len(doc)
    for i in pages:
        p = doc[i]
        w, h = p.rect.width, p.rect.height
        band = fontsize * 1.8
        third = (w - 2 * margin) / 3
        for texts, y0 in ((header, margin / 2), (footer, h - margin / 2 - band)):
            for col, text in enumerate(texts):
                if text:
                    rect = pymupdf.Rect(margin + col * third, y0, margin + (col + 1) * third, y0 + band)
                    _put_text(p, rect, _tokens(text, i + start, total + start - 1, name), fontsize, color, align=col)


def add_page_numbers(doc, position="bottom-center", fmt="{page}", pages=None, fontsize=10, start=1, margin=36,
                     color=(0, 0, 0)):
    top = position.startswith("top")
    cells = ["", "", ""]
    cells[{"left": 0, "center": 1, "right": 2}[position.split("-")[1]]] = fmt
    blank = ("", "", "")
    add_header_footer(doc, header=cells if top else blank, footer=blank if top else cells, pages=pages,
                      fontsize=fontsize, start=start, margin=margin, color=color)


def add_bates(doc, prefix="", suffix="", start=1, digits=6, position="bottom-right", pages=None, fontsize=10,
              margin=36, color=(0, 0, 0)):
    """Bates numbers (e.g. ACME-000001) in a corner of each page. The number counts through the whole
    document, so a number stays tied to its page even when only some pages are stamped."""
    top = position.startswith("top")
    col = {"left": 0, "center": 1, "right": 2}[position.split("-")[1]]
    for i in (range(len(doc)) if pages is None else pages):
        p = doc[i]
        w, h = p.rect.width, p.rect.height
        band = fontsize * 1.8
        third = (w - 2 * margin) / 3
        y0 = margin / 2 if top else h - margin / 2 - band
        rect = pymupdf.Rect(margin + col * third, y0, margin + (col + 1) * third, y0 + band)
        _put_text(p, rect, f"{prefix}{start + i:0{digits}d}{suffix}", fontsize, color, align=col)


def set_page_background(doc, color, pages=None):
    for i in (range(len(doc)) if pages is None else pages):
        p = doc[i]
        p.draw_rect(p.rect * p.derotation_matrix, color=None, fill=hex_to_rgb(color), overlay=False)


def add_image(page, displayed_rect, image_path):
    page.insert_image(displayed_to_page(page, displayed_rect), filename=image_path, keep_proportion=True,
                      rotate=page.rotation)


# ───────────────────────────── OCR text layer ─────────────────────────────

def add_ocr_text(page, words, dpi):
    """Add recognised words as an invisible text layer, so a scanned page becomes searchable and its text can
    be selected and copied. `words`: [(text, x0, y0, x1, y1)] in pixels of the page image at `dpi`, as the page is
    displayed. The picture is left exactly as it is. Returns the number of words added."""
    k = 72.0 / dpi
    uni = unicode_font()
    uni_font = pymupdf.Font(fontfile=uni) if uni else None
    helv = pymupdf.Font("helv")
    items = []
    for text, x0, y0, x1, y1 in words:
        text = text.strip()
        if text and x1 > x0 and y1 > y0:
            items.append((text, pymupdf.Rect(x0 * k, y0 * k, x1 * k, y1 * k)))     # displayed points
    n = 0
    for idx, (text, box) in enumerate(items):
        latin = is_latin1(text)
        font = helv if latin else uni_font
        if font is None:
            continue
        size = max(box.height * 0.85, 3.0)
        word_w = font.text_length(text, size) or 1.0
        origin = pymupdf.Point(box.x0, box.y1 - box.height * 0.2) * page.derotation_matrix      # page space
        args = {"fontname": "helv"} if latin else {"fontname": "uni", "fontfile": uni}
        # A space glyph after the word separates it from the next one for search and copy. The run is stretched so
        # the word plus its space reach exactly to the start of the next word on the same line: then no gap is
        # left for a reader to turn into a second space.
        nxt = items[idx + 1][1] if idx + 1 < len(items) else None
        same_line = nxt is not None and abs(nxt.y1 - box.y1) < box.height * 0.6 and nxt.x0 >= box.x1 - 1
        if same_line:                           # a word followed by another on the line: word + space, to the next word
            run, target = text + " ", nxt.x0 - box.x0
        else:                                   # last word on its line: no space, the line break separates it
            run, target = text, box.width
        full_w = font.text_length(run, size) or 1.0
        if page.rotation == 0:
            sx = min(max(target / full_w, 0.2), 5.0)
            page.insert_text(origin, run, fontsize=size, render_mode=3, morph=(origin, pymupdf.Matrix(sx, 1)), **args)
        else:
            page.insert_text(origin, run, fontsize=min(size, size * target / full_w), render_mode=3,
                             rotate=page.rotation, **args)
        n += 1
    return n


# ───────────────────────────── annotations ─────────────────────────────

MARKUP = {"highlight": "add_highlight_annot", "underline": "add_underline_annot",
          "strikeout": "add_strikeout_annot", "squiggly": "add_squiggly_annot"}
STAMPS = ["Approved", "As Is", "Confidential", "Departmental", "Experimental", "Expired", "Final", "For Comment",
          "For Public Release", "Not Approved", "Not For Public Release", "Sold", "Top Secret", "Draft"]


def add_markup(page, kind, rects, color=(1, 0.9, 0), opacity=None, author=None, comment=None):
    """Highlight/underline/strikeout/squiggly over text rectangles (page space)."""
    quads = [pymupdf.Rect(r).quad for r in rects]
    if not quads:
        raise ValueError("Nothing to mark.")
    a = getattr(page, MARKUP[kind])(quads=quads)
    a.set_colors(stroke=hex_to_rgb(color))
    a.set_opacity(opacity if opacity is not None else (0.45 if kind == "highlight" else 1.0))
    if author or comment:
        a.set_info(title=author or "", content=comment or "")
    a.update()
    return a


def add_note(page, point, text, color=(1, 0.85, 0), author=None, icon="Note"):
    a = page.add_text_annot(pymupdf.Point(point), text, icon=icon)
    a.set_colors(stroke=hex_to_rgb(color))
    a.set_info(title=author or "", content=text)
    a.update()
    return a


def add_text_box(page, displayed_rect, text, fontsize=12, color=(0, 0, 0), fill=None, border=None, author=None,
                 align=0):
    """Editable text box. Latin-1 text becomes a FreeText annotation; other scripts are drawn with a system
    font as page content (not editable afterwards). Returns the annotation, or None for drawn text."""
    rect = displayed_to_page(page, displayed_rect)
    if is_latin1(text):
        a = page.add_freetext_annot(rect, text, fontsize=fontsize, fontname="helv", text_color=hex_to_rgb(color),
                                    fill_color=hex_to_rgb(fill), align=align, rotate=page.rotation)
        if author:
            a.set_info(title=author)
        a.update()
        if border:                       # FreeText can't carry a border colour: outline it with a rectangle
            add_shape(page, "rect", rect=rect, color=border, width=1, author=author)
        return a
    if fill:
        page.draw_rect(rect, color=hex_to_rgb(border), fill=hex_to_rgb(fill))
    page.insert_textbox(rect, text, fontsize=fontsize, color=hex_to_rgb(color), align=align, rotate=page.rotation,
                        **_text_font_args(text))
    return None


def add_ink(page, strokes, color=(1, 0, 0), width=2, opacity=1.0, author=None):
    """Freehand drawing. strokes: [[(x, y), …], …] in page space."""
    strokes = [[tuple(p) for p in s] for s in strokes if len(s) > 1]
    if not strokes:
        raise ValueError("Nothing was drawn.")
    a = page.add_ink_annot(strokes)
    a.set_colors(stroke=hex_to_rgb(color))
    a.set_border(width=width)
    a.set_opacity(opacity)
    if author:
        a.set_info(title=author)
    a.update()
    return a


def add_shape(page, kind, rect=None, p1=None, p2=None, color=(1, 0, 0), fill=None, width=2, opacity=1.0,
              dashed=False, author=None):
    """kind: rect | ellipse | line | arrow. rect/p1/p2 in page space."""
    if kind == "rect":
        a = page.add_rect_annot(pymupdf.Rect(rect))
    elif kind == "ellipse":
        a = page.add_circle_annot(pymupdf.Rect(rect))
    elif kind in ("line", "arrow"):
        a = page.add_line_annot(pymupdf.Point(p1), pymupdf.Point(p2))
        if kind == "arrow":
            a.set_line_ends(pymupdf.PDF_ANNOT_LE_NONE, pymupdf.PDF_ANNOT_LE_OPEN_ARROW)
    else:
        raise ValueError(kind)
    a.set_colors(stroke=hex_to_rgb(color), fill=hex_to_rgb(fill) if kind in ("rect", "ellipse") else None)
    a.set_border(width=width, dashes=[4, 3] if dashed else None)
    a.set_opacity(opacity)
    if author:
        a.set_info(title=author)
    a.update()
    return a


def add_stamp(page, displayed_rect, stamp):
    """stamp: a name from STAMPS or the path of an image file."""
    rect = displayed_to_page(page, displayed_rect)
    a = page.add_stamp_annot(rect, stamp=STAMPS.index(stamp) if stamp in STAMPS else stamp)
    a.update()
    return a


def _keep_page_alive(page, annot):
    """An annotation is only valid while the page object it came from exists; PyMuPDF crashes the whole
    program (not just raises) if it is used after that page was garbage-collected, which is easy to trigger
    with `find_annot(doc[3], ...)`. Giving the annotation a strong reference to its page rules that out."""
    if annot is not None:
        annot._page_keepalive = page
    return annot


def find_annot(page, point, slop=3):
    """Topmost annotation under a point (page space), or None."""
    pt = pymupdf.Point(point)
    hit = None
    for a in page.annots() or []:
        if a.type[1] in ("Popup",):
            continue
        if (pymupdf.Rect(a.rect) + (-slop, -slop, slop, slop)).contains(pt):
            hit = a
    return _keep_page_alive(page, hit)


def annot_by_xref(page, xref):
    return _keep_page_alive(page, next((a for a in page.annots() or [] if a.xref == xref), None))


def delete_annot(page, xref):
    a = annot_by_xref(page, xref)
    if a is None:
        return False
    page.delete_annot(a)
    return True


def set_annot_text(page, xref, text):
    a = annot_by_xref(page, xref)
    if a is None:
        return False
    a.set_info(content=text)
    a.update()
    return True


def set_annot_color(page, xref, color):
    a = annot_by_xref(page, xref)
    if a is None:
        return False
    if a.type[1] == "FreeText":
        a.update(text_color=hex_to_rgb(color))
    else:
        a.set_colors(stroke=hex_to_rgb(color))
        a.update()
    return True


def list_annots(doc):
    """All annotations: dicts with page (0-based), xref, type, text, author, date, rect, color."""
    out = []
    for p in doc:
        for a in p.annots() or []:
            kind = a.type[1]
            if kind in ("Link", "Widget", "Popup", "Redact"):
                continue
            info = a.info
            out.append(dict(page=p.number, xref=a.xref, type=kind, text=info.get("content", ""),
                            author=info.get("title", ""), date=info.get("modDate") or info.get("creationDate", ""),
                            rect=tuple(a.rect), color=a.colors.get("stroke")))
    return out


def flatten_annotations(doc, widgets=False):
    """Turn annotations (and optionally form fields) into ordinary page content."""
    doc.bake(annots=True, widgets=widgets)


# ───────────────────────────── redaction and text replacement ─────────────────────────────

def mark_redactions(page, rects, fill=(0, 0, 0), label=""):
    for r in rects:
        page.add_redact_annot(pymupdf.Rect(r), text=label or None, fill=hex_to_rgb(fill), text_color=(1, 1, 1))


def count_redactions(doc):
    return sum(1 for p in doc for a in (p.annots() or []) if a.type[1] == "Redact")


def apply_redactions(doc):
    """Permanently remove the marked content (text, images and vector graphics under the boxes)."""
    n = 0
    for p in doc:
        k = sum(1 for a in (p.annots() or []) if a.type[1] == "Redact")
        if k:
            p.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS, graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED)
            n += k
    return n


def redact_text(doc, needle, pages=None):
    """Mark every occurrence of `needle` for redaction. Returns the number of matches."""
    n = 0
    for i in (range(len(doc)) if pages is None else pages):
        hits = doc[i].search_for(needle)
        mark_redactions(doc[i], hits)
        n += len(hits)
    return n


def _closest_font(flags, name=""):
    low = name.lower()
    bold = bool(flags & 16) or "bold" in low
    italic = bool(flags & 2) or "italic" in low or "oblique" in low
    if flags & 8 or "mono" in low or "courier" in low:
        return {(0, 0): "cour", (1, 0): "cobo", (0, 1): "coit", (1, 1): "cobi"}[(bold, italic)]
    if flags & 4 or any(k in low for k in ("times", "serif", "georgia", "garamond")):
        return {(0, 0): "tiro", (1, 0): "tibo", (0, 1): "tiit", (1, 1): "tibi"}[(bold, italic)]
    return {(0, 0): "helv", (1, 0): "hebo", (0, 1): "heit", (1, 1): "hebi"}[(bold, italic)]


def replace_text(page, rects, new_text):
    """Replace the text under `rects` (page space) with `new_text`, matching size and colour as closely as
    possible. The old text is permanently removed. Returns True if the new text fitted."""
    rects = [pymupdf.Rect(r) for r in rects]
    if not rects:
        return False
    area = pymupdf.Rect(rects[0])
    for r in rects[1:]:
        area |= r
    spans = [s for b in page.get_text("dict", clip=area)["blocks"] for ln in b.get("lines", [])
             for s in ln["spans"] if pymupdf.Rect(s["bbox"]).intersects(area)]
    if not spans:
        return False
    first = spans[0]
    size, color = first["size"], first["color"]
    rgb = ((color >> 16) & 255) / 255, ((color >> 8) & 255) / 255, (color & 255) / 255
    for r in rects:
        page.add_redact_annot(r, fill=False)
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
    box = area + (0, -size * 0.25, max(0, size * 0.55 * len(new_text) - area.width), size * 0.5)
    args = _text_font_args(new_text)
    if args["fontname"] == "helv":
        args["fontname"] = _closest_font(first["flags"], first["font"])
    return page.insert_textbox(box, new_text, fontsize=size, color=rgb, **args) >= 0


# ───────────────────────────── forms ─────────────────────────────

WIDGET_KINDS = {pymupdf.PDF_WIDGET_TYPE_TEXT: "text", pymupdf.PDF_WIDGET_TYPE_CHECKBOX: "checkbox",
                pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON: "radio", pymupdf.PDF_WIDGET_TYPE_COMBOBOX: "combobox",
                pymupdf.PDF_WIDGET_TYPE_LISTBOX: "listbox", pymupdf.PDF_WIDGET_TYPE_BUTTON: "button",
                pymupdf.PDF_WIDGET_TYPE_SIGNATURE: "signature"}


def list_widgets(page):
    """Fillable form fields on a page (signature fields are handled by the signing code)."""
    out = []
    for w in page.widgets() or []:
        kind = WIDGET_KINDS.get(w.field_type, "other")
        if kind == "signature":
            continue
        out.append(dict(xref=w.xref, name=w.field_name, kind=kind, rect=tuple(w.rect), value=w.field_value,
                        choices=list(w.choice_values or []) if kind in ("combobox", "listbox") else [],
                        readonly=bool(w.field_flags & 1), multiline=bool(w.field_flags & (1 << 12)),
                        on_state=w.on_state() if kind in ("checkbox", "radio") else None))
    return out


def set_widget_value(page, xref, value):
    for w in page.widgets() or []:
        if w.xref == xref:
            if w.field_type in (pymupdf.PDF_WIDGET_TYPE_CHECKBOX, pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON):
                w.field_value = w.on_state() if value else "Off"
            else:
                w.field_value = value
            w.update()
            return True
    return False


def add_form_field(page, kind, displayed_rect, name, choices=None, value=""):
    """kind: text | checkbox | combobox."""
    w = pymupdf.Widget()
    w.rect = displayed_to_page(page, displayed_rect)
    w.field_name = name
    w.field_type = {"text": pymupdf.PDF_WIDGET_TYPE_TEXT, "checkbox": pymupdf.PDF_WIDGET_TYPE_CHECKBOX,
                    "combobox": pymupdf.PDF_WIDGET_TYPE_COMBOBOX}[kind]
    w.field_value = value
    w.border_color = (0.2, 0.2, 0.2)
    w.fill_color = (0.93, 0.95, 1)
    if kind == "combobox":
        w.choice_values = list(choices or [])
    page.add_widget(w)


def flatten_forms(doc):
    doc.bake(annots=False, widgets=True)


# ───────────────────────────── links and bookmarks ─────────────────────────────

def list_links(page):
    out = []
    for l in page.get_links():
        kind = l["kind"]
        out.append(dict(rect=pymupdf.Rect(l["from"]),
                        uri=l.get("uri") if kind == pymupdf.LINK_URI else None,
                        page=l.get("page") if kind in (pymupdf.LINK_GOTO, pymupdf.LINK_GOTOR) else None,
                        raw=l))
    return out


def add_link(page, displayed_rect, uri=None, page_no=None):
    rect = displayed_to_page(page, displayed_rect)
    if uri:
        page.insert_link({"kind": pymupdf.LINK_URI, "from": rect, "uri": uri})
    elif page_no is not None:
        page.insert_link({"kind": pymupdf.LINK_GOTO, "from": rect, "page": page_no, "to": pymupdf.Point(0, 0)})
    else:
        raise ValueError("Give a web address or a page number.")


def delete_link(page, link):
    page.delete_link(link["raw"])


def get_toc(doc):
    return [[lvl, title, pg] for lvl, title, pg in doc.get_toc(simple=True)]


def add_bookmark(doc, title, page_no, level=1):
    """Add a bookmark (page_no is 1-based) after existing bookmarks that point to earlier pages."""
    toc = get_toc(doc)
    pos = len(toc)
    while pos > 0 and toc[pos - 1][2] > page_no:
        pos -= 1
    lvl = 1 if pos == 0 else min(level, toc[pos - 1][0] + 1)
    toc.insert(pos, [lvl, title, page_no])
    doc.set_toc(toc)


def delete_bookmark(doc, index):
    toc = get_toc(doc)
    lvl = toc[index][0]
    end = index + 1
    while end < len(toc) and toc[end][0] > lvl:           # a bookmark takes its children with it
        end += 1
    del toc[index:end]
    doc.set_toc(toc)


def rename_bookmark(doc, index, title):
    toc = get_toc(doc)
    toc[index][1] = title
    doc.set_toc(toc)


# ───────────────────────────── text and export ─────────────────────────────

def search_all(doc, needle, case=False):
    """[(page, rect)] for every occurrence (case-insensitive unless case=True)."""
    out = []
    for p in doc:
        for r in p.search_for(needle):
            if case and needle not in p.get_textbox(r):
                continue
            out.append((p.number, pymupdf.Rect(r)))
    return out


def export_text(doc, path, fmt="txt"):
    with open(path, "w", encoding="utf-8") as f:
        if fmt == "html":
            f.write("<html><meta charset='utf-8'><body>" + "".join(p.get_text("html") for p in doc) + "</body></html>")
        else:
            for p in doc:
                f.write(p.get_text("text"))
                if p.number < len(doc) - 1:
                    f.write(f"\n\f— page {p.number + 1} —\n\n")


def export_images(doc, out_dir, base, indices=None, fmt="png", dpi=150, quality=90):
    os.makedirs(out_dir, exist_ok=True)
    written = []
    for i in (range(len(doc)) if indices is None else indices):
        pix = doc[i].get_pixmap(dpi=dpi, alpha=False)
        path = os.path.join(out_dir, f"{base}_page{i + 1:03d}.{'jpg' if fmt == 'jpeg' else fmt}")
        if fmt in ("jpg", "jpeg"):
            pix.save(path, jpg_quality=quality)
        elif fmt == "png":
            pix.save(path)
        else:
            from PIL import Image                      # tiff, bmp, webp need Pillow
            Image.frombytes("RGB", (pix.width, pix.height), pix.samples).save(path)
        written.append(path)
    return written


def extract_embedded_images(doc, out_dir, base):
    os.makedirs(out_dir, exist_ok=True)
    seen, written = set(), []
    for p in doc:
        for img in p.get_images(full=True):
            xref = img[0]
            if xref in seen:
                continue
            seen.add(xref)
            info = doc.extract_image(xref)
            if not info:
                continue
            path = os.path.join(out_dir, f"{base}_p{p.number + 1}_img{xref}.{info['ext']}")
            with open(path, "wb") as f:
                f.write(info["image"])
            written.append(path)
    return written


# ───────────────────────────── properties, protection, optimisation ─────────────────────────────

def properties(doc, path=None, was_encrypted=None):
    md = dict(doc.metadata or {})
    r = doc[0].rect if len(doc) else pymupdf.Rect(0, 0, 0, 0)
    name = next((n for n, (w, h) in PAGE_SIZES.items()
                 if (abs(r.width - w) < 3 and abs(r.height - h) < 3) or (abs(r.width - h) < 3 and abs(r.height - w) < 3)),
                "Custom")
    return dict(
        title=md.get("title", ""), author=md.get("author", ""), subject=md.get("subject", ""),
        keywords=md.get("keywords", ""), creator=md.get("creator", ""), producer=md.get("producer", ""),
        created=md.get("creationDate", ""), modified=md.get("modDate", ""), version=md.get("format", ""),
        pages=len(doc), page_size=f"{r.width * 25.4 / 72:.0f} × {r.height * 25.4 / 72:.0f} mm ({name})",
        encrypted=bool(doc.is_encrypted if was_encrypted is None else was_encrypted), form=bool(doc.is_form_pdf),
        size=os.path.getsize(path) if path and os.path.exists(path) else None, permissions=_permission_text(doc))


def _permission_text(doc):
    """Read from the permission bits: PyMuPDF reports an unlocked document as 'not encrypted'."""
    p = doc.permissions
    bits = (("Printing", pymupdf.PDF_PERM_PRINT), ("Copying", pymupdf.PDF_PERM_COPY),
            ("Editing", pymupdf.PDF_PERM_MODIFY), ("Commenting", pymupdf.PDF_PERM_ANNOTATE),
            ("Form filling", pymupdf.PDF_PERM_FORM))
    if all(p & bit for _, bit in bits):
        return "No restrictions"
    return "Allowed: " + (", ".join(n for n, bit in bits if p & bit) or "viewing only")


def set_properties(doc, title=None, author=None, subject=None, keywords=None):
    md = dict(doc.metadata or {})
    for k, v in (("title", title), ("author", author), ("subject", subject), ("keywords", keywords)):
        if v is not None:
            md[k] = v
    md["modDate"] = pymupdf.get_pdf_now()
    doc.set_metadata(md)


def save_protected(doc, path, user_pw="", owner_pw="", allow_print=True, allow_copy=True, allow_edit=True,
                   allow_annotate=True, allow_forms=True):
    """AES-256 encryption. user_pw is needed to open; owner_pw lifts the restrictions."""
    if not user_pw and not owner_pw:
        raise ValueError("Enter a password.")
    perm = pymupdf.PDF_PERM_ACCESSIBILITY
    for ok, bit in ((allow_print, pymupdf.PDF_PERM_PRINT | pymupdf.PDF_PERM_PRINT_HQ),
                    (allow_copy, pymupdf.PDF_PERM_COPY),
                    (allow_edit, pymupdf.PDF_PERM_MODIFY | pymupdf.PDF_PERM_ASSEMBLE),
                    (allow_annotate, pymupdf.PDF_PERM_ANNOTATE), (allow_forms, pymupdf.PDF_PERM_FORM)):
        if ok:
            perm |= bit
    doc.save(path, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw=user_pw, owner_pw=owner_pw or user_pw,
             permissions=perm, garbage=3, deflate=True)


def save_unprotected(doc, path):
    doc.save(path, encryption=pymupdf.PDF_ENCRYPT_NONE, garbage=3, deflate=True)


def optimize(doc, path, image_dpi=None, jpeg_quality=None, scrub=False):
    """Save a smaller copy. Returns (bytes before, bytes after)."""
    data = doc.tobytes()
    work = pymupdf.open("pdf", data)
    if image_dpi:
        try:
            work.rewrite_images(dpi_threshold=image_dpi + 20, dpi_target=image_dpi, quality=jpeg_quality or 0)
        except Exception:
            pass                                    # keeps images as they are if resampling isn't possible
    if scrub:
        scrub_document(work)
    try:
        work.subset_fonts()
    except Exception:
        pass                                        # needs fontTools; skipping only costs a little size
    work.save(path, garbage=4, deflate=True, deflate_images=True, deflate_fonts=True, clean=True, use_objstms=1)
    work.close()
    return len(data), os.path.getsize(path)


def scrub_document(doc):
    """Remove metadata, attachments, scripts and thumbnails (a 'remove hidden information' pass)."""
    doc.scrub(metadata=True, attached_files=True, javascript=True, thumbnails=True, hidden_text=False,
              redactions=False, remove_links=False, reset_fields=False, reset_responses=True, clean_pages=False)
    doc.set_metadata({})
