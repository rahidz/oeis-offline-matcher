from typing import Literal

from .models import MatchEvidence


def exact_evidence(
    query_terms: int,
    compared_terms: int,
    *,
    query_start: int | None = 0,
    comparison_space: Literal["query", "transformed_query"] = "query",
) -> MatchEvidence:
    return {
        "query_terms": query_terms,
        "checked_terms": min(query_terms, compared_terms),
        "comparison_space": comparison_space,
        "compared_terms": compared_terms,
        "matched_terms": compared_terms,
        "agreement": "exact",
        "query_start": query_start,
    }


def evidence_score(score: float | None, evidence: MatchEvidence | None) -> float:
    """Reweight the family heuristic without changing its reported value."""
    coverage = 1.0
    predictions = 0.0
    if evidence is not None:
        if evidence["agreement"] == "disagreement":
            return 0.0
        coverage = evidence["checked_terms"] / max(1, evidence["query_terms"])
        predictions = evidence.get("holdout_matched", 0) / max(1, evidence["query_terms"])
    return (score or 0.0) * coverage * (1 + predictions)
