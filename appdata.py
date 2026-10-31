"""Where the app keeps its own files (signature appearances, signature images, added fonts)."""
import os
import sys


def data_dir():
    override = os.environ.get("PDFSIGNER_DATA")           # tests use a temporary folder
    if override:
        d = override
    elif sys.platform == "darwin":
        d = os.path.join(os.path.expanduser("~"), "Library", "Application Support", "PDF Signer")
    elif sys.platform == "win32":
        d = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "PDF Signer")
    else:
        d = os.path.join(os.path.expanduser("~"), ".local", "share", "pdf-signer")
    os.makedirs(d, exist_ok=True)
    return d
