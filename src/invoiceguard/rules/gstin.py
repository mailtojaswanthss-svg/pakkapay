"""GSTIN format and check-character validation.

A GSTIN has 15 characters:

    positions 1-2    state code (see config/state_codes.yaml)
    positions 3-12   PAN of the taxpayer: 5 letters, 4 digits, 1 letter
    position 13      entity number for that PAN in that state (1-9, then A-Z)
    position 14      'Z' for regular taxpayers
    position 15      check character, a mod-36 checksum over the first 14

Passing these checks only proves the GSTIN is well-formed. It does not prove
the GSTIN is registered or active; that needs the GST portal.
"""

import random
import re
import string
from collections.abc import Collection
from dataclasses import dataclass

CHARSET = string.digits + string.ascii_uppercase  # "0-9A-Z", index = character value
MODULUS = len(CHARSET)  # 36
GSTIN_LENGTH = 15
DEFAULT_14TH_CHAR = "Z"

_PAN_PATTERN = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
_ENTITY_PATTERN = re.compile(r"^[1-9A-Z]$")


@dataclass(frozen=True)
class GstinResult:
    valid: bool
    reason: str | None = None
    state_code: str | None = None
    pan: str | None = None


def check_character(first_14: str) -> str:
    """Return the check character for the first 14 characters of a GSTIN.

    Each character's value is multiplied by 1 or 2 (alternating, starting
    with 1). The product is split into quotient and remainder by 36 and both
    are added to a running sum. The check character brings the sum to a
    multiple of 36.
    """
    if len(first_14) != GSTIN_LENGTH - 1:
        raise ValueError(f"expected {GSTIN_LENGTH - 1} characters, got {len(first_14)}")
    total = 0
    for position, char in enumerate(first_14):
        factor = 1 if position % 2 == 0 else 2
        product = CHARSET.index(char) * factor
        total += product // MODULUS + product % MODULUS
    return CHARSET[(MODULUS - total % MODULUS) % MODULUS]


def validate_gstin(gstin: str, state_codes: Collection[str]) -> GstinResult:
    """Check a GSTIN's structure and check character.

    Returns a result with a human-readable reason for the first problem found.
    """
    value = gstin.strip().upper()
    if len(value) != GSTIN_LENGTH:
        return GstinResult(False, f"length is {len(value)}, expected {GSTIN_LENGTH}")
    bad_chars = sorted({c for c in value if c not in CHARSET})
    if bad_chars:
        return GstinResult(False, f"invalid characters: {''.join(bad_chars)}")

    state, pan, entity, fourteenth, check = (
        value[:2],
        value[2:12],
        value[12],
        value[13],
        value[14],
    )
    if state not in state_codes:
        return GstinResult(False, f"unknown state code {state}")
    if not _PAN_PATTERN.match(pan):
        return GstinResult(False, f"characters 3-12 ({pan}) are not PAN-shaped", state_code=state)
    if not _ENTITY_PATTERN.match(entity):
        return GstinResult(False, f"entity number {entity} is not 1-9 or A-Z", state_code=state)
    if fourteenth != DEFAULT_14TH_CHAR:
        return GstinResult(
            False, f"14th character is {fourteenth}, expected {DEFAULT_14TH_CHAR}", state_code=state
        )
    expected = check_character(value[:14])
    if check != expected:
        return GstinResult(
            False, f"check character is {check}, expected {expected}", state_code=state, pan=pan
        )
    return GstinResult(True, state_code=state, pan=pan)


def make_gstin(state_code: str, pan: str, entity: str = "1") -> str:
    """Build a well-formed GSTIN (used by the synthetic data generator)."""
    first_14 = f"{state_code}{pan}{entity}{DEFAULT_14TH_CHAR}"
    return first_14 + check_character(first_14)


def random_pan(rng: random.Random, holder_type: str, name_initial: str) -> str:
    """Return a PAN-shaped string. The 4th letter is the holder type
    (C company, F firm, P person, ...) and the 5th is the name's initial."""
    letters = "".join(rng.choices(string.ascii_uppercase, k=3))
    digits = "".join(rng.choices(string.digits, k=4))
    return (
        f"{letters}{holder_type}{name_initial.upper()}{digits}{rng.choice(string.ascii_uppercase)}"
    )
