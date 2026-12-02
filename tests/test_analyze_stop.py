import json
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

# A search that finds two results and then never checks the clock. A test of
# the outer deadline must not depend on how fast a real search stage runs.
WORKER = """
import sys, time
from oeis_matcher import cli
from oeis_matcher.analysis import AnalysisEvent
from oeis_matcher.models import Match

def blocked(args, query, emit, *, deadline_s, time_fn):
    emit(AnalysisEvent('stage_end', 'exact', [Match('A000001', None, 'prefix', 0, 3)]))
    emit(AnalysisEvent('stage_start', 'transform'))
    emit(AnalysisEvent('match', 'transform', Match('A000002', None, 'prefix', 0, 3)))
    print('blocked', file=sys.stderr, flush=True)
    time.sleep(60)

if __name__ == '__main__':
    cli._compute_analysis = blocked
    raise SystemExit(cli.main(sys.argv[1:]))
"""


@pytest.mark.parametrize("cancel", [False, True], ids=["wall-clock", "interrupt"])
def test_analyze_returns_results_even_if_worker_is_blocked(tmp_path, cancel):
    script = tmp_path / "analyze.py"
    script.write_text(WORKER)
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
    with subprocess.Popen(
        [sys.executable, str(script), "analyze", "--preset=max", "--time-cap",
         "30" if cancel else "1", "--json", "--", "1,2,3"],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    ) as proc:
        try:
            assert proc.stderr.readline() == "blocked\n"
            if cancel:
                proc.send_signal(signal.SIGINT)
            stdout, stderr = proc.communicate(timeout=5)
        finally:
            proc.kill()
    assert not stderr
    assert proc.returncode == (130 if cancel else 0)
    result = json.loads(stdout)
    assert [m["id"] for m in result["exact_matches"]] == ["A000001"]
    assert [m["id"] for m in result["transform_matches"]] == ["A000002"]
    diag = result["diagnostics"]
    assert diag["stop_reason"] == ("cancelled" if cancel else "time_limit")
    assert diag["stopped_stage"] == "transform"
    assert bool(diag.get("time_budget_exhausted")) is not cancel
    assert diag["run_context"]["options"]["tlimit"] == 80


COOPERATIVE_WORKER = """
import sys, time
from itertools import count
from oeis_matcher import cli

def slow_setup(*args, **kwargs):
    time.sleep(.3)
    return compute_analysis(*args, **kwargs)

def slow_transform(*args, max_time_s, time_fn, cursor, **kwargs):
    assert max_time_s < 1.3  # The process startup delay consumed part of the cap.
    deadline = time_fn() + max_time_s
    for i in count():
        if cursor.step((0, i), deadline, time_fn):
            return []
        time.sleep(.005)

if __name__ == '__main__':
    compute_analysis = cli._compute_analysis
    cli._compute_analysis = slow_setup
    cli.search_transform_matches = slow_transform
    raise SystemExit(cli.main(sys.argv[1:]))
"""


def test_soft_timeout_finalizes_checkpoint_report_and_stage_progress(tmp_path):
    from oeis_matcher.bfiles import build_bfile_index
    from oeis_matcher.build_index import build_index

    stripped = tmp_path / "stripped.txt"
    stripped.write_text("A100000 1,2,3,4,5,6,7\n")
    db = tmp_path / "oeis.db"
    build_index(stripped, None, None, db)
    bfile = tmp_path / "files" / "A1000" / "b100000.txt"
    bfile.parent.mkdir(parents=True)
    bfile.write_text("".join(f"{n} {n}\n" for n in range(1, 13)))
    build_bfile_index(tmp_path / "files", tmp_path / "bfiles.db")
    script = tmp_path / "analyze.py"
    script.write_text(COOPERATIVE_WORKER)
    checkpoint = tmp_path / "checkpoint.json"
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"), "OEIS_WEB_PROGRESS": "1"}
    proc = subprocess.run(
        [sys.executable, str(script), "analyze", "1,2,3,4,5,6", "--fast", "--db", str(db),
         "--time-cap", "1.5", "--checkpoint", str(checkpoint), "--json"],
        env=env, capture_output=True, text=True, timeout=8,
    )

    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout)
    assert result["diagnostics"]["stop_reason"] == "time_limit"
    assert result["diagnostics"]["ranking"]
    assert result["next_term"]
    assert result["bfile_extensions"]
    transform = json.loads(checkpoint.read_text())["stages"]["transform"]
    assert not transform["complete"] and transform["position"][1] > 0
    records = [json.loads(line.removeprefix("OEIS_EVENT ")) for line in proc.stderr.splitlines()]
    assert {"kind": "stage_start", "stage": "transform"} in records
    assert records[-1] == {"kind": "stage_end", "stage": "ranking"}
