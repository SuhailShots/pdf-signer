"""Dialogs for the page, document and export operations. Each returns plain values (or None if cancelled)."""
import os
import re
from datetime import datetime

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
    QFormLayout, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMessageBox, QPlainTextEdit, QPushButton, QRadioButton, QSlider, QSpinBox, QVBoxLayout, QWidget,
)

import docops

MM = 72 / 25.4


def human_size(n):
    if n is None:
        return "—"
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:,.0f} {unit}" if unit == "bytes" else f"{n:,.1f} {unit}"
        n /= 1024


def pdf_date(s):
    """'D:20261014132100+05'30'' → '14 Oct 2026, 13:21'."""
    m = re.match(r"D:(\d{4})(\d{2})(\d{2})(\d{2})?(\d{2})?(\d{2})?", s or "")
    if not m:
        return s or "—"
    y, mo, d, h, mi, _ = (int(g) if g else 0 for g in m.groups())
    try:
        return datetime(y, mo or 1, d or 1, h, mi).strftime("%d %b %Y, %H:%M")
    except ValueError:
        return s


class ColorButton(QPushButton):
    def __init__(self, color="#000000", parent=None):
        super().__init__(parent)
        self.color = color
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedWidth(70)
        self._paint()
        self.clicked.connect(self._pick)

    def _paint(self):
        self.setStyleSheet(f"QPushButton {{ background:{self.color}; border:1px solid #888; border-radius:6px; "
                           f"min-height:22px; }}")

    def _pick(self):
        c = QColorDialog.getColor(QColor(self.color), self, "Choose a colour", QColorDialog.DontUseNativeDialog)
        if c.isValid():
            self.color = c.name()
            self._paint()


class _Base(QDialog):
    def __init__(self, parent, title, intro=None, width=460):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(width)
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(22, 20, 22, 16)
        self.root.setSpacing(12)
        if intro:
            lb = QLabel(intro)
            lb.setWordWrap(True)
            lb.setObjectName("Muted")
            self.root.addWidget(lb)
        self.form = QFormLayout()
        self.form.setSpacing(10)
        self.form.setLabelAlignment(Qt.AlignLeft)
        self.root.addLayout(self.form)
        self._buttons = None

    def buttons(self, ok="OK"):
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        b = bb.button(QDialogButtonBox.Ok)
        b.setText(ok)
        b.setObjectName("Primary")
        b.setDefault(True)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        self.root.addWidget(bb)
        self.ok_button = b
        return bb

    def run(self):
        return self.exec() == QDialog.Accepted


def _pages_row(count, current, remember=None):
    """A 'which pages' group: All / Current / Range. Returns (widget, getter -> list of 0-based pages)."""
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    all_ = QRadioButton(f"All ({count})")
    cur = QRadioButton(f"Current ({current + 1})")
    rng = QRadioButton("Pages")
    edit = QLineEdit()
    edit.setPlaceholderText("e.g. 1-3, 5")
    edit.setMinimumWidth(90)
    all_.setChecked(True)
    edit.textEdited.connect(lambda *_: rng.setChecked(True))
    for x in (all_, cur, rng):
        lay.addWidget(x)
    lay.addWidget(edit, 1)

    def get():
        if cur.isChecked():
            return [current]
        if rng.isChecked():
            return docops.parse_ranges(edit.text(), count)
        return list(range(count))

    return w, get


def _validated(dlg, getters):
    """Run getters; show their ValueError and keep the dialog open."""
    try:
        return [g() for g in getters]
    except ValueError as ex:
        QMessageBox.warning(dlg, "Check your entry", str(ex))
        return None


# ───────────────────────────── simple prompts ─────────────────────────────

def ask_text(parent, title, label, text="", multiline=False):
    if multiline:
        value, ok = QInputDialog.getMultiLineText(parent, title, label, text)
    else:
        value, ok = QInputDialog.getText(parent, title, label, QLineEdit.Normal, text)
    return value if ok else None


def ask_password(parent, name, retry=False):
    msg = f"“{name}” is protected. Enter the password to open it:"
    if retry:
        msg = "That password didn't work. Try again:"
    value, ok = QInputDialog.getText(parent, "Password required", msg, QLineEdit.Password)
    return value if ok else None


