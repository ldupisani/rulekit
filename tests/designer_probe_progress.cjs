// Drive the Generate pane with deferred catalogue replies and a controlled clock.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const script = fs.readFileSync("src/rulekit/server/static/app.js", "utf8");
const controls = {};
const $ = id => controls[id] ??= {
  value: "", classList: {
    add(name) { this[name] = true; },
    remove(name) { this[name] = false; },
  },
  setAttribute(name, value) { this[name] = value; },
  removeAttribute(name) { delete this[name]; },
  replaceChildren(child) { this.lastChild = child; },
  append(child) { this.lastChild = child; },
};
const state = { generationRevision: 1, generateTab: "premise" };
const timers = new Set();
const loads = [];
let now = 0, snapshot, polls = 0;
const context = {
  $, state, URLSearchParams, crypto: require("node:crypto").webcrypto,
  Option: class { constructor(text) { this.text = text; } },
  document: {
    body: {classList: {contains: name => name === "generate-mode"}},
    createDocumentFragment() { return { append() {} }; },
  },
  el(tag, cls, text) { return {tag, text}; },
  performance: { now: () => now },
  setInterval(fn) { timers.add(fn); return fn; },
  clearInterval(fn) { timers.delete(fn); },
  populateGenerationRuleSelect() {}, populateGenerationAskSelect() {},
  updateGenerationRuleState() {}, renderGenerationFilters() {},
  api(method, url) {
    const {pathname, searchParams} = new URL(url, "http://localhost");
    const id = searchParams.get("progress_id");
    assert.ok(id);
    if (pathname.endsWith("/progress")) {
      polls++;
      assert.equal(id, loads.at(-1).id);
      return snapshot;
    }
    if (!pathname.endsWith("/exploration")) return Promise.resolve({rules: [], asks: []});
    return new Promise(resolve => loads.push({id, resolve}));
  },
};
const section = (from, to) => script.slice(script.indexOf(from), script.indexOf(to, script.indexOf(from)));
vm.runInNewContext(
  section("function loadGenerationPane(", "function populateGenerationRuleSelect(") +
  section("async function loadGenerationAsks(", "function populateGenerationAskSelect(") +
  section("function newProbeProgressId(", "function selectedGenerationRule("), context,
);
const tick = () => [...timers][0]();
const panel = $("generation-probe-progress");
const stage = $("generation-probe-stage");
const bar = $("generation-probe-bar");
const count = $("generation-probe-count");
const select = $("generation-filler");
const ready = { rules: [], fillers: [] };

(async () => {
  context.loadGenerationPane();
  context.loadGenerationPane();
  assert.equal(loads.length, 1);
  assert.equal(select["aria-busy"], "true");
  assert.equal(panel.classList.hidden, false);
  assert.match(stage.textContent, /Loading lexicon probes/);
  state.generateTab = "ask";
  await tick();
  assert.equal(polls, 0);
  state.generateTab = "premise";
  snapshot = {stage: "compatibility", completed: 3, total: 12,
              rule: "sample/rule", slot: "item", checked: 32, candidates: 96};
  await tick();
  assert.equal(bar.value, 3);
  assert.equal(bar.max, 12);
  assert.match(count.textContent, /3 \/ 12 rules · 25%/);
  assert.equal($("generation-probe-slot").hidden, false);
  assert.match($("generation-probe-slot").textContent, /sample\/rule · item · 32 \/ 96 candidates/);
  snapshot = {stage: "saving", completed: 0, total: 0};
  await tick();
  assert.equal(bar.value, undefined);
  assert.equal(count.textContent, "");
  assert.equal($("generation-probe-slot").textContent, "");
  assert.ok($("generation-probe-slot").hidden);
  assert.match(stage.textContent, /Saving/);

  let late;
  snapshot = new Promise(resolve => { late = resolve; });
  const pending = tick();
  now = 4500;
  await tick();
  assert.equal(polls, 3);
  assert.equal($("generation-probe-elapsed").textContent, "4s elapsed");
  loads[0].resolve({detail: "read failed"});
  await state.generationLoad;
  assert.ok(panel.classList.hidden);
  assert.equal(timers.size, 0);
  assert.match(select.lastChild.text, /unavailable/);
  const coverage = $("generation-coverage");
  assert.match(coverage.textContent, /read failed/);
  coverage.lastChild.onclick();
  assert.notEqual(loads[1].id, loads[0].id);
  late({stage: "compatibility", completed: 8, total: 12});
  await pending;
  assert.equal(count.textContent, "");
  snapshot = Promise.reject(new Error("progress temporarily unavailable"));
  await tick();
  loads[1].resolve(ready);
  await state.generationLoad;
  assert.ok(state.generationReady && panel.classList.hidden);
  assert.equal(select["aria-busy"], undefined);
  assert.equal(timers.size, 0);

  const stale = context.loadGenerationExploration();
  assert.ok(panel.classList.hidden); // No flash during a fast refresh.
  state.generationRevision++;
  const current = context.loadGenerationExploration();
  snapshot = {stage: "entries", completed: 2, total: 4};
  await tick();
  loads[2].resolve({detail: "stale"});
  await stale;
  assert.match(count.textContent, /2 \/ 4 entries · 50%/);
  assert.equal(timers.size, 1);
  loads[3].resolve(ready);
  await current;
  assert.ok(panel.classList.hidden);
  assert.equal(timers.size, 0);
})().catch(error => { console.error(error); process.exitCode = 1; });
