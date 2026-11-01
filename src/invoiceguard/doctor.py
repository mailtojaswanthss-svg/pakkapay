"""Environment checks behind `invoiceguard doctor`.

Each check returns ok / warn / fail with a one-line detail. `fail` means a
week-2+ feature won't work; `warn` means it works but something needs attention.
"""

import json
import shutil
import subprocess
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


def check_gpu() -> Check:
    if not shutil.which("nvidia-smi"):
        return Check("NVIDIA GPU", "warn", "nvidia-smi not found; OCR will run on CPU")
    out = subprocess.run(
        [
            "nvidia-smi",
            "--query-gpu=name,memory.total,memory.used",
            "--format=csv,noheader,nounits",
        ],
        capture_output=True,
        text=True,
        timeout=SUBPROCESS_TIMEOUT_S,
        check=False,
    )
    if out.returncode != 0:
        return Check("NVIDIA GPU", "warn", out.stderr.strip() or "nvidia-smi failed")
    name, total, used = (part.strip() for part in out.stdout.splitlines()[0].split(","))
    free_gb = (int(total) - int(used)) / 1024
    status = "ok" if free_gb >= 4 else "warn"
    return Check(
        "NVIDIA GPU", status, f"{name}, {free_gb:.1f} GB of {int(total) / 1024:.1f} GB free"
    )


def check_paddle() -> Check:
    try:
        from invoiceguard.extraction.gpu import prepare_cuda_dlls

        prepare_cuda_dlls()
        import paddle
    except ImportError:
        return Check("PaddlePaddle", "fail", "not installed (uv sync --group ocr)")
    if not paddle.device.is_compiled_with_cuda() or paddle.device.cuda.device_count() == 0:
        return Check(
            "PaddlePaddle",
            "warn",
            f"{getattr(paddle, '__version__', 'unknown')} without a usable GPU (CPU only)",
        )
    try:
        x = paddle.ones([64, 64])
        float(paddle.matmul(x, x).sum())  # forces cuBLAS to load
    except Exception as exc:  # noqa: BLE001
        return Check("PaddlePaddle", "fail", f"GPU math failed: {str(exc).splitlines()[0]}")
    return Check(
        "PaddlePaddle", "ok", f"{getattr(paddle, '__version__', 'unknown')}, GPU math works"
    )


def _tesseract_path(env: EnvSettings) -> str | None:
    if env.tesseract_cmd and Path(env.tesseract_cmd).exists():
        return env.tesseract_cmd
    return shutil.which("tesseract")


def check_tesseract(env: EnvSettings) -> Check:
    path = _tesseract_path(env)
    if not path:
        return Check("Tesseract", "fail", "not found; set TESSERACT_CMD in .env")
    out = subprocess.run(
        [path, "--version"],
        capture_output=True,
        text=True,
        timeout=SUBPROCESS_TIMEOUT_S,
        check=False,
    )
    first = (out.stdout or out.stderr).splitlines()[0]
    return Check("Tesseract", "ok", f"{first} at {path}")


def check_ollama(env: EnvSettings) -> Check:
    wanted = load_settings().models
    try:
        with urllib.request.urlopen(f"{env.ollama_host}/api/tags", timeout=5) as resp:
            tags = {m["name"] for m in json.load(resp)["models"]}
    except OSError as exc:
        return Check("Ollama", "fail", f"server not reachable at {env.ollama_host} ({exc})")
    needed = [wanted.local_llm, wanted.local_llm_small, wanted.layout_ocr]
    missing = [m for m in needed if m not in tags]
    if missing:
        return Check("Ollama", "warn", f"running; missing models: {', '.join(missing)}")
    return Check("Ollama", "ok", f"running; models present: {', '.join(needed)}")


def check_env(env: EnvSettings) -> Check:
    if env.is_local_only:
        return Check("Privacy mode", "ok", "local only (LLM_PROVIDER=ollama)")
    key = env.groq_api_key if env.llm_provider == "groq" else env.anthropic_api_key
    if key is None:
        return Check(
            "Privacy mode", "fail", f"LLM_PROVIDER={env.llm_provider} but its API key is missing"
        )
    return Check("Privacy mode", "warn", f"CLOUD mode ({env.llm_provider}): synthetic data only")


def run_checks(include_gpu_libs: bool = True) -> list[Check]:
    env = EnvSettings()
    checks: list[Callable[[], Check]] = [
        check_python,
        check_settings,
        check_gst_config,
        check_disk,
        check_gpu,
        lambda: check_tesseract(env),
        lambda: check_ollama(env),
        lambda: check_env(env),
    ]
    if include_gpu_libs:
        checks.insert(5, check_paddle)
    return [check() for check in checks]