# ───────────────────────────── page operations ─────────────────────────────

def blank_page_dialog(parent, current, count):
    d = _Base(parent, "Insert blank pages")
    size = QComboBox()
    size.addItem("Same as the current page", None)
    for n in docops.PAGE_SIZES:
        size.addItem(n, n)
    num = QSpinBox()
    num.setRange(1, 200)
    where = QComboBox()
    for text, val in (("After the current page", current + 1), ("Before the current page", current),
                      ("At the start", 0), ("At the end", count)):
        where.addItem(text, val)
    d.form.addRow("Page size", size)
    d.form.addRow("Number of pages", num)
    d.form.addRow("Insert", where)
    d.buttons("Insert")
    if not d.run():
        return None
    return dict(size=size.currentData(), count=num.value(), at=where.currentData())


def crop_dialog(parent, current, count):
    d = _Base(parent, "Crop pages", "Trim the visible area of the pages. Nothing is deleted, the page just shows less.")
    spins = {}
    for k in ("Left", "Top", "Right", "Bottom"):
        s = QDoubleSpinBox()
        s.setRange(0, 500)
        s.setSuffix(" mm")
        s.setDecimals(1)
        spins[k] = s
        d.form.addRow(k, s)
    box, pages = _pages_row(count, current)
    d.form.addRow("Pages", box)
    d.buttons("Crop")
    while d.run():
        r = _validated(d, [pages])
        if r is None:
            continue
        return dict(pages=r[0], **{k.lower(): v.value() * MM for k, v in spins.items()})
    return None


def watermark_dialog(parent, current, count):
    d = _Base(parent, "Add watermark", width=480)
    text_r, img_r = QRadioButton("Text"), QRadioButton("Image")
    text_r.setChecked(True)
    row = QHBoxLayout()
    row.addWidget(text_r)
    row.addWidget(img_r)
    row.addStretch(1)
    d.form.addRow("Type", row)
    text = QLineEdit("CONFIDENTIAL")
    size = QSpinBox()
    size.setRange(8, 300)
    size.setValue(64)
    color = ColorButton("#B0B0B0")
    angle = QSpinBox()
    angle.setRange(-90, 90)
    angle.setValue(45)
    angle.setSuffix("°")
    opacity = QSlider(Qt.Horizontal)
    opacity.setRange(5, 100)
    opacity.setValue(40)
    img = QLineEdit()
    img.setPlaceholderText("Choose an image…")
    pick = QPushButton("Browse…")
    pick.clicked.connect(lambda: img.setText(QFileDialog.getOpenFileName(
        d, "Watermark image", "", "Images (*.png *.jpg *.jpeg *.bmp *.tif *.tiff)")[0] or img.text()))
    scale = QSpinBox()
    scale.setRange(5, 100)
    scale.setValue(50)
    scale.setSuffix(" % of page width")
    behind = QCheckBox("Place behind the page content")
    box, pages = _pages_row(count, current)
    d.form.addRow("Text", text)
    d.form.addRow("Font size", size)
    d.form.addRow("Colour", color)
    d.form.addRow("Angle", angle)
    ir = QHBoxLayout()
    ir.addWidget(img, 1)
    ir.addWidget(pick)
    d.form.addRow("Image", ir)
    d.form.addRow("Image size", scale)
    d.form.addRow("Opacity", opacity)
    d.form.addRow("", behind)
    d.form.addRow("Pages", box)
    d.buttons("Add watermark")
    while d.run():
        if img_r.isChecked() and not os.path.isfile(img.text()):
            QMessageBox.warning(d, "Check your entry", "Choose an image file.")
            continue
        if text_r.isChecked() and not text.text().strip():
            QMessageBox.warning(d, "Check your entry", "Enter the watermark text.")
            continue
        r = _validated(d, [pages])
        if r is None:
            continue
        return dict(kind="image" if img_r.isChecked() else "text", text=text.text(), size=size.value(),
                    color=color.color, angle=angle.value(), opacity=opacity.value() / 100, image=img.text(),
                    scale=scale.value() / 100, behind=behind.isChecked(), pages=r[0])
    return None


