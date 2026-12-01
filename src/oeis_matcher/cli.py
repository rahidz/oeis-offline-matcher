from __future__ import annotations

import argparse
import json
import sys
import sqlite3
from pathlib import Path
import math
import os
import shlex
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from fractions import Fraction

PRESETS = {
    "fast": {
        "max_depth": 1,
        "limit": 5,
        "tlimit": 5,
        "scale_values": "-2,-1,2",
        "shift_values": "1",
        "beta_values": "",
        "decimate": "",
        "extra_transforms": "",
        "similar": 0,
        "combos": 0,
        "transform_min_score": 0.0,
        "transform_max_complexity": None,
        "combo_candidates": 20,
        "combo_coeffs": "-2,-1,1,2",
        "combo_max_shift": 0,
        "combo_max_checks": 100000,
        "combo_max_time": 2.0,
        "transform_max_time": 2.0,
        "exact_max_time": 2.0,
        "similarity_max_time": 1.0,
        "candidate_max_time": 1.0,
        "combo_candidate_max_time": 1.0,
        "total_max_time": 10.0,
        # combo subcommand aliases
        "coeffs": "-2,-1,1,2",
        "candidates": 20,
        "max_shift": 0,
        "max_shift_back": 0,
        "max_checks": 100000,
        "max_time": 2.0,
        "triples": 0,
        "triple_candidates": 15,
        "triple_max_checks": 120000,
        "triple_max_time": 2.0,
        "combo_unfiltered": False,
        "combo_expanded": False,
        "combo_expanded_max_time": 0.0,
        "combo_expanded_anchors": 0,
        "modclass": 0,
        "modclass_moduli": "2,3",
        "modclass_max_time": 0.0,
        # combo subcommand expanded triple/pair fallback
        "expanded": False,
        "expanded_max_time": 0.0,
        "expanded_anchors": 0,
        "stream": False,
    },
    "deep": {
        "max_depth": 2,
        "limit": 15,
        "tlimit": 60,
        "scale_values": "-4,-3,-2,-1,2,3,4",
        "shift_values": "1,2,3",
        "beta_values": "-1,1",
        "decimate": "2,3:1",
        "extra_transforms": "diff2,cumprod,reverse,evenodd,movsum2,binomial,movsum3",
        "similar": 10,
        "combos": 10,
        "transform_min_score": 0.6,
        "transform_max_complexity": 5.5,
        "combo_candidates": 60,
        "combo_coeffs": "-3,-2,-1,1,2,3",
        "combo_max_shift": 2,
        "combo_max_checks": 400000,
        "combo_max_time": 30.0,
        "transform_max_time": 30.0,
        "exact_max_time": 10.0,
        "similarity_max_time": 10.0,
        "candidate_max_time": 15.0,
        "combo_candidate_max_time": 15.0,
        "total_max_time": 120.0,
        # combo subcommand aliases
        "coeffs": "-3,-2,-1,1,2,3",
        "candidates": 60,
        "max_shift": 2,
        "max_shift_back": 0,
        "max_checks": 400000,
        "max_time": 30.0,
        "triples": 4,
        "triple_candidates": 30,
        "triple_max_checks": 350000,
        "triple_max_time": 30.0,
        "combo_unfiltered": False,
        "combo_expanded": False,
        "combo_expanded_max_time": 0.0,
        "combo_expanded_anchors": 0,
        "modclass": 0,
        "modclass_moduli": "2,3",
        "modclass_max_time": 0.0,
        # combo subcommand expanded triple/pair fallback
        "expanded": False,
        "expanded_max_time": 0.0,
        "expanded_anchors": 0,
        "stream": False,
    },
    "max": {
        # “Find all the things”: wide transform search + combos/triples, generous caps and long timeouts.
        "max_depth": 2,
        "limit": 25,
        "tlimit": 80,
        "scale_values": "-5,-4,-3,-2,-1,2,3,4,5",
        "shift_values": "-1,1,2,3,4",
        "beta_values": "-3,-2,-1,1,2,3",
        "decimate": "2,3:1,4:1",
        "extra_transforms": (
            "diff2,cumprod,altsign,reverse,evenodd,movsum2,movsum3,movsum4,"
            "binomial,invbinomial,euler,eulerogf,inveulerogf,stirling1,stirling2,"
            "invstirling1,invstirling2,ogfinv,seriesrev,mobius,digitsum10,popcount,"
            "mod2,xorindex,rle,rledec,concat,log2,loge,exp2,omega,bigomega,tau,sigma,"
            "phi,v2,vp3,vp5,lpf,gpf,rad,squarefree,liouville,ratioint,indexsquare,"
            "primeindex,indexpow2,indexfactorial,indextri,indexfib,indexpowk3,indexpowk4"
        ),
        "similar": 20,
        "combos": 20,
        "transform_min_score": 0.8,
        "transform_max_complexity": 7.0,
        "combo_candidates": 250,
        "combo_coeffs": "-5,-4,-3,-2,-1,1,2,3,4,5",
        "combo_max_shift": 5,
        # Allow a small amount of backward shift for combo discovery (enables
        # identities like Lucas from shifted Fibonacci without exploding search).
        "combo_max_shift_back": 1,
        "combo_max_checks": 2_000_000,
        "combo_max_time": 1800.0,
        "transform_max_time": 1800.0,
        "exact_max_time": 120.0,
        "similarity_max_time": 180.0,
        "candidate_max_time": 300.0,
        "combo_candidate_max_time": 300.0,
        "total_max_time": 3600.0,
        # combo subcommand aliases
        "coeffs": "-5,-4,-3,-2,-1,1,2,3,4,5",
        "candidates": 250,
        "max_shift": 5,
        "max_shift_back": 1,
        "max_checks": 2_000_000,
        "max_time": 1800.0,
        "triples": 10,
        "triple_candidates": 200,
        "triple_max_checks": 2_000_000,
        "triple_max_time": 1800.0,
        # Enable per-component transforms in combo/pointwise/convolution searches.
        # This is still bounded by time/check caps and tends to surface useful
        # “explain the sequence” decompositions.
        "component_transforms": "id,diff,partial_sum",
        "combo_component_transforms": "id,diff,partial_sum",
        # For combinations, also try an expanded (DB-wide prefix index) triple search.
        # This is slower than the normal candidate-pool approach but catches cases where
        # components don't resemble the query.
        "combo_unfiltered": True,
        "combo_expanded": True,
        "combo_expanded_max_time": 1800.0,
        "combo_expanded_anchors": 800,
        # Mod-class (interleave) decompositions a(mn+r)=X_r(n+s_r).
        "modclass": 10,
        "modclass_moduli": "2,3",
        "modclass_max_time": 3.0,
        # Optional symbolic/numeric candidate discovery (combo/analyze).
        "discovery": True,
        "discovery_limit": 16,
        "discovery_max_time": 3.0,
        "discovery_tools": "sympy",
        "combo_discovery": True,
        "combo_discovery_limit": 16,
        "combo_discovery_max_time": 3.0,
        "combo_discovery_tools": "sympy",
        "wide_prefilter": True,
        "combo_wide_prefilter": True,
        # combo subcommand expanded triple/pair fallback
        "expanded": True,
        "expanded_max_time": 1800.0,
        "expanded_anchors": 800,
        "stream": True,
        # Pointwise + convolution combo search (analyze pipeline)
        "pointwise_ops": "mul,gcd,lcm",
        "pointwise_limit": 10,
        "convolution_ops": "cauchy,dirichlet",
        "convolution_limit": 5,
    },
}


def _warn_if_db_missing_indexes(db_path: Path, *, as_json: bool) -> None:
    """
    Lightweight CLI hint to help users speed up older DBs.

    This does not create indexes automatically; it only suggests running:
      oeis optimize-db --db <path>
    """
    if as_json:
        return
    db = Path(db_path)
    if not db.exists():
        return
    try:
        from .storage import missing_recommended_indexes

        missing = missing_recommended_indexes(db)
    except Exception:
        return
    if not missing:
        return
    shown = ", ".join(missing[:4])
    extra = "" if len(missing) <= 4 else f", ... (+{len(missing) - 4} more)"
    print(
        f"Tip: DB is missing recommended index(es) ({shown}{extra}). "
        f"Run: oeis optimize-db --db {db}",
        file=sys.stderr,
    )


def _warn_if_data_stale(
    *,
    stripped_path: Path,
    names_path: Path,
    keywords_path: Path,
    db_path: Path,
    metadata_path: Path,
    max_age_days: float,
    warn_on_stale: bool,
    as_json: bool,
) -> None:
    if as_json or not warn_on_stale:
        return
    try:
        report = build_status_report(
            stripped_path=Path(stripped_path),
            names_path=Path(names_path),
            keywords_path=Path(keywords_path),
            db_path=Path(db_path),
            metadata_path=Path(metadata_path),
            max_age_days=float(max_age_days),
            include_db_checks=False,
        )
    except Exception:
        return
    freshness = report.get("freshness") or {}
    if not bool(freshness.get("is_stale")):
        return
    age_days = freshness.get("age_days")
    age_txt = f"{float(age_days):.1f} days" if age_days is not None else "unknown age"
    last_sync = freshness.get("last_sync_utc") or "unknown"
    print(
        f"Warning: local OEIS snapshot is stale ({age_txt}; last sync: {last_sync}). "
        f"Run: oeis status --refresh-if-stale",
        file=sys.stderr,
    )


def _apply_preset(args, preset_name: str):
    preset = PRESETS.get(preset_name)
    if not preset:
        return args
    for key, val in preset.items():
        if hasattr(args, key):
            setattr(args, key, val)
    return args


def _expand_preset_argv(argv: list[str]) -> list[str]:
    """
    Expand `--preset NAME` into explicit flags inserted before user flags.

    This makes presets act like "defaults": the preset values are applied,
    but any explicit flags the user passed later in argv will override them
    (argparse uses the last occurrence for most options).
    """
    if not argv:
        return argv
    cmd = argv[0]
    if cmd.startswith("-"):
        return argv

    preset_name: str | None = None
    for i, tok in enumerate(argv):
        if tok.startswith("--preset="):
            preset_name = tok.partition("=")[2]
            break
        if tok == "--preset" and i + 1 < len(argv):
            preset_name = argv[i + 1]
            break
    if not preset_name:
        return argv
    preset = PRESETS.get(preset_name)
    if not preset:
        return argv
    # Only expand presets for subcommands that advertise them.
    if cmd not in {"match", "tsearch", "combo", "analyze"}:
        return argv

    # Build option strings for the specific subcommand by looking up its parser.
    # We rely on `main()` calling this after building the parser/subparsers and
    # attaching `_SUBPARSER_CHOICES`.
    choices = globals().get("_SUBPARSER_CHOICES")
    if not isinstance(choices, dict):
        return argv
    subparser = choices.get(cmd)
    if subparser is None:
        return argv

    dest_to_actions: dict[str, list[argparse.Action]] = {}
    for action in getattr(subparser, "_actions", []):
        if not getattr(action, "option_strings", []):
            continue
        dest_to_actions.setdefault(action.dest, []).append(action)

    def _best_action_for(dest: str, val: object | None) -> argparse.Action | None:
        actions = dest_to_actions.get(dest)
        if not actions:
            return None
        if val is True:
            true_actions = [a for a in actions if isinstance(a, argparse._StoreTrueAction)]
            if true_actions:
                return max(true_actions, key=lambda a: max(len(s) for s in a.option_strings))
        if val is False:
            false_actions = [a for a in actions if isinstance(a, argparse._StoreFalseAction)]
            if false_actions:
                return max(false_actions, key=lambda a: max(len(s) for s in a.option_strings))
        return max(actions, key=lambda a: max(len(s) for s in a.option_strings))

    def _flag_for(dest: str, val: object | None) -> str | None:
        action = _best_action_for(dest, val)
        if not action:
            return None
        opts = list(action.option_strings)
        if isinstance(action, argparse.BooleanOptionalAction):
            if val is True:
                pos = [o for o in opts if not o.startswith("--no-")]
                if pos:
                    return max(pos, key=len)
            if val is False:
                neg = [o for o in opts if o.startswith("--no-")]
                if neg:
                    return max(neg, key=len)
        # Prefer the longest (typically the most descriptive).
        return max(opts, key=len) if opts else None

    expanded: list[str] = []

    # Command-specific aliasing:
    # - presets use `tlimit` for transform matches, but the `tsearch` subcommand uses `--limit`.
    if cmd == "tsearch" and "tlimit" in preset:
        flag = _flag_for("limit", preset.get("tlimit"))
        if flag:
            expanded.extend([flag, str(preset["tlimit"])])

    for key, val in preset.items():
        action = _best_action_for(key, val)
        flag = _flag_for(key, val)
        if not flag or not action:
            continue

        # Store-true/false options are represented by a flag with no value.
        if isinstance(action, argparse._StoreTrueAction):
            if bool(val):
                expanded.append(flag)
            continue
        if isinstance(action, argparse._StoreFalseAction):
            # Flag presence sets False; only include if preset wants False.
            if val is False:
                expanded.append(flag)
            continue
        if isinstance(action, argparse.BooleanOptionalAction):
            if val is True or val is False:
                expanded.append(flag)
            continue

        # Avoid overriding the tsearch limit twice; the tlimit->limit mapping above wins.
        if cmd == "tsearch" and key == "limit" and "tlimit" in preset:
            continue

        if val is None:
            continue
        val_txt = str(val)
        # If the value looks like an option (starts with "-"), argparse may treat it
        # as another flag (e.g. "-5,-4,..." is not a valid negative number), so use
        # the `--opt=value` form to disambiguate.
        if val_txt.startswith("-"):
            expanded.append(f"{flag}={val_txt}")
        else:
            expanded.extend([flag, val_txt])

    # Insert right after the subcommand token so flags bind to that subparser.
    return [cmd] + expanded + argv[1:]


_SEARCH_CMDS = {"match", "tsearch", "combo", "analyze"}
_PROFILE_BY_FLAG = {"--fast": "fast", "--deep": "deep", "--max": "max"}
def _rewrite_search_argv(argv: list[str]) -> tuple[list[str], str | None]:
    """
    Map the concise profile flags to the existing preset machinery.

    Advanced flags remain accepted even though normal help keeps them hidden.
    """
    if not argv:
        return argv, None
    cmd = argv[0]
    if cmd not in _SEARCH_CMDS:
        return argv, None
    if any(tok in {"-h", "--help", "--help-advanced"} for tok in argv[1:]):
        return argv, None

    out: list[str] = []
    profile: str | None = None
    for tok in argv:
        if tok in _PROFILE_BY_FLAG:
            p = _PROFILE_BY_FLAG[tok]
            if profile is not None and profile != p:
                return argv, "Choose only one profile: use exactly one of --fast, --deep, --max."
            profile = p
            continue
        out.append(tok)

    has_named_preset = "--preset" in out or any(tok.startswith("--preset=") for tok in out)
    if profile is not None and has_named_preset:
        return argv, "Choose one profile form: use --fast/--deep/--max or --preset NAME, not both."
    if not has_named_preset:
        out[1:1] = ["--preset", profile or "deep"]
    return out, None


def _apply_time_cap_overrides(args) -> None:
    """
    Map the top-level `--time-cap` knob onto existing per-command budget knobs.
    """
    cap = getattr(args, "time_cap", None)
    if cap is None:
        return
    try:
        cap_val = max(0.0, float(cap))
    except (TypeError, ValueError):
        return
    if args.cmd == "tsearch":
        cur = getattr(args, "max_time", None)
        args.max_time = cap_val if cur is None else min(float(cur), cap_val)
        return
    if args.cmd in {"combo", "analyze"}:
        cur = getattr(args, "total_max_time", None)
        args.total_max_time = cap_val if cur is None else min(float(cur), cap_val)


def _suppress_advanced_search_flags(parser, keep: set[str]) -> None:
    """
    Keep search help concise by showing only a small, preset-first surface.
    """
    for action in getattr(parser, "_actions", []):
        opts = list(getattr(action, "option_strings", []))
        if not opts:
            continue
        if action.dest == "help":
            continue
        if any(opt in keep for opt in opts):
            continue
        action.help = argparse.SUPPRESS


def _choose_snippet_len(query_terms: list[int | None], show_terms: int | None) -> int | None:
    if show_terms is not None:
        return show_terms
    if not query_terms:
        return None
    return min(len(query_terms), 20)


def _fmt_terms(terms: list[int] | None, limit: int = 20) -> str:
    if not terms:
        return ""
    clipped = terms[:limit]
    txt = ",".join(str(t) for t in clipped)
    if len(terms) > limit:
        txt += ",…"
    return txt


def _fmt_formula(text: str | None, max_len: int = 200) -> str:
    if not text:
        return ""
    clean = text.replace("\n", " ")
    if len(clean) > max_len:
        clean = clean[: max_len - 1] + "…"
    return clean


def _fmt_match_evidence(evidence: MatchEvidence | None) -> str:
    if evidence is None:
        return ""
    if evidence["comparison_space"] == "transformed_query":
        out = f" {evidence['compared_terms']} transformed terms checked from {evidence['query_terms']} supplied"
    else:
        out = f" checked={evidence['checked_terms']}/{evidence['query_terms']}"
    out += f" {evidence['agreement']}"
    if "first_disagreement" in evidence:
        out += f" first mismatch at index {evidence['first_disagreement']} (0-based)"
    if evidence.get("holdout_terms"):
        out += (
            f" holdout={evidence['holdout_matched']}/{evidence['holdout_terms']} exact"
            f" (fit={evidence['fit_terms']})"
        )
    return out


def _fmt_similarity_line(row: dict) -> str:
    return (
        f"  {row['id']}{_fmt_match_evidence(row.get('evidence'))}"
        f" corr={row['corr']:.3f} mse={row['mse']:.3g} "
        f"scale={row['scale']:.3g} offset={row['offset']:.3g} - {row['name']}"
    )


