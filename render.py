"""Background page rendering, so scrolling, zooming and opening big PDFs never block the window."""
import threading
import time
from collections import deque

import pymupdf
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPen, QPixmap, QTransform
from PySide6.QtWidgets import QGraphicsItem, QGraphicsPixmapItem, QGraphicsRectItem


class PageRenderer(QObject):
    """One worker thread with its own copy of the document. Visible pages go before thumbnails."""
    rendered = Signal(int, str, int, QImage)      # generation, "page" | "thumb", page index, image

    def __init__(self):
        super().__init__()
        self._cv = threading.Condition()
        self._pages, self._thumbs = deque(), deque()
        self._path, self._version = None, 0
        threading.Thread(target=self._run, daemon=True, name="page-renderer").start()

    def set_document(self, path):
        with self._cv:
            self._path = path
            self._version += 1
            self._pages.clear()
            self._thumbs.clear()
            self._cv.notify()

    def request(self, gen, kind, index, scale):
        with self._cv:
            (self._pages if kind == "page" else self._thumbs).append((gen, kind, index, scale))
            self._cv.notify()

    def cancel(self, kind):
        with self._cv:
            (self._pages if kind == "page" else self._thumbs).clear()

    def _run(self):
        doc, doc_version = None, -1
        while True:
            with self._cv:
                while not (self._pages or self._thumbs):
                    self._cv.wait()
                job = (self._pages or self._thumbs).popleft()
                path, version = self._path, self._version
            if version != doc_version:
                if doc is not None:
                    doc.close()
                doc, doc_version = None, version
                if path:
                    try:
                        doc = pymupdf.open(path)
                    except Exception:
                        doc = None
            gen, kind, index, scale = job
            if doc is None or index >= len(doc):
                continue
            try:
                pix = doc[index].get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
                img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
            except Exception:
                continue
            try:
                self.rendered.emit(gen, kind, index, img)
            except RuntimeError:
                return                       # the window is gone (shutting down)
            time.sleep(0.004)    # let the window thread take the GIL between pages


class PageItem(QGraphicsRectItem):
    """A white page of fixed size with the rendered image as a child layer.

    Painting happens in Qt's C++ code (no Python paint override), so drawing never waits for the
    renderer thread. An older render is stretched as a placeholder until the sharp one arrives."""

    def __init__(self, w, h, border_color):
        super().__init__(0, 0, w, h)
        self.w, self.h = w, h
        self.pixmap = None
        self.rendered_zoom = None
        self.requested_gen = None
        pen = QPen(QColor(border_color), 1)
        pen.setCosmetic(True)
        self.setPen(pen)
        self.setBrush(Qt.white)
        self.image = QGraphicsPixmapItem(self)
        self.image.setTransformationMode(Qt.SmoothTransformation)
        self.image.setZValue(-1)
        self.image.setFlag(QGraphicsItem.ItemStacksBehindParent, False)

    def set_pixmap(self, pm):
        self.pixmap = pm
        if pm is None:
            self.image.setPixmap(QPixmap())
            return
        self.image.setPixmap(pm)
        lw, lh = pm.width() / pm.devicePixelRatio(), pm.height() / pm.devicePixelRatio()
        self.image.setTransform(QTransform.fromScale(self.w / lw, self.h / lh))
