// Exercise the shipped renderer with the actual journal from the Python test.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const script = fs.readFileSync("src/rulekit/server/static/app.js", "utf8");
const data = JSON.parse(fs.readFileSync(0, "utf8"));
class Element {
  children = [];
  events = {};
  classList = {add() {}, remove() {}};
  append(...children) { this.children.push(...children); }
  setAttribute(name, value) { this[name] = value; }
  addEventListener(name, fn) { this.events[name] = fn; }
  nodes() { return [this, ...this.children.flatMap(child => child.nodes())]; }
}
let selector;
const document = {
  createElement: () => new Element(),
  getElementById: id => ({value: id === "trace-input" ? "story" : ""}),
  querySelector: query => { selector = query; },
};
const helpers = script.slice(script.indexOf("const $ ="), script.indexOf("const state ="));
if (process.argv[2] === "choice") {
  const card = new Element();
  const start = script.indexOf("for (const reading of (t.premise_readings");
  const controls = script.slice(start, script.indexOf("if (!s.is_question)", start));
  const state = {storyDate: "", readingText: "story", premiseReadings: {[data.id]: data.selected}};
  const runTrace = (interpretation, next) => {
    assert.equal(interpretation, null);
    return next;
  };
  vm.runInNewContext(helpers + controls, {
    document, card, t: {premise_readings: [data]}, s: {index: data.sentence}, state, runTrace,
  });
  const select = card.nodes().find(node => node.onchange);
  assert.equal(select["aria-label"], data.anchor + " for sentence " + (data.sentence + 1));
  assert.equal(select.value, data.selected);
  for (const [i, id] of data.options.entries()) {
    assert.equal(select.children.find(option => option.value === id).textContent, data.labels[i]);
    select.value = id;
    assert.equal(select.onchange()[data.id], id);
  }
  select.value = "";
  assert.equal(select.onchange()[data.id], undefined);
  process.exit(0);
}
const renderer = script.slice(script.indexOf("const DIM_CLASS ="), script.indexOf("function renderField("));
if (process.argv[2] === "collections") {
  const cards = vm.runInNewContext(helpers + renderer + "\ndata.map(collectionCard)", {document, data});
  const text = card => card.nodes().map(n => n.textContent).join(" ");
  assert.match(text(cards[0]), /mira.*sheep.*Count · 6 · original/);
  assert.match(text(cards.at(-1)), /Count · 4 · current.*subset · partial · contained · confirmed.*s0 \+ s1 \+ s2/);
  cards[0].nodes().find(n => n.textContent?.includes("sheep")).events.mouseenter();
  assert.equal(selector, `.chip[data-uid="0:${data[0].identity.mention}"]`);
  process.exit(0);
}
const cards = vm.runInNewContext(helpers + renderer + "\ndata.map(nominalNumberCard)", {document, data});
const nodes = cards[1].nodes();
if (process.argv[2] === "scope") {
  const text = card => card.nodes().map(n => n.textContent).join(" ");
  assert.match(text(cards[0]), /Stated count · 3/);
  assert.match(text(cards[1]), /This event only · 1/);
  assert.match(text(cards[2]), /Existence only · total unknown/);
  nodes.find(n => n.textContent?.includes("This event only")).events.mouseenter();
  assert.equal(selector, `.chip[data-uid="${data[1].predicate_uid}"]`);
  process.exit(0);
}
assert.match(nodes.map(n => n.textContent).join(" "), /sheep · singular .*singular or plural .*antecedent/);
nodes.find(n => n.textContent?.includes("antecedent")).events.mouseenter();
assert.equal(selector, `.chip[data-uid="${data[0].data_uid}"]`);
