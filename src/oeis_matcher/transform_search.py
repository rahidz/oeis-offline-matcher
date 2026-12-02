from __future__ import annotations

import math
import sqlite3
from dataclasses import replace
from functools import lru_cache
from itertools import product
from pathlib import Path
from typing import Callable, Iterable, List, Sequence

from .evidence import evidence_score, exact_evidence
from .matcher import DBExactMatcher, candidate_sequences, match_exact
from .models import Match, SequenceQuery, SequenceRecord, TransformQuality, TransformStep
from .search_cursor import SearchCursor
from .similarity import variance
from .storage import invariant_stats
from .transforms import (
    Transform,
    _factorization_stop,
    _FactorizationSkipped,
    _TransformDeadlineReached,
    default_transforms,
    describe_chain,
)

_MOMENT_TRANSFORMS = {"hankel", "s_fraction", "j_fraction_alpha", "j_fraction_beta"}
_NOISY_OPS = {"popcount", "xor_index", "rle_len", "rle_dec"}
_NOISY_PREFIXES = ("digitsum", "decimate", "mod(", "concat(", "log", "exp")


def _popularity_bonus(keywords: list[str] | None, weights: dict[str, float] | None) -> float:
    if not keywords or not weights:
        return 0.0
    return sum(weights.get(k, 0.0) for k in keywords)

def _is_simple_arith_prog(seq: list[int]) -> tuple[bool, int | None]:
    """
    Returns (is_arith, step). Treats length<2 as not arithmetic.
    """
    if len(seq) < 2:
        return False, None
    step = seq[1] - seq[0]
    for a, b in zip(seq, seq[1:]):
        if b - a != step:
            return False, None
    return True, step


def _sequence_iter_for_terms(
    db_path: Path,
    terms: List[int],
    allow_subsequence: bool,
    *,
    variance_band: float | None = None,
    growth_band: float | None = None,
) -> Iterable[SequenceRecord]:
    dummy_query = SequenceQuery(terms=terms, min_match_length=3, allow_subsequence=allow_subsequence)
    return candidate_sequences(db_path, dummy_query, loosen_nonzero=True, variance_band=variance_band, growth_band=growth_band)


def _allows_low_diversity(chain: Sequence[Transform]) -> bool:
    """Avoid soft penalties for operators that naturally reduce variation."""
    for t in chain:
        name = t.name
        if name.startswith("diff"):
            return True
        if name == "partial_sum":
            return True
        if name in {"ratio_int", "rle_len"}:
            return True
        if name.startswith("movsum("):
            return True
        if name == "gcd_norm":
            return True
        if name in _MOMENT_TRANSFORMS:
            # Moment sequences with substantial growth can have constant
            # determinants or continued-fraction coefficients.
            return True
        if name in {
            "inv_binomial",
            "inv_euler_ogf",
            "inv_stirling1",
            "inv_stirling2",
            "ogf_inv",
            "series_reversion",
        }:
            # Inverse transforms can legitimately reduce variance/diversity
            # when undoing a previously expansive map.
            return True
    return False


