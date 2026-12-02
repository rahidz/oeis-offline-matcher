from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .evidence import evidence_score
from .models import CombinationMatch, Match

FAMILY_ORDER = (
    "transform",
    "linear_pair",
    "linear_triple",
    "modclass",
    "pointwise",
    "convolution",
)


def parse_family_quotas(text: str) -> dict[str, int]:
    """
    Parse "family=quota" pairs from a comma-separated string.

    Unknown families and malformed entries are ignored.
    """
    allowed = set(FAMILY_ORDER)
    out: dict[str, int] = {}
    for chunk in (p.strip() for p in str(text or "").split(",")):
        if not chunk or "=" not in chunk:
            continue
        fam, raw = chunk.split("=", 1)
        fam = fam.strip().lower()
        if fam not in allowed:
            continue
        try:
            out[fam] = max(0, int(raw.strip()))
        except ValueError:
            continue
    return out


@dataclass(frozen=True)
class _Entry:
    score: float
    length: int
    stable: str
    dedupe_key: tuple
    payload: Match | CombinationMatch


def _norm_text(txt: str | None) -> str:
    return "".join(ch for ch in str(txt or "").lower() if not ch.isspace())


def _transform_family(desc: str | None) -> tuple[str, ...]:
    text = str(desc or "").strip()
    if not text:
        return ("unknown",)
    parts = [p.strip() for p in text.split("∘") if p.strip()]
    ops: list[str] = []
    for p in parts:
        name = p.split("(", 1)[0].strip().lower()
        if name:
            ops.append(name)
    if not ops:
        return (_norm_text(text),)
    # Keep first two operators: enough to avoid most floods but still compact.
    return tuple(ops[:2])


def _transform_key(m: Match) -> tuple:
    return (
        "transform",
        m.id,
        m.match_type,
        _transform_family(m.transform_desc or m.explanation),
    )


def _combo_key(fam: str, m: CombinationMatch) -> tuple:
    t_names = tuple(m.component_transforms or tuple("id" for _ in m.ids))
    comps = list(zip(m.ids, t_names))
    comps_sorted = tuple(sorted(comps))
    if fam in {"linear_pair", "linear_triple"}:
        # Intentionally ignore coeff/shift details for diversity so a single
        # component set does not flood top-N with tiny algebraic variations.
        return ("linear", len(m.ids), comps_sorted)
    if fam == "pointwise":
        op = m.operator
        if not op:
            expr = _norm_text(m.expression)
            op = "gcd" if "gcd(" in expr else "lcm" if "lcm(" in expr else "mul"
        return ("pointwise", op, comps_sorted)
    if fam == "convolution":
        op = m.operator
        if not op:
            expr = _norm_text(m.expression)
            op = "dirichlet" if ("⋆" in expr or "star" in expr) else "cauchy"
        return ("convolution", op, comps_sorted)
    if fam == "modclass":
        # Residue-class order matters, so keep source order.
        return ("modclass", tuple(comps))
    return (fam, comps_sorted, _norm_text(m.expression))


def _to_entries(
    *,
    transform_matches: Sequence[Match],
    family_matches: Mapping[str, Sequence[CombinationMatch]],
) -> dict[str, list[_Entry]]:
    out: dict[str, list[_Entry]] = {}

    if transform_matches:
        out["transform"] = [
            _Entry(
                score=evidence_score(m.score, m.evidence),
                length=int(m.length),
                stable=f"{m.id}:{m.match_type}:{_norm_text(m.transform_desc or m.explanation)}",
                dedupe_key=_transform_key(m),
                payload=m,
            )
            for m in transform_matches
        ]

    for fam, matches in family_matches.items():
        if not matches:
            continue
        out[fam] = [
            _Entry(
                score=evidence_score(m.score, m.evidence),
                length=int(m.length),
                stable=f"{','.join(m.ids)}:{_norm_text(m.expression)}",
                dedupe_key=_combo_key(fam, m),
                payload=m,
            )
            for m in matches
        ]

    return out


def _support_tier(e: _Entry) -> int:
    m = e.payload
    if m.evidence is not None and m.evidence["agreement"] == "disagreement":
        return 2
    if isinstance(m, Match) and m.transform_quality and m.transform_quality["kind"] == "generic":
        return 1
    return 0


def _sort_key(e: _Entry) -> tuple:
    return (-e.score, -e.length, e.stable)


