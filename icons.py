"""Line icons (24×24, stroke-based) rendered to QIcons in the current theme colour."""
from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

PATHS = {
    "open": '<path d="M3 7.5A2.5 2.5 0 0 1 5.5 5H9l2 2h7.5A2.5 2.5 0 0 1 21 9.5v8a2.5 2.5 0 0 1-2.5 2.5h-13A2.5 2.5 0 0 1 3 17.5z"/>',
    "sidebar": '<rect x="3" y="4" width="18" height="16" rx="2.5"/><path d="M9 4v16"/>',
    "panel": '<rect x="3" y="4" width="18" height="16" rx="2.5"/><path d="M15 4v16"/>',
    "zoom_in": '<circle cx="11" cy="11" r="6.5"/><path d="M20 20l-4.2-4.2M8 11h6M11 8v6"/>',
    "zoom_out": '<circle cx="11" cy="11" r="6.5"/><path d="M20 20l-4.2-4.2M8 11h6"/>',
    "fit_width": '<path d="M3 5v14M21 5v14M7 12h10M9.5 9.5 7 12l2.5 2.5M14.5 9.5 17 12l-2.5 2.5"/>',
    "fit_page": '<rect x="6" y="3" width="12" height="18" rx="2"/><path d="M9.5 8.5h5M9.5 12h5M9.5 15.5h3"/>',
    "chev_left": '<path d="M14.5 6 8.5 12l6 6"/>',
    "chev_right": '<path d="M9.5 6l6 6-6 6"/>',
    "chev_down": '<path d="M6 9.5l6 6 6-6"/>',
    "pointer": '<path d="M6 3.5 18.5 11l-5.5 1.6-2.4 5.4z"/>',
    "field": '<rect x="2.5" y="6" width="19" height="12" rx="2" stroke-dasharray="2.6 2.2"/>'
             '<path d="M6.5 14.5c1.2-3.6 2.4-3.6 2.8-.4.3 2 1.6.6 2.4-.6.8-1.1 1.5-.9 1.8.2"/>',
    "pen": '<path d="M15.5 4.5l4 4L9 19H5v-4z"/><path d="M13.5 6.5l4 4"/>',
    "trash": '<path d="M4.5 7h15M10 11v6M14 11v6M6.5 7l.9 12.1A2 2 0 0 0 9.4 21h5.2a2 2 0 0 0 2-1.9L17.5 7M9 7V4.5h6V7"/>',
    "refresh": '<path d="M19.5 12a7.5 7.5 0 1 1-2.2-5.3M19.5 4.5v4.2h-4.2"/>',
    "token": '<rect x="8" y="2.5" width="8" height="6" rx="1"/><path d="M6 8.5h12v8a5 5 0 0 1-5 5h-2a5 5 0 0 1-5-5z"/><path d="M10.5 5.5h.01M13.5 5.5h.01"/>',
    "shield": '<path d="M12 3l7.5 2.8v5.7c0 4.6-3.2 7.9-7.5 9.5-4.3-1.6-7.5-4.9-7.5-9.5V5.8z"/><path d="M8.6 12.2l2.4 2.4 4.4-4.8"/>',
    "lock": '<rect x="5" y="10.5" width="14" height="10" rx="2.5"/><path d="M8.5 10.5V7.5a3.5 3.5 0 0 1 7 0v3M12 14.5v2.5"/>',
    "close": '<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "info": '<circle cx="12" cy="12" r="8.5"/><path d="M12 11v5.5M12 7.8h.01"/>',
    "check": '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    "check_circle": '<circle cx="12" cy="12" r="8.5"/><path d="M8.2 12.3l2.6 2.6 5-5.4"/>',
    "plug": '<path d="M9 3v5M15 3v5M6.5 8h11v3.5a5.5 5.5 0 0 1-11 0zM12 17v4"/>',
    "reveal": '<path d="M14 4h6v6M20 4l-8.5 8.5M18 14v4.5a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 4 18.5v-11A1.5 1.5 0 0 1 5.5 6H10"/>',
    "file": '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/>',
    "question": '<path d="M9.3 9.3a2.8 2.8 0 1 1 3.9 2.6c-.7.3-1.2 1-1.2 1.8v.5M12 17.2h.01"/>',
    "alert": '<path d="M12 3.5 21.5 20h-19z"/><path d="M12 10v4.5M12 17.2h.01"/>',
    "certificate": '<rect x="3" y="4" width="18" height="13" rx="2"/><path d="M7 8.5h10M7 12h6"/>'
                   '<circle cx="16.5" cy="15.5" r="2.5"/><path d="M15 17.6 14.5 21l2-1 2 1-.5-3.4"/>',
    "print": '<path d="M7 9V3.5h10V9M7 17H5a2 2 0 0 1-2-2v-4a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v4a2 2 0 0 1-2 2h-2"/>'
             '<rect x="7" y="13.5" width="10" height="7" rx="1"/><path d="M17.5 12h.01"/>',
    "download": '<path d="M12 4v11M7.5 10.5 12 15l4.5-4.5M5 19.5h14"/>',
    "list": '<path d="M9 6.5h11M9 12h11M9 17.5h11M4.5 6.5h.01M4.5 12h.01M4.5 17.5h.01"/>',
    "clock": '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
}

