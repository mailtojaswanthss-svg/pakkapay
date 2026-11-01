"""Map text segments to invoice fields: header fields, totals and line items.

Works the same for every engine. The label dictionary covers common real-world
wording, not only what our generator prints, so it isn't tuned to our own data.
"""

import datetime as dt
import difflib
import re
from collections.abc import Callable, Collection
from decimal import Decimal, InvalidOperation
from typing import TypeVar

from invoiceguard.extraction.engines import group_words
from invoiceguard.extraction.gstin_repair import REPAIRED_CONFIDENCE, repair_gstin
from invoiceguard.extraction.schema import (
    ExtractedInvoice,
    ExtractedLine,
    FieldValue,
    Segment,
    merge_segments,
)

T = TypeVar("T")

LABELS: dict[str, tuple[str, ...]] = {
    "invoice_number": (
        "tax invoice no",
        "invoice number",
        "invoice no",
        "invoice #",
        "inv. no",
        "inv no",
        "inv #",
        "bill number",
        "bill no",
    ),
    "invoice_date": ("invoice date", "inv. date", "inv date", "bill date", "dated", "date"),
    "place_of_supply": ("place of supply", "pos"),
    "po_number": (
        "buyer's order no",
        "buyers order no",
        "your order no",
        "purchase order no",
        "po number",
        "po no",
        "po ref",
        "p.o. no",
        "order no",
    ),
    "buyer": ("billed to", "bill to", "sold to", "buyer", "customer"),
    "gstin": ("gstin/uin", "gstin", "gst no", "gst number", "gstn"),
    "subtotal": (
        "total before tax",
        "taxable amount",
        "taxable value",
        "assessable value",
        "sub total",
        "subtotal",
    ),
    "round_off": ("round off", "round-off", "rounding", "r/o"),
    "total": (
        "amount payable",
        "invoice total",
        "grand total",
        "total amount",
        "net amount",
        "total",
    ),
    "cgst": ("cgst",),
    "sgst": ("sgst", "utgst"),
    "igst": ("igst",),
}
TOTAL_KEYS = ("subtotal", "cgst", "sgst", "igst", "round_off", "total")
TABLE_HEADERS: dict[str, tuple[str, ...]] = {
    "sno": ("s.no", "s. no", "sr. no", "sl. no", "sno", "#"),
    "desc": ("description", "particulars", "item", "items"),
    "hsn": ("hsn/sac", "hsn / sac", "hsn", "sac", "hsn code"),
    "qty": ("qty", "quantity"),
    "unit": ("unit", "uom"),
    "rate": ("rate", "unit price", "price"),
    # "gst" alone also catches OCR misreading the % sign ("GST 8").
    "taxrate": ("gst %", "gst%", "gst rate", "tax %", "tax rate", "gst"),
    "amount": ("amount", "value"),
}
MIN_HEADER_COLUMNS = 3
A4_ASPECT = 842 / 595  # page height / width, for font-relative word gaps in table rows
LINE_TOLERANCE = 0.006  # fraction of page height for "same text line"
BUYER_BLOCK_DEPTH = 0.15  # how far below the buyer label its GSTIN can be
BUYER_BLOCK_DX = 0.08
SEPARATORS = " :#.-"
CURRENCY = re.compile(r"(?i)\b(?:rs\.?|inr)\s*|₹")
AMOUNT = re.compile(r"-?\d[\d,]*(?:\.\d+)?")
DATE_PATTERNS = (
    (re.compile(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})\b"), "dmy"),
    (re.compile(r"\b(\d{1,2})\s+([A-Za-z]{3,9})\.?\s+(\d{4})\b"), "dMy"),
)
GSTIN_LIKE = re.compile(r"[0-9A-Z]{15}")


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


# Every label of every field, longest first, so "Total before tax" is a subtotal,
# never a total, and "Invoice Total" is a total, never an invoice number.
ALL_LABELS = sorted(
    ((key, label) for key, labels in LABELS.items() for label in labels),
    key=lambda kl: len(kl[1]),
    reverse=True,
)


