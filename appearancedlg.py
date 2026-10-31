"""The signature appearance window (styles, name, font, picture, details, look) and the draw-a-signature pad."""
import copy
import os

import pymupdf
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap)
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QDialog, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QRadioButton,
    QScrollArea, QSlider, QVBoxLayout, QWidget,
)

import appearance
import fonts
import stamp
import theme

PREVIEW_SIZES = [("Wide  (300 × 100)", (300, 100)), ("Standard  (260 × 100)", (260, 100)),
                 ("Large  (360 × 140)", (360, 140)), ("Tall  (200 × 110)", (200, 110))]


def pdf_to_pixmap(data, scale=3.0, dpr=2.0):
    doc = pymupdf.open("pdf", data)
    pix = doc[0].get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
    img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
    doc.close()
    pm = QPixmap.fromImage(img)
    pm.setDevicePixelRatio(dpr)
    return pm


def _label(text, name=None, wrap=False):
    lb = QLabel(text)
    if name:
        lb.setObjectName(name)
    lb.setWordWrap(wrap)
    return lb


class ColorButton(QPushButton):
    def __init__(self, color, on_change):
        super().__init__()
        self.color, self._cb = color, on_change
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(56, 28)
        self._paint()
        self.clicked.connect(self._pick)

    def set(self, color):
        self.color = color
        self._paint()

    def _paint(self):
        self.setStyleSheet(f"QPushButton {{ background:{self.color}; border:1px solid #888; border-radius:6px; }}")

    def _pick(self):
        c = QColorDialog.getColor(QColor(self.color), self, "Choose a colour")
        if c.isValid():
            self.set(c.name())
            self._cb(self.color)


# ───────────────────────────── draw a signature ─────────────────────────────

