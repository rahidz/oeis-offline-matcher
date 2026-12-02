import json
from itertools import count
from pathlib import Path

import pytest

from oeis_matcher.build_index import build_index
from oeis_matcher.cli import _combos_from_checkpoint, _matches_from_checkpoint, _matches_to_checkpoint
from oeis_matcher.combination_search import (
    search_convolution_two_sequence_combinations,
    search_pointwise_two_sequence_combinations,
    search_pointwise_two_sequence_combinations_expanded,
    search_three_sequence_combinations,
    search_three_sequence_combinations_expanded,
    search_two_sequence_combinations,
    search_two_sequence_combinations_expanded,
)
from oeis_matcher.query import parse_query
from oeis_matcher.search_cursor import SearchCursor
from oeis_matcher.serialization import combination_to_dict
from oeis_matcher.storage import iter_sequences
from oeis_matcher.transform_search import search_transform_matches
from oeis_matcher.transforms import make_scale, make_shift


@pytest.fixture
def db(tmp_path):
    fixture = Path(__file__).parent / "data" / "mini_oeis"
    path = tmp_path / "oeis.db"
    build_index(fixture / "stripped.txt", fixture / "names.txt", fixture / "keywords.txt", path)
    return path


@pytest.mark.parametrize(("search", "terms", "params"), [
    (search_two_sequence_combinations, "2,4,6,9,14,18", {"coeffs": (-1, 1, 2), "max_shift": 1, "max_checks": 600}),
    (search_two_sequence_combinations, "0,1,3,6,10,15", {"use_rational": True, "max_shift": 1}),
    (search_three_sequence_combinations, "3,6,9,13,19,24", {"coeffs": (-1, 1, 2), "max_shift": 1, "max_checks": 140}),
    (search_pointwise_two_sequence_combinations, "2,6,15,28,55,78", {"ops": ("mul", "gcd"), "max_shift": 1}),
    (search_convolution_two_sequence_combinations, "2,7,17,34,62,103", {"ops": ("cauchy",), "slice_s": .012}),
    (search_two_sequence_combinations_expanded, "2,4,6,9,14,18", {"coeffs": (-1, 1, 2), "max_shift": 1}),
    (search_three_sequence_combinations_expanded, "3,6,9,13,19,24", {"coeffs": (-1, 1, 2)}),
    (search_pointwise_two_sequence_combinations_expanded, "2,6,15,28,55,78", {"ops": ("mul",), "max_shift": 1, "slice_s": .008}),
])
def test_sliced_combination_scan_matches_one_run(db, search, terms, params):
    params = dict(params)
    slice_s = params.pop("slice_s", .023)
    query = parse_query(terms)
    source = db if search.__name__.endswith("_expanded") else list(iter_sequences(db))
    uninterrupted_events = []
    expected = search(query, source, limit=50, on_match=uninterrupted_events.append, **params)
    assert expected

    row = {}
    resumed_events = []
    pauses = 0
    for _ in range(300):
        ticks = count()
        cursor = SearchCursor(row)
        result = search(
            query, source, limit=50, cursor=cursor, time_fn=lambda: next(ticks) / 1_000,
            max_time_s=slice_s, on_match=resumed_events.append, **params,
        )
        if not cursor.paused or cursor.check_limited:
            break
        pauses += 1
        payload = cursor.snapshot()
        assert payload["position"] > row.get("position", [])
        assert payload["checks"] >= row.get("checks", 0)
        payload["matches"] = [combination_to_dict(m) for m in payload["matches"]]
        row = json.loads(json.dumps(payload))
        row["matches"] = _combos_from_checkpoint(row["matches"])
    else:
        pytest.fail(f"{search.__name__} did not advance to completion")

    assert pauses > 1
    assert result == expected
    assert resumed_events == uninterrupted_events


