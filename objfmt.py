"""Formatted text boxes and images placed on pages: created, read back and re-formatted at any time.

A text box is a FreeText annotation with rich text (fonts, bold/italic/underline, colours, alignment, line spacing),
a fill, a border, opacity and rotation. An image is a stamp annotation whose picture is rendered from the original
(kept inside the file) with crop, flip, rotation, brightness/contrast, grey-scale and a border, so every change is
made from the original and nothing degrades. How each object was made is stored in a private /PSObj entry.
"""
import html as _html
import io
import json
import math
import re

import pymupdf

import docops
import fonts

KEY = "PSObj"
FAMILIES = {"sans": "sans-serif", "serif": "serif", "mono": "monospace"}
MAX_SIDE = 3000                      # longest side of the picture drawn into the file, in pixels

TEXT_DEFAULTS = dict(t="text", fill=None, border=None, bw=1.0, dashed=False, opacity=1.0, rotate=0)
IMAGE_DEFAULTS = dict(t="image", rot=0.0, flip_h=False, flip_v=False, crop=[0.0, 0.0, 0.0, 0.0], opacity=1.0,
                      border=None, bw=1.0, brightness=0, contrast=0, gray=False, stretch=1.0, ppp=1.0, orig=0)


# ───────────────────────────── stored settings ─────────────────────────────

def _save_props(doc, xref, props):
    doc.xref_set_key(xref, KEY, pymupdf.get_pdf_str(json.dumps(props, separators=(",", ":"))))


def _load_props(doc, xref):
    kind, val = doc.xref_get_key(xref, KEY)
    if kind == "null" or not val:
        return None
    try:
        return json.loads(val)
    except ValueError:
        return None


def kind_of(page, annot):
    """'text' for a text box, 'image' for one of our images, else None."""
    props = _load_props(page.parent, annot.xref)
    if props:
        return props.get("t")
    return "text" if annot.type[1] == "FreeText" else None


# ───────────────────────────── text boxes ─────────────────────────────

def plain_to_html(text, size=12, color="#000000", family="sans", align="left", bold=False, italic=False):
    """Simple formatted text for a new box: every line a paragraph in one style."""
    style = (f"font-family:{FAMILIES.get(family, family)};font-size:{size}pt;color:{color};"
             f"font-weight:{700 if bold else 400};font-style:{'italic' if italic else 'normal'}")
    return "".join(f'<p style="margin:0;text-align:{align}"><span style="{style}">{_html.escape(line) or "&#160;"}'
                   f"</span></p>" for line in text.split("\n"))


# ---- fonts and the drawn look of a text box

def plain_of(html):
    """The text of a text box's HTML, one paragraph per line."""
    t = re.sub(r"<br\s*/?>", "\n", html)
    t = re.sub(r"</p\s*>", "\n", t)
    t = re.sub(r"<[^>]+>", "", t)
    return _html.unescape(t).replace("\xa0", " ").strip("\n")


def _families_in(html):
    names = []
    for m in re.finditer(r"font-family\s*:\s*([^;\"]+)", html):
        for part in m.group(1).split(","):
            n = part.strip().strip("'\"")
            if n and n.lower() not in fonts.GENERIC and n not in names:
                names.append(n)
    return names


def html_assets(html):
    """CSS @font-face rules and an Archive holding the (subset) font files for the installed fonts the HTML uses."""
    plain = plain_of(html)
    css, arch, n = [], pymupdf.Archive(), 0
    for name in _families_in(html):
        faces = fonts.family_faces(name)
        for slot, (path, face) in faces.items():
            fname = f"font{n}.ttf"
            n += 1
            arch.add(fonts.subset_face(path, face, plain), fname)
            css.append("@font-face{font-family:'%s';src:url('%s');font-weight:%s;font-style:%s;}" % (
                name.replace("'", ""), fname, "bold" if "bold" in slot else "normal",
                "italic" if "italic" in slot else "normal"))
    return "".join(css), arch


_REF = re.compile(r"(\d+) 0 R")


