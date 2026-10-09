"""macOS Keychain / CryptoTokenKit access: list identities and sign with them.

USB tokens and smart cards show up as keychain identities once macOS has
loaded their token driver. The private key never leaves the token; every
signature is produced by SecKeyCreateSignature, and macOS shows the PIN prompt.
"""
from dataclasses import dataclass
from datetime import timezone

from asn1crypto import x509
from pyhanko.sign.signers import Signer
from pyhanko_certvalidator.registry import SimpleCertificateStore
import Security as S


@dataclass
class KeychainIdentity:
    ref: object            # SecIdentityRef
    cert: x509.Certificate
    on_token: bool

    @property
    def label(self):
        subj = self.cert.subject.native
        name = subj.get("common_name") or self.cert.subject.human_friendly
        issuer = self.cert.issuer.native.get("common_name", "")
        until = self.cert.not_valid_after.astimezone(timezone.utc).strftime("%Y-%m-%d")
        tag = "[Token] " if self.on_token else ""
        return f"{tag}{name}  —  {issuer}  (valid to {until})"


def list_identities():
    query = {
        S.kSecClass: S.kSecClassIdentity,
        S.kSecReturnRef: True,
        S.kSecMatchLimit: S.kSecMatchLimitAll,
    }
    status, items = S.SecItemCopyMatching(query, None)
    if status != 0 or not items:
        return []
    result = []
    for ident in items:
        _, cert_ref = S.SecIdentityCopyCertificate(ident, None)
        der = bytes(S.SecCertificateCopyData(cert_ref))
        try:
            cert = x509.Certificate.load(der)
        except Exception:
            continue
        eku = set(cert.extended_key_usage_value.native) if cert.extended_key_usage_value else set()
        if eku and eku <= {"server_auth", "client_auth"}:
            continue   # TLS certificates can't make document signatures
        _, key = S.SecIdentityCopyPrivateKey(ident, None)
        attrs = S.SecKeyCopyAttributes(key) if key is not None else None
        on_token = bool(attrs and attrs.get(S.kSecAttrTokenID))
        result.append(KeychainIdentity(ident, cert, on_token))
    result.sort(key=lambda i: (not i.on_token, i.label.lower()))
    return result


def chain_for(der):
    """Best-effort intermediate/root certs from the system trust evaluation."""
    try:
        cert_ref = S.SecCertificateCreateWithData(None, der)
        _, trust = S.SecTrustCreateWithCertificates(cert_ref, S.SecPolicyCreateBasicX509(), None)
        S.SecTrustEvaluateWithError(trust, None)
        chain = S.SecTrustCopyCertificateChain(trust)
        return [x509.Certificate.load(bytes(S.SecCertificateCopyData(c))) for c in list(chain)[1:]]
    except Exception:
        return []


def evaluate_trust(cert, others=(), when=None):
    """Ask macOS whether `cert` chains to a root trusted on this Mac, as of `when`.

    Uses the certificates embedded in the signature plus the Keychain (where token
    software installs CAs such as CCA India). Returns (trusted, chain, message);
    chain runs from the signer up to the root, as far as it could be built.
    """
    from Foundation import NSDate
    try:
        refs = [S.SecCertificateCreateWithData(None, c.dump()) for c in [cert, *others]]
        _, trust = S.SecTrustCreateWithCertificates(refs, S.SecPolicyCreateBasicX509(), None)
        if when is not None:
            S.SecTrustSetVerifyDate(trust, NSDate.dateWithTimeIntervalSince1970_(when.timestamp()))
        ok, err = S.SecTrustEvaluateWithError(trust, None)
        chain = [x509.Certificate.load(bytes(S.SecCertificateCopyData(c)))
                 for c in list(S.SecTrustCopyCertificateChain(trust) or [])]
        msg = str(err.localizedDescription()) if err is not None else ""
        return bool(ok), chain or [cert], msg
    except Exception as ex:
        return False, [cert], str(ex)


_ALGOS = {
    # (key family, digest) -> candidate SecKeyAlgorithms, preferred first
    "rsa": {
        "sha1": ["RSASignatureMessagePKCS1v15SHA1", "RSASignatureDigestPKCS1v15SHA1"],
        "sha256": ["RSASignatureMessagePKCS1v15SHA256", "RSASignatureDigestPKCS1v15SHA256"],
        "sha384": ["RSASignatureMessagePKCS1v15SHA384", "RSASignatureDigestPKCS1v15SHA384"],
        "sha512": ["RSASignatureMessagePKCS1v15SHA512", "RSASignatureDigestPKCS1v15SHA512"],
    },
    "ec": {
        "sha1": ["ECDSASignatureMessageX962SHA1"],
        "sha256": ["ECDSASignatureMessageX962SHA256"],
        "sha384": ["ECDSASignatureMessageX962SHA384"],
        "sha512": ["ECDSASignatureMessageX962SHA512"],
    },
}


class KeychainSigner(Signer):
    def __init__(self, identity: KeychainIdentity):
        registry = SimpleCertificateStore()
        registry.register_multiple(chain_for(identity.cert.dump()))
        super().__init__(signing_cert=identity.cert, cert_registry=registry)
        self._ident = identity
        _, self._key = S.SecIdentityCopyPrivateKey(identity.ref, None)

    async def async_sign_raw(self, data: bytes, digest_algorithm: str, dry_run=False) -> bytes:
        if dry_run:
            return bytes(512)
        family = self.signing_cert.public_key.algorithm
        if family not in _ALGOS:
            raise RuntimeError(f"Unsupported key type: {family}")
        for name in _ALGOS[family][digest_algorithm.lower()]:
            alg = getattr(S, "kSecKeyAlgorithm" + name)
            if not S.SecKeyIsAlgorithmSupported(self._key, S.kSecKeyOperationTypeSign, alg):
                continue
            payload = data
            if "Digest" in name:
                import hashlib
                payload = hashlib.new(digest_algorithm.lower(), data).digest()
            sig, err = S.SecKeyCreateSignature(self._key, alg, payload, None)
            if sig is None:
                raise RuntimeError(f"Signing failed or was cancelled: {err}")
            return bytes(sig)
        raise RuntimeError("The selected key does not support this signature algorithm.")
