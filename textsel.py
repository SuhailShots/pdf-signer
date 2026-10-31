"""Text selection on PDF pages: hit-testing, highlight rectangles and the copied text.

Positions are measured on the *displayed* page (after rotation), in points. A selection endpoint is
(page, word index, character offset), so a drag can start or end in the middle of a word.
"""
import pymupdf


class PageText:
    """The words of one page in content-stream order (the order a PDF reader copies text in)."""

    def __init__(self, page):
        self.page = page.number
        words = page.get_text("words")
        self.words = []                 # (Rect displayed, text, block, line)
        self.index = {}                 # (block, line) → [word indices]
        for x0, y0, x1, y1, text, block, line, _ in words:
            r = pymupdf.Rect(x0, y0, x1, y1) * page.rotation_matrix
            r.normalize()
            self.index.setdefault((block, line), []).append(len(self.words))
            self.words.append((r, text, block, line))

    def __len__(self):
        return len(self.words)

    def hit(self, x, y, reach=40):
        """(word index, char offset) closest to a point, or None when no text is within `reach` points."""
        best, best_d = None, None
        pt = pymupdf.Point(x, y)
        for i, (r, text, _, _) in enumerate(self.words):
            dx = max(r.x0 - x, 0, x - r.x1)
            dy = max(r.y0 - y, 0, y - r.y1)
            d = dx * dx + 4 * dy * dy                  # same-line words beat words on a neighbouring line
            if best_d is None or d < best_d:
                best, best_d = i, d
                if d == 0:
                    break
        if best is None or best_d > reach * reach:
            return None
        r, text = self.words[best][0], self.words[best][1]
        frac = 0.0 if r.width <= 0 else min(max((x - r.x0) / r.width, 0.0), 1.0)
        return best, int(round(frac * len(text)))

    def line_of(self, i):
        key = (self.words[i][2], self.words[i][3])
        return self.index[key]

    def word_at(self, x, y):
        """Index of the word under a point (exact), or None."""
        for i, (r, *_rest) in enumerate(self.words):
            if r.x0 <= x <= r.x1 and r.y0 <= y <= r.y1:
                return i
        return None


class TextSelection:
    def __init__(self):
        self.a = self.b = None          # (page, word, offset)

    def clear(self):
        self.a = self.b = None

    def set(self, a, b):
        self.a, self.b = a, b

    def empty(self):
        return self.a is None or self.b is None or self.a == self.b

    def ordered(self):
        return (self.a, self.b) if self.a <= self.b else (self.b, self.a)

    def pages(self):
        if self.empty():
            return []
        (p0, *_), (p1, *_) = self.ordered()
        return list(range(p0, p1 + 1))

    def _spans(self, texts):
        """{page: [(word index, from char, to char)]} for every selected word."""
        (p0, w0, c0), (p1, w1, c1) = self.ordered()
        out = {}
        for page in range(p0, p1 + 1):
            pt = texts(page)
            if pt is None or not len(pt):
                continue
            first = w0 if page == p0 else 0
            last = w1 if page == p1 else len(pt) - 1
            spans = []
            for i in range(first, last + 1):
                n = len(pt.words[i][1])
                lo = c0 if (page == p0 and i == w0) else 0
                hi = c1 if (page == p1 and i == w1) else n
                if hi > lo or (lo == hi == 0 and n == 0):
                    spans.append((i, lo, hi))
            out[page] = spans
        return out

    def rects(self, texts):
        """{page: [Rect in displayed points]}: one rectangle per line of selected text."""
        if self.empty():
            return {}
        out = {}
        for page, spans in self._spans(texts).items():
            pt = texts(page)
            lines = {}
            for i, lo, hi in spans:
                r, text, block, line = pt.words[i]
                n = max(len(text), 1)
                x0 = r.x0 + r.width * lo / n
                x1 = r.x0 + r.width * hi / n
                part = pymupdf.Rect(x0, r.y0, x1, r.y1)
                key = (block, line)
                lines[key] = part if key not in lines else (lines[key] | part)
            out[page] = list(lines.values())
        return out

    def text(self, texts):
        """The selected text. A new line starts where the text moves to another line; a blank line is added
        where the vertical gap is larger than a line space (a paragraph break) or the page changes."""
        if self.empty():
            return ""
        parts, last_key, last_rect = [], None, None
        for page, spans in self._spans(texts).items():
            pt = texts(page)
            for i, lo, hi in spans:
                rect, word, block, line = pt.words[i]
                key = (page, block, line)
                if last_key is not None:
                    if key == last_key:
                        parts.append(" ")
                    elif key[0] != last_key[0]:
                        parts.append("\n\n")
                    elif abs(rect.y0 - last_rect.y0) < last_rect.height * 0.5:
                        parts.append(" ")                    # same visual line (e.g. a table row)
                    elif rect.y0 - last_rect.y1 > last_rect.height * 0.5:
                        parts.append("\n\n")
                    else:
                        parts.append("\n")
                parts.append(word[lo:hi])
                last_key, last_rect = key, rect
        return "".join(parts)

    def page_rects(self, texts, page_obj_for):
        """Selected rectangles in page space (unrotated), for adding markup annotations: {page: [Rect]}."""
        out = {}
        for page, rects in self.rects(texts).items():
            pg = page_obj_for(page)
            out[page] = [pymupdf.Rect(r) * pg.derotation_matrix for r in rects]
            for r in out[page]:
                r.normalize()
        return out
