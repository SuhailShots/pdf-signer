"""Windows CI: sign with certificates from the Windows store (CNG and legacy CryptoAPI keys).

The workflow first creates two self-signed certificates in Cert:\\CurrentUser\\My whose
subjects start with "PDF Signer CI". Each one signs a PDF through certstore/wincert and the
signature must validate as intact (identity is "unknown" because the certs are self-signed).
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import pymupdf  # noqa: E402

import certstore  # noqa: E402
import signing  # noqa: E402
import verify  # noqa: E402

ids = [i for i in certstore.list_identities() if verify.cn(i.cert.subject).startswith("PDF Signer CI")]
print("store identities:", [(verify.cn(i.cert.subject), i.provider, i.on_token) for i in certstore.list_identities()])
assert len(ids) >= 2, "expected the two CI certificates in the Windows store"

tmp = tempfile.mkdtemp()
src = os.path.join(tmp, "in.pdf")
d = pymupdf.open()
d.new_page()
d.save(src)
failed = False
for i, ident in enumerate(ids):
    out = os.path.join(tmp, f"out{i}.pdf")
    signing.sign_pdf(src, out, certstore.make_signer(ident), [signing.Placement(0, (50, 650, 310, 750))],
                     reason="CI", location="GitHub")
    info = verify.analyse(out)[0]
    print(f"{verify.cn(ident.cert.subject)} [{ident.provider}]: {info.status} | {info.checks[0]}")
    if info.checks[0][0] != verify.VALID:
        failed = True
trusted, chain, msg = certstore.evaluate_trust(ids[0].cert)
print("trust check (self-signed, expected untrusted):", trusted, msg)
sys.exit(1 if failed else 0)
