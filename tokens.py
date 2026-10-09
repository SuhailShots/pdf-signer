"""USB token access through the vendor PKCS#11 driver.

Works with any token whose maker's macOS driver is installed: drivers are found
by scanning the usual install locations, so no brand or path is hard-coded. The private key stays on the token; the token
computes the signature after the user's PIN is checked.
"""
import ctypes
import hashlib
import json
import mmap
import os
import re
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timezone

import pkcs11
from asn1crypto import x509
from pkcs11 import Attribute, ObjectClass

# Token vendors install their PKCS#11 driver in different places (ProxKey uses a
# subfolder of /usr/local/lib, others ship it inside an app or framework), so we
# scan the usual install locations for any library that exports the standard
# PKCS#11 entry point instead of keeping a list of known paths.
WINDOWS = sys.platform == "win32"
if WINDOWS:
    _win = os.environ.get("SystemRoot", r"C:\Windows")
    SCAN_ROOTS = [        # (folder, max depth, only names that look like a token driver)
        (os.path.join(_win, "System32"), 1, True),    # most vendors install their DLL here
        (os.environ.get("ProgramFiles", r"C:\Program Files"), 4, True),
        (os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), 4, True),   # skipped if 32-bit only
    ]
    LIB_EXT = (".dll",)
    ENTRY_POINT = b"C_GetFunctionList"                 # PE export names have no underscore
else:
    SCAN_ROOTS = [
        ("/usr/local/lib", 3, False),
        ("/opt/homebrew/lib", 2, False),          # OpenSC and other Homebrew drivers
        ("/Library/Frameworks", 4, False),
        ("/Library/Application Support", 4, False),
        ("/Applications", 5, True),               # token tools that bundle their driver
    ]
    LIB_EXT = (".dylib", ".so")
    ENTRY_POINT = b"_C_GetFunctionList"
DRIVER_NAME = re.compile(r"pkcs|p11|cryptoki|castle|eps2003|epass|wdpkcs|proxkey|etpkcs|token|csp11|"
                         r"signaturep11|mtoken|gclib|trustkey|watchdata|hypersecu|safenet|emudhra", re.I)
# Not token drivers: Java's PKCS#11 bridge, vendor UI helpers, Git for Windows' p11-kit (crashes when loaded
# outside Git), MSYS/MinGW runtimes and other bundled toolchains.
NOT_DRIVER = re.compile(r"j2pkcs11|libwdui|/Developer/|\.dSYM/|libSAC(Log|UI)|WinSxS|\\Microsoft\.NET\\|"
                        r"p11-kit|[\\/]Git[\\/]|mingw|msys|cygwin", re.I)
MAX_SIZE = 40 * 1024 * 1024

_libs = {}


def _exports_pkcs11(path):
    try:
        if os.path.getsize(path) > MAX_SIZE:
            return False
        with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
            return m.find(ENTRY_POINT) != -1
    except (OSError, ValueError):
        return False


def _walk(root, max_depth, name_filter):
    if not os.path.isdir(root):
        return
    base = root.rstrip(os.sep).count(os.sep)
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        if dirpath.count(os.sep) - base >= max_depth:
            dirnames[:] = []
        for fn in filenames:
            if not fn.lower().endswith(LIB_EXT):
                continue
            path = os.path.join(dirpath, fn)
            if NOT_DRIVER.search(path) or os.path.islink(path):
                continue
            if name_filter and not DRIVER_NAME.search(fn):
                continue
            yield path


_scan_cache = None


def candidate_libs(extra=(), rescan=False):
    """All PKCS#11 drivers on this computer: user-added ones first, then discovered ones.
    The disk scan is cached; pass rescan=True after installing a new token driver."""
    global _scan_cache
    if _scan_cache is None or rescan:
        _scan_cache = _scan()
    return list(dict.fromkeys([p for p in extra if os.path.isfile(p)] + _scan_cache))