def _fmt_combo_line(match: CombinationMatch, *, show_coeffs: bool = False) -> str:
    names = [f"{seq_id}{' - ' + name if name else ''}" for seq_id, name in zip(match.ids, match.names)]
    coeffs = f" coeffs={','.join(_fmt_coeff_json(c) for c in match.coeffs)}" if show_coeffs else ""
    terms = ""
    if match.component_terms:
        terms = "".join(f" terms{i + 1}={_fmt_terms(values)}" for i, values in enumerate(match.component_terms))
    if match.combined_terms:
        terms += f" result={_fmt_terms(match.combined_terms)}"
    return (
        f"  {match.expression} len={match.length}{_fmt_match_evidence(match.evidence)}"
        f"{coeffs} score={match.score:.2f} [{'; '.join(names)}]{terms}"
    )


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _json_compatible(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _json_compatible(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_compatible(v) for v in value]
    return str(value)


def _db_marker(path: Path) -> dict:
    p = Path(path)
    marker = {"path": str(p)}
    if not p.exists():
        marker.update({"exists": False, "bytes": None, "mtime_ns": None})
        return marker
    st = p.stat()
    marker.update(
        {
            "exists": True,
            "bytes": int(st.st_size),
            "mtime_ns": int(getattr(st, "st_mtime_ns", int(st.st_mtime * 1_000_000_000))),
        }
    )
    return marker


def _checkpoint_context(args, *, query_terms: list[int | None], db_path: Path) -> dict:
    ignored = {
        "checkpoint",
        "resume",
        "as_json",
        "stream",
        "timings",
        "time_cap",
    }
    arg_ctx: dict[str, object] = {}
    for key, val in vars(args).items():
        if key in ignored:
            continue
        # Allow resume runs to use different time budgets while keeping all
        # other search-shaping options fixed.
        if key.endswith("_max_time"):
            continue
        arg_ctx[key] = _json_compatible(val)
    return {
        "cmd": "analyze",
        "cursor_format": 1,
        "query_terms": list(query_terms),
        "db": _db_marker(db_path),
        "args": arg_ctx,
    }


def _read_checkpoint(path: Path) -> dict | None:
    try:
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def _write_checkpoint(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, sort_keys=True)
    os.replace(tmp, path)


def _new_checkpoint(context: dict) -> dict:
    now = _utc_now_iso()
    return {
        "schema_version": 1,
        "created_utc": now,
        "updated_utc": now,
        "context": context,
        "stages": {},
    }


def _checkpoint_compatible(state: dict, *, context: dict) -> bool:
    return int(state.get("schema_version") or 0) == 1 and (state.get("context") == context)


def _checkpoint_get(state: dict | None, stage: str) -> dict | None:
    if not state:
        return None
    stages = state.get("stages")
    if not isinstance(stages, dict):
        return None
    entry = stages.get(stage)
    return entry if isinstance(entry, dict) else None


def _checkpoint_put(state: dict | None, stage: str, payload: dict) -> None:
    if not state:
        return
    stages = state.setdefault("stages", {})
    if not isinstance(stages, dict):
        return
    stages[stage] = payload
    state["updated_utc"] = _utc_now_iso()


def _matches_to_checkpoint(matches: list) -> list[dict]:
    return [asdict(m) for m in matches]


def _matches_from_checkpoint(rows: list[dict]) -> list:
    out: list[Match] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            if row.get("seq_offset") is not None:
                row = {**row, "seq_offset": tuple(row["seq_offset"])}
            out.append(Match(**row))
        except TypeError:
            continue
    return out


def _coeff_from_json(value):
    s = str(value)
    if "/" in s:
        num, den = s.split("/", 1)
        try:
            return Fraction(int(num), int(den))
        except (TypeError, ValueError, ZeroDivisionError):
            pass
    try:
        return int(s)
    except ValueError:
        pass
    try:
        return float(s)
    except ValueError:
        return s


def _combo_to_checkpoint(m) -> dict:
    row = {
        "ids": list(m.ids),
        "names": list(m.names),
        "coeffs": [_fmt_coeff_json(c) for c in m.coeffs],
        "shifts": list(m.shifts),
        "length": int(m.length),
        "score": float(m.score),
        "expression": m.expression,
    }
    if m.component_transforms is not None:
        row["component_transforms"] = list(m.component_transforms)
    if m.latex_expression is not None:
        row["latex_expression"] = m.latex_expression
    if m.component_terms is not None:
        row["component_terms"] = [list(ts) for ts in m.component_terms]
    if m.combined_terms is not None:
        row["combined_terms"] = list(m.combined_terms)
    if m.candidate_provenance is not None:
        row["candidate_provenance"] = [list(rs) for rs in m.candidate_provenance]
    if m.evidence is not None:
        row["evidence"] = m.evidence
    return row


def _combo_from_checkpoint(row: dict) -> CombinationMatch | None:
    if not isinstance(row, dict):
        return None
    try:
        ids = tuple(str(x) for x in row.get("ids") or [])
        names = tuple((str(x) if x is not None else None) for x in (row.get("names") or []))
        coeffs = tuple(_coeff_from_json(c) for c in (row.get("coeffs") or []))
        shifts = tuple(int(s) for s in (row.get("shifts") or []))
        component_transforms = row.get("component_transforms")
        component_terms = row.get("component_terms")
        combined_terms = row.get("combined_terms")
        candidate_provenance = row.get("candidate_provenance")
        return CombinationMatch(
            ids=ids,
            names=names,
            coeffs=coeffs,
            shifts=shifts,
            length=int(row.get("length") or 0),
            score=float(row.get("score") or 0.0),
            expression=str(row.get("expression") or ""),
            component_transforms=tuple(str(t) for t in component_transforms) if component_transforms is not None else None,
            latex_expression=(str(row.get("latex_expression")) if row.get("latex_expression") is not None else None),
            component_terms=tuple([int(v) for v in ts] for ts in component_terms) if component_terms is not None else None,
            combined_terms=[int(v) for v in combined_terms] if combined_terms is not None else None,
            candidate_provenance=(
                tuple(tuple(str(x) for x in rs) for rs in candidate_provenance)
                if candidate_provenance is not None
                else None
            ),
            evidence=row.get("evidence"),
        )
    except (TypeError, ValueError):
        return None


def _combos_from_checkpoint(rows: list[dict]) -> list[CombinationMatch]:
    out: list[CombinationMatch] = []
    for row in rows:
        m = _combo_from_checkpoint(row)
        if m is not None:
            out.append(m)
    return out


from .combination_search import (
    merge_combination_families,
    search_two_sequence_combinations,
    search_two_sequence_combinations_expanded,
    search_three_sequence_combinations,
    search_three_sequence_combinations_expanded,
    search_mod_class_combinations,
    search_pointwise_two_sequence_combinations,
    search_pointwise_two_sequence_combinations_expanded,
    search_convolution_two_sequence_combinations,
    resolve_component_transforms,
)
from .config import load_config
from .analysis import (
    AnalysisEvent,
    AnalysisOptions,
    attach_candidate_provenance as _attach_combo_candidate_provenance,
    run_analysis,
)
from .build_index import build_index
from .matcher import match_exact_db
from .models import CombinationMatch, Match, MatchEvidence, SequenceRecord
from .serialization import SCHEMA_VERSION, combination_to_dict, format_coefficient as _fmt_coeff_json
from .ranking import rank_candidates_for_query
from .candidates import get_candidate_bucket
from .query import QueryParseError, parse_oeis_ids as _parse_oeis_ids, parse_query
from .transform_search import search_transform_matches
from .transforms import default_transforms
from .sync import DEFAULT_NAMES_URL, DEFAULT_OEISDATA_REPO, DEFAULT_STRIPPED_URL, sync_data
from .storage import ensure_db_indexes, get_sequence_by_id, iter_sequences
from .freshness import build_status_report, update_build_metadata, update_sync_metadata
from .explanation_ranking import parse_family_quotas
from .bfiles import build_bfile_index, fetch_bfiles, search_bfile_index, search_bfile_windows
from . import __version__


def _run_combo_command(args) -> int:
    import time

    timings: dict[str, float] = {}
    t_start = time.perf_counter()
    stream_text = bool(getattr(args, "stream", False) and not args.as_json)
    time_budget_exhausted = False
    expanded_pair_reserve = 0.0

    def _elapsed_s() -> float:
        return time.perf_counter() - t_start

    def _remaining_s() -> float | None:
        total = getattr(args, "total_max_time", None)
        if total is None:
            return None
        try:
            return max(0.0, float(total) - expanded_pair_reserve - _elapsed_s())
        except (TypeError, ValueError):
            return None

    def _cap_by_total(stage_cap: float | None) -> float | None:
        rem = _remaining_s()
        if rem is None:
            return stage_cap
        if rem <= 0:
            return 0.0
        if stage_cap is None:
            return rem
        try:
            stage_cap_f = float(stage_cap)
        except (TypeError, ValueError):
            return rem
        return min(stage_cap_f, rem)

    try:
        query = parse_query(
            args.sequence,
            min_match_length=args.min_match_length,
            allow_subsequence=False,
        )
    except QueryParseError as e:
        print(f"Invalid query: {e}")
        return 2
    db_path = Path(args.db)
    coeffs = _parse_int_list(args.coeffs)
    expanded_cap = args.expanded_max_time if args.expanded_max_time and args.expanded_max_time > 0 else None
    expand_at_max = args.preset == "max" and args.expanded and args.limit > 0 and (
        len(query.terms) >= max(5, query.min_match_length) and all(term is not None for term in query.terms)
    )
    if expand_at_max and args.total_max_time is not None:
        expanded_pair_reserve = args.total_max_time / 4
        if expanded_cap is not None:
            expanded_pair_reserve = min(expanded_pair_reserve, expanded_cap)
    excluded_ids = set(_parse_oeis_ids(args.exclude_ids))
    triple_candidates = args.triple_candidates or args.candidates
    cap = max(args.candidates, triple_candidates)
    bucket_cap = cap + len(excluded_ids)
    if stream_text:
        mode = "unfiltered" if args.combo_unfiltered else "prefix+invariants"
        disc = "on" if bool(getattr(args, "discovery", False)) else "off"
        pref = "wide" if bool(getattr(args, "wide_prefilter", False)) else "default"
        print(
            f"Building candidate bucket (cap={cap}, mode={mode}, discovery={disc}, prefilter={pref})…",
            flush=True,
        )
    t0 = time.perf_counter()
    cand_cap = _cap_by_total(getattr(args, "candidate_max_time", None))
    if cand_cap is None:
        bucket_deadline_s = None
    elif cand_cap <= 0:
        bucket_deadline_s = time.perf_counter()
    else:
        bucket_deadline_s = time.perf_counter() + float(cand_cap)
    bucket = get_candidate_bucket(
        query,
        db_path,
        exact_limit=bucket_cap,
        similar_limit=bucket_cap,
        max_records=bucket_cap,
        fill_unfiltered=True,
        skip_prefix_filter=args.combo_unfiltered,
        variance_band=args.variance_band,
        growth_band=args.growth_band,
        deadline_s=bucket_deadline_s,
        time_fn=time.perf_counter,
        enable_discovery=bool(getattr(args, "discovery", False)),
        discovery_limit=int(getattr(args, "discovery_limit", 16)),
        discovery_max_time_s=getattr(args, "discovery_max_time", None),
        discovery_tools=tuple(_parse_transform_names(getattr(args, "discovery_tools", "sympy"))),
        widen_prefilter=bool(getattr(args, "wide_prefilter", False)),
    )
    if args.timings:
        timings["candidates_ms"] = 1000 * (time.perf_counter() - t0)
    include_ids = _parse_oeis_ids(args.include_ids)
    records = [record for record in bucket.records if record.id not in excluded_ids][:cap]
    kept_bucket_ids = {record.id for record in records}
    candidate_provenance = {
        seq_id: reasons for seq_id, reasons in bucket.provenance.items() if seq_id in kept_bucket_ids
    }
    bucket_exact_count = sum(seq_id in kept_bucket_ids for seq_id in bucket.exact_ids)
    bucket_similar_count = sum(seq_id in kept_bucket_ids for seq_id in bucket.similar_ids)
    bucket_discovery_count = sum(seq_id in kept_bucket_ids for seq_id in bucket.discovery_ids)
    if include_ids:
        for sid in include_ids:
            if sid in excluded_ids:
                continue
            rec = get_sequence_by_id(db_path, sid)
            if rec:
                records.append(rec)
        # De-dupe; included ids should never be dropped later due to candidate trimming.
        records_by_id = {r.id: r for r in records}
        records = list(records_by_id.values())
    if stream_text:
        note = ""
        if bucket_deadline_s is not None and time.perf_counter() >= bucket_deadline_s:
            note = " (time-capped)"
        print(
            f"Candidate bucket: {len(records)} sequences "
            f"(exact={bucket_exact_count} similar={bucket_similar_count} discovery={bucket_discovery_count}){note}",
            flush=True,
        )
    comp_transforms = resolve_component_transforms(_parse_transform_names(args.component_transforms))
    snip = _choose_snippet_len(query.terms, args.show_terms)
    max_candidates = None if include_ids else args.candidates
    triple_max_candidates = None if include_ids else triple_candidates

    if args.total_max_time is not None and _remaining_s() == 0:
        time_budget_exhausted = True

    combos = []
    modclass_matches = []
    need_expanded_pairs = expand_at_max
    if not time_budget_exhausted:
        t1 = time.perf_counter()
        if stream_text:
            print("Pair combinations:", flush=True)
        combos = search_two_sequence_combinations(
            query,
            records,
            coeffs=coeffs,
            max_shift=args.max_shift,
            max_shift_back=args.max_shift_back,
            limit=args.limit,
            max_candidates=max_candidates,
            max_checks=args.max_checks,
            max_time_s=_cap_by_total(args.max_time),
            max_combinations=args.max_combinations,
            component_transforms=comp_transforms,
            snippet_len=snip,
            use_rational=args.rational,
            min_score=args.min_score,
            max_complexity=args.max_complexity,
            on_match=(lambda m: print(_fmt_combo_line(m, show_coeffs=True), flush=True)) if stream_text else None,
        )
        combos = _attach_combo_candidate_provenance(combos, candidate_provenance)
        if args.timings:
            timings["pair_ms"] = 1000 * (time.perf_counter() - t1)

        # Expanded DB-wide searches can be expensive (especially pairs).
        # To improve time-to-first-hit for triples, defer the expanded pair
        # fallback until after pointwise/convolution/triple stages.
        if args.expanded and not combos and (args.total_max_time is None or _remaining_s() > 0):
            if len(query.terms) < 5:
                if stream_text:
                    print("  (expanded DB-wide search needs >= 5 terms; skipping)", flush=True)
            else:
                exp_time = args.expanded_max_time if args.expanded_max_time and args.expanded_max_time > 0 else None
                exp_time = _cap_by_total(exp_time)
                if exp_time is None or exp_time > 0:
                    need_expanded_pairs = True
                    if stream_text:
                        print("  (no regular pair combos found; will try expanded DB-wide search later…)", flush=True)

        if stream_text and (not combos) and (not need_expanded_pairs):
            print("  (none)", flush=True)
        if args.total_max_time is not None and _remaining_s() == 0:
            time_budget_exhausted = True

    if args.modclass and int(args.modclass) > 0 and not time_budget_exhausted and (args.total_max_time is None or _remaining_s() > 0):
        t_mc = time.perf_counter()
        if stream_text:
            print("\nMod-class combinations:", flush=True)
        mc_time = _cap_by_total(getattr(args, "modclass_max_time", None))
        if mc_time is None or mc_time > 0:
            moduli = _parse_int_list(str(getattr(args, "modclass_moduli", "2,3")).replace(" ", ","))
            moduli = [m for m in moduli if m > 1]
            modclass_matches = search_mod_class_combinations(
                query,
                db_path,
                moduli=tuple(moduli) if moduli else (2, 3),
                limit=int(args.modclass),
                max_shift=args.max_shift,
                max_time_s=mc_time,
                snippet_len=snip,
                min_score=args.min_score,
                max_complexity=args.max_complexity,
                exclude_ids=excluded_ids,
                on_match=(lambda m: print(_fmt_combo_line(m, show_coeffs=False), flush=True)) if stream_text else None,
            )
            modclass_matches = _attach_combo_candidate_provenance(modclass_matches, candidate_provenance)
        if args.timings:
            timings["modclass_ms"] = 1000 * (time.perf_counter() - t_mc)
        if stream_text and not modclass_matches:
            print("  (none)", flush=True)
        if args.total_max_time is not None and _remaining_s() == 0:
            time_budget_exhausted = True
    pointwise_matches = []
    conv_matches: list = []
    pw_ops = _parse_pointwise_ops(args.pointwise_ops)
    if pw_ops:
        if not time_budget_exhausted:
            expanded_pointwise = args.expanded if getattr(args, "expanded_pointwise", None) is None else bool(getattr(args, "expanded_pointwise"))
            t_pw = time.perf_counter()
            if stream_text:
                print("\nPointwise combinations:", flush=True)
            pointwise_matches = search_pointwise_two_sequence_combinations(
                query,
                records,
                ops=pw_ops,
                max_shift=args.max_shift,
                max_shift_back=args.max_shift_back,
                limit=args.limit,
                max_candidates=max_candidates,
                max_checks=args.max_checks,
                max_time_s=_cap_by_total(args.max_time),
                component_transforms=comp_transforms,
                snippet_len=snip,
                min_score=args.min_score,
                max_complexity=args.max_complexity,
                on_match=(lambda m: print(_fmt_combo_line(m, show_coeffs=False), flush=True)) if stream_text else None,
            )
            pointwise_matches = _attach_combo_candidate_provenance(pointwise_matches, candidate_provenance)
            # Expanded DB-wide fallback for pointwise multiplication. This is
            # important for cases where the multiplicative "mask" component
            # (0/1/2-valued, sparse, etc.) does not resemble the product.
            if (
                expanded_pointwise
                and ("mul" in pw_ops)
                and (not pointwise_matches)
                and (args.total_max_time is None or _remaining_s() > 0)
                and len(query.terms) >= 5
            ):
                raw_cap = getattr(args, "expanded_pointwise_max_time", None)
                if raw_cap is None:
                    raw_cap = args.expanded_max_time
                exp_time = raw_cap if raw_cap and raw_cap > 0 else None
                exp_time = _cap_by_total(exp_time)
                if exp_time is None or exp_time > 0:
                    t_pwe = time.perf_counter()
                    if stream_text:
                        print("  (no in-bucket mul hits; trying expanded DB-wide mul…)", flush=True)
                    pointwise_matches = search_pointwise_two_sequence_combinations_expanded(
                        query,
                        db_path,
                        ops=("mul",),
                        max_shift=args.max_shift,
                        limit=args.limit,
                        max_time_s=exp_time,
                        snippet_len=snip,
                        min_score=args.min_score,
                        max_complexity=args.max_complexity,
                        exclude_ids=excluded_ids,
                        on_match=(lambda m: print(_fmt_combo_line(m, show_coeffs=False), flush=True)) if stream_text else None,
                    )
                    pointwise_matches = _attach_combo_candidate_provenance(pointwise_matches, candidate_provenance)
                    if args.timings:
                        timings["expanded_pointwise_ms"] = 1000 * (time.perf_counter() - t_pwe)
            if args.timings:
                timings["pointwise_ms"] = 1000 * (time.perf_counter() - t_pw)
            if stream_text and not pointwise_matches:
                print("  (none)", flush=True)
            if args.total_max_time is not None and _remaining_s() == 0:
                time_budget_exhausted = True
    conv_ops = _parse_conv_ops(args.convolution_ops)
    if conv_ops:
        if not time_budget_exhausted:
            t_conv = time.perf_counter()
            if stream_text:
                print("\nConvolution combinations:", flush=True)
            conv_matches = search_convolution_two_sequence_combinations(
                query,
                records,
                ops=conv_ops,
                max_length=32,
                limit=args.limit,
                max_candidates=max_candidates,
                max_checks=args.max_checks,
                max_time_s=_cap_by_total(args.max_time),
                component_transforms=comp_transforms,
                snippet_len=snip,
                min_score=args.min_score,
                max_complexity=args.max_complexity,
                on_match=(lambda m: print(_fmt_combo_line(m, show_coeffs=False), flush=True)) if stream_text else None,
            )
            conv_matches = _attach_combo_candidate_provenance(conv_matches, candidate_provenance)
            if args.timings:
                timings["convolution_ms"] = 1000 * (time.perf_counter() - t_conv)
            if stream_text and not conv_matches:
                print("  (none)", flush=True)
            if args.total_max_time is not None and _remaining_s() == 0:
                time_budget_exhausted = True
    triples = []
    if args.triples:
        if not time_budget_exhausted:
            t3 = time.perf_counter()
            if stream_text:
                print("\nTriple combinations:", flush=True)
            triples = search_three_sequence_combinations(
                query,
                records,
                coeffs=coeffs,
                max_shift=args.max_shift,
                max_shift_back=args.max_shift_back,
                limit=args.triples,
                max_candidates=triple_max_candidates,
                max_checks=args.triple_max_checks,
                max_time_s=_cap_by_total(args.triple_max_time),
                max_combinations=args.triple_max_combinations,
                component_transforms=comp_transforms,
                snippet_len=snip,
                min_score=args.triple_min_score,
                max_complexity=args.triple_max_complexity,
                use_rational=args.triple_rational,
                allow_self_reference=bool(getattr(args, "preset", "") == "max"),
                on_match=(lambda m: print(_fmt_combo_line(m, show_coeffs=False), flush=True)) if stream_text else None,
            )
            triples = _attach_combo_candidate_provenance(triples, candidate_provenance)
            if args.timings:
                timings["triples_ms"] = 1000 * (time.perf_counter() - t3)
            if args.expanded and not triples and (args.total_max_time is None or _remaining_s() > 0):
                if len(query.terms) < 5:
                    if stream_text:
                        print("  (expanded DB-wide search needs >= 5 terms; skipping)", flush=True)
                else:
                    exp_time = args.expanded_max_time if args.expanded_max_time and args.expanded_max_time > 0 else None
                    exp_time = _cap_by_total(exp_time)
                    if exp_time is None or exp_time > 0:
                        t3e = time.perf_counter()
                        if stream_text:
                            print("  (no regular triple combos found; trying expanded DB-wide search…)", flush=True)
                        triples = search_three_sequence_combinations_expanded(
                            query,
                            db_path,
                            coeffs=coeffs,
                            limit=args.triples,
                            max_anchors=args.expanded_anchors,
                            max_time_s=exp_time,
                            snippet_len=snip,
                            min_score=args.triple_min_score,
                            max_complexity=args.triple_max_complexity,
                            exclude_ids=excluded_ids,
                            on_match=(lambda m: print(_fmt_combo_line(m, show_coeffs=False), flush=True)) if stream_text else None,
                        )
                        triples = _attach_combo_candidate_provenance(triples, candidate_provenance)
                        if args.timings:
                            timings["expanded_triples_ms"] = 1000 * (time.perf_counter() - t3e)
            if stream_text and not triples:
                print("  (none)", flush=True)
            if args.total_max_time is not None and _remaining_s() == 0:
                time_budget_exhausted = True

    expanded_pair_reserve = 0.0
    if need_expanded_pairs:
        exp_time = _cap_by_total(expanded_cap)
        if exp_time is None or exp_time > 0:
            t1e = time.perf_counter()
            if stream_text:
                print("\nExpanded pair combinations:", flush=True)
            expanded_matches = search_two_sequence_combinations_expanded(
                query,
                db_path,
                coeffs=coeffs,
                limit=args.limit,
                max_shift=args.max_shift,
                max_time_s=exp_time,
                snippet_len=snip,
                min_score=args.min_score,
                max_complexity=args.max_complexity,
                exclude_ids=excluded_ids,
                on_match=(lambda m: print(_fmt_combo_line(m, show_coeffs=True), flush=True)) if stream_text else None,
            )
            if expanded_matches:
                combos = [match for _, match in merge_combination_families(
                    {"linear_pair": [*combos, *_attach_combo_candidate_provenance(expanded_matches, candidate_provenance)]},
                    limit=args.limit,
                )]
            elif stream_text:
                print("  (none)", flush=True)
            if args.timings:
                timings["expanded_pair_ms"] = 1000 * (time.perf_counter() - t1e)
    time_budget_exhausted = time_budget_exhausted or _remaining_s() == 0
    if args.as_json:
        if args.timings:
            timings["total_ms"] = 1000 * (time.perf_counter() - t_start)
        combined_limit = max(
            int(getattr(args, "limit", 0) or 0),
            int(getattr(args, "triples", 0) or 0),
            int(getattr(args, "modclass", 0) or 0),
            int(getattr(args, "pointwise_limit", 0) or 0),
            int(getattr(args, "convolution_limit", 0) or 0),
            0,
        )
        combined_matches = merge_combination_families(
            {
                "linear_pair": combos,
                "linear_triple": triples,
                "modclass": modclass_matches,
                "pointwise": pointwise_matches,
                "convolution": conv_matches,
            },
            limit=combined_limit if combined_limit > 0 else None,
            per_family_quota=1,
        )
        out = [combination_to_dict(m) for m in combos]
        out3 = [combination_to_dict(m) for m in triples]
        out_modclass = [combination_to_dict(m) for m in modclass_matches]
        out_pw = [combination_to_dict(m) for m in pointwise_matches]
        out_conv = [combination_to_dict(m) for m in conv_matches]
        out_combined = [{"family": fam, **combination_to_dict(m)} for fam, m in combined_matches]
        print(
            json.dumps(
                {
                    "schema_version": SCHEMA_VERSION,
                    "query": query.terms,
                    "combinations": out,
                    "triple_combinations": out3,
                    "modclass_combinations": out_modclass,
                    "pointwise_combinations": out_pw,
                    "convolution_combinations": out_conv,
                    "combined_combinations": out_combined,
                    "diagnostics": {
                        **({"timings_ms": timings} if args.timings else {}),
                        "variance_band": args.variance_band,
                        "growth_band": args.growth_band,
                        "excluded_ids": sorted(excluded_ids),
                        "combined_combinations_count": len(combined_matches),
                        "candidate_bucket": {
                            "size": len(records),
                            "exact": bucket_exact_count,
                            "similar": bucket_similar_count,
                            "discovery": bucket_discovery_count,
                            "provenance_counts": {
                                reason: sum(1 for reasons in candidate_provenance.values() if reason in reasons)
                                for reason in sorted(
                                    {reason for reasons in candidate_provenance.values() for reason in reasons}
                                )
                            },
                            **(
                                {"discovery_diagnostics": bucket.discovery_diagnostics}
                                if bucket.discovery_diagnostics
                                else {}
                            ),
                            **(
                                {"provider_diagnostics": bucket.provider_diagnostics}
                                if bucket.provider_diagnostics
                                else {}
                            ),
                        },
                        **({"time_budget_exhausted": True} if time_budget_exhausted else {}),
                    },
                },
                indent=2,
            )
        )
    else:
        if stream_text:
            if time_budget_exhausted:
                print("\n(Time budget reached; stopping early.)", flush=True)
            if args.timings:
                timings["total_ms"] = 1000 * (time.perf_counter() - t_start)
                print("\nTimings (ms):", flush=True)
                for k, v in timings.items():
                    print(f"  {k}: {v:.1f}", flush=True)
            if not combos and not triples and not modclass_matches and not pointwise_matches and not conv_matches:
                if not args.expanded:
                    print("\nNo combinations found. Tip: try --expanded or --preset max.", flush=True)
                else:
                    print("\nNo combinations found.", flush=True)
            return 0
        if not combos and not triples and not modclass_matches and not pointwise_matches and not conv_matches:
            if not args.expanded:
                print("No combinations found. Tip: try --expanded or --preset max.")
            else:
                print("No combinations found.")
        for heading, matches in (
            (None, combos),
            ("Mod-class combinations", modclass_matches),
            ("Triple combinations", triples),
            ("Pointwise combinations", pointwise_matches),
            ("Convolution combinations", conv_matches),
        ):
            if heading and matches:
                print(f"\n{heading}:")
            for match in matches:
                print(_fmt_combo_line(match).lstrip())
        if time_budget_exhausted:
            print("\n(Time budget reached; stopping early.)")
        if args.timings:
            timings["total_ms"] = 1000 * (time.perf_counter() - t_start)
            print("\nTimings (ms):")
            for k, v in timings.items():
                print(f"  {k}: {v:.1f}")
    return 0



def _term_costs(text: str) -> dict[int, float]:
    try:
        return {int(index): float(cost) for index, cost in (pair.split(":") for pair in text.split(","))}
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected comma-separated index:cost pairs") from exc


def _compute_analysis(args, query, on_event):
    db_path = Path(args.db)
    explicit_excluded_ids = set(_parse_oeis_ids(args.exclude_ids))
    snippet_len = _choose_snippet_len(query.terms, args.show_terms)
    extras = _parse_extra_transforms(args.extra_transforms)
    transforms = default_transforms(
        scale_values=_parse_int_list(args.scale_values),
        beta_values=_parse_int_list(args.beta_values),
        shift_values=_parse_int_list(args.shift_values),
        allow_alt_sign=extras["alt_sign"],
        allow_diff=not args.no_diff,
        diff_orders=(1, 2) if (not args.no_diff and extras["diff2"]) else (1,),
        allow_partial_sum=not args.no_partial_sum,
        allow_cumprod=extras["cumprod"],
        allow_abs=not args.no_abs,
        allow_gcd_norm=not args.no_gcd_norm,
        decimate_params=_parse_decimate(args.decimate),
        allow_reverse=extras["reverse"],
        allow_even_odd=extras["evenodd"],
        moving_sum_windows=tuple(sorted(set((2,) if extras["movsum2"] else ()) | set(extras["movsum_windows"]))),
        allow_popcount=extras["popcount"],
        allow_digit_sum=extras["digitsum"],
        digit_sum_bases=extras["digit_bases"],
        modulus_values=extras["mod_values"],
        allow_xor_index=extras["xor_index"],
        allow_rle=extras["rle"],
        allow_rle_decode=extras["rle_dec"],
        allow_concat=extras["concat"],
        allow_binomial=extras["binomial"],
        allow_inverse_binomial=extras["inv_binomial"],
        allow_euler=extras["euler"],
        allow_euler_ogf=extras["euler_ogf"],
        allow_inverse_euler_ogf=extras["inv_euler_ogf"],
        allow_stirling1=extras["stirling1"],
        allow_stirling2=extras["stirling2"],
        allow_inverse_stirling1=extras["inv_stirling1"],
        allow_inverse_stirling2=extras["inv_stirling2"],
        allow_ogf_inverse=extras["ogf_inverse"],
        allow_series_reversion=extras["series_reversion"],
        allow_mobius=extras["mobius"],
        allow_log=bool(extras["log_bases"]),
        log_bases=extras["log_bases"],
        allow_exp=bool(extras["exp_bases"]),
        exp_bases=extras["exp_bases"],
        allow_omega=extras["omega"],
        allow_bigomega=extras["bigomega"],
        allow_tau=extras["tau"],
        allow_sigma=extras["sigma"],
        allow_phi=extras["phi"],
        allow_v2=extras["v2"],
        vp_values=extras["vp_values"],
        allow_lpf=extras["lpf"],
        allow_gpf=extras["gpf"],
        allow_rad=extras["rad"],
        allow_squarefree=extras["squarefree"],
        allow_liouville=extras["liouville"],
        allow_ratio_int=extras["ratio_int"],
        allow_index_square=extras["index_square"],
        allow_prime_index=extras["prime_index"],
        allow_index_pow2=extras["index_pow2"],
        allow_index_factorial=extras["index_factorial"],
        allow_index_triangular=extras["index_triangular"],
        allow_index_fibonacci=extras["index_fibonacci"],
        index_power_values=extras["index_power_values"],
    )

    def transform_runner(max_time, callback, cursor, time_fn):
        return search_transform_matches(
            query,
            db_path,
            max_depth=args.max_depth,
            transforms=transforms,
            limit=args.tlimit,
            snippet_len=snippet_len,
            full_scan=args.preset in ("deep", "max"),
            max_time_s=max_time,
            cursor=cursor,
            time_fn=time_fn,
            min_score=args.transform_min_score,
            max_complexity=args.transform_max_complexity,
            variance_band=args.variance_band,
            growth_band=args.growth_band,
            allow_constant_outputs=args.allow_constant_transforms,
            exclude_ids=explicit_excluded_ids,
            on_match=callback,
        )

    checkpoint_path = Path(args.checkpoint) if str(args.checkpoint).strip() else None
    checkpoint_state: dict | None = None
    checkpoint_loaded = False
    resumed_stages: list[str] = []
    saved_stages: list[str] = []
    if checkpoint_path is not None:
        context = _checkpoint_context(args, query_terms=query.terms, db_path=db_path)
        if args.resume and checkpoint_path.exists():
            loaded = _read_checkpoint(checkpoint_path)
            if loaded and _checkpoint_compatible(loaded, context=context):
                checkpoint_state = loaded
                checkpoint_loaded = True
            else:
                print(f"Warning: checkpoint at {checkpoint_path} is incompatible; starting fresh.", file=sys.stderr)
        if checkpoint_state is None:
            checkpoint_state = _new_checkpoint(context)
            try:
                _write_checkpoint(checkpoint_path, checkpoint_state)
            except Exception as exc:
                print(f"Warning: failed to initialize checkpoint {checkpoint_path}: {exc}", file=sys.stderr)
                checkpoint_path = None
                checkpoint_state = None

    checkpoint_names = {"combination": "combo"}
    combo_stages = {
        "combination", "triple", "modclass", "pointwise", "convolution",
        "expanded_pair", "expanded_triple", "expanded_pointwise",
    }

    def cache_get(stage: str) -> dict | None:
        stored_stage = checkpoint_names.get(stage, stage)
        row = _checkpoint_get(checkpoint_state, stored_stage)
        if row is None:
            return None
        resumed_stages.append(stored_stage)
        decode = _matches_from_checkpoint if stage in {"exact", "transform"} else (
            _combos_from_checkpoint if stage in combo_stages else None
        )
        if decode is not None:
            return {**row, **{key: decode(row[key]) for key in ("matches", "preview") if key in row}}
        return row

    def cache_put(stage: str, payload: dict) -> None:
        if checkpoint_path is None:
            return
        stored_stage = checkpoint_names.get(stage, stage)
        row = dict(payload)
        for key in ("matches", "preview"):
            if key in row:
                if stage in {"exact", "transform"}:
                    row[key] = _matches_to_checkpoint(row[key])
                elif stage in combo_stages:
                    row[key] = [_combo_to_checkpoint(match) for match in row[key]]
        _checkpoint_put(checkpoint_state, stored_stage, row)
        if stored_stage not in saved_stages:
            saved_stages.append(stored_stage)
        try:
            _write_checkpoint(checkpoint_path, checkpoint_state or {})
        except Exception as exc:
            print(f"Warning: failed to write checkpoint {checkpoint_path}: {exc}", file=sys.stderr)

    options = AnalysisOptions(
        preset=args.preset,
        exact_limit=args.limit,
        show_terms=args.show_terms,
        derived_terms=snippet_len,
        fallback_subsequence=not args.no_subsequence_fallback,
        exact_max_time=args.exact_max_time,
        transform_limit=args.tlimit,
        transform_max_time=args.transform_max_time,
        similarity_limit=args.similar,
        similarity_max_time=args.similarity_max_time,
        min_corr=args.min_corr,
        max_mse=args.max_mse,
        variance_band=args.variance_band,
        growth_band=args.growth_band,
        modclass_limit=args.modclass,
        modclass_moduli=tuple(value for value in _parse_int_list(args.modclass_moduli) if value > 1) or (2, 3),
        modclass_max_time=args.modclass_max_time,
        combo_limit=args.combos,
        triple_limit=args.triples,
        pointwise_limit=args.pointwise_limit,
        pointwise_ops=tuple(_parse_pointwise_ops(args.pointwise_ops)),
        convolution_limit=args.convolution_limit,
        convolution_ops=tuple(_parse_conv_ops(args.convolution_ops)),
        combo_coeffs=tuple(_parse_int_list(args.combo_coeffs)),
        combo_candidates=args.combo_candidates,
        combo_candidate_max_time=args.combo_candidate_max_time,
        combo_discovery=args.combo_discovery,
        combo_discovery_limit=args.combo_discovery_limit,
        combo_discovery_max_time=args.combo_discovery_max_time,
        combo_discovery_tools=tuple(_parse_transform_names(args.combo_discovery_tools)),
        combo_wide_prefilter=args.combo_wide_prefilter,
        combo_max_shift=args.combo_max_shift,
        combo_max_shift_back=args.combo_max_shift_back,
        combo_max_checks=args.combo_max_checks,
        combo_max_time=args.combo_max_time,
        combo_max_combinations=args.combo_max_combinations,
        combo_rational=args.combo_rational,
        combo_min_score=args.combo_min_score,
        combo_max_complexity=args.combo_max_complexity,
        component_transforms=tuple(_parse_transform_names(args.combo_component_transforms)),
        triple_candidates=args.triple_candidates or args.combo_candidates,
        triple_max_shift_back=args.combo_max_shift_back,
        triple_max_checks=args.triple_max_checks,
        triple_max_time=args.triple_max_time,
        triple_max_combinations=args.triple_max_combinations,
        triple_rational=args.triple_rational,
        triple_allow_self_reference=args.preset == "max",
        triple_min_score=args.triple_min_score,
        triple_max_complexity=args.triple_max_complexity,
        combo_unfiltered=args.combo_unfiltered,
        combo_expanded=args.combo_expanded,
        combo_expanded_max_time=args.combo_expanded_max_time or None,
        combo_expanded_anchors=args.combo_expanded_anchors,
        combo_expanded_pointwise=args.combo_expanded_pointwise,
        combo_expanded_pointwise_max_time=args.combo_expanded_pointwise_max_time,
        rerank=args.rerank,
        rerank_limit=args.rerank_limit,
        rerank_default_quota=args.rerank_default_quota,
        rerank_quotas=parse_family_quotas(args.rerank_quotas),
        total_max_time=args.total_max_time,
        prediction_horizon=args.prediction_horizon,
        term_costs=args.term_costs,
        max_term_cost=args.max_term_cost,
        bfile_windows=args.bfile_windows,
        bfile_db=args.bfile_db,
        index_origin=args.index_origin,
        collect_timings=args.timings,
        exclude_ids=tuple(sorted(explicit_excluded_ids)),
    )

    result = run_analysis(
        query,
        db_path,
        options,
        transform_runner=transform_runner if args.tlimit > 0 else None,
        on_event=on_event,
        cache_get=cache_get if checkpoint_path is not None else None,
        cache_put=cache_put if checkpoint_path is not None else None,
    )
    if checkpoint_path is not None:
        result.diagnostics["checkpoint"] = {
            "enabled": True,
            "path": str(checkpoint_path),
            "resumed": checkpoint_loaded,
            "resumed_stages": resumed_stages,
            "saved_stages": saved_stages,
        }

    return result


def _run_analyze_command(args, stop_requested) -> int:
    try:
        query = parse_query(
            args.sequence,
            min_match_length=args.min_match_length,
            allow_subsequence=args.subsequence,
        )
    except QueryParseError as exc:
        print(f"Invalid query: {exc}")
        return 2

    db_path = Path(args.db)
    run_context = {
        "matcher_version": __version__,
        "snapshot": _db_marker(db_path.resolve()),
        "bfile_manifest": _db_marker(Path(args.bfile_db or db_path.with_name("bfiles.db")).resolve()),
        "sequence_text": args.sequence,
        "options": {key: _json_compatible(value) for key, value in vars(args).items() if key != "sequence"},
    } if args.as_json else None

    def format_match(match: Match, *, transform: bool = False) -> str:
        name = f" - {match.name}" if match.name else ""
        snippet = f" terms={','.join(str(term) for term in match.snippet)}" if match.snippet else ""
        score = f" score={match.score:.2f}" if match.score is not None else ""
        if transform:
            if match.transformed_terms:
                snippet += f" transformed={','.join(str(term) for term in match.transformed_terms)}"
            explanation = match.explanation or match.transform_desc or ""
            via = f" via {explanation}" if explanation else ""
            if match.symbolic:
                via += f" [{match.symbolic}]"
        else:
            via = ""
        formula = _fmt_formula(match.formula) if args.show_formula else ""
        return (
            f"  {match.id} [{match.match_type} @ {match.offset}] len={match.length}{_fmt_match_evidence(match.evidence)}"
            f"{name}{via}{score}{snippet}{f' formula={formula}' if formula else ''}"
        )

    stream = bool(args.stream and not args.as_json)
    printed: dict[str, set[tuple]] = {}
    headings = {
        "exact": "Exact matches:",
        "transform": "Transform matches:",
        "modclass": "Mod-class combinations:",
        "combination": "Combination matches:",
        "pointwise": "Pointwise combination matches:",
        "convolution": "Convolution combination matches:",
        "triple": "Triple combination matches:",
        "expanded_pair": "Expanded pair combinations:",
    }

    def event_key(value) -> tuple:
        if isinstance(value, Match):
            return value.id, value.match_type, value.transform_desc, value.score
        return value.expression, value.score

    def print_value(stage: str, value) -> None:
        if isinstance(value, Match):
            print(format_match(value, transform=stage.startswith("transform")), flush=True)
        else:
            print(_fmt_combo_line(value, show_coeffs=stage in {"combination", "expanded_pair"}), flush=True)

    def on_event(event: AnalysisEvent) -> None:
        if not stream:
            return
        if event.kind == "stage_start":
            if event.stage == "candidates":
                mode = "unfiltered" if args.combo_unfiltered else "prefix+invariants"
                print(f"\nBuilding combo candidate bucket (mode={mode})…", flush=True)
            elif event.stage in headings:
                prefix = "" if event.stage == "exact" else "\n"
                print(prefix + headings[event.stage], flush=True)
        elif event.kind == "message":
            if event.stage == "pointwise":
                print("  (no in-bucket mul hits; trying expanded DB-wide mul…)", flush=True)
            elif event.stage == "triple":
                print("  (no regular triple combos found; trying expanded DB-wide search…)", flush=True)
        elif event.kind == "match" and event.value is not None:
            key = event_key(event.value)
            if key not in printed.setdefault(event.stage, set()):
                printed[event.stage].add(key)
                print_value(event.stage, event.value)
        elif event.kind == "stage_end":
            if event.stage == "quasipolynomial":
                if event.value:
                    print(format_quasipolynomial(event.value), flush=True)
                return
            values = list(event.value or ())
            if event.stage == "candidates":
                diag = event.details.get("diagnostics") or {}
                print(
                    f"Combo candidate bucket: {diag.get('size', len(values))} sequences "
                    f"(exact={diag.get('exact', 0)} similar={diag.get('similar', 0)} discovery={diag.get('discovery', 0)})",
                    flush=True,
                )
                return
            if event.stage == "similarity" and values:
                print("\nSimilarity candidates:", flush=True)
                for row in values:
                    print(_fmt_similarity_line(row), flush=True)
                return
            output_stage = "transform" if event.stage == "transform_refine" else event.stage
            if output_stage not in headings:
                return
            for value in values:
                key = event_key(value)
                if key not in printed.setdefault(output_stage, set()):
                    printed[output_stage].add(key)
                    print_value(output_stage, value)
            if not values and event.stage != "transform_refine":
                if event.stage == "combination" and event.details.get("expanded_pending"):
                    print("  (no regular pair combos found; will try expanded DB-wide search later…)", flush=True)
                else:
                    print("  (none)", flush=True)

    from .analyze_job import supervise_analysis

    result = supervise_analysis(args, query, _compute_analysis, on_event, stop_requested)
    cancelled = result.diagnostics.get("stop_reason") == "cancelled"
    if args.as_json:
        result.diagnostics["run_context"] = run_context
        print(json.dumps(result.to_dict(show_formula=args.show_formula), indent=2))
        return 130 if cancelled else 0

    if result.formulas:
        print("\nDiscovered formulas:")
        for fit in result.formulas:
            val = fit["validation"]
            print(f"  {fit['formula']} from n={fit['start_index']}; seeds={fit['seeds']}; "
                  f"fit on {val['fit_terms']}, predicted {val['holdout_passed']}/{val['holdout_terms']} held out; next {fit['predictions']}")
    if result.affine_matches:
        from .affine import format_affine
        print("\nExact affine matches:")
        for row in result.affine_matches:
            print(f"  {format_affine(row)}")
    if result.bfile_extensions:
        print("\nB-file validation:")
        for row in result.bfile_extensions:
            label = row.get("expression") or row.get("id") or ", ".join(row.get("ids", []))
            check = f"{row['matched_positions']}/{len(result.query)} supplied terms agree"
            if mismatch := row["first_disagreement"]:
                check += (f"; a({args.index_origin + mismatch['query_index']}) predicted "
                          f"{mismatch['expected']}, supplied {mismatch['observed']}")
            print(f"  {label}: {check}")
    if result.bfile_windows is not None:
        hits = result.bfile_windows["matches"]
        print("\nB-file windows:", result.bfile_windows.get("reason") or f"{len(hits)} shown")
        for row in hits:
            print(f"  {row['id']} at n={row['n']}")
    if result.next_term and result.next_term["recommendations"]:
        best = result.next_term["recommendations"][0]
        labels = {h["id"]: h["label"] for h in result.next_term["hypotheses"]}
        print(f"\nCompute a({best['index']}) next (cost {best['cost']:g}):")
        for group in best["groups"]:
            print(f"  {group['value']}: " + "; ".join(labels[i] for i in group["hypotheses"]))

    def print_combo_section(title: str, matches: list[CombinationMatch], *, coeffs: bool = False) -> None:
        if matches:
            print(f"\n{title}:")
            for match in matches:
                print(_fmt_combo_line(match, show_coeffs=coeffs))

    if stream:
        if result.diagnostics.get("time_budget_exhausted"):
            print("\n(Time budget reached; stopping early.)", flush=True)
        if result.ranked_explanations:
            print("\nTop explanations:", flush=True)
            for family, match in result.ranked_explanations:
                line = format_match(match, transform=True) if family == "transform" else _fmt_combo_line(match, show_coeffs=family.startswith("linear"))
                print(f"  [{family}] {line.strip()}", flush=True)
    else:
        if result.ranked_explanations:
            print("Top explanations:")
            for family, match in result.ranked_explanations:
                line = format_match(match, transform=True) if family == "transform" else _fmt_combo_line(match, show_coeffs=family.startswith("linear"))
                print(f"  [{family}] {line.strip()}")
            print()
        if result.quasipolynomial:
            print(format_quasipolynomial(result.quasipolynomial))
        print("Exact matches:")
        for match in result.exact_matches:
            print(format_match(match))
        if not result.exact_matches:
            print("  (none)")
        print("\nTransform matches:")
        for match in result.transform_matches:
            print(format_match(match, transform=True))
        if not result.transform_matches:
            print("  (none)")
        if result.similarity:
            print("\nSimilarity candidates:")
            for row in result.similarity:
                print(_fmt_similarity_line(row))
        print_combo_section("Combination matches", result.combinations, coeffs=True)
        print_combo_section("Mod-class combinations", result.modclass_combinations or [])
        print_combo_section("Triple combination matches", result.triple_combinations or [])
        print_combo_section("Pointwise combination matches", result.pointwise_combinations or [])
        print_combo_section("Convolution combination matches", result.convolution_combinations or [])
        if result.diagnostics.get("time_budget_exhausted"):
            print("\n(Time budget reached; stopping early.)")
    if cancelled:
        print("\n(Cancelled; showing results found so far.)")
    timings = result.diagnostics.get("timings_ms") or {}
    if timings:
        print("\nTimings (ms):")
        for name, value in timings.items():
            print(f"  {name}: {float(value):.1f}")
    return 130 if cancelled else 0


def format_quasipolynomial(fit: dict) -> str:
    return (f"Quasipolynomial conjecture (period {fit['period']}, first index {fit['index_origin']}): "
            f"{fit['formula']}")


def _main(argv=None):
    argv = argv or sys.argv[1:]
    advanced_help = "--help-advanced" in argv

    cfg = load_config()
    default_stripped = cfg["paths"]["stripped"]
    default_names = cfg["paths"]["names"]
    default_keywords = cfg["paths"]["keywords"]
    default_db = cfg["paths"]["db"]
    default_max_terms = cfg["limits"]["max_terms"]
    default_limit = cfg["limits"]["max_results"]
    freshness_cfg = cfg.get("freshness", {})
    startup_cfg = cfg.get("startup", {})
    default_metadata_path = freshness_cfg.get("metadata_path", "data/processed/freshness.json")
    default_freshness_max_age_days = float(freshness_cfg.get("max_age_days", 30.0))
    default_warn_on_stale = bool(freshness_cfg.get("warn_on_stale", True))
    default_startup_refresh_if_stale = bool(startup_cfg.get("refresh_if_stale", False))

    parser = argparse.ArgumentParser(prog="oeis", description="Offline OEIS matcher")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_quasi = sub.add_parser("quasipolynomial", help="Fit a polynomial per index residue class (no database needed).")
    p_quasi.add_argument("sequence", help="Comma- or space-separated integers")
    p_quasi.add_argument("--index-origin", type=int, default=0, help="Index of the first term (default: 0)")
    p_quasi.add_argument("--json", action="store_true", dest="as_json")

    p_search = sub.add_parser("search", help="Search the catalog by text, fields, or terms; rank by discovery/notability.")
    p_search.add_argument("query", help='Text, A-number, terms, or fields; e.g. polyomino, "keyword: more", "1,1,2,3"')
    p_search.add_argument("--rank", choices=("discovery", "notability", "balanced"), default="balanced")
    p_search.add_argument("--limit", type=int, default=20)
    p_search.add_argument("--offset", type=int, default=0)
    p_search.add_argument("--db", default=default_db)
    p_search.add_argument("--json", action="store_true", dest="as_json")
    p_search_index = sub.add_parser("search-index", help="Precompute catalog rankings and import optional local mirror metadata.")
    p_search_index.add_argument("--db", default=default_db)
    p_search_index.add_argument("--oeisdata", default="data/raw/oeisdata")
    p_search_index.add_argument("--json", action="store_true", dest="as_json")

    from .opportunities import DEFAULT_OEISDATA, DEFAULT_SCAN_LIMIT, KINDS

    p_opportunities = sub.add_parser("opportunities", help="Find concrete research leads backed by local OEIS data.")
    p_opportunities.add_argument("query", nargs="?", default="*", help="Catalog filter (same syntax as search)")
    p_opportunities.add_argument("--kind", choices=("all", *KINDS), default="all")
    p_opportunities.add_argument("--limit", type=int, default=3, help="Maximum leads per kind")
    p_opportunities.add_argument("--scan-limit", type=int, default=DEFAULT_SCAN_LIMIT, help="Maximum source entries inspected per kind")
    p_opportunities.add_argument("--before", help="Inspect A-numbers below this exclusive cursor")
    p_opportunities.add_argument("--db", default=default_db)
    p_opportunities.add_argument("--oeisdata", default=DEFAULT_OEISDATA, help="Local mirror for entries and b-files")
    p_opportunities.add_argument("--json", action="store_true", dest="as_json")

    def _add_lean_search_flags(p) -> None:
        grp = p.add_mutually_exclusive_group()
        grp.add_argument("--fast", action="store_true", help="Use the fast preset.")
        grp.add_argument("--deep", action="store_true", help="Use the deep preset.")
        grp.add_argument("--max", action="store_true", help="Use the max preset (widest/exhaustive search).")
        p.add_argument("--time-cap", type=float, default=None, help="Global wall-time cap in seconds.")
        p.add_argument("--help-advanced", action="help", help="Show all expert tuning flags.")

    def _add_exclude_ids_argument(p) -> None:
        p.add_argument(
            "--exclude-id",
            "--exclude-ids",
            dest="exclude_ids",
            action="append",
            default=[],
            metavar="A_NUMBER[,A_NUMBER...]",
            help="Exclude OEIS sequence ids from all results; may be repeated.",
        )

    p_affine = sub.add_parser("affine", help="Find exact scaled, translated, and shifted catalog sequences.")
    p_affine.add_argument("sequence", help="Comma- or space-separated integers")
    p_affine.add_argument("--db", default=default_db)
    p_affine.add_argument("--limit", type=int, default=20)
    p_affine.add_argument("--json", action="store_true", dest="as_json")
    _add_exclude_ids_argument(p_affine)
    p_affine_index = sub.add_parser("affine-index", help="Build affine lookup signatures for the SQLite catalog.")
    p_affine_index.add_argument("--db", default=default_db)
    p_affine_index.add_argument("--json", action="store_true", dest="as_json")

    p_build = sub.add_parser("build-index", help="Build SQLite index from OEIS raw exports.")
    p_build.add_argument("--stripped", default=default_stripped, help="Path to stripped.gz")
    p_build.add_argument("--names", default=default_names, help="Path to names.gz")
    p_build.add_argument("--keywords", default=default_keywords, help="Path to keywords file (optional)")
    p_build.add_argument("--offsets", default="", help="Path to offsets file (optional; otherwise use oeisdata/seq/OFFSET if present)")
    p_build.add_argument("--formulas", default="", help="Path to formulas file (optional; otherwise use oeisdata/seq/FORMULA if present)")
    p_build.add_argument("--db", default=default_db, help="Output SQLite path")
    p_build.add_argument("--oeisdata", default="data/raw/oeisdata", help="Optional path to oeisdata clone for keywords/metadata")
    p_build.add_argument("--max-terms", type=int, default=default_max_terms, help="Max terms to store per sequence")
    p_build.add_argument("--metadata", default=default_metadata_path, help="Path to freshness metadata JSON (updated on success)")

    p_sync = sub.add_parser("sync", help="Download OEIS exports into data/raw.")
    p_sync.add_argument("--stripped-url", default=DEFAULT_STRIPPED_URL, help="URL for stripped.gz")
    p_sync.add_argument("--names-url", default=DEFAULT_NAMES_URL, help="URL for names.gz")
    p_sync.add_argument("--keywords-url", default="", help="Optional URL for keywords file")
    p_sync.add_argument("--stripped", default=default_stripped, help="Destination path for stripped.gz")
    p_sync.add_argument("--names", default=default_names, help="Destination path for names.gz")
    p_sync.add_argument("--keywords", default=default_keywords, help="Destination path for keywords (if downloaded)")
    p_sync.add_argument("--force", action="store_true", help="Re-download even if files already exist")
    p_sync.add_argument("--clone-oeisdata", action="store_true", help="Also clone oeisdata mirror for metadata/keywords")
    p_sync.add_argument("--oeisdata-url", default=DEFAULT_OEISDATA_REPO, help="Repo URL for oeisdata clone")
    p_sync.add_argument("--oeisdata", default="data/raw/oeisdata", help="Destination path for oeisdata clone")
    p_sync.add_argument("--metadata", default=default_metadata_path, help="Path to freshness metadata JSON (updated on success)")

    p_status = sub.add_parser("status", help="Report local environment/data/index freshness and health.")
    p_status.add_argument("--stripped", default=default_stripped, help="Path to stripped OEIS export")
    p_status.add_argument("--names", default=default_names, help="Path to names OEIS export")
    p_status.add_argument("--keywords", default=default_keywords, help="Path to keywords export (optional)")
    p_status.add_argument("--db", default=default_db, help="SQLite index path")
    p_status.add_argument("--metadata", default=default_metadata_path, help="Path to freshness metadata JSON")
    p_status.add_argument("--max-age-days", type=float, default=default_freshness_max_age_days, help="Staleness threshold in days")
    p_status.add_argument(
        "--refresh-if-stale",
        action=argparse.BooleanOptionalAction,
        default=default_startup_refresh_if_stale,
        help="If stale, run sync + build-index non-interactively before printing final status.",
    )
    p_status.add_argument("--stripped-url", default=DEFAULT_STRIPPED_URL, help="Refresh source URL/path for stripped export")
    p_status.add_argument("--names-url", default=DEFAULT_NAMES_URL, help="Refresh source URL/path for names export")
    p_status.add_argument("--keywords-url", default="", help="Optional refresh source URL/path for keywords export")
    p_status.add_argument("--clone-oeisdata", action="store_true", help="Also refresh oeisdata clone during --refresh-if-stale")
    p_status.add_argument("--oeisdata-url", default=DEFAULT_OEISDATA_REPO, help="Repo URL for oeisdata clone during refresh")
    p_status.add_argument("--oeisdata", default="data/raw/oeisdata", help="Destination path for oeisdata clone during refresh")
    p_status.add_argument("--max-terms", type=int, default=default_max_terms, help="Max terms to store when rebuilding after refresh")
    p_status.add_argument("--json", action="store_true", dest="as_json", help="Output JSON")

    p_ui = sub.add_parser("ui", help="Launch the local web interface.")
    p_ui.add_argument(
        "--host",
        choices=("127.0.0.1", "localhost", "::1"),
        default="127.0.0.1",
        help="Loopback address to bind",
    )
    p_ui.add_argument("--port", type=int, help="Port to listen on (default: prefer 8766; 0 selects a free port)")
    p_ui.add_argument("--no-browser", action="store_true", help="Do not open the web interface in a browser")

    p_bfetch = sub.add_parser("bfetch", help="Download canonical OEIS b-files for specific ids.")
    p_bfetch.add_argument("ids", help='Comma/space-separated OEIS ids (e.g., "A000045,A000217").')
    p_bfetch.add_argument("--dest", default="data/raw/bfiles", help="Destination directory for downloaded b-files")
    p_bfetch.add_argument("--base-url", default="https://oeis.org", help="Base URL for b-file downloads")
    p_bfetch.add_argument("--force", action="store_true", help="Re-download files even if already present")
    p_bfetch.add_argument("--json", action="store_true", dest="as_json", help="Output JSON")

    p_bindex = sub.add_parser("bindex", help="Build/update a resumable canonical b-file manifest.")
    p_bindex.add_argument("--files-root", default="data/raw/oeisdata/files", help="Root directory containing b-files")
    p_bindex.add_argument("--db", default="data/processed/bfiles.db", help="Output SQLite path for b-file manifest/cache")
    p_bindex.add_argument("--rebuild", action="store_true", help="Recreate the manifest and invalidate cached searches")
    p_bindex.add_argument("--json", action="store_true", dest="as_json", help="Output JSON")

    p_bsearch = sub.add_parser("bsearch", help="Search canonical b-files for an exact integer value.")
    p_bsearch.add_argument("value", help="Integer value to search for")
    p_bsearch.add_argument("--db", default="data/processed/bfiles.db", help="SQLite path built by `oeis bindex`")
    p_bsearch.add_argument("--limit", type=int, default=20, help="Maximum matches to print")
    p_bsearch.add_argument("--oeis-db", default=default_db, help="Main OEIS DB used for names and popularity ranking")
    p_bsearch.add_argument("--threads", type=int, default=0, help="ripgrep worker count (0=automatic)")
    p_bsearch.add_argument("--max-time", type=float, help="Abort an uncached raw scan after this many seconds")
    p_bsearch.add_argument("--refresh-cache", action="store_true", help="Rescan even if this value is cached")
    p_bsearch.add_argument("--json", action="store_true", dest="as_json", help="Output JSON")

    p_bwindow = sub.add_parser("bwindow", help="Search exact contiguous windows in local b-files.")
    p_bwindow.add_argument("terms", help="Comma- or space-separated integers")
    p_bwindow.add_argument("--db", default="data/processed/bfiles.db", help="Manifest built by oeis bindex")
    p_bwindow.add_argument("--oeis-db", default=default_db, help="Main database for names and popularity")
    p_bwindow.add_argument("--limit", type=int, default=20, help="Maximum matches to print")
    p_bwindow.add_argument("--threads", type=int, default=0, help="ripgrep worker count (0=automatic)")
    p_bwindow.add_argument("--max-time", type=float, default=120, help="Scan time limit in seconds")
    p_bwindow.add_argument("--json", action="store_true", dest="as_json", help="Output JSON")

    p_opt = sub.add_parser("optimize-db", help="Create missing SQLite indexes for faster searches (one-time).")
    p_opt.add_argument("--db", default=default_db, help="SQLite index path")
    p_opt.add_argument("--analyze", action="store_true", help="Run SQLite ANALYZE after creating indexes (optional)")
    p_opt.add_argument(
        "--add-prefix-shifts",
        action="store_true",
        help="Add and backfill shifted prefix columns (prefix5_1..prefix5_k) needed for expanded shifted combo searches.",
    )
    p_opt.add_argument(
        "--max-prefix-shift",
        type=int,
        default=5,
        help="Maximum forward shift k for prefix5_k columns (only used with --add-prefix-shifts).",
    )
    p_opt.add_argument("--json", action="store_true", dest="as_json", help="Output JSON")

    p_match = sub.add_parser("match", help="Match a sequence against OEIS.")
    p_match.add_argument(
        "sequence",
        nargs="+",
        help='Comma/space-separated integers, or fielded query like "keyword:more name:fibonacci term@0:1".',
    )
    p_match.add_argument("--db", default=default_db, help="SQLite index path")
    p_match.add_argument("--subsequence", action="store_true", help="Allow subsequence (not just prefix) matches")
    p_match.add_argument("--limit", type=int, default=default_limit, help="Max matches to return")
    p_match.add_argument("--min-match-length", type=int, default=3, help="Minimum query length to consider")
    p_match.add_argument("--json", action="store_true", dest="as_json", help="Output JSON")
    p_match.add_argument("--show-terms", type=int, metavar="N", help="Include first N terms of each hit in text/JSON output")
    p_match.add_argument("--show-formula", action="store_true", help="Include FORMULA text when available (may be lengthy)")
    p_match.add_argument("--similar", type=int, default=0, help="Also show top N similarity candidates (scale+offset).")
    p_match.add_argument("--min-corr", type=float, default=None, help="Minimum correlation for similarity candidates")
    p_match.add_argument("--max-mse", type=float, default=None, help="Maximum MSE for similarity candidates")
    p_match.add_argument("--variance-band", type=float, default=None, help="Variance band for candidate filtering (overrides config)")
    p_match.add_argument("--growth-band", type=float, default=None, help="Growth-rate band for candidate filtering")
    p_match.add_argument("--no-subsequence-fallback", action="store_true", help="Do not auto-try subsequence if no prefix hit")
    p_match.add_argument("--preset", choices=list(PRESETS.keys()), help="Preset for search depth/limits (fast|deep|max)")
    _add_exclude_ids_argument(p_match)
    _add_lean_search_flags(p_match)

    p_tsearch = sub.add_parser("tsearch", help="Transform-based search for sequence matches.")
    p_tsearch.add_argument("sequence", help="Comma or space separated integers")
    p_tsearch.add_argument("--db", default=default_db, help="SQLite index path")
    p_tsearch.add_argument("--subsequence", action="store_true", help="Allow subsequence matches")
    p_tsearch.add_argument("--limit", type=int, default=default_limit, help="Max matches to return")
    p_tsearch.add_argument("--min-match-length", type=int, default=3, help="Minimum query length to consider")
    p_tsearch.add_argument("--max-depth", type=int, default=2, help="Max transform chain depth")
    p_tsearch.add_argument("--scale-values", default="-3,-2,-1,2,3", help="Comma-separated scale factors (exclude 0,1)")
    p_tsearch.add_argument("--shift-values", default="1,2", help="Comma-separated forward shifts (drop first k terms)")
    p_tsearch.add_argument("--beta-values", default="", help="Comma-separated additive constants for affine transforms")
    p_tsearch.add_argument("--decimate", default="", help="Comma-separated decimation params c or c:d (e.g., 2 or 3:1)")
    p_tsearch.add_argument("--no-diff", action="store_true", help="Disable difference transform")
    p_tsearch.add_argument("--no-partial-sum", action="store_true", help="Disable partial sum transform")
    p_tsearch.add_argument("--no-abs", action="store_true", help="Disable abs transform")
    p_tsearch.add_argument("--no-gcd-norm", action="store_true", help="Disable gcd normalization transform")
    p_tsearch.add_argument(
        "--extra-transforms",
        default="",
        help="Comma list of optional transforms. Examples: diff2,cumprod,altsign,reverse,evenodd,movsum3,binomial,invbinomial,euler,eulerogf,inveulerogf,stirling1,stirling2,invstirling1,invstirling2,ogfinv,seriesrev,mobius,rle,rledec,concat,digitsum10,popcount,mod2,xorindex,log2,log10,loge,exp2,omega,bigomega,tau,sigma,phi,v2,vp3,lpf,gpf,rad,squarefree,liouville,ratioint,indexsquare,primeindex,indexpow2,indexfactorial,indextri,indexfib,indexpowk3. Also supports patterns: movsumK, digitsumB, modM, expB, vpP, indexpowkK.",
    )
    p_tsearch.add_argument("--json", action="store_true", dest="as_json", help="Output JSON")
    p_tsearch.add_argument("--show-terms", type=int, metavar="N", help="Include first N terms of each hit")
    p_tsearch.add_argument("--show-formula", action="store_true", help="Include FORMULA text when available")
    p_tsearch.add_argument("--preset", choices=list(PRESETS.keys()), help="Preset for search depth/limits (fast|deep|max)")
    p_tsearch.add_argument("--max-time", type=float, default=None, help="Max wall time (seconds) for transform search")
    p_tsearch.add_argument("--variance-band", type=float, default=None, help="Variance band for candidate filtering (overrides config)")
    p_tsearch.add_argument("--growth-band", type=float, default=None, help="Growth-rate band for candidate filtering")
    p_tsearch.add_argument("--transform-min-score", type=float, default=None, help="Minimum score for transform matches")
    p_tsearch.add_argument("--transform-max-complexity", type=float, default=None, help="Maximum complexity for transform chains")
    p_tsearch.add_argument("--allow-constant-transforms", action="store_true", help="Keep constant transform outputs (default: drop)")
    p_tsearch.add_argument("--stream", action="store_true", help="Print matches as they are found (text mode only)")
    p_tsearch.add_argument("--no-stream", dest="stream", action="store_false", help="Disable streaming output (text mode).")
    p_tsearch.set_defaults(stream=False)
    _add_exclude_ids_argument(p_tsearch)
    _add_lean_search_flags(p_tsearch)

    p_combo = sub.add_parser(
        "combo",
        help="Search combinations (2-seq linear, 3-seq linear, pointwise ops, convolution).",
    )
    p_combo.add_argument("sequence", help="Comma or space separated integers")
    p_combo.add_argument("--db", default=default_db, help="SQLite index path")
    p_combo.add_argument("--preset", choices=list(PRESETS.keys()), help="Preset for candidate caps/coeffs (fast|deep|max)")
    p_combo.add_argument("--coeffs", default="-3,-2,-1,1,2,3", help="Comma-separated integer coefficients to try")
    p_combo.add_argument("--max-shift", type=int, default=0, help="Maximum forward shift (drop first k terms)")
    p_combo.add_argument("--max-shift-back", type=int, default=0, help="Maximum backward shift (negative indices)")
    p_combo.add_argument("--limit", type=int, default=default_limit, help="Max combination matches to return")
    p_combo.add_argument("--min-match-length", type=int, default=3, help="Minimum query length to consider")
    p_combo.add_argument("--candidates", type=int, default=40, help="Max candidate sequences to consider")
    p_combo.add_argument(
        "--candidate-max-time",
        type=float,
        default=None,
        help="Max wall time (seconds) for combo candidate-bucket building stage",
    )
    p_combo.add_argument(
        "--discovery",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Enable optional symbolic/numeric candidate discovery (SymPy-backed).",
    )
    p_combo.add_argument("--discovery-limit", type=int, default=16, help="Max discovered candidate ids to inject.")
    p_combo.add_argument(
        "--discovery-max-time",
        type=float,
        default=2.0,
        help="Max wall time (seconds) for discovery stage during candidate-bucket building.",
    )
    p_combo.add_argument(
        "--discovery-tools",
        default="sympy",
        help="Comma-separated discovery backends (currently: sympy).",
    )
    p_combo.add_argument(
        "--wide-prefilter",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Widen invariant/prefix prefilters for difficult combo queries (slower, broader).",
    )
    p_combo.add_argument("--max-checks", type=int, default=200_000, help="Max coefficient/shift combinations to evaluate")
    p_combo.add_argument("--max-time", type=float, default=None, help="Max wall time (seconds) for combo search")
    p_combo.add_argument("--total-max-time", type=float, default=None, help="Hard wall time cap (seconds) for the entire combo pipeline")
    p_combo.add_argument("--max-combinations", type=int, default=None, help="Max combination evaluations to attempt (pairs)")
    p_combo.add_argument("--min-score", type=float, default=None, help="Minimum score for combo matches")
    p_combo.add_argument("--max-complexity", type=float, default=None, help="Maximum complexity for combo matches")
    p_combo.add_argument("--rational", action="store_true", help="Solve coefficients over rationals instead of brute-forcing integers")
    p_combo.add_argument("--triples", type=int, default=0, help="Return up to N three-sequence combinations")
    p_combo.add_argument("--triple-candidates", type=int, default=25, help="Max candidates for triple search")
    p_combo.add_argument("--triple-max-checks", type=int, default=300_000, help="Max evaluations for triple search")
    p_combo.add_argument("--triple-max-time", type=float, default=None, help="Max wall time (seconds) for triple search")
    p_combo.add_argument("--triple-max-combinations", type=int, default=None, help="Max combination evaluations to attempt (triples)")
    p_combo.add_argument("--triple-rational", action="store_true", help="Solve triple coefficients over rationals")
    p_combo.add_argument("--triple-min-score", type=float, default=None, help="Minimum score for triple matches")
    p_combo.add_argument("--triple-max-complexity", type=float, default=None, help="Maximum complexity for triple matches")
    p_combo.add_argument("--component-transforms", default="id", help="Comma-separated per-sequence transforms: id,diff,partial_sum")
    p_combo.add_argument("--show-terms", type=int, metavar="N", help="Include first N terms of each match (components + result) in output")
    p_combo.add_argument(
        "--include-ids",
        default="",
        help="Comma-separated OEIS ids to force into the combo candidate pool (e.g., A000045,A000204).",
    )
    _add_exclude_ids_argument(p_combo)
    p_combo.add_argument(
        "--expanded",
        action="store_true",
        help="Also try expanded (DB-wide prefix index) searches for pairs/triples if none are found (slower).",
    )
    p_combo.add_argument(
        "--no-expanded",
        dest="expanded",
        action="store_false",
        help="Disable expanded (DB-wide) combo fallback (useful with --preset max overrides).",
    )
    p_combo.set_defaults(expanded=False)
    p_combo.add_argument(
        "--expanded-max-time",
        type=float,
        default=3.0,
        help="Max wall time (seconds) for expanded pair/triple search (only applies with --expanded).",
    )
    p_combo.add_argument(
        "--expanded-pointwise",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Enable expanded (DB-wide prefix index) pointwise mul fallback. Defaults to --expanded.",
    )
    p_combo.add_argument(
        "--expanded-pointwise-max-time",
        type=float,
        default=None,
        help="Max wall time (seconds) for expanded pointwise fallback (defaults to --expanded-max-time).",
    )
    p_combo.add_argument(
        "--expanded-anchors",
        type=int,
        default=400,
        help="Max anchor sequences to try for expanded triple search (only applies with --expanded).",
    )
    p_combo.add_argument("--variance-band", type=float, default=None, help="Variance band for candidate filtering (overrides config)")
    p_combo.add_argument("--growth-band", type=float, default=None, help="Growth-rate band for candidate filtering")
    p_combo.add_argument("--json", action="store_true", dest="as_json", help="Output JSON")
    p_combo.add_argument("--combo-unfiltered", action="store_true", help="Skip prefix index when building combo candidate pool (use invariant/length filter instead)")
    p_combo.add_argument("--no-combo-unfiltered", dest="combo_unfiltered", action="store_false", help="Use prefix index for combo candidate pool (default).")
    p_combo.set_defaults(combo_unfiltered=False)
    p_combo.add_argument("--pointwise-ops", default="", help="Comma-separated pointwise ops: mul,gcd,lcm")
    p_combo.add_argument("--convolution-ops", default="", help="Comma-separated convolution ops: cauchy,dirichlet")
    p_combo.add_argument("--modclass", type=int, default=0, help="Return up to N mod-class/interleave decompositions (a(mn+r)=...).")
    p_combo.add_argument("--modclass-moduli", default="2,3", help="Comma-separated moduli to try for --modclass (e.g., 2,3,4).")
    p_combo.add_argument("--modclass-max-time", type=float, default=None, help="Max wall time (seconds) for --modclass stage.")
    p_combo.add_argument("--stream", action="store_true", help="Print matches as they are found (text mode only)")
    p_combo.add_argument("--no-stream", dest="stream", action="store_false", help="Disable streaming output (text mode).")
    p_combo.set_defaults(stream=False)
    p_combo.add_argument("--timings", action="store_true", help="Include per-stage timing diagnostics")
    _add_lean_search_flags(p_combo)

    p_analyze = sub.add_parser(
        "analyze",
        help="Run full pipeline (exact, transforms, similarity, combinations).",
    )
    p_analyze.add_argument("sequence", help="Comma or space separated integers")
    p_analyze.add_argument("--db", default=default_db, help="SQLite index path")
    p_analyze.add_argument("--subsequence", action="store_true", help="Allow subsequence matches")
    p_analyze.add_argument("--limit", type=int, default=default_limit, help="Max exact matches")
    p_analyze.add_argument("--tlimit", type=int, default=default_limit, help="Max transform matches")
    p_analyze.add_argument("--prediction-horizon", type=int, default=5, help="How many future indices to compare (0 disables, maximum 64)")
    p_analyze.add_argument("--term-costs", type=_term_costs, help="Compute costs for future indices: INDEX:COST,... (default cost 1)")
    p_analyze.add_argument("--max-term-cost", type=float, help="Only recommend indices at or below this cost")
    p_analyze.add_argument("--index-origin", type=int, default=0, help="Index of the first input term for formulas and predictions")
    p_analyze.add_argument("--bfile-windows", action="store_true", help="Also search contiguous windows deep in local b-files")
    p_analyze.add_argument("--bfile-db", help="B-file manifest (default: bfiles.db beside the catalog)")
    p_analyze.add_argument("--min-match-length", type=int, default=3, help="Minimum query length to consider")
    p_analyze.add_argument("--max-depth", type=int, default=2, help="Max transform chain depth")
    p_analyze.add_argument("--scale-values", default="-3,-2,-1,2,3", help="Comma-separated scale factors (exclude 0,1)")
    p_analyze.add_argument("--beta-values", default="", help="Comma-separated additive constants for affine transforms")
    p_analyze.add_argument("--shift-values", default="1,2", help="Comma-separated forward shifts (drop first k terms)")
    p_analyze.add_argument("--decimate", default="", help="Comma-separated decimation params c or c:d")
    p_analyze.add_argument("--no-diff", action="store_true", help="Disable difference transform")
    p_analyze.add_argument("--no-partial-sum", action="store_true", help="Disable partial sum transform")
    p_analyze.add_argument("--no-abs", action="store_true", help="Disable abs transform")
    p_analyze.add_argument("--no-gcd-norm", action="store_true", help="Disable gcd normalization transform")
    p_analyze.add_argument(
        "--extra-transforms",
        default="",
        help="Comma list of optional transforms. Examples: diff2,cumprod,altsign,reverse,evenodd,movsum3,binomial,invbinomial,euler,eulerogf,inveulerogf,stirling1,stirling2,invstirling1,invstirling2,ogfinv,seriesrev,mobius,rle,rledec,concat,digitsum10,popcount,mod2,xorindex,log2,log10,loge,exp2,omega,bigomega,tau,sigma,phi,v2,vp3,lpf,gpf,rad,squarefree,liouville,ratioint,indexsquare,primeindex,indexpow2,indexfactorial,indextri,indexfib,indexpowk3. Also supports patterns: movsumK, digitsumB, modM, expB, vpP, indexpowkK.",
    )
    p_analyze.add_argument("--json", action="store_true", dest="as_json", help="Output JSON")
    p_analyze.add_argument("--show-terms", type=int, metavar="N", help="Include first N terms of each hit")
    p_analyze.add_argument("--show-formula", action="store_true", help="Include FORMULA text when available")
    p_analyze.add_argument("--exact-max-time", type=float, default=None, help="Max wall time (seconds) for exact-match stage")
    p_analyze.add_argument("--similar", type=int, default=0, help="Return top N similarity-ranked candidates (scale+offset).")
    p_analyze.add_argument("--similarity-max-time", type=float, default=None, help="Max wall time (seconds) for similarity stage")
    p_analyze.add_argument("--min-corr", type=float, default=None, help="Minimum correlation for similarity candidates")
    p_analyze.add_argument("--max-mse", type=float, default=None, help="Maximum MSE for similarity candidates")
    p_analyze.add_argument("--variance-band", type=float, default=None, help="Variance band for candidate filtering (overrides config)")
    p_analyze.add_argument("--growth-band", type=float, default=None, help="Growth-rate band for candidate filtering")
    p_analyze.add_argument("--combos", type=int, default=0, help="Return up to N two-sequence combinations (experimental)")
    p_analyze.add_argument("--combo-candidates", type=int, default=40, help="Max candidate sequences to consider for combos")
    p_analyze.add_argument(
        "--combo-candidate-max-time",
        type=float,
        default=None,
        help="Max wall time (seconds) for combo candidate-bucket building stage",
    )
    p_analyze.add_argument(
        "--combo-discovery",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Enable optional symbolic/numeric discovery during combo candidate-bucket building.",
    )
    p_analyze.add_argument("--combo-discovery-limit", type=int, default=16, help="Max discovered candidate ids to inject.")
    p_analyze.add_argument(
        "--combo-discovery-max-time",
        type=float,
        default=2.0,
        help="Max wall time (seconds) for combo discovery stage.",
    )
    p_analyze.add_argument(
        "--combo-discovery-tools",
        default="sympy",
        help="Comma-separated discovery backends (currently: sympy).",
    )
    p_analyze.add_argument(
        "--combo-wide-prefilter",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Widen combo candidate prefilters for difficult queries (slower, broader).",
    )
    p_analyze.add_argument("--combo-coeffs", default="-3,-2,-1,1,2,3", help="Comma-separated integer coefficients to try in combos")
    p_analyze.add_argument("--combo-max-shift", type=int, default=0, help="Maximum forward shift for combo search")
    p_analyze.add_argument("--combo-max-shift-back", type=int, default=0, help="Maximum backward shift for combo search")
    p_analyze.add_argument("--combo-max-checks", type=int, default=200_000, help="Max coefficient/shift combinations to evaluate for combos")
    p_analyze.add_argument("--combo-max-time", type=float, default=None, help="Max wall time (seconds) for combo search")
    p_analyze.add_argument("--combo-max-combinations", type=int, default=None, help="Max combination evaluations (pairs)")
    p_analyze.add_argument("--combo-min-score", type=float, default=None, help="Minimum score for combo matches")
    p_analyze.add_argument("--combo-max-complexity", type=float, default=None, help="Maximum complexity for combo matches")
    p_analyze.add_argument("--combo-rational", action="store_true", help="Solve combo coefficients over rationals (pairs only)")
    p_analyze.add_argument("--combo-component-transforms", default="id", help="Per-sequence transforms for combos: id,diff,partial_sum")
    p_analyze.add_argument("--triples", type=int, default=0, help="Return up to N three-sequence combinations (experimental, slow)")
    p_analyze.add_argument("--triple-candidates", type=int, default=25, help="Max candidate sequences to consider for triple combos")
    p_analyze.add_argument("--triple-max-checks", type=int, default=300_000, help="Max evaluations for triple combos")
    p_analyze.add_argument("--triple-max-time", type=float, default=None, help="Max wall time (seconds) for triple combos")
    p_analyze.add_argument("--triple-max-combinations", type=int, default=None, help="Max combination evaluations (triples)")
    p_analyze.add_argument("--triple-rational", action="store_true", help="Solve triple coefficients over rationals")
    p_analyze.add_argument("--triple-min-score", type=float, default=None, help="Minimum score for triple combo matches")
    p_analyze.add_argument("--triple-max-complexity", type=float, default=None, help="Maximum complexity for triple combo matches")
    p_analyze.add_argument("--combo-unfiltered", action="store_true", help="Skip prefix index when building combo candidate pool (use invariant/length filter instead)")
    p_analyze.add_argument("--no-combo-unfiltered", dest="combo_unfiltered", action="store_false", help="Use prefix index for combos (default).")
    p_analyze.add_argument(
        "--combo-expanded",
        action="store_true",
        help="Enable expanded (DB-wide prefix index) combo fallback when regular pair/triple search finds no results.",
    )
    p_analyze.add_argument(
        "--no-combo-expanded",
        dest="combo_expanded",
        action="store_false",
        help="Disable expanded (DB-wide) combo fallback (default).",
    )
    p_analyze.add_argument(
        "--combo-expanded-max-time",
        type=float,
        default=0.0,
        help="Max wall time (seconds) for expanded combo fallback (0 = no fallback time cap).",
    )
    p_analyze.add_argument(
        "--combo-expanded-pointwise",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Enable expanded (DB-wide) pointwise mul fallback (defaults to --combo-expanded).",
    )
    p_analyze.add_argument(
        "--combo-expanded-pointwise-max-time",
        type=float,
        default=None,
        help="Max wall time (seconds) for expanded pointwise fallback (defaults to --combo-expanded-max-time).",
    )
    p_analyze.add_argument(
        "--combo-expanded-anchors",
        type=int,
        default=400,
        help="Max anchor sequences to try during expanded triple fallback (triples only).",
    )
    p_analyze.add_argument("--no-subsequence-fallback", action="store_true", help="Do not auto-try subsequence if no prefix hit")
    p_analyze.add_argument("--pointwise-ops", default="", help="Comma-separated pointwise ops for combinations: mul,gcd,lcm")
    p_analyze.add_argument("--pointwise-limit", type=int, default=0, help="Return up to N pointwise combinations (experimental)")
    p_analyze.add_argument("--convolution-ops", default="", help="Comma-separated convolution ops: cauchy,dirichlet")
    p_analyze.add_argument("--convolution-limit", type=int, default=0, help="Return up to N convolution combinations (experimental)")
    p_analyze.add_argument("--modclass", type=int, default=0, help="Return up to N mod-class/interleave decompositions (a(mn+r)=...).")
    p_analyze.add_argument("--modclass-moduli", default="2,3", help="Comma-separated moduli to try for --modclass (e.g., 2,3,4).")
    p_analyze.add_argument("--modclass-max-time", type=float, default=None, help="Max wall time (seconds) for --modclass stage.")
    p_analyze.add_argument("--preset", choices=list(PRESETS.keys()), help="Preset for search depth/limits (fast|deep|max)")
    p_analyze.add_argument("--stream", action="store_true", help="Print results as stages complete (text mode only)")
    p_analyze.add_argument("--no-stream", dest="stream", action="store_false", help="Disable streaming output (text mode).")
    p_analyze.set_defaults(stream=False)
    p_analyze.add_argument("--timings", action="store_true", help="Include per-stage timing diagnostics")
    p_analyze.add_argument("--total-max-time", type=float, default=None, help="Hard wall time cap (seconds) for the entire analyze pipeline")
    p_analyze.add_argument("--transform-max-time", type=float, default=None, help="Max wall time (seconds) for transform search")
    p_analyze.add_argument("--transform-min-score", type=float, default=None, help="Minimum score for transform matches")
    p_analyze.add_argument("--transform-max-complexity", type=float, default=None, help="Maximum complexity for transform chains")
    p_analyze.add_argument("--allow-constant-transforms", action="store_true", help="Keep constant transform outputs (default: drop)")
    p_analyze.add_argument("--checkpoint", default="", help="Path for saving analyze results and in-progress search positions")
    p_analyze.add_argument("--resume", action="store_true", help="Resume from --checkpoint when context is compatible")
    p_analyze.add_argument(
        "--rerank",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Enable explanation reranking. Defaults to enabled for --preset deep|max.",
    )
    p_analyze.add_argument("--rerank-limit", type=int, default=0, help="Top-K explanations to keep after reranking (0 = auto).")
    p_analyze.add_argument(
        "--rerank-default-quota",
        type=int,
        default=1,
        help="Per-family quota for reranking pass (phase 1 fairness step).",
    )
    p_analyze.add_argument(
        "--rerank-quotas",
        default="",
        help="Comma-separated family quotas like transform=2,pointwise=1,convolution=1.",
    )
    p_analyze.set_defaults(combo_unfiltered=False, combo_expanded=False)
    _add_exclude_ids_argument(p_analyze)
    _add_lean_search_flags(p_analyze)

    p_selfcheck = sub.add_parser("selfcheck", help="Run offline sanity checks (regressions + random combos).")
    p_selfcheck.add_argument("--db", default=default_db, help="SQLite index path")
    p_selfcheck.add_argument("--regressions", default="docs/regressions.json", help="Path to regression cases JSON")
    p_selfcheck.add_argument(
        "--no-regressions",
        dest="run_regressions",
        action="store_false",
        help="Skip regression cases (useful with small custom DBs).",
    )
    p_selfcheck.set_defaults(run_regressions=True)
    p_selfcheck.add_argument("--random-trials", type=int, default=0, help="Run N random combo sanity trials (requires a built DB)")
    p_selfcheck.add_argument("--pointwise-trials", type=int, default=0, help="Run N random pointwise (mul) trials (fast)")
    p_selfcheck.add_argument(
        "--convolution-trials",
        type=int,
        default=0,
        help="Run N random convolution trials (randomly chooses cauchy/dirichlet; fast)",
    )
    p_selfcheck.add_argument("--seed", type=int, default=0, help="RNG seed for random trials (deterministic)")
    p_selfcheck.add_argument("--qlen", type=int, default=8, help="Query length per random trial (>=5 recommended)")
    p_selfcheck.add_argument("--min-length", type=int, default=30, help="Minimum stored length for randomly chosen component sequences")
    p_selfcheck.add_argument("--scan-stride", type=int, default=100, help="Prefer A-numbers divisible by this for expanded pair trials")
    p_selfcheck.add_argument("--pair-max-time", type=float, default=6.0, help="Max seconds per expanded-pair random trial")
    p_selfcheck.add_argument("--pointwise-max-time", type=float, default=0.75, help="Max seconds per pointwise random trial")
    p_selfcheck.add_argument("--convolution-max-time", type=float, default=0.75, help="Max seconds per convolution random trial")
    p_selfcheck.add_argument("--pairs-only", action="store_true", help="Only run expanded pair trials")
    p_selfcheck.add_argument("--triples-only", action="store_true", help="Only run triple-in-bucket trials")
    p_selfcheck.add_argument("--fail-fast", action="store_true", help="Stop on first failing regression case")
    p_selfcheck.add_argument("--json", action="store_true", dest="as_json", help="Output JSON")

    if not advanced_help:
        lean_keep = {
            "--db",
            "--json",
            "--exclude-id",
            "--exclude-ids",
            "--fast",
            "--deep",
            "--max",
            "--time-cap",
            "--help-advanced",
        }
        _suppress_advanced_search_flags(p_match, lean_keep)
        _suppress_advanced_search_flags(p_tsearch, lean_keep)
        _suppress_advanced_search_flags(p_combo, lean_keep)
        _suppress_advanced_search_flags(p_analyze, lean_keep)

    # Expose subparser choices so `_expand_preset_argv` can map preset keys to real flags.
    global _SUBPARSER_CHOICES
    _SUBPARSER_CHOICES = dict(sub.choices)
    rewritten_argv, rewrite_err = _rewrite_search_argv(list(argv))
    if rewrite_err:
        print(rewrite_err, file=sys.stderr)
        return 2
    argv = _expand_preset_argv(rewritten_argv)
    args = parser.parse_args(argv)
    if args.cmd == "match" and isinstance(args.sequence, list):
        args.sequence = " ".join(args.sequence)
    _apply_time_cap_overrides(args)

    if args.cmd in {"match", "tsearch", "combo", "analyze", "selfcheck"}:
        _warn_if_db_missing_indexes(Path(args.db), as_json=bool(getattr(args, "as_json", False)))
        _warn_if_data_stale(
            stripped_path=Path(default_stripped),
            names_path=Path(default_names),
            keywords_path=Path(default_keywords),
            db_path=Path(args.db),
            metadata_path=Path(default_metadata_path),
            max_age_days=default_freshness_max_age_days,
            warn_on_stale=default_warn_on_stale,
            as_json=bool(getattr(args, "as_json", False)),
        )

    if args.cmd == "quasipolynomial":
        from .quasipolynomial import detect_quasipolynomial

        try:
            terms = [int(token) for token in args.sequence.replace(",", " ").split()]
        except ValueError:
            p_quasi.error("expected a sequence of integers")
        if not terms:
            p_quasi.error("expected at least one term")
        fit = detect_quasipolynomial(terms, index_origin=args.index_origin)
        if args.as_json:
            print(json.dumps({"schema_version": SCHEMA_VERSION, "quasipolynomial": fit}, indent=2))
        else:
            print(format_quasipolynomial(fit) if fit else "No supported quasipolynomial fit.")
        return 0

    if args.cmd == "ui":
        from .web import serve

        try:
            serve(host=args.host, port=args.port, open_browser=not args.no_browser)
        except OSError as exc:
            print(f"oeis ui: {exc}", file=sys.stderr)
            return 1
        return 0

    if args.cmd == "opportunities":
        from .opportunities import research_opportunities

        try:
            result = research_opportunities(
                args.query, db_path=args.db, kind=args.kind, limit=args.limit, scan_limit=args.scan_limit,
                before=args.before, oeisdata=args.oeisdata,
            )
        except (ValueError, OSError, sqlite3.Error) as exc:
            print(f"opportunities: {exc}", file=sys.stderr)
            return 2
        if args.as_json:
            print(json.dumps(result, indent=2))
            return 0
        for lead in result["results"]:
            print(f"{lead['id']} [{lead['kind']}] {lead['name'] or ''}")
            print(f"  {lead['reason']}")
            if lead.get("formula"):
                print(f"  {lead['formula']}")
        for kind, scan in result["diagnostics"]["scans"].items():
            cursor = f"; next: --kind {kind} --before {scan['next_before']}" if scan["next_before"] else ""
            print(f"{kind}: {scan['found']} leads in {scan['scanned']} entries{cursor}")
        return 0

    if args.cmd in {"affine", "affine-index"}:
        from .affine import SIGNATURE_LENGTHS, build_affine_index, format_affine, search_affine

        try:
            if args.cmd == "affine-index":
                stats = build_affine_index(args.db)
                if args.as_json:
                    print(json.dumps({"schema_version": SCHEMA_VERSION, **stats}, indent=2))
                else:
                    print(f"Indexed {stats['signatures']:,} affine signatures in {stats['db']}.")
            else:
                terms = [int(token) for token in args.sequence.replace(",", " ").split()]
                if len(terms) < SIGNATURE_LENGTHS[0] or args.limit <= 0:
                    raise ValueError(f"expected at least {SIGNATURE_LENGTHS[0]} terms and a positive limit")
                matches = search_affine(args.db, terms, limit=args.limit, exclude_ids=_parse_oeis_ids(args.exclude_ids),
                                        include_identity=True, require_index=True)
                if args.as_json:
                    print(json.dumps({"schema_version": SCHEMA_VERSION, "query": terms, "affine_matches": matches}, indent=2))
                elif matches:
                    for row in matches:
                        print(format_affine(row))
                else:
                    print("No verified affine matches.")
        except (ValueError, OSError, sqlite3.Error) as exc:
            print(f"{args.cmd}: {exc}", file=sys.stderr)
            return 2
        return 0

    if args.cmd in {"search", "search-index"}:
        from .search import build_search_profiles, search_catalog
        from .search_metadata import build_search_metadata

        try:
            if args.cmd == "search-index":
                metadata = build_search_metadata(Path(args.db), Path(args.oeisdata))
                result = {**build_search_profiles(Path(args.db)), "metadata": metadata}
            else:
                result = search_catalog(args.query, db_path=args.db, rank=args.rank, limit=args.limit, offset=args.offset)
        except (ValueError, OSError, sqlite3.Error) as exc:
            print(f"{args.cmd}: {exc}", file=sys.stderr)
            return 2
        if args.as_json:
            print(json.dumps(result, indent=2))
        elif args.cmd == "search-index":
            print(f"Ranked {result['profiles']} sequences; enriched metadata: {result['enriched_metadata']}")
        else:
            print(f"{result['total']} matches; ranking={result['ranking']} (heuristic scores /100)")
            for row in result["results"]:
                print(f"{row['position']:>3}. {row['id']}  discovery={row['discovery']:.2f}  notability={row['notability']:.2f}  balanced={row['balanced']:.2f}  {row['name'] or ''}")
                structure = row["evidence"]["structure"]
                print(f"     {structure['model'] or structure['status']}; held-out {structure['holdout_passed']}/{structure['holdout_terms']}; domain hints: {', '.join(row['evidence']['connections']['families']) or 'none'}")
                if fit := structure.get("quasipolynomial"):
                    print(f"     {fit['formula']}")
            if result["diagnostics"]["hint"]:
                print(result["diagnostics"]["hint"])
        return 0

    if args.cmd == "build-index":
        stripped_path = Path(args.stripped)
        names_path = Path(args.names)
        keywords_path = Path(args.keywords)
        db_path = Path(args.db)
        stats = build_index(
            stripped_path,
            names_path,
            keywords_path,
            db_path,
            max_terms=args.max_terms,
            oeisdata_root=Path(args.oeisdata),
            offsets_path=Path(args.offsets) if args.offsets else None,
            formulas_path=Path(args.formulas) if args.formulas else None,
        )
        try:
            update_build_metadata(
                Path(args.metadata),
                db_path=db_path,
                stripped_path=stripped_path,
                names_path=names_path,
                keywords_path=keywords_path,
                max_terms=args.max_terms,
                build_stats=stats,
            )
        except Exception as exc:
            print(f"Warning: failed to update freshness metadata: {exc}", file=sys.stderr)
        print(f"Inserted {stats['inserted']} sequences into {stats['db']}")
        return 0

    if args.cmd == "sync":
        stripped_path = Path(args.stripped)
        names_path = Path(args.names)
        keywords_path = Path(args.keywords)
        oeisdata_path = Path(args.oeisdata)
        stats = sync_data(
            stripped_url=args.stripped_url,
            names_url=args.names_url,
            keywords_url=args.keywords_url or None,
            stripped_path=stripped_path,
            names_path=names_path,
            keywords_path=keywords_path,
            force=args.force,
            clone_oeisdata=args.clone_oeisdata,
            oeisdata_path=oeisdata_path,
            oeisdata_url=args.oeisdata_url,
        )
        try:
            update_sync_metadata(
                Path(args.metadata),
                stripped_source=args.stripped_url,
                names_source=args.names_url,
                keywords_source=args.keywords_url or None,
                oeisdata_source=args.oeisdata_url if args.clone_oeisdata else None,
                stripped_path=stripped_path,
                names_path=names_path,
                keywords_path=keywords_path,
                oeisdata_path=oeisdata_path if args.clone_oeisdata else None,
                sync_stats=stats,
            )
        except Exception as exc:
            print(f"Warning: failed to update freshness metadata: {exc}", file=sys.stderr)
        for label in ("stripped", "names", "keywords", "oeisdata"):
            if label in stats:
                s = stats[label]
                size = f" ({s.get('bytes', 0)} bytes)" if "bytes" in s else ""
                print(f"{label}: {s['status']}{size} -> {s['path']}")
        print("Note: OEIS data is CC BY-SA 4.0; include attribution when redistributing.")
        return 0

    if args.cmd == "status":
        report = build_status_report(
            stripped_path=Path(args.stripped),
            names_path=Path(args.names),
            keywords_path=Path(args.keywords),
            db_path=Path(args.db),
            metadata_path=Path(args.metadata),
            max_age_days=float(args.max_age_days),
        )
        refresh_result: dict[str, object] | None = None
        exit_code = 0

        if bool(args.refresh_if_stale) and bool((report.get("freshness") or {}).get("is_stale")):
            refresh_result = {"attempted": True, "ok": False}
            stripped_path = Path(args.stripped)
            names_path = Path(args.names)
            keywords_path = Path(args.keywords)
            oeisdata_path = Path(args.oeisdata)
            db_path = Path(args.db)
            try:
                sync_stats = sync_data(
                    stripped_url=args.stripped_url,
                    names_url=args.names_url,
                    keywords_url=args.keywords_url or None,
                    stripped_path=stripped_path,
                    names_path=names_path,
                    keywords_path=keywords_path,
                    force=True,
                    clone_oeisdata=bool(args.clone_oeisdata),
                    oeisdata_path=oeisdata_path,
                    oeisdata_url=args.oeisdata_url,
                )
                update_sync_metadata(
                    Path(args.metadata),
                    stripped_source=args.stripped_url,
                    names_source=args.names_url,
                    keywords_source=args.keywords_url or None,
                    oeisdata_source=args.oeisdata_url if args.clone_oeisdata else None,
                    stripped_path=stripped_path,
                    names_path=names_path,
                    keywords_path=keywords_path,
                    oeisdata_path=oeisdata_path if args.clone_oeisdata else None,
                    sync_stats=sync_stats,
                )
                build_stats = build_index(
                    stripped_path,
                    names_path,
                    keywords_path,
                    db_path,
                    max_terms=int(args.max_terms),
                    oeisdata_root=oeisdata_path if args.clone_oeisdata else None,
                )
                update_build_metadata(
                    Path(args.metadata),
                    db_path=db_path,
                    stripped_path=stripped_path,
                    names_path=names_path,
                    keywords_path=keywords_path,
                    max_terms=int(args.max_terms),
                    build_stats=build_stats,
                )
                refresh_result.update(
                    {
                        "ok": True,
                        "sync": sync_stats,
                        "build": build_stats,
                    }
                )
            except Exception as exc:
                refresh_result["error"] = str(exc)
                exit_code = 2
            report = build_status_report(
                stripped_path=Path(args.stripped),
                names_path=Path(args.names),
                keywords_path=Path(args.keywords),
                db_path=Path(args.db),
                metadata_path=Path(args.metadata),
                max_age_days=float(args.max_age_days),
            )
        elif bool(args.refresh_if_stale):
            refresh_result = {"attempted": False, "reason": "not_stale"}

        if refresh_result is not None:
            report["refresh"] = refresh_result

        if args.as_json:
            print(json.dumps(report, indent=2, default=str))
            return exit_code

        freshness = report.get("freshness") or {}
        age_days = freshness.get("age_days")
        age_txt = f"{float(age_days):.1f}d" if age_days is not None else "unknown"
        freshness_state = "stale" if freshness.get("is_stale") else "fresh"
        print(f"Status: {'ready' if report.get('ready') else 'degraded'}")
        print(
            "Freshness: "
            f"{freshness_state} (age={age_txt}, threshold={float(freshness.get('max_age_days') or 0.0):.1f}d, "
            f"last_sync={freshness.get('last_sync_utc') or 'unknown'})"
        )

        paths = report.get("paths") or {}
        for label in ("stripped", "names", "keywords"):
            marker = paths.get(label) or {}
            state = "ok" if marker.get("exists") else "missing"
            size = f"{int(marker.get('bytes'))} bytes" if marker.get("bytes") is not None else "n/a"
            mtime = marker.get("mtime_utc") or "n/a"
            print(f"{label}: {state} ({size}, mtime={mtime}) -> {marker.get('path')}")

        db_info = paths.get("db") or {}
        db_state = "ok" if db_info.get("exists") else "missing"
        db_seq = db_info.get("sequence_count")
        seq_txt = f", sequences={db_seq}" if db_seq is not None else ""
        print(f"db: {db_state}{seq_txt} -> {db_info.get('path')}")
        missing_indexes = db_info.get("missing_recommended_indexes") or []
        if missing_indexes:
            preview = ", ".join(missing_indexes[:5])
            suffix = "" if len(missing_indexes) <= 5 else f", ... (+{len(missing_indexes) - 5} more)"
            print(f"db indexes: missing {preview}{suffix}")
            print(f"Tip: oeis optimize-db --db {db_info.get('path')}")
        else:
            print("db indexes: ok")

        if refresh_result is not None:
            if refresh_result.get("attempted") and refresh_result.get("ok"):
                print("Refresh: completed (sync + build-index).")
            elif refresh_result.get("attempted") and not refresh_result.get("ok"):
                print(f"Refresh: failed ({refresh_result.get('error')})")
            else:
                print("Refresh: skipped (not stale).")

        for warning in report.get("warnings") or []:
            print(f"Warning: {warning}")
        return exit_code

    if args.cmd == "bfetch":
        ids = _parse_oeis_ids(args.ids)
        if not ids:
            print("No valid OEIS ids found.")
            return 2
        stats = fetch_bfiles(
            ids,
            dest_root=Path(args.dest),
            force=bool(args.force),
            base_url=str(args.base_url),
        )
        exit_code = 2 if int(stats.get("failed") or 0) > 0 else 0
        if args.as_json:
            print(json.dumps(stats, indent=2))
            return exit_code
        print(
            f"bfetch: downloaded={stats['downloaded']} skipped={stats['skipped']} "
            f"failed={stats['failed']} -> {stats['dest_root']}"
        )
        for row in stats.get("files") or []:
            if row.get("status") == "failed":
                print(f"{row['id']}: failed ({row.get('error')})")
        return exit_code

    if args.cmd == "bindex":
        try:
            stats = build_bfile_index(Path(args.files_root), Path(args.db), rebuild=bool(args.rebuild))
        except FileNotFoundError as exc:
            print(f"Missing b-file root: {exc}")
            return 2
        if args.as_json:
            print(json.dumps(stats, indent=2))
            return 0
        print(
            f"bindex: canonical={stats['manifest_rows']} updated={stats['files_updated']} "
            f"unchanged={stats['skipped_unchanged']} auxiliary_ignored={stats['auxiliary_ignored']} "
            f"lfs_pointers={stats['lfs_pointers']} -> {stats['db']}"
        )
        if int(stats.get("lfs_pointers") or 0) > 0:
            print("Note: some files are Git LFS pointers; fetch real b-files first.")
        return 0

    if args.cmd == "bsearch":
        try:
            result = search_bfile_index(
                Path(args.db),
                args.value,
                limit=max(1, int(args.limit)),
                oeis_db=Path(args.oeis_db),
                threads=max(0, int(args.threads)),
                max_time_s=args.max_time,
                refresh_cache=bool(args.refresh_cache),
            )
        except FileNotFoundError as exc:
            print(f"Missing b-file data: {exc}")
            return 2
        except Exception as exc:
            print(f"bsearch failed: {exc}")
            return 2
        if args.as_json:
            print(json.dumps(result, indent=2))
            return 0
        source = "cache" if result.get("cached") else f"raw scan {result.get('scan_seconds', 0):.1f}s"
        print(f"value={result['value']} sequences={result['total']} source={source} db={args.db}")
        for row in result.get("matches") or []:
            name = f" - {row['name']}" if row.get("name") else ""
            print(f"{row['rank']:>2}. {row['id']} n={row['n']}{name}")
        if result.get("truncated"):
            extra = int(result["total"]) - len(result.get("matches") or [])
            print(f"... and {extra} more")
        return 0

    if args.cmd == "bwindow":
        import re

        try:
            terms = [int(token) for token in re.split(r"[,\s]+", args.terms) if token]
            result = search_bfile_windows(
                Path(args.db), terms, oeis_db=Path(args.oeis_db),
                limit=args.limit, threads=args.threads, max_time_s=args.max_time,
            )
        except (ValueError, OSError, RuntimeError, sqlite3.Error) as exc:
            print(f"bwindow failed: {exc}", file=sys.stderr)
            return 2
        if args.as_json:
            print(json.dumps(result, indent=2))
            return 0
        print(f"windows={result['total']} anchor={result['anchor']['value']} scan={result['scan_seconds']:.1f}s")
        for row in result["matches"]:
            name = f" - {row['name']}" if row["name"] else ""
            print(f"{row['rank']:>2}. {row['id']} n={row['n']}..{row['end_n']}{name}")
        if result["truncated"]:
            print(f"... and {result['total'] - len(result['matches'])} more")
        return 0

    if args.cmd == "optimize-db":
        db_path = Path(args.db)
        stats = ensure_db_indexes(db_path, analyze=bool(args.analyze))
        if getattr(args, "add_prefix_shifts", False):
            try:
                from .storage import ensure_prefix_shifts

                shift_stats = ensure_prefix_shifts(db_path, max_shift=int(getattr(args, "max_prefix_shift", 5)))
                stats.update(
                    {
                        "prefix_shift_columns_added": shift_stats.get("added_columns") or [],
                        "prefix_shift_rows_updated": int(shift_stats.get("updated_rows") or 0),
                        "prefix_shift_max_shift": int(shift_stats.get("max_shift") or 0),
                    }
                )
            except Exception as e:
                stats["prefix_shift_error"] = str(e)
        if args.as_json:
            print(json.dumps(stats, indent=2))
            return 0

        created = stats.get("created") or []
        missing_cols = stats.get("missing_columns") or []
        analyzed = bool(stats.get("analyzed"))
        prefix_added = stats.get("prefix_shift_columns_added") or []
        prefix_rows = int(stats.get("prefix_shift_rows_updated") or 0)
        prefix_err = stats.get("prefix_shift_error") or ""

        print(f"DB: {db_path}")
        if created:
            print(f"Created {len(created)} index(es):")
            for name in created:
                print(f"  - {name}")
        else:
            print("No new indexes created (already optimized).")
        if prefix_added:
            print(f"\nAdded {len(prefix_added)} shifted prefix column(s):")
            for name in prefix_added:
                print(f"  - {name}")
            print(f"Backfilled shifted prefixes for {prefix_rows} row(s).")
        if prefix_err:
            print(f"\nWarning: failed to add/backfill shifted prefixes: {prefix_err}")
        if missing_cols:
            print("\nNote: DB is missing some optional columns, so some indexes were skipped:")
            for col in missing_cols:
                print(f"  - {col}")
        if analyzed:
            print("\nSQLite ANALYZE completed.")
        return 0

    if args.cmd == "match":
        import time

        excluded_ids = set(_parse_oeis_ids(args.exclude_ids))

        def _overfetch_limit(limit: int | None) -> int | None:
            return limit + len(excluded_ids) if limit is not None and limit > 0 else limit

        def _filter_excluded(rows: list) -> list:
            kept = [row for row in rows if row.id not in excluded_ids]
            return kept[: args.limit] if args.limit is not None and args.limit > 0 else kept

        deadline_s: float | None = None
        if getattr(args, "time_cap", None) is not None:
            try:
                deadline_s = time.perf_counter() + max(0.0, float(args.time_cap))
            except (TypeError, ValueError):
                deadline_s = None

        def _timed_out() -> bool:
            return deadline_s is not None and time.perf_counter() >= deadline_s

        field_query, field_query_error = _parse_field_query(args.sequence)
        if field_query_error is not None:
            print(field_query_error)
            return 2
        if field_query is not None:
            db_path = Path(args.db)
            seqs = []
            for seq in iter_sequences(db_path):
                if _timed_out():
                    break
                if seq.id in excluded_ids:
                    continue
                if not _match_field_query(seq, field_query):
                    continue
                seqs.append(seq)
                if args.limit is not None and len(seqs) >= int(args.limit):
                    break
            is_keyword_only = _field_query_is_keyword_only(field_query)
            keyword_diag = field_query.keywords[0] if is_keyword_only and len(field_query.keywords) == 1 else None
            match_type = "keyword" if is_keyword_only else "fielded"
            if args.as_json:
                out = [
                    {
                        "id": s.id,
                        "name": s.name,
                        "match_type": match_type,
                        "offset": 0,
                        "length": s.length,
                        **({"keywords": s.keywords} if s.keywords is not None else {}),
                        **({"formula": s.formula} if args.show_formula and s.formula else {}),
                        **({"terms": s.terms[: args.show_terms]} if args.show_terms is not None else {}),
                    }
                    for s in seqs
                ]
                payload = {
                    "query": [],
                    "query_text": args.sequence,
                    "matches": out,
                    "similarity": [],
                    "diagnostics": {
                        "field_query": _field_query_to_dict(field_query),
                        "excluded_ids": sorted(excluded_ids),
                        **({"keyword_query": keyword_diag} if keyword_diag is not None else {}),
                        **({"timed_out": True} if _timed_out() else {}),
                    },
                }
                print(json.dumps(payload, indent=2))
            else:
                if not seqs:
                    if is_keyword_only and keyword_diag is not None:
                        print(f"No keyword matches found for '{keyword_diag}'.")
                    else:
                        print("No fielded matches found.")
                for s in seqs:
                    name = f" - {s.name}" if s.name else ""
                    keywords_disp = f" keywords={','.join(s.keywords)}" if s.keywords else ""
                    snippet = f" terms={','.join(str(t) for t in s.terms[: args.show_terms])}" if args.show_terms is not None else ""
                    formula_txt = _fmt_formula(s.formula) if args.show_formula else ""
                    formula_disp = f" formula={formula_txt}" if formula_txt else ""
                    if is_keyword_only and keyword_diag is not None:
                        label = f"keyword:{keyword_diag}"
                    else:
                        label = "fielded"
                    print(f"{s.id} [{label}] len={s.length}{name}{keywords_disp}{snippet}{formula_disp}")
            return 0

        try:
            query = parse_query(
                args.sequence,
                min_match_length=args.min_match_length,
                allow_subsequence=args.subsequence,
            )
        except QueryParseError as e:
            print(f"Invalid query: {e}")
            return 2
        db_path = Path(args.db)
        matches = _filter_excluded(
            match_exact_db(query, db_path, limit=_overfetch_limit(args.limit), snippet_len=args.show_terms)
        )
        fallback_used = False
        if not matches and not args.subsequence and not args.no_subsequence_fallback and not _timed_out():
            try:
                fq = parse_query(
                    args.sequence,
                    min_match_length=args.min_match_length,
                    allow_subsequence=True,
                )
            except QueryParseError as e:
                print(f"Invalid query (fallback): {e}")
                return 2
            matches = _filter_excluded(
                match_exact_db(fq, db_path, limit=_overfetch_limit(args.limit), snippet_len=args.show_terms)
            )
            fallback_used = True
        sim_matches = (
            rank_candidates_for_query(
                query,
                db_path,
                top_k=args.similar + len(excluded_ids),
                min_corr=args.min_corr,
                max_mse=args.max_mse,
                variance_band=args.variance_band,
                growth_band=args.growth_band,
                deadline_s=deadline_s,
            )
            if args.similar
            else []
        )
        sim_matches = [candidate for candidate in sim_matches if candidate.record.id not in excluded_ids][: args.similar]
        if args.as_json:
            out = [
                {
                    "id": m.id,
                    "name": m.name,
                    "match_type": m.match_type,
                    "offset": m.offset,
                    "length": m.length,
                    "evidence": m.evidence,
                    **({"formula": m.formula} if args.show_formula and m.formula else {}),
                    **({"terms": m.snippet} if m.snippet is not None else {}),
                    **({"score": m.score} if m.score is not None else {}),
                }
                for m in matches
            ]
            sim = [candidate.to_dict() for candidate in sim_matches]
            diag = {
                "variance_band": args.variance_band,
                "growth_band": args.growth_band,
                "excluded_ids": sorted(excluded_ids),
            }
            if fallback_used:
                diag["subsequence_fallback"] = True
            if _timed_out():
                diag["timed_out"] = True
            payload = {"query": query.terms, "matches": out, "similarity": sim, "diagnostics": diag}
            print(json.dumps(payload, indent=2))
        else:
            if not matches:
                print("No matches found.")
            for m in matches:
                name = f" - {m.name}" if m.name else ""
                snippet = ""
                if m.snippet is not None:
                    snippet = " terms=" + ",".join(str(t) for t in m.snippet)
                score = f" score={m.score:.2f}" if m.score is not None else ""
                formula_txt = _fmt_formula(m.formula) if args.show_formula else ""
                formula_disp = f" formula={formula_txt}" if formula_txt else ""
                print(f"{m.id} [{m.match_type} @ {m.offset}] len={m.length}{_fmt_match_evidence(m.evidence)}{name}{score}{snippet}{formula_disp}")
            if sim_matches:
                print("\nSimilarity candidates:")
                for c in sim_matches:
                    print(_fmt_similarity_line(c.to_dict()))
            if fallback_used and not matches:
                print("\n(Fell back to subsequence search)")
        return 0

    if args.cmd == "tsearch":
        stream_text = bool(getattr(args, "stream", False) and not args.as_json)
        excluded_ids = set(_parse_oeis_ids(args.exclude_ids))
        try:
            query = parse_query(
                args.sequence,
                min_match_length=args.min_match_length,
                allow_subsequence=args.subsequence,
            )
        except QueryParseError as e:
            print(f"Invalid query: {e}")
            return 2

        scale_vals = _parse_int_list(args.scale_values)
        shift_vals = _parse_int_list(args.shift_values)
        beta_vals = _parse_int_list(args.beta_values)
        decimate_params = _parse_decimate(args.decimate)
        extras = _parse_extra_transforms(args.extra_transforms)
        transforms = default_transforms(
            scale_values=scale_vals,
            beta_values=beta_vals,
            shift_values=shift_vals,
            allow_alt_sign=extras["alt_sign"],
            allow_diff=not args.no_diff,
            diff_orders=(1, 2) if (not args.no_diff and extras["diff2"]) else (1,),
            allow_partial_sum=not args.no_partial_sum,
            allow_cumprod=extras["cumprod"],
            allow_abs=not args.no_abs,
            allow_gcd_norm=not args.no_gcd_norm,
            decimate_params=decimate_params,
            allow_reverse=extras["reverse"],
            allow_even_odd=extras["evenodd"],
            moving_sum_windows=tuple(sorted(set((2,) if extras["movsum2"] else ()) | set(extras["movsum_windows"]))),
            allow_popcount=extras["popcount"],
            allow_digit_sum=extras["digitsum"],
            digit_sum_bases=extras["digit_bases"],
            modulus_values=extras["mod_values"],
            allow_xor_index=extras["xor_index"],
            allow_rle=extras["rle"],
            allow_rle_decode=extras["rle_dec"],
            allow_concat=extras["concat"],
            allow_binomial=extras["binomial"],
            allow_euler=extras["euler"],
            allow_mobius=extras["mobius"],
            allow_log=bool(extras["log_bases"]),
            log_bases=extras["log_bases"],
            allow_exp=bool(extras["exp_bases"]),
            exp_bases=extras["exp_bases"],
            allow_omega=extras["omega"],
            allow_bigomega=extras["bigomega"],
            allow_tau=extras["tau"],
            allow_sigma=extras["sigma"],
            allow_phi=extras["phi"],
            allow_v2=extras["v2"],
            vp_values=extras["vp_values"],
            allow_lpf=extras["lpf"],
            allow_gpf=extras["gpf"],
            allow_rad=extras["rad"],
            allow_squarefree=extras["squarefree"],
            allow_liouville=extras["liouville"],
            allow_ratio_int=extras["ratio_int"],
            allow_index_square=extras["index_square"],
            allow_prime_index=extras["prime_index"],
            allow_index_pow2=extras["index_pow2"],
            allow_index_factorial=extras["index_factorial"],
            allow_index_triangular=extras["index_triangular"],
            allow_index_fibonacci=extras["index_fibonacci"],
            index_power_values=extras["index_power_values"],
            allow_inverse_binomial=extras["inv_binomial"],
            allow_euler_ogf=extras["euler_ogf"],
            allow_inverse_euler_ogf=extras["inv_euler_ogf"],
            allow_stirling1=extras["stirling1"],
            allow_stirling2=extras["stirling2"],
            allow_inverse_stirling1=extras["inv_stirling1"],
            allow_inverse_stirling2=extras["inv_stirling2"],
            allow_ogf_inverse=extras["ogf_inverse"],
            allow_series_reversion=extras["series_reversion"],
        )

        printed_transform: dict[tuple[str, str], tuple[str, float | None]] = {}
        printed_transform_count = 0

        def _fmt_transform_line(m) -> str:
            name = f" - {m.name}" if m.name else ""
            snippet = ""
            if m.snippet is not None:
                snippet = " terms=" + ",".join(str(t) for t in m.snippet)
            if m.transformed_terms is not None:
                snippet += " transformed=" + ",".join(str(t) for t in m.transformed_terms)
            expl = m.explanation or m.transform_desc or ""
            tdesc = f" via {expl}" if expl else ""
            if m.symbolic:
                tdesc += f" [{m.symbolic}]"
            score = f" score={m.score:.2f}" if m.score is not None else ""
            formula_txt = _fmt_formula(m.formula) if args.show_formula else ""
            formula_disp = f" formula={formula_txt}" if formula_txt else ""
            return f"{m.id} [{m.match_type} @ {m.offset}] len={m.length}{_fmt_match_evidence(m.evidence)}{name}{tdesc}{score}{snippet}{formula_disp}"

        def _on_transform_match(m) -> None:
            nonlocal printed_transform_count
            key = (m.id, m.match_type)
            if key in printed_transform:
                return
            if args.limit is not None and printed_transform_count >= int(args.limit):
                return
            printed_transform[key] = (m.transform_desc or "", m.score)
            printed_transform_count += 1
            print(_fmt_transform_line(m), flush=True)

        snip = _choose_snippet_len(query.terms, args.show_terms)
        if args.limit and args.limit > 0:
            if stream_text:
                print("Transform matches:", flush=True)
            matches = search_transform_matches(
                query,
                Path(args.db),
                max_depth=args.max_depth,
                transforms=transforms,
                limit=args.limit,
                snippet_len=snip,
                full_scan=args.preset in ("deep", "max"),
                max_time_s=args.max_time,
                min_score=args.transform_min_score,
                max_complexity=args.transform_max_complexity,
                variance_band=args.variance_band,
                growth_band=args.growth_band,
                allow_constant_outputs=args.allow_constant_transforms,
                exclude_ids=excluded_ids,
                on_match=_on_transform_match if stream_text else None,
            )
        else:
            matches = []

        if args.as_json:
            out = [
                {
                    "id": m.id,
                    "name": m.name,
                    "match_type": m.match_type,
                    "offset": m.offset,
                    "length": m.length,
                    "transform": m.transform_desc,
                    "evidence": m.evidence,
                    **({"formula": m.formula} if args.show_formula and m.formula else {}),
                    **({"explanation": m.explanation} if m.explanation else {}),
                    **({"latex": m.latex} if m.latex else {}),
                    **({"symbolic": m.symbolic} if m.symbolic else {}),
                    **({"symbolic_latex": m.symbolic_latex} if m.symbolic_latex else {}),
                    **({"terms": m.snippet} if m.snippet is not None else {}),
                    **({"transformed_terms": m.transformed_terms} if m.transformed_terms is not None else {}),
                }
                for m in matches
            ]
            print(
                json.dumps(
                    {"query": query.terms, "matches": out, "diagnostics": {"excluded_ids": sorted(excluded_ids)}},
                    indent=2,
                )
            )
            return 0
        else:
            if stream_text:
                if not matches:
                    print("  (none)", flush=True)
                else:
                    # Print any new/better final results not already streamed.
                    for m in matches:
                        key = (m.id, m.match_type)
                        cur = (m.transform_desc or "", m.score)
                        if printed_transform.get(key) != cur:
                            print(_fmt_transform_line(m), flush=True)
                return 0
            if not matches:
                print("No matches found.")
            for m in matches:
                name = f" - {m.name}" if m.name else ""
                snippet = ""
                if m.snippet is not None:
                    snippet = " terms=" + ",".join(str(t) for t in m.snippet)
                if m.transformed_terms is not None:
                    snippet += " transformed=" + ",".join(str(t) for t in m.transformed_terms)
                expl = m.explanation or m.transform_desc or ""
                tdesc = f" via {expl}" if expl else ""
                if m.symbolic:
                    tdesc += f" [{m.symbolic}]"
                formula_txt = _fmt_formula(m.formula) if args.show_formula else ""
                formula_disp = f" formula={formula_txt}" if formula_txt else ""
                print(f"{m.id} [{m.match_type} @ {m.offset}] len={m.length}{_fmt_match_evidence(m.evidence)}{name}{tdesc}{formula_disp}{snippet}")
            return 0

    if args.cmd == "combo":
        return _run_combo_command(args)
    if args.cmd == "selfcheck":
        from .selfcheck import run_random_combo_trials, run_regressions

        db_path = Path(args.db)
        payload: dict[str, object] = {"db": str(db_path)}
        ok = True

        if args.run_regressions:
            cases_path = Path(args.regressions)
            reg_results, reg_summary = run_regressions(
                db_path=db_path,
                cases_path=cases_path,
                fail_fast=bool(args.fail_fast),
            )
            payload["regressions"] = {
                "summary": reg_summary,
                "results": [{"name": r.name, "ok": r.ok, "elapsed_s": r.elapsed_s, "details": r.details} for r in reg_results],
            }
            ok = ok and (int(reg_summary.get("fails") or 0) == 0)

            if not args.as_json:
                print(f"DB: {db_path}")
                print(f"Regressions ({reg_summary['passes']}/{reg_summary['cases']} passed):")
                for r in reg_results:
                    status = "PASS" if r.ok else "FAIL"
                    print(f"  {status} {r.name} ({r.elapsed_s:.2f}s)")
                    if (not r.ok) and r.details.get("reasons"):
                        for reason in r.details["reasons"]:
                            print(f"    - {reason}")

        if int(args.random_trials) > 0 or int(getattr(args, "pointwise_trials", 0)) > 0 or int(getattr(args, "convolution_trials", 0)) > 0:
            trials, trial_summary = run_random_combo_trials(
                db_path=db_path,
                trials=int(args.random_trials),
                pointwise_trials=int(getattr(args, "pointwise_trials", 0)),
                convolution_trials=int(getattr(args, "convolution_trials", 0)),
                seed=int(args.seed),
                qlen=int(args.qlen),
                min_length=int(args.min_length),
                scan_stride=int(args.scan_stride),
                pair_max_time_s=float(args.pair_max_time),
                pointwise_max_time_s=float(getattr(args, "pointwise_max_time", 0.75)),
                convolution_max_time_s=float(getattr(args, "convolution_max_time", 0.75)),
                pairs_only=bool(args.pairs_only),
                triples_only=bool(args.triples_only),
            )
            payload["random_trials"] = {
                "summary": trial_summary,
                "results": [
                    {"kind": t.kind, "ok": t.ok, "elapsed_s": t.elapsed_s, "expression": t.expression, "details": t.details}
                    for t in trials
                ],
            }
            ok = ok and (int(trial_summary.get("fails") or 0) == 0)

            if not args.as_json:
                print(f"\nRandom trials ({trial_summary['passes']}/{trial_summary['trials']} passed):")
                for t in trials:
                    status = "OK" if t.ok else "FAIL"
                    print(f"  {status} [{t.kind}] {t.expression} ({t.elapsed_s:.2f}s)")

        if args.as_json:
            print(json.dumps(payload, indent=2))

        return 0 if ok else 2

    if args.cmd == "analyze":
        from .analyze_job import stop_requests

        try:
            with stop_requests() as stop_requested:
                return _run_analyze_command(args, stop_requested)
        except (ValueError, FileNotFoundError) as exc:
            print(f"analyze: {exc}", file=sys.stderr)
            return 2
    return 1


def _parse_int_list(text: str) -> list[int]:
    parts = [p.strip() for p in text.split(",")]
    out = []
    for p in parts:
        if p == "":
            continue
        try:
            out.append(int(p))
        except ValueError:
            continue
    return out


@dataclass
class _FieldQuery:
    ids: list[str] = field(default_factory=list)
    name_substrings: list[str] = field(default_factory=list)
    formula_substrings: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    sign_pattern: str | None = None
    monotonic: str | None = None
    has_formula: bool | None = None
    contains_terms: list[int] = field(default_factory=list)
    excludes_terms: list[int] = field(default_factory=list)
    term_equals: list[tuple[int, int]] = field(default_factory=list)  # (0-based index, value)


def _parse_int_csv_strict(text: str) -> tuple[list[int] | None, str | None]:
    parts = [p.strip() for p in text.split(",") if p.strip()]
    if not parts:
        return [], None
    out: list[int] = []
    for p in parts:
        try:
            out.append(int(p))
        except ValueError:
            return None, f"Invalid integer list '{text}'."
    return out, None


def _parse_bool_strict(text: str) -> bool | None:
    t = text.strip().lower()
    if t in {"1", "true", "yes", "y", "on"}:
        return True
    if t in {"0", "false", "no", "n", "off"}:
        return False
    return None


def _normalize_keyword_tag(text: str) -> str | None:
    kw = text.strip().lower()
    if not kw:
        return None
    if not all(ch.isalnum() or ch == "_" for ch in kw):
        return None
    return kw


def _normalize_sign_pattern(text: str) -> str | None:
    t = text.strip().lower()
    aliases = {
        "nonnegative": "nonneg",
        "nonneg": "nonneg",
        "nonpositive": "nonpos",
        "nonpos": "nonpos",
        "alternating": "alternating",
        "mixed": "mixed",
        "empty": "empty",
    }
    return aliases.get(t)


def _normalize_monotonic(text: str) -> str | None:
    t = text.strip().lower()
    aliases = {
        "nondecreasing": "nondecreasing",
        "increasing": "nondecreasing",
        "inc": "nondecreasing",
        "nonincreasing": "nonincreasing",
        "decreasing": "nonincreasing",
        "dec": "nonincreasing",
        "either": "either",
        "monotonic": "either",
    }
    return aliases.get(t)


def _parse_field_query(text: str) -> tuple[_FieldQuery | None, str | None]:
    """
    Parse fielded `oeis match` queries like:
      keyword:more
      name:fibonacci keyword:nonn sign:nonneg
      id:A000045 term@3:2 contains:1,2 excludes:0

    Returns:
    - (None, None): not a fielded query (fall back to numeric sequence parse).
    - (_FieldQuery, None): valid fielded query.
    - (None, error): malformed fielded query.
    """
    if ":" not in text:
        return None, None
    try:
        tokens = shlex.split(text)
    except ValueError as exc:
        return None, f"Invalid field query: {exc}"
    if not tokens:
        return None, None

    supported_fields = {
        "id",
        "name",
        "formula",
        "keyword",
        "sign",
        "monotonic",
        "hasformula",
        "has-formula",
        "contains",
        "excludes",
    }

    def _is_field_token(tok: str) -> bool:
        if ":" not in tok:
            return False
        key = tok.split(":", 1)[0].strip().lower()
        return key.startswith("term@") or (key in supported_fields)

    if not any(_is_field_token(tok) for tok in tokens):
        return None, None

    normalized_tokens: list[str] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if ":" in tok:
            k, v = tok.split(":", 1)
            if v == "" and i + 1 < len(tokens) and ":" not in tokens[i + 1]:
                normalized_tokens.append(f"{k}:{tokens[i + 1]}")
                i += 2
                continue
        normalized_tokens.append(tok)
        i += 1

    q = _FieldQuery()
    for tok in normalized_tokens:
        if ":" not in tok:
            return None, f"Invalid field query token '{tok}' (expected field:value)."
        key_raw, value_raw = tok.split(":", 1)
        key = key_raw.strip().lower()
        value = value_raw.strip()
        if not value:
            if key == "keyword":
                return None, "Invalid keyword query: use keyword:<tag> (example: keyword:more)"
            return None, f"Invalid field query token '{tok}' (empty value)."

        if key == "id":
            ids = _parse_oeis_ids(value)
            if not ids:
                return None, f"Invalid id filter '{tok}' (expected A123456 style ids)."
            q.ids.extend(ids)
            continue
        if key == "name":
            q.name_substrings.append(value.lower())
            continue
        if key == "formula":
            q.formula_substrings.append(value.lower())
            continue
        if key == "keyword":
            tags = [t.strip() for t in value.split(",") if t.strip()]
            if not tags:
                return None, "Invalid keyword query: use keyword:<tag> (example: keyword:more)"
            for tag in tags:
                norm = _normalize_keyword_tag(tag)
                if norm is None:
                    return None, f"Invalid keyword query: bad tag '{tag}'. Use letters/digits/_ only."
                q.keywords.append(norm)
            continue
        if key == "sign":
            norm = _normalize_sign_pattern(value)
            if norm is None:
                return None, f"Invalid sign filter '{tok}' (use nonneg|nonpos|alternating|mixed|empty)."
            q.sign_pattern = norm
            continue
        if key == "monotonic":
            norm = _normalize_monotonic(value)
            if norm is None:
                return None, f"Invalid monotonic filter '{tok}' (use nondecreasing|nonincreasing|either)."
            q.monotonic = norm
            continue
        if key in {"hasformula", "has-formula"}:
            b = _parse_bool_strict(value)
            if b is None:
                return None, f"Invalid has-formula filter '{tok}' (use true|false)."
            q.has_formula = b
            continue
        if key == "contains":
            vals, err = _parse_int_csv_strict(value)
            if err is not None:
                return None, f"{err} (from '{tok}')"
            q.contains_terms.extend(vals or [])
            continue
        if key == "excludes":
            vals, err = _parse_int_csv_strict(value)
            if err is not None:
                return None, f"{err} (from '{tok}')"
            q.excludes_terms.extend(vals or [])
            continue
        if key.startswith("term@"):
            idx_text = key[5:]
            if not idx_text.isdigit():
                return None, f"Invalid term@index filter '{tok}' (index must be a nonnegative integer)."
            try:
                term_val = int(value)
            except ValueError:
                return None, f"Invalid term@index filter '{tok}' (value must be an integer)."
            q.term_equals.append((int(idx_text), term_val))
            continue
        return None, f"Unsupported field '{key_raw}' in token '{tok}'."

    if (
        not q.ids
        and not q.name_substrings
        and not q.formula_substrings
        and not q.keywords
        and q.sign_pattern is None
        and q.monotonic is None
        and q.has_formula is None
        and not q.contains_terms
        and not q.excludes_terms
        and not q.term_equals
    ):
        return None, "Empty field query."
    return q, None


def _field_query_to_dict(q: _FieldQuery) -> dict:
    return {
        "ids": q.ids,
        "name_substrings": q.name_substrings,
        "formula_substrings": q.formula_substrings,
        "keywords": q.keywords,
        "sign_pattern": q.sign_pattern,
        "monotonic": q.monotonic,
        "has_formula": q.has_formula,
        "contains_terms": q.contains_terms,
        "excludes_terms": q.excludes_terms,
        "term_equals": [{"index0": i, "value": v} for i, v in q.term_equals],
    }


def _field_query_is_keyword_only(q: _FieldQuery) -> bool:
    return bool(q.keywords) and (
        not q.ids
        and not q.name_substrings
        and not q.formula_substrings
        and q.sign_pattern is None
        and q.monotonic is None
        and q.has_formula is None
        and not q.contains_terms
        and not q.excludes_terms
        and not q.term_equals
    )


def _sign_pattern_for_terms(terms: list[int]) -> str:
    if not terms:
        return "empty"
    all_nonneg = all(v >= 0 for v in terms)
    all_nonpos = all(v <= 0 for v in terms)
    if all_nonneg:
        return "nonneg"
    if all_nonpos:
        return "nonpos"
    alt = all(terms[i] == 0 or terms[i + 1] == 0 or (terms[i] > 0) != (terms[i + 1] > 0) for i in range(len(terms) - 1))
    if alt:
        return "alternating"
    return "mixed"


def _match_field_query(rec: SequenceRecord, q: _FieldQuery) -> bool:
    if q.ids and rec.id not in q.ids:
        return False

    nm = (rec.name or "").lower()
    for frag in q.name_substrings:
        if frag not in nm:
            return False

    fm = (rec.formula or "").lower()
    for frag in q.formula_substrings:
        if frag not in fm:
            return False

    rec_kw = {k.lower() for k in (rec.keywords or [])}
    for tag in q.keywords:
        if tag not in rec_kw:
            return False

    has_formula = bool(rec.formula or rec.has_formula)
    if q.has_formula is not None and has_formula != q.has_formula:
        return False

    if q.sign_pattern is not None and _sign_pattern_for_terms(rec.terms) != q.sign_pattern:
        return False

    if q.monotonic is not None:
        nondecr = all(rec.terms[i] <= rec.terms[i + 1] for i in range(len(rec.terms) - 1))
        nonincr = all(rec.terms[i] >= rec.terms[i + 1] for i in range(len(rec.terms) - 1))
        if q.monotonic == "nondecreasing" and not nondecr:
            return False
        if q.monotonic == "nonincreasing" and not nonincr:
            return False
        if q.monotonic == "either" and not (nondecr or nonincr):
            return False

    terms_set = set(rec.terms)
    for v in q.contains_terms:
        if v not in terms_set:
            return False
    for v in q.excludes_terms:
        if v in terms_set:
            return False
    for idx0, v in q.term_equals:
        if idx0 < 0 or idx0 >= len(rec.terms) or rec.terms[idx0] != v:
            return False

    return True


def _parse_decimate(text: str) -> list[tuple[int, int]]:
    if not text:
        return []
    out: list[tuple[int, int]] = []
    parts = [p.strip() for p in text.split(",") if p.strip()]
    for p in parts:
        if ":" in p:
            c_str, d_str = p.split(":", 1)
            try:
                c = int(c_str)
                d = int(d_str)
                out.append((c, d))
            except ValueError:
                continue
        else:
            try:
                c = int(p)
                out.append((c, 0))
            except ValueError:
                continue
    return out


def _parse_transform_names(text: str) -> list[str]:
    return [p.strip() for p in text.split(",") if p.strip()]


def _parse_pointwise_ops(text: str) -> list[str]:
    allowed = {"mul", "gcd", "lcm"}
    return [p for p in (t.strip().lower() for t in text.split(",")) if p in allowed]


def _parse_conv_ops(text: str) -> list[str]:
    allowed = {"cauchy", "dirichlet"}
    return [p for p in (t.strip().lower() for t in text.split(",")) if p in allowed]


def _parse_extra_transforms(text: str) -> dict:
    names = {s.strip().lower() for s in text.split(",") if s.strip()}
    movsum_windows: list[int] = []
    mod_values: list[int] = []
    digit_bases: list[int] = []
    vp_values: list[int] = []
    index_power_values: list[int] = []
    for n in names:
        if n.startswith("movsum") and n[6:].isdigit():
            movsum_windows.append(int(n[6:]))
        if n.startswith("mod") and n[3:].lstrip("+-").isdigit():
            try:
                mod_values.append(int(n[3:]))
            except ValueError:
                pass
        if n.startswith("digitsum") and n[8:].isdigit():
            try:
                digit_bases.append(int(n[8:]))
            except ValueError:
                pass
        if n in ("log2", "log10", "loge"):
            pass
        if n.startswith("exp") and n[3:].lstrip("+-").isdigit():
            pass
        if n.startswith("vp") and n[2:].isdigit():
            try:
                p = int(n[2:])
                if p > 1:
                    vp_values.append(p)
            except ValueError:
                pass
        if n.startswith("indexpowk") and n[9:].isdigit():
            try:
                k = int(n[9:])
                if k >= 2:
                    index_power_values.append(k)
            except ValueError:
                pass
    return {
        "diff2": "diff2" in names,
        "cumprod": "cumprod" in names,
        "popcount": "popcount" in names,
        "digitsum": "digitsum" in names or any(n.startswith("digitsum") for n in names),
        "alt_sign": "altsign" in names or "alt_sign" in names,
        "reverse": "reverse" in names,
        "evenodd": "evenodd" in names,
        "movsum2": "movsum2" in names,
        "binomial": "binomial" in names,
        "inv_binomial": "invbinomial" in names or "inv_binomial" in names,
        "euler": "euler" in names,
        "euler_ogf": "eulerogf" in names or "euler_ogf" in names,
        "inv_euler_ogf": "inveulerogf" in names or "inv_euler_ogf" in names,
        "stirling1": "stirling1" in names,
        "stirling2": "stirling2" in names,
        "inv_stirling1": "invstirling1" in names or "inv_stirling1" in names,
        "inv_stirling2": "invstirling2" in names or "inv_stirling2" in names,
        "ogf_inverse": "ogfinv" in names or "ogf_inverse" in names or "ogf_inv" in names,
        "series_reversion": "seriesrev" in names or "seriesreversion" in names or "series_reversion" in names,
        "mobius": "mobius" in names,
        "rle_dec": "rledec" in names or "rle_dec" in names,
        "movsum_windows": tuple(sorted(set(movsum_windows))),
        "mod_values": tuple(sorted(set(mod_values))),
        "digit_bases": tuple(sorted(set(digit_bases))),
        "vp_values": tuple(sorted(set(vp_values))),
        "xor_index": "xorindex" in names,
        "rle": "rle" in names,
        "concat": "concat" in names,
        "log_bases": tuple(
            sorted(
                {
                    2.0 if n == "log2" else 10.0 if n == "log10" else math.e
                    for n in names
                    if n in ("log2", "log10", "loge")
                }
            )
        ),
        "exp_bases": tuple(
            sorted(
                {
                    float(n[3:])
                    for n in names
                    if n.startswith("exp") and n[3:].lstrip("+-").isdigit()
                }
            )
        ),
        "omega": "omega" in names,
        "bigomega": "bigomega" in names,
        "tau": "tau" in names,
        "sigma": "sigma" in names,
        "phi": "phi" in names,
        "v2": "v2" in names,
        "lpf": "lpf" in names,
        "gpf": "gpf" in names,
        "rad": "rad" in names,
        "squarefree": "squarefree" in names,
        "liouville": "liouville" in names,
        "ratio_int": "ratioint" in names or "ratio_int" in names,
        "index_square": "indexsquare" in names,
        "prime_index": "primeindex" in names,
        "index_pow2": "indexpow2" in names,
        "index_factorial": "indexfactorial" in names,
        "index_triangular": "indextriangular" in names or "indextri" in names,
        "index_fibonacci": "indexfibonacci" in names or "indexfib" in names,
        "index_power_values": tuple(sorted(set(index_power_values))),
    }


def main(argv=None):
    try:
        return _main(argv)
    except BrokenPipeError:
        # Common when piping to tools like `head`; avoid noisy tracebacks.
        try:
            sys.stdout.close()
        except Exception:
            pass
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
