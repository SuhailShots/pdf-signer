"""Windows certificate store access: list identities, sign with them, check trust.

USB tokens show up in the "Personal" (MY) store once the vendor's minidriver/CSP is
installed. The private key never leaves the token: signatures are made with CNG
(NCryptSignHash) or, for older drivers, CryptoAPI (CryptSignHash), and Windows shows
the token's own PIN prompt.
"""
import ctypes
import hashlib
from ctypes import POINTER, Structure, byref, c_ubyte, c_void_p, c_wchar_p, sizeof
from ctypes import wintypes as wt
from dataclasses import dataclass
from datetime import timezone

from asn1crypto import algos, x509
from pyhanko.sign.signers import Signer
from pyhanko_certvalidator.registry import SimpleCertificateStore

crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
ncrypt = ctypes.WinDLL("ncrypt", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

ENCODING = 0x00010001                     # X509_ASN_ENCODING | PKCS_7_ASN_ENCODING
CERT_KEY_PROV_INFO_PROP_ID = 2
CERT_STORE_PROV_MEMORY = 2
CERT_STORE_ADD_ALWAYS = 4
CRYPT_ACQUIRE_PREFER_NCRYPT_KEY_FLAG = 0x00020000
CERT_NCRYPT_KEY_SPEC = 0xFFFFFFFF
BCRYPT_PAD_PKCS1 = 0x2
HP_HASHVAL = 2
CERT_CHAIN_CACHE_ONLY_URL_RETRIEVAL = 0x80000000   # offline: never fetch over the network
CALG = {"sha1": 0x8004, "sha256": 0x800C, "sha384": 0x800D, "sha512": 0x800E}
CNG_ALG = {"sha1": "SHA1", "sha256": "SHA256", "sha384": "SHA384", "sha512": "SHA512"}
SOFTWARE_PROVIDERS = ("Microsoft Software Key Storage Provider", "Microsoft Enhanced",
                      "Microsoft Strong", "Microsoft Base Cryptographic", "Microsoft RSA SChannel",
                      "Microsoft Enhanced RSA and AES")


class CERT_CONTEXT(Structure):
    _fields_ = [("dwCertEncodingType", wt.DWORD), ("pbCertEncoded", POINTER(c_ubyte)),
                ("cbCertEncoded", wt.DWORD), ("pCertInfo", c_void_p), ("hCertStore", c_void_p)]


PCCERT_CONTEXT = POINTER(CERT_CONTEXT)


class CRYPT_KEY_PROV_INFO(Structure):
    _fields_ = [("pwszContainerName", c_wchar_p), ("pwszProvName", c_wchar_p), ("dwProvType", wt.DWORD),
                ("dwFlags", wt.DWORD), ("cProvParam", wt.DWORD), ("rgProvParam", c_void_p), ("dwKeySpec", wt.DWORD)]


class BCRYPT_PKCS1_PADDING_INFO(Structure):
    _fields_ = [("pszAlgId", c_wchar_p)]


class CERT_TRUST_STATUS(Structure):
    _fields_ = [("dwErrorStatus", wt.DWORD), ("dwInfoStatus", wt.DWORD)]


class CERT_CHAIN_ELEMENT(Structure):
    _fields_ = [("cbSize", wt.DWORD), ("pCertContext", PCCERT_CONTEXT), ("TrustStatus", CERT_TRUST_STATUS)]


class CERT_SIMPLE_CHAIN(Structure):
    _fields_ = [("cbSize", wt.DWORD), ("TrustStatus", CERT_TRUST_STATUS), ("cElement", wt.DWORD),
                ("rgpElement", POINTER(POINTER(CERT_CHAIN_ELEMENT)))]


class CERT_CHAIN_CONTEXT(Structure):
    _fields_ = [("cbSize", wt.DWORD), ("TrustStatus", CERT_TRUST_STATUS), ("cChain", wt.DWORD),
                ("rgpChain", POINTER(POINTER(CERT_SIMPLE_CHAIN)))]


class CTL_USAGE(Structure):
    _fields_ = [("cUsageIdentifier", wt.DWORD), ("rgpszUsageIdentifier", c_void_p)]


class CERT_USAGE_MATCH(Structure):
    _fields_ = [("dwType", wt.DWORD), ("Usage", CTL_USAGE)]


class CERT_CHAIN_PARA(Structure):
    _fields_ = [("cbSize", wt.DWORD), ("RequestedUsage", CERT_USAGE_MATCH)]


def _sig(fn, res, *args):
    fn.restype, fn.argtypes = res, list(args)


_sig(crypt32.CertOpenSystemStoreW, c_void_p, c_void_p, wt.LPCWSTR)
_sig(crypt32.CertOpenStore, c_void_p, c_void_p, wt.DWORD, c_void_p, wt.DWORD, c_void_p)
_sig(crypt32.CertCloseStore, wt.BOOL, c_void_p, wt.DWORD)
_sig(crypt32.CertEnumCertificatesInStore, PCCERT_CONTEXT, c_void_p, PCCERT_CONTEXT)
_sig(crypt32.CertDuplicateCertificateContext, PCCERT_CONTEXT, PCCERT_CONTEXT)
_sig(crypt32.CertFreeCertificateContext, wt.BOOL, PCCERT_CONTEXT)
_sig(crypt32.CertGetCertificateContextProperty, wt.BOOL, PCCERT_CONTEXT, wt.DWORD, c_void_p, POINTER(wt.DWORD))
_sig(crypt32.CertCreateCertificateContext, PCCERT_CONTEXT, wt.DWORD, c_void_p, wt.DWORD)
_sig(crypt32.CertAddEncodedCertificateToStore, wt.BOOL, c_void_p, wt.DWORD, c_void_p, wt.DWORD, wt.DWORD, c_void_p)
_sig(crypt32.CertGetCertificateChain, wt.BOOL, c_void_p, PCCERT_CONTEXT, POINTER(wt.FILETIME), c_void_p,
     POINTER(CERT_CHAIN_PARA), wt.DWORD, c_void_p, POINTER(POINTER(CERT_CHAIN_CONTEXT)))
_sig(crypt32.CertFreeCertificateChain, None, POINTER(CERT_CHAIN_CONTEXT))
_sig(crypt32.CryptAcquireCertificatePrivateKey, wt.BOOL, PCCERT_CONTEXT, wt.DWORD, c_void_p,
     POINTER(ctypes.c_size_t), POINTER(wt.DWORD), POINTER(wt.BOOL))
_sig(ncrypt.NCryptSignHash, ctypes.c_long, ctypes.c_size_t, c_void_p, c_void_p, wt.DWORD, c_void_p, wt.DWORD,
     POINTER(wt.DWORD), wt.DWORD)
_sig(ncrypt.NCryptFreeObject, ctypes.c_long, ctypes.c_size_t)
_sig(advapi32.CryptCreateHash, wt.BOOL, ctypes.c_size_t, wt.DWORD, ctypes.c_size_t, wt.DWORD,
     POINTER(ctypes.c_size_t))
_sig(advapi32.CryptSetHashParam, wt.BOOL, ctypes.c_size_t, wt.DWORD, c_void_p, wt.DWORD)
_sig(advapi32.CryptSignHashW, wt.BOOL, ctypes.c_size_t, wt.DWORD, c_void_p, wt.DWORD, c_void_p, POINTER(wt.DWORD))
_sig(advapi32.CryptDestroyHash, wt.BOOL, ctypes.c_size_t)
_sig(advapi32.CryptReleaseContext, wt.BOOL, ctypes.c_size_t, wt.DWORD)


def _der(ctx):
    return bytes(ctypes.string_at(ctx.contents.pbCertEncoded, ctx.contents.cbCertEncoded))


def _prov_info(ctx):
    n = wt.DWORD(0)
    if not crypt32.CertGetCertificateContextProperty(ctx, CERT_KEY_PROV_INFO_PROP_ID, None, byref(n)):
        return None
    buf = ctypes.create_string_buffer(n.value)
    if not crypt32.CertGetCertificateContextProperty(ctx, CERT_KEY_PROV_INFO_PROP_ID, buf, byref(n)):
        return None
    info = ctypes.cast(buf, POINTER(CRYPT_KEY_PROV_INFO)).contents
    return info.pwszProvName or "", info.pwszContainerName or ""


@dataclass
class StoreIdentity:
    cert: x509.Certificate
    provider: str
    on_token: bool

    @property
    def token_label(self):
        return self.provider

    @property
    def label(self):
        subj = self.cert.subject.native
        name = subj.get("common_name") or self.cert.subject.human_friendly
        issuer = self.cert.issuer.native.get("common_name", "")
        until = self.cert.not_valid_after.astimezone(timezone.utc).strftime("%Y-%m-%d")
        return f"{'[Token] ' if self.on_token else ''}{name}  —  {issuer}  (valid to {until})"


def _is_signing_cert(cert):
    if cert.ca:
        return False
    eku = set(cert.extended_key_usage_value.native) if cert.extended_key_usage_value else set()
    if eku and eku <= {"server_auth", "client_auth"}:
        return False
    ku = cert.key_usage_value
    return ku is None or bool({"digital_signature", "non_repudiation"} & set(ku.native))


def list_identities():
    """Certificates with a private key in the current user's Personal store."""
    store = crypt32.CertOpenSystemStoreW(None, "MY")
    if not store:
        return []
    out, ctx = [], None
    try:
        while True:
            ctx = crypt32.CertEnumCertificatesInStore(store, ctx)
            if not ctx:
                break
            prov = _prov_info(ctx)
            if prov is None:                 # no private key attached
                continue
            try:
                cert = x509.Certificate.load(_der(ctx))
            except Exception:
                continue
            if not _is_signing_cert(cert):
                continue
            on_token = not any(prov[0].startswith(p) for p in SOFTWARE_PROVIDERS)
            out.append(StoreIdentity(cert, prov[0] or "Windows store", on_token))
    finally:
        crypt32.CertCloseStore(store, 0)
    out.sort(key=lambda i: (not i.on_token, i.label.lower()))
    return out


def _find_context(der):
    """A duplicated CERT_CONTEXT for this certificate from the Personal store (caller frees)."""
    store = crypt32.CertOpenSystemStoreW(None, "MY")
    ctx, found = None, None
    try:
        while True:
            ctx = crypt32.CertEnumCertificatesInStore(store, ctx)
            if not ctx:
                break
            if _der(ctx) == der:
                found = crypt32.CertDuplicateCertificateContext(ctx)
                break
    finally:
        if ctx:
            crypt32.CertFreeCertificateContext(ctx)
        crypt32.CertCloseStore(store, 0)
    if not found:
        raise RuntimeError("The certificate is no longer in the Windows certificate store. Is the token plugged in?")
    return found


def _filetime(dt):
    v = int((dt.timestamp() + 11644473600) * 10_000_000)
    return wt.FILETIME(v & 0xFFFFFFFF, v >> 32)


TRUST_ERRORS = [
    (0x20, "the root certificate is not trusted on this PC"),
    (0x10000, "the certificate chain is incomplete"),
    (0x1, "a certificate in the chain was not valid at that time"),
    (0x4, "a certificate in the chain has been revoked"),
    (0x8, "a certificate in the chain has an invalid signature"),
    (0x10, "the certificate is not valid for this use"),
]
IGNORED = 0x40 | 0x1000000          # revocation status unknown / offline (we validate offline)


def evaluate_trust(cert, others=(), when=None):
    """Does `cert` chain to a root trusted on this PC (as of `when`)? Returns (trusted, chain, message)."""
    extra = crypt32.CertOpenStore(CERT_STORE_PROV_MEMORY, 0, None, 0, None)
    ctx = None
    chain_ctx = POINTER(CERT_CHAIN_CONTEXT)()
    try:
        for c in others:
            d = c.dump()
            crypt32.CertAddEncodedCertificateToStore(extra, ENCODING, d, len(d), CERT_STORE_ADD_ALWAYS, None)
        d = cert.dump()
        ctx = crypt32.CertCreateCertificateContext(ENCODING, d, len(d))
        para = CERT_CHAIN_PARA()
        para.cbSize = sizeof(CERT_CHAIN_PARA)
        ft = _filetime(when) if when else None
        if not crypt32.CertGetCertificateChain(None, ctx, byref(ft) if ft else None, extra, byref(para),
                                               CERT_CHAIN_CACHE_ONLY_URL_RETRIEVAL, None, byref(chain_ctx)):
            return False, [cert], f"Windows could not build the certificate chain ({ctypes.get_last_error()})"
        cc = chain_ctx.contents
        chain = []
        if cc.cChain:
            simple = cc.rgpChain[0].contents
            for i in range(simple.cElement):
                el = simple.rgpElement[i].contents
                chain.append(x509.Certificate.load(_der(el.pCertContext)))
        err = cc.TrustStatus.dwErrorStatus & ~IGNORED
        msg = next((text for bit, text in TRUST_ERRORS if err & bit), "" if not err else f"error 0x{err:x}")
        return err == 0, chain or [cert], msg
    except Exception as ex:
        return False, [cert], str(ex)
    finally:
        if chain_ctx:
            crypt32.CertFreeCertificateChain(chain_ctx)
        if ctx:
            crypt32.CertFreeCertificateContext(ctx)
        crypt32.CertCloseStore(extra, 0)


def chain_for(der):
    """Issuer certificates above `der`, as far as Windows can build them (signer excluded)."""
    _, chain, _ = evaluate_trust(x509.Certificate.load(der))
    return chain[1:]


class StoreSigner(Signer):
    def __init__(self, identity):
        registry = SimpleCertificateStore()
        registry.register_multiple(chain_for(identity.cert.dump()))
        super().__init__(signing_cert=identity.cert, cert_registry=registry)
        self._ident = identity

    async def async_sign_raw(self, data: bytes, digest_algorithm: str, dry_run=False) -> bytes:
        if dry_run:
            return bytes(512)
        md = digest_algorithm.lower()
        digest = hashlib.new(md, data).digest()
        is_ec = self.signing_cert.public_key.algorithm == "ec"
        ctx = _find_context(self._ident.cert.dump())
        key, spec, free = ctypes.c_size_t(0), wt.DWORD(0), wt.BOOL(False)
        try:
            if not crypt32.CryptAcquireCertificatePrivateKey(ctx, CRYPT_ACQUIRE_PREFER_NCRYPT_KEY_FLAG, None,
                                                             byref(key), byref(spec), byref(free)):
                raise RuntimeError(f"Could not open the private key ({ctypes.get_last_error():#x}). "
                                   "Is the token plugged in and its driver installed?")
            try:
                if spec.value == CERT_NCRYPT_KEY_SPEC:
                    sig = self._sign_cng(key.value, digest, md, is_ec)
                else:
                    sig = self._sign_capi(key.value, spec.value, digest, md)
            finally:
                if free.value:
                    if spec.value == CERT_NCRYPT_KEY_SPEC:
                        ncrypt.NCryptFreeObject(key.value)
                    else:
                        advapi32.CryptReleaseContext(key.value, 0)
        finally:
            crypt32.CertFreeCertificateContext(ctx)
        if is_ec:                      # CNG returns r||s; CMS wants a DER SEQUENCE
            sig = algos.DSASignature.from_p1363(sig).dump()
        return sig

    @staticmethod
    def _sign_cng(key, digest, md, is_ec):
        pad = BCRYPT_PKCS1_PADDING_INFO(CNG_ALG[md])
        pinfo, flags = (None, 0) if is_ec else (byref(pad), BCRYPT_PAD_PKCS1)
        n = wt.DWORD(0)
        st = ncrypt.NCryptSignHash(key, pinfo, digest, len(digest), None, 0, byref(n), flags)
        if st != 0:
            raise RuntimeError(f"Signing failed or was cancelled (0x{st & 0xFFFFFFFF:08x}).")
        buf = (c_ubyte * n.value)()
        st = ncrypt.NCryptSignHash(key, pinfo, digest, len(digest), buf, n.value, byref(n), flags)
        if st != 0:
            raise RuntimeError(f"Signing failed or was cancelled (0x{st & 0xFFFFFFFF:08x}).")
        return bytes(buf[:n.value])

    @staticmethod
    def _sign_capi(prov, spec, digest, md):
        h = ctypes.c_size_t(0)
        if not advapi32.CryptCreateHash(prov, CALG[md], 0, 0, byref(h)):
            raise RuntimeError(f"The token driver does not support {md.upper()} ({ctypes.get_last_error():#x}).")
        try:
            if not advapi32.CryptSetHashParam(h.value, HP_HASHVAL, digest, 0):
                raise RuntimeError(f"Could not prepare the hash ({ctypes.get_last_error():#x}).")
            n = wt.DWORD(0)
            if not advapi32.CryptSignHashW(h.value, spec, None, 0, None, byref(n)):
                raise RuntimeError(f"Signing failed ({ctypes.get_last_error():#x}).")
            buf = (c_ubyte * n.value)()
            if not advapi32.CryptSignHashW(h.value, spec, None, 0, buf, byref(n)):
                raise RuntimeError(f"Signing failed or was cancelled ({ctypes.get_last_error():#x}).")
            return bytes(buf[:n.value])[::-1]     # CryptoAPI returns little-endian
        finally:
            advapi32.CryptDestroyHash(h.value)
