# Benchmarks (July 13, 2026)

Revision: `0cc05af` on `codex/v1-consolidation`. Snapshot: 397,352 sequences; `oeisdata` commit `7e846541fdca87dc2be0b6324ea96e3057310a24` (2026-07-13).

Environment: WSL2 Linux 6.6.114.1, Python 3.12.3, Intel Core i7-12700 (20 logical CPUs), local SSD. Query numbers below are warm-cache medians unless noted. They are guardrails, not cross-machine SLAs.

## Build

```bash
python scripts/bench_build.py \
  --stripped data/raw/stripped.gz \
  --names data/raw/names.gz \
  --keywords data/raw/keywords.txt \
  --db /tmp/oeis_bench_v1.db
```

Result: 20.6 s inside the harness, 397,352 rows, 331.4 MiB. Building indexes after the bulk insert reduced the same build from 31.3 s to 20.6 s (34%). The optimized working DB is 340 MiB because it acquired the new shifted-prefix indexes incrementally.

## End-to-end API envelope

Command: `python scripts/bench.py --repeats 5 --strict`. The maintained, deliberately loose failure thresholds live in `docs/perf_envelopes.json`.

| case | median ms | observed range ms | strict envelope ms |
| --- | ---: | ---: | ---: |
| Exact Fibonacci | 1.34 | 1.20-1.44 | 25 |
| Short transform search | 24.43 | 23.68-25.14 | 250 |
| Subsequence | 0.41 | 0.37-0.47 | 25 |
| Deep transform search | 25.46 | 24.86-27.48 | 250 |
| Small pair combination | 9.26 | 9.17-9.56 | 500 |
| Mod-class decomposition | 6.29 | 6.05-7.07 | 250 |

Strict mode exits nonzero only when a median crosses its envelope. This keeps normal machine noise from breaking the gate while still catching an order-of-magnitude regression.

## CLI process envelope (`hyperfine`)

Command: `OEIS_BENCH_RUNS=5 scripts/bench_hyperfine.sh /tmp/oeis-hyperfine.json`.

| command | mean ms | range ms |
| --- | ---: | ---: |
| `oeis match` Fibonacci | 81.0 | 78.7-84.2 |
| `oeis analyze --fast` pronic | 108.0 | 104.1-114.9 |
| `oeis analyze --deep --time-cap 10` pronic | 232.9 | 224.2-247.8 |

Set `OEIS_BENCH_CPU=0` to pin commands with `taskset`, and `OEIS_BENCH_RUNS=N` to change the repeat count.

## Kernel sweeps

Command: `python scripts/bench_sweep.py --repeats 5`.

| transform family | depth | transforms | ms | hits |
| --- | ---: | ---: | ---: | ---: |
| affine+shift only | 1 | 7 | 1.4 | 20 |
| basic (+diff,+psum,+abs,+gcd) | 1 | 11 | 2.6 | 20 |
| basic + digits/mod/popcount | 1 | 14 | 2.9 | 20 |
| affine+shift only | 2 | 7 | 1.2 | 20 |
| basic (+diff,+psum,+abs,+gcd) | 2 | 11 | 2.5 | 20 |
| basic + digits/mod/popcount | 2 | 14 | 3.0 | 20 |

Synthetic pair-combination scaling:

| candidates | max shift | alignments | ms |
| ---: | ---: | ---: | ---: |
| 20 | 0 | 190 | 0.3 |
| 20 | 3 | 3,040 | 2.9 |
| 40 | 0 | 780 | 1.0 |
| 40 | 3 | 12,480 | 12.1 |
| 80 | 0 | 3,160 | 3.9 |
| 80 | 3 | 50,560 | 50.4 |

## Profile-driven changes

- Short transformed queries previously fell back to parsing thousands of full records. Reusing the SQLite exact matcher reduced the representative warm case from about 188 ms to 24 ms while restoring deterministic ID ordering.
- Mod-class search previously materialized a DB-wide shifted-prefix map before looking up a few keys. Indexed SQLite lookups reduced the representative profile from its 3 s cap to about 12 ms cold-profiled / 6 ms warm.
- Cold SymPy discovery was accidentally invoking a broken Sage editable finder (roughly 9 s and 421 MiB). Suppressing that unrelated finder during discovery reduced the provider import/probe path to hundreds of milliseconds and restored global-budget behavior.
- Singleton prefix locations no longer allocate a list per key, trimming the exhaustive in-memory index, though DB-wide expanded search remains the principal memory-heavy path.

## Parallel/native acceleration decision