def _scan():
    found = []
    for root, depth, name_filter in SCAN_ROOTS:
        for path in _walk(root, depth, name_filter):
            if _exports_pkcs11(path):
                found.append(os.path.realpath(path))
    unique, digests, names = [], set(), set()
    for p in dict.fromkeys(found):
        try:
            with open(p, "rb") as f:
                d = hashlib.sha256(f.read()).digest()
        except OSError:
            continue
        name = os.path.basename(p)
        if d in digests or name in names:   # same driver copied into several apps
            continue
        digests.add(d)
        names.add(name)
        unique.append(p)
    return unique


_failed = set()
lock = threading.RLock()   # drivers are not used from two threads at once
_pcsc = None


def connected_readers():
    """Names of all connected smart-card readers/USB tokens (any brand), via PC/SC."""
    global _pcsc
    try:
        if WINDOWS:
            return _win_readers()
        if _pcsc is None:
            lib = ctypes.CDLL("/System/Library/Frameworks/PCSC.framework/PCSC")
            ctx = ctypes.c_int32()
            if lib.SCardEstablishContext(2, None, None, ctypes.byref(ctx)) != 0:   # SCARD_SCOPE_SYSTEM
                return []
            _pcsc = (lib, ctx)
        lib, ctx = _pcsc
        n = ctypes.c_uint32()
        if lib.SCardListReaders(ctx, None, None, ctypes.byref(n)) != 0 or n.value == 0:
            return []
        buf = ctypes.create_string_buffer(n.value)
        lib.SCardListReaders(ctx, None, buf, ctypes.byref(n))
        return sorted(r.decode(errors="ignore") for r in buf.raw[:n.value].split(b"\0") if r)
    except Exception:
        return []


def _win_readers():
    """Windows: winscard. A fresh context each time, because the Smart Card service stops when the
    last reader is removed and an old context then stays invalid."""
    lib = ctypes.WinDLL("winscard")
    ctx = ctypes.c_void_p()
    if lib.SCardEstablishContext(0, None, None, ctypes.byref(ctx)) != 0:      # SCARD_SCOPE_USER
        return []
    try:
        n = ctypes.c_ulong()
        if lib.SCardListReadersW(ctx, None, None, ctypes.byref(n)) != 0 or n.value == 0:
            return []
        buf = ctypes.create_unicode_buffer(n.value)
        if lib.SCardListReadersW(ctx, None, buf, ctypes.byref(n)) != 0:
            return []
        return sorted(r for r in buf[:n.value].split("\0") if r)
    finally:
        lib.SCardReleaseContext(ctx)


def _load(path):
    if path in _failed:
        raise RuntimeError("driver could not be loaded")
    if path not in _libs:
        try:
            _libs[path] = pkcs11.lib(path)
        except Exception:
            _failed.add(path)     # don't pay the load cost again on every Refresh
            raise
    return _libs[path]


def _present_slots(lib, wait=3.0):
    # Some drivers (HyperPKI) only report the token on the second or third poll.
    deadline = time.monotonic() + wait
    while True:
        slots = lib.get_slots(token_present=True)
        if slots or time.monotonic() >= deadline or not lib.get_slots():
            return slots
        time.sleep(0.4)


def _present_slots_all(libs, wait=2.5):
    """Poll every driver together so one empty reader doesn't delay the others.
    Stops as soon as every connected reader (PC/SC) has a token, and doesn't wait
    at all when nothing is plugged in."""
    result, pending = {}, {}
    readers = len(connected_readers())
    for path, lib in libs.items():
        try:
            if lib.get_slots():          # driver has a reader; token may still be waking up
                pending[path] = lib
        except Exception:
            pass
    deadline = time.monotonic() + wait
    while pending:
        for path, lib in list(pending.items()):
            try:
                slots = lib.get_slots(token_present=True)
            except Exception:
                slots = []
                pending.pop(path)
            if slots:
                result[path] = slots
                pending.pop(path)
        found = sum(len(s) for p, s in result.items() if not GENERIC.search(p))
        if not pending or time.monotonic() >= deadline or found >= readers:
            break
        time.sleep(0.4)
    return result