def _clone(src, dst, xref, mapping):
    """Copy an object (and everything it points to) from one PDF into another; returns the new object number."""
    if xref in mapping:
        return mapping[xref]
    new = dst.get_new_xref()
    dst.update_object(new, "<<>>")                       # claim the number before cloning what it points to
    mapping[xref] = new
    text = _REF.sub(lambda m: f"{_clone(src, dst, int(m.group(1)), mapping)} 0 R", src.xref_object(xref, compressed=False))
    dst.update_object(new, text)
    if src.xref_is_stream(xref):
        for key in ("Filter", "DecodeParms", "Length"):
            dst.xref_set_key(new, key, "null")
        dst.update_stream(new, src.xref_stream(xref))
    return new


def _import_form(dst, pdf_bytes, width, height, opacity):
    """The one page of `pdf_bytes` as a form XObject in `dst`, wrapped to carry the opacity. Returns its object number."""
    src = pymupdf.open("pdf", pdf_bytes)
    page = src[0]
    kind, res = src.xref_get_key(page.xref, "Resources")
    mapping = {}
    if kind == "xref":
        res_text = f"{_clone(src, dst, int(res.split()[0]), mapping)} 0 R"
    else:
        res_text = _REF.sub(lambda m: f"{_clone(src, dst, int(m.group(1)), mapping)} 0 R", res if kind == "dict" else "<<>>")
    content = page.read_contents()
    inner = dst.get_new_xref()
    dst.update_object(inner, f"<</Type/XObject/Subtype/Form/BBox[0 0 {width:.3f} {height:.3f}]/Resources {res_text}>>")
    dst.update_stream(inner, content)
    src.close()
    outer = dst.get_new_xref()
    dst.update_object(outer, f"<</Type/XObject/Subtype/Form/BBox[0 0 {width:.3f} {height:.3f}]/Resources"
                             f"<</XObject<</C {inner} 0 R>>/ExtGState<</G<</ca {opacity:.3f}/CA {opacity:.3f}>>>>>>>>")
    dst.update_stream(outer, b"q /G gs /C Do Q")
    return outer


def _pad(p):
    return 3.0 + (p["bw"] if p["border"] and p["bw"] > 0 else 0)


def _needed_height(html, css, arch, width):
    try:
        res = pymupdf.Story(html, user_css=css, archive=arch).fit_height(width)
        return res.rect.height if res.big_enough else None
    except Exception:
        return None


def _draw_box(lw, lh, html, css, arch, p, turn=0):
    """A one-page PDF (lw x lh points, as the annotation lies on the page) showing the text box: fill, border and
    the formatted text, turned by `turn` degrees."""
    doc = pymupdf.open()
    pg = doc.new_page(width=lw, height=lh)
    r = pymupdf.Rect(0, 0, lw, lh)
    if p["fill"]:
        pg.draw_rect(r, color=None, fill=docops.hex_to_rgb(p["fill"]))
    if p["border"] and p["bw"] > 0:
        h = p["bw"] / 2
        pg.draw_rect(pymupdf.Rect(r.x0 + h, r.y0 + h, r.x1 - h, r.y1 - h), color=docops.hex_to_rgb(p["border"]),
                     width=p["bw"], dashes="[4 3] 0" if p["dashed"] else None)
    pad = _pad(p)
    inner = pymupdf.Rect(r.x0 + pad, r.y0 + pad, r.x1 - pad, r.y1 - pad)
    if not inner.is_empty:
        pg.insert_htmlbox(inner, html, css=css, archive=arch, scale_low=0, rotate=(-turn) % 360)       # MuPDF turns anticlockwise
    data = doc.tobytes(garbage=3, deflate=True)
    doc.close()
    return data


def _apply_look(doc, annot, rect, html, p, page_rotation):
    """Replace the annotation's appearance with the drawn text box. `rect`: the annotation's rectangle on the page."""
    turn = (int(p["rotate"]) - page_rotation) % 360               # the page itself is shown turned: turn back
    css, arch = html_assets(html)
    pdf = _draw_box(rect.width, rect.height, html, css, arch, p, turn)
    form = _import_form(doc, pdf, rect.width, rect.height, p["opacity"])
    doc.xref_set_key(annot.xref, "AP", f"<</N {form} 0 R>>")


