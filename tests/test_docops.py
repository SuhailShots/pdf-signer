"""Tests for docops.py: every editing operation, verified by reopening the saved result."""
import os
import sys
import tempfile
import traceback

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import pymupdf  # noqa: E402

import docops  # noqa: E402

TMP = tempfile.mkdtemp(prefix="docops_")


def p(name):
    return os.path.join(TMP, name)


def make_pdf(path, pages=4, text="Page", size=(595, 842)):
    d = pymupdf.open()
    for i in range(pages):
        pg = d.new_page(width=size[0], height=size[1])
        pg.insert_text((72, 100), f"{text} {i + 1}", fontsize=24)
        pg.insert_text((72, 140), "The quick brown fox jumps over the lazy dog. Secret code 4711.", fontsize=11)
    d.save(path)
    d.close()
    return path


def reopen(doc):
    return pymupdf.open("pdf", doc.tobytes())


results = []


def test(fn):
    try:
        fn()
        results.append((fn.__name__, True, ""))
        print(f"  ok   {fn.__name__}")
    except Exception:
        results.append((fn.__name__, False, traceback.format_exc()))
        print(f"  FAIL {fn.__name__}\n{traceback.format_exc()}")
    return fn


SRC = make_pdf(p("src.pdf"))


@test
def parse_ranges():
    assert docops.parse_ranges("1-3, 5", 6) == [0, 1, 2, 4]
    assert docops.parse_ranges("2-", 4) == [1, 2, 3]
    for bad in ("0", "9", "x", ""):
        try:
            docops.parse_ranges(bad, 6)
            raise AssertionError(bad)
        except ValueError:
            pass


@test
def rotate_delete_blank_duplicate_move_reverse():
    d = pymupdf.open(SRC)
    docops.rotate_pages(d, [0, 2], 90)
    assert [pg.rotation for pg in d] == [90, 0, 90, 0]
    docops.rotate_pages(d, [0], -90)
    assert d[0].rotation == 0
    docops.insert_blank(d, 1, "Letter")
    assert len(d) == 5 and abs(d[1].rect.width - 612) < 1 and d[1].get_text().strip() == ""
    docops.insert_blank(d, 5, like=0)
    assert len(d) == 6 and abs(d[5].rect.width - 595) < 1
    docops.delete_pages(d, [1, 5])
    assert len(d) == 4 and "Page 2" in d[1].get_text()
    docops.duplicate_pages(d, [0])
    assert len(d) == 5 and "Page 1" in d[1].get_text()
    docops.move_pages(d, [4], 0)                                  # last page to the front
    assert "Page 4" in d[0].get_text() and "Page 1" in d[1].get_text()
    docops.reverse_pages(d)
    assert "Page 4" in d[-1].get_text()
    try:
        docops.delete_pages(d, list(range(len(d))))
        raise AssertionError("deleted everything")
    except ValueError:
        pass


@test
def extract_insert_merge_split():
    d = pymupdf.open(SRC)
    docops.extract_pages(d, [1, 3], p("ex.pdf"))
    e = pymupdf.open(p("ex.pdf"))
    assert len(e) == 2 and "Page 2" in e[0].get_text() and "Page 4" in e[1].get_text()
    n = docops.insert_pages_from(d, p("ex.pdf"), 1)
    assert n == 2 and len(d) == 6 and "Page 2" in d[1].get_text() and "Page 4" in d[2].get_text()
    other = make_pdf(p("b.pdf"), pages=2, text="Other")
    counts = docops.merge_files([SRC, other], p("merged.pdf"))
    m = pymupdf.open(p("merged.pdf"))
    assert counts == [4, 2] and len(m) == 6 and "Other 1" in m[4].get_text()
    toc = m.get_toc()
    assert [t[1] for t in toc] == ["src", "b"] and [t[2] for t in toc] == [1, 5], toc
    parts = docops.split_document(m, p("split"), "m", mode="every", n=4)
    assert [len(pymupdf.open(x)) for x in parts] == [4, 2], parts
    parts = docops.split_document(m, p("split2"), "m", mode="ranges", ranges=[(0, 0), (1, 2)])
    assert [os.path.basename(x) for x in parts] == ["m_1.pdf", "m_2-3.pdf"]
    parts = docops.split_document(m, p("split3"), "m", mode="bookmarks")
    assert [len(pymupdf.open(x)) for x in parts] == [4, 2]


