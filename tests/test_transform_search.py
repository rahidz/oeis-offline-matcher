from itertools import count
from pathlib import Path

import pytest

from oeis_matcher.build_index import build_index
from oeis_matcher.query import parse_query
from oeis_matcher.search_cursor import SearchCursor
from oeis_matcher.transform_search import search_transform_matches
from oeis_matcher.transforms import (
    Transform,
    _factor,
    _TransformDeadlineReached,
    abs_transform,
    cumulative_product_transform,
    default_transforms,
    diff_transform,
    hankel_transform,
    j_fraction_transform,
    make_affine,
    make_scale,
    make_shift,
    omega_transform,
    s_fraction_transform,
)


def _make_sample_raw(tmp_path: Path):
    stripped = tmp_path / "stripped.txt"
    names = tmp_path / "names.txt"
    stripped.write_text(
        "\n".join(
            [
                "A100000 2,4,6,8,10",
                "A100001 1,2,3,4,5",
            ]
        ),
        encoding="utf-8",
    )
    names.write_text(
        "\n".join(
            [
                "A100000 Twice the naturals",
                "A100001 Naturals",
            ]
        ),
        encoding="utf-8",
    )
    return stripped, names


def test_transform_scale_hits_scaled_sequence(tmp_path: Path):
    stripped, names = _make_sample_raw(tmp_path)
    db = tmp_path / "oeis.db"
    build_index(stripped, names, None, db, max_terms=10)

    query = parse_query("1,2,3,4,5", allow_subsequence=False)
    transforms = default_transforms(scale_values=(2,), shift_values=(), allow_diff=False, allow_partial_sum=False, allow_abs=False)

    matches = search_transform_matches(
        query,
        db,
        max_depth=1,
        transforms=transforms,
        limit=5,
        snippet_len=5,
    )

    ids = [m.id for m in matches]
    assert "A100000" in ids
    hit = next(m for m in matches if m.id == "A100000")
    assert hit.transform_desc is not None and "scale(2)" in hit.transform_desc
    assert hit.explanation and "Multiply by 2" in hit.explanation


def test_complexity_cap_does_not_let_an_expensive_chain_shadow_a_cheap_one(tmp_path):
    stripped, names = _make_sample_raw(tmp_path)
    db = tmp_path / "oeis.db"
    build_index(stripped, names, None, db)

    transforms = [Transform("expensive_twice", make_scale(2).func, complexity=4), make_scale(2)]
    hits = search_transform_matches(
        parse_query("1,2,3,4,5"), db, transforms=transforms, max_depth=1, max_complexity=0.7,
    )
    assert [(m.id, m.transform_desc) for m in hits] == [("A100000", "scale(2)")]


def test_transform_prefix_score_is_independent_of_target_domain_origin(tmp_path):
    stripped, offsets = tmp_path / "stripped.txt", tmp_path / "offsets.txt"
    origins = {"A800001": -1, "A800002": 0, "A800003": 1}
    stripped.write_text("".join(f"{seq_id} 2,4,6,8,10\n" for seq_id in origins))
    offsets.write_text("".join(f"{seq_id} {origin},1\n" for seq_id, origin in origins.items()))
    db = tmp_path / "oeis.db"
    build_index(stripped, None, None, db, offsets_path=offsets)

    hits = search_transform_matches(parse_query("1,2,3,4,5"), db, transforms=[make_scale(2)], max_depth=1)

    assert {hit.id: hit.seq_offset[0] for hit in hits} == origins
    assert len({hit.score for hit in hits}) == 1


@pytest.mark.parametrize("transform", [hankel_transform(), s_fraction_transform(), j_fraction_transform("beta")])
def test_moment_transforms_can_retrieve_constant_coefficients(tmp_path, transform):
    stripped = tmp_path / "stripped.txt"
    stripped.write_text("A000012 " + ",".join(["1"] * 10) + "\n")
    db = tmp_path / "oeis.db"
    build_index(stripped, None, None, db)
    query = parse_query("1,1,2,5,14,42,132,429,1430,4862")
    [hit] = search_transform_matches(query, db, transforms=[transform], max_depth=1)
    assert hit.id == "A000012" and hit.transform_desc == transform.name


