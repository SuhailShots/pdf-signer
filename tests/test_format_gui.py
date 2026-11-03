"""Formatted text boxes and pictures through the real window: create, move, resize, format, undo."""
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import pymupdf  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox  # noqa: E402

import app as appmod  # noqa: E402
import docops  # noqa: E402
import formatdlg  # noqa: E402
import objfmt  # noqa: E402

TMP = tempfile.mkdtemp(prefix="format_gui_")
P = lambda n: os.path.join(TMP, n)  # noqa: E731
d = pymupdf.open()
for n in range(2):
    pg = d.new_page()
    pg.insert_text((72, 72), f"Page {n + 1}", fontsize=20)
d.save(P("doc.pdf"))
Image.new("RGB", (300, 150), (30, 90, 200)).save(P("pic.png"))

app = appmod.SignerApp([])
app.setOrganizationName("PDFSigner-test")
app.setApplicationName("PDF Signer format test")
app.setStyle("Fusion")
w = appmod.MainWindow()
w.resize(1360, 900)
w.show()
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.Yes)
QMessageBox.critical = staticmethod(lambda *a, **k: (_ for _ in ()).throw(AssertionError(f"error dialog: {a[1:]}")))
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (P("pic.png"), ""))


def pump(n=6, ms=20):
    for _ in range(n):
        app.processEvents()
        time.sleep(ms / 1000)


def wait_for(cond, timeout=8):
    t = time.time()
    while time.time() - t < timeout:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False


def vp(page, x, y):
    w.go_to_page(page)
    pump(8, 30)
    w.go_to_page(page)
    pump(2)
    sp = w.page_items[page].mapToScene(QPointF(x * w.zoom_built, y * w.zoom_built))
    return w.view.mapFromScene(sp)


def mouse(kind, pos, mods=Qt.NoModifier):
    view = w.view.viewport()
    t = {"press": QEvent.MouseButtonPress, "move": QEvent.MouseMove, "release": QEvent.MouseButtonRelease,
         "double": QEvent.MouseButtonDblClick}[kind]
    btn = Qt.LeftButton if kind != "move" else Qt.NoButton
    held = Qt.LeftButton if kind in ("press", "move", "double") else Qt.NoButton
    QApplication.sendEvent(view, QMouseEvent(t, QPointF(pos), QPointF(view.mapToGlobal(pos)), btn, held, mods))
    app.processEvents()


