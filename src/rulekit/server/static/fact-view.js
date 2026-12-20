// Shared structured Fact / Evidence Card renderer used across the entire Designer:
//   - Reading Trace (Facts)
//   - Span Chart (Selected emitted fact detail)
//   - Proof & Summary (Fact derivation summary + Proof step evidence)
//   - Provenance DAG (Focused fact node detail)
//   - Semantic Field
//   - Generate (Surviving facts)
(() => {
  const PRIORITY_KEYS = [
    "entity", "subject", "standard", "recipient", "owner", "holder",
    "measure", "part", "whole", "item", "collection", "member",
    "value", "fraction", "ratio", "factor", "offset", "rate", "price", "percent",
    "verb", "acquisition", "action", "predicate", "attribute", "qualifier",
    "sign", "polarity", "time", "period", "unit", "site", "label",
  ];
  const PRIORITY_RANK = new Map(PRIORITY_KEYS.map((k, i) => [k, i]));

  const ZERO_DEFAULT_KEYS = new Set([
    "per_member", "content_count", "subtotal", "offset",
    "standard_offset", "subject_offset", "recipient_count",
  ]);
  const INTERNAL_KEYS = new Set(["position"]);

  function cleanNumber(v) {
    if (typeof v !== "number" || !Number.isFinite(v)) return String(v);
    if (Number.isInteger(v)) return String(v);
    return Number(v.toFixed(6)).toString();
  }

  function formatRefObject(obj) {
    if (!obj || typeof obj !== "object") return String(obj ?? "");
    if (Array.isArray(obj)) {
      return obj.map((item) => (item && typeof item === "object" ? formatRefObject(item) : String(item))).join(", ");
    }
    const label = obj.surface || obj.canonical || obj.lemma || obj.key || obj.name || obj.entity || "";
    const meta = [];
    if (obj.sentence !== undefined && obj.sentence !== null) meta.push(`s${obj.sentence + 1}`);
    if (obj.resolved === true) meta.push("resolved");
    else if (obj.resolved === false) meta.push("unresolved");
    if (obj.kind) meta.push(String(obj.kind));
    if (label) return meta.length ? `${label} (${meta.join(", ")})` : String(label);
    return Object.entries(obj)
      .filter(([, v]) => v !== null && v !== undefined && v !== "")
      .map(([k, v]) => `${k}=${v && typeof v === "object" ? formatRefObject(v) : v}`)
      .join(", ") || "{}";
  }

  function formatValue(key, raw, exactFields) {
    if (exactFields && exactFields[key] !== undefined && exactFields[key] !== null) {
      return String(exactFields[key]);
    }
    if (raw === null || raw === undefined) return "—";
    if (typeof raw === "number") {
      if (key === "offset" && raw > 0) return `+${cleanNumber(raw)}`;
      if (key === "sign" && raw > 0) return `+${cleanNumber(raw)}`;
      return cleanNumber(raw);
    }
    if (typeof raw === "boolean") return raw ? "true" : "false";
    if (typeof raw === "object") return formatRefObject(raw);
    return String(raw);
  }

  function isEmptyOrDefault(key, raw, allFields) {
    if (raw === null || raw === undefined) return true;
    if (typeof raw === "string" && raw.trim() === "") return true;
    if (Array.isArray(raw) && raw.length === 0) return true;
    if (typeof raw === "object" && !Array.isArray(raw) && Object.keys(raw).length === 0) return true;
    if (key.endsWith("_ref") || INTERNAL_KEYS.has(key)) return true;
    if (key === "polarity" && raw === true) return true;
    if (key === "factor" && raw === 1 && allFields && allFields.offset) return true;
    if (ZERO_DEFAULT_KEYS.has(key) && raw === 0) return true;
    return false;
  }

  function partitionFields(fact) {
    const fields = fact?.fields || {};
    const exact = fact?.exact_fields || {};
    let subKind = null;
    const primary = [];
    const hidden = [];

    for (const [k, v] of Object.entries(fields)) {
      if (k === "kind" && typeof v === "string" && v.trim()) {
        subKind = v.trim();
        continue;
      }
      const formatted = formatValue(k, v, exact);
      if (isEmptyOrDefault(k, v, fields)) {
        // Only expose hidden entries that carry some info (refs, non-empty defaults, or zero-defaults)
        hidden.push({ key: k, raw: v, display: formatted === "" ? "∅" : formatted, isRef: k.endsWith("_ref") });
      } else {
        primary.push({
          key: k,
          raw: v,
          display: formatted,
          accent: k === "value" || k === "fraction" || k === "offset" || k === "factor" || k === "rate" || k === "price",
        });
      }
    }

    primary.sort((a, b) => {
      const ra = PRIORITY_RANK.has(a.key) ? PRIORITY_RANK.get(a.key) : 999;
      const rb = PRIORITY_RANK.has(b.key) ? PRIORITY_RANK.get(b.key) : 999;
      return ra - rb || a.key.localeCompare(b.key);
    });
    return { subKind, primary, hidden };
  }

  function summarizeFact(fact, maxFields = 5) {
    if (!fact) return "";
    const { subKind, primary } = partitionFields(fact);
    const pieces = [];
    if (subKind) pieces.push(subKind);
    for (const item of primary.slice(0, maxFields)) {
      pieces.push(`${item.key}=${item.display}`);
    }
    return `${fact.type || "Fact"}(${pieces.join(", ")})`;
  }

  function renderFactCard(fact, options = {}) {
    const {
      compact = false,
      indexLabel = null,
      showSource = true,
      onOpenSource = null,
      onOpenBlueprint = null,
      extraClass = "",
      extraNodes = [],
    } = options;

    const { subKind, primary, hidden } = partitionFields(fact);
    const card = document.createElement("div");
    card.className = `fv-card${compact ? " fv-compact" : ""}${fact.role ? ` fv-role-${fact.role}` : ""}${extraClass ? ` ${extraClass}` : ""}`;
    if (fact.id) card.dataset.factId = fact.id;

    // Header row
    const head = document.createElement("div");
    head.className = "fv-head";

    const headLeft = document.createElement("div");
    headLeft.className = "fv-head-left";
    if (indexLabel) {
      const idxEl = document.createElement("span");
      idxEl.className = "fv-index mono";
      idxEl.textContent = indexLabel;
      headLeft.append(idxEl);
    }
    const typeEl = document.createElement("span");
    typeEl.className = "fv-type mono";
    typeEl.textContent = fact.type || "Fact";
    headLeft.append(typeEl);

    if (subKind) {
      const kindEl = document.createElement("span");
      kindEl.className = "fv-kind mono";
      kindEl.textContent = subKind;
      headLeft.append(kindEl);
    }
    if (fact.role) {
      const roleEl = document.createElement("span");
      roleEl.className = `fv-role fv-role-badge-${fact.role}`;
      roleEl.textContent = fact.role;
      headLeft.append(roleEl);
    }
    if (fact.scope === "question-assumption") {
      const scEl = document.createElement("span");
      scEl.className = "fv-kind";
      scEl.textContent = "assumption";
      headLeft.append(scEl);
    }
    head.append(headLeft);

    if (showSource || onOpenSource || onOpenBlueprint) {
      const headRight = document.createElement("div");
      headRight.className = "fv-head-right";
      if (showSource && fact.source) {
        const srcEl = document.createElement("span");
        srcEl.className = "fv-source mono dim";
        const sentLabel = (fact.sentence !== undefined && fact.sentence !== null && fact.sentence >= 0)
          ? ` · S${fact.sentence + 1}`
          : "";
        srcEl.textContent = `${fact.source}${sentLabel}`;
        headRight.append(srcEl);
      }
      if (onOpenBlueprint && fact.source && fact.source.includes("/") && !fact.source.startsWith("synth/")) {
        const bpBtn = document.createElement("button");
        bpBtn.type = "button";
        bpBtn.className = "fv-action-btn";
        bpBtn.textContent = "Blueprint →";
        bpBtn.onclick = () => onOpenBlueprint(fact.source, fact.sentence ?? 0);
        headRight.append(bpBtn);
      }
      if (fact.source_ref && onOpenSource) {
        const yBtn = document.createElement("button");
        yBtn.type = "button";
        yBtn.className = "fv-action-btn";
        yBtn.textContent = "Open YAML";
        yBtn.onclick = () => onOpenSource(fact.source_ref);
        headRight.append(yBtn);
      }
      if (headRight.childNodes.length) head.append(headRight);
    }
    card.append(head);

    // Structured key -> value evidence grid
    if (primary.length) {
      const grid = document.createElement("dl");
      grid.className = "fv-grid";
      for (const item of primary) {
        const cell = document.createElement("div");
        cell.className = `fv-kv${item.accent ? " fv-kv-accent" : ""}`;
        const dt = document.createElement("dt");
        dt.textContent = item.key.replaceAll("_", " ");
        const dd = document.createElement("dd");
        dd.className = "mono";
        dd.textContent = item.display;
        cell.append(dt, dd);
        grid.append(cell);
      }
      card.append(grid);
    } else {
      const empty = document.createElement("div");
      empty.className = "dim mono";
      empty.style.fontSize = "0.7rem";
      empty.textContent = "(no non-default payload fields)";
      card.append(empty);
    }

    // Optional elapsed time attribution (matches app.js appendElapsedTime cleanly)
    const delay = fact.attribution?.elapsed_time;
    if (delay) {
      const loc = ([s, t]) => `S${s + 1}, token ${t + 1}`;
      const cands = (delay.candidates || []).map(loc);
      const ref = delay.anchor ? `from ${loc(delay.anchor)}`
        : cands.length ? `possible ref: ${cands.join(" or ")}` : "reference unspecified";
      const elp = document.createElement("div");
      elp.className = "fv-note";
      elp.textContent = `Elapsed: “${delay.phrase}” · ${delay.precision} · ${ref}`;
      card.append(elp);
    }

    // Collapsible disclosure for suppressed defaults & internal *_ref metadata
    if (hidden.length && !compact) {
      const det = document.createElement("details");
      det.className = "fv-hidden-details";
      const sum = document.createElement("summary");
      const refCount = hidden.filter((h) => h.isRef).length;
      const defCount = hidden.length - refCount;
      const parts = [];
      if (refCount) parts.push(`${refCount} ref${refCount === 1 ? "" : "s"}`);
      if (defCount) parts.push(`${defCount} default/empty`);
      sum.textContent = `${parts.join(" · ")}`;
      det.append(sum);

      const hGrid = document.createElement("dl");
      hGrid.className = "fv-grid fv-grid-muted";
      for (const h of hidden) {
        const cell = document.createElement("div");
        cell.className = "fv-kv fv-kv-muted";
        const dt = document.createElement("dt");
        dt.textContent = h.key;
        const dd = document.createElement("dd");
        dd.className = "mono";
        dd.textContent = h.display;
        cell.append(dt, dd);
        hGrid.append(cell);
      }
      det.append(hGrid);
      card.append(det);
    }

    for (const extra of extraNodes) {
      if (extra) card.append(extra);
    }
    return card;
  }

  function renderFieldsSummary(fields, exactFields = null) {
    const { subKind, primary } = partitionFields({ fields, exact_fields: exactFields });
    const parts = [];
    if (subKind) parts.push(subKind);
    for (const item of primary) parts.push(`${item.key}=${item.display}`);
    return parts.join(" · ");
  }

  window.RulekitFactView = {
    renderFactCard,
    summarizeFact,
    renderFieldsSummary,
    formatValue,
    partitionFields,
  };
})();
