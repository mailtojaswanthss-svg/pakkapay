"""Risk model: features, calibration error, training, save/load and reasons."""

from pathlib import Path

import numpy as np
import pytest

from invoiceguard.analysis import analyze_dataset
from invoiceguard.config import PROJECT_ROOT, load_settings
from invoiceguard.evaluation.risk import ece
from invoiceguard.risk.features import FEATURE_LABELS, FEATURE_NAMES, features
from invoiceguard.risk.model import Array, RiskModel, to_matrix

SAMPLE = PROJECT_ROOT / "data" / "synthetic" / "sample"
RISK = load_settings().risk


def toy_data(n: int = 400, seed: int = 0) -> tuple[Array, Array]:
    """Random features where only `n_errors` decides the label."""
    rng = np.random.default_rng(seed)
    x = rng.random((n, len(FEATURE_NAMES)))
    y = (x[:, FEATURE_NAMES.index("n_errors")] > 0.5).astype(np.float64)
    return x, y


def trained_model() -> RiskModel:
    model = RiskModel.train(*toy_data())
    model.calibrate(*toy_data(seed=1))
    return model


def test_every_feature_has_a_plain_language_label() -> None:
    assert len(FEATURE_NAMES) == len(set(FEATURE_NAMES)) == 30
    assert all(FEATURE_LABELS[name].strip() for name in FEATURE_NAMES)


def test_features_are_finite_numbers_for_every_sample_invoice() -> None:
    rows = [features(a, RISK) for a in analyze_dataset(SAMPLE)]
    x = to_matrix(rows)
    assert x.shape == (len(rows), len(FEATURE_NAMES))
    assert np.isfinite(x).all()


def test_calibration_error_is_zero_when_predictions_match_outcomes() -> None:
    y = np.array([0.0, 0.0, 1.0, 1.0])
    assert ece(y, np.array([0.0, 0.0, 1.0, 1.0])) == 0.0
    assert ece(y, np.array([1.0, 1.0, 0.0, 0.0])) == pytest.approx(1.0)
    # "50% risk" on four invoices, two of which were bad: honest, so no error.
    assert ece(y, np.full(4, 0.5)) == pytest.approx(0.0)


def test_model_learns_the_signal_and_names_it_as_the_top_reason() -> None:
    model = trained_model()
    x, y = toy_data()
    assert ((model.probability(x) >= 0.5) == (y == 1)).mean() > 0.95
    reasons = model.reasons(dict(zip(FEATURE_NAMES, x[0].tolist(), strict=True)))
    assert 1 <= len(reasons) <= 3
    assert reasons[0].feature == "n_errors"


def test_saved_model_gives_the_same_probabilities_after_loading(tmp_path: Path) -> None:
    model = trained_model()
    model.save(tmp_path)
    x, _ = toy_data()
    assert np.allclose(RiskModel.load(tmp_path).probability(x), model.probability(x))


def test_loading_a_model_trained_on_other_features_is_refused(tmp_path: Path) -> None:
    trained_model().save(tmp_path)
    meta = tmp_path / "risk_meta.json"
    meta.write_text(meta.read_text(encoding="utf-8").replace('"n_errors"', '"renamed"'))
    with pytest.raises(ValueError, match="different feature list"):
        RiskModel.load(tmp_path)
