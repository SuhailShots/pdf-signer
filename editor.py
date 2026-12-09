"""Editing for the main window: tools, text selection and copy, find, annotations, forms, links, undo.

EditorMixin is mixed into MainWindow (app.py). It relies on these MainWindow members: doc, path, work,
view, page_items, zoom_built, current_page, thumbs, stack, and the methods go_to_page, rebuild,
clear_placements, update_state, show_banner.
"""
import getpass
import os
import time
import webbrowser

import pymupdf
from PySide6.QtCore import QPointF, QRectF, QSettings, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QAction, QBrush, QColor, QGuiApplication, QKeySequence, QPainterPath, QPen, QPixmap)
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFrame, QGraphicsLineItem, QGraphicsProxyWidget, QGraphicsPathItem, QGraphicsRectItem, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QSlider, QSpinBox, QToolButton, QVBoxLayout, QWidget,
)

import docops
import editdialogs as dlg
import fonts
import formatdlg
import icons
import objfmt
import theme
from textsel import PageText, TextSelection
from workdoc import NeedsPassword, WorkDoc

# id → (icon, tooltip)
TOOLS = {
    "select": ("pointer", "Select text and objects (V)"),
    "edittext": ("edittext", "Edit text: click a line or select text, then type"),
    "hand": ("hand", "Hand tool: drag to move around (H)"),
    "highlight": ("highlight", "Highlight text"),
    "underline": ("underline", "Underline text"),
    "strikeout": ("strikethrough", "Strike through text"),
    "squiggly": ("squiggly", "Squiggly underline"),
    "note": ("note", "Sticky note: click where it should go"),
    "text": ("textbox", "Add text: click or drag a box"),
    "draw": ("draw", "Draw freehand"),
    "rect": ("rect", "Rectangle"),
    "ellipse": ("ellipse", "Ellipse"),
    "line": ("line", "Line"),
    "arrow": ("arrow", "Arrow"),
    "stamp": ("stamp", "Stamp"),
    "redact": ("redact", "Redact: drag over what to remove"),
    "image": ("image", "Add an image: drag where it should go"),
    "link": ("link", "Add a link: drag over the area"),
    "snapshot": ("snapshot", "Snapshot: copy an area as a picture"),
    "formfield": ("form", "Add a form field"),
    "field": ("field", "Place a signature field (F)"),
}
MODES = [("comment", "Comment"), ("edit", "Edit"), ("forms", "Forms"), ("sign", "Sign"), ("protect", "Protect")]
TOOL_MODE = {"highlight": "comment", "underline": "comment", "strikeout": "comment", "squiggly": "comment",
             "note": "comment", "draw": "comment", "rect": "comment", "ellipse": "comment", "line": "comment",
             "arrow": "comment", "stamp": "comment", "edittext": "edit", "text": "edit", "image": "edit",
             "link": "edit", "snapshot": "edit", "formfield": "forms", "field": "sign", "redact": "protect"}
MARKUP_TOOLS = {"highlight", "underline", "strikeout", "squiggly"}
TEXT_TOOLS = {"select", "edittext"} | MARKUP_TOOLS
RUBBER_TOOLS = {"text", "rect", "ellipse", "line", "arrow", "stamp", "redact", "image", "link", "snapshot",
                "formfield"}
STICKY = TEXT_TOOLS | {"hand", "draw", "field"}
DEFAULT_COLORS = {"highlight": "#FFE600", "underline": "#2F80ED", "strikeout": "#E53935", "squiggly": "#E53935",
                  "note": "#FFD54F", "text": "#000000", "draw": "#E53935", "rect": "#E53935", "ellipse": "#E53935",
                  "line": "#E53935", "arrow": "#E53935", "redact": "#000000"}
PALETTE = [("Yellow", "#FFE600"), ("Green", "#3CCB4C"), ("Blue", "#2F80ED"), ("Pink", "#FF5FA2"),
           ("Orange", "#FF9800"), ("Red", "#E53935"), ("Purple", "#8E44AD"), ("Black", "#000000"),
           ("Gray", "#808080"), ("White", "#FFFFFF")]
WITH_COLOR = MARKUP_TOOLS | {"note", "text", "draw", "rect", "ellipse", "line", "arrow"}
WITH_WIDTH = {"draw", "rect", "ellipse", "line", "arrow"}
WITH_OPACITY = {"highlight", "draw", "rect", "ellipse", "line", "arrow"}
SHAPES = [("rect", "Rectangle"), ("ellipse", "Ellipse"), ("line", "Line"), ("arrow", "Arrow")]
HOVER_REACH = 14          # points: how close to a word a press must be to start selecting text
MOVE_SLOP = 4             # pixels before a click becomes a drag


def swatch(color, size=16):
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    from PySide6.QtGui import QPainter
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(color))
    p.setPen(QPen(QColor(0, 0, 0, 70), 1))
    p.drawEllipse(1, 1, size - 2, size - 2)
    p.end()
    return pm


class FindBar(QFrame):
    changed = Signal(str, bool)
    step = Signal(int)
    closed = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("FindBar")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 8, 10, 8)
        lay.setSpacing(8)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("Find in document")
        self.edit.setMinimumWidth(240)
        self.edit.setClearButtonEnabled(True)
        self.case = QCheckBox("Match case")
        self.count = QLabel("")
        self.count.setObjectName("Muted")
        self.prev = QToolButton()
        self.next = QToolButton()
        self.close_btn = QToolButton()
        for b, name in ((self.prev, "chev_up"), (self.next, "chev_down"), (self.close_btn, "close")):
            b.setCursor(Qt.PointingHandCursor)
            b.setIcon(icons.icon(name, theme.tokens()["icon"], size=18))
        self.close_btn.setToolTip("Close find (Esc)")
        self.prev.setToolTip("Previous match (⇧⌘G)")
        self.next.setToolTip("Next match (⌘G)")
        for w in (self.edit, self.prev, self.next, self.case, self.count):
            lay.addWidget(w)
        lay.addStretch(1)
        lay.addWidget(self.close_btn)
        self._timer = QTimer(self, singleShot=True, interval=220)
        self._timer.timeout.connect(lambda: self.changed.emit(self.edit.text(), self.case.isChecked()))
        self.edit.textChanged.connect(lambda *_: self._timer.start())
        self.case.toggled.connect(lambda *_: self._timer.start())
        self.edit.returnPressed.connect(lambda: self.step.emit(1))
        self.prev.clicked.connect(lambda: self.step.emit(-1))
        self.next.clicked.connect(lambda: self.step.emit(1))
        self.close_btn.clicked.connect(self.closed)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.closed.emit()
        else:
            super().keyPressEvent(e)

    def restyle(self):
        t = theme.tokens()
        for b, name in ((self.prev, "chev_up"), (self.next, "chev_down"), (self.close_btn, "close")):
            b.setIcon(icons.icon(name, t["icon"], size=18))


