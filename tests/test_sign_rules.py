"""What adding a signature does to an earlier one.

No restriction and no lock: the earlier signature stays valid. Locked or restricted against the addition: it
shows as invalid (and a "no changes" certification can only be signed over deliberately).
"""
import datetime
import io
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import pymupdf  # noqa: E402
from cryptography import x509 as cx  # noqa: E402
from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402
from cryptography.x509.oid import NameOID  # noqa: E402
from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter  # noqa: E402
from pyhanko.sign import fields, signers  # noqa: E402
from pyhanko.sign.fields import FieldMDPAction, FieldMDPSpec, MDPPerm  # noqa: E402

import signing  # noqa: E402
import verify  # noqa: E402

T = tempfile.mkdtemp(prefix="sign_rules_")
P = lambda n: os.path.join(T, n)  # noqa: E731


def make_signer(cn):
    key = rsa.generate_private_key(65537, 2048)
    name = cx.Name([cx.NameAttribute(NameOID.COMMON_NAME, cn)])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (cx.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(now).not_valid_after(now + datetime.timedelta(days=1))
            .sign(key, hashes.SHA256()))
    open(P(cn + ".k"), "wb").write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                     serialization.NoEncryption()))
    open(P(cn + ".c"), "wb").write(cert.public_bytes(serialization.Encoding.PEM))
    return signers.SimpleSigner.load(P(cn + ".k"), P(cn + ".c"))


first, second = make_signer("First"), make_signer("Second")
doc = pymupdf.open()
doc.new_page().insert_text((72, 100), "Agreement")
doc.save(P("src.pdf"))


def sign_first(certify=None, lock=None, prepared=False):
    with open(P("src.pdf"), "rb") as f:
        w = IncrementalPdfFileWriter(io.BytesIO(f.read()))
    if prepared:
        fields.append_signature_field(w, fields.SigFieldSpec("Second", box=(100, 300, 250, 360)))
    meta = {} if certify is None else {"certify": True, "docmdp_permissions": certify}
    spec = fields.SigFieldSpec("First", box=(100, 600, 250, 660), field_mdp_spec=lock)
    out = signers.PdfSigner(signers.PdfSignatureMetadata(field_name="First", **meta), signer=first,
                            new_field_spec=spec).sign_pdf(w)
    with open(P("one.pdf"), "wb") as f:
        f.write(out.getvalue())


def sign_second(prepared, **kwargs):
    place = signing.Placement(0, (100, 300, 250, 360), "Second" if prepared else None)
    signing.sign_pdf(P("one.pdf"), P("two.pdf"), second, [place], **kwargs)
    res = {s.field_name: s.checks[0][0] for s in verify.analyse(P("two.pdf"))}
    second_name = next(n for n in res if n != "First")
    assert res[second_name] == verify.VALID, res
    return res["First"]


def check(name, expected, prepared=False, override=False, **first_kwargs):
    sign_first(prepared=prepared, **first_kwargs)
    got = sign_second(prepared, override_lock=override)
    assert got == expected, f"{name}: earlier signature is {got}, expected {expected}"
    print("ok  ", name, "->", got)


# 1. nothing restricted or locked: the earlier signature stays valid
check("no restriction, new field", verify.VALID)
check("no restriction, prepared field", verify.VALID, prepared=True)
check("only named fields locked", verify.VALID, lock=FieldMDPSpec(FieldMDPAction.INCLUDE, ["First"]))
# a certification that allows signing keeps valid when the signature goes into the field it left for it
check("form filling and signing allowed", verify.VALID, prepared=True, certify=MDPPerm.FILL_FORMS)
check("commenting allowed", verify.VALID, prepared=True, certify=MDPPerm.ANNOTATE)

# 2. restricted against the addition, or locked: the earlier signature shows as invalid
check("all fields locked", verify.INVALID, lock=FieldMDPSpec(FieldMDPAction.ALL))
check("form filling only, a field is added", verify.INVALID, certify=MDPPerm.FILL_FORMS)
check("locked by this app", verify.INVALID, override=True, certify=MDPPerm.NO_CHANGES,
      lock=FieldMDPSpec(FieldMDPAction.ALL))
check("certified: no changes", verify.INVALID, override=True, certify=MDPPerm.NO_CHANGES)

# ...and a "no changes" certification is never signed over by accident
sign_first(certify=MDPPerm.NO_CHANGES)
try:
    sign_second(False)
except Exception as ex:
    assert "forbids" in str(ex), ex
    print("ok   refused without the override")
else:
    raise AssertionError("signed over a certification without being asked to")
print("OK")
