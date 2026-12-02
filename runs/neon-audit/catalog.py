"""Replay the offline 401k catalog build/search comparison without writing the live DB.

Run from the repo root: PYTHONPATH=src /usr/bin/time -v python runs/neon-audit/catalog.py
To reuse a previously built snapshot: add --built /tmp/path/catalog.db
"""
import argparse
import subprocess
import tempfile
import types
from contextlib import closing
from pathlib import Path
from statistics import median
from time import monotonic

import oeis_matcher.build_index as build
from oeis_matcher import search

BASELINE = "95113573727c021ed637140aff0b76660dfeec0f"
RAW = Path("data/raw")
QUERIES = ("A000045", "comment:polyomino", "prefix:0,1,1,2,3", "*")


def time_stage(module, name):
    original = getattr(module, name)

    def timed(*args, **kwargs):
        t = monotonic()
        result = original(*args, **kwargs)
        print(f"{name}: {monotonic()-t:.3f}s", flush=True)
        return result

    setattr(module, name, timed)


def compare(live, rebuilt):
    baseline = types.ModuleType("oeis_matcher.baseline_catalog")
    baseline.__package__ = "oeis_matcher"
    source = subprocess.check_output(
        ["git", "show", f"{BASELINE}:src/oeis_matcher/search.py"], text=True,
    )
    exec(compile(source, "<baseline search.py>", "exec"), baseline.__dict__)  # noqa: S102 (fixed trusted Git revision)
    print(f"baseline commit {BASELINE}")
    print(f"mirror commit {subprocess.check_output(['git', '-C', str(RAW/'oeisdata'), 'rev-parse', 'HEAD'], text=True).strip()}")
    with closing(search._connect(rebuilt)) as conn:
        print(f"rebuilt bytes: {rebuilt.stat().st_size}")
        print(f"journal mode: {conn.execute('PRAGMA journal_mode').fetchone()[0]}")
        print(f"sqlite_stat1 rows: {conn.execute('SELECT count(*) FROM sqlite_stat1').fetchone()[0]}")
        for label, expression in (
            ("fts", "name GLOB 'search_text*'"),
            ("profiles", "name GLOB 'search_prof*' OR name GLOB 'search_rank_*'"),
        ):
            print(f"{label} bytes: {conn.execute('SELECT sum(pgsize) FROM dbstat WHERE ' + expression).fetchone()[0]}")
        for query in QUERIES[1:3]:
            source, where, params, _, _ = search._catalog_query(conn, query)
            plan = conn.execute(f"EXPLAIN QUERY PLAN SELECT count(*) FROM {source} WHERE {where}", params)
            print(f"{query!r} plan: {[row[3] for row in plan]}")
    for query in QUERIES:
        totals = []
        for label, function, db in (
            ("baseline", baseline.search_catalog, live), ("rebuilt", search.search_catalog, rebuilt),
        ):
            timings = []
            for _ in range(5):
                t = monotonic()
                result = function(query, db_path=db)
                timings.append((monotonic() - t) * 1000)
            totals.append(result["total"])
            print(f"{label} {query!r} hits={result['total']} ms={[round(v, 3) for v in timings]} median={median(timings):.3f}")
        assert totals[0] == totals[1], (query, totals)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", type=Path, default=Path("data/processed/oeis.db"))
    parser.add_argument("--built", type=Path)
    args = parser.parse_args()
    if args.built:
        compare(args.live, args.built)
        return
    for stage in ("_stage_metadata", "_write_records", "ensure_db_indexes", "build_search_profiles"):
        time_stage(build, stage)
    for stage in ("_affine_counts", "_build_text_index"):
        time_stage(search, stage)
    with tempfile.TemporaryDirectory(prefix="oeis-catalog-bench-") as temporary:
        rebuilt = Path(temporary) / "catalog.db"
        print(build.build_index(RAW / "stripped.gz", RAW / "names.gz", None, rebuilt, oeisdata_root=RAW / "oeisdata"))
        compare(args.live, rebuilt)


if __name__ == "__main__":
    main()
