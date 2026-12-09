"""Typing straight onto the page: new text boxes, existing text boxes and edited PDF text are edited in place,
with a font selector, size, bold/italic/underline, colour and alignment in the toolbar (no pop-up windows)."""
import pymupdf
from PySide6.QtCore import QSettings, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPixmap, QTextCharFormat, QTextCursor, QTextDocument
from PySide6.QtWidgets import (
    QComboBox, QFrame, QGraphicsProxyWidget, QHBoxLayout, QMenu, QTextEdit, QToolButton, QWidget,
)

import docops
import fonts
import objfmt
import richtext
import theme

GENERIC_FONTS = [("Sans-serif", "Sans Serif"), ("Serif", "Serif"), ("Monospace", "Monospace")]
SIZES = [6, 8, 9, 10, 11, 12, 14, 16, 18, 20, 24, 28, 32, 36, 48, 60, 72, 96]
ALIGN_QT = {"left": Qt.AlignLeft, "center": Qt.AlignHCenter, "right": Qt.AlignRight, "justify": Qt.AlignJustify}
ALIGN_KEY = {v: k for k, v in ALIGN_QT.items()}
ALIGN_BUTTONS = [("left", "⇤", "Align left"), ("center", "↔", "Centre"), ("right", "⇥", "Align right"),
                 ("justify", "☰", "Justify")]
TEXT_PALETTE = [("Black", "#000000"), ("Dark grey", "#555555"), ("Red", "#C62828"), ("Orange", "#EF6C00"),
                ("Green", "#2E7D32"), ("Blue", "#1B3A8A"), ("Purple", "#6A1B9A"), ("White", "#FFFFFF")]


def populate_fonts(combo):
    """Fill a combo box with the generic families and every installed font, each shown in its own typeface."""
    combo.blockSignals(True)
    combo.clear()
    for label, qt_name in GENERIC_FONTS:
        combo.addItem(label, qt_name)
    for fam in fonts.installed_families():
        combo.addItem(fam, fam)
        combo.setItemData(combo.count() - 1, QFont(fam, 14), Qt.FontRole)
    combo.blockSignals(False)


def select_font(combo, family):
    i = combo.findData(family)
    if i < 0:
        i = combo.findText(family, Qt.MatchFixedString)
    if i < 0:
        i = next((n for n, (_l, qt) in enumerate(GENERIC_FONTS)
                  if richtext.family_key(qt) == richtext.family_key(family)), 0)
    combo.blockSignals(True)
    combo.setCurrentIndex(i)
    combo.blockSignals(False)


def _swatch(color, size=14):
    pm = QPixmap(size, size)
    pm.fill(QColor(color))
    return QIcon(pm)


class InlineEdit(QTextEdit):
    """The editor drawn over the page. Esc cancels; Ctrl/Cmd+Enter finishes (clicking elsewhere also finishes)."""
    committed = Signal()
    cancelled = Signal()

    def __init__(self, min_height):
        super().__init__()
        self.min_height = min_height
        self.enter_commits = False                  # single-line form fields: Enter finishes
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setAcceptRichText(False)               # pasted text takes the formatting at the cursor
        self.setAccessibleName("Text being typed on the page")
        self.setLineWrapMode(QTextEdit.WidgetWidth)
        self.document().documentLayout().documentSizeChanged.connect(self.grow)

    def grow(self, _size=None):
        self.setFixedHeight(max(self.min_height, int(self.document().size().height()) + 4))

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.cancelled.emit()
            return
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and (
                e.modifiers() & (Qt.ControlModifier | Qt.MetaModifier) or self.enter_commits):
            self.committed.emit()
            return
        super().keyPressEvent(e)


