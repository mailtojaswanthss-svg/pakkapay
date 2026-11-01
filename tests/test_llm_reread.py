import json
from decimal import Decimal
from pathlib import Path

import pytest

from invoiceguard.config import load_state_names
from invoiceguard.extraction.reread import prompt_for, reread_low_confidence
from invoiceguard.extraction.schema import ExtractedInvoice, FieldValue
from invoiceguard.guards import PRIVATE_DIR, PrivacyError
from invoiceguard.llm.base import OllamaProvider, provider_for
from invoiceguard.settings import EnvSettings

STATES = load_state_names()


class FakeLLM:
    name = "fake"

    def __init__(self, answers: dict[str, str | None]) -> None:
        self.answers = answers
        self.prompts: list[str] = []

    def ask(self, prompt: str, image: Path | None = None) -> str:
        self.prompts.append(prompt)
        for key, answer in self.answers.items():
            if key in prompt:
                return json.dumps({"value": answer})
        return json.dumps({"value": None})


def _invoice() -> ExtractedInvoice:
    return ExtractedInvoice(
        engine="paddle",
        invoice_number=FieldValue[str](value="AT/0007", confidence=0.99, raw="AT/0007"),
        total=FieldValue[Decimal](value=Decimal("118000.00"), confidence=0.6, raw="1,18,000.00"),
        subtotal=FieldValue[Decimal](value=Decimal("100000.00"), confidence=0.6, raw="1,00,000"),
    )


def test_agreeing_reread_raises_confidence_without_changing_values() -> None:
    llm = FakeLLM({"grand total": "INR 1,18,000.00", "before tax": "1,00,000.00"})
    out = reread_low_confidence(Path("x.png"), _invoice(), llm, 0.85, STATES)
    assert "invoice_number" not in out.asked  # confident fields aren't asked
    assert {"subtotal", "total"} <= set(out.asked)
    assert not out.needs_human
    assert out.invoice.total.value == Decimal("118000.00")
    assert out.invoice.total.confidence >= 0.9


def test_disagreeing_reread_goes_to_a_human_and_keeps_the_first_value() -> None:
    llm = FakeLLM({"grand total": "1,18,500.00", "before tax": "1,00,000.00"})
    out = reread_low_confidence(Path("x.png"), _invoice(), llm, 0.85, STATES)
    assert out.needs_human
    assert out.invoice.total.value == Decimal("118000.00")  # never replaced
    assert out.disagreements["total"] == ("118000.00", "118500.00")


def test_prompt_is_blind_to_arithmetic() -> None:
    prompt = prompt_for("total")
    assert "Do not calculate" in prompt
    assert "118000" not in prompt and "subtotal" not in prompt.lower()


def test_cloud_provider_refuses_private_files() -> None:
    env = EnvSettings(llm_provider="groq", groq_api_key="test-key")
    with pytest.raises(PrivacyError):
        provider_for(PRIVATE_DIR / "invoice.png", env)


def test_local_provider_is_the_default() -> None:
    provider = provider_for(
        Path("data/synthetic/sample/files/x.png"), EnvSettings(llm_provider="ollama")
    )
    assert isinstance(provider, OllamaProvider)


def test_field_only_the_reread_found_goes_to_a_human() -> None:
    llm = FakeLLM(
        {"grand total": "1,18,000.00", "before tax": "1,00,000", "invoice date": "05-09-2025"}
    )
    out = reread_low_confidence(Path("x.png"), _invoice(), llm, 0.85, STATES)
    assert out.invoice.invoice_date.confidence < 0.85
    assert out.needs_human
