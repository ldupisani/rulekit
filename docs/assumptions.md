# Assumptions in arithmetic answers

A question can ask for a stated observation, a consequence of the observations,
or a consequence that needs another premise. Only the last case calls for an
answer assumption. An explicit hypothetical clause still belongs to the
question and retains its own [provenance](glossary.md#provenance).

## Selecting a reading

The default `assumption_reading: ordinary` asks for confirmation before
committing a conditional result. Curated and GSM8K explicitly use
`assumption_reading: word-problem`. They allow supported conventions and
report each one beside the result. The specialised `purchase_reading` and
`retention_reading` settings retain their own selection and evidence checks.

The [selection code](../src/rulekit/kernel/assumptions.py) runs after the
answer guards. Its generic confirmation covers the [conjunction](glossary.md#conjunction-and-disjunction) of pending
conditions for this calculation. A new question, participant, date, earlier
reading or source amount requires another decision. Where two different
values can be calculated, present the supported alternatives individually.
An empty option list asks for missing evidence. A confirmation can never
repair conflicting facts or an unaccounted quantity.

In the Designer, choose **Review assumptions** on a conditional answer.
Follow each source in the [deictic](glossary.md#deixis) field. The CLI accepts
`--interpretation review-assumptions` on `solve` and `diagnose`. Pass back
the returned option ID with `--interpretation` for the same input.
For example, try the following synthetic problem.

```sh
uv run rulekit --project projects/curated solve --interpretation review-assumptions \
  'Mira received $12. How much money does Mira have?'
```

The receipt establishes a gain of 12 dollars. A balance of 12 also needs
a zero opening. “Mira had some money” defeats that reading. “Mira had $8”
establishes an opening and gives 20. “How much did Mira receive?” still
asks about the gain alone.

## Reviewing the scope

- A payment can settle a priced purchase or represent another expense.
  Reconcile the buyer, item, transaction and amount before adding costs.
  Keep the payment and price as separate evidence even when charged once.
- An inventory needs enough stock at every withdrawal. Use dates attached to
  the [predicates](glossary.md#predicate). Keep competing timelines open when they cannot be ordered.
- A pronoun may refer to two personal holders or to a larger group that also
  includes an institution. Use one selected roster for both the sum and
  the denominator. A named pair already supplies that roster.
- A count of six is answerable even when the completeness of the census is
  unresolved. Deriving a population from a share adds a separate condition.
- A repeated use can involve the same physical item. Six people using a
  blanket on four days need six blankets under reuse and 24 under replacement.
- Equal expense names across two periods establish the bundle being discussed.
  Recovering the earlier income additionally depends on constant expense
  amounts and a compatible change to the income base.

## Review checklist

The rows below cover the 45 kinds found in the initial curated replay and the
additional choices exercised by the [contrast tests](../tests/test_scoped_inference.py).
These are questions for rule authors. Some checks require further evidence
that the current readers cannot express. The executable examples and their
expected IDs live in [ask coverage](../projects/curated/ask-coverage.yaml).
The [coverage tests](../tests/test_premise_ask_coverage.py) check which reader
supplies the fact, which assumptions are disclosed, and whether a confirmed
ordinary reading reproduces the declared result.

| Area | Interpretation | Check before applying it |
| --- | --- | --- |
| Money | `charge-settlement` | A bill establishes an [obligation](glossary.md#obligation). For a resulting balance, check whether the payer settled it once from this account. Keep explicit non-payment and the opening balance separate. |
| Money | `surcharge-on-quoted-item` | A separate fee can apply once to a unique compatible item price. Check the currency, the time and whether the question asks for the price before the fee. |
| Rates | `recurring-interval` | A frequency may admit different intervals. Reading the amount under the original label needs no choice. Counting complete intervals or translating the label to a denominator does. |
| Inventory | `binary-produce-quality` | An explicit [complement](glossary.md#complement) excludes exactly the named subset. Calling all remaining produce good or fresh requires a binary classification of that same collection at that time. |
| Inventory | `additional-containers-same-content` | Use product and lot identity for additional purchases. Matching container names alone do not identify their contents. |
| Inventory | `closed-quota-chain` | Check every intermediate contributor’s actual output and reporting period before multiplying stated requirements. |
| Inventory | `distinct-supply-per-period` | Compare uses with distinct physical units and preserve explicit replacement. |
| Inventory | `earned-free-item-delivered` | Separate an entitlement from actual receipt. Require another transaction or explicit fulfillment before adding a physical item. |
| Inventory | `full-capacity-plan` | Separate a minimum feasible plan at capacity from what actually happened. Check recurrence and partially filled final loads. |
| Inventory | `one-complete-carrier-per-event` | Check how many carriers were used and whether the full contents participated in each event. |
| Inventory | `proportional-fully-stocked-containers` | Check the fill proportion and size rule separately for each container and each time. Do not infer actual stock from a rated limit alone. |
| Inventory | `required-correction-completed` | A required correction may still be pending. Check whether it actually happened before the closing count. |
| Inventory | `reused-supply` | Select reuse for this stay. A stated replacement blocks this reading. |
| Inventory | `shared-lot-fully-used` | Ask whether the named participants used all and only the purchased lot. Check leftovers, contributions and additional participants. |
| Inventory | `uniform-outer-contents` | In a nested partition, an unmarked inner count applies to each outer container under the word-problem convention. A [collective](glossary.md#collective-and-distributive) marker counts it once. Check each partition separately. |
| Inventory | `uniform-remaining-contents` | An average over the remaining holders is available from a total and count. An individual value also requires equal contents or an explicit allocation. |
| Inventory | `zero-opening-balance` | Compare a receipt with a holding after that receipt. An unknown initial quantity or an impossible intermediate balance defeats the [projection](glossary.md#recall-and-projection). |
| Measurement | `equal-component-sizes` | Check that the fraction measures the same whole and the parts have equal size. Equal counts alone do not establish equal area or mass. |
| Measurement | `explicitly-depicted-components` | Distinguish properties of a represented object from the parts visible in the specific depiction. |
| Measurement | `ordinary-component-count` | Treat typical component counts as defaults for the stated objects. Explicit missing parts or variants override the default. |
| Measurement | `rectangular-container` | Attach the shape to this container. A stated shape wins, and incompatible geometry blocks the rectangular model. |
| Measurement | `relative-extent-as-material-amount` | Check what the comparison measures and what relationship connects that dimension to the quantity of material. |
| Money | `assumed-purchase-per-member` | Distinguish attendance from purchase. Check who needed a ticket, who received one and who paid. |
| Money | `closed-finance-charges` | Scope the result to the particular contract and payment date. Separate principal after the stated payments from an actual payoff figure. |
| Money | `closed-purchase-balance` | Project a single quoted purchase against the buyer’s explicit cash holding. Check that no other change intervenes. The projected debit remains local to this question. |
| Money | `closed-production-costs` | Identify the product, production window and which costs enter profit. Distinguish the margin over listed costs from total profit. |
| Money | `change-relative-to-balance` | Confirm that a receipt or addition is measured against the preceding balance. Match the holder, denomination, order and any named destination. A comparison between purchases or contributions supplies no such base. |
| Money | `closed-savings-account` | Identify the opening balance, saving period, income sources and withdrawals. Do not let the absence of an amount settle an explicitly unknown balance. |
| Money | `complete-budget-expenses` | Account for known expenses between the opening and closing balances. Confirm whether the unnamed cost explains all of the residual. |
| Money | `complete-purchase-list` | Check which purchases the owned total includes and remove a price to expose missing operands. |
| Money | `deposit-from-stated-proceeds` | Tie the deposit to a receipt or a bounded sales session. A rival source needs [clarification](glossary.md#clarification). |
| Money | `expenditure-classification` | Check the [product, modifier and payment conditions](yaml-reference.md#spending-classifications) on each line. Confirm included and excluded charges for this buyer and question, with each settlement counted once. A stated heading needs no convention. |
| Money | `income-increase-applies-to-base` | Check whether the raise is the whole change in income for the quoted period. |
| Money | `offer-count-covered-by-quote` | Link the quote to the exact lot, quantity and offer period. A separate quantity can describe another purchase. |
| Money | `per-service-supplement` | Check whether the supplement applies per visit, per person or once to the entire bill. |
| Money | `purchase-total-includes-continuation` | Check whether the total extends to a later lot. An exhausted total cannot establish a free lot. |
| Money | `regular-price-for-unspecified-members` | Check each member’s eligibility. Unspecified eligibility can change the price, even if a single regular price is quoted. |
| Money | `single-purchase-cash-difference` | Use the existing bounded purchase policy as a reference. Keep explicit allocation, accepted interpretation and unresolved expenses distinct. |
| Money | `single-purchase-tender` | Change requires a compatible purchase and tender. A question pronoun open between payer and payment [recipient](glossary.md#semantic-role) can designate the payer only within this settlement. Vary the paid item, date, recipient or site independently. |
| Money | `times-more-expensive-as-multiple` | Distinguish *"k times as expensive"* (`k × base`) from comparative *"k times more expensive"*, which word-problem convention reads multiplicatively (`k × base`) rather than additively (`(k + 1) × base`). |
| Money | `coin-sum-in-cents` | When all monetary evidence consists exclusively of sub-dollar coins and the question asks *"how much money"* without naming cents or dollars, report the total in cents under word-problem reading and prompt for cents vs. dollars under ordinary reading. |
| Money | `net-profit-over-stated-costs` | When unit production costs and sales revenue are both explicitly stated and the question asks how much money is made, treat the ask as net profit (revenue minus stated costs) under word-problem reading and offer revenue vs. profit under ordinary reading. |
| Money | `extrapolated-sequence-pattern` | Continue an unstated saving or accumulation pattern only when three or more consecutive indexed terms establish one exact arithmetic or geometric law. Prompt under ordinary reading and decline ambiguous or shorter sequences. |
| Money | `unchanged-expense-amount` | Match the expense bundle and both periods. A shared label alone gives no equality of amounts. |
| Money | `uniform-lot-price` | One lot cost determines an average. Ask whether each item actually costs that amount. |
| Participants | `equal-member-contributions` | Establish whether groups or individuals are sharing the cost. Equal group sizes can hide different interpretations. |
| Participants | `same-giver-continuation` | For one stock account, check that a comparison continues the same giver’s earlier transfer to the referenced recipient. The opening participant must be a supported actor. Each rival must already be a recipient in that account. A competing giver, missing standard or conflicting stock blocks the calculation. Confirmation leaves the original pronouns open. |
| Participants | `individual-competition-goal` | Keep a team goal separate from individual goals. Resolve the participant set before computing remaining rates. |
| Participants | `name-component-layout` | Treat the name layout as a declared naming convention. Allow a supplied surname boundary to take precedence. |
| Participants | `occupied-places-belong-to-group` | Ask whether the occupied places all belong to this group. Check outside attendees and empty reserved seats separately. |
| Participants | `one-client-per-service` | Separate the number of visits from the number of distinct clients. Check repeat customers and shared appointments. |
| Participants | `one-item-per-customer` | Check units per customer and the first qualifying transaction independently. Bind both to the same promotion. |
| Participants | `one-item-per-recipient` | Retain the recipient group as evidence. Require a stated allotment or disclose a one-per-person convention for this plan. |
| Participants | `stated-need-fulfilled` | Separate a stated obligation or target (*"needs to deliver"*) from completed action (*"delivers"*). A modal question commits unconditionally; an indicative question requires confirmation under ordinary reading and discloses fulfillment under word-problem reading. |
| Population | `complete-source-partition` | Require exhaustive, non-overlapping sources for the same total. A residual may cover several unmentioned sources. |
| Population | `complete-visible-count` | Preserve direct counted amounts by observer and occasion. Check exhaustiveness for the specific group before inferring the unseen count. |
| Population | `screening-complement` | Check whether everyone was screened, the exclusions are [disjoint](glossary.md#disjoint) and everyone else actually entered. |
| Time | `activity-enclosing-cycle` | Determine how often the named activity occurs in the larger cycle. Check partial cycles and seasonal gaps. |
| Time | `annual-daily-earnings` | Bind each person to a work calendar. Separate workdays, paid days, the year and any leap day. |
| Time | `constant-stated-output-rate` | Keep an ability separate from the observed rate. Apply the rate only to supported active intervals for this worker and task. |
| Time | `daily-goal-recurrence` | A named-day schedule can suggest that an unqualified target applies each day. Both a daily descriptor and an explicit per-day period establish the cadence directly. |
| Time | `shortfall-carryover`, `fresh-daily-target` | Without an explicit make-up policy or applicable intention, distinguish rolling the deficit forward from starting a fresh day. When the amounts differ, ordinary reading offers both options. Word-problem reading discloses carryover by default. |
| Time | `equal-return-leg-distance` | Identify the outbound and return route, endpoints and mode. A detour or a different route blocks reuse of the distance. |
| Time | `equal-return-leg-duration` | Bind symmetry to each traveler, route, mode and period. Reuse an outbound time only when justified or explicitly accepted. |
| Time | `extent-reporting-period` | Identify which work amounts fall inside the reporting period. A question naming a week cannot by itself date an unmarked event. |
| Time | `leap-calendar` | Confirm a leap year only if the named months have a different length and the year is unresolved. |
| Time | `non-leap-calendar` | Use the actual year when known. If an unknown year changes the count, offer the two calendar outcomes. |
| Time | `nonoverlapping-attendance` | Distinguish elapsed time from accumulated participant time. Check overlaps on the observer’s schedule. |
| Time | `prefix-average-per-period` | Bind the denominator of the average to the named period. Ask whether the number covers the whole interval if both readings fit. |
| Time | `repeated-partition-composition` | Use the existing recurrence scope as a reference. Check period selection, composition and prices independently. |
| Time | `weekly-working-day-schedule` | Check which week the workdays cover and whether the same schedule repeats. Keep exceptional trips separate. |
| Time | `four-week-month` | Convert a weekly rate to a monthly total using four weeks per month only when no calendar month is named. Offer confirmation under ordinary reading. |
| Time | `activity-session-day-scope` | When an activity states a weekly visit frequency alongside a per-day duration, scope *"each day"* to the stated visit days under word-problem reading and prompt for visit-days vs. seven-day week under ordinary reading. |
| Time | `described-activity-interval` | Bind an otherwise unbounded output or duration question to the single stated activity interval. A recurring cadence cannot establish a completed batch. |
| Time | `additional-activity-duration` | Treat the continuation after a pause as additional working time. Exclude the pause from the total. |
| Time | `paid-working-time` | Count the requested hours as paid work within the stated schedule. A pay rate alone cannot establish attendance. |
| Plans | `planned-output` | Report the target of the adopted specification. Completion remains unknown. |
| Time | `sustained-travel-pace` | For a distance someone can travel, confirm they can maintain the quoted pace for the full requested duration. A capability alone establishes no completed trip. |
| Time | `constant-speed-at-stated-maximum` | When a maximum speed is stated and a question assumes constant speed without naming another speed, equate the constant speed to the stated maximum under word-problem reading and prompt under ordinary reading. |
| Time | `distributive-occasion-dose` | When a single fractional or counted dose precedes two conjoined daily occasions (*"in the morning and before bed"*), apply the dose to each occasion under word-problem reading and offer per-occasion vs. combined readings under ordinary reading. |
| Rates | `generic-vehicle-fuel-rate` | Apply a generic class fuel-consumption statement (*"A car uses..."*) to a specific owner's vehicle of the same class under word-problem reading and confirm under ordinary reading. |
| Reference | `coordinated-clause-subject-antecedent` | Bind an ambiguous object pronoun (*"her"* / *"him"*) in a coordinated duration clause to the subject of the preceding speed-ratio comparison under word-problem reading and prompt for clarification between both named participants under ordinary reading. |
