"""Text recognition (OCR) for scanned pages.

Uses the operating system's own engine so nothing extra has to be installed:
  - macOS:   Apple Vision (VNRecognizeTextRequest), many languages, automatic language detection
  - Windows: Windows.Media.Ocr, for the OCR languages installed in Windows
  - anywhere: Tesseract, if it is installed (found through PyMuPDF)

Every engine returns words with boxes in *pixels of the image that was recognised*:
    [(text, x0, y0, x1, y1), ...]   (origin top-left)
"""
import asyncio
import sys

import pymupdf

AUTO = "auto"


class OcrUnavailable(Exception):
    pass


# ───────────────────────────── macOS: Apple Vision ─────────────────────────────

def _vision_languages():
    import Vision
    req = Vision.VNRecognizeTextRequest.alloc().init()
    langs, _err = req.supportedRecognitionLanguagesAndReturnError_(None)
    return list(langs or [])


def _utf16_len(s):
    return len(s.encode("utf-16-le")) // 2


def _vision_recognize(png, language):
    import Foundation
    import Vision

    data = Foundation.NSData.dataWithBytes_length_(png, len(png))
    handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(data, None)
    req = Vision.VNRecognizeTextRequest.alloc().init()
    req.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
    req.setUsesLanguageCorrection_(True)
    if language and language != AUTO:
        req.setRecognitionLanguages_([language])
    elif hasattr(req, "setAutomaticallyDetectsLanguage_"):
        req.setAutomaticallyDetectsLanguage_(True)
    ok, err = handler.performRequests_error_([req], None)
    if not ok:
        raise RuntimeError(f"Apple Vision could not read the image: {err}")
    pix = pymupdf.Pixmap(png)
    W, H = pix.width, pix.height
    words = []
    for obs in req.results() or []:
        cands = obs.topCandidates_(1)
        if not cands:
            continue
        cand = cands[0]
        text = str(cand.string())
        pos = 0
        for part in text.split(" "):
            if part:
                # Foundation ranges count UTF-16 units, Python counts code points
                rng = Foundation.NSMakeRange(_utf16_len(text[:pos]), _utf16_len(part))
                box, _ = cand.boundingBoxForRange_error_(rng, None)
                if box is not None:
                    b = box.boundingBox()                      # normalised, origin bottom-left
                    words.append((part, b.origin.x * W, (1 - b.origin.y - b.size.height) * H,
                                  (b.origin.x + b.size.width) * W, (1 - b.origin.y) * H))
            pos += len(part) + 1
    return words


# ───────────────────────────── Windows: Windows.Media.Ocr ─────────────────────────────

def _win_engine(language):
    from winrt.windows.globalization import Language
    from winrt.windows.media.ocr import OcrEngine
    if language and language != AUTO:
        eng = OcrEngine.try_create_from_language(Language(language))
    else:
        eng = OcrEngine.try_create_from_user_profile_languages()
    if eng is None:
        raise OcrUnavailable("Windows has no OCR language installed. Add one in Settings → Time & language → "
                             "Language & region.")
    return eng


def _win_languages():
    from winrt.windows.media.ocr import OcrEngine
    return [l.language_tag for l in OcrEngine.available_recognizer_languages]


def _win_recognize(png, language):
    from winrt.windows.graphics.imaging import BitmapDecoder
    from winrt.windows.storage.streams import DataWriter, InMemoryRandomAccessStream

    engine = _win_engine(language)

    async def run():
        stream = InMemoryRandomAccessStream()
        writer = DataWriter(stream)
        writer.write_bytes(bytearray(png))
        await writer.store_async()
        await writer.flush_async()
        writer.detach_stream()
        stream.seek(0)
        decoder = await BitmapDecoder.create_async(stream)
        bitmap = await decoder.get_software_bitmap_async()
        return await engine.recognize_async(bitmap)

    result = asyncio.run(run())
    words = []
    for line in result.lines:
        for w in line.words:
            r = w.bounding_rect
            words.append((w.text, r.x, r.y, r.x + r.width, r.y + r.height))
    return words


# ───────────────────────────── Tesseract (through PyMuPDF) ─────────────────────────────

def _tesseract_ready():
    try:
        return bool(pymupdf.get_tessdata())
    except Exception:
        return False


def _tesseract_recognize(png, language):
    pix = pymupdf.Pixmap(png)
    doc = pymupdf.open()
    page = doc.new_page(width=pix.width, height=pix.height)
    page.insert_image(page.rect, stream=png)
    tp = page.get_textpage_ocr(language=(language if language and language != AUTO else "eng"), dpi=72, full=True)
    return [(w[4], w[0], w[1], w[2], w[3]) for w in tp.extractWORDS()]


# ───────────────────────────── public interface ─────────────────────────────

def engines():
    """Names of the usable engines, best first."""
    found = []
    if sys.platform == "darwin":
        try:
            import Vision  # noqa: F401
            found.append("vision")
        except Exception:
            pass
    if sys.platform == "win32":
        try:
            if _win_languages():
                found.append("windows")
        except Exception:
            pass
    if _tesseract_ready():
        found.append("tesseract")
    return found


ENGINE_LABEL = {"vision": "Apple Vision", "windows": "Windows OCR", "tesseract": "Tesseract"}


def languages(engine):
    """[(label, code)] for the engine, with automatic detection first where the engine supports it."""
    try:
        if engine == "vision":
            return [("Detect automatically", AUTO)] + [(code, code) for code in _vision_languages()]
        if engine == "windows":
            return [("Windows default languages", AUTO)] + [(c, c) for c in _win_languages()]
        if engine == "tesseract":
            return [("English", "eng")]
    except Exception:
        pass
    return [("Detect automatically", AUTO)]


def recognize(png, engine=None, language=AUTO):
    """OCR one PNG image. Returns [(text, x0, y0, x1, y1)] in image pixels."""
    avail = engines()
    if not avail:
        raise OcrUnavailable(
            "No text recognition engine is available. macOS and Windows include one; on other systems install "
            "Tesseract.")
    engine = engine if engine in avail else avail[0]
    fn = {"vision": _vision_recognize, "windows": _win_recognize, "tesseract": _tesseract_recognize}[engine]
    return fn(png, language)


def recognize_page(page, engine=None, language=AUTO, dpi=300):
    """OCR a page as the user sees it. Returns (words, dpi) with word boxes in pixels at that dpi."""
    pix = page.get_pixmap(dpi=dpi, alpha=False)
    return recognize(pix.tobytes("png"), engine, language), dpi


def page_has_text(page):
    return bool(page.get_text("text").strip())


def looks_scanned(page):
    """A page with no selectable text whose content is mostly a picture."""
    if page_has_text(page):
        return False
    try:
        area = page.rect.get_area()
        return any(pymupdf.Rect(page.get_image_bbox(i)).get_area() > 0.4 * area for i in page.get_images(full=True))
    except Exception:
        return bool(page.get_images())


def selftest():
    """For `--ocr-check`: recognise a generated picture and report what the engine returned."""
    d = pymupdf.open()
    p = d.new_page(width=400, height=120)
    p.insert_text((20, 60), "Hello OCR 4711", fontsize=36)
    words, _ = recognize_page(p, dpi=200)
    return engines(), [w[0] for w in words]
