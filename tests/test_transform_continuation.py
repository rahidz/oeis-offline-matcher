from dataclasses import replace
from itertools import accumulate

import pytest

from oeis_matcher import transforms as ops
from oeis_matcher.models import Match
from oeis_matcher.transform_continuation import (
    prepare_transform_continuation,
    transform_continuation,
)


@pytest.mark.parametrize("steps", [
    [ops.diff_k_transform(3)],
    [ops.make_shift(2), ops.moving_sum_transform(3), ops.diff_transform()],
    [ops.partial_sum_transform(), ops.make_affine(-2, 17), ops.alternating_sign_transform()],
    [ops.ratio_int_transform(), ops.ratio_int_transform()],
    [ops.xor_index_transform()],
    [ops.binomial_transform()],
    [ops.inverse_binomial_transform()],
    [ops.stirling1_transform()],
    [ops.inverse_stirling1_transform()],
    [ops.stirling2_transform()],
    [ops.inverse_stirling2_transform()],
    [ops.euler_ogf_transform()],
    [ops.inverse_euler_ogf_transform()],
])
def test_frozen_chains_reconstruct_held_out_query_at_stored_offset(steps):
    truth = [1, 2, 8, 64, 1024, 32768, 2097152, 268435456, 68719476736, 35184372088832]
    prefix = truth[:7]
    target, desc = ops.apply_chain(truth, steps)
    visible, _ = ops.apply_chain(prefix, steps)
    m = Match("A000001", None, "subsequence", 2, len(visible), seq_offset=(-91, 1), transform_desc=desc)
    assert transform_continuation(m, prefix, [91, -96, *target], len(truth)) == truth
    assert transform_continuation(replace(m, offset=1), prefix, [91, -96, *target], len(truth)) == []
    assert transform_continuation(replace(m, length=m.length - 1), prefix, [91, -96, *target], len(truth)) == []


def test_euler_ogf_restores_first_input_seed_even_away_from_catalog_origin():
    exponents = [37, 3, -2, 1, 0, 5, 4]
    target = [999] + ops.euler_ogf_transform().apply(exponents)
    assert target[1] == 1
    m = Match("A000001", None, "subsequence", 1, 5, transform_desc="euler_ogf")
    assert transform_continuation(m, exponents[:5], target, 7) == exponents


def test_invalid_tail_stops_at_first_unreconstructible_term():
    m = Match("A000001", None, "prefix", 0, 3, transform_desc="scale(2)")
    assert transform_continuation(m, [1, 2, 3], [2, 4, 6, 8, 9, 12], 6) == [1, 2, 3, 4]
    ratio = replace(m, transform_desc="ratio_int", length=2)
    assert transform_continuation(ratio, [2, 6, 12], [3, 2, 0, 1], 5) == [2, 6, 12, 0]


def test_unsupported_generic_and_inconsistent_traces_do_not_predict():
    for desc in ("rle_len ∘ euler_ogf", "gcd_norm", "shift(-1)", "abs", "scale(0)"):
        m = Match("A000001", None, "prefix", 0, 3, transform_desc=desc)
        assert prepare_transform_continuation(m, [1, 2, 3], 5) is None

    m = Match("A000001", None, "prefix", 0, 3, transform_desc="partial_sum")
    target = list(accumulate([1, 2, 3, 4, 5]))
    assert transform_continuation(m, [1, 2, 3], target, 5) == [1, 2, 3, 4, 5]
    assert prepare_transform_continuation(replace(m, transform_quality={"kind": "generic"}), [1, 2, 3], 5) is None
    trace = {
        "name": "partial_sum", "description": "Partial sums", "input_length": 3, "output_length": 3,
        "input_distinct": 3, "output_distinct": 3, "output_preview": [1, 2, 3],
    }
    assert prepare_transform_continuation(replace(m, transform_steps=[trace]), [1, 2, 3], 5) is None
    assert prepare_transform_continuation(m, [1, 2, 3], 5, should_stop=lambda: True) is None
