"""Light and dark design tokens, and the Qt stylesheet built from them."""
import os
import tempfile

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication, QPalette

import icons

LIGHT = dict(
    canvas="#E8E9EC", surface="#FFFFFF", panel="#F7F8FA", border="#E2E4E8", border_strong="#CBD0D6",
    text="#1F2328", muted="#6B7280", hover="#EEF0F3", accent="#1A73E8", accent_hover="#1663C7", accent_fill="#1A73E8", accent_fill_hover="#1663C7",
    accent_soft="#E3EEFD", input="#FFFFFF", scroll="#C3C8CE", success="#1A7C36", success_bg="#E6F4EA",
    info_bg="#E8F0FE", danger="#C72C22", danger_bg="#FCE8E6", warn="#A55A00", warn_bg="#FEF3DC", disabled_bg="#E6E8EC", disabled_fg="#585F6B",
    tooltip_bg="#2B2F36", tooltip_fg="#FFFFFF", icon="#3C4043", icon_muted="#80868F",
    page_border="#D3D6DB", shadow=(0, 0, 0, 28),
)
DARK = dict(
    canvas="#18191C", surface="#25272B", panel="#202226", border="#33363B", border_strong="#464A51",
    text="#E8EAED", muted="#9AA0A6", hover="#2F3237", accent="#4C8DF6", accent_hover="#6AA1F8", accent_fill="#2F6FDB", accent_fill_hover="#2860C0",
    accent_soft="#243756", input="#1C1D21", scroll="#4A4E55", success="#5BB974", success_bg="#1D3526",
    info_bg="#1E2B42", danger="#F28B82", danger_bg="#3B1F1E", warn="#FBBC04", warn_bg="#3A3017", disabled_bg="#3A3D42", disabled_fg="#B0B5BC",
    tooltip_bg="#E8EAED", tooltip_fg="#202124", icon="#C9CDD2", icon_muted="#858B93",
    page_border="#3A3D42", shadow=(0, 0, 0, 90),
)


def is_dark():
    forced = os.environ.get("PDFSIGNER_THEME")
    if forced:
        return forced == "dark"
    try:
        return QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
    except Exception:
        return False


def tokens():
    return DARK if is_dark() else LIGHT


_tmp = tempfile.mkdtemp(prefix="pdfsigner_theme_")


def _chevron_file(color):
    path = os.path.join(_tmp, f"chev_{color.strip('#')}.svg")
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write(icons.svg("chev_down", color, 2))
    return path


def palette(t):
    p = QPalette()
    for role, key in [(QPalette.Window, "surface"), (QPalette.Base, "input"), (QPalette.AlternateBase, "panel"),
                      (QPalette.Button, "surface"), (QPalette.WindowText, "text"), (QPalette.Text, "text"),
                      (QPalette.ButtonText, "text"), (QPalette.Highlight, "accent"), (QPalette.ToolTipBase, "tooltip_bg"),
                      (QPalette.ToolTipText, "tooltip_fg"), (QPalette.PlaceholderText, "muted")]:
        p.setColor(role, QColor(t[key]))
    p.setColor(QPalette.HighlightedText, QColor("#FFFFFF"))
    p.setColor(QPalette.Disabled, QPalette.Text, QColor(t["muted"]))
    p.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(t["muted"]))
    return p


def _check_file():
    path = os.path.join(_tmp, "check_white.svg")
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write(icons.svg("check", "#FFFFFF", 3))
    return path


