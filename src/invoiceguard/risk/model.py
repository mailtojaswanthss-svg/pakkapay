"""The risk model: LightGBM, then calibration, then the top reasons per invoice.

- LightGBM turns the features into a raw score.
- Calibration (Platt scaling: a one-input logistic regression fitted on the
  validation split) turns the raw score into a probability you can read as
  "about 30 in 100 invoices like this one have a problem".
- The reasons are SHAP values, which LightGBM computes itself
  (`pred_contrib=True`): how much each feature pushed this score up or down.
"""

import json
from dataclasses import dataclass
from pathlib import Path

import lightgbm as lgb
import numpy as np
from numpy.typing import NDArray

from invoiceguard.config import PROJECT_ROOT
from invoiceguard.risk.features import FEATURE_LABELS, FEATURE_NAMES

MODEL_DIR = PROJECT_ROOT / "models"
MODEL_FILE = "risk_lgbm.txt"
META_FILE = "risk_meta.json"
SEED = 42
# Small, fixed settings. They were not tuned: the dataset is small and synthetic.
LGBM_PARAMS = {
    "objective": "binary",
    "learning_rate": 0.05,
    "num_leaves": 15,
    "min_child_samples": 10,
    "seed": SEED,
    "deterministic": True,
    "force_row_wise": True,
    "verbose": -1,
}
N_ROUNDS = 200

Array = NDArray[np.float64]


def to_matrix(rows: list[dict[str, float]]) -> Array:
    return np.array([[row[name] for name in FEATURE_NAMES] for row in rows], dtype=np.float64)


def _sigmoid(x: Array) -> Array:
    return 1.0 / (1.0 + np.exp(-x))


def fit_platt(raw: Array, y: Array) -> tuple[float, float]:
    """Fit p = sigmoid(a * raw + b) on held-back data (here: the validation split)."""
    from sklearn.linear_model import LogisticRegression

    lr = LogisticRegression(C=1e6, max_iter=1000).fit(raw.reshape(-1, 1), y)
    return float(lr.coef_[0][0]), float(lr.intercept_[0])


@dataclass
class Reason:
    feature: str
    label: str
    value: float
    push: float  # SHAP value: > 0 raised the risk, < 0 lowered it


@dataclass
class RiskModel:
    booster: lgb.Booster
    platt_a: float = 1.0
    platt_b: float = 0.0

    @classmethod
    def train(cls, x: Array, y: Array) -> "RiskModel":
        data = lgb.Dataset(x, label=y, feature_name=FEATURE_NAMES)
        return cls(lgb.train(LGBM_PARAMS, data, num_boost_round=N_ROUNDS))

    def raw_score(self, x: Array) -> Array:
        """The model's score before calibration (log-odds)."""
        return np.asarray(self.booster.predict(x, raw_score=True), dtype=np.float64)

    def uncalibrated(self, x: Array) -> Array:
        return _sigmoid(self.raw_score(x))

    def calibrate(self, x_val: Array, y_val: Array) -> None:
        self.platt_a, self.platt_b = fit_platt(self.raw_score(x_val), y_val)

    def probability(self, x: Array) -> Array:
        return _sigmoid(self.platt_a * self.raw_score(x) + self.platt_b)

    def reasons(self, row: dict[str, float], top: int = 3) -> list[Reason]:
        """The features that moved this invoice's score the most."""
        contrib = self.booster.predict(to_matrix([row]), pred_contrib=True)
        pushes = np.asarray(contrib)[0][:-1]  # the last column is the base value
        order = np.argsort(-np.abs(pushes))[:top]
        return [
            Reason(
                FEATURE_NAMES[i],
                FEATURE_LABELS[FEATURE_NAMES[i]],
                row[FEATURE_NAMES[i]],
                float(pushes[i]),
            )
            for i in order
            if pushes[i] != 0
        ]

    def save(self, folder: Path = MODEL_DIR, extra: dict[str, object] | None = None) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        self.booster.save_model(str(folder / MODEL_FILE))
        meta = {"features": FEATURE_NAMES, "platt_a": self.platt_a, "platt_b": self.platt_b}
        (folder / META_FILE).write_text(
            json.dumps(meta | (extra or {}), indent=2), encoding="utf-8", newline="\n"
        )

    @classmethod
    def load(cls, folder: Path = MODEL_DIR) -> "RiskModel":
        meta = json.loads((folder / META_FILE).read_text(encoding="utf-8"))
        if meta["features"] != FEATURE_NAMES:
            raise ValueError("saved risk model was trained on a different feature list; retrain it")
        booster = lgb.Booster(model_file=str(folder / MODEL_FILE))
        return cls(booster, meta["platt_a"], meta["platt_b"])