def test_transform_resume_skips_previously_matched_chains(db):
    query = parse_query("0,1,1,2,3,5,8,13")
    transforms = [make_shift(0), make_shift(1), make_scale(-1), make_scale(2), make_scale(3)]
    expected = search_transform_matches(query, db, transforms=transforms, full_scan=True)
    assert expected
    row = {}
    cutoffs = []
    for _ in range(30):
        clock = count()
        cursor = SearchCursor(row)
        result = search_transform_matches(
            query, db, transforms=transforms, full_scan=True, cursor=cursor,
            time_fn=lambda: next(clock) / 1_000, max_time_s=.018,
        )
        if not cursor.paused:
            break
        row = cursor.snapshot()
        cutoffs.append(row["position"])
        row["matches"] = _matches_to_checkpoint(row["matches"])
        row = json.loads(json.dumps(row))
        row["matches"] = _matches_from_checkpoint(row["matches"])
    else:
        pytest.fail("transform cursor failed to advance")
    assert len(cutoffs) > 1
    assert all(left < right for left, right in zip(cutoffs, cutoffs[1:]))
    assert result == expected


def test_max_reserves_expanded_pair_time_despite_regular_hit(tmp_path, monkeypatch):
    from oeis_matcher import analysis

    terms = [20, 36, 55, 112, 201, 329]
    weak = [11, 20, 31, 49, 77, 122]
    anchor = [3, 6, 4, 8, 10, 5]
    rows = [
        ("A000001", weak),
        ("A000002", [3, *(q - v for q, v in zip(terms, weak))]),
        ("A100000", anchor),
        ("A200000", [q - v for q, v in zip(terms, anchor)]),
    ]
    stripped = tmp_path / "stripped.txt"
    stripped.write_text("\n".join(f"{seq_id} {','.join(map(str, seq))}" for seq_id, seq in rows))
    db = tmp_path / "oeis.db"
    build_index(stripped, None, None, db)
    elapsed = [0.0]
    expanded_caps = []

    def regular(*args, max_time_s, **kwargs):
        matches = search_two_sequence_combinations(*args, **kwargs)
        assert [m.ids for m in matches] == [("A000001", "A000002")]
        elapsed[0] += max_time_s
        return matches

    def expanded(*args, max_time_s, **kwargs):
        expanded_caps.append(max_time_s)
        return search_two_sequence_combinations_expanded(*args, max_time_s=max_time_s, **kwargs)

    monkeypatch.setattr(analysis, "search_two_sequence_combinations", regular)
    monkeypatch.setattr(analysis, "search_two_sequence_combinations_expanded", expanded)
    result = analysis.run_analysis(
        parse_query(",".join(map(str, terms))), db,
        analysis.AnalysisOptions(
            preset="max", combo_expanded=True, combo_limit=5, combo_coeffs=(1,),
            combo_max_shift=1, combo_candidates=2, combo_candidate_providers=("expanded",),
            transform_limit=0, total_max_time=8, fallback_subsequence=False,
        ),
        time_fn=lambda: elapsed[0],
    )
    assert expanded_caps == [pytest.approx(1.9)]
    assert any(m.ids == ("A100000", "A200000") for m in result.combinations)


def test_similarity_resume_keeps_top_k_and_a_cumulative_candidate_limit(db):
    from oeis_matcher.ranking import rank_candidates_for_query
    from oeis_matcher.models import SequenceRecord
    from oeis_matcher.storage import write_records

    query = parse_query("2,4,6,9,14,18")
    record = SequenceRecord("A000001", query.terms, len(query.terms), "Example", ["nonn"],
                            (1, 2), "Example formula", True)
    write_records([record], db)
    options = dict(top_k=3, candidate_limit=6)
    expected = rank_candidates_for_query(query, db, **options)
    assert len(expected) == 3
    assert expected[0].record == record
    row = {}
    for _ in range(6):
        clock = count()
        cursor = SearchCursor(row)
        result = rank_candidates_for_query(
            query, db, cursor=cursor, deadline_s=.002, time_fn=lambda: next(clock) / 1_000, **options,
        )
        if not cursor.paused:
            break
        snapshot = json.loads(json.dumps(cursor.snapshot()))
        assert snapshot["checks"] > row.get("checks", 0)
        assert snapshot["position"] > row.get("position", [])
        row = snapshot
    else:
        pytest.fail("similarity cursor failed to advance")
    assert row["checks"] == 4
    assert result == expected


def test_cursor_saves_at_intervals_of_injected_clock():
    saved = []
    cursor = SearchCursor(save=saved.append)
    clock = iter([1000, 1001.99, 1002, 1002, 1003.99, 1004, 1004])
    for position in range(5):
        assert not cursor.step((position,), deadline=None, time_fn=lambda: next(clock), checks=position)
    assert [(row["position"], row["checks"]) for row in saved] == [([2], 2), ([4], 4)]


