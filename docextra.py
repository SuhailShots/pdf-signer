"""Larger document features without any GUI code: compare, certificate encryption, Office export and import,
accessibility checks and print preflight."""
import difflib
import glob
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field

import pymupdf

OK, WARN, FAIL, INFO = "ok", "warn", "fail", "info"


# ───────────────────────────── compare ─────────────────────────────

@dataclass
class PageDiff:
    page: int                                   # 0-based page number in the new document
    added: list = field(default_factory=list)       # words only in the new document
    removed: list = field(default_factory=list)     # words only in the old document
    added_rects: list = field(default_factory=list)  # where the added words are on the new page


@dataclass
class CompareResult:
    pages_old: int
    pages_new: int
    diffs: list = field(default_factory=list)

    @property
    def identical(self):
        return not self.diffs and self.pages_old == self.pages_new


def _words(page):
    return [(w[4], pymupdf.Rect(w[:4])) for w in page.get_text("words")]


def compare_documents(old, new):
    """Compare the text of two open documents page by page (page n of one with page n of the other)."""
    res = CompareResult(len(old), len(new))
    for i in range(max(len(old), len(new))):
        a = _words(old[i]) if i < len(old) else []
        b = _words(new[i]) if i < len(new) else []
        sm = difflib.SequenceMatcher(None, [x[0] for x in a], [x[0] for x in b], autojunk=False)
        d = PageDiff(i)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag in ("replace", "delete"):
                d.removed += [x[0] for x in a[i1:i2]]
            if tag in ("replace", "insert"):
                d.added += [x[0] for x in b[j1:j2]]
                d.added_rects += [x[1] for x in b[j1:j2]]
        if d.added or d.removed:
            res.diffs.append(d)
    return res


def mark_changes(new, result, color=(1, 0.9, 0)):
    """Highlight the words that are new in the newer document."""
    n = 0
    for d in result.diffs:
        if d.page < len(new):
            page = new[d.page]
            for r in d.added_rects:
                a = page.add_highlight_annot(r)
                a.set_colors(stroke=color)
                a.set_info(title="Compare", content="Added or changed")
                a.update()
                n += 1
    return n


# ───────────────────────────── certificate encryption ─────────────────────────────

def load_certificates(paths):
    from asn1crypto import pem, x509
    certs = []
    for p in paths:
        data = open(p, "rb").read()
        if pem.detect(data):
            certs += [x509.Certificate.load(der) for kind, _hdr, der in pem.unarmor(data, multiple=True)
                      if kind == "CERTIFICATE"]
        else:
            certs.append(x509.Certificate.load(data))
    if not certs:
        raise ValueError("No certificate found in the selected file(s).")
    return certs


def encrypt_for_certificates(src, dst, cert_paths):
    """Encrypt a PDF so that only the holders of the matching private keys can open it."""
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.pdf_utils.writer import copy_into_new_writer
    certs = load_certificates(cert_paths)
    with open(src, "rb") as f:
        w = copy_into_new_writer(PdfFileReader(f))
        w.encrypt_pubkey(certs)
        with open(dst, "wb") as out:
            w.write(out)
    return len(certs)


# ───────────────────────────── Office export / import ─────────────────────────────

def _blocks(page):
    """(text, size, bold) for each block of text on a page, top to bottom."""
    out = []
    for b in page.get_text("dict")["blocks"]:
        if b.get("type") != 0:
            continue
        spans = [s for ln in b["lines"] for s in ln["spans"] if s["text"].strip()]
        if not spans:
            continue
        text = " ".join(" ".join(s["text"] for s in ln["spans"]).strip() for ln in b["lines"]).strip()
        out.append((text, max(s["size"] for s in spans), any(s["flags"] & 16 for s in spans)))
    return out


