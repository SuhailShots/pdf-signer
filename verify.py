"""Validate the digital signatures in a PDF and describe the result in plain words.

Three questions, as in Acrobat's signature panel:
  1. Integrity — has the document changed since it was signed?
  2. Identity  — does the signer's certificate chain to a root trusted on this computer?
  3. Time      — where does the signing time come from?
"""
import logging
from dataclasses import dataclass, field
from datetime import datetime
from io import BytesIO

import pymupdf
from pyhanko.pdf_utils.reader import PdfFileReader
from pyhanko.pdf_utils.reader import process_data_at_eof
from pyhanko.sign.diff_analysis import DEFAULT_DIFF_POLICY, DiffResult, ModificationLevel
from pyhanko.sign.fields import MDPPerm, enumerate_sig_fields
from pyhanko.sign.validation import validate_pdf_signature
from pyhanko.sign.validation.settings import KeyUsageConstraints
from pyhanko.sign.validation.status import SignatureCoverageLevel
from pyhanko_certvalidator import ValidationContext

import certstore

VALID, UNKNOWN, INVALID = "valid", "unknown", "invalid"
# pyHanko logs a full traceback for every untrusted certificate; the result object has what we need.
for _name in ("pyhanko", "pyhanko_certvalidator"):
    logging.getLogger(_name).setLevel(logging.CRITICAL)
PERMITTED_CHANGES = {ModificationLevel.NONE, ModificationLevel.LTA_UPDATES,
                     ModificationLevel.FORM_FILLING, ModificationLevel.ANNOTATIONS}
KEY_USAGE = KeyUsageConstraints(key_usage={"digital_signature", "non_repudiation"}, match_all_key_usages=False)


def cn(name):
    n = name.native
    return n.get("common_name") or n.get("organization_name") or name.human_friendly


@dataclass
class SigInfo:
    index: int
    field_name: str
    signer: str = ""
    cert: object = None
    chain: list = field(default_factory=list)       # signer → … → root
    status: str = UNKNOWN
    headline: str = ""
    checks: list = field(default_factory=list)      # (VALID|UNKNOWN|INVALID, text)
    props: list = field(default_factory=list)       # (label, value)
    page: int | None = None                         # 0-based, None for invisible signatures
    rect: object = None                             # pymupdf.Rect in unrotated page space
    signed_length: int = 0                          # bytes covered = the signed version
    signing_time: datetime | None = None
    trusted: bool = False
    permission: object = None                       # MDPPerm set by this signature, if any


@dataclass
class EmptyField:
    """A signature field placed in the PDF for someone to sign later."""
    name: str
    page: int
    rect: object                                    # pymupdf.Rect in unrotated page space


@dataclass
class DocInfo:
    signatures: list = field(default_factory=list)  # [SigInfo]
    empty_fields: list = field(default_factory=list)  # [EmptyField]
    locked_by: str | None = None                    # signer who locked the document (no changes allowed)

    @property
    def locked(self):
        return self.locked_by is not None


PERMISSION_TEXT = {
    MDPPerm.NO_CHANGES: "Document locked — no further changes or signatures allowed",
    MDPPerm.FILL_FORMS: "Form filling and signing allowed",
    MDPPerm.ANNOTATE: "Form filling, signing and commenting allowed",
}


def _widgets(data):
    """field name → (page index, rect) for signature widgets that are visible on a page."""
    out = {}
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
        for page in doc:
            for w in page.widgets() or []:
                if w.field_type == pymupdf.PDF_WIDGET_TYPE_SIGNATURE and not w.rect.is_empty:
                    out.setdefault(w.field_name, (page.number, pymupdf.Rect(w.rect)))
        doc.close()
    except Exception:
        pass
    return out


def _fmt(dt):
    return dt.astimezone().strftime("%d %b %Y, %H:%M:%S %Z") if dt else "—"


def analyse(path):
    return analyse_document(path).signatures


def analyse_document(path):
    """Signatures, empty signature fields and lock state of a PDF."""
    with open(path, "rb") as f:
        data = f.read()
    if b"/Sig" not in data:            # no signature fields at all: skip the full parse
        return DocInfo()
    reader = PdfFileReader(BytesIO(data), strict=False)
    widgets = _widgets(data)
    empty = []
    try:
        for name, _, _ in enumerate_sig_fields(reader, filled_status=False):
            if name in widgets:
                empty.append(EmptyField(name, *widgets[name]))
    except Exception:
        pass
    sigs = reader.embedded_signatures
    revisions = reader.xrefs.total_revisions
    infos = [_analyse_one(i, emb, revisions, widgets) for i, emb in enumerate(sigs)]
    locked_by = next((i.signer for i in infos if i.permission == MDPPerm.NO_CHANGES), None)
    return DocInfo(infos, empty, locked_by)


