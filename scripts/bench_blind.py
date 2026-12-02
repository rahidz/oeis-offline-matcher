#!/usr/bin/env python3
"""Blind prefix-to-tail benchmark against a local OEIS index."""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from fractions import Fraction
from functools import cache
from itertools import accumulate, groupby, pairwise
from math import comb, gcd, lcm
from operator import mul
from pathlib import Path
from random import Random
from statistics import median
from time import perf_counter

from oeis_matcher.api import analyze_sequence

HOLDOUT = 4
TOP = 5
# A frozen API profile, not an alias for the CLI --deep preset.
PROFILE = {
    "preset": "deep",
    "exact_limit": 10,
    "transform_limit": 40,
    "full_transform_scan": False,
    "similarity": 0,
    "combo_max_checks": 200_000,
    "triple_candidates": 25,
    "triple_max_checks": 300_000,
    "transform_args": {
        "scale_values": (-4, -3, -2, -1, 2, 3, 4),
        "beta_values": (-1, 1),
        "shift_values": (1, 2),
        "decimate_params": (),
        "diff_orders": (1,),
        "allow_cumprod": False,
        "allow_reverse": False,
        "allow_even_odd": False,
        "moving_sum_windows": (),
        "min_score": None,
        "max_complexity": None,
        "allow_alt_sign": True,
        "allow_binomial": True,
        "allow_inverse_binomial": True,
    },
    "allow_subsequence": True,
    "exact_max_time": 0.5,
    "transform_max_time": 2.0,
    "total_max_time": 12.0,
    "combos": 10,
    "triples": 5,
    "modclass_limit": 5,
    "pointwise_limit": 5,
    "pointwise_ops": ("mul", "gcd", "lcm"),
    "convolution_limit": 5,
    "convolution_ops": ("cauchy", "dirichlet"),
    "combo_candidates": 60,
    "combo_candidate_max_time": 1.0,
    "combo_max_shift": 2,
    "combo_max_time": 2.0,
    "triple_max_time": 1.5,
    "pointwise_max_time": 1.0,
    "convolution_max_time": 1.0,
    "modclass_max_time": 1.0,
    "combo_expanded": True,
    "combo_expanded_anchors": 300,
    "combo_expanded_max_time": 2.0,
}


@dataclass(frozen=True)
class Case:
    name: str
    family: str
    visible: int
    truth: list[int]
    identity: tuple = ()


def binomial(values, sign=1):
    return [
        sum(comb(n, k) * sign ** (n - k) * values[k] for k in range(n + 1))
        for n in range(len(values))
    ]


