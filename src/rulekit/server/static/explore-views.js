// Static Explore visual lenses:
//   - View 4: Selectional-Role & Compatibility Matrices (Explore -> Categories)
//   - View 5: Lexical Sense Prism (Explore -> Word uses)
(() => {
  const esc = (v) => String(v ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");

  const TABLE_LABELS = {
    selectional_roles: "Selectional Roles",
    measure_holder_compatibility: "Measure × Holder",
    partitive_measure_compatibility: "Partitive × Substance",
    attribute_compatibility: "Attribute × Noun",
    adverb_verb_compatibility: "Adverb × Verb",
  };

  /* ======================================================================== */
  /* VIEW 4: SELECTIONAL-ROLE & COMPATIBILITY MATRICES                        */
  /* ======================================================================== */
  const mxState = {
    table: "selectional_roles",
    role: "theme",
    scope: "subtree",
    includeSharedCols: false,
    pinRow: "",
    pinCol: "",
    context: "",
    selKey: "0:0",
    seq: 0,
  };

  const SCOPE_LABELS = [
    ["exact", "Exact (0 hops)"],
    ["family", "1-hop family"],
    ["subtree", "Full subtree"],
  ];

  const ORIGIN_TAGS = {
    query: ["query", "accent"],
    descendant: ["subtype", "ok"],
    ancestor: ["ancestor", "purple"],
    included: ["included", "purple"],
    union: ["union", "purple"],
    shared_col: ["shared col", "warn"],
  };

  async function mountMatrix(container, opts = {}) {
    const seq = ++mxState.seq;
    const query = (opts.query || "").trim();
    const context = JSON.stringify([query, mxState.table, mxState.role]);
    if (mxState.context !== context) {
      mxState.context = context;
      mxState.pinRow = mxState.pinCol = "";
      mxState.selKey = "0:0";
    }

    container.replaceChildren();
    const loading = document.createElement("div");
    loading.className = "vis-empty";
    loading.textContent = "Loading compatibility matrix…";
    container.append(loading);

    const params = new URLSearchParams({
      table: mxState.table,
      q: query,
      scope: mxState.scope,
      include_shared_cols: String(mxState.includeSharedCols),
      limit: "24",
    });
    if (mxState.table === "selectional_roles" && mxState.role) {
      params.set("role", mxState.role);
    }
    if (mxState.pinRow) params.set("pin_row", mxState.pinRow);
    if (mxState.pinCol) params.set("pin_col", mxState.pinCol);

    let payload;
    try {
      payload = await api("GET", "/api/explore/matrix?" + params);
      if (seq !== mxState.seq) return;
      if (payload.detail) throw new Error(typeof payload.detail === "string" ? payload.detail : "Failed to load matrix.");
    } catch (err) {
      if (seq !== mxState.seq) return;
      container.replaceChildren();
      const box = document.createElement("div");
      box.className = "vis-empty";
      box.textContent = err.message || "Failed to load matrix.";
      container.append(box);
      return;
    }

    if (payload.active_role) mxState.role = payload.active_role;
    renderMatrix(container, payload, opts);
  }

  function renderMatrix(container, payload, opts) {
    container.replaceChildren();
    const panel = document.createElement("div");
    panel.className = "vis-panel";

    // Table switcher bar
    const topBar = document.createElement("div");
    topBar.className = "vis-toolbar";
    const tPills = document.createElement("div");
    tPills.className = "vis-pill-row";
    for (const tname of payload.tables || Object.keys(TABLE_LABELS)) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = `vis-pill${payload.table === tname ? " on" : ""}`;
      b.textContent = TABLE_LABELS[tname] || tname;
      b.onclick = () => {
        mxState.table = tname;
        mxState.selKey = "0:0";
        mountMatrix(container, opts);
      };
      tPills.append(b);
    }
    topBar.append(tPills);

    const legend = document.createElement("div");
    legend.className = "vis-legend";
    legend.innerHTML = `
      <span><i class="vis-dot dot-green"></i> ✓ Declared</span>
      <span><i class="vis-dot dot-accent"></i> ↑ Inherited</span>
      <span><i class="vis-dot dot-red"></i> ⊥ Disjoint</span>
      ${payload.active_role ? '<span>∩ Shared members</span><span>× Outside frame</span><span title="Applies only when a rule names this family in verb_roles_compatible.frame_categories">* Explicit-frame-only</span><a class="editor-help" href="/help/selectional-frames" target="_blank" rel="noopener">Frames guide ↗</a>' : '<span>· No licence</span>'}
    `;
    topBar.append(legend);
    panel.append(topBar);

    // Role selector bar for selectional_roles
    if (payload.available_roles && payload.available_roles.length) {
      const rBar = document.createElement("div");
      rBar.className = "vis-pill-row";
      const lbl = document.createElement("span");
      lbl.className = "dim";
      lbl.style.fontSize = "0.7rem";
      lbl.textContent = "Semantic role:";
      rBar.append(lbl);
      for (const rname of payload.available_roles) {
        const rb = document.createElement("button");
        rb.type = "button";
        rb.className = `vis-pill${payload.active_role === rname ? " on" : ""}`;
        rb.textContent = rname;
        rb.onclick = () => {
          mxState.role = rname;
          mxState.selKey = "0:0";
          mountMatrix(container, opts);
        };
        rBar.append(rb);
      }
      panel.append(rBar);
    }

    // Taxonomy scope + shared-column sibling controls
    const scopeBar = document.createElement("div");
    scopeBar.className = "vis-toolbar";
    const sLeft = document.createElement("div");
    sLeft.className = "vis-pill-row";
    const sLbl = document.createElement("span");
    sLbl.className = "dim";
    sLbl.style.fontSize = "0.7rem";
    sLbl.textContent = "Taxonomy scope:";
    sLeft.append(sLbl);
    for (const [val, label] of SCOPE_LABELS) {
      const sb = document.createElement("button");
      sb.type = "button";
      sb.className = `vis-pill${mxState.scope === val ? " on" : ""}`;
      sb.textContent = label;
      sb.onclick = () => {
        mxState.scope = val;
        mxState.selKey = "0:0";
        mountMatrix(container, opts);
      };
      sLeft.append(sb);
    }
    scopeBar.append(sLeft);

    const shareBtn = document.createElement("button");
    shareBtn.type = "button";
    shareBtn.className = `vis-pill${mxState.includeSharedCols ? " on" : ""}`;
    shareBtn.setAttribute("aria-pressed", String(mxState.includeSharedCols));
    shareBtn.textContent = mxState.includeSharedCols
      ? "✓ Including rows sharing columns"
      : "+ Include rows sharing columns";
    shareBtn.onclick = () => {
      mxState.includeSharedCols = !mxState.includeSharedCols;
      mxState.selKey = "0:0";
      mountMatrix(container, opts);
    };
    scopeBar.append(shareBtn);
    panel.append(scopeBar);

    const pins = document.createElement("div");
    pins.className = "vis-pill-row mx-pins";
    for (const [label, key, choices, outside] of [
      ["Pin row", "pinRow", payload.row_options, payload.outside_rows],
      ["Pin target", "pinCol", payload.col_options, payload.outside_cols],
    ]) {
      const field = document.createElement("label");
      const select = document.createElement("select");
      field.append(label, select);
      select.add(new Option("Automatic", ""));
      const filtered = new Set(outside);
      for (const off of [false, true]) {
        const group = document.createElement("optgroup");
        group.label = off ? "Outside filter" : "Matching filter";
        for (const name of choices) {
          if (filtered.has(name) === off) group.append(new Option(name, name));
        }
        if (group.childElementCount) select.append(group);
      }
      select.value = mxState[key];
      select.onchange = () => {
        mxState[key] = select.value;
        mxState.selKey = "0:0";
        mountMatrix(container, opts);
      };
      pins.append(field);
    }
    panel.append(pins);

    const meta = document.createElement("div");
    meta.className = "dim";
    meta.style.fontSize = "0.72rem";
    const modeDesc = payload.match_mode === "taxonomy"
      ? `taxonomy ${payload.scope} for “${payload.query}”`
      : (payload.match_mode === "substring" ? `substring match “${payload.query}”` : "all rows (type in Category search above to focus)");
    const outsidePins = [payload.outside_rows.includes(payload.pin_row) && payload.pin_row,
      payload.outside_cols.includes(payload.pin_col) && payload.pin_col].filter(Boolean);
    meta.textContent = `${payload.title} · showing ${payload.rows.length} of ${payload.total_rows} rows × ${payload.cols.length} of ${payload.total_cols} targets · ${modeDesc}`
      + (outsidePins.length ? ` · pinned outside filter: ${outsidePins.join(", ")}` : "");
    panel.append(meta);

    if (!payload.rows.length || !payload.cols.length) {
      const empty = document.createElement("div");
      empty.className = "vis-empty";
      empty.textContent = payload.match_mode === "taxonomy" && payload.scope === "exact"
        ? `No direct declarations on “${payload.query}” in ${payload.title} — try “1-hop family” or “Full subtree” above.`
        : "No licensed pairs match the current filter in this table.";
      panel.append(empty);
      container.append(panel);
      return;
    }

    // Matrix table
    const wrap = document.createElement("div");
    wrap.className = "mx-table-wrap";
    const table = document.createElement("table");
    table.className = "mx-table";

    const thead = document.createElement("thead");
    const htr = document.createElement("tr");
    const th0 = document.createElement("th");
    th0.className = "mx-corner";
    th0.textContent = `${payload.row_header} \\ ${payload.col_header}`;
    htr.append(th0);
    for (const col of payload.cols) {
      const th = document.createElement("th");
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "mx-hdr-btn mono";
      btn.textContent = col.category;
      btn.title = col.samples?.length ? `Members: ${col.samples.join(", ")}` : col.category;
      if (opts.onExploreCategory) btn.onclick = () => opts.onExploreCategory(col.category);
      th.append(btn);
      htr.append(th);
    }
    thead.append(htr);
    table.append(thead);

    const tbody = document.createElement("tbody");
    payload.rows.forEach((row, ri) => {
      const tr = document.createElement("tr");
      const rth = document.createElement("th");
      rth.className = "mx-row-hdr";
      const rbtn = document.createElement("button");
      rbtn.type = "button";
      rbtn.className = "mx-hdr-btn mono";
      rbtn.textContent = row.category;
      rbtn.title = row.samples?.length ? `Members: ${row.samples.join(", ")}` : row.category;
      if (opts.onExploreCategory) rbtn.onclick = () => opts.onExploreCategory(row.category);
      const rWrap = document.createElement("div");
      rWrap.className = "mx-row-label";
      rWrap.append(rbtn);
      const oTag = ORIGIN_TAGS[row.origin];
      if (oTag) {
        const badge = document.createElement("span");
        badge.className = `mx-origin-tag vis-status-pill ${oTag[1]}`;
        badge.textContent = oTag[0];
        rWrap.append(badge);
      }
      rth.append(rWrap);
      tr.append(rth);

      row.cells.forEach((cell, ci) => {
        const td = document.createElement("td");
        const key = `${ri}:${ci}`;
        const cb = document.createElement("button");
        cb.type = "button";
        cb.className = `mx-cell st-${cell.status}${mxState.selKey === key ? " sel" : ""}`;
        cb.textContent = ({declared: "✓", inherited: "↑", disjoint: "⊥", overlap: "∩", outside: "×"})[cell.status] || "·";
        if (cell.explicit_only) cb.textContent += "*";
        cb.title = `${row.category} × ${cell.col}: ${cell.note}`;
        cb.setAttribute("aria-label", cb.title);
        cb.onclick = () => {
          mxState.selKey = key;
          renderMatrix(container, payload, opts);
        };
        td.append(cb);
        tr.append(td);
      });
      tbody.append(tr);
    });
    table.append(tbody);
    wrap.append(table);
    panel.append(wrap);

    // Selected cell inspector
    const [riRaw, ciRaw] = mxState.selKey.split(":").map(Number);
    const ri = Number.isInteger(riRaw) && payload.rows[riRaw] ? riRaw : 0;
    const row = payload.rows[ri];
    const ci = Number.isInteger(ciRaw) && row.cells[ciRaw] ? ciRaw : 0;
    const cell = row.cells[ci];

    const detail = document.createElement("div");
    detail.className = "vis-detail";
    const dHead = document.createElement("div");
    dHead.className = "vis-detail-head";
    const dTitle = document.createElement("span");
    dTitle.className = "mono vis-detail-title";
    dTitle.textContent = `${row.category} × ${cell.col}`;
    dHead.append(dTitle);

    const dActs = document.createElement("div");
    dActs.className = "vis-detail-actions";
    const stPill = document.createElement("span");
    const stClass = cell.status === "declared" ? "ok" : (cell.status === "inherited" ? "accent" : (cell.status === "disjoint" ? "bad" : "warn"));
    stPill.className = `vis-status-pill ${stClass}`;
    stPill.textContent = cell.status.toUpperCase();
    dActs.append(stPill);
    if (cell.source && opts.onOpenSource) {
      const yb = document.createElement("button");
      yb.type = "button";
      yb.textContent = "Open YAML";
      yb.onclick = () => opts.onOpenSource(cell.source);
      dActs.append(yb);
    }
    if (cell.superseded?.source && opts.onOpenSource) {
      const parent = document.createElement("button");
      parent.type = "button";
      parent.textContent = "Open parent YAML";
      parent.onclick = () => opts.onOpenSource(cell.superseded.source);
      dActs.append(parent);
    }
    dHead.append(dActs);
    detail.append(dHead);

    const dBody = document.createElement("div");
    dBody.className = "vis-detail-body";
    dBody.textContent = cell.note;
    detail.append(dBody);

    if ((cell.row_samples || []).length || (cell.col_samples || []).length) {
      const sampleRow = document.createElement("div");
      sampleRow.className = "vis-chip-row";
      if ((cell.row_samples || []).length) {
        const s1 = document.createElement("span");
        s1.className = "vis-slot-chip mono";
        s1.textContent = `${row.category}: ${cell.row_samples.join(", ")}`;
        sampleRow.append(s1);
      }
      if ((cell.col_samples || []).length) {
        const s2 = document.createElement("span");
        s2.className = "vis-slot-chip mono";
        s2.textContent = `${cell.col}: ${cell.col_samples.join(", ")}`;
        sampleRow.append(s2);
      }
      detail.append(sampleRow);
    }
    panel.append(detail);
    container.append(panel);
  }

  /* ======================================================================== */
  /* VIEW 5: LEXICAL SENSE PRISM                                              */
  /* ======================================================================== */
  let prismSeq = 0;

  async function mountSensePrism(container, opts = {}) {
    const seq = ++prismSeq;
    const word = (opts.word || "").trim();
    if (!word) return;

    container.replaceChildren();
    const loading = document.createElement("div");
    loading.className = "vis-empty";
    loading.textContent = `Building Lexical Sense Prism for “${word}”…`;
    container.append(loading);

    const params = new URLSearchParams({
      word,
      reference_year: String(new Date().getFullYear()),
    });
    let payload;
    try {
      payload = await api("GET", "/api/explore/prism?" + params);
      if (seq !== prismSeq) return;
      if (payload.detail) throw new Error(typeof payload.detail === "string" ? payload.detail : "Failed to load sense prism.");
    } catch (err) {
      if (seq !== prismSeq) return;
      container.replaceChildren();
      const box = document.createElement("div");
      box.className = "vis-empty";
      box.textContent = err.message || "Failed to load sense prism.";
      container.append(box);
      return;
    }

    renderSensePrism(container, payload, opts);
  }

  function renderSensePrism(container, payload, opts) {
    container.replaceChildren();
    const panel = document.createElement("div");
    panel.className = "vis-panel";

    const head = document.createElement("div");
    head.className = "vis-toolbar";
    const hLeft = document.createElement("div");
    hLeft.className = "vis-pill-row";
    const wordBadge = document.createElement("span");
    wordBadge.className = "mono vis-detail-title";
    wordBadge.style.fontSize = "0.95rem";
    wordBadge.textContent = payload.word;
    const statusPill = document.createElement("span");
    statusPill.className = `vis-status-pill ${payload.known ? "ok" : "warn"}`;
    statusPill.textContent = payload.known
      ? `${payload.branches.length} sense branch${payload.branches.length === 1 ? "" : "es"}`
      : "Unknown in lexicon";
    hLeft.append(wordBadge, statusPill);
    if (payload.is_literal) {
      const lp = document.createElement("span");
      lp.className = "vis-status-pill purple";
      lp.textContent = "Rule Literal";
      hLeft.append(lp);
    }
    head.append(hLeft);
    panel.append(head);

    if (!payload.known) {
      const empty = document.createElement("div");
      empty.className = "vis-empty";
      empty.textContent = `“${payload.word}” has no declared lexicon entry in the loaded packs.`;
      panel.append(empty);
      container.append(panel);
      return;
    }

    const layout = document.createElement("div");
    layout.className = "prism-grid";

    // Column 1: Surface Morphology
    const col1 = document.createElement("div");
    col1.className = "prism-col";
    col1.innerHTML = `<div class="pane-title" style="margin:0;">1 · Surface Morphology</div>`;
    for (const f of payload.forms || []) {
      const item = document.createElement("div");
      item.className = "prism-form-card";
      const top = document.createElement("div");
      top.className = "vis-detail-head";
      const surf = document.createElement("strong");
      surf.className = "mono";
      surf.textContent = f.surface;
      top.append(surf);
      if (f.source && opts.onOpenSource) {
        const yb = document.createElement("button");
        yb.type = "button";
        yb.textContent = "YAML";
        yb.onclick = () => opts.onOpenSource(f.source);
        top.append(yb);
      }
      const sub = document.createElement("div");
      sub.className = "dim";
      sub.style.fontSize = "0.7rem";
      sub.textContent = f.morphology;
      item.append(top, sub);
      col1.append(item);
    }
    layout.append(col1);

    // Column 2 & 3: Branching Senses -> Disambiguating Rules
    const col2 = document.createElement("div");
    col2.className = "prism-branches";
    for (const b of payload.branches || []) {
      const card = document.createElement("div");
      card.className = "prism-branch-card";

      const left = document.createElement("div");
      left.className = "prism-branch-left";
      const bHead = document.createElement("div");
      bHead.className = "vis-detail-head";
      const bTag = document.createElement("span");
      bTag.className = "mono prism-tag";
      bTag.textContent = b.tag;
      const bKind = document.createElement("span");
      bKind.className = `vis-status-pill ${b.kind === "sub_sense" ? "ok" : "accent"}`;
      bKind.textContent = [b.base_sense, b.countability, b.number].filter(Boolean).join(" · ");
      bHead.append(bTag, bKind);
      left.append(bHead);

      if (b.notes) {
        const note = document.createElement("div");
        note.className = "vis-detail-body";
        note.style.fontSize = "0.78rem";
        note.textContent = b.notes;
        left.append(note);
      }

      const catRow = document.createElement("div");
      catRow.className = "vis-chip-row";
      for (const c of b.categories || []) {
        const cb = document.createElement("button");
        cb.type = "button";
        cb.className = "vis-slot-chip mono";
        cb.textContent = c;
        if (opts.onExploreCategory) cb.onclick = () => opts.onExploreCategory(c);
        catRow.append(cb);
      }
      left.append(catRow);

      if ((b.disjoint_with || []).length) {
        const dRow = document.createElement("div");
        dRow.className = "vis-chip-row";
        for (const d of b.disjoint_with) {
          const dp = document.createElement("span");
          dp.className = "vis-status-pill bad mono";
          dp.textContent = `⊥ ${d}`;
          dRow.append(dp);
        }
        left.append(dRow);
      }

      const right = document.createElement("div");
      right.className = "prism-branch-right";
      const rTitle = document.createElement("div");
      rTitle.className = "pane-title";
      rTitle.style.margin = "0";
      rTitle.textContent = `Disambiguating & Matching Rules (${(b.rules || []).length})`;
      right.append(rTitle);

      if ((b.rules || []).length) {
        for (const r of b.rules) {
          const rRow = document.createElement("div");
          rRow.className = "prism-rule-row";
          const rb = document.createElement("button");
          rb.type = "button";
          rb.className = "prism-rule-link mono";
          rb.textContent = r.rule_id;
          rb.title = "Open in Rule Blueprint";
          if (opts.onOpenBlueprint) rb.onclick = () => opts.onOpenBlueprint(r.rule_id);
          rRow.append(rb);
          if (r.disambiguates) {
            const dp = document.createElement("span");
            dp.className = "vis-status-pill purple";
            dp.textContent = "disambiguates";
            rRow.append(dp);
          }
          if (r.source && opts.onOpenSource) {
            const yb = document.createElement("button");
            yb.type = "button";
            yb.textContent = "YAML";
            yb.onclick = () => opts.onOpenSource(r.source);
            rRow.append(yb);
          }
          right.append(rRow);
        }
      } else {
        const none = document.createElement("div");
        none.className = "dim";
        none.style.fontSize = "0.72rem";
        none.textContent = "No direct focused rules indexed for this branch.";
        right.append(none);
      }

      card.append(left, right);
      col2.append(card);
    }
    layout.append(col2);
    panel.append(layout);
    container.append(panel);
  }

  window.RulekitExploreViews = {
    mountMatrix,
    mountSensePrism,
  };
})();
