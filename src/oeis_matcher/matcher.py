from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Callable, Iterable, List, Optional
import time
from .config import load_config
from .evidence import exact_evidence
from .similarity import growth_rate, variance

from .models import Match, SequenceQuery, SequenceRecord
from .storage import iter_sequences, iter_sequences_by_prefix, iter_sequences_filtered


def _is_prefix(query_terms: List[int], seq_terms: List[int]) -> bool:
    qlen = len(query_terms)
    if qlen > len(seq_terms):
        return False
    for i in range(qlen):
        qt = query_terms[i]
        if qt is None:
            continue
        if seq_terms[i] != qt:
            return False
    return True


def _kmp_offset(pattern: List[int | None], text: List[int]) -> int:
    """
    KMP search for integer lists. Returns first offset or -1.
    Supports None as wildcard in pattern.
    """
    if any(p is None for p in pattern):
        # Simpler scan when wildcards present
        m, n = len(pattern), len(text)
        if m == 0 or m > n:
            return -1
        for i in range(n - m + 1):
            if all(_eq(pattern[j], text[i + j]) for j in range(m)):
                return i
        return -1

    m, n = len(pattern), len(text)
    if m == 0 or m > n:
        return -1

    # build lps (longest prefix-suffix)
    lps = [0] * m
    k = 0
    for i in range(1, m):
        while k > 0 and not _eq(pattern[k], pattern[i]):
            k = lps[k - 1]
        if _eq(pattern[k], pattern[i]):
            k += 1
            lps[i] = k

    q = 0
    for i in range(n):
        while q > 0 and not _eq(pattern[q], text[i]):
            q = lps[q - 1]
        if _eq(pattern[q], text[i]):
            q += 1
            if q == m:
                return i - m + 1
        # else continue
    return -1


def _eq(pat_val: int | None, text_val: int) -> bool:
    return pat_val is None or pat_val == text_val


def _sign_pattern(values: List[int]) -> str:
    values = [v for v in values if v is not None]
    if not values:
        return "empty"
    all_nonneg = all(v >= 0 for v in values)
    all_nonpos = all(v <= 0 for v in values)
    if all_nonneg:
        return "nonneg"
    if all_nonpos:
        return "nonpos"
    alt = all(
        values[i] == 0
        or values[i + 1] == 0
        or (values[i] > 0) != (values[i + 1] > 0)
        for i in range(len(values) - 1)
    )
    if alt:
        return "alternating"
    return "mixed"


def _first_diff_sign(values: List[int]) -> str:
    values = [v for v in values if v is not None]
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