def euler(values, inverse=False):
    """Canonical Euler product and its inverse by triangular factor removal."""
    if not values or inverse and values[0] != 1:
        return []
    series = values.copy() if inverse else [1] + [0] * (len(values) - 1)
    exponents = [0]
    for step, exponent in enumerate(values[1:], 1):
        if inverse:
            exponent = series[step]
            exponents.append(exponent)
        power = exponent if inverse else -exponent
        if not power:
            continue
        product = series.copy()
        coeff = 1
        for k in range(1, (len(series) - 1) // step + 1):
            coeff = -(coeff * (power - k + 1) // k)
            if not coeff:
                break
            shift = step * k
            for i in range(len(series) - shift):
                product[i + shift] += coeff * series[i]
        series = product
    return exponents if inverse else series


def cases(terms):
    # Fixed generators, not selected for success. All indices are relative to the
    # first stored term, not the external OEIS offset.
    f, p, m = (terms(i) for i in ("A000045", "A000041", "A001006"))
    c, b, h = (terms(i) for i in ("A000108", "A000110", "A000984"))
    phi, d, s = (terms(i) for i in ("A000010", "A000005", "A000203"))
    pell, pop, pr = (terms(i) for i in ("A000129", "A000120", "A000040"))
    sq, tri = (terms(i) for i in ("A000290", "A000217"))

    def case(name, family, visible, truth, *identity):
        values = list(truth)[: visible + HOLDOUT]
        assert len(values) == visible + HOLDOUT and all(int(x) == x for x in values), name
        return Case(name, family, visible, [int(x) for x in values], identity)

    rows = [
        case("sum-partitions", "transform", 12, accumulate(p), "A000041"),
        case("diff-motzkin", "transform", 12, (y - x for x, y in pairwise(m)), "A001006"),
        case("alternating-bell", "transform", 12, ((-1)**n * x for n, x in enumerate(b)), "A000110"),
        case("binomial-pell", "transform", 12, binomial(pell[:16]), "A000129"),
        case("scaled-sum-primes", "transform", 12, (3 * x for x in accumulate(pr)), "A000040"),
        case("affine-fibonacci", "affine", 14, (37 * x + 11 for x in f), "A000045", 0, 37, 11),
        case("rational-shift-binomial", "affine", 14, (Fraction(3, 2) * x - 7 for x in h[1:]),
             "A000984", 1, Fraction(3, 2), -7),
        case("negative-window-totient", "affine", 14, (11 - 23 * x for x in phi[11:]), "A000010", 11, -23, 11),
        case("linear-fibonacci-pell", "linear_pair", 12, (2*x - y for x, y in zip(f, pell)),
             ("A000045", 0, 2), ("A000129", 0, -1)),
        case("linear-shifts-catalan-motzkin", "linear_pair", 12, (x + 2*y for x, y in zip(c[1:], m[2:])),
             ("A000108", 1, 1), ("A001006", 2, 2)),
        case("triple-totient-divisors-sigma", "linear_triple", 12, (2*x + y - z for x, y, z in zip(phi, d, s)),
             ("A000005", 0, 1), ("A000010", 0, 2), ("A000203", 0, -1)),
        case("product-popcount-totient", "pointwise", 12, (x*y for x, y in zip(pop, phi)),
             "mul", ("A000010", 0, 1), ("A000120", 0, 1)),
        case("cauchy-catalan-motzkin", "convolution", 12,
             (sum(c[k]*m[n-k] for k in range(n+1)) for n in range(16)),
             "cauchy", ("A000108", 0, 1), ("A001006", 0, 1)),
        case("interleave-primes-partitions", "modclass", 16, (x for pair in zip(pr[1:], p) for x in pair),
             ("A000040", 1, 1), ("A000041", 0, 1)),
        # Formula-friendly case; alternate predictions count, but not recovery of the named pair.
        case("linear-square-triangular", "linear_pair", 12, (2*x + y for x, y in zip(sq, tri)),
             ("A000217", 0, 1), ("A000290", 0, 2)),
    ]
    rng = Random(20261118)
    rows.extend([
        case("unrelated-signed", "control", 12, (rng.randint(-240, 240) for _ in range(16))),
        case("unrelated-increasing", "control", 12, accumulate(rng.randint(1, 100) for _ in range(16))),
    ])
    source = next(row for row in rows if row.name == "affine-fibonacci")
    for name, index in (("corrupt-visible-affine", source.visible - 2), ("corrupt-hidden-affine", source.visible)):
        values = source.truth.copy()
        values[index] += 1
        rows.append(case(name, "control", source.visible, values))
    shuffled = next(row for row in rows if row.name == "interleave-primes-partitions").truth.copy()
    rng.shuffle(shuffled)
    rows.append(case("shuffled-interleave", "control", 16, shuffled))
    return rows


def apply(op, values):
    """Small independent interpreter for prefix-stable benchmark transforms."""
    name, _, arg = op.removesuffix(")").partition("(")
    if name == "id":
        return values
    if name == "partial_sum":
        return list(accumulate(values))
    if name == "diff" or name.startswith("diff^"):
        for _ in range(1 if name == "diff" else int(name[5:])):
            values = [b - a for a, b in pairwise(values)]
        return values
    if name == "shift" and int(arg) > 0:
        return values[int(arg):]
    if name in {"scale", "affine"}:
        scale, offset = (list(map(int, arg.split(","))) + [0])[:2]
        return [scale*x + offset for x in values]
    if name == "alt_sign":
        return [(-1)**i * x for i, x in enumerate(values)]
    if name in {"binomial", "inv_binomial"}:
        return binomial(values, 1 if name == "binomial" else -1)
    if name in {"euler_ogf", "inv_euler_ogf"}:
        return euler(values, inverse=name == "inv_euler_ogf")
    if name == "ratio_int":
        pairs = list(pairwise(values))
        return [b // a for a, b in pairs] if all(a and b % a == 0 for a, b in pairs) else []
    if name == "abs":
        return list(map(abs, values))
    if name == "popcount":
        return [x.bit_count() for x in values]
    if name == "mod":
        return [x % int(arg) for x in values]
    if name == "rle_len":
        return [sum(1 for _ in run) for _, run in groupby(values)]
    if name == "gcd_norm":
        return [x // (gcd(*values) or 1) for x in values]
    return None


def inverse_transform(desc, db_values, prefix):
    # Matches express T(query) = stored terms. Replay T on the known prefix to
    # obtain initial conditions, then invert each step against the catalog.
    ops = desc.split(" ∘ ")
    intermediate = []
    for op in ops:
        intermediate.append(prefix)
        prefix = apply(op, prefix)
        if not prefix:
            return []
    if db_values[:len(prefix)] != prefix:
        return []
    for op, known in zip(reversed(ops), reversed(intermediate)):
        name, _, arg = op.removesuffix(")").partition("(")
        if name == "shift":
            db_values = known[:int(arg)] + db_values
        elif name == "diff" or name.startswith("diff^"):
            starts = []
            for _ in range(1 if name == "diff" else int(name[5:])):
                starts.append(known[0])
                known = apply("diff", known)
            for initial in reversed(starts):
                db_values = list(accumulate(db_values, initial=initial))
        elif name == "partial_sum":
            db_values = [db_values[0]] + [b - a for a, b in pairwise(db_values)]
        elif name == "gcd_norm":
            # Finite sample normalization is reversible under the fitted scale.
            db_values = [x * gcd(*known) for x in db_values]
        elif name in {"scale", "affine"}:
            scale, offset = (list(map(int, arg.split(","))) + [0])[:2]
            if any((x - offset) % scale for x in db_values):
                return []
            db_values = [(x - offset) // scale for x in db_values]
        elif name in {"binomial", "inv_binomial", "alt_sign"}:
            inv = {"binomial": "inv_binomial", "inv_binomial": "binomial", "alt_sign": "alt_sign"}
            db_values = apply(inv[name], db_values)
        elif name == "euler_ogf":
            db_values = euler(db_values, inverse=True)
            if not db_values:
                return []
            db_values[0] = known[0]
        elif name == "inv_euler_ogf":
            db_values = euler(db_values)
        elif name == "ratio_int":
            db_values = list(accumulate(db_values, mul, initial=known[0]))
            if not all(db_values[:-1]):
                return []
        else:
            return []
    return db_values


def combo_prediction(family, match, terms, length):
    ops = match.component_transforms or ("id",) * len(match.ids)
    components = []
    for id_, shift, op in zip(match.ids, match.shifts, ops):
        values = apply(op, terms(id_))
        if values is None or shift < 0:
            return (), []
        components.append(values[shift:])
    specs = tuple(zip(match.ids, match.shifts, match.coeffs))
    # A transformed component can predict equally well, but is not the exact
    # registered generator if this case used only untransformed components.
    identity = tuple(sorted(specs)) if all(op == "id" for op in ops) else ()
    if family in {"linear_pair", "linear_triple"}:
        return identity, [sum(a*x for a, x in zip(match.coeffs, row)) for row in zip(*components)]
    if family == "modclass":
        return specs if identity else (), [x for row in zip(*components) for x in row]
    a, b = components
    if family == "pointwise":
        op = re.search(r"\b(gcd|lcm)\(", match.expression)
        name = op[1] if op else "mul"
        func = {"mul": lambda x, y: x*y, "gcd": gcd, "lcm": lcm}[name]
        return (name, *identity), [func(x, y) for x, y in zip(a, b)]
    count = min(length, len(a), len(b))
    if "⋆" in match.expression:
        return ("dirichlet", *identity), [
            sum(a[d-1]*b[n//d-1] for d in range(1, n+1) if n % d == 0)
            for n in range(1, count + 1)
        ]
    return ("cauchy", *identity), [sum(a[k]*b[n-k] for k in range(n+1)) for n in range(count)]


STAGES = {
    "transform_refine": "transform", "combination": "linear_pair", "expanded_pair": "linear_pair",
    "triple": "linear_triple",
}
FAMILIES = {"exact", "affine", "transform", "linear_pair", "linear_triple", "pointwise",
            "convolution", "modclass", "quasipolynomial", "formulas"}


def predict(family, match, terms, prefix, length):
    if family == "exact":
        return (match.id,), terms(match.id)[match.offset:]
    if family == "transform":
        start = match.offset
        return (match.id,), inverse_transform(match.transform_desc, terms(match.id)[start:start+length], prefix)
    if family == "quasipolynomial":
        period = match["period"]
        branches = {r["residue"]: r for r in match["constituents"]}
        origin = match["index_origin"]

        def value(n):
            branch = branches[n % period]
            m = (n - branch["first_index"]) // period
            return sum(c * comb(m, j) for j, c in enumerate(branch["coefficients"]))
        return (), [value(n) for n in range(origin, origin+length)]
    if family == "affine":
        ident = (match["id"], match["shift"], Fraction(match["scale"]), Fraction(match["intercept"]))
        seq_id, start, scale, intercept = ident
        return ident, [scale*x + intercept for x in terms(seq_id)[start:start+length]]
    if family == "formulas":
        if match["prediction_start"] != len(prefix) or not match["validation"]["holdout_passed"]:
            return (), []
        return (), prefix + match["predictions"]
    return combo_prediction(family, match, terms, length)


def measure(case, db, terms):
    prefix = case.truth[:case.visible]
    seen = []
    started = perf_counter()

    def on_event(event):
        family = STAGES.get(event.stage, event.stage)
        if family not in FAMILIES or not event.value:
            return
        elapsed = perf_counter() - started
        if event.kind == "match":
            seen.append((elapsed, family, event.value))
        elif event.kind == "stage_end":
            matches = [event.value] if family == "quasipolynomial" else event.value
            seen.extend((elapsed, family, match) for match in matches)

    # Neither the withheld tail nor ground-truth metadata enters this call.
    result = analyze_sequence(prefix, db_path=db, as_dataclass=True, on_event=on_event, **PROFILE)
    elapsed = perf_counter() - started

    def check(family, match):
        identity, prediction = predict(family, match, terms, prefix, len(case.truth))
        outcome = ("unavailable" if len(prediction) < len(case.truth) or prediction[:case.visible] != prefix
                   else "correct" if prediction[:len(case.truth)] == case.truth else "wrong")
        recovered = outcome == "correct" and family == case.family and identity == case.identity
        return outcome, recovered

    channels = {
        "ranked": (result.ranked_explanations or ())[:TOP],
        "exact": [("exact", match) for match in result.exact_matches[:TOP]],
        "affine": [("affine", match) for match in getattr(result, "affine_matches", [])[:TOP]],
        "formulas": [("formulas", match) for match in getattr(result, "formulas", [])[:TOP]],
        "quasipolynomial": [("quasipolynomial", result.quasipolynomial)] if result.quasipolynomial else [],
    }
    scoring = {}
    for channel, hits in channels.items():
        checked = [check(family, match) for family, match in hits]
        scoring[channel] = {
            "recovery_rank": next((i for i, (_, recovered) in enumerate(checked, 1) if recovered), None),
            "correct_rank": next((i for i, (outcome, _) in enumerate(checked, 1) if outcome == "correct"), None),
            "wrong": sum(outcome == "wrong" for outcome, _ in checked),
            "available": sum(outcome != "unavailable" for outcome, _ in checked),
            "returned": len(hits),
        }
    earliest = next(((t, fam) for t, fam, match in seen if check(fam, match)[0] == "correct"), None)
    if earliest is None:
        earliest = next(((elapsed, fam) for hits in channels.values() for fam, match in hits
                         if check(fam, match)[0] == "correct"), None)
    row = {
        "name": case.name, "family": case.family, "identity": case.identity,
        "prefix": prefix, "withheld": case.truth[case.visible:],
        "channels": scoring,
        "first_useful_s": round(earliest[0], 5) if earliest else None,
        "first_useful_family": earliest[1] if earliest else None,
        "wall_s": round(elapsed, 4),
    }
    if next_term := getattr(result, "next_term", None):
        tail = case.truth[case.visible:]
        hypotheses = next_term["hypotheses"]
        first = next((pick for pick in next_term["recommendations"]
                      if case.visible <= pick["index"] < len(case.truth)), None)
        row["native_prediction"] = {
            "hypotheses": len(hypotheses),
            "full_tail_correct": sum(hyp["predictions"][:HOLDOUT] == tail for hyp in hypotheses),
            "recommended_index": first["index"] if first else None,
            "truth_in_recommendation": (any(group["value"] == case.truth[first["index"]]
                                            for group in first["groups"]) if first else None),
        }
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/processed/oeis.db"))
    parser.add_argument("--case", action="append", default=[], help="run only the named case (repeatable)")
    parser.add_argument("--json", type=Path, help="write raw case results to a JSON file")
    parser.add_argument("--transform-quality", choices=("seeded", "catalog"),
                        help="run the paired transform benchmark instead of the general blind benchmark")
    args = parser.parse_args()
    if args.transform_quality:
        from bench_transform_quality import run

        run(args, parser)
        return
    with closing(sqlite3.connect(f"{args.db.resolve().as_uri()}?mode=ro", uri=True)) as db:
        @cache
        def terms(id_):
            row = db.execute("SELECT terms FROM sequences WHERE id = ?", (id_,)).fetchone()
            return list(map(int, row[0].split(","))) if row else []

        sequences = db.execute("SELECT count(*) FROM sequences").fetchone()[0]
        selected = [case for case in cases(terms) if not args.case or case.name in args.case]
        if len(set(args.case)) > len(selected):
            parser.error("unknown --case")
        print(f"DB: {args.db} ({sequences:,} sequences); {len(selected)} cases", flush=True)
        rows = []
        for case in selected:
            row = measure(case, args.db, terms)
            rows.append(row)
            hits = ", ".join(f"{ch}:{stats['correct_rank']}" for ch, stats in row["channels"].items()
                             if stats["correct_rank"]) or "-"
            print(f"{case.name:34} {row['wall_s']:6.2f}s  predict {hits}"
                  f"  first useful {row['first_useful_s']}", flush=True)
    positives = [row for row in rows if row["family"] != "control"]
    controls = [row for row in rows if row["family"] == "control"]
    useful = [row["first_useful_s"] for row in positives if row["first_useful_s"] is not None]
    summary = {
        "positives": len(positives), "controls": len(controls),
        "top_five_recovered": sum(any(c["recovery_rank"] for c in row["channels"].values()) for row in positives),
        "top_five_predicted": sum(any(c["correct_rank"] for c in row["channels"].values()) for row in positives),
        "top_one_predicted": sum(any(c["correct_rank"] == 1 for c in row["channels"].values()) for row in positives),
        "controls_with_wrong_prediction": sum(any(c["wrong"] for c in row["channels"].values()) for row in controls),
        "first_useful_count": len(useful),
        "median_first_useful_s": round(median(useful), 5) if useful else None,
        "channels": {
            channel: {
                key: sum(bool(row["channels"][channel][key]) for row in positives)
                for key in ("recovery_rank", "correct_rank")
            }
            for channel in ("ranked", "exact", "affine", "formulas", "quasipolynomial")
        },
    }
    native = [row["native_prediction"] for row in positives if row.get("native_prediction")]
    if native:
        summary["native"] = {
            "cases_with_correct_tail": sum(row["full_tail_correct"] > 0 for row in native),
            "recommended_terms_checked": sum(row["recommended_index"] is not None for row in native),
            "recommendations_including_truth": sum(row["truth_in_recommendation"] is True for row in native),
        }
    print(json.dumps(summary), flush=True)
    if args.json:
        args.json.write_text(json.dumps({"db": str(args.db), "sequences": sequences, "profile": PROFILE,
                                         "top": TOP, "holdout": HOLDOUT, "summary": summary, "cases": rows},
                                        indent=2, default=str) + "\n")


if __name__ == "__main__":
    main()