def add_text(page, displayed_rect, html, author=None, **props):
    """A text box on the displayed page. props: fill, border, bw, dashed, opacity, rotate (0/90/180/270).
    Any installed font can be used in the HTML; the box grows downwards if the text needs more room."""
    p = dict(TEXT_DEFAULTS, **props)
    shown = pymupdf.Rect(displayed_rect)
    rot = int(p["rotate"]) % 360
    if (rot - page.rotation) % 360 == 0:                       # upright: grow the box to fit the text
        css, arch = html_assets(html)
        need = _needed_height(html, css, arch, max(shown.width - 2 * _pad(p), 8))
        if need is not None and need + 2 * _pad(p) > shown.height:
            shown.y1 = shown.y0 + need + 2 * _pad(p)
    rect = docops.displayed_to_page(page, shown)
    a = page.add_freetext_annot(rect, " ", fontsize=12, fontname="helv")
    a.set_info(content=plain_of(html), title=author or "")
    a.update()                       # settle MuPDF's own appearance first: it would overwrite ours if left "dirty"
    doc = page.parent
    _apply_look(doc, a, rect, html, p, page.rotation)
    doc.xref_set_key(a.xref, "F", "4")
    _save_props(doc, a.xref, dict(p, html=html))
    return a


def _legacy_html(page, a):
    """The text of a plain FreeText annotation (made before text boxes were formatted) as simple HTML."""
    size, color = 12.0, "#000000"
    kind, da = page.parent.xref_get_key(a.xref, "DA")
    if kind == "string":
        parts = da.split()
        try:
            if "rg" in parts:
                i = parts.index("rg")
                color = "#%02x%02x%02x" % tuple(round(float(v) * 255) for v in parts[i - 3:i])
            if "Tf" in parts:
                size = float(parts[parts.index("Tf") - 1])
        except (ValueError, IndexError):
            pass
    return plain_to_html(a.info.get("content", ""), size=size, color=color)


def text_info(page, xref):
    """Everything about a text box: html, fill, border, bw, dashed, opacity, rotate, rect (displayed)."""
    a = docops.annot_by_xref(page, xref)
    if a is None:
        return None
    props = _load_props(page.parent, xref)
    if props is None:
        props = dict(TEXT_DEFAULTS, html=_legacy_html(page, a))
    props = dict(TEXT_DEFAULTS, **props)
    props["rect"] = docops.page_to_displayed(page, a.rect)
    return props


def update_text(page, xref, html=None, rect=None, **changes):
    """Re-format a text box (new text and/or look). Returns the new annotation (its xref changes)."""
    info = text_info(page, xref)
    a = docops.annot_by_xref(page, xref)
    author = a.info.get("title") or None
    r = pymupdf.Rect(rect) if rect is not None else info["rect"]
    props = {k: info[k] for k in TEXT_DEFAULTS if k != "t"}
    props.update({k: v for k, v in changes.items() if k in props})
    page.delete_annot(a)
    return add_text(page, r, html if html is not None else info["html"], author=author, **props)


def preview_text(width, height, html, **props):
    """One-page PDF (bytes) showing how a text box will look."""
    doc = pymupdf.open()
    page = doc.new_page(width=width + 16, height=height + 16)
    add_text(page, pymupdf.Rect(8, 8, width + 8, height + 8), html, **props)
    data = doc.tobytes()
    doc.close()
    return data


# ───────────────────────────── images ─────────────────────────────

def _store_blob(doc, data):
    xref = doc.get_new_xref()
    doc.update_object(xref, "<<>>")
    doc.update_stream(xref, data, compress=False)
    return xref


def _read_blob(doc, xref):
    return doc.xref_stream(xref) if xref else None


def _link_blob(doc, annot_xref, blob_xref):
    """A real reference from the annotation to the original picture, so saving with clean-up keeps it."""
    doc.xref_set_key(annot_xref, "PSOrig", f"{blob_xref} 0 R")


def _blob_xref(doc, annot_xref, fallback=0):
    kind, val = doc.xref_get_key(annot_xref, "PSOrig")
    if kind == "xref":
        return int(val.split()[0])
    return fallback


