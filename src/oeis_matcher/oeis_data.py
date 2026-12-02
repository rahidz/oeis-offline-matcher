"""
Parsing helpers for OEIS exported files.

The OEIS "stripped" format uses lines like:
  A000045 0,1,1,2,3,5,8,13,21

The "names" file uses:
  A000045 Fibonacci numbers
"""

from __future__ import annotations

import gzip
from collections.abc import Callable, Iterable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import TextIO

from .decimal_terms import parse_decimal
from .models import SequenceRecord

DEFAULT_MAX_TERMS = 128


def _open_maybe_gzip(path: Path) -> TextIO:
    if path.suffix == ".gz":
        return gzip.open(path, "rt", encoding="utf-8", newline="")
    return path.open("r", encoding="utf-8", newline="")


def parse_stripped_line(line: str, *, max_terms: int = DEFAULT_MAX_TERMS) -> SequenceRecord | None:
    """
    Parse a single stripped line into SequenceRecord.

    Returns None for non-entry lines and raises for invalid terms in an entry.
    """
    line = line.strip()
    if not line:
        return None

    # Expect "A123456 terms..."
    parts = line.split(maxsplit=1)
    if len(parts) != 2:
        return None

    seq_id, terms_part = parts
    if not seq_id.startswith("A") or not seq_id[1:].isdigit():
        return None

    # Official exports wrap the term list in commas. Interior empty tokens
    # are errors, not slots that can be dropped without changing the offset.
    terms_part = terms_part.removeprefix(",").removesuffix(",").strip()
    if not terms_part or max_terms <= 0:
        return None
    terms: list[int] = []
    for index, token in enumerate(terms_part.split(",", max_terms)[:max_terms], 1):
        try:
            terms.append(parse_decimal(token.strip()))
        except ValueError as exc:
            raise ValueError(f"{seq_id}: invalid stripped term {index}") from exc

    return SequenceRecord(id=seq_id, terms=terms, length=len(terms))


def parse_names_line(line: str) -> tuple[str, str] | None:
    """
    Parse a single names line into (id, title).
    """
    line = line.strip()
    if not line:
        return None

    parts = line.split(maxsplit=1)
    if len(parts) != 2:
        return None

    seq_id, title = parts
    if not seq_id.startswith("A") or not seq_id[1:].isdigit():
        return None

    return seq_id, title.strip()


def parse_keywords_line(line: str) -> tuple[str, list[str]] | None:
    """
    Parse a single keywords line of form 'A123456 nonn,easy,more'.
    """
    line = line.strip()
    if not line:
        return None
    parts = line.split(maxsplit=1)
    if len(parts) != 2:
        return None
    seq_id, kw_part = parts
    if not seq_id.startswith("A") or not seq_id[1:].isdigit():
        return None
    kws = [k.strip() for k in kw_part.split(",") if k.strip()]
    return seq_id, kws


def parse_offsets_line(line: str) -> tuple[str, tuple[int, int]] | None:
    """
    Parse a line like 'A000045 0,1' into (id, (0,1)).
    """
    line = line.strip()
    if not line:
        return None
    parts = line.split()
    if len(parts) < 2:
        return None
    seq_id, rest = parts[0], parts[1]
    if not seq_id.startswith("A") or not seq_id[1:].isdigit():
        return None
    nums = rest.split(",")
    try:
        first = int(nums[0])
        second = int(nums[1]) if len(nums) > 1 else 0
    except ValueError:
        return None
    return seq_id, (first, second)


def load_offsets(path: Path) -> dict[str, tuple[int, int]]:
    mapping: dict[str, tuple[int, int]] = {}
    with _open_maybe_gzip(path) as f:
        for line in f:
            parsed = parse_offsets_line(line)
            if parsed:
                seq_id, offs = parsed
                mapping[seq_id] = offs
    return mapping


def load_offsets_from_oeisdata(root: Path) -> dict[str, tuple[int, int]]:
    offsets_file = root / "seq" / "OFFSET"
    if offsets_file.exists():
        return load_offsets(offsets_file)
    return load_metadata_from_oeisdata(root)[1]


def parse_formula_line(line: str) -> tuple[str, str] | None:
    """
    Parse a FORMULA line like 'A000045 Fibonacci formula text...'.
    Returns (id, formula_text) or None.
    """
    line = line.strip()
    if not line or not line.startswith("A"):
        return None
    parts = line.split(maxsplit=1)
    if len(parts) != 2:
        return None
    seq_id, text = parts
    if not seq_id[1:].isdigit():
        return None
    return seq_id, text.strip()


def load_formulas(path: Path) -> dict[str, str]:
    """
    Load FORMULA entries into a mapping id -> combined text (joined with '\n' when multiple lines exist).
    """
    mapping: dict[str, list[str]] = {}
    with _open_maybe_gzip(path) as f:
        for line in f:
            parsed = parse_formula_line(line)
            if parsed:
                seq_id, text = parsed
                mapping.setdefault(seq_id, []).append(text)
    return {k: "\n".join(vs) for k, vs in mapping.items()}


def load_formulas_from_oeisdata(root: Path) -> dict[str, str]:
    formula_file = root / "seq" / "FORMULA"
    if formula_file.exists():
        return load_formulas(formula_file)
    return load_metadata_from_oeisdata(root)[2]


