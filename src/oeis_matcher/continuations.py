"""Compare exact, query-aligned continuations without treating unavailable terms as disagreement."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from fractions import Fraction
from functools import cache
from itertools import chain, takewhile
from math import comb, isfinite
from pathlib import Path
from typing import TYPE_CHECKING

from .combination_search import resolve_component_transforms
from .models import CombinationMatch, Match
from .storage import get_sequence_by_id
from .transform_continuation import prepare_transform_continuation

if TYPE_CHECKING:
    from .bfiles import LocalBFiles

MAX_HORIZON = 64


def recommend_continuations(
    terms: Sequence[int | None],
    db_path: Path,
    *,
    exact_matches: Sequence[Match] = (),
    transform_matches: Sequence[Match] = (),
    combinations: Sequence[CombinationMatch] = (),
    formulas: Sequence[dict] = (),
    quasipolynomial: dict | None = None,
    affine_matches: Sequence[dict] = (),
    bfile_matches: Sequence[dict] = (),
    extensions: Sequence[dict] = (),
    horizon: int = 5,
    index_origin: int = 0,
    costs: Mapping[int, float] | None = None,
    max_cost: float | None = None,
    should_stop: Callable[[], bool] | None = None,
    bfiles: LocalBFiles | None = None,
) -> dict:
    """Recommend a term that splits the surviving explanations.

    By default rank the earliest split first. With costs or a maximum affordable
    cost, rank by separated known pairs, then lower cost, then earlier index.
    Costs are keyed by absolute query index, with an unspecified cost of one.
    Combinations are the linear pair and triple families only.
    """
    if not 1 <= horizon <= MAX_HORIZON:
        raise ValueError(f"continuation horizon must be between 1 and {MAX_HORIZON}")
    if max_cost is not None and (not isfinite(max_cost) or max_cost < 0):
        raise ValueError("maximum continuation cost must be finite and nonnegative")
    costs = costs or {}
    if any(not isfinite(cost) or cost < 0 for cost in costs.values()):
        raise ValueError("continuation costs must be finite and nonnegative")

    first_index = index_origin + len(terms)
    hypotheses: list[dict] = []
    recommendations: list[dict] = []
    result = {
        "status": "insufficient_predictions",
        "index_origin": index_origin,
        "first_index": first_index,
        "horizon": horizon,
        "hypotheses": hypotheses,
        "recommendations": recommendations,
    }
    if any(term is None for term in terms):
        return {**result, "status": "wildcard_query"}
    if not terms:
        return result

    query = [term for term in terms if term is not None]
    size = len(query)
    candidates: dict[str, dict] = {}
    catalog_origins: dict[str, int] = {}
    read_timed_out = False

    def stopped() -> bool:
        return read_timed_out or (should_stop is not None and should_stop())

    def add(key: str, family: str, label: str, predictions: Sequence[int | str], source: str, **details) -> None:
        predictions = list(takewhile(lambda value: isinstance(value, int), predictions[:horizon]))
        previous = candidates.get(key)
        if previous:
            existing = previous["predictions"]
            overlap = min(len(predictions), len(existing))
            if existing[:overlap] == predictions[:overlap]:
                if len(existing) >= len(predictions):
                    return
            else:
                # The same alignment can have different tails in different snapshots.
                key = f"{key}:{source}"
                label = f"{label} ({source})"
        candidates[key] = {
            "key": key, "family": family, "label": label, "predictions": predictions, "source": source, **details,
        }

    @cache
    def record(seq_id: str):
        return get_sequence_by_id(db_path, seq_id)

    @cache
    def raw_terms(seq_id: str, count: int) -> tuple[list[int], str]:
        nonlocal read_timed_out
        rec = record(seq_id)
        if rec is None:
            return [], "catalog"
        partial = rec.terms[:count]
        if len(partial) == count or not partial or bfiles is None or stopped():
            return partial, "catalog"
        try:
            origin = bfiles.origin(seq_id, rec.terms, rec.offset[0] if rec.offset else None)
            if origin is None or stopped():
                return partial, "catalog"
            catalog_origins[seq_id] = origin
            extra = bfiles.read(seq_id, start=origin + len(partial), count=count - len(partial))
        except TimeoutError:
            read_timed_out = True
            return partial, "catalog"
        return (partial + extra, "catalog+bfile") if extra else (partial, "catalog")

    def direct_key(seq_id: str, offset: int, origin: int | None) -> str:
        return f"direct:{seq_id}@{origin + offset}" if origin is not None else f"direct:{seq_id}+{offset}"

    for match in exact_matches:
        if stopped():
            break
        if match.length != size or match.offset < 0 or match.match_type not in {"prefix", "subsequence"}:
            continue
        start = match.offset
        values, source = raw_terms(match.id, start + size + horizon)
        if values[start : start + size] != query:
            continue
        origin = match.seq_offset[0] if match.seq_offset else catalog_origins.get(match.id)
        key = direct_key(match.id, start, origin)
        label = match.id if not start else f"{match.id} (stored offset {start})"
        add(key, "direct", label, values[start + size :], source, oeis_id=match.id)

    for extension in extensions:
        if stopped():
            break
        if (extension["query_start"] != 0 or extension["matched_positions"] != size
                or extension["checked_positions"] != size or extension["first_disagreement"] is not None):
            continue
        family = extension["family"]
        if family == "direct":
            seq_id = extension["id"]
            start = extension["sources"][0]["start_index"]
            add(direct_key(seq_id, start, 0), family, f"{seq_id} (index {start})",
                extension["next_terms"], "catalog+bfile", oeis_id=seq_id)
        elif family in {"linear_pair", "linear_triple"}:
            label = extension["expression"]
            add(f"linear:{label}", "linear", label, extension["next_terms"], "catalog+bfile")

    if bfiles is not None:
        for match in bfile_matches:
            if stopped():
                break
            if match["length"] != size:
                continue
            seq_id, start = match["id"], match["start_index"]
            try:
                values = bfiles.read(seq_id, start=start, count=size + horizon) or []
            except TimeoutError:
                read_timed_out = True
                break
            if values[:size] == query:
                add(direct_key(seq_id, start, 0), "direct", f"{seq_id} (index {start})",
                    values[size:], "bfile", oeis_id=seq_id)

    @cache
    def component(seq_id: str, transform: str, count: int) -> tuple[list[int], str]:
        values, source = raw_terms(seq_id, count + (transform == "diff"))
        return resolve_component_transforms((transform,))[0].func(values), source

    def verify_and_predict(
        components: Sequence[tuple[Fraction, list[int]]], intercept: Fraction = Fraction(0)
    ) -> list[int] | None:
        if not components or (available := min(len(values) for _, values in components)) < size:
            return None
        predicted = []
        for i in range(min(available, size + horizon)):
            if i % 256 == 0 and stopped():
                return None
            value = sum((coefficient * values[i] for coefficient, values in components), intercept)
            if i < size:
                if value != query[i]:
                    return None
            elif value.denominator != 1:
                break
            else:
                predicted.append(value.numerator)
        return predicted

    for match in combinations:
        if stopped():
            break
        if match.length > size or any(shift < 0 for shift in match.shifts):
            continue
        transforms = match.component_transforms or ("id",) * len(match.ids)
        if any(t not in {"id", "diff", "partial_sum"} for t in transforms):
            continue
        components = []
        used_bfile = False
        for seq_id, coeff, shift, transform in zip(match.ids, match.coeffs, match.shifts, transforms, strict=True):
            if coeff:
                values, source = component(seq_id, transform, shift + size + horizon)
                components.append((Fraction(coeff), values[shift:]))
                used_bfile |= source == "catalog+bfile"
        if (predicted := verify_and_predict(components)) is not None:
            add(f"linear:{match.expression}", "linear", match.expression, predicted,
                "catalog+bfile" if used_bfile else "catalog")

    for match in affine_matches:
        if stopped():
            break
        if match["length"] != size:
            continue
        seq_id, start = match["id"], match["shift"]
        values, source = raw_terms(seq_id, start + size + horizon)
        scale, intercept = Fraction(match["scale"]), Fraction(match["intercept"])
        if (predicted := verify_and_predict([(scale, values[start:])], intercept)) is not None:
            add(f"affine:{seq_id}+{start}:{scale}:{intercept}", "affine", match["expression"], predicted,
                source, oeis_id=seq_id)

    for formula in formulas:
        if stopped():
            break
        if formula["prediction_start"] != first_index or not formula["validation"]["holdout_passed"]:
            continue
        family, label = formula["family"], formula["formula"]
        add(f"formula:{family}:{label}", family, label, formula["predictions"], "formula",
            start_index=formula["start_index"])

    if quasipolynomial and quasipolynomial["index_origin"] == index_origin and not stopped():
        period = quasipolynomial["period"]
        branches = {branch["residue"]: branch for branch in quasipolynomial["constituents"]}
        predicted = []
        for index in range(first_index, first_index + horizon):
            branch = branches[index % period]
            m = (index - branch["first_index"]) // period
            predicted.append(sum(c * comb(m, k) for k, c in enumerate(branch["coefficients"])))
        label = quasipolynomial["formula"]
        add(f"formula:quasipolynomial:{label}", "quasipolynomial", label, predicted, "formula",
            start_index=index_origin)

    alternatives = (route for match in transform_matches for route in match.alternatives)
    for match in chain(transform_matches, alternatives):
        if stopped():
            break
        plan = prepare_transform_continuation(match, query, size + horizon, should_stop=stopped)
        if plan is None:
            continue
        values, source = raw_terms(match.id, plan.end)
        if (prediction := plan.reconstruct(values, stopped)):
            label = match.symbolic or f"{match.id} (stored offset {match.offset}; {match.transform_desc})"
            add(f"transform:{match.id}+{match.offset}:{match.transform_desc}", "transform", label,
                prediction[size:], source, oeis_id=match.id, offset=match.offset,
                transform_desc=match.transform_desc)

    hypotheses.extend({"id": i, **row} for i, row in enumerate(candidates.values(), 1))
    comparable = unaffordable_split = False
    for offset in range(horizon):
        if stopped():
            result["time_capped"] = True
            break
        by_value: dict[int, list[int]] = {}
        unavailable = []
        for candidate in hypotheses:
            predicted = candidate["predictions"]
            if offset < len(predicted):
                by_value.setdefault(predicted[offset], []).append(candidate["id"])
            else:
                unavailable.append(candidate["id"])
        known = len(hypotheses) - len(unavailable)
        comparable |= known >= 2
        if len(by_value) < 2:
            continue
        index = first_index + offset
        cost = costs.get(index, 1)
        if max_cost is not None and cost > max_cost:
            unaffordable_split = True
            continue
        pairs = (known ** 2 - sum(len(group) ** 2 for group in by_value.values())) // 2
        recommendations.append({
            "index": index,
            "cost": cost,
            "separated_pairs": pairs,
            "groups": [{"value": value, "hypotheses": by_value[value]} for value in sorted(by_value)],
            "unavailable": unavailable,
        })

    if recommendations:
        if costs or max_cost is not None:
            recommendations.sort(key=lambda row: (-row["separated_pairs"], row["cost"], row["index"]))
        result["status"] = "distinguishing_term"
    elif result.get("time_capped"):
        result["status"] = "time_budget_exhausted"
    elif unaffordable_split:
        result["status"] = "none_affordable"
    elif comparable:
        result["status"] = "agreement"
    return result
