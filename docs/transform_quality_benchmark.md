# Transform search: paired blind benchmark

The revised workbench kept every previously recovered planted route and moved
all independently identified generic matches out of the first five prominent
slots in this benchmark. More routes are found and retained underneath.

| Measurement | Seeded: before → after | Full catalog: before → after |
| --- | ---: | ---: |
| Planted paths found before grouping | 94/192 → 192/192 | 3/6 → 6/6 |
| Planted paths retained, including alternatives | 94/192 → 192/192 | 2/6 → 4/6 |
| Planted paths among first five prominent cards | 94/192 → 167/192 | 2/6 → 2/6 |
| At least one useful result in the prominent top five | 96/192 → 192/192 | 5/6 → 5/6 |
| Median first useful rank, when found | 1 → 1 | 2 → 2 |
| Generic slots across the prominent control top fives | 57 → 0 | 7 → 0 |
| Generic slots before collapsing the control top fives | 57 → 608 | 7 → 14 |
| Median runtime per query | 4.72 ms → 5.21 ms | 160 ms → 239 ms |

In all 32 seeded same-target cases, the useful difference path remained
primary and the generic alternative was retained. On the full catalog, the
named Euler and parity paths were found but fell outside the 40-group return
cap; both inputs had other successful numeric predictors. The run-length
path was retained and ranked sixth. Corrupt-tail controls still yielded false
numeric predictions on 32/32 seeded cases and the one catalog case.

### Setup

The same harness runs against baseline `160da26` and the revised implementation.
Each matcher sees the same input prefix, 14-operation vocabulary, depth 2,
minimum match length 8, result limit 40 and 2 s transform deadline. Only the
harness sees the withheld tail and planted identity.

- **Seeded:** 320 queries, seed 20261202, on one generated 269-row index. There
  are 32 trials each for Euler, popcount parity, structured RLE, quadratic
  differences, repeated integer ratios, and useful/generic routes to the same
  target. The 128 controls consist of increasing, signed, shuffled, and
  corrupted-tail inputs. The transform search visits the full bounded lattice
  (at most 210 chain positions); a 2 s watchdog catches stalls.
- **Catalog:** ten representative cases on the same local 401,133-entry
  snapshot, with the same transform profile plus the real Analyze pipeline,
  exact and bounded linear-combination search, and its mixed reranker.
  B-files and continuation recommendations are off so these measurements
  isolate discovery/ranking rather than file availability or I/O.

### What the counts mean

**Raw** means observed at the pre-grouping scoring boundary, not every possible
mathematical hit. **Retained** means the registered route is a returned primary
or a visible alternative. **Ranked** means the returned shortlist; **prominent**
models the workbench's separate collapsed group by removing production-labeled
generic cards before slicing the shortlist. The transform-only seeded mode uses
the same reranker without other families.

The benchmark does **not** derive generic ground truth from the matcher's label.
It independently replays each returned transform. A singleton-RLE intermediate
is an exact collapse witness: all inputs to that step with no equal neighbors
give the same vector of ones, regardless of subsequent steps. For other paths,
a result is counted only if the exact checked coefficients also occur on all
16 seeded probes in the same length, sign-support, and strict-monotonicity
class; non-monotone probes also preserve whether adjacent repeats are permitted.
The panel is an empirical check, not a proof of equivalence or an unbiased
estimate for arbitrary real queries. Failure to label a path does not show it
is useful.

A useful result is either the full registered path against its named catalog
target, independently checked on the visible prefix and frozen held-out terms,
or a non-generic inverse reconstruction that predicts every held-out input value.
Lossy planted routes such as parity and RLE can pass the first check, not the
second. Exact registered-path rank deliberately excludes unregistered equivalent
wrappers; rank medians are conditional on finding a useful result. A corrupted
tail can still make a strong-looking prefix match; it does not count as a
recovery. Runtime is measured before scoring the benchmark's answers, with the
same one-time index histogram warm-up in both processes.

### Reproduce

From the repository root, with the project Python and local OEIS database:

```bash
base=$(mktemp -d)
git worktree add --detach "$base" 160da26
for scope in seeded catalog; do
  PYTHONPATH="$base/src" .venv/bin/python scripts/bench_blind.py \
    --transform-quality "$scope" --json "/tmp/$scope-before.json"
  PYTHONPATH=src .venv/bin/python scripts/bench_blind.py \
    --transform-quality "$scope" --json "/tmp/$scope-after.json"
done
git worktree remove "$base"
```

Use `--case catalog-same-target` (or any recorded case name) to replay one row.
Raw captures: [seeded baseline](../runs/transform-quality/seeded-before.json.gz),
[seeded revised](../runs/transform-quality/seeded-after.json.gz),
[catalog baseline](../runs/transform-quality/catalog-before.json.gz),
[catalog revised](../runs/transform-quality/catalog-after.json.gz).
