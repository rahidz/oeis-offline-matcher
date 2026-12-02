from fractions import Fraction
from pathlib import Path

import pytest

from oeis_matcher.bfile_validation import extend_bfile_candidates, validate_combination
from oeis_matcher.bfiles import LocalBFiles, build_bfile_index
from oeis_matcher.build_index import build_index
from oeis_matcher.models import AnalysisResult, CombinationMatch, SequenceRecord


def _bfile(root: Path, seq_id: str, offset: int, values: list[int]) -> None:
    group = root / seq_id[:4]
    group.mkdir(parents=True, exist_ok=True)
    (group / f"b{seq_id[1:]}.txt").write_text(
        "# fixture\n" + "".join(f"{n} {v}\n" for n, v in enumerate(values, offset)), encoding="utf-8",
    )


def test_known_offsets_and_catalog_seed_are_extended_in_analysis(tmp_path):
    from oeis_matcher.api import analyze_sequence

    db = tmp_path / "oeis.db"
    stripped, offsets = tmp_path / "stripped", tmp_path / "offsets"
    stripped.write_text("A700001 21,34,55\nA700002 21,34,55,999\n", encoding="utf-8")
    offsets.write_text("A700001 -5,1\nA700002 0,1\n", encoding="utf-8")
    build_index(stripped, None, None, db, offsets_path=offsets)
    root = tmp_path / "files"
    _bfile(root, "A700001", -3, [55, 89, 144, 233, 377])
    _bfile(root, "A700002", 0, [21, 34, 55, 999, 1000])
    manifest = tmp_path / "bfiles.db"
    build_bfile_index(root, manifest)

    result = analyze_sequence(
        "21,34,55,89,144", db_path=db, exact_limit=4, transform_limit=0,
        fallback_subsequence=False, bfile_db=manifest, as_dataclass=True,
    )
    assert [match.id for match in result.exact_matches] == ["A700001"]
    match = result.exact_matches[0]
    assert match.evidence["checked_terms"] == 5
    assert match.evidence["fit_terms"] == 3 and match.evidence["holdout_matched"] == 2
    row, = result.bfile_extensions
    assert row["prior_positions"] == 3 and row["matched_positions"] == 5
    assert row["sources"][0]["start_index"] == -5
    assert row["sources"][0]["additional_from_index"] == -2


def test_rational_shifted_difference_rechecks_bfile_without_refit(tmp_path):
    root = tmp_path / "files"
    _bfile(root, "A700001", 20, [4, 8, 14, 24, 38])
    _bfile(root, "A700002", -6, [1, 2, 3, 4, 5, 6])
    candidate = CombinationMatch(
        ids=("A700001", "A700002"), names=(None, None),
        coeffs=(Fraction(1, 2), 1), shifts=(-1, 0),
        component_transforms=("diff", "id"), length=2, score=2,
        expression="a(n) = 1/2*diff(A700001(n-1)) + A700002(n)",
    )
    records = {
        "A700001": SequenceRecord("A700001", [4, 8, 14], offset=(20, 1)),
        "A700002": SequenceRecord("A700002", [1, 2, 3, 4, 5, 6], offset=(-6, 1)),
    }
    bfiles = LocalBFiles(manifest_db=None, files_roots=(root,))
    good = validate_combination(bfiles, candidate, [999, 4, 6, 9], candidate_terms=records)
    assert good["query_start"] == 1 and good["matched_positions"] == 3
    assert good["next_terms"] == [12]
    assert good["sources"][0]["start_index"] == 20
    bad = validate_combination(bfiles, candidate, [999, 4, 6, 8], candidate_terms=records)
    assert bad["checked_positions"] == 3 and bad["matched_positions"] == 2
    assert bad["first_disagreement"] == {"query_index": 3, "expected": 9, "observed": 8}
    assert bad["next_terms"] == []