def candidate_sequences(
    db_path,
    query: SequenceQuery,
    *,
    use_prefix_index: bool = True,
    loosen_nonzero: bool = False,
    affine_compatible: bool = False,
    variance_band: float | None = None,
    growth_band: float | None = None,
    order_by_length_distance_to: int | None = None,
    limit: int | None = None,
    after_id: str | None = None,
) -> Iterable[SequenceRecord]:
    """
    Select an iterator over sequences using prefix index when possible,
    otherwise filter by invariants to shrink search space.
    """
    terms = query.terms
    if any(t is None for t in terms):
        # Wildcards present: fall back to full scan to avoid over-filtering.
        return iter_sequences(db_path)
    if use_prefix_index and (not query.allow_subsequence) and len(terms) >= 4:
        seqs = iter_sequences_by_prefix(db_path, terms, after_id=after_id)
        if limit is not None:
            from itertools import islice

            return islice(seqs, int(limit))
        return seqs

    if affine_compatible and variance_band is None and growth_band is None:
        return iter_sequences_filtered(db_path, min_length=query.min_match_length, limit=limit, after_id=after_id)
    cfg = load_config()
    # Subsequence searches should not filter on absolute nonzero counts, since
    # the query length can be much shorter than the stored sequence; otherwise
    # long all-nonzero sequences (the vast majority of OEIS) are wrongly
    # excluded. Treat allow_subsequence as an automatic request to loosen.
    if query.allow_subsequence:
        loosen_nonzero = True

    if variance_band is None and not affine_compatible:
        variance_band = float(cfg["limits"].get("variance_band", 50.0))
    if growth_band is None and not affine_compatible:
        growth_band = float(cfg["limits"].get("growth_band", 4.0))

    # A shift or a negative scale can change signs, monotonicity and zeros.
    sp = None if affine_compatible else _sign_pattern(terms)
    fd = _first_diff_sign(terms)
    # The global first-difference sign of a full sequence can differ from the
    # local behavior of a matching subsequence (e.g., early plateaus or sign
    # changes). Skip this filter for subsequence searches to avoid false
    # negatives like A063886/A182027-style offsets.
    if query.allow_subsequence:
        fd = None
    # "Loosened" candidate selection is used for combo candidate buckets and other
    # exploratory searches. In these contexts, filtering on the global first-diff
    # sign often causes false negatives (e.g., Lucas vs Fibonacci in a shifted
    # self-pair identity), so disable it when loosened.
    if loosen_nonzero or affine_compatible:
        fd = None
    nz = sum(1 for t in terms if t != 0)
    var_q = variance(terms) if variance_band else None
    diff_var_q = variance([b - a for a, b in zip(terms, terms[1:])]) if variance_band else None
    growth_q = growth_rate(terms) if growth_band else None
    var_min = var_max = None
    diff_var_min = diff_var_max = None
    growth_min = growth_max = None
    if variance_band and var_q and var_q > 0 and var_q <= 1000:
        var_min = var_q / variance_band
        var_max = var_q * variance_band
    if variance_band and diff_var_q and diff_var_q > 0 and diff_var_q <= 1000:
        diff_var_min = diff_var_q / variance_band
        diff_var_max = diff_var_q * variance_band
    if growth_q and growth_q > 0 and growth_band:
        growth_min = growth_q / growth_band
        growth_max = growth_q * growth_band
    # When running "loosened" searches (subsequence, combo candidate pools, etc.),
    # avoid applying *lower bounds* on these coarse invariants.
    #
    # Rationale:
    # - Many useful building-block sequences have smaller variance/diff-variance/growth
    #   than the query (e.g., linear sequences inside a quadratic combo).
    # - growth_rate in particular is length-dependent for short queries: long stored
    #   sequences can have much smaller growth_rate even when they share the same
    #   qualitative growth.
    #
    # Keeping only the upper bounds still provides some pruning without the sharp
    # false-negative behavior.
    if loosen_nonzero:
        var_min = None
        diff_var_min = None
        growth_min = None
    # nonzero band: allow +/- 50% to avoid over-filtering on short queries
    if loosen_nonzero or affine_compatible:
        nz_min = 0
        nz_max = None
    else:
        band = max(1, int(max(1, len(terms)) * 0.5))
        nz_min = max(0, nz - band)
        nz_max = nz + band
    return iter_sequences_filtered(
        db_path,
        sign_pattern=sp,
        first_diff_sign=fd,
        nonzero_min=nz_min,
        nonzero_max=nz_max,
        min_length=query.min_match_length,
        var_min=var_min,
        var_max=var_max,
        diff_var_min=diff_var_min,
        diff_var_max=diff_var_max,
        growth_min=growth_min,
        growth_max=growth_max,
        order_by_length_distance_to=order_by_length_distance_to,
        limit=limit,
        after_id=after_id,
    )


