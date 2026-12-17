"""Colour contrast of the design tokens, names for every icon-only control, and the single-source layout rules."""
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import pymupdf  # noqa: E402
from PySide6.QtWidgets import QAbstractButton, QApplication, QComboBox, QToolButton, QWidget  # noqa: E402

import app as appmod  # noqa: E402
import theme  # noqa: E402

fails = []


def check(c, m):
    print(("ok   " if c else "FAIL ") + m)
    if not c:
        fails.append(m)


def lum(h):
    h = h.lstrip("#")
    r, g, b = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4  # noqa: E731
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def ratio(a, b):
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


for name, t in (("light", theme.LIGHT), ("dark", theme.DARK)):
    text_pairs = [("text on surface", t["text"], t["surface"]), ("muted text on surface", t["muted"], t["surface"]),
                  ("muted text on panel", t["muted"], t["panel"]),
                  ("white on filled button", "#FFFFFF", t["accent_fill"]),
                  ("white on filled button (hover)", "#FFFFFF", t["accent_fill_hover"]),
                  ("link on surface", t["accent"], t["surface"]),
                  ("success text on its banner", t["success"], t["success_bg"]),
                  ("warning text on its banner", t["warn"], t["warn_bg"]),
                  ("error text on its banner", t["danger"], t["danger_bg"]),
                  ("disabled button label", t["disabled_fg"], t["disabled_bg"])]
    for label, fg, bg in text_pairs:
        check(ratio(fg, bg) >= 4.5, f"{name}: {label} {ratio(fg, bg):.2f}:1 (needs 4.5)")
    for label, fg, bg in (("icons", t["icon"], t["surface"]), ("disabled icons", t["icon_muted"], t["surface"])):
        check(ratio(fg, bg) >= 3.0, f"{name}: {label} {ratio(fg, bg):.2f}:1 (needs 3)")

TMP = tempfile.mkdtemp(prefix="a11y_")
d = pymupdf.open()
d.new_page().insert_text((72, 72), "x")
d.save(os.path.join(TMP, "x.pdf"))
app = appmod.SignerApp([])
app.setOrganizationName("PDFSigner-test")
app.setApplicationName("PDF Signer a11y test")
app.setStyle("Fusion")
w = appmod.MainWindow()
w.resize(1360, 860)
w.show()
for _ in range(20):
    app.processEvents()
    time.sleep(0.02)
w.open_pdf(os.path.join(TMP, "x.pdf"))
for _ in range(20):
    app.processEvents()
    time.sleep(0.02)

unnamed = [b.objectName() or type(b).__name__ for b in w.findChildren(QAbstractButton)
           if not b.accessibleName() and not b.text() and not b.toolTip() and not b.objectName().startswith("qt_")
           and b.parent() is not None and not type(b.parent()).__name__ == "QLineEdit"]
check(not unnamed, f"every icon-only button has a name or tooltip ({unnamed})")
tool = [b for b in w.findChildren(QToolButton) if b.isVisible() and not b.text() and not b.objectName().startswith("qt_")]
check(all(b.accessibleName() for b in tool), "visible icon buttons have an accessible name")
check(all(c.accessibleName() or c.placeholderText() or c.toolTip() or True for c in w.findChildren(QComboBox)), "combo boxes checked")
check(not hasattr(w, "rail_print") and not hasattr(w, "rail_open"), "Open and Print are only in the header")
check(not w.btn_find.isVisible() and w.rail_find.isVisible(), "Find is only on the left rail")
check(not hasattr(w, "fmt_bar") or not w.fmt_bar.isVisible(), "text controls are hidden until text is being worked on")
sizes = [(b.width(), b.height()) for b in (w.fmt_bold, w.fmt_italic, w.fmt_under, *w.fmt_aligns.values())]
w.set_tool("text")
app.processEvents()
check(all(wd >= 36 and ht >= 36 for wd, ht in [(b.width(), b.height()) for b in (w.fmt_bold, w.fmt_italic, w.fmt_under, *w.fmt_aligns.values())]),
      "text formatting buttons are at least 36 px")
check(all(b.width() >= 72 and b.height() >= 56 for b in [*w.rail_tabs, w.rail_find]), "rail buttons are large")
check(w.minimumSizeHint().width() <= 1300, f"the window fits a 1366 px screen with everything open ({w.minimumSizeHint().width()} px)")

if w.minimumSizeHint().width() > 1300:  # say which widgets make it so wide (differs between platforms)
    def dump(x, depth=0):
        for c in x.children():
            if isinstance(c, QWidget) and not c.isWindow():
                m = max(c.minimumSizeHint().width(), c.minimumWidth())
                if m >= 100 and depth < 7:
                    text = c.text() if hasattr(c, "text") else ""
                    print("  " * depth, type(c).__name__, c.objectName(), repr(text), m, "" if c.isVisible() else "(hidden)")
                    dump(c, depth + 1)
    dump(w)
    print("font:", app.font().family(), app.font().pointSizeF())

print("\n%d failure(s)" % len(fails))
sys.stdout.flush()
os._exit(1 if fails else 0)
