"""docextra.py: compare, certificate encryption, Office export, accessibility and preflight."""
import datetime
import os
import sys
import tempfile
import traceback

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import pymupdf  # noqa: E402

import docextra  # noqa: E402

TMP = tempfile.mkdtemp(prefix="docextra_")
p = lambda n: os.path.join(TMP, n)  # noqa: E731
TESTS = []


def test(fn):
    TESTS.append(fn)
    return fn


def make(path, lines_per_page, scan=False):
    d = pymupdf.open()
    for lines in lines_per_page:
        pg = d.new_page()
        for i, t in enumerate(lines):
            pg.insert_text((72, 100 + 20 * i), t, fontsize=24 if i == 0 else 11)
    d.save(path)
    d.close()
    return path


A = make(p("a.pdf"), [["Contract", "The seller delivers ten units", "Payment within 30 days"], ["Page two stays"]])
B = make(p("b.pdf"), [["Contract", "The seller delivers twelve units", "Payment within 30 days"],
                      ["Page two stays", "A brand new clause"], ["Added page"]])


@test
def compare():
    a, b = pymupdf.open(A), pymupdf.open(B)
    r = docextra.compare_documents(a, b)
    assert not r.identical and r.pages_old == 2 and r.pages_new == 3
    d0 = next(d for d in r.diffs if d.page == 0)
    assert d0.added == ["twelve"] and d0.removed == ["ten"], (d0.added, d0.removed)
    assert any("clause" in d.added for d in r.diffs if d.page == 1)
    assert any(d.page == 2 and "Added" in d.added for d in r.diffs)
    assert docextra.compare_documents(a, pymupdf.open(A)).identical
    n = docextra.mark_changes(b, r)
    assert n == len(sum((d.added_rects for d in r.diffs), [])) and n >= 5
    assert sum(1 for pg in b for _ in (pg.annots() or [])) == n


@test
def certificate_encryption():
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Recipient")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=30))
            .add_extension(x509.KeyUsage(True, False, True, False, False, False, False, False, False), True)
            .sign(key, hashes.SHA256()))
    open(p("r.pem"), "wb").write(cert.public_bytes(serialization.Encoding.PEM))
    open(p("r.cer"), "wb").write(cert.public_bytes(serialization.Encoding.DER))
    open(p("r.key"), "wb").write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                    serialization.NoEncryption()))
    for cf in ("r.pem", "r.cer"):                                      # both certificate file formats
        assert docextra.encrypt_for_certificates(A, p("enc.pdf"), [p(cf)]) == 1
        raw = open(p("enc.pdf"), "rb").read()
        assert b"/Encrypt" in raw and b"ten units" not in raw
        try:                                           # PyMuPDF cannot open certificate-encrypted files at all
            assert pymupdf.open(p("enc.pdf")).needs_pass
        except pymupdf.FileDataError:
            pass
        from pyhanko.pdf_utils.crypt import SimpleEnvelopeKeyDecrypter
        from pyhanko.pdf_utils.reader import PdfFileReader
        with open(p("enc.pdf"), "rb") as f:
            rd = PdfFileReader(f)
            rd.decrypt_pubkey(SimpleEnvelopeKeyDecrypter.load(p("r.key"), p("r.pem")))
            page = rd.root["/Pages"]["/Kids"][0].get_object()
            assert page is not None
    try:
        docextra.load_certificates([A])
        raise AssertionError("a PDF was accepted as a certificate")
    except AssertionError:
        raise
    except Exception:
        pass


@test
def office_export():
    d = pymupdf.open(A)
    docextra.export_docx(d, p("o.docx"))
    from docx import Document
    txt = "\n".join(x.text for x in Document(p("o.docx")).paragraphs)
    assert "Contract" in txt and "ten units" in txt
    t = pymupdf.open()
    pg = t.new_page()
    for r, row in enumerate([("Item", "Qty"), ("Pen", "3"), ("Ink", "5")]):
        for c, val in enumerate(row):
            pg.insert_text((72 + c * 150, 100 + r * 30), val, fontsize=12)
            pg.draw_rect(pymupdf.Rect(60 + c * 150, 82 + r * 30, 200 + c * 150, 112 + r * 30))
    docextra.export_xlsx(t, p("o.xlsx"))
    from openpyxl import load_workbook
    wb = load_workbook(p("o.xlsx"))
    assert wb.sheetnames and any(c.value for ws in wb for row in ws.iter_rows() for c in row)
    docextra.export_xlsx(d, p("o2.xlsx"))
    assert "Text" in load_workbook(p("o2.xlsx")).sheetnames
    docextra.export_pptx(d, p("o.pptx"))
    from pptx import Presentation
    prs = Presentation(p("o.pptx"))
    assert len(prs.slides) == 2 and "Contract" in prs.slides[0].notes_slide.notes_text_frame.text


@test
def office_import_message():
    if docextra.find_office():
        return
    try:
        docextra.office_to_pdf(p("o.docx"), p("o.pdf"))
        raise AssertionError("conversion without LibreOffice")
    except RuntimeError as ex:
        assert "LibreOffice" in str(ex)


@test
def accessibility():
    d = pymupdf.open(A)
    res = {t: s for s, t, _, _ in docextra.check_accessibility(d)}
    assert res["Document title"] == "fail" and res["Document language"] == "fail" and res["Tagged PDF"] == "fail"
    assert res["Real text"] == "ok"
    n = docextra.fix_accessibility(d, title="Contract", lang="en-GB")
    assert n == 3
    res = {t: s for s, t, _, _ in docextra.check_accessibility(d)}
    assert res["Document title"] == res["Document language"] == res["Title shown in the window bar"] == "ok"
    assert docextra.fix_accessibility(d) == 0
    d.save(p("fixed.pdf"))
    d2 = pymupdf.open(p("fixed.pdf"))
    assert d2.metadata["title"] == "Contract" and "en-GB" in d2.xref_get_key(d2.pdf_catalog(), "Lang")[1]
    scan = pymupdf.open()
    scan.new_page()
    assert {t: s for s, t, _, _ in docextra.check_accessibility(scan)}["Real text"] == "fail"


@test
def preflight():
    d = pymupdf.open(A)
    res = {t: s for s, t, _ in docextra.preflight(d, A)}
    assert res["Fonts"] == "ok" and res["Page size"] == "ok" and res["Encryption"] == "ok"
    d.new_page(width=300, height=300)
    assert {t: s for s, t, _ in docextra.preflight(d)}["Page size"] == "warn"
    pg = d[0]
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 40), False)
    pix.clear_with(200)
    pg.insert_image(pymupdf.Rect(50, 300, 450, 700), pixmap=pix)         # 40 px over 400 pt = 7 dpi
    assert {t: s for s, t, _ in docextra.preflight(d)}["Image resolution"] == "warn"
    pg.add_text_annot((10, 10), "note")
    assert {t: s for s, t, _ in docextra.preflight(d)}["Comments and fields"] == "warn"


failed = 0
for t in TESTS:
    try:
        t()
        print("  ok  ", t.__name__)
    except Exception:
        failed += 1
        print("  FAIL", t.__name__)
        traceback.print_exc()
print(f"\n{len(TESTS) - failed}/{len(TESTS)} passed")
sys.exit(1 if failed else 0)