class InlineTextMixin:
    """Mixed into MainWindow. Needs: doc, page_items, zoom_built, view, edit(), add_annotation(), select_annot(),
    _reselect(), sel_annot, tool, font_size, author, statusBar()."""

    # ───────────────────────────── the toolbar group ─────────────────────────────
    def build_format_group(self):
        s = QSettings()
        self.fmt = dict(family=s.value("text/family", "Sans Serif"), size=float(s.value("text/size", self.font_size)),
                        bold=s.value("text/bold", "false") == "true", italic=s.value("text/italic", "false") == "true",
                        underline=s.value("text/underline", "false") == "true",
                        color=s.value("text/color", "#000000"), align="left")
        self._inline = None
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.fmt_font = QComboBox()
        self.fmt_font.setFixedWidth(230)
        self.fmt_font.setMaxVisibleItems(18)
        self.fmt_font.setFixedHeight(34)
        self.fmt_font.setToolTip("Font: any font installed on this computer")
        populate_fonts(self.fmt_font)
        select_font(self.fmt_font, self.fmt["family"])
        self.fmt_font.activated.connect(lambda *_: self.fmt_apply(family=self.fmt_font.currentData()))
        self.fmt_size = QComboBox()
        self.fmt_size.setEditable(True)
        self.fmt_size.setFixedWidth(64)
        self.fmt_size.setFixedHeight(34)
        self.fmt_size.setToolTip("Text size (pt)")
        for v in SIZES:
            self.fmt_size.addItem(str(v))
        self.fmt_size.setCurrentText(f"{self.fmt['size']:g}")
        self.fmt_size.activated.connect(lambda *_: self._fmt_size_entered())
        self.fmt_size.lineEdit().editingFinished.connect(self._fmt_size_entered)

        def tbtn(text, tip, style=""):
            b = QToolButton()
            b.setText(text)
            b.setToolTip(tip)
            b.setCheckable(True)
            b.setFixedSize(36, 36)                       # comfortable for touch as well as the mouse
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet(style)
            return b

        self.fmt_bold = tbtn("B", "Bold (Ctrl+B)", "font-weight:700")
        self.fmt_italic = tbtn("I", "Italic (Ctrl+I)", "font-style:italic")
        self.fmt_under = tbtn("U", "Underline (Ctrl+U)", "text-decoration:underline")
        self.fmt_bold.clicked.connect(lambda on: self.fmt_apply(bold=on))
        self.fmt_italic.clicked.connect(lambda on: self.fmt_apply(italic=on))
        self.fmt_under.clicked.connect(lambda on: self.fmt_apply(underline=on))
        self.fmt_color = QToolButton()
        self.fmt_color.setToolTip("Text colour")
        self.fmt_color.setPopupMode(QToolButton.InstantPopup)
        self.fmt_color.setFixedSize(46, 36)
        cm = QMenu(self.fmt_color)
        for name, hexv in TEXT_PALETTE:
            cm.addAction(_swatch(hexv), name).triggered.connect(lambda _=False, h=hexv: self.fmt_apply(color=h))
        cm.addSeparator()
        cm.addAction("More colours…").triggered.connect(self._fmt_more_colors)
        self.fmt_color.setMenu(cm)
        self.fmt_aligns = {}
        for key, _sym, tip in ALIGN_BUTTONS:
            b = tbtn("", tip)
            b.setIconSize(QSize(20, 20))
            self._icon_targets.append((b, f"align_{key}", "icon"))
            b.clicked.connect(lambda _=False, k=key: self.fmt_apply(align=k))
            self.fmt_aligns[key] = b
        for w in (self.fmt_font, self.fmt_size, self.fmt_bold, self.fmt_italic, self.fmt_under, self.fmt_color,
                  *self.fmt_aligns.values()):
            lay.addWidget(w)
        self.fmt_group = box
        self._fmt_show(self.fmt)
        return box

    def _fmt_more_colors(self):
        from PySide6.QtWidgets import QColorDialog
        c = QColorDialog.getColor(QColor(self.fmt["color"]), self, "Choose a text colour",
                                  QColorDialog.DontUseNativeDialog)
        if c.isValid():
            self.fmt_apply(color=c.name())

    def _fmt_size_entered(self):
        try:
            v = float(self.fmt_size.currentText().replace("pt", "").strip())
        except ValueError:
            return
        if 1 <= v <= 400:
            self.fmt_apply(size=v)

    def fmt_visible(self):
        sel_text = bool(self.sel_annot) and getattr(self, "_annot_kind", None) == "text"
        rich = self._inline is not None and self._inline["mode"] in ("new", "textbox", "replace")
        return self.tool in ("text", "edittext") or rich or sel_text

    def fmt_update_visibility(self):
        if hasattr(self, "fmt_bar"):
            self.fmt_bar.setVisible(self.fmt_visible())

    # ───────────────────────────── applying formatting ─────────────────────────────
    def fmt_apply(self, **kw):
        """A toolbar control changed: format the selected text in the open editor, else the selected text box,
        else remember it for the next text."""
        if self._inline is not None:
            self._inline_merge(**kw)
        elif self.sel_annot and getattr(self, "_annot_kind", None) == "text":
            self._textbox_merge(**kw)
        else:
            self.fmt.update(kw)
            s = QSettings()
            for k, v in kw.items():
                if k != "align":
                    s.setValue(f"text/{k}", ("true" if v else "false") if isinstance(v, bool) else v)
            self._fmt_show(self.fmt)

    def _char_format(self, kw):
        cf = QTextCharFormat()
        if "family" in kw:
            cf.setFontFamilies([kw["family"]])
        if "size" in kw:
            cf.setFontPointSize(kw["size"])
        if "bold" in kw:
            cf.setFontWeight(QFont.Bold if kw["bold"] else QFont.Normal)
        if "italic" in kw:
            cf.setFontItalic(kw["italic"])
        if "underline" in kw:
            cf.setFontUnderline(kw["underline"])
        if "color" in kw:
            cf.setForeground(QColor(kw["color"]))
        return cf

    def _inline_merge(self, **kw):
        edit = self._inline["edit"]
        if kw.keys() - {"align"}:
            cf = self._char_format(kw)
            edit.textCursor().mergeCharFormat(cf)
            edit.mergeCurrentCharFormat(cf)
        if "align" in kw:
            edit.setAlignment(ALIGN_QT[kw["align"]])
        edit.setFocus()
        self._fmt_sync_from_edit()

    def _textbox_merge(self, **kw):
        """Format every run of the selected text box and redraw it."""
        idx, xref = self.sel_annot
        info = objfmt.text_info(self.doc[idx], xref)
        if info is None:
            return
        doc = QTextDocument()
        doc.setHtml(info["html"])
        cur = QTextCursor(doc)
        cur.select(QTextCursor.Document)
        if kw.keys() - {"align"}:
            cur.mergeCharFormat(self._char_format(kw))
        if "align" in kw:
            block = doc.begin()
            while block.isValid():
                c = QTextCursor(block)
                bf = c.blockFormat()
                bf.setAlignment(ALIGN_QT[kw["align"]])
                c.setBlockFormat(bf)
                block = block.next()
        html = richtext.to_html(doc, self.fmt["size"], "#000000")
        out = []
        ok = self.edit("Format text", lambda d: out.append(objfmt.update_text(d[idx], xref, html=html).xref),
                       pages=[idx])
        if ok and out:
            self._reselect(idx, out[0])

    def _fmt_show(self, f):
        select_font(self.fmt_font, f.get("family", "Sans Serif"))
        self.fmt_size.setCurrentText(f"{f.get('size', 12):g}")
        self.fmt_bold.setChecked(bool(f.get("bold")))
        self.fmt_italic.setChecked(bool(f.get("italic")))
        self.fmt_under.setChecked(bool(f.get("underline")))
        self.fmt_color.setIcon(_swatch(f.get("color", "#000000"), 18))
        self.fmt_color.setIconSize(QSize(18, 18))
        for k, b in self.fmt_aligns.items():
            b.setChecked(k == f.get("align", "left"))

    def _fmt_sync_from_edit(self):
        if self._inline is None:
            return
        edit = self._inline["edit"]
        cf = edit.currentCharFormat()
        name = cf.fontFamilies()[0] if cf.fontFamilies() else cf.font().family()
        brush = cf.foreground()
        self._fmt_show(dict(
            family=name, size=cf.fontPointSize() or self._inline["size"], bold=cf.fontWeight() >= 600,
            italic=cf.fontItalic(), underline=cf.fontUnderline(),
            color=brush.color().name() if brush.style() != Qt.NoBrush and brush.color().isValid() else self.fmt["color"],
            align=ALIGN_KEY.get(edit.alignment() & Qt.AlignHorizontal_Mask, "left")))

    # ───────────────────────────── the inline editor ─────────────────────────────
    def _open_inline(self, mode, idx, rect, html="", base=None, **extra):
        """Show the editor over `rect` (displayed points) of page idx. base: font settings for new text."""
        self.commit_inline()
        item = self.page_items[idx]
        z = self.zoom_built
        k = self.logicalDpiY() / 72.0                     # widget pixels per point
        base = dict(self.fmt, **(base or {}))
        w, h = max(rect.width, 36), max(rect.height, 20)
        edit = InlineEdit(round(h * k))
        edit.document().setDocumentMargin(3 * k)
        accent = theme.tokens()["accent"]
        bg = extra.get("fill") or "#FFFFFF"
        edit.setStyleSheet(f"QTextEdit {{ background: {bg}; border: {max(round(1.5 * k), 1)}px dashed {accent}; }}")
        edit.setFixedWidth(round(w * k))
        edit.setCurrentCharFormat(self._char_format(base))
        edit.setAlignment(ALIGN_QT.get(base.get("align", "left"), Qt.AlignLeft))
        if html:
            edit.setHtml(html)
            c = edit.textCursor()
            c.movePosition(QTextCursor.End)
            edit.setTextCursor(c)
        edit.grow()
        proxy = QGraphicsProxyWidget(item)
        proxy.setWidget(edit)
        proxy.setScale(z / k)
        proxy.setPos(rect.x0 * z, rect.y0 * z)
        proxy.setZValue(30)
        self._inline = dict(mode=mode, idx=idx, rect=pymupdf.Rect(rect), edit=edit, proxy=proxy, base=base,
                            size=base["size"], orig=edit.toPlainText(), html0=None, **extra)
        edit.committed.connect(self.commit_inline)
        edit.cancelled.connect(self.cancel_inline)
        edit.cursorPositionChanged.connect(self._fmt_sync_from_edit)
        proxy.setFocus()
        edit.setFocus()
        self._fmt_sync_from_edit()
        self.fmt_update_visibility()
        self.statusBar().showMessage("Type your text. Click outside the box to finish, Esc to cancel.", 6000)

    def _close_inline(self):
        st, self._inline = self._inline, None
        try:
            st["proxy"].setParentItem(None)
            self.view.scene().removeItem(st["proxy"])
        except (RuntimeError, AttributeError):
            pass
        self.fmt_update_visibility()
        if getattr(self, "_refit_later", False):
            self._refit_later = False
            QTimer.singleShot(0, self.on_view_resized)
        return st

    def cancel_inline(self):
        if getattr(self, "_inline", None) is not None:
            self._close_inline()

    def commit_inline(self):
        """Apply what was typed. Safe to call at any time (does nothing when no editor is open)."""
        if getattr(self, "_inline", None) is None:
            return
        st = self._inline
        try:
            html = richtext.to_html(st["edit"].document(), st["size"], st["base"].get("color", "#000000"))
            plain = st["edit"].toPlainText()
        except RuntimeError:                       # the page was rebuilt underneath it
            self._inline = None
            return
        st = self._close_inline()
        idx, mode = st["idx"], st["mode"]
        if mode == "new":
            if plain.strip():
                rect, out = st["rect"], []
                ok = self.add_annotation("Add text", idx, lambda d: out.append(
                    objfmt.add_text(d[idx], rect, html, author=self.author).xref))
                if ok and out:
                    self._reselect(idx, out[0])
        elif mode == "textbox":
            if html != st["html0"]:
                xref, out = st["xref"], []
                ok = self.edit("Edit text", lambda d: out.append(objfmt.update_text(d[idx], xref, html=html).xref),
                               pages=[idx])
                if ok and out:
                    self._reselect(idx, out[0])
        elif mode == "field":
            if plain != st["orig"]:
                xref = st["xref"]
                self.edit("Fill in form", lambda d: docops.set_widget_value(d[idx], xref, plain), pages=[idx])
        elif mode == "note":
            if plain.strip():
                pp, color = st["pp"], self.tool_color("note")
                self.add_annotation("Add note", idx, lambda d: docops.add_note(
                    d[idx], (pp.x, pp.y), plain, color=color, author=self.author))
        elif mode == "markup":
            if plain.strip():
                per_page, color = st["per_page"], self.tool_color("highlight")
                op = self.annot_opacity / 100

                def fn(doc):
                    for pno, rects in per_page.items():
                        docops.add_markup(doc[pno], "highlight", rects, color=color, opacity=op,
                                          author=self.author, comment=plain)
                self.edit("Add comment", fn, pages=list(per_page))
        elif mode == "comment":
            if plain != st["orig"]:
                xref = st["xref"]
                self.edit("Edit comment", lambda d: docops.set_annot_text(d[idx], xref, plain), pages=[idx])
        elif mode == "replace":
            if plain.strip() and plain != st["orig"]:
                rects, size, result = st["rects"], st["size"], {}
                self.edit("Edit text", lambda d: result.__setitem__(
                    "fit", objfmt.replace_text_html(d[idx], rects, html, size, plain)), pages=[idx])
                if result.get("fit") is False:
                    self.statusBar().showMessage("The new text is longer than the space, so part of it may be cut off.",
                                                 8000)

    # ---- entry points
    def start_inline_new(self, idx, rect):
        self._open_inline("new", idx, pymupdf.Rect(rect))

    def start_inline_textbox(self, idx, xref):
        info = objfmt.text_info(self.doc[idx], xref)
        if info is None:
            return
        a = docops.annot_by_xref(self.doc[idx], xref)
        if a is not None:
            self.select_annot(idx, a)
        self._open_inline("textbox", idx, info["rect"], info["html"], xref=xref, fill=info["fill"])
        st = self._inline
        st["html0"] = richtext.to_html(st["edit"].document(), st["size"], "#000000")

    def start_inline_field(self, idx, rect, w):
        """Fill in a text form field right on the page. Enter finishes a one-line field."""
        h = rect.height
        base = dict(size=round(min(max(h * 0.62, 9), 14), 1), color="#000000", bold=False, italic=False,
                    underline=False, align="left")
        self._open_inline("field", idx, rect, "", base=base, xref=w["xref"], fill="#F4F8FF")
        st = self._inline
        edit = st["edit"]
        edit.enter_commits = not w["multiline"]
        edit.clear()
        edit.textCursor().insertText(str(w["value"] or ""), self._char_format(base))
        edit.selectAll()
        edit.setFocus()
        st["orig"] = edit.toPlainText()
        self.statusBar().showMessage("Type the answer. " + ("Press Enter" if not w["multiline"] else "Click outside")
                                     + " to finish, Esc to cancel.", 6000)

    def _small_box(self, x, y, w=210, h=64):
        return pymupdf.Rect(x, y, x + w, y + h)

    def start_inline_note(self, idx, pt, pp):
        """A new sticky note: type it where it will sit. Nothing is added unless some text is typed."""
        base = dict(size=11, color="#000000", bold=False, italic=False, underline=False, align="left")
        self._open_inline("note", idx, self._small_box(pt.x(), pt.y()), "", base=base, pp=pp, fill="#FFF8D6")
        self._inline["edit"].setPlaceholderText("Type your note")
        self.statusBar().showMessage("Type the note. Click outside to add it, Esc to cancel.", 6000)

    def start_inline_markup(self, idx, per_page, anchor):
        """Highlight the selected text with a comment typed right below it."""
        base = dict(size=11, color="#000000", bold=False, italic=False, underline=False, align="left")
        self._open_inline("markup", idx, self._small_box(anchor.x0, anchor.y1 + 4), "", base=base,
                          per_page=per_page, fill="#FFF8D6")
        self._inline["edit"].setPlaceholderText("Type your comment")
        self.statusBar().showMessage("Type the comment. Click outside to add it, Esc to cancel.", 6000)

    def start_inline_comment(self, idx, xref):
        """Edit the text of a comment (note or markup) right beside it on the page."""
        page = self.doc[idx]
        a = docops.annot_by_xref(page, xref)
        if a is None:
            return
        r = docops.page_to_displayed(page, a.rect)
        rect = pymupdf.Rect(r.x0, r.y1 + 2, r.x0 + max(200, r.width), r.y1 + 2 + max(64, r.height))
        base = dict(size=11, color="#000000", bold=False, italic=False, underline=False, align="left")
        self._open_inline("comment", idx, rect, "", base=base, xref=xref, fill="#FFF8D6")
        edit = self._inline["edit"]
        edit.clear()
        edit.textCursor().insertText(a.info.get("content", "").strip(), self._char_format(base))
        edit.moveCursor(QTextCursor.End)
        edit.setFocus()
        self._inline["orig"] = edit.toPlainText()

    def start_inline_replace(self, idx, rects, rect, text, size, color, family):
        base = dict(size=size, color=color, family=family, bold=False, italic=False, underline=False)
        self._open_inline("replace", idx, rect, "", base=base, rects=rects)
        edit = self._inline["edit"]
        edit.clear()
        edit.textCursor().insertText(text, self._char_format(base))
        edit.selectAll()
        edit.setFocus()
        self._inline["orig"] = edit.toPlainText()
