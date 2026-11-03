"""Formatting windows for text boxes and pictures placed on a page."""
import objfmt
import richtext
import theme
from inlinetext import populate_fonts, select_font
from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QImage, QPixmap, QTextBlockFormat, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QFrame, QGroupBox, QHBoxLayout, QLabel,
    QPushButton, QSlider, QSpinBox, QTextEdit, QToolButton, QVBoxLayout, QWidget,
)

PT_PER_CM = 72 / 2.54
FAMILIES = [("Sans-serif (Helvetica)", "Sans Serif", "sans"), ("Serif (Times)", "Times New Roman", "serif"),
            ("Monospace (Courier)", "Courier New", "mono")]
SIZES = [6, 8, 9, 10, 11, 12, 14, 16, 18, 20, 24, 28, 32, 36, 48, 60, 72, 96]
SPACINGS = [("1.0", 1.0), ("1.15", 1.15), ("1.5", 1.5), ("2.0", 2.0), ("2.5", 2.5), ("3.0", 3.0)]


class _Colour(QPushButton):
    def __init__(self, color, on_change=None):
        super().__init__()
        self.color, self._cb = color, on_change
        self.setFixedSize(46, 26)
        self.setCursor(Qt.PointingHandCursor)
        self._paint()
        self.clicked.connect(self._pick)

    def set(self, color):
        self.color = color
        self._paint()

    def _paint(self):
        self.setStyleSheet(f"QPushButton {{ background:{self.color}; border:1px solid #888; border-radius:5px; }}")

    def _pick(self):
        c = QColorDialog.getColor(QColor(self.color), self, "Choose a colour")
        if c.isValid():
            self.set(c.name())
            if self._cb:
                self._cb()


def _pixmap_from_pdf(data, dpr=2.0):
    import pymupdf
    doc = pymupdf.open("pdf", data)
    pix = doc[0].get_pixmap(matrix=pymupdf.Matrix(dpr * 2, dpr * 2), alpha=False)
    img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
    doc.close()
    pm = QPixmap.fromImage(img)
    pm.setDevicePixelRatio(dpr * 2)
    return pm


def _row(*widgets, stretch=True):
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(6)
    for x in widgets:
        lay.addWidget(x)
    if stretch:
        lay.addStretch(1)
    return w


def _tool(text, tip, checkable=True):
    b = QToolButton()
    b.setText(text)
    b.setToolTip(tip)
    b.setCheckable(checkable)
    b.setFixedSize(32, 28)
    return b


# ───────────────────────────── text box ─────────────────────────────