def test_indexed_subsequence_pass_preserves_wide_fallback_and_resume(tmp_path):
    stripped = tmp_path / "stripped.txt"
    stripped.write_text(
        "A800000 2,6,10,18,30,43\n"  # Prefix key collision, not a valid match.
        "A800001 7,2,6,10,18,30,44\n"  # Indexed at offset 1.
        "A800002 6,6,6,6,6,6,2,6,10,18,30,44\n"  # Fallback at offset 6.
    )
    db = tmp_path / "oeis.db"
    build_index(stripped, None, None, db)
    query = parse_query("1,3,5,9,15,22", allow_subsequence=True)
    settings = dict(transforms=[make_scale(3), make_scale(2)], max_depth=1, full_scan=True)

    seen = []
    expected = search_transform_matches(query, db, on_match=seen.append, **settings)
    assert [(m.id, m.offset) for m in seen] == [("A800001", 1), ("A800002", 6)]
    assert len(expected) == 2

    row = {}
    checkpoints = []
    resumed = []
    for _ in range(10):
        clock = count()
        cursor = SearchCursor(row)
        hits = search_transform_matches(
            query, db, on_match=resumed.append, cursor=cursor,
            time_fn=lambda: next(clock) / 1000, max_time_s=0.015, **settings
        )
        if not cursor.paused:
            break
        row = cursor.snapshot()
        checkpoints.append(row["position"])
    else:
        pytest.fail("transform subsequence search did not resume past both passes")
    assert checkpoints[0][0] == 0
    assert checkpoints[-1][0] == 1
    assert all(a < b for a, b in zip(checkpoints, checkpoints[1:]))
    assert hits == expected and resumed == seen


def test_bounded_factorization_recognizes_large_prime_cofactor():
    # This signed Stirling transform output previously ran trial division for
    # the square root of its final prime factor, ignoring the search deadline.
    assert _factor(427303243948082917274, lambda: False) == {2: 1, 137: 1, 1559500890321470501: 1}


def test_factorization_checks_deadline_during_rho():
    time_up = iter([False] * 15 + [True])
    with pytest.raises(_TransformDeadlineReached):
        _factor(1_000_000_007 * 1_000_000_009, lambda: next(time_up))


def test_hard_factorization_does_not_block_other_chains(tmp_path: Path):
    stripped, names = _make_sample_raw(tmp_path)
    db = tmp_path / "oeis.db"
    build_index(stripped, names, None, db, max_terms=10)
    query = parse_query("1,2,3,4,5")
    semiprime = (2**61 - 1) * (2**89 - 1)
    cursor = SearchCursor()

    matches = search_transform_matches(
        query, db, max_time_s=1.0, cursor=cursor, full_scan=True,
        transforms=[Transform("inflate", lambda seq: [semiprime * n for n in seq]), omega_transform(), make_scale(2)],
    )

    assert not cursor.paused
    assert cursor.work == 1
    assert any(match.id == "A100000" and match.transform_desc == "scale(2)" for match in matches)


def test_transform_extra_ops(tmp_path: Path):
    stripped = tmp_path / "stripped.txt"
    names = tmp_path / "names.txt"
    stripped.write_text(
        "\n".join(
            [
                "A100100 1,2,3,4,5,6",
                "A100101 1,1,1,1,1,1",
                "A100102 1,3,5,7,9,11",
                "A100103 1,2,6,24,120",
            ]
        ),
        encoding="utf-8",
    )
    names.write_text(
        "\n".join(
            [
                "A100100 Naturals",
                "A100101 Ones",
                "A100102 Odds",
                "A100103 Factorials-ish",
            ]
        ),
        encoding="utf-8",
    )
    db = tmp_path / "oeis.db"
    build_index(stripped, names, None, db, max_terms=8)

    query = parse_query("1,2,3,4")

    transforms = default_transforms(
        scale_values=(2,),
        shift_values=(),
        allow_diff=False,
        allow_partial_sum=False,
        allow_abs=False,
        allow_gcd_norm=False,
        allow_cumprod=True,
        allow_even_odd=True,
        allow_reverse=True,
        moving_sum_windows=(2,),
    )

    matches = search_transform_matches(query, db, max_depth=1, transforms=transforms, limit=10)
    ids = {m.id for m in matches}
    assert "A100103" in ids


