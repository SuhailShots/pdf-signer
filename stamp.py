"""Signature appearance in the familiar two-column style:

    ROHAN   | Digitally signed by
    GHOSH   | ROHAN GHOSH
            | Date: 2026.09.12
            | 10:01:08 +05'30'

The stamp is drawn with PyMuPDF as a one-page PDF exactly the size of the
signature box, then pyHanko embeds that page as the field's appearance.
"""
import os
import tempfile
from datetime import datetime

import pymupdf
from pyhanko.pdf_utils import content
from pyhanko.stamp import StaticStampStyle

FONT_FILES = [
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/Library/Fonts/Arial.ttf",
    os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "Fonts", "arial.ttf"),
]
LINE_GAP = 1.15    # line height as a multiple of font size
PAD = 0.04         # padding as a fraction of the box's smaller side


def _font():
    for f in FONT_FILES:
        if os.path.exists(f):
            return pymupdf.Font(fontfile=f), f
    return pymupdf.Font("helv"), None


def _pdf_date(dt):
    off = dt.strftime("%z") or "+0000"
    return dt.strftime("%Y.%m.%d"), dt.strftime("%H:%M:%S ") + f"{off[:3]}'{off[3:]}'"


def _split_lines(words, n):
    """Split words into n lines with lengths as even as possible."""
    total = sum(len(w) for w in words) + len(words) - 1
    target = total / n
    lines, cur = [], []
    for w in words:
        if cur and len(lines) < n - 1 and len(" ".join(cur + [w])) > target * 1.15:
            lines.append(" ".join(cur))
            cur = []
        cur.append(w)
    lines.append(" ".join(cur))
    return lines


def _fit_name(font, name, w, h):
    """Best (font size, lines) for the big name in a w×h area."""
    words = name.split() or [name]
    best = (0, [name])
    for n in range(1, len(words) + 1):
        lines = _split_lines(words, n)
        widest = max(font.text_length(l, 1) for l in lines)
        size = min(w / widest, h / (len(lines) * LINE_GAP - (LINE_GAP - 1)))
        if size > best[0]:
            best = (size, lines)
    return best


def _wrap(font, text, size, width):
    out, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if cur and font.text_length(trial, size) > width:
            out.append(cur)
            cur = word
        else:
            cur = trial
    out.append(cur)
    return out


def _fit_details(font, paragraphs, w, h):
    """paragraphs: (text, wrappable). Fixed lines like the date never wrap.
    Wrapping is used only when it lets the text be noticeably larger."""
    def layout(size, allow_wrap):
        return [l for text, wrap in paragraphs
                for l in (_wrap(font, text, size, w) if wrap and allow_wrap else [text])]

    def fit(allow_wrap):
        size = h  # shrink until every line fits both ways
        while size > 2:
            lines = layout(size, allow_wrap)
            if (len(lines) * LINE_GAP - (LINE_GAP - 1)) * size <= h and \
                    all(font.text_length(l, size) <= w for l in lines):
                return size, lines
            size *= 0.97
        return size, layout(size, allow_wrap)

    whole, wrapped = fit(False), fit(True)
    return whole if whole[0] >= 0.8 * wrapped[0] else wrapped


def _draw_lines(page, font, fontfile, lines, size, x, y_top, h, color=(0, 0, 0)):
    block_h = (len(lines) * LINE_GAP - (LINE_GAP - 1)) * size
    y = y_top + (h - block_h) / 2 + font.ascender * size
    for line in lines:
        page.insert_text((x, y), line, fontsize=size, fontname="F0",
                         fontfile=fontfile, color=color)
        y += size * LINE_GAP


WATERMARK_COLOR = "#F7CFCB"     # washed-out red, light enough to keep the text readable
_watermark_pdf = None


def _draw_watermark(page, width, height):
    """Faded red outline of the app mark, centred behind the stamp text (vector, not an image)."""
    global _watermark_pdf
    try:
        if _watermark_pdf is None:
            import icons
            svg = pymupdf.open(stream=icons.outline_svg(WATERMARK_COLOR).encode(), filetype="svg")
            _watermark_pdf = pymupdf.open("pdf", svg.convert_to_pdf())
        side = min(width, height) * 0.96
        x, y = (width - side) / 2, (height - side) / 2
        page.show_pdf_page(pymupdf.Rect(x, y, x + side, y + side), _watermark_pdf, 0, overlay=False)
    except Exception:
        pass   # the stamp is still valid without its watermark


def render(width, height, name, when=None, reason="", location=""):
    """Return the bytes of a one-page PDF (width×height pt) with the stamp."""
    when = when or datetime.now().astimezone()
    font, fontfile = _font()
    doc = pymupdf.open()
    page = doc.new_page(width=width, height=height)
    pad = PAD * min(width, height)
    col_w = (width - 3 * pad) / 2
    inner_h = height - 2 * pad
    _draw_watermark(page, width, height)

    size, lines = _fit_name(font, name, col_w, inner_h)
    _draw_lines(page, font, fontfile, lines, size, pad, pad, inner_h)

    d, t = _pdf_date(when)
    details = [("Digitally signed by", False), (name, True), (f"Date: {d}", False), (t, False)]
    if reason:
        details.append((f"Reason: {reason}", True))
    if location:
        details.append((f"Location: {location}", True))
    # Keep the details column readable: never larger than the name text.
    dsize, dlines = _fit_details(font, details, col_w, inner_h)
    _draw_lines(page, font, fontfile, dlines, min(dsize, size), 2 * pad + col_w, pad, inner_h)

    data = doc.tobytes(garbage=3, deflate=True)
    doc.close()
    return data


def style_for(box, name, when=None, reason="", location=""):
    """pyHanko stamp style whose appearance is the rendered stamp for this box."""
    w, h = abs(box[2] - box[0]), abs(box[3] - box[1])
    pdf = render(w, h, name, when, reason, location)
    fd, path = tempfile.mkstemp(suffix=".pdf", prefix="sigstamp_")
    with os.fdopen(fd, "wb") as f:
        f.write(pdf)
    style = StaticStampStyle(
        background=content.ImportedPdfPage(path), background_opacity=1.0, border_width=0,
    )
    return style, path


def signer_name(cert):
    subj = cert.subject.native
    return subj.get("common_name") or cert.subject.human_friendly
