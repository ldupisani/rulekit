/* YAML editor decoration for the pack editor: syntax highlighting + live
   syntax linting. No dependencies and no build step — the highlighter is a
   line-oriented tokenizer painted into a <pre> that sits exactly behind the
   real <textarea>, which stays the source of truth (native undo, IME,
   selection and the existing Cmd+S handler all keep working).

   Scope is deliberately SYNTAX ONLY. Pack-schema validation lives in Python
   (lint_overlaps / lint_checks) and stays there — mirroring the schema into
   JS would make two sources of truth that drift. Semantic findings still
   arrive on save, in #lint-box. */

(() => {
  "use strict";

  const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;" };
  const esc = (s) => s.replace(/[&<>]/g, (c) => ESC[c]);
  const escAttr = (s) => esc(s).replace(/"/g, "&quot;");

  /* Highlighting is local and approximate. Only the pack parser diagnoses errors. */

  const RE_INDENT = /^[ \t]*/;
  const RE_DOC_MARKER = /^(---|\.\.\.)\s*$/;
  const RE_KEY = /^(?:"(?:[^"\\]|\\.)*"|'(?:[^']|'')*'|[^:#\n]*?)\s*:(?=\s|$)/;
  const RE_NUM = /^-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?\b/;
  const RE_CONST = /^(?:true|false|yes|no|on|off|null|~)\b/i;
  const RE_ANCHOR = /^[&*][\w-]+/;
  const RE_TAG = /^!{1,2}[\w:/.-]*/;

  function tokenizeValue(text, out, st) {
    let i = 0;
    while (i < text.length) {
      const rest = text.slice(i);
      const ch = rest[0];

      if (st.quote || ch === '"' || ch === "'") {
        const q = st.quote || ch;
        let end = st.quote ? 0 : 1;
        st.quote = q;
        while (end < rest.length) {
          if (q === '"' && rest[end] === "\\") { end += 2; continue; }
          if (q === "'" && rest.startsWith("''", end)) { end += 2; continue; }
          if (rest[end++] === q) { st.quote = null; break; }
        }
        out.push(["tok-str", rest.slice(0, end)]);
        i += end;
        continue;
      }
      if (ch === " " || ch === "\t") {
        const ws = rest.match(/^[ \t]+/)[0];
        // a `#` only opens a comment when preceded by whitespace
        out.push(["", ws]);
        i += ws.length;
        continue;
      }
      if (ch === "#" && (i === 0 || /\s/.test(text[i - 1]))) {
        out.push(["tok-comment", rest]);
        return;
      }
      let m;
      if ((m = rest.match(RE_ANCHOR))) { out.push(["tok-anchor", m[0]]); i += m[0].length; continue; }
      if ((m = rest.match(RE_TAG)))    { out.push(["tok-tag", m[0]]);    i += m[0].length; continue; }
      if ((m = rest.match(RE_NUM)))    { out.push(["tok-num", m[0]]);    i += m[0].length; continue; }
      if ((m = rest.match(RE_CONST)))  { out.push(["tok-bool", m[0]]);   i += m[0].length; continue; }
      if ("{}[],".includes(ch))        { out.push(["tok-punct", ch]);    i += 1; continue; }

      // inside a flow collection a nested `key:` still reads as a key
      if ((m = rest.match(/^[\w.\/-]+(?=\s*:(?:\s|$))/))) {
        out.push(["tok-key", m[0]]);
        i += m[0].length;
        continue;
      }
      if (ch === ":") { out.push(["tok-punct", ch]); i += 1; continue; }

      // plain scalar: run to the next structural character
      m = rest.match(/^[^\s{}\[\],:]+/) || [ch];
      out.push(["tok-plain", m[0]]);
      i += m[0].length;
    }
  }

  function tokenizeLine(line, st) {
    const out = [];

    if (st.quote) {
      tokenizeValue(line, out, st);
      return out;
    }

    // inside an open block scalar: opaque text until the indent drops back
    if (st.blockIndent !== null) {
      const indent = line.match(RE_INDENT)[0].length;
      if (line.trim() === "" || indent > st.blockIndent) {
        out.push(["tok-str", line]);
        return out;
      }
      st.blockIndent = null;
    }

    const ws = line.match(RE_INDENT)[0];
    let rest = line.slice(ws.length);
    if (ws) out.push(["", ws]);

    if (rest === "") return out;
    if (rest.startsWith("#")) { out.push(["tok-comment", rest]); return out; }
    if (RE_DOC_MARKER.test(rest)) { out.push(["tok-doc", rest]); return out; }

    // one or more list dashes may open the line: "- - foo"
    while (rest.startsWith("- ") || rest === "-") {
      out.push(["tok-dash", "-"]);
      rest = rest.slice(1);
      const gap = rest.match(RE_INDENT)[0];
      if (gap) out.push(["", gap]);
      rest = rest.slice(gap.length);
    }

    const km = rest.match(RE_KEY);
    if (km) {
      const key = km[0].slice(0, km[0].lastIndexOf(":"));
      out.push(["tok-key", key]);
      out.push(["tok-punct", ":"]);
      rest = rest.slice(km[0].length);
      // a block scalar header opens a body we must not parse
      const bm = rest.match(/^\s*([|>])([+-]?\d*)\s*$/);
      if (bm) {
        out.push(["tok-block", rest]);
        st.blockIndent = ws.length;
        return out;
      }
    }
    tokenizeValue(rest, out, st);
    return out;
  }

  function highlight(text) {
    const st = { blockIndent: null, quote: null };
    return text.split("\n").map((line) => {
      const toks = tokenizeLine(line, st);
      // a trailing \n in a <pre> is swallowed, so empty lines need a filler
      if (!toks.length) return "\u200b";
      return toks
        .map(([cls, s]) => (cls ? `<span class="${cls}">${esc(s)}</span>` : esc(s)))
        .join("");
    }).join("\n");
  }

  // Validate only the draft. Pack schema and semantic checks still run on save.
  async function lint(text) {
    const response = await fetch("/api/doc/syntax", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content: text }),
      signal: AbortSignal.timeout(15000),
    });
    if (!response.ok) throw new Error("Syntax check failed");
    const { problems } = await response.json();
    if (!Array.isArray(problems)) throw new Error("Invalid syntax response");
    return problems;
  }

  /* ---------- mount ---------- */

  const ta = document.getElementById("editor");
  if (!ta) return;

  const wrap = document.createElement("div");
  wrap.id = "editor-wrap";
  const gutter = document.createElement("div");
  gutter.id = "editor-gutter";
  const scroller = document.createElement("div");
  scroller.id = "editor-scroll";
  const pre = document.createElement("pre");
  pre.id = "editor-highlight";
  pre.setAttribute("aria-hidden", "true");

  ta.parentNode.insertBefore(wrap, ta);
  scroller.append(pre, ta);
  wrap.append(gutter, scroller);

  let problems = [];

  function renderGutter() {
    const byLine = new Map();
    for (const p of problems) if (!byLine.has(p.line)) byLine.set(p.line, p);
    const count = ta.value.split("\n").length;
    const rows = [];
    for (let i = 1; i <= count; i++) {
      const p = byLine.get(i);
      rows.push(
        p
          ? `<div class="gl ${p.level}" data-line="${i}" title="${escAttr(p.code)}: ${escAttr(p.message)}">${i}</div>`
          : `<div class="gl" data-line="${i}">${i}</div>`
      );
    }
    gutter.innerHTML = rows.join("");
  }

  function renderProblems() {
    const box = document.getElementById("editor-problems");
    if (!box) return;
    box.replaceChildren();
    box.classList.toggle("hidden", problems.length === 0);
    for (const p of problems) {
      const row = document.createElement("div");
      row.className = `lint-item ${p.level}`;
      row.textContent = `line ${p.line}, column ${p.column} · [${p.code}] ${p.message}`;
      row.onclick = () => gotoLine(p.line);
      box.append(row);
    }
  }

  function gotoLine(line) {
    const lines = ta.value.split("\n");
    let pos = 0;
    for (let i = 0; i < line - 1 && i < lines.length; i++) pos += lines[i].length + 1;
    ta.focus();
    ta.setSelectionRange(pos, pos + (lines[line - 1] || "").length);
    // put the target line roughly a third down the viewport
    const lh = parseFloat(getComputedStyle(ta).lineHeight) || 16;
    ta.scrollTop = Math.max(0, (line - 1) * lh - ta.clientHeight / 3);
    sync();
  }

  function sync() {
    pre.scrollTop = ta.scrollTop;
    pre.scrollLeft = ta.scrollLeft;
    gutter.scrollTop = ta.scrollTop;
  }

  const badge = document.getElementById("editor-syntax");
  let pending = null;
  let timer;
  let revision = 0;
  let checking = false;
  let queued = false;

  function showProblems(next, status = "") {
    problems = next;
    renderGutter();
    renderProblems();
    sync();
    if (badge) {
      badge.textContent = problems.length ? "YAML syntax error" : status;
      badge.style.color = problems.length ? "var(--red)" : "var(--dim)";
    }
  }

  // At most one parse in flight. If the user edits a large document while
  // it parses, retain only the latest draft that has finished debouncing.
  async function validate() {
    if (checking) {
      queued = true;
      return;
    }
    checking = true;
    const version = revision;
    const text = ta.value;
    try {
      const result = await lint(text);
      if (version === revision && text === ta.value) showProblems(result);
    } catch {
      if (version === revision && text === ta.value) showProblems([], "Syntax check unavailable");
    } finally {
      checking = false;
      if (queued) {
        queued = false;
        validate();
      }
    }
  }

  function refresh() {
    revision++;
    clearTimeout(timer);
    queued = false;
    pre.innerHTML = highlight(ta.value);
    const hasText = ta.value.trim() !== "";
    showProblems([], hasText ? "Checking YAML…" : "");
    if (hasText) timer = setTimeout(validate, 350);
  }

  function schedule() {
    if (pending) cancelAnimationFrame(pending);
    pending = requestAnimationFrame(() => { pending = null; refresh(); });
  }

  ta.addEventListener("input", schedule);
  ta.addEventListener("scroll", sync);

  // Tab indents with spaces instead of leaving the field.
  ta.addEventListener("keydown", (e) => {
    if (e.key !== "Tab" || e.metaKey || e.ctrlKey || e.altKey) return;
    e.preventDefault();
    const { selectionStart: s, selectionEnd: t, value: v } = ta;
    if (e.shiftKey) {
      const bol = v.lastIndexOf("\n", s - 1) + 1;
      const strip = v.slice(bol, bol + 2) === "  " ? 2 : (v[bol] === " " ? 1 : 0);
      if (!strip) return;
      ta.value = v.slice(0, bol) + v.slice(bol + strip);
      ta.setSelectionRange(s - strip, t - strip);
    } else {
      ta.value = v.slice(0, s) + "  " + v.slice(t);
      ta.setSelectionRange(s + 2, s + 2);
    }
    schedule();
  });

  window.RulekitEditor = {
    refresh,
    lint,
    highlight,
    gotoLine,
    problems: () => problems,
  };
})();
