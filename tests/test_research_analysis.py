"""A single researcher query through Analyze, including the index and a cost constraint."""

import json
from math import comb

from oeis_matcher.affine import build_affine_index
from oeis_matcher.api import analyze_sequence
from oeis_matcher.cli import main
from oeis_matcher.models import SequenceRecord
from oeis_matcher.storage import init_db, write_records


def test_indexed_predictions_and_affordable_discriminator(tmp_path, capsys):
    db = tmp_path / "catalog.db"
    init_db(db)
    catalan = [comb(2*n, n) // (n+1) for n in range(18)]
    prefix = catalan[:15]
    write_records([
        SequenceRecord("A000001", prefix + [-11, -12], 17, "Alternate continuation"),
        SequenceRecord("A000002", [2*x - 1 for x in catalan], 18, "Affine source"),
    ], db)
    build_affine_index(db)
    sequence = ",".join(map(str, prefix))
    args = ["analyze", sequence, "--fast", "--db", str(db), "--tlimit", "0",
            "--prediction-horizon", "2", "--index-origin", "1", "--term-costs", "16:10,17:1",
            "--max-term-cost", "2", "--json"]
    assert main(args) == 0
    cli = json.loads(capsys.readouterr().out)
    api = analyze_sequence(prefix, db_path=db, transform_limit=0, index_origin=1,
                           prediction_horizon=2, term_costs={16:10, 17:1}, max_term_cost=2)
    for result in (cli, api):
        hit = next(r for r in result["affine_matches"] if r["id"] == "A000002")
        assert (hit["scale"], hit["intercept"]) == ("1/2", "1/2")
        recurrence = next(r for r in result["formulas"] if r["family"] == "rational_ratio")
        assert recurrence["validation"]["holdout_passed"] == 5
        assert recurrence["predictions"] == catalan[15:17]
        best = result["next_term"]["recommendations"][0]
        assert best["index"] == 17 and best["cost"] == 1
        assert {g["value"] for g in best["groups"]} == {-12, catalan[16]}
