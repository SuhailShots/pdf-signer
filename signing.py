"""Apply one visible digital signature per placement, as chained incremental updates.

Every signature is appended as an incremental update: the bytes covered by earlier
signatures are never touched, so those signatures stay valid.
"""
import os
from dataclasses import dataclass
from io import BytesIO

from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
from pyhanko.sign import fields, signers
from pyhanko.sign.fields import FieldMDPAction, FieldMDPSpec, MDPPerm

import stamp


@dataclass
class Placement:
    page: int                    # 0-based
    box: tuple                   # (x1, y1, x2, y2) in PDF user space (origin bottom-left)
    field_name: str | None = None   # set to sign an empty signature field already in the PDF


def _lock_spec(name, page=0, box=None):
    """Lock the whole document once this signature is applied (Acrobat's "Lock document after signing")."""
    return fields.SigFieldSpec(sig_field_name=name, on_page=page, box=box,
                               field_mdp_spec=FieldMDPSpec(FieldMDPAction.ALL),
                               doc_mdp_update_value=MDPPerm.NO_CHANGES)


class _SignOverLock(signers.PdfSigner):
    """Signs a document certified as "no changes allowed", which pyHanko otherwise refuses to do.

    The earlier signature then reads as invalid. Only used after the user has agreed to that.
    """

    def _enforce_certification_constraints(self, reader):
        pass


def sign_pdf(src_path, dst_path, signer, placements, reason="", location="", contact="", lock=False, appearance=None,
             override_lock=False):
    """Sign every placement in order. With lock=True the last signature locks the document.

    override_lock=True also signs a document an earlier signer locked, invalidating their signature."""
    if not placements:
        raise ValueError("No signature placements selected.")
    placements = list(placements)
    if lock:
        # The locking signature must come last. Prefer a new field: adding /Lock to a field
        # that is already in the PDF would change it and break earlier signatures.
        target = next((p for p in reversed(placements) if not p.field_name), placements[-1])
        placements.remove(target)
        placements.append(target)
    with open(src_path, "rb") as f:
        current = BytesIO(f.read())
    for i, p in enumerate(placements):
        lock_this = lock and i == len(placements) - 1
        w = IncrementalPdfFileWriter(current, strict=False)
        if p.field_name:
            field_name, new_field = p.field_name, None
            if lock_this:
                for _, _, ref in fields.enumerate_sig_fields(w, filled_status=False, with_name=field_name):
                    ref.get_object()["/Lock"] = _lock_spec(field_name).format_lock_dictionary()
                    w.mark_update(ref)
        else:
            # Field names already in the PDF (filled or empty) may be anything, e.g. only
            # "Signature2" from another app, so pick the first name that isn't taken.
            taken = {name for name, _, _ in fields.enumerate_sig_fields(w, filled_status=None)}
            n = 1
            while f"Signature{n}" in taken:
                n += 1
            field_name = f"Signature{n}"
            new_field = (_lock_spec(field_name, p.page, p.box) if lock_this else
                         fields.SigFieldSpec(sig_field_name=field_name, on_page=p.page, box=p.box))
        meta = signers.PdfSignatureMetadata(
            field_name=field_name,
            reason=reason or None, location=location or None,
            contact_info=contact or None,
        )
        style, tmp = stamp.style_for(p.box, signer.signing_cert, reason=reason, location=location,
                                     contact=contact, profile=appearance)
        try:
            signer_class = _SignOverLock if override_lock else signers.PdfSigner
            pdf_signer = signer_class(meta, signer=signer, stamp_style=style, new_field_spec=new_field)
            current = pdf_signer.sign_pdf(w, in_place=False)
        finally:
            os.remove(tmp)
    with open(dst_path, "wb") as f:
        f.write(current.getvalue())
