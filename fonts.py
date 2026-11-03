"""Fonts for the signature appearance: the system's handwriting/script fonts plus fonts the user adds.

A font is identified by a key:
    "sans" | "serif" | "mono"       the standard PDF fonts (always available)
    "file:<path>"                   a font file (system script font or one the user added)
"""
import os
import re
import shutil
import sys

import pymupdf

import appdata

# Stem names (lower case, no spaces/dashes) of fonts that suit a handwritten signature. Anything the user adds
# to the app's fonts folder is offered as well, whatever it is called.
KNOWN_SCRIPT = [
    # popular signature fonts (Google Fonts, SIL Open Font License)
    "alexbrush", "allura", "greatvibes", "mrdehaviland", "birthstone", "cookie", "meddon", "kalam", "indieflower",
    "dancingscript", "pacifico", "satisfy", "sacramento", "yellowtail", "homemadeapple", "caveat", "parisienne",
    "marckscript", "arizonia", "rochester", "herrvonmuellerhoff", "mrssaintdelafield", "montecarlo",
    # macOS
    "snellroundhand", "zapfino", "savoyelet", "applechancery", "brushscript", "bradleyhand", "noteworthy",
    "markerfelt", "partylet",
    # Windows / Office
    "segoescript", "segoeprint", "inkfree", "lucidahandwriting", "mistral", "freestylescript", "edwardianscript",
    "vivaldi", "scriptmt", "kunstler", "blackadder", "palacescript", "harlow", "monotypecorsiva", "ravie", "gabriola",
    "brushsci", "ariblk",
]
FONT_EXT = (".ttf", ".otf", ".ttc")
STANDARD = {"sans": "Sans-serif", "serif": "Serif", "mono": "Monospace"}
_STD_PDF = {"sans": "helv", "serif": "tiro", "mono": "cour", "serifitalic": "tiit"}
PREFERRED_SCRIPT = ["alexbrush", "allura", "greatvibes", "snellroundhand", "savoyelet", "segoescript",
                    "mrdehaviland", "applechancery", "freestylescript", "mistral", "brushscript", "noteworthy"]
_SYSTEM_SANS = [
    "/System/Library/Fonts/Supplemental/Arial.ttf", "/Library/Fonts/Arial.ttf",
    os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "Fonts", "arial.ttf"),
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]
_cache = None


def user_font_dir():
    d = os.path.join(appdata.data_dir(), "fonts")
    os.makedirs(d, exist_ok=True)
    return d


def bundled_font_dir():
    """Fonts shipped with the app (SIL Open Font License): assets/fonts, also inside the packaged app."""
    here = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(here, "assets", "fonts")


def _search_dirs():
    home = os.path.expanduser("~")
    if sys.platform == "darwin":
        dirs = ["/System/Library/Fonts", "/System/Library/Fonts/Supplemental", "/Library/Fonts",
                os.path.join(home, "Library", "Fonts")]
    elif sys.platform == "win32":
        dirs = [os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "Fonts"),
                os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts")]
    else:
        dirs = ["/usr/share/fonts", "/usr/local/share/fonts", os.path.join(home, ".fonts"),
                os.path.join(home, ".local", "share", "fonts")]
    return [d for d in [bundled_font_dir()] + dirs if d and os.path.isdir(d)]


def _norm(stem):
    return re.sub(r"[^a-z]", "", stem.lower())


def prettify(stem):
    """'AlexBrush-Regular' → 'Alex Brush'; 'SnellRoundhand' → 'Snell Roundhand'."""
    s = re.sub(r"[-_ ](regular|plain|book|medium|normal)$", "", stem, flags=re.I)
    s = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", s)
    return s.replace("_", " ").replace("-", " ").strip()


def _scan():
    found = {}
    # user fonts first so they win over a system font with the same name
    for root in [user_font_dir()] + _search_dirs():          # the bundled fonts come first among the rest
        depth0 = root.rstrip(os.sep).count(os.sep)
        for dirpath, dirnames, filenames in os.walk(root):
            if dirpath.count(os.sep) - depth0 >= 2:
                dirnames[:] = []
            for fn in filenames:
                stem, ext = os.path.splitext(fn)
                if ext.lower() not in FONT_EXT:
                    continue
                is_user = os.path.abspath(dirpath).startswith(os.path.abspath(user_font_dir()))
                base = _norm(re.sub(r"(regular|plain|bold|italic|oblique|book|medium)$", "", _norm(stem)))
                if not (is_user or any(base == k or base.startswith(k) for k in KNOWN_SCRIPT)):
                    continue
                label = prettify(stem)
                key = _norm(label)
                lowered = _norm(stem)
                # prefer the regular face when a family has several files
                if key in found and any(w in lowered for w in ("bold", "italic", "oblique", "black")):
                    continue
                found[key] = (f"file:{os.path.join(dirpath, fn)}", label, os.path.join(dirpath, fn))
    return sorted(found.values(), key=lambda t: t[1].lower())


