import pytest

from oeis_matcher import api, cli
from oeis_matcher.models import AnalysisResult
from oeis_matcher.presets import PRESETS


@pytest.mark.parametrize(
    ("command", "flags", "expected"),
    [
        ("analyze", ["--fast", "--time-cap", "30", "--modclass", "5", "--combo-expanded"],
         {"total_max_time": 30, "modclass": 5, "modclass_max_time": 3, "combo_expanded_anchors": 400}),
        ("analyze", ["--deep", "--time-cap", "30", "--total-max-time", "5"],
         {"total_max_time": 5, "similar": PRESETS["deep"]["similar"]}),
        ("combo", ["--max", "--no-expanded", "--triples", "4"],
         {"expanded": False, "triples": 4, "coeffs": PRESETS["max"]["coeffs"]}),
        ("combo", ["--deep", "--expanded", "--modclass", "5"],
         {"expanded": True, "expanded_anchors": 400, "expanded_max_time": 3, "modclass_max_time": 3}),
    ],
)
def test_cli_presets_are_defaults_not_clamps(command, flags, expected, monkeypatch, tmp_path):
    calls = []

    def capture(args, *_):
        calls.append(args)
        return 0

    monkeypatch.setattr(cli, f"_run_{command}_command", capture)
    assert cli.main([command, "1,2,3,4,5", "--json", "--db", str(tmp_path / "unused.db"), *flags]) == 0
    assert {key: getattr(calls[0], key) for key in expected} == expected


@pytest.mark.parametrize("preset", ["fast", "deep", "max"])
def test_api_named_preset_uses_cli_stage_defaults(monkeypatch, tmp_path, preset):
    def fake_run(query, db_path, options, **kwargs):
        assert options.combo_limit == PRESETS[preset]["combos"]
        assert options.similarity_limit == PRESETS[preset]["similar"]
        assert options.triple_limit == 0  # Explicit disable wins.
        assert options.total_max_time == PRESETS[preset]["total_max_time"]
        assert options.combo_discovery == (preset == "max")
        assert options.modclass_max_time == 3.0
        return AnalysisResult(query.terms, [], [], [], [])

    monkeypatch.setattr(api, "run_analysis", fake_run)
    api.analyze_sequence([1, 2, 3], db_path=tmp_path / "unused.db", preset=preset, triples=0)
