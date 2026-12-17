"""Signature appearances: every style renders, profiles persist, a drawn picture works, signing with a style
keeps the signature valid, and the appearance window opens and edits a profile."""
import datetime
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
T = tempfile.mkdtemp()
os.environ["PDFSIGNER_DATA"] = os.path.join(T, "data")

import pymupdf
from cryptography import x509 as cx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from pyhanko.sign import signers

import appearance
import fonts
import osutil
import signing
import stamp

fails = []


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


def text_of(pdf):
    d = pymupdf.open("pdf", pdf)
    t = d[0].get_text()
    d.close()
    return t


# a signature picture
img = os.path.join(T, "sig.png")
pm = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 200, 60), False)
pm.set_rect(pm.irect, (20, 30, 120))
pm.save(img)
saved_img = appearance.import_image(img)
check(os.path.dirname(saved_img).startswith(os.environ["PDFSIGNER_DATA"]), "picture copied into the app folder")

info = stamp.sample_info("Suhail Sheikh", reason="I approve", location="Mumbai", contact="a@b.c")
for prof in appearance.builtin_profiles():
    prof["image"] = saved_img
    pdf = stamp.render_profile(300, 100, prof, info)
    check(pdf[:4] == b"%PDF", f"style {prof['style']} renders")
    t = text_of(pdf)
    if prof["style"] != "image_only":
        check("Suhail" in t, f"style {prof['style']} shows the name")
    if prof["style"] in ("image_left", "image_only"):
        d = pymupdf.open("pdf", pdf)
        check(len(d[0].get_images()) >= 1, f"style {prof['style']} embeds the picture")
        d.close()

# custom name, hidden details, date format, Hindi falls back to a font that has it
p = appearance.style_defaults("classic") | {"display_name": "Dr. A. Kumar", "show_reason": False, "date_format": "iso"}
t = text_of(stamp.render_profile(300, 100, p, info))
check("Dr. A. Kumar" in t or "Kumar" in t, "custom name replaces the certificate name")
check("I approve" not in t, "hidden detail is not drawn")
hi = appearance.style_defaults("script") | {"display_name": "सुहैल शेख"}
check(len(text_of(stamp.render_profile(300, 100, hi, info)).strip()) > 0, "Hindi name renders in any font")

# persistence
data = appearance.load()
check(data["current"]["style"] == "classic", "default current style is classic")
saved = appearance.save_preset(p | {"name": "Office"}, "Office")
check(any(x["name"] == "Office" for x in appearance.load()["presets"]), "preset saved")
check(appearance.current_profile()["display_name"] == "Dr. A. Kumar", "saved preset becomes current")
appearance.save_preset(p | {"display_name": "Changed"}, "office")
check(len(appearance.load()["presets"]) == 1, "same name replaces the preset")
appearance.delete_preset(saved["id"])
check(appearance.load()["presets"] == [], "preset deleted")

# fonts
check(fonts.FontSpec("sans").width("abc", 10) > 0, "standard font measures")
if fonts.script_fonts():
    key = fonts.script_fonts()[0][0]
    check(fonts.FontSpec(key, "Name").width("Name", 20) > 0, "script font measures")
fk = fonts.preferred_script_key()
print("preferred script font:", fk)

# the draw dialog
from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QApplication
app = QApplication.instance() or QApplication([])
import appearancedlg
dd = appearancedlg.DrawSignatureDialog()
dd.canvas.strokes = [[QPointF(30 + i * 8, 100 + (i % 5) * 9) for i in range(40)]]
dd._accept()
check(dd.path and os.path.exists(dd.path), "drawn signature saved")
from PySide6.QtGui import QImage
qi = QImage(dd.path)
check(qi.hasAlphaChannel() and qi.pixelColor(0, 0).alpha() == 0, "drawn signature has a transparent background")

# drawing with real mouse events and real painting (a name clash once made painting crash the app)
from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QMouseEvent
dd2 = appearancedlg.DrawSignatureDialog()
dd2.show()
cv = dd2.canvas
cv.grab()                                              # paints the empty canvas
for k, kind in enumerate(("press", "move", "move", "move", "release")):
    pt = QPoint(40 + k * 60, 90 + (k % 2) * 40)
    t = {"press": QEvent.MouseButtonPress, "move": QEvent.MouseMove, "release": QEvent.MouseButtonRelease}[kind]
    ev = QMouseEvent(t, pt, cv.mapToGlobal(pt), Qt.LeftButton if kind != "move" else Qt.NoButton,
                     Qt.LeftButton if kind != "release" else Qt.NoButton, Qt.NoModifier)
    QApplication.sendEvent(cv, ev)
cv.grab()                                              # paints with ink
dd2.thick.setValue(50)
check(cv.pen_width == 5.0, "thickness slider changes the pen")
dd2._accept()
check(dd2.path and os.path.exists(dd2.path), "a signature drawn with the mouse is saved")

