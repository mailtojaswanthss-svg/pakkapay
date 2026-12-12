"""One interface for every LLM backend, so callers never import a vendor SDK.

`provider_for` reads LLM_PROVIDER from .env. Cloud providers are refused for
files under data/private/ (`guards.assert_cloud_allowed`) before any request.
"""

from pathlib import Path
from typing import Protocol

from invoiceguard.config import load_settings
from invoiceguard.guards import assert_cloud_allowed
from invoiceguard.settings import EnvSettings

TIMEOUT_S = 120


class LLMProvider(Protocol):
    name: str

    def ask(self, prompt: str, image: Path | None = None) -> str:
        """Return the model's reply to `prompt` (JSON requested), optionally about an image."""
        ...


class OllamaProvider:
    name = "ollama"

    def __init__(self, host: str, model: str) -> None:
        self.host = host
        self.model = model

    def ask(self, prompt: str, image: Path | None = None) -> str:
        import ollama

        message: dict[str, object] = {"role": "user", "content": prompt}
        if image is not None:
            message["images"] = [str(image)]
        reply = ollama.Client(host=self.host, timeout=TIMEOUT_S).chat(
            model=self.model,
            messages=[message],
            format="json",
            think=False,
            options={"temperature": 0},
        )
        return str(reply["message"]["content"])


def provider_for(source: Path, env: EnvSettings | None = None) -> LLMProvider:
    """The configured provider, after checking `source` may be sent to it."""
    env = env or EnvSettings()
    assert_cloud_allowed(source, env.llm_provider)
    if env.llm_provider == "ollama":
        return OllamaProvider(env.ollama_host, load_settings().models.local_llm)
    raise NotImplementedError(
        "LLM_PROVIDER=claude is not offered here; the resolver has its own backend "
        "(invoiceguard.agent.backend, PLAN.md Part 4.4)"
    )