def drag(a, b, steps=6, mods=Qt.NoModifier):
    mouse("press", a, mods)
    for k in range(1, steps + 1):
        mouse("move", QPoint(a.x() + (b.x() - a.x()) * k // steps, a.y() + (b.y() - a.y()) * k // steps), mods)
    mouse("release", b, mods)


def ok(n):
    print(f"  ok   {n}")


def objs(kind):
    out = []
    page = w.doc[0]
    for a in page.annots() or []:
        if objfmt.kind_of(page, a) == kind:
            out.append(docops._keep_page_alive(page, a))      # an annotation must not outlive its page object
    return out


def disp(a):
    return docops.page_to_displayed(w.doc[0], a.rect)


w.open_pdf(P("doc.pdf"))
assert wait_for(lambda: w.page_items and w.page_items[0].rendered_zoom is not None)

# ---- a formatted text box
seen = {}


def fill_text_dialog(self):
    seen["title"] = self.windowTitle()
    self.edit.setHtml("<p><b>Hello</b> <i>world</i></p>")
    self.fill_on.setChecked(True)
    self.fill.set("#FFEE99")
    self.border_on.setChecked(True)
    self.opacity.setValue(90)
    self._accept()
    return QDialog.Accepted


formatdlg.TextFormatDialog.exec = fill_text_dialog
w.set_tool("text")
drag(vp(0, 100, 150), vp(0, 300, 230))            # the box is typed on the page itself
w._inline["edit"].setHtml("<p><b>Hello</b> <i>world</i></p>")
w.commit_inline()
assert objs("text") and w._annot_kind == "text", "the new box should be selected"
w.format_selected_object()                         # the full window sets the box's fill, border and opacity
boxes = objs("text")
assert len(boxes) == 1, boxes
info = objfmt.text_info(w.doc[0], boxes[0].xref)
assert "Hello" in info["html"] and "font-weight:700" in info["html"] and info["fill"] == "#FFEE99" \
    and info["border"] and abs(info["opacity"] - 0.9) < 1e-6, info
assert w.sel_annot and w._annot_kind == "text" and w.act_format_obj.isEnabled(), "the new box should be selected"
ok("a formatted text box is created and selected")

# ---- move it by dragging
r0 = disp(boxes[0])
drag(vp(0, 200, 190), vp(0, 260, 230))
b = objs("text")
assert len(b) == 1
r1 = disp(b[0])
assert abs((r1.x0 - r0.x0) - 60) < 3 and abs((r1.y0 - r0.y0) - 40) < 3 and abs(r1.width - r0.width) < 1, (r0, r1)
assert "Hello" in objfmt.text_info(w.doc[0], b[0].xref)["html"], "formatting lost when moving"
assert w.sel_annot, "still selected after moving"
ok("dragging moves the text box and keeps its formatting")

# ---- resize with the corner handle
r1 = disp(b[0])
drag(vp(0, r1.x1, r1.y1), vp(0, r1.x1 + 50, r1.y1 + 30))
b = objs("text")
r2 = disp(b[0])
assert abs(r2.width - (r1.width + 50)) < 4 and abs(r2.height - (r1.height + 30)) < 4 and abs(r2.x0 - r1.x0) < 1, (r1, r2)
ok("dragging a corner resizes it")

# ---- Format opens the window with the current settings
seen.clear()


def change_dialog(self):
    seen["title"] = self.windowTitle()
    seen["fill_on"] = self.fill_on.isChecked()
    seen["text"] = self.plain_text()
    self.fill.set("#CCE5FF")
    self.rotate.setCurrentIndex(self.rotate.findData(0))
    self.edit.setHtml("<p style='text-align:center'>Changed</p>")
    self._accept()
    return QDialog.Accepted


formatdlg.TextFormatDialog.exec = change_dialog
w.format_selected_object()
assert seen.get("title") == "Format text box" and seen["fill_on"] and "Hello" in seen["text"], seen
b = objs("text")
inf = objfmt.text_info(w.doc[0], b[0].xref)
assert len(b) == 1 and inf["fill"] == "#CCE5FF" and "Changed" in inf["html"] and "center" in inf["html"], inf
ok("Format re-opens the text box with its settings and applies the changes")

w.undo()
pump(4)
b = objs("text")
assert len(b) == 1 and "Hello" in objfmt.text_info(w.doc[0], b[0].xref)["html"], "undo should bring the old text back"
w.redo()
pump(4)
assert "Changed" in objfmt.text_info(w.doc[0], objs("text")[0].xref)["html"]
ok("undo and redo of formatting")

# ---- a picture
w.clear_annot_selection()
w.set_tool("image")
drag(vp(0, 100, 350), vp(0, 300, 470))
pics = objs("image")
assert len(pics) == 1, pics
pr = disp(pics[0])
assert abs(pr.width / pr.height - 2.0) < 0.05, "the picture keeps its shape"
ok("a picture is inserted as an object")

c = vp(0, (pr.x0 + pr.x1) / 2, (pr.y0 + pr.y1) / 2)
mouse("press", c)
mouse("release", c)
assert w.sel_annot and w._annot_kind == "image", "click selects the picture"
drag(c, vp(0, (pr.x0 + pr.x1) / 2 + 70, (pr.y0 + pr.y1) / 2 + 20))
pics = objs("image")
pr2 = disp(pics[0])
assert abs((pr2.x0 - pr.x0) - 70) < 3 and abs((pr2.y0 - pr.y0) - 20) < 3, (pr, pr2)
ok("a picture can be moved by dragging")

# resize keeps the shape; Shift stretches
drag(vp(0, pr2.x1, pr2.y1), vp(0, pr2.x1 + 60, pr2.y1 + 5))
pr3 = disp(objs("image")[0])
assert abs(pr3.width / pr3.height - 2.0) < 0.05 and pr3.width > pr2.width + 20, (pr2, pr3)
ok("resizing a picture keeps its shape")

# format window
seen.clear()


def picture_dialog(self):
    seen["title"] = self.windowTitle()
    seen["size"] = (self.w.value(), self.h.value())
    self.rot.setValue(90)
    self.opacity.setValue(60)
    self.flip_h.setChecked(True)
    self.crop[0].setValue(10)
    self.border_on.setChecked(True)
    self._accept()
    return QDialog.Accepted


formatdlg.ImageFormatDialog.exec = picture_dialog
w.format_selected_object()
pic = objs("image")
assert len(pic) == 1
pi = objfmt.image_info(w.doc[0], pic[0].xref)
assert seen["title"] == "Format picture" and pi["rot"] == 90 and pi["flip_h"] and abs(pi["opacity"] - 0.6) < 1e-6 \
    and abs(pi["crop"][0] - 0.1) < 1e-9 and pi["border"], (seen, pi)
rr = disp(pic[0])
assert rr.height > rr.width, "a 90 degree turn makes it taller than wide"
ok("the picture format window rotates, flips, crops, fades and frames it")
w.undo()
pump(4)
assert objfmt.image_info(w.doc[0], objs("image")[0].xref)["rot"] == 0
ok("undo of picture formatting")

# ---- the file keeps working: save, reopen, format again
w.save_copy_to = None
out = P("saved.pdf")
w.work.save_as(out, keep_signatures=True)
r = pymupdf.open(out)
kinds = sorted(objfmt.kind_of(r[0], a) or "?" for a in r[0].annots())
assert kinds == ["image", "text"], kinds
im = next(a for a in r[0].annots() if objfmt.kind_of(r[0], a) == "image")
assert objfmt.image_info(r[0], im.xref)["orig_size"] == (300, 150)
ok("saved file keeps the text box and the picture formattable")

print("format GUI test passed")
sys.stdout.flush()
os._exit(0)
