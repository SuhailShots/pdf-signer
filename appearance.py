"""Signature appearance profiles: what a visible signature looks like.

A profile is a plain dict (so it can be saved as JSON). The seven built-in styles are starting points; the user
can change anything and save the result as a preset of their own.
"""
import copy
import json
import os
import shutil
import uuid

import appdata

STYLES = [
    # id, name, description
    ("classic", "Classic", "Large name beside the signing details, with a faint logo behind"),
    ("script", "Handwritten", "Your name in a handwriting font, a fine rule and small details below"),
    ("image_left", "Image + details", "Your signature picture on the left, the details on the right"),
    ("image_only", "Image only", "Just your signature picture with a one-line caption"),
    ("compact", "Compact text", "Plain lines of text: who signed, when, why"),
    ("stamp", "Rubber stamp", "A bordered box with a coloured heading, like an office stamp"),
    ("minimal", "Minimal", "Your name in script with the date underneath"),
]
STYLE_NAMES = {sid: name for sid, name, _ in STYLES}
DATE_FORMATS = [("adobe", "2026.10.09  14:37:20 +05'30'  (Acrobat style)"), ("iso", "2026-10-09 14:37:20"),
                ("long", "9 October 2026, 14:37"), ("short", "09/10/2026"), ("indian", "09-10-2026 14:37")]

BASE = {
    "id": "", "name": "", "style": "classic",
    "display_name": "",                 # empty: use the name in the certificate
    "name_font": "sans",                # font key (see fonts.py)
    "text_font": "sans",
    "label": "Digitally signed by",     # the heading text
    "show_label": True,                 # show the heading
    "show_name": True,                  # show the name
    "show_picture": False,              # show the signature picture (the picture styles always do)
    "show_date": True, "date_format": "adobe",
    "show_reason": True, "show_location": True, "show_contact": False,
    "show_issuer": False, "show_org": False, "show_serial": False,
    "custom_text": "",
    "color": "#000000", "accent": "#C62828",
    "border": False, "background": "none",      # none | white | tint
    "watermark": "app",                         # app | none | image (the background mark)
    "watermark_image": "",                      # path of the background picture; empty: use the signature picture
    "watermark_opacity": 20,                    # strength of a background picture, percent
    "image": "",                                # path of the signature picture
}

# what each built-in style changes compared with BASE
_PRESETS = {
    "classic": {},
    "script": {"name_font": "script", "watermark": "none"},
    "image_left": {"watermark": "none", "show_name": True, "show_picture": True},
    "image_only": {"watermark": "none", "label": "Digitally signed by", "show_picture": True},
    "compact": {"watermark": "none"},
    "stamp": {"watermark": "none", "border": True, "color": "#1B3A8A", "accent": "#1B3A8A", "label": "Digitally signed"},
    "minimal": {"name_font": "script", "watermark": "none", "label": "", "show_reason": False, "show_location": False},
}


def builtin_profiles():
    out = []
    for sid, name, _ in STYLES:
        p = copy.deepcopy(BASE)
        p.update(_PRESETS.get(sid, {}))
        p.update(id=f"builtin:{sid}", name=name, style=sid)
        out.append(p)
    return out


def style_defaults(style):
    """A profile with the starting values of a style, keeping nothing else."""
    for p in builtin_profiles():
        if p["style"] == style:
            return p
    return copy.deepcopy(BASE)


def normalized(profile):
    """A complete profile: missing keys filled from BASE, unknown keys dropped."""
    p = copy.deepcopy(BASE)
    p.update({k: v for k, v in (profile or {}).items() if k in BASE})
    return p


# ───────────────────────────── storage ─────────────────────────────

def _path():
    return os.path.join(appdata.data_dir(), "appearance.json")


def images_dir():
    d = os.path.join(appdata.data_dir(), "signature_images")
    os.makedirs(d, exist_ok=True)
    return d


def import_image(path):
    """Copy a signature picture into the app's folder so a preset keeps working if the original moves."""
    ext = os.path.splitext(path)[1].lower() or ".png"
    dest = os.path.join(images_dir(), f"{uuid.uuid4().hex[:10]}{ext}")
    shutil.copyfile(path, dest)
    return dest


def load():
    """{'presets': [user presets], 'current': profile, 'selected': id}"""
    try:
        with open(_path(), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    presets = [normalized(p) | {"id": p.get("id") or f"user:{uuid.uuid4().hex[:8]}", "name": p.get("name", "My style")}
               for p in data.get("presets", [])]
    current = normalized(data.get("current")) | {"id": data.get("current", {}).get("id", "builtin:classic"),
                                                 "name": data.get("current", {}).get("name", "Classic")}
    return {"presets": presets, "current": current, "selected": data.get("selected", current["id"])}


def save(data):
    tmp = _path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, _path())


def all_presets(data=None):
    data = data or load()
    return builtin_profiles() + data["presets"]


def current_profile():
    return load()["current"]


def set_current(profile):
    data = load()
    data["current"] = normalized(profile) | {"id": profile.get("id", "custom"), "name": profile.get("name", "Custom")}
    data["selected"] = data["current"]["id"]
    save(data)


def save_preset(profile, name):
    """Store the profile as a user preset with this name (replacing a preset of the same name). Returns it."""
    data = load()
    name = name.strip() or "My style"
    p = normalized(profile) | {"name": name}
    existing = next((x for x in data["presets"] if x["name"].lower() == name.lower()), None)
    p["id"] = existing["id"] if existing else f"user:{uuid.uuid4().hex[:8]}"
    data["presets"] = [x for x in data["presets"] if x["id"] != p["id"]] + [p]
    data["current"], data["selected"] = copy.deepcopy(p), p["id"]
    save(data)
    return p


def delete_preset(preset_id):
    data = load()
    data["presets"] = [x for x in data["presets"] if x["id"] != preset_id]
    if data["selected"] == preset_id:
        data["current"], data["selected"] = builtin_profiles()[0], "builtin:classic"
    save(data)