def match_exact(
    query: SequenceQuery,
    sequences: Iterable[SequenceRecord],
    limit: Optional[int] = None,
    snippet_len: Optional[int] = None,
    max_time_s: float | None = None,
    deadline_s: float | None = None,
    time_fn: Callable[[], float] = time.perf_counter,
    on_match: Callable[[Match], None] | None = None,
) -> List[Match]:
    """
    Find prefix (and optionally subsequence) matches.
    """
    results: List[Match] = []
    qterms = query.terms
    if len(qterms) < query.min_match_length:
        return results
    known_terms = sum(t is not None for t in qterms)
    deadline: float | None = deadline_s
    if deadline is None and max_time_s is not None:
        try:
            cap = float(max_time_s)
        except (TypeError, ValueError):
            cap = None
        if cap is not None:
            if cap <= 0:
                return results
            deadline = time_fn() + cap

    for seq in sequences:
        if deadline is not None and time_fn() >= deadline:
            break
        if _is_prefix(qterms, seq.terms):
            match_type, offset, score = "prefix", 0, len(qterms)
        elif query.allow_subsequence:
            offset = _kmp_offset(qterms, seq.terms)
            if offset == -1:
                continue
            match_type, score = "subsequence", len(qterms) - 0.5
        else:
            continue
        match = Match(
            id=seq.id,
            name=seq.name,
            keywords=seq.keywords,
            seq_offset=seq.offset,
            formula=seq.formula,
            has_formula=seq.has_formula,
            match_type=match_type,
            offset=offset,
            length=len(qterms),
            snippet=seq.terms[:snippet_len] if snippet_len else None,
            score=score,
            evidence=exact_evidence(known_terms, known_terms),
        )
        results.append(match)
        if on_match is not None:
            on_match(match)
        if limit and len(results) >= limit:
            break

    # sort: prefix before subsequence, then longer sequences first
    results.sort(key=lambda m: (0 if m.match_type == "prefix" else 1, -m.length, m.offset))
    if limit:
        results = results[:limit]
    return results


def match_exact_prefix(query: SequenceQuery, db_path) -> List[Match]:
    """Convenience wrapper for prefix-only matches."""
    q = SequenceQuery(terms=query.terms, min_match_length=query.min_match_length, allow_subsequence=False)
    seq_iter = candidate_sequences(db_path, q)
    return match_exact(q, seq_iter)


def match_subsequence(query: SequenceQuery, db_path) -> List[Match]:
    """Convenience wrapper for subsequence matches."""
    q = SequenceQuery(terms=query.terms, min_match_length=query.min_match_length, allow_subsequence=True)
    seq_iter = candidate_sequences(db_path, q)
    return match_exact(q, seq_iter)


def _parse_terms_prefix(terms_text: str | None, n: int | None) -> list[int] | None:
    if n is None:
        return None
    if not terms_text:
        return []
    if n <= 0:
        return []
    parts = terms_text.split(",", n)
    out: list[int] = []
    for p in parts[:n]:
        try:
            out.append(int(p))
        except ValueError:
            break
    return out


def _row_to_match(
    row: sqlite3.Row,
    *,
    match_type: str,
    offset: int,
    length: int,
    snippet_len: int | None,
    score: float,
    has_kw: bool,
    has_off: bool,
    has_formula_flag: bool,
    has_formula_text: bool,
) -> Match:
    kw = None
    if has_kw and row["keywords"]:
        kw = str(row["keywords"]).split(",")
    seq_off = None
    if has_off and row["offset0"] is not None:
        seq_off = (
            int(row["offset0"]),
            int(row["offset1"]) if ("offset1" in row.keys() and row["offset1"] is not None) else None,
        )
    formula_val = row["formula"] if has_formula_text else None
    has_formula_val = None
    if has_formula_flag and "has_formula" in row.keys() and row["has_formula"] is not None:
        has_formula_val = bool(row["has_formula"])
    elif formula_val:
        has_formula_val = True
    snippet = _parse_terms_prefix(row["terms"], snippet_len)
    return Match(
        id=row["id"],
        name=row["name"],
        keywords=kw,
        seq_offset=seq_off,
        formula=formula_val,
        has_formula=has_formula_val,
        match_type=match_type,
        offset=int(offset),
        length=int(length),
        snippet=snippet,
        score=float(score),
        evidence=exact_evidence(length, length),
    )


