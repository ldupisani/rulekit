// Exercise the Guided Pack Authoring workspace (author.js) with mocked fetch and no browser.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

function makeNode(tag = "div", id = "") {
  const classes = new Set();
  const attrs = new Map();
  const listeners = new Map();
  const node = {
    tagName: tag.toUpperCase(),
    id,
    value: "",
    checked: false,
    disabled: false,
    textContent: "",
    placeholder: "",
    style: {},
    children: [],
    className: "",
    classList: {
      add(...cs) { cs.forEach((c) => classes.add(c)); },
      remove(...cs) { cs.forEach((c) => classes.delete(c)); },
      toggle(c, force) {
        const on = force === undefined ? !classes.has(c) : Boolean(force);
        if (on) classes.add(c);
        else classes.delete(c);
      },
      contains(c) { return classes.has(c); },
    },
    setAttribute(k, v) { attrs.set(k, String(v)); },
    getAttribute(k) { return attrs.get(k); },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
    dispatch(type, ev = {}) {
      for (const fn of listeners.get(type) || []) fn(ev);
    },
    focus() {},
    append(...items) {
      for (const it of items) {
        if (typeof it === "string") this.children.push({ textContent: it, children: [] });
        else if (it) this.children.push(it);
      }
    },
    replaceChildren(...items) {
      this.children = [];
      this.append(...items);
    },
    get firstChild() { return this.children[0] || null; },
  };
  return node;
}

function collectText(node) {
  if (!node) return "";
  return [node.textContent || "", ...(node.children || []).map(collectText)].join(" ");
}

const ids = [
  "author", "author-status",
  "author-tab-word", "author-tab-triage", "author-tab-draft", "author-tab-ripple", "author-tab-card",
  "author-panel-word", "author-panel-triage", "author-panel-draft", "author-panel-ripple", "author-panel-card",
  "author-word-form", "author-word-input", "author-analogues-input", "author-plural-input",
  "author-sentence-input", "author-include-internal", "author-word-suggest-btn",
  "author-word-preview-btn", "author-word-apply-btn", "author-word-collision",
  "author-word-suggestions", "author-word-snippets",
  "author-triage-form", "author-triage-text", "author-triage-expected", "author-triage-decline",
  "author-triage-from-analyze-btn", "author-triage-results",
  "author-draft-form", "author-draft-pack", "author-draft-mode", "author-draft-sim",
  "author-draft-sim-val", "author-draft-local", "author-draft-file", "author-draft-filename",
  "author-draft-from-editor-btn", "author-draft-yaml", "author-draft-run-btn", "author-draft-results",
  "author-ripple-from-editor-btn", "author-ripple-canary-limit", "author-ripple-apply-btn",
  "author-ripple-source", "author-ripple-results",
  "author-card-form", "author-card-word-input", "author-card-body",
  "author-palette-counts", "author-palette-tier", "author-palette-sense",
  "author-palette-query", "author-palette-list",
  "author-overlay-form", "author-overlay-name", "author-overlay-requires",
  "author-overlay-desc", "author-overlay-preview",
];
const byId = Object.fromEntries(ids.map((id) => [id, makeNode("div", id)]));
byId["author-ripple-canary-limit"].value = "40";
byId["author-palette-tier"].value = "entry";
byId["author-draft-mode"].value = "auto";
byId["author-draft-sim"].value = "65";
byId["author-draft-local"].checked = true;
const senseBoxes = ["noun", "verb", "adjective", "adverb"].map((v) => {
  const n = makeNode("input");
  n.value = v;
  return n;
});
const tablist = makeNode("div");
const calls = [];
let mutatedEvent = null;

