"""Seeded, paired measurements for the transform path and its presentation."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from functools import cache
from itertools import accumulate, pairwise, repeat
from math import comb
from pathlib import Path
from random import Random
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from bench_blind import HOLDOUT, TOP, apply, euler, inverse_transform, predict

from oeis_matcher import transform_search
from oeis_matcher.api import analyze_sequence, search_transforms
from oeis_matcher.decimal_terms import parse_decimal
from oeis_matcher.explanation_ranking import rerank_explanations
from oeis_matcher.models import SequenceRecord
from oeis_matcher.search_cursor import SearchCursor
from oeis_matcher.storage import init_db, invariant_stats, write_records

SEED = 20261202
REPEATS = 32
PANEL_SIZE = 16
# Both modes use this same vocabulary. Scoped mode exhausts at most 14 + 14²
# chain positions, with 2 s as a watchdog. No preset-derived defaults.
TRANSFORMS = {
    "scale_values": (-1, 2),
    "beta_values": (),
    "shift_values": (1,),
    "diff_orders": (1, 2),
    "allow_diff": True,
    "allow_partial_sum": True,
    "allow_abs": True,
    "allow_gcd_norm": True,
    "allow_constant_outputs": False,
    "allow_rle": True,
    "allow_popcount": True,
    "modulus_values": (2,),
    "allow_euler_ogf": True,
    "allow_inverse_euler_ogf": True,
    "allow_ratio_int": True,
}
LIMIT = 40
MIN_MATCH = 8
TRANSFORM_CAP = 2.0
CATALOG = {
    "min_match_length": MIN_MATCH,
    "exact_limit": 5,
    "exact_max_time": 0.5,
    "transform_limit": LIMIT,
    "transform_depth": 2,
    "transform_args": TRANSFORMS,
    "transform_max_time": TRANSFORM_CAP,
    "full_transform_scan": True,
    "combos": 6,
    "combo_candidates": 25,
    "combo_max_checks": 30_000,
    "combo_candidate_max_time": 0.25,
    "combo_max_time": 0.75,
    "total_max_time": 7.0,
    "rerank": True,
    "rerank_limit": LIMIT,
    "prediction_horizon": 0,
    "exclude_exact_from_derived": False,
    "fallback_subsequence": False,
}


@dataclass(frozen=True)
class Trial:
    name: str
    group: str
    visible: int
    truth: list[int]
    target: str | None = None
    paths: tuple[str, ...] = ()


def targets():
    size = 64
    partitions = euler([0] + [1] * (size - 1))
    odd_parts = euler([n % 2 for n in range(size)])
    fib = [0, 1]
    for _ in range(size - 2):
        fib.append(sum(fib[-2:]))
    return {
        "A000004": [0] * size,
        "A000009": odd_parts,
        "A000012": [1] * size,
        "A000027": list(range(1, size + 1)),
        "A000041": partitions,
        "A000045": fib,
        "A000079": [2**n for n in range(size)],
        "A000124": [1 + comb(n + 1, 2) for n in range(size)],
        "A000217": [comb(n + 1, 2) for n in range(size)],
        "A000290": [n*n for n in range(size)],
        "A001477": list(range(size)),
        "A007395": [2] * size,
        "A010060": [n.bit_count() % 2 for n in range(size)],
    }


def blocks(rng, n):
    return [
        x for a, times in zip(rng.sample(range(-500, 501), n), range(1, n + 1))
        for x in repeat(a, times)
    ]


def twice_ratio_query(target, a, ratio):
    result = [a, a * ratio]
    for value in target:
        ratio *= value
        result.append(result[-1] * ratio)
    return result


def seeded():
    rng = Random(SEED)
    records = targets()
    rows = []
    for i in range(REPEATS):
        n = rng.randint(12, 37)
        end = n + HOLDOUT
        a = rng.randint(100, 1000)
        k = rng.randint(8, 10)

        def add(group, data, target=None, *paths, visible=n, index=i):
            rows.append(Trial(f"{group}-{index:02d}", group, visible, data, target, paths))

        target = f"A900{i:03d}"
        exponents = [a] + [rng.randrange(-2, 5) for _ in range(end - 1)]
        records[target] = euler(exponents)
        add("euler", exponents, target, "euler_ogf")

        # Embed the Thue–Morse bits in unrelated positive labels with precisely
        # that popcount parity. It is a forward relation, not a value predictor.
        high = rng.sample(range(300, 8000), end)
        parity = records["A010060"][:end]
        add("parity", [2*x + (x.bit_count() % 2 ^ b) for x, b in zip(high, parity)],
            "A010060", "popcount ∘ mod(2)")
        add("run-length", blocks(rng, k + HOLDOUT), "A000027", "rle_len", visible=comb(k + 1, 2))
        m = rng.randint(-8, 8)
        add("quadratic", [j*j + m*j + a for j in range(end)], "A007395", "diff^2", "diff ∘ diff")

        target = f"A901{i:03d}"
        records[target] = [rng.choice((1, 2, 3)) for _ in range(end - 2)]
        add("double-ratio", twice_ratio_query(records[target], a, rng.randint(2, 5)),
            target, "ratio_int ∘ ratio_int")

        # Both diff and the generic RLE/Euler route land on A000041. The
        # informative path is shorter by one coefficient but reconstructs input.
        dual = list(accumulate(records["A000041"][:end - 1], initial=a))
        add("same-target", dual, "A000041", "diff")
        add("increasing", list(accumulate(rng.randint(2, 38) for _ in range(end))))
        add("signed", rng.sample(range(-350, 350), end))
        shuffled = dual.copy()
        rng.shuffle(shuffled)
        add("shuffled", shuffled)
        corrupted = dual.copy()
        corrupted[n + rng.randrange(HOLDOUT)] += 1
        add("corrupt-tail", corrupted)

    # Unrelated distractors, generated once and shared across every query.
    records.update({f"A902{i:03d}": rng.sample(range(-1500, 1500), 32) for i in range(192)})
    return rows, records


def catalog():
    rng = Random(SEED)
    n = 16
    end = n + HOLDOUT
    dual = list(accumulate(targets()["A000041"][:end - 1], initial=347))
    corrupt = dual.copy()
    corrupt[n] += 1
    shuffled = dual.copy()
    rng.shuffle(shuffled)
    return [
        Trial("catalog-euler", "euler", n, [i % 2 for i in range(end)], "A000009", ("euler_ogf",)),
        Trial("catalog-parity", "parity", 32, list(range(32 + HOLDOUT)), "A010060", ("popcount ∘ mod(2)",)),
        Trial("catalog-run-length", "run-length", 36, blocks(rng, 8 + HOLDOUT), "A000027", ("rle_len",)),
        Trial("catalog-quadratic", "quadratic", n, [x*x + 17*x + 103 for x in range(end)],
              "A007395", ("diff^2", "diff ∘ diff")),
        Trial("catalog-double-ratio", "double-ratio", n, twice_ratio_query([2] * (end - 2), 151, 3),
              "A007395", ("ratio_int ∘ ratio_int",)),
        Trial("catalog-same-target", "same-target", n, dual, "A000041", ("diff",)),
        Trial("catalog-increasing", "increasing", 37, list(accumulate(rng.randint(1, 85) for _ in range(37 + HOLDOUT)))),
        Trial("catalog-signed", "signed", n, rng.sample(range(-350, 350), end)),
        Trial("catalog-shuffled", "shuffled", n, shuffled),
        Trial("catalog-corrupt-tail", "corrupt-tail", n, corrupt),
    ]


def comparison_panel(values):
    rng = Random(SEED + len(values))
    intervals = (
        (1, 100) if min(values) > 0 else (0, 100) if min(values) == 0
        else (-100, -1) if max(values) < 0 else (-100, 0) if max(values) == 0 else (-100, 100)
    )
    increasing = all(a < b for a, b in pairwise(values))
    decreasing = all(a > b for a, b in pairwise(values))
    repeats = any(a == b for a, b in pairwise(values))
    for _ in range(PANEL_SIZE):
        if increasing or decreasing:
            yield sorted(rng.sample(range(intervals[0], intervals[1] + 1), len(values)), reverse=decreasing)
        else:
            probe = [rng.randint(*intervals)]
            while len(probe) < len(values):
                x = rng.randint(*intervals)
                if repeats and rng.randrange(5) == 0:
                    x = probe[-1]
                if repeats or x != probe[-1]:
                    probe.append(x)
            yield probe


def replay(path, values):
    singleton_rle = False
    for op in path.split(" ∘ "):
        values = apply(op, values)
        if not values:
            return values, singleton_rle
        if op == "rle_len" and set(values) == {1}:
            singleton_rle = True
    return values, singleton_rle


def measure(row, db, terms, scope, bfile_db):
    prefix = row.truth[:row.visible]
    for path in row.paths:
        expected, _ = replay(path, row.truth)
        assert len(expected) >= MIN_MATCH and terms(row.target)[:len(expected)] == expected, row.name

    raw_hits, live = [], []
    cursor = SearchCursor()
    score_match = transform_search._score_match

    def callback(match):
        live.append((perf_counter() - started, match))

    def observe_score(match, chain, **kwargs):
        raw_hits.append((perf_counter() - started, match, " ∘ ".join(t.name for t in chain)))
        return score_match(match, chain, **kwargs)

    def event(item):
        if item.kind == "match" and item.stage in {"transform", "transform_refine"}:
            callback(item.value)

    # Both versions emit callbacks on primary improvements only. Observe the
    # same pre-grouping scoring boundary to count every actually found route.
    with patch.object(transform_search, "_score_match", observe_score):
        started = perf_counter()
        if scope == "seeded":
            groups = search_transforms(prefix, db_path=db, min_match_length=MIN_MATCH, max_depth=2,
                                       full_scan=True, limit=LIMIT, max_time=TRANSFORM_CAP,
                                       _cursor=cursor, on_match=callback, **TRANSFORMS)
            ranked, _ = rerank_explanations(transform_matches=groups, family_matches={}, limit=LIMIT)
        else:
            result = analyze_sequence(prefix, db_path=db, bfile_db=bfile_db, as_dataclass=True,
                                      on_event=event, **CATALOG)
            groups = result.transform_matches
            ranked = result.ranked_explanations or ()
        elapsed = perf_counter() - started
    panel = list(comparison_panel(prefix))

    @cache
    def assessment(seq_id, offset, length, desc):
        values, singleton_rle = replay(desc, prefix)
        target = terms(seq_id)[offset:]
        if not values or values[:length] != target[:length]:
            return "not-replayed", False, "unavailable"
        frozen = values[:length]
        generic = ("singleton-rle" if singleton_rle else
                   "panel" if all((replay(desc, probe)[0] or [])[:length] == frozen for probe in panel)
                   else None)
        planted = (seq_id == row.target and offset == 0 and desc in row.paths and length == len(values))
        # The checked transformed prefix must be present before predicting.
        prediction = inverse_transform(desc, target[:len(row.truth)], prefix)
        outcome = ("unavailable" if len(prediction) < len(row.truth) else
                   "correct" if prediction[:len(row.truth)] == row.truth else "wrong")
        return generic, planted, outcome

    def hit(family, obj, raw_path=None):
        if family != "transform":
            _, prediction = predict(family, obj, terms, prefix, len(row.truth))
            outcome = ("unavailable" if len(prediction) < len(row.truth) or prediction[:row.visible] != prefix
                       else "correct" if prediction[:len(row.truth)] == row.truth else "wrong")
            return {"family": family, "ids": obj.ids, "expression": obj.expression, "prediction": outcome}
        params = (obj.id, obj.offset, obj.length, raw_path or obj.transform_desc)
        generic, planted, outcome = assessment(*params)
        return {
            "family": family, "id": params[0], "offset": params[1], "length": params[2], "path": params[3],
            "generic": generic, "planted": planted, "prediction": outcome,
            "labeled_generic": None if raw_path else (getattr(obj, "transform_quality", None) or {}).get("kind") == "generic",
        }

    def useful(hit_row):
        return not hit_row.get("generic") and (hit_row.get("planted") or hit_row["prediction"] == "correct")

    raw = [{"time_s": round(t, 6), **hit("transform", match, desc)} for t, match, desc in raw_hits]
    callbacks = [{"time_s": round(t, 6), **hit("transform", match)} for t, match in live]
    returned = [hit("transform", m) for m in groups]
    for record, match in zip(returned, groups):
        record["alternatives"] = [
            hit("transform", m) for m in getattr(match, "alternatives", ())
        ]
    shown = [hit(family, match) for family, match in ranked]
    prominent = [record for record in shown if not record.get("labeled_generic")]

    def ranks(hits):
        return {
            "planted_rank": next((i for i, match in enumerate(hits, 1) if match.get("planted")), None),
            "useful_rank": next((i for i, match in enumerate(hits, 1) if useful(match)), None),
            "generic_top_five": sum(hit.get("generic") in {"singleton-rle", "panel"} for hit in hits[:TOP]),
            "wrong_numeric_top_five": sum(hit["prediction"] == "wrong" for hit in hits[:TOP]),
            "returned_top_five": min(TOP, len(hits)),
        }

    return {
        "name": row.name, "group": row.group, "prefix": prefix, "withheld": row.truth[row.visible:],
        "target": row.target, "paths": row.paths, "wall_s": round(elapsed, 6), "paused": cursor.paused if scope == "seeded" else None,
        "raw_recovered": any(hit.get("planted") for hit in raw),
        "callback_recovered": any(hit.get("planted") for hit in callbacks),
        "retained_recovered": any(hit.get("planted") or any(m.get("planted") for m in hit["alternatives"])
                                  for hit in returned),
        "generic_alternative_for_target": any(
            hit["planted"] and any(m["generic"] in {"singleton-rle", "panel"} for m in hit["alternatives"])
            for hit in returned
        ),
        "first_useful_s": next((hit["time_s"] for hit in raw if useful(hit)), None),
        "ranks": {name: ranks(records) for name, records in
                  (("transform", returned), ("ranked", shown), ("prominent", prominent))},
        "raw_hits": raw, "callbacks": callbacks, "returned_groups": returned, "ranked": shown,
    }


def summarize(rows):
    positives = [row for row in rows if row["target"]]
    controls = [row for row in rows if not row["target"]]
    outcome = {
        "cases": len(rows),
        "positives": len(positives),
        "controls": len(controls),
        "raw_recovered": sum(row["raw_recovered"] for row in positives),
        "callback_recovered": sum(row["callback_recovered"] for row in positives),
        "retained_recovered": sum(row["retained_recovered"] for row in positives),
        "median_wall_s": round(median(row["wall_s"] for row in rows), 6),
        "total_wall_s": round(sum(row["wall_s"] for row in rows), 6),
        "paused": sum(row["paused"] is True for row in rows),
    }
    first = [row["first_useful_s"] for row in positives if row["first_useful_s"] is not None]
    outcome["median_first_useful_s"] = round(median(first), 6) if first else None
    for channel in ("transform", "ranked", "prominent"):
        p = [row["ranks"][channel] for row in positives]
        c = [row["ranks"][channel] for row in controls]
        useful = [r["useful_rank"] for r in p if r["useful_rank"]]
        outcome[channel] = {
            "planted_top_five": sum(0 < (r["planted_rank"] or 0) <= TOP for r in p),
            "useful_top_five": sum(rank <= TOP for rank in useful),
            "useful_top_one": sum(rank == 1 for rank in useful),
            "useful_rank_median_if_found": median(useful) if useful else None,
            "generic_top_five_controls": sum(r["generic_top_five"] for r in c),
            "generic_top_five_positives": sum(r["generic_top_five"] for r in p),
            "occupied_top_five_controls": sum(r["returned_top_five"] for r in c),
            "controls_with_wrong_numeric_top_five": sum(r["wrong_numeric_top_five"] > 0 for r in c),
        }
    by_group = {}
    for group in dict.fromkeys(row["group"] for row in rows):
        group_rows = [row for row in rows if row["group"] == group]
        by_group[group] = {
            "cases": len(group_rows),
            "raw_recovered": sum(row["raw_recovered"] for row in group_rows),
            "retained_recovered": sum(row["retained_recovered"] for row in group_rows),
            "generic_alternative_for_target": sum(row["generic_alternative_for_target"] for row in group_rows),
            "generic_top_five": sum(row["ranks"]["prominent"]["generic_top_five"] for row in group_rows),
            "median_wall_s": round(median(row["wall_s"] for row in group_rows), 6),
        }
    outcome["by_group"] = by_group
    return outcome


def run(args, parser):
    scope = args.transform_quality
    with TemporaryDirectory(prefix="oeis-quality-") as tmp:
        if scope == "seeded":
            trials, records = seeded()
            db = Path(tmp) / "fixture.db"
            init_db(db)
            write_records((SequenceRecord(seq_id, v, len(v)) for seq_id, v in records.items()), db)
        else:
            trials, db = catalog(), args.db.resolve()
        selected = [row for row in trials if not args.case or row.name in args.case]
        if not selected or len(set(args.case)) > len(selected):
            parser.error("unknown --case")
        with closing(sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True)) as conn:
            @cache
            def terms(seq_id):
                record = conn.execute("SELECT terms FROM sequences WHERE id = ?", (seq_id,)).fetchone()
                return list(map(parse_decimal, record[0].split(","))) if record else []

            sequences = conn.execute("SELECT count(*) FROM sequences").fetchone()[0]
            # One-time catalog histograms are not charged to the first query.
            invariant_stats(db)
            rows = [measure(row, db, terms, scope, Path(tmp) / "no-bfiles.db") for row in selected]
        summary = summarize(rows)
        print(json.dumps(summary, indent=2), flush=True)
        if args.json:
            args.json.write_text(json.dumps({
                "scope": scope, "seed": SEED, "panel_size": PANEL_SIZE, "sequences": sequences, "top": TOP,
                "profile": CATALOG if scope == "catalog" else {
                    "min_match_length": MIN_MATCH, "max_depth": 2, "limit": LIMIT, "full_scan": True,
                    "max_time": TRANSFORM_CAP, "transforms": TRANSFORMS,
                },
                "summary": summary, "cases": rows,
            }, indent=2) + "\n")
