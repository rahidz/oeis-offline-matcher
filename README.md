# OEIS Offline Matcher

Offline helper inspired by OEIS Superseeker.

It downloads an OEIS snapshot once, builds a local SQLite index, then lets you paste a numeric sequence and search for:
- Exact/prefix/subsequence OEIS matches.
- Transform matches (scale/affine, shifts, diffs/partial sums, digit/mod/arithmetical-function transforms, etc.).
- Combination matches:
  - Linear combinations of 2–3 sequences with small integer (or optional rational) coefficients and shifts.
  - Pointwise operations (mul/gcd/lcm).
  - Cauchy and Dirichlet convolutions (guarded by strict caps).
  - Optional expanded “DB-wide” pair/triple fallback using a prefix index (enabled in `--max`).

After the initial `oeis sync` + `oeis build-index`, analysis runs fully offline from either the CLI or local UI.

## Status
The v1.0 feature pipeline and consolidation gates are implemented end-to-end. The release audit is green; see `TODO.md` and `docs/release_checklist.md`.

## Find OEIS research leads

```bash
oeis opportunities
oeis opportunities 'name:graph' --kind more-tail --scan-limit 1000
oeis opportunities A395349 --kind missing-formula --json
```

The shortlist has four kinds:

- **`missing-formula`**: the local formula field is known to be empty. A rational-ratio or recurrence model fitted on catalog data must also predict 8–64 consecutive b-file terms beyond the entire catalog prefix, at the entry's real offset.
- **`missing-xref`**: an exact difference, partial sum, alternating sign, binomial, or inverse-binomial relationship over at least 16 terms starting at each entry's first stored term. Checks all shared stored terms and any contiguous extension available from aligned local b-files (up to 64 extra per entry). Both cross-reference fields must be available; pairs already mentioned in the available titles, comments, or formulas are skipped.
- **`more-tail`**: a nontrivial model for a `more` entry predicts its unseen final catalog third. Proposed subsequent values are not checked against its b-file in this mode.
- **`quasipolynomial`**: a period-2-or-higher fit passes an untouched catalog tail with at least two terms per residue. The local formula text either is empty or has no recognized markers of an explicit residue form. A recorded expression may already be equivalent.

By default the command checks a batch of up to 2,000 eligible source entries
per kind, starting at the highest A-numbers, and returns up to three leads per
kind. Pass the reported `--before` cursor with the same filter and kind to scan
older entries. Transform partners can come from anywhere in the catalog.
`--oeisdata` points to a local mirror containing `seq/` and `files/`;
the default also checks locally fetched b-files. The Python API
is `oeis_matcher.api.research_opportunities(...)`. JSON includes fitted
parameters, index ranges, holdout counts, and predicted terms. The leads are
finite evidence for investigation, not proofs or claims of novelty.

## Explore by discovery potential or notability

```bash
# Upgrade a catalog built before text indexes and rankings were automatic.
# The local oeisdata mirror adds comments, references and incoming links.
scripts/oeis-start -- oeis search-index

scripts/oeis-start -- oeis search 'polyomino' --rank discovery
scripts/oeis-start -- oeis search 'keyword: more' --rank notability
scripts/oeis-start -- oeis search '1,1,2,3' --rank balanced
scripts/oeis-start -- oeis search 'polyomino -keyword:dead' --json
scripts/oeis-start -- oeis search 'comment:conjecture reference:Stanley'
scripts/oeis-start -- oeis search '"self-avoiding" OR polyomino'
scripts/oeis-start -- oeis search 'terms:1,?,2,3 name:Fibonacci'
scripts/oeis-start -- oeis search '*' --rank notability --limit 20 --offset 20
```

The UI's **Search** tab offers the same queries, three rankings, both scores,
expandable evidence, and pagination. Python callers can use
`oeis_matcher.api.search_catalog(query, db_path=..., rank="balanced")`.