def _process(orig, p, view=0):
    """The picture with crop, flip, stretch, adjustments, border and rotation applied: (PIL image, scale).
    view: rotation of the page, so that the picture looks upright when the page is shown."""
    from PIL import Image, ImageDraw, ImageEnhance, ImageOps
    im = Image.open(io.BytesIO(orig))
    im = ImageOps.exif_transpose(im).convert("RGBA")
    w, h = im.size
    l, t, r, b = (max(0.0, min(0.95, v)) for v in p["crop"])
    if l + r > 0.95:
        r = 0.95 - l
    if t + b > 0.95:
        b = 0.95 - t
    if any((l, t, r, b)):
        im = im.crop((round(w * l), round(h * t), round(w * (1 - r)), round(h * (1 - b))))
    if p["flip_h"]:
        im = ImageOps.mirror(im)
    if p["flip_v"]:
        im = ImageOps.flip(im)
    if abs(p["stretch"] - 1.0) > 1e-3:
        im = im.resize((im.width, max(1, round(im.height * p["stretch"]))), Image.LANCZOS)
    alpha = im.getchannel("A")
    rgb = im.convert("RGB")
    if p["gray"]:
        rgb = ImageOps.grayscale(rgb).convert("RGB")
    if p["brightness"]:
        rgb = ImageEnhance.Brightness(rgb).enhance(1 + p["brightness"] / 100)
    if p["contrast"]:
        rgb = ImageEnhance.Contrast(rgb).enhance(1 + p["contrast"] / 100)
    im = rgb.convert("RGBA")
    im.putalpha(alpha)
    scale = 1.0
    if max(im.size) > MAX_SIDE:
        scale = MAX_SIDE / max(im.size)
        im = im.resize((max(1, round(im.width * scale)), max(1, round(im.height * scale))), Image.LANCZOS)
    if p["border"] and p["bw"] > 0:
        px = max(1, round(p["bw"] / (p["ppp"] / scale)))
        ImageDraw.Draw(im).rectangle([0, 0, im.width - 1, im.height - 1], outline=p["border"], width=px)
    turn = p["rot"] - view
    if turn % 360:
        im = im.rotate(-turn, expand=True, resample=Image.BICUBIC)
    return im, scale


def _render(page, orig, p, center):
    """Draw the picture into a new stamp annotation centred on `center` (page space). Returns the annotation."""
    im, scale = _process(orig, p, page.rotation)
    p["ppp"] = p["ppp"] / scale
    buf = io.BytesIO()
    im.save(buf, "PNG")
    w, h = im.width * p["ppp"], im.height * p["ppp"]
    rect = pymupdf.Rect(center.x - w / 2, center.y - h / 2, center.x + w / 2, center.y + h / 2)
    a = page.add_stamp_annot(rect, stamp=buf.getvalue())
    a.set_opacity(p["opacity"])
    a.update()
    return a


def add_image(page, displayed_rect, source, author=None, **props):
    """Place a picture (path or bytes), fitted inside the rectangle on the displayed page, keeping its shape."""
    orig = bytes(source) if isinstance(source, (bytes, bytearray)) else open(source, "rb").read()
    p = dict(IMAGE_DEFAULTS, **props)
    from PIL import Image
    probe = Image.open(io.BytesIO(orig))
    probe.load()
    iw, ih = probe.size
    shown = pymupdf.Rect(displayed_rect)
    rect = docops.displayed_to_page(page, shown)
    p["ppp"] = min(shown.width / iw, shown.height / ih)
    p["orig"] = _store_blob(page.parent, orig)
    a = _render(page, orig, p, (rect.tl + rect.br) / 2)
    if author:
        a.set_info(title=author)
        a.update()
    _save_props(page.parent, a.xref, p)
    _link_blob(page.parent, a.xref, p["orig"])
    return a


def image_info(page, xref):
    """Settings of a picture plus 'rect' (displayed) and 'orig_size' (pixels); None if it isn't one of ours."""
    a = docops.annot_by_xref(page, xref)
    p = _load_props(page.parent, xref) if a is not None else None
    if not p or p.get("t") != "image":
        return None
    p = dict(IMAGE_DEFAULTS, **p)
    p["orig"] = _blob_xref(page.parent, xref, p["orig"])
    p["rect"] = docops.page_to_displayed(page, a.rect)
    orig = _read_blob(page.parent, p["orig"])
    if orig:
        from PIL import Image
        p["orig_size"] = Image.open(io.BytesIO(orig)).size
    return p


