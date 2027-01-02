// Exercise explore-patterns.js (Neighbor Panel, Visual Alignment Railroad, Behavioral Cross-Fire,
// Draft Template Modal, and all 4 Explore -> Patterns tabs) with mocked fetch and no browser.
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
    type: "",
    value: "",
    checked: false,
    disabled: false,
    textContent: "",
    title: "",
    style: {},
    dataset: {},
    children: [],
    _className: "",
    get className() {
      return [...classes].join(" ");
    },
    set className(val) {
      classes.clear();
      String(val || "").split(/\s+/).filter(Boolean).forEach((c) => classes.add(c));
    },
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
    scrollIntoView() {},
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
  };
  return node;
}

function collectText(node) {
  if (!node) return "";
  return [node.textContent || "", ...(node.children || []).map(collectText)].join(" ");
}

function findAll(node, pred, out = []) {
  if (!node) return out;
  if (pred(node)) out.push(node);
  for (const ch of node.children || []) findAll(ch, pred, out);
  return out;
}

const calls = [];
let exportedModal = null;
let exploredRule = null;
let exploredCat = null;

const mockRoutes = {
  "GET /api/explore/rule/similar": {
    rule_id: "sim/inflow-change",
    kind: "premise",
    semantic: "quantity",
    template_name: null,
    total_neighbors: 2,
    bucket_counts: { merge_template: 1, cross_domain_twin: 1 },
    neighbors: [
      {
        id: "sim/outflow-change",
        kind: "premise",
        bucket: "merge_template",
        similarity: 0.92,
        semantic: "quantity",
        runtime_contract_differences: ["where"],
        generation_differences: ["generation"],
        cross_file: false,
        declared_template_sibling: false,
        file: "packs/simtest/rules/core.yaml",
        line: 55,
        source: { path: "/repo/packs/simtest/rules/core.yaml", line: 55 },
        abstraction_hint: "Antonym verb categories ('inflow_verb' <-> 'outflow_verb') under 'change_verb'.",
      },
      {
        id: "sim/bespoke-fruit-flow",
        kind: "premise",
        bucket: "cross_domain_twin",
        similarity: 0.89,
        semantic: "batch_evidence:bespoke-solo-fruit",
        cross_file: true,
        declared_template_sibling: false,
        file: "packs/simtest/rules/domain_b.yaml",
        line: 3,
        source: { path: "/repo/packs/simtest/rules/domain_b.yaml", line: 3 },
        abstraction_hint: "Shared grammar emitting different fact targets.",
      },
    ],
  },
  "GET /api/explore/rule/align": {
    rule_a: "sim/inflow-change",
    rule_b: "sim/outflow-change",
    kind: "premise",
    bucket: "merge_template",
    similarity: 0.92,
    exact_similarity: 0.67,
    same_semantic: true,
    semantic_a: "quantity",
    semantic_b: "quantity",
    migration_rank: 2,
    evidence_relation: "identical",
    shared_inputs: ["quantity"],
    file_a: "packs/simtest/rules/core.yaml",
    file_b: "packs/simtest/rules/core.yaml",
    cross_file: false,
    declared_template_sibling: false,
    abstraction_hint: "Generalize 'inflow_verb' & 'outflow_verb' to 'change_verb' (antonym pair).",
    cells: [
      { kind: "exact", a: { label: "who", kind: "type", type: "name" }, b: { label: "who", kind: "type", type: "name" } },
      {
        kind: "lca_bridge",
        lca_category: "change_verb",
        lca_hops: 2,
        is_antonym_pair: true,
        a: { label: "v", kind: "cat", cat: "inflow_verb" },
        b: { label: "v", kind: "cat", cat: "outflow_verb" },
      },
      { kind: "lit_to_cat", literal: "gain", category: "inflow_verb", a: { label: "gain", kind: "lit", lit: "gain" }, b: { label: "v", kind: "cat", cat: "inflow_verb" } },
      { kind: "opt_gap", a: null, b: { label: "box", kind: "cat", cat: "vessel", optional: true } },
    ],
  },
  "POST /api/explore/rule/behavioral-overlap": {
    rule_id: "sim/inflow-change",
    kind: "premise",
    samples_requested: 3,
    samples_generated: 3,
    samples_compared: 3,
    status: "changed",
    answer_checks: [{ ask: "ask/sim-hold-fruit-tmpl", text: "How many apples?", before: 4, after: null, status: "changed", changes: ["answer lost"], shared_source: "sim/inflow-duplicate" }],
    co_firing: [{ rule_id: "sim/inflow-duplicate", count: 3, source: { path: "/repo/core.yaml", line: 70 } }],
    one_slot_near_misses: [{ rule_id: "sim/outflow-change", stage: "slot", reason: "verb not in outflow_verb" }],
    specimens: [{ seed: 0, text: "Maya gains 4 apples.", status: "changed", changes: ["provenance.attribution"] }],
  },
  "POST /api/explore/patterns/draft-template": {
    kind: "premise",
    template_name: "inflow-change-template",
    rule_ids: ["sim/inflow-change", "sim/outflow-change"],
    strategy: "single_rule_unification",
    notes: ["Single-rule unification possible: generalize to 'change_verb'."],
    schema_valid: true,
    expansion_matches: true,
    variant_fields: ["match"],
    validation_error: null,
    yaml: "format: rulekit/rules@1\ntemplates:\n  inflow-change-template: {}\n",
  },
  "GET /api/explore/patterns/clusters": {
    kind: "premise",
    total_clusters: 1,
    total_pairs_matched: 3,
    offset: 0,
    limit: 20,
    clusters: [
      {
        cluster_id: "premise-cl-1",
        kind: "premise",
        bucket: "merge_template",
        size: 2,
        avg_similarity: 0.92,
        shared_skeleton: "NAME VERB NOUN(cnt)",
        cross_file: true,
        files: ["packs/simtest/rules/core.yaml", "packs/simtest/rules/domain_b.yaml"],
        top_hint: "Antonym verb categories under change_verb.",
        top_pair: { rule_a: "sim/inflow-change", rule_b: "sim/outflow-change", similarity: 0.92 },
        members: [
          { id: "sim/inflow-change", semantic: "quantity", file: "packs/simtest/rules/core.yaml", line: 45 },
          { id: "sim/outflow-change", semantic: "quantity", file: "packs/simtest/rules/core.yaml", line: 55 },
        ],
      },
    ],
  },
  "GET /api/explore/patterns/motifs": {
    kind: "all",
    motifs: [{ pattern: "'at' 'the' 'rate' 'per'", length: 4, rule_count: 2, file_count: 1, sample_rules: [{ id: "sim/rate-base", kind: "premise", semantic: "batch_evidence:rate-flow" }] }],
    literal_drift: [{ word: "gain", senses: ["verb"], rule_count: 2, existing_categories: ["inflow_verb"], sample_rules: [{ id: "sim/lit-gain-fruit", kind: "premise" }] }],
    decomposition_asks: [{ id: "ask/sim-long-conditional", token_count: 15, has_embedded_condition: true, consumer: "single-entity", skeleton: "'if' NAME VERB ..." }],
  },
  "GET /api/explore/patterns/symmetry": {
    axis: "polarity",
    columns: ["positive", "negative"],
    total_rows: 1,
    rows: [
      {
        row_label: "[premise] NAME <inflow_verb/outflow_verb> NOUN(cnt) 'in' NOUN",
        pair_label: "inflow_verb ↔ outflow_verb",
        covered_count: 1,
        gap_count: 1,
        cells: {
          positive: { status: "covered", count: 1, category: "inflow_verb", rules: [{ id: "sim/one-sided-inflow", semantic: "quantity", file: "core.yaml" }], hint: "Covers 'inflow_verb'." },
          negative: { status: "gap", count: 0, category: "outflow_verb", rules: [], hint: "One-sided construction missing 'outflow_verb'." },
        },
      },
    ],
  },
  "POST /api/explore/patterns/draft-shared-template": {
    kind: "premise",
    template_name: "inflow-change-shared",
    target_pack: "simtest",
    library_path: "simtest/templates/inflow-change-shared.yaml",
    rule_ids: ["sim/inflow-change", "sim/outflow-change"],
    schema_valid: true,
    expansion_matches: true,
    variant_fields: ["match"],
    notes: ["Verified lossless cross-file expansion."],
    quality: {
      match: { fraction: 0.5 }, emits: { fraction: 1 }, parameter_count: 1, estimated_yaml_bytes_saved: -50,
      reusable_parameters: [{ template: "holding", parameter: "verb_cat", draft_paths: ["slot_2_token.cat"] }],
    },
    additional_matches: [{ id: "sim/compatible", semantic_differences: { "sim/inflow-change": ["kind"] } }],
    yaml: "format: rulekit/templates@1\ntemplates:\n  inflow-change-shared: {}\n",
  },
  "GET /api/explore/templates": {
    shared_template_count: 1,
    local_template_count: 2,
    total: 1,
    templates: [
      {
        scope: "shared",
        pack: "simtest",
        rel_path: "templates/shared.yaml",
        import_spec_same_pack: "templates/shared.yaml",
        import_spec_cross_pack: "simtest:templates/shared.yaml",
        suggested_alias: "shared",
        name: "holding-frame",
        kind: "premise",
        description: "Reusable holding frame.",
        parameter_names: ["verb_cat", "item_cat"],
        usage_count: 3,
        using_file_count: 2,
        sample_variants: [{ id: "sim/inflow-change", kind: "premise", file: "simtest/rules/core.yaml" }],
        skeleton: "NAME VERB NOUN(cnt)",
        source: { path: "/repo/packs/simtest/templates/shared.yaml", line: 3 },
      },
    ],
  },
  "GET /api/explore/patterns/consolidation": {
    single_rule_batch_kinds: 1,
    total_batch_kinds: 2,
    total_targets: 2,
    next_offset: 1,
    offset: 0,
    limit: 1,
    targets: [
      {
        rule_id: "sim/bespoke-fruit-flow",
        batch_evidence_kind: "bespoke-solo-fruit",
        kind_rule_count: 1,
        declared_asks: ["ask/example"],
        potential_asks: ["ask/example", "ask/another"],
        matches_canonical: true,
        top_match: { id: "sim/inflow-change", semantic: "quantity", similarity: 0.89, file: "core.yaml", abstraction_hint: "Reuse canonical quantity." },
        other_match_count: 0,
      },
    ],
  },
};