def classify(text: str) -> tuple[str, str] | None:
    """Return (field key, rest of the text) if `text` starts with a known label."""
    t = norm(text)
    for key, label in ALL_LABELS:
        if t.startswith(label) and (len(t) == len(label) or not t[len(label)].isalnum()):
            return key, text.strip()[len(label) :].strip(SEPARATORS)
    return None


def match_label(text: str, key: str) -> str | None:
    """The rest of `text` if it starts with a label of field `key` (and no longer label wins)."""
    found = classify(text)
    return found[1] if found and found[0] == key else None


def parse_amount(text: str) -> Decimal | None:
    cleaned = CURRENCY.sub("", text).replace(" ", "")
    match = AMOUNT.fullmatch(cleaned)
    if not match:
        return None
    try:
        return Decimal(match.group(0).replace(",", ""))
    except InvalidOperation:
        return None


def parse_date(text: str) -> dt.date | None:
    for pattern, kind in DATE_PATTERNS:
        m = pattern.search(text)
        if not m:
            continue
        try:
            if kind == "dmy":
                return dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
            month = dt.datetime.strptime(m.group(2)[:3].title(), "%b").month
            return dt.date(int(m.group(3)), month, int(m.group(1)))
        except ValueError:
            continue
    return None


def parse_state(text: str, state_names: dict[str, str]) -> str | None:
    codes: list[str] = re.findall(r"\b(\d{2})\b", text)
    for code in codes:
        if code in state_names:
            return code
    by_name = {norm(name): code for code, name in state_names.items()}
    cleaned = norm(re.sub(r"[^A-Za-z ]", " ", text))
    for name, code in by_name.items():
        if name and name in cleaned:
            return code
    close = difflib.get_close_matches(cleaned, list(by_name), n=1, cutoff=0.75)
    return by_name[close[0]] if close else None


def same_line(a: Segment, b: Segment) -> bool:
    return abs(a.yc - b.yc) <= max(LINE_TOLERANCE, 0.5 * (a.y1 - a.y0))


def right_neighbours(seg: Segment, segments: list[Segment]) -> list[Segment]:
    return sorted(
        (s for s in segments if s is not seg and same_line(s, seg) and s.x0 >= seg.x1 - 0.005),
        key=lambda s: s.x0,
    )


def find_value[T](
    segments: list[Segment],
    key: str,
    parse: Callable[[str], T | None],
    below_y: float = -1.0,
    prefer_right: bool = False,
) -> FieldValue[T]:
    """Find `key`'s label, then parse the rest of its segment or the text to its right."""
    for seg in segments:
        if seg.yc < below_y:
            continue
        rest = match_label(seg.text, key)
        if rest is None:
            continue
        neighbours = right_neighbours(seg, segments)
        tries: list[tuple[str, float]] = []
        if rest:
            tries.append((rest, seg.conf))
        tries += [(n.text, min(seg.conf, n.conf)) for n in neighbours]
        if prefer_right and rest and neighbours:  # "CGST @ 9%", then the amount on the right
            tries.insert(0, (neighbours[-1].text, min(seg.conf, neighbours[-1].conf)))
        for raw, conf in tries:
            value = parse(raw)
            if value is not None:
                return FieldValue[T](value=value, confidence=conf, raw=raw)
    return FieldValue[T]()


def _text(raw: str) -> str | None:
    return raw.strip() or None


def _gstin_candidates(segments: list[Segment]) -> list[tuple[Segment, str, float]]:
    found = []
    for seg in segments:
        rest = match_label(seg.text, "gstin")
        if rest is None:
            continue
        raw, conf = rest, seg.conf
        if not raw:
            neighbours = right_neighbours(seg, segments)
            if not neighbours:
                continue
            raw, conf = neighbours[0].text, min(seg.conf, neighbours[0].conf)
        found.append((seg, raw, conf))
    return found


