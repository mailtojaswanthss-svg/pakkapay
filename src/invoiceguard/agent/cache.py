"""Replies saved by what they depend on, so a run can be replayed (PLAN.md, Part 4.4).

The key is the sha256 of the model, the system prompt, the user prompt, the tool
definitions, the output schema and the conversation so far (which holds every
tool result). Change any of them and the key changes, so a stale reply is never
reused. The data is synthetic, so the files are committed: anyone can reproduce
the model arms with no API key and at no cost.

One reply per file, under eval/llm_cache/<first two hex digits>/<key>.json.
"""

import hashlib
import json
from pathlib import Path

from invoiceguard.agent.backend import Request, Turn

CACHE_DIR_NAME = "llm_cache"


class CacheMiss(LookupError):
    """No saved reply for this request, and live calls are not allowed."""


def request_key(request: Request) -> str:
    payload = {
        "model": request.model,
        "system": request.system,
        "prompt": request.prompt,
        "tools": request.tools,
        "schema": request.schema,
        "history": request.history,
        "max_tokens": request.max_tokens,
        "effort": request.effort,
    }
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


class ReplyCache:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.hits = 0
        self.misses = 0

    def _path(self, key: str) -> Path:
        return self.root / key[:2] / f"{key}.json"

    def get(self, key: str) -> Turn | None:
        path = self._path(key)
        if not path.exists():
            self.misses += 1
            return None
        self.hits += 1
        return Turn.model_validate_json(path.read_text(encoding="utf-8"))

    def put(self, key: str, turn: Turn) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(turn.model_dump(mode="json"), sort_keys=True, indent=1) + "\n"
        path.write_text(text, encoding="utf-8", newline="\n")
