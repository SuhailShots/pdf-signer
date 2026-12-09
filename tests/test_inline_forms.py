"""Form fields and comments are typed on the page itself (no pop-up window)."""
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import pymupdf  # noqa: E402
from PySide6.QtCore import QPointF, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QInputDialog, QMenu  # noqa: E402

import app as appmod  # noqa: E402
import docops  # noqa: E402

TMP = tempfile.mkdtemp(prefix="inlineforms_")
SRC = os.path.join(TMP, "form.pdf")
d = pymupdf.open()
pg = d.new_page()
pg.insert_text((72, 80), "Application form  quick brown fox", fontsize=14)
docops.add_form_field(pg, "text", pymupdf.Rect(72, 120, 300, 142), "full_name")
docops.add_form_field(pg, "combobox", pymupdf.Rect(72, 160, 300, 182), "city", choices=["Pune", "Mumbai", "Delhi"])
d.save(SRC)

app = appmod.SignerApp([])
app.setOrganizationName("PDFSigner-test")
app.setApplicationName("PDF Signer inline forms")
app.setStyle("Fusion")
w = appmod.MainWindow()
w.resize(1300, 860)
w.show()
popups = []
QDialog.exec = lambda self: popups.append(type(self).__name__) or 0
QInputDialog.getItem = staticmethod(lambda *a, **k: popups.append("getItem") or ("", False))
QInputDialog.getText = staticmethod(lambda *a, **k: popups.append("getText") or ("", False))


def pump(n=15):
    for _ in range(n):
        app.processEvents()
        time.sleep(0.01)


def settle():
    """Wait for a pending re-fit of the zoom (it redraws the pages and would close an open editor)."""
    for _ in range(200):
        pump(3)
        if not w._zoom_timer.isActive():
            break
    pump(10)


def ok(n):
    print("  ok  ", n)


w.open_pdf(SRC, banner=False, confirm=False)
for _ in range(100):
    pump(3)
    if w.page_items and w.page_items[0].rendered_zoom is not None:
        break
for _ in range(200):                       # let the background signature check finish first
    pump(3)
    if getattr(w, "_validated_version", None) == w.work.version:
        break
pump(20)


def widget(name):
    return next(x for x in docops.list_widgets(w.doc[0]) if x["name"] == name)


# a text field is filled in place
settle()
w.fill_widget(0, widget("full_name"))
pump()
assert w._inline is not None and w._inline["mode"] == "field" and not popups, popups
ed = w._inline["edit"]
assert ed.enter_commits
ed.insertPlainText("Asha Verma")
QTest.keyClick(ed, Qt.Key_Return)             # Enter finishes a one-line field
pump(20)
assert w._inline is None
assert widget("full_name")["value"] == "Asha Verma", widget("full_name")["value"]
ok("a text field is typed on the page; Enter saves it; no dialog")

# Esc cancels
settle()
w.fill_widget(0, widget("full_name"))
pump()
w._inline["edit"].insertPlainText("zzz")
QTest.keyClick(w._inline["edit"], Qt.Key_Escape)
pump()
assert w._inline is None and widget("full_name")["value"] == "Asha Verma"
ok("Esc cancels without changing the field")

# the drop-down is a menu at the field, not a dialog
seen = []
settle()
w.fill_widget(0, widget("city"))
pump(5)
menu = w._choice_menu
seen.append([x.text() for x in menu.actions()])
menu.actions()[1].trigger()                  # pick Mumbai
pump(20)
assert seen == [["Pune", "Mumbai", "Delhi"]] and not popups, (seen, popups)
assert widget("city")["value"] == "Mumbai"
ok("a drop-down field opens a menu right at the field and saves the choice")

# a sticky note is typed where it will sit; nothing is added if nothing is typed
settle()
w.place_note(0, QPointF(300, 400))
pump(20)
assert w._inline is not None and w._inline["mode"] == "note" and not popups, popups
QTest.keyClick(w._inline["edit"], Qt.Key_Escape)
pump()
assert not [a for a in w.doc[0].annots() if a.type[1] == "Text"]
settle()
w.place_note(0, QPointF(300, 400))
pump(20)
w._inline["edit"].insertPlainText("Check this clause")
w.commit_inline()
pump(20)
notes = [a for a in w.doc[0].annots() if a.type[1] == "Text"]
assert notes and notes[-1].info["content"].strip() == "Check this clause", [n.info for n in notes]
ok("a sticky note is typed on the page; Esc adds nothing")

# a comment on selected text
words = w.doc[0].get_text("words")
w.selection.set((0, 0, 0), (0, 1, 3)) if hasattr(w.selection, "set") else None
settle()
w.comment_on_selection()
pump(20)
assert w._inline is not None and w._inline["mode"] == "markup" and not popups, popups
w._inline["edit"].insertPlainText("Why this wording?")
w.commit_inline()
pump(20)
hl = [a for a in w.doc[0].annots() if a.type[1] == "Highlight"]
assert hl and hl[-1].info["content"].strip() == "Why this wording?", [h.info for h in hl]
ok("a comment on selected text is typed below it, then highlight and comment are added")

# editing an existing comment
settle()
w.edit_annot_text(0, notes[-1].xref)
pump()
assert w._inline["mode"] == "comment" and w._inline["edit"].toPlainText() == "Check this clause"
w._inline["edit"].selectAll()
w._inline["edit"].insertPlainText("Changed")
w.commit_inline()
pump(20)
assert [a for a in w.doc[0].annots() if a.type[1] == "Text"][-1].info["content"].strip() == "Changed"
ok("an existing comment is edited in place")

# choosing a colour for the text being typed keeps the editor open
from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtWidgets import QColorDialog  # noqa: E402
settle()
w.start_inline_new(0, pymupdf.Rect(72, 300, 300, 340))
pump(10)
w._inline["edit"].insertPlainText("coloured words")
w._inline["edit"].selectAll()
shown = []
QColorDialog.getColor = staticmethod(lambda *a, **k: (shown.append(a), QColor("#2E7D32"))[1])
w._fmt_more_colors()
pump(10)
assert w._inline is not None and shown, "the editor closed when a colour was chosen"
assert w._inline["edit"].currentCharFormat().foreground().color().name() == "#2e7d32"
w.commit_inline()
ok("choosing a text colour keeps the on-page editor open")

print("inline forms test passed")
sys.stdout.flush()
os._exit(0)