@test
def crop_pages():
    d = pymupdf.open(SRC)
    before = d[0].rect
    docops.crop_pages(d, [0], left=50, top=40, right=30, bottom=20)
    r = d[0].rect
    assert abs(r.width - (before.width - 80)) < 1 and abs(r.height - (before.height - 60)) < 1, (before, r)
    assert "Page 1" in d[0].get_text()
    d2 = pymupdf.open(SRC)
    docops.rotate_pages(d2, [0], 90)
    docops.crop_pages(d2, [0], left=100)
    assert abs(d2[0].rect.width - (842 - 100)) < 1, d2[0].rect          # displayed (rotated) width shrank
    try:
        docops.crop_pages(d, [0], left=1000)
        raise AssertionError("empty crop accepted")
    except ValueError:
        pass


@test
def images_to_pdf_and_blank():
    d = pymupdf.open(SRC)
    img = p("pg.png")
    d[0].get_pixmap(dpi=50).save(img)
    docops.images_to_pdf([img, img], p("img.pdf"), page_size="A4")
    o = pymupdf.open(p("img.pdf"))
    assert len(o) == 2 and abs(o[0].rect.width - 595) < 1 and len(o[0].get_images()) == 1
    docops.images_to_pdf([img], p("img2.pdf"), page_size="fit")
    assert len(pymupdf.open(p("img2.pdf"))) == 1
    docops.new_blank_pdf(p("blank.pdf"), pages=3, size="A5")
    assert len(pymupdf.open(p("blank.pdf"))) == 3
    m = docops.merge_files([p("blank.pdf"), img], p("mix.pdf"))             # an image can be merged directly
    assert m == [3, 1]


@test
def watermark_header_footer_numbers():
    d = pymupdf.open(SRC)
    docops.add_text_watermark(d, "CONFIDENTIAL", opacity=0.3)
    assert "CONFIDENTIAL" in d[0].get_text() and "CONFIDENTIAL" in d[3].get_text()
    docops.add_header_footer(d, header=("{name}", "", "{date}"), footer=("", "Page {page} of {pages}", ""), name="Contract")
    t = d[2].get_text()
    assert "Page 3 of 4" in t and "Contract" in t
    docops.add_page_numbers(d, "top-right", "- {page} -", pages=[0])
    assert "- 1 -" in d[0].get_text() and "- 2 -" not in d[1].get_text()
    # rotated page: the text must still extract horizontally
    r = pymupdf.open(SRC)
    docops.rotate_pages(r, [0], 90)
    docops.add_page_numbers(r, "bottom-center", "No. {page}")
    assert "No. 1" in r[0].get_text()
    docops.set_page_background(r, "#FFF8DC")
    docops.add_text_watermark(r, "नमस्ते" if docops.unicode_font() else "Hello", pages=[1])
    img = p("wm.png")
    r[1].get_pixmap(dpi=40).save(img)
    docops.add_image_watermark(r, img, pages=[2], scale=0.3)
    assert len(r[2].get_images()) == 1


@test
def bates_background_templates():
    d = pymupdf.open(SRC)
    docops.add_bates(d, prefix="ACME-", suffix="/X", start=7, digits=4, pages=[1, 3])
    assert "ACME-0008/X" in d[1].get_text() and "ACME-0010/X" in d[3].get_text()
    assert "ACME-" not in d[0].get_text() and "ACME-" not in d[2].get_text()
    r = pymupdf.open(SRC)
    docops.rotate_pages(r, [0], 90)
    docops.add_bates(r, prefix="B", position="top-left")
    assert "B000001" in r[0].get_text()
    docops.set_page_background(r, "#FFF8DC", pages=[1])
    assert r[1].get_pixmap(dpi=20).pixel(2, 2) == (255, 248, 220)
    for name in docops.TEMPLATES:
        f = p(name.replace(" ", "_") + ".pdf")
        docops.new_from_template(f, name)
        t = pymupdf.open(f)
        assert len(t) == 1 and len(list(t[0].widgets())) >= 6, name
    try:
        docops.new_from_template(p("x.pdf"), "Nope")
        raise AssertionError("unknown template accepted")
    except ValueError:
        pass


