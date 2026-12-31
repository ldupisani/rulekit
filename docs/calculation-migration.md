# Calculation migration audit

The baseline compared each planned request and its separate assertions in
curated with the typed grammar enabled and disabled. Seeds 17, 29 and 43
produced 571 distinct documents including 351 questions. Ten documents
retained an answer through an ordinary reader, all with equal values.
Equal values leave the proof, scope and ownership to be checked separately.

The original baseline covered 95 declaration kinds and 30 ask families.
The current table covers 98 declaration kinds and 31 ask families.
A plus joins admissible source kinds in one context. A slash separates
contexts. The same source can support multiple operations.

| Family | Declaration kinds | Existing capability or reason for a specialist |
| --- | --- | --- |
| geometry | dimensions + solid + legs + cube + cubeRate | Shared geometry properties and axis [recall](glossary.md#recall-and-projection). Preserve shape and dimension. |
| statistics | sequence | Share numeric lists with list-statistic. Require one list and preserve duplicates. |
| expression | binding | Local variable bindings and ordered operations require symbol identity. |
| relative | change | Share arithmetic. Keep direction and the original percentage base. |
| arrange | population + selection + seating | Existing [existential](glossary.md#existential-and-universal) counts overlap. Keep selection, distinctness and seating separate. |
| integer | [scalar](glossary.md#scalar) + pair | Number theory overlaps. A declared scalar or pair supplies the missing argument. |
| radix | numeral | Retain source and destination bases as separate roles. |
| rational | ratio + fraction | Keep written denominator and ratio order before reduction. |
| text | string | Preserve quoted payloads. Spelling and punctuation are part of the data. |
| civil | civil + interval | Reuse civil calendar arithmetic. Bind endpoints in the same calendar frame. |
| clock | clock | Distinguish clock points, durations and day offsets. |
| coordinates | point / globe | Separate geographic and Cartesian frames, including named endpoints. |
| conversion | magnitude | Existing conversion asks answer length examples. Share the unit table. |
| chemical | molecule + sample + molar / solution + solute + dilution + ideal | Use the chemistry mass catalogue. Bind concentration and dilution to one solution. |
| mechanical | body + motion + gravity + contact / work / energy / resistance + current | Use physics formulas. Resolve the measured object before joining readings. |
| physicalState | gasState + stateMeasurement + stateModel | Recall one sample's measurements. Require an explicit model scoped to that state for projection. |
| profile | profile + estimate + intensity | Axis recall overlaps existing measurements. Require an explicit estimation model. |
| pace | run | Retain the measured run and both units of the rate. |
| finance | trade / growth / payment + discountRate / balance + deposit + interest / loan + payments / assetCost + salvage + lifespan / fixed + margin + business | Keep nominal and effective rates, timing and the investment horizon distinct. |
| invoice | bill + discount + tax + tip + split + servicePlan | Share discount arithmetic and preserve net basis and split assumptions. |
| measured | journey + fare / site + surfaceRate + perimeterRate / cube + cubeRate | Reuse dimensions and unit conversion. Existing distance pricing overlaps. |
| scale | lot / recipe | Require the same measured resource and disclose proportional scaling. |
| sets | set | Finite carriers require nested sets and named members. |
| overlap | classCount + overlap / preference / exams | Check overlaps against both counts and distinguish totals from unions. |
| logic | logical + valuation | Keep [propositional](glossary.md#propositional) valuations separate from ordinary [discourse](glossary.md#discourse) assertions. |
| probability | probability / coin + independence / die / dice | Use the specified sample space and explicit independence. |
| frequency | prevalence + equilibrium + alleles / copies + count / parents + inheritance | Keep population, copy counts and inheritance models distinct. |
| groups | group / permutation | Retain finite carriers and element identity. |
| topology | topology + set | Retain a named universe and its open sets. |
| algebra | equation / system | Keep algebraic variables local and require a determined system. |
| calculus | function | Keep formal parameters local to the named function. |

## Migration checks

1. Record the selected reader and value for each document before changing ownership.
2. Preserve case-sensitive symbols, signed values, lists with duplicates,
   quoted payloads, source ranges and finite parse limits.
3. Require a real premise match with [provenance](glossary.md#provenance) for each typed assertion.
4. Select asks from the same registry as other questions. A conditional
   must use a complete admissible premise and retain the original host.
5. Resolve dependent operands against unique earlier evidence. Trace the
   decision and reject a missing, conflicting or repeated supplier.
6. Reuse arithmetic for aggregates, integer operations, charge adjustments,
   property evaluation, calendars and conversions. Specialist operations
   keep their domain constraints and exact values where defined.
7. Exercise generation, replay, reader removal and ordinary questions
   against the same statements. A matched value alone cannot establish
   equivalence. Include the proof, assumptions and source identities.

The migrated reader retained all 571 baseline reader and value pairs.
Removal checks cover count [recall](glossary.md#recall-and-projection), axis recall and unit conversion.
The ordinary price reader supplies both purchasing and invoice questions.
The focused tests also exercise wrong owners, reversed and repeated
[antecedents](glossary.md#antecedent), local attachments, conflicting lists and quoted punctuation.

## Retiring the notation exceptions

The later vocabulary audit found unclassified wording in 320 of 398
source patterns. It also found 74 term tables covered by exceptions.
The two counts overlap because several patterns use the same tables.
The compiler now checks every expanded alternative and rejects unknown
wording. The old exception list and its schema field were removed.
Use the [notation audit](calculations.md#keeping-language-visible) for the
current inventory, including alternatives without a generation plan.

Seven patterns had encoded a conditional as part of a question. They
now reuse statements about savings, recipes, lot prices, running, set
overlap, event probability and allele frequency. A condition keeps its
hypothetical status even when the same statement can be asserted on its
own. The [scope tests](../tests/test_notation_inventory.py) check both
orders, competing evidence, missing context and the original text [spans](glossary.md#token-span-and-slot).

The migration replay used two syntax examples per original expansion.
Of 1,808 examples, 1,784 preserved the operand fields and 16 moved the
condition into local evidence. Eight malformed [ordinal](glossary.md#cardinal-and-ordinal) examples were
rejected and replayed with the correct suffix. A separate end-to-end
replay at seed 17 preserved the reader, answer and assumptions for all
159 previously answerable generated forms. The two [clarification](glossary.md#clarification) forms
were outside that answer comparison.
