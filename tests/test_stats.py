import math

import pytest

from invoiceguard.evaluation.stats import pct_with_ci, percentile, wilson


def test_wilson_matches_the_v1_published_intervals() -> None:
    # v1 README: "0 of 31 [0.0-11.0]" and "0 of 170 [0.0-2.2]".
    low, high = wilson(0, 31)
    assert low == 0.0
    assert high == pytest.approx(0.110, abs=0.001)
    assert wilson(0, 170)[1] == pytest.approx(0.022, abs=0.001)


def test_wilson_interval_contains_the_estimate() -> None:
    for successes, n in [(1, 10), (5, 10), (9, 10), (120, 200)]:
        low, high = wilson(successes, n)
        assert 0.0 <= low <= successes / n <= high <= 1.0


def test_wilson_with_no_data_is_uninformative() -> None:
    assert wilson(0, 0) == (0.0, 1.0)
    assert pct_with_ci(0, 0) == "n/a"


def test_pct_with_ci_format() -> None:
    assert pct_with_ci(5, 10).startswith("50.0% [")


def test_percentile_interpolates() -> None:
    assert percentile([1.0, 2.0, 3.0, 4.0], 0.5) == 2.5
    assert percentile([7.0], 0.95) == 7.0
    assert math.isnan(percentile([], 0.5))
