from __future__ import annotations

import json
from pathlib import Path

from oeis_matcher.cli import main


def test_cli_bindex_and_bsearch_json(tmp_path: Path, capsys):
    root = tmp_path / "files" / "A000"
    root.mkdir(parents=True)
    (root / "b000045.txt").write_text("0 0\n1 1\n2 1\n3 2\n4 3\n", encoding="utf-8")
    db = tmp_path / "bfiles.db"

    rc = main(["bindex", "--files-root", str(tmp_path / "files"), "--db", str(db), "--json"])
    assert rc == 0
    idx_payload = json.loads(capsys.readouterr().out)
    assert idx_payload["files_indexed"] == 1
    assert idx_payload["manifest_rows"] == 1
    assert idx_payload["legacy_value_rows_materialized"] == 0

    rc = main(
        [
            "bsearch",
            "3",
            "--db",
            str(db),
            "--oeis-db",
            str(tmp_path / "missing-oeis.db"),
            "--limit",
            "10",
            "--json",
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["value"] == "3"
    assert payload["total"] == 1
    assert payload["cached"] is False
    assert payload["matches"][0]["id"] == "A000045"
    assert payload["matches"][0]["n"] == 4


def test_cli_bfetch_from_local_base_url(tmp_path: Path, capsys):
    src = tmp_path / "src" / "A222222"
    src.mkdir(parents=True)
    (src / "b222222.txt").write_text("5 99\n", encoding="utf-8")
    dest = tmp_path / "dest"

    rc = main(
        [
            "bfetch",
            "A222222",
            "--base-url",
            (tmp_path / "src").as_uri(),
            "--dest",
            str(dest),
            "--json",
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["downloaded"] == 1
    assert payload["failed"] == 0
    assert (dest / "A222" / "b222222.txt").read_text(encoding="utf-8") == "5 99\n"


def test_cli_bfetch_rejects_invalid_ids(tmp_path: Path, capsys):
    rc = main(["bfetch", "not_an_oeis_id", "--dest", str(tmp_path / "x")])
    assert rc == 2
    assert "No valid OEIS ids found." in capsys.readouterr().out


def test_cli_bwindow_keeps_every_matching_alignment(tmp_path: Path, capsys):
    from oeis_matcher.bfiles import build_bfile_index, search_bfile_index

    files = tmp_path / "files"
    root = files / "A000"
    root.mkdir(parents=True)
    (root / "b000001.txt").write_text(
        "-5 1234567\n-4 42\n# here\n-3 1234567\n-2 -000\n"
        "# ignore this too\n-1 +001234567\n0 0\n1 1234567\n4 0\n5 1234567\n",
        encoding="utf-8",
    )
    (root / "b000002.txt").write_text("0 1234567\n2 0\n3 1234567\n", encoding="utf-8")
    (root / "b000001_1.txt").write_text("1 1234567\n2 0\n3 1234567\n", encoding="utf-8")
    manifest = tmp_path / "bfiles.db"
    build_bfile_index(files, manifest)
    assert search_bfile_index(manifest, "1234567", oeis_db=None)["matches"][1]["n"] == -1

    rc = main(["bwindow", "1234567,0,1234567", "--db", str(manifest),
               "--oeis-db", str(tmp_path / "missing.db"), "--json"])
    assert rc == 0
    result = json.loads(capsys.readouterr().out)
    assert result["anchor"] == {"value": 1234567, "query_index": 0}
    assert result["total"] == 2
    assert [(m["id"], m["n"], m["end_n"], m["line"]) for m in result["matches"]] == [
        ("A000001", -1, 1, 7), ("A000001", -3, -1, 4),
    ]
