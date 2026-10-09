"""Headless test: sign with a throwaway software key through the same signing code."""
import sys, datetime
import pymupdf
from cryptography import x509 as cx
from cryptography.x509.oid import NameOID
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from pyhanko.sign import signers
from pyhanko.keys import load_cert_from_pemder
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import signing
import os, tempfile
T = tempfile.mkdtemp()
p = lambda name: os.path.join(T, name)

key = rsa.generate_private_key(65537, 2048)
name = cx.Name([cx.NameAttribute(NameOID.COMMON_NAME, "Test Signer")])
now = datetime.datetime.now(datetime.timezone.utc)
cert = (cx.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(1).not_valid_before(now).not_valid_after(now + datetime.timedelta(days=1))
        .sign(key, hashes.SHA256()))
open(p("k.pem"), "wb").write(key.private_bytes(serialization.Encoding.PEM,
    serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
open(p("c.pem"), "wb").write(cert.public_bytes(serialization.Encoding.PEM))
signer = signers.SimpleSigner.load(p("k.pem"), p("c.pem"))

d = pymupdf.open(); d.new_page(); d.new_page(); d.save(p("in.pdf"))
page = pymupdf.open(p("in.pdf"))[0]
r = pymupdf.Rect(100, 100, 300, 180)
q = (r * page.derotation_matrix) * ~page.transformation_matrix; q.normalize()
signing.sign_pdf(p("in.pdf"), p("out.pdf"), signer,
    [signing.Placement(0, (q.x0, q.y0, q.x1, q.y1)), signing.Placement(1, (50, 50, 250, 120))], "Approved", "Mumbai")
from pyhanko.pdf_utils.reader import PdfFileReader
rd = PdfFileReader(open(p("out.pdf"), "rb"))
print("sig fields:", [f[0] for f in __import__("pyhanko.sign.fields", fromlist=["x"]).enumerate_sig_fields(rd)])
print("pdf-space box:", (q.x0, q.y0, q.x1, q.y1))
