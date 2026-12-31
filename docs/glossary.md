# Terminology glossary

Plain-English definitions for the linguistic, logical, mathematical, and
engine terms used across the RuleKit reference documentation. Every entry
starts with everyday English examples — no prior linguistics training is
assumed — and then notes how RuleKit uses the concept.

## Quick index

| Topic | Terms covered |
| --- | --- |
| [Words, forms, and word classes](#words-forms-and-word-classes) | [Lexicon](#lexicon), [Lemma](#lemma), [Morphology and inflection](#morphology-and-inflection), [Homograph](#homograph), [Homonym](#homonym), [Sub-sense](#sub-sense), [Closed-class and open-class words](#closed-class-and-open-class-words), [Common noun and proper name](#common-noun-and-proper-name), [Mass noun](#mass-noun), [Bare plural and bare noun](#bare-plural-and-bare-noun), [Determiner](#determiner), [Quantifier](#quantifier), [Partitive](#partitive), [Cardinal and ordinal](#cardinal-and-ordinal), [Possessive and possessor](#possessive-and-possessor), [Adposition](#adposition), [Particle](#particle), [Contraction](#contraction), [Superordinate](#superordinate), [Taxonomy](#taxonomy), [Disjoint](#disjoint) |
| [Verbs, tense, aspect, and voice](#verbs-tense-aspect-and-voice) | [Copula](#copula), [Auxiliary](#auxiliary), [Modal](#modal), [Transitive](#transitive), [Infinitive](#infinitive), [Participle](#participle), [Aspect](#aspect), [Passive voice](#passive-voice), [Factive](#factive) |
| [Clauses, phrases, and sentence structure](#clauses-phrases-and-sentence-structure) | [Constituent](#constituent), [Modifier](#modifier), [Head noun](#head-noun), [Adjunct](#adjunct), [Complement](#complement), [Complementizer](#complementizer), [Relative clause](#relative-clause), [Coordination](#coordination), [Declarative and interrogative](#declarative-and-interrogative), [Predicative](#predicative), [Ellipsis](#ellipsis), [Expletive](#expletive), [Comparative](#comparative) |
| [Reference, meaning, and discourse](#reference-meaning-and-discourse) | [Deixis](#deixis), [Anaphora](#anaphora), [Antecedent](#antecedent), [Referent](#referent), [Coreference](#coreference), [Reflexive and reciprocal](#reflexive-and-reciprocal), [Discourse](#discourse), [Generic](#generic), [Collective and distributive](#collective-and-distributive), [Semantic role](#semantic-role), [Polarity](#polarity), [Paraphrase](#paraphrase) |
| [Logic and quantitative reasoning](#logic-and-quantitative-reasoning) | [Predicate](#predicate), [Existential and universal](#existential-and-universal), [Conjunction and disjunction](#conjunction-and-disjunction), [Implication and entailment](#implication-and-entailment), [Propositional](#propositional), [Verdict](#verdict), [Affine](#affine), [Scalar](#scalar) |
| [RuleKit engine and evaluation terms](#rulekit-engine-and-evaluation-terms) | [Deterministic](#deterministic), [Token, span, and slot](#token-span-and-slot), [Condensation](#condensation), [Saturation](#saturation), [Obligation](#obligation), [Selectional roles and frames](#selectional-roles-and-frames), [Explicit-frame-only](#explicit-frame-only), [Surface-only](#surface-only), [Premise rule and ask rule](#premise-rule-and-ask-rule), [Consumer](#consumer), [Synthesizer](#synthesizer), [Shadowing](#shadowing), [Provenance](#provenance), [Fold](#fold), [Recall and projection](#recall-and-projection), [Attribution](#attribution), [Clarification](#clarification), [Safe decline](#safe-decline), [Quarantine](#quarantine), [Witness](#witness), [Blast radius](#blast-radius), [Specimen](#specimen), [Evaluation firewall](#evaluation-firewall), [Typed gold](#typed-gold) |

---

## Words, forms, and word classes

### Lexicon

The dictionary of words a language system knows. *Lexical* simply means
"belonging to the dictionary or vocabulary" (as opposed to grammatical rules
about sentence structure).

**In RuleKit:** Every word-specific fact — parts of speech (`senses`),
plurals, verb conjugations, and [lemmas](#lemma) — lives in YAML
`rulekit/lexicon@1` pack files, never hardcoded in Python. See
[Lexicon](yaml-reference.md#lexicon).

### Lemma

The base dictionary headword shared by all forms of the same word. For
example, *run* is the lemma of *runs*, *ran*, and *running*; *child* is the
lemma of *children*.

**In RuleKit:** Rules and facts normalize inflected words back to their lemma
so *"bought"*, *"buys"*, and *"buy"* all record `verb=buy`, and *"boxes"* and
*"box"* match the same measure `box`.

### Morphology and inflection

*Morphology* is the study of how words change shape or are built from smaller
pieces (prefixes, suffixes, endings). An *inflection* is a grammatical form
of the same word — such as plural *-s* (*apple* → *apples*), past tense
*-ed* (*walk* → *walked*), or comparative *-er* (*tall* → *taller*) — that
changes tense, number, or degree without creating an unrelated dictionary word.

**In RuleKit:** Inflected forms are declared in the [lexicon](#lexicon) (or
linked via `plural:` and `verb:` blocks) so sentence rules can check singular
vs. plural agreement and tense while storing normalized [lemmas](#lemma).

### Homograph

Two or more words that are **spelled the same** but have different meanings
or parts of speech (whether or not they sound the same). Everyday examples:

- *left* (past tense of *leave*, as in *"She left 3 books"*) vs. *left*
  (direction, as in *"on the left"*).
- *lead* (to guide, verb) vs. *lead* (a heavy metal, noun).
- *second* (a unit of time, noun) vs. *second* (rank after first, ordinal).

**In RuleKit:** Because one spelling can carry multiple parts of speech in a
single `entries:` block (e.g. `senses: [noun, verb]`), rules and categories
check the required part of speech so a noun reading cannot accidentally
satisfy a verb slot, and vice versa.

### Homonym

Two unrelated meanings that share the **same spelling and same part of
speech** (and usually the same pronunciation). Everyday examples: *bank*
(financial institution vs. side of a river), *bat* (flying mammal vs. wooden
sports club), or *spring* (season vs. metal coil). Compare with
[homograph](#homograph), which also covers words that differ in part of speech
or pronunciation.

**In RuleKit:** When one spelling has two unrelated meanings under the *same*
part of speech, `sub_senses:` splits them so categories can include one
meaning without dragging in the other.

### Sub-sense

A finer-grained meaning split inside a single part of speech of a dictionary
entry — used to separate [homonyms](#homonym) such as *charge* (a financial
fee) vs. *charge* (electrical charge), or *pitcher* (a container) vs.
*pitcher* (a baseball player).

**In RuleKit:** Declared under `sub_senses:` in a lexicon entry, allowing a
category to admit only one specific sense (`pitcher#container`) while keeping
the other sense out.

### Closed-class and open-class words

*Closed-class* (function) words belong to small, fixed grammatical sets that
rarely accept new members — articles (*the*, *a*), pronouns (*she*, *they*),
prepositions (*of*, *from*, *in*), conjunctions (*and*, *or*, *if*), and
auxiliaries (*do*, *will*, *can*). *Open-class* (content) words belong to
large, constantly growing sets — nouns (*drone*, *espresso*), verbs
(*download*, *bookmark*), and adjectives.

**In RuleKit:** Closed-class function words form the grammatical skeleton of
rules (often matched via small dedicated categories), while open-class words
are matched through semantic categories rather than literal word lists.

### Common noun and proper name

A *common noun* names a general kind of person, place, or thing (*baker*,
*city*, *apple*, *jar*). A *proper name* (proper noun) names a specific
individual entity (*Sienna*, *London*, *Tuesday*).

**In RuleKit:** Capitalized personal names do not need dictionary entries;
they are recognized automatically as proper names, while common nouns come
from the lexicon and can be gated by semantic categories (such as `person` or
`container`).

### Mass noun

An *uncountable* noun for a substance, material, or abstract quantity that
cannot normally be counted directly as *"one milk, two milks"* without a unit
or container — for example *water*, *flour*, *money*, *sand*, *milk*, or
*time*. Compare with count nouns (*apple*, *chair*), which take numbers and
plurals directly (*"3 apples"*).

**In RuleKit:** Mass nouns pair with measurement units (*"2 liters of milk"*)
or containers (*"3 bags of flour"*) and follow different determiner and
question patterns (*"How much flour..."* rather than *"How many flours..."*).

### Bare plural and bare noun

A noun phrase used **without** an article (*the*, *a*), number (*3*), or other
[determiner](#determiner) in front of it. A *bare plural* is a plural noun
with nothing before it (*"Cats like fish"*, *"Books were donated"*); a *bare
noun* is a singular or mass noun with no determiner (*"Water freezes"*, *"at
school"*). A *bare reference* refers to an entity or class directly without a
count or possessive wrapper.

**In RuleKit:** Bare plurals often make [generic](#generic) or class-wide
statements (*"All dogs are mammals"* / *"Dogs are mammals"*) rather than
referring to a specific numbered batch, so rules distinguish them from counted
or definite noun phrases.

### Determiner

A short word placed in front of a noun to clarify *which* or *how many*
things are meant. Common determiners include:

- **Definite** determiners (*the*, *this*, *that*, *these*, *those*, *her*,
  *their*) — point to a specific, already-known or uniquely identified thing
  (*"the apples"*, *"that jar"*). The *definite article* is *the*.
- **Indefinite** determiners (*a*, *an*, *some*, *any*) — introduce a
  non-specific or newly mentioned thing (*"a box"*, *"an apple"*). The
  *indefinite article* is *a* / *an*.

**In RuleKit:** Definite vs. indefinite determiners govern
[reference resolution](deixis.md): *"the baker"* can link back to a baker
already introduced, whereas *"a baker"* usually introduces a new participant
or a generic unit.

### Quantifier

A word or phrase placed before a noun to express *how much* or *how many*
without necessarily giving an exact number — for example *all*, *every*,
*each*, *some*, *most*, *many*, *few*, *no*, *both*, or *neither*.
*Quantification* is the grammatical or logical use of a quantifier (*a
quantified statement*).

**In RuleKit:** Exact quantifiers (*every*, *all*, *no*, *each*, *both*)
drive logical [universal](#existential-and-universal) /
[existential](#existential-and-universal) rules and distributive arithmetic
(*"each box holds 6 pens"*), whereas vague quantifiers (*some*, *a few*,
*most*) block exact arithmetic claims so the engine safely declines.

### Partitive

A phrase that selects a **part or subset out of a larger whole**, typically
using *of* — for example *"3 of the apples"*, *"half of the flour"*,
*"two-fifths of them"*, or *"a cup of sugar"*.

**In RuleKit:** Partitive rules track both the subset and its parent pool
(requiring compatibility between the part and the whole via
`partitive_measure_compatibility`), so removing *"two-fifths of them"*
correctly scales against the stated total.

### Cardinal and ordinal

A *cardinal* number states a count or quantity (*1*, *2*, *3*, *twelve*,
*forty*). An *ordinal* number states a rank or position in an ordered
sequence (*1st*, *2nd*, *3rd*, *first*, *second*, *last*).

**In RuleKit:** Cardinals supply numeric counts and amounts (`type: number`),
while ordinals index ordered steps, days, or sequence positions
(`type: ordinal`) and must not be confused with item quantities (*"on the
second day"* is not *"2 days"*).

### Possessive and possessor

A *possessive* form shows ownership or association — either a possessive
pronoun/determiner (*my*, *her*, *his*, *their*, *its*) or the *'s* / *s'*
ending (*"Sienna's books"*, *"the team's score"*). The *possessor* is the
owner (*Sienna*, *the team*).

**In RuleKit:** [Condensation](#condensation) bundles possessive noun phrases
into a single unit (`type: possessed`) carrying both the possessor and the
owned item, allowing rules to track whose quantity or attribute is being
discussed.

### Adposition

An umbrella linguistic term covering **prepositions** (which come *before*
their noun phrase, as in English: *"in the box"*, *"from Alice"*, *"per
hour"*) and **postpositions** (which come *after* their noun phrase in some
other languages, or English *"two hours ago"*).

**In RuleKit:** `adposition_roles` declares which prepositional phrases can
attach to which verbs or nouns and what semantic role they carry (for example,
location, origin, destination, or duration).

### Particle

In English grammar, a short adverb-like word (*away*, *out*, *up*, *off*,
*back*, *down*) that teams up with a verb to form a **phrasal verb** whose
meaning shifts as a unit — for example *"give away"*, *"throw out"*, *"use
up"*, or *"pay back"*. Unlike a preposition, a particle does not need its own
object noun phrase (*"She gave 4 books away"*).

**In RuleKit:** Particles can modify the direction or sign of an event verb
(for example *"put"* vs. *"put away"*, *"take"* vs. *"take back"*) and are
attached during phrase reading or matched explicitly in rules.

### Contraction

A shortened spelling that merges two words with an apostrophe — such as
*don't* (*do not*), *doesn't* (*does not*), *didn't* (*did not*), *won't*
(*will not*), *can't* (*cannot*), *it's* (*it is*), or *she's* (*she is* /
*she has*).

**In RuleKit:** `rulekit/contractions@1` expands unambiguous contractions
before rule matching so grammar rules do not have to duplicate patterns for
both full and contracted forms.

### Superordinate

A broader umbrella category that sits *above* more specific member types.
For example, *fruit* is a superordinate of *apple*, *pear*, and *plum*;
*animal* is a superordinate of *cat* and *dog*; *vehicle* is a superordinate
of *car* and *truck*.

**In RuleKit:** Marking a category `superordinate: true` authorizes the
engine to sum distinct subtype counts when asked for the broader total (for
example, adding 3 apples and 4 pears when asked *"How many pieces of fruit
does she have?"*). See [Behavioral flags](yaml-reference.md#behavioral-flags).

### Taxonomy

A hierarchical tree (or directed graph) organizing categories from broad
parents down to narrow children — for example `entity` → `living_agent` →
`person` → `artisan`.

**In RuleKit:** Pack categories form a single-source-of-truth taxonomy via
`parent:` and `includes:` declarations. A word placed in a child category
automatically inherits membership in its ancestor categories.

### Disjoint

Two sets or categories that **cannot overlap** — nothing can belong to both
at the same time. *Disjointness* is the explicit declaration that two
categories exclude each other (for example, *cats* and *dogs*, or *red* and
*blue*, or *purchased items* and *people*).

**In RuleKit:** `disjoint_with:` tells the engine and generator that members
of one category cannot simultaneously count as members of the other, preventing
false overlaps in logic proofs and subtype sums.

---

## Verbs, tense, aspect, and voice

### Copula

A "linking verb" — primarily forms of **be** (*am*, *is*, *are*, *was*,
*were*, *be*, *been*) — that connects a subject to a description, identity,
age, price, or state rather than describing an action. Examples: *"Nora **is**
12 years old"*, *"The rope **was** 8 meters long"*, *"All crows **are**
birds"*. *Copular* means "built around a copula" (a *copular sentence* or
*copular frame*).

**In RuleKit:** Copular rules read static properties, memberships, identities,
and measurements, and are kept distinct from action/event verb rules.

### Auxiliary

A "helping verb" placed before a main verb to express tense, negation,
questions, or passive voice — primarily **do** (*do*, *does*, *did*), **be**
(*is*, *was*, *were*), and **have** (*has*, *had*), plus [modals](#modal).
Examples: *"**Did** Sienna stash 6 medallions?"*, *"She **has** collected 10
coins"*, *"He **does** not own a car"*.

**In RuleKit:** Auxiliaries carry tense and singular/plural agreement
(`number_compatible`) in questions and compound verb phrases while the main
verb stays in its base or participle form.

### Modal

A subtype of [auxiliary](#auxiliary) verb that expresses possibility,
ability, permission, necessity, obligation, or future intent rather than a
plain fact — *can*, *could*, *may*, *might*, *must*, *shall*, *should*,
*will*, *would*. *Modality* is the kind of stance (certainty, obligation,
hypothetical, future) a modal conveys.

**In RuleKit:** Modality matters critically for precision: *"Mira **bought** 5
books"* establishes a real holding, whereas *"Mira **might** buy 5 books"* or
*"Mira **could** buy 5 books"* is non-factual and must not be folded into her
actual count.

### Transitive

A verb that requires a direct object (something acted upon) to complete its
meaning. For example, *buy* is transitive (*"Nora bought **3 apples**"* —
*"Nora bought"* is incomplete), whereas *sleep* is *intransitive* (*"Nora
slept"* needs no object).

**In RuleKit:** Transitive verbs carry an [obligation](#obligation) for both
a subject and a direct object; a rule must bind and satisfy that object before
the reading is considered complete.

### Infinitive

The uninflected base form of a verb, often preceded by *to* — as in *"**to
buy** 4 tickets"*, *"She needs **to save** 20 dollars"*, or after a modal
without *to* (*"He can **run** 5 miles"*).

**In RuleKit:** Infinitive clauses often express goals, purposes, or plans
(*"needs to buy"*, *"plans to make"*) rather than completed events, so rules
route them to goal/requirement facts instead of actual transfers.

### Participle

A verb form used either with an [auxiliary](#auxiliary) to form compound
tenses/passive voice, or like an adjective to describe a noun:

- **Present participle** (*-ing*): *"She is **running**"*, *"the **remaining**
  apples"*.
- **Past participle** (often *-ed* or irregular *-en*): *"He has **eaten** 3
  pears"*, *"the **broken** plates"*, *"10 coins were **found**"*.

*Participial* means "formed from or headed by a participle" (such as a
participial modifier like *"books donated yesterday"*).

**In RuleKit:** Participles are tracked distinctly from finite past-tense
verbs so passive constructions, perfect tenses, and participial modifiers are
read accurately without misattaching subjects and objects.

### Aspect

How a verb describes the **internal time shape** of an action — whether it is
completed, ongoing, or repeated — separate from *tense* (past, present,
future):

- **Perfect** (*has/had + past participle*): a completed action whose result
  still holds (*"Mira **has sold** 4 tickets"*).
- **Progressive** (*is/was + -ing*): an action currently in progress (*"The
  pump **is filling** the tank"*).
- **Habitual**: a regularly repeated or recurring action (*"She **runs** 3
  miles every day"*).

**In RuleKit:** Aspect controls whether a quantity is a one-time completed
change, an ongoing rate, or a recurring per-period schedule.

### Passive voice

A sentence structure where the thing **acted upon** becomes the grammatical
subject, using a form of *be* + a [past participle](#participle) (often with
*by ...* naming the doer, or leaving the doer unstated). Compare active
*"Alice baked **12 pies**"* with passive *"**12 pies** were baked (by
Alice)"*.

**In RuleKit:** Passive rules map the grammatical subject to the semantic
*theme/patient* (what was created, moved, or removed) rather than the *actor*,
so passive events update the right holder or pool.

### Factive

A verb or construction that **presupposes its embedded clause is true**. For
example, *"Nora **knew** that Leo had 5 coins"* or *"Nora **found out** that
Leo had 5 coins"* treats *"Leo had 5 coins"* as a true fact. By contrast, a
*non-factive* verb like *"Nora **thought** / **guessed** / **claimed** that
Leo had 5 coins"* does **not** guarantee that Leo actually had 5 coins.

**In RuleKit:** Only explicitly licensed factive constructions can promote an
embedded clause's quantity into the trusted fact store; non-factive reports
remain quarantined from arithmetic totals. See
[Clause scope and assumptions](complementizers.md).

---

## Clauses, phrases, and sentence structure

### Constituent

A word or contiguous group of words that behaves as a single grammatical
building block inside a sentence — for example, in *"The tall baker in Rome
sold 6 loaves"*, both *"The tall baker in Rome"* and *"6 loaves"* are
constituents, whereas *"baker in Rome sold"* is not.

**In RuleKit:** Rule slots and [spans](#token-span-and-slot) align with
grammatical constituents so modifiers stay attached to the phrase they belong
to.

### Modifier

A word or phrase that narrows, describes, or qualifies another word — such as
an adjective before a noun (*"**red** apples"*), a noun modifying another noun
(*"**glass** jars"*), an adverb modifying a verb (*"ran **quickly**"*), or a
prepositional phrase (*"apples **in the basket**"*).

**In RuleKit:** Modifiers can narrow an item's identity (*red apples* vs.
*green apples*) and are checked against compatibility tables
(`attribute_compatibility`, `adverb_verb_compatibility`) during matching and
generation.

### Head noun

The main, core noun at the center of a noun phrase — the word that determines
what kind of thing the phrase refers to and whether it is singular or plural.
In *"the 6 shiny silver **medallions** on the shelf"*, the head noun is
**medallions**.

**In RuleKit:** [Condensation](#condensation) extracts the head noun as the
unit's primary `measure` or `entity` while preserving attached counts,
determiners, and [modifiers](#modifier).

### Adjunct

An **optional** phrase that adds extra background information — such as when,
where, why, or how something happened — without being grammatically required
by the verb. In *"Mira sold 5 pies **yesterday** **at the market**"*, both
*"yesterday"* and *"at the market"* are adjuncts; removing them still leaves a
complete sentence (*"Mira sold 5 pies"*).

**In RuleKit:** Adjuncts supply time, location, or purpose context that scopes
facts without changing the core participants of the verb.

### Complement

This word has two distinct technical uses across the documentation:

1. **In grammar:** A phrase that a verb, noun, or preposition **requires** to
   complete its meaning (the opposite of an optional [adjunct](#adjunct)) —
   for example *"that he left"* in *"She knew **that he left**"*, or *"10
   meters long"* in *"The rope is **10 meters long**"*.
2. **In sets and arithmetic:** The **remaining portion** of a whole after one
   subset is accounted for — for example, if 3 of 10 apples are rotten, the
   complement is the remaining 7 good apples.

**In RuleKit:** Both uses appear: clause rules handle grammatical complements
([complementizers](#complementizer)), and partition rules compute set
complements (`partition-complement`) when a whole is exhaustively split.

### Complementizer

A connecting word — most commonly **that**, **whether**, or **if** — that
introduces an embedded clause acting as the [complement](#complement) of a
verb or adjective. Examples: *"She noticed **that** 4 chairs were missing"*,
*"He asked **whether** the train arrived"*.

**In RuleKit:** Complementizer rules decide whether an embedded clause states
a real fact (under a [factive](#factive) verb), states a condition, or poses a
nested question. See [Clause scope and assumptions](complementizers.md).

### Relative clause

A descriptive clause attached right after a noun — usually introduced by
*who*, *which*, or *that* (or sometimes omitted) — to identify or describe that
noun. Examples: *"the baker **who owns the shop**"*, *"the apples **that Mira
picked**"*, *"the box **she carried**"*.

**In RuleKit:** Relative clauses can qualify which participant or batch is
meant and must stay scoped to the noun they modify rather than leaking facts
onto the wrong entity.

### Coordination

Joining two or more words, phrases, or clauses of equal grammatical standing
with a **coordinator** (*and*, *or*, *nor*, *but*). Each joined piece is a
**conjunct** (for *and*) or **disjunct** (for *or*), and the combined phrase
is *coordinated* or *conjoined* — for example *"Mira **and** Leo"*, *"3 apples
**and** 4 pears"*, or *"She bought 5 pens **and** gave 2 away"*.

**In RuleKit:** Coordination rules determine whether joined items share a
single subject, verb, or total, or whether each conjunct emits its own
separate fact.

### Declarative and interrogative

Sentence moods distinguished by purpose:

- **Declarative:** States a fact or premise (*"Sienna stashed 6
  medallions."*).
- **Interrogative:** Asks a question (*"How many medallions did Sienna
  stash?"*, *"Did Sienna stash 6 medallions?"*).

**In RuleKit:** Declarative sentences are routed to
[premise rules](#premise-rule-and-ask-rule) (`match: sentence:`);
interrogative sentences are routed to [ask rules](#premise-rule-and-ask-rule)
(`match: question:`).

### Predicative

Used **after** a linking verb ([copula](#copula)) to describe the subject,
rather than placed directly in front of a noun. Compare predicative *"The rope
is **long**"* / *"How **long** is the rope?"* with attributive *"a **long**
rope"*.

**In RuleKit:** Predicative dimension and property rules read statements and
questions where the quality or measurement follows *is*/*was*/*are*/*were*.

### Ellipsis

Leaving out one or more words that the listener can recover from the
surrounding context without repeating them. An omitted word is **elided**, and
a shortened phrase using ellipsis is **elliptical**. Examples: *"Mira has 6
apples and Leo has 4 [apples]"*, *"Alice is taller than Bob [is tall]"*, or
*"12 books altogether"*.

**In RuleKit:** Elided-measure and elliptical-comparison rules recover the
missing noun or standard strictly when the surrounding clause supplies a
unique, unambiguous target; otherwise the engine declines.

### Expletive

In linguistics (unrelated to swear words!), a **grammatical placeholder word**
that fills the subject position of an English sentence without referring to
any actual person, place, or thing. The two main English expletives are
existential **there** (*"**There** are 12 chairs in the room"*) and dummy
**it** (*"**It** takes 3 hours to drive there"*, *"**It** costs 5 dollars"*).

**In RuleKit:** Expletive pronouns are kept separate from real referential
pronouns (*there* as a place, *it* referring to an earlier object) so the
engine does not try to resolve *"there"* or *"it"* to a participant in the
story.

### Comparative

A word or construction that compares two quantities or degrees — using *-er*
or *more* / *less* / *fewer* (*"3 **more** apples **than** Leo"*, *"twice as
**tall** as"*, *"5 years **older** than"*).

**In RuleKit:** Comparative rules emit directional `Relation` facts linking a
subject and a comparison standard with an additive offset or multiplicative
factor.

---

## Reference, meaning, and discourse

### Deixis

Words whose meaning **depends on who is speaking, who is mentioned nearby, or
when and where a sentence occurs** (*deictic* expressions). Examples include
pronouns (*she*, *they*, *them*), demonstratives (*this*, *those*), time
markers (*yesterday*, *now*, *next week*), and place words (*here*, *there*).

**In RuleKit:** Deictic resolution binds pronouns, demonstratives, times, and
locations to explicit [antecedents](#antecedent) within strict scope rules,
and refuses to guess when multiple candidates compete. See
[Reference resolution](deixis.md).

### Anaphora

Referring back to something **already mentioned earlier** in the text using a
shorter stand-in expression (an **anaphor**, or *anaphoric* expression).
Examples: *"Mira bought 6 apples. **She** ate 2 of **them**."* (*She* points
back to *Mira*; *them* points back to *the 6 apples*; *"the green **ones**"*
points back to an earlier noun like *apples*).

**In RuleKit:** Anaphoric forms (`anaphoric:` in lexicon packs and pronoun
resolvers in the kernel) resolve strictly to compatible earlier
[antecedents](#antecedent) — checking number, animacy, and measure
compatibility.

### Antecedent

The earlier word or phrase in a passage that a pronoun or other
[anaphoric](#anaphora) expression refers back to. In *"The baker bought 10
eggs. She dropped 2 of them."*, **the baker** is the antecedent of *She*, and
**10 eggs** is the antecedent of *them*.

**In RuleKit:** Every resolved pronoun or back-reference records its exact
antecedent in [provenance](#provenance); if no unique compatible antecedent
exists, the reference stays unresolved and the engine declines.

### Referent

The actual person, object, group, time, or place in the story that an
expression points to. Two different phrases can share the same referent — for
example *"Sienna"*, *"the artisan"*, and *"she"* can all pick out the same
person. *Referential* means "actually pointing to a specific entity" (as
opposed to an [expletive](#expletive) or [generic](#generic) phrase).

**In RuleKit:** Quantity accounting groups facts by canonical referent so
changes to *"Sienna"* and *"she"* update the same account only when
[coreference](#coreference) is established.

### Coreference

When two or more expressions in a passage refer to the **same
[referent](#referent)** — for example *"Mira"* and *"she"*, or *"the jar"*
and *"it"*.

**In RuleKit:** Coreference is established conservatively through explicit
identity statements, unambiguous pronoun resolution, or exact descriptor
matching — never by guessing across rival candidates.

### Reflexive and reciprocal

- **Reflexive** pronouns (*myself*, *herself*, *himself*, *itself*,
  *themselves*) refer back to the **same** participant as the clause's
  subject (*"Mira kept 3 coins for **herself**"*).
- **Reciprocal** expressions (*each other*, *one another*) describe a mutual
  two-way relationship between members of a group (*"Alice and Bob traded
  cards with **each other**"*).

**In RuleKit:** Reflexives bind exclusively to their governing clause's
subject, while reciprocals stay attached to the group rather than collapsing
into a one-way transfer.

### Discourse

A connected sequence of sentences forming a passage or problem (as opposed to
a single isolated sentence). Discourse-level phenomena include pronouns
pointing across sentences, running totals updated step by step, and
chronological order of events.

**In RuleKit:** The kernel runs a multi-sentence discourse loop that resolves
cross-sentence references and accumulates facts sentence by sentence on a
shared blackboard.

### Generic

Referring to a **kind or class in general** rather than a particular
individual instance — for example *"A cat has 4 legs"*, *"Books cost 5
dollars"*, or *"Apples are fruit"*.

**In RuleKit:** Generic statements supply reusable unit prices, per-item
rates, or class rules, and are kept strictly separate from holdings owned by a
specific named individual.

### Collective and distributive

Two ways a quantity or property can apply to a group of participants:

- **Collective:** Applies to the **group as a single combined total** (*"Mira
  and Leo collected 20 shells **together**"* → 20 shells in all, not 20 each).
- **Distributive:** Applies **individually to each member** of the group
  (*"Mira and Leo **each** collected 20 shells"* → 20 for Mira and 20 for Leo,
  40 in all).

**In RuleKit:** Rules never guess between collective and distributive
readings; explicit markers (*together*, *combined*, *each*, *apiece*) select
the reading, or the engine asks for [clarification](#clarification) / declines.

### Semantic role

The real-world part a participant plays in an action, regardless of word
order or active/passive grammar:

- **Agent** (or *actor*): the doer who intentionally performs the action
  (*"**Alice** gave 3 coins to Bob"*).
- **Theme** (or *patient*): the thing moved, created, changed, or affected
  (*"Alice gave **3 coins** to Bob"*; *"The vase broke"*).
- **Recipient**: the participant who receives something (*"Alice gave 3 coins
  to **Bob**"*).

**In RuleKit:** [Selectional roles](#selectional-roles-and-frames) use these
semantic roles to check whether a given noun makes sense in a verb's subject,
object, or recipient slot.

### Polarity

Whether a word, clause, or change is **positive/affirmative** or
**negative/reversing**. In grammar, *negative polarity* refers to negation
(*not*, *never*, *no*) or words sensitive to negation (*any*, *yet*). In
quantitative reasoning, polarity tracks whether an event **adds** (`+1`, e.g.
*bought*, *found*, *received*) or **subtracts** (`-1`, e.g. *spent*, *lost*,
*gave away*).

**In RuleKit:** Every change event must have explicit polarity from category
data before the [fold](#fold) will add or subtract it; ambiguous or negated
clauses cannot silently change a total.

### Paraphrase

A different way of phrasing the **same underlying meaning** — for example
*"Mira has 3 more apples than Leo"* and *"Leo has 3 fewer apples than Mira"*,
or *"How many apples are left?"* and *"How many apples remain?"*.

**In RuleKit:** Paraphrases are tested systematically to confirm that
equivalent English phrasings emit equivalent facts and produce the same
answer without overfitting to a single wording.

---

## Logic and quantitative reasoning

### Predicate

Used in two related ways in the documentation:

1. **In grammar and logic:** A statement or property asserted about one or
   more subjects (e.g. *is a mammal*, *lives in Rome*, *is taller than*).
2. **In RuleKit YAML (`where:`):** A true/false condition checked across
   matched slots of a rule — for example `distinct`, `number_compatible`, or
   `verb_roles_compatible`. See
   [Cross-slot predicates](yaml-reference.md#cross-slot-predicates).

### Existential and universal

The two core quantifiers of formal logic:

- **Universal** (*all*, *every*, *every single*, *no*): makes a claim about
  **every** member of a class (*"All bakers wake up early"*).
- **Existential** (*some*, *at least one*, *there is a*): claims that **at
  least one** member exists (*"Some bakers live in Rome"*, *"There are 5
  birds on the fence"*).

**In RuleKit:** Logic rules keep universal and existential facts distinct so
a claim about *some* members is never over-generalized to *all* members.

### Conjunction and disjunction

Logical ways of combining statements:

- **Conjunction** (*AND*): true only when **both** parts are true (*"A and
  B"*).
- **Disjunction** (*OR*): true when **at least one** part is true (*"A or
  B"*). *Disjunctive* means "expressed with *or*".

**In RuleKit:** Logic proofs track whether premises are conjunctive (both
hold) or disjunctive (alternatives where elimination requires ruling out the
other branches).

### Implication and entailment

- **Implication** (*if P, then Q*): a conditional rule stating that whenever
  P holds, Q must also hold.
- **Entailment**: when a conclusion follows **necessarily and logically** from
  the given premises (if the premises are true, the conclusion cannot be
  false).

**In RuleKit:** A statement *entails* a verdict or quantity only when a
complete chain of licensed premises and rules establishes it without hidden
assumptions.

### Propositional

Relating to whole true/false statements (**propositions**) and logical
operations on them (*and*, *or*, *not*, *if-then*), as opposed to counting
objects or solving arithmetic word problems.

**In RuleKit:** Propositional valuations in the `logic` / `calculations`
packs are kept strictly separate from ordinary discourse assertions so a
truth-table problem cannot leak facts into narrative reading.

### Verdict

A logical truth judgment — **True**, **False**, or **Uncertain** — returned
by logic reasoning questions instead of a number.

**In RuleKit:** Logic [consumers](#consumer) emit typed verdicts (`True`,
`False`, `Uncertain`), keeping logical answers distinct from both numeric
answers and [safe declines](#safe-decline).

### Affine

A linear relationship that includes **both a scale factor and a constant
shift** (`y = a × x + b`, where `b ≠ 0`). Everyday examples:

- **Temperature conversion:** Celsius to Fahrenheit (`F = (9/5) × C + 32`)
  is affine because `0 °C ≠ 0 °F` (unlike meters to feet, which is purely
  proportional with `b = 0`).
- **Offset comparisons:** *"Mira has 4 more than twice as many coins as
  Leo"* (`M = 2 × L + 4`).

**In RuleKit:** Affine conversion tables (`rulekit/affine-conversions@1`)
handle temperature scales, and affine relation facts handle combined
multiplier-plus-offset comparisons.

### Scalar

A single plain numeric quantity (a magnitude like `6`, `0.4`, or `25%`), as
opposed to a multi-part structure like a coordinate point `(3, 4)`, a date,
or a labeled collection.

**In RuleKit:** Scalar values and scalar category properties (`attrs:`) enter
arithmetic expressions, unit conversions, and formulas directly.

---

## RuleKit engine and evaluation terms

### Deterministic

Always producing the **exact same output** for the exact same input, with no
randomness, statistical guessing, or language model at runtime.

**In RuleKit:** Every read, fact, proof step, and decline is 100%
reproducible from the YAML packs and kernel code.

### Token, span, and slot

- **Token:** A single lexical unit in a sentence after tokenization and
  [condensation](#condensation) (either one word like *stashed* or a grouped
  phrase like *6 medallions*).
- **Span:** A contiguous slice of tokens covering a phrase or sentence match
  (shown as start..end indices, e.g. `0..5`).
- **Slot:** A named placeholder inside a rule's `match:` pattern (such as
  `entity`, `verb`, `qty`, or `item`) that binds to a matching token or span.

### Condensation

The early pipeline stage that bundles adjacent words into a single
grammatical unit *before* sentence rules run — for example collapsing `6` +
`medallions` into one counted phrase (`count=6, measure=medallion`), `the` +
`baker` into one definite noun phrase, or `has` + `stashed` into one verb
unit.

**In RuleKit:** Condensation keeps premise and ask rules compact and general
instead of repeating every possible determiner, number, or auxiliary
combination. See [Architecture](architecture.md).

### Saturation

Running all matching rules and fact-derivation passes repeatedly until a
fixed point is reached and **no new facts** can be derived — at which point
the reading is *saturated*.

**In RuleKit:** Saturation lets multi-step derivations (such as resolving a
chain of comparisons or synthesizing intermediate rates) complete in a
deterministic order regardless of which sentence came first.

### Obligation

A grammatical requirement that a word introduces into a sentence — for
example, a [transitive](#transitive) verb expects a subject and an object,
and a preposition expects an object.

**In RuleKit:** Rules declare which obligations they `satisfies:`;
unsatisfied obligations flag an incomplete parse so a rule cannot fire on a
fragment of a sentence while ignoring a vital clause. See
[Numbers and grammatical obligations](yaml-reference.md#numbers-and-grammatical-obligations).

### Selectional roles and frames

A **selectional role** declares what *kinds* of nouns (categories) can
validly fill a verb's grammatical positions — who can do the verb (`actor`),
what it can act on (`theme`), who can receive it (`recipient`), and so on. A
verb category's set of role constraints is its **selectional frame**.

**In RuleKit:** `selectional_roles:` on verb categories prevents nonsense
readings (like *"The workbench engraved 3 lanterns"* or *"The giraffe stashed
6 medallions"*) during both parsing and sentence generation. See
[Selectional frames guide](selectional-frames.md).

### Explicit-frame-only

A flag (`explicit_frame_only: true`) on a verb category's
[selectional frame](#selectional-roles-and-frames) that keeps that
specialized frame **asleep by default** during general rule matching. It only
activates when a specific rule explicitly opts into it via `frame_categories`.

**In RuleKit:** Used when one verb has both a common general meaning and a
narrow domain-specific frame (for example *spend* for time vs. money) so the
narrow frame does not interfere with general rules. See
[Selectional frames guide](selectional-frames.md).

### Surface-only

A flag (`surface_only: true`) on a category indicating that its membership is
used only for **surface word matching** (matching the literal form of a word
in a sentence pattern) and should not propagate up into semantic taxonomy
inferences or superordinate totals.

### Premise rule and ask rule

The two halves of a RuleKit rule pack (`rulekit/rules@1`):

- **Premise rule** (`rules:`): matches a [declarative](#declarative-and-interrogative)
  statement and emits one or more typed facts into the fact store.
- **Ask rule** (`asks:`): matches an [interrogative](#declarative-and-interrogative)
  question and routes it to a [consumer](#consumer) that computes the answer
  from those facts.

### Consumer

A built-in calculation or verdict resolver in the kernel that takes an
[ask rule's](#premise-rule-and-ask-rule) structured query, inspects the
derived facts, enforces precision guards, and returns either a committed
answer or a [safe decline](#safe-decline).

### Synthesizer

A fact-to-fact derivation rule (`rulekit/synthesis@1`) that combines existing
facts to produce a new derived fact — for example combining a unit price and a
quantity to synthesize a total cost — without needing a dedicated sentence
pattern for every combination. *Synthesis* is the stage that runs these rules
during [saturation](#saturation).

### Shadowing

When two rules both match the same sentence span, the more specific rule wins
and the broader rule is **shadowed** (suppressed) so the sentence is not
counted twice.

**In RuleKit:** Shadowed matches remain visible as amber bars in the
Designer's Span Chart so authors can verify why a narrower rule took
precedence.

### Provenance

The complete audit trail recording **which sentence, rule, and upstream
facts** produced every derived fact and every step of a final answer. In the
Designer, this dependency graph is displayed as the **Provenance DAG**
(directed acyclic graph).

**In RuleKit:** Provenance ensures every committed answer can be traced back
to explicit text evidence and lets validation checks verify that a rule
genuinely contributed to the proof.

### Fold

The accounting pass that walks a participant's timeline of state and change
facts in chronological order — starting from an opening holding, applying
signed additions and subtractions, and checking for gaps or uncounted
changes — to compute a resulting quantity.

**In RuleKit:** If an uncounted event, an ambiguous polarity, or a missing
opening balance interrupts the fold, the fold declines rather than returning a
partial total.

### Recall and projection

Used in two complementary areas of RuleKit:

1. **In answer verification (`ask-coverage.yaml`):**
   - **Recall:** Answering by directly retrieving a quantity or attribute
     explicitly stated by a premise (e.g. stating *"car travels 56 meters in 7
     seconds"* and asking *"How many meters does the car travel?"* → `56`).
   - **Projection:** Answering by computing a derived value from one or more
     premises (e.g. asking *"What is the speed of the car?"* → `56 / 7 = 8`).
2. **In semantic graphs (`semantic-projection.md`):** Turning a parsed
   sentence's facts into a normalized graph of nodes and semantic edges
   (**semantic projection**).

### Attribution

Used in two closely related ways in RuleKit:

1. **Participant attribution:** Recording which participant, holder, or
   account owns a stated quantity, transfer, or event — refusing to guess
   when multiple participants could be responsible.
2. **Rule attribution (in coverage validation):** Verifying that a **specific
   named rule** is genuinely responsible for a committed answer — tested by
   temporarily removing that rule from the registry and confirming that the
   answer disappears or changes rather than being silently produced by an
   unrelated backup rule.

### Clarification

A structured follow-up prompt emitted when a passage has more than one valid
grammatical or pragmatic reading (for example, a collective vs. distributive
interpretation) and the engine requires the caller to confirm which
interpretation was intended before committing an answer.

### Safe decline

RuleKit intentionally refusing to answer when evidence is missing,
ambiguous, ungrammatical, or outside its verified rules. Under RuleKit's
precision-first constitution, a decline is safe and expected, whereas a
**confident wrong** (committing an incorrect answer) is a defect.

### Quarantine

A pack file (`quarantine.yaml`) listing surface words or inflections that are
deliberately **withheld** from automatic admission into the active lexicon
(for example, ambiguous spellings or collisions with proper names) until they
are explicitly reviewed and resolved.

### Witness

Used in two places in RuleKit:

1. **In logic and reference reasoning:** A concrete individual, event, or
   example that demonstrates an [existential](#existential-and-universal)
   claim is true — for example, *"Mira is a baker who lives in Rome"* supplies
   a witness for *"Some baker lives in Rome"*.
2. **In static lint (`rulekit lint`):** A concrete example word or token
   sequence showing a potential overlap or conflict between two rules or
   categories.

### Blast radius

The set of downstream rules, asks, and categories reported by `rulekit lint`
that depend on a given category or lexicon entry and could be affected by
editing it.

### Specimen

A synthetic English sentence (or question scenario) automatically generated
from a rule's pattern and category constraints in the Designer's **Generate**
workspace so human reviewers can inspect whether the rule accepts only
natural, intended English.

### Evaluation firewall

RuleKit's strict separation between **DEV** data (which developers may inspect
to diagnose failures and design general rules — split into `dev-train` and
`dev-holdout`) and protected **TEST** / generalization slices (which remain
uninspected and require explicit authorization to evaluate). See
[Testing methodology](methodology.md).

### Typed gold

A benchmark ground-truth answer annotated with its **expected answer type**
(such as `number`, `text`, `verdict`, or `unit-quantity`) rather than an
untyped string, ensuring that a numeric guess can never accidentally match a
text or logic verdict. See [Corpus reference](corpora.md).