class DBExactMatcher:
    """
    Reusable exact prefix/subsequence matcher backed by a single SQLite connection.

    This is the same logic as `match_exact_db`, but avoids reconnecting and
    re-checking schema columns for every call (useful for transform searches).
    """

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn
        self._conn.row_factory = sqlite3.Row
        columns = {row[1] for row in conn.execute("PRAGMA table_info(sequences)")}
        self._has_kw = "keywords" in columns
        self._has_off = "offset0" in columns
        self._has_formula_flag = "has_formula" in columns
        self._has_formula_text = "formula" in columns
        indexes = {row[1] for row in conn.execute("PRAGMA index_list(sequences)")}
        self._prefix_source = "sequences"
        if "idx_prefix5" in indexes:
            # ANALYZE can prefer an ID-ordered full scan with a small LIMIT on
            # crowded prefixes, even when this particular prefix has no rows.
            self._prefix_source += " INDEXED BY idx_prefix5"
        self.has_shifted_prefixes = all(
            f"prefix5_{shift}" in columns and f"idx_prefix5_{shift}" in indexes
            for shift in range(1, 6)
        )

        select_fields = ["id", "terms", "length", "name"]
        if self._has_formula_text:
            select_fields.append("formula")
        if self._has_kw:
            select_fields.append("keywords")
        if self._has_off:
            select_fields.extend(col for col in ("offset0", "offset1") if col in columns)
        if self._has_formula_flag:
            select_fields.append("has_formula")
        self._select = ", ".join(select_fields)

    def match(
        self,
        query: SequenceQuery,
        *,
        limit: int | None = None,
        snippet_len: int | None = None,
        max_time_s: float | None = None,
        deadline_s: float | None = None,
        time_fn: Callable[[], float] = time.perf_counter,
        on_match: Callable[[Match], None] | None = None,
        indexed_only: bool = False,
    ) -> list[Match]:
        qterms = query.terms
        qlen = len(qterms)
        if qlen < query.min_match_length:
            return []
        if any(t is None for t in qterms):
            raise ValueError("DBExactMatcher does not support wildcards (None terms)")
        deadline: float | None = deadline_s
        if deadline is None and max_time_s is not None:
            try:
                cap = float(max_time_s)
            except (TypeError, ValueError):
                cap = None
            if cap is not None:
                if cap <= 0:
                    return []
                deadline = time_fn() + cap

        integer_terms = [int(t) for t in qterms]
        try:
            pattern = ",".join(str(t) for t in integer_terms)
        except ValueError:
            # Max-depth transform chains can produce integers beyond Python's
            # protected decimal-conversion limit. They are not searchable in
            # this text index, so they simply have no exact match.
            return []
        results: list[Match] = []

        def _maybe_limit(sql: str) -> str:
            return (sql + " LIMIT ?") if limit is not None else sql

        def _run_query(sql: str, params: list[object]) -> Iterable[sqlite3.Row]:
            if deadline is not None:
                self._conn.set_progress_handler(lambda: int(time_fn() >= deadline), 2000)
            try:
                for row in self._conn.execute(sql, params):
                    yield row
                    if deadline is not None and time_fn() >= deadline:
                        return
            except sqlite3.OperationalError as exc:
                if deadline is None or exc.sqlite_errorcode != sqlite3.SQLITE_INTERRUPT:
                    raise
            finally:
                if deadline is not None:
                    self._conn.set_progress_handler(None, 0)

        def add_match(row: sqlite3.Row, match_type: str, offset: int, score: float) -> None:
            match = _row_to_match(
                row,
                match_type=match_type,
                offset=offset,
                length=qlen,
                snippet_len=snippet_len,
                score=score,
                has_kw=self._has_kw,
                has_off=self._has_off,
                has_formula_flag=self._has_formula_flag,
                has_formula_text=self._has_formula_text,
            )
            results.append(match)
            if on_match is not None:
                on_match(match)

        # Prefix matches
        if deadline is not None and time_fn() >= deadline:
            return []
        prefix_where: list[str] = ["length >= ?"]
        prefix_params: list[object] = [qlen]
        if qlen >= 5:
            prefix5 = ",".join(str(t) for t in integer_terms[:5])
            prefix_where.append("prefix5 = ?")
            prefix_params.append(prefix5)
        else:
            # Prevent false positives like query "1" matching prefix "10,..."
            start = pattern + ","
            end = pattern + ",\uffff"
            prefix_where.append("(prefix5 = ? OR (prefix5 >= ? AND prefix5 < ?))")
            prefix_params.extend([pattern, start, end])
        prefix_where.append("(terms = ? OR terms LIKE ?)")
        prefix_params.extend([pattern, pattern + ",%"])

        prefix_sql = _maybe_limit(
            f"SELECT {self._select} FROM {self._prefix_source} WHERE " + " AND ".join(prefix_where) + " ORDER BY id"
        )
        prefix_rows = _run_query(prefix_sql, prefix_params + ([limit] if limit is not None else []))
        for row in prefix_rows:
            add_match(row, "prefix", 0, float(qlen))

        if (not query.allow_subsequence) or (limit is not None and len(results) >= limit):
            return results[:limit] if limit is not None else results
        if deadline is not None and time_fn() >= deadline:
            results.sort(key=lambda m: (0 if m.match_type == "prefix" else 1, -m.length, m.offset))
            return results[:limit] if limit is not None else results

        remaining = None if limit is None else max(0, limit - len(results))
        if remaining == 0:
            return results[:limit] if limit is not None else results

        position = "instr(',' || terms || ',', ',' || ? || ',') AS match_pos"

        if indexed_only:
            if self.has_shifted_prefixes and qlen >= 5:
                for shift in range(1, 6):
                    col = f"prefix5_{shift}"
                    sql = (
                        f"SELECT {self._select}, {position} FROM sequences INDEXED BY idx_{col} "
                        f"WHERE {col} = ? AND length >= ? AND match_pos > 1 ORDER BY id"
                    )
                    with closing(_run_query(sql, [pattern, prefix5, qlen + shift])) as rows:
                        for row in rows:
                            if row["terms"].count(",", 0, row["match_pos"] - 1) != shift:
                                continue
                            add_match(row, "subsequence", shift, float(qlen) - 0.5)
                            if limit is not None and len(results) >= limit:
                                return results
                    if deadline is not None and time_fn() >= deadline:
                        break
            return results

        # Python's SQLite iterator steps to the next row before handing over
        # the current one. Give every hit a following marker so scanning the
        # rest of the catalog cannot hide that hit until the next result.
        # The leading comma gives prefixes position 1; all later first hits
        # are subsequences. No growing set of IDs/SQL parameters is needed.
        subseq_sql = _maybe_limit(
            f"SELECT {self._select}, keep_row, {position} "
            "FROM sequences CROSS JOIN (SELECT 1 AS keep_row UNION ALL SELECT 0) "
            "WHERE length >= ? AND match_pos > 1"
        )
        subseq_params: list[object] = [pattern, qlen]
        if remaining is not None:
            subseq_params.append(2 * remaining)
        subseq_rows = _run_query(subseq_sql, subseq_params)
        for row in subseq_rows:
            if not row["keep_row"]:
                continue
            # With a leading comma, the number of commas before the match equals the 0-based term offset.
            offset = row["terms"].count(",", 0, row["match_pos"] - 1)
            add_match(row, "subsequence", offset, float(qlen) - 0.5)

        results.sort(key=lambda m: (0 if m.match_type == "prefix" else 1, -m.length, m.offset))
        return results[:limit] if limit is not None else results


