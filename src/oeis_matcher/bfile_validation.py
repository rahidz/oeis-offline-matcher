"""Recheck catalog explanations against additional local b-file terms."""

from __future__ import annotations

import math
import sqlite3
import time
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import closing
from dataclasses import replace
from fractions import Fraction
from itertools import zip_longest
from operator import mul
from pathlib import Path

from .bfiles import LocalBFiles, _read_only
from .combination_search import resolve_component_transforms
from .evidence import exact_evidence
from .models import (
    AnalysisResult,
    CombinationMatch,
    Match,
    SequenceRecord,
)
from .storage import get_sequence_by_id

_Number = int | Fraction


def _json_number(value: _Number) -> int | str:
    if isinstance(value, Fraction) and value.denominator != 1:
        return str(value)
    return int(value)


def _comparison(
    values: Sequence[_Number],
    terms: Sequence[int],
    query_start: int,
    prior: int,
    sources: list[dict],
) -> dict | None:
    if not sources:
        return None
    known = terms[query_start:]
    compared = min(len(values), len(known))
    matched = next((i for i in range(compared) if values[i] != known[i]), compared)
    if matched < prior:
        return None  # Cannot reproduce the reported alignment even on the catalog terms.
    disagreement = None
    if matched < compared:
        disagreement = {
            "query_index": query_start + matched,
            "expected": _json_number(values[matched]),
            "observed": known[matched],
        }
    following = values[len(known):] if matched >= len(known) else ()
    checked = matched + int(disagreement is not None)
    if checked <= prior and not following:
        return None
    return {
        "query_start": query_start,
        "prior_positions": prior,
        "checked_positions": checked,
        "matched_positions": matched,
        "first_disagreement": disagreement,
        "next_terms": [_json_number(value) for value in following],
        "sources": sources,
    }


def _component(
    bfiles: LocalBFiles, record: SequenceRecord, end: int, comparison_start: int,
) -> tuple[list[int], dict | None]:
    if end <= len(record.terms):
        return record.terms[:end], None
    known_offset = record.offset[0] if record.offset else None
    origin = bfiles.origin(record.id, record.terms, known_offset)
    if origin is None:
        return record.terms, None
    read_from = origin + len(record.terms)
    extra = bfiles.read(record.id, start=read_from, count=end - len(record.terms))
    if not extra:
        return record.terms, None
    return [*record.terms, *extra], {
        "id": record.id,
        "start_index": origin + comparison_start,
        "additional_from_index": read_from,
        "path": str(bfiles.path(record.id)),
    }


def validate_direct(
    bfiles: LocalBFiles, match: Match, terms: Sequence[int], *,
    next_terms: int = 5, candidate_terms: Mapping[str, SequenceRecord | None],
) -> dict | None:
    record = candidate_terms.get(match.id)
    if record is None:
        return None
    values, source = _component(bfiles, record, match.offset + len(terms) + next_terms, match.offset)
    prior = min(len(terms), max(0, len(record.terms) - match.offset))
    row = _comparison(values[match.offset:], terms, 0, prior, [source] if source else [])
    return {"family": "direct", "id": match.id, "name": match.name, **row} if row else None


