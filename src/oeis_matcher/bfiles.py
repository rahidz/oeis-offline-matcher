"""Resumable b-file manifests and on-demand exact-value search."""

from __future__ import annotations

import heapq
import os
import re
import sqlite3
import subprocess
import tempfile
import time
from collections import Counter, deque
from collections.abc import Callable, Collection, Iterator, Sequence
from contextlib import closing
from datetime import datetime, timezone
from itertools import islice
from pathlib import Path

from .file_io import staged_path
from .sync import download_file

BFILE_SCHEMA_VERSION = 3
_VALUE_SEARCH_REVISION = "2"
_SEQUENCE_ID = re.compile(r"A[0-9]{6}")
_CANONICAL_NAME = re.compile(r"^b([0-9]{6})\.txt$", re.IGNORECASE)
_AUXILIARY_NAME = re.compile(r"^b[0-9]{6}_.+\.txt$", re.IGNORECASE)
_CANONICAL_GLOB = "b[0-9][0-9][0-9][0-9][0-9][0-9].txt"
_BFILE_GLOB = "[bB]*.[tT][xX][tT]"


def bfile_url(seq_id: str, *, base_url: str = "https://oeis.org") -> str:
    return f"{base_url.rstrip('/')}/{seq_id}/{bfile_relpath(seq_id).name}"


def bfile_relpath(seq_id: str) -> Path:
    if not _SEQUENCE_ID.fullmatch(seq_id):
        raise ValueError(f"invalid OEIS sequence ID: {seq_id!r}")
    return Path(f"A{seq_id[1:4]}") / f"b{seq_id[1:]}.txt"


def _is_lfs_pointer(path: Path) -> bool:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as source:
            return source.readline().strip() == "version https://git-lfs.github.com/spec/v1"
    except OSError:
        return False


def fetch_bfiles(
    seq_ids: list[str],
    *,
    dest_root: Path,
    force: bool = False,
    base_url: str = "https://oeis.org",
) -> dict:
    dest_root = Path(dest_root)
    targets = [(seq_id, dest_root / bfile_relpath(seq_id)) for seq_id in seq_ids]
    resolved_root = dest_root.resolve()
    rows: list[dict] = []
    downloaded = skipped = failed = 0
    for seq_id, dest in targets:
        url = bfile_url(seq_id, base_url=base_url)
        try:
            if not dest.resolve().is_relative_to(resolved_root):
                raise ValueError("b-file destination is outside the requested root")
            result = download_file(url, dest, force=force or _is_lfs_pointer(dest))
            if result["status"] == "skipped":
                skipped += 1
                rows.append({"id": seq_id, "status": "skipped", "path": str(dest)})
            else:
                downloaded += 1
                rows.append({"id": seq_id, "status": "downloaded", "path": str(dest), "url": url, "bytes": result["bytes"]})
        except (OSError, ValueError, RuntimeError) as exc:
            failed += 1
            rows.append({"id": seq_id, "status": "failed", "path": str(dest), "url": url, "error": str(exc)})

    return {
        "dest_root": str(dest_root),
        "downloaded": downloaded,
        "skipped": skipped,
        "failed": failed,
        "files": rows,
    }


def iter_bfile_paths(files_root: Path) -> Iterator[tuple[str, Path]]:
    """Yield canonical `bNNNNNN.txt` files; auxiliary variants are intentionally excluded."""
    files_root = Path(files_root)
    if not files_root.exists():
        return
    for path in files_root.rglob(_BFILE_GLOB):
        match = _CANONICAL_NAME.fullmatch(path.name)
        if match:
            yield f"A{match.group(1)}", path


