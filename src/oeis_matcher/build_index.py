"""
Command helpers to build the OEIS SQLite index.
"""

from __future__ import annotations

import os
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import closing
from itertools import islice
from pathlib import Path

from .affine import affine_index_enabled, build_affine_index
from .models import SequenceRecord
from .oeis_data import (
    DEFAULT_MAX_TERMS,
    iter_names,
    iter_oeisdata_entries,
    load_formulas,
    load_keywords,
    load_offsets,
    load_stripped,
)
from .search import build_search_profiles
from .search_metadata import search_metadata_writer
from .storage import _write_records, ensure_db_indexes, init_db


def _stage_metadata(
    conn: sqlite3.Connection, oeisdata_root: Path | None, names_path: Path | None,
    keywords_path: Path | None, offsets_path: Path | None, formulas_path: Path | None,
) -> None:
    conn.execute("""
        CREATE TEMP TABLE build_metadata (
            id TEXT PRIMARY KEY, name TEXT, keywords TEXT, offset0 INTEGER, offset1 INTEGER, formula TEXT
        ) WITHOUT ROWID
    """)
    if oeisdata_root:
        with search_metadata_writer(conn) as (consume, _):
            conn.executemany(
                "INSERT INTO build_metadata(id, keywords, offset0, offset1, formula) VALUES (?, ?, ?, ?, ?)",
                (consume(seq_id, lines) for seq_id, lines in iter_oeisdata_entries(oeisdata_root)),
            )

    def update(columns, rows):
        conn.executemany(
            f"INSERT INTO build_metadata(id, {','.join(columns)}) VALUES ({','.join('?' for _ in range(len(columns) + 1))}) "
            "ON CONFLICT(id) DO UPDATE SET " + ",".join(f"{col}=excluded.{col}" for col in columns),
            rows,
        )

    if names_path and names_path.exists():
        update(("name",), iter_names(names_path))
    overrides = [
        (("keywords",), "KEYWORDS", keywords_path, lambda path: (
            (seq_id, ",".join(tags) or None) for seq_id, tags in load_keywords(path).items()
        )),
        (("offset0", "offset1"), "OFFSET", offsets_path, lambda path: (
            (seq_id, *pair) for seq_id, pair in load_offsets(path).items()
        )),
        (("formula",), "FORMULA", formulas_path, lambda path: load_formulas(path).items()),
    ]
    for columns, aggregate, explicit, rows in overrides:
        for path in (oeisdata_root / "seq" / aggregate if oeisdata_root else None, explicit):
            if path and path.exists():
                update(columns, rows(path))


def _export_metadata(conn: sqlite3.Connection, paths: tuple[Path, Path, Path]) -> None:
    keywords, offsets, formulas = paths
    with keywords.open("w", encoding="utf-8") as tags, offsets.open("w", encoding="utf-8") as domain, formulas.open("w", encoding="utf-8") as rules:
        for seq_id, keywords, offset0, offset1, formula in conn.execute(
            "SELECT id, keywords, offset0, offset1, formula FROM build_metadata ORDER BY id"
        ):
            if keywords:
                tags.write(f"{seq_id} {keywords}\n")
            if offset0 is not None:
                domain.write(f"{seq_id} {offset0},{offset1}\n")
            if formula:
                for line in formula.splitlines():
                    rules.write(f"{seq_id} {line}\n")


def _enriched_records(
    conn: sqlite3.Connection, stripped_path: Path, max_terms: int, *, validate: bool,
) -> Iterator[SequenceRecord]:
    count = missing_count = 0
    missing_examples = []
    with closing(load_stripped(stripped_path, max_terms=max_terms)) as records:
        while batch := list(islice(records, 900)):
            ids = [rec.id for rec in batch]
            params = ",".join("?" for _ in ids)
            metadata = {
                seq_id: values for seq_id, *values in conn.execute(
                    f"SELECT * FROM build_metadata WHERE id IN ({params})", ids
                )
            }
            for rec in batch:
                count += 1
                name, keywords, offset0, offset1, formula = metadata.get(rec.id, (None,) * 5)
                if validate and (not name or not keywords):
                    missing_count += 1
                    if len(missing_examples) < 10:
                        missing_examples.append(rec.id)
                rec.name = name
                rec.keywords = keywords.split(",") if keywords else None
                rec.offset = (offset0, offset1) if offset0 is not None else None
                rec.formula = formula
                rec.has_formula = True if formula else None
                yield rec
    if validate and (not count or missing_count):
        raise RuntimeError(
            f"Inconsistent exports: {count} sequences, {missing_count} missing names/keywords "
            f"({', '.join(missing_examples)}); current database preserved"
        )