def _render_symbolic_chain(chain: Sequence[Transform], *, latex: bool = False) -> str:
    """
    Render a transform chain applied to a(n) into a compact symbolic string.
    Uses a simple heuristic mapping for common transforms; falls back to name(expr).
    """
    expr = "a_n" if latex else "a(n)"

    def paren(s: str) -> str:
        if latex:
            return f"\\left({s}\\right)"
        return f"({s})"

    for t in chain:
        name = t.name
        if name == "diff":
            expr = f"\\Delta {expr}" if latex else f"Δ {expr}"
        elif name.startswith("diff^"):
            k = name.split("^", 1)[1]
            expr = (f"\\Delta^{{{k}}} {expr}") if latex else f"Δ^{k} {expr}"
        elif name == "partial_sum":
            expr = f"\\Sigma {expr}" if latex else f"Σ {expr}"
        elif name.startswith("shift("):
            k = int(name[name.index("(") + 1 : -1])
            sign = f"{k:+d}"
            if latex:
                if expr.startswith("a_"):
                    expr = f"a_{{n{sign}}}"
                else:
                    expr = f"{expr}\\big|_{{n\\to n{sign}}}"
            else:
                if expr.startswith("a("):
                    expr = f"a(n{sign})"
                else:
                    expr = f"{expr}[n{sign}]"
        elif name.startswith("scale("):
            k = name[name.index("(") + 1 : -1]
            expr = f"{k}\\,{expr}" if latex else f"{k}*{expr}"
        elif name == "alt_sign":
            expr = f"(-1)^n\\,{expr}" if latex else f"(-1)^n*{expr}"
        elif name.startswith("affine("):
            vals = name[name.index("(") + 1 : -1]
            k, b = vals.split(",")
            mult = f"{k}\\," if latex else f"{k}*"
            expr = f"{mult}{paren(expr)} + {b}"
        elif name == "abs":
            expr = f"\\left|{expr}\\right|" if latex else f"|{expr}|"
        elif name == "gcd_norm":
            expr = f"{expr}/\\gcd" if latex else f"{expr}/gcd"
        elif name == "ratio_int":
            expr = f"\\Delta\\log {expr}" if latex else f"ratio({expr})"
        elif name == "euler_ogf":
            expr = f"\\mathcal{{E}}\\,{expr}" if latex else f"EulerOGF({expr})"
        elif name == "inv_euler_ogf":
            expr = f"\\mathcal{{E}}^{{-1}}\\,{expr}" if latex else f"InvEulerOGF({expr})"
        elif name == "stirling1":
            expr = f"\\mathbf{{S}}_1\\,{expr}" if latex else f"Stirling1({expr})"
        elif name == "stirling2":
            expr = f"\\mathbf{{S}}_2\\,{expr}" if latex else f"Stirling2({expr})"
        elif name == "inv_stirling1":
            expr = f"\\mathbf{{S}}_1^{{-1}}\\,{expr}" if latex else f"InvStirling1({expr})"
        elif name == "inv_stirling2":
            expr = f"\\mathbf{{S}}_2^{{-1}}\\,{expr}" if latex else f"InvStirling2({expr})"
        elif name == "ogf_inv":
            expr = f"\\mathrm{{OGFInv}}\\,{expr}" if latex else f"OGFInv({expr})"
        elif name == "series_reversion":
            expr = f"\\mathrm{{Rev}}\\,{expr}" if latex else f"Rev({expr})"
        elif name.startswith("movsum("):
            expr = (f"\\mathrm{{movsum}}({name[name.index('(')+1:-1]},{expr})") if latex else f"movsum({expr})"
        else:
            if latex:
                label = name.replace("_", r"\_")
                expr = f"\\mathrm{{{label}}}({expr})"
            else:
                expr = f"{name}({expr})"
    return expr


def _describe_steps(
    chain: Sequence[Transform], states: list[list[int]]
) -> tuple[list[TransformStep], TransformQuality]:
    steps: list[TransformStep] = []
    generic_reason = None
    distinct = len(set(states[0]))
    for transform, before, after in zip(chain, states, states[1:]):
        name = transform.name
        output_distinct = len(set(after))
        step: TransformStep = {
            "name": name,
            "description": describe_chain([transform])[0],
            "input_length": len(before),
            "output_length": len(after),
            "input_distinct": distinct,
            "output_distinct": output_distinct,
            "output_preview": [v if v.bit_length() <= 512 else f"<{v.bit_length()}-bit integer>" for v in after[:8]],
        }
        collapse = None
        if name == "rle_len":
            step["reason"] = "Keeps run lengths and discards the numerical values."
            if len(after) == len(before):
                collapse = (
                    "Every input to the run-length step of this length with unequal neighbors "
                    "produces the same all-ones vector."
                )
        elif name in {"diff", "ratio_int"} or (name.startswith("diff^") and name[5:].isdigit()):
            order = int(name[5:]) if name.startswith("diff^") else 1
            seeds = "the first input term" if order == 1 else f"the first {order} input terms"
            step["reason"] = f"The input can be reconstructed from this output and {seeds}."
        elif name == "euler_ogf":
            step["reason"] = "The coefficient vector determines the exponents; the first input term is unused."
        elif name.startswith("mod("):
            step["reason"] = "Keeps residues, not the original values."
            if distinct > 1 and output_distinct == 1:
                collapse = "All values entering the modulo step have the same residue."
        elif name == "popcount":
            step["reason"] = "Keeps the number of set bits, not their positions."
            if distinct > 1 and output_distinct == 1:
                collapse = "All values entering popcount have the same bit count."
        elif name == "abs":
            step["reason"] = "Keeps magnitudes, not signs."
        elif name.startswith(("scale(", "affine(")) and name[name.index("(") + 1:-1].split(",", 1)[0] == "0":
            collapse = "Multiplication by zero makes this step's output independent of the input values."
        elif name == "cumprod" and after.count(0) * 4 >= len(after) * 3:
            collapse = "After the first zero, cumulative products stay zero regardless of later terms."
        if collapse:
            step["reason"] = collapse
            generic_reason = generic_reason or collapse
        steps.append(step)
        distinct = output_distinct
    quality: TransformQuality = {"kind": "generic", "reason": generic_reason} if generic_reason else {"kind": "informative"}
    return steps, quality


