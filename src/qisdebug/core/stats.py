"""Statistics for comparing sampled counts with exact probabilities.

Two tests, from strongest to weakest evidence:

* **Impossible outcomes.** An outcome observed at least once whose exact
  probability is below :data:`IMPOSSIBLE` cannot be shot noise.
* **G-test.** For outcomes that are possible, a likelihood-ratio test of the
  counts against the exact distribution, with expected counts below 5 pooled
  into one bin. p-values across a run are corrected with Holm's method.

The chi-square tail uses the regularized upper incomplete gamma function, so
this module needs only the standard library.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

IMPOSSIBLE = 1e-12
MIN_EXPECTED = 5.0
_EPSILON = 1e-14
_MAX_ITERATIONS = 500


def impossible_outcomes(counts: Mapping[str, int], exact: Mapping[str, float]) -> list[str]:
    """Return the observed outcomes whose exact probability is effectively zero."""
    return sorted(
        key for key, count in counts.items() if count > 0 and exact.get(key, 0.0) < IMPOSSIBLE
    )


def g_test(counts: Mapping[str, int], exact: Mapping[str, float]) -> tuple[float, int, float]:
    """Return ``(G, degrees_of_freedom, p_value)`` for ``counts`` against ``exact``.

    Impossible outcomes are excluded (they are reported separately). Returns
    ``(0.0, 0, 1.0)`` when there is nothing to test.
    """
    shots = sum(counts.values())
    if shots == 0:
        return 0.0, 0, 1.0
    bins: list[tuple[float, float]] = []
    pooled_observed = 0.0
    pooled_expected = 0.0
    for key, probability in exact.items():
        if probability < IMPOSSIBLE:
            continue
        expected = probability * shots
        observed = float(counts.get(key, 0))
        if expected < MIN_EXPECTED:
            pooled_observed += observed
            pooled_expected += expected
        else:
            bins.append((observed, expected))
    if pooled_expected > 0:
        bins.append((pooled_observed, pooled_expected))
    if len(bins) < 2:
        return 0.0, 0, 1.0
    statistic = 2.0 * sum(o * math.log(o / e) for o, e in bins if o > 0)
    dof = len(bins) - 1
    return statistic, dof, chi2_sf(statistic, dof)


def two_sample_g_test(
    first: Mapping[str, int], second: Mapping[str, int]
) -> tuple[float, int, float]:
    """Return ``(G, degrees_of_freedom, p_value)`` for whether two count sets share a distribution.

    A G-test of homogeneity on the 2-by-k table of outcomes. Outcomes whose
    expected count is below ``MIN_EXPECTED`` in either row are pooled into
    one bin. Returns ``(0.0, 0, 1.0)`` when there is nothing to test.
    """
    totals = (sum(first.values()), sum(second.values()))
    if min(totals) == 0:
        return 0.0, 0, 1.0
    bins: list[tuple[float, float]] = []
    pooled = (0.0, 0.0)
    for key in set(first) | set(second):
        pair = (float(first.get(key, 0)), float(second.get(key, 0)))
        if sum(pair) * min(totals) / sum(totals) < MIN_EXPECTED:
            pooled = (pooled[0] + pair[0], pooled[1] + pair[1])
        else:
            bins.append(pair)
    if sum(pooled) > 0:
        bins.append(pooled)
    if len(bins) < 2:
        return 0.0, 0, 1.0
    statistic = 2.0 * sum(
        observed * math.log(observed * sum(totals) / (sum(pair) * row))
        for pair in bins
        for observed, row in zip(pair, totals)
        if observed > 0
    )
    return statistic, len(bins) - 1, chi2_sf(statistic, len(bins) - 1)


def chi2_sf(statistic: float, dof: int) -> float:
    """Return the chi-square survival function P(X >= statistic) for ``dof`` degrees of freedom."""
    if statistic <= 0:
        return 1.0
    return regularized_gamma_q(dof / 2.0, statistic / 2.0)


def regularized_gamma_q(a: float, x: float) -> float:
    """Return Q(a, x), the regularized upper incomplete gamma function."""
    if x < a + 1.0:
        return 1.0 - _gamma_p_series(a, x)
    return _gamma_q_continued_fraction(a, x)


def _gamma_p_series(a: float, x: float) -> float:
    term = 1.0 / a
    total = term
    denominator = a
    for _ in range(_MAX_ITERATIONS):
        denominator += 1.0
        term *= x / denominator
        total += term
        if abs(term) < abs(total) * _EPSILON:
            break
    return total * math.exp(-x + a * math.log(x) - math.lgamma(a))


def _gamma_q_continued_fraction(a: float, x: float) -> float:
    tiny = 1e-300
    b = x + 1.0 - a
    c = 1.0 / tiny
    d = 1.0 / b
    h = d
    for i in range(1, _MAX_ITERATIONS):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        d = tiny if abs(d) < tiny else d
        c = b + an / c
        c = tiny if abs(c) < tiny else c
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < _EPSILON:
            break
    return math.exp(-x + a * math.log(x) - math.lgamma(a)) * h


def holm(p_values: Sequence[float], alpha: float) -> list[bool]:
    """Return, for each p-value, whether it is significant under Holm's step-down correction."""
    order = sorted(range(len(p_values)), key=lambda i: p_values[i])
    significant = [False] * len(p_values)
    total = len(p_values)
    for rank, index in enumerate(order):
        if p_values[index] > alpha / (total - rank):
            break
        significant[index] = True
    return significant