def test_cumprod_sparse_collapse_chain_is_dropped(tmp_path: Path):
    stripped = tmp_path / "stripped.txt"
    names = tmp_path / "names.txt"
    stripped.write_text("A100110 1,0,0,0,0\n", encoding="utf-8")
    names.write_text("A100110 One then zeros\n", encoding="utf-8")
    db = tmp_path / "oeis.db"
    build_index(stripped, names, None, db, max_terms=10)

    query = parse_query("1,2,2,5,2,4")
    transforms = [diff_transform(), cumulative_product_transform()]

    matches = search_transform_matches(
        query,
        db,
        max_depth=2,
        transforms=transforms,
        limit=5,
        full_scan=True,
    )
    assert matches == []


def test_zero_collapsing_chain_is_dropped(tmp_path: Path):
    stripped = tmp_path / "stripped.txt"
    names = tmp_path / "names.txt"
    stripped.write_text(
        "\n".join(
            [
                "A900000 0,0,0,0,0",
            ]
        ),
        encoding="utf-8",
    )
    names.write_text(
        "\n".join(
            [
                "A900000 Zeroes",
            ]
        ),
        encoding="utf-8",
    )
    db = tmp_path / "oeis.db"
    build_index(stripped, names, None, db, max_terms=10)

    query = parse_query("2,4,7,13")
    transforms = [
        make_affine(-1, 2),
        cumulative_product_transform(),
    ]

    matches = search_transform_matches(
        query,
        db,
        max_depth=2,
        transforms=transforms,
        limit=5,
        full_scan=True,
    )
    assert matches == []


def test_binomial_transform_hits_powers_of_two(tmp_path: Path):
    stripped = tmp_path / "stripped.txt"
    names = tmp_path / "names.txt"
    stripped.write_text("A930000 1,2,4,8,16\nA930001 1,1,1,1,1\n", encoding="utf-8")
    names.write_text("A930000 Powers of two\nA930001 Ones\n", encoding="utf-8")
    db = tmp_path / "oeis.db"
    build_index(stripped, names, None, db, max_terms=6)

    query = parse_query("1,1,1,1,1")
    transforms = default_transforms(
        scale_values=(),
        shift_values=(),
        allow_diff=False,
        allow_partial_sum=False,
        allow_abs=False,
        allow_gcd_norm=False,
        allow_binomial=True,
    )

    matches = search_transform_matches(
        query,
        db,
        max_depth=1,
        transforms=transforms,
        limit=5,
        full_scan=True,
    )
    ids = {m.id for m in matches}
    assert "A930000" in ids


def test_euler_transform_hits_omega_like(tmp_path: Path):
    stripped = tmp_path / "stripped.txt"
    names = tmp_path / "names.txt"
    stripped.write_text("A940000 0,1,1,1,1,1\nA940001 0,1,3,4,7,6\n", encoding="utf-8")
    names.write_text("A940000 Ones-offset\nA940001 Euler transform of ones\n", encoding="utf-8")
    db = tmp_path / "oeis.db"
    build_index(stripped, names, None, db, max_terms=8)

    query = parse_query("0,1,1,1,1,1")
    transforms = default_transforms(
        scale_values=(),
        shift_values=(),
        allow_diff=False,
        allow_partial_sum=False,
        allow_abs=False,
        allow_gcd_norm=False,
        allow_euler=True,
    )

    matches = search_transform_matches(
        query,
        db,
        max_depth=1,
        transforms=transforms,
        limit=5,
        full_scan=True,
    )
    ids = {m.id for m in matches}
    assert "A940001" in ids

