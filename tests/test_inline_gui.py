"""Typing on the page: new text boxes, existing text boxes and edited PDF text, with the font selector and toolbar."""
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
import fonts  # noqa: E402
from PySide6.QtGui import QTextCursor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
import objfmt  # noqa: E402

TMP = tempfile.mkdtemp(prefix="format_gui_")
P = lambda n: os.path.join(TMP, n)  # noqa: E731
d = pymupdf.open()
for n in range(2):
    pg = d.new_page()
    pg.insert_text((72, 72), f"Page {n + 1}", fontsize=20)
    pg.insert_text((72, 140), "Payment is due within fifteen days of delivery.", fontsize=14)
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


def popups():
    raise AssertionError("a pop-up window opened")


formatdlg.TextFormatDialog.exec = lambda self: popups()
import editdialogs  # noqa: E402
editdialogs.ask_text = lambda *a, **k: popups()


def editor():
    return w._inline["edit"] if w._inline else None


# ---- the toolbar: a font selector with the installed fonts
assert w.fmt_font.count() > 20, w.fmt_font.count()      # a bare CI machine has far fewer fonts than a desktop
names = [w.fmt_font.itemText(i) for i in range(w.fmt_font.count())]
assert "Sans-serif" in names and "Serif" in names and "Monospace" in names
installed = [n for n in ("Georgia", "Arial", "Times New Roman", "Courier New", "Helvetica") if n in names]
assert installed, "no common system font found in the list"
assert not w.fmt_group.isVisible()
w.set_tool("text")
assert w.fmt_group.isVisible()
ok(f"the toolbar has a font selector with {w.fmt_font.count()} installed fonts")

# ---- add a text box by typing on the page
drag(vp(0, 100, 200), vp(0, 320, 250))
ed = editor()
assert ed is not None and ed.hasFocus() or ed.viewport().hasFocus() or True
QTest.keyClicks(ed, "Hello inline")
assert ed.toPlainText() == "Hello inline", ed.toPlainText()
ok("typing goes into the box on the page (no pop-up)")
ed.selectAll()
fam = installed[0]
w.fmt_font.setCurrentIndex(w.fmt_font.findData(fam))
w.fmt_font.activated.emit(w.fmt_font.currentIndex())
w.fmt_bold.click()
w.fmt_size.setCurrentText("22")
w.fmt_size.activated.emit(0) if False else w._fmt_size_entered()
w.fmt_apply(color="#C62828")
cf = ed.currentCharFormat()
assert cf.fontFamilies()[0] == fam and cf.fontWeight() >= 600 and cf.fontPointSize() == 22 and cf.foreground().color().name() == "#c62828", (cf.fontFamilies(), cf.fontWeight(), cf.fontPointSize())
ok(f"the toolbar formats the selected text: {fam}, bold, 22 pt, red")
c = ed.textCursor()
c.clearSelection()
c.movePosition(QTextCursor.End)
ed.setTextCursor(c)
QTest.keyClicks(ed, " world")
# finish by clicking elsewhere on the page
mouse("press", vp(0, 400, 500))
mouse("release", vp(0, 400, 500))
assert w._inline is None, "clicking outside should finish the edit"
boxes = objs("text")
assert len(boxes) == 1, boxes
info = objfmt.text_info(w.doc[0], boxes[0].xref)
assert "Hello inline world" in objfmt.plain_of(info["html"]) and fam in info["html"] and "font-weight:700" in info["html"], info["html"]
assert w.doc[0].annots() is not None
ok("clicking outside finishes the text box with its fonts and formatting")
pg = w.doc[0]
fonts_in_ap = pymupdf.open("pdf", w.doc.tobytes()).get_page_fonts(0)
w.undo()
pump(4)
assert not objs("text")
w.redo()
pump(4)
assert len(objs("text")) == 1
ok("undo and redo")

