from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

from jsonschema import Draft202012Validator

from oeis_matcher.api import analyze_sequence
from oeis_matcher.build_index import build_index


ROOT = Path(__file__).resolve().parents[1]


def _mini_db(tmp_path: Path) -> Path:
    base = Path(__file__).parent / "data" / "mini_oeis"
    db = tmp_path / "oeis.db"
    build_index(base / "stripped.txt", base / "names.txt", base / "keywords.txt", db, max_terms=20)
    return db


def _run_json(*args: str) -> dict:
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    proc = subprocess.run(
        [sys.executable, "-m", "oeis_matcher.cli", *args],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def _schema(name: str) -> dict:
    return json.loads((ROOT / "docs" / "schemas" / name).read_text(encoding="utf-8"))


def test_analyze_cli_and_api_share_versioned_json_contract(tmp_path: Path):
    db = _mini_db(tmp_path)
    cli = _run_json(
        "analyze",
        "1,2,3,4,5,6",
        "--db",
        str(db),
        "--fast",
        "--json",
        "--tlimit",
        "0",
        "--no-subsequence-fallback",
    )
    api = analyze_sequence(
        "1,2,3,4,5,6",
        db_path=db,
        exact_limit=5,
        transform_limit=0,
        fallback_subsequence=False,
        show_formula=False,
    )

    validator = Draft202012Validator(_schema("analyze.schema.json"))
    validator.validate(cli)
    validator.validate(api)
    assert cli["schema_version"] == api["schema_version"] == 1
    assert cli["exact_matches"] == api["exact_matches"]
    assert set(cli) == set(api)


def test_quasipolynomial_cli_and_api_agree_without_catalog_hit(tmp_path: Path):
    db = _mini_db(tmp_path)
    query = "0,0,1,2,4,6,9,12,16,20"
    standalone = _run_json("quasipolynomial", query, "--json")
    cli = _run_json("analyze", query, "--db", str(db), "--fast", "--json")
    api = analyze_sequence(query, db_path=db)
    Draft202012Validator(_schema("analyze.schema.json")).validate(cli)
    assert cli["quasipolynomial"] == standalone["quasipolynomial"] == api["quasipolynomial"]
    assert cli["quasipolynomial"]["period"] == 2
    assert not cli["exact_matches"]


def test_combo_cli_matches_versioned_schema(tmp_path: Path):
    payload = _run_json(
        "combo",
        "0,2,6,12,20,30",
        "--db",
        str(_mini_db(tmp_path)),
        "--fast",
        "--json",
    )
    Draft202012Validator(_schema("combo.schema.json")).validate(payload)
    assert payload["schema_version"] == 1


def test_numeric_match_respects_zero_time_cap_and_emits_version(tmp_path: Path):
    db = _mini_db(tmp_path)
    args = ("match", "1,1,2,3,5,8", "--db", str(db), "--fast", "--json")
    normal = _run_json(*args)
    stopped = _run_json(*args, "--time-cap", "0")
    assert normal["schema_version"] == stopped["schema_version"] == 1
    assert normal["matches"]
    assert stopped["matches"] == []
    assert stopped["diagnostics"]["timed_out"] is True


def test_tsearch_rows_use_versioned_match_serializer(tmp_path: Path):
    db = _mini_db(tmp_path)
    payload = _run_json("tsearch", "3,6,9,12,15", "--db", str(db), "--fast", "--json")
    assert payload["schema_version"] == 1
    assert payload["matches"]
    assert all("score" in match and "transform" in match for match in payload["matches"])


def test_deep_allows_explicit_modclass_search(tmp_path: Path):
    payload = _run_json(
        "analyze", "2,0,3,1,5,4,7,9,11,16", "--db", str(_mini_db(tmp_path)), "--deep",
        "--modclass", "5", "--modclass-moduli", "2", "--tlimit", "0", "--combos", "0",
        "--triples", "0", "--similar", "0", "--json",
    )
    assert any(row["ids"] == ["A000040", "A000290"] for row in payload["modclass_combinations"])


def test_transform_routes_survive_checkpoint_and_json(tmp_path: Path):
    from oeis_matcher.cli import _matches_from_checkpoint, _matches_to_checkpoint
    from oeis_matcher.models import SequenceQuery
    from oeis_matcher.serialization import match_to_dict
    from oeis_matcher.transform_search import search_transform_matches
    from oeis_matcher.transforms import diff_k_transform, diff_transform

    stripped = tmp_path / "stripped"
    stripped.write_text("A007395 2,2,2,2,2,2,2,2\n")
    db = tmp_path / "oeis.db"
    build_index(stripped, None, None, db)
    hits = search_transform_matches(
        SequenceQuery([n * n for n in range(10)]), db, limit=1,
        transforms=[diff_transform(), diff_k_transform(2)], max_depth=2,
    )
    [match] = _matches_from_checkpoint(json.loads(json.dumps(_matches_to_checkpoint(hits))))
    assert [match] == hits
    row = match_to_dict(match, show_formula=False)
    assert row["transform"] == "diff^2"
    assert row["transform_steps"][0]["output_preview"] == [2] * 8
    assert row["alternatives"][0]["transform"] == "diff ∘ diff"
    assert "formula" not in row["alternatives"][0]
    Draft202012Validator(_schema("analyze.schema.json")).evolve(schema={
        "$defs": _schema("analyze.schema.json")["$defs"],
        "$ref": "#/$defs/match",
    }).validate(row)
