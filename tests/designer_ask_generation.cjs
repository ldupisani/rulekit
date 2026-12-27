// Exercise the real request and control updates with a deferred HTTP reply.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const script = fs.readFileSync("src/rulekit/server/static/app.js", "utf8");
const controls = {};
function $(id) {
  return controls[id] ??= {
    value: "", dataset: {}, replaceChildren() {}, append(child) { this.lastChild = child; },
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
})().catch(error => { console.error(error); process.exitCode = 1; });
