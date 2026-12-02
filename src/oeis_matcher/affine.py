"""Indexed exact affine retrieval over the stored OEIS term vectors."""
from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import closing
from fractions import Fraction
from hashlib import blake2b
from math import gcd
from pathlib import Path

from .decimal_terms import format_decimal, parse_decimal
from .evidence import exact_evidence

SIGNATURE_LENGTHS = (5, 8, 16)
SHALLOW_MAX_SHIFT = 5
MAX_SHIFT = 24


def affine_key(terms: Sequence[int]) -> tuple[int, ...] | None:
    """Primitive differences, with a positive first nonzero difference."""
    differences = [x - terms[0] for x in terms[1:]]
    divisor = gcd(*differences)
    if not divisor:
        return None
    if next(x for x in differences if x) < 0:
        divisor = -divisor
    return tuple(x // divisor for x in differences)


def _signature(terms: Sequence[int]) -> bytes | None:
    key = affine_key(terms)
    if key is None:
        return None
    # A fixed-width routing key keeps the index compact even for huge integers.
    # Lookups verify every term exactly and do not trust digest equality.
    try:
        encoded = str(key)
    except ValueError:
        encoded = "(" + ", ".join(map(format_decimal, key)) + ")"
    return blake2b(encoded.encode("ascii"), digest_size=16).digest()


def _index_rows(conn: sqlite3.Connection) -> Iterator[tuple[bytes, int, str]]:
    short = SIGNATURE_LENGTHS[0]
    max_terms = max(MAX_SHIFT + short, SHALLOW_MAX_SHIFT + max(SIGNATURE_LENGTHS))
    for seq_id, raw in conn.execute("SELECT id, terms FROM sequences"):
        parts = raw.rstrip(",").split(",", max_terms)[:max_terms]
        if not all(parts):
            continue
        terms = list(map(parse_decimal, parts))
        for shift in range(min(MAX_SHIFT + 1, len(terms) - short + 1)):
            shallow = shift <= SHALLOW_MAX_SHIFT
            for width in SIGNATURE_LENGTHS if shallow else (short,):
                if shift + width > len(terms):
                    break
                signature = _signature(terms[shift:shift + width])
                if signature is not None:
                    yield signature if shallow else signature[:8], shift, seq_id


def _enable_index(conn: sqlite3.Connection) -> None:
    # An empty digest is a readiness marker. Keep the table on invalidation so a
    # full snapshot rebuild remembers that this database opted into the index.
    conn.execute("INSERT INTO affine_signatures VALUES (X'', 0, '')")
    for event, clause in (("insert", "INSERT"), ("update", "UPDATE OF terms, id"), ("delete", "DELETE")):
        conn.execute(f"""
            CREATE TRIGGER IF NOT EXISTS affine_invalidate_{event} AFTER {clause} ON sequences
            BEGIN DELETE FROM affine_signatures WHERE signature = X''; END
        """)


def _index_enabled(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='affine_signatures'").fetchone() is not None


def affine_index_enabled(db_path: str | Path) -> bool:
    """Check whether a rebuild should preserve the optional index."""
    path = Path(db_path).resolve()
    if not path.is_file():
        return False
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as conn:
            return _index_enabled(conn)
    except sqlite3.DatabaseError as exc:
        # A corrupt snapshot can be rebuilt, but it cannot preserve opt-ins.
        if exc.sqlite_errorcode in {sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB}:
            return False
        raise


def build_affine_index(db_path: str | Path) -> dict:
    """Replace the optional index atomically; no changes to the sequence rows."""
    path = Path(db_path).resolve()
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        # Bulk-sort once rather than inserting millions of keys into random pages.
        conn.execute("CREATE TEMP TABLE affine_build (signature BLOB, shift INTEGER, id TEXT)")
        conn.executemany("INSERT INTO affine_build VALUES (?, ?, ?)", _index_rows(conn))
        conn.execute("DROP TABLE IF EXISTS affine_signatures")
        conn.execute("""
            CREATE TABLE affine_signatures (
                signature BLOB NOT NULL,
                shift INTEGER NOT NULL,
                id TEXT NOT NULL,
                PRIMARY KEY (signature, shift, id)
            ) WITHOUT ROWID
        """)
        inserted = conn.execute(
            "INSERT OR IGNORE INTO affine_signatures SELECT * FROM affine_build ORDER BY signature, shift, id"
        ).rowcount
        _enable_index(conn)
    return {"db": str(db_path), "signatures": inserted, "signature_lengths": list(SIGNATURE_LENGTHS), "max_shift": MAX_SHIFT}


def _number(value: Fraction) -> int | str:
    return value.numerator if value.denominator == 1 else _fraction_text(value)


def _fraction_text(value: Fraction) -> str:
    numerator = format_decimal(value.numerator)
    return numerator if value.denominator == 1 else f"{numerator}/{format_decimal(value.denominator)}"


def _expression(seq_id: str, shift: int, scale: Fraction, intercept: Fraction) -> str:
    source = f"{seq_id}.terms[k{f'+{shift}' if shift else ''}]"
    if scale == -1:
        source = "-" + source
    elif scale != 1:
        coeff = _fraction_text(scale)
        if scale.denominator != 1:
            coeff = f"({coeff})"
        source = f"{coeff}*{source}"
    if intercept:
        source += f" {'+' if intercept > 0 else '-'} {_fraction_text(abs(intercept))}"
    return source


def _search_windows(conn: sqlite3.Connection, query: list[int], pivot: int):
    short = SIGNATURE_LENGTHS[0]
    wide = max(w for w in SIGNATURE_LENGTHS if w <= len(query))
    next_shift = 0
    for width, min_pos, max_pos in ((wide, 0, SHALLOW_MAX_SHIFT), (short, SHALLOW_MAX_SHIFT + 1, MAX_SHIFT)):
        # Advance the lookup window just far enough to catch a leading plateau.
        # Its checked position differs from the start of the full match.
        start = max(0, pivot - width + 1)
        first_pos = max(min_pos, start + next_shift)
        if first_pos > max_pos:
            continue
        signature = _signature(query[start:start + width])
        if min_pos:
            signature = signature[:8]
        for seq_id, name, raw, pos in conn.execute("""
            SELECT s.id, s.name, s.terms, a.shift
            FROM affine_signatures a CROSS JOIN sequences s ON s.id = a.id
            WHERE a.signature = ? AND a.shift BETWEEN ? AND ? AND s.length >= ? + a.shift
            ORDER BY a.shift, a.id
            """, (signature, first_pos, max_pos, len(query) - start)):
            yield seq_id, name, raw, pos - start, width, start
        next_shift = max_pos - start + 1


def search_affine(
    db_path: str | Path,
    query_terms: Sequence[int | None],
    *,
    limit: int = 20,
    exclude_ids: Iterable[str] = (),
    deadline: float | None = None,
    time_fn: Callable[[], float] = time.perf_counter,
    include_identity: bool = False,
    require_index: bool = False,
) -> list[dict]:
    """Find nondegenerate maps query[n] = scale * source[n+shift] + intercept."""
    query = [t for t in query_terms if t is not None]
    size = len(query)
    if size != len(query_terms) or size < SIGNATURE_LENGTHS[0] or limit <= 0:
        return []
    pivot = next((i for i in range(1, size) if query[i] != query[0]), None)
    if pivot is None or (deadline is not None and time_fn() >= deadline):
        return []
    excluded = {sid.upper() for sid in exclude_ids}
    path = Path(db_path).resolve()
    if not require_index and not path.is_file():
        return []
    timeout = 5.0 if deadline is None else max(0, min(5.0, deadline - time_fn()))
    matches = []
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=timeout)) as conn:
        if deadline is not None:
            conn.set_progress_handler(lambda: time_fn() >= deadline, 1000)
        try:
            conn.execute("BEGIN")
            if not _index_enabled(conn) or conn.execute(
                "SELECT 1 FROM affine_signatures WHERE signature = X''"
            ).fetchone() is None:
                if require_index:
                    raise ValueError("affine index unavailable; run oeis affine-index for this database")
                return []
            for seq_id, name, raw, shift, width, start in _search_windows(conn, query, pivot):
                if deadline is not None and time_fn() >= deadline:
                    break
                if seq_id in excluded:
                    continue
                end = shift + size
                parts = raw.split(",", end)[shift:end]
                if len(parts) != size or not all(parts):
                    continue
                source = list(map(parse_decimal, parts))
                if source[pivot] == source[0]:
                    continue
                scale = Fraction(query[pivot] - query[0], source[pivot] - source[0])
                num, den = scale.numerator, scale.denominator
                b = query[0] * den - source[0] * num
                if not include_identity and num == den and b == 0:
                    continue
                if any(y * den != x * num + b for x, y in zip(source, query)):
                    continue
                intercept = Fraction(b, den)
                matches.append({
                    "id": seq_id, "name": name, "shift": shift, "length": size,
                    "scale": _number(scale), "intercept": _number(intercept),
                    "signature_length": width, "expression": _expression(seq_id, shift, scale, intercept),
                    **({"signature_start": start} if start else {}),
                    "evidence": {
                        **exact_evidence(size, size),
                        "fit_terms": width, "holdout_terms": size - width, "holdout_matched": size - width,
                    },
                })
                if len(matches) >= limit:
                    break
        except sqlite3.OperationalError as exc:
            if deadline is None or time_fn() < deadline or exc.sqlite_errorcode not in {sqlite3.SQLITE_INTERRUPT, sqlite3.SQLITE_BUSY}:
                raise
    return matches


def format_affine(row: dict) -> str:
    evidence = row["evidence"]
    coverage = (f"{evidence['checked_terms']}/{evidence['query_terms']} terms exact"
                f", {row['signature_length']}-term signature")
    if held_out := evidence["holdout_terms"]:
        coverage += f", {held_out} held out"
    name = f" ({row['name']})" if row["name"] else ""
    return f"{row['expression']}{name} — {coverage}"