def validate_combination(
    bfiles: LocalBFiles, match: CombinationMatch, terms: Sequence[int], *,
    family: str = "linear_pair", next_terms: int = 5,
    candidate_terms: Mapping[str, SequenceRecord | None],
) -> dict | None:
    """Use the original operators and coefficients without refitting on new terms."""
    width = len(terms) + next_terms
    transforms = match.component_transforms or ("id",) * len(match.ids)
    allowed = {t.name: t.func for t in resolve_component_transforms(("id", "diff", "partial_sum"))}
    if len(transforms) != len(match.ids) or any(t not in allowed for t in transforms):
        return None
    if family == "modclass" and any(shift < 0 for shift in match.shifts):
        return None  # A residue's initial negative catalog positions are unavailable.
    start = max(0, *(-shift for shift in match.shifts)) if family != "modclass" else 0
    components: list[list[int]] = []
    sources = []
    for i, (seq_id, shift, transform) in enumerate(zip(match.ids, match.shifts, transforms, strict=True)):
        record = candidate_terms.get(seq_id)
        if record is None:
            return None
        part_size = (width - i + len(match.ids) - 1) // len(match.ids) if family == "modclass" else width
        part_start = (0 if family == "modclass" else start) + shift
        values, source = _component(
            bfiles, record, part_size + shift + int(transform == "diff"), part_start
        )
        components.append(allowed[transform](values)[part_start:])
        if source is not None:
            sources.append(source)
    if not sources:
        return None

    values: list[_Number] = []
    if family == "modclass":
        for n in range(width):
            index, residue = divmod(n, len(components))
            if index >= len(components[residue]):
                break
            values.append(components[residue][index])
    elif family == "convolution":
        a, b = components
        op = match.operator
        if op is None:  # Older checkpoints have only the display expression.
            body = match.expression.removeprefix("a(n) = ")
            op = "cauchy" if body.endswith(")_n") else "dirichlet" if " ⋆ " in body else None
        if op not in {"cauchy", "dirichlet"}:
            return None
        for i in range(min(len(a), len(b), width)):
            if bfiles.should_stop():
                raise TimeoutError("b-file validation timed out")
            if op == "cauchy":
                values.append(sum(a[k] * b[i - k] for k in range(i + 1)))
            else:
                n = i + 1
                values.append(sum(a[k - 1] * b[n // k - 1] for k in range(1, n + 1) if n % k == 0))
    elif family == "pointwise":
        op = match.operator
        if op is None:
            body = match.expression.removeprefix("a(n) = ")
            op = "gcd" if body.startswith("gcd(") else "lcm" if body.startswith("lcm(") else "mul" if "*" in body else None
        combine = {"gcd": math.gcd, "lcm": math.lcm, "mul": mul}.get(op)
        if combine is None:
            return None
        values.extend(combine(a, b) for a, b in zip(*components))
    elif family in {"linear_pair", "linear_triple"}:
        for aligned in zip(*components):
            values.append(sum(c * x for c, x in zip(match.coeffs, aligned, strict=True)))
    else:
        return None

    row = _comparison(values, terms, start, match.length, sources)
    return {
        "family": family, "ids": list(match.ids), "expression": match.expression,
        "shifts": list(match.shifts), "coeffs": [_json_number(c) for c in match.coeffs], **row,
    } if row else None


def _short_catalog_candidates(
    db_path: Path, terms: list[int], minimum: int, limit: int, should_stop: Callable[[], bool],
) -> list[str]:
    """Use the catalog's indexed prefix keys, keeping only complete shorter prefixes."""
    query = ",".join(map(str, terms))
    prefixes = [",".join(map(str, terms[:width])) for width in range(min(5, minimum), min(5, len(terms)) + 1)]
    placeholders = ",".join("?" for _ in prefixes)
    with closing(_read_only(db_path)) as conn:
        conn.set_progress_handler(lambda: int(should_stop()), 1000)
        try:
            return [
                row[0] for row in conn.execute(f"""
                    SELECT id FROM sequences
                    WHERE prefix5 IN ({placeholders}) AND length >= ? AND length < ?
                        AND substr(?, 1, length(terms) + 1) = terms || ','
                    ORDER BY length DESC, id LIMIT ?
                    """, (*prefixes, minimum, len(terms), query, limit))
            ]
        except sqlite3.OperationalError:
            if not should_stop():
                raise
            raise TimeoutError("catalog prefix lookup timed out") from None


def extend_bfile_candidates(
    result: AnalysisResult, db_path: Path, *,
    bfiles: LocalBFiles | None = None, limit: int = 20, next_terms: int = 5,
    exact_limit: int | None = None, min_match_length: int = 3, exclude_ids: Collection[str] = (),
    deadline_s: float | None = None, time_fn: Callable[[], float] = time.perf_counter,
) -> list[dict]:
    """Validate leading catalog candidates, reconciling their evidence in place."""
    if not result.query or any(term is None for term in result.query) or limit <= 0:
        return []
    terms = [term for term in result.query if term is not None]
    db_path = Path(db_path)
    if bfiles is None:
        raw = db_path.parent.parent / "raw"
        bfiles = LocalBFiles(
            manifest_db=db_path.with_name("bfiles.db"),
            files_roots=(raw / "oeisdata/files", raw / "bfiles"),
        )
    prior_stop = bfiles.should_stop

    def should_stop() -> bool:
        return (deadline_s is not None and time_fn() >= deadline_s) or prior_stop()

    def evidence(row: dict) -> dict:
        out = exact_evidence(len(terms), row["checked_positions"], query_start=row["query_start"])
        if row["family"] == "direct" and row["checked_positions"] > row["prior_positions"]:
            prior = row["prior_positions"]
            out.update(
                fit_terms=prior, holdout_terms=row["checked_positions"] - prior,
                holdout_matched=row["matched_positions"] - prior,
            )
        if row["first_disagreement"] is not None:
            out.update(
                agreement="disagreement", matched_terms=row["matched_positions"],
                first_disagreement=row["first_disagreement"]["query_index"],
            )
        return out

    cache: dict[str, SequenceRecord | None] = {}

    def fetch(seq_id: str) -> None:
        if seq_id not in cache:
            cache[seq_id] = get_sequence_by_id(db_path, seq_id)

    families = {
        "linear_pair": result.combinations,
        "linear_triple": result.triple_combinations,
        "pointwise": result.pointwise_combinations,
        "modclass": result.modclass_combinations,
        "convolution": result.convolution_combinations,
    }
    extensions: list[dict] = []
    exact = result.exact_matches

    def direct_candidates() -> Iterator[tuple[str, int, Match]]:
        for i, match in enumerate(exact[:limit]):
            yield "direct", i, match
        if len(terms) <= min_match_length or (exact_limit is not None and len(exact) >= exact_limit):
            return
        short_ids = [seq_id for seq_id in _short_catalog_candidates(
            db_path, terms, min_match_length, limit + len(exclude_ids), should_stop,
        ) if seq_id not in exclude_ids][:limit]
        bfiles.prefetch_paths(short_ids)
        for seq_id in short_ids:
            fetch(seq_id)
            record = cache[seq_id]
            if record is not None:
                yield "direct", -1, Match(
                    id=seq_id, name=record.name, match_type="prefix", offset=0, length=len(record.terms),
                    keywords=record.keywords, seq_offset=record.offset, formula=record.formula,
                    has_formula=record.has_formula,
                )

    def combo_candidates(family: str, matches: Sequence[CombinationMatch]):
        for i, match in enumerate(matches[:limit]):
            yield family, i, match

    groups = (direct_candidates(), *(combo_candidates(family, matches or ()) for family, matches in families.items()))
    visited = 0
    bfiles.should_stop = should_stop
    try:
        if should_stop():
            return extensions
        bfiles.prefetch_paths([
            *(match.id for match in exact[:limit] if match.id not in exclude_ids),
            *(seq_id for matches in families.values() for match in (matches or ())[:limit]
              if not any(seq_id in exclude_ids for seq_id in match.ids) for seq_id in match.ids),
        ])
        for batch in zip_longest(*groups):
            for candidate in batch:
                if candidate is None:
                    continue
                if should_stop() or visited >= limit:
                    return extensions
                family, i, match = candidate
                if isinstance(match, Match):
                    if match.id in exclude_ids:
                        continue
                    fetch(match.id)
                    row = validate_direct(bfiles, match, terms, next_terms=next_terms, candidate_terms=cache)
                    if row is not None and row["matched_positions"] == len(terms):
                        if i >= 0:
                            exact[i] = replace(match, evidence=evidence(row))
                        elif exact_limit is None or len(exact) < exact_limit:
                            exact.append(replace(
                                match, length=len(terms), score=float(len(terms)), evidence=evidence(row),
                            ))
                else:
                    if any(seq_id in exclude_ids for seq_id in match.ids):
                        continue
                    for seq_id in match.ids:
                        fetch(seq_id)
                    row = validate_combination(
                        bfiles, match, terms, family=family, next_terms=next_terms, candidate_terms=cache,
                    )
                    if row is not None:
                        matches = families[family]
                        if matches is not None:
                            matches[i] = replace(match, evidence=evidence(row))
                if row is not None:
                    extensions.append(row)
                visited += 1
    except TimeoutError:
        pass
    finally:
        bfiles.should_stop = prior_stop
    return extensions
