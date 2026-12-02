from fractions import Fraction

import pytest

from oeis_matcher.bfiles import LocalBFiles, bfile_relpath
from oeis_matcher.continuations import recommend_continuations
from oeis_matcher.models import CombinationMatch, Match, SequenceRecord
from oeis_matcher.quasipolynomial import detect_quasipolynomial
from oeis_matcher.storage import init_db, write_records


def make_db(tmp_path, *records):
    db = tmp_path / "oeis.db"
    init_db(db)
    write_records([
        SequenceRecord(f"A{number:06d}", terms, len(terms), offset=(1, 1))
        for number, terms in enumerate(records, 1)
    ], db)
    return db


def hit(number, length, shift=0):
    return Match(f"A{number:06d}", None, "subsequence" if shift else "prefix", shift, length, seq_offset=(1, 1))


def test_recommend_first_split_then_optimize_paid_terms(tmp_path):
    terms = [1, 1, 2, 3]
    db = make_db(tmp_path, terms + [5, 8], [9] + terms + [5, 10], terms + [6, 9], terms)
    opts = {"exact_matches": [hit(1, 4), hit(2, 4, 1), hit(3, 4), hit(4, 4)], "index_origin": -2}
    result = recommend_continuations(terms, db, **opts)
    assert result["first_index"] == 2
    assert result["status"] == "distinguishing_term"
    assert result["recommendations"][0] == {
        "index": 2, "cost": 1, "separated_pairs": 2,
        "groups": [{"value": 5, "hypotheses": [1, 2]}, {"value": 6, "hypotheses": [3]}],
        "unavailable": [4],
    }
    assert result["hypotheses"][1]["predictions"] == [5, 10]
    best = recommend_continuations(terms, db, **opts, costs={2: 1, 3: 2}, max_cost=2)
    assert best["recommendations"][0]["index"] == 3
    assert best["recommendations"][0]["separated_pairs"] == 3
    affordable = recommend_continuations(terms, db, **opts, costs={2: 1, 3: 2}, max_cost=1)
    assert [row["index"] for row in affordable["recommendations"]] == [2]
    unaffordable = recommend_continuations(terms, db, **opts, max_cost=0)
    assert unaffordable["status"] == "none_affordable"


def test_shifted_rational_linear_transforms_and_partial_exclusion(tmp_path):
    terms = [16, 23, 26, 35]
    db = make_db(tmp_path, [0, 2, 6, 12, 20, 30, 42], [7, 3, 1, 4, 10], terms + [57])

    def combo(shifts, length):
        return CombinationMatch(
            ("A000001", "A000002"), (None, None), (Fraction(1, 2), 2), shifts, length, 0,
            "diff(A000001)(n+1)/2 + 2*partial_sum(A000002)(n)",
            component_transforms=("diff", "partial_sum"),
        )

    result = recommend_continuations(
        terms, db, exact_matches=[hit(3, 4), hit(1, 3)],
        combinations=[combo((1, -1), 3), combo((0, 0), 4), combo((1, 0), 4)],
    )
    assert [row["family"] for row in result["hypotheses"]] == ["direct", "linear"]
    assert result["hypotheses"][1]["predictions"] == [56]
    assert [group["value"] for group in result["recommendations"][0]["groups"]] == [56, 57]


def test_verified_formula_and_quasipolynomial_predict_in_query_coordinates(tmp_path):
    origin = -4
    terms = [n * n if n % 2 else n for n in range(origin, origin + 12)]
    first = origin + len(terms)
    fit = detect_quasipolynomial(terms, index_origin=origin)
    formula = {
        "family": "polynomial_recurrence", "formula": "a(n+1) = 17-a(n)", "index_origin": origin,
        "start_index": origin + 1, "prediction_start": first,
        "validation": {"holdout_passed": True}, "predictions": [100],
    }
    result = recommend_continuations(
        terms, tmp_path / "unused.db", index_origin=origin, horizon=2,
        formulas=[formula, {**formula, "prediction_start": first + 1}], quasipolynomial=fit,
    )
    assert [h["predictions"] for h in result["hypotheses"]] == [[100], [8, 81]]
    assert result["recommendations"][0]["index"] == first


def test_horizon_cancellation_and_wildcards(tmp_path):
    terms = [5, 5, 5]
    db = make_db(tmp_path, terms + [7], terms + [7], terms)
    opts = {"exact_matches": [hit(1, 3), hit(2, 3), hit(3, 3)], "horizon": 1}
    assert recommend_continuations(terms, db, **opts)["status"] == "agreement"
    assert recommend_continuations(terms, db, **opts, should_stop=lambda: True)["status"] == "time_budget_exhausted"
    assert recommend_continuations([5, None, 5], db, **opts)["status"] == "wildcard_query"
    assert recommend_continuations(terms, db, exact_matches=[hit(3, 3)])["status"] == "insufficient_predictions"
    with pytest.raises(ValueError):
        recommend_continuations(terms, db, costs={3: float("inf")})


