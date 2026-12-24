// Run the shipped coverage controls against the report from the Python fixture.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const script = fs.readFileSync("src/rulekit/server/static/app.js", "utf8");
const data = JSON.parse(fs.readFileSync(0, "utf8"));

class Element {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.value = this.textContent = this.className = "";
  }
  setAttribute(key, value) { this[key] = value; }
  add(option) { this.append(option); }
  append(...nodes) {
    for (const node of nodes) {
      node.parent = this;
      this.children.push(node);
    }
  }
  replaceChildren(...nodes) { this.children = []; this.append(...nodes); }
  click() { this.onclick(); }
  expand() { this.open = true; this.ontoggle?.(); }
  closest(cls) { return this.className === cls.slice(1) ? this : this.parent?.closest(cls); }
  focus() { this.focused = true; }
  scrollIntoView() {}
  nodes() { return [this, ...this.children.flatMap(child => child.nodes())]; }
  text() { return this.nodes().map(n => n.textContent).join(" "); }
}
class Option extends Element {
  constructor(label, value) { super("option"); this.textContent = label; this.value = value; }
}
const root = new Element("div");
const document = {
  createElement: tag => new Element(tag),
  getElementById: id => root.nodes().find(n => n.id === id),
};
const helpers = script.slice(script.indexOf("const $ ="), script.indexOf("const state ="));
const renderer = script.slice(script.indexOf("function renderValidatedCoverage("), script.indexOf("function renderReviewPager("));
vm.runInNewContext(helpers + renderer + "\nrenderValidatedCoverage(root);",
  {root, document, Option, state: {reviewEvidence: data, coverageKind: "premise"}});

const cards = () => root.nodes().filter(n => n.className.startsWith("rv-coverage-group "));
const control = label => root.nodes().find(n => n["aria-label"] === label);
function search(value) {
  const field = control("Find a rule or review ID");
  field.value = value;
  field.oninput();
}
assert.equal(cards().length, 50);
const first = cards()[0].text();
root.nodes().find(n => n.textContent === "Next").click();
assert.notEqual(cards()[0].text(), first);
search("arithmetic/stated-age");
assert.equal(cards().length, 1);
const card = cards()[0];
assert.match(card.text(), /1\/1 variations validated/);
card.expand();
const details = card.nodes().find(n => n.className === "rv-retired-section");
assert.ok(!details.open);
assert.match(details.text(), /Mira waited yesterday/);
card.nodes().find(n => n.textContent.startsWith("Replaces ·")).click();
assert.ok(details.open);
assert.ok(details.nodes().some(n => n.focused));
const snapshot = card.nodes().find(n => n.className === "rv-snapshot");
snapshot.expand();
assert.match(snapshot.text(), /"facts"/);
const original = Object.values(data.premise_coverage.examples).find(example => example.resolves);
search(original.resolves);
assert.equal(cards().length, 1);
assert.match(cards()[0].text(), /arithmetic\/stated-age/);
const history = control("Review history or generation");
history.value = "history";
history.onchange();
search("");
assert.equal(cards().length, 1);
history.value = "";
history.onchange();
search("arithmetic/stated-age");
const filter = control("Rule status");
filter.value = "unvalidated";
filter.onchange();
assert.equal(cards().length, 0);
search("");
assert.ok(cards().length > 0 && cards().every(n => n.className.endsWith(" unvalidated")));
root.nodes().find(n => n.textContent.startsWith("Asks (")).click();
search("ask/how-old-is");
assert.equal(cards().length, 1);
cards()[0].expand();
assert.match(cards()[0].text(), /Query fields/);
assert.match(cards()[0].text(), /ask only/);
search("");
const overlap = control("Review history or generation");
overlap.value = "scope_changed";
overlap.onchange();
assert.equal(cards().length, 1);
cards()[0].expand();
assert.match(cards()[0].text(), /Same value, different query scope/);
assert.match(cards()[0].text(), /Fallback 1 · ask\/how-many-entity/);
assert.match(cards()[0].text(), /Changed start_state/);

// Exercise the actual poll loop with manually delivered responses. A delayed
// inbox reply must not overwrite coverage, even when the user returns quickly.
async function checkRefresh() {
  const state = {reviewView: "attention", reviewRequest: 0, reviewLimit: 100, reviewOffset: 0};
  let pending, timer;
  const paths = [];
  root.id = "reviews";
  const context = {
    state, document, Option, URLSearchParams,
    api(method, path) { paths.push(path); return new Promise(resolve => { pending = resolve; }); },
    setTimeout(callback) { timer = callback; return callback; },
    clearTimeout() { timer = null; },
  };
  const refresh = script.slice(script.indexOf("async function loadReviews()"), script.indexOf("function renderReviewPager("));
  vm.runInNewContext(helpers + refresh, context);
  function tick() {
    const callback = timer;
    timer = null;
    return callback();
  }
  const empty = {reviews: [], total: 0};
  const initial = context.loadReviews();
  assert.match(paths[0], /review-panel\?.*view=attention/);
  pending({ready: false, token: "first", total: 2, completed: 0, page: empty});
  await initial;
  assert.match(root.text(), /No issues found so far/);
  assert.doesNotMatch(root.text(), /No unresolved/);
  const old = tick();
  const late = pending;
  assert.match(paths[1], /since=first/);
  state.reviewView = "validated";
  const preview = context.loadReviews();
  const example = {id: "rev-1", text: "Earlier. What?", reference_year: 2024,
    interpretation: "selected", verdict: "valid", status: "open"};
  const recorded = {premise: [], ask: [{id: "ask/how-old-is", examples: [example]}]};
  pending({ready: false, total: 2, completed: 0, token: "second", recorded});
  await preview;
  late({ready: true, page: empty});
  await old;
  root.nodes().find(n => n.textContent.startsWith("Asks (")).click();
  search("ask/how-old-is");
  const previewCard = cards()[0];
  previewCard.expand();
  assert.match(previewCard.text(), /awaiting checks/);
  assert.match(previewCard.text(), /selected · reference year 2024/);
  assert.match(previewCard.text(), /Earlier. What\?/);
  assert.equal(control("Rule status"), undefined);
  const progress = tick();
  pending({ready: false, total: 2, completed: 1, token: "second"});
  await progress;
  assert.match(root.text(), /1 of 2/);
  assert.equal(cards()[0], previewCard);
  const final = tick();
  pending({ready: true, coverage: data, metrics: {
    refresh: "history", history_s: 0.01, replay_s: 0.15, total_s: 0.25,
    controls: {scope_without_ask: 2}, hits: 1, misses: 1, replays: {ask: 1}, worker_s: {ask: 0.15},
  }});
  await final;
  assert.equal(timer, null);
  assert.equal(control("Find a rule or review ID").value, "ask/how-old-is");
  assert.ok(control("Rule status"));
  assert.ok(cards()[0].open);
  assert.match(root.text(), /Review timing · 0.25s · 1 reused · 1 checked/);
  assert.match(root.text(), /scope without ask 2/);
  assert.doesNotMatch(root.text(), /awaiting checks/);

  const retry = context.loadReviews();
  pending({ready: false, error: "replay interrupted", recorded});
  await retry;
  assert.equal(timer, null);
  assert.match(root.text(), /replay interrupted/);
  assert.match(root.text(), /Earlier. What\?/);
  const retried = root.nodes().find(n => n.textContent === "Retry checks").onclick();
  pending({ready: true, coverage: data});
  await retried;
  assert.doesNotMatch(root.text(), /replay interrupted/);
}
checkRefresh().catch(error => { console.error(error); process.exitCode = 1; });