class EditorMixin:
    # ───────────────────────────── setup ─────────────────────────────
    def init_editor(self):
        self.work = None
        self.tool = "select"
        self.shape_kind = "rect"
        self.stamp_name = "Approved"
        self.stamp_image = None
        s = QSettings()
        self.tool_colors = {k: s.value(f"color/{k}", v) for k, v in DEFAULT_COLORS.items()}
        self.annot_width = int(s.value("annot/width", 2))
        self.annot_opacity = int(s.value("annot/opacity", 100))
        self.font_size = int(s.value("annot/fontsize", 14))
        self.author = s.value("author", "") or getpass.getuser()
        self.selection = TextSelection()
        self._texts = {}
        self._sel_items = []
        self.sel_annot = None              # (page, xref) of the selected annotation
        self._annot_kind = None            # 'text', 'image' or None for the selected annotation
        self._inline = None                # the editor open on the page, if any (see inlinetext.py)
        self._annot_movable = False
        self._annot_item = None
        self._drag = None
        self._rubber = None
        self._dbl = (0.0, -1, -1)
        self._find_hits = []               # [(page, Rect in displayed points)]
        self._find_items = []
        self._find_cur = -1
        self._find_iter = None
        self._find_job = QTimer(self, interval=0)
        self._find_job.timeout.connect(self._find_tick)
        self._warned_signatures = False
        self._page_links = {}
        self._page_widgets = {}
        self._form_items = []
        self.show_form_highlight = True
        self._val_timer = QTimer(self, singleShot=True, interval=500)
        self._val_timer.timeout.connect(self.validate_signatures)
        self.doc_actions = []
        self.tool_buttons = {}

    @staticmethod
    def _label(text, name=None):
        lb = QLabel(text)
        if name:
            lb.setObjectName(name)
        return lb

    def tool_color(self, tool=None):
        return self.tool_colors.get(tool or self.tool, "#000000")

    # ───────────────────────────── toolbars ─────────────────────────────
    def build_toolbars(self):
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.nav_bar = self._nav_bar()           # placed in the status bar at the bottom of the window
        v.addWidget(self._tool_bar())
        v.addWidget(self._format_bar())
        return box

    def _format_bar(self):
        """A strip under the tools with the text controls; it is only there while text is being worked on, so the
        tool row never runs out of room."""
        self.fmt_bar = QWidget()
        self.fmt_bar.setObjectName("Toolbar")
        self.fmt_bar.setFixedHeight(48)
        lay = QHBoxLayout(self.fmt_bar)
        lay.setContentsMargins(10, 0, 10, 0)
        lay.addWidget(self.build_format_group())
        lay.addStretch(1)
        self.fmt_bar.hide()
        return self.fmt_bar

    def _nav_bar(self):
        from PySide6.QtWidgets import QComboBox
        bar = QWidget()
        bar.setObjectName("StatusNav")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(6, 0, 6, 0)
        lay.setSpacing(2)
        # The two side panels are opened from the icon rail on the left; these buttons only carry their state.
        self.btn_thumbs = self._tool("sidebar", "Side panel: pages, bookmarks, comments, signatures", checkable=True)
        self.btn_thumbs.setParent(bar)
        self.btn_thumbs.hide()
        self.btn_thumbs.toggled.connect(lambda on: (self.left.setVisible(on), self._sync_rail()))
        self.btn_find = self._tool("search", "Find (⌘F)", self.show_find)
        self.btn_find.setParent(bar)                  # Find lives on the left rail; ⌘F still works
        self.btn_find.hide()
        self.btn_prev = self._tool("chev_left", "Previous page", lambda: self.go_to_page(self.current_page - 1))
        self.page_edit = QLineEdit("0")
        self.page_edit.setObjectName("PageEdit")
        self.page_edit.setFixedWidth(42)
        self.page_edit.setAlignment(Qt.AlignCenter)
        self.page_edit.returnPressed.connect(self._page_entered)
        self.page_total = self._label("/ 0", "Muted")
        self.btn_next = self._tool("chev_right", "Next page", lambda: self.go_to_page(self.current_page + 1))
        for w in (self.btn_prev, self.page_edit, self.page_total, self.btn_next):
            lay.addWidget(w)
        lay.addSpacing(14)
        self.btn_zoom_out = self._tool("zoom_out", "Zoom out (⌘−)", lambda: self.set_zoom(self.zoom / 1.2))
        self.zoom_box = QComboBox()
        self.zoom_box.setObjectName("ZoomBox")
        self.zoom_box.setEditable(True)
        self.zoom_box.setFixedWidth(108)
        self.zoom_box.addItems([f"{z}%" for z in (50, 75, 100, 125, 150, 200, 300, 400)] + ["Fit width", "Fit page"])
        self.zoom_box.activated.connect(lambda i: self._zoom_entered(self.zoom_box.itemText(i)))
        self.zoom_box.lineEdit().returnPressed.connect(lambda: self._zoom_entered(self.zoom_box.currentText()))
        self.btn_zoom_in = self._tool("zoom_in", "Zoom in (⌘+)", lambda: self.set_zoom(self.zoom * 1.2))
        self.btn_fit_w = self._tool("fit_width", "Fit width", self.fit_width)
        self.btn_fit_p = self._tool("fit_page", "Fit page", self.fit_page)
        for w in (self.btn_zoom_out, self.zoom_box, self.btn_zoom_in, self.btn_fit_w, self.btn_fit_p):
            lay.addWidget(w)
        self.btn_rot_l = self._tool("rotate_left", "Rotate pages counter-clockwise", lambda: self.rotate_selected(-90))
        self.btn_rot_r = self._tool("rotate_right", "Rotate pages clockwise", lambda: self.rotate_selected(90))
        lay.addSpacing(8)
        lay.addWidget(self.btn_rot_l)
        lay.addWidget(self.btn_rot_r)
        self.btn_panel = self._tool("panel", "Signing panel", checkable=True)
        self.btn_panel.setParent(bar)
        self.btn_panel.hide()
        self.btn_panel.toggled.connect(lambda on: (self.right.setVisible(on), self._sync_rail()))
        return bar

    def _tool_bar(self):
        bar = QWidget()
        bar.setObjectName("Toolbar")
        bar.setFixedHeight(44)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(10, 0, 10, 0)
        lay.setSpacing(2)

        def tool_btn(tid, text=None):
            icon, tip = TOOLS[tid]
            b = self._tool(icon, tip, checkable=True, text=text)
            b.clicked.connect(lambda _=False, t=tid: self.set_tool(t))
            self.tool_buttons[tid] = b
            return b

        def sep():
            f = QFrame()
            f.setObjectName("Divider")
            f.setFixedHeight(22)
            lay.addSpacing(5)
            lay.addWidget(f)
            lay.addSpacing(5)

        self.btn_save = self._tool("save", "Save (⌘S)", self.save)
        self.btn_undo = self._tool("undo", "Undo (⌘Z)", self.undo)
        self.btn_redo = self._tool("redo", "Redo (⇧⌘Z)", self.redo)
        for b in (self.btn_save, self.btn_undo, self.btn_redo):
            lay.addWidget(b)
        sep()
        self.btn_select = tool_btn("select")
        lay.addWidget(self.btn_select)
        lay.addWidget(tool_btn("hand"))
        sep()

        # Each mode has its own group of tools; only the active mode's group is shown.
        self.mode_groups = {}

        def group(mode):
            g = QWidget()
            gl = QHBoxLayout(g)
            gl.setContentsMargins(0, 0, 0, 0)
            gl.setSpacing(2)
            self.mode_groups[mode] = g
            lay.addWidget(g)
            return gl

        def action_btn(gl, icon, text, tip, slot):
            b = self._tool(icon, tip, slot, text=text)
            gl.addWidget(b)
            return b

        g = group("comment")
        for t in ("highlight", "underline", "strikeout", "squiggly", "note", "draw"):
            g.addWidget(tool_btn(t))
        self.shapes_btn = self._menu_tool("shapes", "Shapes: rectangle, ellipse, line, arrow")
        menu = QMenu(self.shapes_btn)
        for kind, name in SHAPES:
            act = menu.addAction(name)
            act.triggered.connect(lambda _=False, k=kind: self.pick_shape(k))
        self.shapes_btn.setMenu(menu)
        g.addWidget(self.shapes_btn)
        self.stamp_btn = self._menu_tool("stamp", "Stamp")
        smenu = QMenu(self.stamp_btn)
        for name in docops.STAMPS:
            smenu.addAction(name).triggered.connect(lambda _=False, n=name: self.pick_stamp(n))
        smenu.addSeparator()
        smenu.addAction("Image stamp…").triggered.connect(self.pick_image_stamp)
        self.stamp_btn.setMenu(smenu)
        g.addWidget(self.stamp_btn)

        g = group("edit")
        g.addWidget(tool_btn("edittext", "Edit text"))
        g.addWidget(tool_btn("text", "Add text"))
        g.addWidget(tool_btn("image", "Image"))
        g.addWidget(tool_btn("link", "Link"))
        g.addWidget(tool_btn("snapshot", "Snapshot"))

        g = group("forms")
        g.addWidget(tool_btn("formfield", "Add form field"))
        self.act_buttons = {}
        self.act_buttons["flatten_forms"] = action_btn(g, "form", "Flatten forms",
                                                       "Make the filled-in answers permanent", self.flatten_forms_action)

        g = group("sign")
        self.btn_field = tool_btn("field", "Place signature")
        g.addWidget(self.btn_field)
        self.act_buttons["validate"] = action_btn(g, "sigcheck", "Verify signatures",
                                                  "Check every signature in this document", self.validate_signatures)
        self.act_buttons["appearance"] = action_btn(g, "stamp", "Appearance",
                                                    "Choose how your visible signature looks",
                                                    self.customize_appearance)

        g = group("protect")
        g.addWidget(tool_btn("redact", "Redact"))
        self.act_buttons["apply_redact"] = action_btn(g, "check", "Apply redactions",
                                                      "Remove the marked content for good", self.apply_redactions_action)
        self.act_buttons["password"] = action_btn(g, "lock", "Password",
                                                  "Protect the document with a password", self.protect_action)
        self.act_buttons["scrub"] = action_btn(g, "trash", "Remove hidden info",
                                               "Remove metadata, attachments and scripts", self.scrub_action)
        lay.addStretch(1)
        self.btn_delete = self._tool("trash", "Delete the selected comment or field (⌫)", self.delete_selected)
        lay.addWidget(self.btn_delete)
        lay.addSpacing(6)

        # style controls for the active tool
        self.style_box = QWidget()
        sl = QHBoxLayout(self.style_box)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(6)
        self.color_btn = QToolButton()
        self.color_btn.setCursor(Qt.PointingHandCursor)
        self.color_btn.setToolTip("Colour")
        self.color_btn.setPopupMode(QToolButton.InstantPopup)
        cm = QMenu(self.color_btn)
        for name, hexv in PALETTE:
            a = cm.addAction(QIcon_from(swatch(hexv)), name)
            a.triggered.connect(lambda _=False, h=hexv: self.set_color(h))
        cm.addSeparator()
        cm.addAction("More colours…").triggered.connect(self.more_colors)
        self.color_btn.setMenu(cm)
        self.width_spin = QSpinBox()
        self.width_spin.setRange(1, 24)
        self.width_spin.setValue(self.annot_width)
        self.width_spin.setSuffix(" pt")
        self.width_spin.setToolTip("Line width")
        self.width_spin.valueChanged.connect(lambda v: self._set_style("annot_width", v, "annot/width"))
        self.opacity = QSlider(Qt.Horizontal)
        self.opacity.setRange(10, 100)
        self.opacity.setValue(self.annot_opacity)
        self.opacity.setFixedWidth(80)
        self.opacity.setToolTip("Opacity")
        self.opacity.valueChanged.connect(lambda v: self._set_style("annot_opacity", v, "annot/opacity"))
        self.size_spin = QSpinBox()
        self.size_spin.setRange(6, 120)
        self.size_spin.setValue(self.font_size)
        self.size_spin.setSuffix(" pt")
        self.size_spin.setToolTip("Text size")
        self.size_spin.valueChanged.connect(lambda v: self._set_style("font_size", v, "annot/fontsize"))
        self.style_labels = {"opacity": QLabel("Opacity")}
        for w in (self.color_btn, self.width_spin, self.size_spin, self.style_labels["opacity"], self.opacity):
            sl.addWidget(w)
        lay.addWidget(self.style_box)
        self._refresh_style_controls()
        return bar

    def _menu_tool(self, icon, tip):
        b = QToolButton()
        b.setToolTip(tip)
        b.setCheckable(True)
        b.setIconSize(QSize(20, 20))
        b.setCursor(Qt.PointingHandCursor)
        b.setPopupMode(QToolButton.InstantPopup)
        self._icon_targets.append((b, icon, "icon"))
        return b

    def _set_style(self, attr, value, key):
        setattr(self, attr, value)
        QSettings().setValue(key, value)

    def _refresh_style_controls(self):
        t = self.tool
        self.color_btn.setVisible(t in WITH_COLOR and t != "text")
        self.width_spin.setVisible(t in WITH_WIDTH)
        self.size_spin.setVisible(False)                   # the format group has the size
        self.fmt_update_visibility()
        self.opacity.setVisible(t in WITH_OPACITY)
        self.style_labels["opacity"].setVisible(t in WITH_OPACITY)
        if t in WITH_COLOR:
            self.color_btn.setIcon(QIcon_from(swatch(self.tool_color(), 18)))

    def set_color(self, hexv):
        if self.tool in WITH_COLOR:
            self.tool_colors[self.tool] = hexv
            QSettings().setValue(f"color/{self.tool}", hexv)
            self._refresh_style_controls()
            if self.sel_annot:                         # recolour the selected comment too
                pg, xref = self.sel_annot
                self.edit("Change colour", lambda d: docops.set_annot_color(d[pg], xref, hexv), pages=[pg])

    def more_colors(self):
        from PySide6.QtWidgets import QColorDialog
        c = QColorDialog.getColor(QColor(self.tool_color()), self, "Choose a colour", QColorDialog.DontUseNativeDialog)
        if c.isValid():
            self.set_color(c.name())

    def pick_shape(self, kind):
        self.shape_kind = kind
        icon = {"rect": "rect", "ellipse": "ellipse", "line": "line", "arrow": "arrow"}[kind]
        self._icon_targets[:] = [(w, n, k) if w is not self.shapes_btn else (w, icon, k)
                                 for w, n, k in self._icon_targets]
        self.apply_theme()
        self.set_tool(kind)

    def pick_stamp(self, name):
        self.stamp_name, self.stamp_image = name, None
        self.set_tool("stamp")

    def pick_image_stamp(self):
        path, _ = dlg.QFileDialog.getOpenFileName(self, "Choose the stamp image", "",
                                                  "Images (*.png *.jpg *.jpeg *.bmp)")
        if path:
            self.stamp_image = path
            self.set_tool("stamp")

    # ───────────────────────────── tools ─────────────────────────────
    def set_mode(self, mode, open_panel=True):
        """Show the tools of one kind of work: comment, edit, forms, sign or protect."""
        if mode not in self.mode_groups:
            mode = "comment"
        self.mode = mode
        for m, g in self.mode_groups.items():
            g.setVisible(m == mode)
        for m, b in self.mode_tabs.items():
            b.setChecked(m == mode)
        if TOOL_MODE.get(self.tool, mode) != mode:
            self.set_tool("select")
        if mode == "sign" and open_panel and self.doc is not None and not self.right.isVisible():
            self.btn_panel.setChecked(True)
        if hasattr(self, "sign_btn"):
            self.update_state()

    def set_tool(self, tool):
        if tool not in TOOLS:
            tool = "select"
        if self.doc is None and tool != "select":
            tool = "select"
        if tool in TOOL_MODE and TOOL_MODE[tool] != getattr(self, "mode", None) and hasattr(self, "mode_tabs"):
            self.set_mode(TOOL_MODE[tool], open_panel=False)
        if getattr(self, "_inline", None) is not None:
            self.commit_inline()
        self.tool = tool
        self.sign_mode = tool == "field"
        for tid, b in self.tool_buttons.items():
            b.setChecked(tid == tool)
        self.shapes_btn.setChecked(tool in dict(SHAPES))
        self.stamp_btn.setChecked(tool == "stamp")
        self.view.setDragMode(self.view.DragMode.ScrollHandDrag if tool == "hand" else self.view.DragMode.NoDrag)
        cursor = {"hand": Qt.OpenHandCursor, "select": Qt.ArrowCursor}.get(tool, Qt.CrossCursor)
        self.view.viewport().setCursor(cursor)
        self._cancel_drag()
        if tool not in TEXT_TOOLS:
            self.clear_selection()
        self.add_field_btn.setCheckable(True)
        self.add_field_btn.setChecked(tool == "field")
        self._refresh_style_controls()
        hint = {
            "field": "Click or drag on a page to place a signature field. Press Esc when done.",
            "note": "Click where the note should go.", "text": "Click or drag where the text should go, then type.",
            "edittext": "Click a line of text (or select some), then type the new text.",
            "stamp": "Click where the stamp should go.", "redact": "Drag over the area to mark for redaction.",
            "snapshot": "Drag over the area to copy as a picture.", "link": "Drag over the area to make a link.",
            "image": "Drag a box where the image should go.", "formfield": "Drag a box for the new field.",
            "draw": "Press and drag to draw.", "hand": "Drag to move around the page.",
        }.get(tool, "Drag over text to " + {"highlight": "highlight it.", "underline": "underline it.",
                                            "strikeout": "strike it through.", "squiggly": "underline it."}[tool]
              if tool in MARKUP_TOOLS else "")
        self.statusBar().showMessage(hint) if hint else self.statusBar().clearMessage()

    def _cancel_drag(self):
        self._drag = None
        self._remove_rubber()

    # ───────────────────────────── geometry helpers ─────────────────────────────
    def _pt(self, item, scene_pos):
        """Scene position → point on the displayed page, in points."""
        lp = item.mapFromScene(scene_pos)
        z = self.zoom_built
        return QPointF(lp.x() / z, lp.y() / z)

    def _page_at(self, scene_pos, nearest=False):
        item = self.view.page_item_at(scene_pos)
        if item is None and nearest and self.page_items:
            y = scene_pos.y()
            item = min(self.page_items, key=lambda it: abs(it.y() + it.h / 2 - y))
        return (self.page_items.index(item), item) if item is not None else (None, None)

    def _clamp(self, item, pt):
        z = self.zoom_built
        return QPointF(min(max(pt.x(), 0), item.w / z), min(max(pt.y(), 0), item.h / z))

    def text_for(self, i):
        if i < 0 or i >= len(self.doc):
            return None
        if i not in self._texts:
            self._texts[i] = PageText(self.doc[i])
        return self._texts[i]

    def _links_for(self, i):
        if i not in self._page_links:
            page = self.doc[i]
            self._page_links[i] = [(docops.page_to_displayed(page, l["rect"]), l) for l in docops.list_links(page)]
        return self._page_links[i]

    def _widgets_for(self, i):
        if i not in self._page_widgets:
            page = self.doc[i]
            self._page_widgets[i] = [(docops.page_to_displayed(page, w["rect"]), w) for w in docops.list_widgets(page)
                                     if not w["readonly"] and w["kind"] != "button"]
        return self._page_widgets[i]

    def _to_page_point(self, i, pt):
        return pymupdf.Point(pt.x(), pt.y()) * self.doc[i].derotation_matrix

    def _to_page_rect(self, i, a, b):
        return docops.displayed_to_page(self.doc[i], pymupdf.Rect(min(a.x(), b.x()), min(a.y(), b.y()),
                                                                  max(a.x(), b.x()), max(a.y(), b.y())))

    # ───────────────────────────── mouse ─────────────────────────────
    def tool_mouse(self, kind, e):
        """Called by the page view first. Returns True when the event was handled here."""
        if self.doc is None or self.stack.currentIndex() != 1:
            return False
        t = self.tool
        pos = self.view.mapToScene(e.position().toPoint())
        if kind == "press" and self._inline is not None:
            hit = self.view.scene().itemAt(pos, self.view.transform())
            if not isinstance(hit, QGraphicsProxyWidget):         # a click outside the editor finishes it
                self.commit_inline()
                if t == "text":                                    # ...and does not start another box right away
                    return True
        if t in ("hand", "field"):
            return False
        if kind == "press":
            if e.button() != Qt.LeftButton:
                return False
            hit = self.view.scene().itemAt(pos, self.view.transform())
            if isinstance(hit, self._interactive):
                return False
            return self._press(t, pos, e)
        if kind == "move":
            return self._move(t, pos, e)
        if kind == "release":
            return self._release(t, pos, e)
        if kind == "double":
            return self._double(t, pos, e)
        return False

    def _press(self, t, pos, e):
        idx, item = self._page_at(pos)
        if item is None:
            self.clear_selection()
            return False
        pt = self._pt(item, pos)
        self.view.setFocus()
        if t in TEXT_TOOLS:
            return self._text_press(t, idx, item, pt, pos, e)
        if t == "note":
            self._drag = dict(kind="click", idx=idx, pt=pt, start=pos)
            return True
        if t in RUBBER_TOOLS:
            self._drag = dict(kind="rubber", idx=idx, item=item, a=pt, b=pt, start=pos)
            self._start_rubber(t, item, pt)
            return True
        if t == "draw":
            self._drag = dict(kind="draw", idx=idx, item=item, pts=[pt], start=pos)
            path = QGraphicsPathItem(item)
            c = QColor(self.tool_color())
            c.setAlphaF(self.annot_opacity / 100)
            path.setPen(QPen(c, self.annot_width * self.zoom_built, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            path.setZValue(8)
            self._drag["path"] = path
            self._rubber = path
            return True
        return False

    def _text_press(self, t, idx, item, pt, pos, e):
        if t == "select" and self._start_annot_drag(idx, pt, pos):
            return True
        now = time.monotonic()
        texts = self.text_for(idx)
        self.clear_annot_selection()
        if now - self._dbl[0] < 0.45 and self._dbl[1] == idx and texts is not None and len(texts):
            w = texts.word_at(pt.x(), pt.y())
            if w is not None:                                       # triple click: the whole line
                line = texts.line_of(w)
                self.selection.set((idx, line[0], 0), (idx, line[-1], len(texts.words[line[-1]][1])))
                self.refresh_selection_items()
                self._dbl = (0.0, -1, -1)
                self._drag = dict(kind="done")
                return True
        hit = texts.hit(pt.x(), pt.y(), reach=HOVER_REACH) if texts is not None and len(texts) else None
        if hit is not None and (e.modifiers() & Qt.ShiftModifier) and self.selection.a is not None:
            self.selection.set(self.selection.a, (idx, hit[0], hit[1]))
            self.refresh_selection_items()
            self._drag = dict(kind="text", idx=idx, start=pos, moved=True)
            return True
        if hit is None:
            self.clear_selection()
            self._drag = dict(kind="click", idx=idx, pt=pt, start=pos)
            return True
        a = (idx, hit[0], hit[1])
        self.selection.set(a, a)
        self.refresh_selection_items()
        self._drag = dict(kind="text", idx=idx, pt=pt, start=pos, moved=False)
        return True

    def _moved(self, d, pos):
        s = d["start"]
        return abs(pos.x() - s.x()) + abs(pos.y() - s.y()) > MOVE_SLOP / max(self.view.transform().m11(), 0.01)

    def _move(self, t, pos, e):
        d = self._drag
        if d is None:
            self._hover(t, pos)
            return False
        kind = d["kind"]
        if kind == "annot":
            self._annot_drag_to(d, pos, e)
            return True
        if kind == "text":
            idx, item = self._page_at(pos, nearest=True)
            if item is None:
                return True
            pt = self._pt(item, pos)
            texts = self.text_for(idx)
            h = texts.hit(pt.x(), pt.y(), reach=1e6) if texts is not None and len(texts) else None
            if h is not None:
                self.selection.set(self.selection.a, (idx, h[0], h[1]))
                d["moved"] = d["moved"] or self._moved(d, pos)
                self.refresh_selection_items()
            self._autoscroll(e)
            return True
        if kind == "rubber":
            item = d["item"]
            d["b"] = self._clamp(item, self._pt(item, pos))
            self._update_rubber(t, d)
            return True
        if kind == "draw":
            item = d["item"]
            pt = self._clamp(item, self._pt(item, pos))
            d["pts"].append(pt)
            z = self.zoom_built
            path = QPainterPath(QPointF(d["pts"][0].x() * z, d["pts"][0].y() * z))
            for p in d["pts"][1:]:
                path.lineTo(p.x() * z, p.y() * z)
            d["path"].setPath(path)
            return True
        return True

    def _autoscroll(self, e):
        vp = self.view.viewport().rect()
        y = e.position().toPoint().y()
        sb = self.view.verticalScrollBar()
        if y < 24:
            sb.setValue(sb.value() - 24)
        elif y > vp.height() - 24:
            sb.setValue(sb.value() + 24)

    def _release(self, t, pos, e):
        d, self._drag = self._drag, None
        if d is None:
            return False
        kind = d["kind"]
        if kind == "done":
            return True
        if kind == "annot":
            self._finish_annot_drag(d)
            return True
        if kind == "text":
            if t == "edittext":
                self._edit_text_release(d, pos)
            elif self.selection.empty():
                self.clear_selection()
                self._click_actions(d["idx"], self._pt(self.page_items[d["idx"]], pos))
            elif t in MARKUP_TOOLS:
                self.markup_selection(t)
            return True
        if kind == "click":
            idx = d["idx"]
            if t == "note":
                self.place_note(idx, d["pt"])
            else:
                self._click_actions(idx, d["pt"])
            return True
        if kind == "rubber":
            self._finish_rubber(t, d)
            return True
        if kind == "draw":
            self._remove_rubber()
            self.finish_draw(d)
            return True
        return True

    def _double(self, t, pos, e):
        if t not in TEXT_TOOLS or e.button() != Qt.LeftButton:
            return False
        idx, item = self._page_at(pos)
        if item is None:
            return False
        pt = self._pt(item, pos)
        page = self.doc[idx]
        a = docops.find_annot(page, self._to_page_point(idx, pt))
        if a is not None:
            kind = objfmt.kind_of(page, a)
            if kind == "text":
                self.start_inline_textbox(idx, a.xref)
                return True
            if kind == "image":
                self.select_annot(idx, a)
                self.format_selected_object()
                return True
        if a is not None and a.type[1] in ("Text", "FreeText", "Highlight", "Underline", "StrikeOut", "Squiggly"):
            self.edit_annot_text(idx, a.xref)
            return True
        texts = self.text_for(idx)
        w = texts.word_at(pt.x(), pt.y()) if texts is not None else None
        if w is None:
            return False
        self.selection.set((idx, w, 0), (idx, w, len(texts.words[w][1])))
        self.refresh_selection_items()
        self._dbl = (time.monotonic(), idx, w)
        return True

    def _hover(self, t, pos):
        idx, item = self._page_at(pos)
        vp = self.view.viewport()
        if t not in TEXT_TOOLS:
            return
        if item is None:
            vp.setCursor(Qt.ArrowCursor)
            return
        pt = self._pt(item, pos)
        for r, _w in self._widgets_for(idx):
            if r.contains(pymupdf.Point(pt.x(), pt.y())):
                vp.setCursor(Qt.PointingHandCursor)
                return
        for r, _l in self._links_for(idx):
            if r.contains(pymupdf.Point(pt.x(), pt.y())):
                vp.setCursor(Qt.PointingHandCursor)
                return
        texts = self.text_for(idx)
        vp.setCursor(Qt.IBeamCursor if texts is not None and texts.word_at(pt.x(), pt.y()) is not None
                     else (Qt.CrossCursor if t in MARKUP_TOOLS else Qt.ArrowCursor))

    # ───────────────────────────── rubber bands ─────────────────────────────
    def _start_rubber(self, t, item, pt):
        z = self.zoom_built
        accent = QColor(theme.tokens()["accent"])
        if t in ("line", "arrow"):
            r = QGraphicsLineItem(pt.x() * z, pt.y() * z, pt.x() * z, pt.y() * z, item)
            r.setPen(QPen(accent, 2))
        else:
            r = QGraphicsRectItem(QRectF(pt.x() * z, pt.y() * z, 0, 0), item)
            r.setPen(QPen(accent, 1.5, Qt.DashLine))
            c = QColor(accent)
            c.setAlpha(28)
            r.setBrush(c)
        r.setZValue(8)
        self._rubber = r

    def _update_rubber(self, t, d):
        z = self.zoom_built
        a, b = d["a"], d["b"]
        if t in ("line", "arrow"):
            self._rubber.setLine(a.x() * z, a.y() * z, b.x() * z, b.y() * z)
        else:
            self._rubber.setRect(QRectF(QPointF(a.x() * z, a.y() * z), QPointF(b.x() * z, b.y() * z)).normalized())

    def _remove_rubber(self):
        if self._rubber is not None:
            try:
                self._rubber.setParentItem(None)
                self.view.scene().removeItem(self._rubber)
            except RuntimeError:
                pass
            self._rubber = None

    def _finish_rubber(self, t, d):
        self._remove_rubber()
        idx, a, b = d["idx"], d["a"], d["b"]
        w, h = abs(a.x() - b.x()), abs(a.y() - b.y())
        click = w < 6 and h < 6
        if t in ("line", "arrow"):
            if click:
                return
            page = self.doc[idx]
            p1, p2 = self._to_page_point(idx, a), self._to_page_point(idx, b)
            self.add_annotation(f"Add {t}", idx, lambda doc: docops.add_shape(
                doc[idx], t, p1=p1, p2=p2, color=self.tool_color(t), width=self.annot_width,
                opacity=self.annot_opacity / 100, author=self.author))
            return
        if click:                                                 # a click: a default-size box centred on it
            dw, dh = {"stamp": (170, 62), "text": (200, 50), "image": (160, 120), "link": (120, 24),
                      "formfield": (160, 24)}.get(t, (140, 60))
            r = pymupdf.Rect(a.x() - dw / 2, a.y() - dh / 2, a.x() + dw / 2, a.y() + dh / 2)
            page = self.doc[idx]
            r = r & page.rect if not (r & page.rect).is_empty else r
        else:
            r = pymupdf.Rect(min(a.x(), b.x()), min(a.y(), b.y()), max(a.x(), b.x()), max(a.y(), b.y()))
        self._rubber_action(t, idx, r)

    def _rubber_action(self, t, idx, r):
        """r: rectangle on the displayed page, in points."""
        page = self.doc[idx]
        prect = docops.displayed_to_page(page, r)
        if t in ("rect", "ellipse"):
            self.add_annotation(f"Add {t}", idx, lambda doc: docops.add_shape(
                doc[idx], t, rect=prect, color=self.tool_color(t), width=self.annot_width,
                opacity=self.annot_opacity / 100, author=self.author))
        elif t == "text":
            self.start_inline_new(idx, r)
        elif t == "stamp":
            what = self.stamp_image or self.stamp_name
            self.add_annotation("Add stamp", idx, lambda doc: docops.add_stamp(doc[idx], r, what))
        elif t == "redact":
            self.add_annotation("Mark for redaction", idx, lambda doc: docops.mark_redactions(doc[idx], [prect]))
            self.statusBar().showMessage("Marked. Use Edit → Apply Redactions to remove it permanently.", 7000)
        elif t == "image":
            path, _ = dlg.QFileDialog.getOpenFileName(self, "Choose an image", "",
                                                      "Images (*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.gif)")
            if path:
                self.add_annotation("Add image", idx, lambda doc: objfmt.add_image(doc[idx], r, path, author=self.author))
        elif t == "link":
            v = dlg.link_dialog(self, len(self.doc))
            if v:
                self.add_annotation("Add link", idx, lambda doc: docops.add_link(doc[idx], r, **v))
        elif t == "snapshot":
            self.copy_area(idx, prect)
        elif t == "formfield":
            v = dlg.form_field_dialog(self)
            if v:
                self.add_annotation("Add form field", idx, lambda doc: docops.add_form_field(
                    doc[idx], v["kind"], r, v["name"], choices=v["choices"]))

    def add_annotation(self, label, idx, fn):
        ok = self.edit(label, fn, pages=[idx])
        if ok and self.tool not in STICKY:
            self.set_tool("select")
        return ok

    def finish_draw(self, d):
        idx = d["idx"]
        pts = [self._to_page_point(idx, p) for p in d["pts"]]
        if len(pts) < 2:
            return
        self.add_annotation("Draw", idx, lambda doc: docops.add_ink(
            doc[idx], [[(p.x, p.y) for p in pts]], color=self.tool_color("draw"), width=self.annot_width,
            opacity=self.annot_opacity / 100, author=self.author))

    def place_note(self, idx, pt):
        self.start_inline_note(idx, pt, self._to_page_point(idx, pt))

    def copy_area(self, idx, prect):
        page = self.doc[idx]
        pix = page.get_pixmap(matrix=pymupdf.Matrix(3, 3), clip=prect, alpha=False)
        from PySide6.QtGui import QImage
        img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
        QGuiApplication.clipboard().setImage(img)
        self.statusBar().showMessage("Copied the area as a picture.", 5000)

    # ───────────────────────────── clicks on existing objects ─────────────────────────────
    def _click_actions(self, idx, pt):
        """A click (no drag) in select mode: fill a form field, follow a link, or select a comment."""
        if self.tool != "select":
            return
        p = pymupdf.Point(pt.x(), pt.y())
        for r, w in self._widgets_for(idx):
            if r.contains(p):
                return self.fill_widget(idx, w)
        page = self.doc[idx]
        a = docops.find_annot(page, self._to_page_point(idx, pt))
        if a is not None and a.type[1] not in ("Link", "Widget", "Redact"):
            return self.select_annot(idx, a)
        for r, l in self._links_for(idx):
            if r.contains(p):
                return self.follow_link(l)
        self.clear_annot_selection()

    def follow_link(self, l):
        if l["uri"]:
            ans = QMessageBox.question(self, "Open link", f"Open this address in your browser?\n\n{l['uri']}",
                                       QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
            if ans == QMessageBox.Yes:
                webbrowser.open(l["uri"])
        elif l["page"] is not None:
            self.go_to_page(l["page"])

    def fill_widget(self, idx, w):
        kind, xref = w["kind"], w["xref"]
        cur = w["value"]
        if kind == "text":
            rect = docops.page_to_displayed(self.doc[idx], w["rect"])
            self.start_inline_field(idx, rect, w)
        elif kind in ("checkbox", "radio"):
            on = str(cur) not in ("Off", "", "None", "False")
            self.edit("Fill in form", lambda d: docops.set_widget_value(d[idx], xref, not on if kind == "checkbox" else True),
                      pages=[idx])
        elif kind in ("combobox", "listbox") and w["choices"]:
            choices = [str(c[0] if isinstance(c, (list, tuple)) else c) for c in w["choices"]]
            menu = QMenu(self)                      # a drop-down right at the field, not a dialog
            for c in choices:
                a = menu.addAction(c)
                a.setCheckable(True)
                a.setChecked(c == str(cur))
                a.triggered.connect(lambda _=False, v=c: self.edit(
                    "Fill in form", lambda d: docops.set_widget_value(d[idx], xref, v), pages=[idx]))
            r = docops.page_to_displayed(self.doc[idx], w["rect"])
            z = self.zoom_built
            item = self.page_items[idx]
            gp = self.view.mapToGlobal(self.view.mapFromScene(item.mapToScene(r.x0 * z, r.y1 * z)))
            self._choice_menu = menu                # kept alive while it is open
            menu.popup(gp)

    # ───────────────────────────── selected comment ─────────────────────────────
    MOVABLE = ("FreeText", "Stamp", "Square", "Circle")

    def select_annot(self, idx, a):
        self.clear_annot_selection()
        self.sel_annot = (idx, a.xref)
        self._annot_movable = a.type[1] in self.MOVABLE
        self._annot_kind = objfmt.kind_of(self.doc[idx], a)
        self._draw_annot_box(idx, docops.page_to_displayed(self.doc[idx], a.rect))
        self.fmt_update_visibility()
        self.update_state()

    def _draw_annot_box(self, idx, r):
        """The dashed frame (with corner handles when it can be moved) around the selected annotation."""
        if self._annot_item is not None:
            try:
                self._annot_item.setParentItem(None)
                self.view.scene().removeItem(self._annot_item)
            except RuntimeError:
                pass
        item = self.page_items[idx]
        z = self.zoom_built
        accent = QColor(theme.tokens()["accent"])
        box = QGraphicsRectItem(QRectF(r.x0 * z - 3, r.y0 * z - 3, r.width * z + 6, r.height * z + 6), item)
        box.setPen(QPen(accent, 1.5, Qt.DashLine))
        box.setZValue(7)
        box.setAcceptedMouseButtons(Qt.NoButton)
        if self._annot_movable:
            for x, y in ((r.x0, r.y0), (r.x1, r.y0), (r.x1, r.y1), (r.x0, r.y1)):
                h = QGraphicsRectItem(QRectF(x * z - 4, y * z - 4, 8, 8), box)
                h.setBrush(QBrush(QColor("#FFFFFF")))
                h.setPen(QPen(accent, 1.5))
                h.setAcceptedMouseButtons(Qt.NoButton)
        self._annot_item = box

    def _formattable_selection(self):
        return bool(self.sel_annot) and getattr(self, "_annot_kind", None) in ("text", "image")

    # ---- moving and resizing the selected object by hand
    def _start_annot_drag(self, idx, pt, pos):
        if not self.sel_annot or self.sel_annot[0] != idx or not getattr(self, "_annot_movable", False):
            return False
        a = docops.annot_by_xref(self.doc[idx], self.sel_annot[1])
        if a is None:
            return False
        r = docops.page_to_displayed(self.doc[idx], a.rect)
        reach = 9 / max(self.zoom_built, 0.01)
        corners = [(r.x0, r.y0), (r.x1, r.y0), (r.x1, r.y1), (r.x0, r.y1)]
        mode = None
        for i, (x, y) in enumerate(corners):
            if abs(pt.x() - x) <= reach and abs(pt.y() - y) <= reach:
                mode = ("resize", i)
                break
        if mode is None and r.contains(pymupdf.Point(pt.x(), pt.y())):
            mode = ("move", None)
        if mode is None:
            return False
        self._drag = dict(kind="annot", mode=mode, idx=idx, xref=self.sel_annot[1], rect0=pymupdf.Rect(r),
                          start=pos, p0=pt, rect=None, moved=False)
        return True

    def _annot_drag_to(self, d, pos, e):
        idx = d["idx"]
        item = self.page_items[idx]
        pt = self._pt(item, pos)
        d["moved"] = d["moved"] or self._moved(d, pos)
        if not d["moved"]:
            return
        page_rect = self.doc[idx].rect * self.doc[idx].rotation_matrix
        page_rect.normalize()
        r0 = d["rect0"]
        kind, corner = d["mode"]
        if kind == "move":
            dx, dy = pt.x() - d["p0"].x(), pt.y() - d["p0"].y()
            dx = max(page_rect.x0 - r0.x0, min(page_rect.x1 - r0.x1, dx))
            dy = max(page_rect.y0 - r0.y0, min(page_rect.y1 - r0.y1, dy))
            new = pymupdf.Rect(r0.x0 + dx, r0.y0 + dy, r0.x1 + dx, r0.y1 + dy)
        else:
            fixed = [(r0.x1, r0.y1), (r0.x0, r0.y1), (r0.x0, r0.y0), (r0.x1, r0.y0)][corner]
            px = max(page_rect.x0, min(page_rect.x1, pt.x()))
            py = max(page_rect.y0, min(page_rect.y1, pt.y()))
            w, h = abs(px - fixed[0]), abs(py - fixed[1])
            if self._annot_kind == "image" and not (e.modifiers() & Qt.ShiftModifier) and r0.width and r0.height:
                k = max(w / r0.width, h / r0.height)               # keep the picture's shape (Shift: stretch)
                w, h = r0.width * k, r0.height * k
                px = fixed[0] + (w if px >= fixed[0] else -w)
                py = fixed[1] + (h if py >= fixed[1] else -h)
            new = pymupdf.Rect(min(fixed[0], px), min(fixed[1], py), max(fixed[0], px), max(fixed[1], py))
            if new.width < 10 or new.height < 10:
                return
        d["rect"] = new
        self._draw_annot_box(idx, new)

    def _finish_annot_drag(self, d):
        if not d["moved"] or d["rect"] is None:
            return
        idx, xref, new = d["idx"], d["xref"], d["rect"]
        out = []
        label = "Move" if d["mode"][0] == "move" else "Resize"
        ok = self.edit(label, lambda doc: out.append(objfmt.set_rect(doc[idx], xref, new).xref), pages=[idx])
        if ok and out:
            self._reselect(idx, out[0])

    def _reselect(self, idx, xref):
        a = docops.annot_by_xref(self.doc[idx], xref) if idx < len(self.doc) else None
        if a is not None:
            self.select_annot(idx, a)

    # ---- formatted text boxes and pictures
    def new_text_box(self, idx, r):
        d = formatdlg.TextFormatDialog(self, "", None, (r.width, r.height), self.font_size,
                                       self.tool_color("text"), "Add text")
        if d.exec() != QDialog.Accepted or not d.plain_text().strip():
            return
        html, props = d.html, d.props
        out = []
        ok = self.add_annotation("Add text", idx, lambda doc: out.append(
            objfmt.add_text(doc[idx], r, html, author=self.author, **props).xref))
        if ok and out:
            self._reselect(idx, out[0])

    def format_selected_object(self):
        if not self._formattable_selection():
            return
        idx, xref = self.sel_annot
        if self._annot_kind == "text":
            self.format_text_box(idx, xref)
        else:
            self.format_picture(idx, xref)

    def format_text_box(self, idx, xref):
        info = objfmt.text_info(self.doc[idx], xref)
        if info is None:
            return
        r = info["rect"]
        d = formatdlg.TextFormatDialog(self, info["html"], info, (r.width, r.height), self.font_size, "#000000",
                                       "Format text box")
        if d.exec() != QDialog.Accepted:
            return
        html, props = d.html, d.props
        out = []
        ok = self.edit("Format text box", lambda doc: out.append(
            objfmt.update_text(doc[idx], xref, html=html, **props).xref), pages=[idx])
        if ok and out:
            self._reselect(idx, out[0])

    def format_picture(self, idx, xref):
        info = objfmt.image_info(self.doc[idx], xref)
        if info is None:
            return
        orig = objfmt._read_blob(self.doc, info["orig"])
        if not orig:
            return QMessageBox.warning(self, "Picture", "The original picture is missing from this file, so it "
                                       "can't be re-formatted. You can still move and resize it.")
        d = formatdlg.ImageFormatDialog(self, orig, info, "Format picture")
        if d.exec() != QDialog.Accepted:
            return
        changes = d.changes
        out = []
        ok = self.edit("Format picture", lambda doc: out.append(
            objfmt.update_image(doc[idx], xref, **changes).xref), pages=[idx])
        if ok and out:
            self._reselect(idx, out[0])

    def clear_annot_selection(self):
        if self._annot_item is not None:
            try:
                self._annot_item.setParentItem(None)
                self.view.scene().removeItem(self._annot_item)
            except RuntimeError:
                pass
        self._annot_item = None
        self.sel_annot = None
        self._annot_kind = None
        self.fmt_update_visibility()

    def edit_annot_text(self, idx, xref):
        page = self.doc[idx]
        a = docops.annot_by_xref(page, xref)
        if a is None:
            return
        self.start_inline_comment(idx, xref)

    def delete_selected(self):
        """Delete the selected comment, or else the selected signature fields."""
        if self.sel_annot:
            pg, xref = self.sel_annot
            self.clear_annot_selection()
            self.edit("Delete comment", lambda d: docops.delete_annot(d[pg], xref), pages=[pg])
            return
        self.remove_items([i for i in self.view.scene().selectedItems() if isinstance(i, self._placement_type)])

    # ───────────────────────────── text selection and copy ─────────────────────────────
    def clear_selection(self):
        if not self.selection.empty() or self.selection.a is not None:
            self.selection.clear()
            self.refresh_selection_items()

    def refresh_selection_items(self):
        for it in self._sel_items:
            try:
                it.setParentItem(None)
                self.view.scene().removeItem(it)
            except RuntimeError:
                pass
        self._sel_items = []
        if self.selection.empty() or not self.page_items:
            self.update_state()
            return
        z = self.zoom_built
        c = QColor(theme.tokens()["accent"])
        c.setAlpha(85)
        for page, rects in self.selection.rects(self.text_for).items():
            if page >= len(self.page_items):
                continue
            for r in rects:
                it = QGraphicsRectItem(QRectF(r.x0 * z, r.y0 * z, r.width * z, r.height * z), self.page_items[page])
                it.setBrush(c)
                it.setPen(Qt.NoPen)
                it.setZValue(3)
                it.setAcceptedMouseButtons(Qt.NoButton)
                self._sel_items.append(it)
        self.update_state()

    def selected_text(self):
        return self.selection.text(self.text_for)

    def copy_selection(self):
        text = self.selected_text()
        if not text:
            self.statusBar().showMessage("Select some text first.", 3000)
            return
        QGuiApplication.clipboard().setText(text)
        self.statusBar().showMessage(f"Copied {len(text.split())} word(s).", 3000)

    def select_all_text(self):
        if self.doc is None:
            return
        QGuiApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            first = next((i for i in range(len(self.doc)) if len(self.text_for(i))), None)
            last = next((i for i in range(len(self.doc) - 1, -1, -1) if len(self.text_for(i))), None)
        finally:
            QGuiApplication.restoreOverrideCursor()
        if first is None:
            self.statusBar().showMessage("This document has no selectable text (it may be a scan).", 5000)
            return
        n = len(self.text_for(last).words[-1][1])
        self.selection.set((first, 0, 0), (last, len(self.text_for(last)) - 1, n))
        self.refresh_selection_items()

    def markup_selection(self, kind, comment=None):
        if self.selection.empty():
            return
        per_page = self.selection.page_rects(self.text_for, lambda i: self.doc[i])
        color = self.tool_color(kind) if kind in DEFAULT_COLORS else DEFAULT_COLORS["highlight"]
        op = self.annot_opacity / 100 if kind == "highlight" else None

        def fn(doc):
            for pno, rects in per_page.items():
                docops.add_markup(doc[pno], kind, rects, color=color, opacity=op, author=self.author, comment=comment)

        pages = list(per_page)
        self.clear_selection()
        self.edit(f"Add {kind}", fn, pages=pages)

    def comment_on_selection(self):
        if self.selection.empty():
            return
        per_page = self.selection.page_rects(self.text_for, lambda i: self.doc[i])
        if len(per_page) != 1:
            return QMessageBox.information(self, "Comment", "Select text on a single page to comment on it.")
        (pno, rects), = per_page.items()
        page = self.doc[pno]
        area = pymupdf.Rect(rects[0])
        for r in rects[1:]:
            area |= r
        shown = docops.page_to_displayed(page, area)
        self.clear_selection()
        self.start_inline_markup(pno, per_page, shown)

    def redact_selection(self):
        per_page = self.selection.page_rects(self.text_for, lambda i: self.doc[i])
        if not per_page:
            return
        self.clear_selection()
        self.edit("Mark for redaction", lambda d: [docops.mark_redactions(d[p], r) for p, r in per_page.items()],
                  pages=list(per_page))
        self.statusBar().showMessage("Marked. Use Edit → Apply Redactions to remove it permanently.", 7000)

    def _edit_text_release(self, d, pos):
        """Edit-text tool: a plain click picks the line under it, a drag uses the selected text."""
        idx = d["idx"]
        if self.selection.empty():
            texts = self.text_for(idx)
            pt = self._pt(self.page_items[idx], pos)
            w = texts.word_at(pt.x(), pt.y()) if texts is not None and len(texts) else None
            if w is None:
                hit = texts.hit(pt.x(), pt.y(), reach=HOVER_REACH) if texts is not None and len(texts) else None
                w = hit[0] if hit is not None else None
            if w is None:
                return
            line = texts.line_of(w)
            self.selection.set((idx, line[0], 0), (idx, line[-1], len(texts.words[line[-1]][1])))
            self.refresh_selection_items()
        self.replace_selection()

    def replace_selection(self):
        """Edit the selected text right on the page."""
        per_page = self.selection.page_rects(self.text_for, lambda i: self.doc[i])
        if len(per_page) != 1:
            QMessageBox.information(self, "Edit text", "Select text on a single page to edit it.")
            return
        (pno, rects), = per_page.items()
        old = self.selected_text().replace("\n", " ")
        page = self.doc[pno]
        area = pymupdf.Rect(rects[0])
        for r in rects[1:]:
            area |= r
        spans = [s for b in page.get_text("dict", clip=area)["blocks"] for ln in b.get("lines", [])
                 for s in ln["spans"] if pymupdf.Rect(s["bbox"]).intersects(area)]
        size, color, family = 12.0, "#000000", "Sans Serif"
        if spans:
            size = round(spans[0]["size"], 1)
            c = spans[0]["color"]
            color = "#%02x%02x%02x" % ((c >> 16) & 255, (c >> 8) & 255, c & 255)
            name = spans[0]["font"].split("+")[-1]
            for cand in (name, name.split("-")[0], name.replace("MT", ""), name.replace("PSMT", "")):
                if fonts.family_faces(cand):
                    family = next(f for f in fonts.installed_families() if f.lower() == cand.lower())
                    break
        shown = docops.page_to_displayed(page, area)
        self.clear_selection()
        self.start_inline_replace(pno, rects, shown + (-2, -1, 8, 1), old, size, color, family)

    # ───────────────────────────── context menu ─────────────────────────────
    def show_context_menu(self, e):
        if self.doc is None or self.stack.currentIndex() != 1 or self.tool in ("hand", "field"):
            return False
        pos = self.view.mapToScene(e.pos())
        hit = self.view.scene().itemAt(pos, self.view.transform())
        if isinstance(hit, self._interactive):
            return False
        idx, item = self._page_at(pos)
        menu = QMenu(self)
        if not self.selection.empty():
            menu.addAction("Copy", self.copy_selection)
            menu.addSeparator()
            for kind, label in (("highlight", "Highlight"), ("underline", "Underline"),
                                ("strikeout", "Strike through"), ("squiggly", "Squiggly underline")):
                menu.addAction(label, lambda k=kind: self.markup_selection(k))
            menu.addAction("Add comment…", self.comment_on_selection)
            menu.addSeparator()
            menu.addAction("Edit text…", self.replace_selection)
            menu.addAction("Mark for redaction", self.redact_selection)
        elif item is not None:
            pt = self._pt(item, pos)
            a = docops.find_annot(self.doc[idx], self._to_page_point(idx, pt))
            if a is not None and a.type[1] not in ("Link", "Widget", "Redact"):
                self.select_annot(idx, a)
                kind = objfmt.kind_of(self.doc[idx], a)
                if kind in ("text", "image"):
                    menu.addAction("Format text box…" if kind == "text" else "Format picture…",
                                   self.format_selected_object)
                elif a.type[1] in ("Text", "FreeText", "Highlight", "Underline", "StrikeOut", "Squiggly"):
                    menu.addAction("Edit comment…", lambda: self.edit_annot_text(idx, a.xref))
                menu.addAction("Delete", self.delete_selected)
            else:
                menu.addAction("Select all text", self.select_all_text)
                menu.addAction("Add sticky note here…", lambda: self.place_note(idx, pt))
        if menu.isEmpty():
            return False
        menu.exec(e.globalPos())
        return True

    def view_key(self, e):
        """Keys pressed in the page view. Returns True if handled."""
        k = e.key()
        if k in (Qt.Key_Delete, Qt.Key_Backspace) and self.sel_annot:
            self.delete_selected()
            return True
        if k == Qt.Key_Home and e.modifiers() == Qt.NoModifier and self.doc:
            self.go_to_page(0)
            return True
        if k == Qt.Key_End and e.modifiers() == Qt.NoModifier and self.doc:
            self.go_to_page(len(self.doc) - 1)
            return True
        if k == Qt.Key_Space and self.doc:                       # Space / Shift+Space: a screenful down / up
            sb = self.view.verticalScrollBar()
            step = self.view.viewport().height() * 0.9
            sb.setValue(int(sb.value() + (-step if e.modifiers() & Qt.ShiftModifier else step)))
            return True
        if k == Qt.Key_Escape:
            self.clear_selection()
            self.clear_annot_selection()
            if self.find_bar.isVisible():
                self.hide_find()
            self.set_tool("select")
            return True
        return False

    # ───────────────────────────── find ─────────────────────────────
    def show_find(self):
        if self.doc is None:
            return
        self.find_bar.show()
        self.find_bar.edit.setFocus()
        self.find_bar.edit.selectAll()
        if not self.selection.empty() and len(self.selected_text()) < 80:
            self.find_bar.edit.setText(self.selected_text().replace("\n", " "))

    def hide_find(self):
        self.find_bar.hide()
        self._find_job.stop()
        self._find_hits = []
        self._find_cur = -1
        self.refresh_find_items()
        self.view.setFocus()

    def start_find(self, needle, case):
        self._find_job.stop()
        self._find_hits, self._find_cur = [], -1
        if not needle.strip() or self.doc is None:
            self.find_bar.count.setText("")
            self.refresh_find_items()
            return
        self._find_iter = iter(range(len(self.doc)))
        self._find_needle, self._find_case = needle, case
        self.find_bar.count.setText("Searching…")
        self._find_job.start()

    def _find_tick(self):
        t0 = time.monotonic()
        new = False
        try:
            while time.monotonic() - t0 < 0.03:
                i = next(self._find_iter)
                page = self.doc[i]
                for r in page.search_for(self._find_needle):
                    if self._find_case and self._find_needle not in page.get_textbox(r):
                        continue
                    self._find_hits.append((i, docops.page_to_displayed(page, r)))
                    new = True
                if len(self._find_hits) >= 5000:
                    raise StopIteration
        except StopIteration:
            self._find_job.stop()
            self._find_iter = None
        if new:
            if self._find_cur < 0:
                self._find_cur = self._first_hit_from(self.current_page)
                self._goto_hit()
            self.refresh_find_items()
        n = len(self._find_hits)
        done = self._find_iter is None
        self.find_bar.count.setText(
            ("No matches" if n == 0 else f"{self._find_cur + 1} of {n}") if done else f"{n}…")

    def _first_hit_from(self, page):
        for k, (p, _) in enumerate(self._find_hits):
            if p >= page:
                return k
        return 0

    def find_step(self, d):
        if not self._find_hits:
            return
        self._find_cur = (self._find_cur + d) % len(self._find_hits)
        self._goto_hit()
        self.refresh_find_items()
        self.find_bar.count.setText(f"{self._find_cur + 1} of {len(self._find_hits)}")

    def _goto_hit(self):
        if 0 <= self._find_cur < len(self._find_hits):
            page, r = self._find_hits[self._find_cur]
            z = self.zoom_built
            item = self.page_items[page]
            self.view.centerOn(item.mapToScene(QPointF(r.x0 * z, r.y0 * z)))
            self.render_visible()

    def refresh_find_items(self):
        for it in self._find_items:
            try:
                it.setParentItem(None)
                self.view.scene().removeItem(it)
            except RuntimeError:
                pass
        self._find_items = []
        if not self.page_items:
            return
        z = self.zoom_built
        for k, (page, r) in enumerate(self._find_hits):
            if page >= len(self.page_items):
                continue
            c = QColor("#FF8A00" if k == self._find_cur else "#FFE600")
            c.setAlpha(150 if k == self._find_cur else 100)
            it = QGraphicsRectItem(QRectF(r.x0 * z - 1, r.y0 * z - 1, r.width * z + 2, r.height * z + 2),
                                   self.page_items[page])
            it.setBrush(c)
            it.setPen(Qt.NoPen)
            it.setZValue(2)
            it.setAcceptedMouseButtons(Qt.NoButton)
            self._find_items.append(it)

    # ───────────────────────────── form highlights ─────────────────────────────
    def add_form_overlays(self):
        for it in self._form_items:
            try:
                it.setParentItem(None)
                self.view.scene().removeItem(it)
            except RuntimeError:
                pass
        self._form_items = []
        if not self.doc or not self.page_items or not self.show_form_highlight or not self.doc.is_form_pdf:
            return
        z = self.zoom_built
        c = QColor("#2F80ED")
        c.setAlpha(34)
        for i in range(len(self.doc)):
            for r, _w in self._widgets_for(i):
                it = QGraphicsRectItem(QRectF(r.x0 * z, r.y0 * z, r.width * z, r.height * z), self.page_items[i])
                it.setBrush(c)
                it.setPen(Qt.NoPen)
                it.setZValue(1)
                it.setAcceptedMouseButtons(Qt.NoButton)
                self._form_items.append(it)

    def toggle_form_highlight(self, on):
        self.show_form_highlight = on
        self.add_form_overlays()

    # ───────────────────────────── applying edits ─────────────────────────────
    def edit(self, label, fn, pages=None, structural=False, layout=False, garbage=0):
        """Run fn(doc) as one undoable edit.

        pages: pages whose look changed (None = unknown). structural: the file must be rewritten (page changes),
        which invalidates earlier digital signatures. layout: page sizes changed (rotate, crop) but the edit can
        still be appended. garbage: compact the file when rewriting (used by redaction)."""
        if not self.work:
            return False
        self.commit_inline()                       # text being typed becomes part of the document first
        if structural or not self.work.doc.can_save_incrementally():
            structural = True
            if self.work.has_signatures() and not self._warned_signatures:
                ans = QMessageBox.warning(
                    self, "Signed document",
                    "This change rewrites the file, so the existing digital signature(s) will no longer be valid.\n\n"
                    "Continue anyway?", QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
                if ans != QMessageBox.Yes:
                    return False
                self._warned_signatures = True
        try:
            self.work.begin()
            fn(self.work.doc)
            self.work.commit(structural, garbage)
        except Exception as ex:
            self.work.rollback()
            self.doc = self.work.doc
            self.after_edit(None, True)
            QMessageBox.critical(self, label, str(ex) or ex.__class__.__name__)
            return False
        self.doc = self.work.doc
        self.after_edit(pages, structural, label, layout)
        return True

    def after_edit(self, pages, structural, label=None, layout=False):
        self.renderer.set_document(self.work.path)
        self.selection.clear()
        self.clear_annot_selection()
        self._page_links.clear()
        self._page_widgets.clear()
        if structural or layout or pages is None:
            self._texts.clear()
            self.refresh_all()
        else:
            for p in pages:
                self._texts.pop(p, None)
            self.invalidate_pages(pages)
        self.refresh_selection_items()
        self.add_form_overlays()
        self.refresh_side_panels()
        self._update_title()
        self.update_state()
        if self.sig_infos or self.doc_info.signatures:
            self._val_timer.start()
        if label:
            self.statusBar().showMessage(label + " done. Undo with ⌘Z.", 4000)

    def invalidate_pages(self, pages):
        """Re-render the given pages (and their thumbnails) after an edit that kept the page layout."""
        for p in pages:
            if p < len(self.page_items):
                it = self.page_items[p]
                it.rendered_zoom = None
        for it in self.page_items:                      # the renderer dropped its queue when it reopened the file
            if it.rendered_zoom != self.zoom_built:
                it.requested_gen = None
        self.render_visible()
        self.request_thumbs(list(pages) + [i for i in range(len(self.doc)) if i not in self._thumb_done])

    def refresh_all(self):
        sb = self.view.verticalScrollBar()
        v = sb.value()
        self.clear_placements()
        self._texts.clear()
        self.rebuild()
        sb.setValue(v)
        self.current_page = min(self.current_page, max(len(self.doc) - 1, 0))
        self._build_thumbs()
        self._sync_page_ui()
        self.refresh_find_items()

    def undo(self):
        if self.work and self.work.undo():
            self.doc = self.work.doc
            self.after_edit(None, True, "Undo")

    def redo(self):
        if self.work and self.work.redo():
            self.doc = self.work.doc
            self.after_edit(None, True, "Redo")

    # ───────────────────────────── saving ─────────────────────────────
    def _update_title(self):
        if self.doc is None:
            return
        name = os.path.basename(self.path)
        dirty = self.work.dirty
        self.setWindowTitle(f"{name}{' — edited' if dirty else ''} — PDF Signer")
        self.doc_title.setText(name + ("  •  edited" if dirty else ""))

    def save(self):
        self.commit_inline()
        if not self.work:
            return False
        if self.path == getattr(self, "_untitled", None):
            return self.save_as()
        if not self.work.dirty:
            self.statusBar().showMessage("Nothing to save.", 2500)
            return True
        return self._write(self.path, switch=False)

    def save_as(self):
        self.commit_inline()
        if not self.work:
            return False
        base, _ = os.path.splitext(self.path)
        path, _ = dlg.QFileDialog.getSaveFileName(self, "Save as", base + " (edited).pdf", "PDF documents (*.pdf)")
        if not path:
            return False
        return self._write(path, switch=True)

    def save_copy(self):
        self.commit_inline()
        if not self.work:
            return False
        base, _ = os.path.splitext(self.path)
        path, _ = dlg.QFileDialog.getSaveFileName(self, "Save a copy", base + " (copy).pdf", "PDF documents (*.pdf)")
        if not path:
            return False
        return self._write(path, switch=False, copy_only=True)

    def _write(self, path, switch, copy_only=False):
        keep = self.work.has_signatures() and not self.work.structural_since_open
        try:
            QGuiApplication.setOverrideCursor(Qt.WaitCursor)
            n = self.work.save_as(path, keep_signatures=keep)
        except Exception as ex:
            QGuiApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "Couldn't save", str(ex))
            return False
        QGuiApplication.restoreOverrideCursor()
        if copy_only:
            self.statusBar().showMessage(f"Saved a copy: {os.path.basename(path)} ({dlg.human_size(n)})", 6000)
            return True
        self.work.mark_clean()
        if switch:
            self._untitled = None
            self.path = path
            self.work.src = path
            self._add_recent(path)
        self._update_title()
        self.update_state()
        self.statusBar().showMessage(f"Saved {os.path.basename(path)} ({dlg.human_size(n)}).", 6000)
        return True

    def confirm_discard(self):
        self.commit_inline()
        """Ask what to do with unsaved edits. True if it's fine to close or replace the document."""
        if not self.work or not self.work.dirty:
            return True
        box = QMessageBox(self)
        box.setWindowTitle("Unsaved changes")
        box.setText(f"Save the changes you made to “{os.path.basename(self.path)}”?")
        box.setInformativeText("Your changes will be lost if you don't save them.")
        save = box.addButton("Save", QMessageBox.AcceptRole)
        discard = box.addButton("Don't Save", QMessageBox.DestructiveRole)
        box.addButton("Cancel", QMessageBox.RejectRole)
        box.setDefaultButton(save)
        box.exec()
        if box.clickedButton() is save:
            return self.save()
        return box.clickedButton() is discard

    def revert(self):
        if self.work and self.work.dirty:
            ans = QMessageBox.question(self, "Revert", "Throw away all changes since the last save?",
                                       QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
            if ans == QMessageBox.Yes:
                self.open_pdf(self.path, confirm=False)

    # ───────────────────────────── side panels ─────────────────────────────
    def refresh_side_panels(self):
        self.refresh_comments()
        self.refresh_bookmarks()

    def editor_update_state(self):
        has = self.doc is not None
        w = self.work
        self.btn_undo.setEnabled(bool(w and w.can_undo()))
        self.btn_redo.setEnabled(bool(w and w.can_redo()))
        self.btn_save.setEnabled(bool(w and w.dirty))
        self.btn_find.setEnabled(has)
        self.btn_rot_l.setEnabled(has)
        self.btn_rot_r.setEnabled(has)
        for b in self.tool_buttons.values():
            b.setEnabled(has or b is self.btn_select)
        self.shapes_btn.setEnabled(has)
        self.stamp_btn.setEnabled(has)
        for a in self.doc_actions:
            a.setEnabled(has)
        if hasattr(self, "act_undo"):
            self.act_undo.setEnabled(bool(w and w.can_undo()))
            self.act_redo.setEnabled(bool(w and w.can_redo()))
            self.act_save.setEnabled(bool(w and w.dirty))
            self.act_copy.setEnabled(not self.selection.empty())
            self.act_unprotect.setEnabled(bool(w and w.was_encrypted))
            self.act_apply_redact.setEnabled(has and docops.count_redactions(self.doc) > 0)
        self.btn_delete.setEnabled(has and (bool(self.sel_annot) or bool(self.view.scene().selectedItems())))
        if hasattr(self, "act_format_obj"):
            self.act_format_obj.setEnabled(has and self._formattable_selection())


def QIcon_from(pixmap):
    from PySide6.QtGui import QIcon
    return QIcon(pixmap)
