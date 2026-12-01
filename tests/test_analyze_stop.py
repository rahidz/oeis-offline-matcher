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

def blocked(args, query, emit):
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