const env = {
  window: {
    async api(method, url, body) {
      const path = String(url).split("?")[0];
      calls.push({ method, url, path, body });
      const res = mockRoutes[`${method} ${path}`];
      assert.ok(res, `Unexpected API call: ${method} ${url}`);
      return res;
    },
    RulekitExportModal: {
      open(title, content, filename) {
        exportedModal = { title, content, filename };
      },
    },
    RulekitAuthorHost: {
      openAnalyzeText() {},
    },
  },
  document: {
    createElement(tag) { return makeNode(tag); },
    getElementById() { return null; },
  },
  URLSearchParams,
  console,
  Set,
  Map,
};
env.window.window = env.window;
vm.createContext(env);

const src = fs.readFileSync("src/rulekit/server/static/explore-patterns.js", "utf8");
vm.runInContext(src, env, { filename: "explore-patterns.js" });

async function main() {
  const EP = env.window.RulekitExplorePatterns;
  assert.ok(EP && typeof EP.mountRuleNeighbors === "function");
  assert.ok(typeof EP.mountPatternsWorkspace === "function");

  // 1. Mount per-rule Neighbor Panel
  const host = makeNode("div", "neighbors-host");
  await EP.mountRuleNeighbors(host, {
    ruleId: "sim/inflow-change",
    onExploreRule: (rid) => { exploredRule = rid; },
    onExploreCategory: (cat) => { exploredCat = cat; },
  });
  const text1 = collectText(host);
  assert.match(text1, /Similar & Related Rules/);
  assert.match(text1, /sim\/outflow-change/);
  assert.match(text1, /Runtime fields differ: where/);
  assert.match(text1, /Generation metadata differs: generation/);
  assert.match(text1, /sim\/bespoke-fruit-flow/);
  assert.match(text1, /cross-file/);

  // Click Align diff on first neighbor
  const alignBtn = findAll(host, (n) => n.tagName === "BUTTON" && n.textContent === "Align diff")[0];
  assert.ok(alignBtn);
  alignBtn.onclick();
  await new Promise((r) => setImmediate(r));
  const textAligned = collectText(host);
  assert.match(textAligned, /Evidence identical \(migration rank 2\)/);
  assert.match(textAligned, /Shared inputs/);
  assert.match(textAligned, /↑ change_verb/);
  assert.match(textAligned, /antonym ↔/);
  assert.match(textAligned, /→ inflow_verb/);
  assert.match(textAligned, /opt ∅/);

  // Clicking the LCA category chip routes to onExploreCategory
  const lcaChip = findAll(host, (n) => n.tagName === "BUTTON" && n.textContent === "↑ change_verb")[0];
  assert.ok(lcaChip);
  lcaChip.onclick();
  assert.equal(exploredCat, "change_verb");

  // Click Run Behavioral Cross-Fire
  const behavBtn = findAll(host, (n) => n.tagName === "BUTTON" && n.textContent === "Run Behavioral Cross-Fire")[0];
  assert.ok(behavBtn);
  await behavBtn.onclick();
  await new Promise((r) => setImmediate(r));
  const textBehav = collectText(host);
  assert.match(textBehav, /Changed after removal/);
  assert.match(textBehav, /shared_source: sim\/inflow-duplicate/);
  const changedPills = findAll(host, (n) => n.textContent === "Changed after removal");
  assert.ok(changedPills.length > 0 && changedPills.every((p) => p.classList.contains("accent") && !p.classList.contains("red")));
  assert.match(textBehav, /4 → decline/);
  assert.match(textBehav, /provenance.attribution/);
  const probe = mockRoutes["POST /api/explore/rule/behavioral-overlap"];
  Object.assign(probe, { status: "inconclusive", samples_generated: 0, samples_compared: 0,
    answer_checks: [], specimens: [{ seed: 0, status: "inconclusive", error: "Generation unavailable" }] });
  await behavBtn.onclick();
  await new Promise((r) => setImmediate(r));
  assert.match(collectText(host), /Inconclusive/);
  assert.doesNotMatch(collectText(host), /redundant/i);
  assert.match(textBehav, /sim\/inflow-duplicate/);
  assert.match(textBehav, /verb not in outflow_verb/);

  // Click Draft Template
  const draftBtn = findAll(host, (n) => n.tagName === "BUTTON" && n.textContent === "Draft Template")[0];
  assert.ok(draftBtn);
  draftBtn.onclick();
  await new Promise((r) => setImmediate(r));
  assert.ok(exportedModal);
  assert.match(exportedModal.content, /Schema validation: PASS \(RulesDoc\)/);
  assert.match(exportedModal.content, /inflow-change-template/);
  assert.match(exportedModal.content, /Expanded definitions: MATCH/);
  mockRoutes["POST /api/explore/patterns/draft-template"].expansion_matches = false;
  draftBtn.onclick();
  await new Promise((r) => setImmediate(r));
  assert.equal(exportedModal.filename, "");
  assert.doesNotMatch(exportedModal.content, /format: rulekit/);

  // 2. Mount Corpus-Wide Explore -> Patterns Workspace across all 4 tabs
  const wsHost = makeNode("div", "patterns-host");
  await EP.mountPatternsWorkspace(wsHost, {
    tab: "clusters",
    onExploreRule: (rid) => { exploredRule = rid; },
    onExploreCategory: (cat) => { exploredCat = cat; },
  });
  assert.match(collectText(wsHost), /1 cluster · 3 similar pairs/);
  assert.match(collectText(wsHost), /NAME VERB NOUN\(cnt\)/);

  // Cross-file cluster exposes Draft Shared Library button
  const sharedLibBtn = findAll(wsHost, (n) => n.tagName === "BUTTON" && n.textContent === "Draft Shared Library")[0];
  assert.ok(sharedLibBtn);
  sharedLibBtn.onclick();
  await new Promise((r) => setImmediate(r));
  assert.match(exportedModal.content, /simtest\/templates\/inflow-change-shared\.yaml/);
  assert.match(exportedModal.content, /match 50%, output 100%/);
  assert.match(exportedModal.content, /holding\.verb_cat for slot_2_token\.cat/);
  assert.match(exportedModal.content, /sim\/compatible — review kind/);

  // Switch to Templates catalog tab
  const tmplTab = findAll(wsHost, (n) => n.id === "pat-tab-templates")[0];
  assert.ok(tmplTab);
  tmplTab.onclick();
  await new Promise((r) => setImmediate(r));
  const tmplTxt = collectText(wsHost);
  assert.match(tmplTxt, /holding-frame/);
  assert.match(tmplTxt, /3 variants · 2 files/);
  const impBtn = findAll(wsHost, (n) => n.tagName === "BUTTON" && n.textContent === "Import Snippet")[0];
  assert.ok(impBtn);
  impBtn.onclick();
  assert.match(exportedModal.content, /template_imports:/);
  assert.match(exportedModal.content, /shared\/holding-frame/);

  // Switch to Motifs & Drift tab
  const motifsTab = findAll(wsHost, (n) => n.id === "pat-tab-motifs")[0];
  assert.ok(motifsTab);
  motifsTab.onclick();
  await new Promise((r) => setImmediate(r));
  const motifsTxt = collectText(wsHost);
  assert.match(motifsTxt, /'at' 'the' 'rate' 'per'/);
  assert.match(motifsTxt, /“gain”/);
  assert.match(motifsTxt, /ask\/sim-long-conditional/);
  assert.match(motifsTxt, /embedded condition/);

  // Switch to Capability Matrix tab and click a gap cell
  const symTab = findAll(wsHost, (n) => n.id === "pat-tab-symmetry")[0];
  assert.ok(symTab);
  symTab.onclick();
  await new Promise((r) => setImmediate(r));
  const gapBtn = findAll(wsHost, (n) => n.tagName === "BUTTON" && n.textContent === "∅")[0];
  assert.ok(gapBtn);
  gapBtn.onclick();
  const symTxt = collectText(wsHost);
  assert.match(symTxt, /Possible gap/);
  assert.match(symTxt, /One-sided construction missing 'outflow_verb'/);
  assert.match(symTxt, /sim\/one-sided-inflow/);

  // Switch to Fact Consolidation tab
  const conTab = findAll(wsHost, (n) => n.id === "pat-tab-consolidation")[0];
  assert.ok(conTab);
  conTab.onclick();
  await new Promise((r) => setImmediate(r));
  const conTxt = collectText(wsHost);
  assert.match(conTxt, /bespoke-solo-fruit/);
  assert.match(conTxt, /canonical match/);
  assert.match(conTxt, /ask\/another/);
  const next = findAll(wsHost, (n) => n.tagName === "BUTTON" && n.textContent === "Next →")[0];
  next.onclick();
  await new Promise((r) => setImmediate(r));
  assert.match(calls.at(-1).url, /offset=1/);

  // Verify clicking a rule link invokes onExploreRule
  const ruleLink = findAll(wsHost, (n) => n.tagName === "BUTTON" && n.textContent === "sim/bespoke-fruit-flow")[0];
  assert.ok(ruleLink);
  ruleLink.onclick();
  assert.equal(exploredRule, "sim/bespoke-fruit-flow");

  console.log("explore-patterns.js DOM verification OK (" + calls.length + " API calls exercised)");
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
