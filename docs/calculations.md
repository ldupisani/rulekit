# Scoped calculations

The curated project opts into the calculations pack. A complete expression can
supply operands directly. A declaration gives the same kind of value a name or
an owner within one document. A later question selects an operation and a
target. Every solve starts with a fresh context.

| Input | Request | Result |
| --- | --- | --- |
| A rectangle has width 5 and length 12. | What is the diagonal of the rectangle? | 13 |
| The same statement | What is the width of the rectangle? | 5 |
| The list contains 3, 9, and 3. | What is the mode of the list? | 3 |
| The same statement | What is the mean of the list? | 5 |
| Let g(z) = z^2 + 4z. | What is the derivative of g? | 2z + 4 |
| The same statement | What is g(1)? | 5 |

A standalone question such as “What is the area of a rectangle if it has width
5 and length 12?” borrows the subject from the host question. The conditional
has its own character span, evidence and owner. It can be moved before the
request by spelling out the subject. “If a rectangle has width 5 and length
12, what is the area of it?” has the same result. A different shape cannot
donate the dimensions. Relative clauses can supply a property of the named
object. Quoted messages stay literal, including punctuation and math markup.

## Reading and scope

The [premise and ask rules](../packs/calculations/rules/values.yaml) use
`rulekit/rules@1`. Each rule owns a complete, bounded `syntax` span. The
[notation documents](../packs/calculations/values.yaml) supply reusable atoms,
fragments, source relationships and generation plans. The
[migration audit](calculation-migration.md) lists each family and its
neighbouring readers.

The ordinary sentence splitter preserves quoted payloads. It recognises
each declaration independently and checks the final question for one
licensed attachment. A typed match must consume its complete span.
Ordinary rule competition, fact admission and ask selection determine
what can be used. Only the selected question can own a local premise.

For example, `calculation/sequence` gives “The list contains 3, 9, and 3”
one source span. Both “What is the mean?” and “What is the mean of the
list?” use it. The former uses the existing list-statistic reader. Two
competing lists leave the reference unresolved.

A shared lexical span marked `overlapping: true` retains the ordinary
observations and their provenance. A typed description of a population,
physical profile, magnitude or journey cannot supply a second copy of
the quantity. A unit quote and an existing rectangle measurement use
their native Price and BatchEvidence facts. Two anonymous side lengths
alone cannot establish which side is the width.

| Declaration | Interpretation |
| --- | --- |
| `terms` | Map spelling alternatives to a role value. A leading exclamation mark on a spelling requires exact case, as for a molarity symbol. |
| `fragments` | Expand reusable, nonrecursive sequences with a dollar prefix. A vertical bar separates alternatives. |
| `match.sentence` with `syntax` | Bind one complete statement and emit a declaration with source offsets. |
| `match.question` with `syntax` | Bind a request to an operation. A leading plus followed by a space requires context. A field followed by an equals sign supplies a fixed role. |
| `sources` | List the licensed statement kinds. Nested lists separate contexts which cannot be combined, such as a loan and a savings plan. |
| `antecedents` | Require exactly one prior declaration of the indicated kind for a dependent clause. |
| `shapes` | Restrict dimension roles by shape. The property engine supplies formulas. |
| `conventions` and `clarifications` | Label modelling choices for the answer or request a selection bound to the current question. |

A field followed by a colon names a typed operand, as in `amount:num`,
`text:quoted` or `unit:@length_unit`. An at sign refers to an existing
lexicon category. Repeated fields in a production must agree. A required
statement, a controlled subject and a formula parameter have different
roles. A missing supplier, conflicting values or repeated definitions can
block the calculation even if one candidate seems plausible.

Only the question that owns an attached declaration can use it. Literal
arguments remain in the question frame. A proposed payment plan describes
the calculation to perform. It establishes no completed transaction.
Named values remain local to the current document. Arbitrary interleaving
of unrelated English narratives and formal declarations is outside the
supported grammar.

## Operations and boundaries

| Family | Supported scope and limits |
| --- | --- |
| Geometry and motion | Named axes, shape properties and recall of the distance or duration of one measured event. Competing events require a unique reference. |
| Values and text | Numeric lists preserve multiplicity. Sets remove duplicates. Tied extrema return all candidates. A nonunique mode declines. Text occurrences use case-sensitive, non-overlapping matching. |
| Units and calendars | Compound speed converts both units. Temperatures use affine scales. Civil months and years require matching day numbers. Clock offsets record the day change. Bearings use a geographic frame. |
| Measurements | Physical formulas bind measurements to the object and interval. A stated molar mass belongs to the named sample. An age-based estimate requires a model. |
| Prices and schedules | A tax on the discounted price needs that discount. Ratios retain exact values where possible. A cent allocation illustrates one settlement convention and preserves the rounded payable total. |
| Finite reasoning | Probability records the assumed sample space. Truth evaluation needs a valuation. Classification enumerates at most ten variables. Frequency and inheritance exercises use explicit classroom models. |
| Symbolic reasoning | Sparse polynomials through degree 12, systems of at most six equations, selected elementary limits and series, finite groups and topology on carriers of up to 16 elements. |

