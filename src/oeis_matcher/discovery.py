from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise
from math import comb
from pathlib import Path
import time
from typing import Callable

from .decimal_terms import format_decimal
from .matcher import match_exact_db
from .models import SequenceQuery
from .recurrences import constant_recurrence


@dataclass(frozen=True)
class DiscoveryResult:
    ids: list[str]
    provenance: dict[str, list[str]]
    diagnostics: dict[str, object]


def _generate_from_recurrence(
    coeffs: list[int], init_terms: list[int], n_terms: int, check: Callable[[], None],
) -> list[int] | None:
    order = len(coeffs) - 1
    out = list(init_terms)
    while len(out) < n_terms:
        check()
        rhs = -sum(coeffs[k] * out[len(out) - order + k] for k in range(order))
        term, remainder = divmod(rhs, coeffs[-1])
        if remainder or abs(term).bit_length() > 8192:
            return None
        out.append(term)
    return out


def _polynomial_probe(terms: list[int], n_terms: int, check: Callable[[], None]) -> list[int] | None:
    # A degree-d polynomial has constant d-th differences. Require at least
    # two entries in that row, so one term checks the interpolation.
    differences = terms
    coefficients: list[int] = []
    for _ in range(7):
        check()
        if len(differences) < 2:
            return None
        coefficients.append(differences[0])
        next_differences = []
        for i, (a, b) in enumerate(pairwise(differences)):
            if i % 256 == 0:
                check()
            next_differences.append(b - a)
        if not any(next_differences):
            if not any(coefficients):
                return None
            out = terms[:]
            for n in range(len(terms), n_terms):
                out.append(sum(c * comb(n, k) for k, c in enumerate(coefficients)))
            return out
        differences = next_differences
    return None


class _Cancelled(Exception):
    pass


def discover_candidate_ids(
    query_terms: list[int],
    db_path: Path,
    *,
    limit: int = 20,
    max_time_s: float | None = None,
    tools: tuple[str, ...] = ("sympy",),
    deadline_s: float | None = None,
    time_fn: Callable[[], float] = time.perf_counter,
) -> DiscoveryResult:
    """Probe exact recurrence and polynomial continuations against the catalog.

    The legacy `sympy` tool name and provenance are preserved as aliases for
    native, dependency-free guessing.
    """
    diagnostics: dict[str, object] = {"enabled": True, "tools": list(tools)}
    if len(query_terms) < 5:
        return DiscoveryResult([], {}, {**diagnostics, "reason": "query_too_short"})
    if not {"sympy", "native"}.intersection(t.strip().lower() for t in tools):
        return DiscoveryResult([], {}, {**diagnostics, "reason": "sympy_disabled"})
    limit = max(0, int(limit))
    if not limit:
        return DiscoveryResult([], {}, {**diagnostics, "hit_count": 0})
    if max_time_s is not None:
        cap = time_fn() + max(0.0, float(max_time_s))
        deadline_s = min(cap, deadline_s) if deadline_s is not None else cap

    def time_up() -> bool:
        return deadline_s is not None and time_fn() >= deadline_s

    def check() -> None:
        if time_up():
            raise _Cancelled

    provenance: dict[str, list[str]] = {}
    probes = formula_count = 0
    recurrence = None

    def probe(terms: list[int] | None, count: int, reason: str) -> None:
        nonlocal probes
        check()
        if terms is None:
            return
        probes += 1
        query = SequenceQuery(terms=terms, min_match_length=5, allow_subsequence=False)
        for match in match_exact_db(query, db_path, limit=count, deadline_s=deadline_s, time_fn=time_fn):
            reasons = provenance.setdefault(match.id, [])
            if reason not in reasons:
                reasons.append(reason)

    try:
        check()
        q = []
        for term in query_terms:
            check()
            if abs(term).bit_length() > 8192:
                return DiscoveryResult([], {}, {**diagnostics, "reason": "terms_too_large"})
            q.append(term)
        n_terms = max(12, len(q))
        if coeffs := constant_recurrence(q, check):
            order = len(coeffs) - 1
            recurrence = " + ".join(f"({format_decimal(c)})*a(n + {k})" for k, c in enumerate(coeffs) if c)
            probe(_generate_from_recurrence(coeffs, q, n_terms, check), max(3, limit // 3), "sympy:recurrence_main")
            for basis_i in range(order):
                check()
                init = [0] * order
                init[basis_i] = 1
                probe(
                    _generate_from_recurrence(coeffs, init, n_terms, check),
                    max(2, limit // 4),
                    f"sympy:recurrence_basis_{basis_i}",
                )

        if polynomial := _polynomial_probe(q, n_terms, check):
            formula_count = 1
            probe(polynomial, max(2, limit // 4), "sympy:closed_form")
    except _Cancelled:
        pass

    ids = list(provenance)[:limit]
    diagnostics.update(
        probes=probes, formula_guesses=formula_count, recurrence=recurrence, hit_count=len(ids),
        time_capped=time_up(),
    )
    return DiscoveryResult(ids, {sid: provenance[sid] for sid in ids}, diagnostics)