A same-process probe over representative deep transform and combination branches measured 37.8 ms sequential versus 42.5 ms with two threads (0.89x). A fresh two-process fork measured 38.5 ms versus 33.8 ms (1.14x), below the 20% material-win threshold and with extra memory/callback/checkpoint complexity. No parallel, NumPy/Numba, or Rust path is enabled for v1.0; the measured bottlenecks were SQLite access patterns, not a stable numeric kernel.

## Known worst cases

- `max` can build a full shifted-prefix map for expanded pair/pointwise/triple fallbacks. This is bounded by time/check caps but can use several hundred MiB on the full snapshot.
- `--combo-unfiltered` with short queries widens candidate ranking sharply.
- `--time-cap` governs analysis work. Python startup, JSON emission, and process teardown are outside that internal budget; exhaustive in-memory indexes can make teardown visibly slower.
- Wall-time cutoffs can stop at slightly different loop boundaries across machines. Fixed check/candidate caps are the reproducibility boundary.

## Blind prefix-to-tail recovery (November 2026)

```bash
.venv/bin/python scripts/bench_blind.py --json /tmp/oeis-blind.json
```

The harness constructs 15 fixed hidden identities from the local catalog, plus five controls (two unrelated, a permutation, and the same affine identity corrupted once inside the visible prefix and once just beyond it). It gives the public analyzer only the first 12–16 terms and checks its returned explanations against **all four** unseen consecutive terms. No answer IDs, component hints, or withheld values are sent to analysis. The fixed API search profile caps each query at 12 seconds; it is not the CLI's `--deep` preset.

The analyzer ranks derived explanations, exact hits, affine hits, and formulas separately. The harness checks up to five entries **within each channel**, not an invented global top five. Recovery requires the correct family and generating source for transforms, exact source/offset/coefficients for affine and combinations, and all four predictions correct. A different formula or a preexisting exact OEIS entry can forecast the full tail without recovering its generating identity. Time to first useful explanation is the arrival time of the earliest emitted result that passes the same external tail check; scoring is done after the timed call. For ranked transforms, the harness independently inverts the supported prefix-stable operators against the catalog; it does not treat agreement in transformed space alone as a prediction.

### November 18 run

Per-case inputs, withheld terms and machine-readable outcomes: [before](../runs/blind-20261118/before.json) and [after](../runs/blind-20261118/after.json).

Both runs used the same full index: 401,133 sequences from the November 8 snapshot (`oeisdata` `e62b819dcc59845376a2aa4a858040aab4da5066`), with 6,468,114 affine signatures available to the new analyzer. Python 3.12.3 under WSL2 on an Intel i7-12700, one pass per revision.

| Metric | Before (`7f9a970`) | Research features |
| --- | ---: | ---: |
| Generating identity recovered in a channel's top five | 1/15 | 4/15 |
| All four withheld terms predicted by a channel's top five | 10/15 | 11/15 |
| All four predicted by a channel's first result | 9/15 | 10/15 |
| All four predicted by the derived ranking alone, top five | 8/15 | 8/15 |
| Median time to first useful explanation, same 10 successful cases | 1.993 s | 5.03 ms |
| Median time for the complete search, all 20 cases | 9.87 s | 9.09 s |
| Controls with an evaluable but wrong tail | 0/5 | 1/5 |

The new success was `37*F(n)+11`: the affine channel identified the exact generator at rank 1 and an independent recurrence forecast the same tail. Most of the latency gain came from early formula and affine hits rather than faster completion of the search. The shifted pair, triple, convolution, and affine window starting 11 terms into its source (outside the indexed 0–5 window) still had no correct four-term forecast. In the rational affine case, an alternate source forecast correctly; the exact A000984 generator was sixth, behind five unshifted aliases. The two unrelated controls, shuffled query, and visible corruption yielded no evaluable wrong tails. The one wrong control had exactly the same visible prefix as the Fibonacci affine case: only its first hidden term had been changed.

The native next-term feature returned at least one correct four-term continuation in 9/15 positives. It proposed one split inside the withheld window (scaled partial sums of primes, index 13), and one of the predicted values was correct. The cohort is a small fixed test set, not an estimate of corpus-wide recovery or false-positive rates.

In the table, `n` is the zero-based position in the stored term list.

