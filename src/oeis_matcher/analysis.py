from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
import time
import math
from typing import Callable, Iterable

from .candidates import CandidateBucket, get_candidate_bucket
from .combination_search import (
    merge_combination_families,
    resolve_component_transforms,
    search_mod_class_combinations,
    search_pointwise_two_sequence_combinations,
    search_pointwise_two_sequence_combinations_expanded,
    search_three_sequence_combinations,
    search_three_sequence_combinations_expanded,
    search_two_sequence_combinations,
    search_two_sequence_combinations_expanded,
)
from .convolution_probe import search_convolutions
from .evidence import exact_evidence
from .explanation_ranking import rerank_explanations
from .matcher import match_exact, match_exact_db
from .models import AnalysisResult, CombinationMatch, Match, SequenceQuery, SequenceRecord
from .quasipolynomial import detect_quasipolynomial
from .ranking import rank_candidates_for_query
from .search_cursor import SearchCursor
from .similarity import growth_rate, variance
from .storage import iter_sequences


@dataclass(frozen=True)
class AnalysisEvent:
    kind: str
    stage: str
    value: object | None = None
    details: dict[str, object] = field(default_factory=dict)


@dataclass
class AnalysisOptions:
    preset: str | None = None
    exact_limit: int = 10
    show_terms: int | None = None
    derived_terms: int | None = None
    fallback_subsequence: bool = True
    fallback_full_scan: bool = False
    exact_max_time: float | None = None
    transform_limit: int = 10
    transform_max_time: float | None = None
    similarity_limit: int = 0
    similarity_max_time: float | None = None
    min_corr: float | None = None
    max_mse: float | None = None
    variance_band: float | None = None
    growth_band: float | None = None
    modclass_limit: int = 0
    modclass_moduli: tuple[int, ...] = (2, 3)
    modclass_max_time: float | None = None
    combo_limit: int = 0
    triple_limit: int = 0
    pointwise_limit: int = 0
    pointwise_ops: tuple[str, ...] = ()
    convolution_limit: int = 0
    convolution_ops: tuple[str, ...] = ()
    convolution_max_length: int = 32
    combo_coeffs: tuple[int, ...] = (-3, -2, -1, 1, 2, 3)
    combo_candidates: int = 40
    combo_candidate_max_time: float | None = None
    combo_discovery: bool = False
    combo_discovery_limit: int = 16
    combo_discovery_max_time: float | None = 2.0
    combo_discovery_tools: tuple[str, ...] = ("sympy",)
    combo_candidate_providers: tuple[str, ...] | None = None
    combo_wide_prefilter: bool = False
    combo_max_shift: int = 0
    combo_max_shift_back: int = 0
    combo_max_checks: int | None = 200_000
    combo_max_time: float | None = None
    combo_max_combinations: int | None = None
    combo_rational: bool = False
    combo_min_score: float | None = None
    combo_max_complexity: float | None = None
    component_transforms: tuple[str, ...] = ("id",)
    triple_candidates: int = 25
    triple_max_shift_back: int = 0
    triple_max_checks: int | None = 300_000
    triple_max_time: float | None = None
    triple_max_combinations: int | None = None
    triple_rational: bool = False
    triple_allow_self_reference: bool = False
    triple_min_score: float | None = None
    triple_max_complexity: float | None = None
    pointwise_max_time: float | None = None
    convolution_max_time: float | None = None
    combo_unfiltered: bool = False
    combo_expanded: bool = False
    combo_expanded_max_time: float | None = None
    combo_expanded_anchors: int = 400
    combo_expanded_pointwise: bool | None = None
    combo_expanded_pointwise_max_time: float | None = None
    combined_limit: int | None = None
    combined_family_quota: int = 1
    rerank: bool | None = None
    rerank_limit: int = 0
    rerank_default_quota: int = 1
    rerank_quotas: dict[str, int] = field(default_factory=dict)
    total_max_time: float | None = None
    collect_timings: bool = False
    prediction_horizon: int = 5
    term_costs: dict[int, float] | None = None
    max_term_cost: float | None = None
    bfile_windows: bool = False
    bfile_db: str | Path | None = None
    index_origin: int = 0
    exclude_exact_from_derived: bool | None = None
    exclude_ids: tuple[str, ...] = ()