The operand parser limits a sentence to 4,096 characters and 256 tokens,
with 96 tokens per production match. Expressions are parsed into bounded structures. The
evaluator never executes source text. Unsupported expressions, missing
units and out-of-scope operands decline. Supported structured answers retain
a display value alongside fields for collections, coordinates, bindings,
clock offsets or payment examples. The ordinary answer policy controls
assumptions. A clarification applies only to its original reading.

## Generation contracts

The [authoring plans](../packs/calculations/generation.yaml) supply typed
slot values to the same productions that read the resulting text. A plan
selects a request by its slots and fixed roles. Optional `select` entries
choose words already present in that production. `spelling` can change
capitalization only. `operation_fields` identifies which role distinguishes
operations within a family. Form identity includes the operation, syntax
and attachment. Changing an operand value preserves that identity.

```yaml
format: rulekit/notation@1
domains:
  small: [2, 4, 6]
  large: [11, 13, 15]
generation:
  statistics:
    - question: {action: mode}
      steps: [{sequence: {sequence: '@small, @large, @small'}}]
```

Each variable is sampled once per document. Use `@name:domain` for separate
draws from the same domain. Every entry in `steps` must name an admitted
declaration. The compiler checks context groups and antecedent order.
A `local` declaration is attached to the question and can borrow only its
licensed controller. The reader rebuilds the question frame on every run.
A removal control uses the zero-based `missing` index to drop one asserted
step after the full case commits. The same question, reader, form and
query must survive and the result must decline without a clarification.
A `clarification` plan may demonstrate a pending choice in ask-only mode.
Declare `prerequisites` by operation for inputs which must already be
present before asking for a choice. For example, a price per cubic meter
alone gives no edge length. A question about units is appropriate once
the edge length is known.

Use `relations` on a generation plan to compare roles of asserted steps.
The compiler checks each zero-based position and field name.

```yaml
- question: {action: gain}
  steps: [{change: {x: '@high', y: '@amount'}}]
  relations:
    - {relation: less, left: 0.x, right: 0.y}
```

`less` and `at_most` compare exact quantities. `same` and `different`
compare the reader's role values, and `subset` compares finite sets.
Shared variables must agree even when embedded in a formula.
These checks prune generation candidates. The ordinary consumer still
decides whether the resulting document supports the request.

Reviewed generation uses exact, replay-valid premise occurrences. The
compatibility report is computed on demand. A dependent step retains its
original antecedent and an independent extraction must replay on its own.
Removing one statement must change the commitment for an answerable result
to be labelled removal-minimal. A search bound can prevent a result even
when some untried combination would succeed. **Check reviewed evidence**
shows alternative sets of statements separately for a shared form. A cube
and a cylinder can each support a volume request. The form receives one
trial per seed and each trial identifies the exact sources used.

The pack generation audit in the [validation guide](validation.md) accepts
`--pack calculations`. It checks fresh declarations and the available
question modes, including deliberate declines and pending clarifications.
Use `--compositions` separately to check the live review ledger. The summary
reports missing sources, missing variations, repeated occurrences,
incompatible contexts, search limits and declines separately. A form with
multiple paths can be supported by one option while another awaits evidence.

### Reviewing calculation evidence

Run the following from the repository root.

```sh
uv run python -m rulekit.validation.generation_coverage --project projects/curated --worklist --json
uv run python -m rulekit.validation.generation_coverage --project projects/curated --compositions --json
```

The worklist is read-only. Its unit is one declaration with its rule,
spelling, bound roles and exact surrounding context. It keeps the links to
every question that uses the declaration. Review single statements first,
then pairs and triples of independent statements, then pairs and triples
with dependencies. A standalone statement may still impose constraints
such as a rate basis, date, named object or unit when combined.

Check each draft against the asserted facts. Require separate reviews for
the antecedent and its dependent. For example, “It accelerates at 4 m/s²”
needs its own preceding object. A mass stated for another object cannot
replace that context. A local condition stays attached to its owner.
Equality in a split is explicit only when the wording supplies it.

Generate from validated premises and determine the expected outcome
independently. `verified_composition_review` in
[ask verification](../src/rulekit/generation/ask_verification.py) takes
that expectation, including exact or structured results and assumptions.
It returns an unjudged draft. Saving a positive verdict requires a separate
decision. The recorded verification follows the ordered source IDs, form,
document, proof, removal outcomes and fallback readers. Replacing or
withdrawing a linked source invalidates that verification. Removing an
explicit condition can leave the number unchanged while introducing an
assumption. Record that distinction. An alternative reader returning the
same number under a different scope earns no additional validation.

## Verification

Each calculation family has paired bindings in the calculations section of
the curated ask coverage inventory. The tests generate the primary request
and a second use of each statement, check the winning reader and proof,
then remove the supplier. The coverage inventory is test input only. The Designer
samples the declared generation plans independently. Inspect individual readings in Analyze,
including their question frames and assumptions.

Run `pytest -q tests/test_calculation_scope.py tests/test_calculation_generation.py`
for paired uses, boundaries, generation, scoped replay and Designer checks.
The inventory gate in `tests/test_premise_ask_coverage.py` checks that every
calculation family is represented. A passing example certifies its tested
variation only.