class _Canvas(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(560, 230)
        self.setCursor(Qt.CrossCursor)
        self.strokes = []              # [[QPointF]]
        self.color, self.pen_width = QColor("#14213D"), 3.2
        self._down = False

    def _path(self, pts):
        path = QPainterPath(pts[0])
        for a, b in zip(pts, pts[1:]):                        # smooth the line through the midpoints
            mid = QPointF((a.x() + b.x()) / 2, (a.y() + b.y()) / 2)
            path.quadTo(a, mid)
        path.lineTo(pts[-1])
        return path

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("#FFFFFF"))
        p.setPen(QPen(QColor("#CBD0D6"), 1, Qt.DashLine))
        p.drawLine(24, int(self.height() * 0.72), self.width() - 24, int(self.height() * 0.72))
        p.setPen(QColor("#A0A6AE"))
        if not self.strokes:
            p.drawText(self.rect(), Qt.AlignCenter, "Sign here with your mouse, trackpad, finger or pen")
        pen = QPen(self.color, self.pen_width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        for s in self.strokes:
            if len(s) == 1:
                p.drawPoint(s[0])
            else:
                p.drawPath(self._path(s))

    def mousePressEvent(self, e):
        self.strokes.append([e.position()])
        self._down = True
        self.update()

    def mouseMoveEvent(self, e):
        if self._down:
            self.strokes[-1].append(e.position())
            self.update()

    def mouseReleaseEvent(self, e):
        self._down = False

    def image(self):
        """The drawing on a transparent background, cropped to the ink, at 3x the on-screen size."""
        pts = [p for s in self.strokes for p in s]
        xs, ys = [p.x() for p in pts], [p.y() for p in pts]
        m = self.pen_width * 2
        box = QRectF(min(xs) - m, min(ys) - m, max(xs) - min(xs) + 2 * m, max(ys) - min(ys) + 2 * m)
        k = 3.0
        img = QImage(int(box.width() * k), int(box.height() * k), QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(k, k)
        p.translate(-box.topLeft())
        p.setPen(QPen(self.color, self.pen_width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        for s in self.strokes:
            p.drawPoint(s[0]) if len(s) == 1 else p.drawPath(self._path(s))
        p.end()
        return img


class DrawSignatureDialog(QDialog):
    """Draw a signature; `path` is the saved transparent PNG after accepting."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Draw your signature")
        self.path = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)
        lay.addWidget(_label("Use the mouse, a trackpad, a touch screen or a pen. The picture is saved with a "
                             "transparent background, so it blends into the page.", "Muted", wrap=True))
        self.canvas = _Canvas()
        lay.addWidget(self.canvas, alignment=Qt.AlignHCenter)
        row = QHBoxLayout()
        for text, color in (("Black", "#111111"), ("Blue", "#14213D"), ("Royal blue", "#1B3A8A"), ("Red", "#B71C1C")):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, c=color: self._color(c))
            row.addWidget(b)
        row.addSpacing(12)
        row.addWidget(QLabel("Thickness"))
        self.thick = QSlider(Qt.Horizontal)
        self.thick.setRange(12, 70)
        self.thick.setValue(32)
        self.thick.setFixedWidth(120)
        self.thick.valueChanged.connect(lambda v: (setattr(self.canvas, "pen_width", v / 10), self.canvas.update()))
        row.addWidget(self.thick)
        row.addStretch(1)
        undo = QPushButton("Undo")
        clear = QPushButton("Clear")
        undo.clicked.connect(lambda: (self.canvas.strokes and self.canvas.strokes.pop(), self.canvas.update()))
        clear.clicked.connect(lambda: (self.canvas.strokes.clear(), self.canvas.update()))
        row.addWidget(undo)
        row.addWidget(clear)
        lay.addLayout(row)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("Cancel")
        ok = QPushButton("Use this signature")
        ok.setObjectName("Primary")
        ok.setDefault(True)
        cancel.clicked.connect(self.reject)
        ok.clicked.connect(self._accept)
        row.addWidget(cancel)
        row.addWidget(ok)
        lay.addLayout(row)

    def _color(self, c):
        self.canvas.color = QColor(c)
        self.canvas.update()

    def _accept(self):
        if not self.canvas.strokes:
            return QMessageBox.information(self, "Draw your signature", "Draw your signature first.")
        dest = os.path.join(appearance.images_dir(), f"drawn_{os.urandom(4).hex()}.png")
        self.canvas.image().save(dest, "PNG")
        self.path = dest
        self.accept()


# ───────────────────────────── the appearance window ─────────────────────────────

class AppearanceDialog(QDialog):
    def __init__(self, parent, profile, info):
        super().__init__(parent)
        self.setWindowTitle("Signature appearance")
        self.setMinimumSize(1020, 720)
        self.p = appearance.normalized(profile)
        self.p["id"], self.p["name"] = profile.get("id", "custom"), profile.get("name", "Custom")
        self.info = info
        self.result_profile = None
        self._loading = False
        self._font_families = {}
        self._timer = QTimer(self, singleShot=True, interval=120)
        self._timer.timeout.connect(self._render)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 14)
        root.setSpacing(10)

        # style gallery
        root.addWidget(_label("STYLE", "PanelHeading"))
        self.gallery = QListWidget()
        self.gallery.setViewMode(QListWidget.IconMode)
        self.gallery.setFlow(QListWidget.LeftToRight)
        self.gallery.setWrapping(False)
        self.gallery.setMovement(QListWidget.Static)
        self.gallery.setIconSize(QSize(150, 52))
        self.gallery.setSpacing(6)
        self.gallery.setFixedHeight(112)
        self.gallery.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.gallery.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        for sid, name, desc in appearance.STYLES:
            it = QListWidgetItem(name)
            it.setData(Qt.UserRole, sid)
            it.setToolTip(desc)
            it.setTextAlignment(Qt.AlignHCenter)
            self.gallery.addItem(it)
        self.gallery.itemClicked.connect(lambda it: self._choose_style(it.data(Qt.UserRole)))
        root.addWidget(self.gallery)

        body = QHBoxLayout()
        body.setSpacing(16)
        root.addLayout(body, 1)

        # left: options
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(430)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        form = QVBoxLayout(inner)
        form.setContentsMargins(2, 2, 10, 2)
        form.setSpacing(12)
        scroll.setWidget(inner)
        body.addWidget(scroll)
        self._build_options(form)

        # right: preview
        right = QVBoxLayout()
        right.setSpacing(8)
        body.addLayout(right, 1)
        top = QHBoxLayout()
        top.addWidget(_label("PREVIEW", "PanelHeading"))
        top.addStretch(1)
        self.size_box = QComboBox()
        for text, size in PREVIEW_SIZES:
            self.size_box.addItem(text, size)
        self.size_box.currentIndexChanged.connect(self.changed)
        top.addWidget(self.size_box)
        right.addLayout(top)
        stage = QFrame()
        stage.setStyleSheet(f"background:{theme.tokens()['canvas']}; border-radius:12px;")
        sl = QVBoxLayout(stage)
        sl.setContentsMargins(20, 20, 20, 20)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setStyleSheet("background:#FFFFFF; border:1px solid #C9CDD2;")
        sl.addStretch(1)
        sl.addWidget(self.preview, alignment=Qt.AlignCenter)
        sl.addStretch(1)
        self.note = _label("", "Small", wrap=True)
        sl.addWidget(self.note)
        right.addWidget(stage, 1)
        right.addWidget(_label("The date and time are the moment you sign. A signature that is a picture of your "
                               "handwriting is a look only; the digital signature itself comes from your certificate.",
                               "Small", wrap=True))

        # buttons
        row = QHBoxLayout()
        self.save_btn = QPushButton("Save as preset…")
        self.del_btn = QPushButton("Delete preset")
        self.save_btn.clicked.connect(self._save_preset)
        self.del_btn.clicked.connect(self._delete_preset)
        row.addWidget(self.save_btn)
        row.addWidget(self.del_btn)
        row.addStretch(1)
        cancel = QPushButton("Cancel")
        ok = QPushButton("Use this appearance")
        ok.setObjectName("Primary")
        ok.setDefault(True)
        cancel.clicked.connect(self.reject)
        ok.clicked.connect(self._accept)
        row.addWidget(cancel)
        row.addWidget(ok)
        root.addLayout(row)

        self._load_into_controls()
        self._render()

    # ---------- building the options ----------
    def _section(self, form, title):
        form.addWidget(_label(title.upper(), "PanelHeading"))
        box = QFormLayout()
        box.setSpacing(8)
        box.setLabelAlignment(Qt.AlignLeft)
        form.addLayout(box)
        return box

    def _build_options(self, form):
        # presets
        sec = self._section(form, "Saved appearances")
        self.preset_box = QComboBox()
        self.preset_box.activated.connect(self._load_preset)
        sec.addRow(self.preset_box)

        # name
        sec = self._section(form, "Name")
        self.use_cert = QRadioButton(f"Use the name in my certificate  ({self.info['cert_name']})")
        self.use_custom = QRadioButton("Use this name instead:")
        self.custom_name = QLineEdit()
        self.custom_name.setPlaceholderText("e.g. Dr. Suhail Sheikh")
        sec.addRow(self.use_cert)
        sec.addRow(self.use_custom)
        sec.addRow(self.custom_name)
        self.use_cert.toggled.connect(self._name_changed)
        self.custom_name.textEdited.connect(lambda *_: (self.use_custom.setChecked(True), self._name_changed()))
        self.name_font = QComboBox()
        self.text_font = QComboBox()
        self._fill_fonts()
        self.name_font.activated.connect(lambda *_: self._set("name_font", self.name_font.currentData()))
        self.text_font.activated.connect(lambda *_: self._set("text_font", self.text_font.currentData()))
        add_font = QPushButton("Add a font file…")
        add_font.clicked.connect(self._add_font)
        sec.addRow("Name font", self.name_font)
        sec.addRow("Details font", self.text_font)
        sec.addRow(add_font)

        # picture
        sec = self._section(form, "Signature picture")
        self.pic = QLabel("No picture")
        self.pic.setFixedHeight(64)
        self.pic.setAlignment(Qt.AlignCenter)
        self.pic.setStyleSheet("background:#FFFFFF; border:1px dashed #AAB; color:#888;")
        sec.addRow(self.pic)
        row = QHBoxLayout()
        for text, slot in (("Choose picture…", self._choose_picture), ("Draw…", self._draw_picture),
                           ("Remove", self._remove_picture)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        w = QWidget()
        w.setLayout(row)
        row.setContentsMargins(0, 0, 0, 0)
        sec.addRow(w)
        sec.addRow(_label("Used by the “Image + details” and “Image only” styles, or beside any other style when “Signature picture” is ticked.",
                          "Small", wrap=True))

        # details
        sec = self._section(form, "Components")
        sec.addRow(_label("Tick what should appear in the signature, untick what should not. Add your own lines "
                          "at the bottom.", "Small", wrap=True))
        self.checks = {}
        for key, text in (("show_label", "Heading"), ("show_name", "Name"), ("show_picture", "Signature picture"),
                          ("show_date", "Date and time"), ("show_reason", "Reason"), ("show_location", "Location"),
                          ("show_contact", "Contact"), ("show_org", "Organisation (from certificate)"),
                          ("show_issuer", "Certifying authority (issuer)"),
                          ("show_serial", "Certificate serial number")):
            cb = QCheckBox(text)
            cb.toggled.connect(lambda on, k=key: self._set(k, on))
            self.checks[key] = cb
            sec.addRow(cb)
        self.label_edit = QLineEdit()
        self.label_edit.setPlaceholderText("Heading, e.g. Digitally signed by")
        self.label_edit.textEdited.connect(lambda v: self._set("label", v))
        sec.addRow("Heading text", self.label_edit)
        self.date_fmt = QComboBox()
        for fid, text in appearance.DATE_FORMATS:
            self.date_fmt.addItem(text, fid)
        self.date_fmt.activated.connect(lambda *_: self._set("date_format", self.date_fmt.currentData()))
        sec.addRow("Date format", self.date_fmt)
        self.custom_text = QPlainTextEdit()
        self.custom_text.setPlaceholderText("Extra lines, e.g. Authorised Signatory")
        self.custom_text.setFixedHeight(54)
        self.custom_text.textChanged.connect(lambda: self._set("custom_text", self.custom_text.toPlainText()))
        sec.addRow("Extra text", self.custom_text)

        # look
        sec = self._section(form, "Look")
        self.color = ColorButton(self.p["color"], lambda c: self._set("color", c))
        self.accent = ColorButton(self.p["accent"], lambda c: self._set("accent", c))
        sec.addRow("Text colour", self.color)
        sec.addRow("Accent colour", self.accent)
        self.border = QCheckBox("Draw a border")
        self.border.toggled.connect(lambda on: self._set("border", on))
        sec.addRow(self.border)
        self.background = QComboBox()
        for text, val in (("Transparent", "none"), ("White", "white"), ("Tinted with the accent colour", "tint")):
            self.background.addItem(text, val)
        self.background.activated.connect(lambda *_: self._set("background", self.background.currentData()))
        sec.addRow("Background", self.background)
        form.addStretch(1)

        # background mark
        sec = self._section(form, "Background behind the text")
        self.watermark = QComboBox()
        for text, val in (("None", "none"), ("The faint app logo", "app"), ("A picture of my choice, faint", "image")):
            self.watermark.addItem(text, val)
        self.watermark.activated.connect(self._watermark_changed)
        sec.addRow(self.watermark)
        self.bg_pic = QLabel("No background picture")
        self.bg_pic.setFixedHeight(56)
        self.bg_pic.setAlignment(Qt.AlignCenter)
        self.bg_pic.setStyleSheet("background:#FFFFFF; border:1px dashed #AAB; color:#888;")
        sec.addRow(self.bg_pic)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        for text, slot in (("Choose picture…", self._choose_bg), ("Remove", self._remove_bg)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        w = QWidget()
        w.setLayout(row)
        sec.addRow(w)
        self.bg_opacity = QSlider(Qt.Horizontal)
        self.bg_opacity.setRange(5, 70)
        self.bg_opacity.valueChanged.connect(lambda v: self._set("watermark_opacity", v))
        sec.addRow("Picture strength", self.bg_opacity)
        sec.addRow(_label("Without a background picture of its own, “A picture of my choice” uses your signature "
                          "picture.", "Small", wrap=True))
        form.addStretch(1)

    def _fill_fonts(self):
        for combo in (self.name_font, self.text_font):
            combo.clear()
        entries = fonts.all_fonts()
        for i, (key, label) in enumerate(entries):
            for combo in (self.name_font, self.text_font):
                combo.addItem(label, key)
                path = fonts.font_path(key)
                if path:                                       # show the font's name in its own typeface
                    if path not in self._font_families:
                        fid = QFontDatabase.addApplicationFont(path)
                        fam = QFontDatabase.applicationFontFamilies(fid)
                        self._font_families[path] = fam[0] if fam else None
                    fam = self._font_families[path]
                    if fam:
                        combo.setItemData(combo.count() - 1, QFont(fam, 15), Qt.FontRole)
        # the generic "a handwriting font" choice
        self.name_font.insertItem(3, "Handwriting (best available)", "script")

    # ---------- state ----------
    def _set(self, key, value):
        if self._loading:
            return
        self.p[key] = value
        self.changed()

    def changed(self, *_):
        self._timer.start()

    def _name_changed(self):
        if self._loading:
            return
        self.p["display_name"] = self.custom_name.text().strip() if self.use_custom.isChecked() else ""
        self.changed()

    def _choose_style(self, sid):
        """Switch style: take that style's look (fonts, colours, border) but keep the details the user chose."""
        keep = {k: self.p[k] for k in ("display_name", "image", "show_name", "show_label", "show_reason",
                                       "show_location", "show_contact", "show_org", "show_issuer", "show_serial",
                                       "show_date", "date_format", "custom_text", "watermark_image",
                                       "watermark_opacity")}
        d = appearance.style_defaults(sid)
        self.p.update(d)
        self.p.update(keep)
        self.p["id"], self.p["name"] = "custom", "Custom"
        self._load_into_controls()
        self._render()

    def _load_into_controls(self):
        self._loading = True
        p = self.p
        for i in range(self.gallery.count()):
            if self.gallery.item(i).data(Qt.UserRole) == p["style"]:
                self.gallery.setCurrentRow(i)
        (self.use_custom if p["display_name"] else self.use_cert).setChecked(True)
        self.custom_name.setText(p["display_name"])
        for combo, key in ((self.name_font, "name_font"), (self.text_font, "text_font")):
            i = combo.findData(p[key])
            combo.setCurrentIndex(i if i >= 0 else 0)
        self.label_edit.setText(p["label"])
        for key, cb in self.checks.items():
            cb.setChecked(bool(p[key]))
        self.date_fmt.setCurrentIndex(max(0, self.date_fmt.findData(p["date_format"])))
        self.custom_text.setPlainText(p["custom_text"])
        self.color.set(p["color"])
        self.accent.set(p["accent"])
        self.border.setChecked(bool(p["border"]))
        self.background.setCurrentIndex(max(0, self.background.findData(p["background"])))
        self.watermark.setCurrentIndex(max(0, self.watermark.findData(p["watermark"])))
        self.bg_opacity.setValue(int(p["watermark_opacity"]))
        self._show_picture()
        self._refresh_presets()
        self._loading = False

    def _refresh_presets(self):
        data = appearance.load()
        self.preset_box.clear()
        for pr in appearance.all_presets(data):
            self.preset_box.addItem(pr["name"] + ("" if pr["id"].startswith("builtin:") else "  (mine)"), pr["id"])
        i = self.preset_box.findData(self.p["id"])
        if i < 0:
            self.preset_box.insertItem(0, "Custom (not saved)", "custom")
            i = 0
        self.preset_box.setCurrentIndex(i)
        self.del_btn.setEnabled(self.p["id"].startswith("user:"))

    def _load_preset(self, *_):
        pid = self.preset_box.currentData()
        for pr in appearance.all_presets():
            if pr["id"] == pid:
                keep_image = self.p["image"]
                self.p = appearance.normalized(pr)
                self.p["id"], self.p["name"] = pr["id"], pr["name"]
                if not self.p["image"]:
                    self.p["image"] = keep_image
                self._load_into_controls()
                self._render()
                return

    # ---------- fonts and pictures ----------
    def _add_font(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose a font file", "", "Fonts (*.ttf *.otf *.ttc)")
        if not path:
            return
        try:
            key = fonts.add_user_font(path)
        except Exception as ex:
            return QMessageBox.warning(self, "Add a font", str(ex))
        self._loading = True
        self._fill_fonts()
        self.p["name_font"] = key
        self._loading = False
        self._load_into_controls()
        self._render()

    def _choose_picture(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose your signature picture", "",
                                              "Pictures (*.png *.jpg *.jpeg *.bmp *.tif *.tiff)")
        if path:
            try:
                self.p["image"] = appearance.import_image(path)
            except OSError as ex:
                return QMessageBox.warning(self, "Signature picture", str(ex))
            self.p["show_picture"] = True
            if self.p["style"] not in ("image_left", "image_only"):
                self.p["style"] = "image_left"
            self._load_into_controls()
            self._render()

    def _draw_picture(self):
        d = DrawSignatureDialog(self)
        if d.exec() == QDialog.Accepted and d.path:
            self.p["image"] = d.path
            self.p["show_picture"] = True
            if self.p["style"] not in ("image_left", "image_only"):
                self.p["style"] = "image_left"
            self._load_into_controls()
            self._render()

    def _remove_picture(self):
        self.p["image"] = ""
        self.p["show_picture"] = False
        self._load_into_controls()
        self._render()

    def _watermark_changed(self, *_):
        self._set("watermark", self.watermark.currentData())
        if self.watermark.currentData() == "image" and not self.p["watermark_image"] and not self.p["image"]:
            self._choose_bg()

    def _choose_bg(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose a background picture", "",
                                              "Pictures (*.png *.jpg *.jpeg *.bmp *.tif *.tiff)")
        if path:
            try:
                self.p["watermark_image"] = appearance.import_image(path)
            except OSError as ex:
                return QMessageBox.warning(self, "Background picture", str(ex))
            self.p["watermark"] = "image"
            self._load_into_controls()
            self._render()

    def _remove_bg(self):
        self.p["watermark_image"] = ""
        if self.p["watermark"] == "image" and not self.p["image"]:
            self.p["watermark"] = "none"
        self._load_into_controls()
        self._render()

    def _show_picture(self):
        img = self.p["image"]
        if img and os.path.exists(img):
            pm = QPixmap(img).scaled(300, 56, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self.pic.setPixmap(pm)
        else:
            self.pic.setPixmap(QPixmap())
            self.pic.setText("No picture")
        bg = self.p["watermark_image"]
        if bg and os.path.exists(bg):
            self.bg_pic.setPixmap(QPixmap(bg).scaled(300, 50, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            self.bg_pic.setPixmap(QPixmap())
            self.bg_pic.setText("No background picture")

    # ---------- rendering ----------
    def _render(self):
        w, h = self.size_box.currentData()
        try:
            self.preview.setPixmap(pdf_to_pixmap(stamp.render_profile(w, h, self.p, self.info), 4.8, 3.0))
            self.preview.setScaledContents(True)
            self.preview.setFixedSize(int(w * 1.6), int(h * 1.6))
            self.note.setText("")
            if self.p["style"] in ("image_left", "image_only") and not self.p["image"]:
                self.note.setText("This style needs a signature picture. Choose or draw one on the left; until then "
                                  "only the text is shown.")
        except Exception as ex:
            self.note.setText(f"Couldn't draw the preview: {ex}")
        self._render_gallery()

    def _render_gallery(self):
        for i in range(self.gallery.count()):
            it = self.gallery.item(i)
            prof = dict(self.p)
            prof.update(appearance.style_defaults(it.data(Qt.UserRole)))
            for k in ("display_name", "image", "show_name", "show_label", "show_reason", "show_location", "show_org",
                      "show_issuer", "show_serial", "show_date", "date_format", "watermark_image"):
                prof[k] = self.p[k]
            if prof["style"] in ("image_left", "image_only") and not prof["image"]:
                prof["image"] = ""
            try:
                pm = pdf_to_pixmap(stamp.render_profile(150, 52, prof, self.info), 2.0, 2.0)
                pm = pm.scaled(300, 104, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                pm.setDevicePixelRatio(2.0)
                it.setIcon(QIcon(pm))
            except Exception:
                pass

    # ---------- finishing ----------
    def _save_preset(self):
        name, ok = QInputDialog.getText(self, "Save appearance", "Name for this appearance:",
                                        text="" if self.p["id"].startswith("builtin") else self.p["name"])
        if ok and name.strip():
            saved = appearance.save_preset(self.p, name)
            self.p["id"], self.p["name"] = saved["id"], saved["name"]
            self._refresh_presets()

    def _delete_preset(self):
        if self.p["id"].startswith("user:") and QMessageBox.question(
                self, "Delete", f"Delete the saved appearance “{self.p['name']}”?",
                QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel) == QMessageBox.Yes:
            appearance.delete_preset(self.p["id"])
            self.p["id"], self.p["name"] = "custom", "Custom"
            self._refresh_presets()

    def _accept(self):
        self.result_profile = copy.deepcopy(self.p)
        self.accept()
