#!/bin/zsh
# Builds dist/PDF Signer.app, dist/PDF-Signer-<ver>.dmg and dist/PDF-Signer-<ver>.pkg
set -euo pipefail
cd "$(dirname "$0")/.."
[ -x .venv/bin/python ] || { python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt pyinstaller==6.22.3; }
VERSION=$(.venv/bin/python -c "import version; print(version.APP_VERSION)")
APP="dist/PDF Signer.app"

[ -f packaging/PDFSigner.icns ] || .venv/bin/python packaging/make_icon.py

# A launched or installed app bundle is protected by macOS (App Management) and can't be deleted
# by other programs, so move an old build aside when it can't be removed.
for d in build dist; do
  if [ -e "$d" ] && ! rm -rf "$d" 2>/dev/null; then
    mkdir -p .old-builds && mv "$d" ".old-builds/$d-$(date +%s)"
  fi
done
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
# Not relocatable: otherwise macOS Installer "updates" any copy of the app it finds elsewhere on disk
# (e.g. a build folder) instead of installing into /Applications.
pkgbuild --quiet --analyze --root "$PKGROOT" build/component.plist
/usr/libexec/PlistBuddy -c "Delete :0:BundleIsRelocatable" build/component.plist 2>/dev/null || true
/usr/libexec/PlistBuddy -c "Add :0:BundleIsRelocatable bool false" build/component.plist
pkgbuild --quiet --root "$PKGROOT" --component-plist build/component.plist --identifier com.suhailsheikh.pdfsigner \
  --version "$VERSION" --install-location / "dist/PDF-Signer-$VERSION.pkg"

echo "Built:"
ls -lh dist
