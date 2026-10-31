"""OCR: recognise a scanned page, add an invisible text layer, and use it through the window.

Uses the engine of the operating system (Apple Vision / Windows OCR). If none is available the test says so
and passes, because there is nothing to test.
"""
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import pymupdf  # noqa: E402

import docops  # noqa: E402
import ocr  # noqa: E402
from textsel import PageText, TextSelection  # noqa: E402

engines = ocr.engines()
print("engines:", engines)
if not engines:
    print("no OCR engine on this system: skipped")
    sys.exit(0)

TMP = tempfile.mkdtemp(prefix="ocr_test_")
P = lambda n: os.path.join(TMP, n)  # noqa: E731

TEXT = ("Payment of the total amount is due within fifteen days of delivery. Account number 4711 2233 8890 must be "
        "used for all transfers.\n\nTermination requires written notice of ten days.")
src = pymupdf.open()
page = src.new_page()
page.insert_text((72, 90), "Service Agreement", fontsize=22)
page.insert_textbox(pymupdf.Rect(72, 120, 523, 400), TEXT, fontsize=13, lineheight=1.4)
truth = [(w[4], pymupdf.Rect(w[:4])) for w in page.get_text("words")]


def make_scan(path, pages=1, rotation=0):
    d = pymupdf.open()
    for _ in range(pages):
        p = d.new_page(width=595, height=842)
        p.insert_image(p.rect, pixmap=page.get_pixmap(dpi=220))
        if rotation:
            p.set_rotation(rotation)
    d.save(path)
    return path


def ok(n):
    print(f"  ok   {n}")


# 1. a scan has no text; OCR finds the words
scan = pymupdf.open(make_scan(P("scan.pdf")))
sp = scan[0]
assert ocr.looks_scanned(sp) and not ocr.page_has_text(sp)
assert not ocr.looks_scanned(page)                                       # a normal page is not a scan
words, dpi = ocr.recognize_page(sp, dpi=250)
found = [w[0] for w in words]
expected = [t for t, _ in truth]
hit = sum(1 for w in expected if w in found)
assert hit / len(expected) > 0.9, f"only {hit}/{len(expected)} words recognised: {found}"
ok(f"recognised {hit} of {len(expected)} words with {ocr.ENGINE_LABEL[engines[0]]}")

# 2. the invisible layer: picture unchanged, text searchable and positioned over the words
before = sp.get_pixmap(dpi=50).samples
n = docops.add_ocr_text(sp, words, dpi)
assert n == len(words) and sp.get_pixmap(dpi=50).samples == before, "the invisible text changed how the page looks"
text = " ".join(sp.get_text().split())
assert "Account number" in text and "fifteen days" in text, text
assert len(sp.search_for("Account number")) == 2     # one box per line, like the original page
got = [(w[4], pymupdf.Rect(w[:4])) for w in sp.get_text("words")]
errs = []
pool = list(got)
for t1, r1 in truth:                                   # match each word to the closest recognised word of the same text
    same = [g for g in pool if g[0] == t1]
    if same:
        t2, r2 = min(same, key=lambda g: abs(g[1].x0 - r1.x0) + abs(g[1].y0 - r1.y0))
        pool.remove((t2, r2))
        errs.append(max(abs(r1.x0 - r2.x0), abs(r1.x1 - r2.x1), abs(r1.y0 - r2.y0), abs(r1.y1 - r2.y1)))
errs.sort()
LIMIT = 8 if sys.platform == "win32" else 5          # Windows OCR draws looser word boxes than Apple Vision
assert len(errs) > 0.8 * len(truth) and errs[len(errs) // 2] < LIMIT, f"layer is misplaced: {len(errs)} of {len(truth)} words matched, median {errs[len(errs) // 2] if errs else -1:.1f} pt"
ok(f"text layer is searchable and lines up with the picture (median error {errs[len(errs) // 2]:.1f} pt)")

# 3. text selection works on the recognised words
cache = {}
texts = lambda i: cache.setdefault(i, PageText(scan[i]))  # noqa: E731
t = texts(0)
i = next(k for k, w in enumerate(t.words) if w[1] == "Account")
j = next(k for k, w in enumerate(t.words) if w[1] == "8890")
sel = TextSelection()
sel.set((0, i, 0), (0, j, 4))
assert " ".join(sel.text(texts).split()) == "Account number 4711 2233 8890", sel.text(texts)
ok("recognised text can be selected and copied")

# 4. a rotated scan
rot = pymupdf.open(make_scan(P("rot.pdf"), rotation=90))
rp = rot[0]
words90, dpi90 = ocr.recognize_page(rp, dpi=250)                   # recognised as displayed (sideways)
assert docops.add_ocr_text(rp, words90, dpi90) >= 0
ok("rotated page accepted")

# 5. the window: banner, Recognize Text, undo
import app as appmod  # noqa: E402
import editdialogs  # noqa: E402
from PySide6.QtWidgets import QFileDialog, QMessageBox  # noqa: E402

QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
QMessageBox.critical = staticmethod(lambda *a, **k: (_ for _ in ()).throw(AssertionError(f"error dialog: {a[1:]}")))
a = appmod.SignerApp([])
a.setOrganizationName("PDFSigner-test")
a.setApplicationName("PDF Signer OCR test")
a.setStyle("Fusion")
w = appmod.MainWindow()
w.resize(1300, 860)
w.show()


def wait_for(cond, timeout=90):
    t0 = time.time()
    while time.time() - t0 < timeout:
        a.processEvents()
        if cond():
            return True
        time.sleep(0.03)
    return False


w.open_pdf(make_scan(P("gui_scan.pdf"), pages=2))
assert wait_for(lambda: w.page_items and w.page_items[0].rendered_zoom is not None)
assert wait_for(lambda: w.banner.isVisible() and "scan" in w.banner_text.text()), "no scanned-document banner"
assert w.banner_action.text() == "Recognize text"
ok("a scanned document shows the Recognize text banner")

editdialogs.ocr_dialog = lambda *a, **k: dict(pages=[0, 1], language=ocr.AUTO, dpi=200, skip_text=True)
w.ocr_action()
assert wait_for(lambda: ocr.page_has_text(w.doc[0]) and ocr.page_has_text(w.doc[1])), "OCR did not finish"
assert not w.banner.isVisible()
assert w.work.dirty
w.select_all_text()
assert "Account number" in " ".join(w.selected_text().split()), w.selected_text()
w.show_find()
w.find_bar.changed.emit("fifteen", False)
assert wait_for(lambda: len(w._find_hits) == 2 and w._find_iter is None), len(w._find_hits)
ok("after Recognize Text the document can be selected and searched")

w.undo()
assert not ocr.page_has_text(w.doc[0]) and not ocr.page_has_text(w.doc[1])
w.redo()
assert ocr.page_has_text(w.doc[0])
out = P("gui_ocr.pdf")
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (out, ""))
w.save_as()
saved = pymupdf.open(out)
assert "fifteen days" in " ".join(saved[1].get_text().split())
ok("undo, redo and saving keep the recognised text")

# a page that already has text is skipped
w.open_pdf(out, confirm=False)
asked = []
QMessageBox.information = staticmethod(lambda *a, **k: (asked.append(a[2]), QMessageBox.Ok)[1])
w.ocr_action()
assert asked and "already have" in asked[0], asked
ok("pages that already have text are skipped")

w._discard_work()
print("OCR test passed")
sys.stdout.flush()
os._exit(0)
