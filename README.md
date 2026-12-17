# PDF Signer

Please note that this is a Vibe Coded App using claude. There might be issues with it which I might not have noticed.

A PDF reader for **macOS and Windows** that signs documents with a USB token (ProxKey, HyperPKI/HYP2003,
ePass2003, eMudhra, SafeNet…) or a certificate from the system store, at the places you choose, and checks
the signatures already in a document.

![App icon](docs/app-icon.png)

## Install
Builds come from GitHub Actions (**Actions → Build → artifacts**, or the **Releases** page (every push to `main`).

| | |
|---|---|
| **Windows 10/11 (64-bit)** | Run `PDF-Signer-Setup-<version>.exe`. No admin rights needed (installs for the current user unless you choose all users). A portable ZIP is built too. |
| **macOS (Apple Silicon)** | Open `PDF-Signer-<version>.dmg` and drag **PDF Signer** to Applications, or run the `.pkg`. |

Neither build is code-signed by a paid certificate yet: Windows SmartScreen may show **More info → Run anyway**,
and on another Mac right-click the app → **Open** the first time.

## Use
The slim bar on the left holds the main options as labelled icons: the blue **Sign** icon opens the signing panel on the
right (place the field, choose the certificate, details, look of the signature); **Pages**, **Bookmarks**, **Comments**
and **Signatures** open their list next to the page; **Find** searches the document. **Open** and **Print** are in the
header. Both panels stay closed until you ask for them.
1. **Open** a PDF (or drag one onto the window).
2. Plug in your token. Its certificate appears by itself in **Certificate** (step 2).
3. Click or drag on the page with **Signature field** to place one or more signatures, or click **Sign here** on a
   field the sender prepared.
4. Optionally fill in reason/location, and tick **Lock document after signing** if you are the last signer.
5. **Sign document** → choose where to save → enter the token PIN.

## Reading, selecting and copying text
Drag over text to select it (word or character precise), double-click for a word, triple-click for a line, **⌘A**
for everything, **⌘C** to copy. Right-click the selection for highlight, underline, strikethrough, comment, edit text
or redact. **⌘F** finds text in the whole document with every match marked. Links, bookmarks and form fields work
as in other readers. The **Snapshot** tool copies an area as a picture.

## Comments and editing
- **Mark up:** highlight, underline, strikethrough, squiggly, sticky notes, text boxes, freehand drawing, rectangle,
  ellipse, line, arrow, stamps, images, links. Colour, width and opacity are in the toolbar. The **Comments** tab
  lists everything; double-click to edit, Delete to remove.
- **Edit text:** select text → *Edit Selected Text…* replaces it (the old text is removed from the file).
- **Redact:** mark areas or search for text, then *Edit → Apply Redactions* removes the content for good.
- **Forms:** click a field and type right on the page (Enter finishes; drop-downs open a menu at the field);
  *Insert → Form Field* creates text boxes, check boxes and drop-downs; *Protect → Flatten Form Fields* locks the
  answers in. Sticky notes and comments on selected text are typed on the page too.
- **Undo/redo** for every change. Nothing touches the original until you **Save**; unsaved changes are never lost
  silently.

## Text boxes and pictures
- **Text:** pick the Text tool, drag a box and type straight onto the page; click outside to finish. The toolbar shows a
  font list with every font installed on your computer, the size, bold, italic, underline, colour and alignment.
  Double-click a box to edit its text again. *Format Selected Text Box…* (Ctrl+Shift+T) also sets line spacing, fill,
  border, opacity and rotation.
- **Edit existing text:** pick the Edit text tool (or Edit > Edit Selected Text), click a line, and type over it.
- **Pictures:** pick the Image tool, drag a box and choose a file. Click the picture to select it, drag to move, drag
  a corner to resize (hold Shift to stretch). Double-click (or right-click > Format picture) for exact size, rotation,
  flip, crop, opacity, brightness, contrast, black and white and a border. Everything is re-made from the original,
  which stays in the file.

## Write a new document
*File → New → Document (Word-style)…* opens a writer inside the window with Word-style **Home**, **Insert** and **Layout** tabs and menus:
styles (Title, Headings, Quote, Code), any installed font and size, bold, italic, underline, strikethrough,
sub/superscript, colour, highlight, alignment, lists, indent, line spacing, tables, pictures, links, page breaks, page
size, orientation, margins, header, footer, page numbers and find/replace. *Create PDF* embeds the fonts and opens the
result so you can sign it. Drafts save as HTML and can be reopened. Other ways to start: *File → New* → Blank PDF,
From Template (letter, invoice, meeting minutes, fax cover), From Images, Combine Files, From Office File (needs the
free LibreOffice).

## Check and protect
- *Document → Compare with Another PDF…* lists the words added or removed per page and can highlight the changes.
- *Document → Check Accessibility…* checks title, language, tags, real text, bookmarks and form descriptions and fixes
  title and language for you. *Print Preflight…* checks fonts, picture resolution, page sizes and live comments.
  (Tagging a document's structure has to be done by the program that made it.)
- *Protect → Encrypt with Certificate…* encrypts for the owners of the certificates you pick (.cer, .crt, .pem). Open
  the result in Acrobat or another reader that holds the private key; PDF Signer itself cannot open such files.
- *File → Export* also writes Word, Excel and PowerPoint files. The layout is approximate: text and headings stay
  editable in Word, tables become Excel sheets, each page becomes a slide with its text in the notes.

## Organize pages and documents
Rotate, delete, insert blank pages or pages from another file, extract, duplicate, move, reverse and crop pages
(right-click a thumbnail). Add headers, footers, page numbers, text or image watermarks and bookmarks.
**File** → combine files (PDF and images), create a PDF from images, split by page count, ranges or bookmarks,
export pages as images, text or HTML, extract embedded pictures, protect with a password (AES-256) or remove one,
reduce file size, remove hidden information, edit document properties.

Editing a signed document: comments and form fills are appended, so earlier signatures keep their seal. Changes
that rewrite the file (deleting or moving pages, redaction) ask first, because they invalidate earlier signatures.

Not included: OCR of scanned pages (needs Tesseract), Word/Excel/PowerPoint export, reflowing paragraph editing.

## Signature appearance
*Customize appearance…* in the signing panel opens a window where you choose how the visible signature looks:
- **Seven styles:** Classic (large name + details, faint logo), Handwritten, Image + details, Image only, Compact
  text, Rubber stamp and Minimal. Pick one and see it live; save your own variations as presets.
- **Name and font:** use the name from the certificate or type another; pick a font for the name and for the
  details. Handwriting fonts already on your computer are listed, and *Add a font file…* adds any .ttf/.otf/.ttc.
- **Picture:** choose an image of your signature or draw one with the mouse, trackpad, finger or pen.
- **Components:** keep, remove or add the heading, name, picture, date (and its format), reason, location, contact,
  organisation, issuer, certificate serial number and your own extra lines.
- **Look:** colours, border, background, and a background behind the text: none, the app logo, or a picture of your choice with adjustable strength.

Your presets and pictures live in `~/Library/Application Support/PDF Signer` (macOS) or `%APPDATA%\PDF Signer`
(Windows). The look never affects the validity of the signature.

## OCR (scanned documents)
*Edit → Recognize Text (OCR)…* turns scanned pages into searchable, selectable text without changing how they look.
It uses the engine built into the system, so nothing extra is installed: Apple Vision on macOS (including Hindi and
many other languages, detected automatically), Windows OCR on Windows, or Tesseract if present. When a document opens
and looks scanned, the app offers to run it.

## Gestures
Pinch on a trackpad or touch screen to zoom around the fingers, two-finger double-tap (macOS) for smart zoom,
Ctrl/⌘ + scroll wheel to zoom, two-finger scroll or one-finger drag to scroll, Home/End for the first/last page and
Space/Shift+Space for a screenful down/up.

## Printing
**File → Print…** (⌘P / Ctrl+P) or the **Print** button: choose the printer, copies and collation, pages
(all, current, or ranges like `1-3, 5`, optionally reversed), paper size, orientation (auto portrait/landscape per
page), two-sided printing where the printer supports it, page sizing (fit, actual size, shrink oversized,
custom %) and grayscale, with a live preview of every sheet. **Page Setup…** sets paper and margins,
**Printer options…** opens the system dialog for driver-specific settings, and **Save as PDF…** works without
a printer. Signature stamps print exactly as shown.

## Checking signatures
Every signature in an opened PDF gets a badge (✓ valid, ? unknown, ✕ invalid). Click it, or use the
**Signatures** tab, for the validity summary, signer details, the signed version and the certificate chain.
Validation is offline (revocation is not checked).

## Signing documents that are already signed
- Your signature is added as an incremental update, so existing signatures stay valid.
- Before anything is saved, every existing signature is re-checked in the new copy. If one would break,
  nothing is saved and the app explains why.
- A document locked by an earlier signer can still be signed: the app says who locked it and asks you to confirm
  (*Sign anyway*). Your signature is valid, but theirs will then show as invalid, because the lock forbids later changes.
- A prepared field can't be locked once others have signed, because that would invalidate their signatures.

## Tokens
Tokens are detected automatically, whatever the brand or issuing CA. The token maker's driver must be
installed (it comes with the token's software) and match the app's architecture (Apple Silicon on Mac,
64-bit on Windows).

- **PKCS#11 drivers** are found by scanning the usual install locations (macOS: `/usr/local/lib`, `/Library/…`,
  token tool apps; Windows: `System32`, `Program Files`) for a library exporting `C_GetFunctionList`.
  Use **Add token driver…** for unusual locations. The app asks for the PIN.
- **System store:** macOS Keychain (CryptoTokenKit) or the Windows certificate store (token minidriver/CSP).
  The operating system shows its own PIN prompt.
- Plugging in or removing a token refreshes the list by itself. Token drivers run in a short-lived helper
  process, so a slow driver never freezes the window.

Troubleshooting: run the app with `--list-tokens` to print the readers, drivers and certificates it can see.

The private key never leaves the token. The certificate chain (e.g. eMudhra → CCA India) is embedded when the
system can build it, so Adobe Reader can validate the signature.

## Development
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python app.py              # or double-click run.command on macOS
.venv/bin/python tests/test_sign.py  # signing engine
.venv/bin/python tests/smoke_gui.py  # headless GUI check
packaging/build.sh                   # macOS app, DMG and PKG
```
Windows builds need Windows (PyInstaller can't cross-compile); `.github/workflows/build.yml` builds, tests and
packages both platforms on every push to `main`, and publishes a release when both pass. The version comes from
`version.py`; if that version is already released, the build raises its last number, releases it and commits the new
number to `main` (so run `git pull` before your next push). Raise it yourself for a bigger step, such as 1.10.0.

| File | Purpose |
|---|---|
| `app.py` | Main window (PySide6) |
| `render.py` | Background page rendering |
| `signing.py`, `stamp.py` | Signing with pyHanko; signature appearance |
| `verify.py`, `sigui.py` | Signature validation; properties and certificate viewer |
| `printing.py`, `printui.py` | Printing engine; Print dialog with preview |
| `editor.py`, `docactions.py`, `editdialogs.py` | Tools, text selection, find, comments; page/file actions; dialogs |
| `docops.py`, `workdoc.py`, `textsel.py` | PDF operations; working copy with undo and incremental saves; selection model |
| `tokens.py` | USB tokens through PKCS#11 drivers |
| `certstore.py` → `keychain.py` / `wincert.py` | macOS Keychain / Windows certificate store |
| `theme.py`, `icons.py` | Light/dark theme, icons and app artwork |
| `packaging/` | PyInstaller specs, macOS build script, Inno Setup installer, icon generator |
