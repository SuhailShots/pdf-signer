"""A signature made by another app on a "fast web view" (linearized) PDF must stay valid after we add ours.

Acrobat saves such a file with the first-page cross-reference table at the top and the main table near the
end, so the file's last `startxref` points to the *top* table. The signature object lives in the main table.
The signature covers the whole file, and nothing earlier is touched when we append our own signature, but
the checker used to lose track of which version was signed and reported the earlier signature as invalid
("Changes were made to the document that this signature does not allow") although that signature sets no limits.

The test builds a small file with that same layout by hand, signs it the way Acrobat does (whole file, no
incremental update), signs it again with signing.sign_pdf, and checks the first signature is not invalid.
"""
import asyncio
import datetime
import io
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from cryptography import x509 as cx  # noqa: E402
from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402
from cryptography.x509.oid import NameOID  # noqa: E402
from pyhanko.sign import signers  # noqa: E402

import signing  # noqa: E402
import verify  # noqa: E402

T = tempfile.mkdtemp(prefix="linearized_sign_")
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


CONTENTS_HEX = 8192


def build_signed_linearized(signer):
    """First-page table at the top (objects 1-4), main table at the end (objects 5-7, the signature among them),
    final startxref pointing at the top table, and the signature covering the entire file."""
    out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    off = {}

    def add(num, body):
        off[num] = len(out)
        out.extend(f"{num} 0 obj\n".encode() + body + b"\nendobj\n")

    # first-page part: written first, but its table is filled in once we know where the main table starts
    first_table_at = len(out)
    first_table_len = len(b"xref\n0 1\n0000000000 65535 f \n1 4\n" + b"0000000000 00000 n \n" * 4) \
        + len(b"trailer\n<< /Size 8 /Root 1 0 R /Prev 0000000000 >>\nstartxref\n0\n%%EOF\n")
    out.extend(b"\0" * first_table_len)
    add(1, b"<< /Type /Catalog /Pages 2 0 R /AcroForm 5 0 R >>")
    add(2, b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>")
    add(3, b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Annots [6 0 R] >>")
    add(4, b"<< /Length 0 >>\nstream\n\nendstream")
    add(5, b"<< /Fields [6 0 R] /SigFlags 3 >>")
    add(6, b"<< /Type /Annot /Subtype /Widget /FT /Sig /T (Signature2) /F 132 /Rect [100 700 200 740] "
           b"/P 3 0 R /V 7 0 R >>")
    off[7] = len(out)
    head = (b"7 0 obj\n<< /Type /Sig /Filter /Adobe.PPKLite /SubFilter /adbe.pkcs7.detached /Name (First Signer) "
            b"/M (D:20261216124839+05'30') /ByteRange [")
    out.extend(head)
    byte_range_at = len(out)
    out.extend(b"0000000000 0000000000 0000000000 0000000000] /Contents <")
    c_start = len(out) - 1
    out.extend(b"0" * CONTENTS_HEX + b"> >>\nendobj\n")
    c_end = c_start + CONTENTS_HEX + 2

    main_at = len(out)
    out.extend(b"xref\n5 3\n" + b"".join(f"{off[n]:010d} 00000 n \n".encode() for n in (5, 6, 7)) +
               f"trailer\n<< /Size 8 /Root 1 0 R >>\nstartxref\n{main_at}\n%%EOF\n".encode())
    # now the top table
    top = (b"xref\n0 1\n0000000000 65535 f \n1 4\n" + b"".join(f"{off[n]:010d} 00000 n \n".encode() for n in range(1, 5)) +
           f"trailer\n<< /Size 8 /Root 1 0 R /Prev {main_at:010d} >>\nstartxref\n0\n%%EOF\n".encode())
    assert len(top) == first_table_len, (len(top), first_table_len)
    out[first_table_at:first_table_at + len(top)] = top
    # file ends with startxref → top table (this is what Acrobat does)
    out.extend(f"startxref\n{first_table_at}\n%%EOF\n".encode())

    total = len(out)
    br = [0, c_start, c_end, total - c_end]
    numbers = " ".join(f"{v:010d}" for v in br).encode()          # same width as the placeholder
    out[byte_range_at:byte_range_at + len(numbers)] = numbers
    data = bytes(out[:c_start]) + bytes(out[c_end:])
    cms = asyncio.run(signer.async_sign_general_data(io.BytesIO(data), "sha256", detached=True)).dump()
    hexed = cms.hex().upper().encode()
    assert len(hexed) <= CONTENTS_HEX
    out[c_start + 1:c_start + 1 + len(hexed)] = hexed
    return bytes(out)


first = make_signer("First Signer")
second = make_signer("Second Signer")
open(P("acrobat_like.pdf"), "wb").write(build_signed_linearized(first))

before = verify.analyse(P("acrobat_like.pdf"))
assert len(before) == 1, before
assert before[0].checks[0][0] == verify.VALID, before[0].checks[0]
assert before[0].permission is None            # the first signer set no restrictions

signing.sign_pdf(P("acrobat_like.pdf"), P("both.pdf"), second,
                 [signing.Placement(0, (100, 600, 250, 660))], reason="Approved")

after = verify.analyse(P("both.pdf"))
by_name = {a.field_name: a for a in after}
print({n: (a.status, a.checks[0]) for n, a in by_name.items()})
assert len(after) == 2
old = by_name["Signature2"]
assert old.checks[0][0] != verify.INVALID, f"earlier signature wrongly reported invalid: {old.checks[0]}"
assert old.checks[0][0] == verify.VALID, old.checks[0]
assert verify.damaged_by_signing(before, P("both.pdf")) == []
assert all(a.permission is None for a in after)

# a real change to the signed bytes must still be caught
raw = bytearray(open(P("both.pdf"), "rb").read())
i = raw.index(b"/Rect [100 700 200 740]")
raw[i + 7:i + 10] = b"101"
open(P("tampered.pdf"), "wb").write(bytes(raw))
bad = {a.field_name: a for a in verify.analyse(P("tampered.pdf"))}
assert bad["Signature2"].checks[0][0] == verify.INVALID, bad["Signature2"].checks[0]
print("OK")
