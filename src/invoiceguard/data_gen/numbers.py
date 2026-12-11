"""Invoice-number formats, and the typos planted between the books and GSTR-2B.

The typo is in the buyer's register (a data-entry slip); GSTR-2B keeps what the
supplier actually issued. `seen` typos appear in every batch. `unseen` typos
appear only in the held-out batch, so the evaluation can show whether the
system handles forms it was never tuned on (PLAN.md, Part 0 #7).
"""

import random
import re
from collections.abc import Callable

N_STYLES = 4
_DIGIT_RUN = re.compile(r"\d+")

Typo = Callable[[str, random.Random], str | None]


def financial_year(period: str) -> str:
    """'2026-04' -> '26-27'. Indian financial years run April to March."""
    year, month = (int(part) for part in period.split("-"))
    start = year if month >= 4 else year - 1
    return f"{start % 100:02d}-{(start + 1) % 100:02d}"


def format_number(style: int, prefix: str, seq: int, fy: str) -> str:
    if style == 0:
        return f"INV-{seq:04d}"
    if style == 1:
        return f"{prefix}/{fy}/{seq:03d}"
    if style == 2:
        return f"{prefix}{seq:05d}"
    return f"{seq:04d}/{fy}"


def loose_key(number: str) -> str:
    """Upper-case letters and digits only, leading zeros dropped from each digit run.

    Used here only to keep planted typos from colliding with another real
    invoice number of the same vendor.
    """
    cleaned = re.sub(r"[^0-9A-Z]", "", number.upper())
    return _DIGIT_RUN.sub(lambda m: m.group().lstrip("0") or "0", cleaned)


def _last_run(number: str) -> re.Match[str] | None:
    runs = list(_DIGIT_RUN.finditer(number))
    return runs[-1] if runs else None


# --- seen typos -----------------------------------------------------------


def separator_or_case(number: str, rng: random.Random) -> str | None:
    """'INV-0042' -> 'inv0042'; 'ABC/26-27/042' -> 'abc-26-27-042'."""
    changed = number.lower()
    changed = changed.replace("/", "-") if "/" in changed else changed.replace("-", "")
    return changed if changed != number else None


def leading_zero_dropped(number: str, rng: random.Random) -> str | None:
    """'INV-0042' -> 'INV-042'."""
    runs = [m for m in _DIGIT_RUN.finditer(number) if len(m.group()) > 1 and m.group()[0] == "0"]
    if not runs:
        return None
    run = rng.choice(runs)
    return number[: run.start()] + number[run.start() + 1 :]


def letter_for_digit(number: str, rng: random.Random) -> str | None:
    """A 0 typed as the letter O, or a 1 as the letter I: 'INV-0042' -> 'INV-O042'."""
    swaps = {"0": "O", "1": "I"}
    positions = [i for i, c in enumerate(number) if c in swaps]
    if not positions:
        return None
    i = rng.choice(positions)
    return number[:i] + swaps[number[i]] + number[i + 1 :]


def dropped_digit(number: str, rng: random.Random) -> str | None:
    """A non-zero digit of the serial number left out: 'INV-1042' -> 'INV-142'."""
    run = _last_run(number)
    if run is None:
        return None
    positions = [run.start() + i for i, c in enumerate(run.group()) if c != "0"]
    if len(run.group()) < 2 or not positions:
        return None
    i = rng.choice(positions)
    return number[:i] + number[i + 1 :]


# --- unseen typos (held-out batch only) -----------------------------------


def transposed_digits(number: str, rng: random.Random) -> str | None:
    """Two neighbouring different digits swapped: 'INV-1042' -> 'INV-1402'."""
    pairs = [
        i
        for i in range(len(number) - 1)
        if number[i].isdigit() and number[i + 1].isdigit() and number[i] != number[i + 1]
    ]
    if not pairs:
        return None
    i = rng.choice(pairs)
    return number[:i] + number[i + 1] + number[i] + number[i + 2 :]


def doubled_digit(number: str, rng: random.Random) -> str | None:
    """A digit of the serial number typed twice: 'INV-1042' -> 'INV-10442'."""
    run = _last_run(number)
    if run is None:
        return None
    # Never a leading zero: "0071" -> "00071" is undone by ignoring leading zeros.
    leading = len(run.group()) - len(run.group().lstrip("0"))
    if leading == len(run.group()):
        return None
    i = run.start() + rng.randrange(leading, len(run.group()))
    return number[: i + 1] + number[i] + number[i + 1 :]


def prefix_changed(number: str, rng: random.Random) -> str | None:
    """The letter prefix shortened, or one added: 'ABC00042' -> 'AB00042'."""
    match = re.match(r"[A-Z]+", number)
    if match is None:
        return f"INV-{number}"
    if len(match.group()) < 2:
        return None
    return number[: match.end() - 1] + number[match.end() :]


SEEN_TYPOS: dict[str, Typo] = {
    "separator_or_case": separator_or_case,
    "leading_zero_dropped": leading_zero_dropped,
    "letter_for_digit": letter_for_digit,
    "dropped_digit": dropped_digit,
}
UNSEEN_TYPOS: dict[str, Typo] = {
    "transposed_digits": transposed_digits,
    "doubled_digit": doubled_digit,
    "prefix_changed": prefix_changed,
}
# Typos a careful rule (ignore case, punctuation and leading zeros) can undo.
NORMALISABLE_TYPOS = frozenset({"separator_or_case", "leading_zero_dropped"})


def apply_typo(
    number: str, rng: random.Random, typos: dict[str, Typo], issued: set[str]
) -> tuple[str, str]:
    """Return (typo'd number, typo name).

    Two guarantees keep the labels honest:
    - the result never looks like any *other* number this vendor issued, or
      "this is the same invoice" would be ambiguous;
    - a normalisable typo is undone by ignoring case, punctuation and leading
      zeros, and every other typo is not (so it really needs fuzzy matching).
    """
    others = {loose_key(n) for n in issued if n != number}
    names = sorted(typos)
    rng.shuffle(names)
    for name in names:
        changed = typos[name](number, rng)
        if not changed or changed == number or changed in issued:
            continue
        if loose_key(changed) in others:
            continue
        undone_by_normalising = loose_key(changed) == loose_key(number)
        if undone_by_normalising == (name in NORMALISABLE_TYPOS):
            return changed, name
    raise ValueError(f"no typo applies to {number!r}")
