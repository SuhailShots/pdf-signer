"""The icon rail on the left: both side panels start closed and open from the rail."""
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import pymupdf  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import app as appmod  # noqa: E402

TMP = tempfile.mkdtemp(prefix="rail_")
d = pymupdf.open()
for i in range(3):
    d.new_page().insert_text((72, 72), f"Page {i + 1}")
d.save(os.path.join(TMP, "x.pdf"))

app = appmod.SignerApp([])
app.setOrganizationName("PDFSigner-test")
app.setApplicationName("PDF Signer rail test")
app.setStyle("Fusion")
w = appmod.MainWindow()
w.resize(1360, 860)
w.show()


def pump(n=20):
    for _ in range(n):
        app.processEvents()
        time.sleep(0.02)


def ok(n):
    print(f"  ok   {n}")


pump()
assert w.rail.isVisible() and not w.left.isVisible() and not w.right.isVisible()
assert w.rail_sign.toolTip() and all(b.toolTip() for b in w.rail_tabs + [w.rail_find])
assert not hasattr(w, "rail_print") and not hasattr(w, "rail_open"), "Open and Print live in the header only"
ok("starts with only the icon rail; every icon has a tooltip")
assert not any(b.isEnabled() for b in w.rail_doc_buttons), "with no file open only Open a PDF should invite a click"
w.open_pdf(os.path.join(TMP, "x.pdf"))
pump(30)
assert all(b.isEnabled() for b in w.rail_doc_buttons)
assert w.rail_sign.isEnabled()
ok("document icons, including Sign, wake up when a file is open")

for i in range(4):
    w.rail_tabs[i].click()
    pump(4)
    assert w.left.isVisible() and w.left_stack.currentIndex() == i
    assert [b.isChecked() for b in w.rail_tabs] == [n == i for n in range(4)]
w.rail_tabs[3].click()
pump(4)
assert not w.left.isVisible() and not any(b.isChecked() for b in w.rail_tabs)
ok("each side-panel icon opens its panel; clicking it again closes it")

w.rail_sign.click()
pump(4)
assert w.right.isVisible() and w.rail_sign.isChecked()
w.rail_sign.click()
pump(4)
assert not w.right.isVisible() and not w.rail_sign.isChecked()
w.rail_sign.click()
pump(4)
assert w.right.isVisible()
w.btn_panel.setChecked(False)                       # what the panel's own close button does
pump(4)
assert not w.right.isVisible() and not w.rail_sign.isChecked()
ok("the Sign icon opens and closes the signing panel, and the panel's close button keeps it in step")

w.btn_thumbs.toggle()                               # the View menu route
pump(4)
assert w.left.isVisible()
ok("the View menu toggles still work")

print("rail test passed")
sys.stdout.flush()
os._exit(0)
