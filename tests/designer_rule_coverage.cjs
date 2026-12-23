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