Words/filters are ANDed; uppercase `OR` separates alternatives. Quotes preserve
phrases; `-` excludes a word/filter. Supported fields: `name:`, `formula:`,
`comment:`, `reference:`, `link:`, `related:` (cross-reference text),
`id:A000045,A000108`, `keyword:more`, `minterms:20`, `maxterms:50`,
`has:formula`, `terms:1,1,2,3`, and `prefix:0,1,1`.
Comma-separated keyword tags are all required. Numeric queries match contiguous
**stored catalog terms**, not arbitrary b-file terms; `?` matches exactly one term.
Use `*` to browse everything. A space after a field's colon is allowed; quote
multiword field values. Text matches literal substrings without case or accent
distinctions. No parentheses/Boolean nesting is implemented.

Every result contains discovery, notability, and balanced scores (0–100),
regardless of the selected ordering. The entire matching set is ranked before
pagination, with A-number tie-breaking. Search is read-only and offline; without
precomputed profiles it computes scores on demand, which is slower for broad queries.

**Discovery** rewards description-length savings and exact held-out prediction
from bounded polynomial, quasipolynomial, linear-recurrence, and affine-ratio probes. Models are
fitted and selected using the first two thirds of at most 48 stored terms; at least
three untouched terms must match (for quasipolynomials, at least two per residue). Costs include parameters and seeds. Constant,
linear, and geometric models receive a triviality penalty. Nontrivial structure
points receive a modest crowding discount when other catalog entries have exact
affine-equivalent first 16 terms (rational scale/offset, including sign reversal).
The evidence reports the count and window: prefix agreement does not prove that
the entire sequences are duplicates. Textual hints spanning
mathematical domains contribute at most 20 points; they do **not** establish
independent interpretations. Corpus novelty remains explicitly unknown. This
first model favors discoverable structure, not all kinds of mathematical interest;
no fitted model does not mean no structure exists.

**Notability** combines `core` (45 points), `nice` (10), and capped logarithmic
counts of incoming OEIS references (30), bibliography lines (10), and link lines
(5). Incoming references count distinct source entries in comments, formulas,
and cross-references, excluding self-links. These are local editorial/corpus
proxies for fame—not readership or citation counts. Missing metadata earns no
points but is marked missing in evidence. **Balanced** is the arithmetic mean.
The exact formulas and scoring version live in `interestingness.py`; these scores
are neither probabilities nor percentiles, and have not been calibrated against
null sequences. Use `analyze` for deeper transform/decomposition investigations.

## Quick Start

Use `oeis affine-index` once to enable exact rational scale-and-offset retrieval
in `analyze`, or query it directly with `oeis affine '<terms>'`. See
[Exact affine lookup](docs/affine.md) for an example and coverage limits.

```bash
# One-liner bootstrap helper (creates .venv, installs editable package, opens a venv shell)
scripts/oeis-start

# Or run a command directly inside the prepared env:
scripts/oeis-start -- oeis status

# Launch the local UI at http://127.0.0.1:8766 (opens your browser automatically)
scripts/oeis-start -- oeis ui
# To start the server without opening a browser:
scripts/oeis-start -- oeis ui --no-browser
```

`oeis ui` serves only on loopback and opens the printed URL in your browser. It prefers port 8766, reuses an existing OEIS UI there, or picks a free port if another service occupies it. It provides guided access to sequence and fielded matching, transforms, combinations, full analysis, data health and maintenance, b-file tools, and self-check. The page shows Analyze’s current stage and lets you cancel long-running jobs. Browser maintenance uses trusted configured paths and sources; use the CLI to override them. Browser checkpoint names refer to files under `data/web-checkpoints/`.

Choose **Save investigation** after an Analyze run to keep its full input, options,
results, and catalog and b-file manifest markers. In **Investigations**, add notes,
rule out explanations, or enter more terms to check the saved predictions before
running Analyze again. Missing predictions are inconclusive. Follow-up runs keep
their parent run, so you can revisit either result or branch from an older one.
Investigations live in `data/investigations.sqlite3`, separate from browser history
and the replaceable indexes. The markers identify the data used; they are not copies
of the indexes.

