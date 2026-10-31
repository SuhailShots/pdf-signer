"""Edit a document in the window, then sign it: the edits must be in the signed file and the signature valid.

Also: comments added to an already signed document keep the signature's seal intact, while a change that
rewrites the file (deleting a page) warns first and then breaks it, as promised in the confirmation text.
"""
import datetime
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import pymupdf  # noqa: E402
from cryptography import x509 as cx  # noqa: E402
from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402
from cryptography.x509.oid import NameOID  # noqa: E402
from PySide6.QtCore import QRectF  # noqa: E402
from PySide6.QtWidgets import QFileDialog, QMessageBox  # noqa: E402
from pyhanko.sign import signers  # noqa: E402

import app as appmod  # noqa: E402
import certstore  # noqa: E402
import docops  # noqa: E402
import verify  # noqa: E402

TMP = tempfile.mkdtemp(prefix="edit_sign_")
P = lambda n: os.path.join(TMP, n)  # noqa: E731

d = pymupdf.open()
for i in range(3):
    pg = d.new_page()
    pg.insert_text((72, 100), f"Agreement page {i + 1}", fontsize=20)
    pg.insert_text((72, 140), "The supplier shall deliver within thirty days.", fontsize=12)
d.save(P("src.pdf"))

key = rsa.generate_private_key(65537, 2048)
name = cx.Name([cx.NameAttribute(NameOID.COMMON_NAME, "Test Signer")])
now = datetime.datetime.now(datetime.timezone.utc)
cert = (cx.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(1)
        .not_valid_before(now).not_valid_after(now + datetime.timedelta(days=1)).sign(key, hashes.SHA256()))
open(P("k.pem"), "wb").write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                 serialization.NoEncryption()))
open(P("c.pem"), "wb").write(cert.public_bytes(serialization.Encoding.PEM))
signer = signers.SimpleSigner.load(P("k.pem"), P("c.pem"))


class FakeIdentity:
    pass


FakeIdentity.cert = signer.signing_cert
FakeIdentity.token_label = "Test"
certstore.make_signer = lambda ident: signer

app = appmod.SignerApp([])
app.setOrganizationName("PDFSigner-test")
app.setApplicationName("PDF Signer sign test")
app.setStyle("Fusion")
w = appmod.MainWindow()
w.resize(1300, 860)
w.show()
w._bridge.identities.disconnect()
w.identities = [FakeIdentity()]
w.combo.clear()
w.combo.addItem("Test Signer")
asked = []
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
QMessageBox.warning = staticmethod(lambda *a, **k: (asked.append(a[2] if len(a) > 2 else ""), QMessageBox.Yes)[1])
QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)
QMessageBox.critical = staticmethod(lambda *a, **k: (_ for _ in ()).throw(AssertionError(f"error dialog: {a[1:]}")))


def wait_for(cond, timeout=15):
    t = time.time()
    while time.time() - t < timeout:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False


def status(path):
    return [i.checks[0][0] for i in verify.analyse(path)]


def ok(n):
    print(f"  ok   {n}")


# 1. edit, then sign: the signed copy contains the edits
w.open_pdf(P("src.pdf"))
assert wait_for(lambda: w.page_items and w.page_items[0].rendered_zoom is not None)
t = w.text_for(0)
i = next(k for k, x in enumerate(t.words) if x[1] == "deliver")
w.selection.set((0, i, 0), (0, i + 3, len(t.words[i + 3][1])))
w.markup_selection("highlight")
w.edit("note", lambda doc: docops.add_note(doc[0], (400, 300), "agreed on call"), pages=[0])
assert w.work.dirty and len(docops.list_annots(w.doc)) == 2
w.add_placement(w.page_items[0], QRectF(60, 400, 220, 80))
w.reason.setText("Approved")
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (P("signed.pdf"), ""))
assert wait_for(lambda: w.sign_btn.isEnabled()), w.sign_hint.text()
w.sign()
assert wait_for(lambda: w.path == P("signed.pdf")), "signing did not finish"
signed = pymupdf.open(P("signed.pdf"))
assert len(docops.list_annots(signed)) == 2, "the edits are missing from the signed copy"
assert status(P("signed.pdf")) == ["valid"], status(P("signed.pdf"))
assert os.path.exists(P("src.pdf")) and len(docops.list_annots(pymupdf.open(P("src.pdf")))) == 0
assert not w.work.dirty
ok("edits are in the signed file and the signature is valid; the original is untouched")

# 2. a comment added to the signed document: appended, signed bytes untouched, seal intact
signed_bytes = open(P("signed.pdf"), "rb").read()
t = w.text_for(1)
i = next(k for k, x in enumerate(t.words) if x[1] == "supplier")
w.selection.set((1, i, 0), (1, i, len(t.words[i][1])))
w.markup_selection("underline")
assert wait_for(lambda: len(docops.list_annots(w.doc)) == 3)
assert not w.work.structural_since_open
assert open(w.work.path, "rb").read()[:len(signed_bytes)] == signed_bytes, "the signed bytes were modified"
assert status(w.work.path)[0] != "invalid", status(w.work.path)
assert not asked, "adding a comment should not warn about signatures"
w.save()
assert status(P("signed.pdf"))[0] != "invalid" and len(docops.list_annots(pymupdf.open(P("signed.pdf")))) == 3
ok("a comment on a signed document leaves the signature's seal intact")

# 3. a change that rewrites the file warns first, then breaks the signature
w.thumbs.clearSelection()
w.thumbs.item(2).setSelected(True)
w.delete_pages_action()
assert asked and "signature" in asked[-1].lower(), asked
assert w.work.structural_since_open and len(w.doc) == 2
assert status(w.work.path) == ["invalid"], status(w.work.path)
w.undo()
assert len(w.doc) == 3
ok("deleting a page warns about the signature first")

w._discard_work()
print("edit-then-sign test passed")
sys.stdout.flush()
os._exit(0)