def test_catalog_and_deep_bfiles_deduplicate_the_same_alignment(tmp_path):
    terms = [1, 1, 2, 3]
    db = make_db(tmp_path, terms)
    root = tmp_path / "files"
    path = root / bfile_relpath("A000001")
    path.parent.mkdir(parents=True)
    path.write_text("1 1\n2 1\n3 2\n4 3\n5 5\n7 9\n11 1\n12 1\n13 2\n14 3\n15 7\n")
    result = recommend_continuations(
        terms, db, exact_matches=[hit(1, 4)],
        bfiles=LocalBFiles(manifest_db=None, files_roots=(root,)),
        bfile_matches=[
            {"id": "A000001", "start_index": 1, "length": 4},
            {"id": "A000001", "start_index": 11, "length": 4},
        ],
    )
    assert [h["predictions"] for h in result["hypotheses"]] == [[5], [7]]
    assert [h["source"] for h in result["hypotheses"]] == ["catalog+bfile", "bfile"]
    assert result["recommendations"][0]["separated_pairs"] == 1


def test_verified_bfile_extension_can_supply_an_unstored_match(tmp_path):
    terms = [1, 1, 2, 3]
    db = make_db(tmp_path, terms + [8])
    row = {
        "query_start": 0, "checked_positions": 4, "matched_positions": 4, "first_disagreement": None,
        "family": "direct", "id": "A000002",
        "sources": [{"id": "A000002", "start_index": 99}], "next_terms": [5],
    }
    result = recommend_continuations(
        terms, db, exact_matches=[hit(1, 4)],
        extensions=[row, {**row, "checked_positions": 3, "id": "A000003"}],
    )
    assert [h["key"] for h in result["hypotheses"]] == ["direct:A000001@1", "direct:A000002@99"]
    assert [h["predictions"] for h in result["hypotheses"]] == [[8], [5]]


def test_affine_stops_at_first_nonintegral_prediction(tmp_path):
    terms = [2, 4, 6]
    db = make_db(tmp_path, [80, 2, 6, 10, 14, 17, 22])
    affine = {
        "id": "A000001", "length": 3, "shift": 1, "scale": "1/2", "intercept": 1,
        "expression": "a(n) = A000001(n+1)/2 + 1",
    }
    result = recommend_continuations(terms, db, affine_matches=[affine])
    assert result["hypotheses"][0]["predictions"] == [8]


def test_file_timeout_does_not_abort_analysis(tmp_path):
    terms = [1, 1, 2, 3]
    db = make_db(tmp_path, terms)
    root = tmp_path / "files"
    path = root / bfile_relpath("A000001")
    path.parent.mkdir(parents=True)
    path.write_text("1 1\n2 1\n3 2\n4 3\n5 5\n")
    result = recommend_continuations(
        terms, db, exact_matches=[hit(1, 4)],
        bfiles=LocalBFiles(manifest_db=None, files_roots=(root,), should_stop=lambda: True),
    )
    assert result["status"] == "time_budget_exhausted"
    assert result["hypotheses"][0]["predictions"] == []


def test_invertible_alternative_can_use_verified_bfile_tail(tmp_path):
    from dataclasses import replace

    from oeis_matcher.api import analyze_sequence
    from oeis_matcher.bfiles import build_bfile_index

    prefix = [8, 11, 18, 29, 42]
    db = make_db(tmp_path, [8, 1, 3, 7, 11, 13], prefix + [55, 71])
    root = tmp_path / "files"
    path = root / bfile_relpath("A000001")
    path.parent.mkdir(parents=True)
    path.write_text("1 8\n2 1\n3 3\n4 7\n5 11\n6 13\n7 17\n8 19\n")
    manifest = tmp_path / "bfiles.db"
    build_bfile_index(root, manifest)
    result = analyze_sequence(
        prefix, db_path=db, allow_subsequence=True, transform_depth=1,
        bfile_db=manifest, index_origin=11, prediction_horizon=2, as_dataclass=True,
    )
    [predicted] = [r for r in result.next_term["hypotheses"]
                   if r.get("oeis_id") == "A000001" and r.get("transform_desc") == "diff"]
    assert predicted["offset"] == 2
    assert predicted["predictions"] == [59, 78]
    assert predicted["source"] == "catalog+bfile"
    assert result.next_term["recommendations"][0]["index"] == 16

    candidate = next(hit for hit in result.transform_matches if hit.id == "A000001")
    route = next(hit for hit in (candidate, *candidate.alternatives) if hit.transform_desc == "diff")
    group = replace(route, transform_quality={"kind": "generic"}, alternatives=(route,))
    [no_tail] = recommend_continuations(prefix, db, transform_matches=[group])["hypotheses"]
    assert no_tail["source"] == "catalog" and no_tail["predictions"] == []
