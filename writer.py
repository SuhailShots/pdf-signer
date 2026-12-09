"""A word processor for making a new PDF: type with Word-style formatting, then save it as a PDF.

The text is edited as Qt rich text and written with QPdfWriter, so fonts are embedded and the text stays
selectable and searchable. Headers, footers and page numbers are stamped on the finished pages."""
import os
import tempfile

import pymupdf
from PySide6.QtCore import QMarginsF, QSizeF, Qt, QTimer, Signal, QUrl
from PySide6.QtGui import (QAction, QActionGroup, QColor, QFont, QFontDatabase, QImage, QKeySequence, QPageLayout,
                           QPageSize, QPdfWriter, QTextBlockFormat, QTextCharFormat, QTextCursor, QTextFormat,
                           QTextListFormat, QTextTableFormat, QTextLength)
from PySide6.QtWidgets import (QApplication, QCheckBox, QColorDialog, QComboBox, QDialog, QFileDialog, QFontComboBox,
                               QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMainWindow, QMessageBox, QPushButton,
                               QSpinBox, QTabWidget, QTextEdit, QToolBar, QToolButton, QVBoxLayout, QWidget)

import docextra
import docops
import icons
import theme
from editdialogs import ColorButton, _Base

PAGE_SIZES = {"A4": QPageSize.A4, "A5": QPageSize.A5, "A3": QPageSize.A3, "Letter": QPageSize.Letter,
              "Legal": QPageSize.Legal, "Tabloid": QPageSize.Tabloid}
MARGINS = {"Normal (25 mm)": 25.4, "Narrow (13 mm)": 12.7, "Moderate (19 mm)": 19.1, "Wide (38 mm)": 38.1}
PX = 96 / 72                      # points to screen pixels
MM_PT = 72 / 25.4
STYLES = {                         # name → (point size, bold, italic, colour, heading level)
    "Normal": (12, False, False, None, 0), "Title": (28, True, False, "#1F3864", 1),
    "Heading 1": (20, True, False, "#1F3864", 1), "Heading 2": (16, True, False, "#2F5496", 2),
    "Heading 3": (13, True, False, "#2F5496", 3), "Quote": (12, False, True, "#595959", 0),
    "Code": (11, False, False, "#333333", 0),
}
SIZES = [8, 9, 10, 11, 12, 14, 16, 18, 20, 24, 28, 32, 36, 48, 72]
HIGHLIGHTS = [("Yellow", "#FFF200"), ("Green", "#7CFC00"), ("Cyan", "#00FFFF"), ("Pink", "#FF9ECF"),
              ("Orange", "#FFB347"), ("None", None)]


