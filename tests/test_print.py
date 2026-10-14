"""Printing engine: page ranges, auto-rotation, sizing and grayscale, printed to PDF (no printer needed)."""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import pymupdf  # noqa: E402
from PySide6.QtGui import QPageSize  # noqa: E402
from PySide6.QtPrintSupport import QPrinter, QPrinterInfo  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import printing  # noqa: E402

app = QApplication([])
print("printers:", QPrinterInfo.availablePrinterNames())
assert printing.parse_ranges("1-3, 5", 6) == [0, 1, 2, 4]
assert printing.parse_ranges("2-", 4) == [1, 2, 3]
for bad in ("0", "9", "a-b", ""):
    try:
        printing.parse_ranges(bad, 6)
        raise AssertionError(f"accepted {bad!r}")
    except ValueError:
        pass

tmp = tempfile.mkdtemp()
src = os.path.join(tmp, "mixed.pdf")
d = pymupdf.open()
d.new_page(width=595, height=842).insert_text((72, 100), "Portrait", fontsize=30)
d.new_page(width=842, height=595).insert_text((72, 100), "Landscape", fontsize=30)
d.new_page(width=595, height=842).insert_text((72, 100), "Third", fontsize=30)
d.save(src)
doc = pymupdf.open(src)

for name, opts in [("fit", printing.PrintOptions([0, 1, 2])),
                   ("range_gray", printing.PrintOptions([2, 0], printing.SHRINK, grayscale=True))]:
    pr = QPrinter(QPrinter.HighResolution)
    pr.setOutputFormat(QPrinter.PdfFormat)
    out = os.path.join(tmp, f"{name}.pdf")
    pr.setOutputFileName(out)
    pr.setPageSize(QPageSize(QPageSize.A4))
    n = printing.print_document(doc, pr, opts)
    o = pymupdf.open(out)
    assert n == len(opts.pages) == len(o), (name, n, len(o))
    for pg in o:
        assert abs(pg.rect.width - 595) < 2 and abs(pg.rect.height - 842) < 2, pg.rect
        pix = pg.get_pixmap(dpi=30)
        assert any(b < 200 for b in pix.samples), f"{name}: blank page"
    print(f"{name}: {n} pages OK")
print("print test passed")
