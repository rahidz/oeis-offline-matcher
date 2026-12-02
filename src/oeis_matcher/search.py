"""Offline catalog search. Filter first, rank the entire result set, then paginate."""
from __future__ import annotations

import heapq
import json
import re
import shlex
import sqlite3
import unicodedata
from collections import Counter
from contextlib import closing
from pathlib import Path

from .affine import affine_key
from .decimal_terms import format_decimal, parse_decimal
from .interestingness import SCORING_VERSION, score_sequence

RANKINGS = ("discovery", "notability", "balanced")
FIELDS = {"name": "s.name", "formula": "s.formula", "comment": "m.comments",
          "reference": "m.references_text", "link": "m.links", "related": "m.crossrefs"}
NUMBER_LIST = re.compile(r"[+-]?\d+(?:[\s,]+(?:[+-]?\d+|\?))*|\?(?:[\s,]+(?:[+-]?\d+|\?))*")


_TEXT_INDEX_VERSION = 1


def _fold(text: str | None) -> str:
    if not text:
        return ""
    if text.isascii():
        return text.lower()
    return "".join(c for c in unicodedata.normalize("NFKD", text).casefold()
                   if not unicodedata.combining(c))


def _tokens(query: str) -> list[str]:
    # Keep shell-style phrases and escapes, but treat editorial apostrophes
    # inside bare words (Euler's, Erdős') as literal text.
    out = []
    quote = ""
    escaped = False
    for i, ch in enumerate(query):
        if escaped:
            escaped = False
        elif ch == "\\" and quote != "'":
            escaped = True
        elif ch == quote:
            quote = ""
        elif not quote and ch in ('"', "'"):
            previous = query[i - 1] if i else " "
            after_negation = previous == "-" and (i == 1 or query[i - 2].isspace())
            if ch == "'" and not (previous.isspace() or previous == ":" or after_negation):
                out.append("\\")
            else:
                quote = ch
        out.append(ch)
    return shlex.split("".join(out))