# Brand artwork on a 100×100 grid. The squircle mask is applied when rendering (see app_image).
NIB = ("M0 15 L-9 1 C-11 -2 -10.5 -6 -7 -8.5 L-7 -13 L7 -13 L7 -8.5 "
       "C10.5 -6 11 -2 9 1 Z")
_TILE = 'fill="#FFFFFF" fill-opacity="0.2"'
_GLYPH = 'fill="#B8120D" fill-opacity="0.35"'
LOGO = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">
<defs><linearGradient id="bg" x1="0" y1="0" x2="0" y2="1">
<stop offset="0" stop-color="#F4433A"/><stop offset="1" stop-color="#B50F0B"/></linearGradient></defs>
<rect x="-5" y="-5" width="110" height="110" fill="url(#bg)"/>
<g transform="rotate(-18 19 33)"><rect x="6" y="18" width="26" height="30" rx="4" {_TILE}/>
  <path d="M12 26h14v14H12zM12 31h14M19 31v9" fill="none" stroke="#B8120D" stroke-opacity="0.35" stroke-width="2"/></g>
<g transform="rotate(-12 51 7)"><rect x="38" y="-2" width="26" height="18" rx="4" {_TILE}/>
  <rect x="45" y="8" width="11" height="2.4" rx="1" {_GLYPH}/></g>
<g transform="rotate(12 77 20)"><rect x="62" y="8" width="30" height="24" rx="4" {_TILE}/>
  <text x="77" y="25" font-family="Helvetica" font-weight="bold" font-size="9.5" text-anchor="middle" {_GLYPH}>PDF</text></g>
<g transform="rotate(-10 93 50)"><rect x="80" y="35" width="26" height="30" rx="4" {_TILE}/>
  <rect x="86" y="44" width="12" height="2" rx="1" {_GLYPH}/><rect x="86" y="49" width="12" height="2" rx="1" {_GLYPH}/>
  <rect x="86" y="54" width="9" height="2" rx="1" {_GLYPH}/></g>
<g transform="rotate(8 85 81)"><rect x="70" y="68" width="30" height="26" rx="4" {_TILE}/>
  <rect x="76" y="74" width="16" height="9" rx="1" {_GLYPH}/><rect x="78" y="86" width="9" height="2" rx="1" {_GLYPH}/></g>
<g transform="rotate(-20 31 85)"><rect x="18" y="70" width="26" height="30" rx="4" {_TILE}/>
  <circle cx="25" cy="78" r="2.2" {_GLYPH}/><path d="M21 94 l7-9 4 5 3-3 6 7z" {_GLYPH}/></g>
<g transform="rotate(15 5 58)"><rect x="-6" y="45" width="22" height="26" rx="4" {_TILE}/>
  <path d="M5 47h3v3H5zM8 50h3v3H8zM5 53h3v3H5zM8 56h3v3H8zM4 60h7v6H4z" {_GLYPH}/></g>
<g transform="rotate(-8 57 94)"><rect x="46" y="82" width="22" height="24" rx="4" {_TILE}/>
  <path d="M55 84h3v3h-3zM58 87h3v3h-3zM55 90h3v3h-3zM54 94h7v6h-7z" {_GLYPH}/></g>