```bash
# Try today's date in several date-shaped sequence forms with exact/prefix/subsequence matching
scripts/oeis-date
# Or pin a specific date / widen the exact-match result cap:
scripts/oeis-date 2026-03-14 --limit 100

# Manual setup path:
python -m venv .venv
. .venv/bin/activate
pip install -e .

# Download raw OEIS exports (cached in data/raw)
oeis sync
# Optional bash alternative:
#   scripts/fetch_oeis_data.sh
#   scripts/fetch_oeis_data.sh --clone-oeisdata

# Build SQLite index in data/processed/oeis.db
oeis build-index

# Optional: fetch canonical b-files for specific sequences
oeis bfetch "A000045,A000217"

# Build/search the resumable full-corpus b-file manifest (exact integer lookup)
oeis bindex --files-root data/raw/oeisdata/files --db data/processed/bfiles.db
oeis bsearch 514229 --db data/processed/bfiles.db
# The first lookup scans canonical raw files and is cached; the compact manifest
# avoids duplicating the 28 GiB canonical corpus into a giant value table.

# Health + freshness report (read-only):
oeis status

# Power-user refresh flow: if stale, refresh data + rebuild index non-interactively
oeis status --refresh-if-stale

# Full refresh: exports, keywords/offsets/formulas, canonical b-files, both indexes
scripts/oeis-refresh

# If you built your DB with an older version, you can add newer performance
# indexes in-place (one-time, safe to re-run):
oeis optimize-db --db data/processed/oeis.db
# If you see a CLI warning like "DB is missing recommended index(es)", run the command above.

# If you want expanded (DB-wide) pointwise multiplication to support
# "start at index k" (e.g. A(n+2)*B(n+5)), older DBs also need shifted prefix
# columns (one-time, safe to re-run):
oeis optimize-db --db data/processed/oeis.db --add-prefix-shifts --max-prefix-shift 5

# Full pipeline (exact + transforms + similarity + combos), exhaustive-ceiling mode
# - Streams results as they are found
# - Includes expanded DB-wide combo fallback
# - Uses a long total runtime budget (adjust with --time-cap)
oeis analyze "5,17,103,1011,10042" --max

# OEIS-style keyword tag lookup (exact tag match):
oeis match "keyword:more"

# Fielded lookup (AND semantics across filters):
oeis match "name:fibonacci keyword:nonn sign:nonneg has-formula:true"

# Positional/value constraints (`term@k:v` uses 0-based index):
oeis match "contains:8 excludes:0 term@0:1"

# Hard cap the entire pipeline runtime (seconds)
oeis analyze "5,17,103,1011,10042" --max --time-cap 600

# Hide one or more already-known sequences from every result family
oeis analyze "0,1,1,2,3,5,8" --deep --exclude-id A000045
oeis combo "1,3,5,7,9,11" --max --exclude-ids A000027,A005408

# Combo-only mode (pairs/triples/pointwise/convolution), exhaustive-ceiling mode
# Note: `--max` enables streaming + expanded fallback + a long total budget (default ~1 hour, user-overridable).
oeis combo "5,17,103,1011,10042" --max

# Hard cap the entire combo pipeline runtime (seconds)
oeis combo "5,17,103,1011,10042" --max --time-cap 600
```

### Reading match evidence

`checked=7/24 exact` means seven supplied values were checked and agreed. The
unchecked tail is not a prediction. In JSON, `evidence.query_terms` excludes
wildcards; `query_start` and `first_disagreement` are zero-based query
positions. Transform matches explicitly count comparisons in the transformed
query, which may be shorter or longer than the input.

Similarity reports correlation and least-squares error over the common prefix.
With at least five overlapping terms, a separate fit reserves the last quarter
(at least two terms) to test prediction. The ranking weighs coverage and
relative error on the fit and the reserved terms, rather than treating a short
perfect correlation as decisive. Reserved checks test the candidate's
coefficients; they are not independent of the search's final candidate ranking.

### Which hypothesis survives another term?

```bash
oeis analyze "1,1,2,3,5,8" --fast --index-origin 1 --prediction-horizon 4
oeis analyze "1,1,2,3,5,8" --fast --index-origin 1 --term-costs 7:50,8:2 --max-term-cost 5
```

