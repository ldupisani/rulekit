# RuleKit YAML reference

This guide is for authors editing projects and packs in the RuleKit Designer
or a text editor. It explains how to express language knowledge and how to
check it. If you are authoring YAML for the first time, begin with the
[Getting started](getting-started.md) walkthrough. The
[architecture](architecture.md) explains the runtime behind it.

The authoritative field definitions are the Pydantic models in
`src/rulekit/data/schemas.py`; compilation adds cross-document checks.
The Designer's **YAML reference → Live schemas** view exposes those models
from the running version, including nested types, defaults and enums. JSON
Schema does not encode every Python validator or runtime restriction: use
Save + validate and a reading/generation round trip as well.

## Contents

- [Files and validation](#files-and-validation)
- [Projects and packs](#projects-and-packs)
- [Lexicon](#lexicon)
- [Categories and relationships](#categories-and-relationships)
- [Numbers and grammatical obligations](#numbers-and-grammatical-obligations)
- [Premise rules](#premise-rules)
- [Match tokens](#match-tokens)
- [Cross-slot predicates](#cross-slot-predicates)
- [Facts and rendering](#facts-and-rendering)
- [Ask rules](#ask-rules)
- [Templates and variants](#templates-and-variants)
- [Generation contracts](#generation-contracts)
- [Synthesis](#synthesis)
- [Units and domain data](#units-and-domain-data)
- [Guard settings and reserved seams](#guard-settings-and-reserved-seams)
- [Authoring and troubleshooting](#authoring-and-troubleshooting)

## Files and validation

Every document is a YAML mapping with a `format: rulekit/<kind>@1` discriminator.
Packs discover YAML recursively; the filename does not determine its meaning.
Use unique mapping keys, explicit stable rule ids, and quoted template strings.
Unknown fields are normally errors, not ignored configuration.

| Format | Main fields | Purpose |
| --- | --- | --- |
| `rulekit/project@1` | `name, packs, suite, datasets, splits, projection` | Select runtime packs and evaluation data |
| `rulekit/pack@1` | `name, version, requires, activation, description` | Pack manifest |
| `rulekit/lexicon@1` | `entries` | Words, senses and [morphology](glossary.md#morphology-and-inflection) |
| `rulekit/categories@1` | `categories, members, grammatical_roles` and relationship tables | [Taxonomy](glossary.md#taxonomy) and compatibility |
| `rulekit/numbers@1` | Numeric surface maps | Number/fraction/operator knowledge |
| `rulekit/obligations@1` | `roles` | Grammatical needs |
| `rulekit/rules@1` | `rules, asks, templates, variants, ask_variants` | Reading and question constructions |
| `rulekit/synth@1` | `rules` | Fact joins |
| `rulekit/conversions@1` | `conversions` | Multiplicative unit factors |
| `rulekit/affine-conversions@1` | `scales` | Offset-and-factor conversions |
| `rulekit/notation@1` | `terms, fragments, sources, antecedents, shapes, conventions, clarifications, operation_fields, spelling, domains, generation, skeleton, participants, article_omissions, term_categories, preferred_gates, coordinations, operation_terms, number_terms, structural_terms, letter_terms, unit_symbols, ordinal_endings` | [Scoped calculations](calculations.md) and [grammatical roles](calculations.md#grammatical-roles-and-reference) |
| `rulekit/formulas@1` | `dimensions, formulas, physical_units, relations` | Dimension-bound formulas and [scoped physical relationships](calculations.md#physical-measurements-and-models) |
| `rulekit/geometry@1` | `formulas` | Shape-bound formulas |
| `rulekit/calendar@1` | `span_units, months` | Calendar data |
| `rulekit/elements@1` | `masses, materials, phases` | Atomic masses, material formulas and phase symbols. Each element needs a declared mass. |
| `rulekit/contractions@1` | `expansions` | Explicit [contractions](glossary.md#contraction) |
| `rulekit/reference@1` | `tables` | Typed reference records |
| `rulekit/quarantine@1` | `words` | Withheld vocabulary and reasons |
| `rulekit/guards@1` | `guards` | Registered guard settings |
| `rulekit/requirements@1` | `shapes` | Reserved provider requirements |

This inventory is checked against `KIND_MODELS` in tests. Complete field
shapes are available in Live schemas rather than a second handwritten schema.
Fact emissions, [synthesis](glossary.md#synthesizer) fields, reference rows, and guard settings have
intentional extensibility; acceptance there does not imply that arbitrary
fields have runtime meaning.

## Projects and packs

A project is a directory with `project.yaml`. For example:

```yaml
format: rulekit/project@1
name: authoring-example
packs: [core-english, arithmetic, physics, chemistry]
```

Named packs resolve in the nearest repository's `packs/` directory.
Relative pack paths resolve from the project. A pack contains `pack.yaml`
and its format-tagged data documents:

```yaml
format: rulekit/pack@1
name: authoring-example
version: 0.1.0
requires: [core-english]
description: Reusable constructions for a domain.
```

`requires` names sibling pack dependencies, loaded recursively. Do not
duplicate base vocabulary to make a pack self-contained. Duplicate or
incompatible declarations can fail loading or compilation.

`suite` accepts one YAML path or an ordered list such as
`[suite.yaml, mixed-suite.yaml]`. Paths are relative to the project. All
case IDs must be unique across those files. Answer `datasets` identify Parquet
paths and question/answer columns; `splits` select a source, optional MD5
bucket, and an optional aggregate-only [firewall](glossary.md#evaluation-firewall). A `projection` project
instead specifies a COGS/PMB adapter and [projection](glossary.md#recall-and-projection) splits. Projection cannot
be combined with answer datasets or a suite.

Project evaluation settings do not grant permission to inspect protected
data. The Designer edits existing loaded pack documents, not project files or
datasets. Pack `activation` is currently a reserved field: loading is eager.

## Lexicon

```yaml
format: rulekit/lexicon@1
entries:
  token: {senses: [noun], plural: tokens}
  sorted: {senses: [verb], verb: {lemma: sort}}
  cut: {senses: [verb], verb: {lemma: cut, past_participle: true}}
```

An entry declares `senses`; it may also declare `plural` (one surface or a
list), surface `number`, verb `lemma`, `anaphoric_form`, `lexical_phrase`,
and `notes`. [Morphological](glossary.md#morphology-and-inflection) fields are sense-scoped: a plural requires a noun
sense, verb information requires a verb sense, and an [anaphoric](glossary.md#anaphora) form requires
a pronoun sense.

`verb.past_participle: true` explicitly admits a [participial](glossary.md#participle) surface whose
form is invariant or irregular. Runtime matching and generation share this
check alongside productive participles; no word exceptions belong in Python.

`verb.number` overrides surface `number` for explicit verb agreement and
generation. This permits a noun/verb [homograph](glossary.md#homograph) to keep its singular noun
reading while declaring a plural finite verb form. Both paths use
`LexiconEntry.number_for_sense`; an unmarked past form remains number-neutral.

`verb.finite: false` declares a non-finite surface whose shape alone is
insufficient evidence. Reading, expense learning and generation share the
same form check; a merged [perfect](glossary.md#aspect) [auxiliary](glossary.md#auxiliary) keeps its own finite surface.

`lexical_phrase: true` gives a multiword expression one [lexical](glossary.md#lexicon) sense. Nouns,
adjectives and adverbs keep the identity of the whole expression. A verb phrase
also declares its verb [lemma](glossary.md#lemma) so that forms such as “listened to” and “listen to”
identify the same activity.

Declared hyphenated noun plurals retain their canonical identity and require
the source hyphen boundaries. An explicit non-noun entry for the plural
surface keeps its own readings without suppressing the noun paradigm;
agreement follows the selected reading.

`anaphoric_form` declares a named `paradigm` and allowed
`referent_numbers`. Reference compatibility and grammatical verb agreement
are different checks. Use this shared contract for pronoun/possessive
relations instead of adding gender-specific word lists to a construction.

`sub_senses` distinguishes same-POS [homonyms](glossary.md#homonym) under one lexical entry (for
example, a currency denomination vs. a mass unit, or a counted living animal
vs. a mass culinary substance). Each [sub-sense](glossary.md#sub-sense) declares `base_sense` (which
must appear in `senses`), optional `countability` (`count` or `mass`), optional
`number`, and `notes`. Plural inheritance respects `countability`: a
`mass`-only sub-sense does not propagate onto distinct plural surfaces.

Check [quarantine](glossary.md#quarantine) before adding vocabulary. Compilation rejects a withheld
surface both as a dictionary entry and as a declared plural, even across
packs. Keep `words: {}` when there are no pending exclusions. A quarantine
tag records a hypothesis. Review the sense, category reach and local evidence
before granting a role. See “Lexical admission” in the [methodology](methodology.md).

## Categories and relationships

### Taxonomy and members

`categories` maps a category name to a definition with one `parent` and an
optional `authoring_tier` (`entry` or `internal`) used by the curated
Authoring Palette to separate high-signal entry-point categories from internal
disambiguation or plumbing categories.
`members` adds [lexical](glossary.md#lexicon) surfaces to categories. Descendant membership is
available through ancestors, subject to sense/root validation. When an entry
declares `sub_senses`, a category member may use qualified `word#sub_sense`
syntax so membership belongs strictly to that [sub-sense](glossary.md#sub-sense) (and participates in
`disjoint_with` separation independently of sibling sub-senses). Unqualified
`word` entries apply to all sub-senses sharing that root sense.

For semantic noun categories, list the singular [lemma](glossary.md#lemma) and declare its plural
forms once in the lexicon. A declaration such as `snail: {senses: [noun],
plural: snails}` makes both forms members of any category containing `snail`,
including ancestor categories and nominal `includes` unions. Category
enumeration exposes both forms too; repeating `snails` in each membership
list is unnecessary. Irregular and alternative plurals use the same declared
mapping; the engine does not guess them from spelling.

Use `sheep: {senses: [noun], plural: sheep}` when the same spelling can
denote one or several. The reader keeps both `number_options` until evidence
selects a number for that occurrence. A singular [slot](glossary.md#token-span-and-slot) can match “a sheep”
and a plural slot can match “two sheep”. Neither can rely on the spelling
alone. Generation may propose either use and must pass the ordinary reader
in context. See “Number and reference” in [the deixis guide](deixis.md).

Reserve `invariant_unit_label` for measure labels such as `hertz` that keep
the same form across counts. An article alone cannot introduce a participant
from a unit label. For regularly [inflected](glossary.md#morphology-and-inflection) units, declare the lemma and its
plural once. Use a surface category such as `~plural_mole_unit` where a
notation production specifically needs the plural spelling “moles”.

Noun morphology does not grant verb, name, or other grammatical categories.
Use rule-slot `number` constraints for singular/plural agreement. Genuine
plural-only nouns can carry `number: plural` without an invented singular.
A grammatical surface set may still explicitly select a plural marker such
as `times`; this does not classify its singular as that marker.

For example, after declaring a noun-sensed `token` in the lexicon, a
category document can classify it like this:

```yaml
format: rulekit/categories@1
categories:
  demo_countable_item: {parent: noun}
members:
  demo_countable_item: [token]
```

This classifies a word; it does not state that a participant owns any tokens.
The same declaration must not duplicate a category already owned by a pack.

Shared English vocabulary has one alphabetized owner in
[`core-english/lexicon/core.yaml`](../packs/core-english/lexicon/core.yaml).
Its noun and verb roles, attributes, and compatibility belong beside their
category definitions, rather than in alphabetic category files or a benchmark
pack. A word may have several justified roles: a container may also be an
ownable object and an interior location. Neither lexical recognition nor a
basic noun sense grants every arithmetic role. Ambiguous people/device heads
do not become personal-pronoun [antecedents](glossary.md#antecedent) merely because one reading is human.
An animate-subject constraint also does not grant a verb a quantitative use;
quantitative [predicates](glossary.md#predicate) require their own category membership.
The [shared vocabulary tests](../tests/test_shared_vocabulary_categories.py)
check these distinctions and ordinary inflections. Core English also compiles
without optional science or benchmark packs.

Use hierarchy for an “is a” relation. Use compatibility tables for “can fill
this role.” Neither statement asserts an event or affiliation in the text.

Noun categories may declare `disjoint_with: [other_category]` to prove that
their members cannot belong to the other family. The compiler makes this
relation symmetric and carries it through descendants and included families.
Unknown or non-noun targets, overlapping families, and shared members fail
compilation, including contradictions introduced by extension packs. Missing
membership and sibling categories alone never establish separation. [Consumers](glossary.md#consumer)
opt into this proof explicitly; it does not close a category's vocabulary.

### Nominal family composition

Noun-rooted categories can union other nominal families with `includes`:

```yaml
format: rulekit/categories@1
categories:
  demo_person: {parent: noun}
  demo_institution: {parent: noun}
  demo_holder:
    parent: noun
    includes: [demo_person, demo_institution]
```

The union includes members of descendants and additions from extension
packs. It does not import category flags, [selectional frames](glossary.md#selectional-roles-and-frames), or a second
parent. Unknown references, non-noun categories, and inclusion/membership
cycles fail compilation. Source explanations retain the original declaration.

Existing reusable families include `person`, `educational_institution`,
`intentional_agent`, `organization`, `geographic_area` and
`production_device`. Current role sets compose them as follows:

| Role | Families |
| --- | --- |
| Student-count holder | People and educational institutions |
| Earning / activity-initiation actor | Intentional [agents](glossary.md#semantic-role) |
| Production actor | Intentional agents and production devices |
| Allocation recipient | Intentional agents |
| Institutional population holder | Geographic areas and organizations |
| Animal event participant | Existing animal hierarchy |

Core owns `person`; extension packs add vocabulary. Person membership does
not automatically grant personal-pronoun eligibility: `animate` remains a
separate gate. A device is not made a person merely because both may produce
something. Compatibility licences are not inferred teaching, enrollment or
employment. Generation uses the same sets and does not hide unusual permitted
examples through an undocumented typicality filter.

### Category-owned verb frames

Verb categories inherit across finite and bare verb [inflections](glossary.md#morphology-and-inflection) declared via
`verb.lemma` in the [lexicon](glossary.md#lexicon) (excluding non-finite `-ing` / past-participle
forms). Set `surface_only: true` on a verb category when membership must stay
strictly on its explicitly listed forms (for tense-, aspect-, agreement-, or
participle-locked gates such as `copula`, `past_tense_clause_verb`, or
`duration_verb`). [Closed-class](glossary.md#closed-class-and-open-class-words) function-word categories should keep one
canonical category per grammatical role rather than creating rule-local
duplicate wrappers.

An exact surface check accepts the full written form or the recorded
written head of a [condensed](glossary.md#condensation) [perfect](glossary.md#aspect). A canonical [lemma](glossary.md#lemma) alone cannot satisfy
that check. Apply `finite_form`, `past_participle` and agreement [predicates](glossary.md#predicate)
separately when the construction requires them.

A literal choice can pin a grammatical category while retaining the
specificity of one literal. For example, the following [token](glossary.md#token-span-and-slot) also captures
the overt [copula](glossary.md#copula) for `"{copula.surface}"`.

```yaml
- {lit: [is, was], cat: singular_copula, slot: copula}
```

The complete set must equal the [surface-only](glossary.md#surface-only) category. The optional slot
records the chosen unit. Additional slot constraints are invalid on this
form. An operator ask can instead use
`{lit: [sine, sin], operator_spelling: sine}` with `resolves.op` set to
`sin`. Lint checks the two spellings, their shared sense and the resolved
abbreviation. An unrelated option, stale category or changed opcode fails.

Verb categories may declare `selectional_roles`, mapping [semantic role](glossary.md#semantic-role) names
to noun categories. Children inherit roles and may narrow their targets to
descendants. Optional `selectional_role_numbers` constrain each role to
singular or plural; children cannot contradict inherited requirements.

The following is a fragment from the category model (its referenced
categories must already exist):

```yaml
consumption_quantity_verb:
  parent: lose
  selectional_roles:
    actor: quantity_event_participant
    theme: consumable_quantity_object
eating_quantity_verb:
  parent: consumption_quantity_verb
  selectional_roles:
    theme: edible_quantity_object
```

A rule maps slots to those roles once:

```yaml
verb_roles_compatible:
  verb: verb
  roles: {actor: [who, standard], theme: [item]}
  allow_proper_name: [who, standard]
```

The most-specific applicable frame wins over its ancestor. Sibling frames
are alternatives, but one complete frame must accept every mapped role:
constraints cannot be mixed between senses. Lookup uses the bound surface
and its declared lemma. `frame_categories` optionally restricts the family.
`require_declared_frame: true` rejects a verb with no applicable declared
frame; without it, the historical no-frame path is open.

For [coordinated](glossary.md#coordination) clauses, `allow_ellipsis` lists mapped **slot names** that
may be absent. An explicit [complement](glossary.md#complement) still has to fit the selected frame.
For example, the second service in “charges $6 to wash a car and $3 to
paint” can omit its object. Leave the unit empty until a unique service
for that provider establishes it. The first object's unit does not carry
over automatically. The schema rejects duplicate or unmapped names.

A verb category can set `explicit_frame_only: true` when its meaning depends
on the construction. Its frames and descendant frames participate only when
`frame_categories` selects that family or a subcategory. For example, the
cost-account reading of “had lunch” selects an activity. Ordinary “had three
pencils” continues to use the verb's possession reading.

Proper-name, plural-class and plural-pronoun permissions belong to the rule's
reference policy, not the lexical [taxonomy](glossary.md#taxonomy). They do not override a declared
role-number requirement. Keep overlapping independent facets and negative
exclusions explicit rather than recasting them as alternative senses.

### Compatibility tables

These are fields on a `rulekit/categories@1` document:

| Field | Relationship |
| --- | --- |
| `attribute_compatibility` | Descriptor category → noun categories (including adjective, [comparative](glossary.md#comparative), preposition and nominal routes) |
| `adverb_verb_compatibility` | Adverb category → verb categories |
| `measure_holder_compatibility` | Measure category → holder categories |
| `partitive_measure_compatibility` | [Partitive](glossary.md#partitive) measure category → substance categories |
| `expenditure_classes` | Product, [modifier](glossary.md#modifier) and transaction evidence for inclusion in or exclusion from a spending heading |
| `adposition_roles` | Role name → one frame or alternative verb-hosted (`verb_category`) or nominal-hosted (`host_category`) preposition frames |
| `subject_role_derivations` | Verb [lemma](glossary.md#lemma) → role and preserved prepositions |
| `context_synonyms` | Named gated surface equivalences |
| `temporal_offsets` | [Deictic](glossary.md#deixis) temporal lemma → numeric offset |
| `attrs` | Word → numeric attributes |
| `formulas` | Word → typed derived attributes; explicit word definitions override category defaults |
| `parameter_bindings` | Word → declared parameter equalities |
| `formula_units` | Physical basis → canonical unit and optional conversion category |
| `formula_constants` | Shared identifier → finite numeric constant |
| `property_aliases` | Authored quantity phrase → property identifier |
| `part_counts` | Part word → dimension key |

### Spending classifications

Each entry in `expenditure_classes` applies to one charge. The `purpose`
must belong to `spending_purpose` and `item` must be a noun category.
Explore shows each relationship and its declaration under the participating
categories.

| Field | Evidence required |
|---|---|
| Neither [modifier](glossary.md#modifier) field | The item has no modifier. |
| `qualifier` | This modifier category must be present on the item. |
| `preserving_qualifier` | The item is bare or carries a modifier in this category. |
| `basis` | Restrict the relation to `purchase` or `payment`. Omission permits both. |
| `effect` | `include` by default. Use `exclude` to establish exclusion from this purpose alone. |

The two modifier fields are mutually exclusive. A qualifying modifier
can change the product sense. For instance, `train ticket` and `concert
ticket` support different headings. A bare ticket leaves the purpose open.
A color can preserve the food reading of an apple while a toy modifier
blocks it.

```yaml
expenditure_classes:
  - {purpose: transport, item: admission_product, qualifier: passenger_service}
  - {purpose: accommodation, item: lodging_unit, qualifier: lodging_site, basis: payment}
  - {purpose: food, item: writing_implement, preserving_qualifier: color_attribute, effect: exclude}
```

A stated heading takes precedence. For a derived total, first establish the
buyer and reconcile the payment with any corresponding charge. Each relevant
line needs a supported decision for the requested purpose. A declared
exclusion can settle that question while leaving the product's actual
heading open. For instance, a pen may be excluded from a food total without
deciding whether it is a school or office expense. Missing membership alone
cannot justify an exclusion or a zero total. Conflicts, unidentified charges
and possible subtotals require [clarification](glossary.md#clarification).

The [classification convention](assumptions.md) belongs to the calculation.
Its proof records the participating charges, price basis and exclusions.
It leaves the buyer's intentions and general category memberships unchanged.

### Scalar and derived category properties

Category definitions may declare `attrs`, `formulas`, and `parameter_bindings`.
Parent definitions flow downward to members and subclasses; a union's included
families do not copy their properties onto the union or its other members.
The most specific category definition wins. Equal unrelated definitions retain
all sources; conflicting unrelated definitions require an explicit resolution.
Word-level definitions override defaults. Duplicate conflicting word definitions
across documents fail compilation instead of depending on pack order.

A formula declares `inputs`, `expr`, `result_dimension`, and optional numeric
`constants` (a local numeric map or a list of names from `formula_constants`).
An input dimension is a basis name or an exponent map; `{}` is
dimensionless. Expressions support numeric constants, named inputs, arithmetic
`+`, `-`, `*`, `/`, constant powers, and unary signs. Inputs and constants must
all be used. Addition requires equal dimensions; products and powers compose
dimensions, and the result must match the declared dimension.

An input may name another derived property or a [scalar](glossary.md#scalar) default. Compilation
rejects dependency cycles, binding cycles, incompatible dimensions, and unsafe
expressions. Runtime evaluation uses the shared arithmetic logger, rejects
missing or unused measurements, and checks declared equalities. Unit-bearing
values convert through the existing conversion tables and `formula_units`.
For example, `length: {unit: meter, category: length_unit}` confines conversion
paths to the declared family, including intermediate units. A legacy string
such as `length: meter` permits only identity or direct declared conversions;
it cannot infer a physical family from an ambiguous conversion graph.
Area and volume conversions raise the scale factor to the appropriate power.
Bare mathematical inputs use the declared canonical basis. Geometry questions
cannot mix stated units with omitted units or select incompatible output units.

`parameter_bindings` maps equal parameter roles to a common name. The shared
square class maps rectangle length and width to `side`; the cube class does the
same for three cuboid axes. These relationships are declared knowledge and
must never follow from generic shape membership alone. Spatial dimension is
a separate scalar: a solid's surface area has squared-length dimension while
its volume has cubed-length dimension. An absent formula is unknown, not zero.

Noun properties follow declared plural [morphology](glossary.md#morphology-and-inflection); grammatical metadata on a
mixed-sense word does not become a property of its noun plural. Effective
values, formula definitions, and origins are available through Registry's
property accessors. SourceIndex retains editable declarations for authoring.

Implementation: [property compiler](../src/rulekit/data/properties.py),
[property evaluator](../src/rulekit/kernel/properties.py),
[shared geometry definitions](../packs/core-english/categories/geometry.yaml),
and [executable contracts](../tests/test_category_properties.py).

Ask generation may declare `property_bindings` with `subject`, `property`,
and an ordered `parameters` list of `{slot, component}` records. A component
is `identity` or `qualifier`. The generator reads the same compiled property
contract to choose compatible quantities and leaf parameters and omit unused
optional parameter groups. `requires_committed_answer` keeps each generated
property question subject to ordinary solve verification. Reader coverage can
include output-unit variants even when generation omits those optional [slots](glossary.md#token-span-and-slot).

For example, a category-document fragment:

```yaml
measure_holder_compatibility:
  student_quantity_measure: [student_quantity_holder]
```

The corresponding rule uses
`measure_holder_compatible: {measure: item, holders: [who]}`.
Measure ancestors and holder descendants participate; packs can add target
families without changing the rule. With an `attribute` slot, the licence
is restricted by that adjective's compatibility route. This prevents a unit
shared by age and duration from borrowing an age-only holder licence in a
duration comparison. `when_declared` and proper-name permissions are explicit
options. In a premise with an optional repeated object, use
`fallback_measure` to name the inherited item slot. The explicit item
takes precedence, even when it fails a holder constraint.

### Behavioral flags

`polarity` is +1 or -1 for directional categories.
`interchangeable` means members denote the same underlying measure;
`superordinate` declares an author-vetted exhaustive subtype family.
`coordinated_superordinate` instead admits an [open class](glossary.md#closed-class-and-open-class-words) only under its
explicit coordinated-evidence contract. It cannot coexist with
`superordinate`. `dimension` identifies unit/dimension families for
[consumers](glossary.md#consumer) that opt in. These flags have different purposes; ordinary
membership alone never licenses summing arbitrary siblings.

## Numbers and grammatical obligations

`rulekit/numbers@1` provides `numbers, scales, multipliers, fractions,
fraction_plurals, operators, currencies, percents`. Fraction plurals map back
to their singular fraction form; a plural unit fraction still needs an
explicit count to form a complete value.

Declare an exact fraction as a ratio such as `third: 1/3`. The reader
retains the numerator and denominator through counted fractions, slash
fractions, decimal literals and percentages. Pass values to the arithmetic
evaluator as named operands. Interpolating the decimal display into a new
expression loses the original ratio. Arithmetic on known ratios and whole
counts can then check a discrete result before rounding. Operations with
approximate inputs can still return a numeric result.

The Designer trace keeps the numeric `answer.value`. When available,
`answer.exact_value` gives the reduced ratio as a string, for example
`"1/3"`. Facts expose the same information by field name in `exact_fields`.
Do not infer a denominator from an approximate result.

An atomic numeric compound takes its own declared value during [lexical](glossary.md#lexicon)
[condensation](glossary.md#condensation), independently of its components' numeric meanings. This does
not reinterpret an ordinary counted noun as a fraction.

`rulekit/obligations@1` maps `roles` to `needs`, an optional subset
`optional`, and per-need `direction` (`left, right, either`). [Obligations](glossary.md#obligation)
belong to analyzed grammar. Do not suppress a missing role merely to obtain
a numeric answer; use an explicit structural rule when the construction
really supplies that role.

## Premise rules

A complete example using existing core-English categories:

```yaml
format: rulekit/rules@1
rules:
  - id: example/holding
    phase: read
    description: One participant holds an explicitly counted item.
    match:
      sentence:
        - {slot: who, type: name, at_start: true}
        - {slot: verb, cat: plain_have_state, finite_form: true}
        - {slot: item, cat: ownable_quantity_object, counted: true}
        - {lit: '.', consume_skipped: true}
    where:
      - number_compatible: [who, verb]
    consumes: [item]
    emits:
      - fact: quantity
        entity: '{who}'
        measure: '{item}'
        value: item
        verb: '{verb}'
```

This is an isolated teaching example, not an instruction to add a duplicate
holding rule to an existing pack. Semantic restrictions appropriate to other
verbs belong in their category-owned frames.

| Field | Meaning |
| --- | --- |
| `id` | Stable public identity; no authored priority |
| `phase` | Use `read`; post-saturation patterns are not scheduled |
| `match.sentence` | Ordered analyzed-unit pattern |
| `where` | Shared semantic/morphological [predicates](glossary.md#predicate) |
| `object_from_rate` | Name the `actor` and `predicate` [slots](glossary.md#token-span-and-slot) and the `standalone` verb category. An omitted object outside this category needs one explicit earlier rate for this actor and activity. |
| `consumes` | Slots whose numeric values this construction accounts for |
| `satisfies` | Slot → named [obligations](glossary.md#obligation) discharged structurally |
| `bindings` | Slot → need → actual target slot, for complete grammatical constructions |
| `references` | Referring slot → actual target slot |
| `emits` | Typed facts with slot templates or numeric expressions |
| `overlapping` | Opt into adjacent overlapping match windows |
| `sentence_initial` | Start the pattern at the beginning of the sentence, including when an optional prefix is omitted |
| `question_assumption` | `true` allows detached conditional promotion. `retained` keeps an anchored introductory literal inside the question-local premise. |
| `independent_clause` | Opt a fact-emitting sentence reader into [coordination](glossary.md#coordination) and comma-boundary recovery. Both sides require full grammar coverage. A complete relation takes precedence over splitting a contrast. |
| `requires_contrast_host` | An independent clause following a contrastive [conjunction](glossary.md#conjunction-and-disjunction) must remain attached to its host. Use this when detaching a restriction would lose its scope, as with a discount on the stated price. |
| `complete_comparison` | Require a sentence reader emitting a relation to account for the comparison and its restrictions before publishing the relation. Attached time and place evidence may extend the match. A separate coordinated predicate has its own scope. |
| `comparison_where` | Additional predicates for a complete comparison that emits a quantity followed by a relation. A failed predicate leaves the independent quantity and records the unresolved measure for questions that omit the object. An unsupported standard cannot supply a factor or result. |
| `generation, generation_context, generation_where, generation_where_examples, generation_quantities, generation_profiles, generation_minimum_counts` | Authoring controls, described below |

`satisfies` records structural satisfaction, not a [referent](glossary.md#referent). `references`
retains a real target and checks its [anaphoric](glossary.md#anaphora) compatibility. They cannot both
claim the same slot's `refers` need. Neither permits arbitrary missing evidence
to be ignored. `bindings: {each: {collection: holders}}` preserves the actual
counted collection for a floating [distributive](glossary.md#collective-and-distributive). Its source need and both [scalar](glossary.md#scalar)
slots are checked at compile time; a bound need cannot also use `satisfies`.

A reference target such as `site.owner` selects the explicit [antecedent](glossary.md#antecedent) of
a possessed `site` slot. In “John’s office”, that target is John. A bare
office or a [possessive](glossary.md#possessive-and-possessor) pronoun with an unknown owner cannot supply it.

An emitted fact is not automatically an answer. [Consumers](glossary.md#consumer) must use compatible
evidence and guards must permit the commitment. Empty `emits` can preserve
a complete nonnumeric frame without inventing quantities, but consuming
values is not a general escape hatch for unsupported numeric prose.

A sentence reader can match just a clause. Leading scalar slots with
`context_role: matrix_subject` or `matrix_predicate` borrow the subject or
finite verb of a single affirmative head clause. `context_role: antecedent`
borrows the nominal immediately before the matched clause. Each slot keeps its
ordinary category or type checks. Borrowed words remain available to the reader
of the main assertion. A final literal with `lookahead: true` tests a boundary
and leaves it available to the adjoining clause. A fact field may use
`{predicate.event_id}` to identify the predicate by sentence and unit.
The [encounter grammar](../packs/arithmetic/rules/encounters.yaml) uses these
features to record both participants and an explicit event order.

Descriptor compatibility can opt into `when_declared: true`. In that mode,
an undeclared descriptor leaves the construction open, while a descriptor with
a declared category boundary must license the bound noun. This allows shared
location frames to restrict carrier objects without declaring proximity or
surface prepositions interchangeable.

## Match tokens

Choose a closed `role`, a grammatical `lit`, a named `slot` or an `opt`
sequence. [Slots](glossary.md#token-span-and-slot) use a built-in `type` or a category `cat`. Optional groups
contain ordinary tokens. Tokens match analyzed and [condensed](glossary.md#condensation) units.

A categories document can declare
[grammatical roles](../packs/core-english/categories/grammatical-roles.yaml).
Each declaration names its `kind` and draws its ordered vocabulary from
`categories` and then `forms`. The compiler rejects empty, repeated,
unknown or incompatible forms. A token can narrow a role with `lit` for
a fixed expression. The compiler expands the role before indexing and
keeps the role on the token for inspection.

```yaml
- {role: unit_rate_article, consume_skipped: true}
- {slot: period, cat: duration_measure, uncounted: true}
```

Use `consume_skipped` to claim a normally skippable article. A single
article inside `opt` licenses omission at that position. A larger group
omits the whole construction. For example, “does it cost” is optional
as a clause. Its [expletive](glossary.md#expletive) requires a named `capture_role: pronoun` and
`satisfies` for `refers`. A binder needs a slot in `local_binders`.
An [anaphor](glossary.md#anaphora) still needs the rule's ordinary evidence for its [antecedent](glossary.md#antecedent).
See [calculation markers](calculations.md#grammatical-roles-and-reference)
for the corresponding typed span grammar.

Common built-in types include `number, ordinal, fraction, multiplier, ratio, name, entity,
noun, plural, counted, possessed, qualified, verb, auxiliary, pronoun`.
`ratio` accepts complete fractions and multipliers in a construction that identifies
the quantity to scale. The rule supplies the reference and any value bounds.
`ordinal` matches a productive numeric [ordinal](glossary.md#cardinal-and-ordinal), separately from a cardinal
count. [Lexical](glossary.md#lexicon) ordinals remain pack-declared noun [modifiers](glossary.md#modifier). Numeric ordinal
slots currently have no Designer generation realizer.
Structured types include `point, date, formula`. `proper_name` excludes a
resolved pronoun; `common_noun` is narrower than a general entity.
`bare_plural` and `generic_plural` describe [generic](glossary.md#generic) class subjects, not
arbitrary [definite](glossary.md#determiner) plural references. Live schemas lists all `SLOT_TYPES`.

| Token fields | Purpose |
| --- | --- |
| `common_noun_cat` | Restrict the common-noun route of an entity slot |
| `nominal_categories` | License a category as a standalone entity, for example a colour label. A group pronoun still needs a resolved roster for group reasoning. |
| `counted, uncounted, possessed, qualified, attributive_counted, allow_head_count` | Structural noun requirements |
| `singleton_event_of` | On a `type: counted` item, name a separate [predicate](glossary.md#predicate) slot. A single countable object licensed by that exact predicate supplies one unit for this event. Other slots still see an uncounted noun. |
| `unpossessed` | Exclude a category slot with a retained owner. Unlike `class_only`, this permits a label such as *Jar C*. Use a separate reader that carries the owner for *Mira’s desk*. |
| `labeled` | Require a retained index label, such as the letter in *Jar A*, without a descriptive qualifier |
| `qualifier_cat, number` | Qualifier and grammatical-number requirements |
| `all_qualifiers` | Require every retained modifier to belong to `qualifier_cat`, including nested qualifiers |
| `determined_plural` | Require an identified group even for a plural [referential](glossary.md#referent) noun, as in a [partitive](glossary.md#partitive) selection |
| `referential, bare_reference_category, determinerless_category` | Referential completeness and explicit exceptions |
| `bare, class_only, standalone, single_word` | Additional shape restrictions |
| `numeric_sequence` | Use a named `span: true` with `list` or `components`. Both require at least two numeric counts. A list permits a final [conjunction](glossary.md#conjunction-and-disjunction). Components require comma separators. Resolve the entire field with `"{slot.numeric_values}"` to preserve ordered operands, including repetitions. |
| `integer, value_positive, value_min, value_max` | `integer` requires a whole number on a [scalar](glossary.md#scalar) number or counted noun. `value_positive` requires a finite value strictly above zero. |
| `fraction_within_whole, word_fraction_within_whole, fraction_positive` | Part-of-whole and positivity contracts |
| `fraction_proper, allow_percent_endpoints` | Require a value strictly between zero and one. The optional second flag also admits explicit 0% and 100% shares. |
| `bare_form, finite_form, present_participle, past_participle` | Verb [morphology](glossary.md#morphology-and-inflection) |
| `span, span_blocks` | Bounded span capture and category barriers |
| `span_blocks_counted` | Exclude nouns merged with a count or numeric index. A standalone year can still appear inside a verbal description. |
| `span_blocks_values` | `true` blocks any value. `operators` blocks fractions and multipliers unless the span begins with the [complementizer](glossary.md#complementizer) of a [factive](glossary.md#factive) report. It preserves bare years and comparison counts. |
| `span_requires_noun` | With `span_head_number`, require a non-possessed [common noun](glossary.md#common-noun-and-proper-name) head with the specified number before any PP |
| `span_blocks_progressive` | Refuse a leading verbal [present participle](glossary.md#participle) in a [copular](glossary.md#copula) [complement](glossary.md#complement) while retaining article-led nominal descriptions |
| `span_blocks_infinitive_after` | Block a leading [infinitive](glossary.md#infinitive) only after a head in the specified verb category |
| `simple_tense` | Require a simple finite verb in the `present`, `past` or `either` tense, excluding merged perfects |
| `span_head_number` | On a span, reject a conflicting known singular or plural noun head before the first preposition. Preserve the full captured phrase. |
| `temporal_adjunct` | Requires a dedicated `span: true` slot. Capture a complete event-time phrase of up to four analysed units, including its determiners and attached day part. Use a compatible `generation_phrase` for standalone generation. Keep elapsed durations in their own `elapsed_time` slots. |
| `calendar_role` | Use separate `span: true` slots for `origin` and `coordinate` around a singular copula. Both operands and the tense must agree in one complete assertion, such as “Yesterday was Sunday.” A successful read can constrain the story calendar. Event [adjuncts](glossary.md#adjunct) remain local to their predicates. |
| `enumeration_cat` | Span-only: an exact singleton or conjunctive list of heads in this category |
| `enumeration_counted` | Require one counted nominal per enumeration member; per-item emission retains its value and reference |
| `enumeration_distinct_heads` | Require distinct nominal heads across the enumeration. Incompatible with `enumeration_shared_unit`. Leave off for lists distinguished by modifiers on one head. |
| `enumeration_shared_unit` | With `enumeration_counted`, earlier numbers may share the final measured noun. In “6, 8 and 12 years,” `each` emits three separate values and `{slot.shared_unit}` gives their common unit. |
| `enumeration_qualified` | Permit explicit modifiers on an uncounted, category-validated list; per-item emission retains the full reference |
| `at_start` | Anchor the first match token |
| `consume_skipped, blocks_skipped` | Control permitted skipped material |

A `referential` singular common noun generally needs a determiner or other
identity-bearing structure; a proper name does not. `bare_reference_category`
is a pack-owned exception, not permission to accept every [bare noun](glossary.md#bare-plural-and-bare-noun).

`fraction_within_whole` bounds all fraction values to [0, 1].
`word_fraction_within_whole` applies it to word/slash fractions, but exempts
percentage surfaces. `fraction_positive` separately requires a value greater than zero.
Do not impose a part-of-whole upper bound on an unbounded ratio.

For an uncounted, qualified noun slot, generation can pair a declared `cat`
with a `qualifier_cat` under `grammatical_noun_modifier`. For example,
“neither instrument” retains `instrument` as the head and `neither` as its
modifier. Descriptive qualifiers still use `attribute_compatibility`.

Use `count_noun: true` for a slot requiring a declared count paradigm.
This checks the noun [lemma](glossary.md#lemma) for a registered plural in both reading and
generation. It works with `uncounted: true` when the noun has no numeral,
as in “each magazine”. Grammatical singular alone also admits [mass nouns](glossary.md#mass-noun).

A counted singular unit can use `attributive_unit: true` when modifying
another noun, either bare or as a qualified head. The unit stays singular
even in “a 50-minute extension”. An independent duration still follows
ordinary count agreement.

For a sized holder, use `attributive_counted: true` with `qualified: true`
and a unit category. The size must apply to the holder. With
`allow_head_count: true`, “two 8-kilogram boxes” also matches. Emit
`output_value: '{output.attributive_value}'` for 8 and
`output_count: '{output.head_count}'` for 2. Preserve the head and
`{output.number}` separately. An unstated head count remains absent.
Only a single holder can supply a one-package basis without an explicit
count. A size modifier and an outer count must both pass numeric accounting.

`partitive_compatible: {measure: output, substance: output_item, use_qualifier: true}`
checks the unit of a sized noun against its contents. The default checks
the head. Add the holder-specific content requirements independently.
See [proportional specifications](../packs/arithmetic/rules/proportional-specifications.yaml).

`article_on_qualifier: true` permits an article before a modifier that
precedes the count, as in “an additional 6 cents”. A modifier after the
count can appear in “6 additional cents”.

`multiplier_cat` restricts lexical multipliers in a multiplier or ratio
slot. This separates frequency words from comparison scales. A counted
expression with an explicit multiplier marker retains its own structure.

The following options affect generation only. Each retains the reader’s
ordinary checks on the resulting example.

| Token option | Generated form |
| --- | --- |
| `generation_referential`, `generation_bare_reference` | Choose a determiner or a licensed bare form |
| `generation_indefinite` | Introduce a referential noun with an indefinite article |
| `generation_all_numbers` | Consider both grammatical numbers |
| `generation_number` | Prefer singular or plural on a number-neutral slot |
| `generation_qualifier_cat` | Prefer a category of modifiers on a qualified noun |
| `generation_include` | Include a reader-optional group in a generated example |
| `generation_omit` | Omit a reader-optional group by default. An explicit binding or structural probe can still request it. Use only one of include and omit on each group. |
| `generation_literal` | Prefer one of the listed literal alternatives, for example a conjunction at the end of a list |
| `generation_currency_symbol` | Choose a registered currency symbol with its amount, including before a noun or in a monetary offset. The slot must accept counted amounts. |
| `generation_word_count` | Spell out the count of a noun using a registered number word, for example “one day”. The reader still accepts numerals. |
| `generation_proper_fraction` | Choose a share strictly between zero and one on a bounded or positive fraction slot, or a positive `ratio` slot |
| `generation_positive_count` | Choose a positive value for a number or counted noun. The reader can still accept zero. |
| `generation_positive_fraction` | Choose a positive fraction, including ratios above one when licensed |
| `generation_explicit_unit_fraction` | Spell out the numerator of a unit fraction |

## Cross-slot predicates

Each `where` entry declares one [predicate](glossary.md#predicate). [Slot](glossary.md#token-span-and-slot) names must belong to the
construction. Most predicates require specific [scalar](glossary.md#scalar) types or category
roots; compile the pack to validate these contracts.

| Predicates | Use |
| --- | --- |
| `same_lemma, same_surface, same_phrase` | Match [lexical](glossary.md#lexicon), written, or phrase identity |
| `same_number, number_compatible` | Number identity or subject/verb agreement |
| `whole_partition` | Require a whole population, a whole first allocation, and a whole second allocation from the remaining pool |
| `subset_counts: [total, part]` | Both counts must be whole and nonnegative. The part cannot exceed this specific total. |
| `fits_period: [span, period]` | Reject a duration that cannot fit one enclosing period. A third slot for a multiplier adds the corresponding multiple of the span before checking. Calendar bounds can disprove containment without supplying an exact conversion. |
| `whole_product` | Require two numeric slots whose product is integral, for example a population and the share assigned to a subgroup |
| `same_presence, mutually_exclusive` | Coupled or alternative optional branches. For mutually exclusive sibling branches, generation chooses one available branch or omits all of them. Explicit bindings take precedence. |
| `distinct, distinct_owner, distinct_from_owner, distinct_measure` | Explicit identity separation |
| `owner_matches` | Possessed argument belongs to the named owner |
| `same_category_membership` | Bound slots share membership under a declared category. With `same_lemma_outside: true`, non-members must also share a [lemma](glossary.md#lemma), allowing alternation only within the named family. |
| `category_contains, category_nonoverlap` | Collection membership / nonoverlapping categories |
| `bound_requires_type, bound_requires_category, bound_rejects_category` | Optional controller conditions a target |
| `bound_requires_form, category_requires_bound` | [Morphology](glossary.md#morphology-and-inflection) or presence depends on a controller |
| `verb_roles_compatible` | Map slots to category-owned complete verb frames |
| `verb_role_compatible` | Legacy conditional facet or negative exclusion |
| `measure_holder_compatible, partitive_compatible` | Apply category-owned measure relationships |
| `attribute_compatible, modifier_host_compatible, adverb_verb_compatible` | Apply [modifier](glossary.md#modifier) relationships |
| `polarity_compatible, proportional_delta_compatible` | Consistent direction and legal proportional magnitude |
| `text_prefix_split` | Declared structural split of a text value |
| `name_count, absent, slot_not_category, preceding_verb_category, unbound` | Structural boundaries. Sentence-wide `absent` checks lemmas and folded modifiers. |

Prefer `verb_roles_compatible` for a coherent positive lexical frame.
`verb_role_compatible` remains appropriate for independent overlapping
facets, negative exclusions, or a construction-specific role mapping that
cannot be represented as a complete frame. Do not duplicate verb/object
vocabulary pairs in every rule.

The optional `routes` list in `attribute_compatible` restricts the
attribute categories that can license a pair. In a holding construction,
use a declared containment or support relation. A time boundary or a
nearby object alone cannot establish a holder.

`modifier_host_compatible` defaults to a noun host. With `host_type: verb`,
it requires an object slot and a declared verb–preposition–object licence in
`adposition_roles`. Matching, learning and generation use the same table;
an omitted optional phrase is neutral. This prevents a valid location phrase
from attaching to a verb that cannot take that relationship. An explicit
`nominal_host` slot also permits a declared nominal modifier (such as a
book's topic); it does not make otherwise unlicensed PPs optional. A separate
noun-host predicate can enforce attachment restrictions on both readings.

`bound_requires_category` can include `bound_cat` to activate the restriction
only for controller words in that category. For example, third-person
[possessives](glossary.md#possessive-and-possessor) can restrict a nearby relationship owner while first- and
second-person possessives remain anchored to the speaker or addressee.

The example `number_compatible: [who, verb]` checks agreement, not semantic
plausibility. Likewise, being different words is not necessarily evidence
that two participant descriptions denote distinct entities.

## Facts and rendering

`emits` selects a supported `fact` discriminator. Additional fields are
fact-specific, written alongside `fact` (or inside `fields`). The live
`FactEmit` schema enumerates fact kinds but intentionally leaves their
payload open; `kernel/model.py` and the emitter in `kernel/patterns.py`
define each payload's runtime contract.

String templates such as `'{who}'`, `'{item.qualified}'`, or
`'{who.owner}'` render bound identities/attributes. Numeric fields such as
`value: item` read a [slot](glossary.md#token-span-and-slot) value; arithmetic expressions use the restricted
evaluator, not Python execution. `sign(dir)` reads category [polarity](glossary.md#polarity).
`attr(slot, name)` can supply a whole numeric field from the bound [lemma](glossary.md#lemma)'s
declared [scalar](glossary.md#scalar) attribute. If the slot or attribute is missing, the rule
emits no facts.
Not every unit property is a supported template attribute.

`'{people.members}'` emits a tuple of canonical heads from a span with
`enumeration_cat`. The compiler requires that gate; the matcher rejects
mixed-category, modified, counted, and [disjunctive](glossary.md#conjunction-and-disjunction) lists. Named-holder asks
use the same list grammar and require at least two names.
On a plain name enumeration, `generation_name_pair: true` samples two
distinct project names joined by a declared holder-list conjunction.
The reader retains its own minimum list length.

For longer lists, `generation_enumeration` takes a `size` from 2 to 5
(default 2) and either a project `names` group or up to eight `members`.
For example, `{names: associate, count_slot: group}` samples two distinct
names and a group of two. The ordinary `enumeration_cat`, counting and
qualification gates check each list. In a shared-unit measurement list,
`{members: ['6', '7', '9'], size: 3, shared_unit: years}` allows equal
observations in different positions. A list of individuals requires
distinct identities. Generation rejects domains above 512 combinations.

`'{group.group_members}'` reads the members resolved for a scalar group
reference. In a `group_total` emission an omitted optional group leaves
the total unscoped. An explicit reference awaiting resolution keeps the
total out of the fact store until [discourse](glossary.md#discourse) binding supplies its members.
`'{group.group_measure}'` recovers an omitted measure from that same
reference. Use it only in the `measure` field of a `group_total` with
`members: '{group.group_members}'`. A preceding `allocation_ratio` with
`holding: true` records ordered personal holdings. Only a single compatible
source can supply the omitted resource.

`'{resource.owner_identity}'` reads a resolved, unmodified owner identity
from the structured reference; unresolved ownership renders empty and must
be rejected by the [consumer](glossary.md#consumer).

Keep identity and qualifiers in fields supported by the target fact.
Do not encode several meanings into an opaque concatenated string when a
typed field exists. A count of people, an item amount, a goal, a credit limit,
and an actual account entry are different commitments.

Portioned-whole rules retain structured noun references on `batch_evidence`.
[Modifiers](glossary.md#modifier) are composed using ordinary noun grammar and category-owned
compatibility; product variants do not need atomic [lexicon](glossary.md#lexicon) entries or alias
families. Later less-specific references may describe the one established
population, while an extra or contradictory modifier declines. Nominal
compounds retain both the modifier's head and its own qualifiers.

`activity_account_evidence` extends `batch_evidence` with `reporting_period`
and `prior_period`, each retaining its full structured reference. Keep these
separate from the measured activity duration and from continuation/correction
markers. A qualified period preserves its grain and relative offset; its head
alone cannot distinguish this week from the previous week.

Three scoped aggregation facts preserve information that ordinary quantities
cannot express on their own:

- `allocation_group` carries the source, resource, exhaustive named [recipients](glossary.md#semantic-role),
  and optional stated recipient count. Its consumer reuses ordinary receipt
  quantities, relations and holder totals.
- `indexed_path_evidence` distinguishes a route's checkpoint population, known
  segment lengths, unknown segment, immediate exit and overall length. A
  residual needs every other segment accounted for; turn direction never
  implies equal lengths or rectangular geometry.
- `measured_component` keeps the participant, material and unit together,
  plus an optional dependency on another material/unit count. The explicit
  component-tally ask adds the requested numerical counts; it does not convert
  unlike physical quantities. Missing references, cycles, repeated components
  and mismatched unit labels decline.

Special emission metadata includes `temporal_perspective`,
`distributive` (quantity/rate), and `container_count` (quantity).
`attribution` attaches stated roles to the fact's [provenance](glossary.md#provenance). It names the
`predicate` slot and can name `actor`, `subject`, `recipient` and `transfer_source` slots.

`event_roles` associates participant slots with each [predicate](glossary.md#predicate) occurrence.
For example, a transfer comparison can declare the following roles.

```yaml
event_roles:
  give: {actor: who, recipient: recipient}
  given: {comparison-actor: standard_actor, comparison-recipient: standard}
```

The two verb slots retain separate coordinates. The roles explain which
mention supplies the comparison and which supplies the current event.
They do not by themselves establish a common actor.

`open_actor_of: verb` on a [referential](glossary.md#referent) entity slot names the predicate
governing that subject. Two forms of premise can use this declaration.
A measured change must be independent of the actor in every effect field
and pass the ordinary guards for every supported alternative. A [comparative](glossary.md#comparative)
recipient transfer must declare both pairs of roles and require actor
agreement. The unresolved form emits a pending comparison. Only a scoped
interpretation of the stock account can assign that transfer to a giver.
Neither form licenses a missing, incompatible or blocked participant.

An ask can use the same declaration only for the payer in a change receipt
question. The subject must govern the declared change query and be the
grammatical subject of a bare `change_receipt_verb`. A copy of the match
can select the established buyer when the alternatives are exactly the
payer and the payment recipient of one tender. The original question keeps
both alternatives. Only a committed answer records the question role and
makes ordinary discourse binding optional for that occurrence. The ordinary
settlement checks still apply. Generation draws on the established category
of shoppers, buyers and customers without narrowing the reader to them.

When marking genuine subject omission, use
`preceding_verb_category: {slot: verb, cat: measurement_placement_verb, subject: shared}`.
The finite predicate must follow a [coordination](glossary.md#coordination) boundary with no intervening
written subject. A simple preceding category check alone can match a suffix
of a clause that contains its own subject.

On a transfer, give both ledger entries the same [attribution](glossary.md#attribution). The recipient's
reference and source span let the reader distinguish transfers to different
people. A question naming a recipient requires evidence for that person.
On an outgoing transfer, the actor supplies the source. When the recipient
is the actor, bind `transfer_source` to the participant in the source phrase.
For example, in “Nora received five books from Mira”, Nora is both actor
and recipient, and Mira is the source. A receipt with an unresolved source
cannot supply a source-specific total.
`recipient_count` names the slot carrying the group's stated value and
requires a `recipient`. Use `site: [preposition, place]` for an occurrence's
location. The [adposition](glossary.md#adposition) must license a spatial location for the predicate
and place. Use `period` for the reference that qualifies a reporting period.
When a comparison elides a verb, bind each count's own site or period
explicitly even if both counts share the predicate. For a single quantity
with an optional time or place phrase, declare
`attribution: {predicate: verb, actor: who, observation: [prep, object]}`.
This binds the observation to that quantity alone. It cannot also declare
a separate `site`. Other comparison operands require their own evidence.
A repeated standard predicate can bind a `standard_item` slot. Its
measure and qualifier govern the standard in both forward and inverse
calculations. An omitted item inherits the compared measure.
Two `reason` slots delimit an explicit explanation. A bound `reason_tail`
can extend the span. `reason_actor`, `reason_predicate`, and `reason_entities` identify
roles inside that span. These roles leave the arithmetic fact's identity intact.
`each` emits per enumeration segment; `options_from` supports the declared
exhaustive disjunction form. These are structural contracts, not arbitrary
looping or templating facilities.

A fronted `{slot: delay, span: true, elapsed_time: true, at_start: true}`
matches a complete relative-time phrase. The reader and Designer both use
the `elapsed_time` frames in the calendar vocabulary. An emission with
`attribution: {predicate: act, elapsed_time: delay, elapsed_anchors: [supplier-delivery]}`
retains the wording, token span, precision, unit and any stated number.
`elapsed_anchors` names eligible event kinds. An emission can declare
`event_kind` in its attribution. Batch evidence defaults to its own `kind`.
Both ledger entries for a transfer point to the same predicate and count as
one candidate. The same applies to the quantities and prices of a single
purchase, and to every member of an `each` emission for an inventory movement.
A sale and a supplemental receipt have separate predicates.
A unique candidate in the same or immediately preceding sentence supplies
the reference. Designer retains all eligible earlier candidates when the
reference stays open.

“Then” records sequence alone. “A few hours later” records an approximate
interval in hours. “After two hours” records an exact two-hour interval.
A clause can put the [adjunct](glossary.md#adjunct) before the actor (“A few hours later, Nora
bought …”) or between the actor and the predicate (“Nora then bought …”).
A count or cash balance can use the transaction with any of these modifiers.
An exact duration calculation requires an exact amount and a resolved reference.

## Ask rules

Asks live under `asks` in a rules document. They match `question`, apply
`where`, and either render `resolves` or declare explicit interpretations:

```yaml
format: rulekit/rules@1
asks:
  - id: example/item-count
    match:
      question:
        - {lit: how, at_start: true}
        - {lit: many}
        - {slot: item, type: plural}
        - {lit: does}
        - {slot: who, type: name}
        - {lit: have}
        - {lit: '?', consume_skipped: true}
    resolves:
      consumer: single-entity
      entity: '{who}'
      measure: '{item}'
```

`resolves` is a normalized query, not an expected answer. Its fields are
defined by the named [consumer](glossary.md#consumer); values are strings or lists of strings.
Consult an existing ask for that consumer before adding a new surface.
The example is intentionally narrow and does not replace the richer
agreement/role boundaries of production asks.

Use `alternate_forms` to name additional question patterns with the same rule
ID and resolution. Each form has its own `question` [token](glossary.md#token-span-and-slot) sequence and
optional `where`, `satisfies`, and `disambiguates` fields. Bind the slots
the shared resolution needs. Forms inherit the rule's `generation` settings
unless they supply their own. Set `prefer_for_generation: true` to try a
form first when generation can use it with the requested bindings. Traces
identify the matched form by name and use `default` for the main pattern.

An ask can share `item: "{item.members}"` across a noun and an unqualified
`enumeration_cat` span. The noun keeps its structured reference and returns
one [lemma](glossary.md#lemma). The span returns the ordered list of heads. Set
`enumeration_min_members` and `enumeration_distinct_heads` to require multiple
distinct items. [Coordination](glossary.md#coordination) cannot discard a [possessor](glossary.md#possessive-and-possessor), label or [modifier](glossary.md#modifier).

For a total with an optional pronominal subject, pair
`require_discourse_group: "{who}"` and `holders: "{who.group_members}"`.
An omitted subject leaves a bare total. An unresolved explicit subject keeps
the group requirement, so the consumer can ask for [clarification](glossary.md#clarification) or decline.
A different slot cannot discharge that requirement.

Use `generation.where` on an ask to restrict the examples the generator
produces while preserving a broader reading. For example, the comparison
ask uses `distinct: [a, b]` there so generated comparisons name two people.
The reader can still recognize a self-comparison and explain the decline
after resolving both references. A constraint that applies to every reading
belongs in the ask's own `where`.

For an [indefinite](glossary.md#determiner) verbal question, the `where` [predicate](glossary.md#predicate)
`unmarked_present: {verb: v, complement: p, required: true}` selects a
simple present without an overt time anchor. Its [complement](glossary.md#complement) with
`required: false` keeps a dated or [perfect](glossary.md#aspect) reading separate. The verb must
be a `singular_finite` slot and the complement a span. Independently exclude
frequency and calendar markers in broader spans so the marked construction
owns them. Use `{v.aspect}` to preserve the distinction between simple
and merged perfect forms. Ground, [existential](glossary.md#existential-and-universal) and universal verbal rules
can specify `aspect: progressive` or `aspect: habitual`. For habitual
predicates, retain any explicit `frequency` and `recurrence` in both
emission and resolution. The absolute negative uses `frequency: none`
with [negative polarity](glossary.md#polarity). See the [activity rules](../packs/logic/rules/activities.yaml).

Class tendencies use `fact: generic` and `consumer: generic-verdict`. Use the
same complete `cls` and `pred`, `genericity`, `predicate_kind`, property sign
(`predicate_polarity`), assertion sign (`polarity`), perspective and activity
qualifiers in both directions. The marker is explanatory.

A single emission for a bare subject declares its scope with `bare_class`.
The default project policy `bare_plural_reading: ordinary` preserves uncertainty.
The `formal` and `generic` policies supply controlled readings where licensed.
A frequency with ambiguous scope stays open in ordinary and formal projects.
The [class constructions](../packs/logic/rules/generics.yaml) illustrate the
following contracts.

| `bare_class` | Underlying emission | Available readings |
| --- | --- | --- |
| `verbal`, `copular` | `quantified` | Class-wide or generic |
| `practice`, `possession`, `location` | `quantified` | Existential, class-wide or generic |
| `relative` | `conditional` | Unresolved or confirmed strict [implication](glossary.md#implication-and-entailment) |
| `disjunction` | `quantified_disjunction` | Unresolved or confirmed strict [disjunction](glossary.md#conjunction-and-disjunction) |
| `occurrence` | `existential` | Grammar supplies a bounded or progressive [witness](glossary.md#witness) |

Use `span_location: attached` for a head with a terminal place restriction,
`whole` for a location predicate, and `exclude_whole` for its property sibling.
An independently recorded terminal time anchor leaves the complete phrase key
intact. The Designer’s **Premise meaning** selector applies only to one
occurrence. Choosing how to read a question leaves every premise unchanged.

A coordinated [copular](glossary.md#copula) reader declares `group_subjects: [s1, s2]` with distinct
name slots, a shared `pred` span and one candidate atom per subject. The
predicate's categories decide whether those atoms are licensed. A singular
[collective](glossary.md#collective-and-distributive) identity or [reciprocal](glossary.md#reflexive-and-reciprocal) relation stays on the group. An unsupported
property cannot default to individual assertions.

For an overtly coordinated activity or quantity, use a named enumeration
and a `group_claim` emission with `members: "{people.members}"`.
`participation` can be `collective`, `distributive`, `reciprocal` or
`ambiguous`. A shared batch can carry the same decision. A marker bound
as `each` or `marker` supplies a grammatical reading for an otherwise
ambiguous activity. The `action` slot supplies perspective. The `prep`
and `place` slots preserve a site. `allocation: equal` describes an explicit
division of a whole among the stated [recipients](glossary.md#semantic-role).

A `group_total` uses `total_item` to identify its counted slot. For a
fronted marker, bind the subject in `scope` (for example, `"{who}"`) to
start the clause there. Group pronouns require resolved members.
This preserves the subject and activity preceding the total. A partial
description cannot serve as an unrestricted comparison constraint.
Use `group-verdict` for a matching roster and predicate. An activity query
also supplies `verb` and `distribution`. The question's interpretation is
independent of any choice attached to its evidence.

`additive_stock_item` licenses summing separately held inventory.
A per-member ownership count alone cannot establish how many distinct
vehicles exist. Fractional allocations require a divisible measure or
currency. For coordinated collection and retention, `kind: collection-result`
binds `action` and `outcome` to different events. Put the retained count
in `value`. Use `prep`, `place` and `source_day` for the source and
`outcome_prep`, `destination` and `outcome_day` for the result.
A `retained-portion` can specify the relation to a prior result using a
resolved group subject and the same relative-clause subject. The supported
`completeness` values are `complete`, `partial`, `mixed`, `exclusion`
(with `offset`) and `fraction` (with `fraction`). Leave it unset when the
wording identifies only a result. The project setting `retention_reading`
defaults to `ordinary`. The explicit `word-problem` setting permits a
disclosed, answer-local convention. See [deictic scope](deixis.md) for the collection examples.

For an object selection, emit `collection_claim` with `entity`, `verb`,
`kind` and the named `measure`, if present. Preserve its `qualifier`.
Use `count` for an exact amount, `bound` with a scoped extremum `marker`
for a limit, `part` or `fraction` for a subset, and `exclusion` when
`value` counts the exceptions. The other selectors are `entire`,
`exhaustive-count`, `remainder`, `empty` and `empty-pair`. A transfer also
supplies its `recipient` and `credit` predicate. See the
[shared template](../packs/arithmetic/rules/collection-extent.yaml).
For a contextual fractional partition use `target_integral_share_links`
to connect the supporting population to the selected fraction.

The project setting `collection_reading` defaults to `ordinary`. A
contrasting class inventory still follows the project's general
`assumption_reading` policy. The narrower `reported-inventory` setting
permits a disclosed sum of contrasting inventory classes independently.
`word-problem` additionally permits the reported completeness of a lone
restricted holding and the shared basis of compatible acquisitions for
a definite class. These permissions do not settle a pronoun or a
possessive reference. Each use is recorded in the answer assumptions.

Exactly one of `resolves` or `interpretations` is required. Alternatives
need a `clarification` prompt and unique interpretation ids, labels, kinds,
and resolutions. `satisfies` can discharge explicitly identified
question-local grammatical roles.

`disambiguates: [slot, ...]` lets the selected construction commit the listed
category slots to their category's root sense. Each slot must be unique,
category-gated, and a single analyzed unit. Selection is recorded in the
reader trace and removes [obligations](glossary.md#obligation) belonging only to discarded senses.
It does not select senses in unmatched prose or discharge an unrelated need.
Read-phase sentence rules use the same field and validation contract. Statistical
inquiries select their aggregate and frequency senses only inside a complete
inquiry frame.
The material-area ask uses this for the [interrogative](glossary.md#declarative-and-interrogative) amount word, remainder
adjective, and square-unit modifier in a complete area question.

Only one ask is selected. It wins by consumed units, category depth, and a
stable id tie-break. Forms of the same rule break ties in declaration order,
starting with the main pattern. Test near neighbours and malformed suffixes
so a valid prefix cannot hide a different or nonsensical question.

## Templates and variants

Templates reduce repeated grammatical structure without moving vocabulary
into Python. A template can live locally inside one `rulekit/rules@1` file or
in a shared `rulekit/templates@1` library imported across rule files and
dependent packs.

```yaml
format: rulekit/rules@1
templates:
  statement-frame:
    parameters:
      opening: []
    rule:
      phase: read
      match:
        sentence:
          - {parameter: opening}
          - {slot: who, type: name}
          - {slot: verb, cat: plain_have_state, finite_form: true}
          - {slot: item, cat: ownable_quantity_object, counted: true}
          - {lit: '.', consume_skipped: true}
      where:
        - number_compatible: [who, verb]
      consumes: [item]
      emits:
        - {fact: quantity, entity: '{who}', measure: '{item}', value: item, verb: '{verb}'}
variants:
  - id: example/plain-frame
    template: statement-frame
  - id: example/additive-frame
    template: statement-frame
    arguments:
      opening: [{lit: also, at_start: true}]
```

To limit a parameter to a closed set of values, add `parameter_choices`
alongside `parameters`. Each key must name a parameter and its list must
include the default. Values can be whole tokens or lists. For example,
`parameter_choices: {polarity: [true, false]}` accepts those two booleans.
Both direct expansion and suggested migrations enforce these choices.
Other parameters keep their normal expansion rules.

### Shared template libraries (`rulekit/templates@1`)

Place reusable cross-file templates in a standalone `rulekit/templates@1`
document (conventionally under `packs/<pack>/templates/*.yaml`). Shared
templates declare `kind: premise` or `kind: ask` and an optional
`description`. Expanding a shared template with its parameter defaults must
produce a valid `PatternRule` or `AskRule` even when no variant uses it yet.
Each variant is validated again with its own arguments.
Shared library files cannot import other template files (acyclic by
construction).

```yaml
format: rulekit/templates@1
templates:
  possessive-standard-relation:
    kind: premise
    description: >
      Possessive-NP standard multiplicative or affine relation.
    parameters:
      offset: {tokens: [], value: 0.0, consumes: [], satisfies: {}}
      standard: {slot: std, cat: mass_quantity_noun, possessed: true, number: singular}
      extra_guards: []
    rule:
      phase: read
      match:
        sentence:
          - {slot: who, type: name}
          - {slot: verb, cat: possession_state}
          - {parameter: offset.tokens}
          - {slot: k, type: nonunit_multiplier}
          - {parameter: standard}
      where:
        - {number_compatible: [who, verb]}
        - {parameter: extra_guards}
        - distinct_from_owner: {entity: who, possessed: std}
      satisfies: {parameter: offset.satisfies}
      emits:
        - {fact: relation, subject: '{who}', standard: '{std.owner}', measure: '{std}', factor: k, offset: {parameter: offset.value}, verb: '{verb}'}
      consumes: {parameter: offset.consumes}
```

Import a shared library into any `rulekit/rules@1` file via `template_imports`
and reference its templates as `alias/name`:

```yaml
template_imports:
  poss_std: templates/possessive-standards.yaml          # same-pack relative path
  # arith_std: arithmetic:templates/possessive-standards.yaml  # direct `requires:` pack
variants:
  - id: arithmetic/times-as-many-possessive-standard
    template: poss_std/possessive-standard-relation
    arguments:
      standard: {slot: std, cat: noun, possessed: true, number: plural}
      extra_guards:
        - slot_not_category: {slot: std, cat: mass_quantity_noun}
```

Cross-pack imports (`pack_name:relative/path.yaml`) are restricted to direct
`requires:` dependencies declared in `pack.yaml`. Path traversal (`..`),
unused `template_imports` aliases, local template names containing `/`,
`premise`/`ask` kind mismatches, unknown/unused parameters, invalid expanded
rules, and duplicate ids fail validation.

A reference `{parameter: name}` replaces a whole YAML value; a list-valued
parameter used in a list is spliced. Dotted paths select values from a mapping.
Arguments are literal YAML, not executable expressions or recursive template
references. A template cannot own an id: variants own public ids.

In a mapping, `verb: {parameter: evidence_verb, omit_if_null: true}`
omits the entire `verb` entry when the parameter is null. False, zero and
empty values are retained. A plain `{parameter: evidence_verb}` retains
an explicit null. Use the optional form only for mapping values, never for
sequence elements.

Use `ask_variants` for ask bodies with `match.question` and `resolves`
or interpretations. Premise variants may override their description; ask
variants may supply `generation` directly on the variant. Runtime sees
ordinary expanded rules; multi-file source navigation retains the authored
library file, template definition, and variant file separately (including
hover / Go-To-Library in the Designer YAML editor).

`rulekit lint` enforces shared template hygiene with
`template-duplicate-definition`, `standalone-matches-shared-template` (exact
structural unification with a zero-false-positive round-trip proof),
`template-unused-shared` (warnings), and `template-single-use-local` (info).

## Generation contracts

Generation is authoring support, not another grammar. Matching, generation
availability, filler pruning, and the final round trip share the relevant
[slot](glossary.md#token-span-and-slot) and [predicate](glossary.md#predicate) contracts. A supported rule can still generate a bad
sentence: exposing that defect is one reason for human review.

### Generating open spans

An ordinary `span: true` can read more phrases than a generator can safely
produce. Use `generation_phrase` to define a small domain of examples for
that [span](glossary.md#token-span-and-slot). The reader keeps its original boundaries and category checks.

```yaml
- slot: pred
  span: true
  generation_phrase:
    indefinite: true
    parts:
      - {forms: [old, new], optional: true}
      - {cat: noun, forms: [school, library]}
```

Each part takes individual [lexical](glossary.md#lexicon) `forms`, a `cat`, both together for
their intersection, or a `names` group. The project fixture file
[`generation.yaml`](../projects/scratch/generation.yaml) supplies
`name_groups` in addition to its default `names`. Missing groups block
sampling. On [scalar](glossary.md#scalar) slots, `generation_names` selects a group for a name,
[proper name](glossary.md#common-noun-and-proper-name) or entity. `generation_forms` selects preferred forms for a
slot. A multiword compound must bind as one unit in the full reading.
On a possessed category slot, `generation_counted_owners: [2 people, 3 people]`
selects counted [possessors](glossary.md#possessive-and-possessor). The reader must recover the owner's count
and the possessed head separately. Supply forms compatible with the
apostrophe-s construction.

On a plain span, `generation_name_tail: true` combines a name from the
project with a literal `structural_values.name_tail` fixture. A matching
`text_prefix_split` must identify a preceding possessed slot as the source
of the owner. The written span must round-trip exactly, including capitals,
surname prefixes and hyphens. The declaration specifies the spelling
convention for this construction.

The project can supply `structural_values.ordinal` with positive digit
[ordinals](glossary.md#cardinal-and-ordinal) and `structural_values.scale_label` with uppercase single letters.
The surrounding assessment and preposition must license a label. An
index identifies the relevant class or section independently of its count.
Use `generation_comma_after: true` to place a comma at a particular binding.
An explicit digit string can also supply an example for a numeric slot,
and a percentage spelling can supply a fraction, ratio or percent slot.
Quote these spellings in YAML. Ordinary number bounds and agreement still
apply. The defaults for other rules do not gain these examples.
On a category slot, the complete category remains available to the reader.
These sampling choices supply no facts about the [referent](glossary.md#referent).
A noun part can declare `number: singular` or `number: plural` to select
forms through the registered noun paradigms. A missing form blocks sampling.
A `same_phrase` constraint shares the entire canonical phrase across repeats,
including [modifiers](glossary.md#modifier). The reader still checks the realized sentence.

Two matching options constrain agreement. `singular_finite: true` on
a verb slot excludes [bare plural](glossary.md#bare-plural-and-bare-noun) presents and nonfinite forms.
`plural_class: true` on a `proper_name` slot requires plural [morphology](glossary.md#morphology-and-inflection)
when a capitalized class has no noun entry. Use it only when the surrounding
construction also requires plural agreement.

`indefinite` selects an article for the realized phrase. For unordered
alternatives, `list_sizes: [2, 3]` samples combinations of distinct
canonical phrases. An `options_from` emission links the realized length to
the count slot through its `count` field. Each phrase product and list
domain is limited to 512 combinations. Narrow the parts when the generator
reports an oversized domain.

A named scalar grammatical literal can declare `capture_role`, for example
`{lit: is, slot: wrapper, capture_role: verb}`. This is a **reader** constraint.
The compiler checks the lexical role and the matcher checks the selected sense.
Use the capture in `bindings` or `satisfies` only for an [obligation](glossary.md#obligation) established
by the complete construction.

For a [quantified](glossary.md#quantifier) construction, `local_binders: {cls: [continuation]}`
binds the captured pronoun to the variable introduced by `cls` within the
matched sentence. An empty list marks a local variable with no resumptive
pronoun. The compiler requires [disjoint](glossary.md#disjoint) bindings and rejects competing
`references` or `satisfies` declarations for the same reference. Use
`references` for a [definite](glossary.md#determiner) [antecedent](glossary.md#antecedent). Keep all class and event restrictions
in the emitted fact. A binder alone proves no class membership.

### Evidence inside a question

Use a premise when the clause can stand on its own. Give a read-phase
rule that emits facts `question_assumption: true`. The following additional
declarations allow a complete trailing condition to attach to a compatible
ask. They belong on the premise.

```yaml
question_assumption: true
question_role: policy
question_consumers: [shared-account-cost]
```

For “How much does each player pay if the players split the bill equally?”,
the short ask selects the requested payer. The premise supplies the division
policy. Both readers must match again after [discourse](glossary.md#discourse) resolution. A separate
condition before the question can supply other facts. The new suffix route
accepts one boundary and at most three [coordinated](glossary.md#coordination) parts. An intact ask
that owns all the words takes precedence. Existing numeric recovery and
retained introductions keep their own admission checks.

A property ask may declare `question_subject: shape` when its nominal
`shape` [slot](glossary.md#token-span-and-slot) introduces the object being measured. An opt-in premise can
then take that noun as the [referent](glossary.md#referent) of an attached singular subject. The
premise keeps its own slot name and category. For example, the first token
of a side measurement can be written as follows.

```yaml
- {slot: shape, at_start: true, referential: true, resolved_subject: true,
   cat: equilateral_quadrilateral_noun, number: singular, uncounted: true, bare: true}
```

The same premise reads “A square has a side of 7 inches”, “if it has a
side of 7 inches” and “that has a side of 7 inches”. The ask must supply
a compatible singular noun for a dependent subject. A noun written in
the measurement has its own identity. An attached clause must pass the
ordinary reader and survive final ask selection. The frame records the
written expression, its original span, the supplying reader and any
borrowed host slot. See the section on evidence governed by one question in `docs/deixis.md`.

Use `local_evidence` on an ask for dependent clauses. A [participle](glossary.md#participle), a
controlled [infinitive](glossary.md#infinitive) or a phrase such as “without losing resin” can require
the grammar of the governing question. Declare the fields that the clause
supplies and the roles it borrows. For example, the following declaration
belongs to the explicit recovery template in `mixtures.yaml`.

```yaml
local_evidence:
  - kind: explicit-recovery
    role: event
    status: presupposed
    anchors: [when, solvent, removal]
    connector_slot: when
    fields: [solvent, process, retained]
    borrow: [component]
    through_end: true
```

- `anchors` selects the span of the realized slots. `through_end` extends
  the span through the last [constituent](glossary.md#constituent). Mark a grammatical connector with
  `connector_slot`, `initial_connector` or a preceding `connector` literal.
- `borrow` retains the host's roles. `links` maps a controlled referring
  slot to a borrowed [antecedent](glossary.md#antecedent). Ordinary discourse still resolves independent
  mentions. An optional source can use `when_bound`.
- `fields` names existing `resolves` entries. Each field has one owner.
  The core query excludes these entries. The [consumer](glossary.md#consumer) can select an event,
  goal, policy or state using `ctx.local(kind, role)`. A committed result
  must use every such constituent. Flat query clients retain the combined
  view. A local clause never directly supplies the value of the answer.
- Use `role: input` with `status: specified` for calculation parameters.
  A formula with `dimensions: true` binds the measured parameters in the
  question using the formula's own scope and dimension checks. A parameter
  cannot establish a transaction or a general conversion.
- Keep the proposition being tested, the requested measurement and any
  selectors in the core ask. The reader must resolve their evidence independently.

A constructive `generation.scenario` can end with ordinary rule steps
declaring `attachment: leading` and/or `attachment: trailing`, once each in
that order. Each attached rule must opt into question scope. The generator
checks every step in the full document, then removes each independently.
Only the story steps enter the reusable premise list. See
`arithmetic/rules/capacity-plans.yaml` for a complete two-condition plan.

Use `attachment: relative` instead of a trailing condition to realize a
relative subject supplied by the step. A single premise step can also
vary the placement of the same proposition by seed. For example, the
following step uses the question's `shape` slot and one shared side value.

```yaml
- rule: arithmetic/stated-inherently-equilateral-polygon-side
  subject_forms: {standalone: 'the @shape', leading: 'the @shape', trailing: it, relative: that}
  slots: {shape: 'the @shape', verb: has, side_noun: side, side: '@n inches'}
```

The keys select where the step appears. Each value replaces only its
initial subject slot. The [predicate](glossary.md#predicate) and measured quantities come from
the same declared production in every position. A review of one variant
certifies only the occurrence it actually exercised.

### Evidence for standalone questions

Use `generation.standalone` when independent sampling of the question
[slots](glossary.md#token-span-and-slot) would break agreement or produce an ungrounded reference. For
example, `ask/current-sales-value` can use a speaker or addressee with
a plural subject and a singular period.

```yaml
generation:
  standalone:
    domains: {owner: [my, your], period: [week, month, year]}
    question: {cop: are, owner: '@owner', sales: sales, period: '@period'}
```

The question still uses the ask's match tokens. `names` selects distinct
fixture names, `domains` supplies independent choices and each group in
`variants` supplies joint choices with the same keys. Reference these
variables as `@name` in `question`. Use `include` for optional markers
and `terminal` for punctuation. Explicit slot locks still go through the
ordinary slot generator. The production supplies no evidence or answer.
When a scenario already has suitable independent slots, set
`generation.scenario.surface: true` to reuse them instead.

If a pronoun needs a story [antecedent](glossary.md#antecedent) or another reader wins in isolation,
use `context_required: true` with `context_strategy: evidence` and a
linked `scenario`. The ordinary reader must recover the intended form and
bindings from the complete document. A template variant can override the
inherited `generation` fields. Use either its `scenario` shorthand or its
`generation` mapping.

Use `generation.evidence_rules` when the question already identifies the
participants or measures needed to build the premises. The question can
still be generated alone. For example, a question about each member of
a named list can request a separate holding for every named person.

```yaml
generation:
  evidence_rules:
    - rule: arithmetic/stated-count-holding
      for_each: holders
      bindings: {who: $member, amount: measure}
      surfaces: {verb: has}
```

`for_each` reads a nonempty list of identities from the resolved query.
Bind `$member` in that same step. Each repetition consumes evidence
budget. A step can also specify `identities`, such as `{n: year}`, to
fix the unit while leaving its count free. These fields require a
resolved query and cannot appear inside `evidence_plans`.

An ask with an independently realizable surface can declare
`generation.evidence_plans`. Each alternative may select existing
literal choices in `question` and specify one to three premise `steps`.

```yaml
generation:
  evidence_plans:
    - question: {copula: was}
      steps:
        - {rule: logic/verbal-relation-dobj, bindings: {subj: $agent, v: v, obj: subj}}
        - {rule: logic/ground-copular-was, bindings: {subj: $agent, pred: cls}}
```

A binding maps a premise slot to a question slot. A local variable such
as `$agent` must join distinct steps and stays within this plan. The
generator aligns actual reads, checks the selected ask and query, and
removes each premise in turn to verify necessity. Reviewed mode uses
only replay-valid premises. A plan can use two distinct reviews of the same
rule when they establish different properties of one [witness](glossary.md#witness). Structural
coverage still counts those reviews as one group. Evidence plans cannot
be combined with `context_required` or `evidence_rules`.

Use `generation.scenario` when the question and its premises need a shared
assignment before any of their slots can be realized. On an `ask_variants`
entry, put `scenario` beside `template` so other variants keep their own
generation settings. The plan is exclusive with `evidence_rules`,
`evidence_plans` and required embedding contexts.

```yaml
generation:
  scenario:
    names: [a, b]
    domains: {high: [64, 68, 72], low: [56, 59, 61]}
    question: {a: '@a', b: '@b', dir: taller, aux: is, item: inches}
    steps:
      - rule: arithmetic/current-dimension-amount
        slots: {who: '@a', be: is, size: '@high inches', dimension: tall}
      - rule: arithmetic/current-dimension-amount
        slots: {who: '@b', be: is, size: '@low inches', dimension: tall}
```

* `names` samples distinct project names. `domains` samples each value
  independently. Each list inside `variants` chooses one complete assignment
  of its roles, for example a singular denominator and its plural form.
  A pronoun choice describes one invented [discourse](glossary.md#discourse). It adds no gender
  information to the [lexicon](glossary.md#lexicon). A role beginning with `@` has plan-local scope.
* `question` and `slots` select surface forms in the registered patterns.
  `include` selects optional literals in the question or on the step that
  declares it. A step's `requires` lists the emitted evidence kinds that
  must come from that occurrence of its named rule. Compilation checks
  the declared kinds and replay checks their multiplicities. The reader must
  recover the bindings and admit each named source. `continuation: true`
  attaches a dependent production to its preceding sentence.
* For reviewed combinations, a step can declare
  `review_fields: {worker: [adjusted-rate-base, entity]}`. Give every step
  an independent rule and use the same role on related steps. The two
  entries select an emitted kind (or fact name) and one of its fields.
  A shared role joins compatible reviewed values before trying a question.
  A role shared with a question variant also constrains its realization.
  Reviewed text stays intact. The joined document must preserve each
  occurrence, binding and fact and pass the ordinary minimality checks.
* A step's `review_alternatives` lists other approved readers of the same
  required evidence kinds and fields. Each alternative must satisfy the
  declared contract. The actual reader, occurrence and review ID stay
  attached to the source. Use an alternative only when its participant,
  [predicate](glossary.md#predicate), time and [modality](glossary.md#modal) support the same inference. An optional
  bonus and an already earned bonus have different truth conditions.
* On the plan, `review_bindings` maps existing variables to a shared role
  and a realization. Available realizations are `mention`, `singular`,
  `plural` and `next_weekday`. For example,
  `review_bindings: {athlete: [athlete, mention], next: [day, next_weekday], activity: [activity, plural]}`
  supplies the participant, following day and activity from reviewed
  observations. Fresh generation still uses the authored variants.
* `review_pronouns: {athlete: [owner, subject]}` selects agreeing forms
  from a correlated variant. The participant must come from a reviewed
  mention. Existing references constrain the choice. A source question can
  suggest a spelling among compatible choices. Every pronoun must bind in
  the newly composed document. Explicit user locks must survive replay.
* `owner_links: {money: [0, who]}` checks that the owner of the possessed
  question slot `money` resolves to the participant in slot `who` of step
  zero. Steps are numbered from zero, including continuations. Both slots
  must be supplied by the plan. The verifier checks the full written phrase,
  including a separately bound [possessive](glossary.md#possessive-and-possessor), and compares the resolved
  identities and [referent](glossary.md#referent) numbers after the ordinary document read.
  This check cannot supply a missing antecedent.
* For ordinary clauses without a [premise rule](glossary.md#premise-rule-and-ask-rule), supply `fold` as separate
  tokens and `facts` as the required multiset of ordinary fact kinds.
  The plan can only check the facts the document actually produces.
  A competing rule that takes over a required [fold](glossary.md#fold) blocks the attempt.
* Choose exactly one source of evidence. Use one to six `steps` for a
  linked document, `operands` for measurements after a question pattern,
  or `self_contained: true` when the question slots already contain every
  operand. `terminal: '?'` can close a question after trailing operands.
  Question-local facts stay out of the reusable premise pool.
* Set `surface: true` to use the correlated slots for standalone [specimens](glossary.md#specimen).
  For an ask whose reader or participant requires prior evidence, set
  `generation.context_required: true` and `generation.context_strategy: evidence`
  with a plan containing a named story step. Such a plan requires a full
  document for both generation and replay. An alternate question form can
  declare its own plan when the bindings differ.
  Availability lists these forms in `contextual_forms`. A generated
  `question_status` reports the selected reader, unresolved references
  and answer commitment independently.
* Choose a bounded family with meaningful variation. Keep answers,
  calculations, benchmark examples and reviewed text out of plans.
  Binding, reader, scope and budget failures leave the ask ungenerated.

An ask with `interpretations` defaults to `ask_only` and returns a
[clarification](glossary.md#clarification). Each evidence plan on that ask must name one declared
`interpretation`. Ordinary asks omit that field.

```yaml
generation:
  evidence_plans:
    - interpretation: class-wide
      steps:
        - {rule: logic/universal-every-has, bindings: {cls: cls, pred: pred}}
```

Pass the chosen ID as `interpretation` when generating a confirmed
scenario. Availability reports modes per option. Generation and replay
carry that choice through every read, including evidence removal. In
this example the class-wide plan supplies a [universal](glossary.md#existential-and-universal) law. A separate
existential plan can join membership and possession for one named
witness. Neither plan may choose the interpretation for the caller.

### Premises

| `generation` | Meaning |
| --- | --- |
| `premise` | Default reviewable premise |
| `contextual` | Reviewable with declared surrounding [discourse](glossary.md#discourse) |
| `reader-only` | Recognition support, not offered as a generated premise |
| `safety` | Intercepts invalid/incomplete prose to prevent false fallbacks |

`generation: contextual` requires `generation_context` with at least
one of `before`, `after`, `host` or `question`. The first two are lists of
`sentence` [token](glossary.md#token-span-and-slot) sequences with optional `where` constraints.
A same-sentence `host` supplies a `sentence`, optional `where` constraints
and a `relation`. Its `repeat` list names bindings also used in preceding
discourse. The generator checks the exact source of each contribution.

Use `question` alone for a counted inventory governed by a complete ask.
The premise declares `question_assumption: retained` and starts with a
single `lit` marked `at_start: true`. The reader preserves that introduction
when exactly one comma boundary separates a full premise and a full ask.
An adjacent detached premise can also supply the assumption. A list comma
or a later unrelated question cannot establish that link.

```yaml
generation: contextual
question_assumption: retained
generation_context:
  question:
    rule_id: ask/how-many-more-label-comparative-held
    bindings: {dir: more, aux: does, verb: have}
    identities: {who: place}
    measures: {a: largest, b: smallest}
```

`bindings` pins ask surfaces. `identities` maps ask slots to typed premise
slots. `measures` selects the labels of unique extreme counts on the
same holder. Each mapped slot has one source. Generation and replay use
the ordinary ask grammar and require a clean answer in that local scope.
Removing the inventory or its reader must remove the answer.

| Host relation | Required evidence |
| --- | --- |
| `preceding_verb` (default) | A distinct `rule_id` owns the prefix and the target checks `preceding_verb_category`. |
| `clause` | A distinct prefix premise governs a linked clause, such as a [coordinated](glossary.md#coordination) repayment, partition or plan. |
| `list` | The `rule_id` identifies a header. Ordered `members` name any preceding entries in the supplied prefix. Each entry including the target starts at its own delimiter. `shared_member_units` checks the same qualified unit across counted slots, such as the currency of each price. |
| `antecedent` | The host ends with the participant borrowed by the [relative clause](glossary.md#relative-clause). |
| `report` | The target introduces a report. The host premise follows it in the same sentence. |
| `quantity` | The ordinary [fold](glossary.md#fold) accounts for the exact subject, [predicate](glossary.md#predicate) and counted object. |
| `preposition` | The fold links the subject and event through the stated preposition to the target object. |

The two folded hosts omit `rule_id`. A preposition host requires
`attachment_role` and `object_slot`. A quantity host can also use that pair
to verify a binding-only target against the folded verbal relation.
All borrowed `context_role` slots need surface links into the host.
They participate in agreement and reference checks without consuming
the host's words a second time.

The declared parts must cover the content in order without overlaps.
A different match cannot fill a gap. `target_surface_links` maps a support slot to a
target slot whose entire surface must recur, including list order.
`target_owner_links` binds a support slot to the explicit [possessor](glossary.md#possessive-and-possessor) of
a generated target. For example, `{opening_who: metric}` uses the owner of
“Cato’s balance” as the subject of the opening statement. The target must
be a declared possessed slot. A missing owner or a conflicting binding
blocks generation. The ordinary reader still resolves all references.
`target_identity_links` connects a context slot to
the semantic identity of a target slot. Two entity slots also preserve the
same surface, including grammatical number. List a linked context slot in
`preserve_qualifiers` to require the same [modifier](glossary.md#modifier) on two qualified
nouns. Otherwise linked heads may carry different modifiers, as in
“first month” and “next month”. Counted items can still take
different quantities. `target_category_membership_links` can align features
such as past tense across the supporting and target sentences.
`target_integral_share_links` maps a counted context slot to a target
fraction, ratio or multiplier slot. Generation samples counts that give a whole number of
members for that share. The reader still checks the supplied counts.
`required_fact_counts` checks the composed reading.
`positive_integral_quantities: true` retries a generated context if any
resulting quantity is zero, negative or fractional. This lets a comparison
of discrete possessions yield whole counts without restricting the reader
for continuous measures. For a joint total with an ordered holding ratio,
generation and replay check both implied shares even when the document
contains no individual quantity facts.
`target_commas_after` supplies declared punctuation.
A context's `whole_partition: [population, first_share, second_share]` selects
a compatible supporting count for successive shares across sentences. The
reader independently verifies the count before deriving each group.

For a self-contained rule, `generation_minimum_counts` requires the
generated reading to establish at least that many quantities, all positive
whole numbers. For example, a single sentence can state both a difference
and its anchor. Requiring two quantities catches a missing derived count
when the generated decrease exceeds the anchor. This check applies only
to generation.

### Quantity preferences and linked choices

`generation_quantities` filters existing numeric fillers. Each entry
names a numeric `slot` and gives either an inclusive `min` and/or `max`,
or a non-empty `values` list. A `when` mapping requires all its earlier
[slots](glossary.md#token-span-and-slot) to be present in the named categories. An optional `unit` matches
the [modifier](glossary.md#modifier) of a sized holder. A missing controller leaves the preference
inactive. A rule cannot request an individual range with no available
number. Number words and scales have separate inventories.

```yaml
generation_quantities:
- {slot: rate, when: {units: individual_seating}, values: [1]}
- {slot: rate, when: {units: shared_seating}, min: 2, max: 6}
```

`generation_profiles` selects one set of category preferences per attempt.
`slots` maps slot names to categories. Optional `qualifiers` restricts
modifier categories and `quantities` applies further numeric preferences.
Only slots already present are filtered. An optional site can stay absent.

```yaml
generation_profiles:
- slots: {activity: shopping_activity, site: shopping_site}
- slots: {activity: crew_activity, site: work_site}
```

Exact surface locks retain the reader's gates. When no profile accommodates
the locks, sampling falls back to the rule's ordinary domain. An alternative
does not add a category to the reader or supply a missing fact.
[Capacity rules](../packs/arithmetic/rules/capacity-requirements.yaml)
and [itemized accounts](../packs/arithmetic/rules/itemized-accounts.yaml)
show both forms.

### Reader contrasts

Use `generation_where` for preferences that leave legitimate readings
available. Use ordinary `where` for conditions needed for a sound reading.
When an author explicitly locks a surface, generation can use that [slot](glossary.md#token-span-and-slot)
even if a generation-only category preference or omission would exclude it
from random examples. Reader agreement, role and fraction bounds still
apply. Exploration samples the preferred domain.

A generation preference can narrow word choice with
`bound_requires_category`, align forms with `same_category_membership`
or `same_lemma`, or leave an optional slot `unbound`. For example, two
observations may use different tenses even when the generator favours
parallel tenses. Subject–verb agreement belongs in the reader.

Supply invented **positive reader examples** in `generation_where_examples`.
Follow “Reviewing generation preferences” in the [methodology](methodology.md).
Replaying a bad generated sentence can reproduce the very reader defect that
needs fixing. Keep such sentences in negative tests. For instance, a dog
catching balls is a valid alternative to sampling only human catchers.

Lint requires a clean reading, an admitted fact from the target rule, no
collisions or [quarantined](glossary.md#quarantine) facts and at least one preference that would
exclude the example. Every preference needs evidence. A contextual rule
requires all declared supporting sentences around the target and must meet
`generation_context.required_fact_counts`. For a standalone rule, an example
may include one preceding sentence to demonstrate an `unbound` preference
if the reader resolves the omitted slot's reference to that sentence.
Only the target position can demonstrate the preference.

### Asks and evidence

An ask's `generation` is a mapping, not the premise enum:

| Field | Purpose |
| --- | --- |
| `context_required, context_strategy` | Require `evidence` or `conditional` context |
| `recognition_only` | Allow question-only generation where a separate contextual reader owns the resolved answer. Exclude this reader from both answerable and reviewed-premise generation. |
| `scenario` | Shared [slot](glossary.md#token-span-and-slot) assignments for a bounded generated document or a question with local operands |
| `evidence_rules` | Ordinary [premise rule](glossary.md#premise-rule-and-ask-rule) ids, slot → normalized-query-path `bindings` and optional slot → exact form `surfaces` |
| `slot_sources` | Project reference groups or reference years |
| `slot_categories` | Narrow generated vocabulary while preserving reader structure |
| `where` | Apply `number_compatible`, `same_lemma`, `bound_requires_category`, or `verb_roles_compatible` during ask generation |
| `validated_slot_bindings` | Bind generated slots from normalized reviewed fact fields |
| `validated_source_bindings` | Preserve reviewed source-slot wording, including tense/modality |
| `omit_slots` | Do not realize optional rejection-only capture branches |
| `prefer_omit_slots` | Skip the named slot's own optional group unless a binding inside the group is requested |
| `requires_committed_answer` | Require answer evidence for the declared generation contract |

Context-required asks must declare the strategy and evidence rules together.
Bindings contain no prewritten answer. `evidence` keeps the question intact;
`conditional` embeds an ordinary premise in the supported conditional form.
The full result must still solve through the intended ask.

For example, an evidence step can bind a shared verb [lemma](glossary.md#lemma) and require
`surfaces: {verb: has}` for a singular premise supporting a plural question.
The surface must be licensed by the premise grammar. The final document
must still resolve to the requested query. A binding to `reference_year`
requires an explicit year from the caller. Generation never uses the system
clock to interpret a relative date.

“Smallest answerable” means bounded search for an irreducible generated
premise set. Removing a returned premise must change the selected reading,
its resolved references, scoped assumptions or answer, or cause a decline.
The generator can report that no supported plan was found within budget. “Answerable from validated premises” uses included clean human-positive
evidence and rechecks it against the current runtime; an unrelated valid
review is not sufficient for every ask.

A generated premise's `target_status` reports a structural match;
`clean_reading` additionally requires strict generation, no collisions, no
reading deficiencies and no [lexical](glossary.md#lexicon) relaxations. It is not a human judgment
of meaning. Pinned premise reviews with machine gaps remain in need of
attention even when their grammatical [verdict](glossary.md#verdict) is valid, and cannot supply
clean reusable evidence. Review history remains unchanged.

Project generation fixtures and append-only review/exploration records are
authoring data, not `rulekit/*@1` runtime pack documents. Do not copy review
JSONL into a pack.

## Synthesis

```yaml
format: rulekit/synth@1
rules:
  - id: example/transitive-order
    when:
      - {fact: before, earlier: A, later: B}
      - {fact: before, earlier: B, later: C}
    unless:
      - {fact: before, earlier: A, later: C}
    emit:
      - {fact: before, earlier: A, later: C}
```

Fact patterns bind variables and join shared bindings. `unless` checks the
current store; it is not general natural-language negation. [Saturation](glossary.md#saturation) adds
facts until a fixed point or the round limit. It does not retract earlier
consequences if later evidence appears. Use only fact fields and literals
supported by the [synthesis](glossary.md#synthesizer) runtime; arbitrary YAML keys are not new fact
semantics.

## Units and domain data

Multiplicative conversions use `from, to, factor`:

```yaml
format: rulekit/conversions@1
conversions:
  - {from: metre, to: centimetre, factor: 100}
```

Use `substance` for a conversion valid only for that material.
`scope: cadence` separates conventional rate [projection](glossary.md#recall-and-projection) from general exact
elapsed time. Do not let a substance-specific density or a conventional
calendar factor become a global equivalence.

[Affine](glossary.md#affine) `scales` use `from, to, offset, factor` and compute
`to_value = (from_value + offset) * factor`. They are separate from
multiplicative conversions.

- `formulas` declares `dimensions` and entries with `quantity, expr, scope`
  (`question` or `document`). An optional `reference_surface` names the
  [lexicon](glossary.md#lexicon) entry for the surface where a formula's constant applies.
  For example, `reference_surface: earth` licenses “on Earth” for a
  formula using terrestrial gravity. An explicit different body blocks it.
- Legacy `geometry` entries have `shape, quantity, expr`. Shared shape formulas
  now belong to typed category properties; contradictory legacy declarations
  fail compilation. Legacy entries without a unit contract remain unitless.
- `calendar` supplies `span_units` and optional month numbers.
- `elements` supplies atomic `masses`.
- `contractions` supplies explicit `expansions`.
- `reference` tables declare `name, key, attributes, rows`; attribute
  metadata distinguishes numeric units, year indexing and group keys.
  The optional DuckDB resolver must be available for its aggregation path.
- `quarantine` maps words to reasons and optional tags; it is a vocabulary
  exclusion contract, not a list to work around.

Consult Live schemas for exact nesting and required types. Constants and
domain relationships belong here, not in [consumer](glossary.md#consumer) word lists.

## Guard settings and reserved seams

`rulekit/guards@1` maps registered guard names to settings including
`enabled`. Adding an unknown setting cannot implement a guard. Disabling
a safety check to make one example answer is not a grammar fix.

These schema surfaces are reserved and rejected at compile time if used:

- Pack `activation`: only the default eager `{"always": true}` compiles; custom
  activation expressions fail with `CompileError`.
- `requirements.shapes`: non-empty `rulekit/requirements@1` shape lists fail
  with `CompileError` until a provider loop exists.
- `phase: post-saturation`: fails with `CompileError` when compiled.
- Multi-sentence `sentences` pattern sequences: fail with `CompileError` when
  compiled.
- A declared `overrides` field is not an author-controlled rule-priority
  mechanism; use ordinary structural specificity and collision inspection.

Schema validity, registry compilation, matcher execution, generation
availability, and an answer commitment are separate checks.

## Authoring and troubleshooting

1. Choose the layer: vocabulary/category extension, sentence construction,
   derivation, or ask surface. Reuse an existing contract before adding one.
2. Edit the owning pack document. In the Designer, **YAML reference** opens
   this guide without replacing the current editor or losing unsaved text.
3. Save + validate. Inspect source-linked errors and lint warnings.
4. Read invented positive and negative examples. Inspect matched rules,
   consumed values, facts, collisions, gaps, and the [consumer](glossary.md#consumer)'s decline reason.
5. Generate the target where supported, capture human review, and retest the
   exact pinned text after edits. Test ambiguity and nonsensical neighbours.
6. Run proportionate synthetic tests, curated regression and relevant lint.
   Shared kernel changes warrant broader regression checks. Protected TEST
   remains a separately authorized action.

Typical commands from a development checkout:

```sh
.venv/bin/rulekit --project projects/curated lint
.venv/bin/rulekit --project projects/curated solve "Aven has 4 apples. How many apples does Aven have?" --trace
.venv/bin/rulekit --project projects/curated bench --slice suite
.venv/bin/python -m pytest tests/test_category_inclusions.py
```

| Symptom | First check |
| --- | --- |
| Word is unknown | Loaded packs, [lexical](glossary.md#lexicon) sense, [inflection](glossary.md#morphology-and-inflection), [quarantine](glossary.md#quarantine) |
| Valid word cannot fill a [slot](glossary.md#token-span-and-slot) | Type/category route, morphology, role frame, all `where` [predicates](glossary.md#predicate) |
| Rule matches but no answer | Fact payload, identity/scope, ask query and consumer requirements |
| Competing facts disappear | Collision and specificity evidence; do not add priority |
| Generator is blocked | Availability explanation, missing filler or unsupported structure |
| Generated ask has no scenario | Evidence plan support, required context, search budget |
| Validated-premise mode has few results | Included clean reviews and compatible fact/source bindings |
| Live schema differs from edited code | Running server version; a Python change needs a user-managed restart |

Maintain this guide when a YAML contract changes. Update architecture only
when responsibility or data flow changes; keep per-question history and
validation evidence in tests and benchmark snapshots, and report check results
with the change.

Scoped proportional calculations also retain their population and role evidence:

- `population_evidence` retains member type, owner, indexed collection,
  assessment and boundary independently. Education contributes cohort vocabulary;
  the same partition rules cover people and products in other indexed collections.
  A numeric collection index is an identifier, not a population count. A
  `scale_label` reads a categorical assessment boundary; numeric boundaries remain
  raw operands and are audited in both the premise and question.
  A strict threshold supports its identical strict query or its inclusive
  opposite at the same boundary; the kernel does not invent a grade ordering.
  Unindexed shares reuse ordinary ownership counts for the same owner and member
  type. An indexed share still requires an explicitly matching indexed total.
  An explicit named owner of a plural subject or its preceding indexed collection
  remains a [discourse](glossary.md#discourse) candidate after [condensation](glossary.md#condensation). Later personal and [possessive](glossary.md#possessive-and-possessor)
  pronouns can refer to that owner; competing names remain ambiguous.
- An `enumeration_cat` span can require `enumeration_min_members` (default 1).
  Joint totals require at least two named participants, leaving individual
  earning statements to the ordinary quantity machinery.
- Joint earnings retain the named participants, total, absolute share references,
  and relative share dependencies. Existing `relation` facts can supply pure
  fractional or multiplicative edges. Cycles, conflicting definitions, foreign
  participants, and shares exceeding the total decline.
- Itemized accounts use `expenditure` facts with `basis: quote`, preserving
  quantity, unit price or whole-lot price, and original numeric positions. Shared
  pricing resolves these operands; shared resource arithmetic totals the charges.
  Quotes establish costs, not paid transactions or cash balances. Objects and
  packages use purchase categories. A shared activity/location introduction
  covers work and dining; domain activities and venues enter through subcategories.
  Relative price quotes are per item or package unless explicitly marked as a
  line total. Equal allocation requires a payer count and an equal-split clause.
  `charge_record_noun` supplies bill, invoice, statement, check, tab and account
  as contextual names for those charges. This category does not equate their
  other senses or infer a balance, payment, or settlement from the noun alone.
- `specification_evidence` separates application context, reference input/output ratio,
  explicit ratio reuse, and output demand. A recipe, formula, method, prescription,
  procedure, blueprint or plan supplies no ratio by its name alone. An explicit
  "requires N inputs for every M outputs" or "uses N inputs per M outputs"
  specification and its matching adoption determine a scalable input requirement.
  Counted goods and measured materials share the same rate/unit machinery.
  Observed output/input relationships and population-based demands use shared
  grammar in the same file. Culinary products, activities and portion measures
  enter through subcategories; the rules contain no culinary category gates. The same substance and unit can occur
  in both roles without becoming the same quantity. Unit conversion stays within
  each role. Source-local numeric auditing explicitly includes measured [modifiers](glossary.md#modifier)
  such as an `8-ounce` serving; ordinary consumers retain their existing policy.
- Located yield facts retain the collector, item, station, and site. Ordered site
  references resolve against the order of the two introduced sites; each rate
  uses its own population. A missing comparison standard is licensed only when
  precisely two compatible collectors are established.

- Threshold purchase discounts combine ordinary unit prices (`price` facts) with
  an explicit quantity threshold. Marginal policies reduce only excess units;
  whole-purchase policies reduce all units once the threshold is exceeded.
  Counts, threshold, buyer, item and discount scope must agree. Per-unit asks
  return a uniform paid price; mixed prices require an explicit average ask.
  Zero-unit purchases have no paid per-unit price.
- [Comparative](glossary.md#comparative) purchase budgets reuse `expenditure` pricing and resource totals.
  A stated pair price covers the pair. A requested item list must identify the
  complete referenced basket before a multiplier is applied. Category references
  use `purchase_collection_noun` and the shared `purchase_collection_contains`
  check: every priced item must belong to the requested category. Named group
  intentions can introduce the same collection; they do not create purchases.
  Clothes and ingredients use YAML category membership, while generic goods
  use the existing ownable-object gate. Mixed baskets outside the referenced
  category decline; partial-category subtotals are not inferred.
- Nested collection partitions retain outer counts, inner units per container,
  and `batch_evidence.content_count` per inner unit. An explicit remainder uses
  the total minus the counted partitions. Equal sharing preserves fractional
  results instead of silently rounding physical items.
- Event totals reuse bounded affine-sequence arithmetic from an initial term.
  An initial event plus N further events means N+1 terms. Nominal references
  remain source evidence and do not contribute additional terms.
- Named budget allocations retain fractional destinations and an explicit
  remainder. Every fraction applies to the original, independently bound
  `resource_allocation`; a different owner, overlapping destinations or an
  over-allocation declines. Ordinary accounting establishes the opening balance.


### Personal roles at locations

`arithmetic/rules/role-locations.yaml` owns the general “person is a role at
place [in area]” family. It replaces the education-only budget context and
the separate logic bridge reader. `person`, `role_location` and
`geographic_area` supply the semantic domains; schools remain an organization
subcategory alongside commercial organizations, and ordinary spatial places
are also eligible. These gates describe the stated relationship, not employment.

The rules emit qualified `Membership` for the role and an exact `Atom` for
the complete role/location phrase. [Indefinite](glossary.md#determiner) locations retain their article
in the [predicate](glossary.md#predicate) key and set `indef_obj`, preventing inheritance from a class
restricted to a particular place. A stated area remains in that key rather
than being silently discarded. Existing declared role refinements remain
responsible for deriving a broader role, such as teacher from head teacher.


Review-driven semantic boundaries also apply to generated premises:

- Benefit receipt uses its own verb category; buying a benefit is not inferred.
  Discount fractions are bounded to one whole at the grammar boundary.
- Acquisition and disposal use category-owned verb/theme frames. The acquired
  batch [consumer](glossary.md#consumer) rechecks these frames after resolving pronouns and
  question-local removal, using the same declared item categories.
- Situated roles exclude kinship terms and use organizations or declared
  activity sites. Ordinary role nouns require an article; office
  titles have separate article-free variants of the same template.
- Inventory opening templates bind one intrinsic attribute family (color,
  size, or ripeness), and require distinct subtypes. Sequence and remainder
  descriptors are not independent inventory classes. The overlap linter
  respects modifier-category gates as well as head-noun gates.

Event progressions retain the source fraction in `event-percent-step` evidence;
`25% more` becomes a recurrence factor of `1 + 0.25` only in the consumer, after
source-number auditing. A forecast verb or future [modal](glossary.md#modal) marks a [projection](glossary.md#recall-and-projection).
Projected terms may be fractional and are summed without rounding; unmarked
actual counts must remain whole numbers. Initial, recurring, and queried effects
must agree through the existing object-gated `context_synonyms` contract. The
structural-event vocabulary groups collapse and destruction only for declared
event-result objects, rather than making them unrestricted verb synonyms.

Explicit `.optional` string placeholders work both alone and inside a larger
string. Omitting an ordinary required placeholder remains an error.
