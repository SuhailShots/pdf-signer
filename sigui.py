"""Signature overlays on the page, the Signature Properties window and the Certificate Viewer."""
import os
import subprocess
import tempfile
from datetime import datetime

from asn1crypto import pem
from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QFileDialog, QFrame, QGraphicsItem, QGraphicsRectItem, QGridLayout, QHBoxLayout,
    QHeaderView, QLabel, QPlainTextEdit, QPushButton, QSplitter, QTableWidget, QTableWidgetItem, QTabWidget,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

import icons
import certstore
import osutil
import theme
import verify

STATUS_COLOR = {verify.VALID: "success", verify.UNKNOWN: "warn", verify.INVALID: "danger"}
STATUS_WORD = {verify.VALID: "Valid", verify.UNKNOWN: "Validity unknown", verify.INVALID: "Invalid"}


def status_color(status):
    return theme.tokens()[STATUS_COLOR[status]]


def _label(text="", name=None, wrap=False, selectable=False):
    lb = QLabel(text)
    if name:
        lb.setObjectName(name)
    lb.setWordWrap(wrap)
    if selectable:
        lb.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return lb


def _set_prop(w, name, value):
    w.setProperty(name, value)
    w.style().unpolish(w)
    w.style().polish(w)


def _button(text, icon_name=None, primary=False):
    b = QPushButton(text)
    b.setCursor(Qt.PointingHandCursor)
    if primary:
        b.setObjectName("Primary")
    if icon_name:
        t = theme.tokens()
        b.setIcon(icons.icon(icon_name, "#FFFFFF" if primary else t["icon"], size=16))
    return b


# ─────────────────────────── page overlay ───────────────────────────