def test_constant_collapsing_chain_is_dropped(tmp_path: Path):
    stripped = tmp_path / "stripped.txt"
    names = tmp_path / "names.txt"
    stripped.write_text(
        "\n".join(
            [
                "A900010 2,2,2,2,2",
                "A900011 3,4,5,6,7",
            ]
        ),
        encoding="utf-8",
    )
    names.write_text(
        "\n".join(
            [
                "A900010 Constant twos",
                "A900011 Sample linear",
            ]
        ),
        encoding="utf-8",
    )
    db = tmp_path / "oeis.db"
    build_index(stripped, names, None, db, max_terms=10)

    query = parse_query("3,4,5,6")
    transforms = [make_affine(0, 2)]

    matches = search_transform_matches(
        query,
        db,
        max_depth=1,
        transforms=transforms,
        limit=5,
        full_scan=True,
    )
    ids = [m.id for m in matches]
    # Constant transform outputs are now filtered for non-constant queries
    assert "A900010" not in ids


def test_constant_outputs_can_be_opted_in(tmp_path: Path):
    stripped = tmp_path / "stripped.txt"
    names = tmp_path / "names.txt"
    stripped.write_text(
        "\n".join(
            [
                "A900010 2,2,2,2,2",
                "A900011 3,4,5,6,7",
            ]
        ),
        encoding="utf-8",
    )
    names.write_text(
        "\n".join(
            [
                "A900010 Constant twos",
                "A900011 Sample linear",
            ]
        ),
        encoding="utf-8",
    )
    db = tmp_path / "oeis.db"
    build_index(stripped, names, None, db, max_terms=10)

    query = parse_query("3,4,5,6")
    transforms = [make_affine(0, 2)]

    matches = search_transform_matches(
        query,
        db,
        max_depth=1,
        transforms=transforms,
        limit=5,
        full_scan=True,
        allow_constant_outputs=True,
    )
    ids = [m.id for m in matches]
    assert "A900010" in ids


def test_full_scan_prefers_best_scoring_match(tmp_path: Path):
    stripped = tmp_path / "stripped.txt"
    names = tmp_path / "names.txt"
    stripped.write_text(
        "\n".join(
            [
                "A910000 2,3,4",
                "A910001 2,4,6,8",
            ]
        ),
        encoding="utf-8",
    )
    names.write_text(
        "\n".join(
            [
                "A910000 Shifted naturals",
                "A910001 Doubled naturals",
            ]
        ),
        encoding="utf-8",
    )
    db = tmp_path / "oeis.db"
    build_index(stripped, names, None, db, max_terms=10)

    query = parse_query("1,2,3,4")
    transforms = [make_shift(1), make_scale(2)]

    matches = search_transform_matches(
        query,
        db,
        max_depth=1,
        transforms=transforms,
        limit=1,
        full_scan=True,
    )

    assert matches
    assert matches[0].id == "A910001"


def test_transform_search_respects_max_time(tmp_path: Path):
    stripped, names = _make_sample_raw(tmp_path)
    db = tmp_path / "oeis.db"
    build_index(stripped, names, None, db, max_terms=10)

    query = parse_query("1,2,3,4,5")
    clock = {"now": 0.0}

    def advance(seq):
        clock["now"] = 2.0
        return [2 * value for value in seq]

    transforms = [make_shift(0), Transform("scale_after_deadline", advance)]

    matches = search_transform_matches(
        query,
        db,
        max_depth=1,
        transforms=transforms,
        limit=5,
        full_scan=True,
        max_time_s=1.0,
        time_fn=lambda: clock["now"],
    )
    # Only first chain processed before time cap triggers
    assert len(matches) == 1


def test_transform_search_deduplicates_same_transformed_terms(tmp_path: Path):
    stripped = tmp_path / "stripped.txt"
    names = tmp_path / "names.txt"
    stripped.write_text("A920000 1,1,1,1\n", encoding="utf-8")
    names.write_text("A920000 Ones\n", encoding="utf-8")
    db = tmp_path / "oeis.db"
    build_index(stripped, names, None, db, max_terms=10)

    query = parse_query("1,-1,1,-1")
    transforms = [abs_transform(), make_scale(-1)]

    matches = search_transform_matches(
        query,
        db,
        max_depth=2,
        transforms=transforms,
        limit=5,
        full_scan=True,
    )
    # abs(q) and scale(-1)->abs both collapse to constants; filtered for non-constant query
    ids = [m.id for m in matches]
    assert ids == []


