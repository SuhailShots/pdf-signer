# Changelog

All notable changes to PDF Signer, newest first.

## 1.9.4 - 2026-12-17

### Fixed
- **Sign anyway** now works on a document certified as "no changes allowed"; before, signing stopped with an
  error. The earlier signature then shows as invalid, as the warning says. Signatures without a restriction or
  lock stay valid when more signatures are added.

## 1.9.3 - 2026-12-17

### Fixed
- **Windows:** the app no longer crashes while closing after the draw-a-signature window has been used.

## 1.9.2 - 2026-12-17

### Fixed
- **An earlier signature is no longer shown as invalid when it didn't restrict changes.** Signatures made in
  Adobe Acrobat on "fast web view" PDFs were matched with the wrong saved version of the file, so adding a second
  signature made the first read "Changes were made to the document that this signature does not allow" (and the
  "Earlier signature will be invalidated" warning appeared) although nothing the first signer signed had changed.
  The check now finds the version that was actually signed and compares from there. If it still can't tell what
  was added, a signature that sets no limits shows "validity unknown" instead of "invalid"; a real change to the
  signed bytes is still reported as invalid.

## 1.9.1 - 2026-12-09

### Changed
- **The document writer now opens inside the main window** instead of a separate window. Create PDF closes it and
  opens the finished PDF; Close writer and opening another file ask before discarding unsaved writing.
- Colour dialogs open inside the app instead of the system colour panel.

### Fixed
- Text being typed on the page (and the writer) no longer closes when a colour is chosen: the page used to re-fit
  itself a moment after the text strip appeared and closed the open editor. The re-fit now waits until you finish.

## 1.9.0 - 2026-12-09

### Added
- **Word-style document writer** (*File → New → Document*): Home, Insert and Layout tabs and menus with styles
  (Title, Headings, Quote, Code), any installed font, size, bold, italic, underline, strikethrough, sub/superscript,
  colour, highlight, alignment, bulleted and numbered lists, indent, line spacing, tables, pictures, links, page
  breaks, horizontal lines, page size, orientation, margins, header and footer, page numbers and find/replace.
  *Create PDF* embeds the fonts and opens the result.
