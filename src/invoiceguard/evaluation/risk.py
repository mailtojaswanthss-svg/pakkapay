"""Train the risk model and compare it with rules alone (PLAN_v1.md, Part G2 and G3).

Fit on `train`, calibrate on `val`, report on the chosen split. Four ways of
ranking invoices are compared (the "ablation"):

1. rules            number of exact-rule findings
2. rules + matching number of findings of any kind
3. + logistic       logistic regression on the features (the simple baseline)
4. + LightGBM       the risk model, calibrated
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from invoiceguard.analysis import analyze_dataset
from invoiceguard.config import load_settings
from invoiceguard.evaluation.extraction import git_commit
from invoiceguard.evaluation.matching import load_labels
from invoiceguard.evaluation.stats import pct_with_ci
from invoiceguard.risk.features import FEATURE_LABELS, FEATURE_NAMES, features
from invoiceguard.risk.model import SEED, Array, RiskModel, to_matrix

N_BOOTSTRAP = 1000
ECE_BINS = 10
FLAG_AT = 0.5  # probability at or above which the model "flags" an invoice
VARIANTS = ("rules", "rules + matching", "+ logistic regression", "+ LightGBM")


@dataclass
class Table:
    """One row per invoice: features, label, and what kind of error it carries."""

    ids: list[str]
    split: list[str]
    x: Array
    y: Array  # 1 = any injected error or soft pattern
    hard: Array  # 1 = carries a hard error
    soft_only: Array  # 1 = carries only soft patterns
    n_rule: Array
    n_any: Array

    def rows(self, split: str) -> Array:
        return np.array([s == split for s in self.split])


def build_table(data_dir: Path) -> Table:
    labels = load_labels(data_dir)
    settings = load_settings().risk
    analyses = analyze_dataset(data_dir)
    kinds = [{e["kind"] for e in labels[a.invoice.id]["errors"]} for a in analyses]
    real = [[f for f in a.findings if f.severity != "info"] for a in analyses]
    return Table(
        ids=[a.invoice.id for a in analyses],
        split=[labels[a.invoice.id]["split"] for a in analyses],
        x=to_matrix([features(a, settings) for a in analyses]),
        y=np.array([bool(k) for k in kinds], dtype=np.float64),
        hard=np.array(["hard" in k for k in kinds], dtype=np.float64),
        soft_only=np.array([k == {"soft"} for k in kinds], dtype=np.float64),
        n_rule=np.array([sum(f.source == "rule" for f in fs) for fs in real], dtype=np.float64),
        n_any=np.array([len(fs) for fs in real], dtype=np.float64),
    )


def ece(y: Array, p: Array, bins: int = ECE_BINS) -> float:
    """Expected calibration error: average gap between predicted and observed rates."""
    edges = np.linspace(0, 1, bins + 1)
    which = np.clip(np.digitize(p, edges[1:-1]), 0, bins - 1)
    total = 0.0
    for b in range(bins):
        mask = which == b
        if mask.any():
            total += mask.mean() * abs(y[mask].mean() - p[mask].mean())
    return float(total)


def bootstrap_ci(values: list[float]) -> tuple[float, float]:
    low, high = np.percentile(values, [2.5, 97.5])
    return float(low), float(high)


def pr_auc_with_ci(y: Array, score: Array, rng: np.random.Generator) -> str:
    if y.sum() == 0:
        return "n/a"
    point = average_precision_score(y, score)
    samples = []
    for _ in range(N_BOOTSTRAP):
        idx = rng.integers(0, len(y), len(y))
        if y[idx].sum() > 0:
            samples.append(average_precision_score(y[idx], score[idx]))
    low, high = bootstrap_ci(samples)
    return f"{point:.3f} [{low:.3f}-{high:.3f}]"


def pr_auc_difference(
    y: Array, a: Array, b: Array, rng: np.random.Generator
) -> tuple[float, float, float]:
    """PR-AUC(a) - PR-AUC(b), with a 95% bootstrap interval on the same resamples."""
    point = average_precision_score(y, a) - average_precision_score(y, b)
    diffs = []
    for _ in range(N_BOOTSTRAP):
        idx = rng.integers(0, len(y), len(y))
        if y[idx].sum() > 0:
            diffs.append(
                average_precision_score(y[idx], a[idx]) - average_precision_score(y[idx], b[idx])
            )
    low, high = bootstrap_ci(diffs)
    return float(point), low, high


def evaluate_risk(data_dir: Path, split: str, save_model: bool) -> dict[str, Any]:
    t = build_table(data_dir)
    train, val, chosen = t.rows("train"), t.rows("val"), t.rows(split)

    model = RiskModel.train(t.x[train], t.y[train])
    model.calibrate(t.x[val], t.y[val])
    logistic = make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000, random_state=SEED))
    logistic.fit(t.x[train], t.y[train])
    if save_model:
        model.save(extra={"trained_on": data_dir.as_posix(), "commit": git_commit()})

    y = t.y[chosen]
    scores = {
        "rules": t.n_rule[chosen],
        "rules + matching": t.n_any[chosen],
        "+ logistic regression": logistic.predict_proba(t.x[chosen])[:, 1],
        "+ LightGBM": model.probability(t.x[chosen]),
    }
    clean = y == 0
    subsets = {
        "all errors": np.ones_like(y, dtype=bool),
        "hard errors": clean | (t.hard[chosen] == 1),
        "soft patterns": clean | (t.soft_only[chosen] == 1),
    }
    rng = np.random.default_rng(SEED)
    ablation = {
        name: {v: pr_auc_with_ci(y[m], scores[v][m], rng) for v in VARIANTS}
        for name, m in subsets.items()
    }
    flagged = {
        "rules": scores["rules"] > 0,
        "rules + matching": scores["rules + matching"] > 0,
        "+ logistic regression": scores["+ logistic regression"] >= FLAG_AT,
        "+ LightGBM": scores["+ LightGBM"] >= FLAG_AT,
    }
    recall = {
        name: {
            v: pct_with_ci(int((flagged[v] & m & (y == 1)).sum()), int((m & (y == 1)).sum()))
            for v in VARIANTS
        }
        for name, m in subsets.items()
    }
    false_alarms = {
        v: pct_with_ci(int((flagged[v] & clean).sum()), int(clean.sum())) for v in VARIANTS
    }

    soft = subsets["soft patterns"]
    h2 = (
        pr_auc_difference(
            y[soft], scores["+ LightGBM"][soft], scores["rules + matching"][soft], rng
        )
        if y[soft].sum() > 0
        else None
    )
    raw, cal = model.uncalibrated(t.x[chosen]), scores["+ LightGBM"]
    contrib = np.abs(np.asarray(model.booster.predict(t.x[chosen], pred_contrib=True))[:, :-1])
    top = np.argsort(-contrib.mean(axis=0))[:8]
    # Held-out error types are a milestone measurement (G4): only scored with `test`.
    heldout = t.rows("heldout_type") if split == "test" else None
    return {
        "commit": git_commit(),
        "split": split,
        "data_dir": data_dir.as_posix(),
        "n": int(chosen.sum()),
        "n_positive": int(y.sum()),
        "n_soft": int(t.soft_only[chosen].sum()),
        "n_train": int(train.sum()),
        "ablation": ablation,
        "recall": recall,
        "false_alarms": false_alarms,
        "h2": h2,
        "calibration": {
            "uncalibrated": (ece(y, raw), brier_score_loss(y, raw)),
            "calibrated": (ece(y, cal), brier_score_loss(y, cal)),
        },
        "top_features": [(FEATURE_NAMES[i], float(contrib.mean(axis=0)[i])) for i in top],
        "heldout": None
        if heldout is None
        else {
            "n": int(heldout.sum()),
            "any_finding": int((t.n_any[heldout] > 0).sum()),
            "model": int((model.probability(t.x[heldout]) >= FLAG_AT).sum()),
        },
    }


def to_markdown(r: dict[str, Any], config_note: str) -> str:
    out = [
        f"# Risk model results ({r['split']} split, true fields)",
        "",
        f"Commit `{r['commit']}` · data `{r['data_dir']}` · PR-AUC with 95% bootstrap intervals "
        f"({N_BOOTSTRAP} resamples), proportions with 95% Wilson intervals.",
        config_note,
        "",
        f"Fitted on `train` ({r['n_train']} invoices), calibrated on `val`, scored on "
        f"`{r['split']}`: {r['n']} invoices, {r['n_positive']} with an injected error or soft "
        f"pattern ({r['n_soft']} soft-only). No hyperparameters were tuned.",
        "",
        "## Ablation: PR-AUC (higher is better; 1.0 is perfect ranking)",
        "",
        "Each subset is those positives against the clean invoices. Soft patterns pass every "
        "exact rule by design, so that row shows what the model adds.",
        "",
        "| Subset | " + " | ".join(VARIANTS) + " |",
        "|---|" + "---|" * len(VARIANTS),
    ]
    for name, row in r["ablation"].items():
        out.append(f"| {name} | " + " | ".join(row[v] for v in VARIANTS) + " |")
    out += [
        "",
        f"## Recall: share of bad invoices flagged (model flags at probability ≥ {FLAG_AT})",
        "",
        "| Subset | " + " | ".join(VARIANTS) + " |",
        "|---|" + "---|" * len(VARIANTS),
    ]
    for name, row in r["recall"].items():
        out.append(f"| {name} | " + " | ".join(row[v] for v in VARIANTS) + " |")
    out.append(
        "| clean invoices flagged (false alarms) | "
        + " | ".join(r["false_alarms"][v] for v in VARIANTS)
        + " |"
    )
    out += ["", "## Hypotheses", ""]
    if r["h2"] is None:
        out.append("- **H2:** not scored (no soft-pattern invoices in this split).")
    else:
        point, low, high = r["h2"]
        verdict = "**pass**" if low > 0 else "**fail**"
        out.append(
            f"- **H2** (soft patterns: LightGBM beats rules + matching in PR-AUC, interval "
            f"excludes 0): difference {point:+.3f} [{low:+.3f} to {high:+.3f}] → {verdict}"
        )
    ece_cal = r["calibration"]["calibrated"][0]
    out.append(
        f"- **H3** (ECE ≤ 0.05 after calibration): ECE {ece_cal:.3f} → "
        + ("**pass**" if ece_cal <= 0.05 else "**fail**")
    )
    out += [
        "",
        "## Calibration",
        "",
        f"| | ECE ({ECE_BINS} equal-width bins) | Brier score |",
        "|---|---|---|",
    ]
    for name, (e, b) in r["calibration"].items():
        out.append(f"| {name} | {e:.3f} | {b:.3f} |")
    out += [
        "",
        "## What the model looks at most (mean absolute SHAP value)",
        "",
        "| Feature | Meaning | Mean push |",
        "|---|---|---|",
    ]
    for name, value in r["top_features"]:
        out.append(f"| `{name}` | {FEATURE_LABELS[name]} | {value:.3f} |")
    h = r["heldout"]
    out += ["", "## Error types never seen in training (`heldout_type` split)", ""]
    if h is None:
        out += ["Scored only in the `test` milestone run (G4).", ""]
        return "\n".join(out)
    out += [
        "| Measure | Result |",
        "|---|---|",
        f"| Invoices | {h['n']} |",
        f"| Raised at least one finding | {pct_with_ci(h['any_finding'], h['n'])} |",
        f"| Flagged by the model (≥ {FLAG_AT}) | {pct_with_ci(h['model'], h['n'])} |",
        "",
    ]
    return "\n".join(out)
