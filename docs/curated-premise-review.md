# Curated premise review

The review covered 968 distinct [premise rules](glossary.md#premise-rule-and-ask-rule) in the
[curated review history](../projects/curated/generation/reviews.jsonl).
The 697 positive examples were replayed with their original context. Each of
the 271 flagged examples was assigned to one batch by its primary defect.
Several examples had more than one defect.

| Batch | Flagged | Decision |
| --- | ---: | --- |
| 1. Agreement and noun phrases | 27 | Check subject, verb and count agreement. Give generated singular objects a [determiner](glossary.md#determiner) and [passive](glossary.md#passive-voice) verbs a [participle](glossary.md#participle). |
| 2. [Antecedents](glossary.md#antecedent) and context | 19 | Generate the preceding debt, stock, activity or comparison when it supplies a required reference. Preserve speaker, owner, unit and time. |
| 3. Quantities and fractions | 29 | Sample positive, usable amounts. Check whole-item shares, compatible periods and the distinction between a currency offset and a multiplier. |
| 4. Materials, vessels and units | 53 | Sample compatible materials and containers together. Preserve the distinction between the amount of a substance, a package count and a per-package price. |
| 5. Actions and comparisons | 47 | Check every operand against the applicable verb frame. Keep comparison standards separate and diagnose an absent standard. |
| 6. Identity, time and place | 46 | Keep qualifiers with their heads and separate successive jobs, phases and locations. Apply customary values to sampling. |
| 7. Multi-clause and cross-pack readings | 50 | Check the facts for each clause, including logical evidence. Protect indexed populations and keep intentions distinct from completed events. |

## What counts as evidence

Follow the [generation checks](methodology.md#verifying-clean-generation).
Read the saved example again, inspect the generated text and examine each
fact and its source. An awkward sample can expose a generation problem even
when its original reading is legitimate. An unsupported reading needs a
negative test at the fact or answer it would otherwise license.

* **An explicit overlap stays readable.** A generated subset can use colour
  and size. If the text says that some green marbles are also blue, the
  reader must keep both descriptions for a later intersection question.
* **A pronoun does not supply an object.** With one previously measured jug,
  a spill “in it” identifies the jug. With two candidate vessels, the
  reference remains open. A relative sale quote likewise needs one adjacent
  unit cost before its object can be identified.
* **A comparison needs the right activity.** A farmer grows 10 apples,
  4 fewer oranges and twice as many pears as oranges. The evidence supports
  12 pears. Buying the apples, changing the grower or introducing a second
  possible starting quantity removes the unique standard. The cultivation
  frame checks all crops, including the item following “as”.
* **A numeric label belongs to its population.** An indexed batch keeps its
  label. A prose reader cannot discard the number and add an unrelated
  logical assertion from the remaining words.

## Interpreting the review history

The original [verdicts](glossary.md#verdict) and examples remain in the ledger. Each of 270
resolutions links to a new, separately reviewed strict example with its own
bindings, context and facts. Each replacement was replayed after saving.
The original seed and three additional seeds were exercised for each target.

The remaining resolution concerns `arithmetic/dangling-comparative-relation`.
“The board was 6 inches wider” leaves the standard unspecified. The reader
must retain the missing [obligation](glossary.md#obligation), emit no relation and decline a request
for absolute width. This is a diagnostic control. It has no positive fact
validation. See the [regression tests](../tests/test_curated_premise_reconciliation.py).
