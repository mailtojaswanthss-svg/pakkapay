"""Plain-language explanations: one per finding code, and no numbers of their own."""

import re

from invoiceguard.explain import EXPLANATIONS, UNKNOWN, explain
from invoiceguard.generator.inject import HARD_CODES


def test_every_finding_code_has_an_explanation() -> None:
    assert set(HARD_CODES) <= set(EXPLANATIONS)
    assert explain("SOMETHING_NEW") == UNKNOWN


def test_explanations_never_contain_a_number() -> None:
    """Numbers come only from the finding's own message, so none can be invented here."""
    for code, text in EXPLANATIONS.items():
        assert not re.search(r"\d", text), code