def load_stripped(path: Path, *, max_terms: int = DEFAULT_MAX_TERMS) -> Iterator[SequenceRecord]:
    """
    Stream SequenceRecord objects from a stripped file (plain or .gz).
    """
    with _open_maybe_gzip(path) as f:
        for line in f:
            record = parse_stripped_line(line, max_terms=max_terms)
            if record:
                yield record


def load_keywords_from_oeisdata(root: Path) -> dict[str, list[str]]:
    """Load keyword exports, or the mirror's actual per-entry %K records."""
    keywords_file = root / "seq" / "KEYWORDS"
    if keywords_file.exists():
        return load_keywords(keywords_file)
    return load_metadata_from_oeisdata(root)[0]


def iter_oeisdata_entries(root: Path) -> Iterator[tuple[str, list[str]]]:
    """Read entries in ID order without materializing the full path list."""
    for bucket in sorted((root / "seq").glob("A[0-9][0-9][0-9]")):
        for path in sorted(bucket.glob("A[0-9][0-9][0-9][0-9][0-9][0-9].seq")):
            with path.open(encoding="utf-8") as source:
                yield path.stem, source.readlines()


def load_metadata_from_oeisdata(
    root: Path,
    *,
    entry_callback: Callable[[str, list[str]], None] | None = None,
) -> tuple[dict[str, list[str]], dict[str, tuple[int, int]], dict[str, str]]:
    """Load keywords, offsets, and formulas in one deterministic mirror scan."""
    keywords: dict[str, list[str]] = {}
    offsets: dict[str, tuple[int, int]] = {}
    formula_lines: dict[str, list[str]] = {}
    seq_root = root / "seq"
    aggregate_paths = [seq_root / name for name in ("KEYWORDS", "OFFSET", "FORMULA")]

    # Official oeisdata mirrors contain .seq files, not these optional exports.
    if entry_callback is not None or not all(path.exists() for path in aggregate_paths):
        for seq_id, lines in iter_oeisdata_entries(root):
            if entry_callback is not None:
                entry_callback(seq_id, lines)
            for line in lines:
                if line.startswith("%K "):
                    parsed = parse_keywords_line(line[3:])
                    if parsed:
                        keywords[parsed[0]] = parsed[1]
                elif line.startswith("%O "):
                    parsed = parse_offsets_line(line[3:])
                    if parsed:
                        offsets[parsed[0]] = parsed[1]
                elif line.startswith("%F "):
                    parsed = parse_formula_line(line[3:])
                    if parsed:
                        formula_lines.setdefault(parsed[0], []).append(parsed[1])

    formulas = {seq_id: "\n".join(lines) for seq_id, lines in formula_lines.items()}
    if aggregate_paths[0].exists():
        keywords.update(load_keywords(aggregate_paths[0]))
    if aggregate_paths[1].exists():
        offsets.update(load_offsets(aggregate_paths[1]))
    if aggregate_paths[2].exists():
        formulas.update(load_formulas(aggregate_paths[2]))
    return keywords, offsets, formulas


def iter_names(path: Path) -> Iterator[tuple[str, str]]:
    with _open_maybe_gzip(path) as f:
        for line in f:
            if parsed := parse_names_line(line):
                yield parsed


def load_names(path: Path) -> dict[str, str]:
    """Load id -> title mapping from names file (plain or .gz)."""
    return dict(iter_names(path))


def load_keywords(path: Path) -> dict[str, list[str]]:
    """
    Load id -> list[keyword] mapping from keywords file (plain or .gz).
    """
    mapping: dict[str, list[str]] = {}
    with _open_maybe_gzip(path) as f:
        for line in f:
            parsed = parse_keywords_line(line)
            if parsed:
                seq_id, kws = parsed
                mapping[seq_id] = kws
    return mapping


def attach_titles(records: Iterable[SequenceRecord], titles: dict[str, str]) -> Iterator[SequenceRecord]:
    """
    Add names to records if available.
    """
    for rec in records:
        if rec.name is None and rec.id in titles:
            rec = replace(rec, name=titles[rec.id])
        yield rec


def attach_keywords(records: Iterable[SequenceRecord], keywords: dict[str, list[str]]) -> Iterator[SequenceRecord]:
    """
    Add keywords to records if available.
    """
    for rec in records:
        if rec.keywords is None and rec.id in keywords:
            rec = replace(rec, keywords=keywords[rec.id])
        yield rec


def attach_offsets(records: Iterable[SequenceRecord], offsets: dict[str, tuple[int, int]]) -> Iterator[SequenceRecord]:
    for rec in records:
        if rec.offset is None and rec.id in offsets:
            rec = replace(rec, offset=offsets[rec.id])
        yield rec


def attach_formulas(records: Iterable[SequenceRecord], formulas: dict[str, str]) -> Iterator[SequenceRecord]:
    for rec in records:
        if rec.id in formulas:
            rec = replace(rec, formula=formulas[rec.id], has_formula=True)
        yield rec


def attach_formula_flags(records: Iterable[SequenceRecord], flags: dict[str, bool]) -> Iterator[SequenceRecord]:
    for rec in records:
        hasf = flags.get(rec.id)
        if hasf:
            rec = replace(rec, has_formula=True)
        yield rec