def header_footer_dialog(parent, current, count, name=""):
    d = _Base(parent, "Header and footer",
              "Leave a box empty to skip it. Use {page}, {pages}, {date} and {name} for the page number, "
              "page count, today's date and the file name.", width=560)
    grid = QGridLayout()
    edits = []
    for r, label in enumerate(("Header", "Footer")):
        grid.addWidget(QLabel(label), r + 1, 0)
        for c in range(3):
            e = QLineEdit()
            e.setPlaceholderText(("Left", "Centre", "Right")[c])
            grid.addWidget(e, r + 1, c + 1)
            edits.append(e)
    d.root.insertLayout(2, grid)
    size = QSpinBox()
    size.setRange(6, 36)
    size.setValue(10)
    margin = QDoubleSpinBox()
    margin.setRange(5, 100)
    margin.setValue(12.7)
    margin.setSuffix(" mm")
    start = QSpinBox()
    start.setRange(0, 9999)
    start.setValue(1)
    color = ColorButton("#000000")
    box, pages = _pages_row(count, current)
    d.form.addRow("Font size", size)
    d.form.addRow("Margin", margin)
    d.form.addRow("First page number", start)
    d.form.addRow("Colour", color)
    d.form.addRow("Pages", box)
    d.buttons("Apply")
    while d.run():
        if not any(e.text() for e in edits):
            QMessageBox.warning(d, "Check your entry", "Type something in at least one box.")
            continue
        r = _validated(d, [pages])
        if r is None:
            continue
        return dict(header=tuple(e.text() for e in edits[:3]), footer=tuple(e.text() for e in edits[3:]),
                    size=size.value(), margin=margin.value() * MM, start=start.value(), color=color.color,
                    pages=r[0], name=os.path.splitext(name)[0])
    return None


def bates_dialog(parent, current, count):
    d = _Base(parent, "Bates numbering",
              "Stamps a running reference number on each page, such as ACME-000001, for legal and records use.")
    prefix = QLineEdit()
    prefix.setPlaceholderText("e.g. ACME-")
    suffix = QLineEdit()
    start = QSpinBox()
    start.setRange(0, 99999999)
    start.setValue(1)
    digits = QSpinBox()
    digits.setRange(1, 12)
    digits.setValue(6)
    pos = QComboBox()
    for text, val in (("Bottom right", "bottom-right"), ("Bottom centre", "bottom-center"),
                      ("Bottom left", "bottom-left"), ("Top right", "top-right"), ("Top centre", "top-center"),
                      ("Top left", "top-left")):
        pos.addItem(text, val)
    size = QSpinBox()
    size.setRange(6, 36)
    size.setValue(10)
    preview = QLabel()
    preview.setObjectName("Muted")

    def show(*_):
        preview.setText(f"First page: {prefix.text()}{start.value():0{digits.value()}d}{suffix.text()}")

    for w in (prefix, suffix):
        w.textChanged.connect(show)
    start.valueChanged.connect(show)
    digits.valueChanged.connect(show)
    show()
    box, pages = _pages_row(count, current)
    d.form.addRow("Prefix", prefix)
    d.form.addRow("Suffix", suffix)
    d.form.addRow("First number", start)
    d.form.addRow("Digits", digits)
    d.form.addRow("", preview)
    d.form.addRow("Position", pos)
    d.form.addRow("Font size", size)
    d.form.addRow("Pages", box)
    d.buttons("Add numbers")
    while d.run():
        r = _validated(d, [pages])
        if r is None:
            continue
        return dict(prefix=prefix.text(), suffix=suffix.text(), start=start.value(), digits=digits.value(),
                    position=pos.currentData(), size=size.value(), pages=r[0])
    return None


def background_dialog(parent, current, count):
    d = _Base(parent, "Page background", "Fills the page behind the existing content with a colour.")
    color = ColorButton("#FFF8DC")
    box, pages = _pages_row(count, current)
    d.form.addRow("Colour", color)
    d.form.addRow("Pages", box)
    d.buttons("Apply")
    while d.run():
        r = _validated(d, [pages])
        if r is None:
            continue
        return dict(color=color.color, pages=r[0])
    return None


