"""Statistics: impossible outcomes, the G-test, the chi-square tail and Holm's correction."""

from __future__ import annotations

import math

import pytest
from qisdebug.core import stats


@pytest.mark.parametrize(
    ("statistic", "dof", "expected"),
    [
        (3.841458820694124, 1, 0.05),
        (5.991464547107979, 2, 0.05),
        (18.307038053275146, 10, 0.05),
        (0.5, 3, 0.918891),
    ],
)
def test_chi2_survival_matches_reference_values(
    statistic: float, dof: int, expected: float
) -> None:
    """chi2_sf agrees with tabulated chi-square tail probabilities."""
    assert math.isclose(stats.chi2_sf(statistic, dof), expected, rel_tol=1e-4)


def test_impossible_outcomes_ignore_unobserved_and_possible_keys() -> None:
    """Only observed outcomes with zero exact probability are impossible."""
    exact = {"00": 0.5, "11": 0.5}
    assert stats.impossible_outcomes({"00": 10, "01": 1, "10": 0}, exact) == ["01"]


def test_g_test_accepts_fair_counts_and_rejects_skewed_ones() -> None:
    """Fair coin counts pass; heavily skewed counts get a tiny p-value."""
    exact = {"0": 0.5, "1": 0.5}
    assert stats.g_test({"0": 505, "1": 495}, exact)[2] > 0.5
    assert stats.g_test({"0": 900, "1": 100}, exact)[2] < 1e-50


def test_holm_steps_down() -> None:
    """Holm rejects the smallest p-values while they stay under alpha / remaining."""
    assert stats.holm([0.001, 0.03, 0.04], 0.05) == [True, False, False]
    assert stats.holm([0.001, 0.02, 0.04], 0.05) == [True, True, True]
    assert stats.holm([0.01, 0.02], 0.05) == [True, True]
