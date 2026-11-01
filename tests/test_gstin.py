import random

import pytest
from hypothesis import given
from hypothesis import strategies as st

from invoiceguard.config import load_state_codes
from invoiceguard.rules.gstin import (
    CHARSET,
    check_character,
    make_gstin,
    random_pan,
    validate_gstin,
)

STATE_CODES = load_state_codes()

# Sample GSTINs that appear in public GST e-invoice documentation and tutorials.
# They are used here only as known-good inputs for the checksum.
PUBLISHED_VALID = ["27AAPFU0939F1ZV", "29AAGCB7383J1Z4"]


@pytest.mark.parametrize("gstin", PUBLISHED_VALID)
def test_published_samples_are_valid(gstin: str) -> None:
    result = validate_gstin(gstin, STATE_CODES)
    assert result.valid, result.reason
    assert result.state_code == gstin[:2]
    assert result.pan == gstin[2:12]


def test_lowercase_and_spaces_are_normalised() -> None:
    assert validate_gstin("  27aapfu0939f1zv ", STATE_CODES).valid


@pytest.mark.parametrize(
    ("gstin", "reason_fragment"),
    [
        ("27AAPFU0939F1Z", "length is 14"),
        ("27AAPFU0939F1ZVX", "length is 16"),
        ("27AAPFU0939F1Z-", "invalid characters"),
        ("00AAPFU0939F1ZV", "unknown state code 00"),
        ("2712345U0939F1ZV"[:15], "not PAN-shaped"),
        ("27AAPFU0939F0ZV", "entity number 0"),
        ("27AAPFU0939F1YV", "14th character is Y"),
        ("27AAPFU0939F1ZA", "check character is A, expected V"),
    ],
)
def test_invalid_gstins_give_a_reason(gstin: str, reason_fragment: str) -> None:
    result = validate_gstin(gstin, STATE_CODES)
    assert not result.valid
    assert result.reason is not None
    assert reason_fragment in result.reason


def test_check_character_rejects_wrong_length() -> None:
    with pytest.raises(ValueError):
        check_character("27AAPFU")


def test_make_gstin_round_trips() -> None:
    rng = random.Random(1)
    pan = random_pan(rng, "C", "S")
    gstin = make_gstin("33", pan)
    assert validate_gstin(gstin, STATE_CODES).valid
    assert pan[3] == "C" and pan[4] == "S"


@given(
    state=st.sampled_from(sorted(STATE_CODES)),
    seed=st.integers(min_value=0, max_value=10_000),
    entity=st.sampled_from("123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"),
)
def test_generated_gstins_are_always_valid(state: str, seed: int, entity: str) -> None:
    pan = random_pan(random.Random(seed), "F", "K")
    assert validate_gstin(make_gstin(state, pan, entity), STATE_CODES).valid


@given(seed=st.integers(min_value=0, max_value=10_000), position=st.integers(0, 14))
def test_any_single_character_change_is_caught(seed: int, position: int) -> None:
    gstin = make_gstin("29", random_pan(random.Random(seed), "C", "A"))
    original = gstin[position]
    replacement = CHARSET[(CHARSET.index(original) + 1) % len(CHARSET)]
    corrupted = gstin[:position] + replacement + gstin[position + 1 :]
    assert not validate_gstin(corrupted, STATE_CODES).valid
