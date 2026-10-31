"""Headless GUI smoke test: start the window, open a PDF, add a field, quit. Fails on any exception."""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import pymupdf  # noqa: E402
from PySide6.QtCore import QRectF, QTimer  # noqa: E402

import app  # noqa: E402

errors = []
sys.excepthook = lambda *exc: (errors.append(exc), sys.__excepthook__(*exc))
pdf = os.path.join(tempfile.mkdtemp(), "smoke.pdf")
d = pymupdf.open()
for _ in range(3):
    d.new_page()
d.save(pdf)

a = app.SignerApp([])
a.setOrganizationName("PDFSigner-CI")
a.setApplicationName("PDF Signer")
w = app.MainWindow()
w.show()
QTimer.singleShot(300, lambda: w.open_pdf(pdf))
QTimer.singleShot(1500, lambda: w.add_placement(w.page_items[1], QRectF(50, 50, 200, 70)))
QTimer.singleShot(1800, lambda: w.set_zoom(w.zoom * 1.5))


result = {}


def finish():
    result["pages"] = len(w.page_items)
    result["placements"] = len(w._pdf_placements())
    print("pages:", result["pages"], "| placements:", result["placements"], "| certificates:", len(w.identities))
    a.quit()


QTimer.singleShot(5000, finish)
a.exec()
if errors:
    import traceback
    for e in errors:
        traceback.print_exception(*e)
    sys.exit(1)
assert result == {"pages": 3, "placements": 1}, result
print("GUI smoke test passed")
