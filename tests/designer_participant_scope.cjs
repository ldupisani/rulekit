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
  addEventListener(name, fn) { this.events[name] = fn; }
  nodes() { return [this, ...this.children.flatMap(child => child.nodes())]; }
}
let selector;
const document = {
  createElement: () => new Element(),
  querySelector: query => { selector = query; },
};
const helpers = script.slice(script.indexOf("const $ ="), script.indexOf("const state ="));
const renderer = script.slice(script.indexOf("const DIM_CLASS ="), script.indexOf("function renderField("));
const cards = vm.runInNewContext(helpers + renderer + "\ndata.map(renderResolution)", {document, data});
const text = card => card.nodes().map(n => n.textContent).join(" ");
assert.match(text(cards[0]), /must differ from/);
assert.match(text(cards[0]), /no compatible assignment/);
assert.match(text(cards[1]), /equally near candidates/);
assert.match(text(cards[1]), /subject · clause · is/);
assert.match(text(cards[2]), /must refer to/);
assert.match(text(cards[3]), /incompatible reference forms/);
assert.match(text(cards[0]), /No joint assignment/);
assert.match(text(cards[0]), /also required by reference forms/);
assert.match(text(cards[4]), /may share an identity/);
assert.match(text(cards[4]), /After propagation/);
assert.match(text(cards[4]), /Proven possible omar/);
assert.match(text(cards[5]), /Joint search incomplete/);
assert.match(text(cards[5]), /Limit reached branches \(0\)/);
assert.match(text(cards[6]), /unlicensed-person-role/);
assert.match(text(cards[6]), /possible participant/);
assert.doesNotMatch(text(cards[5]), /every candidate removed/);
for (const field of ["predicate", "peer"]) {
  const link = data[0].constraints[0];
  cards[0].nodes().find(n => n.textContent === link[field]).events.mouseenter();
  assert.equal(selector, `.chip[data-uid="${data[0].origo.sentence}:${link[field + "_uid"]}"]`);
}
