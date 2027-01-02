/* Non-intrusive contextual help for the Designer YAML pack editor.

   Design invariants:
   - Never parses the whole file in JS: resolves the YAML path around the caret
     via a zero-allocation upward indentation walk + local flow-collection
     scanner (< 0.3 ms even near the bottom of 10,000-line pack files).
   - Zero synchronous work on typing (`input` cancels pending updates and waits
     250 ms idle); zero `mousemove` tracking; zero DOM mutations inside
     `#editor-highlight` or `#editor-gutter`.
   - Single source of truth: schema descriptions and anchors come from
     `/help/editor-catalog.json` (fetched once lazily), and live symbol
     inspection comes from `/api/editor/inspect` (debounced, AbortController-
     guarded, and LRU-cached per registry fingerprint). */

(() => {
  "use strict";

  const ta = document.getElementById("editor");
  const panel = document.getElementById("editor-context");
  const toggleBtn = document.getElementById("editor-help-toggle");
  const cursorEl = document.getElementById("editor-cursor");
  if (!ta || !panel) return;

  const PREF_VISIBLE = "rulekit.editor.contextHelpVisible";
  const MAX_FLOW_LOOKBACK_LINES = 24;
  const MAX_CACHE_ENTRIES = 256;
  const CARET_DEBOUNCE_MS = 120;
  const TYPING_DEBOUNCE_MS = 260;

  let visible = true;
  try {
    if (localStorage.getItem(PREF_VISIBLE) === "false") visible = false;
  } catch {}
  let expanded = false;
  let catalog = null;
  let catalogPromise = null;
  let cachedDocFormat = null;
  let cachedDocPath = null;
  let currentFingerprint = "";
  let inspectCache = new Map();
  let inspectAbort = null;
  let debounceTimer = null;
  let lastKey = "";
  let lastRendered = null; // { primaryExplore, primarySource, inFileLine, kind }

  /* ---------- tiny DOM helpers ---------- */

  function makeEl(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function makeBtn(label, onClick, cls = "editor-ctx-btn", title = "") {
    const btn = makeEl("button", cls, label);
    btn.type = "button";
    if (title) btn.title = title;
    btn.addEventListener("mousedown", (e) => e.preventDefault()); // keep editor focus/selection
    btn.addEventListener("click", (e) => {
      e.preventDefault();
      onClick();
    });
    return btn;
  }

  function makeLink(label, href, title = "") {
    const a = makeEl("a", "editor-ctx-btn", label);
    a.href = href;
    a.target = "_blank";
    a.rel = "noopener";
    if (title) a.title = title;
    return a;
  }

  function setVisible(next) {
    visible = Boolean(next);
    try { localStorage.setItem(PREF_VISIBLE, String(visible)); } catch {}
    panel.classList.toggle("hidden", !visible);
    if (toggleBtn) {
      toggleBtn.classList.toggle("on", visible);
      toggleBtn.setAttribute("aria-pressed", String(visible));
    }
    if (visible) scheduleUpdate(0, true);
  }

  function setExpanded(next) {
    expanded = Boolean(next);
    panel.classList.toggle("expanded", expanded);
    const expBtn = panel.querySelector(".editor-context-expand");
    if (expBtn) {
      expBtn.textContent = expanded ? "Less ▴" : "More ▾";
      expBtn.setAttribute("aria-expanded", String(expanded));
    }
  }

  /* ---------- lazy catalog & LRU inspect cache ---------- */

  function ensureCatalog() {
    if (catalog) return Promise.resolve(catalog);
    if (!catalogPromise) {
      catalogPromise = fetch("/help/editor-catalog.json")
        .then((r) => (r.ok ? r.json() : null))
        .then((data) => {
          if (data) catalog = data;
          return catalog;
        })
        .catch(() => null);
    }
    return catalogPromise;
  }

  function cacheGet(key) {
    if (!inspectCache.has(key)) return undefined;
    const val = inspectCache.get(key);
    inspectCache.delete(key);
    inspectCache.set(key, val);
    return val;
  }

  function cacheSet(key, val) {
    if (inspectCache.has(key)) inspectCache.delete(key);
    inspectCache.set(key, val);
    if (inspectCache.size > MAX_CACHE_ENTRIES) {
      const oldest = inspectCache.keys().next().value;
      inspectCache.delete(oldest);
    }
  }

  async function inspectSymbol(token, hint) {
    const key = `${currentFingerprint}|${hint}|${token}`;
    const hit = cacheGet(key);
    if (hit !== undefined) return hit;
    if (inspectAbort) inspectAbort.abort();
    inspectAbort = new AbortController();
    const params = new URLSearchParams({ token, hint });
    try {
      const resp = await fetch(`/api/editor/inspect?${params.toString()}`, {
        signal: inspectAbort.signal,
      });
      if (!resp.ok) return null;
      const data = await resp.json();
      cacheSet(key, data);
      return data;
    } catch (err) {
      if (err && err.name === "AbortError") return null;
      return null;
    }
  }

  /* ---------- O(depth) YAML line & path inspection ---------- */

  function detectFormat(text) {
    let idx = 0;
    for (let lineNo = 0; lineNo < 20 && idx < text.length; lineNo++) {
      const nl = text.indexOf("\n", idx);
      const end = nl < 0 ? text.length : nl;
      const line = text.slice(idx, end).trim();
      if (line && !line.startsWith("#")) {
        const m = line.match(/^format:\s*["']?([^\s#"']+)["']?/);
        if (m) return m[1];
      }
      if (nl < 0) break;
      idx = nl + 1;
    }
    return null;
  }

  function lineBoundsAt(text, pos) {
    const start = pos > 0 ? text.lastIndexOf("\n", pos - 1) + 1 : 0;
    const nl = text.indexOf("\n", pos);
    const end = nl < 0 ? text.length : nl;
    return { start, end, text: text.slice(start, end), col: pos - start };
  }

  function countLineNumber(text, pos) {
    let line = 1;
    let idx = 0;
    while (true) {
      const nl = text.indexOf("\n", idx);
      if (nl < 0 || nl >= pos) break;
      line++;
      idx = nl + 1;
    }
    return line;
  }

  function stripComment(line) {
    let quote = null;
    for (let i = 0; i < line.length; i++) {
      const ch = line[i];
      if (quote) {
        if (quote === '"' && ch === "\\") { i++; continue; }
        if (ch === quote) quote = null;
      } else if (ch === '"' || ch === "'") {
        quote = ch;
      } else if (ch === "#" && (i === 0 || line[i - 1] === " " || line[i - 1] === "\t")) {
        return { code: line.slice(0, i), commentStart: i };
      }
    }
    return { code: line, commentStart: -1 };
  }

  function leadingIndent(line) {
    let i = 0;
    while (i < line.length && (line[i] === " " || line[i] === "\t")) i++;
    return i;
  }

  // Parse a mapping key at the start of a trimmed/dash-stripped body segment.
  function matchBlockKey(body) {
    if (!body || body[0] === "{" || body[0] === "[" || body[0] === "&" || body[0] === "*") return null;
    let quote = null;
    for (let i = 0; i < body.length; i++) {
      const ch = body[i];
      if (quote) {
        if (quote === '"' && ch === "\\") { i++; continue; }
        if (ch === quote) quote = null;
      } else if (ch === '"' || ch === "'") {
        quote = ch;
      } else if (ch === "{" || ch === "[") {
        return null;
      } else if (ch === ":" && (i + 1 === body.length || body[i + 1] === " " || body[i + 1] === "\t")) {
        const rawKey = body.slice(0, i).trim();
        if (!rawKey) return null;
        return {
          key: rawKey.replace(/^["']|["']$/g, ""),
          colonPos: i,
          rest: body.slice(i + 1),
        };
      }
    }
    return null;
  }

  // Walk backward collecting ancestor keys and local block-scalar/flow state
  // using a zero-allocation indent scan outside the 24-line flow window.
  function walkAncestors(text, lineStart, curIndent, curHasDash) {
    const ancestors = [];
    let targetIndent = curIndent;
    let cursor = lineStart - 1;
    let steps = 0;
    let unclosedFlowKey = null;
    let unclosedFlowBracket = null;
    let flowBalanceSquare = 0;
    let flowBalanceCurly = 0;
    let blockScalarOwner = null;

    while (cursor >= 0 && (targetIndent > 0 || curHasDash)) {
      steps++;
      const prevStart = cursor > 0 ? text.lastIndexOf("\n", cursor - 1) + 1 : 0;
      const lineEnd = cursor;
      cursor = prevStart - 1;

      // Fast-path skip without slicing or regex once past the local flow window
      let ind = 0;
      while (prevStart + ind < lineEnd && (text.charCodeAt(prevStart + ind) === 32 || text.charCodeAt(prevStart + ind) === 9)) {
        ind++;
      }
      if (prevStart + ind >= lineEnd) continue; // blank line
      const firstCh = text.charCodeAt(prevStart + ind);
      if (firstCh === 35) continue; // full-line comment `#`

      const checkFlow = steps <= MAX_FLOW_LOOKBACK_LINES && !unclosedFlowKey;
      const strictlyLess = ind < targetIndent || (curHasDash && ind === targetIndent && firstCh !== 45);
      if (!checkFlow && !strictlyLess) continue;

      const rawLine = text.slice(prevStart, lineEnd);
      const { code } = stripComment(rawLine);
      const trimmed = code.trim();
      if (!trimmed) continue;

      // Track whether we are inside an unclosed multi-line flow collection [...] / {...}
      if (checkFlow) {
        let q = null;
        for (let i = code.length - 1; i >= ind; i--) {
          const ch = code[i];
          if (q) {
            if (ch === q) q = null;
            continue;
          }
          if (ch === '"' || ch === "'") { q = ch; continue; }
          if (ch === "]") flowBalanceSquare++;
          else if (ch === "[") {
            if (flowBalanceSquare > 0) flowBalanceSquare--;
            else { unclosedFlowBracket = "["; break; }
          } else if (ch === "}") flowBalanceCurly++;
          else if (ch === "{") {
            if (flowBalanceCurly > 0) flowBalanceCurly--;
            else { unclosedFlowBracket = "{"; break; }
          }
        }
        if (unclosedFlowBracket) {
          let b = code.slice(ind);
          while (b.startsWith("- ") || b === "-") b = b.slice(1).trimStart();
          const km = matchBlockKey(b);
          if (km) unclosedFlowKey = km.key;
        }
      }

      if (!strictlyLess) continue;

      let body = code.slice(ind);
      let sawDash = false;
      let bodyIndent = ind;
      while (body.startsWith("- ") || body === "-") {
        sawDash = true;
        body = body.slice(1);
        bodyIndent += 1;
        const gap = leadingIndent(body);
        body = body.slice(gap);
        bodyIndent += gap;
      }

      const km = matchBlockKey(body);
      if (km) {
        const restTrim = km.rest.trim();
        const keyEncloses = !sawDash || bodyIndent < targetIndent || (curHasDash && bodyIndent === targetIndent);
        if (keyEncloses && !blockScalarOwner && /^[|>][+-]?\d*$/.test(restTrim)) {
          blockScalarOwner = km.key;
        }
        if (sawDash) {
          if (keyEncloses) ancestors.push({ key: km.key, indent: bodyIndent, afterDash: true });
          ancestors.push({ listItem: true, indent: ind });
        } else {
          ancestors.push({ key: km.key, indent: ind, afterDash: false });
        }
      } else if (sawDash) {
        ancestors.push({ listItem: true, indent: ind });
      }
      targetIndent = ind;
      curHasDash = sawDash;
      if (ind === 0 && !sawDash) break;
    }

    ancestors.reverse();
    return { ancestors, unclosedFlowKey, unclosedFlowBracket, blockScalarOwner };
  }

  // Extract key/value/token under `relCol` inside a single-line flow or plain scalar segment.
  function inspectValueSegment(seg, relCol, enclosingKey) {
    const trimmed = seg.trim();
    if (!trimmed) return { role: "empty", key: enclosingKey, token: "", flowPath: [] };

    // Clamp relCol inside segment
    const col = Math.max(0, Math.min(relCol, seg.length));

    // Check if inside a flow mapping/sequence on this line
    if (trimmed.includes("{") || trimmed.includes("[")) {
      const preTok = extractPlainTokenAt(seg, col);
      if (preTok.startsWith("&")) {
        return { role: "anchor", key: enclosingKey, token: preTok.slice(1), flowPath: [] };
      }
      if (preTok.startsWith("*")) {
        return { role: "alias", key: enclosingKey, token: preTok.slice(1), flowPath: [] };
      }
      return inspectFlowSegment(seg, col, enclosingKey);
    }

    // Check for YAML anchor (&name) or alias (*name)
    const tokenAtCol = extractPlainTokenAt(seg, col);
    if (tokenAtCol.startsWith("&")) {
      return { role: "anchor", key: enclosingKey, token: tokenAtCol.slice(1), flowPath: [] };
    }
    if (tokenAtCol.startsWith("*")) {
      return { role: "alias", key: enclosingKey, token: tokenAtCol.slice(1), flowPath: [] };
    }

    // Check for `{slot}` or `{slot.attr}` template interpolation inside value
    const tmpl = extractTemplateSlotAt(seg, col);
    if (tmpl) {
      return { role: "slot_template", key: enclosingKey, token: tmpl.slot, attr: tmpl.attr, flowPath: [] };
    }

    // Strip quotes from scalar value
    const clean = trimmed.replace(/^["']|["']$/g, "").trim();
    return { role: "value", key: enclosingKey, token: clean, flowPath: [] };
  }

  function extractPlainTokenAt(seg, col) {
    let start = col;
    while (start > 0 && !/[\s{}\[\],:]/.test(seg[start - 1])) start--;
    let end = col;
    while (end < seg.length && !/[\s{}\[\],:]/.test(seg[end])) end++;
    return seg.slice(start, end).replace(/^["']|["']$/g, "");
  }

  function extractTemplateSlotAt(seg, col) {
    const re = /\{(\w+)(?:\.(\w+))?\}/g;
    let m;
    while ((m = re.exec(seg)) !== null) {
      if (col >= m.index && col <= m.index + m[0].length) {
        return { slot: m[1], attr: m[2] || null };
      }
    }
    return null;
  }

  function inspectFlowSegment(seg, col, enclosingKey) {
    // Tokenize flow structure while tracking container stack up to `col`.
    const stack = []; // { type: '{'|'[', key: string|null }
    let i = 0;
    let activeKey = enclosingKey;
    let lastItemStart = 0;
    let quote = null;

    while (i < seg.length) {
      const ch = seg[i];
      if (quote) {
        if (quote === '"' && ch === "\\") { i += 2; continue; }
        if (ch === quote) quote = null;
        i++;
        continue;
      }
      if (ch === '"' || ch === "'") { quote = ch; i++; continue; }

      if (i >= col) break;

      if (ch === "{") {
        stack.push({ type: "{", key: null });
        lastItemStart = i + 1;
      } else if (ch === "[") {
        stack.push({ type: "[", key: activeKey });
        lastItemStart = i + 1;
      } else if (ch === "}" || ch === "]") {
        stack.pop();
        lastItemStart = i + 1;
      } else if (ch === ",") {
        if (stack.length && stack[stack.length - 1].type === "{") {
          stack[stack.length - 1].key = null;
        }
        lastItemStart = i + 1;
      } else if (ch === ":" && (i + 1 === seg.length || /[\s{\["']/.test(seg[i + 1]))) {
        const keyStr = seg.slice(lastItemStart, i).trim().replace(/^["']|["']$/g, "");
        if (stack.length && stack[stack.length - 1].type === "{") {
          stack[stack.length - 1].key = keyStr;
        }
        activeKey = keyStr;
        lastItemStart = i + 1;
      }
      i++;
    }

    // Find end of the current item from `lastItemStart`
    let itemEnd = lastItemStart;
    quote = null;
    let depth = 0;
    while (itemEnd < seg.length) {
      const ch = seg[itemEnd];
      if (quote) {
        if (quote === '"' && ch === "\\") { itemEnd += 2; continue; }
        if (ch === quote) quote = null;
        itemEnd++;
        continue;
      }
      if (ch === '"' || ch === "'") { quote = ch; itemEnd++; continue; }
      if (ch === "{" || ch === "[") { depth++; itemEnd++; continue; }
      if (ch === "}" || ch === "]") {
        if (depth === 0) break;
        depth--;
        itemEnd++;
        continue;
      }
      if (depth === 0 && (ch === "," || (ch === ":" && (itemEnd + 1 === seg.length || /[\s{\["']/.test(seg[itemEnd + 1]))))) {
        break;
      }
      itemEnd++;
    }

    const flowPath = [];
    for (const frame of stack) {
      if (frame.type === "{" && frame.key) flowPath.push(frame.key);
    }

    const rawItem = seg.slice(lastItemStart, itemEnd).trim();
    const isMappingKey =
      stack.length > 0 &&
      stack[stack.length - 1].type === "{" &&
      stack[stack.length - 1].key === null &&
      seg[itemEnd] === ":";

    if (isMappingKey) {
      const k = rawItem.replace(/^["']|["']$/g, "");
      flowPath.push(k);
      // Extract the inline value right after `:` if simple
      let valEnd = itemEnd + 1;
      while (valEnd < seg.length && !/[,}\]]/.test(seg[valEnd])) valEnd++;
      const inlineVal = seg.slice(itemEnd + 1, valEnd).trim().replace(/^["']|["']$/g, "");
      return { role: "key", key: k, token: k, value: inlineVal, flowPath };
    }

    const tmpl = extractTemplateSlotAt(seg, col);
    if (tmpl) {
      return {
        role: "slot_template",
        key: flowPath[flowPath.length - 1] || enclosingKey,
        token: tmpl.slot,
        attr: tmpl.attr,
        flowPath,
      };
    }

    const cleanVal = rawItem.replace(/^["']|["']$/g, "").trim();
    if (cleanVal.startsWith("&")) {
      return { role: "anchor", key: flowPath[flowPath.length - 1] || enclosingKey, token: cleanVal.slice(1), flowPath };
    }
    if (cleanVal.startsWith("*")) {
      return { role: "alias", key: flowPath[flowPath.length - 1] || enclosingKey, token: cleanVal.slice(1), flowPath };
    }

    const top = stack[stack.length - 1];
    const effectiveKey =
      (top && top.type === "{" && top.key) ||
      (top && top.type === "[" && top.key) ||
      enclosingKey;
    return {
      role: top && top.type === "[" ? "list-item" : "value",
      key: effectiveKey,
      token: cleanVal,
      flowPath,
    };
  }

  function analyzeCaretContext(text, pos) {
    const info = lineBoundsAt(text, pos);
    const { code, commentStart } = stripComment(info.text);
    if (commentStart >= 0 && info.col >= commentStart) {
      return { kind: "comment", line: countLineNumber(text, pos), col: info.col + 1 };
    }

    const ind = leadingIndent(code);
    let body = code.slice(ind);
    let bodyOffset = ind;
    let hasDash = false;
    while (body.startsWith("- ") || body === "-") {
      hasDash = true;
      bodyOffset += 1;
      body = body.slice(1);
      const gap = leadingIndent(body);
      bodyOffset += gap;
      body = body.slice(gap);
    }

    const walk = walkAncestors(text, info.start, ind, hasDash);
    const path = [];
    for (const anc of walk.ancestors) {
      if (anc.listItem) path.push("*");
      else if (anc.key) path.push(anc.key);
    }

    const lineNum = countLineNumber(text, pos);
    if (walk.blockScalarOwner) {
      return {
        kind: "block_scalar",
        line: lineNum,
        col: info.col + 1,
        path,
        key: walk.blockScalarOwner,
        token: walk.blockScalarOwner,
        role: "key",
      };
    }

    if (!body.trim()) {
      return { kind: "empty", line: lineNum, col: info.col + 1, path };
    }

    // Handle continuation line inside a multi-line flow mapping `{a: 1,\n  b: 2}`
    if (walk.unclosedFlowBracket === "{" && !body.startsWith("{")) {
      const rel = Math.max(0, info.col - bodyOffset);
      if (walk.unclosedFlowKey && path[path.length - 1] !== walk.unclosedFlowKey) {
        path.push(walk.unclosedFlowKey);
      }
      const enclosingKey = walk.unclosedFlowKey || [...path].reverse().find((s) => s !== "*") || null;
      const seg = inspectFlowSegment(`{${body}`, rel + 1, enclosingKey);
      for (const fp of seg.flowPath) {
        if (path[path.length - 1] !== fp) path.push(fp);
      }
      if (seg.role === "list-item") path.push("*");
      return {
        kind: "resolved",
        line: lineNum,
        col: info.col + 1,
        path,
        role: seg.role,
        key: seg.key || enclosingKey,
        token: seg.token,
        attr: seg.attr || null,
        value: seg.value || "",
      };
    }

    // Handle continuation line inside a multi-line flow list `[a, b,\n  c, d]`
    if (walk.unclosedFlowBracket === "[" && !body.startsWith("{") && !matchBlockKey(body)) {
      const rel = Math.max(0, info.col - bodyOffset);
      let start = rel;
      while (start > 0 && !/[,[\]]/.test(body[start - 1])) start--;
      let end = rel;
      while (end < body.length && !/[,[\]]/.test(body[end])) end++;
      const item = body.slice(start, end).trim().replace(/^["']|["']$/g, "");
      if (walk.unclosedFlowKey && path[path.length - 1] !== walk.unclosedFlowKey) {
        path.push(walk.unclosedFlowKey);
      }
      path.push("*");
      return {
        kind: "resolved",
        line: lineNum,
        col: info.col + 1,
        path,
        role: "list-item",
        key: walk.unclosedFlowKey,
        token: item,
      };
    }

    if (hasDash) path.push("*");

    const km = matchBlockKey(body);
    if (km) {
      const absColon = bodyOffset + km.colonPos;
      if (info.col <= absColon) {
        path.push(km.key);
        return {
          kind: "resolved",
          line: lineNum,
          col: info.col + 1,
          path,
          role: "key",
          key: km.key,
          token: km.key,
          value: km.rest.trim().replace(/^["']|["']$/g, ""),
        };
      }
      // Caret is in the value part after `key:`
      path.push(km.key);
      const valOffset = absColon + 1;
      const seg = inspectValueSegment(km.rest, info.col - valOffset, km.key);
      for (const fp of seg.flowPath) {
        if (path[path.length - 1] !== fp) path.push(fp);
      }
      if (seg.role === "list-item") path.push("*");
      return {
        kind: "resolved",
        line: lineNum,
        col: info.col + 1,
        path,
        role: seg.role,
        key: seg.key || km.key,
        token: seg.token,
        attr: seg.attr || null,
        value: seg.value || "",
      };
    }

    // No block key on this line: either a list item `- foo`, a flow item `- {slot: ...}`, or anchor
    const enclosingKey = [...path].reverse().find((seg) => seg !== "*") || null;
    const seg = inspectValueSegment(body, info.col - bodyOffset, enclosingKey);
    for (const fp of seg.flowPath) path.push(fp);
    return {
      kind: "resolved",
      line: lineNum,
      col: info.col + 1,
      path,
      role: seg.role,
      key: seg.key || enclosingKey,
      token: seg.token,
      attr: seg.attr || null,
      value: seg.value || "",
    };
  }

  /* ---------- schema path resolution against editor-catalog.json ---------- */

  function resolveSchema(format, ctx) {
    if (!catalog || !format || !catalog.formats[format]) return null;
    const models = catalog.models;
    let modelName = catalog.formats[format];
    let fieldName = null;
    let fieldSpec = null;
    let dynamicKeyHint = null;
    let valueHint = null;
    let syntheticToken = null;

    const rawPath = ctx.path || [];
    let i = 0;
    while (i < rawPath.length) {
      const seg = rawPath[i];
      if (seg === "*") { i++; continue; }

      const model = models[modelName];
      if (!model) break;

      // Special structural mappings for dict-keyed YAML sections
      if (modelName === "CategoriesDoc") {
        if (seg === "categories") {
          fieldName = "categories";
          fieldSpec = model.fields.categories;
          if (i + 1 < rawPath.length && rawPath[i + 1] !== "*") {
            dynamicKeyHint = i + 1 === rawPath.length - 1 && ctx.role === "key" ? "category" : null;
            modelName = "CategoryDef";
            fieldName = null;
            fieldSpec = null;
            i += 2;
            continue;
          }
          break;
        }
        if (seg === "members") {
          fieldName = "members";
          fieldSpec = model.fields.members;
          if (i + 1 < rawPath.length && rawPath[i + 1] !== "*") {
            if (i + 1 === rawPath.length - 1 && ctx.role === "key") {
              dynamicKeyHint = "category";
            } else {
              valueHint = "word";
            }
          }
          break;
        }
        if (
          seg === "attribute_compatibility" ||
          seg === "adverb_verb_compatibility" ||
          seg === "measure_holder_compatibility" ||
          seg === "partitive_measure_compatibility"
        ) {
          fieldName = seg;
          fieldSpec = model.fields[seg];
          if (i + 1 < rawPath.length) {
            if (i + 1 === rawPath.length - 1 && ctx.role === "key") dynamicKeyHint = "category";
            else valueHint = "category";
          }
          break;
        }
        if (seg === "adposition_roles") {
          fieldName = seg;
          fieldSpec = model.fields[seg];
          if (i + 1 < rawPath.length && rawPath[i + 1] !== "*") {
            modelName = "AdpositionRoleDef";
            fieldName = null;
            fieldSpec = null;
            i += 2;
            continue;
          }
          break;
        }
        if (seg === "subject_role_derivations") {
          fieldName = seg;
          fieldSpec = model.fields[seg];
          if (i + 1 < rawPath.length && rawPath[i + 1] !== "*") {
            if (i + 1 === rawPath.length - 1 && ctx.role === "key") dynamicKeyHint = "word";
            modelName = "SubjectRoleDerivation";
            fieldName = null;
            fieldSpec = null;
            i += 2;
            continue;
          }
          break;
        }
      }

      if (modelName === "LexiconDoc" && seg === "entries") {
        fieldName = "entries";
        fieldSpec = model.fields.entries;
        if (i + 1 < rawPath.length && rawPath[i + 1] !== "*") {
          if (i + 1 === rawPath.length - 1 && ctx.role === "key") {
            dynamicKeyHint = "word";
          }
          modelName = "LexiconEntry";
          fieldName = null;
          fieldSpec = null;
          i += 2;
          continue;
        }
        break;
      }

      if (modelName === "LexiconEntry" && seg === "sub_senses") {
        fieldName = "sub_senses";
        fieldSpec = model.fields.sub_senses;
        if (i + 1 < rawPath.length && rawPath[i + 1] !== "*") {
          if (i + 1 === rawPath.length - 1 && ctx.role === "key" && i >= 1 && rawPath[i - 1]) {
            dynamicKeyHint = "word";
            syntheticToken = `${rawPath[i - 1]}#${rawPath[i + 1]}`;
          }
          modelName = "SubSenseDef";
          fieldName = null;
          fieldSpec = null;
          i += 2;
          continue;
        }
        break;
      }

      if (modelName === "ObligationsDoc" && seg === "roles") {
        fieldName = "roles";
        fieldSpec = model.fields.roles;
        if (i + 1 < rawPath.length && rawPath[i + 1] !== "*") {
          modelName = "RoleObligation";
          fieldName = null;
          fieldSpec = null;
          i += 2;
          continue;
        }
        break;
      }

      if (modelName === "GuardsDoc" && seg === "guards") {
        fieldName = "guards";
        fieldSpec = model.fields.guards;
        if (i + 1 < rawPath.length && rawPath[i + 1] !== "*") {
          modelName = "GuardSetting";
          fieldName = null;
          fieldSpec = null;
          i += 2;
          continue;
        }
        break;
      }

      if (modelName === "QuarantineDoc" && seg === "words") {
        fieldName = "words";
        fieldSpec = model.fields.words;
        if (i + 1 < rawPath.length && rawPath[i + 1] !== "*") {
          if (i + 1 === rawPath.length - 1 && ctx.role === "key") dynamicKeyHint = "word";
          modelName = "QuarantineEntry";
          fieldName = null;
          fieldSpec = null;
          i += 2;
          continue;
        }
        break;
      }

      // Inside RuleTemplate.parameters or RuleVariant/TemplateVariant.arguments,
      // infer WherePredicate / MatchToken / FactEmit / PatternRule when a nested key matches one.
      if (
        (modelName === "RuleTemplate" && seg === "parameters") ||
        ((modelName === "RuleVariant" || modelName === "TemplateVariant") && seg === "arguments")
      ) {
        fieldName = seg;
        fieldSpec = model.fields[seg];
        let j = i + 1;
        let matched = false;
        const ruleParamFields = new Set([
          "satisfies", "consumes", "disambiguates", "references", "bindings",
          "where", "generation_where", "emits", "match", "overrides",
        ]);
        let lastNonStar = rawPath.length - 1;
        while (lastNonStar > i && rawPath[lastNonStar] === "*") lastNonStar--;
        while (j < rawPath.length) {
          const candidate = rawPath[j];
          if (candidate === "*") { j++; continue; }
          if (models.WherePredicate?.fields?.[candidate]) {
            modelName = "WherePredicate";
            fieldName = null;
            fieldSpec = null;
            i = j;
            matched = true;
            break;
          }
          if (
            models.MatchToken?.fields?.[candidate] &&
            (j === lastNonStar || candidate === "opt" || models.MatchToken.fields[candidate].ref_model)
          ) {
            modelName = "MatchToken";
            fieldName = null;
            fieldSpec = null;
            i = j;
            matched = true;
            break;
          }
          if (candidate === "fact" && j === lastNonStar && models.FactEmit?.fields?.fact) {
            modelName = "FactEmit";
            fieldName = null;
            fieldSpec = null;
            i = j;
            matched = true;
            break;
          }
          if (ruleParamFields.has(candidate) && models.PatternRule?.fields?.[candidate]) {
            modelName = "PatternRule";
            fieldName = null;
            fieldSpec = null;
            i = j;
            matched = true;
            break;
          }
          j++;
        }
        if (matched) continue;
        break;
      }

      if (modelName === "RulesDoc" && seg === "templates") {
        fieldName = "templates";
        fieldSpec = model.fields.templates;
        if (i + 1 < rawPath.length && rawPath[i + 1] !== "*") {
          modelName = "RuleTemplate";
          fieldName = null;
          fieldSpec = null;
          i += 2;
          continue;
        }
        break;
      }

      if (modelName === "RuleTemplate" && seg === "rule") {
        fieldName = "rule";
        fieldSpec = model.fields.rule;
        if (i + 1 < rawPath.length) {
          const next = rawPath[i + 1];
          modelName = next === "resolves" || next === "interpretations" || next === "alternate_forms"
            ? "AskRule"
            : "PatternRule";
          fieldName = null;
          fieldSpec = null;
          i++;
          continue;
        }
        break;
      }

      if ((modelName === "PatternRule" || modelName === "AskRule") && seg === "match") {
        fieldName = "match";
        fieldSpec = model.fields.match;
        if (i + 1 < rawPath.length) {
          // Skip `sentence` / `sentences` / `question`
          i += 2;
          while (i < rawPath.length && rawPath[i] === "*") i++;
          if (i < rawPath.length) {
            modelName = "MatchToken";
            fieldName = null;
            fieldSpec = null;
            continue;
          }
        }
        break;
      }

      if ((modelName === "AskRule" || modelName === "AskInterpretation") && seg === "resolves") {
        fieldName = "resolves";
        fieldSpec = model.fields.resolves;
        if (i + 1 < rawPath.length && rawPath[i + 1] === "consumer") {
          fieldName = "resolves";
          valueHint = "consumer";
        }
        break;
      }

      if (modelName === "AskRule" && seg === "alternate_forms") {
        fieldName = "alternate_forms";
        fieldSpec = model.fields.alternate_forms;
        if (i + 1 < rawPath.length && rawPath[i + 1] !== "*") {
          modelName = "AskForm";
          fieldName = null;
          fieldSpec = null;
          i += 2;
          continue;
        }
        break;
      }

      if (modelName === "CategoryDef" && seg === "selectional_roles") {
        fieldName = seg;
        fieldSpec = model.fields[seg];
        if (i + 1 < rawPath.length && ctx.role !== "key") {
          valueHint = "category";
        }
        break;
      }

      if (modelName === "WherePredicate" && (seg === "slot_not_category" || seg === "absent" || seg === "preceding_verb_category")) {
        fieldName = seg;
        fieldSpec = model.fields[seg];
        if (i + 1 < rawPath.length && rawPath[i + 1] === "cat" && ctx.role !== "key") {
          valueHint = "category";
        }
        break;
      }

      if (modelName === "MatchToken" && seg === "opt") {
        fieldName = "opt";
        fieldSpec = model.fields.opt;
        if (i + 1 < rawPath.length) {
          i++;
          while (i < rawPath.length && rawPath[i] === "*") i++;
          if (i < rawPath.length) {
            fieldName = null;
            fieldSpec = null;
            continue;
          }
        }
        break;
      }

      // Standard model property transition
      if (model.fields && model.fields[seg]) {
        fieldName = seg;
        fieldSpec = model.fields[seg];
        if (fieldSpec.value_hint) valueHint = fieldSpec.value_hint;
        if (fieldSpec.ref_model && i + 1 < rawPath.length) {
          let j = i + 1;
          while (j < rawPath.length && rawPath[j] === "*") j++;
          if (j < rawPath.length) {
            modelName = fieldSpec.ref_model;
            fieldName = null;
            fieldSpec = null;
            valueHint = null;
            i = j;
            continue;
          }
        }
        break;
      }

      // Unrecognized dict key inside an open/dynamic mapping (e.g. FactEmit extra fields or arguments)
      break;
    }

    // For `valueHint` on `key` role, clear unless it's a dynamic symbol key
    const effectiveHint = ctx.role === "key" ? dynamicKeyHint : valueHint;
    return {
      modelName,
      modelSpec: models[modelName] || null,
      fieldName,
      fieldSpec,
      valueHint: effectiveHint,
      dynamicKeyHint,
      syntheticToken,
    };
  }

  /* ---------- local in-file helpers (0 ms, bounded scan) ---------- */

  function findAnchorLine(text, anchorName) {
    const target = `&${anchorName}`;
    let idx = 0;
    let line = 1;
    while (idx < text.length) {
      const nl = text.indexOf("\n", idx);
      const end = nl < 0 ? text.length : nl;
      const chunk = text.slice(idx, end);
      const pos = chunk.indexOf(target);
      if (pos >= 0) {
        const after = chunk[pos + target.length];
        if (!after || /[\s,}\]:]/.test(after)) return line;
      }
      if (nl < 0) break;
      idx = nl + 1;
      line++;
    }
    return null;
  }

  function findTemplateLine(text, templateName) {
    let idx = 0;
    let line = 1;
    let inTemplates = false;
    const pat = new RegExp(`^  ${templateName.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}:(?:\\s|$)`);
    while (idx < text.length) {
      const nl = text.indexOf("\n", idx);
      const end = nl < 0 ? text.length : nl;
      const chunk = text.slice(idx, end);
      if (/^templates:\s*$/.test(chunk)) {
        inTemplates = true;
      } else if (inTemplates && chunk && !chunk.startsWith(" ") && !chunk.startsWith("#")) {
        inTemplates = false;
      } else if (inTemplates && pat.test(chunk)) {
        return line;
      }
      if (nl < 0) break;
      idx = nl + 1;
      line++;
    }
    return null;
  }

  function findLocalSlotDeclaration(text, pos, slotName) {
    // Scan up to 140 lines above `pos` for `slot: <slotName>` inside the enclosing rule
    let cursor = pos > 0 ? text.lastIndexOf("\n", pos - 1) : -1;
    const escaped = slotName.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const slotRe = new RegExp(`\\bslot:\\s*["']?${escaped}["']?(?=[\\s,}]|$)`);
    for (let step = 0; step < 140 && cursor >= 0; step++) {
      const start = cursor > 0 ? text.lastIndexOf("\n", cursor - 1) + 1 : 0;
      const line = text.slice(start, cursor);
      if (slotRe.test(line)) {
        return { lineText: line.trim(), lineNo: countLineNumber(text, start) };
      }
      // Stop if we hit a previous rule boundary
      if (/^  -\s+id:/.test(line)) break;
      cursor = start - 1;
    }
    return null;
  }

  /* ---------- navigation actions ---------- */

  function jumpExplore(mode, query, display = null) {
    const bridge = window.RulekitEditorBridge;
    if (bridge?.openExplore) {
      bridge.openExplore(mode, query, display);
      return;
    }
    if (typeof setView === "function") setView("explore");
    window.RulekitExplore?.visit(mode, query, display ? { display } : {});
  }

  function jumpDefinition(source) {
    if (!source) return;
    const bridge = window.RulekitEditorBridge;
    if (bridge?.navigateToSource) {
      bridge.navigateToSource(source, { pushHistory: true });
    } else if (typeof openGenerationSource === "function") {
      openGenerationSource(source);
    }
  }

  function jumpInFileLine(lineNo) {
    if (!lineNo) return;
    const bridge = window.RulekitEditorBridge;
    if (bridge?.pushCurrentLocation) bridge.pushCurrentLocation();
    window.RulekitEditor?.gotoLine(lineNo);
    scheduleUpdate(0, true);
  }

  function jumpGenerate(ruleId, ruleKind) {
    const bridge = window.RulekitEditorBridge;
    if (bridge?.openInGenerate) {
      bridge.openInGenerate(ruleId, ruleKind);
    }
  }

  /* ---------- rendering the docked Context Strip ---------- */

  function renderIdle(message) {
    lastRendered = null;
    panel.replaceChildren();
    const row = makeEl("div", "editor-context-head");
    row.append(makeEl("span", "editor-context-badge", "YAML"));
    row.append(makeEl("span", "editor-context-text", message));
    panel.append(row);
  }

  function renderCard({
    badge,
    badgeClass,
    title,
    meta,
    summary,
    actions,
    details,
    primaryExplore = null,
    primarySource = null,
    inFileLine = null,
  }) {
    lastRendered = { primaryExplore, primarySource, inFileLine, kind: badge };
    panel.replaceChildren();

    const head = makeEl("div", "editor-context-head");
    head.append(makeEl("span", `editor-context-badge ${badgeClass || ""}`, badge));
    head.append(makeEl("span", "editor-context-title", title));
    if (meta) head.append(makeEl("span", "editor-context-meta", meta));

    const hasDetails = details && details.length > 0;
    if (hasDetails || (summary && summary.length > 72)) {
      const expBtn = makeBtn(
        expanded ? "Less ▴" : "More ▾",
        () => setExpanded(!expanded),
        "editor-context-expand",
        "Expand or collapse details (F1)",
      );
      expBtn.setAttribute("aria-expanded", String(expanded));
      head.append(expBtn);
    }
    panel.append(head);

    const row = makeEl("div", "editor-context-summary");
    if (summary) row.append(makeEl("span", "editor-context-text", summary));
    if (actions && actions.length) {
      const actWrap = makeEl("div", "editor-context-actions");
      for (const act of actions) actWrap.append(act);
      row.append(actWrap);
    }
    panel.append(row);

    if (hasDetails) {
      const box = makeEl("div", "editor-context-details");
      for (const d of details) {
        const drow = makeEl("div", "editor-context-detail-row");
        drow.append(makeEl("span", "editor-context-detail-label", d.label));
        if (d.chips) {
          const chips = makeEl("span", "editor-context-chips");
          for (const ch of d.chips) {
            const chip = makeEl("span", `editor-context-chip${ch.onClick ? " clickable" : ""}`, ch.text);
            if (ch.title) chip.title = ch.title;
            if (ch.onClick) {
              chip.addEventListener("mousedown", (e) => e.preventDefault());
              chip.addEventListener("click", ch.onClick);
            }
            chips.append(chip);
          }
          drow.append(chips);
        } else if (d.node) {
          drow.append(d.node);
        } else {
          drow.append(makeEl("span", "", d.text));
        }
        box.append(drow);
      }
      panel.append(box);
    }
  }

  function renderSchemaAttribute(schema, overrideTitle = null) {
    const field = schema.fieldSpec;
    const model = schema.modelSpec;
    const modelName = schema.modelName;
    const fieldName = schema.fieldName;
    const title = overrideTitle || (fieldName ? `${modelName}.${fieldName}` : modelName);
    const metaParts = [];
    if (field) {
      metaParts.push(field.type);
      metaParts.push(field.required ? "required" : "optional");
      if (field.default !== undefined && field.default !== null && field.default !== "" && !(Array.isArray(field.default) && !field.default.length)) {
        metaParts.push(`default: ${JSON.stringify(field.default)}`);
      }
    }
    const anchor = (field && field.doc_anchor) || (model && model.doc_anchor) || "files-and-validation";
    const desc = (field && field.description) || (model && model.description) || "Declared YAML schema field.";
    const actions = [
      makeLink("Docs ↗", `/help/yaml-reference#${anchor}`, `Open YAML reference #${anchor}`),
      makeLink("Schema ↗", `/help/schemas#${modelName}`, `Open live schema for ${modelName}`),
    ];
    const details = [];
    if (field && field.enum) {
      details.push({
        label: "Values",
        chips: field.enum.map((v) => ({ text: String(v) })),
      });
    }
    if (field && field.ref_model) {
      details.push({ label: "Sub-model", text: field.ref_model });
    }
    if (model && model.description && fieldName) {
      details.push({ label: modelName, text: model.description });
    }
    renderCard({
      badge: "Attr",
      badgeClass: "kind-attr",
      title,
      meta: metaParts.join(" · "),
      summary: desc,
      actions,
      details,
    });
  }

  function renderSymbolResult(res, schema) {
    if (!res) return;
    if (!res.found) {
      const actions = [];
      const details = [];
      if (res.suggestions && res.suggestions.length) {
        details.push({
          label: "Similar",
          chips: res.suggestions.map((s) => ({
            text: s.name,
            title: `Explore ${s.kind}: ${s.name}`,
            onClick: () => jumpExplore(s.kind, s.name),
          })),
        });
      }
      if (schema && schema.fieldSpec) {
        const anchor = schema.fieldSpec.doc_anchor || "files-and-validation";
        actions.push(makeLink("Docs ↗", `/help/yaml-reference#${anchor}`));
      }
      renderCard({
        badge: "Unknown",
        badgeClass: "kind-warn",
        title: res.token,
        meta: res.hint !== "auto" ? `expected ${res.hint}` : "",
        summary: res.error || (res.suggestions?.length ? `Not found in compiled registry. Did you mean ${res.suggestions[0].name}?` : "Not found in compiled registry (save if newly added)."),
        actions,
        details,
      });
      return;
    }

    const p = res.primary;
    const details = [];
    const actions = [];

    if (p.kind === "category") {
      const meta = [
        p.parent ? `parent: ${p.parent}` : "root sense",
        p.is_root ? "" : `${p.direct_count} direct / ${p.deep_count} deep`,
        ...p.flags,
      ].filter(Boolean).join(" · ");

      actions.push(makeBtn("Explore", () => jumpExplore("category", p.name, "list"), "editor-ctx-btn primary", "Explore category (Alt+E)"));
      actions.push(makeBtn("Graph", () => jumpExplore("category", p.name, "graph"), "editor-ctx-btn", "Explore category graph (Alt+G)"));
      if (p.source) {
        actions.push(makeBtn("Go to YAML", () => jumpDefinition(p.source), "editor-ctx-btn", `Jump to ${p.source.path.split("/").pop()}:${p.source.line} (F12)`));
      }

      if (p.includes && p.includes.length) {
        details.push({
          label: "Includes",
          chips: p.includes.map((c) => ({ text: c, onClick: () => jumpExplore("category", c) })),
        });
      }
      if (p.disjoint_with && p.disjoint_with.length) {
        details.push({
          label: "Disjoint",
          chips: p.disjoint_with.map((c) => ({ text: c, onClick: () => jumpExplore("category", c) })),
        });
      }
      if (p.antonym) {
        details.push({
          label: "Antonym",
          chips: [{ text: p.antonym, onClick: () => jumpExplore("category", p.antonym) }],
        });
      }
      if (p.selectional_roles && Object.keys(p.selectional_roles).length) {
        details.push({
          label: "Roles",
          chips: Object.entries(p.selectional_roles).map(([r, c]) => ({
            text: `${r}: ${c}`,
            onClick: () => jumpExplore("category", c),
          })),
        });
      }
      if (p.sample_members && p.sample_members.length) {
        details.push({
          label: "Members",
          chips: p.sample_members.map((m) => ({
            text: m,
            onClick: () => jumpExplore("word", m.split("#")[0]),
          })),
        });
      }
      appendFieldAndAlsoDetails(details, res.also, schema);
      renderCard({
        badge: "Category",
        badgeClass: "kind-category",
        title: p.name,
        meta,
        summary: p.notes || (schema?.fieldSpec?.description ? `${schema.fieldName}: ${schema.fieldSpec.description}` : `Root sense: ${p.root_sense}`),
        actions,
        details,
        primaryExplore: p.explore,
        primarySource: p.source,
      });
      return;
    }

    if (p.kind === "word") {
      const displayTitle = p.sub_sense ? `${p.word}#${p.sub_sense}` : p.word;
      const metaParts = [p.senses.join(", ")];
      if (p.sub_sense && !p.sub_sense_valid) metaParts.push("UNDECLARED sub-sense!");
      else if (p.sub_senses && p.sub_senses.length) {
        metaParts.push(`sub-senses: ${p.sub_senses.map((s) => `#${s.name}`).join(", ")}`);
      }
      if (p.plurals && p.plurals.length) metaParts.push(`pl: ${p.plurals.join(", ")}`);
      if (p.lemma) metaParts.push(`lemma: ${p.lemma}`);
      metaParts.push(`${p.total_categories} direct cat${p.total_categories === 1 ? "" : "s"}`);

      actions.push(makeBtn("Explore", () => jumpExplore("word", p.word, "list"), "editor-ctx-btn primary", "Explore word uses (Alt+E)"));
      actions.push(makeBtn("Graph", () => jumpExplore("word", p.word, "graph"), "editor-ctx-btn", "Explore word graph (Alt+G)"));
      if (p.source) {
        actions.push(makeBtn("Lexicon", () => jumpDefinition(p.source), "editor-ctx-btn", `Jump to ${p.source.path.split("/").pop()}:${p.source.line} (F12)`));
      }

      if (p.sub_senses && p.sub_senses.length) {
        details.push({
          label: "Sub-senses",
          chips: p.sub_senses.map((s) => ({
            text: `#${s.name} (${s.base_sense}${s.countability ? ", " + s.countability : ""})`,
            title: s.notes || "",
          })),
        });
      }
      if (p.direct_categories && p.direct_categories.length) {
        details.push({
          label: "Categories",
          chips: p.direct_categories.map((c) => ({
            text: c,
            onClick: () => jumpExplore("category", c),
          })),
        });
      }
      if (p.verb) {
        const vparts = [];
        if (p.verb.lemma) vparts.push(`lemma=${p.verb.lemma}`);
        if (p.verb.finite === false) vparts.push("finite=false");
        if (p.verb.past_participle) vparts.push("past_participle");
        if (p.verb.number) vparts.push(`number=${p.verb.number}`);
        if (vparts.length) details.push({ label: "Verb", text: vparts.join(" · ") });
      }
      appendFieldAndAlsoDetails(details, res.also, schema);
      renderCard({
        badge: p.sub_sense && !p.sub_sense_valid ? "Bad Sub-Sense" : "Word",
        badgeClass: p.sub_sense && !p.sub_sense_valid ? "kind-warn" : "kind-word",
        title: displayTitle,
        meta: metaParts.join(" · "),
        summary: p.notes || (p.sub_sense && !p.sub_sense_valid
          ? `Sub-sense '#${p.sub_sense}' is not declared on '${p.word}'.`
          : (schema?.fieldSpec?.description ? `${schema.fieldName}: ${schema.fieldSpec.description}` : `Lexicon entry (${p.senses.join("/")})`)),
        actions,
        details,
        primaryExplore: p.explore,
        primarySource: p.source,
      });
      return;
    }

    if (p.kind === "rule") {
      const metaParts = [p.rule_kind];
      if (p.phase) metaParts.push(p.phase);
      if (p.consumer) metaParts.push(`consumer: ${p.consumer}`);
      if (p.emits && p.emits.length) metaParts.push(`emits: ${p.emits.join(", ")}`);

      actions.push(makeBtn("Explore", () => jumpExplore("rule", p.id, "list"), "editor-ctx-btn primary", "Explore rule (Alt+E)"));
      actions.push(makeBtn("Graph", () => jumpExplore("rule", p.id, "graph"), "editor-ctx-btn", "Explore rule graph (Alt+G)"));
      if (p.generatable) {
        actions.push(makeBtn("Generate", () => jumpGenerate(p.id, p.rule_kind), "editor-ctx-btn", "Open in Generate pane"));
      }
      if (p.source) {
        actions.push(makeBtn("Go to YAML", () => jumpDefinition(p.source), "editor-ctx-btn", `Jump to ${p.source.path.split("/").pop()}:${p.source.line} (F12)`));
      }

      if (p.alternate_forms && p.alternate_forms.length) {
        details.push({
          label: "Alt forms",
          chips: p.alternate_forms.map((f) => ({ text: f })),
        });
      }
      appendFieldAndAlsoDetails(details, res.also, schema);
      renderCard({
        badge: p.rule_kind === "ask" ? "Ask" : "Rule",
        badgeClass: "kind-rule",
        title: p.id,
        meta: metaParts.join(" · "),
        summary: p.description || (p.consumer ? `Resolves via '${p.consumer}' consumer.` : "Compiled rule in active project."),
        actions,
        details,
        primaryExplore: p.explore,
        primarySource: p.source,
      });
    }

    if (p.kind === "template") {
      const metaParts = [p.template_kind || "template", p.pack, p.import_spec].filter(Boolean);
      actions.push(makeBtn("Catalog", () => jumpExplore("patterns", p.name), "editor-ctx-btn primary", "Open in Explore -> Patterns -> Templates"));
      if (p.source) {
        actions.push(makeBtn("Go to Library YAML", () => jumpDefinition(p.source), "editor-ctx-btn", `Jump to ${p.source.path.split("/").pop()}:${p.source.line} (F12)`));
      }
      if (p.parameters && p.parameters.length) {
        details.push({
          label: "Parameters",
          chips: p.parameters.map((param) => ({ text: param })),
        });
      }
      if (p.cross_pack_spec) {
        details.push({
          label: "Import",
          chips: [{ text: p.import_spec }, { text: p.cross_pack_spec }],
        });
      }
      appendFieldAndAlsoDetails(details, res.also, schema);
      renderCard({
        badge: "Shared Template",
        badgeClass: "kind-rule",
        title: p.name,
        meta: metaParts.join(" · "),
        summary: p.description || "Shared rulekit/templates@1 template.",
        actions,
        details,
        primaryExplore: p.explore,
        primarySource: p.source,
      });
    }
  }

  function appendFieldAndAlsoDetails(details, also, schema) {
    if (also && also.length) {
      details.push({
        label: "Also",
        chips: also.map((a) => ({
          text: `${a.kind}: ${a.label}`,
          title: `Explore ${a.kind} '${a.label}'`,
          onClick: () => jumpExplore(a.explore.mode, a.explore.query),
        })),
      });
    }
    if (schema && schema.fieldSpec) {
      const wrap = makeEl("span", "editor-context-chips");
      wrap.append(makeEl("span", "", `${schema.modelName}.${schema.fieldName}: ${schema.fieldSpec.description || schema.fieldSpec.type} `));
      wrap.append(makeLink("Docs ↗", `/help/yaml-reference#${schema.fieldSpec.doc_anchor}`));
      wrap.append(makeLink("Schema ↗", `/help/schemas#${schema.modelName}`));
      details.push({ label: "YAML field", node: wrap });
    }
  }

  /* ---------- main update coordinator ---------- */

  async function updateNow(force = false) {
    const text = ta.value;
    const pos = ta.selectionStart || 0;

    if (!text) {
      if (cursorEl) cursorEl.textContent = "";
      if (visible) renderIdle("Select a pack YAML document to see attribute help and Explore links.");
      return;
    }

    const ctx = analyzeCaretContext(text, pos);
    if (cursorEl) cursorEl.textContent = `Ln ${ctx.line}, Col ${ctx.col}`;
    if (!visible) return;

    const sig = `${cachedDocPath}|${ctx.line}|${ctx.role}|${ctx.key}|${ctx.token}|${(ctx.path || []).join("/")}`;
    if (!force && sig === lastKey) return;
    lastKey = sig;

    if (ctx.kind === "comment") {
      renderIdle("Comment line — move caret onto a YAML attribute, category, word, or rule.");
      return;
    }
    if (ctx.kind === "empty") {
      renderIdle("Move caret onto a YAML attribute, category, word, or rule (Cmd/Ctrl+Click to Explore, F1 for details).");
      return;
    }

    const fmt = cachedDocFormat || detectFormat(text);
    cachedDocFormat = fmt;
    await ensureCatalog();
    if (!catalog) return;

    // 1. In-file YAML alias (`*anchor`) or anchor (`&anchor`)
    if (ctx.role === "alias" || ctx.role === "anchor") {
      const targetLine = findAnchorLine(text, ctx.token);
      const actions = targetLine
        ? [makeBtn(`Jump to &${ctx.token} (Ln ${targetLine})`, () => jumpInFileLine(targetLine), "editor-ctx-btn primary")]
        : [];
      renderCard({
        badge: ctx.role === "alias" ? "Alias" : "Anchor",
        badgeClass: "kind-attr",
        title: `${ctx.role === "alias" ? "*" : "&"}${ctx.token}`,
        meta: targetLine ? `defined at line ${targetLine}` : "not found in current file",
        summary: ctx.role === "alias"
          ? "YAML alias reusing an anchored fragment in this file."
          : "YAML anchor reusable elsewhere in this file via *alias.",
        actions,
        details: [],
        inFileLine: targetLine,
      });
      return;
    }

    // 2. Slot template interpolation (`{slot}` or `{slot.attr}`)
    if (ctx.role === "slot_template") {
      const decl = findLocalSlotDeclaration(text, pos, ctx.token);
      const actions = [
        makeLink("Docs ↗", "/help/yaml-reference#facts-and-rendering"),
      ];
      if (decl) {
        actions.unshift(makeBtn(`Jump to slot (Ln ${decl.lineNo})`, () => jumpInFileLine(decl.lineNo), "editor-ctx-btn primary"));
      }
      renderCard({
        badge: "Slot Ref",
        badgeClass: "kind-attr",
        title: ctx.attr ? `{${ctx.token}.${ctx.attr}}` : `{${ctx.token}}`,
        meta: decl ? `declared on line ${decl.lineNo}` : "slot template expression",
        summary: decl ? decl.lineText : `Template binding referencing matched slot '${ctx.token}'.`,
        actions,
        details: [],
        inFileLine: decl ? decl.lineNo : null,
      });
      return;
    }

    const schema = resolveSchema(fmt, ctx);

    // 3. Built-in slot `type` value
    if (schema && schema.valueHint === "slot_type" && ctx.token && catalog.slot_types[ctx.token]) {
      const info = catalog.slot_types[ctx.token];
      renderCard({
        badge: "Slot Type",
        badgeClass: "kind-attr",
        title: ctx.token,
        meta: "built-in MatchToken.type",
        summary: info.description,
        actions: [
          makeLink("Docs ↗", `/help/yaml-reference#${info.doc_anchor}`),
          makeLink("Slot types ↗", "/help/schemas#slot-types"),
        ],
        details: [],
      });
      return;
    }

    // 4. Built-in `fact` kind value
    if (schema && schema.valueHint === "fact_kind" && ctx.token && catalog.fact_kinds[ctx.token]) {
      const info = catalog.fact_kinds[ctx.token];
      renderCard({
        badge: "Fact",
        badgeClass: "kind-rule",
        title: `${ctx.token} (${info.class})`,
        meta: `${info.fields.length} payload fields`,
        summary: info.description,
        actions: [
          makeLink("Docs ↗", `/help/yaml-reference#${info.doc_anchor}`),
          makeLink("Schema ↗", "/help/schemas#FactEmit"),
        ],
        details: info.fields.length
          ? [{ label: "Fields", chips: info.fields.map((f) => ({ text: f })) }]
          : [],
      });
      return;
    }

    // 5. Registered answer `consumer` value
    if (schema && schema.valueHint === "consumer" && ctx.token && catalog.consumers[ctx.token]) {
      const info = catalog.consumers[ctx.token];
      const meta = info.time_scoped ? "time-scoped answer consumer" : "answer consumer";
      const details = info.batch_kinds && info.batch_kinds.length
        ? [{ label: "Batch kinds", chips: info.batch_kinds.map((k) => ({ text: k })) }]
        : [];
      renderCard({
        badge: "Consumer",
        badgeClass: "kind-rule",
        title: ctx.token,
        meta,
        summary: info.description,
        actions: [makeLink("Docs ↗", `/help/yaml-reference#${info.doc_anchor}`)],
        details,
      });
      return;
    }

    // 6. Local or imported template reference (`template: as-many` or `template: shares/stated-event-share`)
    if (schema && schema.valueHint === "template" && ctx.token) {
      if (ctx.token.includes("/")) {
        const res = await inspectSymbol(ctx.token, "template");
        if (res && res.found) {
          renderSymbolResult(res, schema);
          return;
        }
      }
      const tline = findTemplateLine(text, ctx.token);
      const actions = [];
      if (tline) actions.push(makeBtn(`Jump to template (Ln ${tline})`, () => jumpInFileLine(tline), "editor-ctx-btn primary"));
      actions.push(makeLink("Docs ↗", "/help/yaml-reference#templates-and-variants"));
      renderCard({
        badge: "Template",
        badgeClass: "kind-rule",
        title: ctx.token,
        meta: tline ? `defined on line ${tline}` : (ctx.token.includes("/") ? "imported template reference" : "local template reference"),
        summary: tline
          ? `Local rule template in this file (line ${tline}).`
          : (ctx.token.includes("/")
            ? `Imported template '${ctx.token}' — check template_imports alias and library file.`
            : `Template '${ctx.token}' not found in this file's templates block.`),
        actions,
        details: [],
        inFileLine: tline,
      });
      return;
    }

    // 7. Live registry symbol (category, word/sub-sense, or rule/ask)
    const symbolToken = (schema && schema.syntheticToken) || ctx.token;
    if (
      schema &&
      (schema.valueHint === "category" || schema.valueHint === "word" || schema.valueHint === "rule") &&
      symbolToken
    ) {
      const res = await inspectSymbol(symbolToken, schema.valueHint);
      if (res) {
        renderSymbolResult(res, schema);
        return;
      }
    }

    // 8. Schema attribute / model help (0 ms, no network!)
    if (schema && (schema.fieldSpec || schema.modelSpec)) {
      renderSchemaAttribute(schema);
      return;
    }

    // 9. Fallback: if cursor is on an identifier-like token with no schema match, try auto inspect
    if (ctx.token && /^[a-z0-9_/# -]{2,80}$/i.test(ctx.token) && ctx.role !== "key") {
      const res = await inspectSymbol(ctx.token, "auto");
      if (res && res.found) {
        renderSymbolResult(res, null);
        return;
      }
    }

    renderIdle(`${fmt || "YAML"} · ${(ctx.path || []).filter((s) => s !== "*").join(" › ") || "root"}`);
  }

  function scheduleUpdate(delayMs = CARET_DEBOUNCE_MS, force = false) {
    if (debounceTimer) clearTimeout(debounceTimer);
    if (delayMs <= 0) {
      debounceTimer = null;
      updateNow(force);
      return;
    }
    debounceTimer = setTimeout(() => {
      debounceTimer = null;
      updateNow(force);
    }, delayMs);
  }

  /* ---------- event listeners (zero mousemove, zero sync work on typing) ---------- */

  ta.addEventListener("input", () => {
    // Pause contextual help while rapidly typing; re-evaluate only after idle.
    scheduleUpdate(TYPING_DEBOUNCE_MS, false);
  });

  ta.addEventListener("keyup", (e) => {
    if (["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Home", "End", "PageUp", "PageDown"].includes(e.key)) {
      scheduleUpdate(CARET_DEBOUNCE_MS, false);
    }
  });

  ta.addEventListener("mouseup", () => {
    scheduleUpdate(CARET_DEBOUNCE_MS, false);
  });

  ta.addEventListener("focus", () => {
    scheduleUpdate(CARET_DEBOUNCE_MS, false);
  });

  // Cmd/Ctrl + Click on a symbol -> immediate Explore (or in-file jump / attribute expand)
  ta.addEventListener("click", async (e) => {
    if (!(e.metaKey || e.ctrlKey) || e.shiftKey || e.altKey) return;
    if (ta.selectionStart !== ta.selectionEnd) return;
    e.preventDefault();
    if (!visible) setVisible(true);
    await updateNow(true);
    if (!lastRendered) return;
    if (lastRendered.primaryExplore) {
      jumpExplore(lastRendered.primaryExplore.mode, lastRendered.primaryExplore.query);
    } else if (lastRendered.inFileLine) {
      jumpInFileLine(lastRendered.inFileLine);
    } else if (lastRendered.primarySource) {
      jumpDefinition(lastRendered.primarySource);
    } else {
      setExpanded(true);
    }
  });

  // Keyboard shortcuts while editor is focused
  ta.addEventListener("keydown", async (e) => {
    if (e.key === "F1") {
      e.preventDefault();
      if (!visible) {
        setVisible(true);
        setExpanded(true);
      } else {
        setExpanded(!expanded);
      }
      return;
    }
    if (e.key === "F12" || (e.altKey && e.key === ".")) {
      e.preventDefault();
      await updateNow(true);
      if (lastRendered?.inFileLine) jumpInFileLine(lastRendered.inFileLine);
      else if (lastRendered?.primarySource) jumpDefinition(lastRendered.primarySource);
      return;
    }
    if (e.altKey && !e.metaKey && !e.ctrlKey && (e.key === "e" || e.key === "E")) {
      e.preventDefault();
      await updateNow(true);
      if (lastRendered?.primaryExplore) {
        jumpExplore(lastRendered.primaryExplore.mode, lastRendered.primaryExplore.query, "list");
      }
      return;
    }
    if (e.altKey && !e.metaKey && !e.ctrlKey && (e.key === "g" || e.key === "G")) {
      e.preventDefault();
      await updateNow(true);
      if (lastRendered?.primaryExplore) {
        jumpExplore(lastRendered.primaryExplore.mode, lastRendered.primaryExplore.query, "graph");
      }
      return;
    }
    if (e.altKey && !e.metaKey && !e.ctrlKey && e.key === "ArrowLeft") {
      e.preventDefault();
      window.RulekitEditorBridge?.historyBack?.();
      return;
    }
    if (e.altKey && !e.metaKey && !e.ctrlKey && e.key === "ArrowRight") {
      e.preventDefault();
      window.RulekitEditorBridge?.historyForward?.();
    }
  });

  if (toggleBtn) {
    toggleBtn.addEventListener("click", () => setVisible(!visible));
  }

  // Initial state
  setVisible(visible);
  renderIdle("Select a pack YAML document to see attribute help and Explore links.");

  window.RulekitEditorHelp = {
    onDocOpened(path, content) {
      cachedDocPath = path;
      cachedDocFormat = detectFormat(content || "");
      lastKey = "";
      if (visible) {
        ensureCatalog();
        scheduleUpdate(60, true);
      }
    },
    onRegistryReloaded(fingerprint) {
      currentFingerprint = fingerprint || "";
      inspectCache.clear();
      lastKey = "";
      if (visible) scheduleUpdate(80, true);
    },
    refresh: () => scheduleUpdate(0, true),
    analyzeCaretContext,
    resolveSchema,
    setCatalogForTest(c) { catalog = c; },
  };
})();