def _gstin_value(raw: str, conf: float, from_ocr: bool, states: Collection[str]) -> FieldValue[str]:
    cleaned = "".join(ch for ch in raw.upper() if ch.isalnum())
    if not from_ocr:  # exact text: report exactly what is printed; rules judge validity
        return FieldValue[str](value=cleaned, confidence=conf, raw=raw)
    repair = repair_gstin(cleaned, states)
    if repair.gstin is None:
        return FieldValue[str](value=cleaned, confidence=min(conf, 0.5), raw=raw, note=repair.note)
    if repair.changed:
        return FieldValue[str](
            value=repair.gstin,
            confidence=min(conf, REPAIRED_CONFIDENCE),
            raw=raw,
            note=f"gstin repaired: {repair.note}",
        )
    return FieldValue[str](value=repair.gstin, confidence=conf, raw=raw)


def assign_gstins(
    segments: list[Segment], from_ocr: bool, states: Collection[str]
) -> tuple[FieldValue[str], FieldValue[str]]:
    """Return (supplier, buyer). The buyer's GSTIN sits under the buyer label."""
    candidates = _gstin_candidates(segments)
    buyer_label = next((s for s in segments if match_label(s.text, "buyer") is not None), None)
    buyer = None
    if buyer_label is not None:
        in_block = [
            c
            for c in candidates
            if 0 < c[0].yc - buyer_label.yc <= BUYER_BLOCK_DEPTH
            and abs(c[0].x0 - buyer_label.x0) <= BUYER_BLOCK_DX
        ]
        buyer = min(in_block, key=lambda c: c[0].yc, default=None)
    others = sorted((c for c in candidates if c is not buyer), key=lambda c: c[0].yc)
    supplier = others[0] if others else None
    as_value = lambda c: _gstin_value(c[1], c[2], from_ocr, states) if c else FieldValue[str]()  # noqa: E731
    return as_value(supplier), as_value(buyer)


def supplier_name(segments: list[Segment]) -> FieldValue[str]:
    """The supplier name is the biggest text near the top of the page."""
    top = [s for s in segments if s.y1 < 0.2 and len(s.text) > 2]
    if not top:
        return FieldValue[str]()
    biggest = max(top, key=lambda s: (s.y1 - s.y0, -s.y0))
    return FieldValue[str](value=biggest.text.strip(), confidence=biggest.conf, raw=biggest.text)


def _lines(segments: list[Segment]) -> list[list[Segment]]:
    lines: list[list[Segment]] = []
    for seg in sorted(segments, key=lambda s: s.yc):
        if lines and same_line(lines[-1][0], seg):
            lines[-1].append(seg)
        else:
            lines.append([seg])
    return [sorted(line, key=lambda s: s.x0) for line in lines]


def _header_key(text: str) -> str | None:
    t = norm(text)
    for key, names in TABLE_HEADERS.items():
        if t in names:
            return key
    return None


def _header_columns(line: list[Segment]) -> list[tuple[str, Segment]]:
    """Header names found word by word, longest first ("Unit Price", "GST %", "Qty")."""
    columns: list[tuple[str, Segment]] = []
    i = 0
    while i < len(line):
        for span in (3, 2, 1):
            part = line[i : i + span]
            key = _header_key(" ".join(w.text for w in part)) if len(part) == span else None
            if key:
                columns.append((key, merge_segments(part)))
                i += span
                break
        else:
            i += 1
    return columns


def _overlap(a: Segment, b: Segment) -> float:
    return min(a.x1, b.x1) - max(a.x0, b.x0)


def _best_column(seg: Segment, columns: list[tuple[str, Segment]]) -> str:
    """The column whose header overlaps `seg` most; else the nearest header centre."""
    best = max(columns, key=lambda kc: (_overlap(kc[1], seg), -abs(kc[1].xc - seg.xc)))
    if _overlap(best[1], seg) > 0:
        return best[0]
    return min(columns, key=lambda kc: abs(kc[1].xc - seg.xc))[0]


