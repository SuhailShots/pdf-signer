"""PDF Signer: view a PDF, place signature fields, sign with a USB token or a certificate from the system store."""
import os
import sys

if __name__ == "__main__" and "--token-scan" in sys.argv:    # helper process: list tokens and exit
    try:
        import tokens
        tokens.scan_cli(sys.argv)
    except BaseException:                                    # report it: a windowed app has no console
        import json
        import traceback
        _i = sys.argv.index("--token-scan")
        if len(sys.argv) > _i + 2:
            with open(sys.argv[_i + 2], "w", encoding="utf-8") as _f:
                json.dump({"identities": [], "warnings": [], "error": traceback.format_exc()}, _f)
    os._exit(0)                                              # skip slow driver shutdown

import bisect
import threading
from datetime import datetime

import pymupdf
from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QSettings, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QTransform, QAction, QActionGroup, QBrush, QColor, QFont, QFontMetrics, QIcon, QImage, QKeySequence, QPainter, QPen, QPixmap
from PySide6.QtPrintSupport import QPageSetupDialog, QPrinter
from PySide6.QtWidgets import (
    QPinchGesture, QScroller, QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QGraphicsItem, QGraphicsProxyWidget, QGraphicsRectItem,
    QGraphicsScene, QGraphicsView, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
    QMessageBox, QProgressDialog, QPushButton, QScrollArea, QSizePolicy, QStackedWidget, QToolButton, QVBoxLayout, QWidget,
)

import fonts
import icons
import certstore
import osutil
from render import PageItem, PageRenderer
import printing
import printui
import sigui
import signing
import stamp
import theme
import tokens
import verify
import editdialogs
import appearance
import appearancedlg
from docactions import DocActionsMixin
from editor import MODES, EditorMixin, FindBar
from inlinetext import InlineTextMixin
from workdoc import NeedsPassword, WorkDoc

from version import APP_AUTHOR, APP_NAME, APP_VERSION

GAP = 16
MIN_BOX_PX = 24
ZOOM_PRESETS = [50, 75, 100, 125, 150, 200, 300, 400]
MAX_RECENT = 8


def T():
    return theme.tokens()


# ───────────────────────────── canvas items ─────────────────────────────

class PlacementItem(QGraphicsRectItem):
    """A signature field on a page: drag to move, corner handle to resize, × to delete."""
    HANDLE = 9
    MIN_W, MIN_H = 60, 26

    def __init__(self, w, h, parent, win):
        super().__init__(0, 0, w, h, parent)
        self.win = win
        self.setFlags(QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemIsSelectable
                      | QGraphicsItem.ItemSendsGeometryChanges)
        self.setAcceptHoverEvents(True)
        self.setCursor(Qt.SizeAllCursor)
        self.setZValue(10)
        self._resizing = False

    def boundingRect(self):
        m = self.HANDLE + 2
        return self.rect().adjusted(-m, -m, m, m)

    def _handle_rect(self):
        r, h = self.rect(), self.HANDLE
        return QRectF(r.right() - h / 2, r.bottom() - h / 2, h, h)

    def _close_center(self):
        return self.rect().topRight()

    def _on_close(self, pos):
        c = self._close_center()
        return self.isSelected() and (pos - c).manhattanLength() <= self.HANDLE + 2

    def paint(self, p, option, widget=None):
        t = T()
        accent = QColor(t["accent"])
        fill = QColor(accent)
        fill.setAlpha(34 if self.isSelected() else 22)
        r = self.rect()
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(fill)
        pen = QPen(accent, 1.6, Qt.SolidLine if self.isSelected() else Qt.DashLine)
        p.setPen(pen)
        p.drawRoundedRect(r, 3, 3)
        if r.width() > 70 and r.height() > 22:
            p.setPen(accent)
            f = QFont()
            f.setPixelSize(11)
            f.setWeight(QFont.DemiBold)
            p.setFont(f)
            p.drawPixmap(QRectF(r.left() + 6, r.top() + 5, 14, 14), icons.pixmap("pen", t["accent"], 14),
                         QRectF(0, 0, 28, 28))
            p.drawText(QRectF(r.left() + 24, r.top() + 4, r.width() - 30, 16), Qt.AlignLeft | Qt.AlignVCenter,
                       "Signature")
        if self.isSelected():
            p.setPen(QPen(QColor("#FFFFFF"), 1.5))
            p.setBrush(accent)
            p.drawRect(self._handle_rect())
            c = self._close_center()
            p.drawEllipse(c, self.HANDLE, self.HANDLE)
            p.setPen(QPen(QColor("#FFFFFF"), 1.8, Qt.SolidLine, Qt.RoundCap))
            d = 3.4
            p.drawLine(QPointF(c.x() - d, c.y() - d), QPointF(c.x() + d, c.y() + d))
            p.drawLine(QPointF(c.x() + d, c.y() - d), QPointF(c.x() - d, c.y() + d))

    def hoverMoveEvent(self, e):
        if self._on_close(e.pos()):
            self.setCursor(Qt.PointingHandCursor)
        elif self._handle_rect().adjusted(-3, -3, 3, 3).contains(e.pos()):
            self.setCursor(Qt.SizeFDiagCursor)
        else:
            self.setCursor(Qt.SizeAllCursor)
        super().hoverMoveEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self._on_close(e.pos()):
            self.win.remove_items([self])
            return
        if e.button() == Qt.LeftButton and self._handle_rect().adjusted(-3, -3, 3, 3).contains(e.pos()):
            self._resizing = True
            self.setSelected(True)
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._resizing:
            pr = self.parentItem().rect()
            w = min(max(e.pos().x(), self.MIN_W), pr.width() - self.pos().x())
            h = min(max(e.pos().y(), self.MIN_H), pr.height() - self.pos().y())
            self.prepareGeometryChange()
            self.setRect(0, 0, w, h)
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self._resizing = False
        super().mouseReleaseEvent(e)
        self.win.placements_changed()

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionChange and self.parentItem():
            pr = self.parentItem().rect()
            r = self.rect()
            return QPointF(min(max(value.x(), 0), pr.width() - r.width()),
                           min(max(value.y(), 0), pr.height() - r.height()))
        if change == QGraphicsItem.ItemSelectedHasChanged:
            self.win.selection_changed()
        return super().itemChange(change, value)


class PdfView(QGraphicsView):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setScene(QGraphicsScene(self))
        self.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.setFrameShape(QFrame.NoFrame)
        self._start = self._rubber = self._page_for_drag = None
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        if sys.platform != "darwin":
            # Two-finger pinch on touch screens. Not on macOS: there Qt's pinch recogniser would swallow the
            # trackpad's own pinch and smart-zoom events, which are handled directly in viewportEvent.
            self.viewport().grabGesture(Qt.PinchGesture)
            self.viewport().setAttribute(Qt.WA_AcceptTouchEvents, True)
            # One-finger drag scrolls on touch screens. Not on macOS: there Qt's gesture recogniser holds back the
            # first trackpad scroll while it decides what the gesture is, which showed up as a jerk.
            QScroller.grabGesture(self.viewport(), QScroller.TouchGesture)
        self.verticalScrollBar().valueChanged.connect(self.win.on_scroll)

    def page_item_at(self, pos):
        for it in self.scene().items(pos):
            if isinstance(it, PageItem) and it in self.win.page_items:
                return it
        return None

    def mousePressEvent(self, e):
        if self.win.tool_mouse("press", e):
            return
        if e.button() == Qt.LeftButton and self.win.sign_mode:
            sp = self.mapToScene(e.position().toPoint())
            hit = self.scene().itemAt(sp, self.transform())
            page = self.page_item_at(sp)
            if page is not None and not isinstance(hit, PlacementItem):
                self.scene().clearSelection()
                self._page_for_drag = page
                self._start = page.mapFromScene(sp)
                self._rubber = QGraphicsRectItem(parent=page)
                c = QColor(T()["accent"])
                self._rubber.setPen(QPen(c, 1.5, Qt.DashLine))
                c.setAlpha(25)
                self._rubber.setBrush(c)
                return
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):
        if not self.win.tool_mouse("double", e):
            super().mouseDoubleClickEvent(e)

    def contextMenuEvent(self, e):
        if not self.win.show_context_menu(e):
            super().contextMenuEvent(e)

    def mouseMoveEvent(self, e):
        if self.win.tool_mouse("move", e):
            return
        if self._rubber is not None:
            cur = self._page_for_drag.mapFromScene(self.mapToScene(e.position().toPoint()))
            self._rubber.setRect(QRectF(self._start, cur).normalized()
                                 .intersected(self._page_for_drag.rect()))
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self.win.tool_mouse("release", e):
            return
        if self._rubber is not None:
            r = self._rubber.rect()
            self.scene().removeItem(self._rubber)
            self._rubber = None
            if r.width() < MIN_BOX_PX or r.height() < MIN_BOX_PX:
                # a click instead of a drag: drop a default-size field centred on the click
                w, h = 200 * self.win.zoom, 70 * self.win.zoom
                pr = self._page_for_drag.rect()
                x = min(max(self._start.x() - w / 2, 0), pr.width() - w)
                y = min(max(self._start.y() - h / 2, 0), pr.height() - h)
                r = QRectF(x, y, w, h)
            self.win.add_placement(self._page_for_drag, r)
            self._page_for_drag = None
            return
        super().mouseReleaseEvent(e)

    def wheelEvent(self, e):
        if e.modifiers() & (Qt.ControlModifier | Qt.MetaModifier):
            # smooth: one wheel notch (120) is about 20 %; a precision touchpad pinch on Windows arrives here
            # as Ctrl+wheel with small steps
            self.win.zoom_at(self.win.zoom * 1.0015 ** e.angleDelta().y(), e.position())
            e.accept()
        else:
            super().wheelEvent(e)

    def viewportEvent(self, e):
        t = e.type()
        if t == QEvent.NativeGesture:                  # macOS trackpad: pinch, smart zoom (two-finger double tap)
            gt = e.gestureType()
            if gt == Qt.ZoomNativeGesture:
                self.win.zoom_at(self.win.zoom * (1 + e.value()), e.position())
                return True
            if gt == Qt.SmartZoomNativeGesture:
                self.win.smart_zoom(e.position())
                return True
        elif t == QEvent.Gesture:                      # touch screens: two-finger pinch
            g = e.gesture(Qt.PinchGesture)
            if g is not None:
                if g.changeFlags() & QPinchGesture.ScaleFactorChanged:
                    pos = self.viewport().mapFromGlobal(g.hotSpot().toPoint())
                    self.win.zoom_at(self.win.zoom * g.scaleFactor(), QPointF(pos))
                e.accept()
                return True
        return super().viewportEvent(e)

    def keyPressEvent(self, e):
        if self.win._inline is not None:                 # typing in a text editor on the page
            return super().keyPressEvent(e)
        if self.win.view_key(e):
            return
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.win.remove_items([i for i in self.scene().selectedItems() if isinstance(i, PlacementItem)])
        elif e.key() == Qt.Key_Escape:
            self.win.set_tool("select")
        else:
            super().keyPressEvent(e)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.win.on_view_resized()


