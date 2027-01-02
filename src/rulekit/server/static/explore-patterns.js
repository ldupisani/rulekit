// Rule Similarity, Structural Alignment, Motif Mining, Capability Symmetry & Consolidation UI.
// Powers both per-rule Neighbor Panels (Explore -> Rules List & Blueprint) and the corpus-wide
// Explore -> Patterns workspace. Pure read-only projections over /api/explore/* endpoints.
(() => {
  const mk = (tag, cls = "", text = "") => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== "" && text !== null && text !== undefined) node.textContent = String(text);
    return node;
  };

  const btn = (label, onClick, cls = "") => {
    const b = mk("button", cls, label);
    b.type = "button";
    b.onclick = onClick;
    return b;
  };

  const pct = (val) => `${Math.round(Number(val || 0) * 100)}%`;

  const shortPath = (p) => {
    if (!p) return "";
    const parts = String(p).split("/");
    return parts.length > 3 ? parts.slice(-3).join("/") : String(p);
  };

  const BUCKET_META = {
    merge_template: {
      label: "Merge / Template",
      cls: "accent",
      tip: "Similar grammar and the same output label. Compare guards, bindings and generation before sharing.",
    },
    cross_domain_twin: {
      label: "Cross-Domain Twin",
      cls: "amber",
      tip: "Matching grammatical skeleton emitting different facts or consumers — check canonical reuse.",
    },
    subsumption: {
      label: "Subsumption",
      cls: "purple",
      tip: "One rule's required skeleton is nearly contained inside the other — optional-branch candidate.",
    },
    paraphrase_sibling: {
      label: "Paraphrase Sibling",
      cls: "green",
      tip: "Different wording with the same fact label or consumer.",
    },
  };

  const ALIGN_CELL_LABELS = {
    exact: "=",
    flag_diff: "≈ flags",
    lca_bridge: "LCA",
    lit_to_cat: "lit → cat",
    role_to_lit: "role ≈ lit",
    same_shape: "~ shape",
    opt_gap: "opt ∅",
    gap: "gap",
    mismatch: "≠",
  };

  async function req(method, url, body) {
    if (typeof window.api === "function") {
      const payload = await window.api(method, url, body);
      if (payload && payload.detail && !payload.ok && !payload.rule_id && !payload.clusters && !payload.cells && !payload.rows && !payload.motifs && !payload.targets && !payload.templates && !payload.yaml) {
        const msg = typeof payload.detail === "string" ? payload.detail : JSON.stringify(payload.detail);
        throw new Error(msg);
      }
      return payload;
    }
    const opts = { method, headers: {} };
    if (body !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    const r = await fetch(url, opts);
    const data = await r.json().catch(() => ({}));
    if (!r.ok) {
      throw new Error(typeof data.detail === "string" ? data.detail : `HTTP ${r.status}`);
    }
    return data;
  }

  function bucketPill(bucket) {
    const meta = BUCKET_META[bucket] || { label: bucket || "match", cls: "", tip: "" };
    const pill = mk("span", `pat-pill ${meta.cls}`, meta.label);
    if (meta.tip) pill.title = meta.tip;
    return pill;
  }

  function simPill(similarity) {
    const val = Number(similarity || 0);
    const cls = val >= 0.90 ? "green" : (val >= 0.78 ? "accent" : "amber");
    return mk("span", `pat-pill mono ${cls}`, pct(val));
  }

  function openSource(callbacks, source) {
    if (!source) return;
    if (callbacks?.onOpenSource) callbacks.onOpenSource(source);
    else if (typeof window.navigateToEditorSource === "function") window.navigateToEditorSource(source);
  }

  function openRule(callbacks, ruleId, display = "visual") {
    if (!ruleId) return;
    if (callbacks?.onExploreRule) callbacks.onExploreRule(ruleId, display);
    else if (window.RulekitExplore?.visit) window.RulekitExplore.visit("rule", ruleId, { display });
  }

  function openCategory(callbacks, cat) {
    if (!cat) return;
    if (callbacks?.onExploreCategory) callbacks.onExploreCategory(cat);
    else if (window.RulekitExplore?.visit) window.RulekitExplore.visit("category", cat, { display: "list" });
  }

  function openExport(callbacks, title, content, filename) {
    if (callbacks?.onOpenExport) callbacks.onOpenExport(title, content, filename);
    else if (window.RulekitExportModal?.open) window.RulekitExportModal.open(title, content, filename);
  }

  function draftDiagnostics(data) {
    const q = data.quality;
    if (!q) return [];
    const fixed = (part) => part?.fraction == null ? "n/a" : Math.round(100 * part.fraction) + "%";
    return [
      `# Fixed structure (scalar values) — match ${fixed(q.match)}, output ${fixed(q.emits || q.resolves)}`,
      `# ${q.parameter_count} parameters, estimated bytes saved versus expanded YAML ${q.estimated_yaml_bytes_saved}`,
      ...(q.reusable_parameters || []).map(p => `# Consider ${p.template}.${p.parameter} for ${p.draft_paths.join(", ")}`),
      ...(data.additional_matches || []).map(m => {
        const fields = [...new Set(Object.values(m.semantic_differences).flat())];
        return `# Also compatible (outside selection) ${m.id} — ${fields.length ? "review " + fields.join(", ") : "same output"}`;
      }),
    ];
  }

  async function draftTemplateModal(ruleIds, callbacks, triggerBtn = null) {
    const unique = [...new Set(ruleIds.filter(Boolean))].slice(0, 8);
    if (unique.length < 2) return;
    const prevLabel = triggerBtn ? triggerBtn.textContent : "";
    if (triggerBtn) {
      triggerBtn.disabled = true;
      triggerBtn.textContent = "Drafting…";
    }
    try {
      const data = await req("POST", "/api/explore/patterns/draft-template", { rule_ids: unique });
      const headerLines = [
        `# Strategy: ${data.strategy} (${data.kind})`,
        ...draftDiagnostics(data),
        `# Schema validation: ${data.schema_valid ? "PASS (RulesDoc)" : "FAIL — " + (data.validation_error || "invalid")}`,
        `# Expanded definitions: ${data.expansion_matches ? "MATCH" : "UNVERIFIED"}`,
        `# Variant fields: ${(data.variant_fields || []).join(", ") || "none"}`,
        ...(data.notes || []).map((n) => `# Note: ${n}`),
        `# Source rules: ${(data.rule_ids || unique).join(", ")}`,
        "",
      ];
      if (!data.expansion_matches) {
        const diff = Object.entries(data.expansion_differences || {}).map(([id, fields]) => `${id} differs in ${fields.join(", ")}`);
        openExport(callbacks, "Draft failed verification", headerLines.concat(diff).join("\n"), "");
        return;
      }
      openExport(
        callbacks,
        `Draft YAML Template — ${data.template_name} (${unique.length} rules)`,
        headerLines.join("\n") + (data.yaml || ""),
        `${data.template_name || "rule-template"}.yaml`,
      );
    } catch (err) {
      openExport(callbacks, "Draft YAML Template — Error", String(err.message || err), "");
    } finally {
      if (triggerBtn) {
        triggerBtn.disabled = false;
        triggerBtn.textContent = prevLabel;
      }
    }
  }

  async function draftSharedTemplateModal(ruleIds, callbacks, triggerBtn = null) {
    const unique = [...new Set(ruleIds.filter(Boolean))].slice(0, 8);
    if (unique.length < 2) return;
    const prevLabel = triggerBtn ? triggerBtn.textContent : "";
    if (triggerBtn) {
      triggerBtn.disabled = true;
      triggerBtn.textContent = "Drafting library…";
    }
    try {
      const data = await req("POST", "/api/explore/patterns/draft-shared-template", { rule_ids: unique });
      const headerLines = [
        `# Target library: ${data.library_path} (${data.kind})`,
        ...draftDiagnostics(data),
        `# Schema validation: ${data.schema_valid ? "PASS (TemplatesDoc + RulesDoc)" : "FAIL — " + (data.validation_error || "invalid")}`,
        `# Expanded definitions: ${data.expansion_matches ? "MATCH" : "UNVERIFIED"}`,
        `# Variant fields: ${(data.variant_fields || []).join(", ") || "none"}`,
        ...(data.notes || []).map((n) => `# Note: ${n}`),
        `# Source rules: ${(data.rule_ids || unique).join(", ")}`,
        "",
      ];
      if (!data.expansion_matches) {
        const diff = Object.entries(data.expansion_differences || {}).map(([id, fields]) => `${id} differs in ${fields.join(", ")}`);
        openExport(callbacks, "Shared library draft failed verification", headerLines.concat(diff).join("\n"), "");
        return;
      }
      openExport(
        callbacks,
        `Draft Shared Library — ${data.library_path} (${unique.length} rules)`,
        headerLines.join("\n") + (data.yaml || ""),
        `${data.template_name || "shared-template"}.yaml`,
      );
    } catch (err) {
      openExport(callbacks, "Draft Shared Library — Error", String(err.message || err), "");
    } finally {
      if (triggerBtn) {
        triggerBtn.disabled = false;
        triggerBtn.textContent = prevLabel;
      }
    }
  }

  /* ======================================================================== */
  /* TWO-TRACK VISUAL ALIGNMENT RAILROAD                                      */
  /* ======================================================================== */

  function renderTokenBox(tok, callbacks) {
    if (!tok) {
      const empty = mk("div", "pat-tok-box empty");
      empty.append(mk("span", "dim mono", "∅ gap"));
      return empty;
    }
    const box = mk("div", `pat-tok-box kind-${tok.kind || "any"}${tok.optional ? " optional" : ""}`);
    const top = mk("div", "pat-tok-top");
    top.append(mk("span", "pat-tok-label mono", tok.label || tok.coarse || "?"));
    if (tok.optional) top.append(mk("span", "pat-mini-tag", "opt"));
    box.append(top);

    const meta = mk("div", "pat-tok-meta");
    if (tok.cat) {
      const cbtn = btn(tok.cat, () => openCategory(callbacks, tok.cat), "pat-inline-link mono");
      cbtn.title = `Explore category ${tok.cat}`;
      meta.append(cbtn);
    } else if (tok.lit) {
      meta.append(mk("span", "pat-tok-lit mono", `“${tok.lit}”`));
    } else if (tok.role) {
      meta.append(mk("span", "pat-tok-role mono", `@${tok.role}`));
    } else if (tok.type) {
      meta.append(mk("span", "dim mono", `type:${tok.type}`));
    }
    if (tok.source) {
      const ybtn = btn("YAML", () => openSource(callbacks, tok.source), "pat-mini-btn");
      ybtn.title = `${shortPath(tok.source.path)}:${tok.source.line || 1}`;
      meta.append(ybtn);
    }
    box.append(meta);
    return box;
  }

  function renderBridgeBadge(cell, callbacks) {
    const kind = cell.kind || "mismatch";
    const wrap = mk("div", `pat-align-bridge kind-${kind}`);
    if (kind === "lca_bridge" && cell.lca_category) {
      const lcaBtn = btn(`↑ ${cell.lca_category}`, () => openCategory(callbacks, cell.lca_category), "pat-bridge-chip mono");
      const hops = cell.lca_hops !== undefined ? ` (${cell.lca_hops}h)` : "";
      lcaBtn.title = `Lowest common ancestor category${hops}`;
      wrap.append(lcaBtn);
      if (cell.is_antonym_pair) {
        wrap.append(mk("span", "pat-bridge-sub antonym", "antonym ↔"));
      } else if (cell.lca_hops !== undefined) {
        wrap.append(mk("span", "pat-bridge-sub mono", `${cell.lca_hops} hop${cell.lca_hops === 1 ? "" : "s"}`));
      }
      return wrap;
    }
    if (kind === "lit_to_cat" && cell.category) {
      const cbtn = btn(`→ ${cell.category}`, () => openCategory(callbacks, cell.category), "pat-bridge-chip mono");
      cbtn.title = `Literal '${cell.literal || ""}' already belongs to category '${cell.category}'`;
      wrap.append(cbtn, mk("span", "pat-bridge-sub", "lit → cat"));
      return wrap;
    }
    wrap.append(mk("span", "pat-bridge-mark mono", ALIGN_CELL_LABELS[kind] || kind));
    return wrap;
  }

  function renderAlignmentDiff(aln, callbacks) {
    const card = mk("div", "pat-align-card");

    const head = mk("div", "pat-align-head");
    const titleRow = mk("div", "pat-row-wrap");
    titleRow.append(
      simPill(aln.similarity),
      bucketPill(aln.bucket),
      mk("span", "dim mono", `exact ${pct(aln.exact_similarity)}`),
    );
    if (aln.cross_file) titleRow.append(mk("span", "pat-pill amber", "cross-file"));
    if (aln.declared_template_sibling) {
      titleRow.append(mk("span", "pat-pill", `template: ${aln.template_name || "shared"}`));
    }

    const actions = mk("div", "pat-row-wrap");
    actions.append(
      btn("Blueprint A", () => openRule(callbacks, aln.rule_a, "visual"), "pat-mini-btn"),
      btn("Blueprint B", () => openRule(callbacks, aln.rule_b, "visual"), "pat-mini-btn"),
    );
    const draftBtn = btn("Draft YAML Template", () => draftTemplateModal([aln.rule_a, aln.rule_b], callbacks, draftBtn), "pat-mini-btn primary");
    actions.append(draftBtn);
    head.append(titleRow, actions);
    card.append(head);

    if (aln.abstraction_hint) {
      card.append(mk("div", "pat-hint-banner", aln.abstraction_hint));
    }

    // Legend
    const legend = mk("div", "pat-align-legend");
    for (const [cls, label] of [
      ["kind-exact", "= exact after normalization"],
      ["kind-flag_diff", "≈ flags"],
      ["kind-lca_bridge", "↑ LCA bridge"],
      ["kind-lit_to_cat", "→ lit-to-cat"],
      ["kind-opt_gap", "opt ∅"],
      ["kind-gap", "gap / mismatch"],
    ]) {
      const item = mk("span", "pat-legend-item");
      item.append(mk("i", `pat-swatch ${cls}`), mk("span", "", label));
      legend.append(item);
    }
    card.append(legend);

    // Two-track horizontal railroad
    const railWrap = mk("div", "pat-align-rail-wrap");
    const rail = mk("div", "pat-align-rail");

    // Track row labels column
    const labelsCol = mk("div", "pat-align-labels");
    const lblA = mk("div", "pat-track-label");
    lblA.append(
      mk("span", "pat-track-badge", "A"),
      btn(aln.rule_a, () => openRule(callbacks, aln.rule_a, "visual"), "pat-inline-link mono"),
    );
    if (aln.source_a) lblA.append(btn("YAML", () => openSource(callbacks, aln.source_a), "pat-mini-btn"));

    const lblMid = mk("div", "pat-track-mid-label dim mono", "align");

    const lblB = mk("div", "pat-track-label");
    lblB.append(
      mk("span", "pat-track-badge b", "B"),
      btn(aln.rule_b, () => openRule(callbacks, aln.rule_b, "visual"), "pat-inline-link mono"),
    );
    if (aln.source_b) lblB.append(btn("YAML", () => openSource(callbacks, aln.source_b), "pat-mini-btn"));

    labelsCol.append(lblA, lblMid, lblB);
    rail.append(labelsCol);

    for (const cell of aln.cells || []) {
      const col = mk("div", `pat-align-col kind-${cell.kind || "mismatch"}`);
      col.append(
        renderTokenBox(cell.a, callbacks),
        renderBridgeBadge(cell, callbacks),
        renderTokenBox(cell.b, callbacks),
      );
      rail.append(col);
    }
    railWrap.append(rail);
    card.append(railWrap);

    // Semantic comparison footer
    const foot = mk("div", "pat-align-foot");
    foot.append(
      mk("span", "dim mono", `A emits/consumer: ${aln.semantic_a || "—"} (${shortPath(aln.file_a)})`),
      mk("span", `pat-pill ${aln.same_semantic ? "green" : "amber"}`, aln.same_semantic ? "Same output label" : "Different output labels"),
      mk("span", "dim mono", `B emits/consumer: ${aln.semantic_b || "—"} (${shortPath(aln.file_b)})`),
    );
    card.append(foot);
    if (aln.evidence_relation) {
      const details = mk("details", "pat-hint-line");
      details.append(mk("summary", "", `Evidence ${aln.evidence_relation} (migration rank ${aln.migration_rank})`));
      for (const [label, values] of [["Shared inputs", aln.shared_inputs],
        ["Only A", aln.evidence_only_a], ["Only B", aln.evidence_only_b]]) {
        if (values?.length) {
          details.append(mk("strong", "", label));
          for (const value of values) details.append(mk("div", "mono", value));
        }
      }
      card.append(details);
    }
    for (const bridge of aln.lca_bridges || []) {
      if (bridge.additional_member_count) {
        card.append(mk("div", "pat-hint-banner",
          `${bridge.lca_category} would admit ${bridge.additional_member_count} additional forms, including ${bridge.additional_member_examples.join(", ")}.`));
      }
    }
    return card;
  }

  async function toggleInlineAlignment(host, ruleA, ruleB, triggerBtn, callbacks, cacheMap) {
    const key = `${ruleA}||${ruleB}`;
    if (!host.classList.contains("hidden") && host.dataset.alignedKey === key) {
      host.classList.add("hidden");
      triggerBtn.textContent = triggerBtn.dataset.closedLabel || "Align diff";
      return;
    }
    host.classList.remove("hidden");
    host.dataset.alignedKey = key;
    if (cacheMap.has(key)) {
      host.replaceChildren(renderAlignmentDiff(cacheMap.get(key), callbacks));
      triggerBtn.textContent = "Hide diff";
      return;
    }
    const prev = triggerBtn.textContent;
    triggerBtn.dataset.closedLabel = prev;
    triggerBtn.disabled = true;
    triggerBtn.textContent = "Aligning…";
    host.replaceChildren(mk("div", "dim pat-loading", `Aligning ${ruleA} ↔ ${ruleB}…`));
    try {
      const params = new URLSearchParams({ a: ruleA, b: ruleB });
      const aln = await req("GET", "/api/explore/rule/align?" + params);
      cacheMap.set(key, aln);
      host.replaceChildren(renderAlignmentDiff(aln, callbacks));
      triggerBtn.textContent = "Hide diff";
    } catch (err) {
      host.replaceChildren(mk("div", "pat-err", `Alignment error: ${err.message}`));
      triggerBtn.textContent = prev;
    } finally {
      triggerBtn.disabled = false;
    }
  }

  /* ======================================================================== */
  /* PHASE 2: PER-RULE SIMILARITY & BEHAVIORAL CROSS-FIRE PANEL               */
  /* ======================================================================== */

  function formatContractDiffNote(obj) {
    const runtime = obj.runtime_contract_differences;
    const gen = obj.generation_differences;
    if (obj.evidence_relation || Array.isArray(runtime) || Array.isArray(gen)) {
      const parts = [];
      if (obj.evidence_relation) parts.push(`Evidence ${obj.evidence_relation} (migration rank ${obj.migration_rank})`);
      if (runtime?.length) parts.push(`Runtime fields differ: ${runtime.join(", ")}`);
      if (gen?.length) parts.push(`Generation metadata differs: ${gen.join(", ")}`);
      return parts.join(" · ");
    }
    if (obj.contract_differences?.length) {
      return `Differences in ${obj.contract_differences.join(", ")}`;
    }
    return "";
  }

  function renderBehavioralPanel(host, data, callbacks) {
    host.replaceChildren();
    host.classList.remove("hidden");

    const box = mk("div", "pat-behav-card");
    const head = mk("div", "pat-card-head");
    const title = mk("div", "pat-row-wrap");
    title.append(
      mk("span", "pane-title", "Behavioral Cross-Fire Probe"),
      mk("span", "dim mono", `${data.samples_generated}/${data.samples_requested} strict specimen(s)`),
    );
    const labels = { changed: "Changed after removal", preserved: "Preserved on this sample", inconclusive: "Inconclusive" };
    function statusPill(status) {
      const color = status === "changed" ? "accent" : status === "preserved" ? "green" : "amber";
      return mk("span", `pat-pill ${color}`, labels[status] || labels.inconclusive);
    }
    title.append(statusPill(data.status));
    head.append(title, btn("Hide", () => host.classList.add("hidden"), "pat-mini-btn"));
    box.append(head);
    box.append(mk("div", "dim", `Compared ${data.samples_compared ?? 0} generated examples. Results apply only to the examples checked.`));
    if (data.coverage_error) box.append(mk("div", "pat-alert red", data.coverage_error));

    const cols = mk("div", "pat-behav-grid");

    // Co-firing rules
    const coCol = mk("div", "pat-behav-col");
    coCol.append(mk("div", "pat-sub-title", `Co-firing Rules & Fold (${(data.co_firing || []).length})`));
    if (!(data.co_firing || []).length) {
      coCol.append(mk("div", "dim", "No other rules co-fired on the generated specimens."));
    } else {
      for (const item of data.co_firing) {
        const row = mk("div", "pat-mini-row");
        if (item.rule_id === "fold") {
          row.append(mk("span", "pat-pill purple mono", "fold"));
        } else {
          row.append(btn(item.rule_id, () => openRule(callbacks, item.rule_id, "visual"), "pat-inline-link mono"));
        }
        row.append(mk("span", "dim mono", `${item.count}/${data.samples_generated} specimens`));
        if (item.source) row.append(btn("YAML", () => openSource(callbacks, item.source), "pat-mini-btn"));
        coCol.append(row);
      }
    }

    // 1-slot near-misses
    const nmCol = mk("div", "pat-behav-col");
    nmCol.append(mk("div", "pat-sub-title", `1-Slot / Guard Near-Misses (${(data.one_slot_near_misses || []).length})`));
    if (!(data.one_slot_near_misses || []).length) {
      nmCol.append(mk("div", "dim", "No 1-slot near-misses detected on these specimens."));
    } else {
      for (const nm of data.one_slot_near_misses) {
        const row = mk("div", "pat-mini-row-stack");
        const top = mk("div", "pat-row-wrap");
        top.append(
          btn(nm.rule_id, () => openRule(callbacks, nm.rule_id, "visual"), "pat-inline-link mono"),
          mk("span", "pat-mini-tag", nm.stage || "slot"),
        );
        if (nm.source) top.append(btn("YAML", () => openSource(callbacks, nm.source), "pat-mini-btn"));
        row.append(top, mk("div", "dim", nm.reason || ""));
        nmCol.append(row);
      }
    }
    cols.append(coCol, nmCol);
    box.append(cols);

    function showChecks(label, checks, expanded) {
      if (!checks?.length) return;
      const det = mk("details", "pat-details");
      det.open = expanded;
      det.append(mk("summary", "", `${label} (${checks.length})`));
      const list = mk("div", "pat-stack-sm");
      for (const sp of checks) {
        const row = mk("div", "pat-mini-row-stack");
        const top = mk("div", "pat-row-wrap");
        top.append(statusPill(sp.status));
        if (sp.ask) top.append(btn(sp.ask, () => openRule(callbacks, sp.ask, "visual"), "pat-inline-link mono"));
        if (sp.shared_source) {
          const ss = mk("span", "pat-pill purple mono", `shared_source: ${sp.shared_source}`);
          ss.title = "ask-coverage.yaml declares an intentional shared producer for this example";
          top.append(ss);
        }
        if (sp.ask || (sp.text && data.kind === "ask")) {
          top.append(mk("span", "mono", `${sp.before ?? "decline"} → ${sp.after ?? "decline"}`));
        }
        if (sp.text && window.RulekitAuthorHost?.openAnalyzeText) {
          top.append(btn("Analyze", () => window.RulekitAuthorHost.openAnalyzeText(sp.text), "pat-mini-btn"));
        }
        row.append(top, mk("span", "serif", sp.text || `seed ${sp.seed}: ${sp.error}`));
        if (sp.reason) row.append(mk("span", "dim", sp.reason));
        if (sp.changes?.length) row.append(mk("span", "dim mono", sp.changes.join(", ")));
        list.append(row);
      }
      det.append(list);
      box.append(det);
    }
    if (data.total_answer_checks === 0 && !data.coverage_error) {
      box.append(mk("div", "dim", "No downstream examples declared for this target."));
    } else if (data.total_answer_checks > data.answer_checks?.length) {
      box.append(mk("div", "dim", `Checked ${data.answer_checks.length} of ${data.total_answer_checks} declared examples.`));
    }
    showChecks("Downstream answer checks", data.answer_checks, true);
    showChecks("Generated specimens", data.specimens, data.status !== "preserved");

    host.append(box);
  }

  async function mountRuleNeighbors(container, opts = {}) {
    const { ruleId } = opts;
    if (!container || !ruleId) return;
    const callbacks = {
      onExploreRule: opts.onExploreRule,
      onExploreCategory: opts.onExploreCategory,
      onOpenSource: opts.onOpenSource,
      onOpenExport: opts.onOpenExport,
    };

    const state = {
      includeDeclared: false,
      minSim: 0.65,
      activeBucket: "all",
      data: null,
      alignCache: new Map(),
      reqId: 0,
    };

    container.replaceChildren();
    const section = mk("section", "pat-neighbors-card");
    const head = mk("div", "pat-card-head");

    const titleWrap = mk("div", "pat-row-wrap");
    const heading = mk("h2", "pat-section-title", "Similar & Related Rules");
    const countBadge = mk("span", "dim mono", "Loading…");
    titleWrap.append(heading, countBadge);

    const controls = mk("div", "pat-row-wrap");
    const tmplLabel = mk("label", "pat-inline-check");
    const tmplCb = document.createElement("input");
    tmplCb.type = "checkbox";
    tmplLabel.append(tmplCb, mk("span", "", "Show declared template siblings"));

    const minSel = document.createElement("select");
    minSel.setAttribute("aria-label", "Minimum similarity");
    for (const [val, lbl] of [["0.65", "≥ 65%"], ["0.75", "≥ 75%"], ["0.85", "≥ 85%"]]) {
      const o = document.createElement("option");
      o.value = val;
      o.textContent = lbl;
      minSel.append(o);
    }

    const behavHost = mk("div", "pat-behav-host hidden");
    const behavBtn = btn("Run Behavioral Cross-Fire", async () => {
      const prev = behavBtn.textContent;
      behavBtn.disabled = true;
      behavBtn.textContent = "Probing 3 specimens…";
      try {
        const probe = await req("POST", "/api/explore/rule/behavioral-overlap", { rule_id: ruleId, samples: 3 });
        renderBehavioralPanel(behavHost, probe, callbacks);
      } catch (err) {
        behavHost.classList.remove("hidden");
        behavHost.replaceChildren(mk("div", "pat-err", `Behavioral probe failed: ${err.message}`));
      } finally {
        behavBtn.disabled = false;
        behavBtn.textContent = prev;
      }
    }, "pat-mini-btn");

    const openPatternsBtn = btn("Open Corpus Patterns →", () => {
      if (window.RulekitExplore?.openPatterns) window.RulekitExplore.openPatterns("clusters", ruleId);
      else if (window.RulekitExplore?.visit) window.RulekitExplore.visit("patterns", ruleId);
    }, "pat-mini-btn");

    controls.append(tmplLabel, minSel, behavBtn, openPatternsBtn);
    head.append(titleWrap, controls);

    const bucketBar = mk("div", "pat-bucket-bar");
    bucketBar.setAttribute("role", "tablist");
    bucketBar.setAttribute("aria-label", "Similarity buckets");

    const listHost = mk("div", "pat-neighbor-list");

    section.append(head, behavHost, bucketBar, listHost);
    container.append(section);

    function renderList() {
      const data = state.data;
      if (!data) return;
      const counts = data.bucket_counts || {};
      const total = data.total_neighbors || 0;
      const tmplNote = data.template_name ? ` · template: ${data.template_name}` : "";
      countBadge.textContent = `${total} neighbor${total === 1 ? "" : "s"}${tmplNote}`;

      bucketBar.replaceChildren();
      const tabs = [
        ["all", `All (${total})`],
        ["merge_template", `Merge / Template (${counts.merge_template || 0})`],
        ["cross_domain_twin", `Cross-Domain Twins (${counts.cross_domain_twin || 0})`],
        ["subsumption", `Subsumption (${counts.subsumption || 0})`],
        ["paraphrase_sibling", `Paraphrase Siblings (${counts.paraphrase_sibling || 0})`],
      ];
      for (const [key, label] of tabs) {
        const t = btn(label, () => {
          state.activeBucket = key;
          renderList();
        }, `pat-tab-pill${state.activeBucket === key ? " on" : ""}`);
        t.setAttribute("role", "tab");
        t.setAttribute("aria-selected", String(state.activeBucket === key));
        bucketBar.append(t);
      }

      listHost.replaceChildren();
      const rows = (data.neighbors || []).filter((n) => state.activeBucket === "all" || n.bucket === state.activeBucket);
      if (!rows.length) {
        listHost.append(mk(
          "div",
          "dim pat-empty",
          total === 0
            ? "No close structural neighbors above this threshold. Lower the threshold or check declared template siblings."
            : "No neighbors in this bucket.",
        ));
        return;
      }

      for (const n of rows) {
        const wrap = mk("div", "pat-neighbor-item");
        const row = mk("div", "pat-neighbor-row");

        const left = mk("div", "pat-neighbor-main");
        const top = mk("div", "pat-row-wrap");
        top.append(
          simPill(n.similarity),
          btn(n.id, () => openRule(callbacks, n.id, "visual"), "pat-inline-link mono pat-rule-id"),
          bucketPill(n.bucket),
        );
        if (n.cross_file) top.append(mk("span", "pat-pill amber", "cross-file"));
        if (n.declared_template_sibling) top.append(mk("span", "pat-pill", `template: ${n.template_name || "shared"}`));
        top.append(mk("span", "dim mono", n.semantic || ""));
        left.append(top);
        const diffNote = formatContractDiffNote(n);
        if (diffNote) left.append(mk("span", "dim", diffNote));

        const sub = mk("div", "pat-neighbor-sub");
        if (n.abstraction_hint) sub.append(mk("span", "", n.abstraction_hint));
        if (n.file) sub.append(mk("span", "dim mono", ` · ${shortPath(n.file)}:${n.line || 1}`));
        left.append(sub);

        const diffHost = mk("div", "pat-inline-diff hidden");
        const right = mk("div", "pat-row-wrap");
        const alignBtn = btn("Align diff", () => {
          toggleInlineAlignment(diffHost, ruleId, n.id, alignBtn, callbacks, state.alignCache);
        }, "pat-mini-btn");
        const draftBtn = btn("Draft Template", () => {
          draftTemplateModal([ruleId, n.id], callbacks, draftBtn);
        }, "pat-mini-btn");
        right.append(alignBtn, draftBtn);
        if (n.source) right.append(btn("YAML", () => openSource(callbacks, n.source), "pat-mini-btn"));

        row.append(left, right);
        wrap.append(row, diffHost);
        listHost.append(wrap);
      }
    }

    async function load() {
      const reqId = ++state.reqId;
      countBadge.textContent = "Loading…";
      listHost.replaceChildren(mk("div", "dim pat-loading", "Computing structural neighbors…"));
      try {
        const params = new URLSearchParams({
          id: ruleId,
          min_similarity: String(state.minSim),
          include_declared_templates: String(state.includeDeclared),
          limit: "30",
        });
        const data = await req("GET", "/api/explore/rule/similar?" + params);
        if (reqId !== state.reqId) return;
        state.data = data;
        renderList();
      } catch (err) {
        if (reqId !== state.reqId) return;
        countBadge.textContent = "Error";
        listHost.replaceChildren(mk("div", "pat-err", `Could not load similar rules: ${err.message}`));
      }
    }

    tmplCb.onchange = () => {
      state.includeDeclared = tmplCb.checked;
      load();
    };
    minSel.onchange = () => {
      state.minSim = Number(minSel.value || 0.65);
      load();
    };

    await load();
  }

  /* ======================================================================== */
  /* PHASE 3: CORPUS-WIDE EXPLORE -> PATTERNS WORKSPACE                       */
  /* ======================================================================== */

  const PATTERN_TABS = [
    { id: "clusters", label: "Clusters", desc: "Tight groups of structurally near-matching rules & asks" },
    { id: "motifs", label: "Motifs & Drift", desc: "Recurring sub-patterns, literal-vs-category drift & long conditional asks" },
    { id: "symmetry", label: "Capability Matrix", desc: "Structural cues for dimensions, polarity and ask forms. Test possible gaps with passage triage." },
    { id: "consolidation", label: "Fact Consolidation", desc: "Bespoke batch_evidence rules matching canonical or sibling grammars" },
    { id: "templates", label: "Templates", desc: "Reusable rulekit/templates@1 library catalog — import via template_imports instead of duplicating" },
  ];

  let lastPatternTab = "clusters";

  async function mountPatternsWorkspace(container, opts = {}) {
    if (!container) return;
    const callbacks = {
      onExploreRule: opts.onExploreRule,
      onExploreCategory: opts.onExploreCategory,
      onOpenSource: opts.onOpenSource,
      onOpenExport: opts.onOpenExport,
    };

    const wsState = {
      tab: opts.tab && PATTERN_TABS.some((t) => t.id === opts.tab) ? opts.tab : lastPatternTab,
      query: String(opts.query || "").trim(),
      // Clusters controls
      clKind: "premise",
      clBucket: "all",
      clHideTmpl: true,
      clCrossFile: false,
      clMinSim: 0.80,
      clOffset: 0,
      clLimit: 20,
      // Motifs controls
      moKind: "all",
      moMinRules: 5,
      // Symmetry controls
      symAxis: "dimension",
      // Consolidation controls
      conMinSim: 0.75,
      conOffset: 0,
      // Templates catalog controls
      tmplKind: "all",
      tmplIncludeLocal: false,
      alignCache: new Map(),
      reqId: 0,
    };

    container.replaceChildren();
    const root = mk("div", "pat-workspace");

    // Top sub-tabs bar
    const tabBar = mk("div", "pat-subtabs");
    tabBar.setAttribute("role", "tablist");
    tabBar.setAttribute("aria-label", "Pattern discovery views");
    const tabDesc = mk("div", "dim pat-tab-desc");
    const panelHost = mk("div", "pat-panel-host");
    panelHost.setAttribute("role", "tabpanel");

    function renderTabs() {
      tabBar.replaceChildren();
      for (const t of PATTERN_TABS) {
        const active = wsState.tab === t.id;
        const b = btn(t.label, () => {
          wsState.tab = t.id;
          lastPatternTab = t.id;
          renderTabs();
          loadActiveTab();
        }, `pat-subtab${active ? " on" : ""}`);
        b.id = `pat-tab-${t.id}`;
        b.setAttribute("role", "tab");
        b.setAttribute("aria-selected", String(active));
        tabBar.append(b);
      }
      const cur = PATTERN_TABS.find((t) => t.id === wsState.tab);
      tabDesc.textContent = cur ? cur.desc : "";
    }

    tabBar.addEventListener("keydown", (e) => {
      if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
      e.preventDefault();
      const ids = PATTERN_TABS.map((t) => t.id);
      const idx = ids.indexOf(wsState.tab);
      const next = ids[(idx + (e.key === "ArrowRight" ? 1 : ids.length - 1)) % ids.length];
      wsState.tab = next;
      lastPatternTab = next;
      renderTabs();
      document.getElementById(`pat-tab-${next}`)?.focus();
      loadActiveTab();
    });

    root.append(tabBar, tabDesc, panelHost);
    container.append(root);

    /* ---- Tab 1: Clusters ---- */
    async function renderClustersTab(reqId) {
      panelHost.replaceChildren();
      const toolbar = mk("div", "pat-toolbar");

      const kindSel = document.createElement("select");
      kindSel.setAttribute("aria-label", "Rule kind");
      for (const [v, l] of [["premise", "Premise rules"], ["ask", "Ask rules"]]) {
        const o = document.createElement("option");
        o.value = v; o.textContent = l;
        if (wsState.clKind === v) o.selected = true;
        kindSel.append(o);
      }
      kindSel.onchange = () => { wsState.clKind = kindSel.value; wsState.clOffset = 0; loadActiveTab(); };

      const bucketSel = document.createElement("select");
      bucketSel.setAttribute("aria-label", "Similarity bucket");
      for (const [v, l] of [
        ["all", "All buckets"],
        ["merge_template", "Merge / Template"],
        ["cross_domain_twin", "Cross-Domain Twins"],
        ["subsumption", "Subsumption"],
      ]) {
        const o = document.createElement("option");
        o.value = v; o.textContent = l;
        if (wsState.clBucket === v) o.selected = true;
        bucketSel.append(o);
      }
      bucketSel.onchange = () => { wsState.clBucket = bucketSel.value; wsState.clOffset = 0; loadActiveTab(); };

      const hideLbl = mk("label", "pat-inline-check");
      const hideCb = document.createElement("input");
      hideCb.type = "checkbox";
      hideCb.checked = wsState.clHideTmpl;
      hideCb.onchange = () => { wsState.clHideTmpl = hideCb.checked; wsState.clOffset = 0; loadActiveTab(); };
      hideLbl.append(hideCb, mk("span", "", "Hide declared template siblings"));

      const crossLbl = mk("label", "pat-inline-check");
      const crossCb = document.createElement("input");
      crossCb.type = "checkbox";
      crossCb.checked = wsState.clCrossFile;
      crossCb.onchange = () => { wsState.clCrossFile = crossCb.checked; wsState.clOffset = 0; loadActiveTab(); };
      crossLbl.append(crossCb, mk("span", "", "Cross-file only"));

      const simLbl = mk("label", "pat-inline-range");
      const simOut = mk("span", "mono", `≥ ${pct(wsState.clMinSim)}`);
      const simRange = document.createElement("input");
      simRange.type = "range";
      simRange.min = "0.65";
      simRange.max = "0.95";
      simRange.step = "0.05";
      simRange.value = String(wsState.clMinSim);
      simRange.oninput = () => { simOut.textContent = `≥ ${pct(Number(simRange.value))}`; };
      simRange.onchange = () => { wsState.clMinSim = Number(simRange.value); wsState.clOffset = 0; loadActiveTab(); };
      simLbl.append(mk("span", "dim", "Min sim"), simRange, simOut);

      toolbar.append(kindSel, bucketSel, hideLbl, crossLbl, simLbl);
      const body = mk("div", "pat-stack");
      body.append(mk("div", "dim pat-loading", "Clustering corpus rules…"));
      panelHost.append(toolbar, body);

      try {
        const params = new URLSearchParams({
          kind: wsState.clKind,
          bucket: wsState.clBucket,
          hide_declared_templates: String(wsState.clHideTmpl),
          cross_file_only: String(wsState.clCrossFile),
          min_similarity: String(wsState.clMinSim),
          q: wsState.query,
          offset: String(wsState.clOffset),
          limit: String(wsState.clLimit),
        });
        const data = await req("GET", "/api/explore/patterns/clusters?" + params);
        if (reqId !== wsState.reqId) return;
        body.replaceChildren();

        // KPI + Pager bar
        const summary = mk("div", "pat-summary-bar");
        const pairs = data.pairs_in_clusters ?? data.total_pairs_matched;
        const start = data.total_clusters ? wsState.clOffset + 1 : 0;
        const end = wsState.clOffset + (data.clusters || []).length;
        summary.append(
          mk("span", "mono", `${data.total_clusters} cluster${data.total_clusters === 1 ? "" : "s"} · ${pairs} similar pair${pairs === 1 ? "" : "s"} within clusters`),
          mk("span", "dim mono", data.total_clusters ? `Showing ${start}–${end}` : ""),
        );
        const pager = mk("div", "pat-row-wrap");
        if (wsState.clOffset > 0) {
          pager.append(btn("← Previous", () => { wsState.clOffset = Math.max(0, wsState.clOffset - wsState.clLimit); loadActiveTab(); }, "pat-mini-btn"));
        }
        if (end < data.total_clusters) {
          pager.append(btn("Next →", () => { wsState.clOffset += wsState.clLimit; loadActiveTab(); }, "pat-mini-btn"));
        }
        summary.append(pager);
        body.append(summary);

        if (!(data.clusters || []).length) {
          body.append(mk("div", "dim pat-empty", "No clusters match the current filters. Try lowering Min sim or unchecking Cross-file only."));
          return;
        }

        for (const cl of data.clusters) {
          const card = mk("article", "pat-cluster-card");
          const head = mk("div", "pat-card-head");

          const meta = mk("div", "pat-row-wrap");
          meta.append(
            bucketPill(cl.bucket),
            simPill(cl.avg_similarity),
            mk("span", "pat-pill mono", `${cl.size} rules`),
          );
          if (cl.cross_file) meta.append(mk("span", "pat-pill amber", `${(cl.files || []).length} files`));
          meta.append(mk("span", "dim mono", (cl.semantics || []).slice(0, 3).join(" · ")));
          const clDiffNote = formatContractDiffNote(cl);
          if (clDiffNote) meta.append(mk("span", "dim", clDiffNote));

          const diffHost = mk("div", "pat-inline-diff hidden");
          const acts = mk("div", "pat-row-wrap");
          if (cl.top_pair?.rule_a && cl.top_pair?.rule_b) {
            const alignBtn = btn("Align top pair", () => {
              toggleInlineAlignment(diffHost, cl.top_pair.rule_a, cl.top_pair.rule_b, alignBtn, callbacks, wsState.alignCache);
            }, "pat-mini-btn");
            acts.append(alignBtn);
          }
          const memberIds = (cl.members || []).map((m) => m.id);
          if (memberIds.length >= 2) {
            const draftBtn = btn(`Draft YAML Template (${Math.min(8, memberIds.length)})`, () => {
              draftTemplateModal(memberIds.slice(0, 8), callbacks, draftBtn);
            }, "pat-mini-btn primary");
            acts.append(draftBtn);
            if (cl.cross_file) {
              const sharedBtn = btn("Draft Shared Library", () => {
                draftSharedTemplateModal(memberIds.slice(0, 8), callbacks, sharedBtn);
              }, "pat-mini-btn");
              acts.append(sharedBtn);
            }
          }
          head.append(meta, acts);
          card.append(head);

          if (cl.shared_skeleton) {
            card.append(mk("code", "pat-skeleton", cl.shared_skeleton));
          }
          if (cl.top_hint) {
            card.append(mk("div", "pat-hint-line", cl.top_hint));
          }

          const membersWrap = mk("div", "pat-member-list");
          const pivotId = cl.members?.[0]?.id;
          for (const m of cl.members || []) {
            const mrow = mk("div", "pat-member-row");
            const mLeft = mk("div", "pat-row-wrap");
            mLeft.append(
              btn(m.id, () => openRule(callbacks, m.id, "visual"), "pat-inline-link mono"),
              mk("span", "dim mono", m.semantic || ""),
              mk("span", "dim mono", m.file ? `${shortPath(m.file)}:${m.line || 1}` : ""),
            );
            if (m.template_name) mLeft.append(mk("span", "pat-mini-tag", `tmpl:${m.template_name}`));

            const mRight = mk("div", "pat-row-wrap");
            if (pivotId && m.id !== pivotId) {
              const cmpBtn = btn("Align vs #1", () => {
                toggleInlineAlignment(diffHost, pivotId, m.id, cmpBtn, callbacks, wsState.alignCache);
              }, "pat-mini-btn");
              mRight.append(cmpBtn);
            }
            if (m.source) mRight.append(btn("YAML", () => openSource(callbacks, m.source), "pat-mini-btn"));
            mrow.append(mLeft, mRight);
            membersWrap.append(mrow);
          }

          card.append(membersWrap, diffHost);
          body.append(card);
        }
      } catch (err) {
        if (reqId !== wsState.reqId) return;
        body.replaceChildren(mk("div", "pat-err", `Failed to load clusters: ${err.message}`));
      }
    }

    /* ---- Tab 2: Motifs & Drift ---- */
    async function renderMotifsTab(reqId) {
      panelHost.replaceChildren();
      const toolbar = mk("div", "pat-toolbar");

      const kindSel = document.createElement("select");
      kindSel.setAttribute("aria-label", "Motif rule kind");
      for (const [v, l] of [["all", "Premises & Asks"], ["premise", "Premises only"], ["ask", "Asks only"]]) {
        const o = document.createElement("option");
        o.value = v; o.textContent = l;
        if (wsState.moKind === v) o.selected = true;
        kindSel.append(o);
      }
      kindSel.onchange = () => { wsState.moKind = kindSel.value; loadActiveTab(); };

      const minSel = document.createElement("select");
      minSel.setAttribute("aria-label", "Minimum rules per motif");
      for (const n of [3, 5, 8, 12]) {
        const o = document.createElement("option");
        o.value = String(n); o.textContent = `≥ ${n} rules`;
        if (wsState.moMinRules === n) o.selected = true;
        minSel.append(o);
      }
      minSel.onchange = () => { wsState.moMinRules = Number(minSel.value); loadActiveTab(); };

      toolbar.append(kindSel, minSel);
      const body = mk("div", "pat-stack");
      body.append(mk("div", "dim pat-loading", "Mining grammatical motifs, literal drift & conditional asks…"));
      panelHost.append(toolbar, body);

      try {
        const params = new URLSearchParams({
          kind: wsState.moKind,
          min_rules: String(wsState.moMinRules),
          q: wsState.query,
          limit: "35",
        });
        const data = await req("GET", "/api/explore/patterns/motifs?" + params);
        if (reqId !== wsState.reqId) return;
        body.replaceChildren();

        // 1. Recurring Motifs
        const motifSec = mk("section", "pat-section-card");
        motifSec.append(mk("div", "pane-title", `Recurring Grammatical Sub-Patterns (${(data.motifs || []).length})`));
        if (!(data.motifs || []).length) {
          motifSec.append(mk("div", "dim", "No motifs match the current filter."));
        } else {
          for (const m of data.motifs) {
            const det = mk("details", "pat-details");
            const sum = mk("summary", "pat-motif-summary");
            sum.append(
              mk("code", "pat-motif-code", m.pattern),
              mk("span", "pat-pill accent mono", `${m.rule_count} rules`),
              mk("span", "dim mono", `${m.file_count} file${m.file_count === 1 ? "" : "s"}`),
            );
            det.append(sum);
            const sampleList = mk("div", "pat-member-list");
            for (const sr of m.sample_rules || []) {
              const r = mk("div", "pat-member-row");
              const l = mk("div", "pat-row-wrap");
              l.append(
                btn(sr.id, () => openRule(callbacks, sr.id, "visual"), "pat-inline-link mono"),
                mk("span", "pat-mini-tag", sr.kind),
                mk("span", "dim mono", sr.semantic || ""),
              );
              const rt = mk("div", "pat-row-wrap");
              if (sr.source) rt.append(btn("YAML", () => openSource(callbacks, sr.source), "pat-mini-btn"));
              r.append(l, rt);
              sampleList.append(r);
            }
            det.append(sampleList);
            motifSec.append(det);
          }
        }
        body.append(motifSec);

        // 2. Literal-vs-Category Drift
        const driftSec = mk("section", "pat-section-card");
        driftSec.append(
          mk("div", "pane-title", `Literal-vs-Category Drift (${(data.literal_drift || []).length})`),
          mk("p", "dim pat-card-sub", "Content words hardcoded as literals across multiple rules even though semantic categories already contain them."),
        );
        if (!(data.literal_drift || []).length) {
          driftSec.append(mk("div", "dim", "No literal-vs-category drift found for this filter."));
        } else {
          const tableWrap = mk("div", "pat-table-wrap");
          const tbl = mk("table", "pat-table");
          const thead = document.createElement("thead");
          const hr = document.createElement("tr");
          for (const h of ["Literal word", "Senses", "Rules", "Existing categories", "Sample rules"]) {
            const th = mk("th", "", h);
            th.scope = "col";
            hr.append(th);
          }
          thead.append(hr);
          const tbody = document.createElement("tbody");
          for (const d of data.literal_drift) {
            const tr = document.createElement("tr");
            const tdW = mk("th", "mono", `“${d.word}”`);
            tdW.scope = "row";
            const tdS = mk("td", "dim mono", (d.senses || []).join(", "));
            const tdC = mk("td", "mono", String(d.rule_count));
            const tdCats = mk("td");
            const catWrap = mk("div", "pat-row-wrap");
            for (const c of d.existing_categories || []) {
              catWrap.append(btn(c, () => openCategory(callbacks, c), "pat-cat-chip mono"));
            }
            tdCats.append(catWrap);
            const tdRules = mk("td");
            const ruleWrap = mk("div", "pat-row-wrap");
            for (const sr of (d.sample_rules || []).slice(0, 4)) {
              ruleWrap.append(btn(sr.id, () => openRule(callbacks, sr.id, "visual"), "pat-inline-link mono"));
            }
            tdRules.append(ruleWrap);
            tr.append(tdW, tdS, tdC, tdCats, tdRules);
            tbody.append(tr);
          }
          tbl.append(thead, tbody);
          tableWrap.append(tbl);
          driftSec.append(tableWrap);
        }
        body.append(driftSec);

        // 3. Long / Conditional Ask Decomposition Candidates
        if (wsState.moKind !== "premise") {
          const decompSec = mk("section", "pat-section-card");
          decompSec.append(
            mk("div", "pane-title", `Long & Conditional Ask Decomposition Candidates (${(data.decomposition_asks || []).length})`),
            mk("p", "dim pat-card-sub", "Multi-clause asks that may decompose into a reusable premise (with question_assumption: true) plus a shorter core ask."),
          );
          if (!(data.decomposition_asks || []).length) {
            decompSec.append(mk("div", "dim", "No long/conditional asks match the current filter."));
          } else {
            const stack = mk("div", "pat-stack-sm");
            for (const a of data.decomposition_asks) {
              const row = mk("div", "pat-member-row-block");
              const top = mk("div", "pat-card-head");
              const left = mk("div", "pat-row-wrap");
              left.append(
                btn(a.id, () => openRule(callbacks, a.id, "visual"), "pat-inline-link mono pat-rule-id"),
                mk("span", "pat-pill amber mono", `${a.token_count} tokens`),
              );
              if (a.has_embedded_condition) left.append(mk("span", "pat-pill purple", "embedded condition"));
              left.append(mk("span", "dim mono", a.consumer || ""));
              const right = mk("div", "pat-row-wrap");
              if (a.source) right.append(btn("YAML", () => openSource(callbacks, a.source), "pat-mini-btn"));
              top.append(left, right);
              row.append(top);
              if (a.skeleton) row.append(mk("code", "pat-skeleton", a.skeleton));
              stack.append(row);
            }
            decompSec.append(stack);
          }
          body.append(decompSec);
        }
      } catch (err) {
        if (reqId !== wsState.reqId) return;
        body.replaceChildren(mk("div", "pat-err", `Failed to mine motifs: ${err.message}`));
      }
    }

    /* ---- Tab 3: Capability Symmetry Matrix ---- */
    async function renderSymmetryTab(reqId) {
      panelHost.replaceChildren();
      const toolbar = mk("div", "pat-toolbar");
      for (const [axis, label] of [
        ["dimension", "Dimension Symmetry"],
        ["polarity", "Polarity / Antonyms"],
        ["ask_axes", "Ask Paraphrase Axes"],
      ]) {
        const b = btn(label, () => {
          wsState.symAxis = axis;
          loadActiveTab();
        }, `pat-tab-pill${wsState.symAxis === axis ? " on" : ""}`);
        toolbar.append(b);
      }

      const legend = mk("div", "pat-row-wrap");
      legend.style.marginLeft = "auto";
      legend.append(
        mk("span", "pat-pill green", "✓ covered"),
        mk("span", "pat-pill amber", "∅ gap (click any cell)"),
      );
      toolbar.append(legend);

      const body = mk("div", "pat-stack");
      body.append(mk("div", "dim pat-loading", "Building capability symmetry matrix…"));
      panelHost.append(toolbar, body);

      try {
        const params = new URLSearchParams({
          axis: wsState.symAxis,
          q: wsState.query,
          limit: "35",
        });
        const data = await req("GET", "/api/explore/patterns/symmetry?" + params);
        if (reqId !== wsState.reqId) return;
        body.replaceChildren();

        const cols = data.columns || [];
        const rows = data.rows || [];
        if (!rows.length) {
          body.append(mk("div", "dim pat-empty", "No matrix rows match the current filter."));
          return;
        }

        body.append(mk("div", "dim mono", `${rows.length} of ${data.total_rows} construction rows shown · click any cell to inspect covering rules or gap hints`));

        const detailCard = mk("div", "pat-section-card pat-matrix-detail hidden");
        const tableWrap = mk("div", "pat-table-wrap");
        const tbl = mk("table", "pat-matrix-table");
        const thead = document.createElement("thead");
        const hr = document.createElement("tr");
        const firstTh = mk("th", "pat-sticky-col", wsState.symAxis === "ask_axes" ? "Consumer" : "Abstracted Construction");
        firstTh.scope = "col";
        hr.append(firstTh);
        for (const c of cols) {
          const th = mk("th", "mono pat-col-head", c.replaceAll("_", " "));
          th.scope = "col";
          hr.append(th);
        }
        thead.append(hr);

        const tbody = document.createElement("tbody");
        let selectedCellBtn = null;

        function showCellDetail(rowObj, colName, cellObj, cellBtn) {
          if (selectedCellBtn) selectedCellBtn.classList.remove("selected");
          selectedCellBtn = cellBtn;
          cellBtn.classList.add("selected");

          detailCard.classList.remove("hidden");
          detailCard.replaceChildren();
          const dHead = mk("div", "pat-card-head");
          const title = mk("div", "pat-row-wrap");
          title.append(
            mk("span", `pat-pill ${cellObj.status === "covered" ? "green" : "amber"}`, cellObj.status === "covered" ? `Structural matches (${cellObj.count})` : "Possible gap"),
            mk("b", "mono", colName.replaceAll("_", " ")),
          );
          if (cellObj.category) title.append(btn(cellObj.category, () => openCategory(callbacks, cellObj.category), "pat-cat-chip mono"));
          dHead.append(title, btn("Close", () => detailCard.classList.add("hidden"), "pat-mini-btn"));
          detailCard.append(dHead);

          detailCard.append(mk("code", "pat-skeleton", rowObj.row_label));
          if (cellObj.hint) detailCard.append(mk("div", "pat-hint-banner", cellObj.hint));

          if (cellObj.status === "covered" && (cellObj.rules || []).length) {
            const rList = mk("div", "pat-member-list");
            for (const r of cellObj.rules) {
              const rRow = mk("div", "pat-member-row");
              const l = mk("div", "pat-row-wrap");
              l.append(
                btn(r.id, () => openRule(callbacks, r.id, "visual"), "pat-inline-link mono"),
                mk("span", "dim mono", r.semantic || ""),
                mk("span", "dim mono", shortPath(r.file)),
                mk("span", "dim mono", (r.signals || []).join(" · ")),
              );
              const rt = mk("div", "pat-row-wrap");
              if (r.source) rt.append(btn("YAML", () => openSource(callbacks, r.source), "pat-mini-btn"));
              rRow.append(l, rt);
              rList.append(rRow);
            }
            detailCard.append(rList);
          } else {
            // Show sibling rules from OTHER covered columns on this row so the author has immediate templates!
            const siblings = [];
            for (const otherCol of cols) {
              if (otherCol === colName) continue;
              const oc = rowObj.cells?.[otherCol];
              if (oc?.status === "covered") {
                for (const r of (oc.rules || []).slice(0, 2)) {
                  siblings.push({ col: otherCol, ...r });
                }
              }
            }
            if (siblings.length) {
              detailCard.append(mk("div", "pat-sub-title", "Covered sibling rules in this row (model templates)"));
              const sList = mk("div", "pat-member-list");
              for (const s of siblings.slice(0, 8)) {
                const sRow = mk("div", "pat-member-row");
                const l = mk("div", "pat-row-wrap");
                l.append(
                  mk("span", "pat-mini-tag mono", s.col),
                  btn(s.id, () => openRule(callbacks, s.id, "visual"), "pat-inline-link mono"),
                  mk("span", "dim mono", shortPath(s.file)),
                );
                const rt = mk("div", "pat-row-wrap");
                if (s.source) rt.append(btn("YAML", () => openSource(callbacks, s.source), "pat-mini-btn"));
                sRow.append(l, rt);
                sList.append(sRow);
              }
              detailCard.append(sList);
            }
          }
          detailCard.scrollIntoView({ behavior: "smooth", block: "nearest" });
        }

        for (const r of rows) {
          const tr = document.createElement("tr");
          const th = mk("th", "pat-sticky-col");
          th.scope = "row";
          const lbl = mk("div", "pat-matrix-row-label mono", r.row_label);
          lbl.title = r.row_label;
          th.append(lbl);
          if (r.pair_label) th.append(mk("div", "dim mono pat-matrix-sub", r.pair_label));
          else if (r.ask_count) th.append(mk("div", "dim mono pat-matrix-sub", `${r.ask_count} asks`));
          tr.append(th);

          for (const c of cols) {
            const cell = r.cells?.[c] || { status: "gap", count: 0, rules: [] };
            const td = mk("td", "pat-matrix-td");
            const covered = cell.status === "covered";
            const cellBtn = btn(
              covered ? String(cell.count) : "∅",
              () => showCellDetail(r, c, cell, cellBtn),
              `pat-matrix-cell ${covered ? "covered" : "gap"} mono`,
            );
            cellBtn.title = cell.hint || (covered ? `${cell.count} rules` : "Gap");
            td.append(cellBtn);
            tr.append(td);
          }
          tbody.append(tr);
        }

        tbl.append(thead, tbody);
        tableWrap.append(tbl);
        body.append(tableWrap, detailCard);
      } catch (err) {
        if (reqId !== wsState.reqId) return;
        body.replaceChildren(mk("div", "pat-err", `Failed to build matrix: ${err.message}`));
      }
    }

    /* ---- Tab 4: Fact Consolidation ---- */
    async function renderConsolidationTab(reqId) {
      panelHost.replaceChildren();
      const toolbar = mk("div", "pat-toolbar");
      const simSel = document.createElement("select");
      simSel.setAttribute("aria-label", "Minimum similarity");
      for (const [v, l] of [["0.70", "≥ 70% similarity"], ["0.75", "≥ 75% similarity"], ["0.85", "≥ 85% similarity"]]) {
        const o = document.createElement("option");
        o.value = v; o.textContent = l;
        if (Math.abs(wsState.conMinSim - Number(v)) < 0.001) o.selected = true;
        simSel.append(o);
      }
      simSel.onchange = () => { wsState.conMinSim = Number(simSel.value); wsState.conOffset = 0; loadActiveTab(); };
      toolbar.append(simSel);

      const body = mk("div", "pat-stack");
      body.append(mk("div", "dim pat-loading", "Scanning batch evidence with few emitters…"));
      panelHost.append(toolbar, body);

      try {
        const params = new URLSearchParams({
          min_similarity: String(wsState.conMinSim),
          offset: String(wsState.conOffset),
          q: wsState.query,
          limit: "40",
        });
        const data = await req("GET", "/api/explore/patterns/consolidation?" + params);
        if (reqId !== wsState.reqId) return;
        body.replaceChildren();

        const kpi = mk("div", "pat-summary-bar");
        kpi.append(
          mk("span", "mono", `Single-rule batch_evidence kinds: ${data.single_rule_batch_kinds} / ${data.total_batch_kinds}`),
          mk("span", "pat-pill accent mono", `${data.total_targets} consolidation target${data.total_targets === 1 ? "" : "s"}`),
        );
        if (data.offset > 0) {
          kpi.append(btn("← Previous", () => { wsState.conOffset = Math.max(0, data.offset - data.limit); loadActiveTab(); }, "pat-mini-btn"));
        }
        if (data.next_offset != null) {
          kpi.append(btn("Next →", () => { wsState.conOffset = data.next_offset; loadActiveTab(); }, "pat-mini-btn"));
        }
        body.append(kpi);
        body.append(mk("div", "dim", "Some consumers read evidence without listing its kind. Compare declared examples and possible asks, then test removal."));
        if (data.coverage_error) body.append(mk("div", "pat-alert red", data.coverage_error));

        if (!(data.targets || []).length) {
          body.append(mk("div", "dim pat-empty", "No consolidation targets match the current filter."));
          return;
        }

        for (const t of data.targets) {
          const card = mk("article", "pat-cluster-card");
          const head = mk("div", "pat-card-head");
          const left = mk("div", "pat-row-wrap");
          left.append(
            simPill(t.top_match?.similarity),
            btn(t.rule_id, () => openRule(callbacks, t.rule_id, "visual"), "pat-inline-link mono pat-rule-id"),
            mk("span", "pat-pill purple mono", `batch_evidence:${t.batch_evidence_kind}`),
            mk("span", "pat-mini-tag mono", `${t.kind_rule_count} rule${t.kind_rule_count === 1 ? "" : "s"}`),
          );
          if (t.matches_canonical) {
            left.append(mk("span", "pat-pill green", "canonical match"));
          } else {
            left.append(mk("span", "pat-pill amber", "cross-domain sibling"));
          }

          const diffHost = mk("div", "pat-inline-diff hidden");
          const right = mk("div", "pat-row-wrap");
          if (t.top_match?.id) {
            const alignBtn = btn("Align diff", () => {
              toggleInlineAlignment(diffHost, t.rule_id, t.top_match.id, alignBtn, callbacks, wsState.alignCache);
            }, "pat-mini-btn");
            const draftBtn = btn("Draft Template", () => {
              draftTemplateModal([t.rule_id, t.top_match.id], callbacks, draftBtn);
            }, "pat-mini-btn");
            right.append(alignBtn, draftBtn);
          }
          if (t.source) right.append(btn("YAML", () => openSource(callbacks, t.source), "pat-mini-btn"));
          head.append(left, right);
          card.append(head);

          if (t.evidence_routes?.length) {
            const routes = mk("details", "pat-details");
            routes.append(mk("summary", "", `Registered evidence routes (${t.evidence_routes.length})`));
            for (const r of t.evidence_routes) {
              const row = mk("div", "pat-row-wrap");
              row.append(mk("span", "pat-pill mono", r.consumer),
                         mk("span", "dim", `${r.role} · ${r.scope} · ${r.usage} · ${r.asks.length} asks`),
                         mk("span", "mono", r.handler));
              routes.append(row);
            }
            card.append(routes);
          }
          for (const [label, asks] of [["Declared for this rule", t.declared_asks], ["Possible for this kind", t.potential_asks]]) {
            const uses = mk("details", "pat-details");
            uses.append(mk("summary", "", `${label} (${asks?.length ?? 0})`));
            const links = mk("div", "pat-row-wrap");
            for (const id of asks || []) links.append(btn(id, () => openRule(callbacks, id, "visual"), "pat-inline-link mono"));
            uses.append(links);
            card.append(uses);
          }
          if (t.top_match) {
            const matchRow = mk("div", "pat-member-row");
            const mL = mk("div", "pat-row-wrap");
            mL.append(
              mk("span", "dim", "Closest grammar:"),
              btn(t.top_match.id, () => openRule(callbacks, t.top_match.id, "visual"), "pat-inline-link mono"),
              mk("span", "dim mono", `→ ${t.top_match.semantic}`),
              mk("span", "dim", formatContractDiffNote(t.top_match)),
              mk("span", "dim mono", shortPath(t.top_match.file)),
            );
            if (t.other_match_count > 0) {
              mL.append(mk("span", "dim mono", `(+${t.other_match_count} more)`));
            }
            const mR = mk("div", "pat-row-wrap");
            if (t.top_match.source) mR.append(btn("Match YAML", () => openSource(callbacks, t.top_match.source), "pat-mini-btn"));
            matchRow.append(mL, mR);
            card.append(matchRow);
            if (t.top_match.abstraction_hint) {
              card.append(mk("div", "pat-hint-line", t.top_match.abstraction_hint));
            }
          }
          card.append(diffHost);
          body.append(card);
        }
      } catch (err) {
        if (reqId !== wsState.reqId) return;
        body.replaceChildren(mk("div", "pat-err", `Failed to scan consolidation targets: ${err.message}`));
      }
    }

    /* ---- Tab 5: Shared Template Catalog ---- */
    async function renderTemplatesTab(reqId) {
      panelHost.replaceChildren();
      const toolbar = mk("div", "pat-toolbar");

      const kindSel = document.createElement("select");
      kindSel.setAttribute("aria-label", "Template kind");
      for (const [v, l] of [["all", "Premises & Asks"], ["premise", "Premise templates"], ["ask", "Ask templates"]]) {
        const o = document.createElement("option");
        o.value = v; o.textContent = l;
        if (wsState.tmplKind === v) o.selected = true;
        kindSel.append(o);
      }
      kindSel.onchange = () => { wsState.tmplKind = kindSel.value; loadActiveTab(); };

      const localLbl = mk("label", "pat-inline-check");
      const localCb = document.createElement("input");
      localCb.type = "checkbox";
      localCb.checked = wsState.tmplIncludeLocal;
      localCb.onchange = () => { wsState.tmplIncludeLocal = localCb.checked; loadActiveTab(); };
      localLbl.append(localCb, mk("span", "", "Include file-local templates"));

      toolbar.append(kindSel, localLbl);
      const body = mk("div", "pat-stack");
      body.append(mk("div", "dim pat-loading", "Loading reusable template catalog…"));
      panelHost.append(toolbar, body);

      try {
        const params = new URLSearchParams({
          kind: wsState.tmplKind,
          include_local: String(wsState.tmplIncludeLocal),
          q: wsState.query,
          limit: "100",
        });
        const data = await req("GET", "/api/explore/templates?" + params);
        if (reqId !== wsState.reqId) return;
        body.replaceChildren();

        const summary = mk("div", "pat-summary-bar");
        summary.append(
          mk("span", "mono", `Shared library templates: ${data.shared_template_count || 0} · Local templates: ${data.local_template_count || 0}`),
          mk("span", "pat-pill accent mono", `${data.total || 0} shown`),
        );
        body.append(summary);

        if (!(data.templates || []).length) {
          body.append(mk("div", "dim pat-empty", "No shared templates match the current filter. Use Draft Shared Library on a cross-file cluster to extract one, or check 'Include file-local templates'."));
          return;
        }

        for (const t of data.templates) {
          const card = mk("article", "pat-cluster-card");
          const head = mk("div", "pat-card-head");
          const left = mk("div", "pat-row-wrap");
          left.append(
            mk("span", `pat-pill ${t.scope === "shared" ? "green" : ""}`, t.scope === "shared" ? "shared library" : "local"),
            mk("span", "pat-pill accent", t.kind),
            mk("b", "mono", t.name),
            mk("span", "pat-mini-tag mono", `${t.usage_count} variant${t.usage_count === 1 ? "" : "s"} · ${t.using_file_count} file${t.using_file_count === 1 ? "" : "s"}`),
            mk("span", "dim mono", `${t.pack}/${t.rel_path}`),
          );
          const right = mk("div", "pat-row-wrap");
          if (t.scope === "shared") {
            const alias = t.suggested_alias || "shared";
            const copySnippet = [
              "template_imports:",
              `  ${alias}: ${t.import_spec_same_pack}  # or ${t.import_spec_cross_pack} from another pack`,
              `${t.kind === "ask" ? "ask_variants" : "variants"}:`,
              `  - id: ${t.kind === "ask" ? "ask/new-variant" : "arithmetic/new-variant"}`,
              `    template: ${alias}/${t.name}`,
              ...(t.parameter_names?.length ? ["    arguments:", ...t.parameter_names.map((p) => `      ${p}: ...`)] : []),
            ].join("\n") + "\n";
            right.append(btn("Import Snippet", () => {
              openExport(callbacks, `Import Snippet — ${t.name}`, copySnippet, "");
            }, "pat-mini-btn primary"));
          }
          if (t.source) right.append(btn("Library YAML", () => openSource(callbacks, t.source), "pat-mini-btn"));
          head.append(left, right);
          card.append(head);

          if (t.description) card.append(mk("div", "pat-hint-line", t.description));
          if (t.skeleton) card.append(mk("code", "pat-skeleton", t.skeleton));
          if (t.parameter_names?.length) {
            const pRow = mk("div", "pat-row-wrap");
            pRow.append(mk("span", "dim", "Parameters:"));
            for (const p of t.parameter_names) pRow.append(mk("span", "pat-mini-tag mono", p));
            card.append(pRow);
          }
          if (t.sample_variants?.length) {
            const vRow = mk("div", "pat-row-wrap");
            vRow.append(mk("span", "dim", "Variants:"));
            for (const v of t.sample_variants) {
              vRow.append(btn(v.id, () => openRule(callbacks, v.id, "visual"), "pat-inline-link mono"));
            }
            card.append(vRow);
          }
          body.append(card);
        }
      } catch (err) {
        if (reqId !== wsState.reqId) return;
        body.replaceChildren(mk("div", "pat-err", `Failed to load template catalog: ${err.message}`));
      }
    }

    async function loadActiveTab() {
      const reqId = ++wsState.reqId;
      if (wsState.tab === "clusters") return renderClustersTab(reqId);
      if (wsState.tab === "motifs") return renderMotifsTab(reqId);
      if (wsState.tab === "symmetry") return renderSymmetryTab(reqId);
      if (wsState.tab === "templates") return renderTemplatesTab(reqId);
      return renderConsolidationTab(reqId);
    }

    renderTabs();
    await loadActiveTab();
  }

  window.RulekitExplorePatterns = {
    mountRuleNeighbors,
    mountPatternsWorkspace,
    renderAlignmentDiff,
    draftTemplateModal,
    draftSharedTemplateModal,
  };
})();
