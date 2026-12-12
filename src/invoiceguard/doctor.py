"""Environment checks behind `invoiceguard doctor`.

Each check returns ok / warn / fail with a one-line detail. `fail` means the
project can't run; `warn` means it runs but something needs attention.
"""

import json
import shutil
import sys
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from invoiceguard.config import PROJECT_ROOT, load_rate_table, load_settings
from invoiceguard.guards import unverified_config_problems
from invoiceguard.settings import EnvSettings

MIN_FREE_GB = 5.0
SUBPROCESS_TIMEOUT_S = 20


@dataclass(frozen=True)
class Check:
    name: str
    status: str  # ok | warn | fail
    detail: str


def check_python() -> Check:
    version = ".".join(map(str, sys.version_info[:3]))
    ok = (3, 12) <= sys.version_info[:2] < (3, 14)
    return Check("Python", "ok" if ok else "fail", f"{version} (needs 3.12-3.13)")


def check_settings() -> Check:
    try:
        settings = load_settings()
    except Exception as exc:  # noqa: BLE001 - report any config error as a failed check
        return Check("settings.yaml", "fail", str(exc).splitlines()[0])
    return Check("settings.yaml", "ok", f"valid; local LLM {settings.models.local_llm}")


def check_gst_config() -> Check:
    problems = unverified_config_problems(load_rate_table())
    if problems:
        return Check(
            "GST config verified",
            "warn",
            "; ".join(p.split(":")[0] for p in problems)
            + " still UNVERIFIED (check CBIC before publishing results)",
        )
    return Check("GST config verified", "ok", "rates and state codes verified")


def check_disk() -> Check:
    drives = {Path(PROJECT_ROOT.anchor), Path(Path.home().anchor)}
    low = []
    details = []
    for drive in sorted(drives):
        free_gb = shutil.disk_usage(drive).free / 1e9
        details.append(f"{drive} {free_gb:.1f} GB free")
        if free_gb < MIN_FREE_GB:
            low.append(str(drive))
    return Check("Disk space", "warn" if low else "ok", ", ".join(details))


def check_ollama(env: EnvSettings) -> Check:
    wanted = load_settings().models
    try:
        with urllib.request.urlopen(f"{env.ollama_host}/api/tags", timeout=5) as resp:
            tags = {m["name"] for m in json.load(resp)["models"]}
    except OSError as exc:
        # Optional in v2: Ollama is only the offline fallback for the resolver.
        return Check("Ollama", "warn", f"server not reachable at {env.ollama_host} ({exc})")
    needed = [wanted.local_llm, wanted.local_llm_small]
    missing = [m for m in needed if m not in tags]
    if missing:
        return Check("Ollama", "warn", f"running; missing models: {', '.join(missing)}")
    return Check("Ollama", "ok", f"running; models present: {', '.join(needed)}")


def check_env(env: EnvSettings) -> Check:
    if env.is_local_only:
        return Check("Privacy mode", "ok", "local only (LLM_PROVIDER=ollama)")
    if env.anthropic_api_key is None:
        return Check(
            "Privacy mode", "fail", f"LLM_PROVIDER={env.llm_provider} but its API key is missing"
        )
    return Check("Privacy mode", "warn", f"CLOUD mode ({env.llm_provider}): synthetic data only")


def check_resolver_key(env: EnvSettings, provider: str) -> Check:
    """Only `--live` needs a key; replay and the cost guess run without one."""
    keys = {"groq": env.groq_api_key, "claude": env.anthropic_api_key}
    name = {"groq": "GROQ_API_KEY", "claude": "ANTHROPIC_API_KEY"}[provider]
    if keys[provider] is None:
        return Check("Resolver key", "warn", f"{provider}: {name} not set; --live is refused")
    return Check("Resolver key", "ok", f"{provider}: {name} set (read from .env)")


def run_checks() -> list[Check]:
    env = EnvSettings()
    checks: list[Callable[[], Check]] = [
        check_python,
        check_settings,
        check_gst_config,
        check_disk,
        lambda: check_ollama(env),
        lambda: check_env(env),
        lambda: check_resolver_key(env, load_settings().resolver.provider),
    ]
    return [check() for check in checks]