def _replace_database(temp_path: Path, db_path: Path) -> None:
    if not db_path.exists():
        os.replace(temp_path, db_path)
        return

    # A WAL file belongs to the inode it was created for. Replacing the main DB
    # while another connection still owns that WAL can make new readers replay
    # old frames against the new file. Move the old DB briefly to DELETE mode
    # and hold an exclusive lock across the rename; if a reader is active, abort
    # and leave the existing database untouched.
    try:
        with closing(sqlite3.connect(db_path, timeout=5.0)) as conn:
            conn.execute("PRAGMA busy_timeout=5000")
            checkpoint = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            if checkpoint and checkpoint[0]:
                raise RuntimeError("existing database is busy; build completed but was not installed")
            if conn.execute("PRAGMA journal_mode=DELETE").fetchone()[0].lower() != "delete":
                raise RuntimeError("could not prepare existing database for atomic replacement")
            conn.execute("BEGIN EXCLUSIVE")
            os.replace(temp_path, db_path)
    except sqlite3.DatabaseError as exc:
        if exc.sqlite_errorcode not in {sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB}:
            raise
        # A corrupt/non-SQLite destination cannot have a usable SQLite reader
        # to coordinate with. Discard stale sidecars and install the valid build.
        for suffix in ("-wal", "-shm", "-journal"):
            Path(f"{db_path}{suffix}").unlink(missing_ok=True)
        os.replace(temp_path, db_path)


def build_index(
    stripped_path: Path,
    names_path: Path | None,
    keywords_path: Path | None,
    db_path: Path,
    *,
    oeisdata_root: Path | None = None,
    offsets_path: Path | None = None,
    formulas_path: Path | None = None,
    max_terms: int = DEFAULT_MAX_TERMS,
    refresh_exports: tuple[Path, Path, Path] | None = None,
) -> dict:
    """Build and atomically install a searchable SQLite snapshot.

    Refresh callers provide staged paths for keyword, offset, and formula
    exports, and require names and keywords for every stripped entry.
    """
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = db_path.with_name(f".{db_path.name}.build-{os.getpid()}-{uuid.uuid4().hex}.tmp")
    affine_stats = None
    try:
        init_db(temp_path, create_indexes=False)
        with closing(sqlite3.connect(temp_path)) as conn, conn:
            conn.execute("PRAGMA synchronous=OFF")
            _stage_metadata(conn, oeisdata_root, names_path, keywords_path, offsets_path, formulas_path)
            with closing(_enriched_records(conn, stripped_path, max_terms, validate=refresh_exports is not None)) as records:
                inserted = _write_records(conn, records)
            if refresh_exports is not None:
                _export_metadata(conn, refresh_exports)
        ensure_db_indexes(temp_path)
        if affine_index_enabled(db_path):
            affine_stats = build_affine_index(temp_path)
        build_search_profiles(temp_path)
        with closing(sqlite3.connect(temp_path)) as conn:
            conn.execute("ANALYZE")
            if conn.execute("PRAGMA journal_mode=DELETE").fetchone()[0].lower() != "delete":
                raise RuntimeError("could not finalize temporary database in DELETE journal mode")
        _replace_database(temp_path, db_path)
    finally:
        for suffix in ("", "-wal", "-shm", "-journal"):
            Path(f"{temp_path}{suffix}").unlink(missing_ok=True)

    result = {"inserted": inserted, "db": str(db_path)}
    if affine_stats is not None:
        result["affine_signatures"] = affine_stats["signatures"]
    return result
