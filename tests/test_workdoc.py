"""WorkDoc: undo/redo, incremental saves, and keeping earlier digital signatures valid."""
import datetime
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import pymupdf  # noqa: E402
from cryptography import x509 as cx  # noqa: E402
from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402
from cryptography.x509.oid import NameOID  # noqa: E402
from pyhanko.sign import signers  # noqa: E402

import docops  # noqa: E402
import signing  # noqa: E402
import verify  # noqa: E402
from workdoc import NeedsPassword, WorkDoc  # noqa: E402

TMP = tempfile.mkdtemp(prefix="workdoc_")
p = lambda n: os.path.join(TMP, n)  # noqa: E731

# a 3-page document and a throwaway signer
d = pymupdf.open()
for i in range(3):
    d.new_page().insert_text((72, 100), f"Page {i + 1} some text here", fontsize=18)
d.save(p("src.pdf"))

key = rsa.generate_private_key(65537, 2048)
name = cx.Name([cx.NameAttribute(NameOID.COMMON_NAME, "Test Signer")])
now = datetime.datetime.now(datetime.timezone.utc)
cert = (cx.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(1)
        .not_valid_before(now).not_valid_after(now + datetime.timedelta(days=1)).sign(key, hashes.SHA256()))
open(p("k.pem"), "wb").write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                 serialization.NoEncryption()))
open(p("c.pem"), "wb").write(cert.public_bytes(serialization.Encoding.PEM))
signer = signers.SimpleSigner.load(p("k.pem"), p("c.pem"))
signing.sign_pdf(p("src.pdf"), p("signed.pdf"), signer, [signing.Placement(0, (50, 650, 310, 750))])


def sig_ok(path):
    infos = verify.analyse(path)
    return [i.checks[0][0] for i in infos]


# 1. undo / redo basics
w = WorkDoc(p("src.pdf"))
assert not w.dirty and not w.can_undo()
w.begin()
docops.add_note(w.doc[0], (200, 300), "hello")
w.commit()
assert w.dirty and w.can_undo() and len(docops.list_annots(w.doc)) == 1
w.begin()
docops.add_markup(w.doc[0], "highlight", [pymupdf.Rect(70, 80, 150, 105)])
w.commit()
assert len(docops.list_annots(w.doc)) == 2
assert w.undo() and len(docops.list_annots(w.doc)) == 1
assert w.undo() and len(docops.list_annots(w.doc)) == 0 and not w.can_undo()
assert w.redo() and w.redo() and len(docops.list_annots(w.doc)) == 2 and not w.can_redo()
w.undo()
w.begin()                                                       # a new edit clears the redo stack
docops.add_note(w.doc[1], (100, 100), "other")
w.commit()
assert not w.can_redo()
print("ok   undo/redo")

# 2. original is untouched until saved; saving writes the edits
before = open(p("src.pdf"), "rb").read()
out = p("saved.pdf")
w.save_as(out)
assert open(p("src.pdf"), "rb").read() == before, "original file changed"
assert len(docops.list_annots(pymupdf.open(out))) == 2
print("ok   save leaves the original alone")

# 3. structural edit (delete a page) works through a full save, and undo brings the page back
w.begin()
docops.delete_pages(w.doc, [2])
path_before = w.path
w.commit(structural=True)
assert len(w.doc) == 2 and w.path != path_before and w.structural_since_open
w.undo()
assert len(w.doc) == 3
print("ok   structural edit and undo")
w.close()

# 4. signed document: annotation edits keep the signature valid
ws = WorkDoc(p("signed.pdf"))
assert sig_ok(ws.path) == ["valid"]
ws.begin()
docops.add_markup(ws.doc[0], "highlight", [pymupdf.Rect(70, 80, 150, 105)], color="#FFEE00")
docops.add_note(ws.doc[0], (300, 300), "reviewed")
ws.commit()
assert not ws.structural_since_open
orig = open(p("signed.pdf"), "rb").read()
assert open(ws.path, "rb").read()[:len(orig)] == orig, "the signed bytes were modified"
assert sig_ok(ws.path)[0] != "invalid", sig_ok(ws.path)       # seal intact; marked 'modified since signed'
saved = p("signed_edited.pdf")
ws.save_as(saved, keep_signatures=True)
assert sig_ok(saved)[0] != "invalid" and len(docops.list_annots(pymupdf.open(saved))) == 2
print("ok   annotations leave the signed bytes untouched; signature not invalidated")

# 5. a full rewrite (page deleted) breaks the signature, which the app warns about via structural_since_open
ws.begin()
docops.rotate_pages(ws.doc, [1], 90)
ws.commit(structural=True)
assert ws.structural_since_open
assert sig_ok(ws.path) == ["invalid"], "signature should not survive a full rewrite"
print("ok   structural rewrite breaks signatures (flagged)")
ws.close()

# 5b. several edits in a row: each update is appended after the previous one (none overwrites another), the
#     file stays a valid chain that other readers (pyHanko) can open, and every edit survives a reload
import io  # noqa: E402
import re  # noqa: E402
from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter  # noqa: E402

wm = WorkDoc(p("signed.pdf"))
signed_prefix = open(p("signed.pdf"), "rb").read()
base_revs = len(re.findall(rb"startxref\s+(\d+)", signed_prefix))
sizes = []
for k in range(4):
    wm.begin()
    docops.add_note(wm.doc[0], (100 + 60 * k, 300), f"note {k}")
    wm.commit()
    raw = open(wm.path, "rb").read()
    sizes.append(len(raw))
    assert raw[:len(signed_prefix)] == signed_prefix, f"edit {k}: signed bytes changed"
    starts = [int(x) for x in re.findall(rb"startxref\s+(\d+)", raw)]
    assert len(starts) == base_revs + k + 1, (k, starts)             # the signed file's revisions + one per edit
    for off in starts:
        assert raw[off:off + 4] == b"xref", f"edit {k}: startxref {off} does not point at an xref table"
    IncrementalPdfFileWriter(io.BytesIO(raw), strict=True)            # a strict reader accepts the whole chain
    assert len(docops.list_annots(pymupdf.open(wm.path))) == k + 1, "an earlier edit was lost"
assert sizes == sorted(sizes) and len(set(sizes)) == 4, sizes        # the file only ever grows
assert sig_ok(wm.path)[0] != "invalid"
# signing the edited working copy works (this failed when updates overwrote each other)
signing.sign_pdf(wm.path, p("signed_twice.pdf"), signer, [signing.Placement(1, (50, 650, 310, 750))])
assert len(docops.list_annots(pymupdf.open(p("signed_twice.pdf")))) == 4
assert len(verify.analyse(p("signed_twice.pdf"))) == 2
wm.close()
print("ok   repeated edits append cleanly and can be signed")

# 6. encrypted source
e = pymupdf.open(p("src.pdf"))
docops.save_protected(e, p("locked.pdf"), user_pw="pw1")
try:
    WorkDoc(p("locked.pdf"))
    raise AssertionError("opened without password")
except NeedsPassword:
    pass
try:
    WorkDoc(p("locked.pdf"), "wrong")
    raise AssertionError("opened with wrong password")
except NeedsPassword:
    pass
we = WorkDoc(p("locked.pdf"), "pw1")
we.begin()
docops.add_note(we.doc[0], (100, 100), "secret note")
we.commit()
we.begin()
docops.rotate_pages(we.doc, [0], 90)
we.commit(structural=True)                                      # full save keeps the encryption and the password works
assert len(docops.list_annots(we.doc)) == 1 and we.doc[0].rotation == 90
we.close()
print("ok   encrypted documents")
print("workdoc tests passed")