@dataclass
class TokenIdentity:
    lib_path: str
    token_label: str
    token_serial: str
    cert: x509.Certificate
    cert_id: bytes
    on_token = True

    @property
    def label(self):
        subj = self.cert.subject.native
        name = subj.get("common_name") or self.cert.subject.human_friendly
        issuer = self.cert.issuer.native.get("common_name", "")
        until = self.cert.not_valid_after.astimezone(timezone.utc).strftime("%Y-%m-%d")
        return f"[{self.token_label}] {name}  —  {issuer}  (valid to {until})"

    def _token(self):
        lib = _load(self.lib_path)
        for slot in _present_slots(lib):
            tok = slot.get_token()
            if tok.serial.decode(errors="ignore").strip() == self.token_serial:
                return tok
        raise RuntimeError(f"Token “{self.token_label}” is not connected.")

    @contextmanager
    def signer(self, pin):
        """Log in with the PIN and yield a pyHanko signer bound to this certificate."""
        with lock:
            yield from self._signer(pin)

    def _signer(self, pin):
        try:
            session = self._token().open(user_pin=pin)
        except pkcs11.PinIncorrect:
            raise RuntimeError("Incorrect PIN. (Repeated wrong PINs will lock the token.)")
        except pkcs11.PinLocked:
            raise RuntimeError("The token PIN is locked. Unlock it with the token manager app.")
        try:
            key_id = self.cert_id
            keys = list(session.get_objects({Attribute.CLASS: ObjectClass.PRIVATE_KEY, Attribute.ID: key_id}))
            if not keys:   # fall back when the driver stored key and cert under different IDs
                keys = list(session.get_objects({Attribute.CLASS: ObjectClass.PRIVATE_KEY}))
                if len(keys) != 1:
                    raise RuntimeError("Could not find the private key that matches this certificate.")
                key_id = bytes(keys[0][Attribute.ID])
            import certstore
            from pyhanko.sign.pkcs11 import PKCS11Signer
            yield PKCS11Signer(
                session, signing_cert=self.cert, key_id=key_id,
                ca_chain=certstore.chain_for(self.cert.dump()) + _other_certs(session, self.cert),
            )
        finally:
            session.close()


def _other_certs(session, own):
    out = []
    for c in session.get_objects({Attribute.CLASS: ObjectClass.CERTIFICATE}):
        try:
            cert = x509.Certificate.load(bytes(c[Attribute.VALUE]))
        except Exception:
            continue
        if cert.sha256 != own.sha256:
            out.append(cert)
    return out


def _is_signing_cert(cert):
    if cert.ca:
        return False
    ku = cert.key_usage_value
    return ku is None or bool({"digital_signature", "non_repudiation"} & set(ku.native))


# Generic multi-vendor drivers go last so a token's own vendor driver is preferred.
GENERIC = re.compile(r"opensc|p11-kit|onepin", re.I)


def list_identities(extra_libs=(), rescan=False, skip=()):
    """Every signing certificate on every connected token. Returns (identities, warnings)."""
    with lock:
        return _list_identities(extra_libs, rescan, skip)


_progress_path = None     # helper process: where to note the driver being loaded (crash diagnosis)


def _list_identities(extra_libs, rescan=False, skip=()):
    warnings, libs = [], {}
    paths = [p for p in candidate_libs(extra_libs, rescan) if p not in skip]
    paths.sort(key=lambda p: (p not in extra_libs, bool(GENERIC.search(p))))
    for path in paths:
        if _progress_path:
            with open(_progress_path, "w", encoding="utf-8") as f:
                f.write(path)
        try:
            libs[path] = _load(path)
        except Exception as ex:   # e.g. Intel-only driver on Apple Silicon
            if path in extra_libs:
                warnings.append(f"{os.path.basename(path)}: {ex}")
    present = _present_slots_all(libs)

    idents, seen, seen_tokens = [], set(), set()
    for path in paths:            # keep priority order when two drivers see the same token
        for slot in present.get(path, []):
            try:
                tok = slot.get_token()
                serial = tok.serial.decode(errors="ignore").strip()
                if (serial, tok.label.strip()) in seen_tokens:
                    continue      # same token through another (generic) driver
                seen_tokens.add((serial, tok.label.strip()))
                with tok.open() as s:   # public session: certificates are readable without PIN
                    for c in s.get_objects({Attribute.CLASS: ObjectClass.CERTIFICATE}):
                        try:
                            cert = x509.Certificate.load(bytes(c[Attribute.VALUE]))
                        except Exception:
                            continue
                        if _is_signing_cert(cert) and cert.sha256 not in seen:
                            seen.add(cert.sha256)
                            idents.append(TokenIdentity(path, tok.label.strip(), serial, cert, bytes(c[Attribute.ID])))
            except Exception as ex:   # e.g. a generic driver that can't read this brand
                if path in extra_libs:
                    warnings.append(f"{os.path.basename(path)}: {ex}")
    return idents, warnings