# ───────────────────────────── small widgets ─────────────────────────────

def label(text="", name=None, wrap=False):
    lb = QLabel(text)
    if name:
        lb.setObjectName(name)
    lb.setWordWrap(wrap)
    return lb


def hbox(*widgets, spacing=8, margins=(0, 0, 0, 0)):
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(*margins)
    lay.setSpacing(spacing)
    for x in widgets:
        if x == "stretch":
            lay.addStretch(1)
        elif isinstance(x, int):
            lay.addSpacing(x)
        else:
            lay.addWidget(x)
    return w


def set_prop(w, name, value):
    w.setProperty(name, value)
    w.style().unpolish(w)
    w.style().polish(w)


class Card(QFrame):
    def __init__(self, step=None, title=None):
        super().__init__()
        self.setObjectName("Card")
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(14, 14, 14, 14)
        self.lay.setSpacing(10)
        if title:
            row = QHBoxLayout()
            row.setSpacing(8)
            if step:
                b = label(str(step), "StepBadge")
                b.setAlignment(Qt.AlignCenter)
                row.addWidget(b)
            row.addWidget(label(title, "SectionTitle"))
            row.addStretch(1)
            self.header = row
            self.lay.addLayout(row)

    def add(self, w):
        self.lay.addWidget(w)
        return w


class PinDialog(QDialog):
    def __init__(self, parent, ident):
        super().__init__(parent)
        t = T()
        self.setWindowTitle("Token PIN")
        self.setModal(True)
        self.setFixedWidth(400)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 24, 24, 20)
        lay.setSpacing(12)
        ic = QLabel()
        ic.setPixmap(icons.pixmap("lock", t["accent"], 30))
        ic.setFixedSize(52, 52)
        ic.setAlignment(Qt.AlignCenter)
        ic.setStyleSheet(f"background:{t['accent_soft']}; border-radius:26px;")
        lay.addWidget(ic, alignment=Qt.AlignHCenter)
        title = label("Enter your token PIN", "PanelTitle")
        title.setAlignment(Qt.AlignCenter)
        lay.addWidget(title)
        sub = label(f"{stamp.signer_name(ident.cert)}  ·  {ident.token_label}", "Muted")
        sub.setAlignment(Qt.AlignCenter)
        sub.setWordWrap(True)
        lay.addWidget(sub)
        self.pin = QLineEdit()
        self.pin.setEchoMode(QLineEdit.Password)
        self.pin.setPlaceholderText("PIN")
        self.pin.setMinimumHeight(36)
        lay.addSpacing(4)
        lay.addWidget(self.pin)
        warn = label("Several wrong attempts in a row will lock the token.", "Small", wrap=True)
        lay.addWidget(warn)
        lay.addSpacing(6)
        cancel = QPushButton("Cancel")
        ok = QPushButton("Sign")
        ok.setObjectName("Primary")
        ok.setDefault(True)
        cancel.clicked.connect(self.reject)
        ok.clicked.connect(self.accept)
        self.pin.textChanged.connect(lambda s: ok.setEnabled(bool(s)))
        ok.setEnabled(False)
        lay.addWidget(hbox("stretch", cancel, ok))


class _Bridge(QObject):
    identities = Signal(list, list)     # identities, warnings — from the worker thread
    signed = Signal(str, str)           # destination path, signer name
    failed = Signal(str)
    confirm_damage = Signal(str, str, str, list)    # temp copy, destination, signer name, signers it would invalidate
    validated = Signal(str, object)     # pdf path, verify.DocInfo
    ocr_progress = Signal(int, int)     # pages done, total
    ocr_done = Signal(object, str)      # {page: (words, dpi)}, error message


# ───────────────────────────── main window ─────────────────────────────