@dataclass
class _Budget:
    total: float | None
    now: Callable[[], float]
    start: float = field(init=False)
    reserve: float = 0.0

    def __post_init__(self) -> None:
        self.start = self.now()

    def remaining(self) -> float | None:
        if self.total is None:
            return None
        return max(0.0, float(self.total) - self.reserve - (self.now() - self.start))

    def cap(self, stage_cap: float | None) -> float | None:
        remaining = self.remaining()
        if remaining is None:
            return stage_cap
        if remaining <= 0:
            return 0.0
        return remaining if stage_cap is None else min(float(stage_cap), remaining)

    def available(self) -> bool:
        remaining = self.remaining()
        return remaining is None or remaining > 0

    def exhausted(self) -> bool:
        remaining = self.remaining()
        return remaining is not None and remaining <= 0


TransformRunner = Callable[
    [float | None, Callable[[Match], None] | None, SearchCursor, Callable[[], float]], list[Match]
]
EventCallback = Callable[[AnalysisEvent], None]
CacheGet = Callable[[str], dict | None]
CachePut = Callable[[str, dict], None]


def attach_candidate_provenance(
    matches: list[CombinationMatch], provenance: dict[str, list[str]] | None
) -> list[CombinationMatch]:
    if not matches or not provenance:
        return matches
    out = []
    for match in matches:
        reasons = tuple(tuple(sorted(set(provenance.get(seq_id, ())))) for seq_id in match.ids)
        out.append(replace(match, candidate_provenance=reasons if any(reasons) else None))
    return out


