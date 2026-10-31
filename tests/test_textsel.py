"""Text selection model: hit-testing, copied text, highlight rectangles, rotated pages."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import pymupdf  # noqa: E402

from textsel import PageText, TextSelection  # noqa: E402

d = pymupdf.open()
for n in range(2):
    pg = d.new_page()
    pg.insert_text((72, 100), f"Hello world page {n + 1}", fontsize=14)
    pg.insert_text((72, 130), "Second line of text here", fontsize=14)
    pg.insert_textbox(pymupdf.Rect(72, 200, 400, 300), "A separate paragraph.\n\nWith its own words.", fontsize=14)

cache = {}


def texts(i):
    if i not in cache:
        cache[i] = PageText(d[i])
    return cache[i]


t0 = texts(0)
words = [w[1] for w in t0.words]
assert words[:3] == ["Hello", "world", "page"], words

# hit testing: exact, near, far away
r = t0.words[1][0]
cx, cy = (r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2
wi, off = t0.hit(cx, cy)
assert wi == 1 and 2 <= off <= 3, (wi, off)                      # middle of "world" (5 letters)
assert t0.word_at(cx, cy) == 1 and t0.word_at(500, 700) is None
assert t0.hit(500, 700) is None                                    # nothing within reach
assert t0.hit(500, 700, reach=1000) is not None
wi, off = t0.hit(r.x0 - 1, cy)
assert wi == 1 and off == 0, (wi, off)                             # just left of the word → start of it

# a selection from the middle of one word to the middle of another, across two lines
sel = TextSelection()
assert sel.empty() and sel.text(texts) == "" and sel.rects(texts) == {}
w_first = [i for i, w in enumerate(t0.words) if w[1] == "world"][0]
w_last = [i for i, w in enumerate(t0.words) if w[1] == "Second"][0]
sel.set((0, w_first, 2), (0, w_last, 3))
assert sel.text(texts) == "rld page 1\n\nSec", repr(sel.text(texts))
rects = sel.rects(texts)
assert list(rects) == [0] and len(rects[0]) == 2, rects             # one rectangle per line
assert rects[0][0].y1 < rects[0][1].y0 + 2                           # first line above second line

# reversed endpoints give the same result
sel.set((0, w_last, 3), (0, w_first, 2))
assert sel.text(texts) == "rld page 1\n\nSec"

# a whole word and a paragraph break
para = [i for i, w in enumerate(t0.words) if w[1] == "A"][0]
sel.set((0, w_last, 0), (0, para + 2, len(t0.words[para + 2][1])))
txt = sel.text(texts)
assert "Second line of text here" in txt and "\n" in txt and txt.endswith("A separate paragraph."), txt

# lines set close together (one paragraph) copy with single line breaks
q = pymupdf.open(); qp = q.new_page()
qp.insert_text((72, 100), "line one of it", fontsize=12); qp.insert_text((72, 114), "line two of it", fontsize=12)
qt = PageText(qp); s2 = TextSelection(); s2.set((0, 0, 0), (0, len(qt) - 1, len(qt.words[-1][1])))
assert s2.text(lambda i: qt) == "line one of it\nline two of it", repr(s2.text(lambda i: qt))

# across pages
sel.set((0, len(t0) - 1, 0), (1, 1, 5))
txt = sel.text(texts)
assert txt.startswith("words.") and txt.endswith("Hello world"), repr(txt)
assert "words.\n\nHello" in txt, repr(txt)          # a new page starts a new paragraph
assert sorted(sel.rects(texts)) == [0, 1] and sel.pages() == [0, 1]

# page-space rectangles for annotations on an unrotated page equal the displayed ones
sel.set((0, 0, 0), (0, 1, 5))
pr = sel.page_rects(texts, lambda i: d[i])
assert len(pr[0]) == 1 and abs(pr[0][0].x0 - sel.rects(texts)[0][0].x0) < 0.01

# rotated page: selection rectangles follow the displayed orientation, annotation rectangles the page space
d[1].set_rotation(90)
cache.clear()
t1 = texts(1)
sel.set((1, 0, 0), (1, 2, 4))
assert sel.text(texts) == "Hello world page", sel.text(texts)
disp = sel.rects(texts)[1][0]
page_space = sel.page_rects(texts, lambda i: d[i])[1][0]
assert abs(disp.width - page_space.height) < 1 and abs(disp.height - page_space.width) < 1, (disp, page_space)
# the page-space rectangle really lies on the text: highlighting it covers the same words
pg1 = d[1]
hl = pg1.add_highlight_annot(quads=[page_space.quad])
assert "Hello" in pg1.get_text(clip=hl.rect)
print("textsel tests passed")
