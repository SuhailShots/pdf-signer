"""Signing a document that an earlier signer locked: allowed, but only after an explicit warning.

Cancelling leaves everything untouched; 'Sign anyway' saves a copy where the new signature is valid and the
locking signer's shows as invalid, as the warning says.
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

TMP = tempfile.mkdtemp(prefix="locked_sign_")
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


import signing  # noqa: E402

# a second person's certificate locks the document first
key2 = rsa.generate_private_key(65537, 2048)
name2 = cx.Name([cx.NameAttribute(NameOID.COMMON_NAME, "Alice Locker")])
cert2 = (cx.CertificateBuilder().subject_name(name2).issuer_name(name2).public_key(key2.public_key()).serial_number(2)
         .not_valid_before(now).not_valid_after(now + datetime.timedelta(days=1)).sign(key2, hashes.SHA256()))
open(P("k2.pem"), "wb").write(key2.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                  serialization.NoEncryption()))
open(P("c2.pem"), "wb").write(cert2.public_bytes(serialization.Encoding.PEM))
alice = signers.SimpleSigner.load(P("k2.pem"), P("c2.pem"))
signing.sign_pdf(P("src.pdf"), P("locked.pdf"), alice, [signing.Placement(0, (50, 600, 250, 680))], "", "", "", True)
assert verify.analyse_document(P("locked.pdf")).locked_by == "Alice Locker"


def wait_for(cond, timeout=15):
    t = time.time()
    while time.time() - t < timeout:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False


def ok(n):
    print(f"  ok   {n}")


choice = {"button": "Cancel"}
shown = []


def fake_exec(self):
    shown.append((self.text(), self.informativeText()))


QMessageBox.exec = fake_exec
QMessageBox.clickedButton = lambda self: next(b for b in self.buttons() if b.text().replace("&", "") == choice["button"])
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (P("signed.pdf"), ""))

w.open_pdf(P("locked.pdf"), banner=False, confirm=False)
assert wait_for(lambda: w.page_items and w.page_items[0].rendered_zoom is not None and w.doc_info is not None
                and w.doc_info.locked)
w.add_placement(w.page_items[0], QRectF(60, 400, 220, 80))
assert wait_for(lambda: w.sign_btn.isEnabled()), "the Sign button should be usable on a locked document: " + w.sign_hint.text()
assert "invalidate" in w.sign_hint.text()
ok("a locked document can be signed: the button is enabled and the hint says what will happen")

# cancel: nothing happens
w.sign()
assert shown and "locked" in shown[0][0] and "invalid" in shown[0][1], shown
assert not os.path.exists(P("signed.pdf")), "cancelling still saved a file"
ok("the warning appears and Cancel stops the signing")

# sign anyway: saved, new signature valid, Alice's flagged
choice["button"] = "Sign anyway"
shown.clear()
w.sign()
assert shown, "no warning before signing a locked document"
assert wait_for(lambda: w.path == P("signed.pdf")), "signing did not finish"
res = {i.signer: i.checks[0][0] for i in verify.analyse(P("signed.pdf"))}
assert res.get("Test Signer") == "valid", res
assert res.get("Alice Locker") == "invalid", res
ok("Sign anyway saves the copy: your signature is valid, the locker's is flagged invalid")

print("locked-document signing test passed")
sys.stdout.flush()
os._exit(0)
