# Getting started with YAML in the RuleKit Designer

Welcome to RuleKit. This guide is for anyone opening the **RuleKit Designer**
to add vocabulary, organize word categories, or author grammar rules in YAML
for the first time.

You do **not** need a software engineering background or familiarity with
RuleKit's internal terminology to read this guide. If you are comfortable with
ordinary English grammar — nouns, verbs, subjects, objects, singular vs.
plural, verb tenses, articles, and prepositional phrases — you already have the
mental model you need. When you are ready for the full field-by-field catalog,
continue to the [YAML reference](yaml-reference.md) or open **Live schemas** in
the navigation bar above.

## Contents

- [1. How RuleKit reads English](#1-how-rulekit-reads-english)
- [2. Finding your way around the Designer](#2-finding-your-way-around-the-designer)
- [3. YAML in three minutes](#3-yaml-in-three-minutes)
- [4. Walkthrough: from new words to a working rule](#4-walkthrough-from-new-words-to-a-working-rule)
- [5. The Designer authoring loop: test, debug, verify](#5-the-designer-authoring-loop-test-debug-verify)
- [6. Golden rules and common pitfalls](#6-golden-rules-and-common-pitfalls)

## 1. How RuleKit reads English

RuleKit is a **[deterministic](glossary.md#deterministic)** reading engine. Unlike a language model, it
never guesses from statistics or intuition. Every word sense, grammatical
relationship, and sentence pattern comes from plain-text **YAML** files
grouped into **packs**.

When you enter a short passage in the Designer — for example, *"Sienna stashed
6 medallions. How many medallions did Sienna stash?"* — and click **Read**,
RuleKit works through four transparent stages:

1. **Dictionary lookup.** RuleKit checks its **[lexicon](glossary.md#lexicon)** for each word's part
   of speech (noun, verb, adjective, preposition, [auxiliary](glossary.md#auxiliary), and so on), its
   singular/plural number, and its base dictionary form. Capitalized personal
   names like *Sienna* or *Rowan* do not need dictionary entries; RuleKit
   recognizes them automatically as [proper names](glossary.md#common-noun-and-proper-name).
2. **Phrase grouping (*[condensation](glossary.md#condensation)*).** Before any sentence rule runs,
   RuleKit groups words that function as a single grammatical phrase. For
   instance, *6 medallions* is grouped into one counted noun phrase (`count=6`,
   [head noun](glossary.md#head-noun) `medallion`), and *the baker* becomes one [definite](glossary.md#determiner) noun phrase.
3. **Rule matching.** Each [declarative](glossary.md#declarative-and-interrogative) sentence is matched against **premise
   rules** that describe grammatical constructions and emit structured
   **facts** (such as *"Sienna has a quantity of 6 medallions"*). The question
   sentence is matched against **[ask rules](glossary.md#premise-rule-and-ask-rule)**, which turn the English question
   into a structured lookup request.
4. **Answering — or safely declining.** RuleKit calculates the answer strictly
   from the facts recorded in step 3. If a sentence is ungrammatical, ambiguous,
   or missing information, RuleKit **declines** rather than guessing.

### Grammar-to-RuleKit glossary

You will see several RuleKit terms in the Designer and in YAML files. This
table translates the core ones into everyday English grammar — for full
plain-English definitions of linguistic, logical, and engine terminology
(such as *[homograph](glossary.md#homograph)*, *[copula](glossary.md#copula)*, *[deixis](glossary.md#deixis)*, or *[partitive](glossary.md#partitive)*), see the
[Terminology glossary](glossary.md):

| RuleKit term | Plain-English grammar meaning | Where you write or see it |
| --- | --- | --- |
| **Pack** | A folder of related YAML files (for example, general English words or arithmetic patterns) loaded together by a project. | **Pack documents** sidebar in the YAML Editor |
| **Lexicon** | The dictionary: declares each word's part of speech, plural form, and verb conjugations. | `rulekit/lexicon@1` files |
| **Lemma** | The base dictionary headword shared by all inflections of a word (e.g., *stash* is the lemma of *stashes* and *stashed*; *medallion* is the lemma of *medallions*). | `verb: {lemma: ...}` in lexicon; normalized output of slots |
| **Sense & sub-sense** | A word's part of speech (`noun`, `verb`, `adjective`, …). If one word has two distinct meanings under the same part of speech, `sub_senses` separates them so categories can target one meaning without the other. | `senses:` and `sub_senses:` in lexicon files |
| **Category** | A named family of words that behave alike grammatically or semantically (e.g., `person`, `living_agent`, `do_support_auxiliary`), arranged in a parent–child tree. | `rulekit/categories@1` files |
| **Selectional roles** | The grammatical "who can do this verb, and to what?" contract on a verb category — for example, `actor` (the subject) must be a `person` and `theme` (the direct object) must be a collectible. | `selectional_roles:` in category files |
| **Condensation** | Grouping adjacent words into one grammatical phrase before rules run (e.g., `6 medallions` → one counted noun unit; `has stashed` → one verb unit). | Shown as grouped token chips in **Span Chart** |
| **Obligation** | A grammatical requirement a word brings with it — for example, a transitive verb expects a `subject` and an `object`, and a preposition expects an `object`. Rules mark these satisfied. | `satisfies:` in rules; arcs beneath tokens in **Span Chart** |
| **Premise rule** | A declarative sentence pattern (`match: sentence:`) that extracts one or more facts from a statement. | `rules:` inside `rulekit/rules@1` files |
| **Ask rule** | A question pattern (`match: question:`) that recognizes what the user is asking and routes it to an answer calculator. | `asks:` inside `rulekit/rules@1` files |
| **Fact** | A single structured piece of evidence emitted by a premise rule (for example, a `quantity` with an `entity`, a `measure`, and a `value`). | Blue `EMITS` bars in **Span Chart** and **Proof & Summary** |
| **Consumer** | A built-in calculator that takes an ask rule's structured query and computes the final answer from the stored facts (e.g., `single-entity` looks up one holder's count of one item). | `resolves: {consumer: ...}` in ask rules |
| **Shadowing** | When two rules both match the same sentence, the more specific rule wins and the broader rule is *shadowed* (set aside so the sentence is not double-counted). | Amber bars in **Span Chart** |
| **Safe decline** | RuleKit refusing to answer when evidence is missing, contradictory, or unparsed. A decline is safe and intentional; a wrong number is a bug. | Verdict banner in **Analyze** |

## 2. Finding your way around the Designer

The top bar of the Designer switches between five workspaces. You will spend
most of your time moving between **Analyze**, **Explore**, **Author**, and
**Generate** while keeping the **YAML Editor** drawer open on the left.

| Workspace | What you use it for |
| --- | --- |
| **Analyze** | Type or paste any English sentences and click **Read** to watch RuleKit parse them. Inspect the **[Span](glossary.md#token-span-and-slot) Chart** (words, [obligations](glossary.md#obligation), winning rules, emitted facts), **Proof & Summary** (step-by-step derivation and **[Provenance DAG](glossary.md#provenance)**), **Near-Miss** (why a rule almost matched), and **What-If Probe** (swap one word at a time to test boundaries). On a declined verdict, click **Diagnose & Fix in Author →** to jump directly to guided triage. |
| **Explore** | Browse the grammar you already have before writing anything new. Switch between **Categories** (**List**, **Matrix**, **Graph**), **Word uses** (**List**, **Sense Prism**, **Graph**, plus **Open Word Card →**), and **Rules** (**List**, **Blueprint**, **Graph**). |
| **Author** | Guided pack authoring without hunting through thousands of categories: **Add Word (“Behaves Like…”)** suggests categories from analogues and example sentences, **Passage Triage** pinpoints which of the four pipeline stages blocked a declining passage, **Dry-Run Ripple** shadow-compiles drafts and runs a scoped canary before saving, and **Word Card & Overlays** shows a word's full cross-file footprint alongside the curated entry-point palette and project-local overlay pack scaffold. |
| **Generate** | Ask RuleKit to invent brand-new random English sentences from any [premise rule](glossary.md#premise-rule-and-ask-rule) (**Premise [Specimens](glossary.md#specimen)**) or full question scenarios (**Ask Scenarios**). This is the fastest way to spot whether a rule is too loose or produces unnatural English. |
| **Reviews & Impact** | Inspect saved human review notes and compare regression results before and after your edits. |

### Inspecting category relationships

In **Explore → Categories → Matrix**, choose a table and, for verbs, a role.
Search for either endpoint. **Pin row** and **Pin target** bring a particular
pair to the first cell even when it would fall beyond the visible rows or
columns. The selectors distinguish matching categories from comparisons
outside the filter. Choose **Automatic** to release a pin. Changing the
search, table or role resets both pins.

For example, select **[theme](glossary.md#semantic-role)** and compare `cultivation_quantity_verb` with
`plantable_quantity_object` and then `output_quantity_product`. The first
target is declared. The second sits outside the narrowed verb frame.
Select the cell to inspect the effective definition and the broader parent
it replaced. **Shared members** means some words can satisfy both categories.
Only an explicit [disjointness](glossary.md#disjoint) declaration or its inheritance establishes
that the categories exclude each other. An asterisk marks a frame that
requires explicit selection by the rule.

The same inspection is available through `explore_matrix`. Pass category
names from `row_options` and `col_options` as `pin_row` and `pin_col`.
`total_rows` and `total_cols` include pinned comparisons before display
limits. `outside_rows` and `outside_cols` identify choices outside the
filter. Searching from the target preserves the original direction of
the relationship.

### Using the Pack YAML Editor

Click **YAML Editor** in the top-right bar — or press **`⌘B`** (`Ctrl+B` on
Windows/Linux) — to slide open the editor drawer:

- **Find a file fast:** type a keyword in **Filter pack documents** (for
  example, `lexicon`, `core`, or `animals`), or press **`⌘K`** (`Ctrl+K`) to
  open **Quick Jump** and leap directly to any file, word, category, or rule.
- **Live syntax check:** a moment after you pause typing, the editor checks
  your YAML syntax without modifying the file on disk. If there is a missing
  quote or bad indentation, it reports the exact line and column.
- **Contextual Help strip:** right underneath the editor box, a compact strip
  explains whichever YAML field your cursor is currently sitting on. Press
  **`F1`** to expand the full description and allowed values.
- **Jump straight to definitions (`Cmd/Ctrl + Click`):** hold `Cmd` (macOS) or
  `Ctrl` (Windows/Linux) and click any word, category name, or rule ID inside
  the YAML editor to open its definition or inspect it in **Explore**. Use the
  **`←`** / **`→`** buttons (or **`Alt+←`** / **`Alt+→`**) in the editor
  header to step back to where you were editing.
- **Dry-Run Ripple before saving:** click **Dry-Run Ripple** in the editor
  action bar to shadow-compile your unsaved draft in memory and inspect
  structural diffs, conflicts, rule readiness, and scoped canary probes before
  writing anything to disk.
- **Safe Save + validate:** clicking **Save + validate** writes your draft,
  checks every schema rule, recompiles the packs, and runs rule lint. If
  anything fails to validate or compile, RuleKit **automatically rolls back the
  file** to its last good state and displays the exact error message. You
  cannot break the Designer with an experimental edit.

## 3. YAML in three minutes

YAML is simply a clean way to write nested labeled notes. You only need five
mechanics to read and write every file in RuleKit:

1. **Key and value separated by a colon and a space:**
   ```yaml
   parent: noun
   plural: medallions
   ```
   Always include a space after the colon (`parent: noun`, never `parent:noun`).
2. **Indentation shows what belongs inside what:**
   Use **2 spaces** per level. Never press the `Tab` key for indentation — YAML
   forbids tabs.
3. **Lists start with `- ` (or sit inside `[...]`):**
   Both of these mean the exact same two-item list — choose multi-line for
   longer lists or inline brackets for short groups:
   ```yaml
   # Multi-line list
   members:
     - medallion
     - lantern
   ```
   ```yaml
   # Inline list (equivalent)
   members: [medallion, lantern]
   ```
4. **Compact inline blocks `{...}`:**
   A small group of key–value pairs can be written on one line inside curly
   braces. RuleKit uses this constantly for sentence [tokens](glossary.md#token-span-and-slot) so a rule reads
   down the page like a clean vertical sentence diagram:
   ```yaml
   - {slot: act, cat: tutorial_storing_verb, finite_form: true}
   ```
5. **Folded paragraphs (`>`) and comments (`#`):**
   Use `description: >` followed by indented lines to write a multi-line human
   description without worrying about line breaks. Anything after `# ` is a
   comment ignored by RuleKit.

### Four things you must always put in quotes

YAML tries to be helpful by interpreting certain symbols and bare words on its
own. Wrap these four kinds of values in single or double quotes (`'...'` or
`"..."`):

| Value | Wrong (YAML misreads it) | Right (quoted) | Why |
| --- | --- | --- | --- |
| [Slot](glossary.md#token-span-and-slot) placeholders | `entity: {who}` | `entity: '{who}'` | Unquoted `{...}` starts a nested YAML block instead of text. |
| Question marks and colons | `{lit: ?}` | `{lit: '?'}` | A bare `?` is reserved YAML syntax. |
| Boolean-like English words | `[yes, no, on, off]` | `['yes', 'no', 'on', 'off']` | YAML parsers can read bare `yes`/`no`/`on`/`off` as `true`/`false`. |
| Text containing `: ` | `notes: e.g.: a box` | `notes: "e.g.: a box"` | A colon followed by a space looks like a nested key. |

### The `format:` header

Every RuleKit YAML file begins with a `format:` line that tells RuleKit what
kind of document it is. For everyday authoring, you will work mostly with three
document formats:

- `format: rulekit/lexicon@1` — dictionary words and their [inflections](glossary.md#morphology-and-inflection).
- `format: rulekit/categories@1` — word families, hierarchy, and verb/noun compatibility.
- `format: rulekit/rules@1` — [premise rules](glossary.md#premise-rule-and-ask-rule) (`rules:`) and ask rules (`asks:`).

Unknown field names are rejected at validation time rather than silently
ignored — so if you misspell a key (for instance `sence:` instead of `senses:`),
**Save + validate** catches it immediately.

## 4. Walkthrough: from new words to a working rule

Let's build one complete, working slice of English grammar from scratch.
Suppose we want RuleKit to understand sentences where a person puts away a
counted number of collectibles — and answer questions about them:

- **Should match and answer:**
  - *"Sienna stashed 6 medallions. How many medallions did Sienna stash?"* → **6**
  - *"Sienna stashes away 6 medallions. How many medallions does Sienna stash away?"* → **6**
  - *"Rowan stowed 4 lanterns. How many lanterns did Rowan stow?"* → **4**
  - *"The baker stows away 3 lanterns. How many lanterns does the baker stow away?"* → **3**
- **Should safely decline:**
  - *"Sienna stash 6 medallions. How many medallions does Sienna stash?"* (subject–verb agreement error)
  - *"The giraffe stashed 6 medallions. How many medallions did the giraffe stash?"* (*giraffe* is an animal, not a person)
  - *"Sienna stashed 6 apples. How many apples did Sienna stash?"* (*apple* is not in our collectible category)

We will build this in four small, clean steps: **[lexicon](glossary.md#lexicon) → categories → premise
rule → [ask rule](glossary.md#premise-rule-and-ask-rule)**.

### Step 1: Declare your words in a lexicon

First, teach RuleKit our new noun (*medallion*) and verb (*stash*) along with
its [inflected](glossary.md#morphology-and-inflection) forms. (Words like *the*, *away*, *baker*, *lantern*, *stow*,
*how*, *many*, *do*, *does*, and *did* are already in `packs/core-english`.)

```yaml
format: rulekit/lexicon@1
entries:
  # Nouns: declare the singular lemma and its plural form once.
  medallion: {senses: [noun], plural: medallions}

  # Verbs: declare the base form, 3rd-person singular, and past form.
  stash: {senses: [verb], number: plural}
  stashes: {senses: [verb], number: singular, verb: {lemma: stash}}
  stashed: {senses: [verb], verb: {lemma: stash, past_participle: true}}
```

Notice how each grammatical detail maps directly onto English morphology:

- **Nouns (`plural:`):** You only list the singular word (`medallion`) and name
  its plural (`medallions`). RuleKit does not guess English spelling rules
  (irregular plurals like `mouse` → `mice` work the exact same way). Once
  declared here, putting `medallion` in a category automatically includes
  `medallions` too.
- **Base verb form (`number: plural`):** In English present tense, the plain
  base form agrees with plural subjects (*"they stash"*, *"the bakers stow"*),
  while singular subjects add `-s`/`-es` (*"Sienna stashes"*, *"the baker
  stows"*). Giving the base form `number: plural` and the `-s` form
  `number: singular` is how RuleKit enforces subject–verb agreement. The base
  form also works automatically after [auxiliaries](glossary.md#auxiliary) (*"did Sienna stash"*).
- **Inflected verb forms (`verb: {lemma: ...}`):** Links `stashes` and `stashed`
  back to their dictionary [headword](glossary.md#lemma) `stash`. Notice that `stashed` leaves
  `number` unset because English past tense agrees with *both* singular and
  plural subjects (*"Sienna stashed"* and *"they stashed"*). Setting
  `past_participle: true` also lets RuleKit recognize *"has stashed"*.

> **Tip — words with two meanings (`sub_senses`):** What if a single noun has
> two distinct meanings (for instance, a countable object vs. an [uncountable](glossary.md#mass-noun)
> substance, or two unrelated [homonyms](glossary.md#homonym))? You can split it under `sub_senses:`
> on the [lexicon](glossary.md#lexicon) entry (giving each [sub-sense](glossary.md#sub-sense) a short tag and `base_sense: noun`
> plus `countability: count` or `mass`), then place `word#tag` into separate
> categories. See [Lexicon](yaml-reference.md#lexicon) for examples.

### Step 2: Group words into categories

Never hard-code content words like *medallion* or *stash* directly inside a
sentence rule. Instead, group words that play the same grammatical role into
**categories**. If you add *keepsake* or *trinket* later, you only add it to
the [lexicon](glossary.md#lexicon) and to `members:` — every rule using the category picks it up
automatically.

```yaml
format: rulekit/categories@1
categories:
  tutorial_collectible:
    parent: noun
    notes: Small countable keepsakes used in the Getting Started walkthrough.

  tutorial_storing_verb:
    parent: verb
    selectional_roles:
      actor: person
      theme: tutorial_collectible
    notes: Transitive verbs meaning a person puts away countable collectibles.

members:
  tutorial_collectible: [medallion, lantern]
  tutorial_storing_verb: [stash, stow]
```

Here is what each piece declares:

- **`parent:` ("is a kind of"):** Every noun category descends from `noun` (or a
  more specific noun category like `person` or `container`), and every verb
  category descends from `verb`. Because of inheritance, anything in a child
  category automatically belongs to its parent and grandparents.
- **`selectional_roles:` ("who can do this verb, and to what?"):** On a verb
  category, `selectional_roles` states which noun category fits each semantic
  role. Here, `actor: person` (an existing category in `core-english`) says the
  subject must be a person, and `theme: tutorial_collectible` says the direct
  object must be a collectible.
- **`members:`:** Lists the dictionary [lemmas](glossary.md#lemma) belonging to each category. Because
  `medallion` declared `plural: medallions` and `stash` is the lemma of
  `stashes` and `stashed`, RuleKit automatically knows all of their ordinary
  forms belong to the category too.

Two other category declarations you will encounter frequently as you explore
existing packs:

- **Combining noun families (`includes:`):** When a role accepts more than one
  branch of the noun tree — for example, either a `person` or an `organization`
  — write `includes: [person, organization]` on a noun category instead of
  copying words into two places.
- **Mutually exclusive noun families (`disjoint_with:`):** Declaring
  `disjoint_with: [building]` on a category tells RuleKit that a member of one
  family can never belong to the other, and the compiler will flag an error if
  any word accidentally lands in both.

### Step 3: Write a premise rule

Now we describe the English sentence structure — *Subject + Verb (+ optional
"away") + Counted Object + Period* — and tell RuleKit what fact to record when
it matches:

```yaml
format: rulekit/rules@1
rules:
  - id: tutorial/stash-quantity
    phase: read
    description: >
      A person puts away a counted number of collectibles
      ("Sienna stashed 6 medallions" or "Rowan stows away 4 lanterns").
    match:
      sentence:
        - {slot: who, type: entity, common_noun_cat: person, referential: true, bare: true, at_start: true}
        - {slot: act, cat: tutorial_storing_verb, finite_form: true}
        - opt: [{lit: away}]
        - {slot: item, cat: tutorial_collectible, counted: true, bare: true}
        - {lit: ., consume_skipped: true}
    where:
      - number_compatible: [who, act]
      - verb_roles_compatible:
          verb: act
          roles:
            actor: [who]
            theme: [item]
          allow_proper_name: [who]
    consumes: [who, act, item]
    satisfies:
      act: [subject, object]
    emits:
      - fact: quantity
        entity: '{who}'
        measure: '{item}'
        value: item
```

Read the rule from top to bottom like a sentence diagram:

1. **Identity and documentation (`id`, `phase`, `description`):**
   Every rule needs a unique `id` (conventionally `topic/short-name`),
   `phase: read` for ordinary [declarative](glossary.md#declarative-and-interrogative) sentences, and a plain-English
   `description` explaining the construction.
2. **The sentence pattern (`match: sentence:`):**
   Each line is one **[token](glossary.md#token-span-and-slot)** in left-to-right order:
   - **`who` (the subject):** `type: entity` accepts either a [proper name](glossary.md#common-noun-and-proper-name)
     (*Sienna*, *Rowan*) or a common noun phrase (*the baker*).
     `common_noun_cat: person` limits the common-noun path to people;
     `referential: true` requires a definite/identified reference (so *"the
     baker"* matches, while bare *"baker stashed 6 medallions"* does not);
     `bare: true` ensures no extra trailing prepositional phrase is bundled
     inside the subject; `at_start: true` anchors it to the start of the
     sentence.
   - **`act` (the main verb):** `cat: tutorial_storing_verb` matches `stash`,
     `stashes`, `stashed`, `stow`, `stows`, or `stowed`; `finite_form: true`
     requires a conjugated main verb (excluding non-finite forms like
     *"stashing"*).
   - **`opt: [{lit: away}]` (optional verb [particle](glossary.md#particle)):** Makes the particle
     *away* optional so one rule cleanly covers both *"Sienna stashed 6
     medallions"* and *"Sienna stashes away 6 medallions"*.
   - **`item` (the direct object):** `cat: tutorial_collectible` matches our
     collectible nouns; `counted: true` requires an attached count (*6
     medallions*, *4 lanterns*); `bare: true` keeps unexpected trailing
     [modifiers](glossary.md#modifier) out of the slot.
   - **`{lit: ., consume_skipped: true}`:** Matches the closing period.
3. **Cross-slot grammar checks (`where:`):**
   - `number_compatible: [who, act]` checks English subject–verb agreement
     (*"Sienna stashes"* passes; *"Sienna stash"* fails).
   - `verb_roles_compatible` enforces the `selectional_roles` we attached to
     `tutorial_storing_verb` in Step 2. Notice **`allow_proper_name: [who]`**:
     because proper names like *Sienna* and *Rowan* are not listed inside the
     `person` common-noun category, this tells the role checker to allow proper
     names in the `who` slot while still checking common nouns like *the
     baker* or *the giraffe* against `person`.
4. **Accounting for the sentence (`consumes:` and `satisfies:`):**
   - `consumes: [who, act, item]` marks those matched slots as accounted for.
   - `satisfies: {act: [subject, object]}` tells RuleKit's [obligation](glossary.md#obligation) checker
     that this rule supplied both the grammatical `subject` and direct `object`
     expected by the verb in `act`.
5. **Recording the fact (`emits:`):**
   Emits a `quantity` fact. The quoted templates `'{who}'` and `'{item}'` pull
   the normalized subject (`sienna` or `baker`) and singular noun [lemma](glossary.md#lemma)
   (`medallion` or `lantern`), while `value: item` pulls the numeric count (`6`).

#### Common slot flags at a glance

| Flag or field | Plain-English meaning |
| --- | --- |
| `lit: word` / `lit: [a, b]` | Match an exact grammatical word (article, preposition, punctuation, [particle](glossary.md#particle)). |
| `type: name` | Match a [proper name](glossary.md#common-noun-and-proper-name) (e.g., *Sienna*). |
| `type: entity` | Match a proper name, a resolved pronoun, or a common noun phrase (filter the common noun with `common_noun_cat:`). |
| `cat: <category>` | Match any word belonging to that category (or one of its child categories). |
| `counted: true` / `uncounted: true` | Require a number attached to the noun (*6 medallions*) or forbid one (*medallions*). |
| `number: singular` / `plural` | Require singular or plural grammatical number. |
| `referential: true` | Require an identified noun phrase (*the baker*, *Sienna*) rather than a bare singular (*baker*). |
| `bare: true` | Forbid extra unparsed [modifiers](glossary.md#modifier) or prepositional phrases from riding along inside the [slot](glossary.md#token-span-and-slot). |
| `finite_form: true` / `bare_form: true` | Require a conjugated verb (*stashes*, *stashed*) vs. an uninflected base verb (*stash* after *did/does/to*). |
| `at_start: true` | Anchor the token to the very first word of the sentence or question. |

### Step 4: Write an ask rule

A [premise rule](glossary.md#premise-rule-and-ask-rule) records facts, but RuleKit still needs an **ask rule** to
recognize the question and route it to an answer calculator (`consumer`):

```yaml
format: rulekit/rules@1
asks:
  - id: tutorial/ask-stashed-count
    match:
      question:
        - {lit: how, at_start: true}
        - {lit: many}
        - {slot: item, cat: tutorial_collectible, number: plural, uncounted: true, bare: true}
        - {slot: aux, cat: do_support_auxiliary}
        - {slot: who, type: entity, common_noun_cat: person, referential: true, bare: true}
        - {slot: act, cat: tutorial_storing_verb, bare_form: true}
        - opt: [{lit: away}]
        - {lit: '?', consume_skipped: true}
    where:
      - number_compatible: [who, aux]
    satisfies:
      act: [subject, object]
    resolves:
      consumer: single-entity
      entity: '{who}'
      measure: '{item}'
```

Notice the three differences from a premise rule:

- It lives under `asks:` and matches `question:` ending with `{lit: '?', consume_skipped: true}` (remember to quote `'?'`!).
- English *How many …* questions use **do-support** (*do*, *does*, *did*) plus
  the uninflected base form of the verb (*stash*, *stow*). We reuse
  `core-english`'s built-in `do_support_auxiliary` category for `aux`, put
  `bare_form: true` on `act`, and check `number_compatible: [who, aux]` so
  *"does Sienna"* passes while *"do Sienna"* is rejected.
- Instead of `emits:`, it ends with `resolves:`. Setting
  `consumer: single-entity` asks RuleKit to look up the single quantity held by
  `entity: '{who}'` of `measure: '{item}'`.

With those four short blocks compiled together, here is what RuleKit does:

| Passage | Result | Why |
| --- | --- | --- |
| *"Sienna stashed 6 medallions. How many medallions did Sienna stash?"* | **6** | Both rules match; `single-entity` resolves `sienna` / `medallion`. |
| *"Sienna stashes away 6 medallions. How many medallions does Sienna stash away?"* | **6** | The optional `away` [particle](glossary.md#particle) matches in both the premise and the question. |
| *"Rowan stowed 4 lanterns. How many lanterns did Rowan stow?"* | **4** | Second verb and second noun in the categories work with no extra rule. |
| *"The baker stows away 3 lanterns. How many lanterns does the baker stow away?"* | **3** | [Definite](glossary.md#determiner) [common noun](glossary.md#common-noun-and-proper-name) *the baker* belongs to `person`. |
| *"Sienna stash 6 medallions. How many medallions does Sienna stash?"* | **Declines** | `number_compatible: [who, act]` rejects singular *Sienna* + plural *stash*. |
| *"The giraffe stashed 6 medallions. How many medallions did the giraffe stash?"* | **Declines** | *giraffe* is not in `person`. |
| *"Sienna stashed 6 apples. How many apples did Sienna stash?"* | **Declines** | *apple* is not in `tutorial_collectible`. |

## 5. The Designer authoring loop: test, debug, verify

Whenever you add a word, tweak a category, or write a new rule in the Designer,
follow this five-step loop:

1. **Save + validate.** Click **Save + validate** in the YAML Editor. Fix any
   schema, compilation, or lint diagnostics it reports (remember: invalid edits
   roll back automatically).
2. **Read positive and boundary examples in Analyze.**
   - Open **Reading Trace → [Span](glossary.md#token-span-and-slot) Chart** to confirm your words got the parts of
     speech you expected, every grammatical [obligation](glossary.md#obligation) arc is green (`✓`), your
     rule won (green bar), and the emitted fact (blue bar) has the exact
     `entity`, `measure`, and `value` you intended.
   - Switch to **Proof & Summary → [Provenance DAG](glossary.md#provenance)** to see the visual chain
     from each sentence to its facts and final answer.
3. **Diagnose unexpected declines with Near-Miss and Rule Blueprint.**
   - If your test sentence declined instead of matching, switch to the
     **Near-Miss** tab. RuleKit ranks the rules that came closest and highlights
     the exact slot or `where` condition that failed.
   - Click **Open in Explore (✗) →** on a near-miss card (or **Open in Explore
     →** on a winning bar) to jump straight to that rule's visual **Rule
     Blueprint**, with your actual sentence mapped token-by-token underneath
     each slot. Click the **`← Back`** button at the top of Explore whenever
     you want to return to your analysis.
4. **Probe boundaries and [blast radius](glossary.md#blast-radius).**
   - Open **What-If Probe** in **Analyze** to swap a single word in your
     sentence (for example, changing *baker* to *table* or *medallions* to
     *apples*) and confirm the reading flips to a decline right where it should.
   - Whenever you add or reclassify a word in the [lexicon](glossary.md#lexicon), open **Explore →
     Word uses** (**Sense Prism** or **Graph**) and **Explore → Categories**
     (**Matrix** or **Graph**) to see every rule and compatibility relationship
     that word now participates in.
5. **Verify clean generation in Generate.**
   - Switch to **Generate → Premise [Specimens](glossary.md#specimen)**, pick your rule, and generate
     half a dozen random sentences. Read them with an English editor's eye.
   - This step catches subtle over-broadness instantly: for example, if Step 2
     had used `living_agent` instead of `person`, the generator would quickly
     show you *"The giraffe hoarded 35 lanterns."* — alerting you to tighten
     the actor category before shipping.
   - Finally, test your [ask rule](glossary.md#premise-rule-and-ask-rule) under **Generate → Ask Scenarios** (try both
     *Smallest answerable* and *Deliberately missing evidence* modes) to verify
     that it answers when evidence is present and declines when evidence is
     absent.
   - In **Reviews → Validated coverage**, choose **Premises** or **Asks** and
     enter your rule ID. Expand its row to see which examples passed, what
     context they used and which issues were archived. A validated standalone
     ask still needs a separate review for an answerable scenario.

## 6. Golden rules and common pitfalls

Keep these habits in mind as your rules grow beyond your first example:

| Do this | Avoid this | Why it matters |
| --- | --- | --- |
| Use `lit:` only for grammatical skeleton words (articles, prepositions, [auxiliaries](glossary.md#auxiliary), verb [particles](glossary.md#particle), punctuation). | Hard-coding content nouns or verbs like `{lit: medallions}` or `{lit: stashed}` inside a rule. | Rules should capture reusable English syntax; vocabulary belongs in categories. |
| Reuse existing categories (`person`, `do_support_auxiliary`, `ownable_quantity_object`, …) and compose with `parent:` or `includes:`. | Copying lists of words into brand-new duplicate categories. | Duplicate lists drift over time and break shared compatibility checks. |
| Express what *does* fit using categories and `selectional_roles`. | Piling up `slot_not_category` exclusions to block individual awkward words. | Negative exclusions are brittle and should be used sparingly in generic form only. |
| Test every new rule with at least two different contexts plus cases that *should* decline. | Testing only the one sentence you had in mind when writing the rule. | Precision comes before coverage: a clean decline beats a [confident wrong](glossary.md#safe-decline) answer. |
| Check **Explore → Word uses** and **Generate** after editing the [lexicon](glossary.md#lexicon) or a category. | Assuming a lexicon addition only affects the rule you are currently writing. | Adding a word to a shared category immediately exposes it to every rule using that category or its ancestors. |
| Always quote `'{slot}'` templates, `'?'`, and YAML boolean words (`'yes'`, `'no'`, `'on'`, `'off'`). | Writing unquoted `{who}` or `?` and wondering why syntax validation fails. | YAML treats bare braces, question marks, and boolean words as syntax rather than text. |

### Where to go next

- [Terminology glossary](glossary.md) — plain-English definitions for
  linguistic, logical, and RuleKit engine terms referenced throughout the docs.
- [Selectional frames guide](selectional-frames.md) — step-by-step walkthrough
  of `selectional_roles`, inheritance, `explicit_frame_only` (`*`),
  `frame_categories`, `require_declared_frame`, and reading the [Selectional
  Roles](glossary.md#selectional-roles-and-frames) matrix.
- [YAML reference](yaml-reference.md) — complete catalog of every document
  format, match-token flag, cross-slot [predicate](glossary.md#predicate), fact type, template, and
  [consumer](glossary.md#consumer) (use **Live schemas** in the header above to see the exact fields
  enforced by the running engine).
- [Designer and review workbench](authoring-workbench.md) — full guide to
  Explorer graphs, generation contracts, human reviews, and regression checks.
- [Architecture](architecture.md) — how RuleKit's reading, [synthesis](glossary.md#synthesizer), and
  answering pipeline works under the hood.
- [Testing methodology](methodology.md) — clean-generation verification,
  literal reviews, and precision discipline.
