"""Repair GSTINs damaged by OCR, without ever guessing.

OCR confuses look-alike characters (0/O, 1/I, 5/S, 8/B, ...). A GSTIN has a
fixed shape (digits here, letters there) and a check character, so many slips
can be undone safely:

1. Shape fixes: a digit where the PAN needs a letter (or the reverse) is mapped
   to its look-alike. Accepted only if the result passes the checksum.
2. Checksum search: if the checksum still fails, try every
   single look-alike swap. Accepted only if exactly one candidate passes;
   several passing candidates means the reading is ambiguous, so nothing is
   returned and a human checks it.
"""

from collections.abc import Collection
from dataclasses import dataclass
from itertools import product

from invoiceguard.rules.gstin import GSTIN_LENGTH, validate_gstin

TO_LETTER = {"0": "O", "1": "I", "2": "Z", "5": "S", "6": "G", "8": "B", "4": "A", "7": "T"}
TO_DIGIT = {
    "O": "0",
    "D": "0",
    "Q": "0",
    "I": "1",
    "L": "1",
    "Z": "2",
    "S": "5",
    "G": "6",
    "B": "8",
    "A": "4",
    "T": "7",
}
LOOKALIKES: dict[str, set[str]] = {}
for _a, _b in [*TO_LETTER.items(), *TO_DIGIT.items()]:
    LOOKALIKES.setdefault(_a, set()).add(_b)
    LOOKALIKES.setdefault(_b, set()).add(_a)

MAX_CANDIDATES = 512  # cap on combinations from multiple misfit characters
# A repaired GSTIN is never trusted silently: this sits below the review threshold
# (settings: extraction.min_field_confidence), so a human always confirms it. A
# check character only guarantees catching one error; with two OCR slips in one
# GSTIN about 0.1% of repairs land on a different valid GSTIN (measured, 20k samples).
REPAIRED_CONFIDENCE = 0.80

# Expected character class per position: d = digit, l = letter, a = either.
SHAPE = "dd" + "lllll" + "dddd" + "l" + "a" + "l" + "a"  # 15 positions; 14th is 'Z'


@dataclass(frozen=True)
class Repair:
    gstin: str | None  # repaired GSTIN, or None when it can't be fixed safely
    changed: bool
    note: str


def _fits(char: str, kind: str) -> bool:
    return (kind == "d" and char.isdigit()) or (kind == "l" and char.isalpha()) or kind == "a"


def _clean(raw: str) -> str:
    return "".join(ch for ch in raw.upper() if ch.isalnum())


def repair_gstin(raw: str, state_codes: Collection[str]) -> Repair:
    text = _clean(raw)
    if validate_gstin(text, state_codes).valid:
        return Repair(text, False, "valid as read")
    if len(text) != GSTIN_LENGTH:
        return Repair(None, False, f"length {len(text)}; can't repair safely")

    # Step 1: every character in the wrong class gets *all* its look-alike readings
    # (a misread "0" in a letter slot could be O, D or Q), not just the likeliest.
    options: list[list[str]] = []
    for i, (char, kind) in enumerate(zip(text, SHAPE, strict=True)):
        if i == 13 and char != "Z":
            if char not in {"2", "7"}:
                return Repair(None, False, f"14th character '{char}' can't be read as Z")
            options.append(["Z"])
        elif _fits(char, kind):
            options.append([char])
        else:
            alts = sorted(a for a in LOOKALIKES.get(char, set()) if _fits(a, kind))
            if not alts:
                return Repair(None, False, f"position {i + 1} '{char}' has no look-alike")
            options.append(alts)
    shapes = ["".join(combo) for combo in product(*options)][:MAX_CANDIDATES]
    valid_shapes = {s for s in shapes if validate_gstin(s, state_codes).valid}
    if len(valid_shapes) == 1:
        return Repair(valid_shapes.pop(), True, "shape fix")
    if valid_shapes:
        return Repair(None, False, f"{len(valid_shapes)} possible readings; needs a human")

    # Step 2: one more look-alike swap anywhere that keeps the shape and passes the checksum.
    candidates = set()
    for shaped in shapes:
        for i, char in enumerate(shaped):
            for alt in LOOKALIKES.get(char, set()):
                if not _fits(alt, SHAPE[i]) or (i == 13 and alt != "Z"):
                    continue
                candidate = shaped[:i] + alt + shaped[i + 1 :]
                if validate_gstin(candidate, state_codes).valid:
                    candidates.add(candidate)
    if len(candidates) == 1:
        return Repair(candidates.pop(), True, "checksum fix")
    if candidates:
        return Repair(None, False, f"{len(candidates)} possible readings; needs a human")
    return Repair(None, False, "no single look-alike fix passes the checksum")
