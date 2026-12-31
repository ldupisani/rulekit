// Exercise the real request and control updates with a deferred HTTP reply.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const script = fs.readFileSync("src/rulekit/server/static/app.js", "utf8");
const controls = {};
function $(id) {
  return controls[id] ??= {
    value: "", dataset: {}, replaceChildren() { this.value = ""; }, add() {}, append(child) { this.lastChild = child; },
    classList: { add(key) { this[key] = true; }, toggle(key, on) { this[key] = on; } },
  };
}
const state = { generationAsks: [], generationAsksReady: true, generationRevision: 1,
                askCandidate: { scenario_mode: "ask_only" } };
$("generation-ask-seed").value = "305";
const mode = $("generation-ask-mode");
mode.selectedOptions = [{ text: "Smallest answerable" }];
mode.value = "answerable";
const progress = $("generation-ask-progress");
const next = $("generation-ask-next");
let reply, calls = 0;
const context = {
  $, state, Option: class {}, setStatus() {},
  el(tag, cls, text) {
    return { tag, text, children: [], append(child) { this.children.push(child); } };
  },
  api(method, path, body) {
    assert.equal(body.scenario_mode, "answerable");
    assert.equal(path, "/api/generation/ask");
    calls++;
    return new Promise(resolve => { reply = resolve; });
  },
  renderAskGenerationCandidate(row) { state.askCandidate = row; },
};
vm.runInNewContext(
  script.slice(script.indexOf("function selectedGenerationAsk("), script.indexOf("function renderAskGenerationCandidate(")) +
  script.slice(script.indexOf("async function generateAskScenario("), script.indexOf("function inspectAskGenerationReading(")),
  context,
);
(async () => {
  const pending = context.generateAskScenario();
  assert.equal(state.askCandidate, null);
  assert.ok($("generation-ask-candidate").classList.hidden);
  assert.match(progress.textContent, /Smallest answerable.*305/);
  context.updateAskGenerationState();
  assert.ok(next.disabled && mode.disabled);
  await context.generateAskScenario();
  assert.equal(calls, 1);
  reply({ detail: "budget exhausted", diagnostics: [{
    ask: "ask/sample", form: "default", used: 3, limit: 3, exhausted: true,
    failures: [{ stage: "masking", rules: ["sample/reader"], reason: "another winner", count: 3 }],
  }] });
  await pending;
  assert.ok(!next.disabled && !mode.disabled);
  assert.match(progress.textContent, /budget exhausted/);
  assert.equal(progress.lastChild.tag, "details");
  assert.match(progress.lastChild.children[0].text, /ask\/sample.*3\/3.*budget exhausted/);
  assert.match(progress.lastChild.children[1].text, /masking.*sample\/reader.*another winner.*× 3/);

  const stale = context.generateAskScenario();
  state.generationRevision++;
  reply({ premises: [] });
  await stale;
  assert.equal(state.askCandidate, null);
  assert.equal(progress.textContent, "");
  const fresh = context.generateAskScenario();
  const row = { premises: [{}] };
  reply(row);
  await fresh;
  assert.equal(state.askCandidate, row);
  assert.ok(!next.disabled && !mode.disabled);

  // Form changes restrict the scenario, and changing targets clears the pin.
  state.generationAsks = [{
    id: "ask/calculation-demo", supported_modes: ["ask_only", "answerable"], blockers: [],
    forms: [
      {id: "mean.123", operation: "mean", scope: "declared", contexts: [["demo/list"]], supported_modes: ["answerable"]},
      {id: "model.456", operation: "model", scope: "inline", contexts: [], clarification: true, supported_modes: ["ask_only"]},
    ],
  }];
  mode.options = [{value: "answerable", text: "Smallest answerable"}];
  $("generation-ask").value = state.generationAsks[0].id;
  context.updateAskGenerationState();
  const form = $("generation-ask-form");
  form.value = "model.456";
  context.updateAskGenerationState();
  assert.ok(next.disabled);
  form.value = "mean.123";
  context.updateAskGenerationState();
  assert.ok(!next.disabled);
  assert.match($("generation-form-context").textContent, /demo\/list/);
  context.api = async (method, path, body) => {
    assert.equal(body.ask_form, "mean.123");
    return row;
  };
  await context.generateAskScenario();
  assert.equal(state.askCandidate, row);

  // Looking at a rule must never start review replay in the option list.
  state.generationAsks = [{ id: "ask/demo", composition: true, supported_modes: ["answerable"] }];
  $("generation-ask").value = "ask/demo";
  context.updateAskGenerationState();
  assert.equal(form.value, "");
  context.api = (method, path) => {
    assert.equal(method, "GET");
    assert.equal(path, "/api/generation/composition?ask_id=ask%2Fdemo" +
      ($("composition-audit").disabled ? "&exhaustive=true" : ""));
    return new Promise(resolve => { reply = resolve; });
  };
  const forms = [{
    form: "default", combinations: 1, conflicts: [],
    diversity_status: "varied_question_only", distinct_documents: 2, distinct_bindings: 1,
    distinct_question_inputs: 2, distinct_answers: 2, attempted_combinations: 1,
    distinct_quantities: 2, distinct_participants: 1, distinct_times: 0, distinct_places: 0,
    distinct_reasoning: 1, untried_combinations: 0, untried_sources: [], rejections: [],
    steps: [{rule: "demo/source", alternatives: [], validated: 2, contextual: 1, reusable: ["one"],
             fields: {participant: ["evidence", "entity"]}}],
    trials: [{seed: 17, question_draw: 0, answered: true, text: "An example.", sources: ["one"],
              verified_review: "rev-demo", assumptions: [{id: "example-policy"}]},
             {seed: 29, question_draw: 1, answered: true, text: "A variation.", sources: ["one"]}],
  }];
  const old = context.checkReviewedEvidence();
  $("generation-ask").value = "";
  context.updateAskGenerationState();
  reply({ forms });
  await old;
  assert.equal($("composition-results").lastChild, undefined);
  $("generation-ask").value = "ask/demo";
  const report = context.checkReviewedEvidence();
  reply({ forms });
  await report;
  const rendered = JSON.stringify($("composition-results").lastChild);
  assert.match(rendered, /verified rev-demo/);
  assert.match(rendered, /example-policy/);
  assert.match(rendered, /varied question only · 2 distinct documents/);
  assert.match(rendered, /Seed 29 · question draw 2 · answered · awaiting independent verification/);
  assert.doesNotMatch(rendered, /undefined|NaN/);
  assert.equal($("composition-check").disabled, false);
  const audit = context.checkReviewedEvidence(true);
  assert.match($("composition-results").textContent, /all reviewed combinations/);
  reply({forms: [{...forms[0], verification: {
    combinations: {verified: 1}, documents: {verified: 1, verified_decline: 1},
    groups: [{sources: ["one"], sampled: false, status: "verified", errors: [], documents: [
      {text: "A verified answer.", status: "verified", review: "rev-audit", expected: 0.5, exact: "1/2", assumptions: ["closed-policy"],
        proof_status: "complete", proof_steps: [{rule: "adjusted-duration", conclusion: {value_exact: "2"},
          facts: [{source: "hours", sentence: 0, kind: "adjustment", position: 0}]}]},
      {text: "Whose balance?", status: "verified_decline", reason: "unknown owner", unresolved_references: ["her"]},
    ]}],
  }}]});
  await audit;
  const exhaustive = JSON.stringify($("composition-results").lastChild);
  assert.match(exhaustive, /Outside sample · verified · 2 documents/);
  assert.match(exhaustive, /verified decline · unknown owner/);
  assert.match(exhaustive, /Unresolved references · her/);
  assert.match(exhaustive, /Assumption · closed-policy/);
  assert.match(exhaustive, /Proof verified/);
  assert.match(exhaustive, /adjusted-duration/);
  assert.match(exhaustive, /s0 · hours · adjustment · position 0/);
  assert.match(exhaustive, /Expected · 1\/2/);
  assert.equal($("composition-audit").disabled, false);
  const pendingSources = context.checkReviewedEvidence();
  reply({forms: [{...forms[0], awaiting_sources: true, contexts: [[], []], trials: []}]});
  await pendingSources;
  const waiting = JSON.stringify($("composition-results").lastChild);
  assert.match(waiting, /Awaiting reviewed premises/);
  assert.match(waiting, /Evidence option 2/);

  // No implicit verdict, no lost context, and no stale response across reports.
  state.generationAsks[0].evidence_strategy = "typed";
  context.updateAskGenerationState();
  assert.equal($("evidence-worklist").classList.hidden, false);
  const slow = context.checkReviewedEvidence();
  const draft = {target_rule: "demo/step", sentence: "It moves.", context_before: ["A cart."]};
  context.api = async (method, path) => {
    assert.equal(method, "GET");
    assert.equal(path, "/api/generation/evidence-worklist?ask_id=ask%2Fdemo");
    return {reviewed: 0, drafts: [{batch: 4, candidate: draft, form_count: 1, uses: [],
      dependencies: [{sentence: "A cart.", antecedent: true, review_id: "rev-cart"}]}]};
  };
  await context.loadEvidenceWorklist();
  reply({forms});
  await slow;
  const card = $("composition-results").lastChild;
  assert.match(JSON.stringify(card), /Antecedent.*A cart.*rev-cart/);
  let opened;
  context.renderGenerationCandidate = value => { opened = value; };
  context.updateGenerationRuleState = () => {};
  context.setGenerateTab = tab => assert.equal(tab, "premise");
  card.children.at(-1).onclick();
  assert.equal(opened, draft);
  assert.equal(opened.verdict, undefined);

  const path = {
    sources: ["rev-cart"], text: "A cart. It moves. How far?", form: "distance",
    verified_review: "rev-distance", controls: [{status: "changed_answer", value: 0}],
    alternatives: [{reader: "other", status: "scope_changed", differences: ["entity"]}],
  };
  context.api = async () => ({reviewed: 1, drafts: [], paths: [
    {...path, seed: 17}, {...path, seed: 29, contrast: "short-distance"},
  ]});
  await context.loadEvidenceWorklist();
  const checked = JSON.stringify($("composition-results").lastChild);
  assert.match(checked, /Verified trials · 2 of 2 · Distinct documents · 1/);
  assert.match(checked, /seed 29 · short-distance/);
  assert.match(checked, /rev-distance.*rev-cart.*changed answer · 0.*scope changed.*entity/);

  // Two different mathematical objects can use one stable question form.
  const math = {
    id: "ask/calculation-calculus", composition: true, supported_modes: ["answerable"],
    forms: [{id: "value.shared", operation: "value", paths: ["value", "term"].map(operation => ({
      generation_path: operation + ".declared", operation, scope: "declared",
      contexts: [["calculation/" + operation]], supported_modes: ["answerable"],
    }))}],
  };
  state.generationAsks = [math];
  $("generation-ask").value = math.id;
  context.updateAskGenerationState();
  form.value = "value.shared/term.declared";
  context.updateAskGenerationState();
  assert.match($("generation-form-context").textContent, /calculation\/term/);
  assert.equal($("math-coverage").classList.hidden, false);
  context.api = async (method, path, body) => {
    assert.equal(body.ask_form, "value.shared");
    assert.equal(body.generation_path, "term.declared");
    return row;
  };
  await context.generateAskScenario();
  assert.equal(state.askCandidate, row);
  context.api = async (method, path) => {
    assert.equal(path, "/api/generation/mathematics?ask_id=ask%2Fcalculation-calculus");
    return {seed: 17, operations: [{operation: "term", readers: [math.id], specializes: "value",
      paths: [{scope: "declared", fresh: true, compatible: 2, verified_review: "rev-term",
        reviewed_document: "Reviewed recurrence"}]}]};
  };
  await context.checkMathCoverage();
  assert.match(JSON.stringify($("composition-results").lastChild), /term.*via value.*Fresh generation passed.*2 compatible.*rev-term.*Reviewed recurrence/);
})().catch(error => { console.error(error); process.exitCode = 1; });