def stylesheet(t):
    chev = _chevron_file(t["muted"])
    check = _check_file()
    return f"""
* {{ font-size: 13px; }}
QMainWindow, #Central, #Canvas {{ background: {t['canvas']}; }}
QWidget {{ color: {t['text']}; }}
QLabel {{ background: transparent; }}
QLabel#Muted {{ color: {t['muted']}; }}
QLabel#Small {{ color: {t['muted']}; font-size: 12px; }}

#Header {{ background: {t['surface']}; border-bottom: 1px solid {t['border']}; }}
#AppTitle {{ font-size: 15px; font-weight: 650; }}
#DocTitle {{ color: {t['muted']}; font-size: 13px; }}
#Divider {{ background: {t['border']}; min-width: 1px; max-width: 1px; }}
QToolButton#ModeTab {{ padding: 6px 14px; border-radius: 8px; font-weight: 500; color: {t['muted']}; }}
QToolButton#ModeTab:checked {{ background: {t['accent_soft']}; color: {t['text']}; font-weight: 600; }}
QStatusBar {{ background: {t['surface']}; border-top: 1px solid {t['border']}; }}
QStatusBar::item {{ border: none; }}
#StatusNav {{ background: transparent; }}
#Toolbar {{ background: {t['surface']}; border-bottom: 1px solid {t['border']}; }}

QToolButton {{ background: transparent; border: none; border-radius: 7px; padding: 5px; }}
QToolButton:hover {{ background: {t['hover']}; }}
QToolButton:checked {{ background: {t['accent_soft']}; }}
QToolButton#TextTool {{ padding: 5px 10px; font-weight: 500; }}
QToolButton#SegIcon {{ border-radius: 8px; padding: 6px 0; border: 1px solid transparent; }}
QToolButton#SegIcon:checked {{ background: {t['surface']}; border: 1px solid {t['border']}; }}
#Rail {{ background: {t['surface']}; border-right: 1px solid {t['border']}; }}
#RailSep {{ background: {t['border']}; }}
QToolButton#RailBtn {{ border-radius: 8px; padding: 4px 0 2px 0; font-size: 12px; color: {t['muted']}; }}
QToolButton#RailBtn:checked {{ color: {t['text']}; font-weight: 600; }}
QToolButton#RailBtn:disabled {{ color: {t['disabled_fg']}; }}
QToolButton#RailSign {{ background: {t['accent_fill']}; border-radius: 8px; padding: 4px 0 2px 0; font-size: 12px;
                        font-weight: 600; color: #FFFFFF; }}
QToolButton#RailSign:hover {{ background: {t['accent_fill_hover']}; }}
QToolButton#RailSign:checked {{ background: {t['accent_fill']}; border: 2px solid {t['accent_soft']}; }}
QToolButton#RailSign:disabled {{ background: {t['disabled_bg']}; color: {t['disabled_fg']}; }}
QToolButton:focus {{ border: 2px solid {t['accent']}; }}
QPushButton:focus {{ border: 2px solid {t['accent']}; }}
QPushButton#Primary:focus {{ border: 2px solid {t['text']}; }}
QPushButton#Link:focus {{ border: 2px solid {t['accent']}; border-radius: 4px; }}
QCheckBox:focus, QRadioButton:focus {{ outline: none; }}
QToolButton::menu-indicator {{ image: none; width: 0; }}
#FindBar {{ background: {t['surface']}; border-bottom: 1px solid {t['border']}; }}
QCheckBox {{ spacing: 6px; }}

QPushButton {{ background: {t['surface']}; border: 1px solid {t['border_strong']}; border-radius: 8px;
               padding: 5px 16px; min-height: 20px; font-weight: 600; }}
QPushButton:hover {{ background: {t['hover']}; }}
QPushButton:checked {{ background: {t['accent_soft']}; border-color: {t['accent']}; color: {t['accent']}; }}
QPushButton#Primary {{ background: {t['accent_fill']}; color: #FFFFFF; border: none; }}
QPushButton#Primary:hover {{ background: {t['accent_fill_hover']}; }}
QPushButton#Primary:disabled {{ background: {t['disabled_bg']}; color: {t['disabled_fg']}; }}
QPushButton#Big {{ padding: 10px 20px; font-size: 14px; border-radius: 10px; }}
QPushButton#Link {{ border: none; background: transparent; color: {t['accent']}; padding: 2px 0;
                    font-weight: 500; border-radius: 0; text-align: left; }}
QPushButton#Link:hover {{ color: {t['accent_hover']}; text-decoration: underline; }}

QRadioButton, QCheckBox {{ spacing: 8px; }}
QRadioButton::indicator, QCheckBox::indicator {{ width: 16px; height: 16px; border: 1.5px solid {t['border_strong']};
                                                 background: {t['input']}; }}
QRadioButton::indicator {{ border-radius: 9px; }}
QCheckBox::indicator {{ border-radius: 4px; }}
QRadioButton::indicator:hover, QCheckBox::indicator:hover {{ border-color: {t['accent']}; }}
QRadioButton::indicator:checked {{ border: 5px solid {t['accent']}; background: #FFFFFF; width: 8px; height: 8px; }}
QCheckBox::indicator:checked {{ background: {t['accent']}; border-color: {t['accent']}; image: url("{check}"); }}
QRadioButton::indicator:disabled, QCheckBox::indicator:disabled {{ background: {t['hover']}; border-color: {t['border']}; }}
QSpinBox, QDoubleSpinBox {{ background: {t['input']}; border: 1px solid {t['border_strong']}; border-radius: 7px;
                             padding: 4px 6px; }}
QSpinBox:focus, QDoubleSpinBox:focus {{ border: 1px solid {t['accent']}; }}
QLineEdit, QComboBox {{ background: {t['input']}; border: 1px solid {t['border_strong']}; border-radius: 7px;
                        padding: 6px 9px; selection-background-color: {t['accent']}; }}
QLineEdit:focus, QComboBox:focus {{ border: 1px solid {t['accent']}; }}
QLineEdit#PageEdit {{ padding: 3px 4px; border-radius: 6px; }}
QComboBox#ZoomBox {{ padding: 3px 8px; border-radius: 6px; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox::down-arrow {{ image: url("{chev}"); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{ background: {t['surface']}; border: 1px solid {t['border']}; outline: 0; padding: 4px;
                               selection-background-color: {t['accent_soft']}; selection-color: {t['text']}; }}

#LeftPanel {{ background: {t['panel']}; border-right: 1px solid {t['border']}; }}
#RightPanel {{ background: {t['panel']}; border-left: 1px solid {t['border']}; }}
#PanelFooter {{ background: {t['panel']}; border-top: 1px solid {t['border']}; }}
#PanelTitle {{ font-size: 16px; font-weight: 650; }}
#PanelHeading {{ font-size: 12px; font-weight: 700; color: {t['muted']}; letter-spacing: 0.6px; }}
#Card {{ background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 12px; }}
#StepBadge {{ background: {t['accent_fill']}; color: #FFFFFF; border-radius: 10px; font-weight: 700; font-size: 12px;
              min-width: 20px; max-width: 20px; min-height: 20px; max-height: 20px; }}
#SectionTitle {{ font-weight: 650; }}
#FieldRow {{ background: {t['panel']}; border: 1px solid {t['border']}; border-radius: 8px; }}
#FieldRow[selected="true"] {{ border-color: {t['accent']}; background: {t['accent_soft']}; }}
#Preview {{ background: #FFFFFF; border: 1px solid {t['border']}; border-radius: 8px; }}
#Chip {{ border-radius: 10px; padding: 2px 9px; font-size: 12px; font-weight: 650; }}
#Chip[kind="ok"] {{ background: {t['success_bg']}; color: {t['success']}; }}
#Chip[kind="busy"] {{ background: {t['info_bg']}; color: {t['accent']}; }}
#Chip[kind="none"] {{ background: {t['hover']}; color: {t['muted']}; }}

QListWidget {{ background: transparent; border: none; outline: 0; }}
QListWidget#Thumbs::item {{ border-radius: 8px; padding: 6px 4px; color: {t['muted']}; }}
QListWidget#Thumbs::item:hover {{ background: {t['hover']}; }}
QListWidget#Thumbs::item:selected {{ background: {t['accent_soft']}; color: {t['accent']}; }}
QListWidget#Recent::item {{ border-radius: 8px; padding: 8px 10px; }}
QListWidget#Recent::item:hover {{ background: {t['hover']}; }}

#Banner {{ border-bottom: 1px solid {t['border']}; }}
#Banner[kind="info"] {{ background: {t['info_bg']}; }}
#Banner[kind="success"] {{ background: {t['success_bg']}; }}
#Banner[kind="warn"] {{ background: {t['warn_bg']}; }}
#Banner[kind="error"] {{ background: {t['danger_bg']}; }}
QPushButton#Seg {{ border-radius: 8px; padding: 4px 10px; min-height: 18px; border: 1px solid transparent;
                   background: transparent; color: {t['muted']}; font-weight: 600; }}
QPushButton#Seg:checked {{ background: {t['surface']}; border-color: {t['border']}; color: {t['text']}; }}
#SegBar {{ background: {t['hover']}; border-radius: 10px; }}
#SigRow {{ background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 10px; }}
#SigRow:hover {{ border-color: {t['accent']}; }}
#StatusHead {{ border-radius: 12px; }}
#StatusHead[kind="valid"] {{ background: {t['success_bg']}; }}
#StatusHead[kind="unknown"] {{ background: {t['warn_bg']}; }}
#StatusHead[kind="invalid"] {{ background: {t['danger_bg']}; }}
#Headline {{ font-size: 17px; font-weight: 700; }}
QTabWidget::pane {{ border: 1px solid {t['border']}; border-radius: 10px; top: -1px; background: {t['surface']}; }}
QTabBar::tab {{ background: transparent; color: {t['muted']}; padding: 7px 14px; border: none;
                border-bottom: 2px solid transparent; font-weight: 600; }}
QTabBar::tab:selected {{ color: {t['text']}; border-bottom: 2px solid {t['accent']}; }}
QTabBar::tab:hover {{ color: {t['text']}; }}
QTreeWidget, QTableWidget, QPlainTextEdit {{ background: {t['input']}; border: 1px solid {t['border']}; border-radius: 8px;
                                             alternate-background-color: {t['panel']}; outline: 0; }}
QTreeWidget::item, QTableWidget::item {{ padding: 4px; }}
QTreeWidget::item:selected, QTableWidget::item:selected {{ background: {t['accent_soft']}; color: {t['text']}; }}
QHeaderView::section {{ background: {t['panel']}; color: {t['muted']}; border: none; border-bottom: 1px solid {t['border']};
                        padding: 6px 8px; font-weight: 650; }}
#WelcomeCard {{ background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 16px; }}
#WelcomeTitle {{ font-size: 22px; font-weight: 700; }}
#DropHint {{ border: 1.5px dashed {t['border_strong']}; border-radius: 12px; color: {t['muted']}; }}

QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 11px; margin: 2px; }}
QScrollBar:horizontal {{ background: transparent; height: 11px; margin: 2px; }}
QScrollBar::handle {{ background: {t['scroll']}; border-radius: 3px; min-height: 32px; min-width: 32px; }}
QScrollBar::handle:hover {{ background: {t['muted']}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
QGraphicsView {{ border: none; background: {t['canvas']}; }}

QStatusBar {{ background: {t['surface']}; color: {t['muted']}; border-top: 1px solid {t['border']}; font-size: 12px; }}
QStatusBar::item {{ border: none; }}
QMenu {{ background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 8px; padding: 4px; }}
QMenu::item {{ padding: 6px 18px; border-radius: 5px; }}
QMenu::item:selected {{ background: {t['accent_soft']}; }}
QDialog {{ background: {t['surface']}; }}
QToolTip {{ background: {t['tooltip_bg']}; color: {t['tooltip_fg']}; border: none; padding: 5px 8px; border-radius: 5px; }}
"""
