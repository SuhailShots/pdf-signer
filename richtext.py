"""Turns what the user typed in a Qt rich-text editor into the small HTML that a PDF text box understands."""
import html as _html

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextBlockFormat

import fonts

ALIGN = {Qt.AlignLeft: "left", Qt.AlignHCenter: "center", Qt.AlignRight: "right", Qt.AlignJustify: "justify"}


def family_key(name):
    """'sans', 'serif' or 'mono' for a font family name."""
    n = (name or "").lower()
    if "mono" in n or "courier" in n or "consol" in n:
        return "mono"
    if "sans" in n or "helvet" in n or "arial" in n:
        return "sans"
    if "serif" in n or "times" in n or "georgia" in n:
        return "serif"
    return "sans"


FAMILY_CSS = {"sans": "sans-serif", "serif": "serif", "mono": "monospace"}


def _span(text, cf, default_size, default_color):
    name = cf.fontFamilies()[0] if cf.fontFamilies() else cf.font().family()
    if fonts.family_faces(name):                      # an installed font: use it by name (it is embedded in the PDF)
        family = "'" + name.replace("'", "") + "'"
    else:
        family = FAMILY_CSS[family_key(name)]
    css = [f"font-family:{family}"]
    size = cf.fontPointSize() or default_size
    css.append(f"font-size:{size:g}pt")
    css.append(f"font-weight:{700 if cf.fontWeight() >= 600 else 400}")
    css.append(f"font-style:{'italic' if cf.fontItalic() else 'normal'}")
    deco = [d for d, on in (("underline", cf.fontUnderline()), ("line-through", cf.fontStrikeOut())) if on]
    if deco:
        css.append("text-decoration:" + " ".join(deco))
    brush = cf.foreground()
    color = brush.color().name() if brush.style() != Qt.NoBrush and brush.color().isValid() else default_color
    css.append(f"color:{color}")
    body = _html.escape(text).replace(" ", "<br/>").replace("\n", "<br/>")
    return f'<span style="{";".join(css)}">{body}</span>'


def to_html(doc, default_size=12, default_color="#000000"):
    """HTML (paragraphs of styled spans) for a QTextDocument."""
    out = []
    block = doc.begin()
    while block.isValid():
        bf = block.blockFormat()
        style = [f"margin:0", f"text-align:{ALIGN.get(bf.alignment() & Qt.AlignHorizontal_Mask, 'left')}"]
        if bf.lineHeightType() == QTextBlockFormat.ProportionalHeight and bf.lineHeight() > 0:
            style.append(f"line-height:{bf.lineHeight() / 100:g}")
        spans = []
        it = block.begin()
        while not it.atEnd():
            frag = it.fragment()
            if frag.isValid() and frag.text():
                spans.append(_span(frag.text(), frag.charFormat(), default_size, default_color))
            it += 1
        out.append(f'<p style="{";".join(style)}">{"".join(spans) or "&#160;"}</p>')
        block = block.next()
    return "".join(out)


def plain_text(doc):
    return doc.toPlainText()