def test_low_diversity_transforms_filtered(tmp_path: Path):
    stripped = tmp_path / "stripped.txt"
    names = tmp_path / "names.txt"
    stripped.write_text(
        "\n".join(
            [
                "A950000 0,1,2,3,4,5",
            ]
        ),
        encoding="utf-8",
    )
    names.write_text("A950000 Simple\n", encoding="utf-8")
    db = tmp_path / "oeis.db"
    build_index(stripped, names, None, db, max_terms=10)

    query = parse_query("10,9,8,7,6")
    from oeis_matcher.transforms import mod_transform

    transforms = [mod_transform(2)]

    matches = search_transform_matches(
        query,
        db,
        max_depth=1,
        transforms=transforms,
        limit=5,
        full_scan=True,
    )
    assert matches == []


def test_transform_results_dedup_by_id(tmp_path: Path):
    stripped = tmp_path / "stripped.txt"
    names = tmp_path / "names.txt"
    stripped.write_text(
        "\n".join(
            [
                "A920000 2,4,6,8",
            ]
        ),
        encoding="utf-8",
    )
    names.write_text("A920000 Doubled naturals", encoding="utf-8")
    db = tmp_path / "oeis.db"
    build_index(stripped, names, None, db, max_terms=10)

    query = parse_query("1,2,3,4")
    transforms = [make_scale(2), make_affine(2, 0)]

    matches = search_transform_matches(
        query,
        db,
        max_depth=1,
        transforms=transforms,
        limit=5,
        full_scan=True,
    )

    assert len(matches) == 1
    assert matches[0].id == "A920000"


def test_constant_outputs_filtered_for_nonconstant_query(tmp_path: Path):
    stripped = tmp_path / "stripped.txt"
    names = tmp_path / "names.txt"
    stripped.write_text(
        "\n".join(
            [
                "A930100 1,1,1,1,1",
                "A930101 1,2,3,4,5",
            ]
        ),
        encoding="utf-8",
    )
    names.write_text("A930100 Ones\nA930101 Naturals\n", encoding="utf-8")
    db = tmp_path / "oeis.db"
    build_index(stripped, names, None, db, max_terms=10)

    query = parse_query("1,2,3,4,5")
    from oeis_matcher.transforms import run_length_encode_transform

    transforms = [run_length_encode_transform()]

    matches = search_transform_matches(
        query,
        db,
        max_depth=1,
        transforms=transforms,
        limit=5,
        full_scan=True,
    )
    ids = {m.id for m in matches}
    assert "A930100" not in ids


def test_diff_chain_not_dropped_by_low_variance_guard(tmp_path: Path):
    """
    Regression: low-variance guard must not suppress legitimate low-diversity
    chains like diff/partial_sum inverses.
    """
    stripped = tmp_path / "stripped.txt"
    names = tmp_path / "names.txt"
    stripped.write_text(
        "\n".join(
            [
                # Intentionally low-variance base sequence.
                "A980000 1,1,1,1,1,1,2,2,2,2",
            ]
        ),
        encoding="utf-8",
    )
    names.write_text("A980000 Low-variance sample\n", encoding="utf-8")
    db = tmp_path / "oeis.db"
    build_index(stripped, names, None, db, max_terms=16)

    # Query is cumulative sums with a leading 0, so diff(query) = stored base.
    # This creates a large query variance / transformed variance gap.
    query = parse_query("0,1,2,3,4,5,6,8,10")
    transforms = default_transforms(
        scale_values=(),
        beta_values=(),
        shift_values=(),
        allow_diff=True,
        diff_orders=(1,),
        allow_partial_sum=False,
        allow_abs=False,
        allow_gcd_norm=False,
    )

    matches = search_transform_matches(
        query,
        db,
        max_depth=1,
        transforms=transforms,
        limit=50,
        full_scan=True,
    )
    ids = {m.id for m in matches}
    assert "A980000" in ids