@test
def annotations_roundtrip():
    d = pymupdf.open(SRC)
    pg = d[0]
    words = pg.get_text("words")
    rect = pymupdf.Rect(words[0][:4])
    docops.add_markup(pg, "highlight", [rect], color="#FFE600", author="Tester", comment="check this")
    docops.add_markup(pg, "underline", [rect], color=(0, 0, 1))
    docops.add_markup(pg, "strikeout", [rect])
    docops.add_markup(pg, "squiggly", [rect])
    docops.add_note(pg, (300, 300), "A note", author="Tester")
    docops.add_text_box(pg, (100, 400, 300, 450), "Free text", fontsize=14, color="#CC0000", border="#CC0000", author="T")
    docops.add_ink(pg, [[(100, 500), (150, 520), (200, 500)]], color="#00AA00", width=3)
    docops.add_shape(pg, "rect", rect=(100, 560, 200, 600), color="#0000FF", fill="#DDDDFF")
    docops.add_shape(pg, "ellipse", rect=(220, 560, 320, 600))
    docops.add_shape(pg, "line", p1=(100, 620), p2=(300, 620), dashed=True)
    docops.add_shape(pg, "arrow", p1=(100, 650), p2=(300, 700))
    docops.add_stamp(pg, (350, 600, 550, 660), "Approved")
    d2 = reopen(d)
    kinds = sorted(a["type"] for a in docops.list_annots(d2))
    assert kinds == sorted(["Highlight", "Underline", "StrikeOut", "Squiggly", "Text", "FreeText", "Ink", "Square",
                            "Circle", "Line", "Line", "Stamp", "Square"]), kinds       # extra Square = text box outline
    hl = next(a for a in docops.list_annots(d2) if a["type"] == "Highlight")
    assert hl["author"] == "Tester" and hl["text"] == "check this"
    # find, edit, recolour, delete
    note = next(a for a in docops.list_annots(d2) if a["type"] == "Text")
    hit = docops.find_annot(d2[0], (305, 305))
    assert hit is not None and hit.xref == note["xref"]
    assert docops.set_annot_text(d2[0], note["xref"], "Changed")
    assert docops.set_annot_color(d2[0], note["xref"], "#FF0000")
    assert docops.delete_annot(d2[0], note["xref"])
    assert not any(a["type"] == "Text" for a in docops.list_annots(d2))
    # annotations are drawn into the rendered page
    plain = pymupdf.open(SRC)[0].get_pixmap(dpi=40).samples
    assert d2[0].get_pixmap(dpi=40).samples != plain
    # Unicode text box is drawn as content (no annotation)
    if docops.unicode_font():
        assert docops.add_text_box(d2[1], (100, 400, 300, 450), "नमस्ते दुनिया") is None
    docops.flatten_annotations(d2)
    assert docops.list_annots(d2) == []


@test
def redaction_removes_text_for_real():
    d = pymupdf.open(SRC)
    assert docops.redact_text(d, "4711") == 4
    assert docops.count_redactions(d) == 4
    assert docops.apply_redactions(d) == 4
    assert docops.count_redactions(d) == 0
    out = reopen(d)
    assert all("4711" not in pg.get_text() for pg in out), "redacted text is still in the file"
    assert "quick brown fox" in out[0].get_text()                   # the rest is untouched
    assert b"4711" not in out.tobytes()


@test
def replace_text_edit():
    d = pymupdf.open(SRC)
    pg = d[0]
    rects = [pymupdf.Rect(w[:4]) for w in pg.get_text("words") if w[4] in ("quick", "brown")]
    assert len(rects) == 2
    assert docops.replace_text(pg, rects, "slow red")
    t = pg.get_text()
    assert "slow red" in t and "quick" not in t and "brown" not in t, t
    assert "fox jumps" in t


@test
def forms():
    d = pymupdf.open(SRC)
    pg = d[0]
    docops.add_form_field(pg, "text", (100, 300, 300, 325), "name")
    docops.add_form_field(pg, "checkbox", (100, 340, 120, 360), "agree")
    docops.add_form_field(pg, "combobox", (100, 380, 300, 405), "city", choices=["Delhi", "Mumbai"])
    d2 = reopen(d)
    ws = docops.list_widgets(d2[0])
    assert sorted(w["kind"] for w in ws) == ["checkbox", "combobox", "text"], ws
    by = {w["name"]: w for w in ws}
    assert docops.set_widget_value(d2[0], by["name"]["xref"], "Suhail")
    assert docops.set_widget_value(d2[0], by["agree"]["xref"], True)
    assert docops.set_widget_value(d2[0], by["city"]["xref"], "Mumbai")
    d3 = reopen(d2)
    vals = {w["name"]: w["value"] for w in docops.list_widgets(d3[0])}
    assert vals["name"] == "Suhail" and vals["city"] == "Mumbai" and vals["agree"] not in ("Off", "", None), vals
    docops.set_widget_value(d3[0], by["agree"]["xref"], False)
    assert {w["name"]: w["value"] for w in docops.list_widgets(d3[0])}["agree"] == "Off"
    docops.flatten_forms(d3)
    assert docops.list_widgets(d3[0]) == []


