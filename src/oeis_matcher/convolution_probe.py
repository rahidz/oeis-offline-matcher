"""Find a Cauchy convolution by dividing by a shortlisted known component."""

from collections.abc import Iterable, Sequence
from contextlib import closing
from itertools import islice
from pathlib import Path
import sqlite3
import time

from .combination_search import (
    _build_convolution_match,
    _cauchy_convolution_matches,
    _check_step,
    _sorted_and_trim,
    resolve_component_transforms,
    search_convolution_two_sequence_combinations,
)
from .decimal_terms import format_decimal, parse_decimal
from .models import CombinationMatch, SequenceQuery, SequenceRecord
from .search_cursor import SearchCursor


# Probe both the regular candidate bucket and catalog-wide notable anchors.
# Only the partner search spans the entire index; neither side is shifted.
ANCHOR_LIMIT = 512
PARTNER_LIMIT = 64
INDEXED_PHASE = (-1,)  # Keep all existing checkpoint positions for bucket search.


def _quotient(target, anchor, length, terms=None):
    """Determine the integer terms of B in target = anchor * B, or reject."""
    if not anchor or not anchor[0] or len(anchor) < length:
        return None
    if terms is None:
        terms = []
    for n in range(len(terms), length):
        numerator = target[n] - sum(anchor[k] * terms[n - k] for k in range(1, n + 1))
        value, remainder = divmod(numerator, anchor[0])
        if remainder:
            return None
        terms.append(value)
    return terms


def _record(row, length):
    seq_id, raw, name, keywords = row
    terms = [parse_decimal(term) for term in raw.split(",", length)[:length]]
    return SequenceRecord(
        id=seq_id, name=name, terms=terms, length=len(terms),
        keywords=keywords.split(",") if keywords else None,
    )


def _probe(query, db_path, candidates, cursor, deadline, time_fn, max_checks,
           exclude_ids, identity, snippet_len, min_score, max_complexity, on_match):
    length = len(query.terms)
    checks = cursor.checks
    with closing(sqlite3.connect(f"{Path(db_path).resolve().as_uri()}?mode=ro", uri=True)) as conn:
        conn.execute("BEGIN")
        indexes = {
            row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND name IN ('idx_prefix5','search_rank_notability')"
            )
        }
        if "idx_prefix5" not in indexes:
            return
        keyword_column = "keywords" if any(row[1] == "keywords" for row in conn.execute("PRAGMA table_info(sequences)")) else "NULL"
        fields = f"id, terms, name, {keyword_column}"
        catalog = []
        if "search_rank_notability" in indexes:
            catalog = conn.execute(
                "SELECT s.id, s.prefix5, s.length FROM search_profiles p INDEXED BY search_rank_notability "
                "CROSS JOIN sequences s ON s.id=p.id ORDER BY p.notability DESC, p.id LIMIT ?",
                (ANCHOR_LIMIT,),
            ).fetchall()
        if not catalog:
            catalog = conn.execute(
                "SELECT id, prefix5, length FROM sequences ORDER BY id LIMIT ?", (ANCHOR_LIMIT,),
            ).fetchall()

        local = {
            row.id: row for row in islice(candidates, ANCHOR_LIMIT)
            if row.id not in exclude_ids and len(row.terms) >= length
        }
        anchors = [(seq_id, None) for seq_id in local]
        anchors.extend((seq_id, prefix) for seq_id, prefix, size in catalog
                       if seq_id not in local and seq_id not in exclude_ids and prefix and size >= length)

        for i, (seq_id, prefix) in cursor.seek(anchors, INDEXED_PHASE):
            position = (*INDEXED_PHASE, i)
            if _check_step(cursor, position, deadline, time_fn, checks, max_checks):
                return
            anchor = local.get(seq_id)
            first = anchor.terms[:5] if anchor else list(map(parse_decimal, prefix.split(",")))
            quotient = _quotient(query.terms, first, 5)
            if quotient is None:
                continue
            key = ",".join(map(format_decimal, quotient))
            if length > 5 and conn.execute(
                "SELECT 1 FROM sequences INDEXED BY idx_prefix5 WHERE prefix5 = ? AND length >= ? LIMIT 1",
                (key, length),
            ).fetchone() is None:
                continue

            if anchor is None:
                anchor = _record(conn.execute(f"SELECT {fields} FROM sequences WHERE id = ?", (seq_id,)).fetchone(), length)
            if _quotient(query.terms, anchor.terms, length, quotient) is None:
                continue
            full_key = ",".join(map(format_decimal, quotient))
            # The comma range checks a whole-term prefix, not a decimal digit prefix.
            rows = conn.execute(
                f"SELECT {fields} FROM sequences INDEXED BY idx_prefix5 WHERE prefix5 = ? AND length >= ? "
                "AND (terms = ? OR (terms >= ? AND terms < ?)) ORDER BY id LIMIT ?",
                (key, length, full_key, full_key + ",", full_key + "-", PARTNER_LIMIT),
            )
            for j, row in cursor.seek(rows, position):
                if row[0] in exclude_ids:
                    continue
                keys = {("cauchy", a, b, "id", "id") for a, b in ((seq_id, row[0]), (row[0], seq_id))}
                if keys & cursor.seen:
                    continue
                if _check_step(cursor, (*position, j), deadline, time_fn, checks, max_checks):
                    return
                checks += 1
                partner = _record(row, length)
                if not _cauchy_convolution_matches(anchor.terms, partner.terms, query.terms):
                    continue
                cursor.seen.update(keys)
                match = _build_convolution_match(
                    query, anchor, partner, anchor.terms, partner.terms, identity, identity, "cauchy",
                    snippet_len, min_score, max_complexity,
                )
                if match is not None:
                    cursor.matches.append(match)
                    if on_match is not None:
                        on_match(match)
        cursor.checks = checks