def _where(query: str, *, fts: bool, prefix5: bool) -> tuple[str, list]:
    query = query.strip()
    if not query:
        raise ValueError("Enter a search query, or * to browse all sequences.")
    if query == "*":
        return "1", []
    if NUMBER_LIST.fullmatch(query):
        query = "terms:" + ",".join(query.replace(",", " ").split())
    tokens = _tokens(query)
    groups, clauses, params = [], [], []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        i += 1
        if token == "OR":
            if not clauses:
                raise ValueError("OR needs a query on each side.")
            groups.append(" AND ".join(clauses))
            clauses = []
            continue
        negate = token.startswith("-")
        if negate:
            token = token[1:]
        field, sep, value = token.partition(":")
        if sep:
            field = field.lower()
            if not value and i < len(tokens) and tokens[i] != "OR":
                value = tokens[i]
                i += 1
            if not value:
                raise ValueError(f"{field}: needs a value.")
        else:
            value = token
            field = "id" if re.fullmatch(r"[aA]\d{6}", value) else "text"
        if field in FIELDS or field == "text":
            value = _fold(value)
            if not value:
                clause = "0"
            elif fts and len(value) >= 3 and "\x00" not in value:
                # Trigram FTS preserves literal substrings, including punctuation
                # and phrases crossing word boundaries. unicode61 would not.
                column = "" if field == "text" else f"{field}:"
                clause = (
                    "s.id IN (SELECT i.id FROM search_text "
                    "JOIN search_text_ids i ON i.docid=search_text.rowid WHERE search_text MATCH ?)"
                )
                params.append(f'{column}"' + value.replace('"', '""') + '"')
            else:
                columns = list(FIELDS.values()) + ["s.id"] if field == "text" else [FIELDS[field]]
                clause = "(" + " OR ".join(f"instr(catalog_fold({col}),?)>0" for col in columns) + ")"
                params.extend([value] * len(columns))
        elif field == "id":
            ids = value.upper().split(",")
            if not all(re.fullmatch(r"A\d{6}", item) for item in ids):
                raise ValueError("id: expects A-numbers, optionally comma-separated.")
            clause = f"s.id IN ({','.join('?' for _ in ids)})"
            params.extend(ids)
        elif field == "keyword":
            tags = value.lower().split(",")
            if not all(re.fullmatch(r"[a-z]+", tag) for tag in tags):
                raise ValueError("keyword: expects tags, optionally comma-separated (all required).")
            clause = "(" + " AND ".join("instr(','||lower(coalesce(s.keywords,''))||',',?)>0" for _ in tags) + ")"
            params.extend(f",{tag}," for tag in tags)
        elif field in {"terms", "prefix"}:
            if not NUMBER_LIST.fullmatch(value):
                raise ValueError(f"{field}: expects comma-separated integers or ? wildcards.")
            terms = [format_decimal(parse_decimal(t)) if t != "?" else t for t in value.replace(",", " ").split()]
            first = terms[:5]
            if "?" in first:
                first = first[:first.index("?")]
            if field == "prefix" and prefix5 and first and not negate:
                key = ",".join(first)
                if len(first) == 5:
                    prefix_clause = "s.prefix5=?"
                    params.append(key)
                else:
                    prefix_clause = "(s.prefix5=? OR (s.prefix5>=? AND s.prefix5<?))"
                    params.extend((key, key + ",", key + ",\uffff"))
            else:
                prefix_clause = ""
            if prefix_clause and first == terms:
                clause = prefix_clause
            elif "?" in terms:
                pattern = ("^," if field == "prefix" else ",") + ",".join(
                    r"-?\d+" if t == "?" else re.escape(t) for t in terms
                ) + ","
                clause = "regexp(?, ','||s.terms||',')"
                params.append(pattern)
            else:
                clause = "instr(','||s.terms||',',?)" + ("=1" if field == "prefix" else ">0")
                params.append("," + ",".join(terms) + ",")
            if prefix_clause and clause != prefix_clause:
                clause = f"{prefix_clause} AND {clause}"
        elif field in {"minterms", "maxterms"}:
            if not value.isdigit():
                raise ValueError(f"{field}: expects a nonnegative integer.")
            clause = "s.length" + (">=?" if field == "minterms" else "<=?")
            params.append(int(value))
        elif field == "has" and value.lower() == "formula":
            clause = "coalesce(s.formula,'')<>''"
        else:
            raise ValueError(f"Unknown search field {field!r}. Use name, formula, comment, reference, link, related, id, keyword, terms, prefix, minterms, maxterms, or has:formula.")
        clauses.append(f"NOT ({clause})" if negate else clause)
    if not clauses:
        raise ValueError("OR needs a query on each side.")
    groups.append(" AND ".join(clauses))
    return " OR ".join(f"({group})" for group in groups), params


