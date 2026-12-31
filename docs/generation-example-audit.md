# Audit of generation preference examples

This audit covers every pack with `generation_where_examples` at the time of
the located activity change. It records a review of positive reader evidence.
Use the [methodology](methodology.md#reviewing-generation-preferences) for
new work.

## Findings

- **69 declarations in 31 files** expand to **102 [premise rules](glossary.md#premise-rule-and-ask-rule)**. Curated
  covers 101. The additional motion rule comes from the DIFG pack loaded by
  the GSM8K project. The two projects share the other definitions.
- Of the original **245 examples**, 205 stayed unchanged. We replaced or
  completed 40 across 34 rules and added six more contrasts. The final
  **251 examples cover 337 generation preferences**. One sentence can
  demonstrate several preferences.
- **Three examples exposed unsupported readings.** The buyer and the object
  of repainting failed their [semantic roles](glossary.md#semantic-role). Elsewhere, pebbles had “their own
  house”. A building used as the group's own dwelling requires residents in
  this construction. Storage can still be associated with inanimate contents.
- **Ten examples needed better grounding.** Nine omitted the declared
  [discourse](glossary.md#discourse) around a [comparative](glossary.md#comparative), a sequence of shares or a continuation.
  One tried to compare books at a site with a holding having no stated
  site. Both holdings now refer to the library. A negative test changes
  one location.
- **The other 27 edits improve clarity.** They do not establish that all
  the old readings were impossible. For example, companies receiving money
  make a clearer [witness](glossary.md#witness) than machines receiving money. The reader can
  still accept payments to a device. A past expenditure can be compared
  with current spending over a stated interval without supposing a trade
  in currency.

## Located activity

The [rule](../packs/arithmetic/rules/qualified-comparisons.yaml) requires a
complete actor and object frame for an uncounted event. The
[direct-object senses](../packs/core-english/categories/transitive-activities.yaml)
apply only when selected. A person catching a bus and an animal catching
prey are different senses. A dog cannot borrow the transport object from the
other sense. The event site supplies neither a destination nor a count.

| Positive reading outside the default sample | Preference demonstrated |
| --- | --- |
| A dog caught balls in a park | Prefer a person |
| A person paid bills at an office | Prefer a smaller set of activities for standalone samples |
| A person bought cars at a factory | Prefer common retail goods and sales venues |
| A person read books in a park | Prefer study sites |
| A cat caught mice at a farm | Prefer a person, sports balls and play sites |
| A person repainted walls in a school | Prefer furniture |
| A coworker repainted shelves in a pharmacy | Prefer maintenance sites |

The [role tests](../tests/test_located_quantity_event_context.py) preserve
the rejected sentences and change one role at a time. They check the
specific fact, its [provenance](glossary.md#provenance) and the absence of any asserted quantity.
An unrelated grammatical analysis can survive.

## Pack inventory

Counts refer to expanded rules with examples, their examples and their
generation-only filters. The last column records the semantic distinction
checked in each file. Counts describe this audit and are not a release gate.

| Source | Rules | Examples | Filters | Review |
| --- | ---: | ---: | ---: | --- |
| [accumulated-durations](../packs/arithmetic/rules/accumulated-durations.yaml) | 2 | 3 | 3 | Keep owner and subject distinct. An explicit duration difference can leave the baseline unresolved. |
| [acquired-batches](../packs/arithmetic/rules/acquired-batches.yaml) | 3 | 3 | 6 | The fictional collector can make a judgment. Keep the same actor and batch across the report, including negation and continuing relevance. |
| [as-many](../packs/arithmetic/rules/as-many.yaml) | 12 | 70 | 91 | Keep inanimate holders, animal predation, counted instruments, qualifiers and conversational count comparisons. Preserve object and standard separately. |
| [calibrated-resources](../packs/arithmetic/rules/calibrated-resources.yaml) | 1 | 1 | 1 | Two dated reports can switch tense. Each amount retains its date. |
| [capacity-requirements](../packs/arithmetic/rules/capacity-requirements.yaml) | 4 | 5 | 16 | Benches can seat multiple guests. A box with seats and a bench has a seating interpretation. Capacity alone supplies no attendance. |
| [core](../packs/arithmetic/rules/core.yaml) | 29 | 77 | 101 | Revised money, holders, kinship and elision. Completed the student partitions. Other examples cover explicit totals, [anaphora](glossary.md#anaphora), goal quantities, group membership and [comparative](glossary.md#comparative) scope. |
| [equal-content-distribution](../packs/arithmetic/rules/equal-content-distribution.yaml) | 2 | 3 | 2 | Students can receive books. Pencils in a case and goats in a cage both demonstrate valid alternatives to generating aquarium fish. |
| [event-sequences](../packs/arithmetic/rules/event-sequences.yaml) | 4 | 4 | 4 | Collapsing structures support the foundation explanation. Preserve informal “amount of” and check [modal](glossary.md#modal) and finite forms independently. |
| [fractional-resource-use](../packs/arithmetic/rules/fractional-resource-use.yaml) | 3 | 12 | 12 | Measured acquisitions can involve different materials, purposes and verbs. A craft material need not be food. No unstated conversion follows. |
| [indexed-comparisons](../packs/arithmetic/rules/indexed-comparisons.yaml) | 2 | 3 | 3 | Keep the round as an index. Laps and repetitions are countable performances. |
| [indexed-paths](../packs/arithmetic/rules/indexed-paths.yaml) | 1 | 1 | 1 | A present requirement can refer to a route described in the past. A turn count supplies no travel distance. |
| [itemized-accounts](../packs/arithmetic/rules/itemized-accounts.yaml) | 2 | 2 | 2 | A continuing job and a completed order can coexist. An automated charge can be stated without attributing it to a human cashier. |
| [journeys](../packs/arithmetic/rules/journeys.yaml) | 1 | 1 | 2 | Two routes can have different frequencies and tenses. Each schedule stays with its route. |
| [located-yields](../packs/arithmetic/rules/located-yields.yaml) | 1 | 1 | 3 | Candy per house is a plausible distribution. The station and its surrounding subdivision have separate roles. |
| [mixtures](../packs/arithmetic/rules/mixtures.yaml) | 1 | 1 | 1 | Selective removal and the material retained are independent. The pool supplies location. |
| [observable-populations](../packs/arithmetic/rules/observable-populations.yaml) | 2 | 2 | 2 | Use a pond and ducks for a reported waterline observation and birds for a horizon. The sight restriction supplies the visibility evidence. |
| [participant-durations](../packs/arithmetic/rules/participant-durations.yaml) | 1 | 1 | 2 | Accompanying children on a recurring walk is a valid task. Preserve the group [possessive](glossary.md#possessive-and-possessor). |
| [per-member-rates](../packs/arithmetic/rules/per-member-rates.yaml) | 2 | 2 | 3 | Different animal populations can have different schedules and reporting tenses. Keep each rate on its own population. |
| [performance-goals](../packs/arithmetic/rules/performance-goals.yaml) | 1 | 1 | 2 | A club can start a juggling exercise and have a current practice duration. The opening count and the duration have different roles. |
| [population-rates](../packs/arithmetic/rules/population-rates.yaml) | 4 | 5 | 7 | Companies can receive money. No wage, shared period or population size follows from a receipt alone. |
| [predicate-comparisons](../packs/arithmetic/rules/predicate-comparisons.yaml) | 8 | 22 | 32 | Use a recognizable food animal for human consumption. Preserve [predicate](glossary.md#predicate) repetition, [auxiliaries](glossary.md#auxiliary) and the content of memorization. |
| [process-parts](../packs/arithmetic/rules/process-parts.yaml) | 3 | 3 | 3 | A possessive can identify a task or component without naming the performer. Numeric and word [ordinals](glossary.md#cardinal-and-ordinal) remain distinct forms. |
| [proportional-specifications](../packs/arithmetic/rules/proportional-specifications.yaml) | 1 | 2 | 2 | Clay output and water input are different resources. Keep the direction of the ratio and the units. |
| [qualified-comparisons](../packs/arithmetic/rules/qualified-comparisons.yaml) | 1 | 7 | 9 | Replaced the two defective examples. The activity and site supply context only. See the seven contrasts above. |
| [quantity-partitions](../packs/arithmetic/rules/quantity-partitions.yaml) | 1 | 1 | 4 | A business can use a resource at a rate. Count and duration retain their separate units. |
| [relative-inventories](../packs/arithmetic/rules/relative-inventories.yaml) | 2 | 2 | 6 | Retain the supported colloquial comparator and nonhuman giver. The comparison standard and the post-loss amount still need their own evidence. |
| [reporting-accounts](../packs/arithmetic/rules/reporting-accounts.yaml) | 1 | 1 | 1 | A duration can attach to writing without supplying a job or wage. |
| [scoped-rates](../packs/arithmetic/rules/scoped-rates.yaml) | 4 | 10 | 10 | Do not transfer a rate from one job to another. Retain explicit periods, including a day on one side and a week on the other. |
| [uniform-processes](../packs/arithmetic/rules/uniform-processes.yaml) | 1 | 2 | 2 | Supply a timed first part and preserve performer, task and owner. Continuing at the same pace expresses capability. |
| [unit-plans](../packs/arithmetic/rules/unit-plans.yaml) | 1 | 1 | 1 | A named product can be the focus of the count. Limited stock does not give a quantity on hand. |
| [distance](../packs/arithmetic/rules/distance.yaml) | 1 | 2 | 3 | An animal may travel a measured distance. Preserve the distance dimension under alternative comparative wording. |
| **Total** | **102** | **251** | **337** | |

## Replay and limits

Load both projects, expand variants and group by rule ID. Check that shared
definitions agree before counting them once. For each example solve the
whole text. Inspect the target sentence's rule ID, admitted facts and
bindings. Check the preference indices returned by
[`_excluded_preferences`](../src/rulekit/lint/checks.py) and compare their
union with every preference on that rule. Repeating the two project lint
runs exercises these checks without reading any benchmark questions.

All 249 curated examples and all 251 examples in the combined project
passed replay. Strict sampling covered seeds 0–4 for each changed rule,
extended through seed 23 for the located activity. We also checked the
affected family variants after correcting singular agreement after “each”,
the past form “arrived” and the choice of enclosure for animal movement.

The first aquarium sampling change moved four species into a child category.
The reader still recognized them as fish, but the
[total calculation](../src/rulekit/kernel/totals.py) uses direct membership
for closed sets. [DEV-train](glossary.md#evaluation-firewall) exposed a lost answer. The sampling category now
overlaps the original membership. A [regression test](../tests/test_relative_quantity_compositions.py)
checks both the full membership subset and a quantity answer.

A clean replay has limits.

- A report can describe a fictional participant. A conversational count
  comparison can use “less” or an informal comparator already supported by
  the reader. These choices do not license arbitrary role combinations.
- Some standalone patterns record dependent evidence such as “twice that
  many”. A quantity answer still requires the right [antecedent](glossary.md#antecedent). For declared
  contextual patterns, lint checks the surrounding sentence count and
  minimum facts. [Contrast tests](../tests/test_lint.py) also exercise
  mismatched sites. Counting facts alone cannot establish their identity.
- The existing review for `remaining-relative-receipt` concerns an
  unmotivated tense shift between seeing and giving. The revised example
  tests a nonhuman giver. It does not resolve that separate review.

## Capacities, materials and activity sites

The original audit found three further defects in generated text. The
[follow-up tests](../tests/test_scoped_generation_preferences.py) check these
separately from the historical counts above.

| Observation | Sampling change | Reader check |
| --- | --- | --- |
| One chair seated four people | Sample a single place for a chair and several for a bench. Rate each fitting separately. | An unusual capacity can be stated. Attendance still requires occupancy evidence. |
| Products and ingredients were sampled independently | Draw a coherent group of holder, unit, product and process input. Include food, drinks, processed materials, manufacturing and agriculture. | A measured cup of clay or an industrial fuel requirement can be meaningful. A kilogram of playlists cannot supply a physical output. |
| A shopping activity took place at an unlikely site | Choose an optional setting appropriate to the stated activity or occasion. | Shopping at a studio can be explicit. A workplace preceding an order does not locate that order. |

The observed-ratio preference now supplies an alternative producer and
an alternative activity. The sized output still has to match the unit
and holder. The event-capacity variants also include a desk example to
exercise the seating preference. These examples describe what the reader
can accept outside typical generated choices.
