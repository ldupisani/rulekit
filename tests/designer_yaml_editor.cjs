// Exercise the shipped editor with controlled network responses and no browser dependencies.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

function element() {
  return {
    children: [], style: {}, classList: { toggle() {} }, parentNode: { insertBefore() {} },
    setAttribute() {}, addEventListener() {},
    append(...children) { this.children.push(...children); },
    replaceChildren() { this.children = []; },
  };
}
const textarea = element(), badge = element(), list = element();
const elements = { editor: textarea, "editor-syntax": badge, "editor-problems": list };
const created = [];
const requests = [];
let timer;
const env = {
  window: {}, AbortSignal,
  document: { getElementById: id => elements[id], createElement() {
    const el = element();
    created.push(el);
    return el;
  } },
  setTimeout(fn) { timer = fn; },
  clearTimeout() { timer = null; },
  fetch(url, options) {
    assert.equal(url, "/api/doc/syntax");
    assert.equal(options.method, "POST");
    assert.deepEqual(JSON.parse(options.body), { content: textarea.value });
    return new Promise(resolve => requests.push(resolve));
  },
};
vm.runInNewContext(fs.readFileSync("src/rulekit/server/static/editor.js", "utf8"), env);
const editor = env.window.RulekitEditor;
const error = { line: 1, column: 8, code: "yaml-syntax", level: "error", message: 'expected "]" before <end>' };
const response = problems => ({ ok: true, json: async () => ({ problems }) });
function edit(text) {
  textarea.value = text;
  editor.refresh();
}

async function test() {
  edit("items: [");
  assert.equal(requests.length, 0);
  const first = timer();
  edit("items: [term#one] # comment");
  assert.match(editor.highlight(textarea.value), /tok-plain">term#one<.*tok-comment"># comment</);
  assert.match(editor.highlight('note: "one\n# two"'), /tok-str"># two"</);
  assert.doesNotMatch(editor.highlight("text: <tag>"), /<tag>/);
  await timer();
  assert.equal(requests.length, 1);
  requests[0](response([error]));
  await first;
  assert.equal(requests.length, 2);
  assert.equal(editor.problems().length, 0);
  requests[1](response([]));
  await new Promise(setImmediate);
  assert.equal(badge.textContent, "");

  edit("items: [");
  const bad = timer();
  requests[2](response([error]));
  await bad;
  assert.match(list.children[0].textContent, /line 1, column 8/);
  const gutter = created.find(el => el.id === "editor-gutter");
  assert.ok(gutter.innerHTML.includes('expected &quot;]&quot; before &lt;end&gt;'));
  edit("items: []");
  assert.equal(list.children.length, 0);
  const failed = timer();
  requests[3]({ ok: false });
  await failed;
  assert.match(badge.textContent, /unavailable/);
  assert.equal(editor.problems().length, 0);
  edit("");
  assert.equal(timer, null);
  assert.equal(badge.textContent, "");
}

test().catch(error => { console.error(error); process.exitCode = 1; });