def page_numbers_dialog(parent, current, count):
    d = _Base(parent, "Add page numbers")
    pos = QComboBox()
    for text, val in (("Bottom centre", "bottom-center"), ("Bottom right", "bottom-right"),
                      ("Bottom left", "bottom-left"), ("Top centre", "top-center"), ("Top right", "top-right"),
                      ("Top left", "top-left")):
        pos.addItem(text, val)
    fmt = QComboBox()
    fmt.setEditable(True)
    fmt.addItems(["{page}", "Page {page}", "Page {page} of {pages}", "- {page} -", "{page} / {pages}"])
    start = QSpinBox()
    start.setRange(0, 9999)
    start.setValue(1)
    size = QSpinBox()
    size.setRange(6, 36)
    size.setValue(10)
    box, pages = _pages_row(count, current)
    d.form.addRow("Position", pos)
    d.form.addRow("Format", fmt)
    d.form.addRow("First number", start)
    d.form.addRow("Font size", size)
    d.form.addRow("Pages", box)
    d.buttons("Add numbers")
    while d.run():
        r = _validated(d, [pages])
        if r is None:
            continue
        return dict(position=pos.currentData(), fmt=fmt.currentText() or "{page}", start=start.value(),
                    size=size.value(), pages=r[0])
    return None


def extract_dialog(parent, current, count):
    d = _Base(parent, "Extract pages", "Save the chosen pages as a new PDF. The open document is not changed.")
    box, pages = _pages_row(count, current)
    d.form.addRow("Pages", box)
    d.buttons("Extract…")
    while d.run():
        r = _validated(d, [pages])
        if r is not None:
            return r[0]
    return None


def insert_pages_dialog(parent, current, count):
    path, _ = QFileDialog.getOpenFileName(parent, "Choose the PDF to insert pages from", "", "PDF documents (*.pdf)")
    if not path:
        return None
    d = _Base(parent, "Insert pages", f"Insert pages from “{os.path.basename(path)}”.")
    which = QLineEdit()
    which.setPlaceholderText("All pages, or e.g. 1-3, 5")
    where = QComboBox()
    for text, val in (("After the current page", current + 1), ("Before the current page", current),
                      ("At the start", 0), ("At the end", count)):
        where.addItem(text, val)
    d.form.addRow("Pages to insert", which)
    d.form.addRow("Insert", where)
    d.buttons("Insert")
    return dict(path=path, which=which.text().strip(), at=where.currentData()) if d.run() else None


# ───────────────────────────── file-level operations ─────────────────────────────

class _FileList(QListWidget):
    def __init__(self):
        super().__init__()
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setMinimumHeight(170)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)

    def paths(self):
        return [self.item(i).data(Qt.UserRole) for i in range(self.count())]

    def add(self, paths):
        have = set(self.paths())
        for p in paths:
            if p not in have:
                it = QListWidgetItem(os.path.basename(p))
                it.setData(Qt.UserRole, p)
                it.setToolTip(p)
                self.addItem(it)

    def move(self, d):
        rows = sorted(self.row(i) for i in self.selectedItems())
        for r in (rows if d < 0 else reversed(rows)):
            if 0 <= r + d < self.count():
                self.insertItem(r + d, self.takeItem(r))
                self.item(r + d).setSelected(True)


def _file_list_block(d, filters, add_text="Add files…"):
    lst = _FileList()
    row = QHBoxLayout()
    add = QPushButton(add_text)
    rm = QPushButton("Remove")
    up = QPushButton("Move up")
    down = QPushButton("Move down")
    add.clicked.connect(lambda: lst.add(QFileDialog.getOpenFileNames(d, add_text, "", filters)[0]))
    rm.clicked.connect(lambda: [lst.takeItem(lst.row(i)) for i in lst.selectedItems()])
    up.clicked.connect(lambda: lst.move(-1))
    down.clicked.connect(lambda: lst.move(1))
    for b in (add, rm, up, down):
        row.addWidget(b)
    row.addStretch(1)
    d.root.insertWidget(1, lst)
    d.root.insertLayout(2, row)
    return lst


