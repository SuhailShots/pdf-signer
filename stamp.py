"""Visible signature appearances.

A profile (see appearance.py) chooses one of seven styles and the details to show; this module draws it with
PyMuPDF as a one-page PDF exactly the size of the signature box, which pyHanko then embeds as the field's
appearance. Fonts and pictures are embedded, so the signature looks the same wherever the PDF is opened.
"""
import io
import os
import tempfile
from datetime import datetime

import pymupdf
from pyhanko.pdf_utils import content
from pyhanko.stamp import StaticStampStyle

import appearance
import docops
import fonts

LINE_GAP = 1.15    # line height as a multiple of font size
PAD = 0.04         # padding as a fraction of the box's smaller side


# ───────────────────────────── information shown ─────────────────────────────

def signer_name(cert):
    subj = cert.subject.native
    return subj.get("common_name") or cert.subject.human_friendly


def cert_info(cert, when=None, reason="", location="", contact="", display_name=""):
    """What an appearance can show about this signing."""
    subj = cert.subject.native
    return dict(
        name=(display_name or "").strip() or signer_name(cert), cert_name=signer_name(cert),
        issuer=cert.issuer.native.get("common_name", ""), org=subj.get("organization_name", ""),
        serial=f"{cert.serial_number:X}"[:24], when=when or datetime.now().astimezone(),
        reason=reason, location=location, contact=contact)


def sample_info(name="Your Name", reason="", location="", contact=""):
    return dict(name=name, cert_name=name, issuer="Certifying Authority", org="Your Organisation", serial="3A5F9C21B07D",
                when=datetime.now().astimezone(), reason=reason, location=location, contact=contact)


def _utc_offset(dt):
    off = dt.strftime("%z") or "+0000"
    return f"{off[:3]}'{off[3:]}'"


def date_lines(fmt, when):
    if fmt == "iso":
        return [f"Date: {when:%Y-%m-%d %H:%M:%S}"]
    if fmt == "long":
        return [f"Date: {when.day} {when:%B %Y, %H:%M}"]
    if fmt == "short":
        return [f"Date: {when:%d/%m/%Y}"]
    if fmt == "indian":
        return [f"Date: {when:%d-%m-%Y %H:%M}"]
    return [f"Date: {when:%Y.%m.%d}", f"{when:%H:%M:%S} {_utc_offset(when)}"]


def details(p, info, with_name=True, with_label=True, one_line_date=False):
    """The text lines of an appearance: [(text, may wrap)]. one_line_date keeps the date on a single line."""
    out = []
    if with_label and p["show_label"] and p["label"]:
        out.append((p["label"], False))
    if with_name and p["show_name"]:
        out.append((info["name"], True))
    if p["show_org"] and info.get("org"):
        out.append((info["org"], True))
    if p["show_issuer"] and info.get("issuer"):
        out.append((f"Issued by {info['issuer']}", True))
    if p["show_serial"] and info.get("serial"):
        out.append((f"Serial: {info['serial']}", False))
    if p["show_date"]:
        dl = date_lines(p["date_format"], info["when"])
        out += [(" ".join(dl), False)] if one_line_date else [(t, False) for t in dl]
    if p["show_reason"] and info.get("reason"):
        out.append((f"Reason: {info['reason']}", True))
    if p["show_location"] and info.get("location"):
        out.append((f"Location: {info['location']}", True))
    if p["show_contact"] and info.get("contact"):
        out.append((f"Contact: {info['contact']}", True))
    for line in (p["custom_text"] or "").splitlines():
        if line.strip():
            out.append((line.strip(), True))
    return out


# ───────────────────────────── text layout ─────────────────────────────

def _split_lines(words, n):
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


def _fit_name(fs, name, w, h):
    """Best (font size, lines) for a large name in a w×h area, split over lines when that makes it bigger."""
    words = name.split() or [name]
    best = (0, [name])
    for n in range(1, len(words) + 1):
        lines = _split_lines(words, n)
        widest = max(fs.width(l, 1) for l in lines) or 1
        size = min(w / widest, h / (len(lines) * LINE_GAP - (LINE_GAP - 1)))
        if size > best[0]:
            best = (size, lines)
    return best


def _wrap(fs, text, size, width):
    out, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if cur and fs.width(trial, size) > width:
            out.append(cur)
            cur = word
        else:
            cur = trial
    out.append(cur)
    return out


