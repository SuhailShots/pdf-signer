"""The Print dialog: printer, copies, pages, paper, sizing, orientation and a live preview."""
import os

from PySide6.QtCore import QMarginsF, QSettings, QSizeF, Qt, QTimer
from PySide6.QtGui import QPageLayout, QPageSize, QPixmap
from PySide6.QtPrintSupport import QPageSetupDialog, QPrintDialog, QPrinter, QPrinterInfo
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QRadioButton, QSpinBox, QVBoxLayout, QWidget,
)

import icons
import printing
import theme

PDF_TARGET = "__pdf__"


def _label(text, name=None, wrap=False):
    lb = QLabel(text)
    if name:
        lb.setObjectName(name)
    lb.setWordWrap(wrap)
    return lb


def _section(title):
    box = QVBoxLayout()
    box.setSpacing(6)
    box.addWidget(_label(title.upper(), "PanelHeading"))
    return box


class PrintDialog(QDialog):
    def __init__(self, parent, doc, current_page, printer: QPrinter, doc_name=""):
        super().__init__(parent)
        self.doc, self.current_page, self.printer, self.doc_name = doc, current_page, printer, doc_name
        self.setWindowTitle("Print")
        self.setMinimumSize(900, 640)
        self.options = None
        self.pdf_path = None
        self.sheet = 0
        s = QSettings()
        self._preview_timer = QTimer(self, singleShot=True, interval=120)
        self._preview_timer.timeout.connect(self.update_preview)

        root = QHBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 16)
        root.setSpacing(22)
        left = QVBoxLayout()
        left.setSpacing(16)
        root.addLayout(left, 0)

        # Printer
        sec = _section("Printer")
        self.printer_box = QComboBox()
        self.printer_box.setMinimumWidth(320)
        default = QPrinterInfo.defaultPrinterName()
        for name in QPrinterInfo.availablePrinterNames():
            self.printer_box.addItem(name.replace("_", " "), name)
        self.printer_box.addItem("Save as PDF…", PDF_TARGET)
        last = s.value("print/printer", default)
        idx = self.printer_box.findData(last if last else default)
        self.printer_box.setCurrentIndex(idx if idx >= 0 else 0)
        self.props_btn = QPushButton("Printer options…")
        self.props_btn.setToolTip("The system print dialog, with every option your printer driver offers")
        self.props_btn.clicked.connect(self.system_dialog)
        sec.addWidget(self.printer_box)
        row = QHBoxLayout()
        row.addWidget(_label("Copies"))
        self.copies = QSpinBox()
        self.copies.setRange(1, 999)
        row.addWidget(self.copies)
        self.collate = QCheckBox("Collate")
        self.collate.setChecked(True)
        row.addWidget(self.collate)
        row.addStretch(1)
        row.addWidget(self.props_btn)
        sec.addLayout(row)
        left.addLayout(sec)

        # Pages
        n = len(doc)
        sec = _section("Pages to print")
        self.pg_all = QRadioButton(f"All  ({n} page{'s' if n > 1 else ''})")
        self.pg_current = QRadioButton(f"Current page  ({current_page + 1})")
        self.pg_range = QRadioButton("Pages")
        self.range_edit = QLineEdit()
        self.range_edit.setPlaceholderText(f"e.g. 1-3, 5  (1–{n})")
        self.range_edit.textEdited.connect(lambda *_: self.pg_range.setChecked(True))
        self.pg_all.setChecked(True)
        grp = QButtonGroup(self)
        for b in (self.pg_all, self.pg_current, self.pg_range):
            grp.addButton(b)
        sec.addWidget(self.pg_all)
        sec.addWidget(self.pg_current)
        r = QHBoxLayout()
        r.addWidget(self.pg_range)
        r.addWidget(self.range_edit, 1)
        sec.addLayout(r)
        self.reverse = QCheckBox("Reverse order")
        sec.addWidget(self.reverse)
        self.range_error = _label("", "Small", wrap=True)
        self.range_error.setStyleSheet(f"color:{theme.tokens()['danger']};")
        self.range_error.hide()
        sec.addWidget(self.range_error)
        left.addLayout(sec)

        # Paper, sizing and orientation
        sec = _section("Paper and layout")
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        self.paper_box = QComboBox()
        grid.addWidget(_label("Paper size"), 0, 0)
        grid.addWidget(self.paper_box, 0, 1)
        self.orient_box = QComboBox()
        for text, val in (("Auto (portrait/landscape)", printing.AUTO), ("Portrait", printing.PORTRAIT),
                          ("Landscape", printing.LANDSCAPE)):
            self.orient_box.addItem(text, val)
        self.orient_box.setCurrentIndex(max(0, self.orient_box.findData(s.value("print/orientation", printing.AUTO))))
        grid.addWidget(_label("Orientation"), 1, 0)
        grid.addWidget(self.orient_box, 1, 1)
        self.duplex_box = QComboBox()
        grid.addWidget(_label("Two-sided"), 2, 0)
        grid.addWidget(self.duplex_box, 2, 1)
        grid.setColumnStretch(1, 1)
        sec.addLayout(grid)
        setup = QPushButton("Page Setup… (paper size and margins)")
        setup.clicked.connect(self.page_setup)
        sec.addWidget(setup)
        left.addLayout(sec)

        sec = _section("Page sizing")
        self.sz_fit = QRadioButton("Fit to printable area")
        self.sz_actual = QRadioButton("Actual size")
        self.sz_shrink = QRadioButton("Shrink oversized pages")
        self.sz_custom = QRadioButton("Custom scale")
        self.scale = QDoubleSpinBox()
        self.scale.setRange(10, 400)
        self.scale.setDecimals(0)
        self.scale.setSuffix(" %")
        self.scale.setValue(float(s.value("print/scale", 100)))
        self.scale.valueChanged.connect(lambda *_: self.sz_custom.setChecked(True))
        g2 = QButtonGroup(self)
        self._sizing = {printing.FIT: self.sz_fit, printing.ACTUAL: self.sz_actual,
                        printing.SHRINK: self.sz_shrink, printing.CUSTOM: self.sz_custom}
        for b in self._sizing.values():
            g2.addButton(b)
        self._sizing.get(s.value("print/sizing", printing.FIT), self.sz_fit).setChecked(True)
        sec.addWidget(self.sz_fit)
        sec.addWidget(self.sz_actual)
        sec.addWidget(self.sz_shrink)
        r = QHBoxLayout()
        r.addWidget(self.sz_custom)
        r.addWidget(self.scale)
        r.addStretch(1)
        sec.addLayout(r)
        self.grayscale = QCheckBox("Print in grayscale (black and white)")
        self.grayscale.setChecked(s.value("print/grayscale", "false") == "true")
        sec.addWidget(self.grayscale)
        left.addLayout(sec)
        left.addStretch(1)

        # Preview
        right = QVBoxLayout()
        right.setSpacing(10)
        root.addLayout(right, 1)
        right.addWidget(_label("PREVIEW", "PanelHeading"))
        stage = QFrame()
        stage.setObjectName("PrintStage")
        stage.setStyleSheet(f"#PrintStage {{ background:{theme.tokens()['canvas']}; border-radius:12px; }}")
        sl = QVBoxLayout(stage)
        sl.setContentsMargins(16, 16, 16, 16)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(380, 420)
        sl.addWidget(self.preview, 1)
        right.addWidget(stage, 1)
        nav = QHBoxLayout()
        t = theme.tokens()
        self.prev_btn = QPushButton()
        self.prev_btn.setIcon(icons.icon("chev_left", t["icon"], size=16))
        self.next_btn = QPushButton()
        self.next_btn.setIcon(icons.icon("chev_right", t["icon"], size=16))
        self.prev_btn.clicked.connect(lambda: self._step(-1))
        self.next_btn.clicked.connect(lambda: self._step(1))
        self.sheet_label = _label("", "Muted")
        self.paper_label = _label("", "Small")
        nav.addWidget(self.prev_btn)
        nav.addWidget(self.sheet_label)
        nav.addWidget(self.next_btn)
        nav.addStretch(1)
        nav.addWidget(self.paper_label)
        right.addLayout(nav)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        self.print_btn = QPushButton("Print")
        self.print_btn.setObjectName("Primary")
        self.print_btn.setDefault(True)
        self.print_btn.setIcon(icons.icon("print", "#FFFFFF", size=16))
        self.print_btn.clicked.connect(self.accept_print)
        buttons.addWidget(cancel)
        buttons.addWidget(self.print_btn)
        right.addLayout(buttons)

        self.printer_box.currentIndexChanged.connect(self._printer_changed)
        for w in (self.pg_all, self.pg_current, self.pg_range, self.reverse, self.sz_fit, self.sz_actual,
                  self.sz_shrink, self.sz_custom, self.grayscale):
            w.toggled.connect(self._changed)
        for w in (self.orient_box, self.paper_box, self.duplex_box):
            w.currentIndexChanged.connect(self._changed)
        self.range_edit.textChanged.connect(self._changed)
        self.scale.valueChanged.connect(self._changed)
        self._printer_changed()

    # ---------- printer / paper ----------
    def _target(self):
        return self.printer_box.currentData()

    def _printer_changed(self, *_):
        target = self._target()
        self.props_btn.setEnabled(target != PDF_TARGET)
        self.copies.setEnabled(target != PDF_TARGET)
        info = QPrinterInfo.printerInfo(target) if target != PDF_TARGET else QPrinterInfo()
        sizes = info.supportedPageSizes() if not info.isNull() else []
        if not sizes:
            sizes = [QPageSize(QPageSize.A4), QPageSize(QPageSize.Letter), QPageSize(QPageSize.Legal),
                     QPageSize(QPageSize.A3), QPageSize(QPageSize.A5)]
        current = self.printer.pageLayout().pageSize()
        preferred = current if current.isValid() else (info.defaultPageSize() if not info.isNull() else sizes[0])
        self.paper_box.blockSignals(True)
        self.paper_box.clear()
        for ps in sizes:
            self.paper_box.addItem(ps.name(), ps)
        i = next((n for n, ps in enumerate(sizes) if ps.isEquivalentTo(preferred)), 0)
        self.paper_box.setCurrentIndex(i)
        self.paper_box.blockSignals(False)
        self.duplex_box.blockSignals(True)
        self.duplex_box.clear()
        self.duplex_box.addItem("Off", QPrinter.DuplexNone)
        modes = info.supportedDuplexModes() if not info.isNull() else []
        if any(m.name == "DuplexLongSide" for m in modes):
            self.duplex_box.addItem("Flip on long edge", QPrinter.DuplexLongSide)
        if any(m.name == "DuplexShortSide" for m in modes):
            self.duplex_box.addItem("Flip on short edge", QPrinter.DuplexShortSide)
        self.duplex_box.setEnabled(self.duplex_box.count() > 1)
        self.duplex_box.blockSignals(False)
        self._changed()

    def _apply_to_printer(self):
        target = self._target()
        if target == PDF_TARGET:
            self.printer.setOutputFormat(QPrinter.PdfFormat)
        else:
            self.printer.setOutputFormat(QPrinter.NativeFormat)
            self.printer.setPrinterName(target)
        ps = self.paper_box.currentData()
        if ps is not None:
            self.printer.setPageSize(ps)
        o = self.orient_box.currentData()
        self.printer.setPageOrientation(QPageLayout.Landscape if o == printing.LANDSCAPE else QPageLayout.Portrait)
        self.printer.setCopyCount(self.copies.value())
        self.printer.setCollateCopies(self.collate.isChecked())
        self.printer.setDuplex(self.duplex_box.currentData() or QPrinter.DuplexNone)
        self.printer.setColorMode(QPrinter.GrayScale if self.grayscale.isChecked() else QPrinter.Color)
        self.printer.setDocName(self.doc_name or "PDF Signer document")

    def page_setup(self):
        self._apply_to_printer()
        dlg = QPageSetupDialog(self.printer, self)
        if dlg.exec() == QDialog.Accepted:
            ps = self.printer.pageLayout().pageSize()
            i = next((n for n in range(self.paper_box.count()) if self.paper_box.itemData(n).isEquivalentTo(ps)), -1)
            if i < 0:
                self.paper_box.addItem(ps.name(), ps)
                i = self.paper_box.count() - 1
            self.paper_box.setCurrentIndex(i)
            if self.orient_box.currentData() != printing.AUTO:
                landscape = self.printer.pageLayout().orientation() == QPageLayout.Landscape
                self.orient_box.setCurrentIndex(self.orient_box.findData(
                    printing.LANDSCAPE if landscape else printing.PORTRAIT))
            self._changed()

    def system_dialog(self):
        """Native print dialog: every driver option (trays, quality, finishing…)."""
        self._apply_to_printer()
        dlg = QPrintDialog(self.printer, self)
        dlg.setOption(QPrintDialog.PrintPageRange, False)
        dlg.setOption(QPrintDialog.PrintSelection, False)
        if dlg.exec() == QDialog.Accepted:
            idx = self.printer_box.findData(self.printer.printerName())
            if idx >= 0:
                self.printer_box.setCurrentIndex(idx)
            self.copies.setValue(self.printer.copyCount())
            self._changed()

    # ---------- options and preview ----------
    def _pages(self):
        n = len(self.doc)
        if self.pg_current.isChecked():
            pages = [self.current_page]
        elif self.pg_range.isChecked():
            pages = printing.parse_ranges(self.range_edit.text(), n)
        else:
            pages = list(range(n))
        return pages[::-1] if self.reverse.isChecked() else pages

    def _opts(self):
        sizing = next(k for k, b in self._sizing.items() if b.isChecked())
        return printing.PrintOptions(self._pages(), sizing, self.scale.value(), self.orient_box.currentData(),
                                     self.grayscale.isChecked())

    def _changed(self, *_):
        try:
            self._opts()
            self.range_error.hide()
            self.print_btn.setEnabled(True)
        except ValueError as ex:
            self.range_error.setText(str(ex))
            self.range_error.show()
            self.print_btn.setEnabled(False)
        self._preview_timer.start()

    def _step(self, d):
        self.sheet += d
        self.update_preview()

    def update_preview(self):
        try:
            opts = self._opts()
        except ValueError:
            return
        self.sheet = min(max(self.sheet, 0), len(opts.pages) - 1)
        ps = self.paper_box.currentData() or QPageSize(QPageSize.A4)
        size = ps.size(QPageSize.Point)
        if opts.orientation == printing.LANDSCAPE:
            size = QSizeF(size.height(), size.width())
        m = self.printer.pageLayout().margins(QPageLayout.Point)
        margins = (m.left(), m.top(), m.right(), m.bottom())
        avail_w, avail_h = max(200, self.preview.width() - 10), max(200, self.preview.height() - 10)
        width = min(avail_w, avail_h * size.width() / size.height())
        img = printing.preview_image(self.doc, opts.pages[self.sheet], size, margins, opts, int(width),
                                     self.devicePixelRatioF())
        self.preview.setPixmap(QPixmap.fromImage(img))
        total = len(opts.pages)
        self.sheet_label.setText(f"Sheet {self.sheet + 1} of {total}  ·  page {opts.pages[self.sheet] + 1}")
        self.prev_btn.setEnabled(self.sheet > 0)
        self.next_btn.setEnabled(self.sheet < total - 1)
        mm = ps.size(QPageSize.Millimeter)
        self.paper_label.setText(f"{ps.name()}  ·  {mm.width():.0f} × {mm.height():.0f} mm")

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._preview_timer.start()

    def showEvent(self, e):
        super().showEvent(e)
        self._preview_timer.start()

    # ---------- finish ----------
    def accept_print(self):
        try:
            self.options = self._opts()
        except ValueError:
            return
        if self._target() == PDF_TARGET:
            base = os.path.splitext(self.doc_name or "document")[0]
            path, _ = QFileDialog.getSaveFileName(self, "Save as PDF", os.path.expanduser(f"~/Desktop/{base} (print).pdf"),
                                                  "PDF documents (*.pdf)")
            if not path:
                return
            self.pdf_path = path
        self._apply_to_printer()
        if self.pdf_path:
            self.printer.setOutputFileName(self.pdf_path)
        s = QSettings()
        s.setValue("print/printer", self._target())
        s.setValue("print/orientation", self.options.orientation)
        s.setValue("print/sizing", self.options.sizing)
        s.setValue("print/scale", self.options.scale)
        s.setValue("print/grayscale", "true" if self.options.grayscale else "false")
        self.accept()
