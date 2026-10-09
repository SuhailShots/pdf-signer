"""The operating system's certificate store: macOS Keychain or the Windows certificate store.

Everything else in the app talks to this module, never to keychain.py / wincert.py directly.
"""
import sys

if sys.platform == "darwin":
    import keychain as _impl
    STORE_NAME = "Keychain"
    SIGN_PROMPT = "macOS will ask to use the key."
    TRUST_PLACE = "this Mac"
    TRUST_HINT = "Install the issuing CA's root certificate in Keychain Access and mark it as trusted."

    def make_signer(identity):
        return _impl.KeychainSigner(identity)
elif sys.platform == "win32":
    import wincert as _impl
    STORE_NAME = "Windows store"
    SIGN_PROMPT = "Windows will ask for your token PIN."
    TRUST_PLACE = "this PC"
    TRUST_HINT = ("Install the issuing CA's root certificate under “Trusted Root Certification Authorities” "
                  "(double-click the .cer file → Install Certificate).")

    def make_signer(identity):
        return _impl.StoreSigner(identity)
else:                                          # other systems: tokens via PKCS#11 only
    _impl = None
    STORE_NAME = "System store"
    SIGN_PROMPT = ""
    TRUST_PLACE = "this computer"
    TRUST_HINT = "Install the issuing CA's root certificate as a trusted root."

    def make_signer(identity):
        raise RuntimeError("System certificate stores are not supported on this platform.")


def list_identities():
    return _impl.list_identities() if _impl else []


def chain_for(der):
    return _impl.chain_for(der) if _impl else []


def evaluate_trust(cert, others=(), when=None):
    if _impl is None:
        return False, [cert], "no system trust store available"
    return _impl.evaluate_trust(cert, others, when)
