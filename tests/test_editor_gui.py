"""End-to-end test of the editor: real mouse events through the page view, dialogs answered by the test."""
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import pymupdf  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QKeyEvent, QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMessageBox  # noqa: E402

import app as appmod  # noqa: E402
import docops  # noqa: E402
import editdialogs  # noqa: E402

TMP = tempfile.mkdtemp(prefix="editor_gui_")
P = lambda n: os.path.join(TMP, n)  # noqa: E731

# ---- a three page contract with bookmarks, a link and a form
d = pymupdf.open()
body = ("Payment of the total amount is due within fifteen days of delivery. Account number 4711 2233 8890 must be "
        "used for all transfers.\n\nTermination. Either party may terminate this agreement with written notice.\n") * 3
for n in range(3):
    pg = d.new_page()
    pg.insert_text((72, 72), f"Contract page {n + 1}", fontsize=20)
    pg.insert_textbox(pymupdf.Rect(72, 100, 523, 600), body, fontsize=12, lineheight=1.4)
d.set_toc([[1, "Parties", 1], [1, "Payment", 2]])
docops.add_link(d[0], (72, 62, 250, 80), uri="https://example.com/terms")
docops.add_form_field(d[2], "text", (72, 650, 300, 675), "full_name")
docops.add_form_field(d[2], "checkbox", (72, 690, 92, 710), "agree")
d.save(P("contract.pdf"))
SRC = P("contract.pdf")

app = appmod.SignerApp([])
app.setOrganizationName("PDFSigner-test")
app.setApplicationName("PDF Signer GUI test")
app.setStyle("Fusion")
w = appmod.MainWindow()
w.resize(1360, 900)
w.show()

# ---- answer dialogs for the test
answers = {"text": "Reviewed by Suhail", "folder": TMP, "save": P("out.pdf"), "open": SRC}
done_log = []
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.Yes)
QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)
QMessageBox.critical = staticmethod(lambda *a, **k: (_ for _ in ()).throw(AssertionError(f"error dialog: {a[1:]}")))
editdialogs.ask_text = lambda *a, **k: answers["text"]
import formatdlg  # noqa: E402


def _auto_text_dialog(self):
    """Stand-in for the text box window: type the answer and accept."""
    self.edit.setPlainText(answers["text"])
    self._accept()
    return formatdlg.QDialog.Accepted


formatdlg.TextFormatDialog.exec = _auto_text_dialog
QInputDialog.getItem = staticmethod(lambda *a, **k: ("Mumbai", True))
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (answers["save"], ""))
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (answers["open"], ""))
QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: answers["folder"])
w._done = lambda *a, **k: done_log.append(a)
opened = []
import webbrowser  # noqa: E402
webbrowser.open = lambda url, *a, **k: opened.append(url)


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
    """Viewport pixel of a point (points) on a displayed page."""
    w.go_to_page(page)
    pump(8, 30)                  # let any pending re-layout finish, then scroll again to be exact
    w.go_to_page(page)
    pump(2)
    item = w.page_items[page]
    sp = item.mapToScene(QPointF(x * w.zoom_built, y * w.zoom_built))
    return w.view.mapFromScene(sp)


def mouse(kind, pos, mods=Qt.NoModifier):
    view = w.view.viewport()
    t = {"press": QEvent.MouseButtonPress, "move": QEvent.MouseMove, "release": QEvent.MouseButtonRelease,
         "double": QEvent.MouseButtonDblClick}[kind]
    btn = Qt.LeftButton if kind != "move" else Qt.NoButton
    held = Qt.LeftButton if kind in ("press", "move", "double") else Qt.NoButton
    ev = QMouseEvent(t, QPointF(pos), QPointF(view.mapToGlobal(pos)), btn, held, mods)
    QApplication.sendEvent(view, ev)
    app.processEvents()