def test_alt_sign_transform_search(tmp_path: Path):
    stripped = tmp_path / "stripped.txt"
    names = tmp_path / "names.txt"
    stripped.write_text("A981000 1,-2,3,-4,5,-6\n", encoding="utf-8")
    names.write_text("A981000 Alternating signed naturals\n", encoding="utf-8")
    db = tmp_path / "oeis.db"
    build_index(stripped, names, None, db, max_terms=16)

    query = parse_query("1,2,3,4,5,6")
    transforms = default_transforms(
        scale_values=(),
        beta_values=(),
        shift_values=(),
        allow_alt_sign=True,
        allow_diff=False,
        allow_partial_sum=False,
        allow_abs=False,
        allow_gcd_norm=False,
    )
    matches = search_transform_matches(query, db, max_depth=1, transforms=transforms, limit=10, full_scan=True)
    ids = {m.id for m in matches}
    assert "A981000" in ids


def test_ratio_int_transform_search(tmp_path: Path):
    stripped = tmp_path / "stripped.txt"
    names = tmp_path / "names.txt"
    stripped.write_text("A981100 2,2,2,2,2\n", encoding="utf-8")
    names.write_text("A981100 Constant twos\n", encoding="utf-8")
    db = tmp_path / "oeis.db"
    build_index(stripped, names, None, db, max_terms=16)

    query = parse_query("1,2,4,8,16,32")
    transforms = default_transforms(
        scale_values=(),
        beta_values=(),
        shift_values=(),
        allow_diff=False,
        allow_partial_sum=False,
        allow_abs=False,
        allow_gcd_norm=False,
        allow_ratio_int=True,
    )
    matches = search_transform_matches(query, db, max_depth=1, transforms=transforms, limit=10, full_scan=True)
    ids = {m.id for m in matches}
    assert "A981100" in ids


