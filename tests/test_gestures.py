"""Gestures: pinch to zoom around the fingers, Ctrl+wheel, smart zoom, and keyboard navigation."""
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import pymupdf  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent, QNativeGestureEvent, QPointingDevice, QWheelEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import app as appmod  # noqa: E402

d = pymupdf.open()
for i in range(6):
    p = d.new_page()
    p.insert_text((72, 90), f"Page {i + 1}", fontsize=28)
    p.insert_textbox(pymupdf.Rect(72, 120, 523, 700), "Lorem ipsum dolor sit amet, consectetur adipiscing. " * 40, fontsize=11)
path = os.path.join(tempfile.mkdtemp(), "g.pdf")
d.save(path)

app = appmod.SignerApp([])
app.setOrganizationName("PDFSigner-test")
app.setApplicationName("PDF Signer gesture test")
app.setStyle("Fusion")
w = appmod.MainWindow()
w.resize(1360, 900)
w.show()
w.open_pdf(path)


def pump(ms):
    t = time.time()
    while time.time() - t < ms / 1000:
        app.processEvents()
        time.sleep(0.01)


def wait_for(cond, timeout=8):
    t = time.time()
    while time.time() - t < timeout:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False


def ok(n):
    print(f"  ok   {n}")


assert wait_for(lambda: w.page_items and w.page_items[0].rendered_zoom is not None)
view, vp = w.view, w.view.viewport()
dev = QPointingDevice.primaryPointingDevice()


def native(kind, value, pos):
    pos = QPointF(pos)
    ev = QNativeGestureEvent(kind, dev, 2, pos, pos, QPointF(vp.mapToGlobal(pos.toPoint())), value, QPointF())
    QApplication.sendEvent(vp, ev)
    app.processEvents()


def page_point_under(vp_pt):
    """(page index, x, y in points on that page) under a viewport point."""
    sp = view.mapToScene(QPoint(int(vp_pt.x()), int(vp_pt.y())))
    idx, item = w._page_at(sp)
    pt = w._pt(item, sp)
    return idx, pt.x(), pt.y()


# ── pinch with two fingers: the point between the fingers stays put ──
w.set_zoom(1.0)
pump(500)
w.go_to_page(1)
view.verticalScrollBar().setValue(view.verticalScrollBar().value() + 300)
pump(300)
anchor = QPointF(520, 300)
before = page_point_under(anchor)
z0 = w.zoom
for _ in range(12):                                   # a pinch out: many small steps
    native(Qt.ZoomNativeGesture, 0.04, anchor)
assert w.zoom > z0 * 1.4, (z0, w.zoom)
mid = page_point_under(anchor)
assert mid[0] == before[0] and abs(mid[1] - before[1]) < 2 and abs(mid[2] - before[2]) < 2, (before, mid)
ok(f"pinch out zooms {z0:.2f} -> {w.zoom:.2f} around the fingers, instantly")

assert wait_for(lambda: w._zoom_anchor is None and abs(w.zoom_built - w.zoom) < 1e-6), "sharp re-render never happened"
pump(300)
after = page_point_under(anchor)
assert after[0] == before[0] and abs(after[1] - before[1]) < 3 and abs(after[2] - before[2]) < 3, (before, after)
ok("the same spot is still under the fingers after the page is re-rendered sharp")

z1 = w.zoom
for _ in range(15):                                   # pinch in
    native(Qt.ZoomNativeGesture, -0.05, anchor)
assert w.zoom < z1 * 0.7
assert wait_for(lambda: w._zoom_anchor is None)
ok("pinch in zooms out")

# the zoom is limited at both ends
for _ in range(80):
    native(Qt.ZoomNativeGesture, 0.2, anchor)
assert w.zoom <= 6.0 + 1e-9
for _ in range(80):
    native(Qt.ZoomNativeGesture, -0.2, anchor)
assert w.zoom >= 0.1 - 1e-9
assert wait_for(lambda: w._zoom_anchor is None)
ok("zoom stays between 10 % and 600 %")

# ── Ctrl + wheel (a precision touchpad's pinch on Windows) ──
w.set_zoom(1.0)
pump(400)
anchor = QPointF(600, 350)
before = page_point_under(anchor)
for _ in range(5):
    ev = QWheelEvent(anchor, QPointF(vp.mapToGlobal(anchor.toPoint())), QPoint(0, 0), QPoint(0, 60), Qt.NoButton,
                     Qt.ControlModifier, Qt.NoScrollPhase, False)
    QApplication.sendEvent(vp, ev)
    app.processEvents()
assert abs(w.zoom - 1.0015 ** 300) < 0.02, w.zoom       # 5 small steps of 60 = 1.0015 ** 300
assert page_point_under(anchor)[0] == before[0] and abs(page_point_under(anchor)[2] - before[2]) < 2
ok("Ctrl+wheel zooms smoothly around the cursor")
assert wait_for(lambda: w._zoom_anchor is None)

# a plain wheel / two-finger swipe still scrolls and does not zoom
z = w.zoom
v0 = view.verticalScrollBar().value()
ev = QWheelEvent(anchor, QPointF(vp.mapToGlobal(anchor.toPoint())), QPoint(0, 0), QPoint(0, -240), Qt.NoButton,
                 Qt.NoModifier, Qt.NoScrollPhase, False)
QApplication.sendEvent(vp, ev)
app.processEvents()
assert w.zoom == z and view.verticalScrollBar().value() > v0
ok("two-finger scroll moves the page, it doesn't zoom")

# ── smart zoom (two-finger double tap) toggles fit-width and a close-up ──
w.fit_width()
pump(600)
fit = w.zoom
native(Qt.SmartZoomNativeGesture, 1.0, QPointF(500, 320))
assert w.zoom > fit * 1.7, (fit, w.zoom)
assert wait_for(lambda: w._zoom_anchor is None)
native(Qt.SmartZoomNativeGesture, 1.0, QPointF(500, 320))
assert abs(w.zoom - fit) < 0.05 * fit, (fit, w.zoom)
ok("smart zoom toggles between fit-width and a close-up")

# ── keyboard navigation ──
w.fit_width()
pump(500)


def key(k, mods=Qt.NoModifier):
    QApplication.sendEvent(view, QKeyEvent(QEvent.KeyPress, k, mods))
    app.processEvents()


key(Qt.Key_End)
pump(200)
assert w.current_page == 5, w.current_page
key(Qt.Key_Home)
pump(200)
assert w.current_page == 0
v = view.verticalScrollBar().value()
key(Qt.Key_Space)
assert view.verticalScrollBar().value() > v
key(Qt.Key_Space, Qt.ShiftModifier)
assert view.verticalScrollBar().value() <= v + 1
ok("Home, End and Space navigate")

w._discard_work()
print("gesture test passed")
sys.stdout.flush()
os._exit(0)