def _fit_details(fs, paragraphs, w, h, max_size=None):
    """Largest text size at which the paragraphs fit w×h. Fixed lines (the date) never wrap; wrapping is used
    only when it lets the text be noticeably bigger."""
    def layout(size, allow_wrap):
        return [l for text, wrap in paragraphs for l in (_wrap(fs, text, size, w) if wrap and allow_wrap else [text])]

    def fit(allow_wrap):
        size = min(h, max_size or h)
        while size > 2:
            lines = layout(size, allow_wrap)
            if (len(lines) * LINE_GAP - (LINE_GAP - 1)) * size <= h and all(fs.width(l, size) <= w for l in lines):
                return size, lines
            size *= 0.97
        return size, layout(size, allow_wrap)

    whole, wrapped = fit(False), fit(True)
    return whole if whole[0] >= 0.8 * wrapped[0] else wrapped


def _draw_lines(page, fs, lines, size, x, y_top, h, color, align="left", width=0, valign="middle"):
    block_h = (len(lines) * LINE_GAP - (LINE_GAP - 1)) * size
    y = y_top + ((h - block_h) / 2 if valign == "middle" else 0) + fs.ascender * size
    for line in lines:
        dx = 0
        if align == "center":
            dx = (width - fs.width(line, size)) / 2
        elif align == "right":
            dx = width - fs.width(line, size)
        fs.draw(page, (x + dx, y), line, size, color)
        y += size * LINE_GAP


# ───────────────────────────── colours, background, pictures ─────────────────────────────

def _rgb(hexstr):
    return docops.hex_to_rgb(hexstr)


def _tint(hexstr, amount):
    """Mix a colour with white: amount 0 = the colour, 1 = white."""
    r, g, b = _rgb(hexstr)
    return (r + (1 - r) * amount, g + (1 - g) * amount, b + (1 - b) * amount)


def _hex(rgb):
    return "#%02X%02X%02X" % tuple(round(c * 255) for c in rgb)


def _faded_png(path, strength=0.2):
    """The picture at `strength` opacity as PNG bytes (PyMuPDF can't draw a picture semi-transparently)."""
    from PIL import Image
    im = Image.open(path).convert("RGBA")
    im.putalpha(im.getchannel("A").point(lambda v: int(v * strength)))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


_logo_cache = {}


def _draw_watermark(page, W, H, p):
    kind = p["watermark"]
    try:
        if kind == "app":
            import icons
            color = _hex(_tint(p["accent"], 0.8))
            if color not in _logo_cache:
                svg = pymupdf.open(stream=icons.outline_svg(color).encode(), filetype="svg")
                _logo_cache[color] = pymupdf.open("pdf", svg.convert_to_pdf())
            side = min(W, H) * 0.96
            page.show_pdf_page(pymupdf.Rect((W - side) / 2, (H - side) / 2, (W + side) / 2, (H + side) / 2),
                               _logo_cache[color], 0, overlay=False)
        elif kind == "image":
            path = p["watermark_image"] if p["watermark_image"] and os.path.exists(p["watermark_image"]) else p["image"]
            if path and os.path.exists(path):
                page.insert_image(pymupdf.Rect(2, 2, W - 2, H - 2), stream=_faded_png(path, p["watermark_opacity"] / 100),
                                  keep_proportion=True, overlay=False)
    except Exception:
        pass        # the signature is still valid without its background mark


def _draw_frame(page, W, H, p):
    bg = p["background"]
    r = pymupdf.Rect(0.5, 0.5, W - 0.5, H - 0.5)
    if bg in ("white", "tint"):
        page.draw_rect(r, color=None, fill=(1, 1, 1) if bg == "white" else _tint(p["accent"], 0.93))
    if p["border"]:
        page.draw_rect(r, color=_rgb(p["accent"]), fill=None, width=max(0.9, min(W, H) * 0.012),
                       radius=min(0.12, 6 / max(min(W, H), 1)))


def _has_image(p):
    return bool(p["image"]) and os.path.exists(p["image"])


def _uses_picture(p):
    """Is the signature picture drawn? The picture styles always do; other styles only when it is switched on."""
    return _has_image(p) and (p["show_picture"] or p["style"] in ("image_left", "image_only"))


# ───────────────────────────── the seven styles ─────────────────────────────

