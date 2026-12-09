"""The About window: what the app is, what it can do, what it is built with, and details to quote when asking
for help."""
import platform
import sys
from importlib import metadata

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QPushButton, QTabWidget, QTextBrowser, QVBoxLayout,
                               QWidget)

import icons
from version import APP_AUTHOR, APP_NAME, APP_VERSION

REPO = "https://github.com/SuhailShots/pdf-signer"

FEATURES = [
    ("Sign", "Digital signatures with USB tokens (PKCS#11) or certificates in the system store; visible, customisable "
             "signature look; lock after signing; signing documents that already have signatures; signature checking."),
    ("Create", "New blank PDFs and templates, a Word-style document writer, PDFs from pictures, combine files, "
               "PDFs from Office files (with LibreOffice)."),
    ("Edit", "Edit PDF text and text boxes right on the page, add pictures, links, bookmarks and form fields, "
             "fill in forms, OCR for scanned pages."),
    ("Comment", "Highlight, underline, strike through, notes, drawing, shapes and stamps; comments are typed "
                "directly on the page."),
    ("Organize", "Rotate, move, extract, duplicate, delete, split and crop pages; watermark, header and footer, "
                 "page numbers, Bates numbers and backgrounds."),
    ("Protect", "Password and certificate encryption, redaction, flattening, removing hidden information."),
    ("Check", "Compare two PDFs, accessibility check, print preflight, signature verification."),
    ("Export", "Pages as pictures, text, web page, Word, Excel and PowerPoint (approximate layout)."),
]
CREDITS = [("PySide6 / Qt", "PySide6-Essentials", "LGPL-3.0"), ("PyMuPDF", "pymupdf", "AGPL-3.0"),
           ("pyHanko", "pyhanko", "MIT"), ("python-pkcs11", "python-pkcs11", "MIT"), ("Pillow", "pillow", "HPND"),
           ("fontTools", "fonttools", "MIT"), ("python-docx", "python-docx", "MIT"), ("openpyxl", "openpyxl", "MIT"),
           ("python-pptx", "python-pptx", "MIT")]


def _ver(pkg):
    try:
        return metadata.version(pkg)
    except Exception:
        return "—"


def system_info():
    try:
        from PySide6 import __version__ as qt
    except Exception:
        qt = "—"
    lines = [f"{APP_NAME} {APP_VERSION}", f"Python {sys.version.split()[0]}", f"PySide6 {qt}",
             f"PyMuPDF {_ver('pymupdf')}", f"pyHanko {_ver('pyhanko')}", f"{platform.system()} {platform.release()} "
             f"({platform.machine()})"]
    return "\n".join(lines)


def _browser(html):
    b = QTextBrowser()
    b.setOpenExternalLinks(True)
    b.setFrameShape(QTextBrowser.NoFrame)
    b.setHtml(html)
    return b


class AboutDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"About {APP_NAME}")
        self.setMinimumSize(660, 540)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 16)
        lay.setSpacing(12)
        head = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(icons.logo(64))
        head.addWidget(logo)
        title = QLabel(f"<div style='font-size:20px;font-weight:650'>{APP_NAME}</div>"
                       f"<div>Version {APP_VERSION}</div><div style='color:gray'>Developed by {APP_AUTHOR}</div>")
        head.addWidget(title, 1)
        lay.addLayout(head)
        blurb = QLabel("Create, edit, check and digitally sign PDF documents on your own computer. Nothing is "
                       "uploaded: your files and certificates stay on this machine.")
        blurb.setWordWrap(True)
        lay.addWidget(blurb)

        tabs = QTabWidget()
        feat = "".join(f"<p><b>{n}</b><br>{t}</p>" for n, t in FEATURES)
        tabs.addTab(_browser(feat), "Features")
        cred = ("<p>PDF Signer is built with these open-source projects:</p><table cellpadding='4'>"
                + "".join(f"<tr><td><b>{n}</b></td><td>{_ver(p)}</td><td>{lic}</td></tr>" for n, p, lic in CREDITS)
                + "</table><p>Digital signatures are made with your own certificate; the app is not code-signed "
                  "by a paid certificate, so the first launch on another computer may show a security prompt.</p>")
        tabs.addTab(_browser(cred), "Credits")
        self.info = system_info()
        tabs.addTab(_browser("<pre>" + self.info + "</pre><p>Include these lines when you report a problem.</p>"),
                    "System")
        lay.addWidget(tabs, 1)

        row = QHBoxLayout()
        site = QPushButton("Project website")
        site.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(REPO)))
        issues = QPushButton("Report a problem")
        issues.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(REPO + "/issues")))
        copy = QPushButton("Copy system info")
        copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.info))
        ok = QPushButton("Close")
        ok.setObjectName("Primary")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        for b in (site, issues, copy):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(ok)
        lay.addLayout(row)
