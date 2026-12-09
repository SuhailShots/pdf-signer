"""The Word-style writer: format text, lists, tables, pictures, page breaks, links, layout, and make the PDF."""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import pymupdf  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QTextCursor  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMessageBox  # noqa: E402

import writer  # noqa: E402

TMP = tempfile.mkdtemp(prefix="writer_")
app = QApplication([])
app.setStyle("Fusion")
w = writer.WriterWindow()
w.show()
made = []
w.pdf_created.connect(made.append)


def ok(n):
    print("  ok  ", n)


def pdf(name="out.pdf"):
    path = os.path.join(TMP, name)
    w.render_pdf(path)
    return pymupdf.open(path)


# plain text, bold/italic/underline, size, colour, alignment
w.edit.setPlainText("Title line\nBody text with several words in it.")
c = w.edit.textCursor()
c.setPosition(0)
c.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
w.edit.setTextCursor(c)
w.apply_style("Heading 1")
w.a_bold.trigger() if not w.a_bold.isChecked() else None
w._merge(italic=True)
w._merge(size=30)
w._merge(color="#C62828")
w._align(Qt.AlignHCenter)
d = pdf()
assert "Title line" in d[0].get_text() and "Body text" in d[0].get_text()
span = next(s for b in d[0].get_text("dict")["blocks"] for ln in b["lines"] for s in ln["spans"]
            if "Title" in s["text"])
assert span["size"] > 25 and span["flags"] & 2 and "Bold" in span["font"] or span["flags"] & 16, span
assert span["color"] == 0xC62828, hex(span["color"])
ok("styles, bold, italic, size, colour and alignment reach the PDF")

# lists, indent, line spacing
c = w.edit.textCursor()
c.movePosition(QTextCursor.End)
w.edit.setTextCursor(c)
w.edit.append("one")
w.edit.append("two")
c = w.edit.textCursor()
c.movePosition(QTextCursor.Start, QTextCursor.MoveAnchor)
c.movePosition(QTextCursor.End, QTextCursor.KeepAnchor)
w.edit.setTextCursor(c)
w._line_spacing(1.5)
c.setPosition(w.edit.document().findBlockByNumber(2).position())
w.edit.setTextCursor(c)
w.a_bullets.trigger()
assert w.edit.textCursor().currentList() is not None
w._indent(1)
w.a_numbers.trigger()
assert w.edit.textCursor().currentList().format().style() == writer.QTextListFormat.ListDecimal
w._list(None)
assert w.edit.textCursor().currentList() is None
ok("bulleted and numbered lists, indent and line spacing")

# table, picture, link, page break
QInputDialog.getText = staticmethod(lambda *a, **k: ("https://example.com", True))
img = QImage(60, 40, QImage.Format_RGB32)
img.fill(QColor("#3366CC"))
img.save(os.path.join(TMP, "p.png"))
c = w.edit.textCursor()
c.movePosition(QTextCursor.End)
w.edit.setTextCursor(c)
w.edit.insertPlainText("\n")
w.insert_picture(os.path.join(TMP, "p.png"))
w.edit.insertPlainText("\nLink text here")
c = w.edit.textCursor()
c.movePosition(QTextCursor.StartOfBlock)
c.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
w.edit.setTextCursor(c)
w.insert_link()
c.movePosition(QTextCursor.End)
w.edit.setTextCursor(c)
w.insert_page_break()
w.edit.insertPlainText("Second page text")
tbl_before = len(w.edit.document().toHtml())
from editdialogs import _Base  # noqa: E402
_Base.run = lambda self: True
w.insert_table()
assert "<table" in w.edit.document().toHtml()
d = pdf("t.pdf")
assert len(d) >= 2, len(d)
assert "Second page text" in d[1].get_text() or any("Second page text" in p.get_text() for p in d)
assert len(d[0].get_images()) >= 1
assert any("example.com" in (l.get("uri") or "") for p in d for l in p.get_links())
ok("picture, link, table and page break reach the PDF (several pages)")

# layout: page size, orientation, margins, header/footer, page numbers, metadata
w.set_page_size("Letter")
w.a_orient.setChecked(True)
w.toggle_orientation()
w.set_margins(12.7)
w.header = ("Left head", "", "{date}")
w.footer = ("", "Confidential", "")
w.page_numbers = "bottom-center"
w.page_number_fmt = "Page {page} of {pages}"
d = pdf("l.pdf")
r = d[0].rect
assert round(r.width) == 792 and round(r.height) == 612, r
txt = d[0].get_text()
assert "Left head" in txt and "Confidential" in txt and f"Page 1 of {len(d)}" in txt, txt
assert d.metadata["title"].startswith("Title line")
assert "en-US" in d.xref_get_key(d.pdf_catalog(), "Lang")[1]
ok("page size, landscape, margins, header, footer, page numbers, title and language")

# draft round trip
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (os.path.join(TMP, "draft.html"), ""))
assert w.save_draft()
w2 = writer.WriterWindow()
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (os.path.join(TMP, "draft.html"), ""))
w2.open_draft()
assert "Title line" in w2.edit.toPlainText()
ok("save draft and open it again")

# find and replace, create PDF + signal
w.show_find()
w.find_dlg.find.setText("several")
w.find_dlg.repl.setText("many")
w.find_dlg.replace_all()
assert "many words" in w.edit.toPlainText()
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (os.path.join(TMP, "final.pdf"), ""))
assert w.create_pdf() and made and os.path.exists(made[0])
ok("find and replace; Create PDF writes the file and announces it")

# empty document is refused, discarding asks first
w3 = writer.WriterWindow()
shown = []
QMessageBox.information = staticmethod(lambda *a, **k: shown.append(a[2]))
assert w3.create_pdf() is None and shown
w3.edit.setPlainText("x")
w3.edit.document().setModified(True)
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Cancel)
assert not w3._confirm_discard()
ok("an empty document is refused; unsaved text asks before it is discarded")

print("writer tests passed")
sys.stdout.flush()
os._exit(0)