def run_analysis(
    query: SequenceQuery,
    db_path: str | Path,
    options: AnalysisOptions,
    *,
    transform_runner: TransformRunner | None = None,
    on_event: EventCallback | None = None,
    cache_get: CacheGet | None = None,
    cache_put: CachePut | None = None,
    time_fn: Callable[[], float] = time.perf_counter,
    deadline_s: float | None = None,
) -> AnalysisResult:
    db_path = Path(db_path)
    if not 0 <= options.prediction_horizon <= 64:
        raise ValueError("prediction horizon must be between 0 and 64")
    costs = list((options.term_costs or {}).values())
    if options.max_term_cost is not None:
        costs.append(options.max_term_cost)
    if any(not math.isfinite(cost) or cost < 0 for cost in costs):
        raise ValueError("term costs must be finite and nonnegative")
    budget = _Budget(options.total_max_time, time_fn)
    if deadline_s is not None:
        remaining = max(0.0, deadline_s - budget.start)
        budget.total = remaining if budget.total is None else min(budget.total, remaining)
    final_total = budget.total
    # Leave time for checking candidates and comparing continuations after expensive searches.
    if budget.total is not None:
        budget.total -= min(1.0, max(0, budget.total) * 0.05)
    timings: dict[str, float] = {}
    persistent = cache_put is not None
    cache_get = cache_get or (lambda _stage: None)
    cache_put = cache_put or (lambda _stage, _payload: None)

    def complete(row):
        return row is not None and row.get("complete", True)

    expanded_eligible = options.combo_expanded and options.combo_limit > 0 and (
        len(query.terms) >= max(5, query.min_match_length) and all(t is not None for t in query.terms)
    ) and (options.combo_expanded_max_time is None or options.combo_expanded_max_time > 0)
    max_expanded = expanded_eligible and options.preset == "max"
    expanded_pair_row = cache_get("expanded_pair") if expanded_eligible else None
    expanded_pair_reserve = 0.0
    if max_expanded and budget.total is not None and not complete(expanded_pair_row):
        expanded_pair_reserve = budget.total / 4
        if options.combo_expanded_max_time is not None:
            expanded_pair_reserve = min(expanded_pair_reserve, options.combo_expanded_max_time)
        budget.reserve = expanded_pair_reserve

    def cursor_for(stage, previous, saveable=True):
        return SearchCursor(
            previous,
            (lambda payload: cache_put(stage, payload)) if persistent and saveable else None,
        )

    def save_search(stage, cursor, matches, saveable=True):
        if persistent and saveable:
            if cursor.paused:
                cache_put(stage, {**cursor.snapshot(), "preview": matches})
            else:
                cache_put(stage, {"complete": True, "matches": matches})

    def preview(row):
        if not row:
            return []
        return row.get("matches" if complete(row) else "preview") or []

    def emit(kind: str, stage: str, value=None, **details) -> None:
        if on_event is not None:
            on_event(AnalysisEvent(kind, stage, value, details))

    def stage_deadline(cap: float | None) -> float | None:
        cap = budget.cap(cap)
        if cap is None:
            return None
        return time_fn() + max(0.0, cap)

    def timed(stage: str, started: float) -> None:
        if options.collect_timings:
            timings[f"{stage}_ms"] = 1000 * (time_fn() - started)

    explicit_excluded_ids = set(options.exclude_ids)
    exclude_ids = set(explicit_excluded_ids)

    def overfetch_limit(limit: int | None) -> int | None:
        return limit + len(exclude_ids) if limit is not None and limit > 0 else limit

    def filter_matches(matches: Iterable[Match]) -> list[Match]:
        return [m for m in matches if m.id not in exclude_ids]

    def filter_combos(matches: Iterable[CombinationMatch]) -> list[CombinationMatch]:
        return [m for m in matches if not any(seq_id in exclude_ids for seq_id in m.ids)]

    def emit_combo(stage: str, match: CombinationMatch) -> None:
        if not any(seq_id in exclude_ids for seq_id in match.ids):
            emit("match", stage, match)

    quasipolynomial = None
    if not budget.exhausted():
        emit("stage_start", "quasipolynomial")
        started = time_fn()
        quasipolynomial = detect_quasipolynomial(query.terms, index_origin=options.index_origin, should_stop=budget.exhausted)
        timed("quasipolynomial", started)
        emit("stage_end", "quasipolynomial", quasipolynomial)

    formulas, affine_matches = [], []
    if budget.available():
        from .formulas import discover_formulas

        emit("stage_start", "formulas")
        started = time_fn()
        deadline = stage_deadline(2.0)
        formulas = discover_formulas(
            query.terms, index_origin=options.index_origin, prediction_count=options.prediction_horizon,
            should_stop=lambda: time_fn() >= deadline,
        )
        for fit in formulas:
            val = fit["validation"]
            checked = val["fit_terms"] + val["holdout_terms"]
            fit["evidence"] = {
                **exact_evidence(len(query.terms), checked, query_start=fit["start_index"] - options.index_origin),
                "fit_terms": val["fit_terms"], "holdout_terms": val["holdout_terms"],
                "holdout_matched": val["holdout_passed"],
            }
        timed("formulas", started)
        emit("stage_end", "formulas", formulas)
    if budget.available():
        from .affine import search_affine

        emit("stage_start", "affine")
        started = time_fn()
        affine_matches = search_affine(db_path, query.terms, limit=options.exact_limit,
                                      exclude_ids=explicit_excluded_ids, deadline=stage_deadline(1.0), time_fn=time_fn)
        timed("affine", started)
        emit("stage_end", "affine", affine_matches)

    bfile_db = Path(options.bfile_db) if options.bfile_db else db_path.with_name("bfiles.db")
    windows = None
    if options.bfile_windows and budget.available():
        from .bfiles import search_bfile_windows

        if not bfile_db.is_file():
            raise ValueError(f"missing b-file manifest {bfile_db}; run oeis bindex first")
        if any(v is None for v in query.terms):
            raise ValueError("b-file windows require concrete terms")
        emit("stage_start", "bfile_windows")
        started = time_fn()
        remaining = budget.remaining()
        try:
            windows = search_bfile_windows(
                bfile_db, query.terms, oeis_db=db_path, limit=max(1, options.exact_limit),
                max_time_s=min(120, remaining / 2) if remaining is not None else 120,
                exclude_ids=explicit_excluded_ids,
            )
        except TimeoutError:
            windows = {"matches": [], "complete": False, "reason": "scan time limit reached"}
        timed("bfile_windows", started)
        emit("stage_end", "bfile_windows", windows)

    emit("stage_start", "exact")
    started = time_fn()
    cached = cache_get("exact")
    exact_complete = complete(cached)
    exact_reported = 0

    def on_exact(match: Match) -> None:
        nonlocal exact_reported
        if match.id not in explicit_excluded_ids and exact_reported < options.exact_limit:
            exact_reported += 1
            emit("match", "exact", match)

    exact_callback = on_exact if on_event is not None else None
    if exact_complete:
        exact_matches = filter_matches(cached.get("matches") or ())
        if options.exact_limit > 0:
            exact_matches = exact_matches[: options.exact_limit]
        fallback_used = bool(cached.get("fallback_used"))
    elif budget.available():
        deadline = stage_deadline(options.exact_max_time)
        exact_matches = match_exact_db(
            query,
            db_path,
            limit=overfetch_limit(options.exact_limit),
            snippet_len=options.show_terms,
            deadline_s=deadline,
            time_fn=time_fn,
            on_match=exact_callback,
        )
        exact_matches = filter_matches(exact_matches)
        if options.exact_limit > 0:
            exact_matches = exact_matches[: options.exact_limit]
        fallback_used = False
        if (
            not exact_matches
            and not query.allow_subsequence
            and options.fallback_subsequence
            and (deadline is None or time_fn() < deadline)
        ):
            fallback_query = SequenceQuery(query.terms, query.min_match_length, True)
            exact_matches = match_exact_db(
                fallback_query,
                db_path,
                limit=overfetch_limit(options.exact_limit),
                snippet_len=options.show_terms,
                deadline_s=deadline,
                time_fn=time_fn,
                on_match=exact_callback,
            )
            exact_matches = filter_matches(exact_matches)
            if options.exact_limit > 0:
                exact_matches = exact_matches[: options.exact_limit]
            if not exact_matches and options.fallback_full_scan and (deadline is None or time_fn() < deadline):
                exact_matches = filter_matches(
                    match_exact(
                        fallback_query,
                        iter_sequences(db_path),
                        limit=overfetch_limit(options.exact_limit),
                        snippet_len=options.show_terms,
                        deadline_s=deadline,
                        time_fn=time_fn,
                        on_match=exact_callback,
                    )
                )
                if options.exact_limit > 0:
                    exact_matches = exact_matches[: options.exact_limit]
            fallback_used = True
        exact_complete = deadline is None or time_fn() < deadline
        if exact_complete:
            cache_put("exact", {"complete": True, "matches": exact_matches, "fallback_used": fallback_used})
    else:
        exact_matches, fallback_used = [], False
    timed("exact", started)
    emit("stage_end", "exact", exact_matches, cached=cached is not None)

    exclude = options.exclude_exact_from_derived
    if exclude is None:
        exclude = options.preset in {"deep", "max"}
    if exclude and exact_matches:
        exclude_ids.update(m.id for m in exact_matches)
    derived_saveable = exact_complete or not exclude

    combo_requested = bool(
        options.modclass_limit
        or options.combo_limit
        or options.triple_limit
        or (options.pointwise_limit and options.pointwise_ops)
        or (options.convolution_limit and options.convolution_ops)
    )
    latency_first = options.preset in {"deep", "max"}
    transform_probe_used = False
    transform_probe_cap: float | None = None
    transform_refined = False
    defer_transform_refine = False
    transform_elapsed = 0.0

    transform_row = cache_get("transform")

    def run_transforms(cap, callback):
        nonlocal transform_row, transform_elapsed
        cursor = cursor_for("transform", transform_row)
        started = time_fn()
        raw_matches = transform_runner(cap, callback, cursor, time_fn)
        transform_elapsed += time_fn() - started
        matches = filter_matches(raw_matches)
        # Continue from the same chain even for probe/refinement in one invocation.
        transform_row = ({**cursor.snapshot(), "preview": matches} if cursor.paused
                         else {"complete": True, "matches": raw_matches, "work": cursor.work})
        if persistent:
            cache_put("transform", transform_row)
        return matches

    def on_transform(match: Match) -> None:
        if match.id not in exclude_ids:
            emit("match", "transform", match)

    emit("stage_start", "transform")
    started = time_fn()
    transform_cached = complete(transform_row)
    transform_matches = filter_matches(preview(transform_row))
    if not transform_cached and options.transform_limit > 0 and budget.available() and transform_runner is not None:
        transform_cap = budget.cap(options.transform_max_time)
        if transform_cap is None or transform_cap > 0:
            effective_cap = transform_cap
            if latency_first and combo_requested:
                remaining = budget.remaining()
                probe = 5.0 if remaining is None else min(5.0, remaining / 4)
                if transform_cap is None or transform_cap > probe:
                    effective_cap = transform_probe_cap = probe
                    transform_probe_used = True

            transform_matches = run_transforms(effective_cap, on_transform)
            defer_transform_refine = transform_probe_used and not complete(transform_row)
    timed("transform", started)
    emit("stage_end", "transform", transform_matches, cached=transform_cached,
         factorization_skipped_chains=(transform_row or {}).get("work", 0))

    emit("stage_start", "similarity")
    started = time_fn()
    cached = cache_get("similarity")

    def similarity_preview(candidates):
        return [candidate.to_dict() for candidate in candidates if candidate.record.id not in exclude_ids][
            : options.similarity_limit
        ]

    if complete(cached):
        similarity_rows = [dict(row) for row in cached.get("matches") or ()]
    elif options.similarity_limit > 0 and budget.available():
        deadline = stage_deadline(options.similarity_max_time)
        cursor = cursor_for("similarity", cached, derived_saveable)
        candidates = rank_candidates_for_query(
            query,
            db_path,
            top_k=options.similarity_limit + len(exclude_ids),
            min_corr=options.min_corr,
            max_mse=options.max_mse,
            variance_band=options.variance_band,
            growth_band=options.growth_band,
            deadline_s=deadline,
            time_fn=time_fn,
            cursor=cursor,
            on_preview=(lambda rows: emit("preview", "similarity", similarity_preview(rows))) if on_event else None,
        )
        similarity_rows = similarity_preview(candidates)
        save_search("similarity", cursor, similarity_rows, derived_saveable)
    else:
        similarity_rows = preview(cached)
    similarity_rows = [row for row in similarity_rows if row.get("id") not in exclude_ids]
    timed("similarity", started)
    emit("stage_end", "similarity", similarity_rows, cached=complete(cached))

    def run_combos(stage, search, source, row, cap, *, event_stage=None, saveable=True, **kwargs):
        cap = budget.cap(cap)
        if complete(row) or source is None or (cap is not None and cap <= 0):
            return filter_combos(preview(row)), complete(row)
        cursor = cursor_for(stage, row, saveable)
        matches = filter_combos(search(
            query,
            source,
            max_time_s=cap,
            time_fn=time_fn,
            cursor=cursor,
            snippet_len=options.derived_terms,
            on_match=lambda match: emit_combo(event_stage or stage, match),
            **kwargs,
        ))
        save_search(stage, cursor, matches, saveable)
        # A hard check ceiling can leave a resumable cursor without preventing
        # the independently budgeted expanded search from running.
        return matches, not cursor.paused or cursor.check_limited

    modclass_matches = []
    if options.modclass_limit > 0:
        emit("stage_start", "modclass")
        started = time_fn()
        row = cache_get("modclass")
        modclass_matches, _ = run_combos(
            "modclass", search_mod_class_combinations, db_path, row, options.modclass_max_time,
            moduli=options.modclass_moduli or (2, 3),
            limit=options.modclass_limit,
            max_shift=options.combo_max_shift,
            min_score=options.combo_min_score,
            max_complexity=options.combo_max_complexity,
            exclude_ids=exclude_ids,
            saveable=derived_saveable,
        )
        timed("modclass", started)
        emit("stage_end", "modclass", modclass_matches, cached=complete(row))

    stage_limits = {
        "combination": options.combo_limit,
        "triple": options.triple_limit,
        "pointwise": options.pointwise_limit if options.pointwise_ops else 0,
        "convolution": options.convolution_limit if options.convolution_ops else 0,
    }
    stage_rows = {stage: cache_get(stage) for stage, limit in stage_limits.items() if limit > 0}
    needed = any(not complete(row) for row in stage_rows.values())
    bucket_diag = None
    provenance = None
    records = None
    bucket_row = cache_get("candidates") if stage_rows else None
    bucket_saveable = derived_saveable
    if bucket_row is not None or (needed and budget.available()):
        emit("stage_start", "candidates")
        if bucket_row is not None:
            bucket = CandidateBucket(
                **bucket_row["bucket"], records=[SequenceRecord(**row) for row in bucket_row["records"]],
            )
        else:
            cap = max(options.combo_candidates, options.triple_candidates if options.triple_limit else 0, 1)
            bucket_deadline = stage_deadline(options.combo_candidate_max_time)
            bucket = get_candidate_bucket(
                query,
                db_path,
                exact_limit=cap + len(exclude_ids),
                similar_limit=cap + len(exclude_ids),
                max_records=cap + len(exclude_ids),
                fill_unfiltered=True,
                skip_prefix_filter=options.combo_unfiltered,
                variance_band=options.variance_band,
                growth_band=options.growth_band,
                deadline_s=bucket_deadline,
                time_fn=time_fn,
                enable_discovery=options.combo_discovery,
                discovery_limit=options.combo_discovery_limit,
                discovery_max_time_s=options.combo_discovery_max_time,
                discovery_tools=options.combo_discovery_tools,
                candidate_providers=options.combo_candidate_providers,
                widen_prefilter=options.combo_wide_prefilter,
            )
            if exclude_ids:
                records = [record for record in bucket.records if record.id not in exclude_ids][:cap]
                keep = {record.id for record in records}
                bucket = replace(
                    bucket,
                    exact_ids=[seq_id for seq_id in bucket.exact_ids if seq_id in keep],
                    transform_ids=[seq_id for seq_id in bucket.transform_ids if seq_id in keep],
                    similar_ids=[seq_id for seq_id in bucket.similar_ids if seq_id in keep],
                    discovery_ids=[seq_id for seq_id in bucket.discovery_ids if seq_id in keep],
                    records=records,
                    provenance={seq_id: reasons for seq_id, reasons in bucket.provenance.items() if seq_id in keep},
                )
            bucket_saveable = derived_saveable and (bucket_deadline is None or time_fn() < bucket_deadline)
            if persistent and bucket_saveable:
                snapshot = asdict(bucket)
                cache_put("candidates", {"records": snapshot.pop("records"), "bucket": snapshot})
        records = bucket.records
        provenance = bucket.provenance
        bucket_diag = {
            "size": len(bucket.records),
            "exact": len(bucket.exact_ids),
            "similar": len(bucket.similar_ids),
            "discovery": len(bucket.discovery_ids),
            "provenance_counts": {
                reason: sum(reason in reasons for reasons in bucket.provenance.values())
                for reason in sorted({reason for reasons in bucket.provenance.values() for reason in reasons})
            },
            **({"discovery_diagnostics": bucket.discovery_diagnostics} if bucket.discovery_diagnostics else {}),
            **({"provider_diagnostics": bucket.provider_diagnostics} if bucket.provider_diagnostics else {}),
        }
        emit("stage_end", "candidates", bucket.records, diagnostics=bucket_diag)

    component_transforms = resolve_component_transforms(options.component_transforms)
    regular_common = dict(
        component_transforms=component_transforms,
        max_candidates=options.combo_candidates,
        max_checks=options.combo_max_checks,
        min_score=options.combo_min_score,
        max_complexity=options.combo_max_complexity,
        saveable=bucket_saveable,
    )
    stage_specs = {
        "combination": (search_two_sequence_combinations, options.combo_max_time, {
            **regular_common, "coeffs": options.combo_coeffs, "max_shift": options.combo_max_shift,
            "max_shift_back": options.combo_max_shift_back, "max_combinations": options.combo_max_combinations,
            "use_rational": options.combo_rational,
        }),
        "pointwise": (search_pointwise_two_sequence_combinations,
                      options.pointwise_max_time if options.pointwise_max_time is not None else options.combo_max_time, {
            **regular_common, "ops": options.pointwise_ops, "max_shift": options.combo_max_shift,
            "max_shift_back": options.combo_max_shift_back,
        }),
        "convolution": (search_convolutions,
                        options.convolution_max_time if options.convolution_max_time is not None else options.combo_max_time, {
            **regular_common, "ops": options.convolution_ops, "max_length": options.convolution_max_length,
            "db_path": db_path, "exclude_ids": exclude_ids,
        }),
        "triple": (search_three_sequence_combinations, options.triple_max_time, {
            **regular_common, "coeffs": options.combo_coeffs, "max_shift": options.combo_max_shift,
            "max_shift_back": options.triple_max_shift_back, "max_candidates": options.triple_candidates,
            "max_checks": options.triple_max_checks, "max_combinations": options.triple_max_combinations,
            "use_rational": options.triple_rational, "allow_self_reference": options.triple_allow_self_reference,
            "min_score": options.triple_min_score, "max_complexity": options.triple_max_complexity,
        }),
    }
    expanded_pointwise = options.combo_expanded if options.combo_expanded_pointwise is None else options.combo_expanded_pointwise
    expanded_pointwise_cap = options.combo_expanded_pointwise_max_time
    if expanded_pointwise_cap is None:
        expanded_pointwise_cap = options.combo_expanded_max_time
    expanded_common = dict(exclude_ids=exclude_ids, saveable=derived_saveable)
    stage_matches = {}
    finished = {}
    for stage, (search, cap, kwargs) in stage_specs.items():
        if stage not in stage_rows:
            continue
        emit("stage_start", stage)
        started = time_fn()
        row = stage_rows[stage]
        matches, finished[stage] = run_combos(
            stage, search, records, row, cap, limit=stage_limits[stage], **kwargs,
        )
        if finished[stage] and not matches and len(query.terms) >= 5:
            if stage == "pointwise" and expanded_pointwise and "mul" in options.pointwise_ops:
                if budget.available():
                    emit("message", stage, message="expanded")
                expanded_started = time_fn()
                matches, _ = run_combos(
                    "expanded_pointwise", search_pointwise_two_sequence_combinations_expanded, db_path,
                    cache_get("expanded_pointwise"), expanded_pointwise_cap, event_stage=stage, ops=("mul",),
                    limit=options.pointwise_limit, max_shift=options.combo_max_shift,
                    min_score=options.combo_min_score, max_complexity=options.combo_max_complexity, **expanded_common,
                )
                timed("expanded_pointwise", expanded_started)
            elif stage == "triple" and options.combo_expanded:
                if budget.available():
                    emit("message", stage, message="expanded")
                matches, _ = run_combos(
                    "expanded_triple", search_three_sequence_combinations_expanded, db_path,
                    cache_get("expanded_triple"), options.combo_expanded_max_time, event_stage=stage,
                    limit=options.triple_limit, coeffs=options.combo_coeffs, max_anchors=options.combo_expanded_anchors,
                    min_score=options.triple_min_score, max_complexity=options.triple_max_complexity, **expanded_common,
                )
        stage_matches[stage] = matches
        timed(stage, started)
        emit("stage_end", stage, matches, cached=complete(row),
             expanded_pending=stage == "combination" and expanded_eligible and (max_expanded or not matches))

    budget.reserve = 0.0
    combo_matches = stage_matches.get("combination", [])
    if expanded_eligible and (max_expanded or (finished.get("combination") and not combo_matches)):
        emit("stage_start", "expanded_pair")
        started = time_fn()
        expanded_matches, _ = run_combos(
            "expanded_pair", search_two_sequence_combinations_expanded, db_path,
            expanded_pair_row, options.combo_expanded_max_time, limit=options.combo_limit,
            coeffs=options.combo_coeffs, max_shift=options.combo_max_shift,
            min_score=options.combo_min_score, max_complexity=options.combo_max_complexity, **expanded_common,
        )
        timed("expanded_pair", started)
        emit("stage_end", "expanded_pair", expanded_matches, cached=complete(expanded_pair_row))
        if expanded_matches:
            combo_matches = [match for _, match in merge_combination_families(
                {"linear_pair": [*combo_matches, *expanded_matches]}, limit=options.combo_limit,
            )]

    combo_matches = attach_candidate_provenance(combo_matches, provenance)
    triple_matches = attach_candidate_provenance(stage_matches.get("triple", []), provenance)
    pointwise_matches = attach_candidate_provenance(stage_matches.get("pointwise", []), provenance)
    convolution_matches = attach_candidate_provenance(stage_matches.get("convolution", []), provenance)
    modclass_matches = attach_candidate_provenance(modclass_matches, provenance)

    if defer_transform_refine and budget.available():
        remaining_transform = (None if options.transform_max_time is None
                               else options.transform_max_time - transform_elapsed)
        cap_time = budget.cap(remaining_transform)
        if cap_time is None or cap_time > 0:
            emit("stage_start", "transform_refine")
            started = time_fn()
            transform_matches = run_transforms(cap_time, on_transform)
            transform_refined = True
            timed("transform_refine", started)
            if options.collect_timings:
                timings["transform_ms"] = timings.get("transform_ms", 0.0) + timings["transform_refine_ms"]
            emit("stage_end", "transform_refine", transform_matches,
                 factorization_skipped_chains=(transform_row or {}).get("work", 0))

    result = AnalysisResult(
        query=query.terms, exact_matches=exact_matches, transform_matches=transform_matches,
        similarity=similarity_rows, combinations=combo_matches, triple_combinations=triple_matches,
        modclass_combinations=modclass_matches, pointwise_combinations=pointwise_matches,
        convolution_combinations=convolution_matches, quasipolynomial=quasipolynomial,
        affine_matches=affine_matches, formulas=formulas, bfile_windows=windows,
    )
    # The search may have timed out even if its reserved finalization time
    # has not been consumed.
    search_budget_exhausted = budget.exhausted()
    budget.total = final_total
    if budget.available():
        from .bfiles import LocalBFiles
        from .continuations import recommend_continuations

        raw = db_path.parent.parent / "raw"
        roots = [p for p in (raw / "oeisdata/files", raw / "bfiles") if not options.bfile_db and p.is_dir()]
        local = LocalBFiles(manifest_db=bfile_db, files_roots=roots, should_stop=budget.exhausted)
        if bfile_db.is_file() or roots:
            from .bfile_validation import extend_bfile_candidates

            extension_cap = 0.5
            if options.prediction_horizon and (remaining := budget.remaining()) is not None:
                extension_cap = min(extension_cap, remaining / 2)
            emit("stage_start", "bfile_extensions")
            result.bfile_extensions = extend_bfile_candidates(
                result, db_path, bfiles=local, exact_limit=options.exact_limit, min_match_length=query.min_match_length,
                next_terms=options.prediction_horizon, exclude_ids=explicit_excluded_ids,
                deadline_s=stage_deadline(extension_cap), time_fn=time_fn,
            )
            emit("stage_end", "bfile_extensions", result.bfile_extensions)
        if options.prediction_horizon and budget.available():
            emit("stage_start", "next_term")
            result.next_term = recommend_continuations(
                query.terms, db_path, exact_matches=result.exact_matches,
                transform_matches=result.transform_matches,
                combinations=[*combo_matches, *triple_matches], formulas=formulas,
                quasipolynomial=quasipolynomial, affine_matches=affine_matches,
                bfile_matches=(windows or {}).get("matches", []), extensions=result.bfile_extensions,
                horizon=options.prediction_horizon, index_origin=options.index_origin,
                costs=options.term_costs, max_cost=options.max_term_cost, should_stop=budget.exhausted, bfiles=local,
            )
            emit("stage_end", "next_term", result.next_term)

    emit("stage_start", "ranking")
    families = {
        "linear_pair": combo_matches,
        "linear_triple": triple_matches,
        "modclass": modclass_matches,
        "pointwise": pointwise_matches,
        "convolution": convolution_matches,
    }
    auto_limit = max(
        options.combo_limit,
        options.triple_limit,
        options.modclass_limit,
        options.pointwise_limit,
        options.convolution_limit,
        0,
    )
    combined_limit = options.combined_limit if options.combined_limit is not None else (auto_limit or None)
    combined = merge_combination_families(
        families,
        limit=combined_limit,
        per_family_quota=max(1, options.combined_family_quota),
    )
    rerank_enabled = options.rerank
    if rerank_enabled is None:
        rerank_enabled = options.preset in {"deep", "max"}
        rerank_mode = "auto_preset_deepmax" if rerank_enabled else "off_default"
    else:
        rerank_mode = "explicit_on" if rerank_enabled else "explicit_off"
    ranking_limit = options.rerank_limit or max(options.transform_limit, auto_limit, 0) or None
    ranked, ranking_info = rerank_explanations(
        transform_matches=transform_matches,
        family_matches=families,
        limit=ranking_limit,
        default_quota=max(0, options.rerank_default_quota) if rerank_enabled else 0,
        quotas=options.rerank_quotas if rerank_enabled else {},
        diversity=bool(rerank_enabled),
    )
    emit("stage_end", "ranking", ranked)

    if options.collect_timings:
        timings["total_ms"] = 1000 * (time_fn() - budget.start)
    numeric_terms = [term for term in query.terms if term is not None]

    diagnostics = {
        "query_length": len(query.terms),
        "exact_limit": options.exact_limit,
        "transform_limit": options.transform_limit,
        "similarity_limit": options.similarity_limit,
        "combination_limit": options.combo_limit,
        "combo_candidate_cap": options.combo_candidates,
        "combo_max_checks": options.combo_max_checks,
        "triple_limit": options.triple_limit,
        "triple_candidate_cap": options.triple_candidates,
        "triple_max_checks": options.triple_max_checks,
        "pointwise_limit": options.pointwise_limit,
        "convolution_limit": options.convolution_limit,
        "variance_band": options.variance_band,
        "growth_band": options.growth_band,
        "excluded_ids": sorted(explicit_excluded_ids),
        "query_var": variance(numeric_terms),
        "query_diff_var": variance([b - a for a, b in zip(numeric_terms, numeric_terms[1:])]),
        "query_growth": growth_rate(numeric_terms),
        "combined_combinations_count": len(combined),
        "combined_explanations": [
            {
                "family": family,
                "expression": match.expression,
                "score": match.score,
                "length": match.length,
                "ids": list(match.ids),
                "coeffs": [str(coeff) for coeff in match.coeffs],
                "shifts": list(match.shifts),
                "evidence": match.evidence,
                **(
                    {"candidate_provenance": [list(reasons) for reasons in match.candidate_provenance]}
                    if match.candidate_provenance
                    else {}
                ),
            }
            for family, match in combined
        ],
        "ranking": {
            "enabled": bool(rerank_enabled),
            "mode": rerank_mode,
            "configured_limit": options.rerank_limit,
            "default_quota": max(0, options.rerank_default_quota),
            "quota_overrides": options.rerank_quotas,
            **ranking_info,
        },
        "scheduling": {
            "mode": "latency_first" if latency_first else "default",
            "combo_stage_requested": combo_requested,
            "transform_probe_used": transform_probe_used,
            "transform_refined": transform_refined,
            **({"factorization_skipped_chains": transform_row["work"]} if (transform_row or {}).get("work") else {}),
            **({"expanded_pair_reserved_s": expanded_pair_reserve} if expanded_pair_reserve else {}),
            **({"transform_probe_cap_s": transform_probe_cap} if transform_probe_cap is not None else {}),
        },
        **({"candidate_bucket": bucket_diag} if bucket_diag is not None else {}),
        **({"subsequence_fallback": True} if fallback_used else {}),
        **({"time_budget_exhausted": True, "stop_reason": "time_limit"}
           if search_budget_exhausted or budget.exhausted() else {}),
        **({"timings_ms": timings} if options.collect_timings else {}),
    }
    result.combined_combinations = combined
    result.ranked_explanations = ranked
    result.diagnostics = diagnostics
    return result
