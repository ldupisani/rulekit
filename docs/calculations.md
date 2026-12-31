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
has its own character [span](glossary.md#token-span-and-slot), evidence and owner. It can be moved before the
request by spelling out the subject. “If a rectangle has width 5 and length
12, what is the area of it?” has the same result. A different shape cannot
donate the dimensions. [Relative clauses](glossary.md#relative-clause) can supply a property of the named
object. Quoted messages stay literal, including punctuation and math markup.

## Reading and scope

The [premise and ask rules](../packs/calculations/rules/values.yaml) use
`rulekit/rules@1`. Each rule owns a complete, bounded `syntax` [span](glossary.md#token-span-and-slot). The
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

A shared [lexical](glossary.md#lexicon) span marked `overlapping: true` retains the ordinary
observations and their [provenance](glossary.md#provenance). A typed description of a population,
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
| `coordinations` | List the ordered declaration kinds that may share one question-local condition. |
| `antecedents` | Require exactly one prior declaration of the indicated kind for a dependent clause. |
| `shapes` | Restrict dimension roles by shape. The property engine supplies formulas. |
| `conventions` and `clarifications` | Label modelling choices for the answer or request a selection bound to the current question. |

A field followed by a colon names a typed operand, as in `amount:num`,
`text:quoted` or `unit:@length_unit`. An at sign refers to an existing
lexicon category. Repeated fields in a production must agree. A required
statement, a controlled subject and a formula parameter have different
roles. A missing supplier, conflicting values or repeated definitions can
block the calculation even if one candidate seems plausible.

Use `num` for a potentially signed decimal and `unsigned` when the
grammar requires an unmarked magnitude. Both accept zero. An explicit
plus or minus sign needs a production that can interpret the sign.
Check physical bounds and reference axes in the [consumer](glossary.md#consumer).

Use a declaration for evidence that could stand alone. For example,
“You run 6 km in 30 minutes” supplies the same distance and duration before
a question, after a conditional marker, or before a comma and the host.
The host can ask for pace or average speed. The source range belongs to
the run in all three readings.

A complete statement has first claim on commas in a quoted value, set,
series or formula. For a question such as “If set A has 8 elements, set B
has 7, and 3 are in both, how many are in A union B?”, the
[scope declaration](../packs/calculations/scope.yaml) licenses two
`classCount` occurrences followed by one `overlap`. Each owns its own
span and hypothetical fact. The initial declaration must be complete.
The [coordinated](glossary.md#coordination) continuations can use the explicitly marked [elliptical](glossary.md#ellipsis)
forms. A standalone “3 are in both” establishes no overlap. Two
different labels and a feasible intersection are still required.
Use an ordered list under `local` in a generation plan to exercise all
three sources. A single declaration still uses a mapping.

Only the question that owns an attached declaration can use it. Literal
arguments remain in the question frame. A proposed payment plan describes
the calculation to perform. It establishes no completed transaction.
Named values remain local to the current document. Arbitrary interleaving
of unrelated English narratives and formal declarations is outside the
supported grammar.

## Keeping language visible

Inspect a rule in Designer Explore or export its expanded alternatives with
`rulekit --project projects/curated lint --notation`. Each row identifies
the reader, original pattern, component roles, fragment path, term
spellings, [antecedent](glossary.md#antecedent) and whether a generation plan selects this expansion.
An expansion is a possible reading. Use Explore's verification on a
complete example to see which component actually matched.

* Put content words in the [lexicon](glossary.md#lexicon). Use `@volume_constraint` to require a
  category without capturing a value. Use `action:@physical_state_quantity`
  to retain the matching noun. A `preferred_gates` entry can choose an
  existing member for generation without restricting the reader.
* A `term_categories` entry checks every spelling against its lexical
  category. For instance, the [state grammar](../packs/calculations/states.yaml)
  maps both ideal and perfect to one model role. The equation uses a separate
  formal operand. The words do not become mathematical symbols.
* The [grammatical skeleton](../packs/calculations/language.yaml) declares
  closed markers by role. Compilation checks their senses or [copular](glossary.md#copula)
  memberships and rejects unused fragments and unclassified language.
* A tilde selects the exact surfaces of a category. For example,
  `~termination_present` accepts the singular present verb in “the event
  ends”. Its noun [homograph](glossary.md#homograph) and other [inflections](glossary.md#morphology-and-inflection) give no additional
  matches. Use an at sign when ordinary category and [lemma](glossary.md#lemma) matching is
  wanted. Both appear as category uses in Explore.
* For a term table with several parts of speech, declare its categories
  as a list. Each lexical alternative must belong to at least one of
  them, directly or through a declared noun plural. Keep articles and
  links in the enclosing syntax. `structural_terms` can map a registered
  marker to its function. Declare tables used inside an expression or
  to render an answer in `operation_terms`. The inventory distinguishes
  these dependencies from [slots](glossary.md#token-span-and-slot) matched directly in the input. Unused
  lexical tables fail compilation. A fixed numeric gate such as
  `~repetitions.2` uses a `number_terms` table checked against the ordinary
  number or multiplier registry. `letter_terms` accept individual letters only.
  `ordinal_endings` supplies the suffix of a numeric [ordinal](glossary.md#cardinal-and-ordinal), with
  two-digit endings taking precedence.
* A case-sensitive term must bind through `unit_symbols` to a physical
  unit that declares this exact symbol. An English alias remains lexical
  even if another alternative in its table is a symbol. Typesetting does
  not authorize a new alias or a missing model.
* Compilation rejects unclassified wording after expansion. Test both
  the planned and reader-only alternatives. The
  [inventory test](../tests/test_notation_inventory.py) checks isolated
  syntax [witnesses](glossary.md#witness) and mutations. Complete document tests establish
  owner, model, scope and answer separately.

### Grammatical roles and reference

Use `rulekit --project projects/curated lint --grammar-roles` to inspect
ordinary match positions and expanded calculation patterns together. The
report includes alternatives without generation plans. For a closed
nonparticipant marker, use `^marker.NAME` from the
[shared role table](../packs/core-english/categories/grammatical-roles.yaml).
For example, the hypothesis fragment uses `^marker.clause_link`, while a
geometry condition uses `^marker.controlled_subject`. The compiler checks
the licensed vocabulary in every fragment expansion and rejects bare
pronouns. These markers never set `actor` or introduce an [antecedent](glossary.md#antecedent).
Source, controller, owner and model checks still apply. [Definite](glossary.md#determiner) references
with an explicit supplier continue to use `^reference` or `^backref`.
The review identity uses expanded surfaces so marker renaming alone
preserves it.

The [language document](../packs/calculations/language.yaml) pairs subject
and [possessive](glossary.md#possessive-and-possessor) forms for direct participants. In the following fragment the
suffix on the subject selects a default for generation. The reader binds
the participant it actually encounters.

```yaml
- '+ how much will ^subject.speaker ~possession_base action=savings requires=deposit'
```

* `^subject.speaker` can bind the speaker, the addressee, a single name,
  a definite singular person such as “the teacher”, or a licensed pronoun.
  `^possessive.addressee` accepts possessive forms, including “Mary’s”.
  Each production has at most one personal position. The position binds
  `actor` for the declaration or request. The compiler reserves this field.
* `^present.saving_base` immediately follows a subject. The category
  supplies the base verb and the [lexicon](glossary.md#lexicon) supplies its singular [inflection](glossary.md#morphology-and-inflection).
  Thus “I save” and “Mary saves” agree. A [modal](glossary.md#modal) already licenses the base
  form in “How much will Mary have?”.
* `^indefinite` accepts either indefinite article on input. Generation uses
  the same spoken-onset choice as ordinary fillers, including numeric
  amounts. `^definite` requires the definite article. `^description` allows
  either kind. The reading retains the observed definiteness.
* `^reference.sequence` requires a definite description with one compatible
  sequence in scope. `^backref.sequence` also checks number against
  `^definite.singular` or `^definite.plural` on the source. A list supports
  “its mean” and numbers support “their mean”. Only dependent requests may
  reference a declared supplier.
* An optional role such as `^definite?` needs an entry in
  `article_omissions` for the exact next component after fragment expansion.
  “Find area of rectangle ABC” can omit two articles. “The mean of list”
  cannot drop the article identifying the list. Omission is recorded on the
  following unit and never establishes a missing label or antecedent.

For example, “Mary saves $37 per month at 0 percent annual interest for
3 years. How much will she have?” yields $1,332. A second compatible
saver leaves “she” unresolved. Asking for Mary by name still selects
Mary's schedule. A local condition about another saver cannot be ignored.
See “Participant identity” in [Reference resolution](deixis.md) and the
[contrast tests](../tests/test_calculation_grammar_roles.py).

## Physical measurements and models

“Sample A contains 2 mol of methane gas. Its temperature is 20 °C.
Sample A occupies 5 L.” supplies three measurements. “What is the
temperature of sample A in kelvin?” gives 293.15 K. “What is the
pressure of sample A?” declines until a relationship is supplied.
Adding “Use PV=nRT.” licenses the ideal gas law for this state. Asking
“What is the pressure of sample A using the ideal gas law?” supplies
that licence only inside the question. Either way, the answer is about
975 kPa. A measured value can be recalled without assuming a model.

The [state rules](../packs/calculations/rules/states.yaml) require one
sample and one state. A dependent measurement or model needs its preceding
sample. Different owners, incompatible substances, repeated quantities,
nonpositive absolute values and missing operands block [projection](glossary.md#recall-and-projection). A
hypothetical state cannot absorb measurements from independent assertions.
One complete conditional can appear before or after its host question.
The [consumer](glossary.md#consumer) can isolate any one of pressure, volume, amount or absolute
temperature. It does not infer ideality from a material name or gas phase.

The bounded reader tries the original text before [lexical](glossary.md#lexicon) transcription.
For instance, `5 dm³`, `5 dm^3` and `$5 \mathrm{dm}^{3}$` retain
their separate source ranges and denote the same volume. It recognises
selected single-dollar math [spans](glossary.md#token-span-and-slot), numeric subscripts and superscripts,
products, quotients and grouped expressions. Formula variables are
case-sensitive. `$P=\frac{nRT}{V}$` must reduce to a declared equation.
Expression parsing allows at most 64 tokens after splitting known variables.
Unknown commands, unsupported relationships and unbound symbols cannot
supply a model. Quoted operands and money keep their ordinary meaning.

[Physics](../packs/physics/states.yaml) declares dimensions, powers,
exact scales, constants and relations. The prefix scales with the power,
so a cubic decimeter is one thousandth of a cubic meter. Absolute
temperatures reuse the [affine](glossary.md#affine) conversion table.
[Chemistry](../packs/chemistry/elements.yaml) supplies formula identities
and phase symbols. Mechanical pressure uses a separate body and contact
reading. The short construction records uniform normal application as an
assumption. Explicit contact evidence supplies it directly.

## Symbolic calculations

The reader establishes the subject, reference time, units, requested quantity
and licensed model before invoking [the algebra adapter](../src/rulekit/kernel/calculations/adapter.py).
A formula does not authorize a join between two samples. The same mathematical
symbol in another declaration has no persistent binding.

| Evidence | Question | Result |
| --- | --- | --- |
| A car has a mass of 4 kg. Its kinetic energy is 0.05 kJ. | What is its speed? | 5 m/s |
| The same statements | What is the velocity of the car? | Decline. Energy leaves the direction unknown. |
| The height of the stone in meters after u seconds is 16u − 4u². | When is the stone 12 meters high? | 1 s and 3 s |
| The same statement | When is it descending through 12 meters? | 3 s |
| The same statement | When is it 12 meters high after 1 second? | 3 s |

The [kinetic relationship](../packs/calculations/measurements.yaml) uses
positive mass, nonnegative kinetic energy and speed. It applies to one
translational state. The [consumer](glossary.md#consumer) converts compatible measurements to the
declared canonical units, isolates the requested variable and checks the
rearrangement against the verified roots. Zero energy gives zero speed for
positive mass. Zero speed and zero energy leave the mass undetermined.

In a motion declaration, “It moves at 8 m/s” supplies a speed for one
earlier body. The unsigned magnitude supports kinetic energy. It leaves
the direction of velocity and momentum unknown. “Its velocity along the
y axis is −8 m/s” supplies a signed component. An axis in the question
must match the stated axis and cannot fill a missing one. A component
alone leaves transverse motion open, so it answers only a question about
that component. “It moves at −8 m/s along the y-axis”
also identifies the path, so the speed is 8 m/s. A change in velocity
over an interval does not select an instantaneous state.

Height questions require an explicit function in meters over elapsed seconds.
A launch can establish an [antecedent](glossary.md#antecedent) but supplies no trajectory, gravitational
constant or initial speed. A [possessive](glossary.md#possessive-and-possessor) pronoun needs a unique earlier body,
including when a conditional statement is written inside the question.
Elapsed time starts at zero. “After” is strict. Rising and falling require
a positive and negative derivative respectively. At a turning point neither
direction applies. The reader retains every admissible time unless a
qualifier selects a subset.

Generation uses the unit names declared for the axes, as in “in meters
after t seconds”, and keeps numerical measurements such as “8 m/s”
compact. The reader also accepts “in m after t s”. The same reviewed
height law can supply an unrestricted, first or descending crossing.
Each question retains its own selection criteria and verification.

The [worker](../src/rulekit/kernel/calculations/_worker.py) constructs SymPy
objects from validated arithmetic trees, declared single-letter symbols and
exact integer pairs. It receives no source prose, Python expressions or raw
LaTeX. The original operations cover finite real linear and quadratic
solutions, square linear systems of up to six variables and polynomial
calculus through degree 12. A rational equation must reduce to a supported numerator. Every candidate
is checked against the original equation and all original denominator
restrictions. Inconsistent systems, free variables in numerical results,
unverified branches and exceeded budgets produce a decline. Parameterized
polynomial rearrangements and the existing elementary series and limits keep
their dedicated readers.

Each uncached request runs in an isolated Python process with a 12-second
wall deadline, a four-second CPU limit where available and a 512 MiB address
space limit on Linux. A bounded cache holds pure mathematical results.
Subject resolution, question ownership and proof sources are rebuilt for
each reading. Only the adapter invokes SymPy.

Designer shows the exact result alongside a finite approximation when
needed. The API keeps [scalar](glossary.md#scalar) `value` and `exact_value` separate. A radical
such as `10*sqrt(3)/3` is an exact spelling. The optional `answer.symbolic`
record preserves the full solution list, units, substitutions, restrictions
and simultaneous bindings. The expanded proof links these steps to the
terminal calculation's evidence. Reviews pin the evidence chain and compare
the symbolic record independently when it was present at review time.

## Scoped mathematical objects

A [declaration](../packs/calculations/rules/mathematics.yaml) introduces
an object or condition. A question selects an operation and identifies its
inputs. The declaration can be used again by a different question. For example,
given “Let M = [[4,1],[1,4]].”, the determinant is 15, the rank is 2, and
the eigenvalues are 3 and 5 with multiplicity one each.

The [scope resolver](../src/rulekit/kernel/calculations/scope.py) binds
objects before expressions cross the worker boundary. The ordinary deictic
journal records the candidates. Names are case-sensitive. Two definitions
of the requested function leave the reading unresolved. With distinct
functions, each argument list binds its own variables. For “Let f(t) = t².
Let g(t) = t + 1.”, asking for f(3) cites only f. Asking for f(g(3)) cites
both declarations and returns 16. A local condition cannot be discarded
to force a match.

| Evidence | Question or operation | Required checks |
| --- | --- | --- |
| Real variable and optional sign | Principal square root of its square | An unrestricted real gives an absolute value. A conditional sign belongs only to that question. |
| Equation | Solve over the reals, integers or complex numbers, check a substitution, select a signed root | Explicit domains allow bounded polynomial roots through degree six. Recheck original denominators. A symbolic linear coefficient needs zero and nonzero cases. |
| Function | Compose, transform, differentiate, integrate, take a limit, query a sign or evaluate a gradient | Use declared parameters and their order, retain excluded points and compare both one-sided limits. Trigonometric arguments use radians. |
| Matrix or Cartesian field | Rank, determinant, inverse, spectrum, divergence, curl | Rational matrices have at most six rows and columns. Spectra use at most four of each. Inverses must pass both products and spectra must reconstruct the characteristic polynomial. Fields have three ordered components. |
| Circle and axis-parallel line, or two real intervals | Intersect, select a half-plane, take a union | Check both loci, endpoint inclusion and uniqueness of a restricted point. |
| Distribution, finite selection or implication | Moments, threshold probabilities, counts, necessity and possibility | Bind the score to the preceding fair trial, require positive normal spread, respect mandatory members and test countermodels. |
| Geometric sequence or series | Term, closed form, partial sum and infinite sum | Check the initial index and recurrence. Require convergence for an infinite series. |
| Differential law, causal signal or transfer function | First-order homogeneous linear initial-value problem, wave-equation check, unilateral Laplace transform, convergence region, poles and DC gain | Check residuals, initial data and transform region. The transform reader currently accepts real affine exponents. |
| Height law or ideal gas state | Peak over elapsed time, volume after heating | Check stationary time and interval endpoints. For heating, require fixed pressure and amount, one sample and a rising absolute temperature. |

An undefined point, a proven empty solution set and an unsupported operation
have different outcomes. For example, “Let f(t) = (t² − 4)/(t − 2).”
excludes 2 from the original domain. The result of f(2) is explicitly
undefined, while the two-sided limit is 4. An unresolved branch or
incomplete evidence produces a decline. Symbolic expressions are display
data. They never become input programs.

### Inspecting coverage

The Designer's **Generate → Ask Scenarios** selector includes
`ask/calculation-mathematics`, `ask/calculation-calculus` and
`ask/calculation-algebra`. Choose **Smallest answerable** to generate
the typed premises or **Answerable from validated premises** to require reviewed evidence.
The form details show the result type and mathematical check. Use
`GET /api/explore/mathematics` to inspect operation contracts, actual readers,
specializations and generated form IDs for the loaded project. A missing
generation plan is visible as an empty list. A question like “What is b(3)?”
can specialize function evaluation to a recurrence when the matching
declaration supplies that interpretation.

Choose **Check mathematical operations** to run a fresh trial per path
for the selected reader. The report separates the generated document,
compatible reviewed premises, the document built from those premises
and its independent verification. A path without separate premises checks
the fresh question itself. The audit runs on demand at
`GET /api/generation/mathematics?ask_id=ask/calculation-calculus&seed=17`.

The form ID describes the question surface. Within that form,
`generation_path` selects an operation and placement of evidence, such as
`term.declared`, `initialValue.declared` or `value.declared`. The question
remains a value request in all three. The compiler checks the proposed
declaration type. Only the ordinary reader resolves the symbol in the
document and decides which operation to execute. The generator compares
the result with `expected_operation` after reading. Named functions,
sequences and differential equations retain case-sensitive identities.
An equation can specialize a solve request to a conditional rearrangement.
The coefficient-zero branches must survive verification.

The optional `math_property` in [mathematical plans](../packs/calculations/mathematics.yaml)
restricts generated illustrations. It applies to the actual reviewed operand
before selection and to the reader's captured operands after generation.
The `polynomial` check uses the surviving degree after cancellation.
`removable_limit` requires a vanishing numerator and a simple denominator
zero at the requested point in a single polynomial quotient.
`elementary_series` requires a direct elementary function of its argument
centred at zero. `parametric_linear` requires a symbolic coefficient of
the target. These constraints grant no additional reading or assumptions.

Keep three checks distinct when extending this inventory.

1. Exercise the syntax and reject malformed or unbound expressions before
   calling the [adapter](../src/rulekit/kernel/calculations/adapter.py).
2. Give the operation a [contract](../src/rulekit/kernel/calculations/capabilities.py)
   and an independent test. Test a second question against the same statement,
   plus an ambiguous or incompatible case.
3. Generate through the [ordinary plans](../packs/calculations/mathematics.yaml).
   Review each premise in its original context and verify the exact result,
   linked occurrences, alternatives and removals for each selected example.
   A generated form alone carries no review approval.

## Operations and boundaries

| Family | Supported scope and limits |
| --- | --- |
| Geometry and motion | Named axes, shape properties and [recall](glossary.md#recall-and-projection) of the distance or duration of one measured event. Competing events require a unique reference. |
| Values and text | Numeric lists preserve multiplicity. Sets remove duplicates. Tied extrema return all candidates. A nonunique mode declines. Text occurrences use case-sensitive, non-overlapping matching. |
| Units and calendars | Compound speed converts both units. Temperatures use [affine](glossary.md#affine) scales. Civil months and years require matching day numbers. Clock offsets record the day change. Bearings use a geographic frame. |
| Measurements | Physical formulas bind measurements to the object and interval. A stated molar mass belongs to the named sample. An age-based estimate requires a model. |
| Prices and schedules | A tax on the discounted price needs that discount. Ratios retain exact values where possible. A cent allocation illustrates one settlement convention and preserves the rounded payable total. |
| Finite reasoning | Probability records the assumed sample space. Truth evaluation needs a valuation. Classification enumerates at most ten variables. Frequency and inheritance exercises use explicit classroom models. |
| Symbolic reasoning | Sparse polynomials through degree 12, systems of at most six equations, selected elementary limits and series, finite groups and topology on carriers of up to 16 elements. |

The operand parser limits a sentence to 4,096 characters and 256 [tokens](glossary.md#token-span-and-slot),
with 96 tokens per production match. Expressions are parsed into bounded structures. The
evaluator never executes source text. Unsupported expressions, missing
units and out-of-scope operands decline. Supported structured answers retain
a display value alongside fields for collections, coordinates, bindings,
clock offsets or payment examples. The ordinary answer policy controls
assumptions. A [clarification](glossary.md#clarification) applies only to its original reading.

## Generation contracts

The [authoring plans](../packs/calculations/generation.yaml) supply typed
[slot](glossary.md#token-span-and-slot) values to the same productions that read the resulting text. A plan
selects a request by its slots and fixed roles. Optional `select` entries
choose words already present in that production. `spelling` can change
capitalization only. `operation_fields` identifies which role distinguishes
operations within a family. Form identity includes the operation, syntax
and attachment. Changing an operand value preserves that identity.

Personal forms share one actor across a generated composition. For example,
`locked_bindings={"actor": "name:nora"}` on a speed request produces
“Nora runs …” and “Nora's average speed”. Reviewed suppliers must agree
on this binding. A generation default cannot supply a missing [discourse](glossary.md#discourse)
[antecedent](glossary.md#antecedent) when reading a user's sentence.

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
For several declarations under one condition, give `local` an ordered list.
For example, the overlap family can generate a union question with two
labelled sets and their intersection.

```yaml
- question: {action: union, first: A, second: B, requires: classCount}
  local:
    - classCount: {label: A, size: '@amount'}
    - classCount: {label: B, size: '@high'}
    - overlap: {intersection: '@small'}
```

The order must match a declared `coordinations` entry. Each generated
clause must be complete and share the enclosing condition. Each keeps
its own source range. The reader can also recognise the shorter “set B
has 7” in this [coordination](glossary.md#coordination). In isolation, the clause leaves the counted
object unspecified.

A removal control uses the zero-based `missing` index to drop one asserted
step after the full case commits. The same question, reader, form and
query must survive and the result must decline without a [clarification](glossary.md#clarification).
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
These checks prune generation candidates. The ordinary [consumer](glossary.md#consumer) still
decides whether the resulting document supports the request.

Use `contrasts` for deliberate variations within a single evidence path.
Each entry changes a sampled field of an asserted step by its zero-based
index. For a change from one value to another, the two endpoints can share
one draw to demonstrate a zero difference.

```yaml
- question: {action: delta}
  steps: [{change: {x: '@high', y: '@amount'}}]
  contrasts:
    unchanged: {0.y: '@high'}
    decrease: {0.x: '@amount', 0.y: '@high'}
```

The same productions, existing shared roles, question, local clauses and
relations must survive compilation. The worklist samples the ordinary path
and each contrast at every requested seed. Each resulting document still
has to pass the ordinary reader and the removal checks. A contrast label
does not provide an answer, a new reading or permission to reuse a review.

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
every question that uses the declaration. Start with unreviewed,
independent statements supporting the most distinct forms. Repeated seeds
do not add forms. Review the original context before its dependents, then
verify complete documents independently. A standalone statement may still impose constraints
such as a rate basis, date, named object or unit when combined.

Check each draft against the asserted facts. Require separate reviews for
the [antecedent](glossary.md#antecedent) and its dependent. For example, “It accelerates at 4 m/s²”
needs its own preceding object. A mass stated for another object cannot
replace that context. A local condition stays attached to its owner.
Equality in a split is explicit only when the wording supplies it.

Generate from validated premises and determine the expected outcome
independently. `verified_composition_review` in
[ask verification](../src/rulekit/generation/ask_verification.py) takes
that expectation, including exact or structured results and assumptions.
It returns an unjudged draft. Saving a positive [verdict](glossary.md#verdict) requires a separate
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

Run `pytest -q tests/test_calculation_scope.py tests/test_calculation_generation.py tests/test_scoped_mathematics.py`
for paired uses, boundaries, generation, scoped replay and Designer checks.
The inventory gate in `tests/test_premise_ask_coverage.py` checks that every
calculation family is represented. A passing example certifies its tested
variation only.