def _analyse_one(i, emb, total, widgets):
    info = SigInfo(index=i, field_name=emb.field_name or f"Signature {i + 1}")
    if info.field_name in widgets:
        info.page, info.rect = widgets[info.field_name]
    try:
        cert = emb.signer_cert
    except Exception as ex:
        info.status, info.headline = INVALID, "The signature is damaged and can't be read."
        info.checks = [(INVALID, f"Signature data could not be read: {ex}")]
        return info
    info.cert, info.signer = cert, cn(cert.subject)
    when = emb.self_reported_timestamp
    others = list(emb.other_embedded_certs)

    trusted, chain, trust_msg = certstore.evaluate_trust(cert, others, when)
    info.chain = chain
    vc = ValidationContext(trust_roots=[chain[-1]] if trusted else [], other_certs=chain + others,
                           allow_fetching=False, revocation_mode="soft-fail", best_signature_time=when)
    try:
        st = validate_pdf_signature(emb, vc, key_usage_settings=KEY_USAGE)
    except Exception as ex:
        info.status, info.headline = INVALID, "The signature could not be validated."
        info.checks = [(INVALID, str(ex))]
        return info

    ts = st.timestamp_validity
    info.signing_time = ts.timestamp if ts is not None else (st.signer_reported_dt or when)
    try:
        br = emb.sig_object["/ByteRange"]
        info.signed_length = int(br[2]) + int(br[3])
    except Exception:
        pass

    # 1 — integrity
    crypto_ok = st.intact and st.valid
    level = st.modification_level
    coverage = st.coverage
    docmdp_ok = st.docmdp_ok
    if crypto_ok and coverage == SignatureCoverageLevel.CONTIGUOUS_BLOCK_FROM_START:
        # The signed bytes are intact but pyHanko could not tell which saved version they are (typical for
        # "fast web view" files saved by Acrobat). Work it out ourselves before judging what changed.
        found = _review_signed_version(emb)
        if found is not None:
            coverage, level = SignatureCoverageLevel.ENTIRE_REVISION, found
            docmdp_ok = not (level == ModificationLevel.OTHER or
                             (emb.docmdp_level is not None and level.value > emb.docmdp_level.value))
    if not crypto_ok:
        integrity = (INVALID, "The document has been altered or corrupted since this signature was applied.")
    elif coverage == SignatureCoverageLevel.ENTIRE_FILE:
        integrity = (VALID, "The document has not been modified since this signature was applied.")
    elif coverage == SignatureCoverageLevel.ENTIRE_REVISION and docmdp_ok is not False \
            and level in PERMITTED_CHANGES:
        integrity = (VALID, "The document has been changed since it was signed, but only in permitted ways "
                            "(for example, more signatures or form filling).")
    elif coverage == SignatureCoverageLevel.ENTIRE_REVISION and docmdp_ok is not False:
        integrity = (UNKNOWN, "The document was changed after signing in ways that may not be permitted. "
                              "Compare it with the signed version.")
    elif coverage in (SignatureCoverageLevel.ENTIRE_REVISION, SignatureCoverageLevel.CONTIGUOUS_BLOCK_FROM_START) \
            and not _restricts_changes(emb):
        # The signed bytes are untouched (crypto_ok) and this signature sets no limits on later changes, but
        # the analyser can't classify what was added (e.g. comments written by another editor). Without a
        # restriction there is nothing to violate, so this is "can't tell", never "invalid".
        integrity = (UNKNOWN, "The document has been modified since it was signed. The signature itself is intact "
                              "and it doesn't restrict changes; open the signed version to compare.")
    else:
        integrity = (INVALID, "Changes were made to the document that this signature does not allow.")

    # 2 — identity
    info.trusted = trusted and st.trusted
    if info.trusted:
        identity = (VALID, f"The signer's identity is valid. The certificate chains to the trusted root "
                           f"“{cn(chain[-1].subject)}”.")
    elif st.revoked:
        identity = (INVALID, "The signer's certificate has been revoked.")
    else:
        reason = trust_msg or f"the certificate is not trusted on {certstore.TRUST_PLACE}"
        if trusted and not st.trusted:
            reason = "the certificate is not intended for document signing"
        identity = (UNKNOWN, f"The signer's identity is unknown: {reason.rstrip('.')}. "
                             + certstore.TRUST_HINT)

    # 3 — time
    if ts is not None:
        tsa = cn(ts.signing_cert.subject) if ts.signing_cert else "a timestamp authority"
        time_check = (VALID if ts.intact and ts.valid else INVALID,
                      f"The signature includes an embedded timestamp from {tsa}.")
    else:
        time_check = (UNKNOWN, "The signing time is taken from the clock on the signer's computer.")

    expiry = None
    if info.signing_time and cert.not_valid_after < datetime.now(cert.not_valid_after.tzinfo) \
            and cert.not_valid_after > info.signing_time:
        expiry = (VALID, f"The certificate has since expired ({_fmt(cert.not_valid_after)}), "
                         "but it was valid when the document was signed.")

    info.checks = [integrity, identity, time_check] + ([expiry] if expiry else []) + \
                  [(UNKNOWN, "Revocation status was not checked (offline validation).")]

    if integrity[0] == INVALID or identity[0] == INVALID:
        info.status, info.headline = INVALID, "Signature is INVALID."
    elif integrity[0] == VALID and identity[0] == VALID:
        info.status, info.headline = VALID, "Signature is VALID."
    else:
        info.status, info.headline = UNKNOWN, "Signature validity is UNKNOWN."

    so = emb.sig_object
    def s(key):
        v = so.get(key)
        return str(v) if v is not None else ""
    sub = s("/SubFilter").lstrip("/")
    try:
        info.permission = emb.docmdp_level
    except Exception:
        pass
    info.props = [
        ("Signed by", info.signer),
        ("Signing time", _fmt(info.signing_time)),
        ("Reason", s("/Reason") or "—"),
        ("Location", s("/Location") or "—"),
        ("Contact", s("/ContactInfo") or "—"),
        ("Issued by", cn(cert.issuer)),
        ("Field", f"{info.field_name}" + (f" (page {info.page + 1})" if info.page is not None else " (invisible)")),
        ("Revision", f"{emb.signed_revision + 1} of {total}"),
        ("Hash algorithm", (st.md_algorithm or "").upper()),
        ("Permissions", PERMISSION_TEXT.get(info.permission, "No restrictions set by this signature")),
        ("Signature type", {"ETSI.CAdES.detached": "PAdES (CAdES detached)",
                            "adbe.pkcs7.detached": "PKCS#7 detached",
                            "adbe.pkcs7.sha1": "PKCS#7 SHA-1"}.get(sub, sub or "—")),
    ]
    return info


