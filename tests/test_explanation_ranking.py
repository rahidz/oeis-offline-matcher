from __future__ import annotations

from dataclasses import replace

import pytest

from oeis_matcher.evidence import exact_evidence
from oeis_matcher.explanation_ranking import rerank_explanations
from oeis_matcher.models import CombinationMatch, Match


def _tm(score: float, desc: str, *, sid: str = "A000045") -> Match:
    return Match(
        id=sid,
        name=None,
        match_type="prefix",
        offset=0,
        length=6,
        score=score,
        transform_desc=desc,
    )


def _cm(score: float, expr: str, *, ids: tuple[str, str] = ("A000027", "A000012")) -> CombinationMatch:
    return CombinationMatch(
        ids=ids,
        names=(None, None),
        coeffs=(1, 1),
        shifts=(0, 0),
        length=6,
        score=score,
        expression=expr,
    )


def test_rerank_uses_family_quota_before_global_fill():
    transforms = [
        _tm(100.0, "shift(1)"),
        _tm(99.0, "shift(2)"),
        _tm(98.0, "diff"),
    ]
    pointwise = [
        _cm(50.0, "a(n) = gcd(A000027(n), A000012(n))"),
    ]

    ranked, diag = rerank_explanations(
        transform_matches=transforms,
        family_matches={"pointwise": pointwise},
        limit=2,
        default_quota=1,
        diversity=True,
    )

    assert len(ranked) == 2
    assert {fam for fam, _ in ranked} == {"transform", "pointwise"}
    assert diag["selected_counts"]["transform"] == 1
    assert diag["selected_counts"]["pointwise"] == 1


def test_rerank_diversity_dedup_suppresses_near_duplicate_transforms():
    transforms = [
        _tm(100.0, "shift(1)"),
        _tm(99.5, "shift(2)"),  # near-duplicate family on same id
        _tm(90.0, "diff"),
    ]

    ranked_diverse, diag_diverse = rerank_explanations(
        transform_matches=transforms,
        family_matches={},
        limit=3,
        default_quota=0,
        diversity=True,
    )
    ranked_plain, _diag_plain = rerank_explanations(
        transform_matches=transforms,
        family_matches={},
        limit=3,
        default_quota=0,
        diversity=False,
    )

    assert len(ranked_diverse) == 2
    assert len(ranked_plain) == 3
    assert diag_diverse["dedupe_dropped"] >= 1


@pytest.mark.parametrize(("quota", "diversity"), [(1, True), (0, False)])
def test_support_tiers_precede_quotas_and_score(quota, diversity):
    first = _cm(5.0, "sum")
    second = _cm(4.0, "another sum", ids=("A000040", "A000045"))
    generic = replace(
        _tm(100.0, "rle ∘ euler"),
        transform_quality={"kind": "generic", "reason": "All adjacent terms differ"},
    )
    contradicted = replace(
        _cm(200.0, "product"),
        evidence={**exact_evidence(6, 6), "agreement": "disagreement", "matched_terms": 5},
    )
    inputs = {
        "transform_matches": [generic],
        "family_matches": {"linear_pair": [second, first], "pointwise": [contradicted]},
        "default_quota": quota,
        "diversity": diversity,
    }
    ranked, _ = rerank_explanations(**inputs, limit=2)
    assert ranked == [("linear_pair", first), ("linear_pair", second)]
    full, _ = rerank_explanations(**inputs)
    assert full == [*ranked, ("transform", generic), ("pointwise", contradicted)]


def test_transform_diversity_does_not_merge_different_support_tiers():
    substantive = _tm(10.0, "mod(2)")
    generic = replace(
        _tm(100.0, "mod(3)"),
        transform_quality={"kind": "generic", "reason": "Uniform residues"},
    )
    contradicted = replace(
        generic,
        evidence={**exact_evidence(6, 6), "agreement": "disagreement", "matched_terms": 5},
    )
    ranked, _ = rerank_explanations(
        transform_matches=[contradicted, generic, substantive],
        family_matches={},
    )
    assert [match for _, match in ranked] == [substantive, generic, contradicted]


@pytest.mark.parametrize(
    ("family", "op1", "op2", "legacy_expression"),
    [
        ("pointwise", "gcd", "mul", "gcd(A000027(n), A000012(n))"),
        ("convolution", "dirichlet", "cauchy", "A000027(n) ⋆ A000012(n)"),
    ],
)
def test_diversity_distinguishes_structured_operators_and_legacy_duplicates(
    family, op1, op2, legacy_expression
):
    first = replace(_cm(4.0, "formatted elsewhere"), operator=op1)
    second = replace(first, score=3.0, operator=op2)
    legacy = _cm(2.0, legacy_expression)
    ranked, diag = rerank_explanations(
        transform_matches=[], family_matches={family: [legacy, second, first]},
    )
    assert ranked == [(family, first), (family, second)]
    assert diag["dedupe_dropped"] == 1