class MainWindow(InlineTextMixin, EditorMixin, DocActionsMixin, QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1360, 880)
        self.setMinimumSize(980, 640)
        self.doc = self.path = None
        self.zoom = 1.0
        self.zoom_built = 1.0
        self.fit_mode = "width"
        self.sign_mode = False
        self.page_items = []
        self._page_tops = []
        self._loaded = set()
        self.pending = {}
        self.identities = []
        self.current_page = 0
        self._thumb_gen = 0
        self.render_gen = 0
        self.renderer = PageRenderer()
        self.renderer.rendered.connect(self._on_rendered)
        self._zoom_anchor = None
        self._zoom_timer = QTimer(self, singleShot=True, interval=180)
        self._zoom_timer.timeout.connect(self._commit_zoom)
        self._icon_targets = []
        self._signing = False
        self._refreshing = self._refresh_again = False

        self._bridge = _Bridge()
        self._bridge.identities.connect(self._identities_ready)
        self._bridge.signed.connect(self._signed)
        self._bridge.failed.connect(self._sign_failed)
        self._bridge.confirm_damage.connect(self._confirm_damage)
        self._bridge.validated.connect(self._validated)
        self.sig_infos = []
        self.doc_info = verify.DocInfo()
        self.chosen_fields = set()          # names of prepared (empty) fields the user will sign
        self._just_signed = None

        self._thumb_done = set()
        self._untitled = None
        self._interactive = (PlacementItem, sigui.SignatureOverlay, sigui.EmptyFieldOverlay, QGraphicsProxyWidget)
        self._placement_type = PlacementItem
        self.init_editor()
        self._preview_timer = QTimer(self, singleShot=True, interval=250)
        self._preview_timer.timeout.connect(self.update_preview)
        self._build_ui()
        self.name_controls()
        QTimer.singleShot(0, lambda: self.centralWidget().setFocus())     # no focus ring on the first button at launch
        self._build_menus()
        self.apply_theme()
        try:
            QApplication.styleHints().colorSchemeChanged.connect(lambda *_: self.apply_theme())
        except Exception:
            pass

        self._readers = tokens.connected_readers()
        self.refresh_identities(manual=False)
        self._watcher = QTimer(self)
        self._watcher.timeout.connect(self._watch_tokens)
        self._watcher.start(2000)
        self.setAcceptDrops(True)
        self.update_state()

    # ---------- building ----------
    def _tool(self, icon_name, tip, slot=None, checkable=False, text=None):
        b = QToolButton()
        b.setToolTip(tip)
        b.setCheckable(checkable)
        b.setIconSize(QSize(20, 20))
        b.setCursor(Qt.PointingHandCursor)
        if not text:
            b.setMinimumSize(34, 34)
        if text:
            b.setText(text)
            b.setObjectName("TextTool")
            b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        if slot:
            b.clicked.connect(slot)
        self._icon_targets.append((b, icon_name, "icon"))
        return b

    def _button(self, text, icon_name=None, primary=False, slot=None):
        b = QPushButton(text)
        b.setCursor(Qt.PointingHandCursor)
        if primary:
            b.setObjectName("Primary")
        if icon_name:
            b.setIconSize(QSize(16, 16))
            self._icon_targets.append((b, icon_name, "white" if primary else "icon"))
        if slot:
            b.clicked.connect(slot)
        return b

    def _build_ui(self):
        central = QWidget()
        central.setObjectName("Central")
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_header())
        self.toolbar_box = self.build_toolbars()
        root.addWidget(self.toolbar_box)
        self.set_mode("comment", open_panel=False)
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(self._build_rail())
        body.addWidget(self._build_left())
        body.addWidget(self._build_center(), 1)
        body.addWidget(self._build_right())
        self.left.hide()                        # the side panels open from the icon rail
        self.right.hide()
        self._sync_rail()
        root.addLayout(body, 1)
        self.setCentralWidget(central)
        self.statusBar().setSizeGripEnabled(False)
        self.statusBar().addPermanentWidget(self.nav_bar)

    def _build_header(self):
        h = QWidget()
        h.setObjectName("Header")
        h.setFixedHeight(54)
        lay = QHBoxLayout(h)
        lay.setContentsMargins(16, 0, 12, 0)
        lay.setSpacing(10)
        self.logo = QLabel()
        self.logo.setPixmap(icons.logo(28))
        lay.addWidget(self.logo)
        lay.addWidget(label(APP_NAME, "AppTitle"))
        div = QFrame()
        div.setObjectName("Divider")
        div.setFixedHeight(22)
        lay.addSpacing(4)
        lay.addWidget(div)
        lay.addSpacing(4)
        self.doc_title = label("No document open", "DocTitle")
        lay.addWidget(self.doc_title)
        lay.addStretch(1)
        self.mode_tabs = {}
        tabs = QWidget()
        tl = QHBoxLayout(tabs)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(2)
        for key, text in MODES:
            b = QToolButton()
            b.setObjectName("ModeTab")
            b.setText(text)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(f"{text}: show the {text.lower()} tools")
            b.clicked.connect(lambda _=False, k=key: self.set_mode(k))
            self.mode_tabs[key] = b
            tl.addWidget(b)
        self.mode_bar = tabs
        lay.addWidget(tabs)
        lay.addStretch(1)
        lay.addWidget(self._button("Open", "open", slot=self.open_dialog))
        self.header_print = self._button("Print", "print", slot=self.print_dialog)
        lay.addWidget(self.header_print)
        self.header_sign = self._button("Sign document", "pen", primary=True, slot=self.sign)
        lay.addWidget(self.header_sign)
        return h

    def _build_rail(self):
        """The slim icon bar on the left: the side panels and Find."""
        self.rail = QWidget()
        self.rail.setObjectName("Rail")
        self.rail.setFixedWidth(84)
        lay = QVBoxLayout(self.rail)
        lay.setContentsMargins(8, 10, 8, 10)
        lay.setSpacing(4)

        def rb(icon, tip, slot, checkable=False, name="RailBtn", text=""):
            b = QToolButton()
            b.setObjectName(name)
            b.setToolTip(tip)
            b.setText(text)
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            b.setCheckable(checkable)
            b.setFixedSize(72, 56)
            b.setIconSize(QSize(22, 22))
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(slot)
            self._icon_targets.append((b, icon, "white" if name == "RailSign" else "icon"))
            lay.addWidget(b, 0, Qt.AlignHCenter)
            return b

        def sep():
            f = QFrame()
            f.setObjectName("RailSep")
            f.setFixedHeight(1)
            lay.addSpacing(4)
            lay.addWidget(f)
            lay.addSpacing(4)

        names = ("Pages: thumbnails of every page", "Bookmarks", "Comments and markup", "Signatures in this document")
        labels = ("Pages", "Bookmarks", "Comments", "Signatures")
        self.rail_tabs = [rb(icon, tip, lambda _=False, i=i: self._rail_tab(i), True, text=labels[i])
                          for i, (icon, tip) in enumerate(zip(("organize", "bookmark", "comment", "sigcheck"), names))]
        sep()
        self.rail_find = rb("search", "Find in the document (\u2318F)", self.show_find, text="Find")
        lay.addStretch(1)
        self.rail_doc_buttons = self.rail_tabs + [self.rail_find]
        return self.rail

    def _rail_tab(self, i):
        if self.left.isVisible() and self.left_stack.currentIndex() == i:
            self.btn_thumbs.setChecked(False)
        else:
            self.show_left_tab(i)
        self._sync_rail()

    def _sync_rail(self):
        if not hasattr(self, "rail_tabs") or not hasattr(self, "left_stack"):
            return
        shown = self.left.isVisible()
        for i, b in enumerate(self.rail_tabs):
            b.setChecked(shown and self.left_stack.currentIndex() == i)

    def _build_left(self):
        self.left = QWidget()
        self.left.setObjectName("LeftPanel")
        self.left.setFixedWidth(272)
        lay = QVBoxLayout(self.left)
        lay.setContentsMargins(10, 12, 10, 10)
        lay.setSpacing(10)
        seg = QFrame()
        seg.setObjectName("SegBar")
        sl = QHBoxLayout(seg)
        sl.setContentsMargins(3, 3, 3, 3)
        sl.setSpacing(2)
        self.seg_buttons = []
        for i, (name, icon) in enumerate((("Pages", "organize"), ("Bookmarks", "bookmark"),
                                          ("Comments", "comment"), ("Signatures", "shield"))):
            b = QToolButton()
            b.setObjectName("SegIcon")
            b.setCheckable(True)
            b.setToolTip(name)
            b.setIconSize(QSize(18, 18))
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, i=i: self.show_left_tab(i))
            self._icon_targets.append((b, icon, "icon"))
            sl.addWidget(b, 1)
            self.seg_buttons.append(b)
        self.seg_pages, self.seg_marks, self.seg_comments, self.seg_sigs = self.seg_buttons
        self.seg_pages.setChecked(True)
        seg.hide()                              # the rail on the left already switches between these lists
        lay.addWidget(seg)
        self.left_title = label("PAGES", "PanelHeading")
        lay.addWidget(self.left_title)
        self.left_stack = QStackedWidget()

        self.thumbs = QListWidget()
        self.thumbs.setObjectName("Thumbs")
        self.thumbs.setViewMode(QListWidget.IconMode)
        self.thumbs.setFlow(QListWidget.TopToBottom)
        self.thumbs.setWrapping(False)
        self.thumbs.setMovement(QListWidget.Static)
        self.thumbs.setResizeMode(QListWidget.Adjust)
        self.thumbs.setIconSize(QSize(150, 190))
        self.thumbs.setSpacing(4)
        self.thumbs.setUniformItemSizes(True)
        self.thumbs.setSelectionMode(QListWidget.ExtendedSelection)
        self.thumbs.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.thumbs.itemClicked.connect(lambda it: self.go_to_page(self.thumbs.row(it)))
        self.thumbs.setContextMenuPolicy(Qt.CustomContextMenu)
        self.thumbs.customContextMenuRequested.connect(self.thumbs_menu)
        self.left_stack.addWidget(self.thumbs)
        self.left_stack.addWidget(self.build_bookmarks_panel())
        self.left_stack.addWidget(self.build_comments_panel())

        sigs = QWidget()
        sv = QVBoxLayout(sigs)
        sv.setContentsMargins(0, 0, 0, 0)
        sv.setSpacing(8)
        self.validate_btn = self._button("Validate all", "refresh", slot=self.validate_signatures)
        self.validate_btn.setObjectName("Link")
        sv.addWidget(self.validate_btn)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        holder = QWidget()
        self.sig_list = QVBoxLayout(holder)
        self.sig_list.setContentsMargins(0, 0, 0, 0)
        self.sig_list.setSpacing(8)
        self.sig_list.addStretch(1)
        scroll.setWidget(holder)
        sv.addWidget(scroll, 1)
        self.left_stack.addWidget(sigs)
        lay.addWidget(self.left_stack, 1)
        return self.left

    def show_left_tab(self, i):
        self.left_stack.setCurrentIndex(i)
        for n, b in enumerate(self.seg_buttons):
            b.setChecked(n == i)
        self.left_title.setText(("PAGES", "BOOKMARKS", "COMMENTS", "SIGNATURES")[i])
        if not self.left.isVisible():
            self.btn_thumbs.setChecked(True)
        self._sync_rail()

    def _build_center(self):
        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_welcome())
        docw = QWidget()
        docw.setObjectName("Canvas")
        v = QVBoxLayout(docw)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.banner = QFrame()
        self.banner.setObjectName("Banner")
        bl = QHBoxLayout(self.banner)
        bl.setContentsMargins(16, 9, 10, 9)
        bl.setSpacing(10)
        self.banner_icon = QLabel()
        self.banner_text = label("", wrap=True)
        self.banner_text.setTextFormat(Qt.RichText)
        self.banner_action = QPushButton()
        self.banner_action.setCursor(Qt.PointingHandCursor)
        self.banner_action.setAccessibleName("Message action")
        self.banner_action.clicked.connect(lambda: self._banner_slot and self._banner_slot())
        self._banner_slot = None
        self.banner_close = self._tool("close", "Dismiss", lambda: self.banner.hide())
        bl.addWidget(self.banner_icon)
        bl.addWidget(self.banner_text, 1)
        bl.addWidget(self.banner_action)
        bl.addWidget(self.banner_close)
        self.banner.hide()
        v.addWidget(self.banner)
        self.find_bar = FindBar()
        self.find_bar.hide()
        self.find_bar.changed.connect(self.start_find)
        self.find_bar.step.connect(self.find_step)
        self.find_bar.closed.connect(self.hide_find)
        v.addWidget(self.find_bar)
        self.view = PdfView(self)
        v.addWidget(self.view, 1)
        self.stack.addWidget(docw)
        return self.stack

    def _build_welcome(self):
        page = QWidget()
        page.setObjectName("Canvas")
        outer = QVBoxLayout(page)
        outer.addStretch(1)
        card = QFrame()
        card.setObjectName("WelcomeCard")
        card.setFixedWidth(520)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(36, 36, 36, 30)
        lay.setSpacing(12)
        lg = QLabel()
        lg.setPixmap(icons.logo(64))
        lay.addWidget(lg, alignment=Qt.AlignHCenter)
        title = label("Sign PDFs with your digital certificate", "WelcomeTitle")
        title.setAlignment(Qt.AlignCenter)
        title.setWordWrap(True)
        lay.addWidget(title)
        sub = label(f"Works with any USB token (ProxKey, HyperPKI, ePass, eMudhra…) or {certstore.STORE_NAME} certificate.",
                    "Muted", wrap=True)
        sub.setAlignment(Qt.AlignCenter)
        lay.addWidget(sub)
        lay.addSpacing(6)
        btn = self._button("Open a PDF", "open", primary=True, slot=self.open_dialog)
        btn.setObjectName("Primary")
        btn.setMinimumHeight(40)
        lay.addWidget(btn, alignment=Qt.AlignHCenter)
        drop = label("or drop a PDF anywhere in this window", "DropHint")
        drop.setAlignment(Qt.AlignCenter)
        drop.setMinimumHeight(54)
        lay.addWidget(drop)
        self.recent_title = label("RECENT", "PanelHeading")
        lay.addSpacing(4)
        lay.addWidget(self.recent_title)
        self.recent = QListWidget()
        self.recent.setObjectName("Recent")
        self.recent.setIconSize(QSize(18, 18))
        self.recent.setMaximumHeight(200)
        self.recent.itemClicked.connect(lambda it: self.open_pdf(it.data(Qt.UserRole)))
        lay.addWidget(self.recent)
        outer.addWidget(card, alignment=Qt.AlignHCenter)
        outer.addStretch(2)
        return page

    def _build_right(self):
        self.right = QWidget()
        self.right.setObjectName("RightPanel")
        self.right.setFixedWidth(360)
        outer = QVBoxLayout(self.right)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(12)
        title_row = QHBoxLayout()
        self.panel_icon = QLabel()
        title_row.addWidget(self.panel_icon)
        title_row.addWidget(label("Digital signature", "PanelTitle"))
        title_row.addStretch(1)
        close = self._tool("close", "Close the signing panel", lambda: self.btn_panel.setChecked(False))
        title_row.addWidget(close)
        lay.addLayout(title_row)
        lay.addWidget(label("Place a field, pick your certificate and sign.", "Muted", wrap=True))

        # 1 — fields
        c1 = Card(1, "Place signature")
        c1.add(label("Click or drag on the page where the signature should appear. "
                     "Drag a field to move it; use its corner to resize.", "Small", wrap=True))
        self.add_field_btn = self._button("Place signature field", "plus", slot=lambda: self.set_tool("field"))
        c1.add(self.add_field_btn)
        self.fields_box = QVBoxLayout()
        self.fields_box.setContentsMargins(0, 0, 0, 0)
        self.fields_box.setSpacing(6)
        holder = QWidget()
        holder.setLayout(self.fields_box)
        c1.add(holder)
        lay.addWidget(c1)

        # 2 — certificate
        c2 = Card(2, "Certificate")
        self.cert_chip = label("Searching…", "Chip")
        c2.header.addWidget(self.cert_chip)
        self.combo = QComboBox()
        self.combo.setMinimumHeight(34)
        self.combo.setPlaceholderText("Looking for your token…")      # shown only while the list is empty
        self.combo.model().rowsInserted.connect(lambda *_: (self.combo.setPlaceholderText(""),
                                                            self.combo.currentIndex() < 0 and self.combo.setCurrentIndex(0)))
        self.combo.model().rowsRemoved.connect(
            lambda *_: self.combo.count() == 0 and self.combo.setPlaceholderText("Looking for your token…"))
        self.combo.currentIndexChanged.connect(self._cert_changed)
        c2.add(self.combo)
        self.cert_details = label("", "Small", wrap=True)
        self.cert_details.setTextFormat(Qt.RichText)
        c2.add(self.cert_details)
        refresh = self._button("Refresh", "refresh", slot=lambda: self.refresh_identities(manual=True))
        refresh.setObjectName("Link")
        driver = self._button("Add token driver…", "plug", slot=self.add_driver)
        driver.setObjectName("Link")
        self.view_cert_btn = self._button("View certificate", "certificate", slot=self.view_my_certificate)
        self.view_cert_btn.setObjectName("Link")
        c2.add(hbox(self.view_cert_btn, "stretch"))
        c2.add(hbox(refresh, 14, driver, "stretch"))
        lay.addWidget(c2)

        # 3 — details
        c3 = Card(3, "Details (optional)")
        self.reason = QLineEdit()
        self.reason.setPlaceholderText("Reason, e.g. I approve this document")
        self.location = QLineEdit()
        self.location.setPlaceholderText("Location, e.g. Mumbai")
        self.contact = QLineEdit()
        self.contact.setPlaceholderText("Contact (email or phone)")
        s = QSettings()
        self.reason.setText(s.value("reason", ""))
        self.location.setText(s.value("location", ""))
        self.contact.setText(s.value("contact", ""))
        for w in (self.reason, self.location, self.contact):
            w.setMinimumHeight(32)
            w.textChanged.connect(lambda *_: self._preview_timer.start())
            c3.add(w)
        self.lock_box = QCheckBox("Lock document after signing")
        self.lock_box.setToolTip("No further changes or signatures will be allowed once you have signed.\n"
                                 "Leave this off if others still have to sign.")
        c3.add(self.lock_box)
        c3.add(label("Turn this on only if you are the last person to sign. Existing signatures "
                     "always stay valid.", "Small", wrap=True))
        lay.addWidget(c3)

        # 4 - the look of the visible signature
        c4 = Card(4, "Look of the signature")
        self.preview = QLabel()
        self.preview.setObjectName("Preview")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setFixedHeight(112)
        c4.add(self.preview)
        self.style_box = QComboBox()
        self.style_box.setMinimumHeight(34)
        self.style_box.activated.connect(self._pick_appearance)
        customize = QPushButton("Customize appearance…")
        customize.setToolTip("Style, name, font, picture and details of the visible signature")
        customize.clicked.connect(self.customize_appearance)
        c4.add(self.style_box)
        c4.add(customize)
        lay.addWidget(c4)
        self._fill_style_box()
        lay.addStretch(1)
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)

        footer = QWidget()
        footer.setObjectName("PanelFooter")
        fl = QVBoxLayout(footer)
        fl.setContentsMargins(16, 12, 16, 14)
        fl.setSpacing(6)
        self.sign_btn = self._button("Sign document", "pen", primary=True, slot=self.sign)
        self.sign_btn.setObjectName("Primary")
        self.sign_btn.setMinimumHeight(42)
        fl.addWidget(self.sign_btn)
        self.sign_hint = label("", "Small", wrap=True)
        self.sign_hint.setAlignment(Qt.AlignCenter)
        fl.addWidget(self.sign_hint)
        outer.addWidget(footer)
        return self.right

    def _build_menus(self):
        self.build_menus()

    # ---------- theme ----------
    def name_controls(self):
        """Give every control a name a screen reader can say (icon-only buttons use their tooltip)."""
        from PySide6.QtWidgets import QAbstractButton
        for w in self.findChildren(QWidget):
            if w.accessibleName():
                continue
            if isinstance(w, QAbstractButton):
                name = (w.text() or w.toolTip() or "").replace("&", "").strip()
            elif isinstance(w, QComboBox):
                name = w.toolTip() or w.placeholderText() or ""
            elif isinstance(w, QLineEdit):
                name = w.toolTip() or w.placeholderText() or ""
            else:
                continue
            if name:
                w.setAccessibleName(name)

    def apply_theme(self):
        t = T()
        app = QApplication.instance()
        app.setPalette(theme.palette(t))
        app.setStyleSheet(theme.stylesheet(t))
        for w, name, kind in self._icon_targets:
            color = "#FFFFFF" if kind == "white" else t["icon"]
            w.setIcon(icons.icon(name, color, on_color=t["accent"] if kind != "white" else "#FFFFFF",
                                 disabled_color=t["icon_muted"] if kind != "white" else t["disabled_fg"],
                                 size=20 if isinstance(w, QToolButton) else 16))
        self.panel_icon.setPixmap(icons.pixmap("shield", t["accent"], 22))
        self.view.setBackgroundBrush(QBrush(QColor(t["canvas"])))
        self._rebuild_recent()
        self._update_banner_icon()
        self.find_bar.restyle()
        self._refresh_style_controls()
        self._refresh_cert_ui()
        if self.doc:
            self.rebuild()
        self.update_preview()

    # ---------- certificates ----------
    def _extra_libs(self):
        return [p for p in (QSettings().value("pkcs11_libs") or []) if p]

    def add_driver(self):
        p, _ = QFileDialog.getOpenFileName(
            self, "Choose the token's PKCS#11 driver (.dylib)", "/usr/local/lib", "PKCS#11 library (*.dylib *.so)")
        if p:
            QSettings().setValue("pkcs11_libs", list(dict.fromkeys(self._extra_libs() + [p])))
            self.refresh_identities(manual=True)

    def refresh_identities(self, manual=True):
        """Re-read certificates from all tokens and the system store in a background thread."""
        if self._refreshing:
            self._refresh_again = True
            return
        self._refreshing, self._refresh_again = True, False
        self._set_chip("busy", "Searching…")
        extra = self._extra_libs()

        def work():
            try:
                token_ids, warnings = tokens.list_identities_isolated(extra)
            except Exception as ex:
                token_ids, warnings = [], [str(ex)]
            try:
                kc_ids = certstore.list_identities()
            except Exception as ex:
                kc_ids = []
                warnings.append(f"{certstore.STORE_NAME}: {ex}")
            seen = {i.cert.sha256 for i in token_ids}
            self._bridge.identities.emit(token_ids + [i for i in kc_ids if i.cert.sha256 not in seen],
                                         warnings if manual else [])

        threading.Thread(target=work, daemon=True).start()

    def _identities_ready(self, identities, warnings):
        current = self.selected_identity()
        current = current.cert.sha256 if current else QSettings().value("last_cert")
        self.identities = identities
        self.combo.blockSignals(True)
        self.combo.clear()
        for i in identities:
            self.combo.addItem(f"{stamp.signer_name(i.cert)}  ·  {self._source(i)}")
        if not identities:
            self.combo.addItem("No certificate found")
        for n, i in enumerate(identities):
            if i.cert.sha256 == current:
                self.combo.setCurrentIndex(n)
        self.combo.blockSignals(False)
        self._refreshing = False
        self._refresh_cert_ui()
        self.update_preview()
        self.update_state()
        if warnings:
            QMessageBox.warning(self, "Certificates", "\n".join(warnings))
        if self._refresh_again:
            self.refresh_identities(manual=False)

    @staticmethod
    def _source(i):
        return i.token_label if isinstance(i, tokens.TokenIdentity) else certstore.STORE_NAME

    def selected_identity(self):
        idx = self.combo.currentIndex()
        return self.identities[idx] if 0 <= idx < len(self.identities) else None

    def _cert_changed(self, *_):
        i = self.selected_identity()
        if i:
            QSettings().setValue("last_cert", i.cert.sha256)
        self._refresh_cert_ui()
        self.update_preview()

    def view_my_certificate(self):
        i = self.selected_identity()
        if i:
            sigui.CertificateDialog(self, [i.cert] + certstore.chain_for(i.cert.dump())).exec()

    def _set_chip(self, kind, text):
        self.cert_chip.setText(text)
        set_prop(self.cert_chip, "kind", kind)

    def _refresh_cert_ui(self):
        if not hasattr(self, "cert_details"):
            return
        i = self.selected_identity()
        if self._refreshing and not self.identities:
            self._set_chip("busy", "Searching…")
            self.cert_details.setText("Looking for connected tokens…")
            return
        self.view_cert_btn.setVisible(i is not None)
        if not i:
            self._set_chip("none", "Not found")
            self.cert_details.setText("Plug in your USB token. It will appear here automatically.")
            return
        self._set_chip("ok", "Token connected" if isinstance(i, tokens.TokenIdentity) else certstore.STORE_NAME)
        c = i.cert
        valid_to = c.not_valid_after.astimezone().strftime("%d %b %Y")
        expired = c.not_valid_after < datetime.now(c.not_valid_after.tzinfo)
        issuer = c.issuer.native.get("common_name", "")
        muted = T()["muted"]
        rows = [("Issued by", issuer), ("Valid until", valid_to + (" (expired)" if expired else "")),
                ("Source", self._source(i))]
        self.cert_details.setText("<table cellspacing=0 cellpadding=2>" + "".join(
            f"<tr><td style='color:{muted}; padding-right:10px'>{k}</td><td>{v}</td></tr>" for k, v in rows)
            + "</table>")

    def _watch_tokens(self):
        """Refresh automatically when a token (any brand) is plugged in or removed."""
        readers = tokens.connected_readers()
        if readers != self._readers:
            self._readers = readers
            QTimer.singleShot(800, lambda: self.refresh_identities(manual=False))

    def _fill_style_box(self):
        data = appearance.load()
        cur = data["current"]
        self.style_box.clear()
        for pr in appearance.all_presets(data):
            self.style_box.addItem(pr["name"], pr["id"])
        i = self.style_box.findData(cur["id"])
        if i < 0 or any(pr["id"] == cur["id"] and appearance.normalized(pr) != appearance.normalized(cur)
                        for pr in appearance.all_presets(data)):
            self.style_box.insertItem(0, "Custom", "custom")
            i = 0
        self.style_box.setCurrentIndex(i)

    def _pick_appearance(self, *_):
        pid = self.style_box.currentData()
        for pr in appearance.all_presets():
            if pr["id"] == pid:
                keep = appearance.current_profile()
                if not pr.get("image") and keep.get("image"):
                    pr = dict(pr, image=keep["image"])
                appearance.set_current(pr)
        self.update_preview()

    def _appearance_info(self, with_cert=True):
        prof = appearance.current_profile()
        i = self.selected_identity() if with_cert else None
        kw = dict(reason=self.reason.text(), location=self.location.text(), contact=self.contact.text())
        if i:
            return stamp.cert_info(i.cert, display_name=prof["display_name"], **kw)
        return stamp.sample_info(prof["display_name"] or "Your Name", **kw)

    def customize_appearance(self):
        dlg = appearancedlg.AppearanceDialog(self, appearance.current_profile(), self._appearance_info())
        if dlg.exec() == QDialog.Accepted and dlg.result_profile:
            appearance.set_current(dlg.result_profile)
            self._fill_style_box()
            self.update_preview()

    def update_preview(self):
        if not hasattr(self, "preview"):
            return
        w, h = 285, 95
        data = stamp.render_profile(w, h, appearance.current_profile(), self._appearance_info())
        d = pymupdf.open("pdf", data)
        dpr = self.devicePixelRatioF()
        pix = d[0].get_pixmap(matrix=pymupdf.Matrix(dpr, dpr), alpha=False)
        img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
        pm = QPixmap.fromImage(img)
        pm.setDevicePixelRatio(dpr)
        self.preview.setPixmap(pm)

    # ---------- document ----------
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        for u in e.mimeData().urls():
            if u.toLocalFile().lower().endswith(".pdf"):
                self.open_pdf(u.toLocalFile())
                break

    def open_dialog(self):
        start = os.path.dirname(self.path) if self.path else os.path.expanduser("~/Documents")
        p, _ = QFileDialog.getOpenFileName(self, "Open PDF", start, "PDF documents (*.pdf)")
        if p:
            self.open_pdf(p)

    def open_pdf(self, path, banner=True, confirm=True):
        """Open a PDF into a private working copy. confirm=False skips the unsaved-changes question."""
        if confirm and not self.confirm_discard():
            return
        if self.writer_active():
            if not self.writer_panel.confirm_discard():
                return
            self.hide_writer()
        pw, work = None, None
        while work is None:
            try:
                work = WorkDoc(path, pw)
            except NeedsPassword:
                pw = editdialogs.ask_password(self, os.path.basename(path), retry=pw is not None)
                if pw is None:
                    return
            except Exception as ex:
                QMessageBox.critical(self, "Couldn't open the file", str(ex))
                return
        self._discard_work()
        self.work, self.doc, self.path = work, work.doc, path
        self.renderer.set_document(work.path)
        self.view.resetTransform()
        self._zoom_timer.stop()
        self.pending = {}
        self.page_items = []
        self._sel_items, self._find_items, self._form_items = [], [], []
        self._annot_item = self._rubber = None
        self.selection.clear()
        self.sel_annot = None
        self._texts.clear()
        self._page_links.clear()
        self._page_widgets.clear()
        self._find_hits, self._find_cur = [], -1
        self._warned_signatures = False
        self._untitled = None
        self.find_bar.hide()
        self.current_page = 0
        self.stack.setCurrentIndex(1)
        self._add_recent(path)
        self.banner.hide()
        self.fit_mode = "width"
        QTimer.singleShot(0, self.fit_width)
        self._build_thumbs()
        self.sig_infos = []
        self.doc_info = verify.DocInfo()
        self.chosen_fields = set()
        self.lock_box.setChecked(False)
        self.set_tool("select")
        self._refresh_sig_list()
        self.refresh_side_panels()
        self._update_title()
        QTimer.singleShot(300, self.validate_signatures)    # after the first page is on screen
        self.update_state()

    def _discard_work(self):
        if self.work is not None:
            self.work.close()
            self.work = None

    # ---------- the writer lives inside this window ----------
    def writer_active(self):
        return getattr(self, "writer_panel", None) is not None and self.stack.currentWidget() is self.writer_panel

    def show_writer(self):
        import writer
        if getattr(self, "writer_panel", None) is None:
            self.writer_panel = writer.WriterPanel(self)
            self.stack.addWidget(self.writer_panel)
            self.writer_panel.pdf_created.connect(self._writer_made_pdf)
            self.writer_panel.close_requested.connect(self.close_writer)
        for w in (self.toolbar_box, self.rail, self.nav_bar, self.mode_bar):
            w.hide()
        self.left.hide()
        self.right.hide()
        self.stack.setCurrentWidget(self.writer_panel)
        self.doc_title.setText("New document")
        self.header_sign.setEnabled(False)
        self.writer_panel.edit.setFocus()

    def hide_writer(self):
        for w in (self.toolbar_box, self.rail, self.nav_bar, self.mode_bar):
            w.show()
        self._sync_rail()
        self.stack.setCurrentIndex(1 if self.doc else 0)
        self.doc_title.setText(os.path.basename(self.path) if self.doc and self.path else "No document open")
        self.update_state()

    def close_writer(self):
        if self.writer_active() and self.writer_panel.confirm_discard():
            self.hide_writer()

    def _writer_made_pdf(self, path):
        self.hide_writer()
        self.open_pdf(path, confirm=True)

    def close_document(self):
        if not self.doc or not self.confirm_discard():
            return
        self._discard_work()
        self.doc = self.path = None
        self.renderer.set_document(None)
        self.page_items = []
        self.pending = {}
        self.view.scene().clear()
        self._sel_items, self._find_items, self._form_items = [], [], []
        self._annot_item = self._rubber = None
        self.selection.clear()
        self.sel_annot = None
        self._texts.clear()
        self.find_bar.hide()
        self.thumbs.clear()
        self.sig_infos = []
        self.doc_info = verify.DocInfo()
        self.chosen_fields = set()
        self._refresh_sig_list()
        self.refresh_side_panels()
        self.banner.hide()
        self.stack.setCurrentIndex(0)
        self.doc_title.setText("No document open")
        self.setWindowTitle(APP_NAME)
        self.placements_changed()
        self.update_state()

    # ---------- existing signatures ----------
    def validate_signatures(self):
        """Check every signature in the open PDF in the background."""
        if not self.work:
            return
        path = self.work.path
        self.validate_btn.setText("Validating…")

        version = self.work.version

        def work():
            try:
                infos = verify.analyse_document(path)
            except Exception:
                infos = verify.DocInfo()
            infos.version = version
            self._bridge.validated.emit(path, infos)

        threading.Thread(target=work, daemon=True).start()

    def _validated(self, path, info):
        self.validate_btn.setText("Validate all")
        if not self.work or path != self.work.path:
            return
        self._validated_version = getattr(info, "version", None)
        self.doc_info = info
        self.sig_infos = info.signatures
        self.chosen_fields &= {f.name for f in info.empty_fields}
        self._add_overlays()
        self._refresh_sig_list()
        self.placements_changed()
        just = self._just_signed
        self._just_signed = None
        saved = f"Saved as {os.path.basename(just[0])}. " if just else ""
        finder = (f"Show in {osutil.FILE_MANAGER}", self._reveal_current, "reveal")
        if info.locked:
            kind, text = verify.summary(info.signatures)
            self.show_banner(kind, f"{saved}{text} <b>Locked for signing:</b> {info.locked_by} locked it, so further "
                             "signatures aren't allowed. You can still sign, but that will make their signature "
                             "show as invalid.", *(finder if just else (None,)))
            return
        empty = info.empty_fields
        field_note = ""
        if empty:
            field_note = (f" It has {len(empty)} empty signature field{'s' if len(empty) > 1 else ''} prepared "
                          "for signing — click <b>Sign here</b> on the page to use it.")
        if not info.signatures:
            if just:
                self.show_banner("success", f"<b>Signed by {just[1]}.</b> Saved as {os.path.basename(just[0])}",
                                 *finder)
            elif empty:
                self.show_banner("info", field_note.strip().replace("It has", "This document has"),
                                 "Go to field", lambda: self.go_to_field(empty[0]), "chev_right")
            elif not self.check_scanned():
                self.banner.hide()
            return
        kind, text = verify.summary(info.signatures)
        if just:
            self.show_banner(kind, saved + text, *finder)
        elif empty:
            self.show_banner(kind, text + field_note, "Go to field", lambda: self.go_to_field(empty[0]),
                             "chev_right")
        else:
            self.show_banner(kind, text, "Signature panel", lambda: self.show_left_tab(3), "list")

    def _add_overlays(self):
        for it in self.view.scene().items():
            if isinstance(it, (sigui.SignatureOverlay, sigui.EmptyFieldOverlay)):
                it.setParentItem(None)
                self.view.scene().removeItem(it)
        if not self.doc or not self.page_items:
            return
        for info in self.sig_infos:
            if info.page is None or info.page >= len(self.page_items):
                continue
            page = self.doc[info.page]
            r = info.rect * page.rotation_matrix      # unrotated widget rect -> displayed page space
            r.normalize()
            z = self.zoom_built
            sigui.SignatureOverlay(QRectF(r.x0 * z, r.y0 * z, r.width * z, r.height * z),
                                   self.page_items[info.page], info, self.show_signature)
        for f in self.doc_info.empty_fields:
            if f.page >= len(self.page_items):
                continue
            r = f.rect * self.doc[f.page].rotation_matrix
            r.normalize()
            z = self.zoom_built
            sigui.EmptyFieldOverlay(QRectF(r.x0 * z, r.y0 * z, r.width * z, r.height * z),
                                    self.page_items[f.page], f, f.name in self.chosen_fields,
                                    self.toggle_empty_field)

    def toggle_empty_field(self, field):
        self.chosen_fields ^= {field.name}
        for it in self.view.scene().items():
            if isinstance(it, sigui.EmptyFieldOverlay) and it.field.name == field.name:
                it.chosen = field.name in self.chosen_fields
                it.update()
        self.placements_changed()

    def go_to_field(self, field):
        for it in self.view.scene().items():
            if isinstance(it, sigui.EmptyFieldOverlay) and it.field.name == field.name:
                self.view.centerOn(it)
                self.render_visible()
                return
        self.go_to_page(field.page)

    def _chosen_empty_fields(self):
        return [f for f in self.doc_info.empty_fields if f.name in self.chosen_fields]

    def _refresh_sig_list(self):
        lay = self.sig_list
        while lay.count() > 1:
            w = lay.takeAt(0).widget()
            if w:
                w.hide()
                w.deleteLater()
        t = T()
        self.seg_sigs.setToolTip(f"Signatures ({len(self.sig_infos)})" if self.sig_infos else "Signatures")
        if not self.sig_infos:
            lay.insertWidget(0, label("This document has no digital signatures." if self.doc
                                      else "Open a PDF to see its signatures.", "Small", wrap=True))
            return
        for n, info in enumerate(self.sig_infos):
            row = QFrame()
            row.setObjectName("SigRow")
            row.setCursor(Qt.PointingHandCursor)
            rl = QVBoxLayout(row)
            rl.setContentsMargins(10, 9, 10, 9)
            rl.setSpacing(4)
            top = QHBoxLayout()
            top.setSpacing(8)
            b = QLabel()
            b.setPixmap(icons.badge(info.status, sigui.status_color(info.status), 18))
            top.addWidget(b)
            name = label(info.signer or info.field_name)
            name.setStyleSheet("font-weight:650;")
            top.addWidget(name, 1)
            rl.addLayout(top)
            st = label(sigui.STATUS_WORD[info.status], "Small")
            st.setStyleSheet(f"color:{sigui.status_color(info.status)}; font-weight:600;")
            rl.addWidget(st)
            when = info.signing_time.astimezone().strftime("%d %b %Y, %H:%M") if info.signing_time else ""
            where = f"Page {info.page + 1}" if info.page is not None else "Invisible signature"
            rl.addWidget(label(f"{where}  ·  {when}", "Small", wrap=True))
            row.mousePressEvent = lambda e, info=info: self.show_signature(info)
            lay.insertWidget(n, row)

    def show_signature(self, info):
        if info.page is not None and self.page_items:
            self.go_to_page(info.page)
        sigui.SignatureDialog(self, info, self.path).exec()

    def show_banner(self, kind, html, action=None, slot=None, action_icon=None):
        set_prop(self.banner, "kind", kind)
        self._banner_kind = kind
        self._update_banner_icon()
        self.banner_text.setText(html)
        self._banner_slot = slot
        self.banner_action.setVisible(bool(action))
        if action:
            self.banner_action.setText(action)
            self.banner_action.setIcon(icons.icon(action_icon or "reveal", T()["icon"], size=16))
        self.banner.show()

    def _update_banner_icon(self):
        t = T()
        kind = getattr(self, "_banner_kind", "info")
        badge = {"success": ("valid", t["success"]), "warn": ("unknown", t["warn"]),
                 "error": ("invalid", t["danger"])}.get(kind)
        self.banner_icon.setPixmap(icons.badge(*badge, 20) if badge else icons.pixmap("shield", t["accent"], 20))

    def _reveal_current(self):
        if self.path:
            osutil.reveal(self.path)

    # recent files
    def _add_recent(self, path):
        s = QSettings()
        rec = [p for p in (s.value("recent") or []) if p != path]
        s.setValue("recent", [path] + rec[:MAX_RECENT - 1])
        self._rebuild_recent()

    def _rebuild_recent(self):
        if not hasattr(self, "recent"):
            return
        rec = [p for p in (QSettings().value("recent") or []) if os.path.isfile(p)]
        self.recent.clear()
        ic = icons.icon("file", T()["muted"], size=18)
        t = T()
        for p in rec:
            it = QListWidgetItem(ic, "")
            it.setToolTip(p)
            it.setData(Qt.UserRole, p)
            it.setSizeHint(QSize(0, 50))
            self.recent.addItem(it)
            try:
                when = datetime.fromtimestamp(os.path.getmtime(p)).strftime("%d %b %Y")
            except OSError:
                when = ""
            folder = os.path.basename(os.path.dirname(p)) or os.path.dirname(p)
            lbl = QLabel(f"<span style='font-size:14px'>{os.path.basename(p)}</span><br>"
                         f"<span style='font-size:12px;color:{t['muted']}'>{folder}  \u00b7  {when}</span>")
            lbl.setTextFormat(Qt.RichText)
            lbl.setContentsMargins(34, 0, 0, 0)
            lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
            self.recent.setItemWidget(it, lbl)
        self.recent.setVisible(bool(rec))
        self.recent_title.setVisible(bool(rec))
        if hasattr(self, "recent_menu"):
            self.recent_menu.clear()
            for p in rec:
                self.recent_menu.addAction(os.path.basename(p), lambda p=p: self.open_pdf(p))
            self.recent_menu.setEnabled(bool(rec))

    # ---------- page layout & rendering ----------
    def _zoom_entered(self, text):
        text = text.strip().lower()
        if text.startswith("fit w"):
            return self.fit_width()
        if text.startswith("fit p"):
            return self.fit_page()
        try:
            self.set_zoom(float(text.rstrip("%")) / 100)
        except ValueError:
            self._sync_zoom_box()

    def _sync_zoom_box(self):
        self.zoom_box.blockSignals(True)
        self.zoom_box.setEditText(f"{round(self.zoom * 100)}%")
        self.zoom_box.blockSignals(False)

    def fit_width(self):
        if not self.doc:
            return
        self.fit_mode = "width"
        w = max(self.doc[i].rect.width for i in range(min(len(self.doc), 5)))
        self._apply_zoom((self.view.viewport().width() - 2 * GAP - 12) / w)

    def fit_page(self):
        if not self.doc:
            return
        self.fit_mode = "page"
        r = self.doc[self.current_page].rect
        vp = self.view.viewport()
        self._apply_zoom(min((vp.width() - 2 * GAP) / r.width, (vp.height() - 2 * GAP) / r.height))

    def set_zoom(self, z):
        self.fit_mode = None
        self._apply_zoom(z)

    def _apply_zoom(self, z, anchor=None):
        """Zoom instantly by scaling the view; re-render sharp pages once zooming pauses.
        anchor: viewport point (QPointF) that stays put on screen (a pinch's centre, the cursor); default: centre."""
        if not self.doc:
            return
        self.zoom = min(max(z, 0.1), 6.0)
        self._sync_zoom_box()
        if not self.page_items:
            self.rebuild()
            self.go_to_page(0)
            return
        vp = self.view.viewport().rect()
        anchor = QPointF(anchor) if anchor is not None else QPointF(vp.center())
        if self._zoom_anchor is None:                          # first step of a zoom: remember what is under the anchor
            self._zoom_anchor = (self.view.mapToScene(anchor.toPoint()), anchor)
        scene_pt, anchor = self._zoom_anchor
        f = self.zoom / self.zoom_built
        self.view.setTransform(QTransform.fromScale(f, f))
        self._scroll_point_to(scene_pt, anchor)
        self._zoom_timer.start()

    def _scroll_point_to(self, scene_pt, viewport_pt):
        """Scroll so that scene_pt appears at viewport_pt."""
        p = self.view.mapFromScene(scene_pt)
        hb, vb = self.view.horizontalScrollBar(), self.view.verticalScrollBar()
        hb.setValue(hb.value() + p.x() - int(viewport_pt.x()))
        vb.setValue(vb.value() + p.y() - int(viewport_pt.y()))

    def zoom_at(self, new_zoom, viewport_pt):
        """Zoom to new_zoom keeping the point under viewport_pt where it is (pinch, Ctrl+wheel)."""
        self.fit_mode = None
        self._apply_zoom(new_zoom, viewport_pt)

    def smart_zoom(self, viewport_pt):
        """Two-finger double tap: toggle between fit-width and a closer view around the tap."""
        if not self.doc or not self.page_items:
            return
        w = max(p.rect.width for p in self.doc)
        fit = (self.view.viewport().width() - 2 * GAP - 12) / w
        if abs(self.zoom - fit) < 0.04 * fit:
            self._zoom_anchor = None
            self.zoom_at(min(fit * 2.0, 5.0), viewport_pt)
        else:
            self._zoom_anchor = None
            self.fit_width()

    def _commit_zoom(self):
        if not self.page_items:
            return
        if getattr(self, "_inline", None) is not None:      # redraw once the text being typed is finished
            self._refit_later = True
            self._zoom_timer.stop()
            return
        scene_pt, anchor = self._zoom_anchor or (self.view.mapToScene(self.view.viewport().rect().center()),
                                                 QPointF(self.view.viewport().rect().center()))
        self._zoom_anchor = None
        page = max(bisect.bisect_right(self._page_tops, scene_pt.y()) - 1, 0)
        old = self.zoom_built
        rel_y = (scene_pt.y() - self.page_items[page].y()) / old
        rel_x = scene_pt.x() / old
        self.view.resetTransform()
        self.rebuild()
        self._scroll_point_to(QPointF(rel_x * self.zoom, self.page_items[page].y() + rel_y * self.zoom), anchor)
        self.render_visible()

    def on_view_resized(self):
        if getattr(self, "_inline", None) is not None:      # never redraw the pages under text being typed
            self._refit_later = True
            return
        if self.doc and self.fit_mode:
            QTimer.singleShot(0, self.fit_width if self.fit_mode == "width" else self.fit_page)

    def _collect_rects(self):
        out = {}
        z = self.zoom_built
        for pi, item in enumerate(self.page_items):
            for ch in item.childItems():
                if isinstance(ch, PlacementItem):
                    p, r = ch.pos(), ch.rect()
                    out.setdefault(pi, []).append(
                        pymupdf.Rect(p.x() / z, p.y() / z, (p.x() + r.width()) / z, (p.y() + r.height()) / z))
        return out

    def rebuild(self):
        self.commit_inline()
        if not self.doc:
            return
        if self.page_items:
            self.pending = self._collect_rects()
        old_pixmaps = {i: it.pixmap for i, it in enumerate(self.page_items) if it.pixmap is not None}
        t = T()
        sc = self.view.scene()
        sc.clear()
        self._sel_items, self._find_items, self._form_items = [], [], []    # the scene just deleted them
        self._annot_item = self._rubber = None
        self.page_items = []
        self._page_tops = []
        self._loaded = set(old_pixmaps)
        self.zoom_built = self.zoom
        self.render_gen += 1
        self.renderer.cancel("page")
        y = GAP
        sizes = [(p.rect.width * self.zoom, p.rect.height * self.zoom) for p in self.doc]
        maxw = max(w for w, _ in sizes)
        shadow = QColor(*t["shadow"])
        for i, (w, h) in enumerate(sizes):
            x = (maxw - w) / 2
            for off, alpha in ((3, 1.0), (1.5, 0.6)):
                s = QGraphicsRectItem(0, 0, w, h)
                s.setPos(x, y + off)
                c = QColor(shadow)
                c.setAlpha(int(shadow.alpha() * alpha))
                s.setBrush(c)
                s.setPen(Qt.NoPen)
                sc.addItem(s)
            item = PageItem(w, h, t["page_border"])
            item.setPos(x, y)
            if i in old_pixmaps:
                item.set_pixmap(old_pixmaps[i])  # stretched until the sharp render arrives
            sc.addItem(item)
            self.page_items.append(item)
            self._page_tops.append(y)
            y += h + GAP
        sc.setSceneRect(-GAP, 0, maxw + 2 * GAP, y)
        for pi, rects in self.pending.items():
            if pi < len(self.page_items):
                for rc in rects:
                    self._make_item(self.page_items[pi], QRectF(
                        rc.x0 * self.zoom, rc.y0 * self.zoom, rc.width * self.zoom, rc.height * self.zoom))
        self._add_overlays()
        self.refresh_selection_items()
        self.refresh_find_items()
        self.add_form_overlays()
        QTimer.singleShot(0, self.render_visible)
        self.placements_changed()

    def _pages_between(self, top, bottom):
        """Indices of pages overlapping the scene band [top, bottom] (binary search)."""
        i = max(bisect.bisect_right(self._page_tops, top) - 1, 0)
        out = []
        while i < len(self.page_items) and self._page_tops[i] <= bottom:
            out.append(i)
            i += 1
        return out

    def render_visible(self, *_):
        """Queue sharp renders for pages near the viewport; free memory of pages far away."""
        if not self.doc or not self.page_items:
            return
        vis = self.view.mapToScene(self.view.viewport().rect()).boundingRect()
        h = vis.height()
        scale = self.zoom_built * self.devicePixelRatioF()
        visible = self._pages_between(vis.top(), vis.bottom())
        nearby = [i for i in self._pages_between(vis.top() - h, vis.bottom() + h) if i not in visible]
        for i in visible + nearby:                      # on-screen pages first
            it = self.page_items[i]
            if it.rendered_zoom != self.zoom_built and it.requested_gen != self.render_gen:
                it.requested_gen = self.render_gen
                self.renderer.request(self.render_gen, "page", i, scale)
                self._loaded.add(i)
        keep = set(self._pages_between(vis.top() - 4 * h, vis.bottom() + 4 * h))
        for i in list(self._loaded - keep):
            it = self.page_items[i]
            it.set_pixmap(None)
            it.rendered_zoom = it.requested_gen = None
            self._loaded.discard(i)

    def _on_rendered(self, gen, kind, index, img):
        dpr = self.devicePixelRatioF()
        if kind == "page":
            if gen != self.render_gen or index >= len(self.page_items):
                return
            pm = QPixmap.fromImage(img)
            pm.setDevicePixelRatio(dpr)
            it = self.page_items[index]
            it.rendered_zoom = self.zoom_built
            it.set_pixmap(pm)
        elif gen == self._thumb_gen and index < self.thumbs.count():
            box = self.thumbs.iconSize()
            canvas = QPixmap(int(box.width() * dpr), int(box.height() * dpr))
            canvas.fill(Qt.transparent)
            p = QPainter(canvas)
            x, y = (canvas.width() - img.width()) / 2, (canvas.height() - img.height()) / 2
            p.fillRect(QRectF(x + 1, y + 2, img.width(), img.height()), QColor(0, 0, 0, 30))
            p.drawImage(QPointF(x, y), img)
            p.setPen(QPen(QColor(T()["page_border"]), 1))
            p.drawRect(QRectF(x, y, img.width() - 1, img.height() - 1))
            p.end()
            canvas.setDevicePixelRatio(dpr)
            ic = QIcon(canvas)
            ic.addPixmap(canvas, QIcon.Selected)   # no selection tint over the page
            self.thumbs.item(index).setIcon(ic)
            self._thumb_done.add(index)

    def on_scroll(self, *_):
        self.render_visible()
        if not self.page_items:
            return
        center = self.view.mapToScene(self.view.viewport().rect().center()).y()
        cur = max(bisect.bisect_right(self._page_tops, center + GAP / 2) - 1, 0)
        if cur != self.current_page:
            self.current_page = cur
            self._sync_page_ui()

    def _sync_page_ui(self):
        n = len(self.doc) if self.doc else 0
        self.page_edit.setText(str(self.current_page + 1 if n else 0))
        self.page_total.setText(f"/ {n}")
        self.btn_prev.setEnabled(n > 0 and self.current_page > 0)
        self.btn_next.setEnabled(n > 0 and self.current_page < n - 1)
        if n and self.thumbs.count() == n:
            self.thumbs.blockSignals(True)
            self.thumbs.setCurrentRow(self.current_page)
            self.thumbs.blockSignals(False)

    def _page_entered(self):
        try:
            self.go_to_page(int(self.page_edit.text()) - 1)
        except ValueError:
            self._sync_page_ui()

    def go_to_page(self, i, select_thumb=True):
        if not self.page_items:
            return
        i = min(max(i, 0), len(self.page_items) - 1)
        self.view.verticalScrollBar().setValue(int(self.page_items[i].y() - GAP))
        self.current_page = i
        self._sync_page_ui()
        self.render_visible()

    def _build_thumbs(self):
        self._thumb_gen += 1
        self._thumb_done = set()
        self.renderer.cancel("thumb")
        self.thumbs.clear()
        box = self.thumbs.iconSize()
        blank = QPixmap(box)
        blank.fill(Qt.transparent)
        for i in range(len(self.doc)):
            self.thumbs.addItem(QListWidgetItem(blank, str(i + 1)))
        self.request_thumbs(range(len(self.doc)))
        self._sync_page_ui()

    def request_thumbs(self, pages):
        """Queue thumbnail renders for the given pages."""
        box = self.thumbs.iconSize()
        dpr = self.devicePixelRatioF()
        for i in dict.fromkeys(pages):
            if i < len(self.doc):
                r = self.doc[i].rect
                self._thumb_done.discard(i)
                self.renderer.request(self._thumb_gen, "thumb", i,
                                      min(box.width() / r.width, box.height() / r.height) * dpr)

    # ---------- signature fields ----------
    def _make_item(self, page_item, rect):
        it = PlacementItem(rect.width(), rect.height(), page_item, self)
        it.setPos(rect.topLeft())
        return it

    def add_placement(self, page_item, rect):
        it = self._make_item(page_item, rect)
        self.view.scene().clearSelection()
        it.setSelected(True)
        self.set_tool("select")
        self.placements_changed()

    def _placement_items(self):
        return [c for p in self.page_items for c in p.childItems() if isinstance(c, PlacementItem)]

    def remove_items(self, items):
        for it in items:
            it.setParentItem(None)
            self.view.scene().removeItem(it)
        self.placements_changed()

    def clear_placements(self):
        self.remove_items(self._placement_items())
        self.pending = {}

    def selection_changed(self):
        QTimer.singleShot(0, self._refresh_field_list)

    def placements_changed(self):
        QTimer.singleShot(0, self._refresh_field_list)
        QTimer.singleShot(0, self.update_state)

    def _refresh_field_list(self):
        while self.fields_box.count():
            w = self.fields_box.takeAt(0).widget()
            if w:
                w.hide()
                w.deleteLater()
        items = self._placement_items()
        t = T()
        prepared = self._chosen_empty_fields()
        if not items and not prepared:
            self.fields_box.addWidget(label("No signature fields yet.", "Small"))
        for f in prepared:
            row = QFrame()
            row.setObjectName("FieldRow")
            row.setProperty("selected", "true")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(10, 6, 4, 6)
            ic = QLabel()
            ic.setPixmap(icons.badge("valid", t["accent"], 16))
            rl.addWidget(ic)
            bold = QFont()
            bold.setBold(True)
            txt = label(QFontMetrics(bold).elidedText(f.name, Qt.ElideRight, 150))
            txt.setStyleSheet("font-weight:600;")
            txt.setToolTip(f"“{f.name}” — signature field prepared in the document")
            txt.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            rl.addWidget(txt, 1)
            rl.addWidget(label(f"Page {f.page + 1}", "Small"))
            rl.addStretch(1)
            go = QToolButton()
            go.setIcon(icons.icon("chev_right", t["icon"], size=16))
            go.setToolTip("Show on page")
            go.clicked.connect(lambda _=False, f=f: self.go_to_field(f))
            rm = QToolButton()
            rm.setIcon(icons.icon("close", t["icon"], size=16))
            rm.setToolTip("Don't sign this field")
            rm.clicked.connect(lambda _=False, f=f: self.toggle_empty_field(f))
            rl.addWidget(go)
            rl.addWidget(rm)
            self.fields_box.addWidget(row)
        for n, it in enumerate(items, 1):
            page = self.page_items.index(it.parentItem()) + 1
            row = QFrame()
            row.setObjectName("FieldRow")
            row.setProperty("selected", "true" if it.isSelected() else "false")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(10, 6, 4, 6)
            ic = QLabel()
            ic.setPixmap(icons.pixmap("pen", t["accent"], 16))
            rl.addWidget(ic)
            txt = label(f"Signature {n}")
            txt.setStyleSheet("font-weight:600;")
            rl.addWidget(txt)
            rl.addWidget(label(f"Page {page}", "Small"))
            rl.addStretch(1)
            go = QToolButton()
            go.setIcon(icons.icon("chev_right", t["icon"], size=16))
            go.setToolTip("Show on page")
            go.clicked.connect(lambda _=False, it=it: self._focus_item(it))
            rm = QToolButton()
            rm.setIcon(icons.icon("trash", t["icon"], size=16))
            rm.setToolTip("Remove field")
            rm.clicked.connect(lambda _=False, it=it: self.remove_items([it]))
            rl.addWidget(go)
            rl.addWidget(rm)
            self.fields_box.addWidget(row)

    def _focus_item(self, it):
        self.view.scene().clearSelection()
        it.setSelected(True)
        self.view.centerOn(it)

    def _pdf_placements(self):
        rects = self._collect_rects()
        out = []
        for pi in sorted(rects):
            page = self.doc[pi]
            to_pdf = ~page.transformation_matrix
            for r in rects[pi]:
                q = (r * page.derotation_matrix) * to_pdf   # displayed -> unrotated -> PDF user space
                q.normalize()
                out.append(signing.Placement(pi, (q.x0, q.y0, q.x1, q.y1)))
        for f in self._chosen_empty_fields():   # pyHanko uses the field's own rectangle; box sizes the stamp
            out.append(signing.Placement(f.page, (0, 0, f.rect.width, f.rect.height), field_name=f.name))
        return out

    def update_state(self):
        has_doc = self.doc is not None
        n_fields = len(self._placement_items()) + len(self._chosen_empty_fields()) if has_doc else 0
        locked = has_doc and self.doc_info.locked
        ident = self.selected_identity()
        for w in (self.btn_select, self.btn_field, self.btn_delete, self.btn_zoom_in, self.btn_zoom_out,
                  self.btn_fit_w, self.btn_fit_p, self.zoom_box, self.page_edit, self.add_field_btn):
            w.setEnabled(has_doc)
        self.btn_delete.setEnabled(has_doc and bool(self.view.scene().selectedItems()))
        self.act_close.setEnabled(has_doc)
        self.act_print.setEnabled(has_doc)
        self.act_page_setup.setEnabled(has_doc)
        self.header_print.setEnabled(has_doc)
        for b in self.rail_doc_buttons:
            b.setEnabled(has_doc)
        self.act_reveal.setEnabled(has_doc)
        ready = has_doc and n_fields > 0 and ident is not None and not self._signing
        self.lock_box.setEnabled(not locked)
        self.sign_btn.setEnabled(ready)
        self.header_sign.setEnabled(has_doc and not self._signing)
        if self._signing:
            hint = "Signing… please wait."
        elif not has_doc:
            hint = "Open a PDF to start."
        elif locked:
            hint = f"Locked by {self.doc_info.locked_by} — signing will invalidate their signature."
        elif not n_fields:
            hint = "Add at least one signature field."
        elif not ident:
            hint = "Plug in your USB token."
        elif isinstance(ident, tokens.TokenIdentity):
            hint = f"{n_fields} signature{'s' if n_fields > 1 else ''} · you'll be asked for the token PIN."
        else:
            hint = f"{n_fields} signature{'s' if n_fields > 1 else ''} · {certstore.SIGN_PROMPT}"
        self.sign_hint.setText(hint)
        self._sync_page_ui()
        self.editor_update_state()

    # ---------- signing ----------
    def sign(self):
        self.commit_inline()
        if not self.doc:
            return self.open_dialog()
        if not self.right.isVisible():
            self.btn_panel.setChecked(True)
        placements = self._pdf_placements()
        if not placements:
            self.set_tool("field")
            return
        if getattr(self, "_validated_version", None) != self.work.version:
            # the background check hasn't caught up with the latest state: look at the file itself now
            info = verify.analyse_document(self.work.path)
            info.version = self.work.version
            self._validated_version = info.version
            self.doc_info, self.sig_infos = info, info.signatures
        if self.doc_info.locked:
            box = QMessageBox(QMessageBox.Warning, "Document is locked",
                              f"{self.doc_info.locked_by} locked this document when signing, so no further "
                              "signatures are allowed.", parent=self)
            box.setInformativeText("If you sign anyway, your signature will be valid but theirs will show as invalid "
                                   "(\u201cchanged after signing\u201d) in PDF readers. Only continue if this is "
                                   "intended.")
            go = box.addButton("Sign anyway", QMessageBox.DestructiveRole)
            box.addButton(QMessageBox.Cancel)
            box.setDefaultButton(box.button(QMessageBox.Cancel))
            box.exec()
            if box.clickedButton() is not go:
                return
        ident = self.selected_identity()
        if not ident:
            return QMessageBox.information(self, "No certificate",
                                           "Plug in your USB token. It will be detected automatically.")
        lock = self.lock_box.isChecked()
        if lock and self.sig_infos and all(p.field_name for p in placements):
            ans = QMessageBox.question(
                self, "Lock document",
                "A prepared signature field can't be locked without invalidating the signatures already "
                "in this document.\n\nSign without locking? (You can lock it by adding a new signature "
                "field with the Signature field tool instead.)",
                QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Yes)
            if ans != QMessageBox.Yes:
                return
            lock = False
        base, _ = os.path.splitext(self.path)
        dst, _ = QFileDialog.getSaveFileName(self, "Save signed PDF", base + "_signed.pdf", "PDF documents (*.pdf)")
        if not dst:
            return
        if os.path.abspath(dst) == os.path.abspath(self.path):
            return QMessageBox.warning(self, "Choose another name",
                                       "Save the signed copy under a different name than the original.")
        pin = None
        if isinstance(ident, tokens.TokenIdentity):
            dlg = PinDialog(self, ident)
            if dlg.exec() != QDialog.Accepted:
                return
            pin = dlg.pin.text()
        s = QSettings()
        s.setValue("reason", self.reason.text())
        s.setValue("location", self.location.text())
        s.setValue("contact", self.contact.text())
        meta = (placements, self.reason.text(), self.location.text(), self.contact.text(), lock,
                appearance.current_profile())
        src = self.work.path            # includes any edits made in this session
        override = bool(self.doc_info and self.doc_info.locked)      # "Sign anyway" was chosen above
        before = list(self.sig_infos) if self.doc_info is not None else None
        self._signing = True
        self.sign_btn.setText("Signing…")
        self.update_state()
        QApplication.setOverrideCursor(Qt.BusyCursor)

        def work():
            tmp = dst + ".signing-tmp"
            try:
                existing = before or verify.analyse(src)
                if isinstance(ident, tokens.TokenIdentity):
                    with ident.signer(pin) as signer:
                        signing.sign_pdf(src, tmp, signer, *meta, override_lock=override)
                else:
                    signing.sign_pdf(src, tmp, certstore.make_signer(ident), *meta, override_lock=override)
                # Never save a copy that breaks someone else's signature.
                broken = verify.damaged_by_signing(existing, tmp) if existing else []
                # signers who locked the document are expected to be affected: the user was warned and agreed
                lockers = {i.signer or i.field_name for i in existing or [] if i.permission == verify.MDPPerm.NO_CHANGES}
                broken = [b for b in broken if b not in lockers]
                if broken:
                    # the earlier signer's settings forbid this: let the user decide, the copy is kept aside
                    self._bridge.confirm_damage.emit(tmp, dst, stamp.signer_name(ident.cert), broken)
                    return
                os.replace(tmp, dst)
                self._bridge.signed.emit(dst, stamp.signer_name(ident.cert))
            except Exception as ex:
                if os.path.exists(tmp):
                    os.remove(tmp)
                self._bridge.failed.emit(str(ex) or ex.__class__.__name__)

        threading.Thread(target=work, daemon=True).start()

    def _sign_done(self):
        self._signing = False
        QApplication.restoreOverrideCursor()
        self.sign_btn.setText("Sign document")
        self.update_state()

    def _signed(self, dst, name):
        self._sign_done()
        self._just_signed = (dst, name)
        self.open_pdf(dst, banner=False, confirm=False)
        self.show_banner("success", f"<b>Signed by {name}.</b> Checking the signature…")

    def _confirm_damage(self, tmp, dst, name, broken):
        who = ", ".join(broken)
        box = QMessageBox(QMessageBox.Warning, "Earlier signature will be invalidated",
                          f"The existing signature of {who} doesn't allow further signatures.", parent=self)
        box.setInformativeText("If you sign anyway, your signature will be valid but theirs will show as invalid "
                               "(\u201cchanged after signing\u201d) in PDF readers. Only continue if this is intended.")
        go = box.addButton("Sign anyway", QMessageBox.DestructiveRole)
        box.addButton(QMessageBox.Cancel)
        box.setDefaultButton(box.button(QMessageBox.Cancel))
        box.exec()
        if box.clickedButton() is go:
            try:
                os.replace(tmp, dst)
            except OSError as ex:
                return self._sign_failed(str(ex))
            return self._signed(dst, name)
        if os.path.exists(tmp):
            os.remove(tmp)
        self._sign_done()

    def _sign_failed(self, msg):
        self._sign_done()
        QMessageBox.critical(self, "Signing failed", msg)

    # ---------- printing ----------
    def _printer(self):
        if not hasattr(self, "_qprinter"):
            self._qprinter = QPrinter(QPrinter.HighResolution)     # keeps page setup for the session
        return self._qprinter

    def page_setup(self):
        QPageSetupDialog(self._printer(), self).exec()

    def print_dialog(self):
        if not self.doc:
            return
        dlg = printui.PrintDialog(self, self.doc, self.current_page, self._printer(), os.path.basename(self.path))
        if dlg.exec() != QDialog.Accepted or not dlg.options:
            return
        opts = dlg.options
        progress = QProgressDialog("Preparing pages…", "Cancel", 0, len(opts.pages), self)
        progress.setWindowTitle("Printing")
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(300)

        def step(i, n):
            progress.setValue(i)
            progress.setLabelText(f"Sending page {i + 1} of {n} to the printer…")
            QApplication.processEvents()
            return not progress.wasCanceled()

        QApplication.setOverrideCursor(Qt.BusyCursor)
        try:
            done = printing.print_document(self.doc, self._printer(), opts, step)
        except Exception as ex:
            QApplication.restoreOverrideCursor()
            progress.close()
            return QMessageBox.critical(self, "Printing failed", str(ex))
        QApplication.restoreOverrideCursor()
        progress.setValue(len(opts.pages))
        where = f"Saved to {os.path.basename(dlg.pdf_path)}" if dlg.pdf_path else \
            f"Sent to {self._printer().printerName().replace('_', ' ')}"
        self.statusBar().showMessage(f"{where} — {done} page{'s' if done != 1 else ''}.", 6000)

    def closeEvent(self, e):
        if self._signing:
            QMessageBox.information(self, "Signing in progress",
                                    "Please wait until the document has been signed and saved.")
            e.ignore()
            return
        if not self.confirm_discard():
            e.ignore()
            return
        self._discard_work()
        self.doc = None                      # nothing may touch the closed document from a late timer
        QSettings().sync()
        super().closeEvent(e)

    def show_about(self):
        from aboutdlg import AboutDialog
        AboutDialog(self).exec()


