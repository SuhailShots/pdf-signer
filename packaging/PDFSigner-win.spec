# PyInstaller spec for the Windows build ("PDF Signer.exe" + DLLs in dist\PDF Signer\).
# Built on Windows by .github/workflows/build.yml (PyInstaller cannot cross-compile).
import os
import sys

from PyInstaller.utils.hooks import collect_all
from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable,
                                                 VarFileInfo, VarStruct, VSVersionInfo)

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
sys.path.insert(0, ROOT)
from version import APP_AUTHOR, APP_NAME, APP_VERSION  # noqa: E402

datas, binaries, hiddenimports = [], [], []
datas += [(os.path.join(ROOT, "assets", "fonts"), os.path.join("assets", "fonts"))]
WINRT = ("winrt.runtime", "winrt.windows.foundation", "winrt.windows.foundation.collections",
         "winrt.windows.globalization", "winrt.windows.media.ocr", "winrt.windows.graphics.imaging",
         "winrt.windows.storage.streams")                     # Windows' built-in OCR engine
for pkg in ("pyhanko", "pyhanko_certvalidator", "pkcs11", "asn1crypto", "tzlocal", "fontTools") + WINRT:
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

nums = tuple(int(x) for x in APP_VERSION.split(".")) + (0,)
version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=nums, prodvers=nums),
    kids=[
        StringFileInfo([StringTable("040904B0", [
            StringStruct("CompanyName", APP_AUTHOR),
            StringStruct("FileDescription", APP_NAME),
            StringStruct("FileVersion", APP_VERSION),
            StringStruct("InternalName", APP_NAME),
            StringStruct("LegalCopyright", f"Developed by {APP_AUTHOR}"),
            StringStruct("OriginalFilename", "PDF Signer.exe"),
            StringStruct("ProductName", APP_NAME),
            StringStruct("ProductVersion", APP_VERSION),
        ])]),
        VarFileInfo([VarStruct("Translation", [1033, 1200])]),
    ],
)

a = Analysis(
    [os.path.join(ROOT, "app.py")],
    pathex=[ROOT],
    datas=datas,
    binaries=binaries,
    hiddenimports=hiddenimports + ["wincert"],
    excludes=["tkinter", "PySide6.QtWebEngineCore", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.Qt3DCore",
              "keychain", "objc", "Security", "Foundation"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="PDF Signer",
    console=False,
    icon=os.path.join(SPECPATH, "PDFSigner.ico"),
    version=version_info,
)
coll = COLLECT(exe, a.binaries, a.datas, name="PDF Signer")