def _metadata(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM bfile_meta WHERE key = ?", (key,)).fetchone()
    return str(row[0]) if row else default


def init_bfile_db(db_path: Path, *, rebuild: bool = False) -> None:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db_path)) as conn, conn:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        version = None
        if "bfile_meta" in tables:
            row = conn.execute("SELECT value FROM bfile_meta WHERE key = 'schema_version'").fetchone()
            version = str(row[0]) if row else None
        legacy = "bfile_values" in tables or ("bfiles" not in tables and bool(tables)) or version not in (None, str(BFILE_SCHEMA_VERSION))
        if rebuild or legacy:
            for table in ("bfile_values", "bfile_search_hits", "bfile_searches", "bfiles", "bfile_meta"):
                conn.execute(f"DROP TABLE IF EXISTS {table}")
        conn.execute("CREATE TABLE IF NOT EXISTS bfile_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS bfiles (
                seq_id TEXT PRIMARY KEY,
                relpath TEXT NOT NULL UNIQUE,
                size_bytes INTEGER NOT NULL,
                mtime_ns INTEGER NOT NULL,
                status TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS bfile_searches (
                value TEXT NOT NULL,
                generation INTEGER NOT NULL,
                total INTEGER NOT NULL,
                scan_seconds REAL NOT NULL,
                searched_utc TEXT NOT NULL,
                PRIMARY KEY (value, generation)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS bfile_search_hits (
                value TEXT NOT NULL,
                generation INTEGER NOT NULL,
                seq_id TEXT NOT NULL,
                n TEXT NOT NULL,
                abs_n TEXT NOT NULL,
                abs_n_digits INTEGER NOT NULL,
                negative INTEGER NOT NULL,
                line_number INTEGER NOT NULL,
                relpath TEXT NOT NULL,
                PRIMARY KEY (value, generation, seq_id)
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_bfile_search_rank ON bfile_search_hits(value, generation, abs_n_digits, abs_n, negative, seq_id)"
        )
        conn.execute(
            "INSERT OR REPLACE INTO bfile_meta(key, value) VALUES ('schema_version', ?)",
            (str(BFILE_SCHEMA_VERSION),),
        )


def build_bfile_index(files_root: Path, db_path: Path, *, rebuild: bool = False) -> dict:
    """Build/update a compact manifest; replace rebuilt databases atomically."""
    files_root = Path(files_root).resolve()
    if not files_root.exists():
        raise FileNotFoundError(files_root)
    db_path = Path(db_path)
    if not rebuild:
        return _build_bfile_index(files_root, db_path, rebuild=False)

    db_path.parent.mkdir(parents=True, exist_ok=True)
    with staged_path(db_path) as temporary:
        try:
            result = _build_bfile_index(files_root, temporary, rebuild=True)
            result["db"] = str(db_path)
            temporary.replace(db_path)
            return result
        finally:
            for suffix in ("-journal", "-shm", "-wal"):
                Path(f"{temporary}{suffix}").unlink(missing_ok=True)


def _build_bfile_index(files_root: Path, db_path: Path, *, rebuild: bool) -> dict:
    init_bfile_db(db_path, rebuild=rebuild)

    canonical: dict[str, tuple[Path, str, int, int]] = {}
    auxiliary_ignored = auxiliary_bytes = duplicate_canonical = 0
    for path in files_root.rglob(_BFILE_GLOB):
        match = _CANONICAL_NAME.fullmatch(path.name)
        if not match:
            if _AUXILIARY_NAME.fullmatch(path.name):
                auxiliary_ignored += 1
                try:
                    auxiliary_bytes += path.stat().st_size
                except OSError:
                    pass
            continue
        stat = path.stat()
        seq_id = f"A{match.group(1)}"
        row = (path, path.relative_to(files_root).as_posix(), stat.st_size, stat.st_mtime_ns)
        if seq_id in canonical:
            duplicate_canonical += 1
            if row[1] >= canonical[seq_id][1]:
                continue
        canonical[seq_id] = row

    with closing(sqlite3.connect(db_path)) as conn, conn:
        existing = {
            str(seq_id): (str(relpath), int(size), int(mtime), str(status))
            for seq_id, relpath, size, mtime, status in conn.execute(
                "SELECT seq_id, relpath, size_bytes, mtime_ns, status FROM bfiles"
            )
        }
        updates = []
        skipped_unchanged = lfs_pointers = raw_bytes = 0
        for seq_id in sorted(canonical):
            path, relpath, size, mtime_ns = canonical[seq_id]
            raw_bytes += size
            old = existing.get(seq_id)
            if old and old[:3] == (relpath, size, mtime_ns):
                status = old[3]
                skipped_unchanged += 1
            else:
                status = "lfs_pointer" if size < 1024 and _is_lfs_pointer(path) else "ok"
                updates.append((seq_id, relpath, size, mtime_ns, status))
            lfs_pointers += status == "lfs_pointer"

        removed = sorted(set(existing) - set(canonical))
        if updates:
            conn.executemany(
                """
                INSERT INTO bfiles(seq_id, relpath, size_bytes, mtime_ns, status)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(seq_id) DO UPDATE SET
                    relpath=excluded.relpath,
                    size_bytes=excluded.size_bytes,
                    mtime_ns=excluded.mtime_ns,
                    status=excluded.status
                """,
                updates,
            )
        if removed:
            conn.executemany("DELETE FROM bfiles WHERE seq_id = ?", ((seq_id,) for seq_id in removed))

        generation = int(_metadata(conn, "generation", "0") or 0)
        if updates or removed or rebuild:
            generation += 1
            conn.execute("DELETE FROM bfile_search_hits")
            conn.execute("DELETE FROM bfile_searches")
        values = {
            "files_root": str(files_root),
            "generation": str(generation),
            "canonical_files": str(len(canonical)),
            "canonical_bytes": str(raw_bytes),
            "auxiliary_files_ignored": str(auxiliary_ignored),
            "last_indexed_utc": datetime.now(timezone.utc).isoformat(),
        }
        conn.executemany("INSERT OR REPLACE INTO bfile_meta(key, value) VALUES (?, ?)", values.items())

    return {
        "schema_version": BFILE_SCHEMA_VERSION,
        "storage_strategy": "canonical manifest + on-demand ripgrep cache",
        "files_root": str(files_root),
        "db": str(db_path),
        "generation": generation,
        "files_seen": len(canonical) + auxiliary_ignored,
        "files_indexed": len(canonical) - lfs_pointers,
        "manifest_rows": len(canonical),
        "files_updated": len(updates),
        "files_removed": len(removed),
        "skipped_unchanged": skipped_unchanged,
        "lfs_pointers": lfs_pointers,
        "auxiliary_ignored": auxiliary_ignored,
        "duplicate_canonical": duplicate_canonical,
        "canonical_bytes": raw_bytes,
        "canonical_gib": round(raw_bytes / 2**30, 3),
        "auxiliary_bytes_ignored": auxiliary_bytes,
        "db_bytes": Path(db_path).stat().st_size,
        "legacy_value_rows_materialized": 0,
    }


def _value_token(value: int) -> str:
    if value == 0:
        return r"[+-]?0+"
    return rf"\+?0*{value}" if value > 0 else rf"-0*{-value}"


def _value_pattern(value: int) -> str:
    token = _value_token(value)
    return rf"^[[:space:]]*([+-]?[0-9]+)[[:space:]]+{token}(?:[[:space:]]|$)"


def _scan_value_hits(
    files_root: Path, value: int, allowed: dict[str, str], threads: int, max_time_s: float | None,
) -> dict[str, tuple[int, int, str]]:
    command = [
        "rg", "--no-config", "--text", "--no-ignore", "--hidden", "--color", "never",
        "--heading", "--null", "--line-number", "--no-column", "--with-filename",
        "--only-matching", "--replace", "$1",
        "--threads", str(max(0, int(threads))), "--iglob", _CANONICAL_GLOB,
        _value_pattern(value), str(files_root),
    ]
    deadline = None if max_time_s is None else time.perf_counter() + max_time_s
    best: dict[str, tuple[int, int, str]] = {}
    with tempfile.TemporaryFile() as stdout:
        try:
            process = subprocess.run(command, stdout=stdout, stderr=subprocess.PIPE, timeout=max_time_s, check=False)
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError(f"b-file scan exceeded {max_time_s:g}s; no partial cache was written") from exc
        if process.returncode not in (0, 1):
            raise RuntimeError(os.fsdecode(process.stderr).strip() or f"ripgrep exited {process.returncode}")
        stdout.seek(0)
        header = True
        for line in stdout:
            if deadline is not None and time.perf_counter() >= deadline:
                raise TimeoutError(f"b-file scan exceeded {max_time_s:g}s; no partial cache was written")
            if header:
                # The filename heading ends with NUL, not a newline; match
                # lines contain only the line number and captured index.
                fragments = [line]
                while b"\0" not in fragments[-1]:
                    fragments.append(next(stdout))
                filename, line = b"".join(fragments).split(b"\0", 1)
                relpath = Path(os.fsdecode(filename)).relative_to(files_root).as_posix()
                seq_id = allowed.get(relpath)
                header = False
            elif line == b"\n":
                header = True
                continue
            if seq_id is None:
                continue
            try:
                line_text, n_text = line.split(b":", 1)
                line_number, n = int(line_text), int(n_text)
            except ValueError:
                continue
            old = best.get(seq_id)
            if old is None or (abs(n), n, line_number) < (abs(old[0]), old[0], old[1]):
                best[seq_id] = n, line_number, relpath
    return best


def _ranked_hits(
    conn: sqlite3.Connection,
    value: str,
    generation: int,
    limit: int,
    oeis_db: Path | None,
) -> list[dict]:
    attached = bool(oeis_db and Path(oeis_db).exists())
    if attached:
        conn.execute("ATTACH DATABASE ? AS oeis_main", (Path(oeis_db).resolve().as_uri() + "?mode=ro",))
        sql = """
            SELECT h.seq_id, h.n, h.line_number, h.relpath, s.name, s.keywords,
                   4 * (instr(',' || coalesce(s.keywords, '') || ',', ',core,') > 0)
                   + 2 * (instr(',' || coalesce(s.keywords, '') || ',', ',nice,') > 0)
                   + (instr(',' || coalesce(s.keywords, '') || ',', ',easy,') > 0) AS popularity
            FROM bfile_search_hits h
            LEFT JOIN oeis_main.sequences s ON s.id = h.seq_id
            WHERE h.value = ? AND h.generation = ?
            ORDER BY popularity DESC, h.abs_n_digits, h.abs_n, h.negative DESC, h.seq_id
            LIMIT ?
        """
    else:
        sql = """
            SELECT seq_id, n, line_number, relpath, NULL AS name, NULL AS keywords, 0 AS popularity
            FROM bfile_search_hits
            WHERE value = ? AND generation = ?
            ORDER BY abs_n_digits, abs_n, negative DESC, seq_id
            LIMIT ?
        """
    rows = conn.execute(sql, (value, generation, limit)).fetchall()
    return [
        {
            "rank": rank,
            "id": str(row[0]),
            "n": int(row[1]),
            "name": row[4],
            "keywords": str(row[5]).split(",") if row[5] else [],
            "popularity": int(row[6]),
            "line": int(row[2]),
            "path": str(row[3]),
        }
        for rank, row in enumerate(rows, 1)
    ]


def search_bfile_index(
    db_path: Path,
    value: str,
    *,
    limit: int = 20,
    oeis_db: Path | None = Path("data/processed/oeis.db"),
    threads: int = 0,
    max_time_s: float | None = None,
    refresh_cache: bool = False,
) -> dict:
    db_path = Path(db_path)
    if not db_path.exists():
        raise FileNotFoundError(db_path)
    value_txt = str(int(str(value).strip()))
    limit = max(1, int(limit))

    with closing(sqlite3.connect(db_path)) as conn, conn:
        generation = int(_metadata(conn, "generation", "0") or 0)
        root = _metadata(conn, "files_root")
        if root is None or not (files_root := Path(root)).is_dir():
            raise FileNotFoundError(f"b-file corpus missing: {root}")
        if _metadata(conn, "value_search_revision") != _VALUE_SEARCH_REVISION:
            conn.execute("BEGIN IMMEDIATE")
            if _metadata(conn, "value_search_revision") != _VALUE_SEARCH_REVISION:
                conn.execute("DELETE FROM bfile_search_hits")
                conn.execute("DELETE FROM bfile_searches")
                conn.execute(
                    "INSERT OR REPLACE INTO bfile_meta(key, value) VALUES ('value_search_revision', ?)",
                    (_VALUE_SEARCH_REVISION,),
                )
        if refresh_cache:
            conn.execute("DELETE FROM bfile_search_hits WHERE value = ? AND generation = ?", (value_txt, generation))
            conn.execute("DELETE FROM bfile_searches WHERE value = ? AND generation = ?", (value_txt, generation))
        cached_row = conn.execute(
            "SELECT total, scan_seconds FROM bfile_searches WHERE value = ? AND generation = ?",
            (value_txt, generation),
        ).fetchone()
        cached = cached_row is not None
        if not cached:
            allowed = dict(conn.execute("SELECT relpath, seq_id FROM bfiles WHERE status = 'ok'"))

    if not cached:
        started = time.perf_counter()
        best = _scan_value_hits(files_root, int(value_txt), allowed, threads, max_time_s)
        scan_seconds = time.perf_counter() - started
        with closing(sqlite3.connect(db_path)) as conn, conn:
            conn.executemany(
                """
                INSERT OR REPLACE INTO bfile_search_hits(
                    value, generation, seq_id, n, abs_n, abs_n_digits, negative, line_number, relpath
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    (value_txt, generation, seq_id, str(n), str(abs(n)), len(str(abs(n))), int(n < 0), line_number, relpath)
                    for seq_id, (n, line_number, relpath) in best.items()
                ),
            )
            conn.execute(
                "INSERT OR REPLACE INTO bfile_searches(value, generation, total, scan_seconds, searched_utc) VALUES (?, ?, ?, ?, ?)",
                (value_txt, generation, len(best), scan_seconds, datetime.now(timezone.utc).isoformat()),
            )
        total = len(best)
    else:
        total, scan_seconds = int(cached_row[0]), float(cached_row[1])

    with closing(_read_only(db_path)) as conn:
        matches = _ranked_hits(conn, value_txt, generation, limit, oeis_db)
    return {
        "schema_version": 1,
        "value": value_txt,
        "total": total,
        "matches": matches,
        "limit": limit,
        "truncated": total > limit,
        "cached": cached,
        "scan_seconds": round(scan_seconds, 3),
        "generation": generation,
        "ranking": "OEIS core/nice/easy keywords, then smallest absolute b-file index",
        "semantics": "one best index per canonical b-file; auxiliary b-files are excluded",
    }


# Keep both tokens textual until needed: a b-file may contain very large integers
# unrelated to the window being tested.
_ROW_PATTERN = re.compile(rb"^\s*([+-]?[0-9]+)[ \t]+([+-]?[0-9]+)(?:\s|$)")
DEFAULT_BFILE_DB = Path("data/processed/bfiles.db")
DEFAULT_BFILE_ROOTS = (Path("data/raw/oeisdata/files"), Path("data/raw/bfiles"))


def _canonical_token(token: bytes) -> bytes:
    digits = token.lstrip(b"+-").lstrip(b"0")
    return (b"-" + digits if token.startswith(b"-") else digits) if digits else b"0"


def _bfile_rows(path: Path, should_stop: Callable[[], bool]) -> Iterator[tuple[int, bytes | None, int]]:
    """Yield indexed data rows, ignoring comments and rejecting conflicting adjacent duplicates."""
    previous: tuple[int, bytes | None, int] | None = None
    with path.open("rb") as source:
        for line_number, line in enumerate(source, 1):
            if should_stop():
                raise TimeoutError("b-file read timed out")
            match = _ROW_PATTERN.match(line)
            if not match:
                continue
            try:
                n = int(match[1])
            except ValueError:
                continue
            value = _canonical_token(match[2])
            if previous is not None and n == previous[0]:
                if value != previous[1]:
                    previous = n, None, previous[2]
                continue
            if previous is not None:
                yield previous
            previous = n, value, line_number
    if previous is not None:
        yield previous


def _read_only(db: Path) -> sqlite3.Connection:
    return sqlite3.connect(Path(db).resolve().as_uri() + "?mode=ro", uri=True)


class LocalBFiles:
    """Bounded, offline access to canonical b-files for specific A-numbers."""

    def __init__(
        self,
        *,
        manifest_db: Path | None = DEFAULT_BFILE_DB,
        files_roots: Sequence[Path] = DEFAULT_BFILE_ROOTS,
        should_stop: Callable[[], bool] | None = None,
    ):
        self.manifest_db = manifest_db
        self.files_roots = tuple(Path(root) for root in files_roots)
        self.should_stop = should_stop or (lambda: False)
        self._manifest_paths: dict[str, tuple[Path, Path] | None] = {}
        self._paths: dict[str, Path | None] = {}
        self._rows: dict[str, tuple[int, int, dict[int, int | None]]] = {}
        self._origins: dict[tuple[str, int | None, tuple[int, ...]], int | None] = {}

    def path(self, seq_id: str) -> Path | None:
        if seq_id not in self._paths:
            if not _SEQUENCE_ID.fullmatch(seq_id):
                return None
            if self.should_stop():
                raise TimeoutError("b-file lookup timed out")
            self.prefetch_paths((seq_id,))
            relpath = bfile_relpath(seq_id)
            candidates = [root / relpath for root in self.files_roots]
            if pair := self._manifest_paths[seq_id]:
                root, path = pair
                if path.resolve().is_relative_to(root):
                    candidates.insert(0, path)
            self._paths[seq_id] = next((p for p in candidates if p.is_file() and not _is_lfs_pointer(p)), None)
        return self._paths[seq_id]

    def prefetch_paths(self, seq_ids: Collection[str]) -> None:
        missing = list(dict.fromkeys(
            seq_id for seq_id in seq_ids if seq_id not in self._manifest_paths and _SEQUENCE_ID.fullmatch(seq_id)
        ))
        if not missing:
            return
        self._manifest_paths.update(dict.fromkeys(missing))
        if self.manifest_db is not None and Path(self.manifest_db).is_file():
            try:
                with closing(_read_only(Path(self.manifest_db))) as conn:
                    if root := _metadata(conn, "files_root"):
                        resolved_root = Path(root).resolve()
                        for start in range(0, len(missing), 500):
                            batch = missing[start:start + 500]
                            placeholders = ",".join("?" for _ in batch)
                            for seq_id, relpath in conn.execute(
                                f"SELECT seq_id, relpath FROM bfiles WHERE status = 'ok' AND seq_id IN ({placeholders})",
                                batch,
                            ):
                                self._manifest_paths[seq_id] = resolved_root, Path(root) / relpath
            except sqlite3.Error:
                pass  # A local file can still be used without a manifest.

    def _interval(self, seq_id: str, start: int, end: int) -> dict[int, int | None]:
        path = self.path(seq_id)
        if path is None:
            return {}
        previous = self._rows.get(seq_id)
        if previous is not None and previous[0] <= start and previous[1] >= end:
            return previous[2]
        values: dict[int, int | None] = {}
        try:
            with closing(_bfile_rows(path, self.should_stop)) as rows:
                for n, token, _line in rows:
                    if n >= end:
                        break
                    if n >= start:
                        try:
                            values[n] = int(token) if token is not None else None
                        except ValueError:
                            values[n] = None  # Outside Python's integer digit limit.
        except TimeoutError:
            raise
        except OSError:
            return {}
        self._rows[seq_id] = start, end, values
        return values

    def read(self, seq_id: str, *, start: int, count: int) -> list[int] | None:
        """Read up to count consecutive terms from an actual b-file index."""
        values = self._interval(seq_id, start, start + count)
        out: list[int] = []
        for n in range(start, start + count):
            value = values.get(n)
            if value is None:
                break
            out.append(value)
        return out or None

    def origin(self, seq_id: str, catalog_terms: Sequence[int], catalog_offset: int | None) -> int | None:
        """Return the b-file index corresponding to catalog position zero."""
        key = seq_id, catalog_offset, tuple(catalog_terms)
        if key not in self._origins:
            self._origins[key] = self._find_origin(seq_id, catalog_terms, catalog_offset)
        return self._origins[key]

    def _find_origin(self, seq_id: str, terms: Sequence[int], offset: int | None) -> int | None:
        path = self.path(seq_id)
        if path is None:
            return None
        if offset is None:
            if len(terms) < 3:
                return None
            try:
                with closing(_bfile_rows(path, self.should_stop)) as rows:
                    first = next(rows, None)
            except TimeoutError:
                raise
            except OSError:
                return None
            if first is None or self.read(seq_id, start=first[0], count=len(terms)) != list(terms):
                return None
            return first[0]
        if not terms:
            return None
        data = self._interval(seq_id, offset, offset + len(terms))
        overlap = False
        for n, term in enumerate(terms, offset):
            if n in data:
                if data[n] != term:
                    return None
                overlap = True
        return offset if overlap else None


def _window_positions(
    path: Path, tokens: Sequence[bytes], failure: Sequence[int], should_stop: Callable[[], bool]
) -> Iterator[tuple[int, int]]:
    """Independent KMP verifier used by external research scripts."""
    width = len(tokens)
    matched = 0
    previous_n: int | None = None
    lines = [0] * width
    with closing(_bfile_rows(path, should_stop)) as rows:
        for row, (n, value, line) in enumerate(rows):
            if previous_n is not None and n != previous_n + 1:
                matched = 0
            previous_n = n
            lines[row % width] = line
            while matched and value != tokens[matched]:
                matched = failure[matched - 1]
            if value == tokens[matched]:
                matched += 1
                if matched == width:
                    yield n - width + 1, lines[(row + 1) % width]
                    matched = failure[matched - 1]


def _window_anchor(conn: sqlite3.Connection, terms: Sequence[int], generation: int) -> tuple[int, int]:
    counts = Counter(terms)
    postings = {
        value: row[0]
        for value in counts
        if (row := conn.execute(
            "SELECT total FROM bfile_searches WHERE value = ? AND generation = ?", (str(value), generation)
        ).fetchone()) is not None
    }
    # File counts from the existing cache are useful for comparing known
    # anchors. Otherwise uncommon, large-magnitude terms are a cheap proxy.
    return min(
        enumerate(terms),
        key=lambda pair: (
            postings[pair[1]] if len(postings) == len(counts) else 0,
            -abs(pair[1]).bit_length(),
            counts[pair[1]],
            pair[0],
        ),
    )


# A prefilter may skip anything except a plain "short-index unsigned-value" row.
# Cover blank/index-only, missing value, and every nonstandard line, including
# oversized indices that Python may ignore. Only _bfile_rows decides validity.
_SKIP_LINES = (
    r"(?:(?:[0-9]*|[0-9]+ |"
    r"(?: |[0-9]{10}|[0-9]*[^0-9 \n]|[0-9]+ [0-9]*[^0-9\n])[^\n]*)\n)*"
)


def _window_pattern(terms: Sequence[int], anchor: int) -> str:
    # Keep the regex bounded for long queries. Allow repeated copies of a row
    # because the exact reader coalesces duplicate indices before matching.
    start = max(0, min(anchor - 3, len(terms) - 8))
    rows = [rf"[ \t\v\f\r]*[+-]?[0-9]+[ \t]+{_value_token(v)}\b" for v in terms[start:start + 8]]
    return "^" + "".join(rf"(?:{row}[^\n]*\n{_SKIP_LINES})+" for row in rows[:-1]) + rows[-1]


def _window_matcher(
    queries: Sequence[Sequence[int]],
) -> Callable[[Path, Callable[[], bool]], Iterator[tuple[int, int, int]]]:
    """Aho-Corasick over normalized tokens, sharing prefixes and suffix hits."""
    edges: list[dict[bytes, int]] = [{}]
    hits: list[list[int]] = [[]]
    for i, terms in enumerate(queries):
        state = 0
        for value in terms:
            child = edges[state].setdefault(str(value).encode("ascii"), len(edges))
            if child == len(edges):
                edges.append({})
                hits.append([])
            state = child
        hits[state].append(i)

    failure = [0] * len(edges)
    queue = deque(edges[0].values())
    while queue:
        parent = queue.popleft()
        for token, child in edges[parent].items():
            queue.append(child)
            state = failure[parent]
            while state and token not in edges[state]:
                state = failure[state]
            failure[child] = edges[state].get(token, 0)
            hits[child].extend(hits[failure[child]])

    width = max(map(len, queries))

    def positions(path: Path, should_stop: Callable[[], bool]) -> Iterator[tuple[int, int, int]]:
        state = 0
        previous = None
        lines = [0] * width
        for row, (n, value, line) in enumerate(_bfile_rows(path, should_stop)):
            if previous is not None and n != previous + 1:
                state = 0
            previous = n
            lines[row % width] = line
            while state and value not in edges[state]:
                state = failure[state]
            state = edges[state].get(value, 0)
            for i in hits[state]:
                length = len(queries[i])
                yield i, n - length + 1, lines[(row + 1 - length) % width]

    return positions


def search_bfile_windows(
    db_path: Path,
    terms: Sequence[int],
    *,
    oeis_db: Path | None = None,
    limit: int = 20,
    threads: int = 0,
    max_time_s: float | None = 120,
    exclude_ids: Collection[str] = (),
) -> dict:
    """Find every occurrence of an exact contiguous window in canonical b-files."""
    return search_bfile_windows_batch(
        db_path, [terms], oeis_db=oeis_db, limit=limit, threads=threads,
        max_time_s=max_time_s, exclude_ids=exclude_ids,
    )[0]


def search_bfile_windows_batch(
    db_path: Path,
    queries: Sequence[Sequence[int]],
    *,
    oeis_db: Path | None = None,
    limit: int = 20,
    threads: int = 0,
    max_time_s: float | None = 420,
    exclude_ids: Collection[str] = (),
) -> list[dict]:
    """Share a corpus pass and deadline, keeping counts and top hits per query."""
    if not queries or any(not terms or any(not isinstance(v, int) for v in terms) for terms in queries):
        raise ValueError("an exact window needs one or more integers")
    started = time.perf_counter()
    deadline = None if max_time_s is None else started + max_time_s
    limit = max(1, limit)
    excluded = frozenset(exclude_ids)

    def should_stop() -> bool:
        return deadline is not None and time.perf_counter() >= deadline

    with closing(_read_only(Path(db_path))) as conn:
        root = _metadata(conn, "files_root")
        if root is None or not (files_root := Path(root)).is_dir():
            raise FileNotFoundError(f"b-file corpus missing: {root}")
        generation = int(_metadata(conn, "generation", "0") or 0)
        anchors = [_window_anchor(conn, terms, generation) for terms in queries]
        patterns = dict.fromkeys(_window_pattern(terms, i) for terms, (i, _) in zip(queries, anchors))
        command = [
            "rg", "--no-config", "--text", "--files-with-matches", "--null", "--no-ignore", "--hidden",
            "--threads", str(max(0, threads)), "--iglob", _CANONICAL_GLOB,
            "--multiline", "--no-unicode", "--encoding", "none", "-f", "-", str(files_root),
        ]
        timeout = deadline - time.perf_counter() if deadline is not None else None
        try:
            process = subprocess.run(command, input="\n".join(patterns).encode("ascii"), capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError(f"b-file window search exceeded {max_time_s:g}s") from exc
        if process.returncode not in (0, 1):
            raise RuntimeError(os.fsdecode(process.stderr).strip() or f"ripgrep exited {process.returncode}")

        positions = _window_matcher(queries)
        totals = [0] * len(queries)
        heaps: list[list[tuple]] = [[] for _ in queries]
        select = "SELECT b.seq_id, b.relpath, NULL, NULL FROM bfiles b"
        if oeis_db and Path(oeis_db).is_file():
            conn.execute("ATTACH DATABASE ? AS catalog", (Path(oeis_db).resolve().as_uri() + "?mode=ro",))
            columns = {row[1] for row in conn.execute("PRAGMA catalog.table_info(sequences)")}
            if {"name", "keywords"} <= columns:
                select = """SELECT b.seq_id, b.relpath, s.name, s.keywords FROM bfiles b
                            LEFT JOIN catalog.sequences s ON s.id = b.seq_id"""

        paths = (
            Path(os.fsdecode(raw_path)).relative_to(files_root).as_posix()
            for raw_path in process.stdout.split(b"\0") if raw_path
        )
        while batch := list(islice(paths, 500)):
            if should_stop():
                raise TimeoutError(f"b-file window search exceeded {max_time_s:g}s")
            placeholders = ",".join("?" for _ in batch)
            rows = conn.execute(f"{select} WHERE b.status = 'ok' AND b.relpath IN ({placeholders})", batch)
            for seq_id, relpath, name, keywords_raw in rows:
                if seq_id in excluded:
                    continue
                keywords = keywords_raw.split(",") if keywords_raw else []
                popularity = sum(weight for term, weight in (("core", 4), ("nice", 2), ("easy", 1)) if term in keywords)
                for i, n, line in positions(files_root / relpath, should_stop):
                    totals[i] += 1
                    heap = heaps[i]
                    # Worst retained hit first; fixed-width A-numbers sort numerically.
                    score = popularity, -abs(n), -n, -int(seq_id[1:]), -line
                    if len(heap) == limit and score <= heap[0][0]:
                        continue
                    length = len(queries[i])
                    hit = {
                        "id": seq_id, "n": n, "start_index": n, "end_n": n + length - 1, "length": length,
                        "line": line, "path": relpath, "name": name, "keywords": keywords, "popularity": popularity,
                    }
                    if len(heap) < limit:
                        heapq.heappush(heap, (score, hit))
                    else:
                        heapq.heapreplace(heap, (score, hit))

    elapsed = round(time.perf_counter() - started, 3)
    return [
        {
            "schema_version": 1,
            "query": list(terms),
            "anchor": {"value": anchor, "query_index": index},
            "total": total,
            "matches": [dict(row, rank=r) for r, (_, row) in enumerate(sorted(heap, reverse=True), 1)],
            "limit": limit,
            "truncated": total > limit,
            "scan_seconds": elapsed,
            "generation": generation,
        }
        for terms, (index, anchor), total, heap in zip(queries, anchors, totals, heaps)
    ]
