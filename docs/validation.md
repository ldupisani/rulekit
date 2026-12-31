# Faster validation during development

Run these commands from the repository root in a locked development environment.
The [coordinator](glossary.md#coordination) uses a local Git checkout and POSIX process groups. The ordinary
pytest and RuleKit commands remain available.

| Command after `uv run python -m rulekit.validation` | What it does |
| --- | --- |
| `quick tests/test_scoped_premise_reviews.py::test_reporting_budget_is_an_upper_bound` | Run the supplied pytest paths directly, bypassing the impact scan. Use this during editing. |
| `plan --base HEAD` | Compare the working tree with a trusted commit. Show the proposed order and save the dependency report. |
| `quick` | Run recommended test modules, with scope tests as the fallback. Feedback only. |
| `check --jobs 4` | Run Ruff and choose further gates by change type, as described below. |
| `synthetic --jobs 4` | Ruff, curated pack lint, fresh-process curated determinism, changed premise generation and the entire synthetic suite. No DEV comparison. |
| `clean --jobs 4` | Reproduce the CI checks in a temporary source tree with a fresh locked environment and no local datasets. |
| `full --base HEAD --jobs 4 --background` | Run the synthetic gates and both local GSM8K DEV comparisons, even for test changes. |
| `status` | List recent runs, their base commits and whether their inputs are still current. |
| `extended --rotation 2026-12-20` | Reproduce a scheduled synthetic sweep. The default rotation is the current date. |

## Pack generation coverage

```sh
uv run python -m rulekit.validation.generation_coverage --project projects/scratch --pack logic
uv run pytest -q tests/test_logic_generation_scope.py tests/test_logic_scope_boundaries.py tests/test_ask_review_evidence.py -k 'logic or aligned or different_witnesses'
```

For [calculation evidence](calculations.md#reviewing-calculation-evidence),
use `--worklist` to list proposed declarations and `--compositions` to
check actual generation against the project's active review ledger.
Count each surface once. Sample distinct mathematical operations on the
same surface separately for every seed. Alternative suppliers for the same
operation still compete within one trial.
Verification applies only to the exact document and linked sources.

To enforce the reviewed diversity baseline locally, run

```sh
uv run python -m rulekit.validation.generation_coverage --project projects/curated --compositions --require-diversity
```

This checks independent verification for each seed and compares every
recorded form with [its reviewed minimums](../projects/curated/generation/diversity.json).
The `paths` section also checks individual mathematical operations within
a form. A recurrence term and a function value can share a question, but
losing either source of evidence must fail its own check.
Each row follows the file's `axes` order. The counts cover documents,
ordered sources, premise readings, combined premise and question inputs,
and answers. The project also sets overall thresholds. Investigate a loss
with `--json` before changing any minimum. Check the actual readings,
source replacements, unused combinations and declined attempts. Change
the baseline explicitly when the reviewed inventory changes intentionally.
Neither generation nor the solver reads these thresholds.

Add `--exhaustive` for the [full verification audit](methodology.md#verifying-every-reviewed-combination).
It checks each eligible combination and finite question input independently
of seed selection. The summary counts verified answers, checked declines,
unknown inputs and conflicts separately. Use `--json` to inspect individual
documents, suppliers, assumptions and removal controls. Missing judgments,
incomplete enumeration and stale controls fail the gate. The normal preview
keeps its search limit.

Add `--json` to the first command for individual rule IDs, blockers,
supported question modes, sample counts and the first failing seed.
The report distinguishes declared availability from a clean read across
seeds 17, 29 and 43. For a question with declared evidence plans it
also checks an uncommitted standalone read and an independently solved
minimal scenario. The JSON records that result in `evidence` and lists
additional premise fact sources in `co_emissions`. Questions that require
an explicit reading are reported as `clarification`. For each reading
with a declared plan, `confirmed_evidence` reports the verified minimal
premise counts across seeds. The audit also tests missing support with
the same choice. The tests exercise
review-ledger replay and the approved fact and query contracts separately.

## Evidence and scope

Use `clean` when changing pack dependencies, shared validation, CI or tests
that use local data. This command includes uncommitted source and non-ignored
new files. It excludes project data, snapshots and parquet files. Check that
all intended new files are included in the eventual commit. It requires
`uv` and the non-Python test dependencies such as Node. The local OS and
worker count may differ from the hosted runner.

[CI](../.github/workflows/ci.yml) and the clean command use the same
[targets](../src/rulekit/validation/ci.py). Compilation checks every project.
Each lint target, the synthetic tests and fresh-process determinism report
independently. GitHub can execute them concurrently. The local command runs
them sequentially to respect the worker budget. Any failed target fails
the overall check. For a faster local compile and lint pass, use
`uv run python -m rulekit.validation.packs` to share read-only pack loads.

### Data-dependent checks and skip reports

The [corpus check registry](../src/rulekit/validation/corpora.py) declares
which local inputs each test requires. The project manifests supply file
paths and column names. A check can skip only when **all** its required
files are absent. A partial set, empty file, unreadable file, invalid schema
or malformed question fails validation. In particular, the wording check
requires both splits of all seven answer corpora once any is present.
Restore the complete local inputs or use `clean` for a data-free run.

CI and `clean` require all eight named checks to skip for verified absence.
They cover five DEV/TEST identity comparisons, COGS partition and graph
loading, PMB bridge configuration and the cross-corpus wording check.
Invented Parquet fixtures exercise these paths in every full run.
Local full runs require every named check to run or explain its absence.
Focused runs validate only the selected tests. All three modes reject
undeclared skips, including missing dependencies during collection. Use
`uv sync --locked --all-extras --dev` and make Node available on PATH.

Read `skips.json` in the validation run directory, or the
`corpus-skip-audit` artifact in Actions. It records test identities, input
labels, outcomes, approved reasons and policy violations. A verified skip
provides no corpus result. Keep benchmark evaluations local and follow the
[firewall](methodology.md#devtest-firewall).

### Lint gates

The `lint-python` target runs the locked version of Ruff across the repository.
Use `uv run python -m rulekit.validation.ci lint-python` to run it independently.
The local `check`, `synthetic` and `full` gates run the same command before
the impact scan. Every finding blocks validation. Before removing an unused
import, check downstream imports and registration. Declare public re-exports
in `__all__` and use explicit same-name aliases for private compatibility imports.

`rulekit --project projects/curated lint --fail-on-warning` uses the same
blocking policy as each hosted lint job. Informational findings remain
available under `--verbose`. Ordinary interactive lint prints warnings.
The combined pack command groups identical diagnostics and lists all
affected projects. A warning in any one project still fails that command.

### Baselines and scope

Choose a **trusted** base before editing. By default it is HEAD. For committed
changes supply the earlier commit explicitly. DEV validation runs the base's
Python code in a temporary directory. Capture a baseline before a change if the
starting point itself contains relevant uncommitted edits. An exported commit
cannot reconstruct those edits.

- Changes confined to existing `tests/test_*.py` files run those modules and the
  corpus wording check. Review the assertions themselves. Changes to shared
  fixtures or approved inventories require the full synthetic checks.
- A change confined to arithmetic rule generation fields and tests runs synthetic
  validation. Compiled readers and asks must be unchanged after removing generation
  metadata. A new or removed rule cannot qualify.
- Shared code, vocabulary, mixed edits, reader changes, uncertain dependencies
  and an empty diff default to broad validation with both DEV comparisons.
  A missing training parquet blocks that gate. A green synthetic run alone
  cannot stand in for it. Follow the [methodology](methodology.md) for additional
  project lint, independent corpora and any other gates warranted by the change.

The impact report combines both compiled registries, including template variants,
category gates and exclusions, forms, shared fact types, [consumers](glossary.md#consumer), declared
premise–ask links, candidate competitors and prior observed matches. It is
deliberately conservative. Trace observations include ask matches, guard vetoes
and declines. A previous trace cannot predict every newly admitted reading.
Ordering predictions **never remove cases** from a full synthetic run.
Inspect `timings/summary.json` for failures outside the predicted selection.
Replay earlier changes with `plan --base`, then compare predictions to a full
run when exercising a deliberate mutation.

Keep independent tests for different actors, objects, locations, periods and
local populations, including missing links and contrary evidence. Repeated
declarations may reuse an identical complete reading within one module.
Source-removal controls always solve again against their own reduced registry.
Generated surfaces still need [human inspection](methodology.md#verifying-clean-generation).
Strict generation logs include the seeds and sentences for changed generative
premises. Asks and non-generative readers need their own coverage evidence.

## Reader overlaps

Run the focused controls when changing a reader. For consolidation, also
run the full comparison against the active review history and the direct,
relation, frame and dependent examples in the coverage inventory.

```sh
uv run pytest tests/test_reader_overlaps.py tests/test_scoped_measurement_generation.py
uv run python -m rulekit.validation.reader_overlaps --output /tmp/rulekit-reader-overlaps.json
```

The audit solves each document with the complete registry, then disables
the named ask or the declared premise separately. Reviewed scenarios keep
their reference year and interpretation. The report lists other commitments
with their readers, queries, changed fields, added fact sources and gaps.
`same_contract` compares the normalized query and answer contract.
`facts_changed` also checks the underlying evidence, including its scope.

Investigate new and stale entries in the [overlap inventory](../projects/curated/reader-overlaps.yaml).
Check every changed answer in the complete registry first. A conflict or gap
after premise removal can demonstrate why that premise is needed. A required
decline that becomes an answer needs a specific protecting example. Any such
bypass after ask removal fails the audit. Keep a contrasting example for
each primary ask. The inventory is authoring evidence only and has no role
in reader selection or certification.

## Run records and caches

For the [DEV-train reporting breakdown](methodology.md#reporting-benchmark-disagreements),
use the benchmark summary, Designer impact aggregates or the validation
run's `dev-train.json` → `counts`. In Python, pass the actual slice name to
`report.with_dev_review(project.doc, split).reviewed_counts`.
[BenchReport](../src/rulekit/harness/bench.py) keeps
`report.counts` and `to_snapshot()` raw even after review. The
[approval tests](../tests/test_dev_gold_approvals.py) exercise both paths.

The [coordinator](glossary.md#coordination) serializes its runs in `.rulekit-cache/runs`. Each directory
records the file manifest, base, revision, command, timings, exit status and
logs. It checks inputs while waiting, during each subprocess and before issuing
a pass. Editing a tracked or relevant untracked file supersedes a run. Start a
new run after the edit. A queued background task carries the revision requested
at submission. Exiting successfully from the queue command confirms submission
only. Check the final **mode**, **base**, **revision** and **status**.
Direct pytest and CLI invocations are independent of the coordinator.

Worker JSONL files record node IDs, setup, call and teardown, observed rules,
candidate seeds, attempts and finish times. Worker JSON files report cache hits
and misses. Compare timings with the same workload, worker count and distribution,
separating cold and warm runs. Keep these local records out of version control.

The test and validation commands enable `.rulekit-cache/validation` by default.
Override it with `RULEKIT_CACHE_DIR`. Use `RULEKIT_TEST_CACHE=0` for an independent
uncached check. The loader validates typed documents and compiles the registry
even after a cache hit. Cache files hold checksummed JSON. Use a trusted local
directory. Only exact, complete DEV baselines may be reused. The candidate is
always evaluated. Comparison checks training data, split, project fields, item
IDs, counts and expectations before applying the regression gate. Keep the
[DEV/TEST firewall](methodology.md#devtest-firewall) intact.

Review any additions, removals and identity changes reported for
[`tests/inventories`](../tests/inventories). Edit only the justified entries.
Retain existing rule seeds on insertion and record `witness_seed(rule_id)` for
new [witnesses](glossary.md#witness). No validation command rewrites approved inventories or reviews.

## Review rebuild benchmark

Run from the repository root with the Designer dependencies installed.

```sh
uv run python -m rulekit.validation.review_benchmark --project projects/curated --verify
```

Each phase loads a fresh process. The cold phase starts with an empty temporary
cache. The warm phase reuses only that cache. Both measure from the first
review request after loading the project. The command compares the entire
coverage report, including examples, individual failures, saved interpretations,
archived judgments and generation blockers. Any registry or report mismatch
fails the command. Leave out `--verify` for the shorter cold versus warm check.

With `--verify`, a third process replays independently with disk reuse disabled.
It checks every question form, builds full domains, enumerates measure and
holder pairs directly, recomputes indexes for removal controls and rematches
at the answer and guard stages. It also compares the count of each kind of
verification control against the cold run. Skipping a scope check can leave
the report unchanged. Keep the project and review ledger unchanged
until the comparison finishes. This command reads the ledger without editing
it and reports timings, counts and digests without logging review text.

The premise index uses mandatory literal alternatives and keeps unanchored
rules in the original competition order. The matcher can rule out impossible
start positions using minimum lengths and anchors. It still considers
skippable units, optional branches and overlapping matches. Phrase lookup
preserves longest-first order. The reference run scans the full inventories.
A preliminary pronoun match is never a final selection. Binding, [obligation](glossary.md#obligation)
accounting, evidence changes and reader removal stay local to each solve.

Availability checks can stop at the first compatible assignment. Repeated
uses of a [slot](glossary.md#token-span-and-slot) replay its ordered prefix and extend it as needed. A negative
result requires exhausting the possibilities. Measure and holder categories
restrict licensed pairs before count expansion. Intermediate domains are
bounded and shared only within one catalogue build for the same registry.
Ordinary generation still samples the complete eligible domain.

Designer prepares the replay queue before starting catalogue work. For
large cold runs with a disk-backed project it uses up to six replay workers
by default, leaving at least one CPU available where possible. Set
`RULEKIT_REVIEW_WORKERS=1` to keep replay in process or choose a different
positive limit. The limit changes scheduling only. Preparation and replay
are sequential, while the two catalogue stages overlap replay. Compare
`total_s` for elapsed time and `checked_s` for inbox readiness.

## Independent longer checks

The [weekly and manual workflow](../.github/workflows/extended-validation.yml)
compares curated answers, evidence, availability and fixed generation probes in
primed, warm and uncached processes. It runs optional-branch tests, a rotating
seed per supported curated premise and every active optional combination through
the ordinary generator. Descendants of omitted groups are inactive. Contradictory
branch requests are counted separately. The final step checks reviewed
composition diversity at the fixed seeds and runs the exhaustive verification
audit. Failures are reported for review.
Elapsed times are recorded for each stage. The workflow needs no benchmark data.
It does not replace a required local gate.