def test_euler_ogf_and_inverse_transform_search(tmp_path: Path):
    stripped = tmp_path / "stripped.txt"
    names = tmp_path / "names.txt"
    stripped.write_text(
        "\n".join(
            [
                "A982000 0,1,1,1,1,1",
                "A982001 1,1,2,3,5,7",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    names.write_text(
        "\n".join(
            [
                "A982000 Ones with zero offset",
                "A982001 Euler OGF transform of A982000",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    db = tmp_path / "oeis.db"
    build_index(stripped, names, None, db, max_terms=16)

    query = parse_query("0,1,1,1,1,1")
    transforms = default_transforms(
        scale_values=(),
        beta_values=(),
        shift_values=(),
        allow_diff=False,
        allow_partial_sum=False,
        allow_abs=False,
        allow_gcd_norm=False,
        allow_euler_ogf=True,
    )
    matches = search_transform_matches(query, db, max_depth=1, transforms=transforms, limit=10, full_scan=True)
    ids = {m.id for m in matches}
    assert "A982001" in ids

    inv_query = parse_query("1,1,2,3,5,7")
    inv_transforms = default_transforms(
        scale_values=(),
        beta_values=(),
        shift_values=(),
        allow_diff=False,
        allow_partial_sum=False,
        allow_abs=False,
        allow_gcd_norm=False,
        allow_inverse_euler_ogf=True,
    )
    inv_matches = search_transform_matches(inv_query, db, max_depth=1, transforms=inv_transforms, limit=10, full_scan=True)
    inv_ids = {m.id for m in inv_matches}
    assert "A982000" in inv_ids


def test_stirling_transform_search_roundtrips(tmp_path: Path):
    stripped = tmp_path / "stripped.txt"
    names = tmp_path / "names.txt"
    stripped.write_text(
        "\n".join(
            [
                "A982100 0,1,2,3,4,5",
                "A982101 0,1,3,10,37,151",
                "A982102 0,1,1,-1,2,-6",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    names.write_text(
        "\n".join(
            [
                "A982100 Base sequence",
                "A982101 Stirling2 transform of A982100",
                "A982102 Stirling1 transform of A982100",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    db = tmp_path / "oeis.db"
    build_index(stripped, names, None, db, max_terms=16)

    base_query = parse_query("0,1,2,3,4,5")
    s2_transforms = default_transforms(
        scale_values=(),
        beta_values=(),
        shift_values=(),
        allow_diff=False,
        allow_partial_sum=False,
        allow_abs=False,
        allow_gcd_norm=False,
        allow_stirling2=True,
    )
    s2_matches = search_transform_matches(base_query, db, max_depth=1, transforms=s2_transforms, limit=10, full_scan=True)
    assert "A982101" in {m.id for m in s2_matches}

    s1_transforms = default_transforms(
        scale_values=(),
        beta_values=(),
        shift_values=(),
        allow_diff=False,
        allow_partial_sum=False,
        allow_abs=False,
        allow_gcd_norm=False,
        allow_stirling1=True,
    )
    s1_matches = search_transform_matches(base_query, db, max_depth=1, transforms=s1_transforms, limit=10, full_scan=True)
    assert "A982102" in {m.id for m in s1_matches}

    s2_query = parse_query("0,1,3,10,37,151")
    inv_s2_transforms = default_transforms(
        scale_values=(),
        beta_values=(),
        shift_values=(),
        allow_diff=False,
        allow_partial_sum=False,
        allow_abs=False,
        allow_gcd_norm=False,
        allow_inverse_stirling2=True,
    )
    inv_s2_matches = search_transform_matches(
        s2_query,
        db,
        max_depth=1,
        transforms=inv_s2_transforms,
        limit=10,
        full_scan=True,
    )
    assert "A982100" in {m.id for m in inv_s2_matches}

    s1_query = parse_query("0,1,1,-1,2,-6")
    inv_s1_transforms = default_transforms(
        scale_values=(),
        beta_values=(),
        shift_values=(),
        allow_diff=False,
        allow_partial_sum=False,
        allow_abs=False,
        allow_gcd_norm=False,
        allow_inverse_stirling1=True,
    )
    inv_s1_matches = search_transform_matches(
        s1_query,
        db,
        max_depth=1,
        transforms=inv_s1_transforms,
        limit=10,
        full_scan=True,
    )
    assert "A982100" in {m.id for m in inv_s1_matches}


def test_ogf_inverse_transform_search(tmp_path: Path):
    stripped = tmp_path / "stripped.txt"
    names = tmp_path / "names.txt"
    stripped.write_text("A983000 1,2,3,4,5,6\n", encoding="utf-8")
    names.write_text("A983000 Naturals from 1\n", encoding="utf-8")
    db = tmp_path / "oeis.db"
    build_index(stripped, names, None, db, max_terms=16)

    query = parse_query("1,-2,1,0,0,0")
    transforms = default_transforms(
        scale_values=(),
        beta_values=(),
        shift_values=(),
        allow_diff=False,
        allow_partial_sum=False,
        allow_abs=False,
        allow_gcd_norm=False,
        allow_ogf_inverse=True,
    )
    matches = search_transform_matches(query, db, max_depth=1, transforms=transforms, limit=10, full_scan=True)
    assert "A983000" in {m.id for m in matches}


def test_series_reversion_transform_search(tmp_path: Path):
    stripped = tmp_path / "stripped.txt"
    names = tmp_path / "names.txt"
    stripped.write_text("A983100 0,1,1,2,5,14\n", encoding="utf-8")
    names.write_text("A983100 Catalan-shifted coefficients\n", encoding="utf-8")
    db = tmp_path / "oeis.db"
    build_index(stripped, names, None, db, max_terms=16)

    query = parse_query("0,1,-1,0,0,0")
    transforms = default_transforms(
        scale_values=(),
        beta_values=(),
        shift_values=(),
        allow_diff=False,
        allow_partial_sum=False,
        allow_abs=False,
        allow_gcd_norm=False,
        allow_series_reversion=True,
    )
    matches = search_transform_matches(query, db, max_depth=1, transforms=transforms, limit=10, full_scan=True)
    assert "A983100" in {m.id for m in matches}