class TextFormatDialog(QDialog):
    """Type and format the text of a text box, and set its fill, border, opacity and rotation.

    After accepting: .html (the formatted text) and .props (fill, border, bw, dashed, opacity, rotate)."""

    def __init__(self, parent, html="", props=None, box_size=(220, 80), size=12, color="#000000", title="Text box"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumSize(780, 620)
        self.box_size = (max(40, min(box_size[0], 420)), max(20, min(box_size[1], 260)))
        self.default_size, self.default_color = size, color
        self.html, self.props = "", {}
        p = dict(objfmt.TEXT_DEFAULTS, **(props or {}))
        self._loading = True
        self._timer = QTimer(self, singleShot=True, interval=150)
        self._timer.timeout.connect(self._preview)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(10)

        # formatting bar
        self.font_box = QComboBox()
        self.font_box.setMaxVisibleItems(18)
        populate_fonts(self.font_box)                         # the generic families and every installed font
        self.size_box = QComboBox()
        self.size_box.setEditable(True)
        self.size_box.setFixedWidth(70)
        for s in SIZES:
            self.size_box.addItem(str(s))
        self.bold = _tool("B", "Bold (Ctrl+B)")
        self.bold.setStyleSheet("font-weight:700")
        self.italic = _tool("I", "Italic (Ctrl+I)")
        self.italic.setStyleSheet("font-style:italic")
        self.under = _tool("U", "Underline (Ctrl+U)")
        self.under.setStyleSheet("text-decoration:underline")
        self.strike = _tool("S", "Strike through")
        self.strike.setStyleSheet("text-decoration:line-through")
        self.text_color = _Colour(color, self._color_chosen)
        self.text_color.setToolTip("Text colour")
        self.aligns = {}
        for key, sym, tip in ((Qt.AlignLeft, "⇤", "Align left"), (Qt.AlignHCenter, "↔", "Centre"),
                              (Qt.AlignRight, "⇥", "Align right"), (Qt.AlignJustify, "☰", "Justify")):
            b = _tool(sym, tip)
            b.clicked.connect(lambda _=False, k=key: self._align(k))
            self.aligns[key] = b
        self.spacing = QComboBox()
        for label, _v in SPACINGS:
            self.spacing.addItem(label)
        self.spacing.setToolTip("Line spacing")
        bar1 = _row(self.font_box, self.size_box, self.bold, self.italic, self.under, self.strike, self.text_color)
        bar2 = _row(*self.aligns.values(), QLabel("Line spacing"), self.spacing)
        root.addWidget(bar1)
        root.addWidget(bar2)

        self.edit = QTextEdit()
        self.edit.setAcceptRichText(False)               # pasted text takes the box's own formatting
        self.edit.setMinimumHeight(130)
        root.addWidget(self.edit, 1)

        # box options
        box = QGroupBox("Box")
        form = QFormLayout(box)
        self.fill_on = QCheckBox("Fill")
        self.fill = _Colour(p["fill"] or "#FFFFCC", self._changed)
        self.border_on = QCheckBox("Border")
        self.border = _Colour(p["border"] or "#000000", self._changed)
        self.bw = QDoubleSpinBox()
        self.bw.setRange(0.25, 12)
        self.bw.setSingleStep(0.25)
        self.bw.setValue(p["bw"])
        self.bw.setSuffix(" pt")
        self.dashed = QCheckBox("Dashed")
        self.opacity = QSlider(Qt.Horizontal)
        self.opacity.setRange(10, 100)
        self.opacity.setValue(round(p["opacity"] * 100))
        self.rotate = QComboBox()
        for deg in (0, 90, 180, 270):
            self.rotate.addItem(f"{deg}°", deg)
        form.addRow(_row(self.fill_on, self.fill))
        form.addRow(_row(self.border_on, self.border, QLabel("Width"), self.bw, self.dashed))
        form.addRow("Opacity", self.opacity)
        form.addRow("Rotation", self.rotate)
        # preview
        pbox = QGroupBox("Preview")
        pl = QVBoxLayout(pbox)
        self.pv = QLabel()
        self.pv.setAlignment(Qt.AlignCenter)
        self.pv.setStyleSheet(f"background:{theme.tokens()['canvas']}; border-radius:8px;")
        self.pv.setMinimumHeight(130)
        pl.addWidget(self.pv)
        lower = QHBoxLayout()
        lower.addWidget(box, 1)
        lower.addWidget(pbox, 1)
        root.addLayout(lower)

        row = QHBoxLayout()
        row.addStretch(1)
        cancel, ok = QPushButton("Cancel"), QPushButton("OK")
        ok.setObjectName("Primary")
        ok.setDefault(True)
        cancel.clicked.connect(self.reject)
        ok.clicked.connect(self._accept)
        row.addWidget(cancel)
        row.addWidget(ok)
        root.addLayout(row)

        # initial content
        self.fill_on.setChecked(bool(p["fill"]))
        self.border_on.setChecked(bool(p["border"]))
        self.dashed.setChecked(bool(p["dashed"]))
        self.rotate.setCurrentIndex(max(0, self.rotate.findData(int(p["rotate"]))))
        base = QFont("Helvetica", int(size))
        self.edit.setCurrentFont(base)
        self.edit.setTextColor(QColor(color))
        if html:
            self.edit.setHtml(html)
        c = self.edit.textCursor()
        c.movePosition(QTextCursor.End)
        self.edit.setTextCursor(c)
        self._loading = False
        self._sync_bar()

        for w in (self.fill_on, self.border_on, self.dashed):
            w.toggled.connect(self._changed)
        self.bw.valueChanged.connect(self._changed)
        self.opacity.valueChanged.connect(self._changed)
        self.rotate.currentIndexChanged.connect(self._changed)
        self.edit.textChanged.connect(self._changed)
        self.edit.cursorPositionChanged.connect(self._sync_bar)
        self.font_box.activated.connect(self._font_chosen)
        self.size_box.activated.connect(self._size_chosen)
        self.size_box.lineEdit().editingFinished.connect(self._size_chosen)
        self.bold.clicked.connect(self._bold)
        self.italic.clicked.connect(lambda on: self._merge(italic=on))
        self.under.clicked.connect(lambda on: self._merge(underline=on))
        self.strike.clicked.connect(lambda on: self._merge(strike=on))
        self.spacing.activated.connect(self._spacing)
        self.edit.setFocus()
        self._preview()

    # ---- formatting actions
    def _merge(self, bold=None, italic=None, underline=None, strike=None, family=None, size=None, color=None):
        fmt = QTextCharFormat()
        if bold is not None:
            fmt.setFontWeight(QFont.Bold if bold else QFont.Normal)
        if italic is not None:
            fmt.setFontItalic(italic)
        if underline is not None:
            fmt.setFontUnderline(underline)
        if strike is not None:
            fmt.setFontStrikeOut(strike)
        if family is not None:
            fmt.setFontFamilies([family])
        if size is not None:
            fmt.setFontPointSize(size)
        if color is not None:
            fmt.setForeground(QColor(color))
        c = self.edit.textCursor()
        c.mergeCharFormat(fmt)                           # the selection, or what is typed next
        self.edit.mergeCurrentCharFormat(fmt)
        self.edit.setFocus()

    def _bold(self, on):
        self._merge(bold=on)

    def _font_chosen(self, *_):
        self._merge(family=self.font_box.currentData())

    def _size_chosen(self, *_):
        try:
            v = float(self.size_box.currentText().replace("pt", "").strip())
        except ValueError:
            return
        if 1 <= v <= 400:
            self._merge(size=v)

    def _color_chosen(self):
        self._merge(color=self.text_color.color)

    def _align(self, key):
        self.edit.setAlignment(key)
        self._sync_bar()
        self.edit.setFocus()

    def _spacing(self, *_):
        value = SPACINGS[self.spacing.currentIndex()][1]
        c = self.edit.textCursor()
        c.beginEditBlock()
        start, end = c.selectionStart(), c.selectionEnd()
        blocks = []
        probe = QTextCursor(self.edit.document())
        probe.setPosition(start)
        while True:
            blocks.append(probe.blockNumber())
            if probe.block().position() + probe.block().length() > end or not probe.movePosition(QTextCursor.NextBlock):
                break
        for n in blocks:
            blk = self.edit.document().findBlockByNumber(n)
            cur = QTextCursor(blk)
            fmt = cur.blockFormat()
            fmt.setLineHeight(value * 100, QTextBlockFormat.ProportionalHeight)
            cur.setBlockFormat(fmt)
        c.endEditBlock()
        self._changed()
        self.edit.setFocus()

    def _sync_bar(self):
        if self._loading:
            return
        cf = self.edit.currentCharFormat()
        select_font(self.font_box, cf.fontFamilies()[0] if cf.fontFamilies() else cf.font().family())
        size = cf.fontPointSize() or self.default_size
        self.size_box.setCurrentText(f"{size:g}")
        self.bold.setChecked(cf.fontWeight() >= 600)
        self.italic.setChecked(cf.fontItalic())
        self.under.setChecked(cf.fontUnderline())
        self.strike.setChecked(cf.fontStrikeOut())
        brush = cf.foreground()
        if brush.style() != Qt.NoBrush and brush.color().isValid():
            self.text_color.set(brush.color().name())
        al = self.edit.alignment() & Qt.AlignHorizontal_Mask
        for k, b in self.aligns.items():
            b.setChecked(k == al or (k == Qt.AlignLeft and al not in self.aligns))
        lh = self.edit.textCursor().blockFormat().lineHeight()
        if lh > 0:
            i = min(range(len(SPACINGS)), key=lambda i: abs(SPACINGS[i][1] * 100 - lh))
            self.spacing.setCurrentIndex(i)

    # ---- result and preview
    def _collect(self):
        html = richtext.to_html(self.edit.document(), self.default_size, self.default_color)
        props = dict(fill=self.fill.color if self.fill_on.isChecked() else None,
                     border=self.border.color if self.border_on.isChecked() else None,
                     bw=self.bw.value(), dashed=self.dashed.isChecked(), opacity=self.opacity.value() / 100,
                     rotate=self.rotate.currentData())
        return html, props

    def _changed(self, *_):
        if not self._loading:
            self._timer.start()

    def _preview(self):
        html, props = self._collect()
        try:
            w, h = self.box_size
            self.pv.setPixmap(_pixmap_from_pdf(objfmt.preview_text(w, h, html, **props), 1.0))
        except Exception as ex:
            self.pv.setText(f"Preview not available: {ex}")

    def _accept(self):
        self.html, self.props = self._collect()
        self.accept()

    def plain_text(self):
        return self.edit.toPlainText()


# ───────────────────────────── picture ─────────────────────────────

class ImageFormatDialog(QDialog):
    """Size, rotate, flip, crop, adjust and frame a picture. After accepting: .changes for objfmt.update_image."""

    def __init__(self, parent, orig_bytes, info, title="Picture"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumSize(820, 600)
        self.orig, self.info = orig_bytes, info
        self.changes = {}
        self._loading = True
        iw, ih = info["orig_size"]
        self.iw, self.ih = iw, ih
        self.ppp = info["ppp"]
        self._timer = QTimer(self, singleShot=True, interval=150)
        self._timer.timeout.connect(self._preview)

        root = QHBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(16)
        left = QVBoxLayout()
        root.addLayout(left, 1)
        self.pv = QLabel()
        self.pv.setAlignment(Qt.AlignCenter)
        self.pv.setMinimumSize(340, 300)
        self.pv.setStyleSheet(f"background:{theme.tokens()['canvas']}; border-radius:10px;")
        left.addWidget(self.pv, 1)
        self.size_note = QLabel("")
        self.size_note.setObjectName("Small")
        left.addWidget(self.size_note)

        right = QVBoxLayout()
        root.addLayout(right, 1)

        # size
        g = QGroupBox("Size")
        f = QFormLayout(g)
        self.w = QDoubleSpinBox()
        self.h = QDoubleSpinBox()
        for s in (self.w, self.h):
            s.setRange(0.2, 200)
            s.setDecimals(2)
            s.setSuffix(" cm")
        self.keep = QCheckBox("Keep proportions")
        self.keep.setChecked(True)
        reset = QPushButton("Original size")
        f.addRow("Width", self.w)
        f.addRow("Height", self.h)
        f.addRow(_row(self.keep, reset))
        right.addWidget(g)

        # rotate and flip
        g = QGroupBox("Rotate and flip")
        f = QFormLayout(g)
        self.rot = QSpinBox()
        self.rot.setRange(-180, 180)
        self.rot.setSuffix("°")
        left90, right90 = QPushButton("↺ 90°"), QPushButton("↻ 90°")
        self.flip_h = QCheckBox("Flip left-right")
        self.flip_v = QCheckBox("Flip top-bottom")
        f.addRow("Angle", _row(self.rot, left90, right90))
        f.addRow(_row(self.flip_h, self.flip_v))
        right.addWidget(g)

        # crop
        g = QGroupBox("Crop (percent removed)")
        f = QFormLayout(g)
        self.crop = []
        for name in ("Left", "Top", "Right", "Bottom"):
            sp = QSpinBox()
            sp.setRange(0, 90)
            sp.setSuffix(" %")
            self.crop.append(sp)
        f.addRow(_row(QLabel("Left"), self.crop[0], QLabel("Right"), self.crop[2]))
        f.addRow(_row(QLabel("Top"), self.crop[1], QLabel("Bottom"), self.crop[3]))
        right.addWidget(g)

        # look
        g = QGroupBox("Look")
        f = QFormLayout(g)
        self.opacity = QSlider(Qt.Horizontal)
        self.opacity.setRange(5, 100)
        self.brightness = QSlider(Qt.Horizontal)
        self.brightness.setRange(-80, 80)
        self.contrast = QSlider(Qt.Horizontal)
        self.contrast.setRange(-80, 80)
        self.gray = QCheckBox("Black and white")
        self.border_on = QCheckBox("Border")
        self.border = _Colour(info["border"] or "#000000", self._changed)
        self.bw = QDoubleSpinBox()
        self.bw.setRange(0.25, 20)
        self.bw.setSingleStep(0.25)
        self.bw.setSuffix(" pt")
        f.addRow("Opacity", self.opacity)
        f.addRow("Brightness", self.brightness)
        f.addRow("Contrast", self.contrast)
        f.addRow(self.gray)
        f.addRow(_row(self.border_on, self.border, self.bw))
        right.addWidget(g)
        right.addStretch(1)

        row = QHBoxLayout()
        row.addStretch(1)
        cancel, ok = QPushButton("Cancel"), QPushButton("OK")
        ok.setObjectName("Primary")
        ok.setDefault(True)
        cancel.clicked.connect(self.reject)
        ok.clicked.connect(self._accept)
        row.addWidget(cancel)
        row.addWidget(ok)
        right.addLayout(row)

        # initial values
        l, t, r, b = info["crop"]
        for sp, v in zip(self.crop, (l, t, r, b)):
            sp.setValue(round(v * 100))
        self.rot.setValue(int(round(((info["rot"] + 180) % 360) - 180)))
        self.flip_h.setChecked(info["flip_h"])
        self.flip_v.setChecked(info["flip_v"])
        self.opacity.setValue(round(info["opacity"] * 100))
        self.brightness.setValue(int(info["brightness"]))
        self.contrast.setValue(int(info["contrast"]))
        self.gray.setChecked(info["gray"])
        self.border_on.setChecked(bool(info["border"]))
        self.bw.setValue(info["bw"])
        self._set_size_from_scale()
        self._loading = False

        self.w.valueChanged.connect(self._width_edited)
        self.h.valueChanged.connect(self._height_edited)
        for sp in self.crop:
            sp.valueChanged.connect(self._crop_edited)
        for wgt in (self.rot,):
            wgt.valueChanged.connect(self._changed)
        for cb in (self.flip_h, self.flip_v, self.gray, self.border_on):
            cb.toggled.connect(self._changed)
        for sl in (self.opacity, self.brightness, self.contrast):
            sl.valueChanged.connect(self._changed)
        self.bw.valueChanged.connect(self._changed)
        left90.clicked.connect(lambda: self._turn(-90))
        right90.clicked.connect(lambda: self._turn(90))
        reset.clicked.connect(self._original_size)
        self._preview()

    # ---- size handling
    def _kept(self):
        l, t, r, b = (sp.value() / 100 for sp in self.crop)
        return max(0.05, 1 - l - r), max(0.05, 1 - t - b)

    def _stretch(self):
        return self.info["stretch"]

    def _set_size_from_scale(self, stretch=None):
        kw, kh = self._kept()
        st = self._stretch() if stretch is None else stretch
        self._loading_size = True
        self.w.setValue(self.iw * kw * self.ppp / PT_PER_CM)
        self.h.setValue(self.ih * kh * st * self.ppp / PT_PER_CM)
        self._loading_size = False
        self._stretch_now = st
        self._note()

    def _width_edited(self, v):
        if self._loading or getattr(self, "_loading_size", False):
            return
        kw, kh = self._kept()
        self.ppp = v * PT_PER_CM / (self.iw * kw)
        if self.keep.isChecked():
            self._stretch_now = self._stretch_now
        self._loading_size = True
        self.h.setValue(self.ih * kh * self._stretch_now * self.ppp / PT_PER_CM)
        self._loading_size = False
        self._note()
        self._changed()

    def _height_edited(self, v):
        if self._loading or getattr(self, "_loading_size", False):
            return
        kw, kh = self._kept()
        if self.keep.isChecked():                         # the height drives the width
            self.ppp = v * PT_PER_CM / (self.ih * kh * self._stretch_now)
            self._loading_size = True
            self.w.setValue(self.iw * kw * self.ppp / PT_PER_CM)
            self._loading_size = False
        else:                                             # stretch the picture
            self._stretch_now = v * PT_PER_CM / (self.ih * kh * self.ppp)
        self._note()
        self._changed()

    def _crop_edited(self, *_):
        if self._loading:
            return
        self._set_size_from_scale(self._stretch_now)
        self._changed()

    def _original_size(self):
        self.ppp = 72 / 96                                # 96 pixels per inch
        self.keep.setChecked(True)
        self._set_size_from_scale(1.0)
        self._changed()

    def _turn(self, deg):
        v = (self.rot.value() + deg + 180) % 360 - 180
        self.rot.setValue(v)

    def _note(self):
        self.size_note.setText(f"Original picture: {self.iw} × {self.ih} pixels")

    # ---- preview and result
    def _props(self):
        return dict(rot=float(self.rot.value()), flip_h=self.flip_h.isChecked(), flip_v=self.flip_v.isChecked(),
                    crop=[sp.value() / 100 for sp in self.crop], opacity=self.opacity.value() / 100,
                    brightness=self.brightness.value(), contrast=self.contrast.value(), gray=self.gray.isChecked(),
                    border=self.border.color if self.border_on.isChecked() else None, bw=self.bw.value(),
                    stretch=self._stretch_now)

    def _changed(self, *_):
        if not self._loading:
            self._timer.start()

    def _preview(self):
        p = self._props()
        try:
            png = objfmt.preview_image(self.orig, dict(p, ppp=1.0, border=p["border"]), 420)
            pm = QPixmap()
            pm.loadFromData(png)
            if p["opacity"] < 1:
                faded = QPixmap(pm.size())
                faded.fill(Qt.transparent)
                from PySide6.QtGui import QPainter
                qp = QPainter(faded)
                qp.setOpacity(p["opacity"])
                qp.drawPixmap(0, 0, pm)
                qp.end()
                pm = faded
            self.pv.setPixmap(pm)
        except Exception as ex:
            self.pv.setText(f"Preview not available: {ex}")

    def _accept(self):
        kw, _kh = self._kept()
        self.changes = self._props()
        self.changes["width"] = self.w.value() * PT_PER_CM          # width of the cropped, unrotated picture
        self.accept()
