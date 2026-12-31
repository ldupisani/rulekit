# Testing and measurement

The implementation workflow and required checks live in [CLAUDE.md](../CLAUDE.md).
This reference explains the evidence those checks provide. Questions are
selected by the user; corpus diagnostics measure a change's effects.

## Outcomes and priorities

| Outcome | Meaning |
| --- | --- |
| Correct | The committed answer matches the corpus's judging contract |
| Wrong | The committed answer disagrees with the benchmark under its judging contract |
| Declined | The engine did not commit; this is not a correct answer |
| Errored | Execution failed; this is not evidence of safe reasoning |

Precision is correct divided by committed answers. Coverage measures how much
of the evaluated population receives a commitment. Precision takes precedence
over coverage: an additional correct answer cannot excuse an unsafe inference.
A decline must remain distinguishable from a justified negative or uncertainty
[verdict](glossary.md#verdict). [Projection](semantic-projection.md) uses its own graph outcomes.

Fully read, vocabulary coverage, grammar matching, and answer correctness are
different measurements. Admitting words can expose a previously hidden wrong
commitment. A diagnostic ceiling is not a forecast of correct answers.

Implementation: [bench and judging](../src/rulekit/harness/bench.py),
[diagnosis](../src/rulekit/cli.py), and
[projection scoring](../src/rulekit/harness/projection.py).

## Reporting benchmark disagreements

In progress updates, validation reports and final summaries, name the
project and slice. Whenever you report `dev-train` results, give all three
counts together, including zeros.

| Report label | Field | Meaning |
| --- | --- | --- |
| Raw benchmark disagreements | `wrong` | All answers the benchmark scored as wrong, including approved discrepancies |
| Approved discrepancies | `approved_discrepancies` | Raw disagreements that exactly match an owner approval for this run |
| Unresolved incorrect answers | `unresolved_wrong` | Remaining disagreements that need investigation |

Check that `wrong = approved_discrepancies + unresolved_wrong`. Only the
unresolved count describes outstanding work on incorrect answers. Report
declines and execution errors separately.

> Example — GSM8K [DEV-train](glossary.md#evaluation-firewall) had 1 raw benchmark disagreement, 1 approved
> discrepancy and 0 unresolved incorrect answers.

Use the [reviewed counts for the same run](validation.md#run-records-and-caches).
Raw snapshots omit the assumptions and scope needed to verify an approval.
If only a snapshot is available, label the two review counts **unavailable**
until verified. Never infer them from a previous run or the size of the
approval register. For slices outside `dev-train`, report raw outcomes only.
In a shared table, mark the review columns **not applicable** for those slices.

Approvals leave raw precision, benchmark exit status, snapshots and regression
gates unchanged. Report new regressions separately from the three counts.
An unchanged total can hide a newly incorrect answer on a different item.

## Synthetic acceptance evidence

For a supplied question, identify the general language or reasoning capability.
Use invented examples to check:

- simplified versions of the same construction;
- alternative vocabulary, word order, and supported [paraphrases](glossary.md#paraphrase);
- distinct contexts for behavior intended to be domain-neutral;
- missing, contradictory, ambiguous, or mismatched evidence;
- the facts, references, units, scope, and arithmetic needed for the answer.

Never copy benchmark prose into test fixtures or committed evidence. Test the
supplied question locally, but report the result separately from independent
benchmark generalization. A rule's generality is not established by changing
only a person's name or a number.

Matching a premise is not enough. Check the full path through the ask,
[consumer](glossary.md#consumer), and commitment guards. A generated match is authoring evidence,
not a gold answer and not a runtime fact.

When a sentence states several facts, identify which words establish each
one. Test the main assertion alone, with an attached clause, and with the
same evidence in separate sentences. Check the actor, object, quantity and
source of each fact. An unresolved attachment should leave independently
established facts available. An answer that needs the missing link should
decline. Test an explicit ordering word separately from sentence order.

Name test modules for the behavior they verify, such as
[existential counts and fraction pools](../tests/test_existential_counts_and_fraction_pools.py).
Keep feature-specific generation checks with that behavior. The full curated
[rule inventory](../tests/test_contextual_premise_generation.py) and
[filler inventory](../tests/test_core_generation_vocabulary.py) each have a single
test against an approved list of identities. Review the named additions and
removals in [the inventories](../tests/inventories), including equal-size swaps.
Preserve historical [witnesses](glossary.md#witness) and independent semantic controls.

The [validation workflow](validation.md) separates focused feedback from
acceptance evidence. Use impact predictions to prioritize scope pairs and
competing readers. Check predicted misses against the complete synthetic gate.
Require current inputs and complete, comparable DEV item sets before relying
on a regression result.

To profile the full suite, run `uv run pytest -n 4 --dist=worksteal --durations=40`.
Compare elapsed time using the same worker count and distribution. Each worker
shares the checked-in packs and read-only generation fixtures for its session.
Tests that edit data use temporary projects or explicit pack copies.
Set `RULEKIT_TEST_CACHE=0` to exercise the loaders without their test caches.

Exercise changes to validation, shared packs and corpus-backed tests with
`uv run python -m rulekit.validation clean`. This reproduces the hosted
checks without local datasets. Test manifests, [firewall](glossary.md#evaluation-firewall) declarations and
synthetic examples unconditionally. Isolate assertions that require local
data in separate tests and skip them only when their declared input is
absent. Missing data must never authorize a protected look. Retain the
applicable local DEV comparisons as separate evidence.

For competing readers, compare the same invented text with and without the
additional pack. Check admitted facts, each answer and the relevant declines.
Include an independent logic question where a proposition should remain
available. Vary one participant, location, period or observation boundary at
a time. A correct final count alone cannot establish which evidence survived.

## Premise and ask coverage

The curated [coverage contract](../projects/curated/ask-coverage.yaml) assigns
each compiled premise ID one role. A direct assertion can supply a value,
participant or attribute. A relation states a difference, rate, proportion or
policy. A frame supplies context such as a place. A dependent clause requires
an [antecedent](glossary.md#antecedent) or operand. A guard protects a decline. The role describes the
premise's main contribution. A sentence can have several question targets.

Keep examples synthetic. For each supported target record the winning ask,
premise, question and expected value. Include variations that change a value
or [referent](glossary.md#referent), [paraphrase](glossary.md#paraphrase) the question, add a competing event or remove an
antecedent. A null expected value requires a decline. A dependent target
must include a missing-context control. An explicit amount never establishes
a related total, outcome or remainder by itself.

The runner checks the ordinary reader and winning ask. By default it also
requires a fact from the named premise. Use `evidence: proof` when the
answer cites that fact, or `evidence: match` when the rule establishes a
frame and a separate reader records the observation. A passing case covers
only its declared target. `unverified` records the remaining inventory and
makes no claim about whether a question would work. Guard rules have no
positive targets and go through the existing safety-boundary generation tests.
For these negative controls check `safety_outcome` separately from the
structural match. An interception requires the intended safety reader
and no ordinary premise or admitted fact in the target sentence. Keep
the control in the archive and out of positive premise coverage. Test a
valid neighbour and a failed interception, including generic fallback
facts. A context sentence can retain its own evidence.

### Certifying a question target

Classify the **question** independently of the premise role. Use
`verification: recall` for retrieval of an asserted value, relation or
participant. An [antecedent](glossary.md#antecedent) may still be needed to identify it. Use
`verification: projection` for a computed, synthesized or inferred answer.
List the IDs of any defeasible answer assumptions in `assumptions`. A
[recall](glossary.md#recall-and-projection) cannot rely on one. Preserve the full ordered records for a series
or [witness](glossary.md#witness) list. Unclassified examples retain their existing checks.

When a projection needs a convention, give it a stable ID, a plain-language
description and the supporting sentence indices. Check the [assumption
inventory](assumptions.md) before introducing a new one. Exercise the ordinary
reading, confirm it locally and verify the same result and proof. Change one
relevant actor, event, date, item or amount and retry the earlier choice.
If the new evidence is incompatible, decline even under the word-problem
reading. Include direct recall and explicit evidence controls. A premise
that already supplies the answer should require no assumption.

For each classified positive, require a retained fact from the named reader
outside any question assumption. Replay the same text with only that reader
removed. A decline or a different value is necessary. If another reader
recovers the same answer, record the overlap and look for a discriminating
example. Each alias in a shared scenario gets its own removal test.

For an example with a known alternate premise producer, set `shared_source`
to its [provenance](glossary.md#provenance) source. The coverage gate removes the named reader on
the original and its variations. It checks the alternate producer, winning
ask, expected value and decline boundaries. Keep the example unclassified
while the answer survives. Review the scope of both facts independently,
including any differences in event identity.

Review the actual operands too. Removing a rule may disturb an unrelated
reference or accounting check. Verify that the story [entails](glossary.md#implication-and-entailment) the expected
answer under the declared assumptions and that the named rule supplies a
necessary operand. Probe changes to the participant, event, date, place or
unit separately. A total does not certify retrieval of an individual event.
For competing asks, compare eligible alternatives on the same reading. A
lower-ranked answer that drops a restriction or accepts contradictory
evidence is a reason to preserve the decline.

### Verifying automatic evidence generation

Record structural availability, successful generation and human judgments
separately. A scenario plan may share word forms and operand domains across
steps. Only the ordinary reader can supply facts, bind the question and
commit an answer. Keep question measurements and assumptions local. A
contextual step requires a separate check before independent reuse.

Replay the generated text through the document reader. A unique,
fully covered question in isolation may identify its reader even when
that [consumer](glossary.md#consumer) lacks evidence. It must still decline, and an applicable
reader always takes precedence. Check that unrelated premises and
unconsumed restrictions cannot trigger that fallback. If the target
depends on a particular story or [antecedent](glossary.md#antecedent), generate that context
explicitly and replay the bare question as a negative control. See
[standalone and contextual ask checks](../tests/test_standalone_ask_productions.py).

For each form, check recognition, reference resolution and answerability
separately. A correct number cannot certify an incorrect group, [possessor](glossary.md#possessive-and-possessor)
or time horizon. Inspect the actual antecedents and the scope of each
local clause. Remove one premise at a time, try a competing participant
and disable the winning reader. A shorter question match must preserve
the requested unit and conditions. Compare explicit [collective](glossary.md#collective-and-distributive) and
distributive markers against the unmarked reading.

For mathematical questions, record the requested form, the resolved
object and the operation actually executed. A recurrence term, a function
value and the evaluation of a differential equation can share a question
and even a number. Check the operation independently, change or remove
the declaration, and test competing names and incompatible variables.
Verify the intended mathematical property on the original operands before
simplification loses exclusions. Distinguish a proved empty result, an
undefined value and a decline. Keep evidence selection checks separate
from runtime assumptions. See [mathematical generation](calculations.md#inspecting-coverage).

Reviewed sources must still agree when combined. Check that incompatible
roles stop the join before spending solver checks. A fresh scenario is
eligible for separate review and never inherits validation from similar
archived examples.

### Composing reviewed premises

Measure each question form separately. Count the reviewed sources available
to each step, those needing context, independently reusable occurrences,
combinations agreeing on declared fields, ordinary solver commitments and
independently verified answers. Four ways to ask about a financed purchase
can share one pair of premises. Count that pair once within each form.
A currency match alone says nothing about whether the balance covers the
requested payments.

Start with the smallest complete reviewed story. In the evidence archive
choose **Check individual premises**. The workbench replays the story and
checks the exact occurrence alone. Review the proposed sentence, its
bindings, emitted facts and source scope before recording a new judgment.
A changed subject, unresolved [possessor](glossary.md#possessive-and-possessor), lost [modifier](glossary.md#modifier), different date or
question-local assumption blocks promotion. Where a standalone formulation
needs an explicit name, author and judge the new sentence separately.
Keep the old text, original participants and [verdict](glossary.md#verdict) in the archive.
Closing a sound judgment preserves its validation. Linking an explicit
replacement withdraws the earlier occurrence from both generation pools,
even when it had a higher naturalness rating.

In Ask Scenarios, choose a specific supported rule and select **Check reviewed
evidence**. The on-demand report shows the requirements, conflicts and
three fixed-seed trials for each form. Use the
[reviewed composition tests](../tests/test_reviewed_composition.py) for
isolated replays with independently calculated answers. A new combination
requires its own verification even if the same rule and amount appeared in
another example. Verify the exact local clause, change a participant or
restriction, remove each premise separately and disable the selected reader.
Record the independent expectation and exact premise review IDs together.
Keep semantic plausibility and human naturalness judgments separate.

A verification covers one reader, one question form, the exact document
and its ordered premise review IDs. A missing form in the archive means
`default`. A named-owner form needs its own review. Replay the recorded
assumptions, question-local evidence and proof sources even when the
numeric answer has stayed the same. When a review is superseded, check
the replacement and link it before closing the old judgment.

Run the live ledger audit with
`uv run python -m rulekit.validation.generation_coverage --project projects/curated --compositions --json`.
The audit fails for unanswered trials and reports which exact combinations
also have independent verification. A fixed-seed trial is one measurement.
Different seeds can reproduce the same document. Compare the counts of
distinct documents and ordered premise combinations with the trial count.
For a meaningful variation, change a supplier or a question input and
calculate the expected answer independently. A failed supplier must leave
the requested question inputs intact for the next attempt.

Within one audit, prefer unused complete combinations and different
readings of the premises. Keep the order of roles and each dependent
statement's original context. Try fresh question inputs separately from
the choice of suppliers. When a source fails, retry with the same question
draws. A short payment horizon that succeeds cannot certify a longer one.
Reproduce a particular trial with its form, seed, ordered review IDs and
question draw using `replay_trial` in
[diversity.py](../src/rulekit/generation/diversity.py). These choices
belong to authoring and never establish facts for a reader.

Compare distinct documents with distinct resolved inputs. For example,
writing a unit in full may change a document without changing a measurement.
Conversely, two distinct die faces have the same probability. Record
variation in answers separately. Preserve the actor, temporal and spatial
restrictions, local policies and event links when comparing readings.
“Untried” counts combinations the current sample never attempted. A
previous independent verification can cover such a combination. A fixed
plan can legitimately produce one document on every seed.

### Verifying every reviewed combination

Use **Verify all reviewed combinations** in Designer or add `--exhaustive`
to the composition audit. This separate pass enumerates eligible ordered
occurrences across all paths, including those beyond the preview limit.
For each combination it projects reviewed roles before enumerating the free
question variables. Preserve correlated pronouns, dependent declarations
and repeated variable bindings. Include local operands. A spelling change
alone, such as rendering the same unit symbolically, adds no input. Use one
[deterministic](glossary.md#deterministic) spelling for that variation and check its exact document.

A group can await verification, have verified examples with unexplored
inputs, contain a failed or conflicting reading, or be complete. Every
complete group requires a current judgment for each document. The audit
shows groups consisting entirely of checked declines separately. Inspect
the document counts for mixed groups. Only positive verifications can
satisfy the answerable sample. Keep the reference year and explicit
interpretation in the key.

Derive expectations independently before recording a [verdict](glossary.md#verdict). For example,
evaluate expressions as exact fractions in question order, enumerate all
ordered tuples or truth assignments, and check calendar additions across
month and year boundaries. For end-of-month savings, apply interest before
each contribution. Recalculate from zero when deleting the opening amount
activates the explicit `initial-zero` assumption. Record the changed result
and the assumption. A coincidentally correct number cannot establish scope.
Replay the proof, local evidence, each single-premise removal and competing
readers. Keep a verified decline distinct from a positive result awaiting a
reviewed proof. Report incomplete citations and changed proofs separately.
Every new verified composition with an exact result needs an independently
computed exact expectation, including results that also have a decimal display.

For adjusted work rates, nested shares and purchases from retained earnings,
require a [projection proof](composition.md#capacity-projections-and-counted-distributions)
before counting a verified answer. Cite the actual facts selected by the
consumer. Two quantities in one sentence can play different roles. Check
the question occurrence, local clause span, reference bindings, role and
modality as well as the operands, units, assumptions and final result.
Change the evidence while holding the result fixed in at least one control.
Readers outside this contract still undergo the other checks when a trace
is unavailable.

To replace an older approval, independently derive the expectation from its
own text and replay the original controls. Preserve the exact wording,
ordered supplier links, interpretation and reference year. Append and replay
the new review before linking a resolution to it. Equivalent documents can
share a replacement only when their scope agrees and all controls survive.

Record an independently justified refusal in the project's
`generation/composition-declines.jsonl`. Each line is a
[DeclineControl](../src/rulekit/generation/composition_audit.py) with
the exact question and story, ordered review IDs, reader, form, query,
local clauses, unresolved references, reason and independent rationale.
Recheck the ordinary outcome and disable the winning ask to test for a
fallback commitment. A missing supplier, changed reason, conflict with a
positive judgment or new answer needs investigation. Scope controls never
enter the solver, the source pool or the positive review count. The audit
does not write judgments.

### Checking scenario plans

When a scenario uses a premise from an optional pack, declare that pack in
`generation.scenario.requires_pack`. Check the question with and without
the pack. The extra premise can support generation only in a project that
loads it. The question’s recognition and meaning must stay the same.

Check each source independently before combining it. For instance, a
holding and a unit valuation establish worth, while a transaction price
belongs to its purchase. A capacity applies to the stated population.
Preserve separate observations on different dates so a question can select
one or aggregate them. For direct [recall](glossary.md#recall-and-projection), test the same words with a
different tense or [modality](glossary.md#modal). For a projected balance, check the opening
state and the intervening changes separately.

Run `uv run python -m rulekit.validation.generation_coverage --project projects/curated --scenarios --json`
to inspect every constructive plan at the fixed seeds. The report includes
budget use, premise count, assumptions and any alternate winning reader.
Check each alternate form separately. For a failed trial, inspect its
per-form budget, named sources and rejection stages before changing a
bound. A missing premise, masked reader or incompatible participant needs
an evidence or scope correction. Preserve the failing seed and vary the
operands on additional seeds. Keep any genuine [antecedent](glossary.md#antecedent) requirement
visible in generation availability. A matching [obligation](glossary.md#obligation) can support a
question about that obligation. It cannot establish factual throughput.

The audit measures reproducibility and replay. Verify correctness independently
in [the scenario tests](../tests/test_scoped_ask_plans.py),
[question evidence tests](../tests/test_question_evidence_generation.py) and
[scope checks](../tests/test_curated_validation_scope.py). Calculate from
the generated operands, require variation, perturb a relevant restriction
and remove the target reader on both positive and negative examples.
Require a decline without supporting context when appropriate. For a
question with local operands, substitute an incompatible dimension.
When reducing evidence, keep the same question form, references, result
and source-scoped assumptions. A changed balance is a different example.

### Replaying an independently checked ask

Use the smallest complete invented document that preserves the intended
participants, attachments, time, place, quantity basis and conditions.
Establish the expected value independently from an authored assertion,
an explicit calculation or the frozen reference table. A successful solve
alone supplies no expectation. Pin the exact document, source, expected
result and any caller-supplied reference year or confirmed interpretation.
A question-only review establishes recognition. A reviewed answer establishes
one result in that context. Naturalness requires a separate judgment.

Use [AskVerification](../src/rulekit/generation/ask_verification.py) to
replay these checks. Keep an example unclassified until its operand and
[attribution](glossary.md#attribution) checks justify [recall](glossary.md#recall-and-projection) or projection. Remove the winning ask
and replay both the positive and each required decline. A conflicting
answer blocks approval. Record an equal answer under the alternate reader
and look for a separating case. Never transfer the review to that reader.
For a [clarification](glossary.md#clarification), first require the unconfirmed reading to offer the
choice. Verify each confirmed reading independently.

Test missing evidence by removing the supporting context. Separately vary
one relevant restriction, such as a different actor or date. Record a
decline control only where no scoped answer is justified. A different
valid answer belongs in a separate positive example. Context-free
calculations can instead vary operands or dimensions. Leave unresolved
[obligations](glossary.md#obligation) and failed controls visible. Recheck the full saved evidence
before replacing a review and close only the issue the new reading resolves.

The [overlap controls](../tests/test_stated_observation_scope.py) exercise
two ways a working question can remain unverified for a particular reader.
The comparisons with a repeated full verb, owned color inventory and work
[span](glossary.md#token-span-and-slot) have alternative readings that recover the answer after removal.
For [auxiliary](glossary.md#auxiliary) count differences and multiples, removing the corresponding
general reader must now withdraw both the stated answer and projections.
The paired cohort and removal examples use separate clause readers. The area
comparison uses the reader for explicit squared units. Keep the competing
readings available. Certify the original reader only when a distinct
question demonstrates its contribution.

Before consolidating readers, [replay the removal audit](validation.md#reader-overlaps).
Compare the participant bindings, unit family, time, qualifiers, evidence,
assumptions, exact result and proof. Retain an independent example that
distinguishes each surviving primary reader, including refusals that would
otherwise become commitments. A replacement fact may be supplemental.
Check which evidence actually participates in the proof.

Use a named form when one resolution contract covers the alternatives.
Share a grammar template across distinct contracts when they need separate
attribution, local assumption permissions or participant bindings. Preserve
each form's generation controls. Recheck the old surface, a changed [referent](glossary.md#referent)
or time, and the missing-source case before resolving superseded evidence.
An explicit interpretation belongs to its original question and registry.
Reconfirm it and independently verify the result after a registry change.

Run `uv run rulekit --project projects/curated lint` for missing, stale or
duplicate declarations and `uv run pytest tests/test_premise_ask_coverage.py`
to replay the examples. The contract is authoring data and never participates
in choosing an answer.

### Verifying independent clauses

Give every independent clause an explicit question contract in the
curated ask inventory. For dependent clauses, remove the required
[antecedent](glossary.md#antecedent) or operand as a control. For a frame, vary the participant
or boundary it supplies and check the resulting scope in a complete
account. Keep assumptions visible on [projections](glossary.md#recall-and-projection). If an ordinary [fold](glossary.md#fold)
can produce the same number after removing the reader, retain that
example as a control and certify the reader with a separating case.

The [clause checks](../tests/test_independent_clause_scope.py) compare
the reviewed reading with the same clause joined to an unrelated event.
Preserve both sources, the original participant, tense, and quantity
basis. Test chronological order separately from the order of mentions.
A declared rate, its duration and the resulting total answer different
questions. Check the period as well as the arithmetic.

### Certifying conservation across activities

A result count belongs to the activity that states it. Before transferring
it to an earlier activity, check who participated, which items are in each
population and whether the quantities are conserved. “Together” determines
participation. “Total” scopes the quantity in its own clause. A shared noun,
place or episode alone cannot establish that all and only the original
items survived.

1. Certify outcome [recall](glossary.md#recall-and-projection) separately. Remove the link and verify that the
   outcome remains available while the projected original becomes unresolved.
2. Require explicit equality, an exhaustive partition, an exact proportion
   with a known basis, or an authorised and reported assumption. Check sums
   and fractions through the arithmetic log and enforce whole discrete counts.
3. Vary the source and result independently. Test full and partial retention,
   additions, a change of participant, a competing lot, a different time
   or place, and an unrelated assertion. Preserve qualifiers and pronouns.
4. Test restrictions both as separate sentences and inside the question's
   condition. Check the selected evidence footprint even when there are no
   parser gaps. Repeat a number in two roles, then change just one occurrence.
   A consumed operand cannot account for an unread occurrence of equal value.
5. Test ordinary reading, explicit confirmation and any enabled project
   convention independently. An answer assumption belongs to its proof.
   User confirmation cannot override explicit contradictory evidence.
6. Certify event selection before conservation or distribution. With two
   episodes, exchange their order, repeat their counts and vary each site's
   preposition, day, relative period and part of day independently. Check
   the IDs of the events cited by the proof. A concrete restriction needs
   a matching coordinate. An unknown or overlapping interval cannot exclude
   a rival. Test questions about the place and time on both [predicates](glossary.md#predicate).
7. Check direct recall with a partially read rival. A generic total that
   consumed the number while losing the participants, action or restriction
   is insufficient. Cover the exact evidence occurrences. Permit independent
   facts only when their frames establish why they cannot change the
   inference. Remove a competing restriction and verify that no recency,
   numeric preference or implicit addition resolves the ambiguity.
8. Replay question selection, [anaphoric](glossary.md#anaphora) reference and completeness separately.
   A new question must not inherit the previous query choice. Editing the
   [antecedents](glossary.md#antecedent) must invalidate a saved reference. Check that any sum counts
   stated occurrences on the explicitly chosen basis. A distinct-object
   total requires independent evidence about overlap.

9. For temporal restrictions test both directions of containment. Swap the
   source and result, compare broad and narrow periods, and include a
   previous hour across a possible day boundary. Retain every part of a
   compound restriction through direct recall, reference and comparison.
   Test another family of counted events with the same contrasts.
10. Add, remove and contradict the calendar origin. Exercise a week boundary,
    a month boundary and a leap day. Never use the test machine's date.
    Replace a relative anchor with a rival or an undated episode. Inspect
    the [deictic](glossary.md#deixis) field for the selected occurrence and its origin.
11. Replay day, report identity and counting basis independently. Reject
    obsolete choices after editing their evidence. Verify both citations
    for a repeated count and for an explicitly selected sum. Neither
    confirmation authorizes a distinct-object total.

The [retention tests](../tests/test_collection_scope.py) and
[temporal scope tests](../tests/test_temporal_scope_relations.py) exercise these controls.
The GSM8K project explicitly opts into the word-problem convention. The
curated project keeps ordinary reading.

## Certifying collection quantities

1. Separate grammatical number, reference identity, count, membership
   and evidence of completeness. Verify an exact amount, a single bound,
   intersecting limits and conflicting limits. Check both the event and
   the resulting holding. Remove the opening count and test each again.
2. Exchange two holders, introduce an equal-sized acquisition and reverse
   unrelated evidence. Vary time, location, class and assumption scope.
   A matching number alone never licenses a join. A later occurrence
   cannot become the [antecedent](glossary.md#antecedent) of an earlier selection.
3. Test a [definite](glossary.md#determiner) class, an owned class, an unmarked pronoun, an explicit
   whole, an exception and a remainder. Distinguish counting an item from
   transferring it. Verify both sides of a transfer and the conservation
   of the available amount.
4. Pair every discrete share with a case that would split a member. Use
   the same exact arithmetic in generation and [projection](glossary.md#recall-and-projection). Include a
   divisible resource or currency control. Keep the raw fraction visible
   even if it cannot yield a count.
5. Verify [disjointness](glossary.md#disjoint) and exhaustive coverage separately. Substitute
   overlapping descriptions. Cite the premises behind a derived amount,
   identify each reported convention in the proof and exercise ordinary
   reading independently. An answer-local convention must never rewrite
   the facts available to other questions.
6. Replay every [clarification](glossary.md#clarification) through the ordinary reader and Designer.
   Change the question, then edit a premise or change a preceding choice.
   Reject stale selections. Confirm that another participant's independent
   question remains answerable.

## Certifying calendar relationships

1. Test the complete question against two differently timed observations
   in at least two activity families. Substitute a malformed date, an
   unsupported restriction and an excluded period. A shorter ask must never
   silently recover the unrestricted total.
2. Remove the origin and compare the result with every admissible origin.
   Move both observations together through the seven weekdays. Check both
   directions of containment and reverse the source and result. Exercise
   all days of a leap year, a non-leap February and a year boundary.
3. Supply the same coordinate before and after the activity, then remove
   the day, month or year independently. An event date cannot set the
   origin. Contradict one coordinate and check both a dependent conclusion
   and an unaffected fact. Keep elapsed durations out of calendar selection.
4. Test a relative expression with one compatible [antecedent](glossary.md#antecedent), none and two.
   Cross a week boundary without an absolute date. Check the occurrence ID,
   the recorded time relation and the inclusion or exclusion decision in
   the [deictic](glossary.md#deixis) field.
5. Replay every [clarification](glossary.md#clarification), including leaving it open. Change the story
   and the question separately. A question choice must apply consistently to
   every rival. A local premise choice must leave unrelated dates untouched.
   Confirming a time never confirms event identity or collection completeness.

The [calendar relationship tests](../tests/test_calendar_relationships.py)
exercise these controls with invented premises.

## Reviewing literals

Use `lit` sparingly. For each literal in a new or changed rule, identify the
grammatical or logical structure its exact position establishes. A question
marker, an [infinitive](glossary.md#infinitive) marker, or punctuation delimiting a clause can justify
a literal. When several words express the same relation, check the existing
categories even for short function words.

If replacing a word or phrase preserves the evidence, put the alternatives
in the vocabulary and match their shared category. For [closed-class](glossary.md#closed-class-and-open-class-words) function
words (`in`, `on`, `at`, `from`, `to`, `with`, `of`, `it`, `for`, `before`),
reuse **one canonical grammatical category per distinct syntactic or semantic
role** (for example, `partitive` for `of`, `expletive_pronoun` for [expletive](glossary.md#expletive)
`it`, `infinitival_marker` for infinitival `to`, `locative_goal_preposition`
for spatial-goal `to`) instead of minting rule-named duplicate 1-word aliases
or duplicating the same role across categories. Treat a run of literals
expressing an idiom as a review flag. For example, “take home” can express
retention in a proceeds question. The [lexicon](glossary.md#lexicon) can identify the complete
phrase and the same rule can accept “keep” or “retain”. When a word also
has an independent meaning, check which participant, object, or other
evidence licenses the intended reading.

Test the original wording, a [paraphrase](glossary.md#paraphrase) that produces the same evidence,
and a nearby wording where that inference would be wrong.

Apply the same review to [expanded notation](calculations.md#keeping-language-visible).
Inspect `lint --notation` for nested fragments, every alternative and term
spelling. Gate new content by category and keep formal symbols in their
typed dimension or model. The compiler rejects unclassified language in
every expansion. Check the planned and reader-only alternatives separately.
Extract reusable conditions as declarations and check them alone, on
both sides of the host and with a competing supplier. Verify a lexical
substitution and a near miss, then check the original source range, unit,
owner and question scope across equivalent mathematical spellings.

Run `rulekit --project projects/curated lint --grammar-roles` when reviewing
person, agreement or article changes. Separate speaker and addressee
anchors from references requiring an [antecedent](glossary.md#antecedent). Contrast a named target
with a compatible pronoun, a second candidate, a changed owner and a
missing antecedent. Check the proof's selected evidence as well as its
value. Repeat with both orders of a local condition where supported.
For articles, check introduction, unique reference and any generic or
per-unit reading separately. License omission at the specific grammatical
position only after testing nearby cases where it would lose information.
Verify generation and reading independently. See the
[calculation role contract](calculations.md#grammatical-roles-and-reference).

Use the [shared role declarations](../packs/core-english/categories/grammatical-roles.yaml)
for closed article and pronoun positions. Keep an open category [slot](glossary.md#token-span-and-slot) when
the rule needs an entity or other productive argument. Review the audit's
`unclassified` positions, grouping shared YAML declarations by file and line
while checking each expanded form separately. Inspect `optional_groups`,
`independently_optional`, the complete alternatives and the captured slot's
[obligations](glossary.md#obligation). Test a competing [determiner](glossary.md#determiner) as well as omission. For a rate,
check that changing the spoken onset preserves the denominator and that a
missing period stays missing. Check the actual pronoun targets in the trace
even when two readings would return the same number. The
[ordinary role tests](../tests/test_ordinary_grammatical_roles.py) check the
curated inventory, including unplanned notation alternatives.

### Reviewing lint findings

Run `python -m rulekit.validation.packs` to see each finding once with all
affected projects. CI rejects warnings and errors independently for each
project. Do not close a warning by extending a [lexical](glossary.md#lexicon) licence without
evidence, adding a rule-ID exception or hiding the warning.

For a literal alternation, compare the proposed category's actual members
and the premise or ask specificity before and after. Check the selected
reading, its consumed units, the emitted evidence and neighbouring declines.
When an exact grammatical choice must keep literal ranking, pin it to a
[surface-only](glossary.md#surface-only) category. Bind the form if it carries tense. Verify that an
operator abbreviation resolves to the same operation as its full spelling.

For partial verb membership, decide whether the licence belongs to the
[lemma](glossary.md#lemma) or to particular forms. Compare the compiled surface and [sub-sense](glossary.md#sub-sense)
maps before and after, then exercise the reader and generator. Check
agreement, finite clauses, [participles](glossary.md#participle), [condensed](glossary.md#condensation) [auxiliaries](glossary.md#auxiliary), [complements](glossary.md#complement)
and participant roles. Include both admission and exclusion tests for
categories that own a construction or block a fallback [projection](glossary.md#recall-and-projection).

## Reviewing negative category exclusions

Use `slot_not_category` sparingly, and prefer generic grammatical or
structural exclusions over domain-specific blocklists.

When a [slot](glossary.md#token-span-and-slot) admits invalid fillers (for example, activities or events inside a
physical container slot), first check whether the slot should carry a positive
category (such as `containable_quantity_object` or `inventory_item`) or a
category-owned `selectional_roles` frame via `verb_roles_compatible`. Positive
categories define the licensed class once in the vocabulary and automatically
exclude unrelated domains without rule-local whack-a-mole blocklists.

Reserve `slot_not_category` for broad, reusable grammatical boundaries that
apply across an otherwise open slot — for example, excluding
`many_incompatible_noun` after `as many`, excluding `prepositional_group_total_marker`
in a bare sentence-initial slot, or keeping `intransitive_process_verb` out of
a [transitive](glossary.md#transitive) frame. Stacking narrow domain exclusions (such as excluding
individual activity or event subcategories one by one) is a review flag: replace
them with the positive category the construction actually licenses.

## Reviewing generation preferences

A `generation_where_examples` sentence is **positive evidence for the reader**.
For each preference, explain what legitimate reading would be lost by making
it mandatory. If the only available examples are mistakes, first check whether
the restriction belongs in the reader or the preference can be removed.

1. **Read the sentence before checking the match.** Invent a natural
   alternative outside the sampling preference. State what it asserts and
   what remains open. Check the actor, action, object, units, place and time
   together. A generated defect, a previously accepted review and a clean
   parse each need the same independent meaning check.
2. **Enforce semantic requirements in the reader.** Reuse category-owned
   [selectional roles](glossary.md#selectional-roles-and-frames) and agreement. When a construction needs an explicit
   sense, select its frame family and require a complete frame. Check the
   other senses of the verb and legitimate non-human participants. Keep
   typical settings, optional wording and stylistic parallels in generation.
   Before moving words to a narrower category, check [consumers](glossary.md#consumer) of direct
   membership. For example, a sampling preference for ornamental fish must
   preserve the explicit members used to total fish. Test the original
   question capability as well as the new preference.
3. **Demonstrate the contrast.** Pair an ordinary generated reading with a
   valid excluded reading for each preference. Isolate the changed role
   where possible. If one sentence covers several filters, justify each
   difference independently. A dog catching balls in a park [witnesses](glossary.md#witness) a
   preference for people. A butterfly buying energy units fails both the
   buyer and goods checks and belongs in negative regression tests.
4. **Check the actual facts and scope.** Supply the full declared context.
   Inspect the admitted fact at the target sentence and its participant,
   measure, time, place and reference bindings. Verify that removing or
   changing an anchor does not transfer a quantity, owner, clock or location.
   A frame may contribute only a site. A dependent relation may still need
   a standard. Neither licenses inventing a value to make an ask succeed.
5. **Verify both directions.** Retain defective sentences and single-role
   mutations as negative tests against the unsupported fact or commitment.
   A fallback reading can still be legitimate. Replay lint in each project
   needed to cover the affected pack and expanded template variants. Then
   [sample strict generation](#verifying-clean-generation) and inspect the
   text, including its surrounding sentences. Keep the review ledger intact.

[Lint](../src/rulekit/lint/checks.py) checks target position, admitted facts,
context length and fact minima, conflicts, and coverage of the actual filters.
It cannot establish real-world plausibility or prove that every fact belongs
to the right [referent](glossary.md#referent). Use the [example audit](generation-example-audit.md)
for worked distinctions and [regression tests](../tests/test_lint.py) for
the mechanical boundary.

### Checking quantity scales and linked choices

For a generated sentence, check both the individual words and the
relationships between them. The [worked contrasts](generation-example-audit.md#capacities-materials-and-activity-sites)
and [tests](../tests/test_scoped_generation_preferences.py) cover three cases.

1. **Identify what each number counts.** A size, number of packages,
   population, capacity and actual use each need their own source. A plural
   with a size alone leaves the number of packages open. Repeat the same
   numeral in two roles and check that each occurrence is accounted for once.
2. **Separate physical compatibility from customary scale.** Check the unit
   against the material and the kind of holder against its contents. Use
   `generation_quantities` for typical values. Test an explicitly stated
   unusual value and a missing or inconsistent operand separately.
3. **Sample related choices together.** Use `generation_profiles` when
   independently plausible [slots](glossary.md#token-span-and-slot) produce implausible combinations. Check
   every alternative, including industrial and non-human settings. A process
   may require water or fuel without making it part of the finished product.
   Confirm that the profile can actually be sampled. Retries can conceal a
   branch that has no surviving candidates.
4. **Trace each attachment.** Change or remove the observer, adopter,
   project, activity or place independently. Inspect the source fact,
   [predicate](glossary.md#predicate) and participants as well as the answer. An introductory
   activity can have a location without locating the subsequent order.
5. **Keep the checks executable.** Verify [deterministic](glossary.md#deterministic) samples across
   seeds, a meaningful alternative outside each preference, explicit locks
   and negative contrasts. Compilation checks individual numeric domains.
   Profile interactions, scope and plausibility need separate tests. Keep
   `generation_where_examples` for the reader contrasts checked by lint.

For a subset, a [complement](glossary.md#complement) or a schedule, identify the governing event,
population or interval before checking the arithmetic. Earlier stock cannot
enlarge the source of “of them”. A calendar upper bound can disprove a
duration without establishing the actual length of a month. Retain explicit
claims when a [consumer](glossary.md#consumer) needs them to diagnose a contradiction, such as an
impossible intersection. Check examples through the complete document
reader as well as strict generation. Clause splitting or an unrelated
[antecedent](glossary.md#antecedent) can change a locally successful reading.

## Verifying clean generation

Whenever a rule is added or changed, verify that it generates cleanly in strict
mode (`generate_candidate(..., generation_mode="strict")`) across multiple seeds,
not only that hand-written test sentences parse:

- **Clean round-trip**: every generative rule must realize with
  `target_status == "matched"`, `clean_reading == True`, and zero reader
  deficiencies (discharged subject, object, preposition, and pronoun
  [obligations](glossary.md#obligation)).
- **Review the occurrence that supplied the evidence.** Apply the same
  precedence as fact admission. When a premise survives more than once in
  one sentence, select its exact units. Replay the selection with its
  bindings, facts and surrounding sentences. An ambiguous selection cannot
  certify a premise.
- **Keep continuations and lists in scope.** A generated continuation
  needs an independently admitted governing clause. Check both clauses
  in order and account for every content unit without overlap. For lists,
  verify membership, count, qualifiers and the shared unit. Equal observations
  at different positions may describe distinct members. Repeating an
  individual cannot establish a second participant.
- **Check the source of an attachment.** Borrowed subjects, [predicates](glossary.md#predicate)
  and [antecedents](glossary.md#antecedent) belong to the governing clause. For a binding-only
  rule, require the exact event, preposition, grammatical links, object
  and resulting [semantic role](glossary.md#semantic-role). Test that changing or removing the
  attachment loses that relationship while preserving independent
  evidence. A fact elsewhere in the document cannot certify it.
  For a report, distinguish the observer from the reported population.
  For a list, verify each entry's surviving occurrence and price basis.
  Exercise a repeated reader, a missing header and an undeclared entry.
- **Inspect generated surfaces**: read several generated sentences directly to
  catch missing [determiners](glossary.md#determiner), subject–verb or tense mismatches across clauses,
  incompatible partitive/unit combinations, [selectional](glossary.md#selectional-roles-and-frames) mismatches, or
  degenerate zero values that a narrow unit test can miss.
- **Verify the surrounding story**. For a pronoun, remaining lot, time
  interval or comparison, read the generated context alongside the target.
  Check that each reference has a unique antecedent and that the quantities
  can coexist. Count individual packages for a pair, bound a subset by its
  population and check whole items after a fractional removal. Change the
  holder, account, activity or time window independently to test scope.
- **Replay a flagged example before resolving it**. Keep the reviewed text
  and [verdict](glossary.md#verdict) in the ledger, check the saved seed and fresh samples, and
  exercise a valid neighbour. A sampling defect can leave a reader valid.
  When a prior answer relied on an unsupported inference, keep a regression
  for the new [clarification](glossary.md#clarification) or decline and retire the original coverage
  through `resolve_review`. A regenerated example needs its own review.
- **Check shared templates and evidence separately.** A [slot](glossary.md#token-span-and-slot) in a template or
  YAML anchor can serve several readers. Compare the expanded rules and
  exercise the affected variants, including any with different [inflections](glossary.md#morphology-and-inflection) or
  context requirements. For a reviewed relation, inspect both reference
  identities, their [modifiers](glossary.md#modifier) and their source sentences. Two identical head
  nouns can name different subsets. An unresolved [comparative](glossary.md#comparative) can be a
  successful safety check without being a positive fact. Verify the missing
  standard and the absence of a fallback quantity before closing that report.
- **Keep reader-only fragments explicit.** Use contextual generation when a
  complete sentence supplies a verifiable host. Keep a fragment
  `generation: reader-only` when its scope cannot be demonstrated.
  For a joint total, supply an independent comparison identifying both
  participants. If the item is omitted, supply an ordered holding ratio
  identifying the resource as well. Verify the same measure, activity,
  period and two positive whole shares on replay. Reverse the roster
  without reversing the ratio. Remove the antecedent, supply a competing
  pair and try an impossible partition. Check that each control loses its
  support and a shorter reader cannot certify the missing clause.
- **Verify each question condition independently.** Check the intact
  document, then remove one condition while keeping the other sources in
  place. Separately disable the premise reader on the intact text. Compare
  the selected ask, ownership, scope, proof, assumptions and exact value.
  The same value may follow for different reasons. Change an actor, patient,
  population, site or time to test the boundary. Pin `local_sources` in
  a synthetic ask verification to check each source's reader, role, status,
  kind and text. A `shortened` document can specify its expected value
  with `without`. Omit the value when the shorter document must decline.
  Preserve old reviews until the replacement and its controls pass replay.
- **Certify a question-local inventory in its complete question.** Use
  `generation_context.question` to link the actual inventory to the ask.
  Check the admitted counts, holder and assumption flags. Remove the
  premise and separately disable its reader. Both controls must lose the
  answer. Test a competing location and a mixed population. Keep this
  evidence separate from standalone assertion coverage.
- **Keep exploration checks [deterministic](glossary.md#deterministic)**: when testing exploration probe
  selection on new or changed rules, pair `choose_exploration_target` with
  `generate_candidate` rather than mutating checked-in `exploration.jsonl`.
- **Explore new or changed [lexicon](glossary.md#lexicon) words via the MCP service**: when a word is
  added to or changed in the lexicon (senses, plurals, number, verb forms, or
  category memberships), use the RuleKit MCP explore tools
  ([authoring workbench](authoring-workbench.md#headless-mcp-service)) — `explore_word`
  (with `include_forms` and `include_memberships`), `explore_category`, `explore_rule`,
  `explore_graph`, and `explore_verify_use` — to inspect the category chains and
  rule positions it reaches, generate or check concrete uses against the ordinary
  reader, and catch unintended ambiguity, agreement conflicts, or category reach
  early.

### Personal reference changes

Identify the governing clause, participant roles and accessible [antecedents](glossary.md#antecedent)
before inspecting the answer. Keep form and [predicate](glossary.md#predicate) licences in the pack.
Require independent evidence for identity and for any distinction between
roles. Never infer a pronoun paradigm from the spelling of a name. Keep
speaker, group, nonpersonal and question-local evidence in their own scope.

Use [invented contrasts](../tests/test_participant_scope.py) that change
one role at a time. Compare an object with a [reflexive](glossary.md#reflexive-and-reciprocal), a [recipient](glossary.md#semantic-role) with a
[possessor](glossary.md#possessive-and-possessor), a shared subject with a new clause, and one possible antecedent
with two equally possible ones. Reverse the names. Check the actual reference
links and unresolved [obligations](glossary.md#obligation), the [deictic](glossary.md#deixis) journal, emitted facts and
answers. Check that a local graph can survive uncertainty about a name.
Run with and without tracing. Repeat with another round of [discourse](glossary.md#discourse)
resolution to check that an earlier commitment cannot manufacture a new
identity requirement for a possessor.

When extending personal reference, audit both the new eligible individuals
and the competing roles that still need context. Compare a name with a role,
two roles, a predicate description, an embedded recipient, a repeated
[indefinite](glossary.md#determiner) introduction and a definite continuation. Keep independent tests
of name recognition free of accidental rival antecedents and retain the
ambiguous version as a decline control. Check agreement separately from the
identity recovered by ordinary reading. In reviewed generation, compare
the projected source with the resolved question link and keep ambiguous
surfaces visible in exhaustive verification. Recheck the answer or decline
independently after a reference is resolved.

For unresolved [attribution](glossary.md#attribution), replace each ambiguous participant with each
eligible identity in invented examples. Compare the event, operation,
object, quantity, timing and source coverage before comparing results.
Equal numbers alone do not prove the same event. Keep actor-specific
questions unresolved when attribution is open. Contrast genuine subject
omission with an explicit ambiguous subject in each supported word order.
Inspect the matched rule IDs as well as the emitted facts. For a conditional
transfer, test an alternative giver, a missing or repeated earlier recipient,
reversed names and a changed question after confirmation. The original
discourse must never acquire the conditional identity.

For joint reference, distinguish required identity, required distinction
and permission to share. Preserve all mandatory evidence regardless of
discovery order. Compare the supported identities for each mention with
[exhaustive small invented cases](../tests/test_participant_assignment.py).
Check chains, branching trees, cycles, contradictory links and independent
components. Vary candidate ordering and each resource limit independently.
Require a complete [witness](glossary.md#witness) for the component and proof against every rival
before accepting a unique identity. A larger budget must preserve earlier
proved bindings. Count compatibility checks and search branches so a
regression can be reproduced independently of machine speed.

For shared reader changes compare full DEV
snapshots and the applicable semantic [projections](glossary.md#recall-and-projection), then replay saved reviews
against their original expectations.

### Lexical admission

Check each surface against the compiled dictionary and plural map first.
An inherited plural can already be active. Give each [lemma](glossary.md#lemma) one owner and
review the categories reached through its [inflections](glossary.md#morphology-and-inflection), including inherited
[polarity](glossary.md#polarity), agreement, attributes and personal reference eligibility. Retain
ambiguous readings until the premise selects one. Test the direct count,
an unsupported [projection](glossary.md#recall-and-projection), and a competing participant or time.

When withholding a surface, record its specific risk in the core [quarantine](glossary.md#quarantine).
Before release, check the approved inventories, generated examples, saved
reviews and the full synthetic suite. Compare complete DEV snapshots from
the original and candidate registries, including independent corpora for
shared vocabulary. Use [holdout](glossary.md#evaluation-firewall) deltas only for validation. The
[lexical admission controls](../tests/test_lexical_admission.py) cover
the compiler boundary and examples of these distinctions.

### Auditing open spans

Separate the ability to read a free [span](glossary.md#token-span-and-slot), the ability to sample it, and
the ability to prove a question from the sample. Keep examples synthetic.
Bound the [lexical](glossary.md#lexicon) parts in YAML and check that unseen phrases still read.
Use role bindings for explicit [antecedents](glossary.md#antecedent). A construction can discharge an
[obligation](glossary.md#obligation) only when the full match supplies its grammatical justification.
Test a changed participant, time, [polarity](glossary.md#polarity) or list count that would make
the corresponding inference invalid.

The [logic generation inventory](../tests/inventories/logic-generation.json)
pins the expected fact kind and number emitted by each premise. For asks
it records the answer kind and minimum support size for the tested plan.
The inventory must cover exactly the active rules in the pack. Reserve a
null size for an explicit [clarification](glossary.md#clarification) with all readings preserved and
none selected. An ambiguous reading needs a choice even if one
interpretation could already be proved. For each declared plan confirm the
reading explicitly and test its own minimal support, missing evidence
and reviewed replay. Keep the same question and change the evidence to
produce opposing [verdicts](glossary.md#verdict) where possible. Check that no choice or
impersonal wrapper creates a person observation. Review new [indefinite](glossary.md#determiner)
subjects against the [scope audit](deixis.md#indefinite-subject-audit).

For verbal asks test [quantification](glossary.md#quantifier), temporal perspective and recurrence
independently. Compare a simple assertion with a named occurrence, a
[progressive](glossary.md#aspect), a perfect, an explicit practice and a former practice. Change
the member, object, place, period and polarity one at a time. Verify that
the same proof preserves all restrictions across a quantified law and
its named instance. Test a real conflict in both orders as well as two
compatible facts at different times. Never infer a habit from the number
of sentences, an exceptionless law from a sample, or a missing participant
from the question. Check the [activity regressions](../tests/test_logic_habits.py)
and verify that confirmation leaves facts and [deictic](glossary.md#deixis) observations unchanged.

A characteristic attributed to a class does not establish it for any
particular member. Individual observations do not establish a class tendency.
Retain the full semantic and deictic scope through reading, reasoning,
generation and explanation. Test the same individual exception against a
generic claim and a strict [universal](glossary.md#existential-and-universal) in both sentence orders. Only the strict
case should conflict. Exercise the [generic evidence tests](../tests/test_logic_generics.py)
with inner and outer negation, explicit frequency, independent places and
periods, and project policies. Check for accidental instantiation, subclass
propagation, contraposition and quantitative conclusions. A generic marker
must never be lost inside a broad class or [predicate](glossary.md#predicate) span.

Ambiguity in one semantic dimension must preserve established evidence in
the others. Keep class scope, event scope, time, place, polarity and references
independent. A supported answer, an exception and an adjacent name provide no
authority to select a premise reading. Record each reading against its source
occurrence. Exercise replay after a question change, reject stale selections
after premise edits and verify the evidence again after [saturation](glossary.md#saturation).

Review every logic law, existential and generic emission in the
[class inventory](../tests/inventories/logic-class-scope.json). Require an
explicit scope contract for bare subjects, including relative and [disjunctive](glossary.md#conjunction-and-disjunction)
forms. Use [the bare plural controls](../tests/test_logic_bare_plurals.py) to
check that removing a marker preserves independent restrictions and adds no
synthetic participant, location or dated event. Check direct and embedded
asks with each supported reading, mismatched evidence and no evidence.
Use an explicit formal fixture for formal proofs. Keep ordinary-language
tests on the default policy. Verify a conflicting strict rule in both orders
without guessing a different reading to rescue the answer.

For a [coordinated](glossary.md#coordination) subject, review the [group inventory](../tests/inventories/group-scope.json).
Identify the bearer of each predicate and the grammatical or lexical evidence
for distribution before emitting a member fact. A subject list, universal
quantifier, plural agreement or question alone does not supply this evidence.
Verify the [group controls](../tests/test_group_distribution.py) with the same
roster in reverse order, a substituted member, a larger group and an unresolved
pronoun. Swap the place, time, activity and object independently. A [collective](glossary.md#collective-and-distributive)
must survive as such even through a follow-up rule or an explicit class reading.

For quantities, distinguish a whole, an amount per member and an equal allocation.
Test indivisible remainders, exact fractions, potentially overlapping ownership
and a comparison about other holders. Record which fact supports the answer.
Review generated allocations for meaningful units and feasible examples.
For ambiguous actions, replay each premise choice against both question choices
and confirm that removing the evidence leaves the question unchanged.

The [regression gate](../tests/test_logic_generation_scope.py) checks three
fixed seeds, verifies any additional fact sources and removes each supporting
sentence in turn. Verify the query after the whole story has been read.
Exercise [reviewed scenarios](../tests/test_ask_review_evidence.py) with
isolated replay records, including two different facts from one rule and
a pair of facts about different people that must fail to join.
Check [scope boundaries](../tests/test_logic_scope_boundaries.py) independently
of generation. Retire ungrammatical constructions and keep them as
negative controls. Preserve unsupported spans in the
[coverage report](validation.md#pack-generation-coverage) until they have
an independently verified realization or a justified context requirement.

## Regression comparisons

Where the change's reach warrants corpus comparisons:

1. Capture a baseline from a known code and registry state.
2. Apply the change and run the same complete slice.
3. Compare stable item identities and outcomes, not just aggregate scores.
4. Require **0 BROKE, 0 DECL→WRONG**: no correct answer becomes a decline or
   wrong answer, and no previously declined item becomes wrong.
5. Validate on DEV [holdout](glossary.md#evaluation-firewall) with **zero new wrongs**. Compare individual
   outcomes even when the raw disagreement count stays the same.
6. Review newly committed outcomes and expand synthetic boundaries as needed.

A comparison is meaningful only when corpus, slice, judging contract, and
registry [provenance](glossary.md#provenance) are known. A partial run cannot stand in for a complete
slice. Do not present a broad run followed by repairs as an uninterrupted
full-suite pass; report the actual checks performed.

Record owner-approved numeric discrepancies in the project's
`approved_dev_discrepancies` register with the evidence and approval date.
Apply the [exact approval criteria](corpora.md#approved-dev-gold-exceptions)
to each run and follow the [reporting requirements](#reporting-benchmark-disagreements).

When the interpretation depends on a recurring quantity, test the same
evidence with a per-period ask, a complete [span](glossary.md#token-span-and-slot) and a selected subset.
Check the source citations and multiplication in the proof. A competing
period or an unsupported date must leave the stated evidence visible
without assigning an answer scope. Change the approved scope while holding
the final number fixed and verify that the disagreement returns to review.

```sh
uv run pytest -q tests/test_composed_question_families.py
uv run rulekit --project projects/curated bench --slice suite
uv run rulekit --project projects/curated lint
uv run pytest -n 4 --dist=worksteal
uv run rulekit --project projects/gsm8k bench --slice dev-train --snapshot before.json
# Run the same command after the change, writing after.json.
uv run rulekit --project projects/gsm8k diff before.json after.json
uv run rulekit --project projects/gsm8k bench --slice dev-holdout
```

Use the snapshot-producing command before editing when a baseline is required.
The example test module is illustrative; select tests affected by the change.
The project instructions determine when broader testing is required.

## DEV/TEST firewall

GSM8K's `dev-train` and `dev-holdout` use complementary stable-hash partitions.
Tune on [DEV-train](glossary.md#evaluation-firewall). DEV holdout is a delta gate: do not tune to its individual
items. Official TEST is separately protected. Dataset-specific policies are
listed in the [corpus reference](corpora.md).

Protected TEST/generalization looks require separate explicit authorization.
They are aggregate-only and ledgered. Do not inspect protected rows or failure
items, run partial protected looks, or repeatedly evaluate a checkpoint as if
each evaluation were fresh evidence. The document browser must not expose
corpus files. An authorized TEST precision drop requires reverting the change,
even when DEV improved; the protected evaluation does not become a tuning set.

A DEV request opens only the declared training file. Authorization must
precede loading an aggregate-only slice. Local integrity checks may compare
opaque identities and scan for borrowed wording using the question column
alone, including rows whose answers the scorer would discard. Never emit
the matched text or expose it to the solver through these checks. [Projection](glossary.md#recall-and-projection)
integrity checks use inspectable splits only. Use invented data to exercise
the same paths in CI. See [skip policy and evidence](validation.md#data-dependent-checks-and-skip-reports).

Implementation: [firewall](../src/rulekit/harness/firewall.py),
[projection firewall](../src/rulekit/cli.py), and
[document-browser tests](../tests/test_server_doc_firewall.py).

## Independent evaluation

A [holdout](glossary.md#evaluation-firewall) from the same corpus can expose tuning overfit but cannot reveal a
construction absent from that entire corpus. Relevant cross-corpus comparisons
provide evidence from different authors and distributions. ASDiv, SVAMP, MAWPS,
and SciBench are answer-corpus gates; FOLIO also checks that arithmetic does
not commit numbers against logical questions.

Every evaluated corpus uses the same regression safety bar. SciBench supports
attempted numeric solutions; FOLIO's arithmetic-only project is expected to
make no numeric commitments. DIFG is a coverage inventory, not an independent
precision estimate. COGS and PMB have separate graph-scoring contracts.

Null controls matter. An arithmetic search that also reaches shuffled targets,
an always-yes answer on one-sided labels, or an always-decline engine scored
as correctly uncertain does not establish reasoning. Likewise, source examples
and contaminated calibration data cannot become an untouched holdout by being
renamed.

The underlying design lessons are described in
[Design constraints and failure modes](negative-results.md).
