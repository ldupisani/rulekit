# Logical classes and arithmetic

The opt-in logic layer preserves logical statements as typed evidence. The
narrow logic/arithmetic bridge uses exact membership and class constraints to
produce ordinary arithmetic facts. It shares the existing quantity [consumers](glossary.md#consumer)
and accounting machinery rather than introducing another numeric evaluator.

## Pack boundaries

[The logic pack](../packs/logic/pack.yaml) provides its declared logical
readers and [synthesis](glossary.md#synthesizer). Supported facts include phrase-keyed atoms, [quantified](glossary.md#quantifier)
statements, [implications](glossary.md#implication-and-entailment), [disjunctions](glossary.md#conjunction-and-disjunction), and verbal relations. The accepted
fragment is defined by those rules; loading the pack does not enable general
first-order theorem proving.

[Curated](../projects/curated/project.yaml) loads both the logic pack and
[the arithmetic bridge](../packs/logic-arithmetic/pack.yaml). The bridge
depends only on core English and arithmetic. The FOLIO safety project
continues to omit the broad logic readers. COGS and PMB can load logic
without the arithmetic inventory.

The former DIFG definitions now have subject owners. Core English holds
shared vocabulary, attributes, conversions, scales and the [lexical](glossary.md#lexicon) [quarantine](glossary.md#quarantine).
Arithmetic owns numerical questions, geometry, motion and calendar conventions.
Physics supplies scientific units and formulas. Chemistry owns atomic masses
and named formulas. Reference owns dated population observations. The
[DIFG benchmark](../projects/difg/project.yaml) remains independently runnable.

## Evidence shared between readings

A logical description can preserve the truth of a reported observation or
comparison. Its phrase match cannot displace an independent structured
reader or account for a number by itself. The accounting view links a
description only when the structured match covers its meaningful words
at the same occurrence, with compatible participants, [polarity](glossary.md#polarity) and scope.
The underlying facts remain available for a [verdict](glossary.md#verdict). Independent clauses
and unexplained values still block a calculation that needs complete evidence.

Curated keeps ordinary [bare plurals](glossary.md#bare-plural-and-bare-noun). A tendency or an unresolved class
reading cannot supply an exact allocation. The selected word-problem
policies apply to the current question and leave their assumptions in
the answer. An explicit condition stays local to its question.

## Mixed questions and verification

The [mixed suite](../projects/curated/mixed-suite.yaml) extends the 71 shared
questions with twelve independent cases. For example, a teacher who is a
reader starts with four books and buys two. The purchase is two, the
current holding is six, and membership and exact-count [verdicts](glossary.md#verdict) cite their
own supporting facts. A law restricted to teachers at a university requires
evidence of that restriction.

The [class measure consumers](../src/rulekit/kernel/consumers/class_measures.py)
also use named holdings for statistics, require explicit right triangles
for hypotenuses and carry per-item counts into weight or chemical amount.
For the combined allocation, the reference year selects the population
observation. The proof traces 67 kits to 134 samples and 134 moles of water.
The declared formula and atomic masses yield 2.41401 kilograms. The physics
formula yields 23.657298 newtons. Removing any required source or conversion
breaks that proof.

Run `rulekit --project projects/curated bench --slice suite` and
`pytest tests/test_mixed_scope.py tests/test_domain_pack_ownership.py`.
The tests change individual operands, remove sources, check incompatible
scopes and confirm generation under ordinary reading. Standalone generation
and certified premise-to-ask coverage are separate checks. Pending mappings
stay explicit in the [coverage inventory](../projects/curated/ask-coverage.yaml).

## Exact class quantities

A `QuantifiedQuantity` states a quantity for members of a complete class key.
Positive `Membership` or an appropriate `Atom` can license materialization for
a particular participant. A related but nonidentical class, an [existential](glossary.md#existential-and-universal)
statement, or an unproved membership does not establish the universal quantity.

The materializer emits ordinary `Quantity` facts and preserves conflicting
explicit quantities rather than choosing the convenient one.

Implementation: [bridge readers](../packs/logic-arithmetic/rules/core.yaml),
[bridge synthesis](../packs/logic-arithmetic/synth.yaml), and
[kernel synthesis](../src/rulekit/kernel/saturate.py).

## Role derivation and refinement

Pack-declared verb/role mappings can derive a nominal role from an exact
verbal relation. The mapping must preserve the argument, preposition, and
restriction that licensed it. An arbitrary verb or preposition cannot create
a matching membership because its wording seems related.

`ClassRefinement` represents a declared subclass relationship. It differs
from an arithmetic subset and from intersective [predicate](glossary.md#predicate) decomposition.
Refinement retains the complete restricted superclass; dropping its location
or participant restriction would widen the claim.

Definitions: [role categories](../packs/logic-arithmetic/categories/roles.yaml)
and [fact model](../src/rulekit/kernel/model.py).

## Additive class adjustments

A class-scoped adjustment requires a unique compatible inherited baseline.
It is not an unanchored relation to an arbitrary class. Multiple compatible
baselines, missing memberships, undeclared refinements, and contradictory
explicit states must not produce a shortcut answer.

Question-local assumptions can supply a supported membership for that solve.
They do not persist to later questions or turn an assumed state into an actual
one. Explicitly named groups preserve their requested scope; per-holder asks
can return a labelled series instead of a sum.

Tests: [quantified quantities and bridge contracts](../tests/test_logic_quantified_quantity.py).

## Logical verdicts and uncertainty

Logical [consumers](glossary.md#consumer) use the appropriate phrase-keyed and polarity-bearing
facts. Full question coverage matters: reading only an unqualified head cannot
justify a [verdict](glossary.md#verdict) about a restricted phrase. Unsupported or conflicting
premises cannot be treated as a successful negative or uncertainty answer.

Implementation: [logic verdict](../src/rulekit/kernel/consumers/logic_verdict.py)
and [disjunction verdict](../src/rulekit/kernel/consumers/logic_disjunction_verdict.py).
Tests: [logical verdicts](../tests/test_logic_verdict.py),
[verbal logic](../tests/test_verbal_logic.py), and
[quantifiers](../tests/test_quantifier_morphology_and_existentials.py).

See [the corpus reference](corpora.md) for the distinction between opt-in logic
capability and FOLIO's independent arithmetic safety role.
