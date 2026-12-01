from itertools import count
from pathlib import Path

from oeis_matcher.build_index import build_index
from oeis_matcher.matcher import match_exact_db
from oeis_matcher.models import SequenceQuery


def _build_db(tmp_path: Path) -> Path:
    stripped = tmp_path / "stripped.txt"
    names = tmp_path / "names.txt"
    stripped.write_text(
        "\n".join(
            [
                "A800001 1,2,3,4,5",
                "A800002 10,11,12,13,14",
                "A800003 1",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    names.write_text(
        "\n".join(
            [
                "A800001 Starts with 1",
                "A800002 Starts with 10",
                "A800003 Just 1",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    db = tmp_path / "oeis.db"
    build_index(stripped, names, None, db, max_terms=10)
    return db


def test_match_exact_db_short_prefix_does_not_false_match_10_for_1(tmp_path: Path):
    db = _build_db(tmp_path)

    q = SequenceQuery(terms=[1], min_match_length=1, allow_subsequence=False)
    hits = match_exact_db(q, db, limit=None)
    ids = {m.id for m in hits}
    assert "A800001" in ids
    assert "A800003" in ids
    assert "A800002" not in ids


def test_match_exact_db_subsequence_offset_computed_correctly(tmp_path: Path):
    db = _build_db(tmp_path)

    q = SequenceQuery(terms=[2, 3], min_match_length=1, allow_subsequence=True)
    hits = match_exact_db(q, db, limit=10)
    assert any(m.id == "A800001" and m.match_type == "subsequence" and m.offset == 1 for m in hits)


def test_match_exact_db_prefix_limit_is_deterministic_by_id(tmp_path: Path):
    db = _build_db(tmp_path)
    q = SequenceQuery(terms=[1], min_match_length=1, allow_subsequence=False)
    assert [m.id for m in match_exact_db(q, db, limit=2)] == ["A800001", "A800003"]


def test_match_exact_db_skips_integers_too_large_for_text_index(tmp_path: Path):
    db = _build_db(tmp_path)
    q = SequenceQuery(terms=[1, 2, 10**5000], min_match_length=1, allow_subsequence=False)
    assert match_exact_db(q, db) == []


def test_subsequence_scan_returns_a_lone_early_hit_when_sql_is_interrupted(tmp_path: Path):
    stripped = tmp_path / "stripped.txt"
    stripped.write_text("A800000 0,1,2,3,4,5\n" + "".join(
        f"A{i} 0,7,7,7,7,7\n" for i in range(800001, 802001)
    ))
    db = tmp_path / "oeis.db"
    build_index(stripped, None, None, db)
    ticks = count()
    seen = []

    hits = match_exact_db(
        SequenceQuery([1, 2, 3, 4, 5], 5, True), db, limit=10,
        deadline_s=4, time_fn=lambda: next(ticks), on_match=seen.append,
    )

    assert next(ticks) == 5
    assert hits == seen
    assert [m.id for m in hits] == ["A800000"]