def is_generic_transform(match: Match) -> bool:
    return (match.transform_quality or {}).get("kind") == "generic"


def _route_key(match: Match) -> tuple:
    desc = match.transform_desc or ""
    return (
        is_generic_transform(match),
        -evidence_score(match.score, match.evidence),
        desc.count("∘"),
        0 if match.match_type == "prefix" else 1,
        match.offset,
        match.id,
        desc,
    )


def _with_route(primary: Match, route: Match, keep: int | None) -> Match:
    routes = sorted(
        [replace(primary, alternatives=(), omitted_alternatives=0), *primary.alternatives, route],
        key=_route_key,
    )
    omitted = primary.omitted_alternatives
    if keep is not None:
        omitted += max(0, len(routes) - keep)
        routes = routes[:keep]
    return replace(routes[0], alternatives=tuple(routes[1:]), omitted_alternatives=omitted)


def search_transform_matches(
    query: SequenceQuery,
    db_path: Path,
    *,
    max_depth: int = 2,
    transforms: Sequence[Transform] | None = None,
    limit: int | None = 20,
    snippet_len: int | None = None,
    full_scan: bool = False,
    max_time_s: float | None = None,
    time_fn=None,
    min_score: float | None = None,
    max_complexity: float | None = None,
    variance_band: float | None = None,
    growth_band: float | None = None,
    allow_binomial: bool = False,
    allow_euler: bool = False,
    popularity_weights: dict[str, float] | None = None,
    allow_constant_outputs: bool = False,
    exclude_ids: Iterable[str] | None = None,
    on_match: Callable[[Match], None] | None = None,
    cursor: SearchCursor | None = None,
) -> List[Match]:
    """
    Apply transform chains to the query and run exact matcher on each transformed query.
    Return at most `limit` substantive target groups and `limit` generic groups.
    Each group includes alternate paths; `limit=None` also removes the route cap.
    `allow_constant_outputs` is retained for callers from before the grouping.
    """
    if limit == 0 or any(t is None for t in query.terms):
        return []
    cursor = cursor or SearchCursor()
    excluded_ids = {str(seq_id).upper() for seq_id in exclude_ids or ()}
    match_limit = limit + len(excluded_ids) if limit is not None and limit > 0 else limit
    transforms = list(transforms or default_transforms(allow_binomial=allow_binomial, allow_euler=allow_euler))
    # Avoid recomputing the first transform in every depth-2 chain by caching
    # single-step outputs and then applying the second transform to the cached
    # intermediate.
    #
    # This matters most in `--preset deep/max` where the transform vocabulary
    # is large but `max_depth` is typically 2.
    def _allow_pair(t1: Transform, t2: Transform) -> bool:
        n1, n2 = t1.name, t2.name
        # These pairs restore the input (or the same normalized values).
        return not (n1 == n2 and n1 in {"abs", "reverse", "gcd_norm", "alt_sign"})

    def _chains(near: bool):
        resume_level = cursor.resume[0] if cursor.resume else 0
        # Try every transform against the inexpensive near-start indexes before
        # scanning a catalog-wide candidate set for any one transform.
        for base in (0, max_depth) if near else (0,):
            for depth in range(max(1, resume_level - base + 1), max_depth + 1):
                level = base + depth - 1
                indexed_only = near and base == 0
                if depth == 1:
                    for first, t1 in cursor.seek(transforms, (level,)):
                        yield (level, first), [t1], indexed_only
                elif depth == 2:
                    for first, t1 in cursor.seek(transforms, (level,)):
                        for second, t2 in cursor.seek(transforms, (level, first)):
                            yield (level, first, second), [t1, t2], indexed_only
                else:
                    for index, chain in cursor.seek(product(transforms, repeat=depth), (level,)):
                        yield (level, index), list(chain), indexed_only

    if snippet_len is None:
        snippet_len = len(query.terms) if query.terms else None

    best_by_key = {(match.id, match.match_type): match for match in cursor.matches}
    cursor.get_matches = best_by_key.values
    seen = cursor.seen
    q_terms = [value for value in query.terms if value is not None]
    q_distinct = len(set(q_terms))
    q_var = variance(q_terms)
    q_len = len(q_terms)
    # Keep JSON and checkpoint size bounded even when thousands of equivalent
    # parameterizations hit the same target; the uncapped API can retain all.
    route_limit = 9 if limit is not None and limit > 0 else None
    useful_groups = sum(not is_generic_transform(hit) for hit in best_by_key.values())

    if time_fn is None:
        import time

        time_fn = time.perf_counter
    t_start = time_fn()
    deadline = None if max_time_s is None else t_start + max(0.0, float(max_time_s))
    inv_stats = invariant_stats(Path(db_path))

    db_conn = sqlite3.connect(str(Path(db_path)))
    level1: dict[int, list[int]] = {}

    def finish():
        return _trim_transform_results(list(best_by_key.values()), limit)

    factorization_stop = lambda: deadline is not None and time_fn() >= deadline
    try:
        db_matcher = DBExactMatcher(db_conn)
        near = query.allow_subsequence and db_matcher.has_shifted_prefixes

        @lru_cache(maxsize=256)
        def lookup(terms: tuple[int, ...], indexed_only: bool) -> list[Match]:
            transformed_terms = list(terms)
            t_query = SequenceQuery(transformed_terms, query.min_match_length, query.allow_subsequence)
            kwargs = dict(limit=match_limit, snippet_len=snippet_len, deadline_s=deadline, time_fn=time_fn)
            if indexed_only or not query.allow_subsequence:
                return db_matcher.match(t_query, indexed_only=indexed_only, **kwargs)
            seq_iter = _sequence_iter_for_terms(
                db_path, transformed_terms, query.allow_subsequence,
                variance_band=variance_band, growth_band=growth_band,
            )
            try:
                return match_exact(t_query, seq_iter, **kwargs)
            finally:
                seq_iter.close()

        for position, chain, indexed_only in _chains(near):
            if near and not indexed_only and not full_scan and limit is not None and useful_groups >= limit:
                break
            if cursor.step(position, deadline, time_fn):
                return finish()
            if any(not _allow_pair(t1, t2) for t1, t2 in zip(chain, chain[1:])):
                continue
            comp = _chain_complexity(chain)
            if max_complexity is not None and comp > max_complexity:
                continue
            token = _factorization_stop.set(factorization_stop)
            try:
                states = [q_terms]
                for j, transform in enumerate(chain):
                    if not states[-1]:
                        break
                    if j == 0 and len(chain) <= 2:
                        index = position[1]
                        if index not in level1:
                            level1[index] = transform.apply(q_terms)
                        states.append(level1[index])
                    else:
                        states.append(transform.apply(states[-1]))
            except _FactorizationSkipped:
                cursor.work += 1
                continue
            except _TransformDeadlineReached:
                cursor.paused = True
                return finish()
            finally:
                _factorization_stop.reset(token)
            transformed_terms = states[-1]
            if len(transformed_terms) < query.min_match_length:
                continue
            matches = lookup(tuple(transformed_terms), indexed_only)
            if factorization_stop():
                # A lookup cut short by the deadline is retried on resume.
                cursor.paused = True
                return finish()
            if not matches:
                continue

            desc = " ∘ ".join(t.name for t in chain)
            t_distinct = len(set(transformed_terms))
            t_var = variance(transformed_terms)
            t_is_arith, t_arith_step = _is_simple_arith_prog(transformed_terms)
            rarity = _invariant_rarity_bonus(transformed_terms, inv_stats)
            allow_low_diversity = _allows_low_diversity(chain)
            chain_noisy = any(t.name in _NOISY_OPS or t.name.startswith(_NOISY_PREFIXES) for t in chain)
            steps, quality = _describe_steps(chain, states)
            human, latex = describe_chain(chain)
            sym = _render_symbolic_chain(chain)
            sym_latex = _render_symbolic_chain(chain, latex=True)
            for m in matches:
                if m.id in excluded_ids:
                    continue
                key = ("match", m.id, desc, m.match_type, m.offset, m.length)
                if key in seen:
                    continue
                seen.add(key)
                pop_bonus = _popularity_bonus(m.keywords, popularity_weights) if popularity_weights else 0.0
                score = _score_match(
                    m,
                    chain,
                    precomputed_comp=comp,
                    q_distinct=q_distinct,
                    t_distinct=t_distinct,
                    q_var=q_var,
                    t_var=t_var,
                    q_len=q_len,
                    pop_bonus=pop_bonus,
                    rarity_bonus=rarity,
                    allow_low_diversity=allow_low_diversity,
                    chain_noisy=chain_noisy,
                    t_is_arith=t_is_arith,
                    t_arith_step=t_arith_step,
                )
                if min_score is not None and score < min_score:
                    continue
                offset_str = "" if m.offset == 0 else f"+{m.offset}" if m.offset > 0 else f"{m.offset}"
                lhs = f"{m.id}(n{offset_str})"
                lhs_latex = f"\\mathrm{{{m.id}}}(n{offset_str})"
                symbolic = f"{lhs} = {sym}"
                symbolic_latex = f"{lhs_latex} = {sym_latex}"
                t_snip = transformed_terms[:snippet_len] if snippet_len else None
                with_desc = replace(
                    m,
                    transform_desc=desc,
                    score=score,
                    explanation=human,
                    latex=latex,
                    symbolic=symbolic,
                    symbolic_latex=symbolic_latex,
                    transformed_terms=t_snip,
                    evidence=exact_evidence(q_len, m.length, query_start=None, comparison_space="transformed_query"),
                    transform_steps=steps,
                    transform_quality=quality,
                )
                best_key = (m.id, m.match_type)
                prev = best_by_key.get(best_key)
                current = with_desc if prev is None else _with_route(prev, with_desc, route_limit)
                best_by_key[best_key] = current
                if not is_generic_transform(current) and (prev is None or is_generic_transform(prev)):
                    useful_groups += 1
                if on_match is not None and (prev is None or _route_key(current) < _route_key(prev)):
                    on_match(current)

            # The indexed passes are inexpensive and get to compare all routes.
            # Preserve the fast-mode ceiling on the heuristic wide scan.
            if query.allow_subsequence and not near and not full_scan and limit is not None and useful_groups >= limit:
                if len(chain) > 1 or position[1] == len(transforms) - 1:
                    break

        return finish()
    finally:
        db_conn.close()