<rect x="38" y="19" width="42" height="56" rx="4" fill="#FFFFFF" fill-opacity="0.36" transform="rotate(22 59 47)"/>
<rect x="27" y="29" width="46" height="46" rx="5" fill="#000000" fill-opacity="0.13" transform="rotate(45 50 52)"/>
<rect x="27" y="27" width="46" height="46" rx="5" fill="#FFFFFF" transform="rotate(45 50 50)"/>
<g transform="translate(50 50) rotate(45) scale(1.3)">
  <path d="{NIB}" fill="#D3201A"/>
  <path d="M0 14 L0 -1.5 M-7 -9.8 L7 -9.8" stroke="#FFFFFF" stroke-width="1.3" stroke-linecap="round" fill="none"/>
  <circle cx="0" cy="-3.4" r="2.1" fill="#FFFFFF"/>
</g>
</svg>"""

# Same mark as a single-colour outline, used as the faded watermark behind signatures.
LOGO_OUTLINE = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="15 15 70 70">
<g fill="none" stroke="{{color}}" stroke-width="1.25" stroke-linejoin="round" stroke-linecap="round">
<rect x="27" y="27" width="46" height="46" rx="5" transform="rotate(45 50 50)"/>
<g transform="translate(50 50) rotate(45) scale(1.25)">
  <path d="{NIB}"/><path d="M0 14 L0 -1.5 M-7 -9.8 L7 -9.8"/><circle cx="0" cy="-3.4" r="2.1"/>
</g></g></svg>"""


def svg(name, color, stroke=1.7):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
            f'stroke-width="{stroke}" stroke-linecap="round" stroke-linejoin="round">{PATHS[name]}</svg>')


def render(svg_text, size, dpr=2.0):
    img = QImage(int(size * dpr), int(size * dpr), QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    QSvgRenderer(QByteArray(svg_text.encode())).render(p, QRectF(0, 0, img.width(), img.height()))
    p.end()
    pm = QPixmap.fromImage(img)
    pm.setDevicePixelRatio(dpr)
    return pm


def pixmap(name, color, size=20):
    return render(svg(name, color), size)


def icon(name, color, on_color=None, disabled_color=None, size=20):
    ic = QIcon()
    ic.addPixmap(pixmap(name, color, size), QIcon.Normal, QIcon.Off)
    ic.addPixmap(pixmap(name, on_color or color, size), QIcon.Normal, QIcon.On)
    if disabled_color:
        ic.addPixmap(pixmap(name, disabled_color, size), QIcon.Disabled, QIcon.Off)
        ic.addPixmap(pixmap(name, disabled_color, size), QIcon.Disabled, QIcon.On)
    return ic


BADGE_GLYPH = {"valid": "check", "unknown": "question", "invalid": "close"}


def badge(status, color, size=18):
    """Filled status circle with a white glyph: ✓ valid, ? unknown, ✕ invalid."""
    glyph = PATHS[BADGE_GLYPH[status]]
    text = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><circle cx="12" cy="12" r="11.5" fill="{color}"/>'
            f'<g transform="translate(4.2 4.2) scale(0.65)" fill="none" stroke="#FFFFFF" stroke-width="3.4" '
            f'stroke-linecap="round" stroke-linejoin="round">{glyph}</g></svg>')
    return render(text, size)


def squircle(size, n=4.6):
    """macOS-style superellipse filling a size×size square."""
    from math import cos, pi, sin
    from PySide6.QtGui import QPainterPath
    path = QPainterPath()
    a = size / 2
    for i in range(361):
        t = 2 * pi * i / 360
        c, s_ = cos(t), sin(t)
        x = a + a * (abs(c) ** (2 / n)) * (1 if c >= 0 else -1)
        y = a + a * (abs(s_) ** (2 / n)) * (1 if s_ >= 0 else -1)
        path.moveTo(x, y) if i == 0 else path.lineTo(x, y)
    path.closeSubpath()
    return path


def app_image(px):
    """The app icon artwork, masked to the squircle, as a px×px QImage."""
    img = QImage(px, px, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setClipPath(squircle(px))
    QSvgRenderer(QByteArray(LOGO.encode())).render(p, QRectF(0, 0, px, px))
    p.end()
    return img


def logo(size, dpr=2.0):
    pm = QPixmap.fromImage(app_image(int(size * dpr)))
    pm.setDevicePixelRatio(dpr)
    return pm


def outline_svg(color="#F3B9B5"):
    return LOGO_OUTLINE.replace("{color}", color)
