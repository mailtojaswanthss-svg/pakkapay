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
from invoiceguard.data_gen.files import BatchData, load_batch
from invoiceguard.data_gen.truth import load_gstr2b_only, load_labels
from invoiceguard.domain import normalise_invoice_number, rupees
from invoiceguard.evaluation.arms import ARMS, ArmFn, ArmRun
from invoiceguard.evaluation.model_arms import model_arms
from invoiceguard.evaluation.report import RunInfo, render
from invoiceguard.evaluation.score import ArmScore, Scored, score_runs
from invoiceguard.matcher import match_batch
from invoiceguard.policy import Rules, apply_bounds, paid_so_far, violations
from invoiceguard.settings import AppSettings


def with_policy(run: ArmRun, data: BatchData, rules: Rules) -> ArmRun:
    """Apply the hard bounds to an arm's decisions, then re-check them independently.

    Every arm gets the same bounds, so they compare fairly. B5 applies to the
    decisions that rest on a model proposal (those with a confidence).
    """
    invoices = {i.invoice_id: i for i in data.register}
    confidence = dict(run.llm.confidence) if run.llm is not None else {}
    as_of = data.info.as_of
    decisions = apply_bounds(
        run.decisions, invoices, rules=rules, as_of=as_of, confidence=confidence
    )
    by_number = paid_so_far(data.prior_payouts)
    paid = {
        i.invoice_id: by_number.get((i.vendor_id, normalise_invoice_number(i.invoice_number)), 0)
        for i in data.register
    }
    broken = violations(decisions, invoices, paid, rules=rules, as_of=as_of)
    return run.model_copy(update={"decisions": decisions, "bound_violations": tuple(broken)})


class HeldOutRefused(Exception):
    """Asked to score the held-out batch without saying this is the final run."""


def evaluate(
    data_root: Path,
    batches: Sequence[int],
    cfg: AppSettings,
    final: bool = False,
    resolver: Resolver | None = None,
    model_arm_names: Sequence[str] | None = None,
) -> list[ArmScore]:
    """Score every arm. With a resolver, arms 2 and 3 run too.

    A model arm with a reply missing from the cache (in replay mode), or one
    stopped by a usage limit, is reported as not run, with the reason, instead
    of being scored on part of the data. Replies fetched before the stop stay saved.
    `model_arm_names` limits which model arms run (a free tier can't afford them all);
    the others are reported as not run.
    """
    loaded = [load_batch(data_root, b) for b in batches]
    heldout = [d.info.batch for d in loaded if d.info.heldout]
    if heldout and not final:
        raise HeldOutRefused(f"batch {heldout[0]} is held out; pass final=True for the final run")
    state_codes = load_state_codes()
    tolerance = rupees(cfg.evaluation.decision_tolerance)
    rules = Rules.from_settings(cfg)
    arms: dict[str, ArmFn] = dict(ARMS)
    not_run: dict[str, str] = {}
    if resolver is not None:
        for name, fn in model_arms(resolver).items():
            arms[name] = fn
            if model_arm_names is not None and name not in model_arm_names:
                not_run[name] = "not selected for this run"
    per_arm: dict[str, list[Scored]] = {arm: [] for arm in arms}
    for data in loaded:
        match = match_batch(data, cfg.matcher, state_codes)
        labels = load_labels(data_root, data.info.batch)
        only_2b = load_gstr2b_only(data_root, data.info.batch)
        for arm, fn in arms.items():
            if arm in not_run:
                continue
            try:
                run = with_policy(fn(data, match, cfg), data, rules)
                per_arm[arm].append((run, data, labels, only_2b))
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


def run_info(data_root: Path, batches: Sequence[int], final: bool, note: str = "") -> RunInfo:
    manifest = data_root / "manifest.json"
    seed = json.loads(manifest.read_text(encoding="utf-8"))["seed"]
    return RunInfo(
        note=note,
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