def test_disagreement_replaces_combination_evidence_in_place(tmp_path):
    root = tmp_path / "files"
    _bfile(root, "A700001", 1, [2, 4, 7, 11])
    _bfile(root, "A700002", 0, [10, 20, 30, 45])
    db = tmp_path / "oeis.db"
    stripped = tmp_path / "stripped"
    stripped.write_text("A700001 2,4,7\nA700002 10,20,30\n", encoding="utf-8")
    build_index(stripped, None, None, db)
    candidate = CombinationMatch(("A700001", "A700002"), (None, None), (1, 1), (0, 0), 3, 3, "linear")
    matches = [candidate]
    result = AnalysisResult([12, 24, 37, 55], [], [], [], matches)
    bfiles = LocalBFiles(manifest_db=None, files_roots=(root,))
    row, = extend_bfile_candidates(result, db, bfiles=bfiles)
    assert row["first_disagreement"] == {"query_index": 3, "expected": 56, "observed": 55}
    assert matches[0].evidence["agreement"] == "disagreement"
    assert matches[0].evidence["matched_terms"] == 3


def test_bfile_lookup_rejects_conflicting_overlap_and_honors_deadline(tmp_path):
    _bfile(tmp_path, "A700001", 10, [21, 34, 55, 99, 144])
    files = LocalBFiles(manifest_db=None, files_roots=(tmp_path,))
    assert files.origin("A700001", [21, 34, 55, 89], None) is None
    assert files.origin("A700001", [21, 34, 55, 89], 10) is None
    assert files.origin("A700001", [21, 34, 55], None) == 10
    assert files.read("A700001", start=13, count=5) == [99, 144]

    stopped = LocalBFiles(manifest_db=None, files_roots=(tmp_path,), should_stop=lambda: True)
    with pytest.raises(TimeoutError):
        stopped.origin("A700001", [21, 34, 55], 10)


def test_bfile_origin_needs_a_matching_overlap_even_with_catalog_offset(tmp_path):
    _bfile(tmp_path, "A700001", 3, [13, 21, 34])
    bfiles = LocalBFiles(manifest_db=None, files_roots=(tmp_path,))
    assert bfiles.read("A700001", start=0, count=6) is None  # Cache a wider interval.
    assert bfiles.origin("A700001", [3, 5, 8], 0) is None
    assert bfiles.origin("A700001", [3, 5, 8, 13], 0) == 0


@pytest.mark.parametrize(
    ("family", "expression", "operator", "query", "following"),
    [
        ("pointwise", "a(n) = A700001(n)*A700002(n)", None, [10, 40, 90, 160], [250]),
        ("pointwise", "display label", "gcd", [1, 2, 3, 4], [5]),
        ("convolution", "display label", "cauchy", [10, 40, 100, 200], [350]),
        ("convolution", "display label", "dirichlet", [10, 40, 60, 120], [100]),
        ("modclass", "a(2n) = A700001(n); a(2n+1) = A700002(n)", None, [1, 10, 2, 20, 3, 30, 4, 40], [5, 50]),
    ],
)
def test_bfile_extensions_reproduce_original_operators(tmp_path, family, expression, operator, query, following):
    _bfile(tmp_path, "A700001", 1, [1, 2, 3, 4, 5])
    _bfile(tmp_path, "A700002", 100, [10, 20, 30, 40, 50])
    candidate = CombinationMatch(
        ("A700001", "A700002"), (None, None), (1, 1), (0, 0),
        6 if family == "modclass" else 3, 3, expression, operator=operator,
    )
    records = {
        "A700001": SequenceRecord("A700001", [1, 2, 3]),
        "A700002": SequenceRecord("A700002", [10, 20, 30]),
    }
    bfiles = LocalBFiles(manifest_db=None, files_roots=(tmp_path,))
    row = validate_combination(bfiles, candidate, query, family=family, candidate_terms=records)
    assert row["matched_positions"] == len(query)
    assert row["next_terms"] == following


def test_modclass_validation_does_not_wrap_negative_shift(tmp_path):
    _bfile(tmp_path, "A700001", 0, [1, 2, 3, 4])
    _bfile(tmp_path, "A700002", 0, [10, 20, 30, 40])
    records = {
        "A700001": SequenceRecord("A700001", [1, 2, 3]),
        "A700002": SequenceRecord("A700002", [10, 20, 30]),
    }
    match = CombinationMatch(("A700001", "A700002"), (None, None), (1, 1), (-1, 0), 1, 1, "modclass")
    files = LocalBFiles(manifest_db=None, files_roots=(tmp_path,))
    assert validate_combination(files, match, [4, 10], family="modclass", candidate_terms=records) is None
