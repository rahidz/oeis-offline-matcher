import json
from dataclasses import replace
from pathlib import Path

from oeis_matcher.build_index import build_index
from oeis_matcher.candidates import get_candidate_bucket
from oeis_matcher.cli import _combo_from_checkpoint, main
from oeis_matcher.serialization import combination_to_dict
from oeis_matcher.combination_search import search_three_sequence_combinations
from oeis_matcher.evidence import exact_evidence
from oeis_matcher.explanation_ranking import rerank_explanations
from oeis_matcher.matcher import match_exact_db
from oeis_matcher.models import Match, SequenceQuery, SequenceRecord
from oeis_matcher.ranking import rank_candidates_for_query
from oeis_matcher.similarity import affine_similarity
from oeis_matcher.transform_search import search_transform_matches
from oeis_matcher.transforms import even_terms_transform

LAN13 = json.loads((Path(__file__).resolve().parents[1] / "runs/fe70_deep/LAN13_tail.json").read_text())["query"]


def _db(tmp_path, rows):
    stripped = tmp_path / "stripped.txt"
    names = tmp_path / "names.txt"
    stripped.write_text("".join(f"{sid} {','.join(map(str, values))}\n" for sid, values in rows.items()))
    names.write_text("".join(f"{sid} Example\n" for sid in rows))
    db = tmp_path / "oeis.db"
    build_index(stripped, names, None, db, max_terms=64)
    return db


def test_lan13_similarity_prefers_predictive_coverage_to_perfect_short_corr(tmp_path, capsys):
    target = [(term - 3) // 2 for term in LAN13]
    target[-1] += 1
    db = _db(tmp_path, {"A900001": LAN13[:7], "A900002": target})
    ranked = rank_candidates_for_query(SequenceQuery(LAN13), db)
    full, short = ranked
    assert full.record.id == "A900002" and full.corr < short.corr == 1
    assert short.evidence["checked_terms"] == 7
    assert short.evidence["query_terms"] == 24
    assert short.evidence["agreement"] == "exact"
    assert full.evidence["checked_terms"] == 24
    assert full.evidence["agreement"] == "approximate"
    assert full.evidence["first_disagreement"] == 0
    assert full.evidence["fit_terms"] == 18
    assert full.evidence["holdout_terms"] == 6
    assert full.evidence["holdout_matched"] == 5
    bucket = get_candidate_bucket(
        SequenceQuery(LAN13), db, similar_limit=1, max_records=1, candidate_providers=("similarity",)
    )
    assert bucket.similar_ids == ["A900002"]

    assert main(["match", ",".join(map(str, LAN13)), "--db", str(db), "--similar", "2"]) == 0
    output = capsys.readouterr().out
    assert "A900002 checked=24/24 approximate" in output
    assert "holdout=5/6 exact (fit=18)" in output
    assert "A900001 checked=7/24 exact" in output


def test_affine_similarity_handles_large_integers_and_does_not_invent_holdout():
    increments = [0, 3, 10, 16]
    query = [4 * term + 10 for term in increments]
    reference = [10**100 + term for term in increments]
    corr, mse, scale, _, evidence, _ = affine_similarity(query, reference)
    assert (corr, mse, scale) == (1, 0, 4)
    assert evidence == exact_evidence(4, 4)


def test_lan13_short_triple_reports_exact_agreement_only_where_checked():
    candidates = [
        SequenceRecord("A000012", [1] * 24, 24),
        SequenceRecord("A001477", list(range(24)), 24),
        SequenceRecord("A070300", [4, 7, 10, 13, 16, 19, 22], 7),
    ]
    result = search_three_sequence_combinations(SequenceQuery(LAN13), candidates, coeffs=(-1, 1))
    match = next(match for match in result if match.ids == ("A000012", "A001477", "A070300"))
    assert match.evidence == exact_evidence(24, 7)
    assert _combo_from_checkpoint(combination_to_dict(match)).evidence == match.evidence


def test_direct_wildcards_and_nontrivial_transform_use_distinct_comparison_spaces(tmp_path):
    source = [2, 7, 19, 44, 96, 192]
    db = _db(tmp_path, {"A900001": source})
    wildcard_query = SequenceQuery([2, None, 19, 44, 96, 192])
    assert match_exact_db(wildcard_query, db)[0].evidence == exact_evidence(5, 5)

    interleaved = [value for pair in zip(source, range(200, 206)) for value in pair]
    matches = search_transform_matches(
        SequenceQuery(interleaved), db, transforms=[even_terms_transform()], max_depth=1
    )
    evidence = matches[0].evidence
    assert evidence == exact_evidence(12, 6, query_start=None, comparison_space="transformed_query")


def test_explanation_ranking_rewards_coverage_and_actual_predictions():
    template = Match("A900001", None, "prefix", 0, 7, score=10, transform_desc="shift(-17)")
    partial = replace(template, evidence=exact_evidence(24, 7))
    full = replace(template, id="A900002", length=24, score=4, evidence=exact_evidence(24, 24))
    predicted = replace(full, id="A900003", score=3, evidence={
        **exact_evidence(24, 24), "fit_terms": 8, "holdout_terms": 16, "holdout_matched": 16,
    })
    ranked, _ = rerank_explanations(
        transform_matches=[partial, full, predicted],
        family_matches={},
        default_quota=0,
        diversity=False,
    )
    assert [match.id for _, match in ranked] == ["A900003", "A900002", "A900001"]
