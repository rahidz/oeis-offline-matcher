import math

import pytest

from oeis_matcher.similarity import affine_similarity, correlation, growth_rate, mse_after_scale_offset, variance


def test_correlation_basic():
    assert abs(correlation([1, 2, 3], [2, 4, 6]) - 1.0) < 1e-9
    assert correlation([1, 1, 1], [2, 3, 4]) == 0.0


def test_correlation_does_not_underflow_when_only_its_square_is_too_small():
    huge = 10**200
    assert 0 < correlation([0, 1, 0], [huge, 1, -huge]) < 1e-200


def test_mse_scale_offset():
    mse, a, b = mse_after_scale_offset([2, 4, 6], [1, 2, 3])
    assert abs(a - 2.0) < 1e-9
    assert abs(b) < 1e-9
    assert mse < 1e-9


def test_wide_integer_similarity_keeps_exact_agreement():
    big = 10**1000
    corr, mse, scale, offset, evidence, quality = affine_similarity(
        [big, 2 * big, 3 * big, 5 * big, 8 * big], [1, 2, 3, 5, 8]
    )
    assert (corr, mse, scale, offset, quality) == (1, 0, math.inf, 0, 1)
    assert evidence["holdout_matched"] == 2
    assert mse_after_scale_offset([1, big, 2], [1, 2, 3])[0] == math.inf
    assert growth_rate([big]) == pytest.approx(1000 * math.log(10))
    assert variance([big, big + 4]) == 4
    assert variance([0, big]) is None


@pytest.mark.parametrize(("query", "target"), [([], [2]), ([1], []), ([], [])])
def test_empty_overlap_does_not_assert_agreement(query, target):
    corr, mse, scale, offset, evidence, quality = affine_similarity(query, target)
    assert (corr, mse, scale, offset, quality) == (0, math.inf, 0, 0, 0)
    assert (evidence["compared_terms"], evidence["agreement"]) == (0, "disagreement")
