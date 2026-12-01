from pathlib import Path

from oeis_matcher.build_index import build_index
from oeis_matcher.models import SequenceRecord
from oeis_matcher.query import parse_query
from oeis_matcher.ranking import rank_candidates_for_query


def _make_sample_raw(tmp_path: Path):
    stripped = tmp_path / "stripped.txt"
    names = tmp_path / "names.txt"
    stripped.write_text(
        "\n".join(
            [
                "A100100 1,2,3,4,5",
                "A100101 2,4,6,8,10",
                "A100102 5,5,5,5,5",
            ]
        ),
        encoding="utf-8",
    )
    names.write_text(
        "\n".join(
            [
                "A100100 Naturals",
                "A100101 Twice naturals",
                "A100102 Fives",
            ]
        ),
        encoding="utf-8",
    )
    return stripped, names


def test_rank_candidates(tmp_path: Path):
    stripped, names = _make_sample_raw(tmp_path)
    db = tmp_path / "oeis.db"
    build_index(stripped, names, None, db, max_terms=10)

    query = parse_query("1,2,3,4,5")
    ranked = rank_candidates_for_query(query, db, top_k=3)
    assert ranked
    assert ranked[0].record.id == "A100101" or ranked[0].record.id == "A100100"
    # Constant sequence filtered out by first-diff invariant; top results are directional matches.


def test_rank_sends_initial_and_throttled_top_k_previews(monkeypatch):
    from oeis_matcher import ranking

    now = 0.0
    previews = []

    def catalog(*args, **kwargs):
        nonlocal now
        for i in range(1, 11):
            now = i / 10
            yield SequenceRecord(id=f"A{i:06d}", terms=[i])

    def score(_query, terms):
        return 1.0, 0.0, 1.0, 0.0, {}, terms[0]

    monkeypatch.setattr(ranking, "candidate_sequences", catalog)
    monkeypatch.setattr(ranking, "affine_similarity", score)
    hits = rank_candidates_for_query(
        parse_query("1,2,3,4,5"), Path("unused"), top_k=2,
        on_preview=previews.append, time_fn=lambda: now,
    )
    assert previews[0][0].record.id == "A000001"
    assert 2 < len(previews) < 10
    assert all(len(rows) <= 2 for rows in previews)
    assert previews[-1] == hits
    assert [h.record.id for h in hits] == ["A000010", "A000009"]