class SignatureOverlay(QGraphicsRectItem):
    """Clickable area over an existing signature, with a validity badge in its corner."""

    def __init__(self, rect, parent, info, on_click):
        super().__init__(rect, parent)
        self.info = info
        self.on_click = on_click
        self._hover = False
        self.setAcceptHoverEvents(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setZValue(5)
        self.setPen(Qt.NoPen)
        self.setToolTip(f"Signed by {info.signer}\n{info.headline}\nClick to see signature details")
        self.setFlag(QGraphicsItem.ItemIsSelectable, False)

    def paint(self, p, option, widget=None):
        r = self.rect()
        color = QColor(status_color(self.info.status))
        p.setRenderHint(QPainter.Antialiasing)
        if self._hover:
            fill = QColor(color)
            fill.setAlpha(26)
            p.setBrush(fill)
            p.setPen(QPen(color, 1.6))
            p.drawRoundedRect(r, 3, 3)
        size = 18 if r.height() > 30 else 14
        p.drawPixmap(QRectF(r.left() + 4, r.top() + 4, size, size),
                     icons.badge(self.info.status, color.name(), size), QRectF(0, 0, size * 2, size * 2))

    def hoverEnterEvent(self, e):
        self._hover = True
        self.update()

    def hoverLeaveEvent(self, e):
        self._hover = False
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.on_click(self.info)
            e.accept()
        else:
            super().mousePressEvent(e)


class EmptyFieldOverlay(QGraphicsRectItem):
    """A signature field prepared in the PDF for someone to sign. Click to sign here (or not)."""

    def __init__(self, rect, parent, field, chosen, on_toggle):
        super().__init__(rect, parent)
        self.field, self.chosen, self.on_toggle = field, chosen, on_toggle
        self._hover = False
        self.setAcceptHoverEvents(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setZValue(6)
        self.setPen(Qt.NoPen)
        self.setToolTip(f"Empty signature field “{field.name}”\nClick to sign here")

    def paint(self, p, option, widget=None):
        t = theme.tokens()
        accent = QColor(t["accent"])
        r = self.rect()
        p.setRenderHint(QPainter.Antialiasing)
        fill = QColor(accent)
        fill.setAlpha(46 if self.chosen else (26 if self._hover else 12))
        p.setBrush(fill)
        p.setPen(QPen(accent, 1.8 if self.chosen else 1.4, Qt.SolidLine if self.chosen else Qt.DashLine))
        p.drawRoundedRect(r, 3, 3)
        f = p.font()
        f.setPixelSize(11)
        f.setBold(True)
        p.setFont(f)
        p.setPen(accent)
        # centred, so it doesn't collide with the field's own "sign here" tag in a corner
        size = 16
        text = "Will be signed here" if self.chosen else "Sign here"
        tw = p.fontMetrics().horizontalAdvance(text)
        x = r.center().x() - (tw + size + 6) / 2
        y = r.center().y() - size / 2
        art = icons.badge("valid", t["accent"], size) if self.chosen else icons.pixmap("pen", t["accent"], size)
        p.drawPixmap(QRectF(x, y, size, size), art, QRectF(0, 0, size * 2, size * 2))
        p.drawText(QRectF(x + size + 6, y - 2, tw + 4, size + 4), Qt.AlignLeft | Qt.AlignVCenter, text)

    def hoverEnterEvent(self, e):
        self._hover = True
        self.update()

    def hoverLeaveEvent(self, e):
        self._hover = False
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.on_toggle(self.field)
            e.accept()
        else:
            super().mousePressEvent(e)


# ─────────────────────────── signature properties ───────────────────────────

class SignatureDialog(QDialog):
    def __init__(self, parent, info, pdf_path):
        super().__init__(parent)
        self.info, self.pdf_path = info, pdf_path
        t = theme.tokens()
        self.setWindowTitle("Signature Properties")
        self.setMinimumWidth(640)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 22, 22, 18)
        lay.setSpacing(14)

        head = QFrame()
        head.setObjectName("StatusHead")
        _set_prop(head, "kind", info.status)
        hl = QHBoxLayout(head)
        hl.setContentsMargins(16, 14, 16, 14)
        hl.setSpacing(14)
        ic = QLabel()
        ic.setPixmap(icons.badge(info.status, status_color(info.status), 40))
        hl.addWidget(ic, alignment=Qt.AlignTop)
        tv = QVBoxLayout()
        tv.setSpacing(3)
        tv.addWidget(_label(info.headline, "Headline"))
        when = info.signing_time.astimezone().strftime("%d %b %Y at %H:%M:%S") if info.signing_time else "unknown time"
        tv.addWidget(_label(f"Signed by <b>{info.signer}</b> on {when}", wrap=True))
        hl.addLayout(tv, 1)
        lay.addWidget(head)

        lay.addWidget(_label("VALIDITY SUMMARY", "PanelHeading"))
        checks = QVBoxLayout()
        checks.setSpacing(8)
        for kind, text in info.checks:
            row = QHBoxLayout()
            row.setSpacing(10)
            b = QLabel()
            b.setPixmap(icons.badge(kind, status_color(kind), 16))
            row.addWidget(b, alignment=Qt.AlignTop)
            row.addWidget(_label(text, wrap=True), 1)
            checks.addLayout(row)
        lay.addLayout(checks)

        lay.addWidget(_label("SIGNATURE DETAILS", "PanelHeading"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(6)
        for r, (k, v) in enumerate(info.props):
            grid.addWidget(_label(k, "Muted"), r, 0, alignment=Qt.AlignTop)
            grid.addWidget(_label(v, wrap=True, selectable=True), r, 1)
        grid.setColumnStretch(1, 1)
        lay.addLayout(grid)

        lay.addSpacing(4)
        cert_btn = _button("View certificate…", "certificate")
        cert_btn.setEnabled(info.cert is not None)
        cert_btn.clicked.connect(lambda: CertificateDialog(self, info.chain or [info.cert], info.signing_time).exec())
        ver_btn = _button("Open signed version", "reveal")
        ver_btn.setToolTip("Open the document exactly as it was when this signature was applied")
        ver_btn.setEnabled(info.signed_length > 0)
        ver_btn.clicked.connect(self.open_signed_version)
        close = _button("Close", primary=True)
        close.setDefault(True)
        close.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addWidget(cert_btn)
        row.addWidget(ver_btn)
        row.addStretch(1)
        row.addWidget(close)
        lay.addLayout(row)

    def open_signed_version(self):
        with open(self.pdf_path, "rb") as f:
            data = f.read(self.info.signed_length)
        base = os.path.splitext(os.path.basename(self.pdf_path))[0]
        out = os.path.join(tempfile.mkdtemp(prefix="signed_version_"),
                           f"{base} (as signed by {self.info.signer}).pdf")
        with open(out, "wb") as f:
            f.write(data)
        osutil.open_file(out)


# ─────────────────────────── certificate viewer ───────────────────────────

DN_LABELS = {
    "common_name": "Common name", "organization_name": "Organisation", "organizational_unit_name": "Organisational unit",
    "country_name": "Country", "state_or_province_name": "State", "locality_name": "City", "email_address": "Email",
    "serial_number": "Serial number", "postal_code": "Postal code", "street_address": "Street",
    "title": "Title", "pseudonym": "Pseudonym", "given_name": "Given name", "surname": "Surname",
    "organization_identifier": "Organisation identifier",
}
USAGE_LABELS = {
    "digital_signature": "Digital signature", "non_repudiation": "Non-repudiation (content commitment)",
    "key_encipherment": "Key encipherment", "data_encipherment": "Data encipherment", "key_agreement": "Key agreement",
    "key_cert_sign": "Certificate signing", "crl_sign": "CRL signing", "email_protection": "Email protection",
    "client_auth": "Client authentication", "server_auth": "Server authentication",
    "document_signing": "Document signing", "time_stamping": "Time stamping", "code_signing": "Code signing",
    "ocsp_signing": "OCSP signing",
}


def _dn_lines(name):
    out = []
    for k, v in name.native.items():
        v = ", ".join(v) if isinstance(v, list) else v
        out.append((DN_LABELS.get(k, k.replace("_", " ").capitalize()), str(v)))
    return out


def _hex(b, sep=":"):
    return sep.join(f"{x:02X}" for x in b)


def _date(dt):
    return dt.astimezone().strftime("%d %b %Y, %H:%M:%S %Z")


def _usage(cert):
    ku = [USAGE_LABELS.get(u, u) for u in (cert.key_usage_value.native if cert.key_usage_value else [])]
    eku = [USAGE_LABELS.get(u, u) for u in (cert.extended_key_usage_value.native if cert.extended_key_usage_value else [])]
    return ku, eku


def _details(cert):
    """(field, short value, full value) rows for the Details tab."""
    rows = []

    def add(k, v, full=None):
        rows.append((k, v, full if full is not None else v))

    algo = cert["signature_algorithm"]["algorithm"].native.replace("_", " ").upper()
    pk = cert.public_key
    add("Version", str(cert["tbs_certificate"]["version"].native).upper())
    add("Serial number", _hex(cert.serial_number.to_bytes((cert.serial_number.bit_length() + 7) // 8 or 1, "big")))
    add("Signature algorithm", algo)
    issuer = _dn_lines(cert.issuer)
    add("Issuer", cert.issuer.human_friendly, "\n".join(f"{k}: {v}" for k, v in issuer))
    add("Valid from", _date(cert.not_valid_before))
    add("Valid to", _date(cert.not_valid_after))
    subject = _dn_lines(cert.subject)
    add("Subject", cert.subject.human_friendly, "\n".join(f"{k}: {v}" for k, v in subject))
    bits = getattr(pk, "bit_size", None)
    add("Public key", f"{pk.algorithm.upper()} ({bits} bits)" if bits else pk.algorithm.upper(),
        _hex(pk.dump(), " "))
    ku, eku = _usage(cert)
    if ku:
        add("Key usage", ", ".join(ku), "\n".join(ku))
    if eku:
        add("Extended key usage", ", ".join(eku), "\n".join(eku))
    bc = cert.basic_constraints_value
    if bc is not None:
        n = bc.native
        add("Basic constraints", "CA" if n.get("ca") else "End entity",
            f"Certificate authority: {'Yes' if n.get('ca') else 'No'}\nPath length: {n.get('path_len_constraint')}")
    pol = cert.certificate_policies_value
    if pol is not None:
        ids = [p["policy_identifier"] for p in pol.native]
        add("Certificate policies", ", ".join(ids), "\n".join(ids))
    san = cert.subject_alt_name_value
    if san is not None:
        vals = [str(v) for v in san.native]
        add("Subject alternative name", ", ".join(vals), "\n".join(vals))
    aia = cert.authority_information_access_value
    if aia is not None:
        vals = [f"{a['access_method']}: {a['access_location']}" for a in aia.native]
        add("Authority information access", vals[0] if vals else "", "\n".join(vals))
    crl = cert.crl_distribution_points_value
    if crl is not None:
        urls = [u for dp in crl.native for u in (dp.get("distribution_point") or [])]
        add("CRL distribution points", urls[0] if urls else "", "\n".join(map(str, urls)))
    if cert.key_identifier:
        add("Subject key identifier", _hex(cert.key_identifier))
    if cert.authority_key_identifier:
        add("Authority key identifier", _hex(cert.authority_key_identifier))
    add("SHA-1 fingerprint", _hex(cert.sha1))
    add("SHA-256 fingerprint", _hex(cert.sha256))
    return rows


class CertificateDialog(QDialog):
    """Certificate chain on the left; Summary / Details / Trust for the selected certificate."""

    def __init__(self, parent, chain, when=None):
        super().__init__(parent)
        self.chain, self.when = list(chain), when
        self.setWindowTitle("Certificate Viewer")
        self.resize(900, 600)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 18, 18, 14)
        lay.setSpacing(12)
        lay.addWidget(_label("This dialog shows the certificate chain from the trusted root down to the signer. "
                             "Select a certificate to see its details.", "Muted", wrap=True))

        split = QSplitter()
        split.setChildrenCollapsible(False)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(16)
        self.tree.setIconSize(QSize(16, 16))
        parent_item = None
        t = theme.tokens()
        for cert in reversed(self.chain):               # root first, signer last
            it = QTreeWidgetItem([verify.cn(cert.subject)])
            it.setData(0, Qt.UserRole, cert)
            it.setIcon(0, icons.icon("certificate", t["icon"], size=16))
            (parent_item.addChild(it) if parent_item else self.tree.addTopLevelItem(it))
            parent_item = it
        self.tree.expandAll()
        self.tree.currentItemChanged.connect(lambda cur, _: cur and self.show_cert(cur.data(0, Qt.UserRole)))
        split.addWidget(self.tree)

        self.tabs = QTabWidget()
        self.summary = QWidget()
        self.details = QWidget()
        self.trust = QWidget()
        for w, name in ((self.summary, "Summary"), (self.details, "Details"), (self.trust, "Trust")):
            QVBoxLayout(w).setContentsMargins(16, 16, 16, 16)
            self.tabs.addTab(w, name)
        split.addWidget(self.tabs)
        split.setSizes([260, 620])
        lay.addWidget(split, 1)

        export = _button("Export…", "download")
        export.clicked.connect(self.export)
        close = _button("Close", primary=True)
        close.setDefault(True)
        close.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addWidget(export)
        row.addStretch(1)
        row.addWidget(close)
        lay.addLayout(row)

        last = parent_item                               # select the signer's certificate
        if last:
            self.tree.setCurrentItem(last)

    @staticmethod
    def _clear(w):
        lay = w.layout()
        while lay.count():
            item = lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                QWidget().setLayout(item.layout())

    def show_cert(self, cert):
        self.current = cert
        t = theme.tokens()
        # Summary
        self._clear(self.summary)
        s = self.summary.layout()
        s.setSpacing(10)
        top = QHBoxLayout()
        ic = QLabel()
        ic.setPixmap(icons.pixmap("certificate", t["accent"], 40))
        top.addWidget(ic, alignment=Qt.AlignTop)
        tv = QVBoxLayout()
        tv.addWidget(_label(verify.cn(cert.subject), "Headline", wrap=True, selectable=True))
        tv.addWidget(_label(f"Issued by {verify.cn(cert.issuer)}", "Muted", wrap=True))
        top.addLayout(tv, 1)
        s.addLayout(top)
        now = datetime.now(cert.not_valid_after.tzinfo)
        if cert.not_valid_after < now:
            state = ("unknown", f"Expired on {_date(cert.not_valid_after)}")
        elif cert.not_valid_before > now:
            state = ("unknown", f"Not valid until {_date(cert.not_valid_before)}")
        else:
            state = ("valid", f"Valid until {_date(cert.not_valid_after)}")
        st = QHBoxLayout()
        b = QLabel()
        b.setPixmap(icons.badge(state[0], status_color(state[0]), 16))
        st.addWidget(b)
        st.addWidget(_label(state[1]), 1)
        s.addLayout(st)
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(6)
        ku, eku = _usage(cert)
        rows = _dn_lines(cert.subject) + [
            ("Issued by", cert.issuer.human_friendly),
            ("Valid from", _date(cert.not_valid_before)),
            ("Valid to", _date(cert.not_valid_after)),
            ("Intended usage", ", ".join(ku + eku) or "Any"),
            ("Type", "Certificate authority" if cert.ca else "End entity (personal certificate)"),
        ]
        for r, (k, v) in enumerate(rows):
            grid.addWidget(_label(k, "Muted"), r, 0, alignment=Qt.AlignTop)
            grid.addWidget(_label(v, wrap=True, selectable=True), r, 1)
        grid.setColumnStretch(1, 1)
        s.addLayout(grid)
        s.addStretch(1)

        # Details
        self._clear(self.details)
        d = self.details.layout()
        table = QTableWidget()
        rows = _details(cert)
        table.setColumnCount(2)
        table.setRowCount(len(rows))
        table.setHorizontalHeaderLabels(["Field", "Value"])
        table.verticalHeader().hide()
        table.setAlternatingRowColors(True)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setShowGrid(False)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        table.horizontalHeader().setStretchLastSection(True)
        for r, (k, v, _) in enumerate(rows):
            table.setItem(r, 0, QTableWidgetItem(k))
            table.setItem(r, 1, QTableWidgetItem(v))
        full = QPlainTextEdit()
        full.setReadOnly(True)
        full.setMaximumHeight(130)
        table.currentCellChanged.connect(lambda r, *_: full.setPlainText(rows[r][2] if 0 <= r < len(rows) else ""))
        d.addWidget(table, 1)
        d.addWidget(full)
        table.selectRow(0)

        # Trust
        self._clear(self.trust)
        tr = self.trust.layout()
        idx = self.chain.index(cert) if cert in self.chain else 0
        trusted, chain, msg = certstore.evaluate_trust(cert, self.chain[idx + 1:], self.when)
        kind = "valid" if trusted else "unknown"
        row = QHBoxLayout()
        b = QLabel()
        b.setPixmap(icons.badge(kind, status_color(kind), 22))
        row.addWidget(b, alignment=Qt.AlignTop)
        text = (f"This certificate is trusted on {certstore.TRUST_PLACE}. It chains to the trusted root "
                f"“{verify.cn(chain[-1].subject)}”." if trusted else
                f"This certificate is not trusted on {certstore.TRUST_PLACE}: {(msg or 'no trusted root found').rstrip('.')}.\n\n"
                "To trust signatures from this CA (for example CCA India for Indian DSCs): "
                + certstore.TRUST_HINT)
        row.addWidget(_label(text, wrap=True), 1)
        tr.addLayout(row)
        if self.when:
            tr.addWidget(_label(f"Checked as of the signing time: {_date(self.when)}", "Small"))
        tr.addStretch(1)

    def export(self):
        cert = getattr(self, "current", None)
        if cert is None:
            return
        name = verify.cn(cert.subject).replace("/", "-")
        path, flt = QFileDialog.getSaveFileName(
            self, "Export certificate", os.path.expanduser(f"~/Desktop/{name}.cer"),
            "DER certificate (*.cer *.der);;PEM certificate (*.pem *.crt)")
        if not path:
            return
        data = cert.dump()
        if path.lower().endswith((".pem", ".crt")) or "PEM" in flt:
            data = pem.armor("CERTIFICATE", data)
        with open(path, "wb") as f:
            f.write(data)