const responses = {
  "POST /api/author/word-suggest": {
    word: "feijoa",
    senses: ["noun"],
    inflections: { plural: "feijoas" },
    collision: { exists_in_lexicon: false, quarantined: false, warnings: [] },
    target_lexicon_file: "/repo/packs/core-english/lexicon/core.yaml",
    suggestions: [
      { category: "fruit", tier: "entry", recommended: true, rules_unlocked: 18, reason: "Shared core (2/2 analogues)", ancestors: ["edible", "noun"], disjoint_with: [] },
    ],
  },
  "POST /api/author/word-preview": {
    word: "feijoa",
    snippets: [{ file: "/repo/packs/core-english/categories/food.yaml", role: "categories", snippet: "members:\n  fruit: [..., feijoa]" }],
    overrides: { "/repo/packs/core-english/categories/food.yaml": "format: rulekit/categories@1\n" },
    ripple: {
      ok: true,
      ready_to_save: true,
      blocking_issues: 0,
      compile_ms: 42.5,
      diff: { added_words: ["feijoa"], category_changes: [{ category: "fruit", added_members: ["feijoa"], ancestors: ["noun"] }] },
      blast_radius: { affected_rule_count: 18, affected_ask_count: 4 },
      conflicts: [],
      new_lint: [],
      readiness: [],
      similar_rules: [
        {
          rule_id: "mini/draft-holding",
          kind: "premise",
          semantic: "quantity",
          neighbors: [
            {
              id: "mini/holding",
              bucket: "merge_template",
              similarity: 0.94,
              semantic: "quantity",
              abstraction_hint: "Consider adding a variant to mini/holding.",
              source: { path: "/repo/packs/mini/rules.yaml", line: 3 },
            },
          ],
        },
      ],
      specimens: [{ rule_id: "mini/holding", text: "Maya has 4 feijoas.", seed: 17, locked_word: "feijoa", matched: true }],
      canary: { probes_checked: 5, probes_passed: 5, regressions: [], review_changes: [] },
    },
  },
  "POST /api/author/apply-patch": {
    ok: true,
    fingerprint: "abcdef1234567890",
    written: ["/repo/packs/core-english/categories/food.yaml"],
    lint: [],
  },
  "POST /api/author/triage-passage": {
    text: "Maya has 4 feijoas. How many feijoas does Maya have?",
    committed: false,
    diagnosis_stage: "lexicon",
    headline: "Lexicon gap: feijoas",
    recommendation: "Add the missing word(s) via Add Word.",
    stages: [
      { stage: "lexicon", label: "1. Lexicon", status: "fail", summary: "1 unknown" },
      { stage: "category", label: "2. Categories & Frames", status: "warn", summary: "Blocked" },
      { stage: "premise_rule", label: "3. Premise Rules", status: "fail", summary: "1 unmatched" },
      { stage: "ask_or_consumer", label: "4. Ask & Consumer", status: "warn", summary: "No ask" },
    ],
    unknown_tokens: [{ word: "feijoas", sentence: "Maya has 4 feijoas." }],
    scaffold: "entries:\n  feijoas: {senses: [noun]}",
  },
  "GET /api/author/palette": {
    total_categories: 10,
    entry_count: 4,
    internal_count: 6,
    items: [{ category: "fruit", root_sense: "noun", rule_count: 18, deep_member_count: 25, sample_members: ["apple", "pear"] }],
  },
  "GET /api/author/word-card": {
    word: "apple",
    exists: true,
    senses: ["noun"],
    lexicon_file: "/repo/packs/core-english/lexicon/core.yaml",
    lexicon_line: 12,
    morphology: { plural: "apples" },
    quarantine: { quarantined: false, reason: null },
    direct_categories: ["fruit"],
    inherited_categories: ["edible"],
    categories_by_file: [{ file: "/repo/packs/core-english/categories/food.yaml", categories: [{ category: "fruit" }] }],
    selectional_frames: [],
    rule_exposure: { focused_count: 12, broad_count: 20, condition_count: 3 },
  },
  "POST /api/author/overlay-scaffold": {
    name: "warehouse-ops",
    cli_command: "uv run rulekit pack init warehouse-ops",
    project_yaml_snippet: "packs:\n  - core-english\n  - warehouse-ops\n",
    files: { "pack.yaml": "format: rulekit/pack@1\nname: warehouse-ops\n" },
  },
  "GET /api/author/packs": {
    packs: [
      { name: "core-english", requires: [], rule_files: [] },
      { name: "arithmetic", requires: ["core-english"], rule_files: [{ path: "/repo/packs/arithmetic/rules/core.yaml", rel: "rules/core.yaml" }] },
      { name: "logic", requires: ["core-english"], rule_files: [{ path: "/repo/packs/logic/rules/logic.yaml", rel: "rules/logic.yaml" }] },
    ],
  },
  "POST /api/author/check-draft": {
    ok: true,
    elapsed_ms: 28.4,
    target_pack: "arithmetic",
    detected_format: "rulekit/rules@1",
    wrapped_fragment: true,
    min_similarity: 0.65,
    include_local_templates: true,
    summary: { total_items: 1, exact_template_matches: 1, close_matches: 0, novel: 0, errors: 0, warnings: 0 },
    preflight: [{ ok: true, label: "Auto-wrapped fragment as rulekit/rules@1" }],
    items: [
      {
        id: "arithmetic/draft-rule-1",
        kind: "premise",
        semantic: "relation",
        verdict: "exact_template_match",
        verdict_label: "Exact Shared Template Match",
        issues: [],
        exact_template_match: {
          template_ref: "poss_std/possessive-standard-relation",
          usage_count: 4,
          using_files: ["arithmetic/rules/core.yaml", "arithmetic/rules/as-much.yaml"],
          snippet: "template_imports:\n  poss_std: templates/possessive-standards.yaml\n",
          source: { path: "/repo/packs/arithmetic/templates/possessive-standards.yaml", line: 6 },
        },
        similar_templates: [],
        similar_rules: [
          {
            id: "arithmetic/times-as-many-possessive-standard",
            bucket: "merge_template",
            similarity: 0.94,
            file: "packs/arithmetic/rules/core.yaml",
            line: 14250,
            template_name: "possessive-standard-relation",
            runtime_contract_differences: [],
            generation_differences: [],
            abstraction_hint: "Differs in 1 slot.",
            cells: [{ kind: "exact", a: { label: "who:name" }, b: { label: "who:name" } }],
          },
        ],
        closest_rule_similarity: 0.94,
      },
    ],
  },
};