class FindReplace(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Find and replace")
        lay = QVBoxLayout(self)
        self.find = QLineEdit()
        self.find.setPlaceholderText("Find")
        self.repl = QLineEdit()
        self.repl.setPlaceholderText("Replace with")
        self.case = QCheckBox("Match case")
        self.status = QLabel("")
        self.status.setObjectName("Muted")
        row = QHBoxLayout()
        for text, fn in (("Find next", self.next), ("Replace", self.replace), ("Replace all", self.replace_all)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        for w in (self.find, self.repl, self.case):
            lay.addWidget(w)
        lay.addLayout(row)
        lay.addWidget(self.status)

    def _flags(self):
        from PySide6.QtGui import QTextDocument
        return QTextDocument.FindCaseSensitively if self.case.isChecked() else QTextDocument.FindFlag(0)

    def next(self):
        ed = self.win.edit
        if not self.find.text():
            return False
        if not ed.find(self.find.text(), self._flags()):
            c = ed.textCursor()
            c.movePosition(QTextCursor.Start)
            ed.setTextCursor(c)
            if not ed.find(self.find.text(), self._flags()):
                self.status.setText("Not found.")
                return False
        self.status.setText("")
        return True

    def replace(self):
        c = self.win.edit.textCursor()
        if c.hasSelection() and c.selectedText().lower() == self.find.text().lower():
            c.insertText(self.repl.text())
        self.next()

    def replace_all(self):
        ed = self.win.edit
        c = ed.textCursor()
        c.movePosition(QTextCursor.Start)
        ed.setTextCursor(c)
        n = 0
        c.beginEditBlock()
        while self.find.text() and ed.find(self.find.text(), self._flags()):
            ed.textCursor().insertText(self.repl.text())
            n += 1
        c.endEditBlock()
        self.status.setText(f"Replaced {n}.")


class WriterWindow(QMainWindow):
    pdf_created = Signal(str)                  # path of a PDF that was just written

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("New document — PDF Signer")
        self.resize(1100, 860)
        self.page_name = "A4"
        self.landscape = False
        self.margin_mm = 25.4
        self.header = ("", "", "")
        self.footer = ("", "", "")
        self.page_numbers = None                # None or "bottom-center", ... see docops.add_page_numbers
        self.page_number_fmt = "Page {page} of {pages}"
        self.draft_path = None
        self.find_dlg = None
        self.edit = QTextEdit()
        self.edit.setAcceptRichText(True)
        self.edit.setObjectName("Paper")
        self.edit.setFont(QFont("Helvetica", 12))
        self.edit.document().setDefaultFont(QFont("Helvetica", 12))
        self.edit.setFrameShape(QTextEdit.NoFrame)
        self._build_actions()
        self._build_menus()
        self._build_ribbon()
        self._build_body()
        self._apply_page()
        self._tick = QTimer(self)
        self._tick.setSingleShot(True)
        self._tick.setInterval(300)
        self._tick.timeout.connect(self._update_status)
        self.edit.document().contentsChanged.connect(self._tick.start)
        self.edit.cursorPositionChanged.connect(self._sync_format_controls)
        self.edit.currentCharFormatChanged.connect(lambda *_: self._sync_format_controls())
        self._update_status()
        self._sync_format_controls()

    # ───────────────────────────── actions ─────────────────────────────
    def _act(self, text, slot, shortcut=None, icon=None, checkable=False, tip=None):
        a = QAction(text, self)
        if shortcut:
            a.setShortcut(shortcut if not isinstance(shortcut, str) else QKeySequence(shortcut))
        a.setCheckable(checkable)
        if tip:
            a.setToolTip(tip)
        a.triggered.connect(slot)
        if icon:
            self._icons.append((a, icon))
        return a

    def _build_actions(self):
        self._icons = []
        A = self._act
        self.a_new = A("New", self.new_document, QKeySequence.New, "file")
        self.a_open = A("Open Draft…", self.open_draft, QKeySequence.Open, "open")
        self.a_save = A("Save Draft…", self.save_draft, QKeySequence.Save, "save")
        self.a_pdf = A("Create PDF…", self.create_pdf, "Ctrl+Shift+S", "download")
        self.a_close = A("Close", self.close, QKeySequence.Close)
        self.a_undo = A("Undo", self.edit.undo, QKeySequence.Undo, "undo")
        self.a_redo = A("Redo", self.edit.redo, QKeySequence.Redo, "redo")
        self.a_cut = A("Cut", self.edit.cut, QKeySequence.Cut)
        self.a_copy = A("Copy", self.edit.copy, QKeySequence.Copy, "copy")
        self.a_paste = A("Paste", self.edit.paste, QKeySequence.Paste)
        self.a_all = A("Select All", self.edit.selectAll, QKeySequence.SelectAll)
        self.a_find = A("Find and Replace…", self.show_find, QKeySequence.Find, "search")
        self.a_bold = A("Bold", lambda on: self._weight(on), "Ctrl+B", None, True)
        self.a_italic = A("Italic", lambda on: self._merge(italic=on), "Ctrl+I", None, True)
        self.a_under = A("Underline", lambda on: self._merge(underline=on), "Ctrl+U", None, True)
        self.a_strike = A("Strikethrough", lambda on: self._merge(strike=on), "Ctrl+Shift+X", "strikethrough", True)
        self.a_sub = A("Subscript", lambda on: self._script(QTextCharFormat.AlignSubScript if on else
                                                            QTextCharFormat.AlignNormal), "Ctrl+=", None, True)
        self.a_sup = A("Superscript", lambda on: self._script(QTextCharFormat.AlignSuperScript if on else
                                                              QTextCharFormat.AlignNormal), "Ctrl+Shift+=", None, True)
        self.a_color = A("Text Colour…", self.pick_text_color)
        self.a_left = A("Align Left", lambda: self._align(Qt.AlignLeft), "Ctrl+L", "align_left", True)
        self.a_center = A("Centre", lambda: self._align(Qt.AlignHCenter), "Ctrl+E", "align_center", True)
        self.a_right = A("Align Right", lambda: self._align(Qt.AlignRight), "Ctrl+R", "align_right", True)
        self.a_justify = A("Justify", lambda: self._align(Qt.AlignJustify), "Ctrl+J", "align_justify", True)
        grp = QActionGroup(self)
        for a in (self.a_left, self.a_center, self.a_right, self.a_justify):
            grp.addAction(a)
        self.a_bullets = A("Bulleted List", lambda on: self._list(QTextListFormat.ListDisc if on else None),
                           None, "list", True)
        self.a_numbers = A("Numbered List", lambda on: self._list(QTextListFormat.ListDecimal if on else None),
                           None, None, True)
        self.a_indent = A("Increase Indent", lambda: self._indent(1), "Ctrl+]")
        self.a_outdent = A("Decrease Indent", lambda: self._indent(-1), "Ctrl+[")
        self.a_clear = A("Clear Formatting", self.clear_formatting, "Ctrl+Space")
        self.a_table = A("Table…", self.insert_table, None, "organize")
        self.a_picture = A("Picture…", self.insert_picture, None, "image")
        self.a_link = A("Link…", self.insert_link, "Ctrl+K", "link")
        self.a_break = A("Page Break", self.insert_page_break, "Ctrl+Return")
        self.a_rule = A("Horizontal Line", self.insert_rule)
        self.a_date = A("Date", self.insert_date)
        self.a_orient = A("Landscape", self.toggle_orientation, None, None, True)
        self.a_hf = A("Header and Footer…", self.header_footer, None, "headerfooter")
        self.a_numbering = A("Page Numbers…", self.page_number_dialog, None, "pagenum")

    # ───────────────────────────── menus and ribbon ─────────────────────────────
    def _build_menus(self):
        mb = self.menuBar()
        f = mb.addMenu("File")
        for a in (self.a_new, self.a_open, self.a_save):
            f.addAction(a)
        f.addSeparator()
        f.addAction(self.a_pdf)
        f.addSeparator()
        f.addAction(self.a_close)
        e = mb.addMenu("Edit")
        for a in (self.a_undo, self.a_redo, None, self.a_cut, self.a_copy, self.a_paste, self.a_all, None,
                  self.a_find):
            e.addSeparator() if a is None else e.addAction(a)
        i = mb.addMenu("Insert")
        for a in (self.a_table, self.a_picture, self.a_link, None, self.a_break, self.a_rule, self.a_date):
            i.addSeparator() if a is None else i.addAction(a)
        fm = mb.addMenu("Format")
        for a in (self.a_bold, self.a_italic, self.a_under, self.a_strike, self.a_sub, self.a_sup):
            fm.addAction(a)
        fm.addSeparator()
        fm.addAction(self.a_color)
        hm = fm.addMenu("Highlight")
        for name, hexv in HIGHLIGHTS:
            hm.addAction(name, lambda h=hexv: self._highlight(h))
        fm.addSeparator()
        for a in (self.a_left, self.a_center, self.a_right, self.a_justify):
            fm.addAction(a)
        fm.addSeparator()
        for a in (self.a_bullets, self.a_numbers, self.a_indent, self.a_outdent):
            fm.addAction(a)
        sm = fm.addMenu("Line Spacing")
        for v in (1.0, 1.15, 1.5, 2.0, 2.5):
            sm.addAction(f"{v:g}", lambda v=v: self._line_spacing(v))
        stm = fm.addMenu("Style")
        for name in STYLES:
            stm.addAction(name, lambda n=name: self.apply_style(n))
        fm.addSeparator()
        fm.addAction(self.a_clear)
        lay = mb.addMenu("Layout")
        sz = lay.addMenu("Page Size")
        self._size_group = QActionGroup(self)
        for name in PAGE_SIZES:
            a = sz.addAction(name, lambda n=name: self.set_page_size(n))
            a.setCheckable(True)
            a.setChecked(name == self.page_name)
            self._size_group.addAction(a)
        lay.addAction(self.a_orient)
        mm = lay.addMenu("Margins")
        for name, mm_val in MARGINS.items():
            mm.addAction(name, lambda v=mm_val: self.set_margins(v))
        lay.addSeparator()
        lay.addAction(self.a_hf)
        lay.addAction(self.a_numbering)

    def _group_bar(self, widgets):
        bar = QWidget()
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(8, 4, 8, 4)
        lay.setSpacing(2)
        for w in widgets:
            if w is None:
                s = QWidget()
                s.setFixedWidth(10)
                lay.addWidget(s)
            elif isinstance(w, QAction):
                b = QToolButton()
                b.setDefaultAction(w)
                b.setCheckable(w.isCheckable())
                short = {"Bold": "B", "Italic": "I", "Underline": "U", "Subscript": "x\u2082", "Superscript": "x\u00b2",
                         "Numbered List": "1.", "Increase Indent": "\u21e5", "Decrease Indent": "\u21e4"}
                if w.text() in short and not any(a is w for a, _ in self._icons):
                    b.setText(short[w.text()])
                    b.setToolTip(w.text())
                    b.setToolButtonStyle(Qt.ToolButtonTextOnly)
                    f = b.font()
                    f.setBold(w.text() == "Bold")
                    f.setItalic(w.text() == "Italic")
                    f.setUnderline(w.text() == "Underline")
                    b.setFont(f)
                    b.setFixedWidth(34)
                b.setAutoRaise(True)
                lay.addWidget(b)
            else:
                lay.addWidget(w)
        lay.addStretch(1)
        return bar

    def _build_ribbon(self):
        self.style_box = QComboBox()
        self.style_box.addItems(list(STYLES))
        self.style_box.setToolTip("Paragraph style")
        self.style_box.textActivated.connect(self.apply_style)
        self.font_box = QFontComboBox()
        self.font_box.setToolTip("Font")
        self.font_box.setMaximumWidth(190)
        self.font_box.textActivated.connect(lambda name: self._merge(family=name))
        self.size_box = QComboBox()
        self.size_box.setEditable(True)
        self.size_box.addItems([str(s) for s in SIZES])
        self.size_box.setFixedWidth(64)
        self.size_box.setToolTip("Font size")
        self.size_box.textActivated.connect(self._size_entered)
        self.size_box.lineEdit().returnPressed.connect(lambda: self._size_entered(self.size_box.currentText()))
        self.hl_box = QComboBox()
        self.hl_box.addItem("Highlight", None)
        for name, hexv in HIGHLIGHTS:
            self.hl_box.addItem(name, hexv)
        self.hl_box.setToolTip("Highlight colour")
        self.hl_box.activated.connect(lambda i: self._highlight(self.hl_box.itemData(i)) if i else None)
        self.color_btn = ColorButton("#000000")
        self.color_btn.setToolTip("Text colour")
        self.color_btn.clicked.disconnect()
        self.color_btn.clicked.connect(self.pick_text_color)
        self.spacing_box = QComboBox()
        for v in (1.0, 1.15, 1.5, 2.0, 2.5):
            self.spacing_box.addItem(f"Spacing {v:g}", v)
        self.spacing_box.setCurrentIndex(1)
        self.spacing_box.setToolTip("Line spacing")
        self.spacing_box.activated.connect(lambda i: self._line_spacing(self.spacing_box.itemData(i)))
        self.size_page = QComboBox()
        self.size_page.addItems(list(PAGE_SIZES))
        self.size_page.setToolTip("Page size")
        self.size_page.textActivated.connect(self.set_page_size)
        self.margin_box = QComboBox()
        self.margin_box.addItems(list(MARGINS))
        self.margin_box.setToolTip("Margins")
        self.margin_box.textActivated.connect(lambda n: self.set_margins(MARGINS[n]))

        home = self._group_bar([self.a_undo, self.a_redo, None, self.style_box, self.font_box, self.size_box, None,
                                self.a_bold, self.a_italic, self.a_under, self.a_strike, self.a_sub, self.a_sup,
                                None, self.color_btn, self.hl_box, None, self.a_left, self.a_center, self.a_right,
                                self.a_justify, None, self.a_bullets, self.a_numbers, self.a_outdent, self.a_indent,
                                self.spacing_box])
        ins = self._group_bar([self.a_table, self.a_picture, self.a_link, None, self.a_break, self.a_rule,
                               self.a_date])
        lay = self._group_bar([QLabel("Page"), self.size_page, self.a_orient, QLabel("Margins"), self.margin_box,
                               None, self.a_hf, self.a_numbering])
        for w in (self.a_orient,):
            pass
        file_ = self._group_bar([self.a_new, self.a_open, self.a_save, None, self.a_pdf, None, self.a_find])
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        for name, w in (("File", file_), ("Home", home), ("Insert", ins), ("Layout", lay)):
            self.tabs.addTab(w, name)
        self.tabs.setCurrentIndex(1)
        self.tabs.setFixedHeight(92)
        self.tabs.setTabToolTip(0, "New, open, save and create the PDF")

    def _build_body(self):
        central = QWidget()
        central.setObjectName("PaperDesk")
        v = QVBoxLayout(central)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(self.tabs)
        row = QHBoxLayout()
        row.setContentsMargins(0, 12, 0, 12)
        row.addStretch(1)
        row.addWidget(self.edit)
        row.addStretch(1)
        v.addLayout(row, 1)
        self.setCentralWidget(central)
        self.status_label = QLabel("")
        self.statusBar().addPermanentWidget(self.status_label)
        self.restyle()

    def restyle(self):
        t = theme.tokens()
        self.setStyleSheet(theme.stylesheet(t) + f"\n#PaperDesk {{ background: {t['canvas']}; }}\n"
                           "QTextEdit#Paper { background: #FFFFFF; color: #000000; border: 1px solid #C8C8C8; }")
        for a, name in self._icons:
            a.setIcon(icons.icon(name, t["icon"], on_color=t["accent"], size=20))
        self.color_btn._paint() if hasattr(self.color_btn, "_paint") else None

    # ───────────────────────────── page layout ─────────────────────────────
    def page_size_pt(self):
        s = QPageSize(PAGE_SIZES[self.page_name]).size(QPageSize.Point)
        return (s.height(), s.width()) if self.landscape else (s.width(), s.height())

    def _apply_page(self):
        w, h = self.page_size_pt()
        self.edit.setFixedWidth(int(w * PX))
        self.edit.document().setDocumentMargin(self.margin_mm * MM_PT * PX)
        self.edit.setMinimumHeight(int(h * PX * 0.6))
        self.edit.setMaximumHeight(16777215)
        self._update_status()

    def set_page_size(self, name):
        self.page_name = name
        self.size_page.setCurrentText(name)
        self._apply_page()

    def toggle_orientation(self, on=None):
        self.landscape = self.a_orient.isChecked()
        self._apply_page()

    def set_margins(self, mm):
        self.margin_mm = mm
        self._apply_page()

    def header_footer(self):
        d = _Base(self, "Header and footer", "Printed on every page. Use {page} and {pages} for the page number "
                  "and the page count, and {date} for today's date.", width=560)
        from PySide6.QtWidgets import QGridLayout
        grid = QGridLayout()
        edits = []
        for r, label in enumerate(("Header", "Footer")):
            grid.addWidget(QLabel(label), r, 0)
            for c in range(3):
                e = QLineEdit((self.header, self.footer)[r][c])
                e.setPlaceholderText(("Left", "Centre", "Right")[c])
                grid.addWidget(e, r, c + 1)
                edits.append(e)
        d.root.insertLayout(2, grid)
        d.buttons("Apply")
        if d.run():
            self.header = tuple(e.text() for e in edits[:3])
            self.footer = tuple(e.text() for e in edits[3:])
            self.statusBar().showMessage("Header and footer will be added when you create the PDF.", 5000)

    def page_number_dialog(self):
        d = _Base(self, "Page numbers")
        on = QCheckBox("Number the pages")
        on.setChecked(self.page_numbers is not None)
        pos = QComboBox()
        for text, val in (("Bottom centre", "bottom-center"), ("Bottom right", "bottom-right"),
                          ("Bottom left", "bottom-left"), ("Top centre", "top-center"), ("Top right", "top-right"),
                          ("Top left", "top-left")):
            pos.addItem(text, val)
        fmt = QComboBox()
        fmt.setEditable(True)
        fmt.addItems(["{page}", "Page {page}", "Page {page} of {pages}", "- {page} -", "{page} / {pages}"])
        fmt.setCurrentText(self.page_number_fmt)
        d.form.addRow("", on)
        d.form.addRow("Position", pos)
        d.form.addRow("Format", fmt)
        d.buttons("OK")
        if d.run():
            self.page_numbers = pos.currentData() if on.isChecked() else None
            self.page_number_fmt = fmt.currentText() or "{page}"

    # ───────────────────────────── formatting ─────────────────────────────
    def _merge(self, family=None, size=None, italic=None, underline=None, strike=None, color=None, background=False):
        f = QTextCharFormat()
        if family is not None:
            f.setFontFamilies([family])
        if size is not None:
            f.setFontPointSize(size)
        if italic is not None:
            f.setFontItalic(italic)
        if underline is not None:
            f.setFontUnderline(underline)
        if strike is not None:
            f.setFontStrikeOut(strike)
        if color is not None:
            (f.setBackground if background else f.setForeground)(QColor(color) if color != "none" else Qt.NoBrush)
        self._apply_char(f)

    def _apply_char(self, fmt):
        c = self.edit.textCursor()
        if not c.hasSelection():
            c.select(QTextCursor.WordUnderCursor) if False else None
        c.mergeCharFormat(fmt)
        self.edit.mergeCurrentCharFormat(fmt)
        self.edit.setFocus()

    def _weight(self, on):
        f = QTextCharFormat()
        f.setFontWeight(QFont.Bold if on else QFont.Normal)
        self._apply_char(f)

    def _script(self, align):
        f = QTextCharFormat()
        f.setVerticalAlignment(align)
        self._apply_char(f)
        self.a_sub.setChecked(align == QTextCharFormat.AlignSubScript)
        self.a_sup.setChecked(align == QTextCharFormat.AlignSuperScript)

    def _size_entered(self, text):
        try:
            v = float(text)
        except ValueError:
            return
        if 1 <= v <= 400:
            self._merge(size=v)

    def pick_text_color(self):
        c = QColorDialog.getColor(self.edit.textColor(), self, "Text colour")
        if c.isValid():
            self._merge(color=c.name())
            self.color_btn.color = c.name()
            self.color_btn._paint()

    def _highlight(self, hexv):
        self._merge(color=hexv or "none", background=True)

    def _align(self, al):
        self.edit.setAlignment(al)
        self.edit.setFocus()

    def _line_spacing(self, v):
        c = self.edit.textCursor()
        c.beginEditBlock()
        start, end = c.selectionStart(), c.selectionEnd()
        c.setPosition(start)
        while True:
            bf = c.blockFormat()
            bf.setLineHeight(v * 100, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
            c.setBlockFormat(bf)
            if c.block().position() + c.block().length() > end or not c.movePosition(QTextCursor.NextBlock):
                break
        c.endEditBlock()
        self.edit.setFocus()

    def _indent(self, d):
        c = self.edit.textCursor()
        if c.currentList():
            lf = c.currentList().format()
            lf.setIndent(max(1, lf.indent() + d))
            c.currentList().setFormat(lf)
            return
        bf = c.blockFormat()
        bf.setIndent(max(0, bf.indent() + d))
        c.setBlockFormat(bf)

    def _list(self, style):
        c = self.edit.textCursor()
        c.beginEditBlock()
        if style is None:
            lst = c.currentList()
            if lst:
                lst.remove(c.block())
                bf = c.blockFormat()
                bf.setIndent(0)
                c.setBlockFormat(bf)
        else:
            lf = QTextListFormat()
            lf.setStyle(style)
            lf.setIndent(1)
            c.createList(lf)
        c.endEditBlock()
        self._sync_format_controls()
        self.edit.setFocus()

    def apply_style(self, name):
        size, bold, italic, color, level = STYLES[name]
        c = self.edit.textCursor()
        c.beginEditBlock()
        bf = c.blockFormat()
        bf.setHeadingLevel(level)
        bf.setTopMargin(10 if level else 0)
        bf.setBottomMargin(6 if level else 0)
        c.setBlockFormat(bf)
        c.select(QTextCursor.BlockUnderCursor) if False else None
        blk = QTextCursor(c.block())
        blk.select(QTextCursor.BlockUnderCursor) if False else None
        blk.movePosition(QTextCursor.StartOfBlock)
        blk.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
        f = QTextCharFormat()
        f.setFontPointSize(size)
        f.setFontWeight(QFont.Bold if bold else QFont.Normal)
        f.setFontItalic(italic)
        f.setForeground(QColor(color or "#000000"))
        f.setFontFamilies(["Courier"] if name == "Code" else [self.font_box.currentFont().family()])
        blk.mergeCharFormat(f)
        self.edit.mergeCurrentCharFormat(f)
        c.endEditBlock()
        self.edit.setFocus()

    def clear_formatting(self):
        c = self.edit.textCursor()
        f = QTextCharFormat()
        f.setFontFamilies([self.edit.document().defaultFont().family()])
        f.setFontPointSize(12)
        f.setFontWeight(QFont.Normal)
        f.setFontItalic(False)
        f.setFontUnderline(False)
        f.setFontStrikeOut(False)
        f.setForeground(QColor("#000000"))
        f.setBackground(Qt.NoBrush)
        f.setVerticalAlignment(QTextCharFormat.AlignNormal)
        c.setCharFormat(f)
        self.edit.setCurrentCharFormat(f)

    def _sync_format_controls(self):
        f = self.edit.currentCharFormat()
        for a, v in ((self.a_bold, f.fontWeight() >= QFont.DemiBold), (self.a_italic, f.fontItalic()),
                     (self.a_under, f.fontUnderline()), (self.a_strike, f.fontStrikeOut()),
                     (self.a_sub, f.verticalAlignment() == QTextCharFormat.AlignSubScript),
                     (self.a_sup, f.verticalAlignment() == QTextCharFormat.AlignSuperScript)):
            a.blockSignals(True)
            a.setChecked(bool(v))
            a.blockSignals(False)
        al = self.edit.alignment()
        for a, k in ((self.a_left, Qt.AlignLeft), (self.a_center, Qt.AlignHCenter), (self.a_right, Qt.AlignRight),
                     (self.a_justify, Qt.AlignJustify)):
            a.setChecked(bool(al & k) if k != Qt.AlignLeft else not al & (Qt.AlignHCenter | Qt.AlignRight |
                                                                          Qt.AlignJustify))
        lst = self.edit.textCursor().currentList()
        self.a_bullets.setChecked(bool(lst and lst.format().style() == QTextListFormat.ListDisc))
        self.a_numbers.setChecked(bool(lst and lst.format().style() == QTextListFormat.ListDecimal))
        self.font_box.blockSignals(True)
        fam = f.fontFamilies()
        self.font_box.setCurrentFont(QFont(fam[0] if fam else f.font().family()))
        self.font_box.blockSignals(False)
        size = f.fontPointSize() or 12
        self.size_box.blockSignals(True)
        self.size_box.setEditText(f"{size:g}")
        self.size_box.blockSignals(False)

    # ───────────────────────────── insert ─────────────────────────────
    def insert_table(self):
        d = _Base(self, "Insert table")
        rows, cols = QSpinBox(), QSpinBox()
        rows.setRange(1, 100)
        rows.setValue(3)
        cols.setRange(1, 20)
        cols.setValue(3)
        head = QCheckBox("First row is a heading")
        head.setChecked(True)
        d.form.addRow("Rows", rows)
        d.form.addRow("Columns", cols)
        d.form.addRow("", head)
        d.buttons("Insert")
        if not d.run():
            return
        fmt = QTextTableFormat()
        fmt.setBorder(1)
        fmt.setBorderBrush(QColor("#7F7F7F"))
        fmt.setCellPadding(5)
        fmt.setCellSpacing(0)
        fmt.setBorderCollapse(True)
        fmt.setWidth(QTextLength(QTextLength.PercentageLength, 100))
        c = self.edit.textCursor()
        table = c.insertTable(rows.value(), cols.value(), fmt)
        if head.isChecked():
            for col in range(cols.value()):
                cell = table.cellAt(0, col)
                cf = cell.format()
                cf.setBackground(QColor("#E7ECF5"))
                cf.setFontWeight(QFont.Bold)
                cell.setFormat(cf)

    def insert_picture(self, path=None):
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Insert picture", "",
                                                  "Pictures (*.png *.jpg *.jpeg *.bmp *.gif *.webp)")
        if not path:
            return
        img = QImage(path)
        if img.isNull():
            return QMessageBox.warning(self, "Insert picture", "That file could not be read as a picture.")
        w, _h = self.page_size_pt()
        max_w = int((w - 2 * self.margin_mm * MM_PT) * PX)
        if img.width() > max_w:
            img = img.scaledToWidth(max_w, Qt.SmoothTransformation)
        name = f"img{self.edit.document().revision()}_{os.path.basename(path)}"
        self.edit.document().addResource(2, QUrl(name), img)        # QTextDocument.ImageResource == 2
        self.edit.textCursor().insertImage(name)

    def insert_link(self):
        c = self.edit.textCursor()
        url, ok = QInputDialog.getText(self, "Insert link", "Address (https://…):")
        if not ok or not url.strip():
            return
        f = QTextCharFormat()
        f.setAnchor(True)
        f.setAnchorHref(url.strip())
        f.setForeground(QColor("#0563C1"))
        f.setFontUnderline(True)
        if c.hasSelection():
            c.mergeCharFormat(f)
        else:
            c.insertText(url.strip(), f)

    def insert_page_break(self):
        c = self.edit.textCursor()
        c.insertBlock()
        bf = c.blockFormat()
        bf.setPageBreakPolicy(QTextFormat.PageBreak_AlwaysBefore)
        c.setBlockFormat(bf)

    def insert_rule(self):
        self.edit.textCursor().insertHtml("<hr/>")

    def insert_date(self):
        import datetime
        self.edit.textCursor().insertText(datetime.date.today().strftime("%d %B %Y"))

    def show_find(self):
        if self.find_dlg is None:
            self.find_dlg = FindReplace(self)
        self.find_dlg.show()
        self.find_dlg.raise_()
        self.find_dlg.find.setFocus()

    # ───────────────────────────── files ─────────────────────────────
    def is_empty(self):
        return not self.edit.toPlainText().strip() and "<img" not in self.edit.toHtml()

    def _confirm_discard(self):
        if self.edit.document().isModified() and not self.is_empty():
            r = QMessageBox.question(self, "Unsaved document", "This document has not been saved. Discard it?",
                                     QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Cancel)
            return r == QMessageBox.Discard
        return True

    def new_document(self):
        if self._confirm_discard():
            self.edit.clear()
            self.edit.document().setModified(False)
            self.draft_path = None
            self.edit.setCurrentCharFormat(QTextCharFormat())
            self.edit.setFont(QFont("Helvetica", 12))

    def save_draft(self):
        path = self.draft_path
        if not path:
            path, _ = QFileDialog.getSaveFileName(self, "Save draft", "Untitled.html", "Draft (*.html)")
        if not path:
            return False
        with open(path, "w", encoding="utf-8") as f:
            f.write(self.edit.toHtml())
        self.draft_path = path
        self.edit.document().setModified(False)
        self.setWindowTitle(f"{os.path.basename(path)} — PDF Signer")
        return True

    def open_draft(self):
        if not self._confirm_discard():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Open draft", "", "Draft (*.html *.htm)")
        if not path:
            return
        with open(path, encoding="utf-8") as f:
            self.edit.setHtml(f.read())
        self.draft_path = path
        self.edit.document().setModified(False)
        self.setWindowTitle(f"{os.path.basename(path)} — PDF Signer")

    def render_pdf(self, path):
        """Write the document to `path` as a PDF, with header, footer and page numbers."""
        m = self.margin_mm
        raw = tempfile.mkstemp(suffix=".pdf", prefix="pdfsigner_writer_")
        os.close(raw[0])
        w = QPdfWriter(raw[1])
        w.setPageSize(QPageSize(PAGE_SIZES[self.page_name]))
        w.setPageOrientation(QPageLayout.Landscape if self.landscape else QPageLayout.Portrait)
        w.setPageMargins(QMarginsF(m, m, m, m), QPageLayout.Millimeter)
        w.setResolution(300)
        first = self.edit.toPlainText().strip().splitlines()[0][:80] if not self.is_empty() and \
            self.edit.toPlainText().strip() else "Untitled document"
        w.setTitle(first)
        w.setCreator("PDF Signer")
        doc = self.edit.document().clone()
        doc.setDocumentMargin(0)
        doc.print_(w)
        del w
        pdf = pymupdf.open(raw[1])
        if any(self.header) or any(self.footer):
            docops.add_header_footer(pdf, self.header, self.footer, None, 9, m * MM_PT, (0.3, 0.3, 0.3),
                                     1, os.path.splitext(os.path.basename(path))[0])
        if self.page_numbers:
            docops.add_page_numbers(pdf, self.page_numbers, self.page_number_fmt, None, 9, 1, m * MM_PT, (0.3, 0.3, 0.3))
        docextra.fix_accessibility(pdf, title=first)
        pdf.save(path, garbage=3, deflate=True)
        pdf.close()
        os.remove(raw[1])
        return path

    def create_pdf(self):
        if self.is_empty():
            return QMessageBox.information(self, "Create PDF", "Type something first.")
        path, _ = QFileDialog.getSaveFileName(self, "Save PDF as", os.path.join(os.path.expanduser("~"),
                                                                                  "Document.pdf"), "PDF (*.pdf)")
        if not path:
            return None
        try:
            self.render_pdf(path)
        except Exception as ex:
            return QMessageBox.critical(self, "Create PDF", f"The PDF could not be created.\n\n{ex}")
        self.edit.document().setModified(False)
        self.pdf_created.emit(path)
        return path

    def _update_status(self):
        text = self.edit.toPlainText()
        words = len(text.split())
        probe = self.edit.document().clone()
        w, h = self.page_size_pt()
        probe.setPageSize(QSizeF(w - 2 * self.margin_mm * MM_PT, h - 2 * self.margin_mm * MM_PT))
        probe.setDocumentMargin(0)
        self.pages = max(1, probe.pageCount())
        self.status_label.setText(f"{words} word{'s' if words != 1 else ''}   ·   {self.pages} page"
                                  f"{'s' if self.pages != 1 else ''}   ·   {self.page_name}"
                                  f"{' landscape' if self.landscape else ''}")

    def closeEvent(self, e):
        if self._confirm_discard():
            e.accept()
        else:
            e.ignore()