def update_image(page, xref, rect=None, width=None, **changes):
    """Re-format a picture from its original. `rect` (displayed) moves / resizes it by hand; `width` sets the
    width in points of the cropped, unrotated picture. Returns the new annotation."""
    info = image_info(page, xref)
    a = docops.annot_by_xref(page, xref)
    old = a.rect
    author = a.info.get("title") or None
    p = {k: info[k] for k in IMAGE_DEFAULTS}
    p.update({k: v for k, v in changes.items() if k in p and k not in ("t", "orig", "ppp")})
    orig = _read_blob(page.parent, p["orig"])
    if orig is None:
        raise ValueError("The original picture is missing from this file.")
    center = (old.tl + old.br) / 2
    p["ppp"] = info["ppp"]
    if rect is not None:                                  # moved and/or resized by hand
        new = docops.displayed_to_page(page, rect)
        center = (new.tl + new.br) / 2
        if old.width > 0 and old.height > 0:
            sx, sy = new.width / old.width, new.height / old.height
            if page.rotation in (90, 270):                # the page's axes are swapped against the picture's
                sx, sy = sy, sx
            p["ppp"] = info["ppp"] * sx
            if p["rot"] % 180 == 0 and abs(sx - sy) > 1e-3:           # not rotated: stretch it
                p["stretch"] = max(0.05, p["stretch"] * sy / sx)
    elif width:
        from PIL import Image
        iw = Image.open(io.BytesIO(orig)).width
        kept = 1 - max(0, min(0.95, p["crop"][0])) - max(0, min(0.95, p["crop"][2]))
        p["ppp"] = width / max(iw * kept, 1)
    page.delete_annot(a)
    na = _render(page, orig, p, center)
    if author:
        na.set_info(title=author)
        na.update()
    _save_props(page.parent, na.xref, p)
    _link_blob(page.parent, na.xref, p["orig"])
    return na


def picture_width(info):
    """Width in points of the cropped picture before rotation, at its current scale."""
    iw, _ih = info["orig_size"]
    return iw * (1 - info["crop"][0] - info["crop"][2]) * info["ppp"]


def preview_image(orig, props, max_side=360):
    """PNG bytes of the picture with the settings applied, for a dialog preview."""
    p = dict(IMAGE_DEFAULTS, **props)
    p["ppp"] = 1.0
    im, _ = _process(orig, p)
    im.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


# ───────────────────────────── move / resize any annotation ─────────────────────────────

def set_rect(page, xref, displayed_rect):
    """Move and/or resize an annotation. Returns the (possibly re-created) annotation."""
    a = docops.annot_by_xref(page, xref)
    if a is None:
        return None
    kind = kind_of(page, a)
    if kind == "image" and image_info(page, xref):
        return update_image(page, xref, rect=displayed_rect)
    if kind == "text":
        return update_text(page, xref, rect=displayed_rect)          # the look is drawn by us: re-draw it
    a.set_rect(docops.displayed_to_page(page, displayed_rect))
    a.update()
    return a


# ───────────────────────────── editing the text that is already on a page ─────────────────────────────

def replace_text_html(page, rects, html, size, plain):
    """Replace the page text under `rects` (page space) with formatted `html`, in any installed font. The old text is
    permanently removed. Returns True if the new text fitted."""
    rects = [pymupdf.Rect(r) for r in rects]
    if not rects:
        return False
    if page.rotation:                                      # keep rotated pages on the simple, proven path
        return docops.replace_text(page, rects, plain)
    area = pymupdf.Rect(rects[0])
    for r in rects[1:]:
        area |= r
    for r in rects:
        page.add_redact_annot(r, fill=False)
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
    width = max(area.width, min(size * 0.55 * max(len(l) for l in plain.split("\n")), page.rect.x1 - 12 - area.x0))
    box = pymupdf.Rect(area.x0 - 1, area.y0 - size * 0.25, min(area.x0 + width + 2, page.rect.x1 - 6),
                       area.y1 + size * 0.6)
    css, arch = html_assets(html)
    spare, _scale = page.insert_htmlbox(box, html, css=css, archive=arch, scale_low=0.6)
    return spare >= 0
