from __future__ import annotations

import math

from .evidence import exact_evidence
from .models import MatchEvidence


def _affine_stats(query: list[int], target: list[int]) -> tuple[int, int, int, int, int, int]:
    # Integer cross-products avoid false exact matches and catastrophic
    # cancellation on high-magnitude data. Slope and intercept share a denominator.
    n = len(query)
    sx = sum(target)
    sy = sum(query)
    xx = n * sum(x * x for x in target) - sx * sx
    yy = n * sum(y * y for y in query) - sy * sy
    xy = n * sum(x * y for x, y in zip(target, query)) - sx * sy
    if xx == 0:
        return 0, sy, n, xx, yy, xy
    return n * xy, sy * xx - sx * xy, n * xx, xx, yy, xy


def _pearson(xx: int, yy: int, xy: int) -> float:
    if not xx or not yy or not xy:
        return 0.0
    numer, denom = xy * xy, xx * yy
    squared = numer / denom
    # The square may underflow even when the correlation is representable.
    if squared < 1e-308:
        shift = (denom.bit_length() - numer.bit_length()) // 2
        magnitude = math.ldexp(math.sqrt((numer << (2 * shift)) / denom), -shift) if shift <= 1075 else 0.0
    else:
        magnitude = math.sqrt(squared)
    return -magnitude if xy < 0 else magnitude


def _float_ratio(num: int, den: int) -> float:
    try:
        return num / den
    except OverflowError:
        return -math.inf if num < 0 else math.inf


def _mse(n: int, xx: int, yy: int, xy: int) -> float:
    return _float_ratio(yy * xx - xy * xy, n * n * xx) if xx else _float_ratio(yy, n * n)


def variance(values: list[int]) -> float | None:
    """Population variance for a heuristic; None if undefined or too large."""
    n = len(values)
    if n < 2:
        return None
    # Center on an integer anchor before squaring to preserve tiny differences
    # between huge terms without multiplying thousands of unnecessary digits.
    centered = [x - values[0] for x in values]
    result = _float_ratio(n * sum(x * x for x in centered) - sum(centered) ** 2, n * n)
    return result if math.isfinite(result) else None


def correlation(x: list[int], y: list[int]) -> float:
    """Pearson correlation over the common prefix; 0 for zero variance."""
    n = min(len(x), len(y))
    return _pearson(*_affine_stats(x[:n], y[:n])[3:])


def mse_after_scale_offset(query: list[int], target: list[int]) -> tuple[float, float, float]:
    """Least squares (MSE, scale, offset) over the common prefix."""
    n = min(len(query), len(target))
    if n == 0:
        return float("inf"), 0.0, 0.0
    a, b, den, xx, yy, xy = _affine_stats(query[:n], target[:n])
    return _mse(n, xx, yy, xy), _float_ratio(a, den), _float_ratio(b, den)


def _affine_errors(
    query: list[int], target: list[int], a: int, b: int, den: int
) -> tuple[int, int | None, float]:
    matched = 0
    first_disagreement = None
    error = 0.0
    for i, (y, x) in enumerate(zip(query, target)):
        expected, actual = a * x + b, den * y
        if expected == actual:
            matched += 1
        else:
            if first_disagreement is None:
                first_disagreement = i
            error += min(1.0, abs(expected - actual) / max(den, abs(expected), abs(actual)))
    return matched, first_disagreement, error / len(query)


def affine_similarity(
    query: list[int], target: list[int]
) -> tuple[float, float, float, float, MatchEvidence, float]:
    """Common-prefix fit plus a separate prefix-fit/test on the last quarter."""
    n = min(len(query), len(target))
    if n == 0:
        evidence = exact_evidence(len(query), 0, query_start=None)
        evidence["agreement"] = "disagreement"
        return 0.0, math.inf, 0.0, 0.0, evidence, 0.0
    q, t = query[:n], target[:n]
    a, b, den, xx, yy, xy = _affine_stats(q, t)
    matched, first_disagreement, error = _affine_errors(q, t, a, b, den)
    evidence = exact_evidence(len(query), n)
    if first_disagreement is not None:
        evidence.update(agreement="approximate", matched_terms=matched, first_disagreement=first_disagreement)
    if n >= 5:
        holdout = max(2, n // 4)
        fit = n - holdout
        ha, hb, hd, *_ = _affine_stats(q[:fit], t[:fit])
        held_out_matched, _, held_out_error = _affine_errors(q[fit:], t[fit:], ha, hb, hd)
        evidence.update(
            fit_terms=fit,
            holdout_terms=holdout,
            holdout_matched=held_out_matched,
            holdout_error=held_out_error,
        )
        error = max(error, held_out_error)
    return (
        _pearson(xx, yy, xy), _mse(n, xx, yy, xy), _float_ratio(a, den), _float_ratio(b, den),
        evidence, (n / len(query)) * (1 - error),
    )


def growth_rate(values: list[int]) -> float:
    """
    Rough growth rate estimate: average of log(|a_n|+1)/(n+1) over available terms.
    Returns 0 if no terms or all zeros.
    """
    acc = 0.0
    count = 0
    for idx, v in enumerate(values):
        mag = abs(v)
        if mag == 0:
            continue
        acc += math.log(mag + 1) / (idx + 1)
        count += 1
    if count == 0:
        return 0.0
    return acc / count