# ───────────── out-of-process scanning ─────────────
# Token drivers block inside every call (USB I/O) while holding Python's GIL, which would
# freeze the window. Listing therefore runs in a short-lived helper process: the same
# program started with --token-scan, which prints JSON and exits.

def scan_cli(argv):
    """Entry point of the helper process: `--token-scan <options json> <output file>`."""
    global _progress_path
    i = argv.index("--token-scan")
    opts = json.loads(argv[i + 1]) if len(argv) > i + 1 else {}
    if len(argv) > i + 2:
        _progress_path = argv[i + 2] + ".loading"
    idents, warnings = list_identities(opts.get("extra", []), rescan=True, skip=opts.get("skip", []))
    if _progress_path and os.path.exists(_progress_path):
        os.remove(_progress_path)
    out = {"identities": [dict(lib=i.lib_path, label=i.token_label, serial=i.token_serial,
                               cert=i.cert.dump().hex(), id=i.cert_id.hex()) for i in idents],
           "warnings": warnings}
    text = json.dumps(out)
    if len(argv) > i + 2:                     # a windowed Windows app has no stdout: use the file
        with open(argv[i + 2], "w", encoding="utf-8") as f:
            f.write(text)
    elif sys.stdout:
        sys.stdout.write(text)
        sys.stdout.flush()


def _helper_command(opts, out_path):
    arg = json.dumps(opts)
    if getattr(sys, "frozen", False):                       # inside the packaged app
        return [sys.executable, "--token-scan", arg, out_path]
    app_py = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.py")
    return [sys.executable, app_py, "--token-scan", arg, out_path]


_bad_drivers = set()      # drivers that crashed the helper; skipped for the rest of this session


def list_identities_isolated(extra_libs=(), timeout=60):
    """Like list_identities(), but the drivers run in a helper process.

    A driver that crashes the helper is identified (the helper notes each driver before loading it),
    skipped, and the scan retried, so one broken driver can't hide the real tokens."""
    import tempfile
    warnings = []
    for _ in range(4):
        fd, out_path = tempfile.mkstemp(prefix="pdfsigner_tokens_", suffix=".json")
        os.close(fd)
        os.remove(out_path)
        progress = out_path + ".loading"
        try:
            subprocess.run(_helper_command({"extra": list(extra_libs), "skip": sorted(_bad_drivers)}, out_path),
                           capture_output=True, timeout=timeout,
                           creationflags=0x08000000 if WINDOWS else 0)                  # CREATE_NO_WINDOW
            if os.path.exists(out_path):
                with open(out_path, encoding="utf-8") as f:
                    data = json.load(f)
                if data.get("error"):
                    return [], warnings + ["Token scan failed: " + data["error"].strip().splitlines()[-1]]
                idents = [TokenIdentity(d["lib"], d["label"], d["serial"],
                                        x509.Certificate.load(bytes.fromhex(d["cert"])), bytes.fromhex(d["id"]))
                          for d in data["identities"]]
                return idents, warnings + data["warnings"]
            if os.path.exists(progress):                    # crashed while loading this driver
                with open(progress, encoding="utf-8") as f:
                    bad = f.read().strip()
                if not bad or bad in _bad_drivers:
                    break
                _bad_drivers.add(bad)
                continue
            break
        except subprocess.TimeoutExpired:
            return [], ["A token driver stopped responding. Unplug the token and plug it in again."]
        finally:
            for p in (out_path, progress):
                try:
                    os.remove(p)
                except OSError:
                    pass
    return [], warnings + ["The token scan stopped unexpectedly."]