@test
def links_and_bookmarks():
    d = pymupdf.open(SRC)
    docops.add_link(d[0], (72, 90, 200, 110), uri="https://example.com")
    docops.add_link(d[0], (72, 130, 200, 150), page_no=3)
    links = docops.list_links(reopen(d)[0])
    assert sorted(bool(l["uri"]) for l in links) == [False, True]
    assert next(l for l in links if l["page"] is not None)["page"] == 3
    docops.delete_link(d[0], links[0])
    assert len(docops.list_links(d[0])) == 1
    docops.add_bookmark(d, "Intro", 1)
    docops.add_bookmark(d, "Chapter 2", 3)
    docops.add_bookmark(d, "Detail", 3, level=2)
    docops.add_bookmark(d, "Between", 2)
    assert [t[1] for t in docops.get_toc(d)] == ["Intro", "Between", "Chapter 2", "Detail"], docops.get_toc(d)
    docops.rename_bookmark(d, 1, "Middle")
    docops.delete_bookmark(d, 2)                                    # removes "Chapter 2" and its child
    assert [t[1] for t in docops.get_toc(d)] == ["Intro", "Middle"]


@test
def search_and_export():
    d = pymupdf.open(SRC)
    hits = docops.search_all(d, "secret code")
    assert len(hits) == 4 and hits[0][0] == 0
    assert len(docops.search_all(d, "SECRET", case=True)) == 0
    docops.export_text(d, p("t.txt"))
    assert "Page 3" in open(p("t.txt"), encoding="utf-8").read()
    docops.export_text(d, p("t.html"), "html")
    assert "<body>" in open(p("t.html"), encoding="utf-8").read()
    files = docops.export_images(d, p("imgs"), "src", indices=[0, 2], fmt="png", dpi=50)
    assert [os.path.basename(f) for f in files] == ["src_page001.png", "src_page003.png"]
    assert docops.export_images(d, p("imgs"), "j", indices=[1], fmt="jpeg", dpi=50)[0].endswith(".jpg")
    d[0].insert_image(pymupdf.Rect(300, 300, 400, 400), filename=files[0])
    got = docops.extract_embedded_images(d, p("emb"), "src")
    assert len(got) == 1 and os.path.getsize(got[0]) > 100


@test
def properties_and_protection():
    d = pymupdf.open(SRC)
    docops.set_properties(d, title="T", author="A", subject="S", keywords="k1, k2")
    pr = docops.properties(d, SRC)
    assert pr["title"] == "T" and pr["author"] == "A" and pr["pages"] == 4 and "A4" in pr["page_size"], pr
    docops.save_protected(d, p("locked.pdf"), user_pw="open123", owner_pw="own456", allow_copy=False, allow_edit=False)
    e = pymupdf.open(p("locked.pdf"))
    assert e.needs_pass and e.is_encrypted
    assert not e.authenticate("wrong")
    assert e.authenticate("open123")
    perms = docops.properties(e, was_encrypted=True)["permissions"]
    assert "Printing" in perms and "Copying" not in perms and "Editing" not in perms, perms
    e2 = pymupdf.open(p("locked.pdf"))
    assert e2.authenticate("own456") > 0
    docops.save_unprotected(e2, p("open.pdf"))
    assert not pymupdf.open(p("open.pdf")).needs_pass
    try:
        docops.save_protected(d, p("x.pdf"))
        raise AssertionError("no password accepted")
    except ValueError:
        pass


@test
def optimize_smaller():
    big = pymupdf.open()
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 1600, 1200), False)
    pix.set_rect(pix.irect, (200, 30, 30))
    for _ in range(3):
        pg = big.new_page()
        pg.insert_image(pg.rect, pixmap=pix)
        pg.insert_text((72, 72), "Scan " * 20)
    big.set_metadata({"title": "Secret title", "author": "Someone"})
    big.save(p("big.pdf"))
    doc = pymupdf.open(p("big.pdf"))
    before, after = docops.optimize(doc, p("small.pdf"), image_dpi=60, jpeg_quality=60, scrub=True)
    assert after < before * 0.5, (before, after)
    s = pymupdf.open(p("small.pdf"))
    assert len(s) == 3 and "Scan" in s[0].get_text()
    assert not (s.metadata.get("title") or "")
    docops.scrub_document(doc)
    assert not (doc.metadata.get("author") or "")


@test
def annotations_survive_temporary_pages():
    """doc[i] makes a temporary page; an annotation found through it must stay usable (PyMuPDF would crash)."""
    import gc
    d = pymupdf.open(SRC)
    docops.add_note(d[0], (100, 100), "x")
    a = docops.find_annot(d[0], (105, 105))
    gc.collect()
    gc.collect()
    assert a is not None and a.rect.width > 0
    b = docops.annot_by_xref(d[0], a.xref)
    gc.collect()
    assert b.rect.width > 0 and b.type[1] == "Text"


failed = [r for r in results if not r[1]]
print(f"\n{len(results) - len(failed)}/{len(results)} passed")
sys.exit(1 if failed else 0)
