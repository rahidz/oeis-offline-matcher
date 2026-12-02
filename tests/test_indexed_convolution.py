from oeis_matcher.convolution_probe import search_convolutions
from oeis_matcher.models import SequenceQuery, SequenceRecord
from oeis_matcher.search_cursor import SearchCursor
from oeis_matcher.storage import init_db, write_records


def _fixture(tmp_path, *, aliases=False):
    a = [-2, 5, 11, 3, 31, -6, 99, 80]
    b = [7, -20, 2, 87, 63, 91, -11, 150]
    q = [sum(a[k] * b[n - k] for k in range(n + 1)) for n in range(len(a))]
    records = [
        SequenceRecord("A000001", a, len(a)),
        SequenceRecord("A000002", b[:5], 5),
        SequenceRecord("A000003", [*b[:5], b[5] + 1, *b[6:]], len(b)),
        SequenceRecord("A999998", b, len(b)),
    ]
    if aliases:
        records.append(SequenceRecord("A999999", b, len(b)))
    db = tmp_path / "oeis.db"
    init_db(db)
    write_records(records, db)
    return db, records[0], SequenceQuery(q)


def test_indexed_cauchy_finds_partner_outside_bucket_and_checks_full_prefix(tmp_path):
    db, anchor, query = _fixture(tmp_path)
    matches = search_convolutions(query, [], db_path=db, ops=("cauchy",))
    assert len(matches) == 1
    match = matches[0]
    assert match.ids == (anchor.id, "A999998")
    assert match.combined_terms == query.terms
    assert match.evidence["checked_terms"] == len(query.terms)
    assert not search_convolutions(query, [anchor], db_path=db, ops=("cauchy",), exclude_ids={"A999998"})


def test_indexed_cauchy_resumes_inside_partner_lookup(tmp_path):
    db, anchor, query = _fixture(tmp_path, aliases=True)
    now = 0.0

    def on_match(_):
        nonlocal now
        now = 1.0

    cursor = SearchCursor()
    options = dict(db_path=db, ops=("cauchy",), max_time_s=0.5, time_fn=lambda: now)
    partial = search_convolutions(query, [anchor], cursor=cursor, on_match=on_match, **options)
    assert cursor.paused and len(partial) == 1

    resumed = SearchCursor(cursor.snapshot())
    emitted = []
    matches = search_convolutions(query, [anchor], cursor=resumed, on_match=emitted.append, **options)
    assert [match.ids for match in matches] == [(anchor.id, "A999998"), (anchor.id, "A999999")]
    assert [match.ids for match in emitted] == [(anchor.id, "A999999")]
    assert not resumed.paused
