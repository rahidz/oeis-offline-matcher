"""Invert an exact transform match using only the supplied prefix as seeds."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from itertools import accumulate, pairwise, takewhile

from . import transforms as ops
from .models import Match

_MAX_WIDTH = 256
_MAX_DEPTH = 8
_MAX_BITS = 4096
_Undo = Callable[[list[int], list[int]], list[int]]


def _bounded(values: list[int]) -> list[int]:
    return list(takewhile(lambda v: v.bit_length() <= _MAX_BITS, values))


def _quotients(values: list[int], scale: int, intercept: int) -> list[int]:
    result = []
    for value in values:
        q, r = divmod(value - intercept, scale)
        if r:
            break  # The first nonintegral term ends the usable continuation.
        result.append(q)
    return result


def _undo_ratio(values: list[int], known: list[int]) -> list[int]:
    out = known[:1]
    for ratio in values:
        if out[-1] == 0:
            break  # A zero may be predicted, but cannot seed the next ratio.
        value = out[-1] * ratio
        if value.bit_length() > _MAX_BITS:
            break
        out.append(value)
    return out


def _undo_diff(values: list[int], known: list[int], order: int) -> list[int]:
    first = known[:order]
    seeds = []
    while first:
        seeds.append(first[0])
        first = [b - a for a, b in pairwise(first)]
    for seed in reversed(seeds):
        values = list(accumulate(values, initial=seed))
    return values


def _undo_moving_sum(values: list[int], known: list[int], window: int) -> list[int]:
    out = known[:window - 1]
    total = sum(out)
    for value in values:
        out.append(value - total)
        total = value - out[-window]
    return out


def _euler_series(values: list[int], transform: ops.Transform) -> list[int]:
    # Both Euler directions can amplify coefficients exponentially. Bound the
    # product of width and coefficient bit size before the quadratic recurrence.
    bits = 0
    for i, value in enumerate(values, 1):
        bits = max(bits, value.bit_length())
        if bits * i > 16_384:
            return transform.apply(values[:i - 1])
    return transform.apply(values)


def _undo_euler_ogf(values: list[int], known: list[int]) -> list[int]:
    exponents = _euler_series(values, ops.inverse_euler_ogf_transform())
    return [known[0], *exponents[1:]] if exponents else []


def _undo_inv_euler_ogf(values: list[int], known: list[int]) -> list[int]:
    return _euler_series(values, ops.euler_ogf_transform()) if values and values[0] == 0 else []


_PAIRS = {
    "alt_sign": ops.alternating_sign_transform(),
    "xor_index": ops.xor_index_transform(),
    "binomial": ops.inverse_binomial_transform(),
    "inv_binomial": ops.binomial_transform(),
    "stirling1": ops.inverse_stirling1_transform(),
    "stirling2": ops.inverse_stirling2_transform(),
    "inv_stirling1": ops.stirling1_transform(),
    "inv_stirling2": ops.stirling2_transform(),
}
_FORWARD = {
    **{op.name: op for op in _PAIRS.values()},
    "partial_sum": ops.partial_sum_transform(),
    "ratio_int": ops.ratio_int_transform(),
    "euler_ogf": ops.euler_ogf_transform(),
    "inv_euler_ogf": ops.inverse_euler_ogf_transform(),
}


def _step(name: str, width: int) -> tuple[ops.Transform, _Undo] | None:
    if name in _PAIRS:
        return _FORWARD[name], lambda values, _: _PAIRS[name].apply(values)
    if name == "partial_sum":
        return _FORWARD[name], lambda v, _: v[:1] + [b - a for a, b in pairwise(v)]
    if name == "ratio_int":
        return _FORWARD[name], _undo_ratio
    if name == "euler_ogf":
        return _FORWARD[name], _undo_euler_ogf
    if name == "inv_euler_ogf":
        return _FORWARD[name], _undo_inv_euler_ogf
    if name == "diff":
        return ops.diff_transform(), lambda v, known: _undo_diff(v, known, 1)
    try:
        if name.startswith("diff^"):
            order = int(name[5:])
            if 1 <= order < width:
                return ops.diff_k_transform(order), lambda v, known: _undo_diff(v, known, order)
        if not name.endswith(")") or "(" not in name:
            return None
        op, args = name[:-1].split("(", 1)
        match op, tuple(map(int, args.split(","))):
            case "scale", (scale,) if scale:
                return ops.make_scale(scale), lambda v, _: _quotients(v, scale, 0)
            case "affine", (scale, intercept) if scale:
                return ops.make_affine(scale, intercept), lambda v, _: _quotients(v, scale, intercept)
            case "shift", (shift,) if 0 <= shift < width:
                return ops.make_shift(shift), lambda v, known: known[:shift] + v
            case "movsum", (window,) if 1 <= window <= width:
                return ops.moving_sum_transform(window), lambda v, known: _undo_moving_sum(v, known, window)
    except ValueError:
        return None
    return None


@dataclass(frozen=True)
class TransformContinuation:
    offset: int
    end: int
    transformed_prefix: list[int]
    inverses: list[tuple[_Undo, list[int]]]

    def reconstruct(
        self, catalog_terms: Sequence[int], should_stop: Callable[[], bool] | None = None,
    ) -> list[int]:
        values = _bounded(list(catalog_terms[self.offset:self.end]))
        if values[:len(self.transformed_prefix)] != self.transformed_prefix:
            return []
        for undo, known in reversed(self.inverses):
            if should_stop and should_stop():
                return []
            values = _bounded(undo(values, known))
            if values[:len(known)] != known:
                return []
        return values


def prepare_transform_continuation(
    match: Match, prefix: Sequence[int], count: int, *, should_stop: Callable[[], bool] | None = None,
) -> TransformContinuation | None:
    """Freeze supported operators and seed values without looking at the tail."""
    # getattr also accepts historical Match objects in the before/after benchmark.
    quality = getattr(match, "transform_quality", None) or {}
    if (
        quality.get("kind") == "generic" or not match.transform_desc
        or match.match_type not in {"prefix", "subsequence"} or match.offset < 0
        or not 0 < len(prefix) < min(count, _MAX_WIDTH)
    ):
        return None
    names = match.transform_desc.split(" ∘ ")
    if len(names) > _MAX_DEPTH:
        return None
    trace = getattr(match, "transform_steps", None)
    if trace and [step["name"] for step in trace] != names:
        return None
    known = list(prefix)
    if len(_bounded(known)) != len(known):
        return None
    inverses = []
    for i, name in enumerate(names):
        if should_stop and should_stop():
            return None
        if (step := _step(name, len(known))) is None:
            return None
        forward, undo = step
        out = _euler_series(known, forward) if name in {"euler_ogf", "inv_euler_ogf"} else forward.apply(known)
        if not out or len(_bounded(out)) != len(out):
            return None
        if name in {"euler_ogf", "inv_euler_ogf"} and len(out) != len(known):
            return None  # A numerical work limit, not an actual length change.
        if trace and (
            trace[i]["input_length"] != len(known) or trace[i]["output_length"] != len(out)
            or any(
                isinstance(preview, int) and value != preview
                for value, preview in zip(out, trace[i]["output_preview"])
            )
        ):
            return None
        inverses.append((undo, known))
        known = out
    if len(known) != match.length:
        return None
    width = len(known) + min(count, _MAX_WIDTH) - len(prefix)
    return TransformContinuation(match.offset, match.offset + width, known, inverses)


def transform_continuation(match: Match, prefix: Sequence[int], catalog_terms: Sequence[int], count: int) -> list[int]:
    """Reconstruct up to count query terms (including the checked prefix)."""
    plan = prepare_transform_continuation(match, prefix, count)
    return plan.reconstruct(catalog_terms) if plan is not None else []
