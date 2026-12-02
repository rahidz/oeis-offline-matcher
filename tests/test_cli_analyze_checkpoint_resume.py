from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

from oeis_matcher.build_index import build_index


def _mini_db(tmp_path: Path) -> Path:
    base = Path(__file__).parent / "data" / "mini_oeis"
    db = tmp_path / "oeis.db"
    build_index(base / "stripped.txt", base / "names.txt", base / "keywords.txt", db, max_terms=20)
    return db


def _run(repo_root: Path, argv: list[str]) -> dict:
    env = dict(os.environ)
    env["PYTHONPATH"] = str((repo_root / "src").resolve())
    proc = subprocess.run(
        [sys.executable, "-m", "oeis_matcher.cli", *argv],
        cwd=str(repo_root),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_analyze_lean_profile_runs_with_json(tmp_path: Path):
    repo_root = Path(__file__).resolve().parent.parent
    db = _mini_db(tmp_path)
    payload = _run(
        repo_root,
        [
            "analyze",
            "1,2,3,4,5,6",
            "--db",
            str(db),
            "--json",
            "--max",
            "--time-cap",
            "1.0",
        ],
    )
    assert payload.get("query") == [1, 2, 3, 4, 5, 6]
    assert isinstance(payload.get("transform_matches"), list)
    assert isinstance(payload.get("combinations"), list)


def test_analyze_advanced_checkpoint_flag_supported(tmp_path: Path):
    repo_root = Path(__file__).resolve().parent.parent
    db = _mini_db(tmp_path)
    checkpoint = tmp_path / "ckpt.json"
    payload = _run(
        repo_root,
        [
            "analyze",
            "0,2,6,12,20,30",
            "--db",
            str(db),
            "--json",
            "--fast",
            "--checkpoint",
            str(checkpoint),
        ],
    )
    state = json.loads(checkpoint.read_text(encoding="utf-8"))
    assert payload["query"] == [0, 2, 6, 12, 20, 30]
    assert state["schema_version"] == 1
    assert state["stages"]


def test_analyze_lean_profile_conflict_rejected(tmp_path: Path):
    repo_root = Path(__file__).resolve().parent.parent
    db = _mini_db(tmp_path)
    env = dict(os.environ)
    env["PYTHONPATH"] = str((repo_root / "src").resolve())
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "oeis_matcher.cli",
            "analyze",
            "0,2,6,12,20,30",
            "--db",
            str(db),
            "--json",
            "--fast",
            "--max",
        ],
        cwd=str(repo_root),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    assert proc.returncode == 2
    assert "Choose only one profile" in proc.stderr


def test_analyze_continues_incomplete_pair_stage_when_time_cap_changes(tmp_path, monkeypatch, capsys):
    from itertools import count

    from oeis_matcher import cli

    db = _mini_db(tmp_path)
    checkpoint = tmp_path / "resume.json"
    analyze = cli.run_analysis

    def run_analysis(*args, deadline_s, time_fn, **kwargs):
        ticks = count()
        return analyze(
            *args, **kwargs, time_fn=lambda: next(ticks) / 1_000,
            deadline_s=None if deadline_s is None else deadline_s - time_fn(),
        )

    monkeypatch.setattr(cli, "run_analysis", run_analysis)
    args = [
        "analyze", "2,4,6,9,14,18", "--db", str(db), "--json", "--fast",
        "--combos", "5", "--combo-max-shift", "1", "--combo-coeffs=1,2",
        "--tlimit", "0", "--no-subsequence-fallback",
    ]

    def invoke(extra):
        assert cli.main(args + extra) == 0
        return json.loads(capsys.readouterr().out)

    invoke(["--checkpoint", str(checkpoint), "--time-cap", "2", "--combo-max-time", ".015"])
    first = json.loads(checkpoint.read_text())["stages"]["combo"]
    assert first["complete"] is False and first["position"] and first["checks"] > 0

    resumed = invoke(["--checkpoint", str(checkpoint), "--resume", "--time-cap", "3"])
    uninterrupted = invoke(["--time-cap", "3"])
    assert json.loads(checkpoint.read_text())["stages"]["combo"]["complete"] is True
    assert resumed["diagnostics"]["checkpoint"]["resumed"]
    assert resumed["combinations"] == uninterrupted["combinations"]
    assert any(match["ids"] == ["A000040", "A000045"] for match in resumed["combinations"])


def test_analyze_resumes_after_increasing_combination_check_limit(tmp_path):
    args = [
        "analyze", "2,4,6,9,14,18", "--db", str(_mini_db(tmp_path)), "--json", "--fast",
        "--combos", "5", "--combo-max-shift", "1", "--combo-coeffs=1,2",
        "--tlimit", "0", "--no-subsequence-fallback",
    ]
    repo_root = Path(__file__).resolve().parent.parent
    checkpoint = tmp_path / "resume.json"
    save = ["--checkpoint", str(checkpoint)]
    _run(repo_root, args + save + ["--combo-max-checks", "1"])
    first = json.loads(checkpoint.read_text())["stages"]["combo"]
    assert first["complete"] is False and first["checks"] == 1

    higher_limit = ["--combo-max-checks", "10000"]
    resumed = _run(repo_root, args + higher_limit + save + ["--resume"])
    assert resumed["diagnostics"]["checkpoint"]["resumed"]
    assert json.loads(checkpoint.read_text())["stages"]["combo"]["complete"]
    assert resumed["combinations"] == _run(repo_root, args + higher_limit)["combinations"]

    lower = _run(repo_root, args + save + ["--combo-max-checks", "1", "--resume"])
    assert not lower["diagnostics"]["checkpoint"]["resumed"]


def test_checkpoint_serialization_failure_leaves_previous_save(tmp_path):
    import pytest

    from oeis_matcher.cli import _write_checkpoint

    checkpoint = tmp_path / "analysis.json"
    _write_checkpoint(checkpoint, {"complete": True})
    with pytest.raises(TypeError):
        _write_checkpoint(checkpoint, {"incomplete": object()})
    assert json.loads(checkpoint.read_text()) == {"complete": True}
    assert list(tmp_path.iterdir()) == [checkpoint]
