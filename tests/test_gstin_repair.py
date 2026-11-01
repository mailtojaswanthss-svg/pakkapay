import random

import pytest

from invoiceguard.config import load_state_codes
from invoiceguard.extraction.gstin_repair import LOOKALIKES, repair_gstin
from invoiceguard.rules.gstin import make_gstin, random_pan, validate_gstin

STATES = load_state_codes()
SAMPLES = 2000


def _gstin(seed: int) -> str:
    rng = random.Random(seed)
    return make_gstin(rng.choice(sorted(STATES)), random_pan(rng, "C", "A"), rng.choice("123"))


def test_valid_gstin_is_unchanged() -> None:
    result = repair_gstin("27AAPFU0939F1ZV", STATES)
    assert result.gstin == "27AAPFU0939F1ZV" and not result.changed


@pytest.mark.parametrize(
    ("ocr", "expected"),
    [
        ("27AAPFU0939F1ZV".replace("AAPFU", "AAPFU"), "27AAPFU0939F1ZV"),
        ("27AAPFU O939F1ZV", "27AAPFU0939F1ZV"),  # space and O for 0 in the digit block
        ("27AAPFUO939F1ZV", "27AAPFU0939F1ZV"),
        ("27A4PFU0939F1ZV", "27AAPFU0939F1ZV"),  # 4 for A in the letter block
        ("27AAPFU0939F12V", "27AAPFU0939F1ZV"),  # 2 for Z
        ("z7aapfu0939f1zv", None),  # z for 2 in the state code is ambiguous → leave to a human
    ],
)
def test_known_ocr_slips(ocr: str, expected: str | None) -> None:
    result = repair_gstin(ocr, STATES)
    if expected is None:
        assert result.gstin in (None, "27AAPFU0939F1ZV")
    else:
        assert result.gstin == expected


def test_wrong_length_is_not_guessed() -> None:
    assert repair_gstin("27AAPFU0939F1Z", STATES).gstin is None


def test_single_slips_are_repaired_and_never_wrongly() -> None:
    """Pre-registered target: ≥80% repaired, 0 repairs to a different GSTIN."""
    rng = random.Random(0)
    repaired = wrong = attempted = 0
    for seed in range(SAMPLES):
        original = _gstin(seed)
        positions = [i for i, ch in enumerate(original) if ch in LOOKALIKES]
        if not positions:
            continue
        i = rng.choice(positions)
        corrupted = original[:i] + rng.choice(sorted(LOOKALIKES[original[i]])) + original[i + 1 :]
        if validate_gstin(corrupted, STATES).valid:
            continue  # the slip produced another valid GSTIN; no repair can know
        attempted += 1
        result = repair_gstin(corrupted, STATES)
        if result.gstin == original:
            repaired += 1
        elif result.gstin is not None:
            wrong += 1
    assert attempted > SAMPLES * 0.9
    assert wrong == 0, f"{wrong} wrong repairs out of {attempted}"
    assert repaired / attempted >= 0.80, f"repaired {repaired}/{attempted}"
