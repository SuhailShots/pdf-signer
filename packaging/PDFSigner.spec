# PyInstaller spec for "PDF Signer.app". Build with packaging/build.sh.
import os
from PyInstaller.utils.hooks import collect_all

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
import sys
sys.path.insert(0, ROOT)
from version import APP_VERSION as VERSION

datas, binaries, hiddenimports = [], [], []
datas += [(os.path.join(ROOT, "assets", "fonts"), os.path.join("assets", "fonts"))]
for pkg in ("pyhanko", "pyhanko_certvalidator", "pkcs11", "asn1crypto", "tzlocal", "fontTools", "docx", "pptx", "openpyxl"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h
hiddenimports += ["Security", "objc", "Foundation", "Vision", "Quartz", "CoreML"]

a = Analysis(
    [os.path.join(ROOT, "app.py")],
    pathex=[ROOT],
    datas=datas,
    binaries=binaries,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "PySide6.QtWebEngineCore", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.Qt3DCore"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="PDF Signer",
    console=False,
    target_arch="arm64",
)
coll = COLLECT(exe, a.binaries, a.datas, name="PDF Signer")
app = BUNDLE(
    coll,
    name="PDF Signer.app",
    icon=os.path.join(SPECPATH, "PDFSigner.icns"),
    bundle_identifier="com.suhailsheikh.pdfsigner",
    version=VERSION,
    info_plist={
        "CFBundleDisplayName": "PDF Signer",
        "CFBundleName": "PDF Signer",
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": VERSION,
        "NSHumanReadableCopyright": "Developed by Suhail Sheikh",
        "NSHighResolutionCapable": True,
        "LSMinimumSystemVersion": "12.0",
        "LSApplicationCategoryType": "public.app-category.productivity",
        "CFBundleDocumentTypes": [{
            "CFBundleTypeName": "PDF Document",
            "CFBundleTypeRole": "Editor",
            "LSHandlerRank": "Alternate",
            "LSItemContentTypes": ["com.adobe.pdf"],
        }],
    },
)
