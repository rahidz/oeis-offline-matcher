import json

from oeis_matcher.api import research_opportunities
from oeis_matcher.cli import main
from oeis_matcher.models import SequenceRecord
from oeis_matcher.search_metadata import build_search_metadata
from oeis_matcher.storage import init_db, write_records
from oeis_matcher.transforms import binomial_transform


def _write_entry(root, seq_id, fields):
    path = root / "seq" / seq_id[:4] / (seq_id + ".seq")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f"%{field} {seq_id} {value}\n" for field, value in fields), encoding="utf-8")


def _write_bfile(root, seq_id, values, origin):
    path = root / "files" / seq_id[:4] / ("b" + seq_id[1:] + ".txt")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f"{i} {value}\n" for i, value in enumerate(values, origin)), encoding="utf-8")


def _record(num, terms, *, flags=(), formula=None, origin=5):
    return SequenceRecord(
        f"A{num:06}", terms, len(terms), f"Fixture {num}", list(flags),
        offset=(origin, 1), formula=formula,
    )


def test_missing_formula_requires_an_aligned_independent_bfile_holdout_and_known_empty_field(tmp_path):
    db, root = tmp_path / "main.db", tmp_path / "mirror"
    init_db(db)
    full = [2, 1]
    for _ in range(34):
        full.append(full[-1] + 2 * full[-2])
    prefix = full[:18]
    write_records([_record(i, prefix) for i in range(1, 6)], db)
    for seq_id in ("A000001", "A000002", "A000003", "A000004"):
        _write_entry(root, seq_id, [("N", "fixture")])
    _write_entry(root, "A000004", [("F", "A known recurrence.")])
    _write_bfile(root, "A000001", full, 5)
    _write_bfile(root, "A000002", [3, *full[1:]], 5)  # Catalog alignment fails.
    _write_bfile(root, "A000003", [*full[:-1], full[-1] + 1], 5)  # Holdout fails.
    _write_bfile(root, "A000004", full, 5)  # The raw entry has an existing formula.
    _write_bfile(root, "A000005", full, 5)  # The DB alone has no formula coverage.
    result = research_opportunities(kind="missing-formula", db_path=db, oeisdata=root)
    assert [lead["id"] for lead in result["results"]] == ["A000001"]
    evidence = result["results"][0]["evidence"]
    assert evidence["bfile_start_index"] == 23
    assert evidence["bfile_holdout_terms"] == 18
    assert evidence["model"]["predictions"][:18] == full[18:]
    assert evidence["next_index"] == 41
    assert evidence["next_terms"][0] == full[-1] + 2 * full[-2]


def test_missing_xref_demands_full_overlap_and_checks_both_directions(tmp_path):
    db, root = tmp_path / "main.db", tmp_path / "mirror"
    init_db(db)
    full = [i * i + (i % 3) for i in range(1, 33)]
    full_target = binomial_transform().apply(full)
    terms, target = full[:23], full_target[:23]
    write_records([
        _record(1, terms), _record(2, target, origin=-3),
        _record(3, target), _record(4, [*target[:-1], target[-1] + 1]),
        _record(5, target),
    ], db)
    for seq_id in ("A000001", "A000002", "A000003", "A000004"):
        _write_entry(root, seq_id, [("N", "fixture")])
    _write_entry(root, "A000003", [("Y", "See A000001.")])
    _write_bfile(root, "A000001", full, 5)
    _write_bfile(root, "A000002", full_target, -3)
    build_search_metadata(db, root)
    result = research_opportunities("id:A000001", db_path=db, kind="missing-xref", oeisdata=root)
    assert [lead["related_id"] for lead in result["results"]] == ["A000002"]
    evidence = result["results"][0]["evidence"]
    assert evidence["transform"] == "binomial"
    assert evidence["catalog_matched_terms"] == len(target)
    assert evidence["matched_terms"] == len(full_target)
    assert evidence["source_start_index"] == 5
    assert evidence["target_start_index"] == -3
    _write_bfile(root, "A000002", [*full_target[:-1], full_target[-1] + 1], -3)
    assert not research_opportunities("id:A000001", db_path=db, kind="missing-xref", oeisdata=root)["results"]


def test_more_tail_quasipolynomial_filters_cursor_and_cli(tmp_path, capsys):
    db, root = tmp_path / "main.db", tmp_path / "mirror"
    init_db(db)
    terms = [n * n + (n % 2) * 3 * n for n in range(5, 29)]
    write_records([
        _record(1, terms, flags=["more"], formula="A different description"),
        _record(2, terms, flags=["more"], formula="a(2*n) = (2*n)^2"),
        _record(3, [*terms[:-1], terms[-1] + 1], flags=["more"]),
        _record(4, terms, flags=["core"]),
    ], db)
    kwargs = {"db_path": db, "oeisdata": root}
    page = research_opportunities(kind="more-tail", scan_limit=1, **kwargs)
    assert page["results"] == []
    assert page["diagnostics"]["scans"]["more-tail"]["next_before"] == "A000003"
    more = research_opportunities(kind="more-tail", before="A000003", **kwargs)["results"]
    assert {r["id"] for r in more} == {"A000001", "A000002"}
    assert more[0]["evidence"]["catalog_holdout_terms"] == 8
    assert more[0]["evidence"]["model"]["validation"]["holdout_start"] == 21
    assert more[0]["evidence"]["next_terms"][0] == 29**2 + 3 * 29

    args = ["opportunities", "keyword:more", "--db", str(db), "--oeisdata", str(root), "--kind", "quasipolynomial"]
    assert main([*args, "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    lead, = result["results"]
    assert lead["id"] == "A000001"
    assert lead["evidence"]["model"]["period"] == 2
    assert lead["evidence"]["formula_field"] == "no explicit residue-form markers detected"
    assert main(args) == 0
    assert "no explicit residue-class form detected" in capsys.readouterr().out
