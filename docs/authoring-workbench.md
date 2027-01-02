# Designer and review workbench

The local Designer and generation services help inspect and author the same
packs used by the runtime. Generation and reviews supply debugging and
validation evidence; they do not become runtime premises or training labels.

## Inspect a reading

The Designer exposes reading decisions, [obligations](glossary.md#obligation), matched rules and
bindings, emitted facts, collisions, deficiencies, query interpretation,
answers, and available proof or semantic views. Source indexes connect
compiled rules and template variants to their authored YAML.

[Deictic](glossary.md#deixis) and semantic views display supported evidence rather than infer missing
context for presentation. The views distinguish an unresolved reference from
one with a justified [antecedent](glossary.md#antecedent).

Implementation: [server API](../src/rulekit/server/api.py),
[Designer](../src/rulekit/server/static/app.js), and
[source indexing](../src/rulekit/data/sources.py).

## Check a YAML draft

The editor highlights text locally. After a pause in typing it sends the
current text to `POST /api/doc/syntax`. The [syntax checker](../src/rulekit/server/yaml_syntax.py)
uses the [pack parser](../src/rulekit/data/packs.py) and reports the first
error with a one-based line and column. Select the error to jump to that
line. For an unfinished quote or collection the location points to its
opening delimiter when the parser supplies it.

Checking a draft leaves files and the active registry unchanged. A later
edit or document switch discards stale diagnostics. If the checker is
unavailable the editor says so and highlighting continues. **Save + validate**
also checks the document schema, compiles the registry and reports rule
lint findings. A draft can be valid YAML and still fail these checks.

## Explore categories, word uses, and rules

Open **Explore → Categories** to browse a category's parent and children,
membership unions, compatibility relationships, and [selectional roles](glossary.md#selectional-roles-and-frames). **Used
together** filters to rules that reference both categories and shows the [slot](glossary.md#token-span-and-slot)
or [predicate](glossary.md#predicate) behind each reference.

Open **Word uses** to find a written form in the active project's pattern and
[ask rules](glossary.md#premise-rule-and-ask-rule). Reading's **Explore word** control opens the same view (or jumps
straight to Graph view). Include other forms to follow declared noun or verb
[morphology](glossary.md#morphology-and-inflection) within the same sense. **Focused uses** shows positions confirmed by
a trace first, then literals and specific category matches. **Broad matches**
holds open slots and spans. **Rule conditions** shows category references,
exclusions, and lookaheads, including optional continuations that must stay
unbound. Each tab counts rules with a position in that group. Position,
membership, and condition links open the authored YAML.

Open **Rules** to inspect a single pattern or ask rule's ordered match tokens,
authored literals, referenced categories, and `where` conditions with YAML
source links.

Switch the display toggle from **List** to **Graph** to explore bounded,
[deterministic](glossary.md#deterministic) node-link subgraphs rooted on any category, word, or rule in a
layered `Words → Categories → Rules` layout (or optional **Radial ego** view).
Preset lenses (**Focused**, **[Taxonomy](glossary.md#taxonomy)**, **[Blast radius](glossary.md#blast-radius)**, **All**) and
edge-family toggles filter membership, taxonomy (`parent` / `includes`),
selectional and ternary adposition/attachment frames, contrast (`disjoint` /
`antonym`), compatibility tables, focused rules, broad matches, conditions and
exclusions, and derived co-uses. High-degree hubs emit clickable overflow
clusters (`+N more`) for incremental paging instead of truncating silently.
Clicking any node or edge highlights [provenance](glossary.md#provenance) paths to and from the root and
opens a docked inspector drawer with YAML source links and inline **Verify this
use** checks. Double-clicking a node expands its 1-hop neighborhood; saving
YAML edits in Designer reloads the active graph against the new registry
fingerprint.

Use **Verify this use** with a complete sentence or question and any supporting
context. A confirmation means the ordinary matcher captured the written form at
that position. Explorer remembers confirmed traces in the running session for
the loaded project revision and reference year. The position explains when
example generation cannot use the written form, including when agreement or
a required [determiner](glossary.md#determiner) rules out its available renderings. **Check trace**
remains available for possible reader uses. **Generate example** searches on
demand and returns a confirmation only after the ordinary reader captures the
form at the chosen position. When multiple question forms share the slot and
position, Explorer can generate the preferred compatible form and reports
which form matched. A [modifier](glossary.md#modifier) search that reaches its work budget reports
that separately from finding incompatible fillers. Neither action writes
exploration or review events.

Implementation: [explorer index and verification](../src/rulekit/generation/rule_explorer.py)
and [graph canvas](../src/rulekit/server/static/explore-graph.js).
Tests: [rule explorer](../tests/test_rule_explorer.py).

## Guided Pack Authoring (`Author` workspace)

Open the top-level **Author** workspace in the Designer to add vocabulary,
diagnose declined passages, shadow-compile unsaved edits, inspect unified
Word Cards, browse the curated [category taxonomy](glossary.md#taxonomy) palette, and
preview project-local overlay packs. Every preview, suggestion, triage, and
dry-run check compiles into an isolated in-memory shadow registry without
mutating disk or the live server registry; disk writes happen only through the
firewall-checked atomic save endpoints (`PUT /api/doc` or
`POST /api/author/apply-patch`) or explicit CLI commands.

- **Add Word (“Behaves Like…”):** supply a new or existing word alongside
  analogue words (for example `apple, orange`) and an optional example sentence.
  The wizard checks `quarantine.yaml` and [homograph](glossary.md#homograph)
  collisions, computes analogue category intersections and near-miss category
  gates, stages a multi-file YAML patch, and hands straight off to **Dry-Run
  Ripple**.
- **Passage Triage (“Why Did This Decline?”):** analyzes any passage across
  four ordered layers — **1. Lexicon**, **2. Categories & Frames**, **3. Premise
  Rules**, and **4. Ask & Consumer** — recommending category extensions before
  new rules. It shows similar rules, closest shared templates
  (`template_imports:` reuse candidates), potential readers and declared
  examples. Enter an **Expected answer** or check **Expect a decline** to
  compare the live outcome. Inspect words outside the selected ask match, since
  a consumer may handle them separately. A missing reader produces a starter
  YAML scaffold — defaulting to a `template_imports:` + `variants:` /
  `ask_variants:` scaffold whenever a shared template aligns closely — plus an
  `ask-coverage.yaml` stub. Declined verdicts in **Analyze** link directly here
  via **Diagnose & Fix in Author →**.
- **Check Draft YAML (Standalone / Brand-New File Pre-Check):** paste or load
  any unsaved `rulekit/rules@1` file, `rulekit/templates@1` library, or bare
  rule/ask/template fragment (or click **Check Draft** from the YAML Editor
  toolbar) to validate and check it purely in memory before touching any pack
  file. Reports syntax/schema/category/ID/consumer/literal hygiene, exact
  shared-template reuse snippets (`template_imports:` + `variants:` /
  `ask_variants:`), fuzzy near-miss rules and templates (including 0-usage
  shared templates via their validated default expansion) with expandable token
  alignment tracks, and — for drafted `rulekit/templates@1` libraries — every
  existing standalone rule across the target and dependent packs that the new
  library would absorb (plus copyable multi-file migration YAML). Available via
  `POST /api/author/check-draft`, read-only MCP `author_check_draft_yaml`, and
  the CLI:

```sh
uv run rulekit --project projects/curated check-draft draft.yaml --pack arithmetic
```

- **Dry-Run Ripple & Scoped Canary:** shadow-compiles staged patches or the
  active unsaved **YAML Editor** buffer (**Dry-Run Ripple** button, cascading
  reloads automatically when a shared `rulekit/templates@1` library changes) to
  report structural diffs, [blast radius](glossary.md#blast-radius),
  disjoint/polarity conflicts, newly introduced overlap and template lint
  findings, a 6-point rule readiness checklist (including dead-fact reachability
  and **Check #6 `template_reuse`** with a ready-to-copy YAML conversion
  preview whenever a standalone rule matches an existing shared template),
  locked-word sanity [specimens](glossary.md#specimen), and a scoped canary
  replay of affected `ask-coverage.yaml` probes and saved reviews before
  anything touches disk.
- **Word Card, Curated Authoring Palette & Overlay Packs:** aggregates a word's
  lexicon entry, [morphology](glossary.md#morphology-and-inflection), quarantine
  status, direct categories grouped by source YAML file, inherited ancestors,
  [selectional roles](glossary.md#selectional-roles-and-frames), compatibility
  tables, and rule exposure in one view; filters the ~2,997 categories down to
  high-signal `entry` vs. `internal` tiers; and previews project-local overlay
  packs. Scaffold and promote overlays from the CLI with:

```sh
uv run rulekit pack init my-domain --requires core-english arithmetic
uv run rulekit --project projects/curated pack check-promote packs/my-domain
```

Implementation: [authoring backend](../src/rulekit/authoring/__init__.py) and
[Author workspace UI](../src/rulekit/server/static/author.js).
Tests: [shadow & ripple](../tests/test_authoring_shadow_and_ripple.py),
[draft YAML check](../tests/test_authoring_draft_check.py),
[word assist](../tests/test_authoring_word_assist.py),
[passage triage](../tests/test_authoring_triage.py),
[word card & overlays](../tests/test_authoring_card_and_overlay.py), and
[API/MCP parity](../tests/test_authoring_mcp_and_api.py).

## Explore patterns before changing a rule

Start in **Explore → Patterns** or use the read-only MCP tools below.

1. Find similar constructions with `explore_rule_clusters`,
   `explore_similar_rules` or `explore_rule_motifs`. The score measures
   grammar. The output label summarizes fact types and kinds or the ask
   consumer. Use `explore_rule_alignment` to inspect the match, differences
   outside the match and the extra forms a shared parent category would admit.
   The migration rank keeps the grammar score intact. Rank 1 means identical
   match, guards and evidence declarations. Rank 2 shares evidence but varies
   the grammar. Rank 3 shares some inputs. Rank 4 has incompatible evidence
   and rank 5 lacks declarations. Ask comparisons follow declared consumer
   and projection paths, including branch, scope, guard and eligibility
   differences. Guard overlap alone cannot establish shared inputs. Premises
   are compared by the facts and kinds they emit. Expand the evidence details
   in an alignment to see shared inputs and declarations unique to each side.
   Neighbors are ranked within each bucket. A cluster reports its weakest pair.
2. Use `explore_symmetry_matrix` to find candidate gaps. A cell records a
   structural cue, such as a tense-specific auxiliary. A single category
   can cover both polarities when it names members of both sides and one
   antonym pair accounts for the whole category. If several pairs fit,
   the matrix requires one that is narrower on both sides or equal on one
   and narrower on the other. Check the actual question and a negative
   control with `author_triage_passage`.
3. Page through `explore_consolidation_targets` by passing `next_offset`
   as `offset` until it is null. A rare emitter may support several asks.
   `declared_asks` links examples to the rule as a whole. `potential_asks`
   lists asks whose selected operation declares the kind as primary or
   supporting evidence. Inspect `evidence_routes` for the handler, scope,
   role and matching asks. Eligibility and guard routes are listed separately
   from answer inputs. In `author_triage_passage`, `observed_asks` records
   which matched ask credited that specific batch occurrence. A declaration
   alone cannot establish whether the guards passed.
4. Run `explore_behavioral_overlap` on a premise rule or ask. This runs the
   reader with and without that target, using one to five generated documents
   and up to eight related examples from the project's `ask-coverage.yaml`.
   Check `total_answer_checks` to see how many examples were available.
   The probe compares facts including event roles and time, ignores producer
   IDs and decision numbers, and checks answer values, scope and proof.
   `changed` means a comparison found a difference. `inconclusive` means a
   baseline or comparison was unavailable. `preserved` applies only to the
   examples checked. Confirm downstream questions before retiring a rule.
5. Browse existing reusable libraries in **Explore → Patterns → Templates**
   (`explore_template_catalog`) before writing a new standalone rule; copy a
   ready-to-use `template_imports:` snippet or jump straight to the defining
   `rulekit/templates@1` file (hovering `alias/name` in the YAML editor also
   resolves the library source and parameters).
6. Preview two to eight rules of the same kind with
   `author_draft_rule_template` (single file) or
   `author_draft_shared_template` / **Draft Shared Library** (cross-file
   `rulekit/templates@1` library + per-file `template_imports:`/`variants:`
   migration patches). Check both `schema_valid` and `expansion_matches`. The
   second check reloads the exported YAML and compares each expanded variant
   with its original definition. The drafts keep common output fields in the
   template, parameterize changing fields, and use `omit_if_null` for optional
   entries. Inspect any whole mapping left as a parameter, particularly when
   both a missing key and an explicit null occur.

   The draft's `quality` counts fixed scalar values as a fraction of all
   expanded values in the match and in the output. A list splice contributes
   its full expanded size to the denominator. The size estimate compares
   normalized standalone YAML with the exported documents, including imports.
   Negative savings mean a larger export. Existing anchors and templates can
   make the actual file sizes different. Suggested parameter names come from
   source variants whose changing values agree with the draft arguments.
   Shared drafts list `additional_matches` separately, including output
   differences against each selected rule. These matches never enter the
   generated patches automatically.

   Test generation and answers again in the
   destination pack, and run `rulekit lint --fail-on-warning` to verify zero
   `standalone-matches-shared-template`, `template-duplicate-definition`, or
   `template-unused-shared` findings.

For passage controls, pass either `expected_value` or `expect_decline: true`.
Without an expectation, `expected_match` is null. A committed answer can
still fail the expectation. Review `unmatched_question_units` alongside
the selected ask and the proof.

## Edit YAML safely

The editor exposes existing YAML documents from loaded packs. Datasets,
snapshots, arbitrary paths, project configuration, and escaping symlinks are
outside that browser. Saving validates and recompiles; an invalid change is
rolled back. Source locations and the registry fingerprint identify the
knowledge used for a retest.

The editor links to the [YAML reference](yaml-reference.md),
[architecture](architecture.md), and schemas derived from the running models.
The schemas are read from code, not a hand-maintained copy.

Implementation: [documentation routes](../src/rulekit/server/help.py).
Tests: [authoring documentation](../tests/test_authoring_docs.py) and
[document firewall](../tests/test_server_doc_firewall.py).

## Generate premises

Premise generation realizes a declared rule with seeded vocabulary and
structural choices. Availability reports unsupported contracts explicitly.
Optional branches, contextual premises, categories, [slot](glossary.md#token-span-and-slot) constraints, and
source-backed compatibility checks participate in the generated evidence.

Strict positives must round-trip to the intended rule. Controlled [lexical](glossary.md#lexicon) or
structural boundary [specimens](glossary.md#specimen) preserve the operation under examination while
exposing its acceptance boundary. A failed bounded search is a reported
failure, not proof that no example exists.

Implementation: [generation](../src/rulekit/generation/sample.py),
[candidate model](../src/rulekit/generation/candidate.py), and
[exploration](../src/rulekit/generation/exploration.py).
Tests: [generation workbench](../tests/test_generation_workbench.py) and
[optional realization](../tests/test_generation_optional_branches.py).

Calculation statements appear under `calculation/` in **Premise Specimens**.
A contextual statement includes its governing declaration. Review the exact
occurrence with that context. The lexical boundary modes apply to English
slots. Use strict generation for [typed declarations](calculations.md).

## Generate asks and complete scenarios

Ask generation distinguishes independently realizable questions from questions
that require premise context. Supported modes include ask-only inspection,
bounded answerable scenarios, deliberate missing evidence, and scenarios built
from validated premises.

In **Ask Scenarios**, select an `ask/calculation-` family. **Operation and
scope** can pin a specific form, such as the mean of a declared list.
The selector lists the modes that the form supports. Switch to **Smallest
answerable** for a request that needs named inputs. The same seed, form,
mode, registry and review state reproduce the same selection. The generated
record includes the exact form ID for use with `ask_form` in the API or MCP.

Use **Review premise drafts** to see the declaration variations used by
a calculation family. Each entry shows its bindings, preceding context,
questions and existing review ID when available. Expand the question paths
to see how each combination was verified, including alternative paths for
the same form. **Review occurrence**
opens a pending draft in **Premise [Specimens](glossary.md#specimen)**. Opening it saves nothing.
Use **Check reviewed evidence** to inspect the compatible combinations,
rejected joins, removal checks and any fallback readings. The
[calculation review workflow](calculations.md#reviewing-calculation-evidence)
explains the distinction between an answerable example and a verified one.

Open **Question evidence** to inspect a local condition and its owner.
**Proof and source sentences** lists the statements used in each step.
Where applicable the answer also includes exact values, structured results,
conventions and [clarification](glossary.md#clarification) options. Confirm any clarification in Analyze
on the original text. Inspecting a proposed option leaves it unconfirmed.

An answerable scenario must pass through ordinary `solve`, commit an answer,
and retain the intended ask. It is not accepted merely because an independent
arithmetic expression produces the desired value. Alignment declarations can
preserve identities, units, values, and derivation-only wording from reviewed
premises.

**Smallest answerable** searches for a set from which no single premise
can be removed while preserving the selected ask and form, resolved query,
question references, answer and scoped assumptions. A shorter story that
answers a different question or changes a balance fails that check. A
question that supplies its own measurements can stand alone. The search
does not prove that a shorter story from a different plan is impossible.

An **automatic plan** in the selector identifies linked premises or
question operands. The expanded coverage row shows the same capability.
Validation counts still come entirely from review evidence. A generated
step that only makes sense in the assembled document cannot be approved
as an independent premise from that screen.

Automatic selection starts with a least-reviewed eligible ask. It alternates
further candidates with asks that declare how to construct their evidence.
The seed breaks ties within each queue. A selected ask stays fixed. Its
question forms still have to respect the requested bindings, interpretation
and reference year. Changing the seed can help when a search runs out of
checks. A failed search establishes only that this attempt found no solution.

The default 48 speculative checks are shared across targets and forms.
An aligned plan is one attempt, an individually generated rule costs one
attempt per step, and each pair or triple tried costs another attempt.
A linked construction reserves one check per step before solving it.
A question-local operand construction consumes one check.
Failures spend attempts too. The displayed evidence count includes earlier
failed targets. The ordinary question read, final target check and tests
that remove evidence run independently of this allowance. Human judgments
guide ordering only. **Answerable from validated premises** is the separate
mode for using replayed examples as evidence.

Implementation: [ask generation](../src/rulekit/generation/ask_generation.py).
Tests: [ask scenarios](../tests/test_ask_scenario_generation.py) and
[review evidence](../tests/test_ask_review_evidence.py).

## Review and retest

Human judgments retain append-only edit, resolve, tombstone, and pinned-retest
history. Retesting a record uses its recorded text; it must not replace that
text with a newly generated sample. Previously accepted evidence can become
regressed without inventing a new human [verdict](glossary.md#verdict).

Premise, reading-origin, targetless, fact-level, ask, and scenario evidence have
separate validity claims. A correct answer does not automatically validate
all premises. Fact snapshots preserve [provenance](glossary.md#provenance) and inspectable references.
Evidence exclusions and tombstones control reuse without erasing history.

The **Needs attention** view explains recorded deficiencies, collisions,
defects, judgments, and current replay regressions separately from the human
verdict. A `VALID` verdict can therefore still have an outstanding issue.

The three review tabs share a background check. **Needs attention** shows
recorded issues first and adds regressions as they are found. Only the finished
check can confirm that the inbox is clear. **Validated coverage** lets you
search saved examples while checks run. Its status filters and validation
counts appear once the full report is ready. If checks fail, use **Retry
checks**. A saved verdict alone cannot establish current coverage.

Designer reuses exact replays across visits and restarts. The local cache
defaults to `.rulekit-cache/designer` under the launch directory. Set
`RULEKIT_CACHE_DIR` to choose another location or `RULEKIT_TEST_CACHE=0` to
disable disk reuse. A rule, fixture or runtime change invalidates the
corresponding checks. Editing a review refreshes the list and rechecks the
changed evidence, including its context, interpretation and reference year.
The cache is disposable and does not modify the review ledger.

Expand **Review timing** after a refresh to see how many exact replays were
reused, run or invalidated. The inbox can finish while Designer is still
determining which rules can generate examples. **Validated coverage** includes
queue preparation, both generation timings and final report preparation. Worker times add up
across processes and can exceed the elapsed time. Control counts show actual
checks run on this refresh. A fully cached visit runs no new controls.
See the [review benchmark](validation.md#review-rebuild-benchmark) for a
repeatable comparison.

**Changes since review** separates changes to the matched rules, bindings,
admitted facts and reader diagnostics. A rule can match while a more
specific reading supplies all the surviving facts. The retest reports
that distinction and still requires review. New fact snapshots record
temporal perspective, [modality](glossary.md#modal) and assumption status. Older snapshots
can check only the fields they captured. Ask retests compare the saved
query, answer or decline, and any recorded assumptions independently.
Premise replay alone makes no claim about how a question will be answered.

Use **Retest saved example** to replay its exact text and context. Compare the
recorded and current evidence, then choose fresh verdict, interpretation, and
result judgments before **Record updated evidence**. This appends a linked
record with the current fingerprint and snapshots; it does not replace the
original or close its issue. Changed readings and excluded or superseded source
records require a fresh retest. A valid update is blocked while current reader
or target checks fail for a premise review; invalid and unclear observations
can still be recorded. Ask reviews check their target, query, and result;
low-level reader observations remain inspectable and do not become judgments
that all the premises are valid.

In a premise retest, a single renamed [slot](glossary.md#token-span-and-slot) can be recovered when the
original key has disappeared. The draft must reproduce every pinned
surface, the target bindings, the facts and the set of matching rules
without new exceptions, collisions or unmet [obligations](glossary.md#obligation). The original
snapshot and its coverage stay unchanged. The reviewer still supplies
a fresh judgment.

Ask retests preserve the saved reference year. Prior premise validations and
minimality claims are not transferred to a new ask snapshot.
Retests list unresolved references separately, using the reader's unmet
reference obligations. A valid sentence can still require an [antecedent](glossary.md#antecedent) in its
saved context. These observations remain in the original deficiency list and
still block premise validation; the display does not supply missing evidence.

Use **Mark resolved** with a note to close an issue independently. Resolution
retains the original verdict, defects, and evidence in **Evidence archive**.
It neither grants validated coverage to problematic evidence nor removes
coverage already supported by a clean reviewed example. Targetless sentence
reviews remain outside premise and ask coverage. **Exclude evidence** remains
the separate operation for removing a judgment from active evidence.

Coverage prefers examples that still replay correctly before using naturalness
and recency to choose an exemplar. The inbox checks each positive independently,
so a healthy example cannot conceal another regressed review in the same group.

### Reading validated coverage

Open **Reviews → Validated coverage** and choose **Premises** or **Asks**.
Each compiled rule has one row, including rules with no saved reviews. Search
by rule or review ID. A complete rule ID selects that rule alone. Combine a
status with **Generation supported** to find rules you can sample now.
**Rules outside this registry** preserves history for removed targets separately.

| Rule status | What it means |
| --- | --- |
| Validated | Every active variation has a clean judgment that still replays, with no outstanding issues. |
| Partially validated | Some evidence passes but another variation or example still needs review. |
| Unvalidated | No active variation has a passing judgment. This includes rules with only archived issues. |
| Regressed | An unresolved positive review changed on replay. This takes precedence even when another example passes. |
| Reader-only | The rule is designated for reading only. |
| Intentional diagnostic | The rule is a safety check or the project explicitly identifies its diagnostic purpose. |

Expand a row to compare the reviewed variations. Premises show generation mode,
binding fields, surrounding sentences and emitted fact types. Asks distinguish
scenario mode, interpretation, [consumer](glossary.md#consumer), answer shape, query fields and premise
rules. **Recorded bindings and evidence** shows the saved values. Optional [slots](glossary.md#token-span-and-slot)
describe the current grammar. Each replay uses its own recorded context.
For example, a standalone question provides no validation for answering it
with a preceding premise, a different [referent](glossary.md#referent) or a different reference year.
Generation availability and reviewed coverage are counted independently.

For asks, use the evidence filter to separate question-only examples,
replayed answers, independently verified answers and cases with an alternate
reader. Only passing examples contribute to these counts. A rule can have
several examples, so the counts overlap. A missing-context check removes
the premises. A contrasting example changes the document and requires a
decline with both the original and fallback readers. Inspect the example
for the exact control, expected value, source, premise [attribution](glossary.md#attribution) and
confirmed choice.

For each independently verified ask, replay removes the winning rule
including its alternate forms. It repeats the controls and removes each
successive winner until the ordinary reader declines. The first fallback
remains available as `shared_with`. Expand the reviewed example to see
each fallback's answer, changed fields and unresolved [obligations](glossary.md#obligation).

| Observation | Meaning for this example |
| --- | --- |
| Same observed contract | The normalized query, answer, proof, assumptions and [clarification](glossary.md#clarification) agree. |
| Same value, different reasoning | The consumer or supporting evidence differs. |
| Same value, different query scope | At least one query field beyond the consumer differs. |
| Incomplete fallback reading | A committed fallback left obligations unresolved. |
| Conflicting answer | A fallback changed the answer or its kind. Verification fails. |

The filters count each target once per observed status. A target can have
several reviewed variations. Even full agreement on one example earns no
validation for another reader. New verifications record the ordered comparison
so subsequent changes are visible on replay. Earlier verifications retain
their original first-fallback check and show the current comparison.

**Archived examples** holds resolved negative or defective judgments and
retired positive examples that no longer replay. When closing an issue, you
can enter a **Replacement review ID**. The replacement must be a different
clean example of the same rule that passes replay. Follow the links in either
direction, even when the bindings or context changed. A reference in an
older resolution note appears as a citation. Neither a link nor a citation
transfers validation to the original example.

Projects can identify additional diagnostic readers with `review_diagnostics`
in `generation.yaml`. Map each rule ID to a reason. A rule that emits no facts
may provide framing, so silence alone does not qualify it as a diagnostic.

See the [coverage report](../src/rulekit/generation/review_coverage.py) and
[coverage tests](../tests/test_rule_review_coverage.py).

Implementation: [reviews](../src/rulekit/generation/reviews.py).
Workflow: [saved review actions](../src/rulekit/generation/review_workflow.py).
Tests: [review boundaries](../tests/test_review_semantic_boundaries.py),
[reference reviews](../tests/test_reference_identity_reviews.py), and
[reviewed generation](../tests/test_reviewed_generation_boundaries.py).

## Headless MCP service

The same rule explorer, generation, and review tools are available over the
Model Context Protocol (MCP) on stdio.

```sh
uv run rulekit --project projects/curated mcp
```

| Tool | Use |
| --- | --- |
| `explore_search` | Find a category name, a word or literal spelling, or a pattern/ask rule ID in the loaded project. |
| `explore_category` | Page through `relationships`, `members`, `co_uses`, or `rules`. Use `related` in the rules section to require both categories. |
| `explore_word` | Find evidence-ranked rule positions for a written form. Use `view` to select `focused`, `broad`, `conditions`, or `all`. The default shows focused uses when no route is specified. Results include per-view counts and generation preflight. Set `include_forms` for [inflections](glossary.md#morphology-and-inflection) and `include_memberships` for every category path. |
| `explore_rule` | Inspect one pattern or [ask rule](glossary.md#premise-rule-and-ask-rule)'s match positions, authored literals, referenced categories, and `where` conditions with YAML source links. |
| `explore_graph` | Return a bounded, [deterministic](glossary.md#deterministic) node-link subgraph (`nodes`, `edges`, ternary `frame` nodes, and expandable `overflows`) rooted on a `word`, `category`, or `rule`, with edge-family filters and overflow paging (`expand_bucket` / `offset`). |
| `explore_verify_use` | Verify a candidate position with user-supplied text or generate an example where supported. |
| `author_suggest_word_placement` | Recommend categories, [inflections](glossary.md#morphology-and-inflection), and quarantine/collision warnings for a word by analogy and example sentences. Read-only. |
| `author_preview_word_addition` | Build a staged multi-file YAML patch for a word and evaluate it in an isolated shadow registry with delta lint, sanity specimens, and scoped canary. Read-only. |
| `author_dry_run_ripple` | Shadow-compile arbitrary unsaved pack YAML overrides and report structural diffs, blast radius, conflicts, delta lint, 5-point rule readiness (including dead facts), and scoped canary results. Read-only. |
| `author_triage_passage` | Compare an expected answer or decline, inspect question words outside the selected match and diagnose the four reading stages. Read-only. |
| [Patterns tools](#explore-patterns-before-changing-a-rule) | Compare rules, inspect structural gaps, test removal and preview YAML templates. Read-only. |
| `author_get_word_card` | Aggregate one word's cross-file lexicon entry, inflections, quarantine status, categories grouped by source file, selectional frames, compatibility tables, and rule exposure. Read-only. |
| `author_list_palette` | Browse the curated Authoring Palette separating `entry` categories from `internal` disambiguation/plumbing categories. Read-only. |
| `author_preview_overlay_pack` | Preview the files and `project.yaml` snippet for a project-local overlay pack without writing to disk. Read-only. |
| `generation_review_evidence` | Inspect `premise_coverage` and `ask_coverage` alongside the underlying variation groups and replay summaries. |
| `generation_resolve_review` | Close an issue with a note and an optional `replacement_review_id`. |

For verification, pass the result fingerprint, rule ID, and position's
`scope`, `path`, and `route`. Copy `spelling` to `word` and
`lexical_senses` to `senses`. Copy `ask_form` when present to select a
form-specific question position. A confirmation for a rule with multiple
forms reports the matched `ask_form`. Omit `text` to generate an example and
supply `seed` to reproduce it. After `generation_reload_project`, fetch
fresh word results if the fingerprint changed. Explorer tools are read-only
and generated examples do not append exploration or review events.

The MCP service uses the same ordinary runtime round-trip and append-only
review ledger (`generation/reviews.jsonl`) as the Designer UI. It never exposes
corpus datasets, never edits packs, and never treats recorded reviews as
runtime premises.

Implementation: [headless workbench](../src/rulekit/generation/workbench.py)
and [MCP stdio server](../src/rulekit/mcp/server.py).
Tests: [MCP generation](../tests/test_mcp_generation.py).

## Historical campaign records

The mining campaign UI, CLI/API operations, isolated candidate runner, and
promotion workflow are retired. User-selected question implementation follows
[CLAUDE.md](../CLAUDE.md), with validation described in the
[testing methodology](methodology.md).

Existing records remain unchanged under `projects/*/generation/campaign/`:
candidate manifests in `candidates/`, human decisions in `reviews.jsonl`,
machine results in `gates.jsonl`, and integration records in `landings.jsonl`.
These JSON/JSONL files preserve their original formats, revision identifiers,
registry fingerprints, and history. They are an archive; the workbench no
longer reads or writes them.

Ordinary generation and review ledgers remain active in the parent
`generation/` directory. Reviews, pinned retests, [provenance](glossary.md#provenance), and benchmark
snapshot comparisons do not depend on campaign records or approvals.