def _cell(row: list[Segment], columns: list[tuple[str, Segment]]) -> dict[str, Segment]:
    """Assign a table row's words to columns.

    Whole phrases move together ("Management consulting services" stays in
    Description even where it runs past the header). A phrase that sits under
    two headers (e.g. "1 Job" in a tight monospaced table) is split by word, and
    so is a run of numbers ("18,761.74 18"): each number is its own cell.
    """
    parts: dict[str, list[Segment]] = {}
    for phrase in group_words(row, A4_ASPECT):
        hits = {key for key, header in columns if _overlap(header, phrase) > 0}
        tokens = phrase.text.split()
        all_numbers = len(tokens) > 1 and all(_decimal(t) is not None for t in tokens)
        if len(hits) > 1 or all_numbers:
            for word in (w for w in row if phrase.x0 <= w.xc <= phrase.x1):
                parts.setdefault(_best_column(word, columns), []).append(word)
        else:
            key = hits.pop() if hits else _best_column(phrase, columns)
            parts.setdefault(key, []).append(phrase)
    return {key: merge_segments(sorted(segs, key=lambda s: s.x0)) for key, segs in parts.items()}


def _decimal(text: str) -> Decimal | None:
    return parse_amount(text.replace("%", ""))


def line_items(words: list[Segment]) -> tuple[list[ExtractedLine], float]:
    """Return the table rows and the y where the table ends.

    Works on words, not phrases: header names and cells are matched word by
    word, so neighbouring columns never merge whatever the font.
    """
    word_lines = _lines(words)
    for line in word_lines:
        columns = _header_columns(line)
        if len({k for k, _ in columns}) < MIN_HEADER_COLUMNS:
            continue
        rows: list[ExtractedLine] = []
        header_y = max(s.y1 for s in line)
        end_y = header_y
        for row in (w for w in word_lines if w[0].yc > header_y):
            text = " ".join(s.text for s in row)
            if any(
                match_label(text, k) is not None or match_label(s.text, k) is not None
                for s in row
                for k in TOTAL_KEYS
            ):
                break
            cells = _cell(row, columns)
            if "amount" not in cells and "desc" not in cells:
                continue

            def field(
                key: str, parse: Callable[[str], T | None], cells: dict[str, Segment] = cells
            ) -> FieldValue[T]:
                seg = cells.get(key)
                value = parse(seg.text) if seg else None
                return FieldValue[T](
                    value=value,
                    confidence=seg.conf if seg and value is not None else 0.0,
                    raw=seg.text if seg else None,
                )

            rows.append(
                ExtractedLine(
                    description=field("desc", _text),
                    hsn_sac=field("hsn", lambda t: re.sub(r"[^0-9]", "", t) or None),
                    quantity=field("qty", _decimal),
                    unit_price=field("rate", parse_amount),
                    tax_rate=field("taxrate", _decimal),
                    amount=field("amount", parse_amount),
                )
            )
            end_y = max(s.y1 for s in row)
        return rows, end_y
    return [], 0.0


def map_fields(
    words: list[Segment],
    segments: list[Segment],
    engine: str,
    state_names: dict[str, str],
    from_ocr: bool,
) -> ExtractedInvoice:
    lines, table_end = line_items(words)
    supplier_gstin, buyer_gstin = assign_gstins(segments, from_ocr, set(state_names))
    result = ExtractedInvoice(
        engine=engine,
        supplier_name=supplier_name(segments),
        supplier_gstin=supplier_gstin,
        buyer_gstin=buyer_gstin,
        invoice_number=find_value(segments, "invoice_number", _text),
        invoice_date=find_value(segments, "invoice_date", parse_date),
        place_of_supply=find_value(
            segments, "place_of_supply", lambda t: parse_state(t, state_names)
        ),
        po_number=find_value(segments, "po_number", _text),
        lines=lines,
    )
    for key in TOTAL_KEYS:
        setattr(
            result,
            key,
            find_value(segments, key, parse_amount, below_y=table_end, prefer_right=True),
        )
    return result