# components: keep, remove or add
base = appearance.style_defaults("classic") | {"image": saved_img}
def has(profile, text):
    return text in text_of(stamp.render_profile(300, 100, profile, info))
check(has(base | {"show_serial": True}, "3A5F9C21B07D"), "serial number can be added")
check(not has(base | {"show_label": False}, "Digitally signed by"), "heading can be removed")
for sid in ("classic", "script", "minimal", "stamp"):
    prof = appearance.style_defaults(sid) | {"show_name": False}
    check(not has(prof, "Suhail"), f"name can be removed in style {sid}")
check(has(appearance.style_defaults("compact") | {"custom_text": "Authorised Signatory"}, "Authorised"), "own text lines can be added")
pdf = stamp.render_profile(300, 100, base | {"show_picture": True}, info)
d_ = pymupdf.open("pdf", pdf)
check(len(d_[0].get_images()) == 1 and "Suhail" in d_[0].get_text(), "the picture can be added beside a text style")
d_.close()
pdf = stamp.render_profile(300, 100, base, info)
d_ = pymupdf.open("pdf", pdf)
check(len(d_[0].get_images()) == 0, "no picture unless it is switched on")
d_.close()
bgfile = os.path.join(T, "bg.png")
bp = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 80, 80), False)
bp.set_rect(bp.irect, (200, 30, 30))
bp.save(bgfile)
for mode, n in (("none", 0), ("app", 0), ("image", 1)):
    d_ = pymupdf.open("pdf", stamp.render_profile(300, 100, base | {"watermark": mode, "watermark_image": bgfile}, info))
    check(len(d_[0].get_images()) == n, f"background '{mode}' draws {n} picture(s)")
    d_.close()
def ink(opacity):
    d_ = pymupdf.open("pdf", stamp.render_profile(300, 100, base | {"show_name": False, "watermark": "image", "watermark_image": bgfile,
                                                              "watermark_opacity": opacity, "show_date": False, "show_reason": False,
                                                              "show_location": False, "show_label": False}, info))
    s_ = d_[0].get_pixmap(dpi=30).samples
    d_.close()
    return sum(255 - v for v in s_)
check(ink(60) > ink(10), "background picture strength changes how strong it is")

# the appearance window
dlg = appearancedlg.AppearanceDialog(None, appearance.current_profile(), info)
check(dlg.gallery.count() == 7, "window lists seven styles")
dlg._choose_style("stamp")
check(dlg.p["style"] == "stamp" and dlg.p["border"], "choosing a style applies its look")
dlg.custom_name.setText("Dr. Test")
dlg.custom_name.textEdited.emit("Dr. Test")
check(dlg.p["display_name"] == "Dr. Test", "typing a name sets it")
dlg.checks["show_contact"].setChecked(True)
check(dlg.p["show_contact"], "detail toggle updates the profile")
dlg._accept()
check(dlg.result_profile["style"] == "stamp", "window returns the profile")
check(dlg.preview.pixmap() is not None and not dlg.preview.pixmap().isNull(), "window shows a preview")

# signing with a style keeps the signature valid
key = rsa.generate_private_key(65537, 2048)
nm = cx.Name([cx.NameAttribute(NameOID.COMMON_NAME, "Test Signer")])
now = datetime.datetime.now(datetime.timezone.utc)
cert = (cx.CertificateBuilder().subject_name(nm).issuer_name(nm).public_key(key.public_key()).serial_number(1)
        .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=1))
        .sign(key, hashes.SHA256()))
open(os.path.join(T, "k.pem"), "wb").write(key.private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
open(os.path.join(T, "c.pem"), "wb").write(cert.public_bytes(serialization.Encoding.PEM))
signer = signers.SimpleSigner.load(os.path.join(T, "k.pem"), os.path.join(T, "c.pem"))
d = pymupdf.open()
d.new_page()
d.save(os.path.join(T, "in.pdf"))
import verify
for sid in ("script", "image_left", "stamp"):
    prof = appearance.style_defaults(sid) | {"image": saved_img, "display_name": "Dr. Test"}
    out = os.path.join(T, f"out_{sid}.pdf")
    signing.sign_pdf(os.path.join(T, "in.pdf"), out, signer, [signing.Placement(0, (50, 600, 350, 700))],
                     "Approved", "Mumbai", "", False, prof)
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.sign.validation import validate_pdf_signature
    from pyhanko_certvalidator import ValidationContext
    rd = PdfFileReader(open(out, "rb"))
    sig = rd.embedded_signatures[0]
    st = validate_pdf_signature(sig, ValidationContext(trust_roots=[signer.signing_cert], allow_fetching=False))
    check(st.intact and st.valid, f"signed with style {sid}: signature intact and valid")

print("\n%d failure(s)" % len(fails))
sys.stdout.flush()
osutil.hard_exit(1 if fails else 0)          # leaves the way app.py does
