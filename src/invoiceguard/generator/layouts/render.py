"""Draw an invoice as a one-page text PDF using a LayoutSpec."""

from decimal import Decimal
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas

from invoiceguard.domain import Invoice
from invoiceguard.generator.layouts.spec import LayoutSpec

PAGE_W, PAGE_H = A4
MARGIN = 40
CONTENT_W = PAGE_W - 2 * MARGIN
BOLD = {"Helvetica": "Helvetica-Bold", "Times-Roman": "Times-Bold", "Courier": "Courier-Bold"}
CELL_PAD = 3  # points between a cell border and its text
MIN_FONT_SIZE = 5.0  # shrink long cell text down to this instead of cutting it
SYNTHETIC_NOTICE = "Synthetic document generated for software testing. Not a real invoice."

# key → (header, width in points or 0 for the flexible column, right-aligned?)
COLUMNS: dict[str, tuple[str, int, bool]] = {
    "sno": ("S.No", 28, True),
    "desc": ("Description", 0, False),
    "hsn": ("HSN/SAC", 52, False),
    "qty": ("Qty", 36, True),
    "unit": ("Unit", 36, False),
    "rate": ("Rate", 62, True),
    "taxrate": ("GST %", 40, True),
    "amount": ("Amount", 74, True),
}


def format_amount(value: Decimal, indian: bool) -> str:
    """1,18,000.00 (Indian grouping) or 118,000.00 (international)."""
    sign = "-" if value < 0 else ""
    whole, frac = f"{abs(value):.2f}".split(".")
    if not indian or len(whole) <= 3:
        return f"{sign}{int(whole):,}.{frac}"
    head, tail = whole[:-3], whole[-3:]
    groups: list[str] = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return f"{sign}{','.join(groups)},{tail}.{frac}"


def _fmt_rate(rate: Decimal) -> str:
    return f"{rate.normalize():f}"


class _Writer:
    def __init__(self, canvas: Canvas, spec: LayoutSpec) -> None:
        self.c = canvas
        self.spec = spec
        self.size = spec.font_size
        self.leading = spec.font_size + (2 if spec.base == "dense" else 4)

    def text(
        self,
        x: float,
        y: float,
        s: str,
        bold: bool = False,
        size: float | None = None,
        align: str = "left",
    ) -> None:
        font = BOLD[self.spec.font] if bold else self.spec.font
        size = size or self.size
        self.c.setFont(font, size)
        width = self.c.stringWidth(s, font, size)
        if align == "right":
            x -= width
        elif align == "center":
            x -= width / 2
        self.c.drawString(x, y, s)

    def fit_size(self, s: str, width: float, bold: bool = False) -> float:
        """Font size at which `s` fits `width`. Text is never cut: the printed
        invoice must always match the ground truth exactly."""
        font = BOLD[self.spec.font] if bold else self.spec.font
        size = float(self.size)
        while size > MIN_FONT_SIZE and self.c.stringWidth(s, font, size) > width - 2 * CELL_PAD:
            size -= 0.5
        return size