def _classic(page, W, H, p, info, nf, tf, pad):
    col_w, inner_h = (W - 3 * pad) / 2, H - 2 * pad
    color = _rgb(p["color"])
    paras = details(p, info, with_name=p["show_name"])
    if not p["show_name"]:                                  # no big name: the details use the whole width
        if paras:
            dsize, dlines = _fit_details(tf, paras, W - 2 * pad, inner_h, max_size=H * 0.34)
            _draw_lines(page, tf, dlines, dsize, pad, pad, inner_h, color)
        return
    size, lines = _fit_name(nf, info["name"], col_w, inner_h)
    _draw_lines(page, nf, lines, size, pad, pad, inner_h, color)
    if paras:
        dsize, dlines = _fit_details(tf, paras, col_w, inner_h, max_size=size)
        _draw_lines(page, tf, dlines, dsize, 2 * pad + col_w, pad, inner_h, color)


def _compact(page, W, H, p, info, nf, tf, pad):
    iw, ih = W - 2 * pad, H - 2 * pad
    paras = details(p, info)
    if paras:
        size, lines = _fit_details(tf, paras, iw, ih, max_size=H * 0.34)
        _draw_lines(page, tf, lines, size, pad, pad, ih, _rgb(p["color"]))


def _script(page, W, H, p, info, nf, tf, pad):
    iw, ih = W - 2 * pad, H - 2 * pad
    color = _rgb(p["color"])
    paras = details(p, info, with_name=False, one_line_date=True)
    if not p["show_name"]:
        if paras:
            dsize, dlines = _fit_details(tf, paras, iw, ih, max_size=H * 0.3)
            _draw_lines(page, tf, dlines, dsize, pad, pad, ih, color)
        return
    top = ih * (0.58 if paras else 0.9)
    span = (nf.ascender - nf.descender) or 1.2
    size = min(iw / (nf.width(info["name"], 1) or 1), top / span)
    _draw_lines(page, nf, [info["name"]], size, pad, pad, top, color)
    if paras:
        y = pad + top + ih * 0.03
        page.draw_line((pad, y), (W - pad, y), color=_rgb(p["accent"]), width=0.7)
        rest = H - pad - (y + ih * 0.03)
        dsize, dlines = _fit_details(tf, paras, iw, rest, max_size=H * 0.2)
        _draw_lines(page, tf, dlines, dsize, pad, y + ih * 0.03, rest, color, valign="top")


def _image_left(page, W, H, p, info, nf, tf, pad):
    if not _uses_picture(p):
        return _compact(page, W, H, p, info, nf, tf, pad)
    iw, ih = W - 3 * pad, H - 2 * pad
    left_w = iw * 0.44
    page.insert_image(pymupdf.Rect(pad, pad, pad + left_w, pad + ih), filename=p["image"], keep_proportion=True)
    paras = details(p, info)
    if paras:
        size, lines = _fit_details(tf, paras, iw - left_w - pad, ih, max_size=H * 0.34)
        _draw_lines(page, tf, lines, size, 2 * pad + left_w, pad, ih, _rgb(p["color"]))


def _image_only(page, W, H, p, info, nf, tf, pad):
    if not _uses_picture(p):
        return _compact(page, W, H, p, info, nf, tf, pad)
    iw, ih = W - 2 * pad, H - 2 * pad
    caption = " · ".join(t for t, _ in details(p, info) if t)
    cap_h = ih * 0.2 if caption else 0
    page.insert_image(pymupdf.Rect(pad, pad, pad + iw, pad + ih - cap_h), filename=p["image"], keep_proportion=True)
    if caption:
        size = min(cap_h * 0.8, iw / (tf.width(caption, 1) or 1))
        _draw_lines(page, tf, [caption], size, pad, pad + ih - cap_h, cap_h, _rgb(p["color"]), align="center", width=iw)


def _stamp(page, W, H, p, info, nf, tf, pad):
    iw, ih = W - 2 * pad - 2, H - 2 * pad - 2
    x, y = pad + 1, pad + 1
    accent, color = _rgb(p["accent"]), _rgb(p["color"])
    if p["label"] and p["show_label"]:
        head = p["label"].upper()
        hsize = min(ih * 0.2, iw / (tf.width(head, 1) or 1))
        _draw_lines(page, tf, [head], hsize, x, y, hsize * 1.3, accent, align="center", width=iw)
        y += hsize * 1.5
        page.draw_line((x, y - hsize * 0.1), (x + iw, y - hsize * 0.1), color=accent, width=0.6)
    rest = H - pad - 1 - y
    if p["show_name"]:
        nsize, nlines = _fit_name(nf, info["name"], iw, rest * 0.52)
        _draw_lines(page, nf, nlines, nsize, x, y, rest * 0.52, color, align="center", width=iw)
        y += rest * 0.52
        rest -= rest * 0.52
    paras = details(p, info, with_name=False, with_label=False, one_line_date=True)
    if paras and rest > 4:
        dsize, dlines = _fit_details(tf, paras, iw, rest, max_size=H * 0.2)
        _draw_lines(page, tf, dlines, dsize, x, y, rest, color, align="center", width=iw)


