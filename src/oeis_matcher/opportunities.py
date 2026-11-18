"""Bounded offline searches for specific, checkable OEIS research leads."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from contextlib import closing
from pathlib import Path

from .bfiles import DEFAULT_BFILE_ROOTS, LocalBFiles
from .config import load_config
from .search import SELECT, _connect, _record, _source, _where
from .serialization import SCHEMA_VERSION
from .transforms import (
    alternating_sign_transform,
    binomial_transform,
    diff_transform,
    inverse_binomial_transform,
    partial_sum_transform,
)

DEFAULT_OEISDATA = Path("data/raw/oeisdata")
DEFAULT_SCAN_LIMIT = 2000
KINDS = ("missing-formula", "missing-xref", "more-tail", "quasipolynomial")
TRANSFORMS = (diff_transform(), partial_sum_transform(), alternating_sign_transform(),
              binomial_transform(), inverse_binomial_transform())
TRANSFORM_MIN_TERMS = 16
TRANSFORM_FANOUT = 64
BFILE_MAX_HOLDOUT = 64
BFILE_MIN_HOLDOUT = 8
_ID = re.compile(r"\bA[0-9]{6}\b", re.IGNORECASE)
_RESIDUE_FORM = re.compile(
    r"\b(?:quasi[- ]?poly\w*|piecewise|residue class\w*|periodic|(?:least|minimal) period|mod\b|"
    r"[nmk]\s*(?:%|≡)|(?:even|odd)\s+[nmk]\b|[nmk]\s+(?:is\s+)?(?:even|odd)\b|"
    r"a\s*\(\s*(?:[2-9]\s*\*?\s*[nmk]|[nmk]\s*\*\s*[2-9]))"
    r"|\(\s*-1\s*\)\s*\^",
    re.IGNORECASE,
)
# Tables and decimal expansions can look structured as lists without being
# structured in their native index. Retired entries cannot be contributed to.
_USABLE = "".join(
    f" AND instr(','||coalesce(s.keywords,'')||',',',{keyword},')=0"
    for keyword in ("dead", "allocated", "recycled", "tabl", "tabf", "cons")
)
_SOURCE_FILTERS = {
    "missing-formula": "s.offset0 IS NOT NULL AND s.length >= 9 AND coalesce(s.has_formula,0)=0 AND trim(coalesce(s.formula,''))=''",
    "missing-xref": f"s.length >= {TRANSFORM_MIN_TERMS}",
    "more-tail": "s.offset0 IS NOT NULL AND s.length >= 9 AND instr(','||s.keywords||',',',more,')>0",
    "quasipolynomial": "s.offset0 IS NOT NULL AND s.length >= 12",
}
_FORMULA_FAMILIES = {
    "missing-formula": ("rational_ratio", "polynomial_recurrence"),
    "more-tail": ("rational_ratio", "polynomial_recurrence", "quasipolynomial"),
    "quasipolynomial": ("quasipolynomial",),
}


def _mirror_fields(root: Path, seq_id: str) -> dict[str, str] | None:
    fields: dict[str, list[str]] = {code: [] for code in ("C", "F", "Y")}
    seen = False
    try:
        with (root / "seq" / seq_id[:4] / (seq_id + ".seq")).open(encoding="utf-8") as source:
            for line in source:
                parts = line.split(maxsplit=2)
                if len(parts) == 3 and parts[1] == seq_id and parts[0].startswith("%"):
                    seen = True
                    if parts[0][1:] in fields:
                        fields[parts[0][1:]].append(parts[2].strip())
    except FileNotFoundError:
        return None
    return {code: "\n".join(lines) for code, lines in fields.items()} if seen else None


def _known_references(record: dict, oeisdata: Path) -> set[str] | None:
    crossrefs, comments, formula = (record[key] for key in ("crossrefs", "comments", "formula"))
    if crossrefs is None:
        mirror = _mirror_fields(oeisdata, record["id"])
        if mirror is None:
            return None
        crossrefs, comments = mirror["Y"], mirror["C"]
        formula = "\n".join((formula or "", mirror["F"]))
    # Do not suggest obvious relationships already stated outside %Y either.
    text = "\n".join(value for value in (record["name"], crossrefs, comments, formula) if value)
    return {item.upper() for item in _ID.findall(text)}


def _extend_terms(record: dict, bfiles: LocalBFiles) -> list[int]:
    terms, origin = record["terms"], record["offset0"]
    if origin is not None:
        known = bfiles.read(record["id"], start=origin, count=len(terms) + BFILE_MAX_HOLDOUT)
        if known and known[:len(terms)] == terms:
            return known
    return terms


def _transform_leads(conn, source: str, record: dict, oeisdata: Path, bfiles: LocalBFiles) -> Iterator[dict]:
    references = _known_references(record, oeisdata)
    terms = record["terms"]
    if references is None or any(abs(term).bit_length() > 4096 for term in terms):
        return
    for transform in TRANSFORMS:
        prefix = transform.apply(terms[:6])[:5]
        if len(set(prefix)) < 3:
            continue
        # Cheap, indexed seed; never count this lookup as validation.
        targets = conn.execute(
            f"SELECT {SELECT} FROM {source} WHERE s.prefix5=? AND s.length>=? AND s.id<>? "
            f"{_USABLE} ORDER BY s.id LIMIT ?",
            (",".join(map(str, prefix)), TRANSFORM_MIN_TERMS, record["id"], TRANSFORM_FANOUT),
        )
        transformed = None
        for row in targets:
            if row["id"] in references:
                continue
            target = _record(row)
            if transformed is None:
                transformed = transform.apply(terms)
            overlap = min(len(transformed), len(target["terms"]))
            values = transformed[:overlap]
            if overlap < TRANSFORM_MIN_TERMS or len(set(values)) < 6 or values != target["terms"][:overlap]:
                continue
            if all(a - b == terms[1] - terms[0] for a, b in zip(terms[1:overlap], terms)):
                continue  # A common arithmetic ramp is not a strong source fingerprint.
            # Filter affine/self-similar cases (e.g. differences of powers of 2).
            pivot = next((i for i in range(1, overlap) if terms[i] != terms[0]), None)
            if pivot is None or all((a - terms[0]) * (values[pivot] - values[0]) ==
                                    (b - values[0]) * (terms[pivot] - terms[0])
                                    for a, b in zip(terms, values)):
                continue
            backrefs = _known_references(target, oeisdata)
            if backrefs is None or record["id"] in backrefs:
                continue
            catalog_overlap = overlap
            source_terms = _extend_terms(record, bfiles)
            target_terms = _extend_terms(target, bfiles)
            overlap = min(len(source_terms) - (transform.name == "diff"), len(target_terms))
            if overlap > catalog_overlap:
                values = transform.apply(source_terms[:overlap + (transform.name == "diff")])[:overlap]
                if values != target_terms[:overlap]:
                    continue
            detail = f" ({overlap - catalog_overlap} beyond catalog overlap)" if overlap > catalog_overlap else ""
            yield {
                "related_id": target["id"], "related_name": target["name"],
                "reason": f"{transform.name} matches {target['id']} over {overlap} terms{detail}; neither entry references the other in the checked fields.",
                "evidence": {"transform": transform.name, "matched_terms": overlap,
                             "catalog_matched_terms": catalog_overlap,
                             "source_start_index": record["offset0"], "target_start_index": target["offset0"],
                             "source_terms_used": overlap + (transform.name == "diff"),
                             "checked_reference_fields": ["name", "comments", "formula", "crossrefs"]},
            }


def _substantive(model: dict) -> bool:
    if model["family"] == "quasipolynomial":
        return any(branch["degree"] >= 2 for branch in model["constituents"]) or (
            model["period"] > 1 and any(branch["degree"] for branch in model["constituents"])
        )
    if model["family"] == "rational_ratio":
        return len(model["numerator"]) > 1 or len(model["denominator"]) > 1
    return model["order"] >= 2


def _formula_lead(kind: str, record: dict, oeisdata: Path, bfiles, should_stop) -> dict | None:
    from .formulas import discover_formulas

    terms, origin = record["terms"], record["offset0"]
    formula = record["formula"] or ""
    if kind != "more-tail":
        mirror = _mirror_fields(oeisdata, record["id"])
        if mirror is None and not formula and record["has_formula"] != 0:
            return None  # A missing DB value does not establish an empty %F.
        if mirror:
            formula = "\n".join((formula, mirror["F"])).strip()
        if kind == "missing-formula" and formula:
            return None
        if kind == "quasipolynomial" and _RESIDUE_FORM.search(formula):
            return None

    observed = []
    if kind == "missing-formula":
        known = bfiles.read(record["id"], start=origin, count=len(terms) + BFILE_MAX_HOLDOUT)
        if not known or known[:len(terms)] != terms or len(known) < len(terms) + BFILE_MIN_HOLDOUT:
            return None
        observed = known[len(terms):]
    count = min(len(observed) + 5, BFILE_MAX_HOLDOUT)
    models = discover_formulas(
        terms, index_origin=origin, prediction_count=count, should_stop=should_stop, families=_FORMULA_FAMILIES[kind],
    )
    model = next((item for item in models if _substantive(item) and (
        kind != "quasipolynomial" or item["period"] > 1
    )), None)
    if model is None:
        return None
    next_index = origin + len(terms)
    evidence = {"catalog_start_index": origin, "catalog_terms": len(terms), "model": model,
                "catalog_holdout_terms": model["validation"]["holdout_passed"]}
    next_predictions = model["predictions"][:5]
    if kind == "missing-formula":
        # The formula choice is frozen before reading the b-file; don't pick
        # another fitted family or trim the test window if any prediction fails.
        if model["predictions"][:len(observed)] != observed:
            return None
        evidence.update(bfile_start_index=next_index, bfile_holdout_terms=len(observed), formula_field="empty")
        next_index += len(observed)
        next_predictions = model["predictions"][len(observed):len(observed) + 5]
        reason = f"Empty formula field; the model predicts {len(observed)} additional local b-file terms."
    elif kind == "more-tail":
        reason = f"Tagged more; the model predicts all {evidence['catalog_holdout_terms']} held-out catalog terms."
    else:
        evidence["formula_field"] = "no explicit residue-form markers detected" if formula else "empty"
        reason = (f"Period-{model['period']} fit; " + ("no explicit residue-class form detected in the formula field."
                  if formula else "the formula field is empty."))

    evidence["next_index"] = next_index
    # Separate prospective predictions from known b-file verification. The
    # model itself is kept intact so each verified prediction can be replayed.
    evidence["next_terms"] = next_predictions
    return {"reason": reason, "formula": model["formula"], "evidence": evidence}


def _rank(lead: dict) -> tuple[int, int, str]:
    evidence = lead["evidence"]
    return (-evidence.get("bfile_holdout_terms", evidence.get("matched_terms", evidence.get("catalog_holdout_terms", 0))),
            -evidence.get("catalog_terms", 0), lead["id"])


def research_opportunities(
    query: str = "*", *, db_path: str | Path | None = None, kind: str = "all", limit: int = 3,
    scan_limit: int = DEFAULT_SCAN_LIMIT, before: str | None = None, oeisdata: str | Path = DEFAULT_OEISDATA,
    should_stop: Callable[[], bool] | None = None,
) -> dict:
    """Shortlist concrete leads from a bounded newest-first batch per kind."""
    if kind not in (*KINDS, "all"):
        raise ValueError(f"kind must be one of all, {', '.join(KINDS)}")
    if not (1 <= limit <= 50 and 1 <= scan_limit <= 10_000):
        raise ValueError("limit must be 1..50 and scan_limit must be 1..10000")
    if before is not None and not _ID.fullmatch(before):
        raise ValueError("before must be an A-number")
    where, params = _where(query)
    oeisdata = Path(oeisdata)
    db_path = Path(db_path or load_config()["paths"]["db"])
    result = {
        "schema_version": SCHEMA_VERSION, "query": query, "kind": kind, "limit": limit, "results": [],
        "diagnostics": {"scans": {}, "scope": "Exact checks on local finite data; leads are not proofs or novelty claims."},
    }
    with closing(_connect(db_path)) as conn:
        conn.execute("BEGIN")
        source, _ = _source(conn)
        roots = DEFAULT_BFILE_ROOTS if oeisdata == DEFAULT_OEISDATA else (oeisdata / "files",)
        bfiles = LocalBFiles(manifest_db=None, files_roots=roots, should_stop=should_stop)
        for current in KINDS if kind == "all" else (kind,):
            rows = conn.execute(
                f"SELECT {SELECT},s.has_formula FROM {source} WHERE ({where}) AND ({_SOURCE_FILTERS[current]})"
                f"{_USABLE} AND s.id<? ORDER BY s.id DESC LIMIT ?",
                [*params, before.upper() if before else "B", scan_limit + 1],
            )
            leads = []
            pairs = set()
            scanned = 0
            last = None
            for row in rows:
                if scanned == scan_limit or (should_stop is not None and should_stop()):
                    break
                record = _record(row)
                if current == "missing-xref":
                    matches = sorted(_transform_leads(conn, source, record, oeisdata, bfiles),
                                     key=lambda m: -m["evidence"]["matched_terms"])
                    for match in matches:
                        pair = tuple(sorted((record["id"], match["related_id"])))
                        if pair not in pairs:
                            pairs.add(pair)
                            break
                    else:
                        match = None
                else:
                    match = _formula_lead(current, record, oeisdata, bfiles, should_stop)
                if should_stop is not None and should_stop():
                    break
                scanned += 1
                last = row["id"]
                if match:
                    leads.append({"kind": current, "id": record["id"], "name": record["name"], **match})
            else:
                last = None  # The filter was exhausted; there is no next batch.
            result["results"].extend(sorted(leads, key=_rank)[:limit])
            result["diagnostics"]["scans"][current] = {"scanned": scanned, "next_before": last, "found": len(leads)}
    return result