def merge_dialog(parent, start_paths=()):
    d = _Base(parent, "Combine files", "Add the PDFs (or images) to combine, then put them in order. "
                                       "Drag to reorder.", width=520)
    lst = _file_list_block(d, "PDF and images (*.pdf *.png *.jpg *.jpeg *.bmp *.tif *.tiff)")
    lst.add(start_paths)
    marks = QCheckBox("Add a bookmark for each file")
    marks.setChecked(True)
    d.root.insertWidget(3, marks)
    d.buttons("Combine…")
    while d.run():
        if len(lst.paths()) < 2:
            QMessageBox.warning(d, "Combine files", "Add at least two files.")
            continue
        return dict(paths=lst.paths(), bookmarks=marks.isChecked())
    return None


def images_to_pdf_dialog(parent):
    d = _Base(parent, "Create PDF from images", "One image per page, in this order. Drag to reorder.", width=520)
    lst = _file_list_block(d, "Images (*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.gif)", "Add images…")
    size = QComboBox()
    size.addItem("Same as the image", "fit")
    for n in docops.PAGE_SIZES:
        size.addItem(n, n)
    margin = QDoubleSpinBox()
    margin.setRange(0, 50)
    margin.setSuffix(" mm")
    d.form.addRow("Page size", size)
    d.form.addRow("Margin", margin)
    d.buttons("Create…")
    while d.run():
        if not lst.paths():
            QMessageBox.warning(d, "Create PDF", "Add at least one image.")
            continue
        return dict(paths=lst.paths(), size=size.currentData(), margin=margin.value() * MM)
    return None


def split_dialog(parent, count, has_bookmarks, folder, base):
    d = _Base(parent, "Split document", f"Split the {count} pages into several PDF files.", width=500)
    every, ranges, marks = QRadioButton("Every"), QRadioButton("By page ranges"), QRadioButton("By top-level bookmarks")
    every.setChecked(True)
    n = QSpinBox()
    n.setRange(1, max(1, count))
    n.setValue(1)
    n.setSuffix(" page(s) per file")
    r = QLineEdit()
    r.setPlaceholderText("e.g. 1-3, 4-6, 7")
    marks.setEnabled(has_bookmarks)
    if not has_bookmarks:
        marks.setToolTip("This document has no bookmarks")
    row = QHBoxLayout()
    row.addWidget(every)
    row.addWidget(n)
    row.addStretch(1)
    d.root.insertLayout(1, row)
    rrow = QHBoxLayout()
    rrow.addWidget(ranges)
    rrow.addWidget(r, 1)
    d.root.insertLayout(2, rrow)
    d.root.insertWidget(3, marks)
    out = QLineEdit(folder)
    pick = QPushButton("Browse…")
    pick.clicked.connect(lambda: out.setText(QFileDialog.getExistingDirectory(d, "Save the files in", out.text())
                                             or out.text()))
    orow = QHBoxLayout()
    orow.addWidget(out, 1)
    orow.addWidget(pick)
    d.form.addRow("Save in", orow)
    r.textEdited.connect(lambda *_: ranges.setChecked(True))
    d.buttons("Split")
    while d.run():
        try:
            if ranges.isChecked():
                parts = [(p[0], p[-1]) for p in (docops.parse_ranges(x, count) for x in re.split(r"\s*,\s*", r.text().strip()) if x)]
                mode = dict(mode="ranges", ranges=parts)
            elif marks.isChecked():
                mode = dict(mode="bookmarks")
            else:
                mode = dict(mode="every", n=n.value())
        except ValueError as ex:
            QMessageBox.warning(d, "Check your entry", str(ex))
            continue
        return dict(out_dir=out.text() or folder, base=base, **mode)
    return None


