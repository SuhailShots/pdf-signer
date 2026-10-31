# Changelog

All notable changes to PDF Signer, newest first.

## 1.7.5 - 2026-10-31

### Added
- Signature appearance: every component can be kept, removed or added. New switches for the heading, the name and the
  signature picture (which can now sit beside any style), plus a certificate serial number line. Own text lines
  were already possible.
- A background picture of your own behind the text, with its own file, a strength slider and a Remove button.
  Before, only the app logo or the signature picture could be used.

### Fixed
- Drawing a signature no longer crashes the app.

## 1.7.4 - 2026-10-31

### Changed
- A document locked by an earlier signer can now be signed. The app warns that this will make their signature show
  as invalid and asks you to choose *Sign anyway*; before, signing was blocked outright.

### Fixed
- macOS: the first trackpad scroll no longer jerks (Qt's touch-scroll gesture is now only used on Windows).

## 1.7.3 - 2026-10-31

### Fixed
- Windows: the installer and portable zip are built again. Since 1.7.0 the Windows build stopped at its automatic
  tests (two of them failed on Windows only: a console-encoding problem in the gestures test and a too-strict
  limit in the OCR test), so no Windows installer was published. Windows OCR and the new signature
  appearance now pass their tests on Windows.
- Includes the 1.7.2 fix for the "'NoneType' object has no attribute 'flush'" message on closing the Windows app.

### Changed
- The release workflow can rebuild the installers of an existing version, used to add the missing Windows
  installers to 1.7.0, 1.7.1 and 1.7.2.

## 1.7.2 - 2026-10-31

### Fixed
- Windows: the app no longer shows "'NoneType' object has no attribute 'flush'" when it is closed.

### Note
- The Windows installer and portable zip were first missing from this release (the Windows build stopped at
  its tests) and were added afterwards, built from this version's own code. Windows users may prefer 1.7.3.

## 1.7.1 - 2026-10-31

### Added
- Nine handwriting fonts now ship with the app, so signature styles look the same on every computer: Alex Brush,
  Allura, Birthstone, Cookie, Great Vibes, Indie Flower, Kalam, Meddon and Mr De Haviland (SIL Open Font License).

### Changed
- The Handwritten and Minimal styles now default to Alex Brush.

### Note
- The Windows installer and portable zip were first missing from this release (the Windows build stopped at
  its tests) and were added afterwards, built from this version's own code. Windows users may prefer 1.7.3.

## 1.7.0 - 2026-10-31

### Added
- **OCR:** Edit > Recognize Text (OCR) makes scanned pages searchable and selectable without changing how they
  look. Uses Apple Vision on macOS (many languages, including Hindi, detected automatically), Windows OCR on
  Windows, or Tesseract if installed. The app offers it when a document looks scanned.
- **Gestures:** pinch to zoom around your fingers (trackpad and touch screen), two-finger double-tap smart zoom on
  macOS, smooth Ctrl/Cmd + scroll zoom, one-finger touch scrolling, Home/End and Space/Shift+Space navigation.
- **Signature appearance:** a Customize appearance window with seven styles (Classic, Handwritten, Image +
  details, Image only, Compact text, Rubber stamp, Minimal), name and font choice, a signature picture you can
  choose or draw, detail toggles and date formats, colours, border, background, a faint logo or picture behind
  the text, and saved presets. Existing signatures stay valid.

### Note
- The Windows installer and portable zip were first missing from this release (the Windows build stopped at
  its tests) and were added afterwards, built from this version's own code. Windows users may prefer 1.7.3.

## 1.6.1 - 2026-10-31

### Added (these came with 1.6.0, whose tag was removed; 1.6.1 is the first published build)
- Select and copy text; Find with match list; comments and markup (highlight, underline, strikethrough, notes, text
  boxes, drawing, shapes, stamps); edit selected text; redaction; form filling and creation; links and bookmarks.
- Page tools: rotate, delete, move, insert, extract, merge, split, crop, watermark, header/footer, page numbers.
- Export to images and text, document properties, password protection (AES-256), file-size optimization.
- Undo/redo for every change; unsaved edits are never lost.

### Changed
- Dependencies are pinned to the tested versions.
- The release pipeline now attaches the installers straight to the release.

## 1.5.0 - 2026-10-14

### Added
- Printing: a print dialog with preview, page setup, paper selection and page ranges.

## 1.4.0 - 2026-10-09

### Added
- First published version: sign PDFs on macOS and Windows with USB tokens (PKCS#11) or certificates in the macOS
  Keychain / Windows certificate store, at places you choose on the page.
- Automatic detection of tokens of any brand; token drivers run in a separate helper so a crashing driver cannot
  take the app down.
- Signature checking with certificate details; signing documents that already have signatures without
  invalidating them; optional locking after signing.
- Signature stamp with a faint logo behind the text.