def script_fonts(refresh=False):
    """[(key, label, path)] of handwriting / script fonts available on this computer."""
    global _cache
    if _cache is None or refresh:
        _cache = _scan()
    return list(_cache)


def all_fonts():
    """[(key, label)] for a font picker: standard fonts first, then script fonts."""
    return [(k, v) for k, v in STANDARD.items()] + [(k, label) for k, label, _ in script_fonts()]


def sans_path():
    return next((p for p in _SYSTEM_SANS if os.path.exists(p)), None)


def font_path(key):
    if key and key.startswith("file:"):
        p = key[5:]
        return p if os.path.exists(p) else None
    return None


def add_user_font(path):
    """Copy a font file into the app's fonts folder so it is available from now on. Returns its key."""
    if os.path.splitext(path)[1].lower() not in FONT_EXT:
        raise ValueError("Choose a .ttf, .otf or .ttc font file.")
    pymupdf.Font(fontfile=path)                         # raises if the file isn't a usable font
    dest = os.path.join(user_font_dir(), os.path.basename(path))
    if os.path.abspath(path) != os.path.abspath(dest):
        shutil.copyfile(path, dest)
    script_fonts(refresh=True)
    return f"file:{dest}"


def preferred_script_key():
    """The best handwriting font that is installed, or None."""
    have = {_norm(label): key for key, label, _ in script_fonts()}
    return next((have[n] for n in PREFERRED_SCRIPT if n in have), None)


class FontSpec:
    """A font ready for drawing with PyMuPDF: measuring text and inserting it."""

    def __init__(self, key, sample=""):
        if key == "script":                       # "a handwriting font": the best one this computer has
            key = preferred_script_key() or "serifitalic"
        self.key = key
        self.file = None
        path = font_path(key)
        if key in _STD_PDF or path is None:
            std = _STD_PDF.get(key, "helv")
            self.name, self.font = std, pymupdf.Font(std)
            if key == "sans" and sans_path():                     # Arial renders more characters than Helvetica
                self.file = sans_path()
                self.font = pymupdf.Font(fontfile=self.file)
                self.name = "F_sans"
        else:
            self.file = path
            self.font = pymupdf.Font(fontfile=path)
            self.name = "F_" + _norm(os.path.splitext(os.path.basename(path))[0])[:20]
        if sample and not self.covers(sample):
            self._fallback()

    def covers(self, text):
        try:
            return all(c.isspace() or self.font.has_glyph(ord(c)) for c in text)
        except Exception:
            return True

    def _fallback(self):
        """The font lacks some characters of the text (e.g. Hindi in a script font): use a font that has them."""
        import docops
        uni = docops.unicode_font()
        if uni:
            self.file = uni
            self.font = pymupdf.Font(fontfile=uni)
            self.name = "F_uni"

    @property
    def ascender(self):
        return self.font.ascender

    @property
    def descender(self):
        return self.font.descender

    def width(self, text, size):
        return self.font.text_length(text, size)

    def draw(self, page, point, text, size, color):
        kw = {"fontname": self.name}
        if self.file:
            kw["fontfile"] = self.file
        page.insert_text(point, text, fontsize=size, color=color, **kw)


# ───────────────────────────── every installed font (for text boxes) ─────────────────────────────
# Text boxes can use any font installed on this computer. A font is found by family name; its files are indexed
# once (and the result is cached), and only the letters actually used are embedded in the PDF.

import io
import json
import logging
import threading

logging.getLogger("fontTools").setLevel(logging.CRITICAL)      # it chatters about tables it can't cut down

FACE_EXT = (".ttf", ".otf", ".ttc", ".otc")
GENERIC = {"sans-serif": "Sans-serif", "serif": "Serif", "monospace": "Monospace"}
_PLAIN = ("", "regular", "book", "roman", "normal", "plain", "medium")
_idx_lock = threading.Lock()
_faces = None                      # {family: {slot: (path, face)}}
_face_cache = {}


def _index_path():
    return os.path.join(appdata.data_dir(), "fontindex.json")


