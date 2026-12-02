import json
import sqlite3
from contextlib import closing

import pytest

from oeis_matcher import affine
from oeis_matcher.build_index import build_index
from oeis_matcher.cli import main
from oeis_matcher.models import SequenceRecord
from oeis_matcher.storage import init_db, write_records


def _fib(count: int) -> list[int]:
    terms = [0, 1]
    while len(terms) < count:
        terms.append(terms[-2] + terms[-1])
    return terms[:count]


@pytest.fixture
def catalog(tmp_path):
    db = tmp_path / "affine.db"
    fib = _fib(27)
    init_db(db)
    write_records([
        SequenceRecord("A000001", fib[:16] + [11999] * 11, 27),
        SequenceRecord("A000002", fib[:16], 16),
        SequenceRecord("A000045", fib, len(fib), "Fibonacci"),
        SequenceRecord("A000046", [99, 78] + [2 * n + 1 for n in fib], len(fib) + 2),
    ], db)
    affine.build_affine_index(db)
    return db


@pytest.mark.parametrize(("count", "width"), [(5, 5), (7, 5), (8, 8), (15, 8), (16, 16), (21, 16)])
def test_fibonacci_scaled_translated(catalog, count, width):
    query = [37 * f + 11 for f in _fib(count)]
    matches = affine.search_affine(catalog, query)
    assert matches == sorted(matches, key=lambda m: (m["shift"], m["id"]))
    hit = next(row for row in matches if row["id"] == "A000045")
    assert (hit["scale"], hit["intercept"], hit["shift"]) == (37, 11, 0)
    assert hit["signature_length"] == width
    assert hit["evidence"] == {
        "query_terms": count, "checked_terms": count, "compared_terms": count,
        "matched_terms": count, "agreement": "exact", "comparison_space": "query", "query_start": 0,
        "fit_terms": width, "holdout_terms": count - width, "holdout_matched": count - width,
    }
    if count > 16:
        assert {r["id"] for r in matches} == {"A000045", "A000046"}
        assert not affine.search_affine(catalog, query[:-1] + [query[-1] + 1])


def test_shifted_negative_rational_map(catalog):
    query = [1 - f for f in _fib(22)[3:]]
    matches = affine.search_affine(catalog, query, exclude_ids=("a000045",))
    assert len(matches) == 1
    hit = matches[0]
    assert (hit["id"], hit["shift"], hit["length"]) == ("A000046", 5, 19)
    assert (hit["scale"], hit["intercept"]) == ("-1/2", "3/2")
    assert hit["expression"] == "(-1/2)*A000046.terms[k+5] + 3/2"


def test_affine_index_recovers_blind_totient_generator_at_shift_eleven(tmp_path):
    from math import gcd

    terms = [sum(gcd(n, i) == 1 for i in range(1, n + 1)) for n in range(1, 50)]
    db = tmp_path / "totients.db"
    init_db(db)
    write_records([SequenceRecord("A000010", terms, len(terms))], db)
    affine.build_affine_index(db)
    query = [11 - 23 * t for t in terms[11:27]]
    [match] = affine.search_affine(db, query)
    assert (match["id"], match["shift"], match["scale"], match["intercept"]) == ("A000010", 11, -23, 11)
    assert match["signature_length"] == 5
    assert not affine.search_affine(db, query[:-1] + [query[-1] + 1])
    [far] = affine.search_affine(db, [11 - 23 * t for t in terms[24:40]])
    assert far["shift"] == 24


def test_constant_initial_signature_can_use_a_later_window(tmp_path):
    terms = [2] * 8 + [3, 7]
    db = tmp_path / "plateau.db"
    init_db(db)
    write_records([SequenceRecord("A000001", terms, len(terms))], db)
    # Historical exports can contain a trailing delimiter on the raw row.
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("UPDATE sequences SET terms = terms||','")
    affine.build_affine_index(db)
    [hit] = affine.search_affine(db, [1 - 3 * t for t in terms])
    assert (hit["shift"], hit["scale"], hit["intercept"]) == (0, -3, 1)
    assert (hit["signature_start"], hit["signature_length"], hit["evidence"]["holdout_matched"]) == (1, 8, 2)


def test_digest_collisions_cannot_produce_false_matches(catalog, monkeypatch):
    monkeypatch.setattr(affine, "_signature", lambda terms: b"collided")
    affine.build_affine_index(catalog)
    query = [37 * f + 11 for f in _fib(21)]
    hits = affine.search_affine(catalog, query)
    assert [(m["id"], m["shift"]) for m in hits] == [("A000045", 0), ("A000046", 2)]


def test_no_wildcard_constant_or_short_matches(catalog):
    for query in (_fib(4), [2] * 20, [None] + _fib(10)):
        assert not affine.search_affine(catalog, query)
    assert not affine.search_affine(catalog, _fib(5), deadline=0)
    matches = affine.search_affine(catalog, _fib(20))
    assert "A000045" not in [m["id"] for m in matches]
    assert affine.search_affine(catalog, _fib(20), limit=1, include_identity=True)[0]["id"] == "A000045"


def test_invalidation_and_snapshot_rebuild(catalog, tmp_path):
    terms = _fib(23)
    query = [37 * term + 11 for term in terms]
    with closing(sqlite3.connect(catalog)) as connection, connection:
        connection.execute("UPDATE sequences SET name = 'renamed' WHERE id = 'A000045'")
    assert affine.search_affine(catalog, query)[0]["name"] == "renamed"
    with closing(sqlite3.connect(catalog)) as connection, connection:
        connection.execute("DELETE FROM sequences WHERE id = 'A000045'")
    assert not affine.search_affine(catalog, query)
    with pytest.raises(ValueError, match="run oeis affine-index"):
        affine.search_affine(catalog, query, require_index=True)
    stripped = tmp_path / "stripped.txt"
    stripped.write_text("A000047 ," + ",".join(str(t) for t in terms) + ",\n")
    stats = build_index(stripped, None, None, catalog)
    assert stats["affine_signatures"] == 31
    assert affine.search_affine(catalog, query)[0]["id"] == "A000047"
    fresh = tmp_path / "fresh.db"
    assert "affine_signatures" not in build_index(stripped, None, None, fresh)
    assert not affine.search_affine(fresh, query)


def test_affine_cli(catalog, capsys):
    db = ["--db", str(catalog)]
    assert main(["affine-index", *db, "--json"]) == 0
    stats = json.loads(capsys.readouterr().out)
    assert stats["signature_lengths"] == [5, 8, 16]
    assert stats["max_shift"] == 24 and stats["signatures"] > 0
    query = ",".join(str(-11 - 37 * term) for term in _fib(18))
    assert main(["affine", *db, "--json", "--exclude-id", "A000046", "--", query]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["schema_version"] == 1
    assert [(m["id"], m["scale"], m["intercept"]) for m in result["affine_matches"]] == [("A000045", -37, -11)]