def export_docx(doc, path):
    from docx import Document
    from docx.enum.text import WD_BREAK
    from docx.shared import Inches, Pt
    d = Document()
    body = [s for p in doc for _, s, _ in _blocks(p)]
    base = sorted(body)[len(body) // 2] if body else 11
    for i, page in enumerate(doc):
        blocks = _blocks(page)
        if not blocks:                                  # a scan: keep the page as a picture
            pix = page.get_pixmap(dpi=110)
            tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
            tmp.close()
            pix.save(tmp.name)
            d.add_picture(tmp.name, width=Inches(6))
            os.remove(tmp.name)
        for text, size, bold in blocks:
            if size >= base * 1.5:
                d.add_heading(text, level=1)
            elif size >= base * 1.2 and bold:
                d.add_heading(text, level=2)
            else:
                run = d.add_paragraph().add_run(text)
                run.bold = bold
                run.font.size = Pt(max(8, min(size, 24)))
        if i < len(doc) - 1:
            d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
    d.save(path)


def export_xlsx(doc, path):
    """One sheet for every table found; if there are none, one sheet with a row per line of text."""
    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)
    for i, page in enumerate(doc):
        try:
            tables = page.find_tables().tables
        except Exception:
            tables = []
        for t, tab in enumerate(tables):
            ws = wb.create_sheet(f"P{i + 1} T{t + 1}"[:31])
            for row in tab.extract():
                ws.append([("" if c is None else c) for c in row])
    if not wb.sheetnames:
        ws = wb.create_sheet("Text")
        for i, page in enumerate(doc):
            for line in page.get_text().splitlines():
                if line.strip():
                    ws.append([i + 1, line])
    wb.save(path)
    return len(wb.sheetnames)


def export_pptx(doc, path, dpi=130):
    """One slide per page: the page as a picture (so it looks the same) with its text in the speaker notes."""
    from pptx import Presentation
    from pptx.util import Emu
    prs = Presentation()
    r = doc[0].rect
    prs.slide_width = Emu(int(9144000 * (r.width / r.height) * 0.75)) if r.width < r.height else Emu(9144000)
    prs.slide_height = Emu(int(prs.slide_width * r.height / r.width))
    for page in doc:
        s = prs.slides.add_slide(prs.slide_layouts[6])
        tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
        tmp.close()
        page.get_pixmap(dpi=dpi).save(tmp.name)
        s.shapes.add_picture(tmp.name, 0, 0, prs.slide_width, prs.slide_height)
        os.remove(tmp.name)
        s.notes_slide.notes_text_frame.text = page.get_text()
    prs.save(path)


