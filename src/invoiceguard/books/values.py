"""Read one amount, date or place from a real file. Never guess: raise ValueError instead.

Files typed by people and saved by Excel hold `1,23,456.50`, `₹ 500`, `03/04/2026`
and `1.23E+11`. Each is read one way only, or refused with a reason a person can act on.
"""

import re
from collections.abc import Collection
from datetime import date, datetime
from decimal import Decimal

from invoiceguard.domain import PAISE_PER_RUPEE, Paise

NOT_GIVEN = "not given"  # a blank would not survive being saved and read back

# Day first, as Indian books and the GST portal write it.
DATE_FORMATS = ("%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%Y-%m-%d", "%d-%b-%Y", "%d %b %Y", "%d-%b-%y")
_AMOUNT = re.compile(r"\d{1,12}(\.\d+)?")  # refuses signs, NaN, exponents and absurd sizes
_CURRENCY = re.compile(r"^(₹|rs\.?|inr)", re.IGNORECASE)
_EXCEL_NUMBER = re.compile(r"\d(\.\d+)?E\+?\d+", re.IGNORECASE)
_MONTH_YEAR = re.compile(r"(0[1-9]|1[0-2])(20\d\d)")


def paise(value: object) -> Paise:
    """Rupees as written, to paise. Blank is zero. Part of a paisa is refused, not rounded."""
    text = "" if value is None else str(value).strip()
    text = _CURRENCY.sub("", text).replace(",", "").strip()
    if text in ("", "-"):
        return 0
    if not _AMOUNT.fullmatch(text):
        raise ValueError(f"{value!r} is not an amount of zero or more")
    exact = Decimal(text) * PAISE_PER_RUPEE
    if exact != int(exact):
        raise ValueError(f"{value!r} has more than two decimal places")
    return int(exact)


def day(value: object) -> date:
    text = "" if value is None else str(value).strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"{text!r} is not a date like 03-04-2026 (day first)")


def month(value: object) -> str:
    """The portal's `042026` to our `2026-04`."""
    found = _MONTH_YEAR.fullmatch(str(value or "").strip())
    if not found:
        raise ValueError(f"{value!r} is not a month like 042026")
    return f"{found[2]}-{found[1]}"


def state(value: object, known: Collection[str], default: str) -> str:
    """`33`, `33-Tamil Nadu` or a lost leading zero (`9`). Blank means the buyer's own state."""
    text = str(value or "").strip()
    if not text:
        return default
    digits = re.match(r"\d{1,2}(?!\d)", text)
    code = digits.group().zfill(2) if digits else ""
    if code not in known:
        raise ValueError(f"{text!r} does not start with a state code like 33")
    return code


def document_number(value: object) -> str:
    text = str(value if value is not None else "").strip()
    if not any(c.isalnum() for c in text):
        raise ValueError("the document number is empty")
    if _EXCEL_NUMBER.fullmatch(text):
        raise ValueError(f"{text!r}: Excel shortened this number. Format the column as Text")
    return text
