from dataclasses import dataclass, field
from fractions import Fraction
from typing import List, Literal, NotRequired, Optional, TypedDict, Union


@dataclass
class SequenceRecord:
    """Minimal representation of an OEIS sequence for matching."""

    id: str
    terms: List[int] = field(default_factory=list)
    length: int = 0
    name: Optional[str] = None
    keywords: Optional[List[str]] = None
    offset: Optional[tuple[int, int | None]] = None  # (offset_start, offset_second) from OEIS OFFSET
    formula: Optional[str] = None
    has_formula: Optional[bool] = None
    metadata: Optional[dict] = None

    def truncated(self, max_terms: int) -> "SequenceRecord":
        """Return a shallow copy truncated to the first `max_terms` terms."""
        return SequenceRecord(
            id=self.id,
            terms=self.terms[:max_terms],
            length=min(self.length, max_terms),
            name=self.name,
            keywords=self.keywords,
            offset=self.offset,
            formula=self.formula,
            has_formula=self.has_formula,
            metadata=self.metadata,
        )


@dataclass(frozen=True)
class SequenceQuery:
    terms: List[int | None]
    min_match_length: int = 3
    allow_subsequence: bool = False


class MatchEvidence(TypedDict):
    query_terms: int
    checked_terms: int
    comparison_space: Literal["query", "transformed_query"]
    compared_terms: int
    matched_terms: int
    agreement: Literal["exact", "approximate", "disagreement"]
    query_start: int | None
    first_disagreement: NotRequired[int]
    fit_terms: NotRequired[int]
    holdout_terms: NotRequired[int]
    holdout_matched: NotRequired[int]
    holdout_error: NotRequired[float]


class TransformStep(TypedDict):
    name: str
    description: str
    input_length: int
    output_length: int
    input_distinct: int
    output_distinct: int
    output_preview: list[int | str]
    reason: NotRequired[str]


class TransformQuality(TypedDict):
    kind: Literal["informative", "generic"]
    reason: NotRequired[str]


@dataclass(frozen=True)
class Match:
    id: str
    name: Optional[str]
    match_type: str  # "prefix" or "subsequence"
    offset: int
    length: int
    snippet: Optional[list[int]] = None
    keywords: Optional[list[str]] = None
    seq_offset: Optional[tuple[int, int | None]] = None
    formula: Optional[str] = None
    has_formula: Optional[bool] = None
    transformed_terms: Optional[list[int]] = None
    transform_desc: Optional[str] = None
    score: Optional[float] = None
    explanation: Optional[str] = None
    latex: Optional[str] = None
    symbolic: Optional[str] = None
    symbolic_latex: Optional[str] = None
    evidence: MatchEvidence | None = None
    transform_steps: list[TransformStep] | None = None
    transform_quality: TransformQuality | None = None
    alternatives: tuple["Match", ...] = ()
    omitted_alternatives: int = 0


@dataclass(frozen=True)
class CombinationMatch:
    ids: tuple[str, ...]
    names: tuple[Optional[str], ...]
    coeffs: tuple[Union[int, Fraction], ...]
    shifts: tuple[int, ...]
    length: int
    score: float
    expression: str
    component_transforms: Optional[tuple[str, ...]] = None
    latex_expression: Optional[str] = None
    component_terms: Optional[tuple[list[int], ...]] = None
    combined_terms: Optional[list[int]] = None
    candidate_provenance: Optional[tuple[tuple[str, ...], ...]] = None
    evidence: MatchEvidence | None = None
    operator: str | None = None


@dataclass
class AnalysisResult:
    query: list[int | None]
    exact_matches: list[Match]
    transform_matches: list[Match]
    similarity: list[dict]
    combinations: list[CombinationMatch]
    triple_combinations: list[CombinationMatch] | None = None
    modclass_combinations: list[CombinationMatch] | None = None
    pointwise_combinations: list[CombinationMatch] | None = None
    convolution_combinations: list[CombinationMatch] | None = None
    combined_combinations: list[tuple[str, CombinationMatch]] | None = None
    ranked_explanations: list[tuple[str, Match | CombinationMatch]] | None = None
    diagnostics: Optional[dict] = None
    quasipolynomial: dict | None = None
    formulas: list[dict] = field(default_factory=list)
    affine_matches: list[dict] = field(default_factory=list)
    bfile_extensions: list[dict] = field(default_factory=list)
    bfile_windows: dict | None = None
    next_term: dict | None = None

    def to_dict(self, *, show_formula: bool = True) -> dict:
        from .serialization import analysis_to_dict

        return analysis_to_dict(self, show_formula=show_formula)