| Hidden generator | Before | After | First useful after |
| --- | --- | --- | ---: |
| Partial sums of A000041 | forecast only | forecast only | 7.1 ms |
| Differences of A001006 | forecast only | forecast only | 504.8 ms |
| Alternating signs on A000110 | forecast only | forecast only | 503.8 ms |
| Binomial transform of A000129 | forecast only | forecast only | 2.0 ms |
| 3 × partial sums of A000040 | forecast only | forecast only | 2.9 ms |
| 37 × A000045(n) + 11 | — | recovered | 1.7 ms |
| 3/2 × A000984(n+1) − 7 | forecast only | forecast only | 2.5 ms |
| 11 − 23 × A000010(n+11) | — | — | — |
| 2 × A000045(n) − A000129(n) | forecast only | recovered | 2.8 ms |
| A000108(n+1) + 2 × A001006(n+2) | — | — | — |
| 2 × A000010(n) + A000005(n) − A000203(n) | — | — | — |
| Product of A000120 and A000010 | recovered | recovered | 4.60 s |
| Cauchy convolution of A000108 and A001006 | — | — | — |
| Interleaved A000040 and A000041 | forecast only | forecast only | 2.51 s |
| 2 × A000290(n) + A000217(n) | forecast only | recovered | 0.3 ms |

Use `--case NAME` to replay an individual case. To compare an older revision on the same DB and queries, extract its `src` tree and set `PYTHONPATH` to that tree when invoking this script.

### December 1: indexed Cauchy retry

On the same 401,133-record snapshot, the original bucket-only search missed
`Cauchy(A000108, A001006)`. With indexed deconvolution, the analyzer returned
the generating pair at derived rank 1 and independently predicted all four
withheld terms. The 60-record candidate bucket contained A000108 but not A001006.
The index search also found two partners agreeing on all visible terms but not
on the withheld tail.

| Same machine and fixed profile | [Bucket only](../runs/neon-audit/cauchy-bucket-only.json) | [With index](../runs/neon-audit/cauchy-indexed.json) |
| --- | ---: | ---: |
| Generating identity rank | — | 1 |
| Time to first correct prediction | — | 4.68 s |
| End-to-end wall time (one run each) | 9.24 s | 9.32 s |
| Convolution stage (10-run median, prebuilt candidate bucket) | 7.9 ms | 50.2 ms |

Replay with `python scripts/bench_blind.py --case cauchy-catalan-motzkin`.
The comparison bypassed indexed deconvolution for the baseline on the same code
and profile. The new search is for coverage, not a speedup: it looks up partners
across the full index, but needs an unshifted anchor with a nonzero first term
in the candidate bucket or a bounded catalog shortlist.

## Catalog snapshot and search (December 1)

Rebuilt the 401,133-sequence November 8 snapshot in a temporary directory;
the live DB was not modified. Both paths returned the same match totals.
Five-query medians, comparing the original search to the rebuilt catalog:

| Query | Matches | Before | After |
| --- | ---: | ---: | ---: |
| `A000045` | 1 | 0.52 ms | 0.42 ms |
| `comment:polyomino` | 585 | 583 ms | 11.0 ms |
| `prefix:0,1,1,2,3` | 408 | 581 ms | 4.20 ms |
| `*` | 401,133 | 270 ms | 2.35 ms |

The rebuild took 7m43s and peaked at 150 MiB RSS. The resulting snapshot was
1.82 GiB without the optional affine index; the accent-folded trigram index
accounted for 942 MiB and profiles/rank indexes for 345 MiB. The trigram index
preserves literal substrings and punctuation rather than changing search to
whole-word matching. [Raw timings and query plans](../runs/neon-audit/catalog.log);
[replay script](../runs/neon-audit/catalog.py).

### Neon audit: full blind replay

Replayed the [20-case blind run](../runs/neon-audit/blind-final.json)
on the same 401,133 catalog records with the wider affine signatures.
The benchmark explicitly pins its original stage settings now that Python
named presets apply CLI defaults.

| Metric | November baseline | Audit replay |
| --- | ---: | ---: |
| Named generator in a channel's top five, with all four withheld terms correct | 4/15 | 7/15 |
| Any channel's top five predict all four terms | 11/15 | 13/15 |
| Any channel's first result predicts all four terms | 10/15 | 12/15 |
| Controls with a wrong forecast | 1/5 | 1/5 |

The shifted Catalan/Motzkin sum and the totient/divisor/sigma triple still had
no correct forecast. The wrong forecast was again the hidden corruption that
shared its entire visible prefix with the Fibonacci affine case.

The [ranking ablation](../runs/neon-audit/rank-ablation-9511357.jsonl) on the
pre-audit candidate pools found no top-five gain from dropping quotas,
diversity or the transformed-coverage multiplier. Replay its
[driver](../runs/neon-audit/rank-ablation.py) with `PYTHONPATH=.` from a
checkout of `9511357` against the original snapshot.