def _review_signed_version(emb):
    """What changed since the version this signature covers, when pyHanko couldn't pair the signed bytes with a
    saved version. Returns a ModificationLevel, or None when the signed bytes aren't a clean saved version.

    Acrobat's "fast web view" files keep the first-page cross-reference table at the top and the main one near
    the end, so the last `startxref` points at the top table, which pyHanko lists *after* the main one. A
    signature stored in the main table is then matched with the wrong version. We find the version whose
    cross-reference table ends the signed bytes and compare that one with the current file.
    """
    try:
        reader, xrefs = emb.reader, emb.reader.xrefs
        br = emb.byte_range
        if len(br) != 4 or br[0] != 0 or br[2] != br[1] + len(emb.pkcs7_content) * 2 + 2:
            return None
        signed_len = br[2] + br[3]
        reader.stream.seek(signed_len)
        startxref = process_data_at_eof(reader.stream)       # the signed bytes must end with their own EOF marker
        total = xrefs.total_revisions
        match = [r for r in range(total) if xrefs.get_startxref_for_revision(r) == startxref]
        if len(match) != 1:
            return None
        rev = match[0]
        if rev < emb.signed_revision:
            return None
        if any(xrefs.get_xref_container_info(r).end_location > signed_len for r in range(rev + 1)):
            return None                  # that version's tables aren't fully inside the signed bytes
        if any(xrefs.get_xref_container_info(r).start_location < signed_len for r in range(rev + 1, total)):
            return None                  # something after it starts inside the signed bytes
        result = DEFAULT_DIFF_POLICY.review_file(reader, rev, field_mdp_spec=emb.fieldmdp, doc_mdp=emb.docmdp_level)
        return result.modification_level if isinstance(result, DiffResult) else ModificationLevel.OTHER
    except Exception:
        return None


def _restricts_changes(emb):
    """Does the signer's signature forbid later changes (certification level, or a lock)?"""
    try:
        if emb.docmdp_level is not None:
            return True
        if emb.fieldmdp is not None:
            return True
        return "/Lock" in emb.sig_field
    except Exception:
        return True                         # when unsure, be strict


def summary(infos):
    """(kind, text) for the document banner."""
    n = len(infos)
    bad = [i for i in infos if i.status == INVALID]
    unk = [i for i in infos if i.status == UNKNOWN]
    who = ", ".join(dict.fromkeys(i.signer for i in infos if i.signer))
    plural = "s" if n > 1 else ""
    if bad:
        return "error", f"<b>At least one signature is invalid.</b> {n} signature{plural} — signed by {who}."
    if unk:
        return "warn", (f"<b>{'At least one signature has' if n > 1 else 'The signature has'} problems: "
                        f"the signer's identity is unknown.</b> Signed by {who}.")
    return "success", f"<b>Signed and all signatures are valid.</b> Signed by {who}."


def damaged_by_signing(before, after_path):
    """Signers whose signature was intact before but is broken in the newly signed file."""
    after = analyse(after_path)
    broken = []
    for old in before:
        if not old.checks or old.checks[0][0] != VALID:
            continue                       # already had integrity problems: not caused by us
        new = next((a for a in after if a.field_name == old.field_name), None)
        if new is None or not new.checks or new.checks[0][0] == INVALID:
            broken.append(old.signer or old.field_name)
    return broken