def _slot(style):
    s = (style or "").lower().strip()
    bold, italic = "bold" in s and "semi" not in s and "demi" not in s, ("italic" in s or "oblique" in s)
    rest = s.replace("bold", "").replace("italic", "").replace("oblique", "").replace("regular", "").strip()
    if rest and rest not in _PLAIN:
        return None                                    # Light, Condensed, Black …: not one of the four basic looks
    return ("bold" if bold else "") + ("italic" if italic else "") or "regular"


def _scan_files(known):
    """{path: [mtime, [[family, style, face], …]]} for every font file; `known` entries that are unchanged are reused."""
    from PIL import ImageFont
    out = {}
    roots = [user_font_dir(), bundled_font_dir()] + [d for d in _search_dirs()]
    seen = set()
    for root in roots:
        if not os.path.isdir(root) or root in seen:
            continue
        seen.add(root)
        depth0 = root.rstrip(os.sep).count(os.sep)
        for dirpath, dirnames, filenames in os.walk(root):
            if dirpath.count(os.sep) - depth0 >= 3:
                dirnames[:] = []
            for fn in filenames:
                if not fn.lower().endswith(FACE_EXT) or fn.startswith("."):
                    continue
                path = os.path.join(dirpath, fn)
                try:
                    mtime = os.path.getmtime(path)
                except OSError:
                    continue
                if path in out:
                    continue
                old = known.get(path)
                if old and old[0] == mtime:
                    out[path] = old
                    continue
                faces = []
                for i in range(64 if fn.lower().endswith((".ttc", ".otc")) else 1):
                    try:
                        fam, style = ImageFont.truetype(path, 10, index=i).getname()
                    except Exception:
                        break
                    faces.append([fam, style, i])
                out[path] = [mtime, faces]
    return out


def _build_faces(files):
    fams = {}
    for path, (_m, faces) in files.items():
        for fam, style, i in faces:
            if not fam or fam.startswith(".") or "LastResort" in fam:
                continue
            slot = _slot(style)
            if slot is None:
                continue
            fams.setdefault(fam, {}).setdefault(slot, (path, i))
    return fams


def _load_cached():
    try:
        with open(_index_path(), encoding="utf-8") as f:
            data = json.load(f)
        return data.get("files", {}) if data.get("v") == 1 else {}
    except (OSError, ValueError):
        return {}


def refresh_index():
    """Scan the font folders and cache the result. Slow the first time (a few seconds), quick afterwards."""
    global _faces
    with _idx_lock:
        files = _scan_files(_load_cached())
        try:
            tmp = _index_path() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"v": 1, "files": files}, f)
            os.replace(tmp, _index_path())
        except OSError:
            pass
        _faces = _build_faces(files)
    return _faces


def start_index_in_background():
    """Load the cached index now and refresh it on a thread, so the font list is ready without a wait."""
    global _faces
    cached = _load_cached()
    if cached and _faces is None:
        _faces = _build_faces(cached)
    threading.Thread(target=refresh_index, daemon=True).start()


def installed_families():
    """Sorted family names of the installed fonts that can be used in text boxes."""
    if _faces is None:
        refresh_index()
    return sorted(_faces, key=str.lower)


def family_faces(family):
    """{'regular': (path, face), 'bold': …, 'italic': …, 'bolditalic': …} for an installed family (any case)."""
    if _faces is None:
        refresh_index()
    for name in (family, next((f for f in _faces if f.lower() == (family or "").lower()), None)):
        if name in _faces:
            return dict(_faces[name])
    return {}


def face_bytes(path, face=0):
    """The font file's bytes; one face of a collection (.ttc) is cut out as a standalone font."""
    key = (path, face)
    if key not in _face_cache:
        if path.lower().endswith((".ttc", ".otc")):
            from fontTools.ttLib import TTCollection
            font = TTCollection(path, lazy=True).fonts[face]
            buf = io.BytesIO()
            font.save(buf)
            data = buf.getvalue()
        else:
            with open(path, "rb") as f:
                data = f.read()
        if len(_face_cache) > 24:
            _face_cache.pop(next(iter(_face_cache)))
        _face_cache[key] = data
    return _face_cache[key]


def subset_face(path, face, text):
    """The font reduced to the characters of `text` (keeps shaping tables, so Indic scripts still work)."""
    data = face_bytes(path, face)
    try:
        from fontTools import subset
        from fontTools.ttLib import TTFont
        opts = subset.Options()
        opts.layout_features = ["*"]
        opts.notdef_outline = True
        opts.hinting = False
        opts.name_IDs = ["*"]
        font = TTFont(io.BytesIO(data), lazy=True)
        sub = subset.Subsetter(opts)
        sub.populate(text=text + " ")
        sub.subset(font)
        out = io.BytesIO()
        font.save(out)
        return out.getvalue()
    except Exception:
        return data