def test_analysis_refinement_shares_transform_time_cap_and_streams_hits(db):
    from oeis_matcher.analysis import AnalysisOptions, run_analysis

    query = parse_query("1,2,3,4,5")
    elapsed = 0.0
    caps = []
    events = []
    transform_match = search_transform_matches(query, db, transforms=[make_scale(1)])[0]

    def run_transforms(cap, callback, cursor, time_fn):
        nonlocal elapsed
        caps.append(cap)
        elapsed += cap
        cursor.paused = len(caps) == 1
        if not cursor.paused:
            callback(transform_match)
            return [transform_match]
        return []

    result = run_analysis(
        query, db,
        AnalysisOptions(preset="deep", transform_max_time=8, total_max_time=40,
                        combo_limit=1, exclude_exact_from_derived=False),
        transform_runner=run_transforms, time_fn=lambda: elapsed, on_event=events.append,
    )
    assert caps == [5, 3]
    assert result.transform_matches == [transform_match]
    assert any(event.kind == "match" and event.stage == "transform" and event.value == transform_match
               for event in events)
    assert not result.diagnostics.get("time_budget_exhausted")


def test_analysis_remembers_expired_search_budget_during_finalization(db, monkeypatch):
    from oeis_matcher import analysis

    elapsed = 0.0

    def exact(*args, deadline_s, **kwargs):
        nonlocal elapsed
        elapsed = deadline_s
        return []

    monkeypatch.setattr(analysis, "match_exact_db", exact)
    result = analysis.run_analysis(
        parse_query("1,2,3,4,5"), db,
        analysis.AnalysisOptions(total_max_time=2, transform_limit=0),
        time_fn=lambda: elapsed,
    )
    assert elapsed == 1.9
    assert result.diagnostics["time_budget_exhausted"]
    assert result.diagnostics["stop_reason"] == "time_limit"


@pytest.mark.parametrize(("search", "terms", "params"), [
    (search_two_sequence_combinations, "2,4,6,9,14,18", {"coeffs": (-1, 1, 2), "max_shift": 1}),
    (search_two_sequence_combinations, "0,1,3,6,10,15", {"use_rational": True, "max_shift": 1}),
    (search_three_sequence_combinations, "3,6,9,13,19,24", {"coeffs": (1, 2), "max_shift": 1}),
    (search_pointwise_two_sequence_combinations, "2,6,15,28,55,78", {"max_shift": 1}),
    (search_convolution_two_sequence_combinations, "2,7,17,34,62,103", {}),
])
def test_check_limited_combinations_resume_at_next_trial(db, search, terms, params):
    query = parse_query(terms)
    records = list(iter_sequences(db))
    options = dict(limit=50, **params)
    expected_events = []
    expected = search(query, records, on_match=expected_events.append, **options)
    assert expected

    cursor = SearchCursor()
    events = []
    for cap in (1, 3, 9, 24, 100_000):
        actual = search(query, records, max_checks=cap, cursor=cursor, on_match=events.append, **options)
        if cap < 24:
            assert cursor.paused and cursor.check_limited and cursor.checks == cap
        cursor = SearchCursor(cursor.snapshot())
    assert actual == expected
    assert events == expected_events


@pytest.mark.parametrize("search", [
    search_two_sequence_combinations_expanded,
    search_three_sequence_combinations_expanded,
    search_pointwise_two_sequence_combinations_expanded,
])
def test_zero_slice_keeps_resumed_combination_matches(db, search):
    terms = {
        search_two_sequence_combinations_expanded: "2,4,6,9,14,18",
        search_three_sequence_combinations_expanded: "3,6,9,13,19,24",
        search_pointwise_two_sequence_combinations_expanded: "2,6,15,28,55,78",
    }
    query = parse_query(terms[search])
    matches = search(query, db)
    assert matches
    cursor = SearchCursor({"matches": matches, "position": [2, 3]})
    result = search(query, db, cursor=cursor, max_time_s=0)
    assert result == matches
    assert cursor.paused and cursor.position == (2, 3)
