"""Formatted text boxes and images: create, read back, re-format, move/resize, survive save and clean-up."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import pymupdf
from PIL import Image

import docops
import objfmt

T = tempfile.mkdtemp()
P = lambda n: os.path.join(T, n)  # noqa: E731
fails = []


def check(c, m):
    print(("ok   " if c else "FAIL ") + m)
    if not c:
        fails.append(m)


im = Image.new("RGB", (400, 200), (200, 30, 30))
for x in range(200, 400):
    for y in range(200):
        im.putpixel((x, y), (30, 30, 200))
im.save(P("pic.png"))
d = pymupdf.open()
pg = d.new_page()

# ---- text boxes
html = ('<p style="text-align:center;line-height:1.4"><b>Bold</b> <i>italic</i> <u>under</u> '
        '<span style="color:#c00000;font-size:18pt;font-family:serif">big red serif</span></p>')
a = objfmt.add_text(pg, pymupdf.Rect(50, 50, 300, 130), html, author="Me", fill="#FFFFCC", border="#0000FF", bw=2,
                    dashed=True, opacity=0.8, rotate=0)
x = a.xref
info = objfmt.text_info(pg, x)
check(info["fill"] == "#FFFFCC" and info["border"] == "#0000FF" and info["bw"] == 2 and info["dashed"]
      and abs(info["opacity"] - 0.8) < 1e-6 and "big red serif" in info["html"], "text box settings are stored and read back")
check(objfmt.kind_of(pg, a) == "text", "kind is text")
txt = pg.get_text()
d.save(P("t.pdf"))
r = pymupdf.open(P("t.pdf"))
ra = next(iter(r[0].annots()))
check(objfmt.text_info(r[0], ra.xref)["html"] == info["html"], "settings survive save and reopen")
na = objfmt.update_text(pg, x, border=None, fill="#CCFFCC", rotate=0, html=objfmt.plain_to_html("Second\nline", 14, "#003366", "mono", "right", bold=True))
i2 = objfmt.text_info(pg, na.xref)
check(i2["fill"] == "#CCFFCC" and i2["border"] is None and "Second" in i2["html"], "re-format changes the look and text")
check(i2["rect"].width > 240 and len(list(pg.annots())) == 1, "re-format keeps the box in place, one annotation")
na2 = objfmt.set_rect(pg, na.xref, pymupdf.Rect(100, 300, 400, 380))
check(abs(na2.rect.x0 - 100) < 0.5 and abs(na2.rect.y1 - 380) < 0.5 and "Second" in objfmt.text_info(pg, na2.xref)["html"],
      "a text box can be moved and resized with its formatting kept")
leg = pg.add_freetext_annot(pymupdf.Rect(50, 450, 300, 500), "Old plain box", fontsize=14, fontname="helv", text_color=(0.8, 0, 0))
leg.update()
li = objfmt.text_info(pg, leg.xref)
check("Old plain box" in li["html"] and "14" in li["html"] and "#cc0000" in li["html"].lower(), "a plain text box from before can be formatted")
hi = objfmt.add_text(pg, pymupdf.Rect(50, 520, 400, 580), "<p>हिन्दी पाठ and English</p>")
check(hi.xref > 0, "non-Latin text is accepted")
pdf = objfmt.preview_text(220, 80, html, fill="#EEEEEE")
check(pymupdf.open("pdf", pdf)[0].get_pixmap(dpi=40).width > 10, "preview renders")

# ---- images
img = objfmt.add_image(pg, pymupdf.Rect(50, 600, 250, 700), P("pic.png"), author="Me")
ix = img.xref
ii = objfmt.image_info(pg, ix)
check(ii and ii["orig_size"] == (400, 200) and objfmt.kind_of(pg, img) == "image", "image added with its original kept")
check(abs(img.rect.width / img.rect.height - 2.0) < 0.02, "image keeps its shape inside the box")
w0 = img.rect.width
im2 = objfmt.update_image(pg, ix, rot=90)
check(abs(im2.rect.width - w0 / 2) < 2 and abs(im2.rect.height - w0) < 2, "rotating 90 degrees turns the box")
im3 = objfmt.update_image(pg, im2.xref, rot=45, flip_h=True, opacity=0.5, border="#00AA00", bw=3, gray=False,
                          brightness=10, contrast=10, crop=[0.1, 0.0, 0.1, 0.2])
i3 = objfmt.image_info(pg, im3.xref)
check(i3["rot"] == 45 and i3["flip_h"] and abs(i3["opacity"] - 0.5) < 1e-6 and i3["crop"] == [0.1, 0.0, 0.1, 0.2],
      "rotation, flip, opacity, border, crop and adjustments are stored")
check(i3["orig_size"] == (400, 200), "re-formatting always starts from the original")
cx0 = (im3.rect.x0 + im3.rect.x1) / 2
im4 = objfmt.update_image(pg, im3.xref, rot=0, flip_h=False, crop=[0, 0, 0, 0], border=None, width=300)
check(abs(im4.rect.width - 300) < 1 and abs((im4.rect.x0 + im4.rect.x1) / 2 - cx0) < 1, "numeric width resizes around the centre")
im5 = objfmt.set_rect(pg, im4.xref, pymupdf.Rect(60, 610, 160, 650))
check(abs(im5.rect.width - 100) < 1 and abs(im5.rect.height - 40) < 1, "dragging the corners can stretch an unrotated picture")
im6 = objfmt.update_image(pg, im5.xref, gray=True)
gp = pymupdf.open("pdf", d.tobytes())
check(len(list(pg.annots())) == 4, "no leftover annotations after re-formatting")
d.save(P("all.pdf"), garbage=3, deflate=True)
r2 = pymupdf.open(P("all.pdf"))
imgs = [an for an in r2[0].annots() if objfmt.kind_of(r2[0], an) == "image"]
check(len(imgs) == 1 and objfmt.image_info(r2[0], imgs[0].xref)["orig_size"] == (400, 200),
      "the original picture survives saving with clean-up")
im7 = objfmt.update_image(r2[0], imgs[0].xref, rot=180)
check(objfmt.image_info(r2[0], im7.xref)["rot"] == 180, "a reopened file can still be re-formatted")

# ---- rotated pages
d2 = pymupdf.open()
p2 = d2.new_page()
p2.set_rotation(90)
t2 = objfmt.add_text(p2, pymupdf.Rect(40, 40, 240, 100), "<p>Rotated page</p>", border="#000000")
disp = objfmt.text_info(p2, t2.xref)["rect"]
check(abs(disp.x0 - 40) < 1 and abs(disp.y0 - 40) < 1 and abs(disp.width - 200) < 2, "positions follow the displayed (rotated) page")
i2r = objfmt.add_image(p2, pymupdf.Rect(40, 200, 240, 300), P("pic.png"))
dr = objfmt.image_info(p2, i2r.xref)["rect"]
check(abs(dr.width / dr.height - 2) < 0.05, "images on rotated pages keep their shape")

# ---- installed fonts are embedded (only the letters used), several boxes keep their own look, boxes grow
import fonts  # noqa: E402
fonts.refresh_index()
fam = next((f for f in ("Georgia", "Arial", "Times New Roman", "Courier New") if fonts.family_faces(f)), None)
d3 = pymupdf.open()
p3 = d3.new_page()
boxes = []
for k in range(4):
    boxes.append(objfmt.add_text(p3, pymupdf.Rect(40, 40 + k * 90, 300, 100 + k * 90),
                                 f'<p><span style="font-family:\'{fam}\';font-size:16pt">Box number {k}</span></p>',
                                 fill="#FFF3C4", border="#333333"))
d3.save(P("fonts.pdf"))
r3 = pymupdf.open(P("fonts.pdf"))
pix = r3[0].get_pixmap(dpi=40)
inks = []
for k in range(4):
    x, y = int(60 * 40 / 72), int((50 + k * 90) * 40 / 72)
    inks.append(pix.pixel(x, y))
check(all(c == inks[0] and c != (255, 255, 255) for c in inks), "every box on a page keeps its own drawn look (not just the last)")
raw = open(P("fonts.pdf"), "rb").read()
check(fam.replace(" ", "").encode() in raw.replace(b" ", b""), f"the installed font {fam} is embedded")
check(os.path.getsize(P("fonts.pdf")) < 120_000, "only the used letters are embedded (small file)")
long = "<p><span style=\"font-size:12pt\">" + "Wrapping words " * 40 + "</span></p>"
g = objfmt.add_text(p3, pymupdf.Rect(40, 420, 200, 450), long)
check(g.rect.height > 60, "a box grows downwards to fit its text")
# incremental save leaves everything that was there byte for byte (so earlier signatures stay valid)
d4 = pymupdf.open()
d4.new_page().insert_text((72, 72), "signed page")
d4.save(P("base.pdf"))
base = open(P("base.pdf"), "rb").read()
e4 = pymupdf.open(P("base.pdf"))
objfmt.add_text(e4[0], pymupdf.Rect(60, 200, 300, 260), "<p>Added later</p>", border="#000000")
e4.saveIncr()
now = open(P("base.pdf"), "rb").read()
check(now[:len(base)] == base and len(now) > len(base), "adding a text box is appended; the earlier bytes are untouched")
r5 = pymupdf.open(P("base.pdf"))
check(any(objfmt.kind_of(r5[0], a) == "text" for a in r5[0].annots()), "the appended text box is found after reopening")

# ---- editing page text in an installed font
d6 = pymupdf.open()
p6 = d6.new_page()
p6.insert_text((72, 100), "Payment is due within fifteen days.", fontsize=14)
fit = objfmt.replace_text_html(p6, p6.search_for("fifteen days"),
                               f'<p><span style="font-family:\'{fam}\';font-size:14pt">thirty days</span></p>', 14, "thirty days")
t6 = p6.get_text()
check(fit and "thirty days" in t6 and "fifteen" not in t6, "page text can be replaced with text in an installed font")

print("\n%d failure(s)" % len(fails))
sys.stdout.flush()
os._exit(1 if fails else 0)