def _connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(Path(db_path).resolve().as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.create_function("catalog_fold", 1, _fold, deterministic=True)
    conn.create_function("regexp", 2, lambda pattern, text: bool(re.search(pattern, text)))
    return conn


def _catalog_tables(conn: sqlite3.Connection) -> set[str]:
    return {name for (name,) in conn.execute(
        "SELECT name FROM sqlite_schema WHERE name IN "
        "('search_metadata','search_profiles','search_catalog_state','search_text') AND type='table'"
    )}


def _source(enriched: bool) -> str:
    if enriched:
        return "sequences s LEFT JOIN search_metadata m ON m.id=s.id"
    return "sequences s LEFT JOIN (SELECT NULL id, NULL comments, NULL references_text, NULL links, NULL crossrefs, NULL inbound_links) m ON 0"


def _record(row: sqlite3.Row) -> dict:
    record = dict(row)
    record["terms"] = [parse_decimal(t) for t in record["terms"].split(",") if t]
    record["keywords"] = record["keywords"].split(",") if record["keywords"] is not None else None
    record["references"] = record.pop("references_text")
    return record


SELECT = "s.id,s.name,s.offset0,s.terms,s.keywords,s.formula,m.comments,m.references_text,m.links,m.crossrefs,m.inbound_links"


def _affine_key(terms: list[int]) -> tuple[int, ...] | None:
    if len(terms) < 16 or any(abs(t).bit_length() > 4096 for t in terms[:16]):
        return None
    return affine_key(terms[:16]) or (0,) * 15


def _affine_counts(conn: sqlite3.Connection) -> Counter:
    counts = Counter()
    for (text,) in conn.execute("SELECT terms FROM sequences"):
        key = _affine_key([parse_decimal(t) for t in text.split(",", 16)[:16] if t])
        if key is not None:
            counts[key] += 1
    return counts


def _score(record: dict, affine_counts: Counter | None) -> dict:
    key = _affine_key(record["terms"])
    if key is not None and affine_counts is not None:
        record["affine_prefix_relatives"] = affine_counts[key] - 1
        record["affine_prefix_terms"] = 16
    return score_sequence(record)


def _build_text_index(conn: sqlite3.Connection, source: str) -> bool:
    conn.execute("DROP TABLE IF EXISTS search_text")
    conn.execute("DROP TABLE IF EXISTS search_text_ids")
    fields = ",".join(FIELDS)
    try:
        conn.execute(f"""
            CREATE VIRTUAL TABLE search_text USING fts5(
                id, {fields}, tokenize='trigram case_sensitive 1', content='', columnsize=0
            )
        """)
    except sqlite3.OperationalError as exc:
        if "no such module: fts5" in str(exc) or "no such tokenizer: trigram" in str(exc):
            return False
        raise
    conn.execute("CREATE TABLE search_text_ids (docid INTEGER PRIMARY KEY, id TEXT NOT NULL)")
    conn.execute("INSERT INTO search_text_ids SELECT rowid,id FROM sequences")
    columns = ",".join(f"catalog_fold({col})" for col in FIELDS.values())
    conn.execute(f"""
        INSERT INTO search_text(rowid,id,{fields})
        SELECT s.rowid,catalog_fold(s.id),{columns} FROM {source}
    """)
    return True


def build_search_profiles(db_path: Path) -> dict:
    """Precompute rankings and the literal substring index in one snapshot."""
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.row_factory = sqlite3.Row
        conn.create_function("catalog_fold", 1, _fold, deterministic=True)
        conn.execute("BEGIN IMMEDIATE")
        enriched = "search_metadata" in _catalog_tables(conn)
        source = _source(enriched)
        affine_counts = _affine_counts(conn)
        conn.execute("CREATE TABLE IF NOT EXISTS search_profiles (id TEXT PRIMARY KEY, discovery REAL, notability REAL, balanced REAL, evidence TEXT, version TEXT)")
        conn.execute("DELETE FROM search_profiles")
        count = 0
        batch = []
        for row in conn.execute(f"SELECT {SELECT} FROM {source} ORDER BY s.id"):
            scores = _score(_record(row), affine_counts)
            batch.append((row["id"], *(scores[key] for key in RANKINGS), json.dumps(scores["evidence"], separators=(",", ":")), SCORING_VERSION))
            count += 1
            if len(batch) == 1000:
                conn.executemany("INSERT INTO search_profiles VALUES (?,?,?,?,?,?)", batch)
                batch.clear()
        conn.executemany("INSERT INTO search_profiles VALUES (?,?,?,?,?,?)", batch)
        for ranking in RANKINGS:
            conn.execute(f"CREATE INDEX IF NOT EXISTS search_rank_{ranking} ON search_profiles({ranking} DESC,id)")
        fts = _build_text_index(conn, source)
        conn.execute("CREATE TABLE IF NOT EXISTS search_catalog_state (scoring_version TEXT, text_version INTEGER)")
        conn.execute("DELETE FROM search_catalog_state")
        conn.execute("INSERT INTO search_catalog_state VALUES (?,?)", (SCORING_VERSION, _TEXT_INDEX_VERSION if fts else None))
        for table, prefix in (("sequences", "search_profiles"), ("search_metadata", "search_metadata")):
            if table == "search_metadata" and not enriched:
                continue
            for action in ("INSERT", "UPDATE", "DELETE"):
                trigger = f"{prefix}_{action.lower()}"
                conn.execute(f"DROP TRIGGER IF EXISTS {trigger}")
                # A single change can affect other entries through affine
                # crowding and inbound links; invalidate the complete snapshot.
                conn.execute(f"CREATE TRIGGER {trigger} AFTER {action} ON {table} BEGIN DELETE FROM search_catalog_state; END")
    return {"profiles": count, "enriched_metadata": enriched, "scoring_version": SCORING_VERSION}


def _index_state(conn: sqlite3.Connection, tables: set[str]) -> tuple[bool, bool]:
    if "search_catalog_state" in tables:
        state = conn.execute("SELECT scoring_version,text_version FROM search_catalog_state").fetchone()
        if state is None:
            return False, False
        return ("search_profiles" in tables and state[0] == SCORING_VERSION,
                "search_text" in tables and state[1] == _TEXT_INDEX_VERSION)
    if "search_profiles" in tables:
        # Legacy builders wrote all profiles in one transaction; mutations
        # removed all of them. A single row is enough to distinguish snapshots.
        row = conn.execute("SELECT version FROM search_profiles LIMIT 1").fetchone()
        return row is not None and row[0] == SCORING_VERSION, False
    return False, False

def _catalog_query(conn: sqlite3.Connection, query: str) -> tuple[str, str, list, bool, bool]:
    tables = _catalog_tables(conn)
    enriched = "search_metadata" in tables
    indexed, fts = _index_state(conn, tables)
    prefix5 = any(row[1] == "prefix5" for row in conn.execute("PRAGMA table_info(sequences)"))
    where, params = _where(query, fts=fts, prefix5=prefix5)
    return _source(enriched), where, params, enriched, indexed



def search_catalog(query: str, *, db_path: str | Path | None = None, rank: str = "balanced", limit: int = 20, offset: int = 0) -> dict:
    if rank not in RANKINGS:
        raise ValueError(f"rank must be one of {', '.join(RANKINGS)}")
    if not 1 <= limit <= 200 or offset < 0:
        raise ValueError("limit must be 1..200 and offset must be nonnegative")
    if db_path is None:
        from .config import load_config
        db_path = load_config()["paths"]["db"]
    with closing(_connect(Path(db_path))) as conn:
        conn.execute("BEGIN")
        source, where, params, enriched, indexed = _catalog_query(conn, query)
        if indexed:
            count_sql = "SELECT count(*) FROM sequences" if where == "1" else f"SELECT count(*) FROM {source} WHERE {where}"
            total = conn.execute(count_sql, params).fetchone()[0]
            rows = conn.execute(f"SELECT {SELECT},p.discovery,p.notability,p.balanced,p.evidence FROM {source} JOIN search_profiles p ON p.id=s.id WHERE {where} ORDER BY p.{rank} DESC,p.id LIMIT ? OFFSET ?", [*params, limit, offset])
            selected = []
            for row in rows:
                record = _record(row)
                record["evidence"] = json.loads(record["evidence"])
                selected.append(record)
        else:
            affine_counts = None
            total = 0

            def scored():
                nonlocal total, affine_counts
                for row in conn.execute(f"SELECT {SELECT} FROM {source} WHERE {where}", params):
                    total += 1
                    record = _record(row)
                    if affine_counts is None and _affine_key(record["terms"]) is not None:
                        affine_counts = _affine_counts(conn)
                    record.update(_score(record, affine_counts))
                    yield record

            selected = heapq.nsmallest(offset + limit, scored(), key=lambda r: (-r[rank], r["id"]))[offset:]
    results = []
    for position, record in enumerate(selected, offset + 1):
        results.append({key: record[key] for key in ("id", "name", "terms", "keywords", "formula", *RANKINGS, "evidence")})
        results[-1].update(score=record[rank], position=position)
    return {"query": query, "ranking": rank, "total": total, "offset": offset, "limit": limit, "results": results,
            "diagnostics": {"profiles_indexed": indexed, "enriched_metadata": enriched, "scoring_version": SCORING_VERSION,
                            "scope": "Stored catalog terms and available local metadata; scores are heuristics, not probabilities.",
                            "hint": None if indexed else "Run oeis search-index to precompute rankings for faster broad searches."}}
