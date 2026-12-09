"""The writer opens inside the main window (not as a separate window), keeps its place when a colour is chosen,
and hands the finished PDF back to the viewer."""
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from PySide6.QtGui import QColor, QTextCursor  # noqa: E402
from PySide6.QtWidgets import QApplication, QColorDialog, QFileDialog, QMessageBox  # noqa: E402

import app as appmod  # noqa: E402

TMP = tempfile.mkdtemp(prefix="writer_embedded_")
app = appmod.SignerApp([])
app.setOrganizationName("PDFSigner-test")
app.setApplicationName("PDF Signer writer embedded")
app.setStyle("Fusion")
w = appmod.MainWindow()
w.resize(1300, 860)
w.show()


def pump(n=15):
    for _ in range(n):
        app.processEvents()
        time.sleep(0.01)


def ok(n):
    print("  ok  ", n)


def windows():
    return [x for x in QApplication.topLevelWidgets() if x.isVisible() and x.isWindow()]


before = len(windows())
action = next(a for a in w.menuBar().actions() if a.text() == "File").menu().actions()[0].menu()
next(a for a in action.actions() if a.text().startswith("Document")).trigger()
pump()
assert w.writer_active() and w.stack.currentWidget() is w.writer_panel
assert len(windows()) == before, "the writer must not open a window of its own"
assert not w.toolbar_box.isVisible() and not w.rail.isVisible()
ok("New → Document opens the writer inside the main window, with no extra window")

ed = w.writer_panel.edit
ed.setFocus()
ed.insertPlainText("Typed straight in the window")
c = ed.textCursor()
c.select(QTextCursor.Document)
ed.setTextCursor(c)
picked = []
QColorDialog.getColor = staticmethod(lambda *a, **k: (picked.append(a), QColor("#C62828"))[1])
w.writer_panel.pick_text_color()
pump(10)
assert w.writer_active() and w.isVisible() and w.writer_panel.isVisible(), "the writer disappeared after the colour"
assert picked and len(picked[0]) >= 4, "the colour dialog should stay inside the app (not the system panel)"
assert ed.currentCharFormat().foreground().color().name() == "#c62828" and ed.hasFocus()
ok("choosing a colour keeps the writer open, keeps the text selected and applies the colour")

QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (os.path.join(TMP, "made.pdf"), ""))
w.writer_panel.create_pdf()
for _ in range(100):
    pump(3)
    if w.doc is not None and w.path == os.path.join(TMP, "made.pdf"):
        break
assert not w.writer_active() and w.toolbar_box.isVisible() and w.rail.isVisible()
assert w.path == os.path.join(TMP, "made.pdf") and "Typed straight in the window" in w.doc[0].get_text()
ok("Create PDF closes the writer and opens the finished PDF in the viewer")

# opening another file while there is unsaved text asks first
next(a for a in w.menuBar().actions() if a.text() == "File").menu().actions()[0].menu().actions()[2].menu() \
    if False else None
w.show_writer()
w.writer_panel.edit.insertPlainText("Unsaved words")
w.writer_panel.edit.document().setModified(True)
asked = []
QMessageBox.question = staticmethod(lambda *a, **k: (asked.append(1), QMessageBox.Cancel)[1])
w.open_pdf(os.path.join(TMP, "made.pdf"), confirm=False)
assert asked and w.writer_active(), "the unsaved text was thrown away without asking"
w.writer_panel.close_requested.emit()
pump()
assert w.writer_active(), "Close writer must also ask first"
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Discard)
w.writer_panel.close_requested.emit()
pump()
assert not w.writer_active() and w.toolbar_box.isVisible()
ok("unsaved writing is never discarded silently; Close writer returns to the viewer")

print("writer embedded test passed")
sys.stdout.flush()
os._exit(0)