def find_office():
    for name in ("soffice", "libreoffice"):
        p = shutil.which(name)
        if p:
            return p
    for p in ("/Applications/LibreOffice.app/Contents/MacOS/soffice",
              r"C:\Program Files\LibreOffice\program\soffice.exe",
              r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"):
        if os.path.exists(p):
            return p
    return None


OFFICE_TYPES = "Office documents (*.docx *.doc *.xlsx *.xls *.pptx *.ppt *.odt *.ods *.odp *.rtf)"


def office_to_pdf(src, dst):
    """Convert a Word, Excel or PowerPoint file with LibreOffice, when it is installed."""
    exe = find_office()
    if not exe:
        raise RuntimeError("Creating a PDF from an Office file needs the free LibreOffice (libreoffice.org). "
                           "Install it and try again.")
    out = tempfile.mkdtemp(prefix="pdfsigner_office_")
    try:
        subprocess.run([exe, "--headless", "--convert-to", "pdf", "--outdir", out, src], check=True,
                       capture_output=True, timeout=180)
        made = glob.glob(os.path.join(out, "*.pdf"))
        if not made:
            raise RuntimeError("LibreOffice could not convert this file.")
        shutil.move(made[0], dst)
    finally:
        shutil.rmtree(out, ignore_errors=True)


# ───────────────────────────── accessibility ─────────────────────────────

def _catalog(doc):
    return doc.pdf_catalog()


def _cat_key(doc, key):
    t, v = doc.xref_get_key(_catalog(doc), key)
    return None if t == "null" else v


def check_accessibility(doc):
    """[(status, title, detail, fix)] — `fix` is True when fix_accessibility() can repair it."""
    out = []
    title = (doc.metadata or {}).get("title", "").strip()
    out.append((OK, "Document title", title, False) if title else
               (FAIL, "Document title", "No title is set, so screen readers read the file name instead.", True))
    lang = _cat_key(doc, "Lang")
    out.append((OK, "Document language", lang.strip("()"), False) if lang else
               (FAIL, "Document language", "No language is set, so screen readers may use the wrong voice.", True))
    t, v = doc.xref_get_key(_catalog(doc), "ViewerPreferences/DisplayDocTitle")
    out.append((OK, "Title shown in the window bar", "", False) if v == "true" else
               (WARN, "Title shown in the window bar", "The viewer shows the file name, not the title.", True))
    marked = _cat_key(doc, "StructTreeRoot")
    out.append((OK, "Tagged PDF", "The document has a structure tree.", False) if marked else
               (FAIL, "Tagged PDF", "No tags: screen readers cannot tell headings, lists and tables apart. "
                "Tags must be added by the program that made the document (for example Word's Save as PDF).", False))
    empty = [i + 1 for i, p in enumerate(doc) if not p.get_text().strip()]
    if empty:
        out.append((FAIL, "Real text", "Pages without text (probably scans): "
                    + ", ".join(map(str, empty[:12])) + ". Use Edit → Recognize Text (OCR).", False))
    else:
        out.append((OK, "Real text", "Every page has selectable text.", False))
    if len(doc) >= 5:
        out.append((OK, "Bookmarks", f"{len(doc.get_toc())} bookmark(s).", False) if doc.get_toc() else
                   (WARN, "Bookmarks", "A document of 5+ pages should have bookmarks for navigation.", False))
    nolabel = 0
    for p in doc:
        for w in p.widgets() or []:
            if not (w.field_label or "").strip():
                nolabel += 1
    if nolabel:
        out.append((WARN, "Form field descriptions", f"{nolabel} form field(s) have no tooltip description.", False))
    if doc.is_encrypted and not (doc.permissions & pymupdf.PDF_PERM_ACCESSIBILITY):
        out.append((FAIL, "Accessibility permission", "The password settings block screen readers.", False))
    return out


def fix_accessibility(doc, title=None, lang="en-US"):
    """Set what can be set safely: title, language, and show the title in the window bar."""
    n = 0
    if not (doc.metadata or {}).get("title", "").strip():
        doc.set_metadata({**doc.metadata, "title": title or "Untitled document"})
        n += 1
    cat = _catalog(doc)
    if not _cat_key(doc, "Lang"):
        doc.xref_set_key(cat, "Lang", f"({lang})")
        n += 1
    if doc.xref_get_key(cat, "ViewerPreferences/DisplayDocTitle")[1] != "true":
        doc.xref_set_key(cat, "ViewerPreferences/DisplayDocTitle", "true")
        n += 1
    return n


# ───────────────────────────── print preflight ─────────────────────────────

def preflight(doc, path=None, min_dpi=150):
    """[(status, title, detail)] for sending the file to a printer or archive."""
    out = []
    out.append((INFO, "Pages", f"{len(doc)} page(s)"))
    sizes = {(round(p.rect.width), round(p.rect.height)) for p in doc}
    out.append((OK, "Page size", f"All pages are {sizes.copy().pop()[0]} × {sizes.copy().pop()[1]} pt.")
               if len(sizes) == 1 else (WARN, "Page size", f"{len(sizes)} different page sizes are used."))
    unembedded = set()
    for p in doc:
        for f in p.get_fonts():
            if f[1] in ("n/a", "") and not f[3].lower().startswith(("helvetica", "times", "courier", "symbol", "zapf")):
                unembedded.add(f[3])
    out.append((OK, "Fonts", "All fonts are embedded.") if not unembedded else
               (FAIL, "Fonts", "Not embedded: " + ", ".join(sorted(unembedded)[:6]) + "."))
    low = 0
    spaces = set()
    for p in doc:
        for info in p.get_image_info(xrefs=True):
            bw, bh = info["bbox"][2] - info["bbox"][0], info["bbox"][3] - info["bbox"][1]
            if bw > 0 and bh > 0 and min(info["width"] / bw * 72, info["height"] / bh * 72) < min_dpi:
                low += 1
        for im in p.get_images():
            spaces.add(im[5])
    out.append((OK, "Image resolution", f"Every picture is at least {min_dpi} dpi.") if not low else
               (WARN, "Image resolution", f"{low} picture(s) are below {min_dpi} dpi and may print blurry."))
    if spaces:
        out.append((INFO, "Colour", "Pictures use " + ", ".join(sorted(s or "unknown" for s in spaces)) + "."))
    notes = sum(len(list(p.annots() or [])) for p in doc)
    wid = sum(len(list(p.widgets() or [])) for p in doc)
    out.append((WARN, "Comments and fields", f"{notes} comment(s) and {wid} form field(s) are still live; "
                "flatten them if they must print exactly as shown.") if notes or wid else
               (OK, "Comments and fields", "Nothing live on the pages."))
    out.append((WARN, "Encryption", "The file is password protected; some print shops cannot open it.")
               if doc.is_encrypted else (OK, "Encryption", "Not encrypted."))
    if path and os.path.exists(path):
        out.append((INFO, "File size", f"{os.path.getsize(path) / 1024 / 1024:.1f} MB"))
    return out