class SignerApp(QApplication):
    """Receives files opened from Finder/Explorer (double-click, Open With, drag onto the Dock icon)."""

    def __init__(self, argv):
        super().__init__(argv)
        self.window = None
        self.queued = []

    def event(self, e):
        if e.type() == QEvent.FileOpen:
            path = e.file()
            if self.window:
                self.window.open_pdf(path)
            else:
                self.queued.append(path)
            return True
        return super().event(e)


def list_tokens_cli():
    """`PDF Signer --list-tokens`: print what the app can see, for troubleshooting."""
    print("Readers:", ", ".join(tokens.connected_readers()) or "none")
    print("Drivers:")
    for p in tokens.candidate_libs():
        print("  ", p)
    ids, warnings = tokens.list_identities()
    ids += certstore.list_identities()
    print("Certificates:")
    for i in ids:
        print("  ", i.label)
    for w in warnings:
        print("Warning:", w)


def list_printers_cli():
    """`PDF Signer --list-printers`: the printers and paper sizes the app can use."""
    QApplication(["x", "-platform", "offscreen"])
    from PySide6.QtPrintSupport import QPrinterInfo
    default = QPrinterInfo.defaultPrinterName()
    for p in QPrinterInfo.availablePrinters():
        sizes = ", ".join(s.name() for s in p.supportedPageSizes()[:8])
        print(f"{'*' if p.printerName() == default else ' '} {p.printerName()}  [{sizes}…]")
    if not QPrinterInfo.availablePrinters():
        print("No printers installed (Save as PDF is still available).")