const env = {
  window: {
    RulekitAuthorHost: {
      switchToAuthor() {},
      openExplore() {},
      openSource() {},
      openAnalyzeText() {},
      getEditorDraft() { return null; },
      onProjectMutated(res) { mutatedEvent = res; },
    },
  },
  document: {
    getElementById: (id) => byId[id] || null,
    createElement: (tag) => makeNode(tag),
    querySelector: (sel) => (sel === ".author-subtabs" ? tablist : null),
    querySelectorAll: (sel) => {
      if (sel === 'input[name="author-sense"]:checked') return senseBoxes.filter((b) => b.checked);
      if (sel === 'input[name="author-sense"]') return senseBoxes;
      return [];
    },
  },
  URLSearchParams,
  navigator: { clipboard: { async writeText() {} } },
  setTimeout(fn) { return fn; },
  clearTimeout() {},
  fetch: async (url, opts = {}) => {
    const method = opts.method || "GET";
    const key = `${method} ${url.split("?")[0]}`;
    calls.push({ key, body: opts.body ? JSON.parse(opts.body) : null });
    assert.ok(key in responses, `unexpected fetch ${key}`);
    return { ok: true, status: 200, json: async () => responses[key] };
  },
};

vm.runInNewContext(fs.readFileSync("src/rulekit/server/static/author.js", "utf8"), env);
const author = env.window.RulekitAuthor;