def render_invoice_pdf(
    invoice: Invoice, spec: LayoutSpec, state_names: dict[str, str], path: Path
) -> None:
    c = Canvas(str(path), pagesize=A4, invariant=1)
    w = _Writer(c, spec)
    money = lambda v: spec.currency + format_amount(v, spec.indian_grouping)  # noqa: E731
    y = PAGE_H - MARGIN

    # Supplier header
    anchor = {"left": MARGIN, "center": PAGE_W / 2, "right": PAGE_W - MARGIN}[spec.header_align]
    w.text(
        anchor,
        y,
        invoice.supplier.name,
        bold=True,
        size=spec.font_size + 6,
        align=spec.header_align,
    )
    y -= w.leading + 6
    w.text(anchor, y, invoice.supplier.address, align=spec.header_align)
    y -= w.leading
    if invoice.supplier.gstin:
        w.text(
            anchor, y, f"{spec.labels['gstin']}: {invoice.supplier.gstin}", align=spec.header_align
        )
        y -= w.leading

    # Title
    y -= 10
    if spec.base == "modern":
        c.setFillGray(0.88)
        c.rect(MARGIN, y - 5, CONTENT_W, w.leading + 8, stroke=0, fill=1)
        c.setFillGray(0)
    w.text(PAGE_W / 2, y, spec.labels["title"], bold=True, size=spec.font_size + 3, align="center")
    if spec.base == "classic":
        c.rect(MARGIN, y - 5, CONTENT_W, w.leading + 8)
    y -= w.leading + 16

    # Buyer block and invoice details side by side
    buyer_lines = [spec.labels["buyer"] + ":", invoice.buyer.name, invoice.buyer.address]
    if invoice.buyer.gstin:
        buyer_lines.append(f"{spec.labels['gstin']}: {invoice.buyer.gstin}")
    meta_lines = [
        f"{spec.labels['number']} {invoice.number}",
        f"{spec.labels['date']}: {invoice.date.strftime(spec.date_format)}",
    ]
    if invoice.place_of_supply:
        name = state_names.get(invoice.place_of_supply, "")
        shown = {
            "name_code": f"{name} ({invoice.place_of_supply})",
            "name": name,
            "code": f"{invoice.place_of_supply}-{name}",
        }[spec.place_style]
        meta_lines.append(f"{spec.labels['place']}: {shown}")
    if invoice.po_number:
        meta_lines.append(f"{spec.labels['po']}: {invoice.po_number}")
    left, right = (
        (buyer_lines, meta_lines) if spec.buyer_side == "left" else (meta_lines, buyer_lines)
    )
    top = y
    for i, text_line in enumerate(left):
        w.text(
            MARGIN, top - i * w.leading, text_line, bold=(i == 0 and text_line is buyer_lines[0])
        )
    for i, text_line in enumerate(right):
        w.text(
            PAGE_W / 2 + 20,
            top - i * w.leading,
            text_line,
            bold=(i == 0 and text_line is buyer_lines[0]),
        )
    y = top - max(len(left), len(right)) * w.leading - 14

    # Line-item table
    fixed = sum(COLUMNS[k][1] for k in spec.columns)
    widths = {k: (COLUMNS[k][1] or CONTENT_W - fixed) for k in spec.columns}
    row_h = w.leading + 4

    def draw_row(values: dict[str, str], bold: bool = False) -> None:
        nonlocal y
        x = MARGIN
        for key in spec.columns:
            right_aligned = COLUMNS[key][2]
            value = values[key]
            size = w.fit_size(value, widths[key], bold)
            if right_aligned:
                w.text(x + widths[key] - CELL_PAD, y, value, bold=bold, size=size, align="right")
            else:
                w.text(x + CELL_PAD, y, value, bold=bold, size=size)
            if spec.border == "grid":
                c.rect(x, y - 4, widths[key], row_h, stroke=1, fill=0)
            x += widths[key]
        if spec.border == "lines":
            c.line(MARGIN, y - 4, MARGIN + CONTENT_W, y - 4)
        y -= row_h

    draw_row({k: COLUMNS[k][0] for k in spec.columns}, bold=True)
    for n, line in enumerate(invoice.lines, start=1):
        draw_row(
            {
                "sno": str(n),
                "desc": line.description,
                "hsn": line.hsn_sac or "",
                "qty": f"{line.quantity.normalize():f}",
                "unit": line.unit,
                "rate": format_amount(line.unit_price, spec.indian_grouping),
                "taxrate": _fmt_rate(line.tax_rate),
                "amount": format_amount(line.amount, spec.indian_grouping),
            }
        )

    # Totals
    y -= 10
    rates = {line.tax_rate for line in invoice.lines}
    single_rate = next(iter(rates)) if len(rates) == 1 else None
    totals = [(spec.labels["subtotal"], invoice.subtotal)]
    for name, amount, share in (
        ("CGST", invoice.cgst, 2),
        ("SGST", invoice.sgst, 2),
        ("IGST", invoice.igst, 1),
    ):
        if amount:
            suffix = f" @ {_fmt_rate(single_rate / share)}%" if single_rate is not None else ""
            totals.append((name + suffix, amount))
    if invoice.round_off:
        totals.append((spec.labels["round_off"], invoice.round_off))
    totals.append((spec.labels["total"], invoice.total))
    label_x, value_x = (
        (PAGE_W / 2 + 20, PAGE_W - MARGIN)
        if spec.totals_side == "right"
        else (MARGIN, PAGE_W / 2 - 20)
    )
    for i, (label, amount) in enumerate(totals):
        last = i == len(totals) - 1
        w.text(label_x, y, label, bold=last)
        w.text(value_x, y, money(amount), bold=last, align="right")
        y -= w.leading

    # Footer
    w.text(MARGIN, MARGIN + 14, "This is a computer generated invoice.", size=spec.font_size - 1)
    w.text(MARGIN, MARGIN, SYNTHETIC_NOTICE, size=spec.font_size - 1)
    c.showPage()
    c.save()