def export_images_dialog(parent, current, count):
    d = _Base(parent, "Export pages as images")
    fmt = QComboBox()
    for text, val in (("PNG (lossless)", "png"), ("JPEG (smaller)", "jpeg"), ("TIFF", "tiff")):
        fmt.addItem(text, val)
    dpi = QComboBox()
    for v in (72, 96, 150, 200, 300, 600):
        dpi.addItem(f"{v} dpi", v)
    dpi.setCurrentIndex(2)
    q = QSpinBox()
    q.setRange(10, 100)
    q.setValue(90)
    q.setSuffix(" % (JPEG quality)")
    box, pages = _pages_row(count, current)
    d.form.addRow("Format", fmt)
    d.form.addRow("Resolution", dpi)
    d.form.addRow("Quality", q)
    d.form.addRow("Pages", box)
    d.buttons("Export…")
    while d.run():
        r = _validated(d, [pages])
        if r is not None:
            return dict(fmt=fmt.currentData(), dpi=dpi.currentData(), quality=q.value(), pages=r[0])
    return None


# ───────────────────────────── protection and optimisation ─────────────────────────────

def protect_dialog(parent):
    d = _Base(parent, "Protect with a password",
              "The saved copy is encrypted with AES-256. Without the password nobody can open it.")
    user = QLineEdit()
    user.setEchoMode(QLineEdit.Password)
    user.setPlaceholderText("Needed to open the document")
    again = QLineEdit()
    again.setEchoMode(QLineEdit.Password)
    owner = QLineEdit()
    owner.setEchoMode(QLineEdit.Password)
    owner.setPlaceholderText("Optional: lets you lift the restrictions below")
    d.form.addRow("Open password", user)
    d.form.addRow("Confirm", again)
    d.form.addRow("Permissions password", owner)
    perms = {}
    for key, text in (("print", "Allow printing"), ("copy", "Allow copying text and images"),
                      ("edit", "Allow editing and page changes"), ("annotate", "Allow comments"),
                      ("forms", "Allow filling in forms")):
        cb = QCheckBox(text)
        cb.setChecked(True)
        perms[key] = cb
        d.root.addWidget(cb)
    d.buttons("Save protected copy…")
    while d.run():
        if not user.text() and not owner.text():
            QMessageBox.warning(d, "Protect", "Enter a password.")
        elif user.text() != again.text():
            QMessageBox.warning(d, "Protect", "The two passwords don't match.")
        else:
            return dict(user_pw=user.text(), owner_pw=owner.text(),
                        **{f"allow_{k}": v.isChecked() for k, v in perms.items()})
    return None


OPTIMIZE_PRESETS = [
    ("Light: tidy up only, images unchanged", dict(image_dpi=None, jpeg_quality=None)),
    ("Balanced: images at 150 dpi", dict(image_dpi=150, jpeg_quality=75)),
    ("Small: images at 96 dpi", dict(image_dpi=96, jpeg_quality=65)),
    ("Smallest: images at 72 dpi", dict(image_dpi=72, jpeg_quality=50)),
]


def optimize_dialog(parent, size_bytes):
    d = _Base(parent, "Reduce file size", f"Current size: {human_size(size_bytes)}. A smaller copy is saved; "
                                          "the open document stays as it is.", width=520)
    radios = []
    for i, (text, _) in enumerate(OPTIMIZE_PRESETS):
        rb = QRadioButton(text)
        rb.setChecked(i == 1)
        radios.append(rb)
        d.root.addWidget(rb)
    scrub = QCheckBox("Also remove hidden information (properties, scripts, attachments)")
    d.root.addWidget(scrub)
    d.buttons("Save smaller copy…")
    if not d.run():
        return None
    preset = OPTIMIZE_PRESETS[[r.isChecked() for r in radios].index(True)][1]
    return dict(scrub=scrub.isChecked(), **preset)


# ───────────────────────────── properties, links, redaction ─────────────────────────────

