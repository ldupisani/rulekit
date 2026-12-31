# RuleKit references

RuleKit is a [deterministic](glossary.md#deterministic) reading and reasoning engine. YAML packs supply
language and domain knowledge; the kernel reads explicit structure, derives
typed facts, and answers only when its evidence supports a commitment.

These documents describe implemented behavior, its limits, and the principles
used to evaluate changes. Feature references link to implementation and tests.
Development history and abandoned plans are available through Git history.

## Foundations

| Reference | Use it for |
| --- | --- |
| [Architecture](architecture.md) | Runtime stages, ownership boundaries, representations, and extension points |
| [Terminology glossary](glossary.md) | Plain-English definitions for linguistic, logical, and RuleKit engine terms |
| [Design constraints and failure modes](negative-results.md) | Why identity, scope, accounting, conservative resolution, and independent evaluation matter |
| [Testing methodology](methodology.md) | Synthetic evidence, regression gates, corpus selection, and the [DEV/TEST firewall](glossary.md#evaluation-firewall) |
| [Validation workflow](validation.md) | Focused feedback, revision-bound gates, timing reports, caches and scheduled checks |
| [Generation example audit](generation-example-audit.md) | Evidence for generation preferences, reader boundaries and examples needing context |
| [Curated premise review](curated-premise-review.md) | Batch decisions, evidence for closing generation defects, and the missing-standard diagnostic |
| [Corpus reference](corpora.md) | Corpus purpose, [typed gold](glossary.md#typed-gold), split policies, and the distinction between coverage and independent evidence |

The canonical project instructions and constitution live in
[CLAUDE.md](../CLAUDE.md). Questions for implementation are selected by the user.

## Language and reasoning

| Reference | Implemented capability |
| --- | --- |
| [YAML authoring](yaml-reference.md) | Pack documents, categories, rules, asks, templates, [synthesis](glossary.md#synthesizer), and conversions |
| [Reference resolution](deixis.md) | Participant identity, [deictic](glossary.md#deixis) arbitration, item references, time, and location evidence |
| [Arithmetic answer assumptions](assumptions.md) | Confirmation, evidence, alternatives and the review checklist |
| [Clause scope and assumptions](complementizers.md) | Supported clause routing, comparison [predicates](glossary.md#predicate), and question-local assumptions |
| [Scoped calculations](calculations.md) | Literal values, independent declarations, calculation models and bounded operations |
| [Composition](composition.md) | Typed derivations, recurring budgets, measured regions, batches, mixture ledgers, and evidence accounting |
| [Logic and arithmetic](logic-arithmetic.md) | Exact membership, class quantities, mixed proofs, deictic constraints and the curated suite |
| [Semantic projection](semantic-projection.md) | Semantic graph facts, graph scoring, project boundaries, and supported diagnostics |

## Authoring

New to authoring packs in YAML? Start with
[Getting started with YAML in the Designer](getting-started.md) for a
plain-English walkthrough using ordinary grammar concepts, consult the
[Terminology glossary](glossary.md) whenever an unfamiliar linguistic or
engine term comes up, and read
[Selectional frames guide](selectional-frames.md) for a step-by-step walkthrough
of `selectional_roles`, inheritance, `explicit_frame_only`, and the [Selectional
Roles](glossary.md#selectional-roles-and-frames) matrix.
[Designer and review workbench](authoring-workbench.md) describes traces, safe
YAML editing, generation, human reviews, coverage, and revision-pinned evidence.
Executable worked examples and decline boundaries live in the test modules
linked from each feature reference.
