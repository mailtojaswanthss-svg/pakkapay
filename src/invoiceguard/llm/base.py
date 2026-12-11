"""One interface for every LLM backend, so callers never import a vendor SDK.

`provider_for` reads LLM_PROVIDER from .env. Cloud providers are refused for
files under data/private/ (`guards.assert_cloud_allowed`) before any request.
"""

import base64
import json
import urllib.request
from pathlib import Path
from typing import Protocol

from invoiceguard.config import load_settings
from invoiceguard.guards import assert_cloud_allowed
from invoiceguard.settings import EnvSettings

TIMEOUT_S = 120
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL = "llama-3.3-70b-versatile"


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


class GroqProvider:
    """Groq's OpenAI-compatible API. Text only here; synthetic data only."""

    name = "groq"

    def __init__(self, api_key: str, model: str = GROQ_MODEL) -> None:
        self._key = api_key
        self.model = model

    def ask(self, prompt: str, image: Path | None = None) -> str:
        content: object = prompt
        if image is not None:
            data = base64.b64encode(image.read_bytes()).decode()
            content = [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{data}"}},
            ]
        body = json.dumps(
            {
                "model": self.model,
                "messages": [{"role": "user", "content": content}],
                "temperature": 0,
                "response_format": {"type": "json_object"},
            }
        ).encode()
        request = urllib.request.Request(
            GROQ_URL,
            data=body,
            headers={"Authorization": f"Bearer {self._key}", "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as resp:
            return str(json.load(resp)["choices"][0]["message"]["content"])


def provider_for(source: Path, env: EnvSettings | None = None) -> LLMProvider:
    """The configured provider, after checking `source` may be sent to it."""
    env = env or EnvSettings()
    assert_cloud_allowed(source, env.llm_provider)
    if env.llm_provider == "ollama":
        return OllamaProvider(env.ollama_host, load_settings().models.local_llm)
    if env.llm_provider == "groq":
        if env.groq_api_key is None:
            raise RuntimeError("LLM_PROVIDER=groq but GROQ_API_KEY is not set in .env")
        return GroqProvider(env.groq_api_key.get_secret_value())
    raise NotImplementedError(
        "LLM_PROVIDER=claude is planned only for a final demo (PLAN_v1.md, Part C)"
    )