def properties_dialog(parent, info, editable=True):
    d = _Base(parent, "Document properties", width=520)
    fields = {}
    for key, label in (("title", "Title"), ("author", "Author"), ("subject", "Subject"), ("keywords", "Keywords")):
        e = QLineEdit(info.get(key, ""))
        e.setReadOnly(not editable)
        fields[key] = e
        d.form.addRow(label, e)
    line = QLabel()
    line.setFrameShape(QLabel.HLine)
    d.root.addWidget(line)
    grid = QFormLayout()
    grid.setSpacing(6)
    rows = [("Pages", str(info["pages"])), ("Page size", info["page_size"]), ("PDF version", info["version"] or "—"),
            ("File size", human_size(info.get("size"))), ("Created", pdf_date(info["created"])),
            ("Modified", pdf_date(info["modified"])), ("Created with", info["creator"] or "—"),
            ("PDF produced by", info["producer"] or "—"), ("Fillable form", "Yes" if info["form"] else "No"),
            ("Password protected", "Yes" if info["encrypted"] else "No"), ("Permissions", info["permissions"]),
            ("Digital signatures", str(info.get("signatures", 0)))]
    for k, v in rows:
        lb = QLabel(v)
        lb.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lb.setWordWrap(True)
        grid.addRow(k, lb)
    d.root.addLayout(grid)
    d.buttons("Save changes" if editable else "Close")
    if not editable:
        d.root.itemAt(d.root.count() - 1).widget().button(QDialogButtonBox.Cancel).hide()
    if not d.run() or not editable:
        return None
    return {k: v.text() for k, v in fields.items()}


def link_dialog(parent, count):
    d = _Base(parent, "Add link", "Make this area clickable.")
    web = QRadioButton("Open a web address")
    page = QRadioButton("Go to a page")
    web.setChecked(True)
    url = QLineEdit("https://")
    pg = QSpinBox()
    pg.setRange(1, count)
    url.textEdited.connect(lambda *_: web.setChecked(True))
    pg.valueChanged.connect(lambda *_: page.setChecked(True))
    d.form.addRow(web, url)
    d.form.addRow(page, pg)
    d.buttons("Add link")
    if not d.run():
        return None
    return dict(uri=url.text().strip()) if web.isChecked() else dict(page_no=pg.value() - 1)


def redact_text_dialog(parent):
    d = _Base(parent, "Find and mark text for redaction",
              "Every match is marked with a black box. Nothing is removed until you choose "
              "Apply Redactions.")
    text = QLineEdit()
    text.setPlaceholderText("Text to find, e.g. a name or account number")
    d.form.addRow("Find", text)
    d.buttons("Mark all matches")
    while d.run():
        if text.text().strip():
            return text.text().strip()
        QMessageBox.warning(d, "Redact", "Enter the text to look for.")
    return None


def form_field_dialog(parent):
    d = _Base(parent, "Add form field")
    kind = QComboBox()
    for text, val in (("Text field", "text"), ("Check box", "checkbox"), ("Drop-down list", "combobox")):
        kind.addItem(text, val)
    name = QLineEdit()
    name.setPlaceholderText("Unique name, e.g. full_name")
    choices = QLineEdit()
    choices.setPlaceholderText("Options separated by commas")
    d.form.addRow("Type", kind)
    d.form.addRow("Name", name)
    d.form.addRow("Options", choices)
    d.buttons("Add field")
    while d.run():
        if not name.text().strip():
            QMessageBox.warning(d, "Form field", "Give the field a name.")
            continue
        return dict(kind=kind.currentData(), name=name.text().strip(),
                    choices=[c.strip() for c in choices.text().split(",") if c.strip()])
    return None


def ocr_dialog(parent, current, count, engine_label, languages, default_language):
    d = _Base(parent, "Recognize text (OCR)",
              f"Reads the text in scanned pages with {engine_label} and adds it invisibly behind the picture, so "
              "you can search, select and copy it. The pages look exactly the same.", width=500)
    box, pages = _pages_row(count, current)
    lang = QComboBox()
    for label, code in languages:
        lang.addItem(label, code)
    i = lang.findData(default_language)
    lang.setCurrentIndex(max(0, i))
    quality = QComboBox()
    for text, val in (("Standard (200 dpi)", 200), ("High (300 dpi)", 300), ("Highest (400 dpi, slower)", 400)):
        quality.addItem(text, val)
    quality.setCurrentIndex(1)
    skip = QCheckBox("Skip pages that already have selectable text")
    skip.setChecked(True)
    d.form.addRow("Pages", box)
    d.form.addRow("Language", lang)
    d.form.addRow("Quality", quality)
    d.root.insertWidget(2, skip)
    d.buttons("Recognize")
    while d.run():
        r = _validated(d, [pages])
        if r is not None:
            return dict(pages=r[0], language=lang.currentData(), dpi=quality.currentData(), skip_text=skip.isChecked())
    return None