def _rank_tier(
    staged: Mapping[str, Sequence[_Entry]],
    quotas: Mapping[str, int],
    limit: int,
    diversity: bool,
) -> tuple[list[tuple[str, _Entry]], int]:
    ptr = {fam: 0 for fam in staged}
    selected_counts = {fam: 0 for fam in staged}
    chosen: list[tuple[str, _Entry]] = []
    seen: set[tuple] = set()
    dedupe_dropped = 0

    # Family quotas preserve diversity only among candidates of this support tier.
    while len(chosen) < limit:
        fam_order = sorted(
            (
                fam
                for fam in staged
                if selected_counts[fam] < quotas[fam] and ptr[fam] < len(staged[fam])
            ),
            key=lambda fam: -staged[fam][ptr[fam]].score,
        )
        if not fam_order:
            break
        for fam in fam_order:
            if len(chosen) >= limit:
                break
            arr = staged[fam]
            while ptr[fam] < len(arr):
                cand = arr[ptr[fam]]
                ptr[fam] += 1
                if diversity and cand.dedupe_key in seen:
                    dedupe_dropped += 1
                    continue
                if diversity:
                    seen.add(cand.dedupe_key)
                chosen.append((fam, cand))
                selected_counts[fam] += 1
                break

    # Fill the rest of this tier by evidence-weighted score.
    if len(chosen) < limit:
        leftovers = [(fam, e) for fam, arr in staged.items() for e in arr[ptr[fam]:]]
        leftovers.sort(key=lambda it: _sort_key(it[1]) + (it[0],))
        for fam, cand in leftovers:
            if len(chosen) >= limit:
                break
            if diversity and cand.dedupe_key in seen:
                dedupe_dropped += 1
                continue
            if diversity:
                seen.add(cand.dedupe_key)
            chosen.append((fam, cand))

    return chosen, dedupe_dropped


def rerank_explanations(
    *,
    transform_matches: Sequence[Match],
    family_matches: Mapping[str, Sequence[CombinationMatch]],
    limit: int | None = None,
    default_quota: int = 1,
    quotas: Mapping[str, int] | None = None,
    diversity: bool = True,
) -> tuple[list[tuple[str, Match | CombinationMatch]], dict]:
    """
    Build a ranked explanation list across transform + combination families.

    Within each support tier, apply family quotas and then fill by score.
    Generic and contradicted candidates cannot displace better-supported ones.
    """
    raw = _to_entries(transform_matches=transform_matches, family_matches=family_matches)
    if not raw:
        return [], {
            "input_counts": {},
            "post_dedupe_counts": {},
            "quotas": {},
            "dedupe_dropped": 0,
            "selected_count": 0,
            "selected_counts": {},
            "limit": 0,
        }

    input_counts = {fam: len(v) for fam, v in raw.items()}
    tiers: dict[int, dict[str, list[_Entry]]] = {}
    post_dedupe_counts: dict[str, int] = {}
    dedupe_dropped = 0

    families = dict.fromkeys((*FAMILY_ORDER, *raw))
    for fam in families:
        if fam not in raw:
            continue
        seen_local: set[tuple[int, tuple]] = set()
        post_dedupe_counts[fam] = 0
        for e in sorted(raw[fam], key=_sort_key):
            tier = _support_tier(e)
            if diversity:
                key = (tier, e.dedupe_key)
                if key in seen_local:
                    dedupe_dropped += 1
                    continue
                seen_local.add(key)
            tiers.setdefault(tier, {}).setdefault(fam, []).append(e)
            post_dedupe_counts[fam] += 1

    total = sum(post_dedupe_counts.values())
    out_limit = total if (limit is None or int(limit) <= 0) else min(int(limit), total)
    quota_map = {fam: max(0, int(default_quota)) for fam in post_dedupe_counts}
    if quotas:
        for fam, q in quotas.items():
            if fam in quota_map:
                quota_map[fam] = max(0, int(q))

    selected: list[tuple[str, Match | CombinationMatch]] = []
    selected_counts = dict.fromkeys(quota_map, 0)
    for tier in sorted(tiers):
        remaining = out_limit - len(selected)
        if not remaining:
            break
        chosen, dropped = _rank_tier(tiers[tier], quota_map, remaining, diversity)
        dedupe_dropped += dropped
        for fam, e in chosen:
            selected.append((fam, e.payload))
            selected_counts[fam] += 1

    diag = {
        "input_counts": input_counts,
        "post_dedupe_counts": post_dedupe_counts,
        "quotas": quota_map,
        "dedupe_dropped": dedupe_dropped,
        "selected_count": len(selected),
        "selected_counts": {fam: c for fam, c in selected_counts.items() if c > 0},
        "limit": out_limit,
    }
    return selected, diag
