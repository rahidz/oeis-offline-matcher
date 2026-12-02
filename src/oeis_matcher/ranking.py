from __future__ import annotations

import heapq
import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .matcher import candidate_sequences
from .models import MatchEvidence, SequenceQuery, SequenceRecord
from .search_cursor import SearchCursor
from .similarity import affine_similarity
from .storage import get_sequence_by_id


@dataclass(frozen=True)
class ScoredCandidate:
    record: SequenceRecord
    corr: float
    mse: float
    scale: float
    offset: float
    evidence: MatchEvidence

    def to_dict(self) -> dict:
        return {
            "id": self.record.id,
            "name": self.record.name,
            "corr": self.corr,
            "mse": self.mse,
            "scale": self.scale,
            "offset": self.offset,
            "evidence": self.evidence,
        }


def rank_candidates_for_query(
    query: SequenceQuery,
    db_path: Path,
    *,
    top_k: int = 50,
    min_len: int | None = None,
    use_prefix_index: bool = False,
    loosen_nonzero: bool = False,
    min_corr: float | None = None,
    max_mse: float | None = None,
    variance_band: float | None = None,
    growth_band: float | None = None,
    deadline_s: float | None = None,
    time_fn: Callable[[], float] = time.perf_counter,
    candidate_limit: int | None = None,
    cursor: SearchCursor | None = None,
    on_preview: Callable[[list[ScoredCandidate]], None] | None = None,
) -> list[ScoredCandidate]:
    """
    Rank by covered overlap and affine fit/prediction quality, then correlation and MSE.
    """
    if not query.terms or any(t is None for t in query.terms):
        return []
    try:
        top_k = int(top_k)
    except (TypeError, ValueError):
        top_k = 0
    if top_k <= 0:
        return []
    last_id = cursor.resume[0] if cursor and cursor.resume else None
    checked = cursor.checks if cursor else 0
    remaining = None if candidate_limit is None else max(0, candidate_limit - checked)
    seq_iter = candidate_sequences(
        db_path,
        query,
        use_prefix_index=use_prefix_index,
        loosen_nonzero=loosen_nonzero,
        affine_compatible=True,
        variance_band=variance_band,
        growth_band=growth_band,
        limit=remaining,
        after_id=last_id,
    )
    q_terms = query.terms
    # Keep only the top-k candidates as we stream, to avoid holding/sorting O(N)
    # candidates for wide filters.
    heap: list[tuple[tuple[float, int, float, float, int], ScoredCandidate]] = []

    if cursor is not None:
        # Checkpoints store scores, not a second copy of catalog records.
        for item in cursor.matches:
            row = dict(item["candidate"])
            record = get_sequence_by_id(db_path, row.pop("id"))
            row.pop("name")
            if record is not None:
                heap.append((tuple(item["key"]), ScoredCandidate(record=record, **row)))
        heapq.heapify(heap)
        cursor.get_matches = lambda: ({"key": key, "candidate": cand.to_dict()} for key, cand in heap)

    def ordered() -> list[ScoredCandidate]:
        return [candidate for _, candidate in sorted(heap, key=lambda item: item[0], reverse=True)]

    preview_pending = on_preview is not None and bool(heap)
    preview_at = float("-inf")

    def publish_if_due() -> None:
        nonlocal preview_pending, preview_at
        if on_preview is not None and preview_pending:
            now = time_fn()
            if now >= preview_at:
                on_preview(ordered())
                preview_pending = False
                preview_at = now + 0.25

    publish_if_due()
    for rec in seq_iter:
        if preview_pending:
            publish_if_due()
        if cursor is not None:
            if cursor.step((last_id,), deadline_s, time_fn, checked):
                break
            last_id = rec.id
            checked += 1
        elif deadline_s is not None and time_fn() >= deadline_s:
            break
        if not rec.terms or (min_len and rec.length < min_len):
            continue
        corr_val, mse, a, b, evidence, quality = affine_similarity(q_terms, rec.terms)
        if not all(math.isfinite(value) for value in (mse, a, b)):
            continue
        if min_corr is not None and corr_val < min_corr:
            continue
        if max_mse is not None and mse > max_mse:
            continue
        cand = ScoredCandidate(record=rec, corr=corr_val, mse=mse, scale=a, offset=b, evidence=evidence)
        # A-numbers sort by numeric id; lower ids win exact ties.
        key = (quality, evidence.get("holdout_matched", 0), corr_val, -mse, -int(rec.id[1:]))
        item = (key, cand)
        if len(heap) < top_k:
            heapq.heappush(heap, item)
        elif item[0] > heap[0][0]:
            heapq.heapreplace(heap, item)
        else:
            continue
        if on_preview is not None:
            preview_pending = True
            publish_if_due()

    results = ordered()
    if on_preview is not None and preview_pending:
        on_preview(results)
    return results