def drag(a, b, steps=6):
    mouse("press", a)
    for k in range(1, steps + 1):
        mouse("move", QPoint(a.x() + (b.x() - a.x()) * k // steps, a.y() + (b.y() - a.y()) * k // steps))
    mouse("release", b)


def click(p):
    mouse("press", p)
    mouse("release", p)


def key(k):
    QApplication.sendEvent(w.view, QKeyEvent(QEvent.KeyPress, k, Qt.NoModifier))
    app.processEvents()


def annots(kind=None):
    return [a for a in docops.list_annots(w.doc) if kind is None or a["type"] == kind]


def word_pos(page, text, which=0, at=0.5):
    """Viewport pixel at a fraction along a word on a page."""
    t = w.text_for(page)
    hits = [i for i, x in enumerate(t.words) if x[1] == text]
    r = t.words[hits[which]][0]
    return vp(page, r.x0 + r.width * at, (r.y0 + r.y1) / 2)


def ok(name):
    print(f"  ok   {name}")


# ───────────── open ─────────────
w.open_pdf(SRC)
assert wait_for(lambda: w.page_items and w.page_items[0].rendered_zoom is not None), "page never rendered"
assert wait_for(lambda: len(w._thumb_done) == 3), "thumbnails never rendered"
assert len(w.doc) == 3 and w.tool == "select" and not w.work.dirty
ok("open, render, thumbnails")

# ───────────── text selection with the mouse ─────────────
drag(word_pos(0, "Payment", 0, 0.0), word_pos(0, "delivery.", 0, 1.0))
assert not w.selection.empty()
txt = w.selected_text()
assert txt.startswith("Payment of the total") and txt.endswith("delivery."), txt
assert w._sel_items, "no selection highlight on screen"
w.copy_selection()
assert QGuiApplication.clipboard().text() == txt
ok(f"drag-select and copy ({len(txt.split())} words)")

drag(word_pos(0, "Account", 0, 0.5), word_pos(0, "number", 0, 0.5))
sel = w.selected_text().split()          # which character a click lands on depends on the window width by a pixel
assert len(sel) == 2 and sel[0] != "Account" and "Account".endswith(sel[0]) and sel[1] != "number" \
    and "number".startswith(sel[1]), w.selected_text()
ok("selection starts and ends inside words")

p = word_pos(0, "transfers.", 0)
click(p)
mouse("double", p)
assert w.selected_text() == "transfers.", w.selected_text()
mouse("press", p)
mouse("release", p)
assert "transfers." in w.selected_text() and len(w.selected_text()) > 10, w.selected_text()
ok("double-click selects a word, then a click selects the line")

w.select_all_text()
assert w.selected_text().count("Contract page") == 3 and len(w.selection.pages()) == 3
ok("select all (whole document)")
w.clear_selection()
assert w.selection.empty() and not w._sel_items

# ───────────── markup tools ─────────────
base = len(annots())
w.set_tool("highlight")
drag(word_pos(0, "Termination.", 0, 0.1), word_pos(0, "agreement", 0, 0.9))
assert wait_for(lambda: len(annots("Highlight")) == 1)
assert w.work.dirty and w.btn_undo.isEnabled()
ok("highlight tool")
w.undo()
assert len(annots()) == base and w.btn_redo.isEnabled()
w.redo()
assert len(annots("Highlight")) == 1
ok("undo and redo")

w.set_tool("select")
drag(word_pos(0, "Account", 0, 0.1), word_pos(0, "number", 0, 0.9))
w.markup_selection("underline")
drag(word_pos(0, "party", 0, 0.1), word_pos(0, "may", 0, 0.9))
w.markup_selection("strikeout")
drag(word_pos(0, "notice.", 0, 0.1), word_pos(0, "notice.", 0, 0.9))
w.markup_selection("squiggly")
assert len(annots("Underline")) == 1 and len(annots("StrikeOut")) == 1 and len(annots("Squiggly")) == 1
drag(word_pos(0, "Payment", 1, 0.1), word_pos(0, "Payment", 1, 0.9))
w.comment_on_selection()
assert w._inline is not None and w._inline["mode"] == "markup", "the comment is typed on the page"
w._inline["edit"].insertPlainText(answers["text"])
w.commit_inline()
assert wait_for(lambda: any(a["text"] for a in annots("Highlight")))
hl = [a for a in annots("Highlight") if a["text"]]
assert hl and hl[0]["text"] == "Reviewed by Suhail", annots()
ok("underline, strikethrough, squiggly, highlight with a comment")

# ───────────── other annotation tools ─────────────
w.set_tool("note")
click(vp(0, 505, 575))
assert w._inline is not None and w._inline["mode"] == "note", "the note is typed on the page"
w._inline["edit"].insertPlainText(answers["text"])
w.commit_inline()
assert wait_for(lambda: len(annots("Text")) == 1)
assert len(annots("Text")) == 1 and annots("Text")[0]["text"] == "Reviewed by Suhail"
assert w.tool == "select", "one-shot tools should return to Select"
ok("sticky note")

w.set_tool("text")
drag(vp(0, 300, 640), vp(0, 480, 690))             # typed directly on the page
w._inline["edit"].setPlainText(answers["text"])
w.commit_inline()
assert len(annots("FreeText")) == 1
ok("text box")

w.set_tool("draw")
a0 = vp(0, 100, 620)
mouse("press", a0)
for k in range(1, 12):
    mouse("move", QPoint(a0.x() + k * 8, a0.y() + (k % 3) * 6))
mouse("release", QPoint(a0.x() + 96, a0.y()))
assert len(annots("Ink")) == 1 and w.tool == "draw", "draw stays active"
ok("freehand drawing")

for tool, kind in (("rect", "Square"), ("ellipse", "Circle"), ("line", "Line"), ("arrow", "Line")):
    w.set_tool(tool)
    before = len(annots(kind))
    drag(vp(1, 100, 650), vp(1, 220, 700))
    assert len(annots(kind)) == before + 1, tool
ok("rectangle, ellipse, line, arrow")

w.stamp_name = "Approved"
w.set_tool("stamp")
click(vp(1, 400, 700))
assert len(annots("Stamp")) == 1
ok("stamp")

# ───────────── select, edit and delete a comment ─────────────
w.set_tool("select")
click(vp(0, 508, 578))
assert w.sel_annot is not None and w._annot_item is not None
n = len(annots())
key(Qt.Key_Delete)
assert len(annots()) == n - 1 and not annots("Text")
ok("click selects a comment, Delete removes it")

# ───────────── comments and bookmarks panels ─────────────
w.refresh_comments()
assert w.comment_list.count() == len(annots()) > 3
w._comment_clicked(w.comment_list.item(0))
assert w.sel_annot is not None
assert w.bookmark_tree.topLevelItemCount() == 2
answers["text"] = "Schedule"
w.go_to_page(2)
w.add_bookmark_action()
assert [t[1] for t in docops.get_toc(w.doc)] == ["Parties", "Payment", "Schedule"], docops.get_toc(w.doc)
answers["text"] = "Reviewed by Suhail"
ok("comments and bookmarks panels")

# ───────────── links and forms ─────────────
w.set_tool("select")
w.clear_annot_selection()
click(vp(0, 120, 71))
assert opened == ["https://example.com/terms"], opened
ok("a link opens in the browser")

click(vp(2, 150, 662))
assert w._inline is not None and w._inline["mode"] == "field", "the field is filled on the page"
w._inline["edit"].insertPlainText(answers["text"])
w.commit_inline()
assert wait_for(lambda: any(x["value"] == "Reviewed by Suhail" for x in docops.list_widgets(w.doc[2])))
click(vp(2, 82, 700))
wait_for(lambda: False, 0.3)
vals = {x["name"]: x["value"] for x in docops.list_widgets(w.doc[2])}
if vals.get("agree") in ("Off", "", None):
    print("DIAGNOSTIC checkbox not ticked:", {"tool": w.tool, "version": w.work.version, "widgets": [(r.x0, r.y0, r.x1, r.y1, x["kind"], x["value"]) for r, x in w._widgets_for(2)],
          "viewport": (w.view.viewport().width(), w.view.viewport().height()), "zoom": w.zoom_built, "pos": tuple(vp(2, 82, 700).toTuple()),
          "page_item": (w.page_items[2].pos().x(), w.page_items[2].pos().y(), w.page_items[2].w, w.page_items[2].h)}, flush=True)
assert vals["full_name"] == "Reviewed by Suhail" and vals["agree"] not in ("Off", "", None), vals
ok("fill a text field and tick a checkbox")

# ───────────── find ─────────────
w.show_find()
w.find_bar.changed.emit("Termination", False)
assert wait_for(lambda: len(w._find_hits) == 9 and w._find_iter is None), len(w._find_hits)
assert w._find_items and "of 9" in w.find_bar.count.text(), w.find_bar.count.text()
cur = w._find_cur
assert w._find_hits[cur][0] == w.current_page, "the search should start on the page being viewed"
w.find_step(1)
assert w._find_cur == (cur + 1) % 9
w.find_step(-1)
assert w._find_cur == cur
w.hide_find()
assert not w._find_items
ok("find shows every match and steps through them")

# ───────────── redaction ─────────────
w.set_tool("redact")
before_n = w.doc[0].get_text().count("4711")
drag(word_pos(0, "4711", 0, 0.0), word_pos(0, "8890", 0, 1.0))
assert docops.count_redactions(w.doc) == 1
w.apply_redactions_action()
assert docops.count_redactions(w.doc) == 0
assert w.doc[0].get_text().count("4711") == before_n - 1, "the marked text is still in the document"
assert w.doc[0].get_text().count("8890") == before_n - 1
assert "Payment of the total" in w.doc[0].get_text()
ok("mark an area for redaction and apply it")

# ───────────── pages ─────────────
n = len(w.doc)
w.go_to_page(1)
w.rotate_selected(90)
assert w.doc[1].rotation == 90
w.undo()
assert w.doc[1].rotation == 0
editdialogs.blank_page_dialog = lambda *a, **k: dict(size="A5", count=2, at=1)
w.insert_blank_action()
assert len(w.doc) == n + 2 and abs(w.doc[1].rect.width - 420) < 1
w.thumbs.clearSelection()
w.thumbs.item(1).setSelected(True)
w.thumbs.item(2).setSelected(True)
w.delete_pages_action()
assert len(w.doc) == n and w.doc[1].get_text().strip().startswith("Contract page 2")
w.go_to_page(0)
w.duplicate_action()
assert len(w.doc) == n + 1
w.move_pages_action("end")
assert len(w.doc) == n + 1
w.undo()
w.undo()
assert len(w.doc) == n
ok("rotate, insert blank pages, delete, duplicate, move")

# ───────────── save ─────────────
assert w.work.dirty and "edited" in w.windowTitle()
answers["save"] = P("saved_as.pdf")
assert w.save_as()
assert not w.work.dirty and w.path == P("saved_as.pdf")
saved = pymupdf.open(P("saved_as.pdf"))
assert len(saved) == n and len(docops.list_annots(saved)) > 3
assert saved[0].get_text().count("4711") == before_n - 1, "the redaction was not saved"
assert open(SRC, "rb").read() != open(P("saved_as.pdf"), "rb").read()
ok("save as: the edits are in the file, the original is untouched")

# ───────────── file-level actions ─────────────
editdialogs.merge_dialog = lambda *a, **k: dict(paths=[SRC, P("saved_as.pdf")], bookmarks=True)
answers["save"] = P("merged.pdf")
w.merge_action()
assert len(pymupdf.open(P("merged.pdf"))) == 6
editdialogs.split_dialog = lambda *a, **k: dict(out_dir=P("split"), base="c", mode="every", n=2)
w.split_action()
assert len(os.listdir(P("split"))) == 2
editdialogs.export_images_dialog = lambda *a, **k: dict(fmt="png", dpi=50, quality=90, pages=[0, 1])
w.export_images_action()
assert len([f for f in os.listdir(TMP) if f.endswith(".png")]) == 2
answers["save"] = P("t.txt")
w.export_text_action("txt")
assert "Contract page 1" in open(P("t.txt"), encoding="utf-8").read()
editdialogs.protect_dialog = lambda *a, **k: dict(user_pw="secret", owner_pw="", allow_print=True, allow_copy=False,
                                                  allow_edit=True, allow_annotate=True, allow_forms=True)
answers["save"] = P("locked.pdf")
w.protect_action()
e = pymupdf.open(P("locked.pdf"))
assert e.needs_pass and e.authenticate("secret")
editdialogs.optimize_dialog = lambda *a, **k: dict(image_dpi=96, jpeg_quality=60, scrub=True)
answers["save"] = P("small.pdf")
w.optimize_action()
assert len(pymupdf.open(P("small.pdf"))) == n
ok("combine, split, export images and text, protect, reduce size")

# ───────────── an encrypted file opens after asking for its password ─────────────
pw_asked = []
editdialogs.ask_password = lambda parent, name, retry=False: (pw_asked.append(retry), "secret")[1]
w.open_pdf(P("locked.pdf"), confirm=False)
assert w.work.was_encrypted and len(w.doc) == n and pw_asked == [False]
ok("password-protected file asks for its password")

# ───────────── unsaved changes are never silently lost ─────────────
w.set_tool("note")
click(vp(0, 400, 640))
w._inline["edit"].insertPlainText("A note")
w.commit_inline()
assert wait_for(lambda: w.work.dirty)
asked = []
w.confirm_discard = lambda: (asked.append(1), False)[1]
w.open_pdf(SRC)
assert asked and w.path == P("locked.pdf"), "opening another file discarded the edits"
w.confirm_discard = lambda: True
ok("unsaved changes block opening another file")

w._discard_work()
print("editor GUI test passed")
sys.stdout.flush()
os._exit(0)
