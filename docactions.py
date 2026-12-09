"""Menu actions for pages, files, export, protection and the Comments / Bookmarks panels (a mixin for MainWindow)."""
import os
import tempfile

import pymupdf
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QFileDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMessageBox, QProgressDialog, QPushButton, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

import docextra
import docops
import editdialogs as dlg
import ocr
import icons
import osutil
import theme
from editor import TOOLS


class DocActionsMixin:
    # ───────────────────────────── helpers ─────────────────────────────
    def target_pages(self):
        """The pages an operation applies to: selected thumbnails, else the page being viewed."""
        rows = sorted(self.thumbs.row(i) for i in self.thumbs.selectedItems())
        return rows or [self.current_page]

    def _ask_save(self, title, suggested, filt="PDF documents (*.pdf)"):
        base = os.path.splitext(os.path.basename(self.path or "document"))[0]
        folder = os.path.dirname(self.path) if self.path else os.path.expanduser("~/Documents")
        path, _ = QFileDialog.getSaveFileName(self, title, os.path.join(folder, suggested.format(base=base)), filt)
        return path

    def _ask_folder(self, title):
        return QFileDialog.getExistingDirectory(self, title, os.path.dirname(self.path) if self.path else "")

    def _done(self, text, path=None, open_it=False):
        """Report a finished file operation, with shortcuts to show or open the result."""
        box = QMessageBox(self)
        box.setWindowTitle("Done")
        box.setText(text)
        reveal = box.addButton(f"Show in {osutil.FILE_MANAGER}", QMessageBox.ActionRole) if path else None
        opn = box.addButton("Open it", QMessageBox.AcceptRole) if open_it and path else None
        box.addButton("OK", QMessageBox.RejectRole)
        box.exec()
        if reveal is not None and box.clickedButton() is reveal:
            osutil.reveal(path)
        elif opn is not None and box.clickedButton() is opn:
            self.open_pdf(path)

    def _with_password(self, fn, path):
        """Run fn(password) and ask for a password if the source file needs one."""
        pw = None
        while True:
            try:
                return fn(pw)
            except PermissionError:
                pw = dlg.ask_password(self, os.path.basename(path), retry=pw is not None)
                if pw is None:
                    return None

    # ───────────────────────────── pages ─────────────────────────────
    def rotate_selected(self, delta):
        if not self.doc:
            return
        pages = self.target_pages()
        self.edit("Rotate pages", lambda d: docops.rotate_pages(d, pages, delta), pages=pages, layout=True)

    def delete_pages_action(self):
        pages = self.target_pages()
        if len(pages) >= len(self.doc):
            return QMessageBox.information(self, "Delete pages", "A document needs at least one page.")
        label = f"page {pages[0] + 1}" if len(pages) == 1 else f"{len(pages)} pages"
        ans = QMessageBox.question(self, "Delete pages", f"Delete {label}? You can undo this until you save.",
                                   QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
        if ans == QMessageBox.Yes:
            self.edit("Delete pages", lambda d: docops.delete_pages(d, pages), structural=True)

    def insert_blank_action(self):
        v = dlg.blank_page_dialog(self, self.current_page, len(self.doc))
        if not v:
            return

        def fn(d):
            for k in range(v["count"]):
                docops.insert_blank(d, v["at"] + k, v["size"], like=self.current_page)

        if self.edit("Insert blank pages", fn, structural=True):
            self.go_to_page(v["at"])

    def insert_from_file_action(self):
        v = dlg.insert_pages_dialog(self, self.current_page, len(self.doc))
        if not v:
            return

        def run(pw):
            src = pymupdf.open(v["path"])
            if src.needs_pass and not src.authenticate(pw or ""):
                raise PermissionError
            idx = docops.parse_ranges(v["which"], len(src)) if v["which"] else None
            src.close()
            return self.edit("Insert pages", lambda d: docops.insert_pages_from(d, v["path"], v["at"], idx, pw),
                             structural=True)

        try:
            if self._with_password(run, v["path"]):
                self.go_to_page(v["at"])
        except ValueError as ex:
            QMessageBox.warning(self, "Insert pages", str(ex))

    def extract_action(self):
        pages = dlg.extract_dialog(self, self.current_page, len(self.doc))
        if not pages:
            return
        out = self._ask_save("Extract pages to", "{base} (extract).pdf")
        if not out:
            return
        try:
            docops.extract_pages(self.doc, pages, out)
        except Exception as ex:
            return QMessageBox.critical(self, "Extract pages", str(ex))
        self._done(f"Saved {len(pages)} page(s) as {os.path.basename(out)}.", out, open_it=True)

    def duplicate_action(self):
        pages = self.target_pages()
        self.edit("Duplicate pages", lambda d: docops.duplicate_pages(d, pages), structural=True)

    def move_pages_action(self, where):
        pages = self.target_pages()
        n = len(self.doc)
        dest = {"up": pages[0] - 1, "down": pages[-1] + 2, "start": 0, "end": n}[where]
        if (where in ("up", "start") and pages[0] == 0) or (where in ("down", "end") and pages[-1] == n - 1):
            return
        dest = max(0, min(n, dest))
        if self.edit("Move pages", lambda d: docops.move_pages(d, pages, dest), structural=True):
            first = len([i for i in range(n) if i not in pages and i < dest])
            self.go_to_page(first)

    def reverse_action(self):
        self.edit("Reverse page order", lambda d: docops.reverse_pages(d), structural=True)

    def crop_action(self):
        v = dlg.crop_dialog(self, self.current_page, len(self.doc))
        if v:
            pages = v.pop("pages")
            self.edit("Crop pages", lambda d: docops.crop_pages(d, pages, **v), pages=pages, layout=True)

    def watermark_action(self):
        v = dlg.watermark_dialog(self, self.current_page, len(self.doc))
        if not v:
            return
        pages = v["pages"]

        def fn(d):
            if v["kind"] == "image":
                docops.add_image_watermark(d, v["image"], pages, v["scale"], v["behind"])
            else:
                docops.add_text_watermark(d, v["text"], pages, v["size"], docops.hex_to_rgb(v["color"]),
                                          v["opacity"], v["angle"], v["behind"])

        self.edit("Add watermark", fn, pages=pages)

    def header_footer_action(self):
        v = dlg.header_footer_dialog(self, self.current_page, len(self.doc), os.path.basename(self.path))
        if v:
            pages = v["pages"]
            self.edit("Add header and footer", lambda d: docops.add_header_footer(
                d, v["header"], v["footer"], pages, v["size"], v["margin"], docops.hex_to_rgb(v["color"]),
                v["start"], v["name"]), pages=pages)

    def page_numbers_action(self):
        v = dlg.page_numbers_dialog(self, self.current_page, len(self.doc))
        if v:
            pages = v["pages"]
            self.edit("Add page numbers", lambda d: docops.add_page_numbers(
                d, v["position"], v["fmt"], pages, v["size"], v["start"]), pages=pages)

    def bates_action(self):
        v = dlg.bates_dialog(self, self.current_page, len(self.doc))
        if v:
            pages = v.pop("pages")
            self.edit("Add Bates numbers", lambda d: docops.add_bates(d, pages=pages, **v), pages=pages)

    def background_action(self):
        v = dlg.background_dialog(self, self.current_page, len(self.doc))
        if v:
            self.edit("Set page background", lambda d: docops.set_page_background(d, v["color"], v["pages"]),
                      pages=v["pages"])

    def template_action(self, name):
        if not self.confirm_discard():
            return
        path = os.path.join(tempfile.mkdtemp(prefix="pdfsigner_new_"), f"{name}.pdf")
        docops.new_from_template(path, name)
        self.open_pdf(path, confirm=False)
        self._untitled = path

    # ───────────────────────────── writer, compare, export, checks ─────────────────────────────
    def new_document_action(self):
        import writer
        self._writer = writer.WriterWindow(self)
        self._writer.pdf_created.connect(lambda p: self.open_pdf(p, confirm=True))
        self._writer.show()

    def office_import_action(self):
        path, _ = QFileDialog.getOpenFileName(self, "Create PDF from an Office file", "", docextra.OFFICE_TYPES)
        if not path:
            return
        out = self._ask_save("Save the PDF as", os.path.splitext(os.path.basename(path))[0] + ".pdf")
        if not out:
            return
        try:
            from PySide6.QtGui import QGuiApplication
            QGuiApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                docextra.office_to_pdf(path, out)
            finally:
                QGuiApplication.restoreOverrideCursor()
        except Exception as ex:
            return QMessageBox.warning(self, "Create PDF", str(ex))
        self._done(f"Created {os.path.basename(out)}.", out, open_it=True)

    def export_office_action(self, kind):
        ext, name = {"docx": (".docx", "Word"), "xlsx": (".xlsx", "Excel"), "pptx": (".pptx", "PowerPoint")}[kind]
        out = self._ask_save(f"Export to {name}", "{base}" + ext, f"{name} (*{ext})")
        if not out:
            return
        try:
            {"docx": docextra.export_docx, "xlsx": docextra.export_xlsx, "pptx": docextra.export_pptx}[kind](self.doc, out)
        except Exception as ex:
            return QMessageBox.critical(self, f"Export to {name}", str(ex))
        note = {"docx": "Text and headings are editable; scanned pages are kept as pictures.",
                "xlsx": "Each table became a sheet (or one sheet of text if none were found).",
                "pptx": "Each page is a slide picture; its text is in the notes."}[kind]
        self._done(f"Saved {os.path.basename(out)}. {note} The layout is approximate.", out)

    def compare_action(self):
        other, _ = QFileDialog.getOpenFileName(self, "Compare this document with…", os.path.dirname(self.path or ""),
                                               "PDF documents (*.pdf)")
        if not other:
            return
        try:
            old = pymupdf.open(other)
            if old.needs_pass:
                return QMessageBox.information(self, "Compare", "That file is password protected.")
            res = docextra.compare_documents(old, self.doc)
        except Exception as ex:
            return QMessageBox.critical(self, "Compare", str(ex))
        lines = [f"Older: {os.path.basename(other)} ({res.pages_old} pages)",
                 f"This document: {os.path.basename(self.path or 'untitled')} ({res.pages_new} pages)", ""]
        if res.identical:
            lines.append("The text is identical.")
        for d in res.diffs:
            lines.append(f"Page {d.page + 1}: {len(d.added)} word(s) added or changed, {len(d.removed)} removed")
        box = QMessageBox(self)
        box.setWindowTitle("Compare documents")
        box.setText("\n".join(lines))
        mark = box.addButton("Highlight changes", QMessageBox.AcceptRole) if res.diffs else None
        box.addButton("Close", QMessageBox.RejectRole)
        box.exec()
        if mark is not None and box.clickedButton() is mark:
            self.edit("Highlight changes", lambda d: docextra.mark_changes(d, res),
                      pages=[d.page for d in res.diffs if d.page < len(self.doc)])

    def encrypt_certificate_action(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Choose the recipients' certificates", "",
                                                "Certificates (*.cer *.crt *.pem *.der)")
        if not paths:
            return
        out = self._ask_save("Save the encrypted copy as", "{base} (encrypted).pdf")
        if not out:
            return
        try:
            src = self.work.path if self.work else self.path
            if self.work and self.work.dirty:
                src = os.path.join(tempfile.mkdtemp(prefix="pdfsigner_enc_"), "src.pdf")
                self.doc.save(src)
            n = docextra.encrypt_for_certificates(src, out, paths)
        except Exception as ex:
            return QMessageBox.critical(self, "Encrypt", str(ex))
        self._done(f"Saved {os.path.basename(out)}, readable only by the owner(s) of {n} certificate(s). "
                   "Open it in Adobe Acrobat or another reader that holds the private key; PDF Signer cannot "
                   "open certificate-encrypted files.", out)

    def _report(self, title, rows, fix=None):
        icon = {docextra.OK: "\u2714", docextra.WARN: "\u26A0", docextra.FAIL: "\u2716", docextra.INFO: "\u2022"}
        text = "\n".join(f"{icon[r[0]]}  {r[1]}" + (f": {r[2]}" if r[2] else "") for r in rows)
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(text)
        fixbtn = box.addButton("Fix what can be fixed", QMessageBox.AcceptRole) if fix else None
        box.addButton("Close", QMessageBox.RejectRole)
        box.exec()
        return fixbtn is not None and box.clickedButton() is fixbtn

    def accessibility_action(self):
        rows = docextra.check_accessibility(self.doc)
        fixable = any(r[3] for r in rows if r[0] != docextra.OK)
        if self._report("Accessibility check", rows, fix=fixable):
            title = os.path.splitext(os.path.basename(self.path or "Document"))[0]
            self.edit("Fix accessibility", lambda d: docextra.fix_accessibility(d, title=title))

    def preflight_action(self):
        self._report("Print preflight", docextra.preflight(self.doc, self.path))

    # ───────────────────────────── whole-document operations ─────────────────────────────
    def new_blank_action(self):
        if not self.confirm_discard():
            return
        v = dlg.blank_page_dialog(self, 0, 0)
        if not v:
            return
        path = os.path.join(tempfile.mkdtemp(prefix="pdfsigner_new_"), "Untitled.pdf")
        docops.new_blank_pdf(path, v["count"], v["size"] or "A4")
        self.open_pdf(path, confirm=False)
        self._untitled = path

    def merge_action(self):
        start = [self.path] if self.path and self.work and not self.work.dirty else []
        v = dlg.merge_dialog(self, start)
        if not v:
            return
        out = self._ask_save("Save the combined PDF as", "Combined.pdf")
        if not out:
            return
        pw = {}

        def run(_p):
            return docops.merge_files(v["paths"], out, pw, v["bookmarks"])

        while True:
            try:
                counts = docops.merge_files(v["paths"], out, pw, v["bookmarks"])
                break
            except PermissionError as ex:
                name = str(ex).split(" is password")[0]
                path = next((p for p in v["paths"] if os.path.basename(p) == name), None)
                p = dlg.ask_password(self, name, retry=path in pw)
                if p is None or path is None:
                    return
                pw[path] = p
            except Exception as ex:
                return QMessageBox.critical(self, "Combine files", str(ex))
        self._done(f"Combined {len(v['paths'])} files ({sum(counts)} pages) into {os.path.basename(out)}.", out,
                   open_it=True)

    def split_action(self):
        folder = os.path.dirname(self.path) if self.path else os.path.expanduser("~/Documents")
        base = os.path.splitext(os.path.basename(self.path))[0]
        v = dlg.split_dialog(self, len(self.doc), bool(self.doc.get_toc()), os.path.join(folder, base + " (split)"),
                             base)
        if not v:
            return
        try:
            files = docops.split_document(self.doc, **v)
        except Exception as ex:
            return QMessageBox.critical(self, "Split document", str(ex))
        self._done(f"Created {len(files)} files in {v['out_dir']}.", files[0] if files else None)

    def images_to_pdf_action(self):
        v = dlg.images_to_pdf_dialog(self)
        if not v:
            return
        out = self._ask_save("Save the PDF as", "Images.pdf")
        if not out:
            return
        try:
            docops.images_to_pdf(v["paths"], out, v["size"], v["margin"])
        except Exception as ex:
            return QMessageBox.critical(self, "Create PDF", str(ex))
        self._done(f"Created {os.path.basename(out)} with {len(v['paths'])} page(s).", out, open_it=True)

    # ───────────────────────────── export ─────────────────────────────
    def export_images_action(self):
        v = dlg.export_images_dialog(self, self.current_page, len(self.doc))
        if not v:
            return
        folder = self._ask_folder("Save the images in")
        if not folder:
            return
        base = os.path.splitext(os.path.basename(self.path))[0]
        try:
            files = docops.export_images(self.doc, folder, base, v["pages"], v["fmt"], v["dpi"], v["quality"])
        except Exception as ex:
            return QMessageBox.critical(self, "Export images", str(ex))
        self._done(f"Saved {len(files)} image(s).", files[0] if files else None)

    def export_text_action(self, fmt="txt"):
        out = self._ask_save("Export text", "{base}." + fmt, "Text (*.txt)" if fmt == "txt" else "Web page (*.html)")
        if not out:
            return
        try:
            docops.export_text(self.doc, out, fmt)
        except Exception as ex:
            return QMessageBox.critical(self, "Export text", str(ex))
        self._done(f"Saved {os.path.basename(out)}.", out)

    def extract_embedded_action(self):
        folder = self._ask_folder("Save the pictures in")
        if not folder:
            return
        files = docops.extract_embedded_images(self.doc, folder, os.path.splitext(os.path.basename(self.path))[0])
        if files:
            self._done(f"Extracted {len(files)} picture(s).", files[0])
        else:
            QMessageBox.information(self, "Extract pictures", "This document has no embedded pictures.")

    # ───────────────────────────── protect, optimize, properties ─────────────────────────────
    def protect_action(self):
        v = dlg.protect_dialog(self)
        if not v:
            return
        out = self._ask_save("Save the protected copy as", "{base} (protected).pdf")
        if not out:
            return
        try:
            docops.save_protected(self.doc, out, **v)
        except Exception as ex:
            return QMessageBox.critical(self, "Protect", str(ex))
        self._done(f"Saved {os.path.basename(out)}, protected with AES-256.", out)

    def unprotect_action(self):
        out = self._ask_save("Save a copy without a password as", "{base} (unprotected).pdf")
        if not out:
            return
        try:
            docops.save_unprotected(self.doc, out)
        except Exception as ex:
            return QMessageBox.critical(self, "Remove password", str(ex))
        self._done(f"Saved {os.path.basename(out)} without a password.", out)

    def optimize_action(self):
        size = len(self.doc.tobytes())
        v = dlg.optimize_dialog(self, size)
        if not v:
            return
        out = self._ask_save("Save the smaller copy as", "{base} (small).pdf")
        if not out:
            return
        try:
            from PySide6.QtGui import QGuiApplication
            QGuiApplication.setOverrideCursor(Qt.WaitCursor)
            before, after = docops.optimize(self.doc, out, **v)
        except Exception as ex:
            return QMessageBox.critical(self, "Reduce file size", str(ex))
        finally:
            from PySide6.QtGui import QGuiApplication
            QGuiApplication.restoreOverrideCursor()
        pct = max(0, round(100 * (1 - after / before))) if before else 0
        self._done(f"{dlg.human_size(before)} → {dlg.human_size(after)} ({pct}% smaller).", out, open_it=True)

    def properties_action(self):
        info = docops.properties(self.doc, self.path, was_encrypted=self.work.was_encrypted)
        info["signatures"] = len(self.doc_info.signatures)
        v = dlg.properties_dialog(self, info)
        if v is not None and any(v[k] != info[k] for k in v):
            self.edit("Change properties", lambda d: docops.set_properties(d, **v), pages=[])

    def scrub_action(self):
        ans = QMessageBox.question(
            self, "Remove hidden information",
            "This removes document properties, attachments, scripts and thumbnails. The pages stay as they are.",
            QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Yes)
        if ans == QMessageBox.Yes:
            self.edit("Remove hidden information", lambda d: docops.scrub_document(d), structural=True, garbage=3)

    def flatten_action(self):
        ans = QMessageBox.question(self, "Flatten comments",
                                   "Turn all comments and markup into part of the page, so they can no longer be "
                                   "edited or removed?", QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
        if ans == QMessageBox.Yes:
            self.edit("Flatten comments", lambda d: docops.flatten_annotations(d), structural=True)

    def flatten_forms_action(self):
        if not self.doc.is_form_pdf:
            return QMessageBox.information(self, "Flatten form", "This document has no form fields.")
        ans = QMessageBox.question(self, "Flatten form fields",
                                   "Turn the filled-in form fields into part of the page, so they can no longer "
                                   "be changed?", QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
        if ans == QMessageBox.Yes:
            self.edit("Flatten form", lambda d: docops.flatten_forms(d), structural=True)

    def redact_text_action(self):
        needle = dlg.redact_text_dialog(self)
        if not needle:
            return
        n = {}
        self.edit("Mark text for redaction", lambda d: n.__setitem__("n", docops.redact_text(d, needle)), pages=None)
        if n.get("n") == 0:
            QMessageBox.information(self, "Redact", f"“{needle}” was not found.")
        else:
            self.statusBar().showMessage(f"Marked {n.get('n', 0)} match(es). Use Edit → Apply Redactions to remove "
                                         "them permanently.", 8000)

    def apply_redactions_action(self):
        n = docops.count_redactions(self.doc)
        if not n:
            return QMessageBox.information(self, "Apply redactions", "Nothing is marked for redaction.")
        ans = QMessageBox.warning(
            self, "Apply redactions",
            f"Permanently remove the content under {n} marked area(s)?\n\nThe text, images and graphics beneath "
            "are deleted from the file. You can still undo until you save.",
            QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
        if ans == QMessageBox.Yes:
            self.edit("Apply redactions", lambda d: docops.apply_redactions(d), structural=True, garbage=4)

    # ───────────────────────────── OCR ─────────────────────────────
    def ocr_engines(self):
        if not hasattr(self, "_ocr_engines"):
            self._ocr_engines = ocr.engines()
        return self._ocr_engines

    def check_scanned(self):
        """Offer OCR when the first pages are pictures with no selectable text."""
        if not self.doc or not self.ocr_engines():
            return False
        try:
            sample = [self.doc[i] for i in range(min(3, len(self.doc)))]
            scanned = [p for p in sample if ocr.looks_scanned(p)]
        except Exception:
            return False
        if scanned and len(scanned) >= max(1, len(sample) // 2 + len(sample) % 2):
            self.show_banner("info", "<b>This document looks like a scan.</b> Its text can't be selected or searched "
                                     "yet.", "Recognize text", self.ocr_action, "search")
            return True
        return False

    def ocr_action(self):
        engines = self.ocr_engines()
        if not self.doc:
            return
        if not engines:
            return QMessageBox.information(
                self, "Recognize text",
                "No text recognition engine was found.\n\nmacOS and Windows include one. On other systems, "
                "install Tesseract.")
        engine = engines[0]
        langs = ocr.languages(engine)
        s = QSettings()
        v = dlg.ocr_dialog(self, self.current_page, len(self.doc), ocr.ENGINE_LABEL[engine], langs,
                           s.value("ocr/language", ocr.AUTO))
        if not v:
            return
        s.setValue("ocr/language", v["language"])
        pages = v["pages"]
        if v["skip_text"]:
            pages = [i for i in pages if not ocr.page_has_text(self.doc[i])]
            if not pages:
                return QMessageBox.information(self, "Recognize text",
                                               "Those pages already have selectable text.")
        path, password = self.work.path, self.work.password
        progress = QProgressDialog("Getting the text recognition engine ready…", "Cancel", 0, len(pages), self)
        progress.setWindowTitle("Recognizing text")
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(0)
        progress.setValue(0)
        cancel = {"flag": False}
        progress.canceled.connect(lambda: cancel.__setitem__("flag", True))
        results = {}

        def work():
            try:
                doc = pymupdf.open(path)
                if doc.needs_pass:
                    doc.authenticate(password or "")
                for n, i in enumerate(pages):
                    if cancel["flag"]:
                        break
                    self._bridge.ocr_progress.emit(n, len(pages))
                    results[i] = ocr.recognize_page(doc[i], engine, v["language"], v["dpi"])
                doc.close()
                self._bridge.ocr_done.emit(results, "")
            except Exception as ex:
                self._bridge.ocr_done.emit({}, str(ex) or ex.__class__.__name__)

        def on_progress(n, total):
            progress.setLabelText(f"Reading page {pages[n] + 1} ({n + 1} of {total})…")
            progress.setValue(n)

        def on_done(res, err):
            self._bridge.ocr_progress.disconnect(on_progress)
            self._bridge.ocr_done.disconnect(on_done)
            progress.close()
            if err:
                return QMessageBox.critical(self, "Recognize text", err)
            if not res:
                return
            added = {}

            def fn(d):
                for i, (words, dpi) in res.items():
                    added[i] = docops.add_ocr_text(d[i], words, dpi)

            if self.edit("Recognize text", fn, pages=list(res)):
                total = sum(added.values())
                self.banner.hide()
                if total:
                    self.statusBar().showMessage(f"Recognized {total} words on {len(res)} page(s). "
                                                 "You can now search, select and copy the text.", 8000)
                else:
                    QMessageBox.information(self, "Recognize text", "No text was found on those pages.")

        self._bridge.ocr_progress.connect(on_progress)
        self._bridge.ocr_done.connect(on_done)
        import threading
        threading.Thread(target=work, daemon=True).start()

    # ───────────────────────────── panels ─────────────────────────────
    def build_comments_panel(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.comment_list = QListWidget()
        self.comment_list.setObjectName("Recent")
        self.comment_list.setWordWrap(True)
        self.comment_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.comment_list.setTextElideMode(Qt.ElideNone)
        self.comment_list.setSpacing(2)
        self.comment_list.itemClicked.connect(self._comment_clicked)
        self.comment_list.itemDoubleClicked.connect(self._comment_edit)
        lay.addWidget(self.comment_list, 1)
        row = QHBoxLayout()
        self.comment_edit_btn = self._button("Edit", None, slot=lambda: self._comment_edit(self.comment_list.currentItem()))
        self.comment_del_btn = self._button("Delete", None, slot=self._comment_delete)
        row.addWidget(self.comment_edit_btn)
        row.addWidget(self.comment_del_btn)
        lay.addLayout(row)
        return w

    def refresh_comments(self):
        if not hasattr(self, "comment_list"):
            return
        self.comment_list.clear()
        if not self.doc:
            return
        label = {"Highlight": "Highlight", "Underline": "Underline", "StrikeOut": "Strikethrough",
                 "Squiggly": "Squiggly", "Text": "Note", "FreeText": "Text", "Ink": "Drawing", "Square": "Rectangle",
                 "Circle": "Ellipse", "Line": "Line", "Stamp": "Stamp"}
        items = docops.list_annots(self.doc)
        for a in items:
            text = a["text"].strip().replace("\n", " ")
            it = QListWidgetItem(f"{label.get(a['type'], a['type'])}  ·  page {a['page'] + 1}"
                                 + (f"\n{text[:90]}" if text else "") + (f"\n— {a['author']}" if a["author"] else ""))
            it.setData(Qt.UserRole, (a["page"], a["xref"]))
            it.setToolTip(a["text"] or label.get(a["type"], a["type"]))
            self.comment_list.addItem(it)
        if not items:
            it = QListWidgetItem("No comments yet.\nUse the highlight, note or drawing tools.")
            it.setFlags(Qt.NoItemFlags)
            self.comment_list.addItem(it)
        self.seg_comments.setToolTip(f"Comments ({len(items)})")

    def _comment_clicked(self, item):
        data = item.data(Qt.UserRole)
        if not data:
            return
        page, xref = data
        self.go_to_page(page)
        a = docops.annot_by_xref(self.doc[page], xref)
        if a is not None:
            self.select_annot(page, a)

    def _comment_edit(self, item):
        data = item.data(Qt.UserRole) if item else None
        if data:
            self.edit_annot_text(*data)

    def _comment_delete(self):
        item = self.comment_list.currentItem()
        data = item.data(Qt.UserRole) if item else None
        if data:
            page, xref = data
            self.edit("Delete comment", lambda d: docops.delete_annot(d[page], xref), pages=[page])

    def build_bookmarks_panel(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.bookmark_tree = QTreeWidget()
        self.bookmark_tree.setHeaderHidden(True)
        self.bookmark_tree.setIndentation(14)
        self.bookmark_tree.itemClicked.connect(self._bookmark_clicked)
        self.bookmark_tree.itemDoubleClicked.connect(lambda *_: self.rename_bookmark_action())
        lay.addWidget(self.bookmark_tree, 1)
        row = QHBoxLayout()
        for b in (self._button("Add", "plus", slot=self.add_bookmark_action),
                  self._button("Rename", None, slot=self.rename_bookmark_action),
                  self._button("Delete", None, slot=self.delete_bookmark_action)):
            b.setStyleSheet("padding: 6px 6px;")             # three buttons share a narrow panel
            row.addWidget(b)
        lay.addLayout(row)
        return w

    def refresh_bookmarks(self):
        if not hasattr(self, "bookmark_tree"):
            return
        tree = self.bookmark_tree
        tree.clear()
        if not self.doc:
            return
        toc = docops.get_toc(self.doc)
        stack = []
        for idx, (lvl, title, page) in enumerate(toc):
            it = QTreeWidgetItem([title])
            it.setData(0, Qt.UserRole, (idx, page - 1))
            it.setToolTip(0, f"Page {page}")
            while stack and stack[-1][0] >= lvl:
                stack.pop()
            (stack[-1][1].addChild(it) if stack else tree.addTopLevelItem(it))
            stack.append((lvl, it))
        tree.expandAll()
        if not toc:
            hint = QTreeWidgetItem(["No bookmarks. Add one for the page you're on."])
            hint.setFlags(Qt.NoItemFlags)
            tree.addTopLevelItem(hint)

    def _bookmark_clicked(self, item):
        data = item.data(0, Qt.UserRole)
        if data:
            self.go_to_page(max(0, data[1]))

    def add_bookmark_action(self):
        if not self.doc:
            return
        title = dlg.ask_text(self, "Add bookmark", "Name:", f"Page {self.current_page + 1}")
        if title:
            self.edit("Add bookmark", lambda d: docops.add_bookmark(d, title, self.current_page + 1), pages=[])
            self.show_left_tab(1)

    def rename_bookmark_action(self):
        item = self.bookmark_tree.currentItem()
        data = item.data(0, Qt.UserRole) if item else None
        if data:
            title = dlg.ask_text(self, "Rename bookmark", "Name:", item.text(0))
            if title:
                self.edit("Rename bookmark", lambda d: docops.rename_bookmark(d, data[0], title), pages=[])

    def delete_bookmark_action(self):
        item = self.bookmark_tree.currentItem()
        data = item.data(0, Qt.UserRole) if item else None
        if data:
            self.edit("Delete bookmark", lambda d: docops.delete_bookmark(d, data[0]), pages=[])

    # ───────────────────────────── thumbnails: context menu ─────────────────────────────
    def thumbs_menu(self, pos):
        from PySide6.QtWidgets import QMenu
        if not self.doc:
            return
        item = self.thumbs.itemAt(pos)
        if item is not None and item not in self.thumbs.selectedItems():
            self.thumbs.clearSelection()
            item.setSelected(True)
        m = QMenu(self)
        m.addAction("Rotate left", lambda: self.rotate_selected(-90))
        m.addAction("Rotate right", lambda: self.rotate_selected(90))
        m.addSeparator()
        m.addAction("Move up", lambda: self.move_pages_action("up"))
        m.addAction("Move down", lambda: self.move_pages_action("down"))
        m.addAction("Move to start", lambda: self.move_pages_action("start"))
        m.addAction("Move to end", lambda: self.move_pages_action("end"))
        m.addSeparator()
        m.addAction("Insert blank page…", self.insert_blank_action)
        m.addAction("Insert pages from file…", self.insert_from_file_action)
        m.addAction("Duplicate", self.duplicate_action)
        m.addAction("Extract…", self.extract_action)
        m.addSeparator()
        m.addAction("Delete", self.delete_pages_action)
        m.exec(self.thumbs.mapToGlobal(pos))

    # ───────────────────────────── menus ─────────────────────────────
    def build_menus(self):
        mb = self.menuBar()
        needs_doc = self.doc_actions

        def add(menu, text, slot, shortcut=None, checkable=False, doc=False):
            a = QAction(text, self)
            if shortcut:
                a.setShortcut(QKeySequence(shortcut))
            a.setCheckable(checkable)
            a.triggered.connect(slot)
            menu.addAction(a)
            if doc:
                needs_doc.append(a)
            return a

        def modal(menu, label, mode, tool=None, shortcut=None, **kw):
            """A menu entry that switches to a mode (and optionally picks one of its tools)."""
            return add(menu, label, (lambda t=tool, m=mode: self.set_tool(t)) if tool else
                       (lambda m=mode: self.set_mode(m)), shortcut, **kw)

        f = mb.addMenu("File")
        nw = f.addMenu("New")
        add(nw, "Blank PDF…", self.new_blank_action, "Ctrl+N")
        tm = nw.addMenu("From Template")
        for t in docops.TEMPLATES:
            tm.addAction(t, lambda t=t: self.template_action(t))
        add(nw, "Document (Word-style)…", self.new_document_action, "Ctrl+Alt+N")
        add(nw, "From Images…", self.images_to_pdf_action)
        add(nw, "From Office File…", self.office_import_action)
        add(nw, "Combine Files…", self.merge_action)
        add(f, "Open…", self.open_dialog, QKeySequence.Open)
        self.recent_menu = f.addMenu("Open Recent")
        f.addSeparator()
        self.act_save = add(f, "Save", self.save, QKeySequence.Save)
        add(f, "Save As…", self.save_as, "Ctrl+Shift+S", doc=True)
        add(f, "Save a Copy…", self.save_copy, doc=True)
        add(f, "Revert to Saved", self.revert, doc=True)
        f.addSeparator()
        ex = f.addMenu("Export")
        add(ex, "Pages as Images…", self.export_images_action, doc=True)
        add(ex, "Text (.txt)…", lambda: self.export_text_action("txt"), doc=True)
        add(ex, "Web Page (.html)…", lambda: self.export_text_action("html"), doc=True)
        add(ex, "Embedded Pictures…", self.extract_embedded_action, doc=True)
        ex.addSeparator()
        add(ex, "Word (.docx)…", lambda: self.export_office_action("docx"), doc=True)
        add(ex, "Excel (.xlsx)…", lambda: self.export_office_action("xlsx"), doc=True)
        add(ex, "PowerPoint (.pptx)…", lambda: self.export_office_action("pptx"), doc=True)
        add(f, "Reduce File Size…", self.optimize_action, doc=True)
        add(f, "Document Properties…", self.properties_action, "Ctrl+D", doc=True)
        f.addSeparator()
        self.act_page_setup = add(f, "Page Setup…", self.page_setup, "Ctrl+Shift+P")
        self.act_print = add(f, "Print…", self.print_dialog, QKeySequence.Print)
        f.addSeparator()
        self.act_close = add(f, "Close Document", self.close_document, QKeySequence.Close)
        self.act_reveal = add(f, f"Show in {osutil.FILE_MANAGER}", self._reveal_current, "Ctrl+Shift+R")

        e = mb.addMenu("Edit")
        self.act_undo = add(e, "Undo", self.undo, QKeySequence.Undo)
        self.act_redo = add(e, "Redo", self.redo, QKeySequence.Redo)
        e.addSeparator()
        self.act_copy = add(e, "Copy", self.copy_selection, QKeySequence.Copy)
        add(e, "Select All Text", self.select_all_text, QKeySequence.SelectAll, doc=True)
        e.addSeparator()
        add(e, "Find…", self.show_find, QKeySequence.Find, doc=True)
        add(e, "Find Next", lambda: self.find_step(1), QKeySequence.FindNext, doc=True)
        add(e, "Find Previous", lambda: self.find_step(-1), QKeySequence.FindPrevious, doc=True)
        e.addSeparator()
        modal(e, "Edit Text", "edit", "edittext", doc=True)
        add(e, "Replace Selected Text…", self.replace_selection, doc=True)
        add(e, "Recognize Text (OCR)…", self.ocr_action, doc=True)
        e.addSeparator()
        self.act_format_obj = add(e, "Format Selected Text Box or Picture…", self.format_selected_object,
                                  "Ctrl+Shift+T")

        v = mb.addMenu("View")
        add(v, "Zoom In", lambda: self.set_zoom(self.zoom * 1.2), QKeySequence.ZoomIn)
        add(v, "Zoom Out", lambda: self.set_zoom(self.zoom / 1.2), QKeySequence.ZoomOut)
        add(v, "Actual Size", lambda: self.set_zoom(1.0), "Ctrl+0")
        add(v, "Fit Width", self.fit_width, "Ctrl+1")
        add(v, "Fit Page", self.fit_page, "Ctrl+2")
        v.addSeparator()
        add(v, "Rotate Clockwise", lambda: self.rotate_selected(90), "Ctrl+Shift+Plus", doc=True)
        add(v, "Rotate Counterclockwise", lambda: self.rotate_selected(-90), "Ctrl+Shift+-", doc=True)
        v.addSeparator()
        fh = add(v, "Highlight Form Fields", self.toggle_form_highlight, checkable=True)
        fh.setChecked(True)
        add(v, "Side Panel", lambda: self.btn_thumbs.toggle(), "Ctrl+Alt+1")
        add(v, "Signing Panel", lambda: self.btn_panel.toggle(), "Ctrl+Alt+2")
        add(v, "Enter Full Screen", self.toggle_fullscreen, "Ctrl+Shift+F")

        ins = mb.addMenu("Insert")
        add(ins, "Blank Page…", self.insert_blank_action, doc=True)
        add(ins, "Pages from File…", self.insert_from_file_action, doc=True)
        ins.addSeparator()
        modal(ins, "Text Box", "edit", "text", doc=True)
        modal(ins, "Image", "edit", "image", doc=True)
        modal(ins, "Link", "edit", "link", doc=True)
        add(ins, "Bookmark…", self.add_bookmark_action, "Ctrl+B", doc=True)
        modal(ins, "Form Field", "forms", "formfield", doc=True)
        ins.addSeparator()
        add(ins, "Watermark…", self.watermark_action, doc=True)
        add(ins, "Header and Footer…", self.header_footer_action, doc=True)
        add(ins, "Page Numbers…", self.page_numbers_action, doc=True)
        add(ins, "Bates Numbering…", self.bates_action, doc=True)
        add(ins, "Page Background…", self.background_action, doc=True)

        o = mb.addMenu("Document")
        add(o, "Rotate Left", lambda: self.rotate_selected(-90), doc=True)
        add(o, "Rotate Right", lambda: self.rotate_selected(90), doc=True)
        o.addSeparator()
        add(o, "Extract Pages…", self.extract_action, doc=True)
        add(o, "Duplicate Page", self.duplicate_action, doc=True)
        add(o, "Delete Pages…", self.delete_pages_action, doc=True)
        add(o, "Split Document…", self.split_action, doc=True)
        o.addSeparator()
        add(o, "Move Up", lambda: self.move_pages_action("up"), doc=True)
        add(o, "Move Down", lambda: self.move_pages_action("down"), doc=True)
        add(o, "Reverse Order", self.reverse_action, doc=True)
        add(o, "Crop Pages…", self.crop_action, doc=True)
        o.addSeparator()
        add(o, "Compare with Another PDF…", self.compare_action, doc=True)
        add(o, "Check Accessibility…", self.accessibility_action, doc=True)
        add(o, "Print Preflight…", self.preflight_action, doc=True)

        c = mb.addMenu("Comment")
        for tid in ("highlight", "underline", "strikeout", "squiggly", "note", "draw", "rect", "ellipse", "line",
                    "arrow", "stamp"):
            tip = TOOLS[tid][1]
            label = tip.split(":")[0].split(" (")[0]
            modal(c, label[0].upper() + label[1:], "comment", tid, doc=True)
        c.addSeparator()
        add(c, "Add Comment to Selection…", self.comment_on_selection, doc=True)
        add(c, "Delete Comment", self.delete_selected, doc=True)
        add(c, "Flatten Comments…", self.flatten_action, doc=True)
        c.addSeparator()
        add(c, "Select Tool", lambda: self.set_tool("select"), "V")
        add(c, "Hand Tool", lambda: self.set_tool("hand"), "H", doc=True)

        p = mb.addMenu("Protect")
        add(p, "Protect with Password…", self.protect_action, doc=True)
        add(p, "Encrypt with Certificate…", self.encrypt_certificate_action, doc=True)
        self.act_unprotect = add(p, "Save Copy Without Password…", self.unprotect_action)
        p.addSeparator()
        modal(p, "Redact Area", "protect", "redact", doc=True)
        add(p, "Mark Text for Redaction…", self.redact_text_action, doc=True)
        self.act_apply_redact = add(p, "Apply Redactions…", self.apply_redactions_action)
        p.addSeparator()
        add(p, "Flatten Form Fields…", self.flatten_forms_action, doc=True)
        add(p, "Remove Hidden Information…", self.scrub_action, doc=True)

        sg = mb.addMenu("Sign")
        add(sg, "Place Signature Field", lambda: self.set_tool("field"), "F", doc=True)
        add(sg, "Remove All Fields", self.clear_placements, doc=True)
        add(sg, "Sign Document…", self.sign, "Ctrl+Return")
        sg.addSeparator()
        add(sg, "Verify All Signatures", self.validate_signatures, doc=True)
        add(sg, "Signature Appearance…", self.customize_appearance)
        sg.addSeparator()
        add(sg, "Refresh Certificates", lambda: self.refresh_identities(manual=True), "Ctrl+R")
        add(sg, "Add Token Driver…", self.add_driver)

        h = mb.addMenu("Help")
        about = QAction(f"About PDF Signer", self)
        about.setMenuRole(QAction.AboutRole)
        about.triggered.connect(self.show_about)
        h.addAction(about)
        h.addSeparator()
        h.addAction("Project Website", lambda: __import__("webbrowser").open("https://github.com/SuhailShots/pdf-signer"))
        h.addAction("Report a Problem", lambda: __import__("webbrowser").open(
            "https://github.com/SuhailShots/pdf-signer/issues"))
        self._rebuild_recent()

    def toggle_fullscreen(self):
        self.showNormal() if self.isFullScreen() else self.showFullScreen()