def _minimal(page, W, H, p, info, nf, tf, pad):
    iw, ih = W - 2 * pad, H - 2 * pad
    color = _rgb(p["color"])
    date = " ".join(date_lines(p["date_format"], info["when"])).replace("Date: ", "") if p["show_date"] else ""
    if not p["show_name"]:
        if date:
            dsize = min(ih * 0.4, iw / (tf.width(date, 1) or 1))
            _draw_lines(page, tf, [date], dsize, pad, pad, ih, color, align="center", width=iw)
        return
    top = ih * (0.68 if date else 1.0)
    span = (nf.ascender - nf.descender) or 1.2
    size = min(iw / (nf.width(info["name"], 1) or 1), top / span)
    _draw_lines(page, nf, [info["name"]], size, pad, pad, top, color, align="center", width=iw)
    if date:
        dsize = min(ih * 0.2, iw / (tf.width(date, 1) or 1))
        _draw_lines(page, tf, [date], dsize, pad, pad + top, ih - top, color, align="center", width=iw)


STYLE_FUNCS = {"classic": _classic, "script": _script, "image_left": _image_left, "image_only": _image_only,
               "compact": _compact, "stamp": _stamp, "minimal": _minimal}


# ───────────────────────────── entry points ─────────────────────────────

def render_profile(width, height, profile, info):
    """Bytes of a one-page PDF (width × height points) showing the signature appearance."""
    p = appearance.normalized(profile)
    info = dict(info, name=p["display_name"].strip() or info.get("cert_name") or info["name"])
    nf = fonts.FontSpec(p["name_font"], info["name"])
    tf = fonts.FontSpec(p["text_font"], " ".join(t for t, _ in details(p, info)))
    doc = pymupdf.open()
    page = doc.new_page(width=width, height=height)
    _draw_frame(page, width, height, p)
    _draw_watermark(page, width, height, p)
    pad = PAD * min(width, height)
    if p["border"] or p["style"] == "stamp":
        pad *= 1.6
    if p["show_picture"] and _has_image(p) and p["style"] not in ("image_left", "image_only"):
        pic_w = width * 0.3                                  # the picture on the left, the style in the rest
        page.insert_image(pymupdf.Rect(pad, pad, pad + pic_w, height - pad), filename=p["image"], keep_proportion=True)
        inner = dict(p, show_picture=False, watermark="none", background="none", border=False)
        sub = pymupdf.open("pdf", render_profile(width - pic_w - pad, height, inner, info))
        page.show_pdf_page(pymupdf.Rect(pic_w + pad, 0, width, height), sub, 0)
        sub.close()
    else:
        STYLE_FUNCS.get(p["style"], _classic)(page, width, height, p, info, nf, tf, pad)
    data = doc.tobytes(garbage=3, deflate=True)
    doc.close()
    return data


def render(width, height, name, when=None, reason="", location=""):
    """The classic appearance (kept for callers that don't use profiles)."""
    info = sample_info(name, reason, location)
    info["when"] = when or info["when"]
    return render_profile(width, height, appearance.builtin_profiles()[0], info)


def style_for(box, cert, when=None, reason="", location="", contact="", profile=None):
    """pyHanko stamp style whose appearance is the drawn signature for this box."""
    p = appearance.normalized(profile or appearance.builtin_profiles()[0])
    info = cert_info(cert, when, reason, location, contact, p["display_name"])
    w, h = abs(box[2] - box[0]), abs(box[3] - box[1])
    pdf = render_profile(w, h, p, info)
    fd, path = tempfile.mkstemp(suffix=".pdf", prefix="sigstamp_")
    with os.fdopen(fd, "wb") as f:
        f.write(pdf)
    style = StaticStampStyle(background=content.ImportedPdfPage(path), background_opacity=1.0, border_width=0)
    return style, path
