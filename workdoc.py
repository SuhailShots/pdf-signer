"""A private working copy of the open PDF, with undo/redo and incremental saves.

The original file is never touched until the user saves. Edits are applied to the working copy and
appended with PyMuPDF's incremental save, so the bytes covered by earlier digital signatures stay exactly
as they were and those signatures remain valid. Operations that rewrite the file structure (deleting or
reordering pages, ...) use a full save and therefore break earlier signatures; `structural=True` marks them.

Every file the working copy ever lives in is versioned (work_1.pdf, work_2.pdf, ...) so the background
renderer, which has the current file open, never meets a replaced or truncated file (Windows won't allow it).
"""
import os
import shutil
import tempfile

import pymupdf

MAX_UNDO = 30


class NeedsPassword(Exception):
    """The PDF is encrypted and the password is missing or wrong."""


class WorkDoc:
    def __init__(self, src_path, password=None):
        self.src = src_path
        self.password = password
        self._dir = tempfile.mkdtemp(prefix="pdfsigner_work_")
        self._n = 0
        self.path = self._new_path()
        shutil.copyfile(src_path, self.path)
        self.doc = self._open(self.path)
        self.was_encrypted = bool(pymupdf.open(src_path).needs_pass)
        self._undo, self._redo = [], []
        self.version = 0
        self.dirty = False
        self.structural_since_open = False        # a full rewrite happened: earlier signatures are gone

    # ---------- files ----------
    def _new_path(self):
        self._n += 1
        return os.path.join(self._dir, f"work_{self._n}.pdf")

    def _open(self, path):
        doc = pymupdf.open(path)
        if doc.needs_pass and not doc.authenticate(self.password or ""):
            doc.close()
            raise NeedsPassword(os.path.basename(self.src))
        return doc

    def _copy_current(self):
        p = self._new_path()
        shutil.copyfile(self.path, p)
        return p

    def _switch_to(self, path):
        old = self.path
        self.doc.close()
        self.path = path
        self.doc = self._open(path)
        try:
            os.remove(old)
        except OSError:
            pass                                   # still open in the renderer on Windows; removed at close

    # ---------- editing ----------
    def begin(self):
        """Call before changing the document: remembers the current state for undo."""
        self._undo.append(self._copy_current())
        for p in self._redo:
            self._remove(p)
        self._redo.clear()
        while len(self._undo) > MAX_UNDO:
            self._remove(self._undo.pop(0))

    def commit(self, structural=False, garbage=0):
        """Write the change to the working file. Returns the file the renderer should now use.

        garbage > 0 compacts the file (drops objects nothing refers to any more), which a redaction needs so
        the removed content is really gone and not left behind as an orphaned object."""
        if not structural and self.doc.can_save_incrementally():
            self.doc.saveIncr()
            # PyMuPDF appends the next incremental update at the position where the file ended when the
            # document was opened. Without reopening, a second edit overwrites the first update (its objects
            # vanish and the /Prev link points into the void), corrupting the file and any signatures in it.
            self.doc.close()
            self.doc = self._open(self.path)
        else:
            new = self._new_path()
            self.doc.save(new, garbage=garbage, deflate=True)
            self.structural_since_open = True
            self._switch_to(new)
        self.version += 1
        self.dirty = True
        return self.path

    def rollback(self):
        """Discard a started-but-failed edit (restores the state saved by begin())."""
        if self._undo:
            self._switch_to(self._undo.pop())
            self.version += 1

    def can_undo(self):
        return bool(self._undo)

    def can_redo(self):
        return bool(self._redo)

    def undo(self):
        if not self._undo:
            return False
        self._redo.append(self._copy_current())
        self._switch_to(self._undo.pop())
        self.version += 1
        self.dirty = True
        return True

    def redo(self):
        if not self._redo:
            return False
        self._undo.append(self._copy_current())
        self._switch_to(self._redo.pop())
        self.version += 1
        self.dirty = True
        return True

    # ---------- saving ----------
    def save_as(self, path, keep_signatures=False):
        """Write the edited document. keep_signatures=True copies the file byte for byte (incremental history
        included); otherwise it is rewritten compactly. Returns the number of bytes written."""
        if keep_signatures:
            shutil.copyfile(self.path, path)
        else:
            tmp = path + ".saving"
            self.doc.save(tmp, garbage=3, deflate=True)
            os.replace(tmp, path)
        return os.path.getsize(path)

    def has_signatures(self):
        """Does the working file contain digital signatures? Read from the file itself, so the answer never
        depends on a background validation that might not have finished yet."""
        with open(self.path, "rb") as f:
            return b"/ByteRange" in f.read()

    def mark_clean(self):
        self.dirty = False

    def close(self):
        try:
            self.doc.close()
        except Exception:
            pass
        shutil.rmtree(self._dir, ignore_errors=True)

    @staticmethod
    def _remove(p):
        try:
            os.remove(p)
        except OSError:
            pass