def _trim_transform_results(results: List[Match], limit: int | None) -> List[Match]:
    results = sorted(results, key=_route_key)
    if limit is None or limit <= 0:
        return results
    family_cap = max(2, math.ceil(limit / 8))

    def select(generic: bool) -> list[Match]:
        chosen, overflow = [], []
        counts: dict[tuple[str, ...], int] = {}
        for match in results:
            if is_generic_transform(match) != generic:
                continue
            family = tuple(part.strip().partition("(")[0] for part in (match.transform_desc or "").split("∘"))
            count = counts.get(family, 0)
            if count < family_cap:
                chosen.append(match)
                counts[family] = count + 1
                if len(chosen) == limit:
                    return chosen
            else:
                overflow.append(match)
        return (chosen + overflow)[:limit]

    return select(False) + select(True)


def _score_match(
    m: Match,
    chain: Sequence[Transform],
    *,
    precomputed_comp: float | None = None,
    q_distinct: int | None = None,
    t_distinct: int | None = None,
    q_var: float | None = None,
    t_var: float | None = None,
    q_len: int | None = None,
    pop_bonus: float = 0.0,
    rarity_bonus: float = 0.0,
    allow_low_diversity: bool = False,
    chain_noisy: bool = False,
    t_is_arith: bool = False,
    t_arith_step: int | None = None,
) -> float:
    """
    Heuristic score: matched length divided by (1 + complexity),
    with small bonuses for diversity and variance alignment.
    """
    comp = precomputed_comp if precomputed_comp is not None else _chain_complexity(chain)
    base = m.length
    score = base / (1.0 + comp)

    # Coverage bonus: prefer matches that cover more of the query (up to +20%)
    if q_len and q_len > 0:
        coverage = min(1.0, base / q_len)
        score *= 0.8 + 0.2 * coverage

    # Distinct-count alignment bonus (caps at +10%)
    if q_distinct and t_distinct and q_distinct > 0 and t_distinct > 0:
        diversity_ratio = min(t_distinct, q_distinct) / max(t_distinct, q_distinct)
        score *= 1.0 + 0.1 * diversity_ratio

    # Variance alignment bonus (caps at +5%)
    if q_var and t_var and q_var > 0 and t_var > 0:
        var_ratio = min(t_var, q_var) / max(t_var, q_var)
        score *= 1.0 + 0.05 * var_ratio

    # Degeneracy penalties: prefer explanations that preserve "shape" unless
    # the chain is known to legitimately collapse diversity (diff/psum/etc.).
    penalty = 1.0

    if (not allow_low_diversity) and q_distinct and t_distinct and q_distinct >= 6:
        collapse_ratio = t_distinct / q_distinct if q_distinct > 0 else 1.0
        if collapse_ratio < 0.15:
            penalty *= 0.70
        elif collapse_ratio < 0.25:
            penalty *= 0.80
        elif collapse_ratio < 0.50:
            penalty *= 0.90

    if chain_noisy:
        # Noisy ops matching "simple" outputs tends to be spurious.
        if t_is_arith and abs(t_arith_step or 0) <= 2 and (q_distinct or 0) > 3:
            penalty *= 0.75
        if t_distinct and t_distinct < 6 and (q_distinct or 0) >= 10:
            penalty *= 0.85

    if (not allow_low_diversity) and q_var and t_var and q_var > 0 and t_var > 0:
        vr = t_var / q_var
        if vr < 0.20 or vr > 5.0:
            penalty *= 0.85

    score *= penalty

    # Popularity bonus (keywords): modest lift for core/nice/easy tags
    if pop_bonus > 0:
        score *= 1.0 + 0.05 * min(pop_bonus, 3.0)

    # Rarity-of-invariants bonus: if the transformed query has rare sign/diff-sign
    # patterns in the DB, treat matches as slightly more significant.
    if rarity_bonus > 0:
        score *= 1.0 + 0.03 * min(rarity_bonus, 6.0)

    # Formula presence: tiny bonus
    if m.has_formula:
        score *= 1.02

    return score


