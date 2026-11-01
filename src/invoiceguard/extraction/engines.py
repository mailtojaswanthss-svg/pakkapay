"""OCR / text engines. Each returns a `Page`: words plus phrases (segments).

- pdfplumber: exact text and positions from text PDFs (confidence 1.0)
- paddle: PaddleOCR PP-OCR on images (line-level boxes, split into words)
- tesseract: Tesseract on images (word-level boxes); the baseline

Two levels, because they need different grouping:
- `words` go to the table parser, which assigns each word to a column, so
  neighbouring columns never merge whatever the font.
- `segments` (words joined into phrases) go to the label/value mapper. The
  join gap scales with font size: a monospaced font has much wider spaces.
"""

import os
import re
import statistics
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


GLUED_CODE = re.compile(r"^(\d{4,})([A-Za-z].*)$")  # "3923Plastic" -> "3923", "Plastic"
MAX_SKEW = 0.1  # ignore implausible slopes (vertical text, noise)


def _skew(polys: list[Any]) -> float:
    """Median slope (dy/dx in pixels) of the text lines' top edges."""
    slopes = []
    for poly in polys:
        (x0, y0), (x1, y1) = poly[0], poly[1]
        if x1 - x0 > 0 and abs((y1 - y0) / (x1 - x0)) < MAX_SKEW:
            slopes.append((y1 - y0) / (x1 - x0))
    return statistics.median(slopes) if slopes else 0.0


def _tokens(text: str) -> list[tuple[str, int]]:
    """Words and their character offsets, splitting glued codes like "3923Plastic"."""
    out: list[tuple[str, int]] = []
    start = 0
    for word in text.split(" "):
        glued = GLUED_CODE.match(word)
        if glued:
            out += [(glued.group(1), start), (glued.group(2), start + len(glued.group(1)))]
        elif word:
            out.append((word, start))
        start += len(word) + 1
    return out


def split_line_box(box: Segment) -> list[Segment]:
    """Approximate word boxes inside a line box, by character position.

    PaddleOCR returns one box per text line, so neighbouring table cells
    ("1 2523 Cement bag") arrive as one box. Splitting by character offset is
    exact enough for the column assigner, which only needs each word's x-range.
    """
    tokens = _tokens(box.text)
    if len(tokens) < 2:
        return [box]
    per_char = (box.x1 - box.x0) / max(len(box.text), 1)
    return [
        box.model_copy(
            update={
                "text": word,
                "x0": box.x0 + start * per_char,
                "x1": box.x0 + (start + len(word)) * per_char,
            }
        )
        for word, start in tokens
    ]


def paddle_page(path: Path) -> Page:
    """PaddleOCR boxes are phrases (segments); split into words for the table parser."""
    with Image.open(path) as img:
        width, height = img.size
    result = _paddle_engine().predict(str(path))[0]
    # Straighten slightly rotated scans: shift each box by the page skew so one
    # table row stays on one line from left to right.
    slope = _skew(list(result["rec_polys"]))

    def straight(y: float, box: Any) -> float:
        return float(y - slope * (box[0] + box[2]) / 2) / height

    boxes = sorted(
        (
            Segment(
                text=text,
                x0=box[0] / width,
                y0=straight(box[1], box),
                x1=box[2] / width,
                y1=straight(box[3], box),
                conf=float(score),
            )
            for text, score, box in zip(
                result["rec_texts"], result["rec_scores"], result["rec_boxes"], strict=True
            )
            if text.strip()
        ),
        key=lambda s: (round(s.yc, 3), s.x0),
    )
    return Page([w for box in boxes for w in split_line_box(box)], boxes)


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
