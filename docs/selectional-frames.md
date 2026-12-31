# Selectional frames guide

A **[selectional frame](glossary.md#selectional-roles-and-frames)** is a compact contract attached to a verb category saying
*which kinds of nouns may fill each role* when that verb is used (who does the
action, what it acts on, who receives it, and so on).

This guide explains frames from first principles using **one consistent
"Workshop" example** from start to finish — including inheritance,
`explicit_frame_only` (the `*` symbol in the matrix), `frame_categories`,
`require_declared_frame`, and how to read every symbol in the Explorer's
**Selectional Roles** matrix.

If you are brand new to authoring YAML packs, read
[Getting started](getting-started.md) first. For the complete field-by-field
schema reference, see [YAML reference](yaml-reference.md).

---

## 1. Why frames exist

Suppose you write one general rule for sentences like *"The artisan engraved 3
lanterns."* You want the rule to handle many verbs without copy-pasting the
same pattern 20 times, so you let the verb [slot](glossary.md#token-span-and-slot) match a broad category called
`workshop_action`.

Without frames, that one rule cannot tell which verbs go with which nouns:

- *"The artisan engraved 3 lanterns."* — good.
- *"The workbench engraved 3 lanterns."* — nonsense (a workbench is inanimate).
- *"The artisan faceted 3 lanterns."* — wrong object (you facet gemstones, not lanterns).
- *"The artisan earmarked 3 stipends."* vs *"The artisan earmarked 3 stints."* — the
  same verb (`earmark`) means a **time** allocation in one sentence and a **budget**
  allocation in another.

Instead of splitting one grammar rule into dozens of narrow rules, you attach
the **meaning contract** to the **verb categories** themselves (as frames), and
let one rule enforce them with a single `verb_roles_compatible` check.

---

## 2. The Workshop example used throughout this guide

Every YAML snippet and every sentence in this guide uses the exact same tiny
vocabulary so you can trace how each feature changes what passes and what gets
rejected.

| Group | Category | Words | Role in the Workshop |
| --- | --- | --- | --- |
| People | `workshop_actor` | `artisan`, `apprentice` *(plus [proper names](glossary.md#common-noun-and-proper-name) `Sienna`, `Rowan`)* | Living workers who can act |
| Fixture | `workshop_fixture` | `workbench` | Inanimate furniture (not an actor) |
| Craft items | `craft_object` | `lantern`, `locket` | General items made in the workshop |
| Gemstones | `gemstone` *(child of `craft_object`)* | `opal`, `topaz` | Specific kind of `craft_object` |
| Time | `workshop_time` | `stint` | A period of work time |
| Funds | `workshop_fund` | `stipend` | A unit of budget funding |

And just **four verbs**, each illustrating one frame behavior:

| Verb | Verb category | Frame behavior demonstrated |
| --- | --- | --- |
| `engrave` | `general_craft_verb` | Normal (**always-on**) frame |
| `facet` | `gemstone_craft_verb` *(child of `general_craft_verb`)* | **Inherited + narrowed** child frame |
| `earmark` | `time_allotment_verb` **and** `fund_allotment_verb` *(child: `grant_allotment_verb`)* | **Dual-sense verb** using `explicit_frame_only: true` (`*`) |
| `catalog` | `workshop_action` *(no frame declared)* | **Unframed verb** illustrating `require_declared_frame` |

---

## 3. Part 1 — Declaring frames on verb categories

A frame lives on a verb category in a `rulekit/categories@1` file. You never
declare a frame inside a rule; rules only *reference* frames.

First, here is the [lexicon](glossary.md#lexicon) defining our pack-local Workshop words (*lantern*,
*stipend*, *engrave*, *facet*, and *catalog* are already declared in `packs/core-english`):

```yaml
format: rulekit/lexicon@1
entries:
  artisan: {senses: [noun], plural: artisans}
  apprentice: {senses: [noun], plural: apprentices}
  workbench: {senses: [noun], plural: workbenches}
  locket: {senses: [noun], plural: lockets}
  opal: {senses: [noun], plural: opals}
  topaz: {senses: [noun], plural: topazes}
  stint: {senses: [noun], plural: stints}
  # earmark / engrave / facet / catalog / lantern / stipend are already supplied by core-english
```

Now here are the categories and their **[selectional frames](glossary.md#selectional-roles-and-frames)**:

```yaml
format: rulekit/categories@1
categories:
  # --- Noun categories (what can fill a role) ---
  workshop_entity: {parent: noun}
  workshop_actor: {parent: workshop_entity}
  workshop_fixture: {parent: workshop_entity}

  craft_object: {parent: noun}
  gemstone: {parent: craft_object}
  workshop_time: {parent: noun}
  workshop_fund: {parent: noun}

  # --- Verb categories (the frames live here) ---
  workshop_action: {parent: verb}

  # 1. Normal always-on frame
  general_craft_verb:
    parent: workshop_action
    selectional_roles:
      actor: workshop_actor
      theme: craft_object

  # 2. Child frame: inherits actor=workshop_actor, narrows theme to gemstone
  gemstone_craft_verb:
    parent: general_craft_verb
    selectional_roles:
      theme: gemstone

  # 3. Always-on time frame for the dual-sense verb 'earmark'
  time_allotment_verb:
    parent: workshop_action
    selectional_roles:
      actor: workshop_actor
      theme: workshop_time

  # 4. Opt-in (explicit_frame_only) budget frame for the same verb 'earmark'
  fund_allotment_verb:
    parent: workshop_action
    explicit_frame_only: true
    selectional_roles:
      actor: workshop_actor
      theme: workshop_fund

  # 5. Child of an explicit_frame_only category inherits both the frame and '*'
  grant_allotment_verb:
    parent: fund_allotment_verb

members:
  workshop_actor: [artisan, apprentice]
  workshop_fixture: [workbench]
  craft_object: [lantern, locket]
  gemstone: [opal, topaz]
  workshop_time: [stint]
  workshop_fund: [stipend]

  workshop_action: [catalog]
  general_craft_verb: [engrave]
  gemstone_craft_verb: [facet]
  time_allotment_verb: [earmark]
  grant_allotment_verb: [earmark]
```

### What each field on a verb category does

| Field | Meaning |
| --- | --- |
| `selectional_roles` | A map of `role_name: noun_category`. Common role names are `actor` (who acts), `theme` (what is acted on), and `recipient` (who receives it). The names are conventions — they just need to match what your rules pass to `verb_roles_compatible.roles`. |
| `parent` | Child categories automatically inherit every role from their parent and can override a role with a narrower noun category (`gemstone_craft_verb` inherits `actor: workshop_actor` and narrows `theme` to `gemstone`). |
| `explicit_frame_only` | Default `false`. When `true`, this frame (and any children inheriting from it, like `grant_allotment_verb`) stays **inactive by default** and only runs when a rule explicitly opts into it via `frame_categories`. |
| `selectional_role_numbers` | Optional map of `role_name: singular \| plural` when a role also requires grammatical number (for example, `theme: plural`). |

---

## 4. Part 2 — Checking frames in a rule

Declaring `selectional_roles` on a category does nothing until a rule checks it
with `verb_roles_compatible` in its `where:` list.

Here are **three rules** over the same Workshop categories — each one shows a
different `verb_roles_compatible` setting:

1. **`workshop/general-record`** — standard always-on check (no
   `frame_categories`, `require_declared_frame` left at default `false`).
2. **`workshop/budget-allotment`** — opts into the `explicit_frame_only` budget
   frame using `frame_categories: [fund_allotment_verb]`, with
   `require_declared_frame: true`.
3. **`workshop/strict-record`** — requires every matched verb to own a declared
   frame (`require_declared_frame: true`), blocking unframed `catalog`.

```yaml
format: rulekit/rules@1
rules:
  # Rule 1: General check — uses always-on frames; unframed verbs stay open.
  - id: workshop/general-record
    phase: read
    match:
      sentence:
        - {slot: who, type: entity, common_noun_cat: workshop_entity, referential: true, at_start: true}
        - {slot: act, cat: workshop_action, finite_form: true}
        - {slot: item, type: counted}
        - {lit: ".", consume_skipped: true}
    where:
      - number_compatible: [who, act]
      - verb_roles_compatible:
          verb: act
          roles:
            actor: [who]
            theme: [item]
          allow_proper_name: [who]
    consumes: [act, item]
    satisfies: {act: [subject, dobj]}
    emits:
      - {fact: quantity, entity: "{who}", measure: "{item}", value: item, verb: "{act}"}

  # Rule 2: Budget rule — wakes up the explicit_frame_only fund_allotment_verb frame.
  - id: workshop/budget-allotment
    phase: read
    match:
      sentence:
        - {lit: budget, at_start: true}
        - {lit: ":", consume_skipped: true}
        - {slot: who, type: entity, common_noun_cat: workshop_entity, referential: true}
        - {slot: act, cat: workshop_action, finite_form: true}
        - {slot: item, type: counted}
        - {lit: ".", consume_skipped: true}
    where:
      - number_compatible: [who, act]
      - verb_roles_compatible:
          verb: act
          roles:
            actor: [who]
            theme: [item]
          frame_categories: [fund_allotment_verb]
          require_declared_frame: true
          allow_proper_name: [who]
    consumes: [act, item]
    satisfies: {act: [subject, dobj]}
    emits:
      - {fact: quantity, entity: "{who}", measure: "{item}", value: item, verb: "{act}"}

  # Rule 3: Strict rule — rejects verbs that have no declared frame (like 'catalog').
  - id: workshop/strict-record
    phase: read
    match:
      sentence:
        - {lit: verified, at_start: true}
        - {lit: ":", consume_skipped: true}
        - {slot: who, type: entity, common_noun_cat: workshop_entity, referential: true}
        - {slot: act, cat: workshop_action, finite_form: true}
        - {slot: item, type: counted}
        - {lit: ".", consume_skipped: true}
    where:
      - number_compatible: [who, act]
      - verb_roles_compatible:
          verb: act
          roles:
            actor: [who]
            theme: [item]
          require_declared_frame: true
          allow_proper_name: [who]
    consumes: [act, item]
    satisfies: {act: [subject, dobj]}
    emits:
      - {fact: quantity, entity: "{who}", measure: "{item}", value: item, verb: "{act}"}

asks:
  - id: ask/workshop-count
    match:
      question:
        - {lit: how, at_start: true}
        - {lit: many}
        - {slot: item, type: plural, uncounted: true, bare: true}
        - {lit: did}
        - {slot: who, type: entity, common_noun_cat: workshop_entity, referential: true}
        - {slot: act, cat: workshop_action, bare_form: true}
        - {lit: "?", consume_skipped: true}
    resolves: {consumer: single-entity, entity: "{who}", measure: "{item}", verb: "{act}"}
    satisfies: {act: [subject, dobj]}
```

Look closely at the `roles:` block:

```yaml
verb_roles_compatible:
  verb: act          # the slot holding the verb in THIS rule
  roles:
    actor: [who]     # check THIS rule's `who` slot against the frame's `actor` category
    theme: [item]    # check THIS rule's `item` slot against the frame's `theme` category
  allow_proper_name: [who]
```

You can put **multiple [slots](glossary.md#token-span-and-slot)** in one role list — for example, in a comparison
rule like *"The artisan engraved more lanterns than the apprentice"*, you write
`actor: [who, std]` so both people are checked against `actor`.

---

## 5. Part 3 — Step-by-step: normal frames & inheritance (`engrave` vs `facet`)

Let's trace `workshop/general-record` on our first two verbs:

| Sentence | Winning frame | Result | Why |
| --- | --- | --- | --- |
| *"The artisan engraved 3 lanterns."* | `general_craft_verb` (`actor: workshop_actor`, `theme: craft_object`) | **Matches** | `artisan` ∈ `workshop_actor` and `lantern` ∈ `craft_object`. |
| *"The artisan engraved 3 opals."* | `general_craft_verb` | **Matches** | `opal` ∈ `gemstone`, which has `parent: craft_object`. |
| *"Sienna engraved 3 lanterns."* | `general_craft_verb` | **Matches** | [Proper name](glossary.md#common-noun-and-proper-name) `Sienna` is allowed by `allow_proper_name: [who]`. |
| *"The workbench engraved 3 lanterns."* | `general_craft_verb` | **Rejected** | `workbench` ∈ `workshop_fixture`, not `workshop_actor`. |
| *"The artisan engraved 3 stints."* | `general_craft_verb` | **Rejected** | `stint` ∈ `workshop_time`, not `craft_object`. |
| *"The artisan faceted 3 opals."* | `gemstone_craft_verb` (`actor: workshop_actor`, `theme: gemstone`) | **Matches** | `facet` inherits `actor: workshop_actor` and narrows `theme` to `gemstone`; `opal` ∈ `gemstone`. |
| *"The artisan faceted 3 lanterns."* | `gemstone_craft_verb` | **Rejected** | **Most-specific frame wins:** `gemstone_craft_verb` suppresses its broader parent `general_craft_verb`, so `lantern` (`craft_object`, not `gemstone`) cannot sneak through via the parent. |

### The "most-specific frame wins" rule

Because `gemstone_craft_verb` is a child of `general_craft_verb`, `facet`
technically belongs to *both* categories. When selecting frames for `facet`, the
engine drops ancestor frames whenever a more specific applicable descendant
exists. That guarantees a child's tightened role (`theme: gemstone`) can never
be bypassed by its parent's broader role (`theme: craft_object`).

---

## 6. Part 4 — `explicit_frame_only` (`*`) and `frame_categories` (`earmark`)

Now look at **`earmark`**, which belongs to **two** verb categories:

1. `time_allotment_verb` — **normal** (`explicit_frame_only: false`), expects
   `theme: workshop_time` (`stint`).
2. `grant_allotment_verb` (child of `fund_allotment_verb`) — **opt-in**
   (`explicit_frame_only: true`), expects `theme: workshop_fund` (`stipend`).

Notice two crucial facts about `grant_allotment_verb`:
- `grant_allotment_verb` did not have to repeat `explicit_frame_only: true` or
  `selectional_roles:` — it **inherited both** from its parent
  `fund_allotment_verb`. That is why it shows `↑*` in the matrix (just like
  `budget_spend_verb` inherits `↑*` from `spend_verb`).
- Because it is marked `explicit_frame_only`, its budget frame is **asleep** in
  normal rules and **only wakes up** when a rule explicitly lists
  `fund_allotment_verb` (or `grant_allotment_verb`) in `frame_categories:`.

Watch the exact same verb `earmark` behave in **Rule 1** vs **Rule 2**:

| Rule | `frame_categories` | Active frames for `earmark` | *"The artisan earmarked 3 stints."* (`workshop_time`) | *"The artisan earmarked 3 stipends."* (`workshop_fund`) |
| --- | --- | --- | --- | --- |
| **Rule 1** (`workshop/general-record`) | *(omitted)* | `time_allotment_verb` only (`grant_allotment_verb` is asleep) | **Matches** | **Rejected** |
| **Rule 2** (`workshop/budget-allotment`) | `[fund_allotment_verb]` | `grant_allotment_verb` only (`fund_allotment_verb` is woken up **and** filters out other families) | **Rejected** | **Matches** |

> Notice what `frame_categories:` actually does: it is **both an activation key
> and a filter**.
>
> 1. Any `explicit_frame_only` family listed in `frame_categories:` (and all its
>    descendants, like `grant_allotment_verb` under `fund_allotment_verb`) is
>    **woken up**.
> 2. At the end of selection, **only** frames descending from the listed
>    `frame_categories:` are kept — so Rule 2 accepts `stipends` and rejects
>    `stints` (and also rejects `engrave`/`facet` in budget lines).

---

## 7. Part 5 — Unframed verbs and `require_declared_frame` (`catalog`)

Our fourth verb, **`catalog`**, belongs to `workshop_action`, which has **no**
`selectional_roles` declared anywhere on its ancestor chain.

What happens when a rule runs `verb_roles_compatible` on a verb with **zero**
applicable frames? That is controlled by `require_declared_frame`:

| Setting | Behavior on unframed `catalog` | *"The artisan cataloged 3 lanterns."* | *"The workbench cataloged 3 stints."* |
| --- | --- | --- | --- |
| `require_declared_frame: false` *(default — Rule 1)* | **Open:** no frame means nothing to fail, so the check passes automatically. | **Matches** | **Matches** *(no frame to reject it)* |
| `require_declared_frame: true` *(Rule 3)* | **Closed:** at least one active frame must exist, otherwise the match is rejected. | **Rejected** | **Rejected** |

**When to use each:**
- Leave `require_declared_frame: false` on general-purpose rules where you want
  framed verbs to obey their contracts while unframed verbs stay open.
- Set `require_declared_frame: true` on specialized rules (like our budget rule
  or a domain-specific process-rate rule) where **only** verbs explicitly
  declaring one of the expected frames should match.

---

## 8. Part 6 — Four subtle rules that trip authors up

### 1. Every mapped role must exist in the winning frame

If a rule checks `roles: {actor: [who], theme: [item]}`, then a frame that
declares **only** `selectional_roles: {theme: craft_object}` (without `actor`,
and without inheriting `actor` from its parent) is **skipped** — it does not
satisfy the rule because it lacks `actor`.

Always make sure each frame either declares every role the rule maps or
inherits the missing roles from a parent category (the way `gemstone_craft_verb`
inherits `actor: workshop_actor` from `general_craft_verb`).

### 2. Sibling frames are alternatives, never a mix-and-match

Suppose a verb belongs to **two always-on sibling categories** (neither is a
parent of the other):
- Frame A: `{actor: workshop_actor, theme: craft_object}`
- Frame B: `{actor: workshop_fixture, theme: workshop_time}`

One **single** complete frame must accept **every** mapped [slot](glossary.md#token-span-and-slot) together. You
cannot validate `actor` against Frame A and `theme` against Frame B.

### 3. Proper names and plural pronouns need explicit opt-ins

Common-noun categories like `workshop_actor` contain [common nouns](glossary.md#common-noun-and-proper-name) (`artisan`,
`apprentice`), not proper names (`Sienna`) or plural pronouns (`they`). On
`verb_roles_compatible`, opt those [slots](glossary.md#token-span-and-slot) in explicitly when the rule's slot type
permits them:

- `allow_proper_name: [who]` — allows proper names (and resolved pronouns
  pointing to a proper name) to satisfy `who`.
- `allow_plural_pronoun: [who]` — allows plural pronouns (`they`, `them`) on
  `who`.
- `allow_plural_class: [item]` — allows plural comparison classes on `item`.
- `allow_unbound_trigger: true` — skips the check cleanly when the verb slot
  itself is inside an `opt:` branch and did not bind.

### 4. Sub-sense disambiguation uses *all* frames (without rejecting)

When a noun has multiple declared `sub_senses`, the engine inspects *all*
[selectional frames](glossary.md#selectional-roles-and-frames) on the verb (including `explicit_frame_only` ones) purely to
help pick the compatible [sub-sense](glossary.md#sub-sense). That helper never rejects a match — only
`verb_roles_compatible` rejects.

---

## 9. Part 7 — Reading the Selectional Roles Matrix in Explore

Open **Explore → Categories → Matrix → [Selectional Roles](glossary.md#selectional-roles-and-frames)** and choose a
[semantic role](glossary.md#semantic-role) (for example, `theme`). Every row is a verb category, every column
is a noun category, and each cell shows how that verb category's frame relates
to that noun category:

| Symbol | Name | What it means (using the Workshop `theme` role) |
| --- | --- | --- |
| `✓` | **Declared** | This verb category directly sets `theme:` to this noun category (e.g., `general_craft_verb × craft_object`, `gemstone_craft_verb × gemstone`). |
| `↑` | **Inherited** | This verb category did not declare `theme:` itself, so it inherits this target from an ancestor via `parent:` (e.g., `grant_allotment_verb × workshop_fund` inherits from `fund_allotment_verb`, shown as `↑*`). |
| `∩` | **Shared members** | The noun category in this column is not the exact target, but it shares words with the frame's target (for example, `general_craft_verb × gemstone` shares `opal`/`topaz`, so `engrave` accepts gemstones). |
| `×` | **Outside frame** | The verb category has a `theme:` frame, and this noun category has **no** words allowed by it (for example, `gemstone_craft_verb × workshop_time` is `×`). |
| `⊥` | **[Disjoint](glossary.md#disjoint)** | The categories are explicitly declared `disjoint_with` each other. |
| `*` *(suffix)* | **[Explicit-frame-only](glossary.md#explicit-frame-only)** | Appended to `✓*`, `↑*`, `∩*`, or `×*` whenever the frame comes from an `explicit_frame_only: true` category (directly or inherited). It reminds you that this frame is **asleep by default** and only takes effect in rules naming that family in `frame_categories:`. |

### Concrete example from the Workshop matrix (`theme` role)

| Verb category \ Noun category | `craft_object` | `gemstone` | `workshop_time` | `workshop_fund` |
| --- | :---: | :---: | :---: | :---: |
| `general_craft_verb` (`engrave`) | `✓` | `∩` | `×` | `×` |
| `gemstone_craft_verb` (`facet`) | `∩` | `✓` | `×` | `×` |
| `time_allotment_verb` (`earmark`) | `×` | `×` | `✓` | `×` |
| `fund_allotment_verb` | `×*` | `×*` | `×*` | `✓*` |
| `grant_allotment_verb` (`earmark`) | `×*` | `×*` | `×*` | `↑*` |

Notice why `gemstone_craft_verb × craft_object` shows `∩` (amber, shared
members): `craft_object` contains both `lantern`/`locket` (rejected) and
`opal`/`topaz` (accepted via `gemstone`), so the two categories overlap rather
than being totally outside each other.

---

## 10. Quick decision checklist

| Situation | What to write |
| --- | --- |
| A verb *always* requires a certain kind of subject/object everywhere it appears | Put `selectional_roles:` on a normal category (`explicit_frame_only: false`). |
| A narrower group of verbs needs a stricter object than its parent | Create a child category with `parent:` pointing to the broader category and override just the narrowed role in `selectional_roles:`. |
| The same verb has a **special-purpose** meaning in one rule family that would break other rules if always on | Set `explicit_frame_only: true` on the special category, and opt in with `frame_categories:` in the rules that want it. |
| A specialized rule should *only* match verbs that explicitly carry one of its expected frames | Add `require_declared_frame: true` alongside `frame_categories:`. |
| A rule's subject [slot](glossary.md#token-span-and-slot) can hold a [proper name](glossary.md#common-noun-and-proper-name) (`Sienna`) as well as a common noun (`the artisan`) | Add `allow_proper_name: [who]` to `verb_roles_compatible`. |