async function test() {
  // 1. Add Word suggest -> preview -> switches to Ripple -> apply patch
  byId["author-word-input"].value = "feijoa";
  byId["author-analogues-input"].value = "apple, orange";
  await byId["author-word-form"].onsubmit({ preventDefault() {} });
  assert.equal(calls[0].key, "POST /api/author/word-suggest");
  assert.ok(collectText(byId["author-word-suggestions"]).includes("fruit"));
  assert.equal(byId["author-word-preview-btn"].disabled, false);

  await byId["author-word-preview-btn"].onclick();
  assert.equal(author.state.activeTab, "ripple");
  const rippleText = collectText(byId["author-ripple-results"]);
  assert.ok(rippleText.includes("Ready to Save"));
  assert.ok(rippleText.includes("Closest Existing Rules (Before You Save)"));
  assert.ok(rippleText.includes("mini/holding"));
  assert.ok(rippleText.includes("94%"));
  assert.ok(rippleText.includes("Maya has 4 feijoas."));
  assert.ok(rippleText.includes("5/5"));

  await byId["author-ripple-apply-btn"].onclick();
  assert.equal(mutatedEvent.fingerprint, "abcdef1234567890");
  assert.equal(byId["author-ripple-apply-btn"].disabled, true);

  // 2. Passage Triage
  author.openTriage("Maya has 4 feijoas. How many feijoas does Maya have?");
  await new Promise((r) => setImmediate(r));
  const triageText = collectText(byId["author-triage-results"]);
  assert.ok(triageText.includes("Lexicon gap: feijoas"));
  assert.ok(triageText.includes("1. Lexicon"));
  const control = byId["author-triage-decline"];
  byId["author-triage-expected"].value = "4";
  control.checked = true;
  control.onchange();
  assert.equal(byId["author-triage-expected"].disabled, true);
  responses["POST /api/author/triage-passage"] = {
    committed: true, expected_match: false, diagnosis_stage: "ask_or_consumer",
    headline: "Expected a decline", unmatched_question_units: ["from", "Maya"],
  };
  await byId["author-triage-form"].onsubmit();
  assert.equal(calls.at(-1).body.expect_decline, true);
  assert.equal(calls.at(-1).body.expected_value, null);
  assert.ok(collectText(byId["author-triage-results"]).includes("from Maya"));

  // Expected decline renders decline_reason and emitted_facts while hiding scaffolds/fixes
  responses["POST /api/author/triage-passage"] = {
    text: "Maya has 4 apples. How many pears does Maya have?",
    committed: false,
    expected_match: true,
    diagnosis_stage: "expected_decline",
    headline: "The reader declined as expected.",
    recommendation: "Inspect the decline reason to verify the intended boundary.",
    decline_reason: "no matching quantity for pear",
    unknown_tokens: [{ word: "feijoas", sentence: "Maya has 4 feijoas." }],
    emitted_facts: [{ fact: "quantity", source: "mini/holding", querying_ask_count: 1, declared_asks: ["ask/mini-holding"] }],
    scaffold: "rules:\n  - id: should-not-render\n",
  };
  await byId["author-triage-form"].onsubmit();
  const expDeclineTxt = collectText(byId["author-triage-results"]);
  assert.ok(expDeclineTxt.includes("Decline reason · no matching quantity for pear"));
  assert.ok(expDeclineTxt.includes("quantity ← mini/holding"));
  assert.ok(!expDeclineTxt.includes("Word Wizard"));
  assert.ok(!expDeclineTxt.includes("should-not-render"));

  // 3. Word Card, Authoring Palette & Overlay Preview
  author.openWordCard("apple");
  await new Promise((r) => setImmediate(r));
  assert.ok(collectText(byId["author-card-body"]).includes("plural: apples"));
  assert.ok(collectText(byId["author-palette-list"]).includes("fruit"));

  byId["author-overlay-name"].value = "warehouse-ops";
  await byId["author-overlay-form"].onsubmit({ preventDefault() {} });
  assert.ok(collectText(byId["author-overlay-preview"]).includes("rulekit pack init warehouse-ops"));

  // 3B. Check Draft YAML (rules@1 exact template match + templates@1 absorbed standalone rules)
  await author.openCheckDraft({ yamlText: "phase: read\nrules: []", targetPack: "arithmetic", filename: "draft.yaml", autoRun: true });
  assert.equal(author.state.activeTab, "draft");
  assert.equal(byId["author-draft-pack"].value, "arithmetic");
  const draftTxt = collectText(byId["author-draft-results"]);
  assert.ok(draftTxt.includes("Exact Shared Template Match"));
  assert.ok(draftTxt.includes("poss_std/possessive-standard-relation"));
  assert.ok(draftTxt.includes("arithmetic/times-as-many-possessive-standard"));

  responses["POST /api/author/check-draft"] = {
    ok: true,
    elapsed_ms: 41.2,
    target_pack: "logic",
    detected_format: "rulekit/templates@1",
    wrapped_fragment: false,
    min_similarity: 0.65,
    summary: { total_items: 1, absorbed_standalone_rules: 2, near_miss_rules: 1, exact_duplicate_templates: 0, errors: 0 },
    preflight: [{ ok: true, label: "TemplatesDoc schema & typed defaults valid" }],
    items: [
      {
        id: "impersonal-universal-no-ask",
        kind: "template (ask)",
        semantic: "universal-verdict",
        verdict: "exact_template_match",
        verdict_label: "Absorbs 2 Standalone Ask(s)",
        issues: [],
        absorbed_standalone_rules: [
          { id: "ask/logic-universal-no-has", file: "packs/logic/rules/logic.yaml", line: 3025, override_keys: ["subject_class"] },
          { id: "ask/logic-activity-no-past", file: "packs/logic/rules/activities.yaml", line: 828, override_keys: ["verb"] },
        ],
        migration_yaml: "template_imports:\n  truth: templates/truth-wrapper.yaml\n",
        similar_templates: [],
        near_miss_rules: [],
      },
    ],
  };
  await byId["author-draft-form"].onsubmit({ preventDefault() {} });
  const tmplDraftTxt = collectText(byId["author-draft-results"]);
  assert.ok(tmplDraftTxt.includes("Absorbs 2 Standalone Ask(s)"));
  assert.ok(tmplDraftTxt.includes("ask/logic-universal-no-has"));
  assert.ok(tmplDraftTxt.includes("Copy All Migration Variants"));

  // 4. Keyboard arrow navigation on tablist
  author.setTab("word");
  tablist.dispatch("keydown", { key: "ArrowRight" });
  assert.equal(author.state.activeTab, "triage");
  tablist.dispatch("keydown", { key: "ArrowRight" });
  assert.equal(author.state.activeTab, "draft");
}

test().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