def search_convolutions(
    query: SequenceQuery,
    candidates: Iterable[SequenceRecord],
    *,
    db_path: Path | str,
    exclude_ids: Iterable[str] = (),
    **kwargs,
) -> list[CombinationMatch]:
    """Probe untransformed Cauchy pairs before the regular bucket search."""
    cursor = kwargs.get("cursor") or SearchCursor()
    time_fn = kwargs.get("time_fn", time.perf_counter)
    max_time_s = kwargs.get("max_time_s")
    if max_time_s is not None and max_time_s <= 0:
        cursor.paused = True
        return _sorted_and_trim(cursor.matches, kwargs.get("limit", 20))
    deadline = None if max_time_s is None else time_fn() + max_time_s
    exclude_ids = set(exclude_ids)
    if exclude_ids or not isinstance(candidates, Sequence):
        candidates = [record for record in candidates if record.id not in exclude_ids]
    identity = next((op for op in (kwargs.get("component_transforms") or resolve_component_transforms(None))
                     if op.name == "id"), None)
    if (
        (not cursor.resume or cursor.resume[:1] == INDEXED_PHASE)
        and identity is not None and "cauchy" in kwargs.get("ops", ("cauchy", "dirichlet"))
        and max(5, query.min_match_length) <= len(query.terms) <= kwargs.get("max_length", 32)
        and None not in query.terms
    ):
        max_candidates = kwargs.get("max_candidates")
        anchors = candidates if max_candidates is None else candidates[:max_candidates]
        _probe(query, db_path, anchors, cursor, deadline, time_fn, kwargs.get("max_checks"),
               exclude_ids, identity, kwargs.get("snippet_len"), kwargs.get("min_score"),
               kwargs.get("max_complexity"), kwargs.get("on_match"))
        if cursor.paused:
            return _sorted_and_trim(cursor.matches, kwargs.get("limit", 20))
    if cursor.resume[:1] == INDEXED_PHASE:
        cursor.resume = ()
    if deadline is not None:
        kwargs["max_time_s"] = deadline - time_fn()
    kwargs["cursor"] = cursor
    return search_convolution_two_sequence_combinations(query, candidates, **kwargs)