def ocr_check_cli():
    """`PDF Signer --ocr-check`: which text recognition engines work, and what they read from a test picture."""
    import ocr
    engines, words = ocr.selftest() if ocr.engines() else (ocr.engines(), [])
    print("OCR engines:", engines or "none")
    print("Read from test picture:", words)


def font_check_cli():
    """`PDF Signer --font-check`: how many fonts were found, and whether an installed font can be embedded."""
    import objfmt
    families = fonts.installed_families()
    print("Installed font families:", len(families))
    fam = next((f for f in ("Georgia", "Arial", "Helvetica", "Times New Roman") if fonts.family_faces(f)), None)
    if not fam:
        print("No common font to try")
        return
    doc = pymupdf.open()
    page = doc.new_page()
    objfmt.add_text(page, pymupdf.Rect(40, 40, 300, 100),
                    f"<p><span style=\"font-family:'{fam}';font-size:16pt\">Embedded {fam}</span></p>", border="#000000")
    data = doc.tobytes()
    print("Text box in", fam, "->", len(data), "bytes,", "font embedded" if fam.encode() in data else "font NOT embedded")


def main():
    if "--font-check" in sys.argv:
        return font_check_cli()
    if "--list-tokens" in sys.argv:
        return list_tokens_cli()
    if "--ocr-check" in sys.argv:
        return ocr_check_cli()
    if "--list-printers" in sys.argv:
        return list_printers_cli()
    app = SignerApp(sys.argv)
    app.setOrganizationName("Suhail Sheikh")
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setStyle("Fusion")
    fonts.start_index_in_background()          # the list of installed fonts, ready by the time it is needed
    w = MainWindow()
    app.window = w
    w.show()
    args = [a for a in sys.argv[1:] if os.path.isfile(a)]
    for p in (app.queued or args)[:1]:
        w.open_pdf(p)
    code = app.exec()
    # Some token drivers (e.g. HyperPKI, CryptoID) keep background threads that make a normal
    # interpreter shutdown wait several seconds. Everything is saved by now, so leave at once.
    QSettings().sync()
    for stream in (sys.stdout, sys.stderr):          # a windowed Windows app has neither
        if stream:
            stream.flush()
    osutil.hard_exit(code)


if __name__ == "__main__":
    main()
