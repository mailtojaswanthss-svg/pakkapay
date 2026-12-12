"""Run the arms on chosen batches, score them, and write the report (PLAN.md, Part 6)."""

import hashlib
import json
import subprocess
from collections.abc import Sequence
from pathlib import Path

from invoiceguard.agent.cache import CacheMiss
from invoiceguard.agent.limits import LimitReached
from invoiceguard.agent.resolver import Resolver
from invoiceguard.config import CONFIG_DIR, load_state_codes
from invoiceguard.data_gen.files import load_batch
from invoiceguard.data_gen.truth import load_gstr2b_only, load_labels
from invoiceguard.domain import rupees
from invoiceguard.evaluation.arms import ARMS, ArmFn
from invoiceguard.evaluation.model_arms import model_arms
from invoiceguard.evaluation.report import RunInfo, render
from invoiceguard.evaluation.score import ArmScore, Scored, score_runs
from invoiceguard.matcher import match_batch
from invoiceguard.settings import AppSettings


class HeldOutRefused(Exception):
    """Asked to score the held-out batch without saying this is the final run."""


def evaluate(
    data_root: Path,
    batches: Sequence[int],
    cfg: AppSettings,
    final: bool = False,
    resolver: Resolver | None = None,
) -> list[ArmScore]:
    """Score every arm. With a resolver, arms 2 and 3 run too.

    A model arm with a reply missing from the cache (in replay mode), or one
    stopped by a usage limit, is reported as not run, with the reason, instead
    of being scored on part of the data. Replies fetched before the stop stay saved.
    """
    loaded = [load_batch(data_root, b) for b in batches]
    heldout = [d.info.batch for d in loaded if d.info.heldout]
    if heldout and not final:
        raise HeldOutRefused(f"batch {heldout[0]} is held out; pass final=True for the final run")
    state_codes = load_state_codes()
    tolerance = rupees(cfg.evaluation.decision_tolerance)
    arms: dict[str, ArmFn] = dict(ARMS)
    if resolver is not None:
        arms |= model_arms(resolver)
    per_arm: dict[str, list[Scored]] = {arm: [] for arm in arms}
    not_run: dict[str, str] = {}
    for data in loaded:
        match = match_batch(data, cfg.matcher, state_codes)
        labels = load_labels(data_root, data.info.batch)
        only_2b = load_gstr2b_only(data_root, data.info.batch)
        for arm, fn in arms.items():
            if arm in not_run:
                continue
            try:
                per_arm[arm].append((fn(data, match, cfg), data, labels, only_2b))
            except (CacheMiss, LimitReached) as err:
                not_run[arm] = f"batch {data.info.batch}: {err}"
    return [
        ArmScore(arm=arm, not_run=not_run[arm])
        if arm in not_run
        else score_runs(arm, runs, tolerance)
        for arm, runs in per_arm.items()
    ]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _commit() -> str:
    try:
        head = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "status", "--porcelain"], capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return f"{head}+uncommitted" if dirty else head


def run_info(data_root: Path, batches: Sequence[int], final: bool) -> RunInfo:
    manifest = data_root / "manifest.json"
    seed = json.loads(manifest.read_text(encoding="utf-8"))["seed"]
    return RunInfo(
        batches=tuple(batches),
        heldout_included=final,
        seed=int(seed),
        manifest_sha256=_sha256(manifest),
        settings_sha256=_sha256(CONFIG_DIR / "settings.yaml"),
        commit=_commit(),
    )


def write_report(scores: Sequence[ArmScore], info: RunInfo, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(scores, info), encoding="utf-8", newline="\n")