- **Compare with Another PDF** (word-level differences per page, optional highlighting of what changed).
- **Encrypt with Certificate** (only the holders of the recipients' private keys can open the file).
- **Export to Word, Excel and PowerPoint**, and **New from Office File** (needs LibreOffice installed).
- **Check Accessibility** (title, language, tags, real text, bookmarks, form descriptions) with a one-click fix for
  title, language and window title; **Print Preflight** (fonts, image resolution, page sizes, live comments,
  encryption).
- A fuller **About** window (features, credits with versions and licences, system information to copy) and
  *Project Website* and *Report a Problem* in the Help menu.
- A test that runs every menu option and toolbar button (`tests/test_all_options.py`).

### Changed
- **Typing on the page instead of pop-ups:** text form fields are filled in place (Enter finishes), drop-down
  fields open a menu at the field, and sticky notes, comments on selected text and edits of existing comments are
  typed right on the page. Nothing is added when nothing is typed.

### Fixed
- Text being typed on the page could be closed by the formatting strip appearing and the page re-fitting.

## 1.8.0 - 2026-12-09

### Added
- *Bates numbering*, *Page Background* and *File → New → From Template* (letter, invoice, meeting minutes, fax cover
  sheet, all with fillable fields).

### Changed
- **Menus grouped by task:** File, Edit, View, Insert, Document, Comment, Protect, Sign, Help. Watermark, header and
  footer, page numbers and Bates numbering moved to *Insert*; page operations to *Document*; password, redaction,
  flattening and hidden-information removal to *Protect*; *Verify All Signatures* and *Signature Appearance* to *Sign*.
- **Mode tabs** (Comment, Edit, Forms, Sign, Protect) in the header. The toolbar shows only the active mode's tools,
  with labels on the main ones. Choosing a tool from a menu or shortcut switches to its mode.
- Page navigation, zoom and rotate moved to the status bar at the bottom, saving a full toolbar row of height.
- The duplicate *Sign* button on the left rail is gone; the Sign tab opens the signing panel.

## 1.7.8 - 2026-12-08

### Changed
- A document locked by an earlier signer now shows "Locked for signing" in the same banner as the signature check
  ("Signed and all signatures are valid"), instead of replacing it.

### Fixed
- Signing a document whose earlier signer restricts later changes (but without the full lock) no longer ends in
  "Nothing was saved". The app warns which signature will become invalid and offers *Sign anyway*.

## 1.7.7 - 2026-11-03

### Changed
- **One name and one place for each action.** Signing now uses two names everywhere: *Place signature* (put the field on
  the page) and *Sign document* (apply your signature). The left rail no longer repeats Open and Print (they stay in the
  header) and the toolbar no longer repeats Find (it stays on the rail). The About button moved to the Help menu.
- The left rail's blue Sign button is greyed out until a document is open, so *Open a PDF* is the one thing to click on
  the empty screen. The side lists no longer show a second set of tabs; the rail already switches between them.
- The signing panel has a fourth step, *Look of the signature*, with the live preview, the style list and Customize
  appearance, right under Details. The certificate list says "Looking for your token…" while it searches.
- Text controls (font, size, bold, italic, underline, colour, alignment) are on their own strip under the tools that
  appears only while you work with text, with real alignment icons instead of text symbols. The Signatures icon on the
  rail has its own icon.
- Recent files show the folder and the date as well as the name. All buttons share one corner radius. Smallest text
  is 12 px. Keyboard focus is shown with a clear outline.

### Accessibility
- Every icon-only button has a name a screen reader can read.
- Colour contrast: success, warning and error text, disabled buttons and disabled icons now reach the recommended
  contrast; filled blue buttons are deeper in dark mode (white text was only 3.3:1).
- Text formatting buttons are 36 px and the left rail buttons 72 x 56 px, easier to hit with a finger.
- A new automatic test checks the contrast values and that every icon button has a name.

## 1.7.6 - 2026-11-03

### Added
- **Type directly on the page:** the Text tool, double-clicking a text box and editing existing text no longer open
  pop-up windows. A box appears over the page and you type in it; click outside to finish, Esc to cancel,
  Ctrl/Cmd+Enter to finish from the keyboard. Text boxes grow downwards as you type.
- **Edit text tool in the toolbar:** click a line of text (or select some), type the new text, click away. The old text
  is removed from the file. Edit > Edit Selected Text works the same way.
- **Font selector in the toolbar:** with the Text or Edit text tool, or a text box selected, the toolbar shows a font
  list with every font installed on your computer (each shown in its own typeface), the size, bold, italic, underline,
  colour and alignment. Formatting applies to the selected text while typing, or to the whole box when a box is selected.
- **Formatted text boxes:** besides the toolbar, Format Selected Text Box (Ctrl+Shift+T, or right-click > Format) sets
  line spacing, a fill colour, a border (colour, width, dashed), opacity and rotation, with a live preview. Text boxes
  embed the fonts they use, but only the letters needed, so files stay small and look the same everywhere.
  Non-Latin text such as Hindi works too.
- **Pictures as objects:** an inserted picture can be selected, moved and resized by dragging, and formatted at any
  time (double-click or right-click > Format picture): exact size, rotation to any angle, flip, crop, opacity,
  brightness, contrast, black and white and a border. Changes always start from the original picture, so nothing
  degrades; the original is kept inside the file.
- **Move and resize:** text boxes, pictures, stamps and shapes can be dragged to move, or by their corner handles to
  resize (Shift stretches a picture).

### Changed
- The left side bar is now a slim icon rail with a label under each icon: Sign, Pages, Bookmarks, Comments, Signatures,
  Find, Print and Open. The page, bookmark, comment and signature lists open from their icons and close again with
  a second click.
- The right-hand signing panel is closed until you click the Sign icon, and has its own close button, so the
  document gets the whole window by default.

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
