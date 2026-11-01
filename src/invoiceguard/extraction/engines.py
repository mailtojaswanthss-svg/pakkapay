"""OCR / text engines. Each returns a `Page`: words plus phrases (segments).

- pdfplumber: exact text and positions from text PDFs (confidence 1.0)
- paddle: PaddleOCR PP-OCR on images (line-level boxes with scores)
- tesseract: Tesseract on images (word-level boxes); the baseline

Two levels, because they need different grouping:
- `words` go to the table parser, which assigns each word to a column, so
  neighbouring columns never merge whatever the font.
- `segments` (words joined into phrases) go to the label/value mapper. The
  join gap scales with font size: a monospaced font has much wider spaces.
"""

import os
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

from PIL import Image

from invoiceguard.extraction.schema import Segment, merge_segments
from invoiceguard.settings import EnvSettings

MIN_GAP = 0.006  # fraction of page width
GAP_PER_HEIGHT = 0.8  # join words closer than 0.8 × their text height
TESSERACT_MIN_CONF = 0  # Tesseract marks non-words with -1


@dataclass(frozen=True)
class Page:
    words: list[Segment]
    segments: list[Segment]


def _lines(words: list[Segment]) -> list[list[Segment]]:
    lines: list[list[Segment]] = []
    for word in sorted(words, key=lambda w: (w.yc, w.x0)):
        for line in lines:
            ref = line[0]
            overlap = min(ref.y1, word.y1) - max(ref.y0, word.y0)
            if overlap > 0.5 * min(ref.y1 - ref.y0, word.y1 - word.y0):
                line.append(word)
                break
        else:
            lines.append([word])
    return [sorted(line, key=lambda w: w.x0) for line in lines]


def group_words(words: list[Segment], aspect: float) -> list[Segment]:
    """Join words into phrases: same text line and closer than a font-relative gap.

    `aspect` is page height / page width, to compare text height with x gaps.
    """
    segments: list[Segment] = []
    for line in _lines(words):
        current = [line[0]]
        for word in line[1:]:
            prev = current[-1]
            height = max(prev.y1 - prev.y0, word.y1 - word.y0) * aspect
            if word.x0 - prev.x1 > max(MIN_GAP, GAP_PER_HEIGHT * height):
                segments.append(merge_segments(current))
                current = [word]
            else:
                current.append(word)
        segments.append(merge_segments(current))
    return sorted(segments, key=lambda s: (round(s.yc, 3), s.x0))


def pdf_text_page(path: Path) -> Page:
    import pdfplumber

    with pdfplumber.open(path) as pdf:
        page = pdf.pages[0]
        width, height = float(page.width), float(page.height)
        words = [
            Segment(
                text=w["text"],
                x0=w["x0"] / width,
                x1=w["x1"] / width,
                y0=w["top"] / height,
                y1=w["bottom"] / height,
                conf=1.0,
            )
            for w in page.extract_words(keep_blank_chars=False, use_text_flow=False)
        ]
    return Page(words, group_words(words, height / width))


@cache
def _paddle_engine() -> Any:
    from invoiceguard.extraction.gpu import prepare_cuda_dlls

    prepare_cuda_dlls()
    os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
    from paddleocr import PaddleOCR

    return PaddleOCR(
        lang="en",
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
    )


def paddle_page(path: Path) -> Page:
    """PaddleOCR boxes are already phrases; they serve as both words and segments."""
    with Image.open(path) as img:
        width, height = img.size
    result = _paddle_engine().predict(str(path))[0]
    boxes = sorted(
        (
            Segment(
                text=text,
                x0=box[0] / width,
                y0=box[1] / height,
                x1=box[2] / width,
                y1=box[3] / height,
                conf=float(score),
            )
            for text, score, box in zip(
                result["rec_texts"], result["rec_scores"], result["rec_boxes"], strict=True
            )
            if text.strip()
        ),
        key=lambda s: (round(s.yc, 3), s.x0),
    )
    return Page(boxes, boxes)


def tesseract_page(path: Path) -> Page:
    import pytesseract

    cmd = EnvSettings().tesseract_cmd
    if cmd:
        pytesseract.pytesseract.tesseract_cmd = cmd
    with Image.open(path) as img:
        width, height = img.size
        data = pytesseract.image_to_data(img, output_type=pytesseract.Output.DICT)
    words = [
        Segment(
            text=text,
            x0=left / width,
            y0=top / height,
            x1=(left + w) / width,
            y1=(top + h) / height,
            conf=max(0.0, min(1.0, float(conf) / 100)),
        )
        for text, left, top, w, h, conf in zip(
            data["text"],
            data["left"],
            data["top"],
            data["width"],
            data["height"],
            data["conf"],
            strict=True,
        )
        if text.strip() and float(conf) >= TESSERACT_MIN_CONF
    ]
    return Page(words, group_words(words, height / width))


ENGINES = {"pdf_text": pdf_text_page, "paddle": paddle_page, "tesseract": tesseract_page}