Six Fibonacci-looking terms don't uniquely identify Fibonacci. On the local snapshot,
surviving explanations predict **11, 12, 13, or 15** at index 7. The first
command groups the explanations by prediction. The second excludes costly
indices, then prefers the index that separates the most pairs. Missing future
terms are unknowns, not disagreements. Index zero is the default origin.

`analyze` also fits rational consecutive-term ratios, polynomial-coefficient
recurrences and quadratic or cubic algebraic generating functions without
requiring an OEIS hit. For instance, the Catalan prefix
`1,1,2,5,14,42,132,429,1430,4862,16796,58786,208012,742900,2674440` yields
`(n+2)a(n+1) = (4n+2)a(n)`: ten training terms, five held-out predictions.
In JSON, `formulas` contains the seeds, fitted range, validation and predicted
values. A recurrence may start after a short initial exception or include extra
seeds where its leading coefficient vanishes. Algebraic generating functions
use the first query term as the constant coefficient of the series.

Promising catalog explanations can be checked automatically against local
b-files. For a deliberately deeper scan, `analyze --bfile-windows` searches
for the whole query beyond catalog prefixes. The dedicated
[b-window lookup](docs/bfiles.md#candidate-validation-and-whole-windows) can
search several windows in one scan:

```bash
oeis bwindow "196418,317811,514229,832040" "14641,20736,28561,38416"
```

[Exact affine lookup](docs/affine.md) handles rational scales, offsets and
shifted starts without enumerating coefficients.

### Quasipolynomial formulas

`analyze` checks whether each index residue class follows its own polynomial.
To search for just the formula, without loading OEIS:

```bash
oeis quasipolynomial "0,0,1,2,4,6,9,12,16,20"
```

Here the even terms satisfy `a(2m) = m²` and the odd terms satisfy `a(2m+1) = m²+m`.
The first input has index 0; use `--index-origin 1` on the standalone command for one-based data.
Periods 1–8 are tried in order (1 is an ordinary polynomial), with degrees 0–4 per class.
Each degree-`d` branch must predict **all** values after its first `d+1`, with at least two
such checks per class. Agreement is evidence, not proof of the continuation.
Wildcard queries are not fitted.

To try a known quartic example, run `oeis search A014409 --rank discovery`.
Catalog discovery uses the stored OEIS offset and selects its model on the training
prefix **before** checking the final third. For this entry, the two parity branches
correctly predict seven reserved terms each. Rebuild older ranking caches with `oeis search-index`.

`analyze` and `quasipolynomial` expose the fit in `--json` as `quasipolynomial` (or `null`).
For catalog search it appears under `evidence.structure.quasipolynomial` when selected.
For each constituent, coefficient `c[j]` multiplies `binom(m,j)`, where
`m = (n - first_index) / period`.

### Automatic refresh (Windows + WSL)

`scripts/oeis-refresh` fetches the latest shallow OEIS mirror snapshot, downloads
fresh terms and titles, and reads each mirror `.seq` entry once. It rebuilds
the main database with catalog text and precomputed rankings, then fetches
new/changed canonical b-files and rebuilds their manifest. Existing b-file repairs are preserved; overlapping upstream/local edits
stop the refresh rather than overwriting local content. The data mirror uses a
detached checkout so each update need not download months of export history.

Exports are staged and checked for name/keyword coverage before replacing the
main database. Download/build failures preserve the previous database. If a b-file
download fails later, the main database is already usable; rerun to resume missing
b-files. Unavailable Git LFS objects are tried directly from OEIS with two workers.
Only canonical `bNNNNNN.txt` files are downloaded, not auxiliary supporting files.

The latest run is logged in `data/processed/refresh.log`; overlapping refreshes
are rejected. For a main-database-only refresh, use `scripts/oeis-refresh --skip-bfiles`.

Install the four-week Windows task from WSL:

```bash
powershell.exe -NoProfile -NonInteractive -File "$(wslpath -w scripts/install-refresh-task.ps1)"
```

The task is named **OEIS Refresh** and runs every four weeks at 4 a.m. local time,
starting 28 days after installation. Windows launches the Ubuntu WSL distribution
as `rahidz`; installer parameters allow different distro/user/project paths. Missed
runs start when the machine is available again. It does not wake the PC, and the
Windows user must be signed in (a locked session is fine). No password is stored.
The installer checks that WSL can reach the executable before registering the task.
If Windows reports a failed run but `refresh.log` is unchanged, check the task's
WSL launch arguments. Logging starts only after the script acquires its lock.
Failed runs are not retried automatically.

Fielded `oeis match` filters (combined with AND):
- `id:A000045,A000204`
- `name:fibonacci`
- `formula:"2*n"`
- `keyword:more` (or multiple: `keyword:nonn,more`)
- `sign:nonneg|nonpos|alternating|mixed|empty`
- `monotonic:nondecreasing|nonincreasing|either`
- `has-formula:true|false`
- `contains:1,2,3`
- `excludes:0,-1`
- `term@k:v` (0-based index)

## Self-check (regressions + random sanity)

If you want a quick “did I build the DB correctly?” check:

```bash
# Runs `docs/regressions.json` (fast, deterministic)
oeis selfcheck --db data/processed/oeis.db

# Also run random combo recovery trials (deterministic given --seed)
oeis selfcheck --db data/processed/oeis.db --random-trials 20 --seed 1
```

Notes:
- Random trials need a reasonably sized DB; for very small/custom DBs, pass `--min-length` lower.
- For custom DBs that don’t include the regression A-numbers, use `--no-regressions`.
- `oeis status --refresh-if-stale` is best-effort: if offline/rate-limited, it reports the failure and keeps current local files untouched.

## Presets

Presets are `fast`, `deep`, `max`.

Search commands expose a lean preset-first interface:
- `--fast`
- `--deep`
- `--max`
- `--time-cap`
- `--exclude-id A_NUMBER` / `--exclude-ids A_NUMBER,A_NUMBER`

The exclusion option works with `match`, `tsearch`, `combo`, and `analyze`. It removes those A-numbers from direct, transform, similarity, and combination results. Use a comma-separated list or repeat the option; matching is case-insensitive.

With no profile flag, search commands default to `deep`. The complete tuning surface remains supported but is hidden from routine help:

```bash
oeis analyze --help-advanced
```

```bash
# Deep preset (balanced) with a 2-minute cap
oeis analyze "5,17,103,1011,10042" --deep --time-cap 120
```

### What they mean (plain English)
- **fast**: exact-first quick check with a small extra search budget; intended to stay short (v1.0 target is usually around 10 seconds or less).
- **deep**: broader transform/combo search for “give it more time” runs (v1.0 target is typically around 1-2 minutes).
- **max**: exhaustive ceiling mode (no `ultra` tier), with the widest search families, large candidate pools, expanded DB-wide combo fallback, and streaming output by default.

`--time-cap` replaces the preset’s top-level wall-time cap. A tighter explicit expert cap and individual stage limits still apply. For `match`, it covers exact matching and its fallback as well as similarity.

For **Analyze**, Max stops the search after 3,600 seconds by default. A shorter `--time-cap` (the web form’s **Stop after** field), terminal Ctrl-C, or the web **Cancel** button returns findings collected so far. No checkpoint is needed to see them; use `--checkpoint` to save progress and `--resume` to continue with new time budgets or higher combination check limits. A cancelled CLI run still prints its report (`--json` included) and exits 130.

If a transformed term is too expensive to factor within a bounded search, Analyze skips that chain rather than guessing its factors. The JSON count is `diagnostics.scheduling.factorization_skipped_chains`.

The Python API applies these same defaults when given `preset="fast"`, `"deep"`, or `"max"`. Explicit API arguments win; omitting the preset keeps the lighter library defaults.

Max includes bounded Hankel and integral S-/J-fraction transforms. To try them without Max, pass `--extra-transforms hankel,sfraction,jfraction`.

Preset budgets are ceilings, not promises to consume the whole interval. A run can finish early; conversely, the exact set reached before a wall-time boundary can vary slightly by machine. See `docs/reproducibility.md` when results must be pinned exactly.

## Reading transform results

A transform hit is an exact match in **transformed terms**, not a check of every
original value. Expand **Transform steps** in the workbench to see intermediate
values and what a step preserves. For example, run lengths of an
adjacent-distinct input are all ones; applying the canonical Euler transform to
them gives partition numbers. This route is shown under **Generic consequences**.
A genuine Euler relationship through another route is still ranked normally.
Low-cardinality results like bit-count parity and constant second differences
are not excluded just for being simple.

Results group routes by target and match type. The strongest route is shown
first; **Alternative routes** retains other alignments and chains. JSON adds
`transform_steps`, `transform_quality`, `alternatives`, and an omission count when
a group hits its route cap. The transform result limit applies separately to
ordinary and generic groups; the Python transform-search API accepts
`limit=None` to remove those caps. Search depth and time budgets still apply.

Analyze can propose next terms for supported reversible chains using visible
seed terms and aligned catalog or local b-file terms. A lossy match can describe
structure without being able to predict the original sequence. Rechecking a
route on the original supplied terms is not an independent holdout.

## Combination Search

### Candidate-pool search (fast path)
`oeis combo` and `oeis analyze` primarily work by building a candidate bucket (exact-ish + similarity-ish sequences), then trying combinations within that bucket. This is the only approach that’s remotely practical for triples in general.

Note: the candidate bucket is also automatically seeded with a small set of “building block” sequences (zeros, ones, n, n+1, squares). This helps the tool discover explanations like `n^2 + n` or `n*(n+1)` even when those components don’t resemble the query’s prefix.

Also note: two-sequence combo search can reuse the *same* OEIS sequence more than once (with different shifts and/or per-component transforms). This lets it discover “self-shift” identities like:
- `Lucas(n) = Fibonacci(n-1) + Fibonacci(n+1)`

Under `--max`, combo/pointwise/convolution searches also enable simple per-component transforms (`id,diff,partial_sum`) and allow a small backward-shift window. This is slower, but can uncover more “explanation-style” decompositions.

`--max` also enables the native discovery provider for combo candidates.
It probes exact recurrence bases and low-degree polynomial continuations against
the local DB. The old `sympy` tool name and provenance labels still work, without
requiring SymPy.

For pointwise and convolution matches, the tool also avoids redundant commutative duplicates when streaming (e.g. it won’t print both `A(n)*diff(A(n))` and `diff(A(n))*A(n)` for the same underlying self-pair).

Ordering note: in streaming mode, triple search is scheduled after pair/pointwise/convolution searches to improve time-to-first-hit (triple search can be much more expensive).

Triple search note: even when you enable shifts/transforms, the triple solver starts with a fast, shift=0 + transform=id prefix-hash pass to surface “plain” decompositions early, then falls back to the slower general search for shifted/transformed triples.

### Expanded DB-wide fallback (slower, catches mismatched components)
Sometimes the components don’t resemble the target query at all. In those cases, `--max` enables an expanded fallback that uses the DB-wide prefix index to search pairs/triples without needing you to know the component A-numbers.

Note: the expanded fallback builds an in-memory prefix index from your SQLite DB (typically sub-second on a full snapshot). It requires at least 5 query terms, and it is bounded by internal stage caps plus your global `--time-cap`.
In streaming mode, expanded pair fallback is deferred until after the regular candidate-bucket stages (including triples/pointwise/convolution) to improve time-to-first-hit.

Shift note: expanded pair search supports small forward shifts (e.g. `A(n+2) + B(n+5)`) when your DB includes shifted prefix columns (`prefix5_1..prefix5_5`). For older DBs, run `oeis optimize-db --add-prefix-shifts` once.

Examples:

```bash
# Stream combo hits as they’re found (enabled by `--max`)
oeis combo "5,17,103,1011,10042" --max --time-cap 120

# Full pipeline with expanded fallback (enabled by preset max)
oeis analyze "5,17,103,1011,10042" --max
```

### Reality check: exhaustive triples
Exhaustively testing “all triples of all OEIS sequences” is not feasible.

Pairs are *much* more tractable: the expanded pair fallback is close to an exhaustive scan (for shift=0, transform=id)
because the prefix index turns “find A + B = Q” into a mostly linear pass with fast lookups (still bounded by time caps).

The tool keeps triples reasonable by:
- Using candidate-bucket search first (strong pruning).
- Using strict internal stage caps plus `--time-cap`.
- Only attempting expanded DB-wide fallback under `max` (and still time-capped).

## Useful Flags

```bash
# Cap the whole pipeline runtime
oeis analyze "1,2,3,4,5" --max --time-cap 120
oeis combo "1,2,3,4,5" --max --time-cap 120
oeis tsearch "1,2,3,4,5" --deep --time-cap 30

# Machine-readable output
oeis analyze "1,2,3,4,5" --max --json > out.json
# Schemas: docs/schemas/analyze.schema.json, docs/schemas/combo.schema.json
# CLI and API payloads use the same additive contract and include schema_version=1.
```

Library use goes through the same scheduler as the CLI:

```python
from oeis_matcher.api import analyze_sequence

result = analyze_sequence(
    [1, 1, 2, 3, 5, 8, 13],
    db_path="data/processed/oeis.db",
    preset="deep",
    total_max_time=120,
    exclude_ids=["A000045", "A000204"],
)
```

## Architecture
See `docs/architecture.md` for the current data flow, storage schema, and key structures.

## FAQ
See `docs/FAQ.md` for limits and performance tips.

## Benchmarks / Profiling
- `scripts/bench.py --repeats 5 --strict` runs the maintained local performance gate.
- `scripts/bench_hyperfine.sh /tmp/oeis-hyperfine.json` compares CLI startup and `fast`/`deep` presets; set `OEIS_BENCH_CPU=0` for CPU pinning.
- `scripts/bench_sweep.py --repeats 5` runs small sweeps (transform families/depth, combo bucket size/shift ranges).
- `scripts/bench_build.py --stripped data/raw/stripped.gz --names data/raw/names.gz --keywords data/raw/keywords.txt --db /tmp/oeis_bench.db` measures build time/size.
- `scripts/profile_matchers.py --profile out.pstats --sort tottime` helps identify hotspots for specific cases.
- `scripts/validate_random_combos.py --db data/processed/oeis.db --trials 20` runs random sanity checks for pair/triple combo recovery (requires a built DB).
- `scripts/validate_random_combos.py --db data/processed/oeis.db --trials 20 --pointwise-trials 20 --convolution-trials 20` also checks pointwise and convolution combos.
- `oeis selfcheck --db data/processed/oeis.db --random-trials 20` runs regressions + random combo trials in one command.
- `oeis selfcheck --db data/processed/oeis.db --pointwise-trials 20 --convolution-trials 20` adds random pointwise/convolution sanity checks.
- `docs/notebook_regressions.ipynb` runs `docs/regressions.json` as a full-pipeline regression check (requires a built DB).
- Bench numbers live in `docs/benchmarks.md`.

For snapshot pinning, deterministic replay, and the benchmark protocol, see `docs/reproducibility.md`. Release evidence is in `docs/release_checklist.md`; changes and v0.x migration notes are in `CHANGELOG.md`.
Full-corpus storage, repair, indexing, and search behavior is documented in `docs/bfiles.md`.

## Configuration
- Optional `config.toml` (see `config.example.toml`) controls default paths and limits.
- Environment overrides:
  - `OEIS_STRIPPED_PATH`, `OEIS_NAMES_PATH`, `OEIS_DB_PATH`
  - `OEIS_MAX_TERMS`, `OEIS_MAX_RESULTS`
  - `OEIS_FRESHNESS_MAX_AGE_DAYS`, `OEIS_FRESHNESS_METADATA_PATH`, `OEIS_WARN_ON_STALE_DATA`
  - `OEIS_STARTUP_SHOW_STATUS`, `OEIS_STARTUP_REFRESH_IF_STALE`
  - `OEIS_MATCHER_CONFIG` to point at an alternate TOML file

## Attribution / License Notice
OEIS data is CC BY-SA 4.0. Include proper attribution and share-alike when redistributing data or outputs derived from OEIS content. See `LICENSE_OEIS.md`.