def _chain_complexity(chain: Sequence[Transform]) -> float:
    return sum(t.complexity for t in chain)


def _sign_pattern(values: list[int]) -> str:
    if not values:
        return "empty"
    all_nonneg = all(v >= 0 for v in values)
    all_nonpos = all(v <= 0 for v in values)
    if all_nonneg:
        return "nonneg"
    if all_nonpos:
        return "nonpos"
    alt = all(values[i] == 0 or values[i + 1] == 0 or (values[i] > 0) != (values[i + 1] > 0) for i in range(len(values) - 1))
    if alt:
        return "alternating"
    return "mixed"


def _first_diff_sign(values: list[int]) -> str:
    if len(values) < 2:
        return "na"
    diffs = [values[i + 1] - values[i] for i in range(len(values) - 1)]
    pos = sum(1 for d in diffs if d > 0)
    neg = sum(1 for d in diffs if d < 0)
    zero = len(diffs) - pos - neg
    if pos == len(diffs):
        return "pos"
    if neg == len(diffs):
        return "neg"
    if pos > 0 and neg == 0:
        return "nonneg"
    if neg > 0 and pos == 0:
        return "nonpos"
    if zero == len(diffs):
        return "flat"
    return "mixed"


def _invariant_rarity_bonus(values: list[int], stats: dict) -> float:
    """
    Compute a small "rarity" score based on how common the transformed query's
    coarse invariants are across the DB.

    Returns a nonnegative float; larger means rarer.
    """
    total = int(stats.get("total") or 0)
    if total <= 0 or not values:
        return 0.0
    sp = _sign_pattern(values)
    fd = _first_diff_sign(values)
    sp_counts = stats.get("sign_pattern") or {}
    fd_counts = stats.get("first_diff_sign") or {}

    bonus = 0.0
    sp_n = int(sp_counts.get(sp) or 0)
    fd_n = int(fd_counts.get(fd) or 0)
    if sp_n > 0:
        bonus += math.log(total / sp_n)
    if fd_n > 0:
        bonus += math.log(total / fd_n)
    # Average across the two invariants to keep scale stable.
    return bonus / 2.0 if bonus > 0 else 0.0
