#!/bin/zsh
# Builds dist/PDF Signer.app, dist/PDF-Signer-<ver>.dmg and dist/PDF-Signer-<ver>.pkg
set -euo pipefail
cd "$(dirname "$0")/.."
[ -x .venv/bin/python ] || { python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt pyinstaller; }
VERSION=$(.venv/bin/python -c "import version; print(version.APP_VERSION)")
APP="dist/PDF Signer.app"

[ -f packaging/PDFSigner.icns ] || .venv/bin/python packaging/make_icon.py

rm -rf build dist
.venv/bin/pyinstaller --noconfirm --clean --distpath dist --workpath build packaging/PDFSigner.spec

# Ad-hoc signature so Apple Silicon will run it (not notarized)
codesign --force --deep --sign - "$APP"

# Drag-to-Applications disk image
STAGE=build/dmg
rm -rf "$STAGE" && mkdir -p "$STAGE"
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
hdiutil create -quiet -volname "PDF Signer" -srcfolder "$STAGE" -ov -format UDZO "dist/PDF-Signer-$VERSION.dmg"

# Installer package (installs into /Applications)
PKGROOT=build/pkgroot
rm -rf "$PKGROOT" && mkdir -p "$PKGROOT/Applications"
cp -R "$APP" "$PKGROOT/Applications/"
pkgbuild --quiet --root "$PKGROOT" --identifier com.suhailsheikh.pdfsigner --version "$VERSION" \
  --install-location / "dist/PDF-Signer-$VERSION.pkg"

echo "Built:"
ls -lh dist