def match_exact_db(
    query: SequenceQuery,
    db_path: str | Path,
    *,
    limit: int | None = None,
    snippet_len: int | None = None,
    max_time_s: float | None = None,
    deadline_s: float | None = None,
    time_fn: Callable[[], float] = time.perf_counter,
    on_match: Callable[[Match], None] | None = None,
) -> list[Match]:
    """
    Exact prefix/subsequence matching using SQLite string predicates.

    This avoids heuristic candidate filtering for correctness, and avoids
    parsing every stored sequence into integer lists (faster for subsequence
    matches on large snapshots).
    """
    qterms = query.terms
    qlen = len(qterms)
    if qlen < query.min_match_length:
        return []
    if any(t is None for t in qterms):
        # Wildcards: fall back to the original matcher.
        return match_exact(
            query,
            iter_sequences(Path(db_path)),
            limit=limit,
            snippet_len=snippet_len,
            max_time_s=max_time_s,
            deadline_s=deadline_s,
            time_fn=time_fn,
            on_match=on_match,
        )

    with closing(sqlite3.connect(str(Path(db_path)))) as conn:
        return DBExactMatcher(conn).match(
            query,
            limit=limit,
            snippet_len=snippet_len,
            max_time_s=max_time_s,
            deadline_s=deadline_s,
            time_fn=time_fn,
            on_match=on_match,
        )
