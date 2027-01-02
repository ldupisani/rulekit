# Reference resolution, time, and location

A [deictic](glossary.md#deixis) expression is interpreted relative to a reference point, or *origo*.
RuleKit shares a conservative arbitration mechanism across supported reference
constructions. Eligibility comes from typed evidence; proximity alone does
not establish a compatible participant or item.

## Arbitration

[The deictic resolver](../src/rulekit/kernel/deixis.py) represents candidates
with a dimension, identity, payload, and available position information. An
origo supplies the reference point. Caller-provided distances and filters
express the construction's evidence.

The winning candidate must be strictly nearer than every surviving rival.
Ties remain unresolved. With constant distance, this becomes exactly
“one compatible candidate or decline.” Filters only shrink a candidate pool;
they cannot supply an [antecedent](glossary.md#antecedent) that was absent from the evidence.
The journal records candidates, exclusions, distances, and the result.

This primitive is shared machinery, not a [universal](glossary.md#existential-and-universal) nearest-mention rule.
A changed distance function changes interpretation and requires its own
regression evidence. See [resolver tests](../tests/test_deictic_candidate_resolution.py).

## Reported events and changes of state

An explicit count can support literal [recall](glossary.md#recall-and-projection) even when its verb narrows
the actor or object to a different category. For example, “Mira downloaded
four kittens” reports four. It supplies no basis for increasing an inventory
of kittens. The [fold](glossary.md#fold) keeps the rejected frame names in
`provenance.outside_event_frames`. An event total retains the source and
reports this limitation. A holding calculation that would need the event
declines, including when there is an earlier balance. Silently discarding
the event would leave the balance unverified. The same restriction applies
to per-item products. Adding “Each kitten has four legs” cannot establish
that Mira acquired sixteen legs. In “Mira downloaded four files and three
kittens”, the file count remains independently usable.

One applicable frame must support the arguments together. A sibling
sense cannot contribute just the missing actor or object. A statement
outside a narrowed frame still needs the requested participant, action,
item, period and place for recall. Missing vocabulary alone supplies no
[disjointness](glossary.md#disjoint) evidence.

## Ownership and resulting value

After a single completed coin exchange and an explicit valuation of a
subset, “the value of Nora's cash” and “the total value of her money now”
can select the same resulting holding. The pronoun must resolve to Nora.
The present instant can refer to that unique result. “Today” requires a
calendar link even though both markers have offset zero.

The question retains its monetary noun and optional time marker. The
matched reference retains the owner, label and qualifiers. A matching
owner alone cannot license “her other money”, “her earnings” or a
separate account balance. See the [scope controls](../tests/test_exchange_valuation_scope.py).

## Totals, inquiries and reporting periods

Moving a total marker to the front of a sentence preserves the holder,
action, time and restrictions. “In total they have 12 books” needs a
resolved group before it can constrain a comparison. “In total the coach
has 12 books” says nothing about the team's holdings. A question that
adds a place, period or description requires evidence for that restriction.

“The woman wonders how many panels Mira can collect in two days” names
two participants. The interval belongs to Mira's possible activity.
The inquiry supplies neither a collection event nor a rate. A later
totality event needs its own actor, compatible content and interval.
Competing [antecedents](glossary.md#antecedent) leave a personal pronoun unresolved.

“Last week” names a period relative to the speech time. “The last day”
can mark an endpoint inside a longer interval. It cannot supply yesterday's
date. The reporting unit also does not establish how long anyone worked.
See the [account contrasts](../tests/test_activity_account_periods.py) and
[totality tests](../tests/test_portioned_whole_totality.py).

## Position within a work

“The final chapter of the book” supplies a position relative to one work.
“Last” can also refer to recency. The partial-section reader retains the
marker and the work reference. A completed-extent question can resolve
that marker only with a unique, unrestricted count of the same kind of
section in the same work. The journal records this choice under
`terminal-section-position`. The computed index must immediately follow
the completed sections, and further sections cannot follow the endpoint.
An [ordinal](glossary.md#cardinal-and-ordinal) can supply its own index. “Previous” and “remaining” cannot.
For a four-chapter book with twenty pages per chapter, three complete
chapters and eight pages of the last chapter give 68 pages. Changing
“of the book” to “of another book” breaks the link to that count.

See the [event and section boundaries](../tests/test_event_frame_boundaries.py)
and [category matrix checks](../tests/test_category_matrix_symmetry.py).

## Implicit comparison amounts

For “John paid twice as much”, the comparison has no named standard or
unit. Its rule requires an amount measure and opts into `anaphor_same_action`.
Event verbs must share a [lemma](glossary.md#lemma). Holding verbs share the existing state key.
The verb's declared `amount` role can narrow the allowed units further.
For example, payments require money, while spending can refer to money
or elapsed time. A book count or an earning cannot anchor a payment,
even if it is the only preceding quantity.

The journal records which candidates failed the measure or action filter.
Two eligible amounts remain ambiguous even when their values agree.
“As many” still accepts object counts, and distance comparisons retain
their own motion and length categories.

## Monetary amounts

“Sam has 20 pounds” leaves the unit open between mass and money. Asking
about money cannot settle that ambiguity. “He spent 5 pounds” can support
a balance of 15 because the pronoun resolves to Sam and the payment uses
the same unit. Mary's payment, a posted price, or a credit limit cannot
establish the meaning of Sam's holding.

[Measure resolution](../src/rulekit/kernel/measures.py) checks each holding
against transactions for the same participant, time and assumption scope.
An amount someone could spend cannot establish an actual payment. One
eligible payment cannot bring an incompatible transaction into the balance.
A price must link to a unique purchase event for that buyer. The original
holding keeps its [lexical](glossary.md#lexicon) ambiguity. Event questions select the requested
activity, and a combined balance requires support for every included amount.
Mixed denominations stay ambiguous. Naming a unit in the question supplies
no exchange rate.

The same distinction applies to “bucks”. A count can be repeated without
settling its meaning. Only financial evidence in the relevant balance
can support the monetary reading. A count of banknotes supplies no face
value. Euros and the € symbol share a denomination, with no implied
conversion to dollars.

See the [monetary scope tests](../tests/test_monetary_disambiguation.py)
and [lexical admission controls](../tests/test_lexical_admission.py).

### Purchases inferred from cash balances

An outing can identify a buyer, a product and an optional shopping site.
The purpose of the outing supplies intent. An opening and a departure
amount establish a **net cash decrease** when they belong to that participant
on the same visit. Neither amount establishes what the money paid for.

The [cash readers](../packs/arithmetic/rules/measured-value-accounts.yaml)
preserve each finite form in its own temporal [provenance](glossary.md#provenance). Joined and separate
clauses use the same [purchase consumer](../src/rulekit/domains/arithmetic/accounts/measured_value_account.py).
A past preparation can precede a present departure when the outing is
narrated in the present and the question selects a completed purchase.
The reverse shift, repeated visits, conflicting pronouns, hypothetical
events and unresolved time restrictions cannot establish that interval.
The generator prefers parallel tenses and a decrease in a single denomination.
Those preferences do not restrict the reader. A direct question about a
single amount brought or spent can [recall](glossary.md#recall-and-projection) it without a purchase assumption.
The action, participant and tense must match. Carrying cash does not establish
a later balance.

For example, suppose a shopper brings 12 dollars, pays 2 dollars for
another item and leaves with 4 dollars. The net decrease is 8 dollars.
The [payment ledger](../src/rulekit/kernel/purchase_expenses.py) accounts
for the other item once, even if the reader also emitted its monetary
quantity. A separate participant's own payment stays outside the balance.
An unpriced purchase or an intervening receipt calls for [clarification](glossary.md#clarification).
The remaining 6 dollars would buy 3 pounds at 2 dollars per pound.

* An explicit allocation of the entire difference to the product supplies
  [attribution](glossary.md#attribution) directly. A competing deduction conflicts with that claim.
* With the default `purchase_reading: ordinary`, the reader asks whether
  the full remainder paid for the product. Confirming
  `single-purchase-cash-difference` selects that interpretation for this
  question only. It cannot override an unresolved event or a failed check.
* Curated and GSM8K opt into `purchase_reading: word-problem`. The same
  interpretation appears as an answer assumption with the supporting
  sentences, buyer, site, temporal reading, quote and cash interval.

The Designer shows the original observations on **Time**, the outing site
on **Place**, and the calculation in **Proof & Summary**. The proof distinguishes
stated, confirmed and assumed attribution. No inferred payment enters the
fact store. See the [purchase scope tests](../tests/test_measured_purchase_scope.py).

### Conditional arithmetic answers

An [answer assumption](assumptions.md) has the scope of one [projection](glossary.md#recall-and-projection).
Its sources retain sentence and occurrence coordinates, participant,
action, quantity, period and site where the reader supplies them.
Evidence about another actor or period cannot fill a missing coordinate.
An inferred zero, equal price or complete population never enters the fact store.

Curated and GSM8K use the word-problem reading. Other projects default to
ordinary confirmation. When a roster or a replacement schedule has competing
readings, the choice selects the evidence or the number of distinct units
before the [consumer](glossary.md#consumer) reports a result. The same roster controls totals and
averages. General evidence appears on the [discourse](glossary.md#discourse) axis. Dedicated purchase
and recurrence selections keep their own time and place projections.

### Restricted quantities, preferences and placements

“All workers at the factory have 4 tickets” supplies an amount for a
worker in that exact class. It supplies neither the factory's inventory
nor a count for workers at another site. Even an unsupported restriction
must keep its object separate from the holder.

A direct preference can answer a question about the same participant,
item, [predicate](glossary.md#predicate) and tense. Repeated preferences do not accumulate.
A requirement or an intention with an explicit action has a separate
identity. A preference alone establishes neither stock nor a deficit.

“Mira put 6 books into the basket” records an event. The destination
appears on Place alongside the event count. Asking how many books Mira
put there recalls 6. Asking how many books are in the basket requires
`placement-complete-contents`. That interpretation assumes those books
remain and no others of that kind are present. It is available only for
an isolated placement and a present inventory question. An earlier
inventory, another event or an unsupported time restriction defeats it.
See the [placement controls](../tests/test_container_placement.py).

### Planned changes to a balance

“Mira has 7 blouses. Mira will donate 3 blouses.” supports a projected
balance of 4 when asked how many she **will** have left. The future
donation cannot establish a completed donation or reduce her current
balance. The single-entity reader checks the [auxiliary](glossary.md#auxiliary) of the question
against the perspective of the quantity's own clause. “Can donate” and
“might donate” leave the outcome open even when the question asks about
the future.

### Question-local participants and groups

A dependent purpose clause can borrow the grammatical subject of a
question. In “How many laps must Lena do to meet her minimum goal?” the
[modal](glossary.md#modal) does not move the owner to an earlier [discourse](glossary.md#discourse) participant.
Declare controlled [slots](glossary.md#token-span-and-slot) in `local_evidence.links` and check agreement
against the [antecedent](glossary.md#antecedent) and its other bound forms.

“Each worker” identifies the member type. It cannot introduce a group.
Use `population_links: {group: [nested-population, person]}` to recover
the counted plural source for a borrowed member role. Both the subject
and [reflexive](glossary.md#reflexive-and-reciprocal) of an equal-sharing policy require that same unique source.
The object can refer separately to the goods. Two matching populations
remain ambiguous. The proposed distribution never enters the story.

### Daily goals and missed work

“Lena's daily goal is 12 laps” and “Lena's goal is 12 laps per day”
establish the same cadence. If Lena did four laps on Sunday, Monday's
target is twelve on a fresh day and twenty if she makes up the eight
missed laps. A goal without a stated period needs a separate interpretation
to apply it daily.

An instruction in the question to make up missed work applies to that
question alone. A stated intention covers the particular observation
and deadline it names. When both apply, count the deficit once. Without
either, ordinary reading asks which policy applies when it affects the
answer. Word-problem reading records carryover as an assumption. A change
of participant, quantity or day invalidates the previous choice.
See the [projection controls](../tests/test_goal_and_payment_projection.py).

### Reusing a reviewed occurrence

Reconstruct the reference in the new document, including its [determiner](glossary.md#determiner),
owner, qualifiers and any relevant interval. In “the classmate's balance”
the owner stays a [common noun](glossary.md#common-noun-and-proper-name) phrase. Treating its head as a proper name
loses the determiner. A name alone supplies no pronoun paradigm. The
authoring workbench may propose forms from a source question only after
checking agreement with the new document. The ordinary reader has no
access to those historical links.

Moving a reviewed sentence changes its document position. Rebuild an
event reference only for the same consumed [predicate](glossary.md#predicate) at that position.
Recheck all the facts, including the actor and weekday, against the new
reading. An unresolved event or a different predicate blocks reuse.

An extra deposit specified in an “if” clause belongs to that [projection](glossary.md#recall-and-projection).
A $400 quote, 15% deposit and three $25 payments leave $265 under the
closed-finance assumption. An additional $10 deposit gives $255 in its
own scope. Reusing the quote and policy preserves neither the conditional
debit nor the earlier answer. Check the new amount independently.
The question supplies the elapsed interval. Check the named or pronominal
buyer, currency and number of complete installments before projecting
the balance. A different interval needs its own confirmation of any
assumption about finance charges.

A $60 purchase with 10% down leaves $54 to finance. One monthly payment
of $30 leaves $24. Two would exceed the balance. Decline that projection
unless the terms establish how to treat the excess. The same price with
15% down and two $25 payments leaves $1. Recheck the policy, purchaser and
question-local interval together. If a [possessive](glossary.md#possessive-and-possessor) fails to resolve, retain
that failure separately from overpayment. A named owner's answer supplies
no evidence for a different possessive.

### Repeated expenditure

A repeated activity supplies a participant, an item count per period and a
duration. The [partition account](../src/rulekit/domains/arithmetic/quantities/partitioned_account.py)
checks the complete price breakdown against that count. An offset needs a
unique price in the same currency, even when the question asks only for the
remaining items. The answer records the assumption that the composition and
prices hold across periods.

The Designer's **Time** axis distinguishes the stated recurrence and activity
duration from the question's selection. The first two link to the activity
sentence and remain visible when selection fails. A committed selection
links to the question. The answer's `repeated-partition-composition`
assumption carries the recurrence scope and cites the premise sentences
that establish the population and its prices. This scope stays local to
that answer and supplies no dated event or reusable premise.

For example, for a daily subtotal of 17 over four days, **Proof & Summary**
shows the selected subtotal, the repetition count and the multiplication.
“Each day” selects one of the four periods and yields 17. “In total” selects
all four and yields 68. “Over 96 hours” also yields 68 and keeps the requested
duration in the normalized question. The time field retains the stated four
days in all three readings. A reference to an unsupported fifth day cannot
borrow that total.

“Each month” selects one stated month. “Over one year” needs an explicit
duration matching the entire activity, such as 12 months. A monthly
recurrence gives no evidence about a particular calendar month. An omitted
item is safe only when the question supplies a matching period or duration
and there is a single complete account.

“The three stickers” can refer to an explicitly counted share if it has a
unique size. “The other stickers” selects the [complement](glossary.md#complement). If both shares
have three stickers, a count alone cannot distinguish them. A new lot in
“spend on three stickers” still needs ordinary unit-price evidence.
See the [scope and routing tests](../tests/test_resource_batch_compositions.py).

## Participant identity

[Reference identities](../src/rulekit/kernel/reference_identity.py) preserve
heads, owners, labels, qualifiers, and resolution status. Equal values do not
collapse distinct participants. A bare head may resolve to a unique compatible
identity, but competing owners or descriptions remain ambiguous.

[The document loop](../src/rulekit/kernel/document.py) binds supported personal
pronouns and [possessors](glossary.md#possessive-and-possessor), then rematches changed readings. Plural subject groups
come from explicit [discourse](glossary.md#discourse) evidence; they are not assembled from every
holder with a matching quantity unit.

In “How long will it take her to write 30 pages?”, resolving the writer
can make the construction recognizable. The reader can defer a potential
[expletive](glossary.md#expletive) during that pass. Only a matched construction can satisfy its
structural [obligation](glossary.md#obligation). Unclaimed pronouns go back to discourse resolution.
In “If you are a teacher, then you are a worker”, both occurrences share a
local logical variable. Neither identifies the addressee of a later ask.

In “Mira owes $90. She paid $16 of it”, the person is Mira and the object
is the stated liability. A repayment can also refer to the explicit draw
on a credit limit. A limit by itself supports a settlement requirement
but supplies no debt to subtract from. Check occurrence order, currency,
borrower and competing openings before committing a link. A question
cannot supply a missing premise [antecedent](glossary.md#antecedent).

[Calculation roles](calculations.md#grammatical-roles-and-reference) preserve
the speaker, speaker group and addressee as distinct anchors. A name or
[definite](glossary.md#determiner) person description introduces a candidate for subsequent reference.
Resolve third-person forms against earlier compatible participants in
document order, observing prior pronoun constraints. A question-local
condition can supply its own host in either surface order. With no prior
discourse, “How much will Mira have if she saves …?” can also use Mira
to identify the subject of the sole attached condition. An unrelated
question cannot retroactively identify the subject of an earlier assertion.

A group needs evidence about the scope of the amount. “We save … together”
supports a joint balance. It supplies no individual share. Unmarked “we
save …” leaves that distinction open. For objects, a figure label can
distinguish two rectangles even when their dimensions agree. A definite
article alone cannot choose between them. Inspect the person and discourse
observations in the [deictic](glossary.md#deixis) journal for these decisions.

The same distinction applies to questions. “How many red books altogether?”
can ask for a bare total. “How many red books do they have altogether?”
also requires the roster licensed by the subject pronoun. “How many red
books do Mira and Leo have altogether?” fixes that roster explicitly.
The item description remains in scope in all three readings.

For purchases, “How much did Mira pay for the hat and the book?” selects
two payments by the same buyer. Each item needs its own supported cost.
The proof distinguishes separately priced purchases outside the selection.
Removing the item reader must never turn an unread target into a request
for all spending. A [universal](glossary.md#existential-and-universal) object can explicitly request the whole basket.

In a holding statement, an explicit roster, a comparison in the same
measure or an earlier holding ratio can identify “they”. Competing groups
remain unresolved. “They have 12 books in total” states a single joint
quantity. A compatible comparison such as “Dena has 4 more books than Fia”
can then establish 8 for Dena and 4 for Fia. The comparison and the total
must concern the same participants, activity and occasion.

“They have 12 in total” also omits the item. Recover it only from one
compatible, asserted holding ratio. A prize allocation cannot supply it.
The roster establishes membership while the ratio supplies the order of
the shares, even if a later clause lists the holders in reverse. A total
inside an “if” question stays local to that assumption. See the
[joint holding tests](../tests/test_joint_total_reference.py).

Opted-in impersonal resource [predicates](glossary.md#predicate) can continue an explicitly introduced
animal, organization or device. Definite repeats preserve that actor's identity;
competing identities and repeated indefinite introductions remain unresolved.
A source-attribution subject does not nominate the [recipient](glossary.md#semantic-role) of a change.
The same unique actor can own an explicit quantitative attribute through an
opted-in impersonal possessive. The determiner remains visible, and the owned
noun retains the resolved owner; competing actors remain ambiguous.
Reference-form agreement checks the pronouns and possessors already linked to
one actor without assigning gender from a name.

### Number and reference

“A sheep” introduces a singular description. “Two sheep” supplies a number
and a count. “The sheep” alone leaves number open. The finite [predicate](glossary.md#predicate) in
“The sheep are white” resolves the subject as plural, while the predicate
in “A picture of the sheep is small” agrees with the picture. Contradictory
cues such as “These sheep is white” block commitment. The Designer shows
the contributing words and sentence positions from `number_sources`.

A [definite](glossary.md#determiner) repeat can continue an accessible, compatible introduction.
Number never copies the count or identifies the owner. After two separate
plural introductions, “the sheep” can still be plural without identifying
which flock is meant. A pronoun needs a unique compatible [antecedent](glossary.md#antecedent).
Class predicates, quoted speech and question-local assumptions cannot
introduce an individual into the surrounding [discourse](glossary.md#discourse).

After “Mira has two sheep. Omar has three sheep”, “How many sheep do they
have together?” asks about the holders. The object links distinguish their
sheep from the independently established group of holders. “They are young”
leaves both readings open. A holder role alone cannot determine whether a
quantity is shared or applies to each person.

Keep four questions separate when a noun is a quantity argument.

| Question | Evidence | Limit |
|---|---|---|
| Is the description singular or plural? | Articles, determiners, a linked count or agreement with the governing finite predicate | A definite article, an [ordinal](glossary.md#cardinal-and-ordinal) or a [possessor](glossary.md#possessive-and-possessor) alone leaves a shared form open. |
| Is there an exact count? | An explicit cardinal or numerical scale such as “a dozen” | “A few” and “both” constrain grammar without placing a value on the noun. A [partitive](glossary.md#partitive) distinguishes the selector from the collection. |
| What changed in this event? | “Mira bought a sheep” supplies one countable object of that purchase. A matched transfer has one debit and one credit. | The event value belongs to the predicate. “Mira has a sheep” asserts existence and leaves the holding total unknown. |
| Does this cover the whole collection? | Coverage requires independent evidence, including any relevant time, participant and collection restrictions. | Identifying “them” in “She sold them” supplies neither an amount nor a complete sale. |

After “Mira had three sheep. Mira had five cows. Mira sold them”, either
balance could have changed. A question about the sheep can request a
[clarification](glossary.md#clarification). Selecting the cows leaves the earlier sheep count usable.
Selecting the sheep leaves their new total open. A separately established
opening can still answer a question about the initial count.

The Designer records a reference selection against the pronoun occurrence,
its preceding context and its candidates. Changing the question preserves a
selection when that premise survives. Editing the introduction invalidates
it. Confirming a roster leaves the [collective](glossary.md#collective-and-distributive) or distributive reading
independent. A possessive continuation requires a compatible owner and
cannot import a count from an earlier holding.

For an unresolved subject such as “The sheep slept”, the premise control
offers singular and plural readings. Either can guide a later pronoun.
Neither creates a holding or a numerical fact. A finite agreement cue or
an attached cardinal settles the number directly and removes that choice.
The field distinguishes confirmed grammar, a stated count, existence and
an event amount. The event amount links back to the governing predicate.

See the [number and reference tests](../tests/test_nominal_number.py) and
[event and reference scope tests](../tests/test_nominal_scope.py).

### Collection reference, quantity and completeness

The Designer's **Collections** section follows each occurrence separately.
It records the holder or roster, item description, site, time, source
sentence, [predicate](glossary.md#predicate), stated or hypothetical scope, and the basis of a count.
An opening balance, a new acquisition and the amount remaining after a
sale can refer to the same kind of item. Equal values do not identify them.

| Wording | What is established | What remains open |
|---|---|---|
| Mira has at least four sheep. | A lower bound of four | The exact count |
| Mira sold all her sheep. | Zero left in that holding | The size of the sale without a starting amount |
| Mira sold all but two of her sheep. | Two left | The number sold without a starting amount |
| Mira had six sheep. She counted two of them. | Two observed, six held | Any other change in ownership |
| Mira had six sheep. She sold them. | A reference to the sheep | Whether she sold the entire holding |

“Mira had six sheep. She bought two sheep. She sold half of them.”
admits three bases. Half of the original six leaves five overall. Half
of the new two leaves seven. Half of all eight leaves four. Confirming
the basis selects the operands for the sale. It cannot authorize a sale
larger than the available balance or a fractional count of animals.
Selecting a reference for an unmarked sale leaves a separate completeness
choice. A partial sale still needs a quantity to compute an exact balance.
Changing the question preserves a premise choice. Changing its evidence
or the selected lot invalidates a dependent choice.

A reported class or location can support a restricted count. Extending it
to a whole inventory requires evidence or an explicitly disclosed reading.
Classes on different axes can overlap. A white sheep may also be young.
The reader will not compute the [complement](glossary.md#complement) by subtracting both counts.
Question-local assumptions remain attached to their [projection](glossary.md#recall-and-projection). They
cannot establish a new premise for an unrelated question.

See the [collection extent tests](../tests/test_collection_extent.py)
and the [collection selectors](../packs/arithmetic/rules/collection-extent.yaml).

### Personal participants in one clause

“Mira giggled. He smiled at her.” supplies a name and two local participants.
The name alone cannot establish which participant it denotes. An ordinary
personal object and a gesture target or addressee licensed by the pack must
differ from the governing subject. A [reflexive](glossary.md#reflexive-and-reciprocal) must share that subject's
identity and agree with it. A [possessive](glossary.md#possessive-and-possessor) [determiner](glossary.md#determiner) can refer to the subject
in “She packed her books”. The books occupy the object role. Other prepositions
and independent clauses do not inherit a distinctness constraint.

Direct speech keeps the speaker, speaker group and addressee separate.
“We helped ourselves” has the right anchor. “We helped myself” does not.
A group pronoun bound to a roster can pass that roster to a plural
reflexive. A named subject can use the neutral form when the pack licences
include singular reference.

The [participant resolver](../src/rulekit/kernel/participant_scope.py) collects
the accessible candidates for each mention before recording any of the links.
Explicitly linked forms constrain a candidate within the visible [discourse](glossary.md#discourse).
Only a question-local assumption can license a nearer personal [antecedent](glossary.md#antecedent).

Names and independently introduced nominal participants compete in one
pool. A [predicate](glossary.md#predicate) description in “Nora is a teacher” describes Nora. A
[recipient](glossary.md#semantic-role) in a dependent phrase or distribution list does not by itself
become an independent actor. A subject, core object or participant marked
by a construction can do so. For an observed input/output ratio, the actor
inside the observation supplies the reference quantities. The observer
remains the plan participant. A separate statement about that actor can
introduce a competing participant.

The PERSON field records each occurrence against the governing verb. A
supplementary description in “Mira sent a letter to her sister, who was
away at school” belongs to the sister. The description does not establish
who performed the next action. “Her sister placed the box on a scale”
adds an independent occurrence. Both roles remain visible. Naming someone
in a comparison as the earlier recipient also leaves open whether that
person later initiated a transfer. A definite individual in an attached
transfer recipient phrase, such as “to the teacher”, can compete in the
same way as a name. A dependent indefinite such as “to a friend” still
needs an independent mention or an explicit construction role.

A supported tie can preserve an event without settling personal identity.
For example, Mira and Nora are present and “she added two kilograms of
sugar” continues one measured container. Both readings give the same
operation, content, quantity and target. A measurement may use that change.
The pronoun stays unresolved, so the change cannot establish who added the
sugar. A missing antecedent, an unresolved search, a role that cannot bind
or a competing container cannot justify this [projection](glossary.md#recall-and-projection).

A payment has two participants. In “Mira gave $10 to the cashier” both
individuals can remain candidates for “she”. A question asking how much
change she received can refer to the payer in one supported purchase and
payment. This projection requires exactly those two candidates, the
identified payment recipient and an independently established buyer.
The settlement still needs its usual evidence and assumption. It cannot
settle the subject of “She bought two pens”.

A giver changes whose stock a transfer consumes. In that case the reader
keeps the comparison pending, with its possible actors. The stock calculation
can use the [same-giver assumption](assumptions.md) only for an independently
anchored comparison within one complete account. This never supplies a
personal link for a later sentence. See the
[open attribution tests](../tests/test_open_actor_scope.py).

“A sibling has six books. The sibling has two pens” can continue one
individual. Another “a sibling” introduces a second candidate. The journal
distinguishes occurrences without asserting that two matching descriptions
prove separate identities for other inferences. A new introduction cannot
inherit an earlier pronoun paradigm or claim the earlier individual's facts.
When the remaining candidate lacks a distinct fact identity, the journal
records `repeated-introduction`.

[Person categories](../packs/core-english/categories/agents.yaml) distinguish
possible competitors from eligible antecedents. An explicit singular
description in `personal_reference_noun` can license a personal link without
expanding `animate` or admitting bare roles. The existing number, paradigm,
owner, label and qualifier constraints still apply. A contextual role can
keep a reference ambiguous. If it is the only remaining possibility,
`unlicensed-person-role` explains why ordinary binding declined. An
independent construction such as a measurement can supply its own evidence.
A binding veto never promotes the next candidate.

An ordinary possessive can draw on the same antecedents as a pending
subject. Permission to share an identity leaves both mentions free to
resolve independently. In “Mira introduced herself. Omar is a doctor. He
packed her books”, the subject resolves to Omar and the owner to Mira.
Adding a second person who introduced herself leaves the owner open, even
after the subject resolves. An explicit compatible local subject retains
its grammatical scope. Only positively marked, incompatible reference
forms supply a further distinction. This evidence has no governing verb.

The [assignment solver](../src/rulekit/kernel/participant_assignment.py)
intersects candidates for mentions that must agree. It then checks each
required distinction using structured identities. A missing owner or
qualifier cannot prove two people different. Each connected component
needs at least one complete assignment. On a tree, pruning candidates
without a compatible neighbour until stable gives exact support. Fixed
identities separate independent branches. When cycles remain, the solver
searches for a complete assignment and tests outstanding alternatives.

A mention binds when one identity is possible and every rival has been
ruled out. Two witnessed alternatives establish a tie. Hitting a work
limit with only one [witness](glossary.md#witness) and an untested rival leaves the mention
open. A proved identity can survive uncertainty elsewhere in a feasible
component. Independent facts and typed local event roles can remain
available. An unresolved argument cannot supply an entity name to a
ground proposition.

In the Designer's [deictic](glossary.md#deixis) field, expand the assignment details to compare
the original candidates with those eligible, merged, pruned and supported.
Inspect the peer and the source of each constraint. A contradiction means
no assignment satisfies the requirements. A search limit identifies the
resource exhausted and any alternatives still unproven. Each component
has its own limits on compatibility checks, branches and search depth,
defined in `AssignmentLimits`.

Tests: [identity](../tests/test_reference_identity.py),
[reference bindings](../tests/test_reference_bindings.py),
[participant scope](../tests/test_participant_scope.py),
[joint assignments](../tests/test_participant_assignment.py), and
[personal coreference](../tests/test_animate_coreference.py).

## Item-class references

A qualified comparison can establish an item class for its participants and
activity. A later bare counted object may inherit that class only when the
prior evidence leaves one interpretation. The literal count remains unchanged;
an inspectable `ItemClassReference` records the link used by an arithmetic view.

The link requires compatible participant, [predicate](glossary.md#predicate), item, and temporal scope.
It cannot come from the ask alone, a future mention, an unrelated participant,
or a convenient number. Rival classes and explicit whole-total wording block
an unsupported subset interpretation.

A question-local hypothetical count may use an actual comparison's item
context. Its assumption flag remains attached to the stated count and derived
quantities. A hypothetical [antecedent](glossary.md#antecedent) cannot establish an actual item context.

Implementation: [item references](../src/rulekit/kernel/item_references.py).
Tests: [item-reference contracts](../tests/test_item_references.py) and
[comparison chains](../tests/test_composed_question_families.py).

## Evidence governed by one question

A [question frame](../src/rulekit/kernel/question_evidence.py) associates
the governing ask with its local premises and dependent arguments. Read
source order from the half-open character ranges in the normalized document.
The solver may populate its store in a different order. The Designer
shows the original question, core ask and source bindings on the [deictic](glossary.md#deixis)
field. A name used to probe the grammar never enters this frame.

For a comparison between two stocked containers, the stocking condition
supplies sizes for both holders. “One of the second tank fish eats another”
identifies a member acting on a different member of that same population.
The comparison resolves the full holder and population before subtracting
one [patient](glossary.md#semantic-role) from a derived count. A different species, an unknown holder
or fewer than two members cannot support this step. The stocking convention
remains a separate assumption available for confirmation.

A property question can introduce its own [referent](glossary.md#referent). In “What is the
perimeter of a square if it has a side of 7 inches?” the square supplies
the subject of “has”. The condition supplies the measurement. A relative
clause headed by “that” specifies the measured instance, while “if” makes
a hypothetical assertion. Both remain local to the question. The solver
records the link and checks it against the final selected ask.

A single leading condition can refer forward to a declared subject within
one question if there is no earlier [discourse](glossary.md#discourse). An asserted sentence
cannot look forward into a later question. In a story, the [predicate](glossary.md#predicate) of
“It has a side of 7 inches” must match a declared premise and a unique
compatible earlier noun must be available. Keep repeated introductions
distinct. The noun must preserve any required [modifier](glossary.md#modifier). A bare triangle
does not establish equality of its sides.

Each motion interval has its own predicate occurrence, including when
separate trips happen to have the same speed. [Recall](glossary.md#recall-and-projection) and projection
check the participant and tense. An unrelated vehicle cannot provide
the requested speed. See the [measurement scope controls](../tests/test_measurement_scope.py).

Question premises retain their own [provenance](glossary.md#provenance). A [consumer](glossary.md#consumer) tests ownership
through `ctx.owns_local`. A local schedule restricts an activity to its site
and calendar window. A progress goal concerns the intended day. Neither
changes the story's calendar. For a dependent process, preserve the target
sample, subject, basis and explicit retention separately from any inferred
retention convention. The [question evidence controls](../tests/test_question_evidence.py)
exercise both source placement and removal.

## Temporal evidence

An event owns its time. The [temporal scope](../src/rulekit/kernel/temporal_scope.py)
retains the wording, reporting unit and offset, weekday, part of day and
any relative anchor separately. The comparison runs from evidence to
request. An occurrence yesterday morning satisfies a request for yesterday.
A report for yesterday alone cannot establish a morning count. [Recall](glossary.md#recall-and-projection) of
the duration of a reporting period requires the same period. A duration
inside a larger period cannot supply its total.

| Evidence and request | What follows |
| --- | --- |
| Last week and the previous week | Equal relative periods under the same origin |
| Yesterday morning and yesterday afternoon | Ordered, [disjoint](glossary.md#disjoint) parts of one day |
| On Monday and on Friday | Different weekdays, unknown order without a shared week |
| Last hour and today | Possible overlap, including across midnight |
| Yesterday and last week | Containment if today is Monday, disjoint if today is Tuesday, unresolved without an anchor |
| Last week on Friday and yesterday | Friday is earlier for every possible weekday of the story origin |
| Last week on Sunday and yesterday | The same day on Monday, otherwise two different days |
| This month and this year | Containment for every month, even with no story date |

Only established disjointness or strict order excludes a temporal rival.
Possible overlap and missing evidence leave the selection open. A result
proved earlier than its source invalidates the collection inference.
Unranked day parts remain unordered. A weekday alone cannot identify a week.

The calendar is local to a reading. The [calendar reader](../src/rulekit/kernel/calendar_evidence.py)
accepts complete assertions such as “Yesterday was Sunday.”, “Today is
March 1.”, “Today is the first day of the month.” and “This year is 2024.”
Each constrains only the coordinates it establishes. An independent
assertion can appear after the activity. An event date, a hypothetical
premise and the wording of a question cannot set the story origin. A caller
can supply a date with `solve(..., reference_date=...)` using a Python
`date`, or pass the ISO date in `reference_date` to the trace API through
the Designer's **Story date** field. The host clock supplies no evidence.
Calendar weeks start on Monday (index zero). “Last weekend” selects the
pack's weekend interval in the preceding calendar week.

Compare both occurrences under the same possible origin. Retain only
conclusions shared by all admissible readings. A partial date can establish
a boundary without fixing a particular year. March 1 places yesterday in
February, but establishing February 29 requires leap-year evidence.
Conflicting weekdays block a conclusion that depends on that weekday.
Independent facts, including a known first day of the month, remain usable.
The Designer's [deictic](glossary.md#deixis) field shows asserted coordinates, remaining weekdays,
conflicts, confirmations and the relation used to include, exclude or leave
each candidate unresolved.

“The following morning” can use the dated activity in its own clause.
“Earlier that day” in a subsequent retention statement needs a unique
compatible episode. The roster, actions, goods and perspective must agree.
A tie or a missing day blocks the binding. The deictic field exposes the
[antecedent](glossary.md#antecedent) occurrence, derived offset and relation between the source and
result. Preserve the source week when advancing a named weekday. Two days
after Friday stays in that week, while the morning after Sunday enters
the next week. “Earlier that week” and “later that month” require a
recoverable reporting period. See the [temporal contrasts](../tests/test_temporal_scope_relations.py).

[Calendar clarifications](../src/rulekit/kernel/calendar_choices.py) distinguish
the shared origin from an individual reference. A week boundary may require
only knowing whether today is Monday. Identifying one occurrence of a named
weekday does not identify other occurrences. “Last Friday” can mean the most
recent preceding Friday or the Friday of the previous week. Ask when those
readings affect selection. A premise confirmation belongs to its [discourse](glossary.md#discourse)
and occurrence. A question interpretation applies to all its competing
events and expires when the question changes. Leaving a choice unresolved
supplies no evidence. See the [calendar tests](../tests/test_calendar_relationships.py).

Opaque calendar labels support equality selection. Independently counted
events of the same activity can contribute to a supported total. When two
reports give different time windows, check for overlap again after filtering
to the requested period. A Friday count may already be included in the
weekly count. An unresolved overlap blocks automatic addition. Mixed dated
and undated evidence and unrelated activities stay separate.

A dated holding needs evidence for the requested time. “Mira has 5 shells.”
alone cannot answer a question about Monday. A measure whose ask explicitly
requires a temporal perspective can use a proven present state for “today”.
If one person is 11 and another is twice as old, the second is 22 today.
This conveys no age for yesterday or an unspecified Monday.
An ask that explicitly requires a dated observation still needs one.

`Provenance.temporal_perspective` retains supported finite-surface distinctions
that a verb [lemma](glossary.md#lemma) cannot express. Pack-declared relative markers can emit
`EventTime`; distinct supported offsets can derive `Before` between events.
Question interpretation supplies a temporal origo where the declared ask
supports it. Duration conversion does not establish an event's calendar time.

Implementation: [temporal normalization](../src/rulekit/kernel/temporal.py),
[reading](../src/rulekit/kernel/learn.py), and
[question interpretation](../src/rulekit/kernel/answer.py).
Tests: [temporal asks](../tests/test_temporal_ask_evidence.py) and
[deictic events](../tests/test_temporal_deictic_events.py).

## Location evidence

Declared preposition/object/verb frames preserve location, source, goal, and
path roles. Supported `LocationEvent` facts share event identity with temporal
evidence. A finite-domain [witness](glossary.md#witness) query can distinguish supported, contradicted,
unknown, and conflicting location evidence.

An explicit impossible transition and an explicit absence of departure are
different facts. Neither means that every unmentioned transition is impossible.
There is no general containment geometry, route planner, or distance inference
in this reference mechanism.

Implementation: [location witnesses](../src/rulekit/kernel/consumers/location_witnesses.py).
Tests: [spatial prepositions](../tests/test_spatial_prepositions.py) and
[temporal location witnesses](../tests/test_temporal_location_witnesses.py).

An activity that introduces an itemized account has its own [predicate](glossary.md#predicate)
and participants. In “Four friends work at the office and buy the
following”, the office belongs to the work event. The Designer shows
that attachment with its source and event identity. No purchase site,
continuing presence or time follows from it. Named participants retain
their membership in the shared activity.

## Observed ratios and adopted plans

The producer in an observed ratio and the person reporting it can differ.
The scaling [consumer](glossary.md#consumer) requires explicit adoption by the applicant and a
matching target scope, owner, product and population. A serving size is
local to its holder. Two 8-kilogram boxes give a 16-kilogram basis, while
“8-kilogram boxes” leaves the basis unresolved. The target's per-person
quantity is calculated before applying the population. Process input
retains its own material and unit throughout.

## Scope of reports and comparisons

A reported classification keeps the time of the property separate from
the time of the observation. In “Nora has realized that half of them are
helpful”, the present [copula](glossary.md#copula) supports a present question. Changing it to
“were” supports the past question. Both readings require a unique collection.
The [classification tests](../tests/test_curated_attention.py) check the
candidate rules before precedence can hide a second interpretation.

A comparison limited to a round, calendar period or place cannot establish
an unrestricted difference between holders. The [indexed comparison rules](../packs/arithmetic/rules/indexed-comparisons.yaml)
retain an explicit period. A comparison before or after a round does not
establish performance within it. See the [scope tests](../tests/test_scoped_quantity_compositions.py).

A counted duration on a repeated comparison [predicate](glossary.md#predicate) belongs to the
standard event. In “Mira spent $2 less than twice the money Nora spends
in three days”, the three days constrain Nora's spending. The TIME field
shows the source predicate and duration even without a rate. They supply
neither a date nor an ordering. A unique matching rate for Nora per day
can support a question about Mira's expenditure. Match the question to
Mira's tense and number and the rate to Nora's, independently. A past
purchase can be compared with a [habitual](glossary.md#aspect) expenditure. Convert the rate amount
to the offset's denomination using declared currency relationships before
applying the comparison. The answer remains local to that question and
establishes no recurring rate or balance for either person.

In a count comparison each operand can have its own observation scope.
“Nora sold six books on Monday. Mira sold four more books on Tuesday
than Nora sold on Monday.” licenses ten for Mira on Tuesday. It cannot
supply a Monday total for Mira. A single date before the standard applies
to both operands. The comparison needs evidence for the standard on that
date, even when the requested answer is for the other holder.

“Mira sold three more books than Nora did” and “Mira sold twice as many
books as Nora did” use the same rules as their shorter versions. The
[auxiliary](glossary.md#auxiliary) licenses the same predicate with its own participant and
agreement. It does not establish the size of Nora's sale. If Nora's
clause continues with a restriction, the reader must account for it
before recording the relation. For example, “than Nora could” compares
against a possibility. Using a known sale for Nora would give an
unjustified result in either direction.

If the standard names several people together, the comparison is against
their combined amount. “Mira has twice as many books as Nora and Cato
combined” and “Mira has 12 books” establish six for the pair and 18 for
all three. Neither person's individual share follows. An average or a
request for a subset needs its own evidence.

For a shared location, the place, preposition and attachment role must
agree. A separately predicated standard can identify an independent
event. A question that elides the item can refer back to a unique such
event. This does not license an unrestricted total across sites.
In a possession comparison, parallel references to each participant's own
inventory preserve the respective owners. A different holder's container
cannot stand in for the subject's. An omitted comparison standard requires
one compatible [antecedent](glossary.md#antecedent). The [comparison tests](../tests/test_comparison_scope_and_generation.py)
exercise these boundaries in both directions.

An indexed progress observation can continue the immediately preceding named
actor's initial-period average. This requires the same period unit, the next
consecutive index, one explicit subject, and no competing names in that sentence.
It supplies a real antecedent without introducing a general recency preference.
Unindexed observations, gaps and competing subjects keep their ambiguity.

The Designer exposes this evidence through its [deictic](glossary.md#deixis) field and semantic
views. See [the workbench reference](authoring-workbench.md).

## Event questions

An activity count belongs to a [predicate](glossary.md#predicate) occurrence. The reader connects the
predicate's [token](glossary.md#token-span-and-slot) offset to the corresponding verb unit in its sentence.
Parallel counted objects get separate occurrences when the reader establishes
their boundaries. A single trailing [modifier](glossary.md#modifier) leaves its scope unresolved.
A state can receive a date through a directly bound subject and counted
object without becoming an additive event.

For example, consider these two statements.

> Nora bought 8 books at the store yesterday. Nora bought 5 books at the market today.

The unqualified total is 13. The store purchase accounts for 8. The question
about the store *today* has no supported answer. The store and today belong
to different events. This also holds for two parallel purchases under one
verb when each has its own explicit site and day.

[Event selection](../src/rulekit/kernel/event_scope.py) evaluates each
restriction against the [same occurrence](../src/rulekit/kernel/event_evidence.py).
The calculation and the final accounting guard share that selection. One
contradicted restriction excludes a candidate. Missing evidence on a remaining
candidate prevents a [definite](glossary.md#determiner) answer. A unique compatible [antecedent](glossary.md#antecedent) can
resolve *then* or *there*. A tie stays unresolved. A relative-day comparison
requires declared offsets on both sides. Weekday and month labels alone
cannot establish an interval.

A relative period keeps its unit and offset. *Last week* and *the previous
week* can identify the same period. Yesterday alone does not establish
membership in that week. A question about last week's stated count and a
question about today's multiple select different occurrences, even when the
two counts share a sentence.

A question that adds a place needs support for that attachment. Ownership
of the items does not place them in the owner's jar. A comparison can extend
a single situated count when the predicate and measure agree, including
members of a declared closed category. A competing location blocks this
shortcut. A place attached to a purpose (such as *to share at the park*)
only supports a question that preserves that purpose.

When a transfer states how many people received something, the [recipient](glossary.md#semantic-role)
count belongs to the recipient group. A [projection](glossary.md#recall-and-projection) from that group to an
item count carries the `one-item-per-recipient` assumption, including when
a later period depends on the initial transfer. The Designer shows the
group separately from the inferred counts.

[Reference questions](../src/rulekit/kernel/consumers/event_reference.py)
can select a person, place or time directly. An arrival can establish presence
on its stated day. Continuing presence on a later day needs independent
support. The people who arrived today can therefore differ from the people
present today. A role can locate an institution in a city. The [copula](glossary.md#copula)
dates both the role and the association with the site. A past appointment
alone establishes neither current membership nor the person's whereabouts.
A schedule can identify a destination, and an arrangement can locate furniture. Each
assertion stays attached to its own subject.

For a class-wide holding, the [membership check](../src/rulekit/kernel/membership.py)
selects the same exact class and perspective for the calculation and its
proof. A situated appointment can supply two descriptions of one [witness](glossary.md#witness).
The bare role can support a rule about all teachers. A rule about teachers
at a particular university requires that complete restriction. The article
on the site belongs to the site, independently of any article on the role.
An explicit hypothesis remains local to its question.

For a [comparative](glossary.md#comparative) need or a named encounter, the finite verb dates the
assertion. The [auxiliary](glossary.md#auxiliary) of a recall question selects the perspective
before the reader tests uniqueness. In “Aven met Fia. Aven meets Nora.”
the past question identifies Fia and the present question identifies Nora.
Two different eligible people at one time leave the question unresolved.
A comparison between targets can use a stated target at the same time.
Its difference alone supplies neither participant's inventory.
See the [cross-pack contrasts](../tests/test_cross_pack_premise_scope.py).

In embedded logic questions the finite verb inside the claim sets the requested
perspective. The introductory question wrapper supplies no date. A past
appointment supports a past role. Continuing in that role requires further
evidence. Opposite claims at different times can coexist, while conflicts at
one time still block a [verdict](glossary.md#verdict). Direct lookup and hypothetical contradiction
checks use the same view of the evidence.

An invariant verb such as “read” can mark past time with a third-person
singular subject. The same written form with a plural subject cannot supply
that evidence. The logic pack declares which forms have this ambiguity.

A dated [existential](glossary.md#existential-and-universal) requires its witness and predicate at the same time.
A [generic](glossary.md#generic) law can apply at a witness's time without supplying a witness.
A future alternative cannot be eliminated using a denial about the present.
A possible action and a completed event retain separate predicate keys.

In “If a teacher visits museums, they visit parks”, the local variable
ranges over teachers who visit museums. A named person needs evidence for
both conditions. A teacher in a different sentence cannot supply another
person's membership. The local pronoun has a variable observation in the
[deictic](glossary.md#deixis) journal. Its binding ends with the construction and cannot become
a [discourse](glossary.md#discourse) antecedent. A restriction such as “in Rome” stays in the
class key. It supplies no separate location assertion about an individual.

The wrapper in “Is it true that …?” introduces no participant. In a
[passive](glossary.md#passive-voice) question, the agent of the action must also be the bearer of the
requested role at the specified perspective. A generated name group
cannot establish that role. A local “it” in a [coordinated](glossary.md#coordination) clause can
resume its named subject without turning a possibility into an event.

In “Velodromes that are open have games held at them”, the location
refers to the restricted class. In “Orion does not have games held at
it”, the location refers to Orion. The two predicates can participate
in the same inference only with the appropriate class membership and
local reference. A different pronoun cannot supply a missing site.
Likewise, a list of types licenses elimination only when its exact
cardinality agrees with the number of distinct canonical alternatives.
Individual memberships can survive an incomplete list.

Alias substitution carries a predicate's own time, [polarity](glossary.md#polarity) and restrictions
in either direction. A name used in the past cannot date a current role.
Class instantiation and [disjunction](glossary.md#conjunction-and-disjunction) elimination retain the perspective of
their witnesses. A declared historical origin is a timeless classification
for its full predicate, including the named place. It grants no present
location. Quantity identity continues to use its own accounting rules.

A session index belongs to its activity, a checkpoint to its route and a
daily shortfall to its goal. A comparison between two sessions can yield
one session's result or an average across the complete range. A question
about a journey mode selects the corresponding return trips and retains
the equal-return-duration assumption in the proof.

The Designer's [field projection](../src/rulekit/server/field.py) links
observations, period labels, groups and selected or excluded counts to the
sentences that supplied them. The projection reads the stored evidence and
the selection recorded during answering. The [regression examples](../tests/test_event_evidence.py)
cover ambiguous references, incompatible restrictions and supported lookups.

## Interpretation scope in the logic pack

“Is it true that a teacher has a ticket?” has two supported readings.
The caller chooses the [quantifier](glossary.md#quantifier). Having enough evidence for one or
both readings never makes that choice. Only a matched wrapper may
discharge its impersonal pronoun structurally. That pronoun makes no
person observation, even when a single [antecedent](glossary.md#antecedent) is available.

| Reading | Sufficient for yes | Sufficient for no |
| --- | --- | --- |
| [Existential](glossary.md#existential-and-universal) | A matching existential fact or one member with the property | A matching universal denial |
| Class-wide | A matching universal law, stated or derived | One member with the opposite property |

For example, Mira and Nora are teachers. Mira has a ticket and Nora
does not have a ticket. Mira proves the existential reading. Nora
refutes the class-wide reading. Each proof uses membership and possession
for the **same** person at the requested time. Without either proof the
corresponding reading stays undetermined. A universal law alone supplies
no [witness](glossary.md#witness). A denial concerning “the ticket” cannot exclude every ticket.

The semantic field reports the pending or confirmed interpretation.
The proof records the confirmed query and links its steps to the facts.
Selecting an interpretation changes the question alone. It supplies no
person, time, place or additional fact to the [deictic](glossary.md#deixis) field. “In Rome”
on the class and “in Rome” on the possession remain distinct restrictions.

### Verbal questions and recurring activities

“Is it true that a teacher visits museums?” leaves two decisions open.
Which teachers are covered? Does the question ask about a recurring
practice? The [activity rules](../packs/logic/rules/activities.yaml) expose
four supported interpretations. Each uses the same premise store.

| Reading | Evidence required for yes |
| --- | --- |
| [Existential](glossary.md#existential-and-universal) | A simple assertion about some teacher, or one teacher with that simple [predicate](glossary.md#predicate). |
| [Habitual](glossary.md#aspect) | At least one teacher with an explicitly recurring practice, stated directly or derived with its scope intact. |
| Class-wide | A strict law for every teacher. |
| Generic | A stated tendency of teachers as a class that permits individual exceptions. |

For example, “Mira is a teacher. Mira visits museums. Nora is a teacher.
Nora does not visit museums.” yields **yes**, **undetermined**, **no** and **undetermined**
respectively after confirmation. Repeating the simple fact never establishes
a habit. “Mira visits museums every week” supplies the missing practice.
A specific frequency or calendar restriction in the question must itself
be supported. “Usually” supplies no numeric threshold. “Rarely” affirms
a low frequency. “Does not usually” denies that frequency alone. “Never”
excludes positive practices in the same scope. One person's denial cannot
disprove the existence of a different [witness](glossary.md#witness).

Keep the complete class and activity restrictions separate. A teacher in
Rome who visits museums in Paris on Fridays supplies an activity restricted
to Paris, with a recurring day. The [deictic](glossary.md#deixis) field can show this restriction
without placing the person in Paris now or inventing a dated visit.
A single Friday differs from Fridays. A former practice stays in the past.
The aspect of “is visiting” or “has visited” stays attached to the predicate
through instantiation, comparison, contradiction and proof. Explicit finite
laws require matching temporal perspectives. The opt-in formal convention
can preserve an undated law for a simple unmarked plural.

See the [scope and evidence tests](../tests/test_logic_habits.py) for
contrasting stories, named witnesses, question choices and proof links.

### Class tendencies and exceptions

“Teachers typically visit museums” describes a class. The [generic
rules](../packs/logic/rules/generics.yaml) represent this proposition
separately from strict laws, [existential](glossary.md#existential-and-universal) claims and individual habits.
“Teachers generally visit museums”, “Teachers tend to visit museums”
and “A typical teacher visits museums” share the same qualitative reading.
The original marker remains visible. No proportion or probability follows.

Only a matching stated tendency affirms the [generic](glossary.md#generic) question. Explicitly
denying that same tendency answers **no**. Missing evidence leaves the
question **undetermined**. “Dogs are typically not friendly” describes
a negative property. “Dogs are not typically friendly” denies typicality
of a positive property. The two negations have independent scope.

A member with the opposite property is a compatible exception. Its proof
step can explain that compatibility. The statement about the class supplies
the evidence for the [verdict](glossary.md#verdict). In contrast, a strict universal and a matching
counterexample at the same perspective cause a conflict and a decline.
Class tendencies supply no [witness](glossary.md#witness), contraposition or subclass [entailment](glossary.md#implication-and-entailment).
A tendency about birds cannot establish a tendency about penguins.

“Teachers in Rome typically visit museums in Paris on Fridays” restricts
the class to Rome, the visits to Paris and the recurrence to Fridays.
The field links these restrictions to the statement without creating a
participant, current whereabouts, a dated event or an observation of an
individual visit. The class and activity remain separate in the semantic
field, and a restriction cannot silently disappear at query time.

### Unmarked bare plurals

The project setting `bare_plural_reading` controls the initial interpretation
of a class premise in the logic pack. New projects and the interactive scratch
project use `ordinary`. Controlled-language projects can opt into `formal`.

| Setting | “Teachers visit museums” | “Teachers usually visit museums” |
| --- | --- | --- |
| `formal` | Undated [universal](glossary.md#existential-and-universal) law under the established controlled-language convention | Unresolved scope |
| `ordinary` (default) | Unresolved between a strict law and a class tendency | Unresolved scope |
| `generic` | Present class tendency | Present class tendency, with “usually” as the class marker |

An `UnresolvedClassClaim` preserves the reading alternatives without licensing
a deduction. Resolve a single occurrence with **Premise meaning** in the
Designer or reword it explicitly. “Every teacher
usually visits museums” distributes an individual frequency over all members.
“Teachers typically visit museums” identifies the class tendency. An explicit
question choice never changes premise scope. The project setting participates
in the project fingerprint and validation cache. The [scope tests](../tests/test_logic_generics.py)
exercise all three settings with the same packs.

| Statement | What survives before confirmation |
| --- | --- |
| Dogs are animals. | An unresolved classification or tendency. A noun [predicate](glossary.md#predicate) alone cannot prove universal scope. |
| Dogs are not friendly. | A negative property. This leaves open whether it holds for every member or typically. |
| Teachers are in Paris. | A place predicate. A reading about some teachers, all teachers or a class tendency can be confirmed. No named teacher is located by proximity. |
| Teachers have tickets. | A possession predicate with the same three options. No count is supplied. |
| Teachers in Rome visit museums in Paris on Fridays. | Rome restricts class membership, Paris restricts visits and Fridays supplies recurrence. Distribution remains open. |
| Artists inspected parks yesterday. | An anonymous past occurrence with its time anchor intact. It supplies no participant identity, head count or recurring practice. |
| Teachers who are artists are friendly. | Both requirements survive. Confirm a strict rule to instantiate it. |
| Teachers are friendly or smart. | Both alternatives survive. The [disjunction](glossary.md#conjunction-and-disjunction) cannot support elimination without a strict reading. |

Relative and disjunctive laws have a strict interpretation and can be left
unresolved. The kernel has no generic distribution over their branches.
The `generic` policy therefore leaves those compound cases unresolved.
Only positive episodic predicates declared individually attributable in the
[logic categories](../packs/logic/categories/logic.yaml) supply an anonymous
[witness](glossary.md#witness). The current set covers attendance, visiting and inspection.
[Collective](glossary.md#collective-and-distributive) actions require separate evidence.

A confirmed strict present statement requires present membership. The
unmarked formal convention can carry a law across time only when the rule
supplies no perspective and the text supplies no time anchor. The [deictic](glossary.md#deixis)
field shows restrictions without projecting a class as a participant or
turning a recurrence into an event.

The Designer trace returns `premise_readings` with an occurrence ID, source
sentence and rule, supported options, selected reading and origin.
Pass `premise_readings={occurrence_id: "generic"}` to `solve` or the equivalent
map in a trace request. The explicit value `unresolved` leaves the claim open.
Omitting the entry restores the project policy. Edited or displaced occurrences
require new IDs. The query's separate `interpretation` never supplies a
premise reading. See the [replay and scope tests](../tests/test_logic_bare_plurals.py).

### Collective and distributive readings

A plural subject identifies participants. Whether a [predicate](glossary.md#predicate) holds of
the group or of its members is a separate decision. Compare these readings.

| Premise | Licensed question | Limit |
| --- | --- | --- |
| Mira and Leo are teachers. | Is Leo a teacher? Yes. | The plural role licenses two individual assertions. |
| Mira and Leo are a team. | Are Leo and Mira a team? Yes. | Neither person is a team. This also leaves the identity of *the* team open. |
| Mira and Leo are friends. | Is it true that Leo is a friend of Mira? Yes. | A longer list gives no permission to infer every pair. |
| Mira and Leo lifted a piano together in Rome yesterday. | Did Leo and Mira lift a piano together in Rome yesterday? Yes. | No separate lifts or present whereabouts follow. |
| Teachers in Rome visited museums together in Paris yesterday. | Did teachers in Rome visit museums together in Paris yesterday? Yes. | Rome restricts the class. Paris restricts the visit. No named visitor or head count follows. |
| Mira and Leo bought 12 tickets. | How many tickets did Leo buy? Unresolved. | A joint purchase gives a total of 12. A [distributive](glossary.md#collective-and-distributive) purchase gives 12 each. |
| Mira and Leo shared 3 pizzas equally. | How much pizza did Leo receive? 3/2. | A joint total alone gives no allocation. |

The Designer's **Group participation** control resolves one premise at a
time. For “Mira and Leo carried a piano. Did Mira and Leo carry a piano?”
the question has its own [clarification](glossary.md#clarification). A confirmed joint question leaves
the assertion open. A confirmed joint premise answers the joint question
and leaves the individual reading undetermined. Selecting a class-wide
reading in **Premise meaning** never authorizes a collective to become a
member property.

The trace exposes fixed and unresolved decisions under `premise_readings`.
Use the occurrence ID with `collective`, `distributive` or `unresolved` only
when the decision offers alternatives. An overt marker fixes the reading.
The [discourse](glossary.md#discourse) field records the group, its source and the origin of the
decision. A pronoun can reuse a unique prior participant group. A [cardinal](glossary.md#cardinal-and-ordinal)
checks the group's size. Separate groups cannot be combined to make the
requested count. See the [group controls](../tests/test_group_distribution.py).

A place after the names can restrict a roster. “Mira and Leo in Paris
have 18 pencils combined” identifies two holders in a particular context.
Paris cannot become a third holder. An unconsumed [modifier](glossary.md#modifier) after a total,
such as “yesterday”, blocks use as an unrestricted quantity.

An [elliptical](glossary.md#ellipsis) “12 books altogether” can supply the sum for a single
compatible comparison. “The library has 12 books altogether” retains the
library as its holder. A store's sales likewise stay with the selling
event. The `sum-constraint-participants` observation records the discourse
decision. If either input is hypothetical, both inferred shares are
hypothetical too.

In “With 12 roses and 18 tulips in a garden, how many more tulips than
roses does the garden have?” the inventory belongs to this question and
both counts belong to the garden. A park cannot borrow them. An unlocated
inventory can support a proportion over its listed population without
identifying a person or a place. An explicit scene in “In a drawer there
are 9 ribbons and 5 buttons” supplies the drawer as holder for both counts.

### Collection and retention

“Mira and Leo collected shells together and took home 20 shells total”
establishes two activities. The 20 belongs to the outcome. The [deictic](glossary.md#deixis)
field gives each [predicate](glossary.md#predicate) its own event coordinate, participants,
object, perspective, location and time anchor. The outcome links back
to the source event. A reference to a retained portion in a later clause
needs a unique prior outcome with the same roster, goods and actions.
An explicit place or day remains local to its clause. In “Mira and Leo
collected shells together in Rome yesterday and took home 20 shells total
in Paris today”, the answer to “Where did they collect shells?” is Rome.
“When did they take home shells?” asks about today. Only the second event
states a count. The two locations are never members of the roster.

#### Selecting a collection

The [collection grammar](../packs/arithmetic/rules/collection-retention.yaml)
binds a location with its preposition and a temporal restriction independently
on each [predicate](glossary.md#predicate). “Last week on Friday” retains both the week and the
weekday. “Yesterday morning” retains both coordinates. “Last week” retains its
[modifier](glossary.md#modifier). Time is relative to the [discourse](glossary.md#discourse). A day and an undated morning
can overlap. A missing coordinate cannot satisfy an explicit restriction or
exclude a possible rival.

Match the requested activity, roster, goods and perspective. Apply place and
time constraints to that activity. Distinct occurrences remain distinct even
if their counts agree. An unmarked question may use the sole compatible
occurrence. A restricted comparison before the standard, such as “Mira
collected 4 more shells in Rome than Leo”, needs the same collection for
both operands. A trailing restriction on the standard alone cannot license
that inference. An unmarked comparison requires a unique local collection.

With competing events, resolve these choices separately.

- **Day.** An undated part of day can prompt for a day on that premise.
  Only chronologically compatible choices are offered. Choosing another
  day excludes the listed days without asserting a date. Leaving the
  choice unresolved supplies no evidence.
- **Report identity.** Two overlapping take-home reports may describe
  separate occurrences. A compatible equal report may instead repeat the
  same count. Confirming a repetition yields one count with both reports
  cited. Confirming separate occurrences leaves the counting basis open.
- **Question.** Pass a returned event option ID as `interpretation`. The ID
  is tied to the question and the evidence. Selecting a day does not
  supply a completeness statement. For two [disjoint](glossary.md#disjoint) dated take-home
  counts or two counts confirmed separate, the user may choose the sum
  of reported counts. This counts a repeated item on both occasions.
  It never establishes the size of the union.
- **Reference.** “They took home every shell they collected in Rome” can
  identify the source by location. With two possible [antecedents](glossary.md#antecedent), “they”
  can identify the group while leaving the occurrence open. The Designer
  exposes an event choice for that clause in `premise_readings`. Its key
  includes the referring occurrence and the alternatives. Editing the
  alternatives invalidates a saved choice.
- **Extent.** Establish which items survived on the selected occasion.
  Confirmation is local to that outcome. A reference choice never supplies
  an extent, and an extent on another occasion cannot supply this one.

The group acted together. Whether they retained exactly what they collected
is a separate premise choice. In ordinary reading a request for the original
total or a comparison-based share pauses for [clarification](glossary.md#clarification). The Designer
uses the occurrence ID in `answer.clarification.premise_id`. Pass that ID
in `premise_readings` with `complete`, `partial` or `unresolved`. The choice
survives a different question about the same occurrence. Changes to the
wording, position or rule invalidate it. Explicit grammar is fixed.

| Further evidence about the 20 | Original count | Leo's share if Mira collected 4 more |
| --- | ---: | ---: |
| They took home every shell they collected. | 20 | 8 |
| They took home all but 4 of the shells they collected. | 24 | 10 |
| They took home half of the shells they collected. | 40 | 18 |
| They took home only some of the shells they collected. | Undetermined | Undetermined |

The arithmetic proof cites the outcome, any explicit extent and the
comparison. A condition supplied by the question stays hypothetical. The
temporary whole and the calculated shares never enter the document.
A project declaring `retention_reading: word-problem` permits a reported
`full-collection-retained` assumption for unrestricted cases. It can also
date a present-tense narrative by the matched past conditional comparison.
An explicit choice, partial retention, mixed origin, a competing event or
an unread restriction prevents that default.

See [the scope controls](../tests/test_collection_scope.py) and
[the projection consumer](../src/rulekit/kernel/consumers/collection.py).

### Indefinite subject audit

The [scope tests](../tests/test_logic_possession_scope.py) inventory the
asks and premise patterns that introduce a subject with an
[indefinite article](glossary.md#determiner), including conditional [antecedents](glossary.md#antecedent).

| Construction | Current contract and boundary |
| --- | --- |
| A teacher has a ticket | Explicit choice above. “Some”, “every”, “all” and “no” specify their own [quantifier](glossary.md#quantifier). A bare indefinite premise supplies neither a named [witness](glossary.md#witness) nor a law. |
| A teacher was a manager | Past [existential](glossary.md#existential-and-universal). Both properties need a witness at the past perspective. No supported historical class-wide ask shares this construction. |
| A teacher visits museums | Simple present without a time anchor requires the four-way choice above. |
| A typical teacher visits museums, a teacher typically visits museums, a typical teacher is friendly | The class tendency is explicit. |
| A teacher usually or normally visits museums | Choose one member’s habit, every member’s habit or the class tendency. |
| A teacher regularly visits museums, visits every week, visits on Fridays or usually visits on Fridays | The practice is explicit. Choose existence or a strict law, preserving all stated restrictions. |
| A teacher visited, has visited, visits today, is visiting or used to visit museums | A bounded reading uses the stated perspective and [aspect](glossary.md#aspect). Explicit past and former-practice witnesses need past membership. |
| A teacher is (not) a worker, or is one of two classes | Four [generic](glossary.md#generic) [copular](glossary.md#copula) and [disjunctive](glossary.md#conjunction-and-disjunction) [premise rules](glossary.md#premise-rule-and-ask-rule). They supply laws, never individual existence. The corresponding indefinite present copular question has no matching ask. |
| A teacher will not visit museums | One generic future denial. It cannot refute a present event. |
| If a teacher … | Five conditional premises. The subject binds a local variable with its full restriction. None asserts that a teacher exists. |

Existential “there is/was” explicitly introduces existence. Articles in
object, [agent](glossary.md#semantic-role) and [predicate](glossary.md#predicate) positions do not quantify the subject.
A named question cannot skip a leading indefinite article to invent a
named person.