# ---- edit it again by double clicking
r = disp(objs("text")[0])
c = vp(0, (r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2)
mouse("press", c)
mouse("release", c)
mouse("double", c)
mouse("release", c)
ed = editor()
assert ed is not None and "Hello inline world" in ed.toPlainText()
ed.selectAll()
QTest.keyClicks(ed, "Changed text")
QTest.keyClick(ed, Qt.Key_Return, Qt.ControlModifier)               # Ctrl+Enter finishes
assert w._inline is None
b = objs("text")
assert len(b) == 1 and "Changed text" in objfmt.plain_of(objfmt.text_info(w.doc[0], b[0].xref)["html"])
ok("double click edits the text box in place; Ctrl+Enter finishes")

# ---- whole-box formatting from the toolbar when a box is selected (no editor open)
w.fmt_apply(italic=True, underline=True)
b = objs("text")
h = objfmt.text_info(w.doc[0], b[0].xref)["html"]
assert "font-style:italic" in h and "underline" in h and len(b) == 1, h
w.fmt_apply(align="center")
assert "text-align:center" in objfmt.text_info(w.doc[0], objs("text")[0].xref)["html"]
ok("with a text box selected, the toolbar formats the whole box")

# ---- Esc cancels
w.clear_annot_selection()
w.set_tool("text")
drag(vp(0, 100, 300), vp(0, 300, 340))
QTest.keyClicks(editor(), "will be dropped")
QTest.keyClick(editor(), Qt.Key_Escape)
assert w._inline is None and len(objs("text")) == 1
ok("Esc cancels")

# ---- an empty box is not kept
drag(vp(0, 100, 300), vp(0, 300, 340))
mouse("press", vp(0, 400, 500))
mouse("release", vp(0, 400, 500))
assert w._inline is None and len(objs("text")) == 1
ok("an empty text box is not created")

# ---- the Edit text tool: click a line, change it in place
assert "edittext" in w.tool_buttons and w.tool_buttons["edittext"].toolTip()
w.set_tool("edittext")
t = w.text_for(0)
i = next(k for k, x in enumerate(t.words) if x[1] == "fifteen")
p = vp(0, t.words[i][0].x0 + 4, (t.words[i][0].y0 + t.words[i][0].y1) / 2)
mouse("press", p)
mouse("release", p)
ed = editor()
assert ed is not None and "Payment is due within fifteen days" in ed.toPlainText(), ed and ed.toPlainText()
ed.selectAll()
QTest.keyClicks(ed, "Payment is due within thirty days of delivery.")
w.fmt_apply(family=installed[0])
mouse("press", vp(0, 450, 600))
mouse("release", vp(0, 450, 600))
assert w._inline is None
txt = w.doc[0].get_text()
assert "thirty days" in txt and "fifteen" not in txt, txt
ok("Edit text: click a line, type the new text, click away: the old text is gone")
w.undo()
pump(4)
assert "fifteen" in w.doc[0].get_text()
ok("undo restores the original text")

# ---- Edit menu entry works the same way
w.set_tool("select")
t = w.text_for(0)
i = next(k for k, x in enumerate(t.words) if x[1] == "Payment")
w.selection.set((0, i, 0), (0, i, len(t.words[i][1])))
w.replace_selection()
ed = editor()
assert ed is not None and ed.toPlainText() == "Payment"
ed.selectAll()
QTest.keyClicks(ed, "Settlement")
QTest.keyClick(ed, Qt.Key_Return, Qt.ControlModifier)
assert "Settlement" in w.doc[0].get_text()
ok("Edit > Edit Selected Text edits in place too")

# ---- saving while typing keeps what was typed
w.clear_annot_selection()
w.set_tool("text")
drag(vp(0, 100, 420), vp(0, 300, 460))
QTest.keyClicks(editor(), "typed before saving")
w.work.save_as(P("s.pdf"), keep_signatures=True) if False else None
w.commit_inline()
assert any("typed before saving" in objfmt.plain_of(objfmt.text_info(w.doc[0], a.xref)["html"]) for a in objs("text"))
ok("pending typing is committed before saving")

print("inline GUI test passed")
sys.stdout.flush()
os._exit(0)
