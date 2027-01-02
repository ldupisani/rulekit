/* Guided Pack Authoring workspace (#author) — vanilla JS, no build step.
   Shares the single Python backend under src/rulekit/authoring/ via /api/author/*.
   All preview/triage/ripple endpoints are strictly read-only; disk mutations only
   happen on explicit Apply through the firewall-enforced /api/author/apply-patch. */

(() => {
  "use strict";

  const getEl = (id) => document.getElementById(id);
  const mk = (tag, cls = "", text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = String(text);
    return node;
  };
  const btn = (label, onclick, cls = "") => {
    const node = mk("button", cls, label);
    node.type = "button";
    node.onclick = onclick;
    return node;
  };

  async function req(method, url, body) {
    const res = await fetch(url, {
      method,
      headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    });
    const data = await res.json();
    if (!res.ok) {
      const msg = typeof data?.detail === "string"
        ? data.detail
        : (data?.error || `Request failed (${res.status})`);
      throw new Error(msg);
    }
    return data;
  }

  const TABS = ["word", "triage", "draft", "ripple", "card"];
  const authorState = {
    activeTab: "word",
    suggestPayload: null,
    selectedCategories: new Set(),
    stagedOverrides: null,
    stagedLabel: "",
    lastRipple: null,
    cardPayload: null,
    cardPendingAdd: new Set(),
    cardPendingRemove: new Set(),
    paletteLoaded: false,
    paletteTimer: null,
    draftPacks: [],
    draftPacksLoaded: false,
    draftPacksPromise: null,
    draftFilename: "templates/draft.yaml",
    lastDraftCheck: null,
  };

  function setAuthorStatus(text, kind = "") {
    const box = getEl("author-status");
    if (!box) return;
    box.textContent = text;
    box.className = `author-status ${kind || "dim"}`;
  }

  function shortPath(p) {
    if (!p) return "";
    const parts = String(p).split("/");
    const idx = parts.lastIndexOf("packs");
    return idx >= 0 ? parts.slice(idx).join("/") : parts.slice(-3).join("/");
  }

  function parseCsv(raw) {
    return String(raw || "")
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
  }

  function setTab(next) {
    const tab = TABS.includes(next) ? next : "word";
    authorState.activeTab = tab;
    for (const name of TABS) {
      const tabBtn = getEl(`author-tab-${name}`);
      const panel = getEl(`author-panel-${name}`);
      const on = name === tab;
      if (tabBtn) {
        tabBtn.classList.toggle("on", on);
        tabBtn.setAttribute("aria-selected", String(on));
        tabBtn.tabIndex = on ? 0 : -1;
      }
      if (panel) panel.classList.toggle("hidden", !on);
    }
    if (tab === "card" && !authorState.paletteLoaded) {
      loadPalette();
    }
    if (tab === "draft" && !authorState.draftPacksLoaded) {
      loadDraftPacks();
    }
  }

  function ensureAuthorWorkspace(tab) {
    if (typeof window.RulekitAuthorHost?.switchToAuthor === "function") {
      window.RulekitAuthorHost.switchToAuthor();
    }
    if (tab) setTab(tab);
  }

  /* ======================================================================== */
  /* 1. ADD WORD ("BEHAVES LIKE...")                                          */
  /* ======================================================================== */

  function selectedWordSenses() {
    const boxes = document.querySelectorAll('input[name="author-sense"]:checked');
    return [...boxes].map((b) => b.value);
  }

  function setWordSenses(senses) {
    const want = new Set(senses || []);
    document.querySelectorAll('input[name="author-sense"]').forEach((box) => {
      box.checked = want.has(box.value);
    });
  }

  function renderCollisionCard(collision) {
    const host = getEl("author-word-collision");
    if (!host) return;
    host.replaceChildren();
    if (!collision) {
      host.classList.add("hidden");
      return;
    }
    const warnings = collision.warnings || [];
    if (!warnings.length && !collision.quarantined && !collision.exists_in_lexicon) {
      host.classList.remove("hidden");
      host.append(
        mk("div", "author-card-head"),
      );
      host.firstChild.append(
        mk("span", "pane-title", "Collision & quarantine check"),
        mk("span", "author-badge ok", "Clean new entry"),
      );
      host.append(mk("p", "dim", "No lexicon collision, homograph conflict, or quarantine entry detected."));
      return;
    }
    host.classList.remove("hidden");
    const head = mk("div", "author-card-head");
    head.append(
      mk("span", "pane-title", "Collision & quarantine check"),
      mk("span", `author-badge ${collision.quarantined ? "fail" : "warn"}`,
        collision.quarantined ? "Quarantined" : `${warnings.length} notice(s)`),
    );
    host.append(head);
    for (const w of warnings) {
      const cls = w.level === "error" ? "fail" : (w.level === "warning" ? "warn" : "accent");
      const row = mk("div", "author-sugg-head");
      row.append(
        mk("span", `author-badge ${cls}`, w.code || w.level),
        mk("span", "", w.message),
      );
      host.append(row);
    }
  }

  function renderWordSuggestions(payload) {
    const host = getEl("author-word-suggestions");
    if (!host) return;
    host.replaceChildren();

    const head = mk("div", "author-card-head");
    const title = mk("div", "pane-title", `2. Recommended categories for “${payload.word}”`);
    title.style.margin = "0";
    const meta = mk(
      "span",
      "dim mono",
      `senses: ${(payload.senses || []).join(", ")} · target: ${shortPath(payload.target_lexicon_file)}`,
    );
    head.append(title, meta);
    host.append(head);

    if (payload.unknown_analogues?.length) {
      host.append(mk("p", "dim", `Unknown analogue(s) ignored: ${payload.unknown_analogues.join(", ")}`));
    }

    const items = payload.suggestions || [];
    if (!items.length) {
      host.append(mk("p", "dim", "No category suggestions found. Supply known analogue words (e.g. apple, orange), an example sentence, or pick categories from the Authoring Palette."));
      return;
    }

    const list = mk("div", "author-sugg-list");
    for (const item of items) {
      const row = mk("label", `author-sugg-row${item.recommended ? " recommended" : ""}`);
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = authorState.selectedCategories.has(item.category);
      cb.onchange = () => {
        if (cb.checked) authorState.selectedCategories.add(item.category);
        else authorState.selectedCategories.delete(item.category);
      };

      const body = mk("div", "author-sugg-body");
      const top = mk("div", "author-sugg-head");
      top.append(
        mk("b", "mono", item.category),
        mk("span", `author-badge ${item.tier === "entry" ? "accent" : ""}`, item.tier),
        mk("span", "author-badge ok", `${item.rules_unlocked} rule(s)`),
      );
      if (item.polarity) {
        top.append(mk("span", "author-badge purple", `polarity ${item.polarity > 0 ? "+1" : "-1"}`));
      }
      if (item.disjoint_with?.length) {
        top.append(mk("span", "author-badge warn", `disjoint: ${item.disjoint_with.slice(0, 3).join(", ")}`));
      }
      body.append(top);
      body.append(mk("div", "dim", item.reason));
      if (item.ancestors?.length) {
        body.append(mk("div", "dim mono", `ancestors: ${item.ancestors.join(" → ")}`));
      }
      row.append(cb, body);
      list.append(row);
    }
    host.append(list);
  }

  function renderStagedSnippets(snippets) {
    const host = getEl("author-word-snippets");
    if (!host) return;
    host.replaceChildren();
    if (!snippets?.length) {
      host.classList.add("hidden");
      return;
    }
    host.classList.remove("hidden");
    host.append(mk("div", "pane-title", `3. Staged YAML patch (${snippets.length} file${snippets.length === 1 ? "" : "s"})`));
    for (const s of snippets) {
      host.append(
        mk("div", "dim mono", `${s.role} · ${shortPath(s.file)}`),
        mk("pre", "author-code", s.snippet),
      );
    }
  }

  async function runWordSuggest(ev) {
    if (ev) ev.preventDefault();
    const word = getEl("author-word-input")?.value?.trim();
    if (!word) {
      setAuthorStatus("Enter a word to suggest placement.", "err");
      return;
    }
    const analogues = parseCsv(getEl("author-analogues-input")?.value);
    const senses = selectedWordSenses();
    const sentence = getEl("author-sentence-input")?.value?.trim();
    const includeInternal = Boolean(getEl("author-include-internal")?.checked);

    setAuthorStatus(`Analyzing placement for “${word}”…`);
    try {
      const payload = await req("POST", "/api/author/word-suggest", {
        word,
        analogues,
        senses: senses.length ? senses : null,
        sentences: sentence ? [sentence] : [],
        include_internal: includeInternal,
      });
      authorState.suggestPayload = payload;
      authorState.selectedCategories = new Set(
        (payload.suggestions || []).filter((s) => s.recommended).map((s) => s.category),
      );
      if (!senses.length && payload.senses?.length) {
        setWordSenses(payload.senses);
      }
      const pluralInput = getEl("author-plural-input");
      if (pluralInput && !pluralInput.value.trim() && payload.inflections?.plural) {
        pluralInput.placeholder = `auto: ${payload.inflections.plural}`;
      }
      renderCollisionCard(payload.collision);
      renderWordSuggestions(payload);
      renderStagedSnippets([]);
      const prevBtn = getEl("author-word-preview-btn");
      if (prevBtn) prevBtn.disabled = false;
      setAuthorStatus(`Suggested ${(payload.suggestions || []).length} candidate category(ies) for “${payload.word}”.`, "ok");
    } catch (err) {
      setAuthorStatus(err.message, "err");
    }
  }

  async function runWordPreview() {
    const word = getEl("author-word-input")?.value?.trim();
    if (!word) return;
    const senses = selectedWordSenses();
    const effectiveSenses = senses.length ? senses : (authorState.suggestPayload?.senses || ["noun"]);
    const categories = [...authorState.selectedCategories];
    const plural = getEl("author-plural-input")?.value?.trim() || null;
    const canaryLimit = Number(getEl("author-ripple-canary-limit")?.value ?? 40);

    setAuthorStatus(`Shadow-compiling “${word}” across ${categories.length} category(ies) & running scoped canary…`);
    try {
      const data = await req("POST", "/api/author/word-preview", {
        word,
        senses: effectiveSenses,
        categories,
        plural,
        canary_limit: canaryLimit,
        run_canary: canaryLimit > 0,
      });
      renderStagedSnippets(data.snippets || []);
      authorState.stagedOverrides = data.overrides || null;
      authorState.stagedLabel = `Add Word “${data.word}” (${Object.keys(data.overrides || {}).length} file(s))`;
      authorState.lastRipple = data.ripple || null;
      renderRippleResults(data.ripple, authorState.stagedLabel);
      const applyWordBtn = getEl("author-word-apply-btn");
      if (applyWordBtn) {
        applyWordBtn.disabled = !(data.ripple?.ok && Object.keys(data.overrides || {}).length > 0);
      }
      setTab("ripple");
      setAuthorStatus(
        data.ripple?.ok
          ? (data.ripple.ready_to_save
            ? `Shadow compile OK in ${data.ripple.compile_ms}ms · 0 blocking issues.`
            : `Shadow compile OK with ${data.ripple.blocking_issues} blocking issue(s) — inspect before saving.`)
          : `Shadow compile failed: ${data.ripple?.error || "unknown error"}`,
        data.ripple?.ok && data.ripple?.ready_to_save ? "ok" : "err",
      );
    } catch (err) {
      setAuthorStatus(err.message, "err");
    }
  }

  /* ======================================================================== */
  /* 2. PASSAGE-FIRST TRIAGE                                                  */
  /* ======================================================================== */

  function renderTriageResults(data) {
    const host = getEl("author-triage-results");
    if (!host) return;
    host.replaceChildren();

    // 4-stage pipeline status strip
    const strip = mk("div", "author-stage-strip");
    for (const st of data.stages || []) {
      const tile = mk("div", `author-stage-tile ${st.status || ""}`);
      tile.append(
        mk("div", "author-kpi-label", st.label),
        mk("div", "author-kpi-val", st.status === "ok" ? "Pass" : (st.status === "fail" ? "Blocked" : "Pending")),
        mk("div", "dim", st.summary || ""),
      );
      strip.append(tile);
    }
    host.append(strip);

    // Primary diagnosis banner
    const diag = mk("div", "author-card");
    const head = mk("div", "author-card-head");
    const stageCls = (data.expected_match ?? data.committed) ? "ok" : "fail";
    head.append(
      mk("b", "", data.headline || "Diagnosis"),
      mk("span", `author-badge ${stageCls}`, data.diagnosis_stage || "unknown"),
    );
    diag.append(head, mk("p", "", data.recommendation || ""));
    if (data.decline_reason) {
      diag.append(mk("p", "dim mono", `Decline reason · ${data.decline_reason}`));
    }
    if (data.unmatched_question_units?.length) {
      diag.append(mk("p", "dim", `Outside the ask match · ${data.unmatched_question_units.join(" ")}`));
    }

    const isExpectedDecline = data.diagnosis_stage === "expected_decline";
    const actions = mk("div", "author-btn-row");
    if (data.unknown_tokens?.length && !isExpectedDecline) {
      const tok = data.unknown_tokens[0];
      actions.append(btn(`Add “${tok.word}” in Word Wizard →`, () => {
        openWordWizard({ word: tok.word, sentence: tok.sentence || data.text });
      }, "primary"));
    }
    actions.append(btn("Inspect in Analyze →", () => {
      window.RulekitAuthorHost?.openAnalyzeText?.(data.text);
    }));
    diag.append(actions);
    host.append(diag);

    // Category / compatibility near-miss fixes (omitted when decline was expected)
    if (!isExpectedDecline && data.category_fix_candidates?.length) {
      const card = mk("div", "author-card");
      card.append(mk("div", "pane-title", "Near-miss rules blocked only by category or frame gates"));
      for (const c of data.category_fix_candidates) {
        const row = mk("div", "author-sugg-row");
        const body = mk("div", "author-sugg-body");
        const top = mk("div", "author-sugg-head");
        top.append(
          mk("b", "mono", c.rule_id),
          mk("span", "author-badge accent", `${c.match_pct}% match`),
          mk("span", "author-badge warn", c.stage),
        );
        body.append(top, mk("div", "dim", c.verdict));
        for (const sc of c.suggested_categories || []) {
          const hint = mk("div", "author-sugg-head");
          hint.append(
            mk("span", "dim", "Extend category:"),
            btn(sc.category, () => window.RulekitAuthorHost?.openExplore?.("category", sc.category), "explore-node"),
            sc.bound_word ? btn(`Word Card: ${sc.bound_word}`, () => openWordCard(sc.bound_word)) : mk("span"),
          );
          body.append(hint);
        }
        row.append(body);
        card.append(row);
      }
      host.append(card);
    }

    // Closest shared library templates (prefer importing via template_imports)
    if (!isExpectedDecline && data.closest_shared_templates?.length) {
      const card = mk("div", "author-card");
      card.append(mk("div", "pane-title", "Closest shared templates (reuse via template_imports)"));
      for (const st of data.closest_shared_templates) {
        const row = mk("div", "author-palette-row");
        const left = mk("div", "author-sugg-body");
        const headRow = mk("div", "author-sugg-head");
        headRow.append(
          mk("b", "mono", `${st.pack}:${st.rel_path}#${st.name}`),
          mk("span", "author-badge ok", `${st.similarity}% aligned`),
          mk("span", "dim", `via ${st.sample_variant || st.kind}`),
        );
        left.append(headRow);
        if (st.description) left.append(mk("div", "dim", st.description));
        const right = mk("div", "author-btn-row");
        if (st.source_file) {
          right.append(btn("Open Library YAML", () => {
            window.RulekitAuthorHost?.openSource?.({ path: st.source_file, line: st.source_line || 1 });
          }));
        }
        row.append(left, right);
        card.append(row);
      }
      host.append(card);
    }

    // Closest existing rules/templates
    if (!isExpectedDecline && data.closest_templates?.length) {
      const card = mk("div", "author-card");
      card.append(mk("div", "pane-title", "Closest existing rules & templates (prefer adding a variant)"));
      for (const tpl of data.closest_templates) {
        const row = mk("div", "author-palette-row");
        const left = mk("div", "author-sugg-body");
        const headRow = mk("div", "author-sugg-head");
        headRow.append(
          btn(tpl.id, () => window.RulekitAuthorHost?.openExplore?.("rule", tpl.id), "explore-node"),
          mk("span", "author-badge accent", `${tpl.similarity}% aligned similarity`),
          mk("span", "dim", `emits/consumer: ${(tpl.emits_or_consumer || []).join(", ")}`),
        );
        left.append(headRow);
        if (tpl.skeleton) {
          left.append(mk("code", "dim", tpl.skeleton));
        }
        const right = mk("div", "author-btn-row");
        if (tpl.source_file) {
          right.append(btn("Open YAML", () => {
            window.RulekitAuthorHost?.openSource?.({ path: tpl.source_file, line: tpl.source_line || 1 });
          }));
        }
        row.append(left, right);
        card.append(row);
      }
      host.append(card);
    }

    // Emitted facts & dead-fact check (also shown on expected_decline to confirm which boundary fired)
    if (data.emitted_facts?.length || (!isExpectedDecline && data.dead_facts?.length)) {
      const card = mk("div", "author-card");
      card.append(mk("div", "pane-title", "Fact → Ask → Consumer reachability"));
      if (data.coverage_error) card.append(mk("div", "dim", data.coverage_error));
      if (!isExpectedDecline && data.dead_facts?.length) {
        card.append(mk("div", "dim", `No declared path found for ${data.dead_facts.join(", ")}`));
      }
      for (const f of data.emitted_facts || []) {
        const row = mk("div", "author-palette-row");
        row.append(
          mk("span", "mono", `${f.fact} ← ${f.source}`),
          mk("span", "dim", `${f.querying_ask_count} possible asks from consumer contracts`),
        );
        if (f.observed_asks?.length) row.append(mk("span", "dim", `Credited in this reading · ${f.observed_asks.join(", ")}`));
        if (f.check_only) row.append(mk("span", "dim", "Used only for eligibility or guard checks"));
        if (f.declared_asks?.length) row.append(mk("span", "dim", `Examples for this rule · ${f.declared_asks.join(", ")}`));
        card.append(row);
      }
      host.append(card);
    }

    // Starter YAML scaffold
    if (!isExpectedDecline && data.scaffold) {
      const card = mk("div", "author-card");
      const head2 = mk("div", "author-card-head");
      const t = mk("div", "pane-title", "Starter YAML scaffold");
      t.style.margin = "0";
      const copyBtn = btn("Copy YAML", async () => {
        try { await navigator.clipboard.writeText(data.scaffold); } catch {}
        copyBtn.textContent = "Copied ✓";
        setTimeout(() => { copyBtn.textContent = "Copy YAML"; }, 1200);
      });
      head2.append(t, copyBtn);
      card.append(head2, mk("pre", "author-code", data.scaffold));
      host.append(card);
    }
  }

  async function runTriage(ev) {
    if (ev) ev.preventDefault();
    const text = getEl("author-triage-text")?.value?.trim();
    if (!text) {
      setAuthorStatus("Enter a passage to diagnose.", "err");
      return;
    }
    const expectDecline = !!getEl("author-triage-decline")?.checked;
    const rawExp = !expectDecline && getEl("author-triage-expected")?.value?.trim();
    const expectedValue = rawExp ? (Number.isFinite(Number(rawExp)) ? Number(rawExp) : rawExp) : null;
    setAuthorStatus("Running 4-stage passage triage…");
    try {
      const data = await req("POST", "/api/author/triage-passage", {
        text,
        expected_value: expectedValue,
        expect_decline: expectDecline,
        reference_year: new Date().getFullYear(),
      });
      renderTriageResults(data);
      setAuthorStatus(data.headline || "Triage complete.", data.expected_match === false ? "err" : (data.committed || data.expected_match ? "ok" : ""));
    } catch (err) {
      setAuthorStatus(err.message, "err");
    }
  }

  /* ======================================================================== */
  /* 3. PRE-SAVE DRY-RUN RIPPLE & SCOPED CANARY                               */
  /* ======================================================================== */

  function renderRippleResults(ripple, sourceLabel = "") {
    const host = getEl("author-ripple-results");
    const srcEl = getEl("author-ripple-source");
    const applyBtn = getEl("author-ripple-apply-btn");
    if (srcEl) srcEl.textContent = sourceLabel;
    if (applyBtn) {
      applyBtn.disabled = !(ripple?.ok && authorState.stagedOverrides && Object.keys(authorState.stagedOverrides).length > 0);
    }
    if (!host) return;
    host.replaceChildren();
    if (!ripple) return;

    if (!ripple.ok) {
      const errCard = mk("div", "author-card");
      errCard.append(
        mk("div", "author-badge fail", "Shadow compile rejected"),
        mk("pre", "author-code", ripple.error || "Unknown compile error"),
      );
      host.append(errCard);
      return;
    }

    // KPI summary strip
    const canary = ripple.canary || {};
    const blast = ripple.blast_radius || {};
    const kpis = mk("div", "author-kpi-grid");
    const tiles = [
      {
        label: "Pre-Save Verdict",
        val: ripple.ready_to_save ? "Ready to Save" : `${ripple.blocking_issues} Blocker(s)`,
        cls: ripple.ready_to_save ? "ok" : "fail",
      },
      {
        label: "Shadow Compile",
        val: `${ripple.compile_ms} ms`,
        cls: "ok",
      },
      {
        label: "Blast Radius",
        val: `${blast.affected_rule_count || 0} rules · ${blast.affected_ask_count || 0} asks`,
        cls: "",
      },
      {
        label: "Conflicts & New Lint",
        val: `${(ripple.conflicts || []).length} conflicts · ${(ripple.new_lint || []).length} lint`,
        cls: ((ripple.conflicts || []).length || (ripple.new_lint || []).some((l) => l.level === "error")) ? "fail" : "ok",
      },
      {
        label: "Scoped Canary",
        val: canary.probes_checked
          ? `${canary.probes_passed}/${canary.probes_checked} (${(canary.regressions || []).length} reg)`
          : "Skipped / 0 affected",
        cls: (canary.regressions || []).length ? "fail" : "ok",
      },
    ];
    for (const t of tiles) {
      const tile = mk("div", `author-kpi-tile ${t.cls}`);
      tile.append(mk("div", "author-kpi-label", t.label), mk("div", "author-kpi-val", t.val));
      kpis.append(tile);
    }
    host.append(kpis);

    // Structural diff
    const d = ripple.diff || {};
    const diffCard = mk("div", "author-card");
    diffCard.append(mk("div", "pane-title", "Structural diff (base → shadow)"));
    const diffLines = [];
    if (d.added_words?.length) diffLines.push(`+ Words (${d.added_words.length}): ${d.added_words.join(", ")}`);
    if (d.modified_words?.length) diffLines.push(`~ Modified words (${d.modified_words.length}): ${d.modified_words.join(", ")}`);
    if (d.removed_words?.length) diffLines.push(`- Removed words (${d.removed_words.length}): ${d.removed_words.join(", ")}`);
    if (d.added_categories?.length) diffLines.push(`+ Categories: ${d.added_categories.join(", ")}`);
    for (const ch of d.category_changes || []) {
      const parts = [];
      if (ch.added_members?.length) parts.push(`+${ch.added_members.join(", ")}`);
      if (ch.removed_members?.length) parts.push(`-${ch.removed_members.join(", ")}`);
      if (ch.parent_changed) parts.push("parent changed");
      if (ch.frames_changed) parts.push("frames changed");
      diffLines.push(`~ Category ${ch.category}: ${parts.join(" · ")} (ancestors: ${(ch.ancestors || []).join(" → ")})`);
    }
    if (d.added_rules?.length) diffLines.push(`+ Rules: ${d.added_rules.join(", ")}`);
    if (d.modified_rules?.length) diffLines.push(`~ Modified rules: ${d.modified_rules.join(", ")}`);
    if (d.added_asks?.length) diffLines.push(`+ Asks: ${d.added_asks.join(", ")}`);
    if (d.modified_asks?.length) diffLines.push(`~ Modified asks: ${d.modified_asks.join(", ")}`);
    diffCard.append(
      diffLines.length
        ? mk("pre", "author-code", diffLines.join("\n"))
        : mk("p", "dim", "No structural registry delta detected against live packs."),
    );
    host.append(diffCard);

    // Conflicts & delta lint findings
    if ((ripple.conflicts || []).length || (ripple.new_lint || []).length) {
      const card = mk("div", "author-card");
      card.append(mk("div", "pane-title", "Conflicts & newly introduced lint findings"));
      for (const c of ripple.conflicts || []) {
        const row = mk("div", "author-sugg-head");
        row.append(mk("span", "author-badge fail", c.kind), mk("span", "", c.message));
        card.append(row);
      }
      for (const f of ripple.new_lint || []) {
        const row = mk("div", "author-sugg-head");
        row.append(
          mk("span", `author-badge ${f.level === "error" ? "fail" : "warn"}`, f.code),
          mk("span", "", f.message),
        );
        card.append(row);
      }
      host.append(card);
    }

    // Rule readiness checklists
    if ((ripple.readiness || []).length) {
      const card = mk("div", "author-card");
      card.append(mk("div", "pane-title", "Rule readiness checklist (new & edited rules/asks)"));
      for (const r of ripple.readiness) {
        card.append(mk("b", "mono", `${r.kind} · ${r.id}`));
        for (const ck of r.checks || []) {
          const cls = ck.status === "pass" ? "ok" : (ck.status === "fail" ? "fail" : "warn");
          const row = mk("div", "author-palette-row");
          row.append(
            mk("span", "", `${ck.label}: ${ck.message}`),
            mk("span", `author-badge ${cls}`, ck.status),
          );
          card.append(row);
          if (ck.suggested_yaml) {
            const det = mk("details", "pat-details");
            det.append(mk("summary", "", "Convert to shared template variant (YAML preview)"));
            const copyBtn = btn("Copy Variant YAML", async () => {
              try { await navigator.clipboard.writeText(ck.suggested_yaml); } catch {}
              copyBtn.textContent = "Copied ✓";
              setTimeout(() => { copyBtn.textContent = "Copy Variant YAML"; }, 1200);
            });
            det.append(copyBtn, mk("pre", "author-code", ck.suggested_yaml));
            card.append(det);
          }
        }
      }
      host.append(card);
    }

    // Proactive closest existing rules before saving (Phase 4)
    if ((ripple.similar_rules || []).length) {
      const card = mk("div", "author-card");
      card.append(
        mk("div", "pane-title", "Closest Existing Rules (Before You Save)"),
        mk("p", "dim", "Your draft adds or edits rule(s) closely matching existing pack rules. Consider extending a shared template or parent category instead of duplicating syntax."),
      );
      const bucketLabels = {
        merge_template: ["Merge / Template", "accent"],
        cross_domain_twin: ["Cross-Domain Twin", "warn"],
        subsumption: ["Subsumption", "warn"],
        paraphrase_sibling: ["Paraphrase Sibling", "ok"],
      };
      for (const entry of ripple.similar_rules) {
        const hdr = mk("div", "author-sugg-head");
        hdr.style.marginTop = "6px";
        hdr.append(
          mk("b", "mono", entry.rule_id),
          mk("span", "author-badge accent", entry.kind),
          mk("span", "dim mono", entry.semantic || ""),
        );
        card.append(hdr);
        for (const n of entry.neighbors || []) {
          const [bLabel, bCls] = bucketLabels[n.bucket] || [n.bucket || "match", "accent"];
          const row = mk("div", "author-palette-row");
          const left = mk("div", "author-sugg-body");
          const top = mk("div", "author-sugg-head");
          top.append(
            mk("span", "author-badge ok", `${Math.round((n.similarity || 0) * 100)}%`),
            btn(n.id, () => window.RulekitAuthorHost?.openExplore?.("rule", n.id), "explore-node"),
            mk("span", `author-badge ${bCls}`, bLabel),
            mk("span", "dim mono", n.semantic || ""),
          );
          left.append(top);
          if (n.abstraction_hint) left.append(mk("div", "dim", n.abstraction_hint));
          const right = mk("div", "author-btn-row");
          if (n.source) {
            right.append(btn("Open YAML", () => window.RulekitAuthorHost?.openSource?.(n.source)));
          }
          row.append(left, right);
          card.append(row);
        }
      }
      host.append(card);
    }

    // Sanity specimens
    if ((ripple.specimens || []).length) {
      const card = mk("div", "author-card");
      card.append(mk("div", "pane-title", "Generated sanity specimens (shadow registry)"));
      for (const sp of ripple.specimens) {
        const row = mk("div", "author-palette-row");
        const left = mk("div");
        left.append(
          mk("div", "serif", sp.text),
          mk("div", "dim mono", `${sp.rule_id} · seed ${sp.seed}${sp.locked_word ? ` · word=${sp.locked_word}` : ""}`),
        );
        row.append(left, mk("span", `author-badge ${sp.matched ? "ok" : "warn"}`, sp.matched ? "matched" : "unmatched"));
        card.append(row);
      }
      host.append(card);
    }

    // Canary regressions / review changes
    if ((canary.regressions || []).length || (canary.review_changes || []).length) {
      const card = mk("div", "author-card");
      card.append(mk("div", "pane-title", "Scoped canary regressions & review shifts"));
      for (const reg of canary.regressions || []) {
        const row = mk("div", "author-sugg-row");
        const body = mk("div", "author-sugg-body");
        body.append(
          mk("b", "mono", `${reg.id} (expected ${JSON.stringify(reg.expected)}, got ${JSON.stringify(reg.actual)})`),
          mk("div", "serif", reg.text),
          mk("div", "dim", reg.reason || ""),
        );
        row.append(body);
        card.append(row);
      }
      for (const ch of canary.review_changes || []) {
        card.append(mk("div", "dim", `Review ${ch.review_id} (${ch.rule_id}): ${ch.before} → ${ch.after} — ${ch.sentence}`));
      }
      host.append(card);
    }
  }

  async function runDryRunOverrides(overrides, label = "Unsaved draft") {
    if (!overrides || !Object.keys(overrides).length) {
      setAuthorStatus("Open a pack YAML file in the YAML Editor first to run Dry-Run Ripple.", "err");
      return;
    }
    ensureAuthorWorkspace("ripple");
    const canaryLimit = Number(getEl("author-ripple-canary-limit")?.value ?? 40);
    authorState.stagedOverrides = overrides;
    authorState.stagedLabel = label;
    setAuthorStatus(`Shadow-compiling ${label}…`);
    try {
      const ripple = await req("POST", "/api/author/dry-run-ripple", {
        overrides,
        canary_limit: canaryLimit,
        run_canary: canaryLimit > 0,
      });
      authorState.lastRipple = ripple;
      renderRippleResults(ripple, label);
      setAuthorStatus(
        ripple.ok
          ? (ripple.ready_to_save
            ? `Dry-Run OK in ${ripple.compile_ms}ms · 0 blocking issues.`
            : `Dry-Run found ${ripple.blocking_issues} blocking issue(s).`)
          : `Shadow compile error: ${ripple.error}`,
        ripple.ok && ripple.ready_to_save ? "ok" : "err",
      );
    } catch (err) {
      setAuthorStatus(err.message, "err");
    }
  }

  async function applyStagedOverrides() {
    if (!authorState.stagedOverrides || !Object.keys(authorState.stagedOverrides).length) return;
    const count = Object.keys(authorState.stagedOverrides).length;
    setAuthorStatus(`Writing ${count} file(s) atomically and reloading registry…`);
    try {
      const res = await req("POST", "/api/author/apply-patch", {
        overrides: authorState.stagedOverrides,
      });
      if (!res.ok) {
        setAuthorStatus(`Apply rejected & rolled back: ${res.error}`, "err");
        return;
      }
      authorState.stagedOverrides = null;
      const applyWordBtn = getEl("author-word-apply-btn");
      const applyRippleBtn = getEl("author-ripple-apply-btn");
      if (applyWordBtn) applyWordBtn.disabled = true;
      if (applyRippleBtn) applyRippleBtn.disabled = true;
      window.RulekitAuthorHost?.onProjectMutated?.(res);
      setAuthorStatus(`Applied ${(res.written || []).length} file(s) · fingerprint ${res.fingerprint}.`, "ok");
    } catch (err) {
      setAuthorStatus(err.message, "err");
    }
  }

  /* ======================================================================== */
  /* 4. UNIFIED WORD CARD, AUTHORING PALETTE & OVERLAY SCAFFOLD               */
  /* ======================================================================== */

  function renderWordCard(card) {
    const host = getEl("author-card-body");
    if (!host) return;
    host.replaceChildren();

    const summary = mk("div", "author-card");
    const head = mk("div", "author-card-head");
    const left = mk("div", "author-sugg-head");
    left.append(
      mk("b", "mono", card.word),
      mk("span", `author-badge ${card.exists ? "ok" : "warn"}`, card.exists ? "In lexicon" : "Not in lexicon"),
      ...(card.senses || []).map((s) => mk("span", "author-badge accent", s)),
    );
    if (card.quarantine?.quarantined) {
      left.append(mk("span", "author-badge fail", `Quarantined: ${card.quarantine.reason}`));
    }
    const right = mk("div", "author-btn-row");
    if (card.lexicon_file) {
      right.append(btn("Lexicon YAML", () => {
        window.RulekitAuthorHost?.openSource?.({ path: card.lexicon_file, line: card.lexicon_line || 1 });
      }));
    }
    right.append(btn("Explore Uses", () => window.RulekitAuthorHost?.openExplore?.("word", card.word)));
    head.append(left, right);
    summary.append(head);

    const morph = card.morphology || {};
    const morphBits = [];
    if (morph.plural) morphBits.push(`plural: ${morph.plural}`);
    if (morph.singular) morphBits.push(`singular: ${morph.singular}`);
    if (morph.verb_lemma) morphBits.push(`verb lemma: ${morph.verb_lemma}`);
    if (morph.verb_forms?.length) morphBits.push(`forms: ${morph.verb_forms.join(", ")}`);
    const exp = card.rule_exposure || {};
    summary.append(
      mk("div", "dim mono", `${shortPath(card.lexicon_file)}${morphBits.length ? " · " + morphBits.join(" · ") : ""}`),
      mk("div", "dim", `Rule exposure: ${exp.focused_count || 0} focused · ${exp.broad_count || 0} broad · ${exp.condition_count || 0} condition references`),
    );
    host.append(summary);

    // Categories grouped by source file + interactive staging
    const catsCard = mk("div", "author-card");
    catsCard.append(mk("div", "pane-title", `Direct categories by source file (${(card.direct_categories || []).length})`));
    if (!(card.categories_by_file || []).length) {
      catsCard.append(mk("p", "dim", "No direct category memberships declared."));
    }
    for (const grp of card.categories_by_file || []) {
      catsCard.append(mk("div", "dim mono", shortPath(grp.file)));
      const row = mk("div", "author-chip-row");
      for (const item of grp.categories || []) {
        const pendingRm = authorState.cardPendingRemove.has(item.category);
        const chip = mk("span", `author-cat-chip${pendingRm ? " pending-rm" : ""}`);
        chip.append(
          btn(item.category, () => window.RulekitAuthorHost?.openExplore?.("category", item.category)),
          btn(pendingRm ? "↺" : "×", () => {
            if (authorState.cardPendingRemove.has(item.category)) authorState.cardPendingRemove.delete(item.category);
            else authorState.cardPendingRemove.add(item.category);
            renderWordCard(card);
          }),
        );
        row.append(chip);
      }
      catsCard.append(row);
    }

    // Pending additions + add-category box
    if (authorState.cardPendingAdd.size) {
      catsCard.append(mk("div", "dim", "Staged category additions:"));
      const addRow = mk("div", "author-chip-row");
      for (const cat of authorState.cardPendingAdd) {
        const chip = mk("span", "author-cat-chip pending-add");
        chip.append(
          mk("span", "", `+ ${cat}`),
          btn("×", () => {
            authorState.cardPendingAdd.delete(cat);
            renderWordCard(card);
          }),
        );
        addRow.append(chip);
      }
      catsCard.append(addRow);
    }

    const addBar = mk("div", "author-inline-form");
    addBar.style.marginTop = "8px";
    const addInput = mk("input");
    addInput.type = "text";
    addInput.placeholder = "Add category name (or click + in Palette)…";
    addBar.append(
      addInput,
      btn("+ Stage Category", () => {
        const c = addInput.value.trim();
        if (!c) return;
        authorState.cardPendingAdd.add(c);
        addInput.value = "";
        renderWordCard(card);
      }),
      btn("Preview Word Card Edits →", previewCurrentWordCardEdits, "primary"),
    );
    catsCard.append(addBar);
    host.append(catsCard);

    // Inherited categories & active frames
    const framesCard = mk("div", "author-card");
    framesCard.append(mk("div", "pane-title", `Inherited categories (${(card.inherited_categories || []).length}) & selectional frames (${(card.selectional_frames || []).length})`));
    if (card.inherited_categories?.length) {
      const irow = mk("div", "author-chip-row");
      for (const ic of card.inherited_categories.slice(0, 24)) {
        irow.append(btn(ic, () => window.RulekitAuthorHost?.openExplore?.("category", ic), "explore-node"));
      }
      framesCard.append(irow);
    }
    for (const fr of card.selectional_frames || []) {
      const roles = Object.entries(fr.roles || {}).map(([k, v]) => `${k}=${v}`).join(", ");
      framesCard.append(mk("div", "dim mono", `${fr.category}: ${roles}${fr.explicit_frame_only ? " (explicit-frame-only)" : ""}`));
    }
    host.append(framesCard);
  }

  async function loadWordCard(word) {
    const clean = String(word || getEl("author-card-word-input")?.value || "").trim();
    if (!clean) return;
    const inp = getEl("author-card-word-input");
    if (inp) inp.value = clean;
    setAuthorStatus(`Loading Word Card for “${clean}”…`);
    try {
      const card = await req("GET", `/api/author/word-card?word=${encodeURIComponent(clean)}`);
      authorState.cardPayload = card;
      authorState.cardPendingAdd = new Set();
      authorState.cardPendingRemove = new Set();
      renderWordCard(card);
      setAuthorStatus(`Loaded Word Card for “${card.word}”.`, "ok");
    } catch (err) {
      setAuthorStatus(err.message, "err");
    }
  }

  async function previewCurrentWordCardEdits() {
    const card = authorState.cardPayload;
    if (!card) return;
    const addCats = [...authorState.cardPendingAdd];
    const rmCats = [...authorState.cardPendingRemove];
    if (!addCats.length && !rmCats.length) {
      setAuthorStatus("Stage at least one category addition or removal first.", "err");
      return;
    }
    const canaryLimit = Number(getEl("author-ripple-canary-limit")?.value ?? 40);
    setAuthorStatus(`Previewing Word Card edits for “${card.word}”…`);
    try {
      const data = await req("POST", "/api/author/word-card/preview", {
        word: card.word,
        add_categories: addCats,
        remove_categories: rmCats,
        canary_limit: canaryLimit,
        run_canary: canaryLimit > 0,
      });
      authorState.stagedOverrides = data.overrides || null;
      authorState.stagedLabel = `Word Card “${card.word}” (+${addCats.length}/-${rmCats.length} categories)`;
      authorState.lastRipple = data.ripple || null;
      renderRippleResults(data.ripple, authorState.stagedLabel);
      setTab("ripple");
      setAuthorStatus(
        data.ripple?.ok
          ? `Word Card dry-run OK in ${data.ripple.compile_ms}ms.`
          : `Word Card dry-run failed: ${data.ripple?.error || "error"}`,
        data.ripple?.ok && data.ripple?.ready_to_save ? "ok" : "err",
      );
    } catch (err) {
      setAuthorStatus(err.message, "err");
    }
  }

  async function loadPalette() {
    const tier = getEl("author-palette-tier")?.value || "entry";
    const rootSense = getEl("author-palette-sense")?.value || "";
    const q = getEl("author-palette-query")?.value?.trim() || "";
    const params = new URLSearchParams({ tier, limit: "80" });
    if (rootSense) params.set("root_sense", rootSense);
    if (q) params.set("q", q);
    try {
      const data = await req("GET", `/api/author/palette?${params}`);
      authorState.paletteLoaded = true;
      const counts = getEl("author-palette-counts");
      if (counts) {
        counts.textContent = `${data.entry_count} entry · ${data.internal_count} internal (${data.total_categories} total)`;
      }
      const list = getEl("author-palette-list");
      if (!list) return;
      list.replaceChildren();
      for (const item of data.items || []) {
        const row = mk("div", "author-palette-row");
        const left = mk("div");
        const head = mk("div", "author-sugg-head");
        head.append(
          btn(item.category, () => window.RulekitAuthorHost?.openExplore?.("category", item.category), "explore-node"),
          mk("span", "dim", item.root_sense),
          mk("span", "author-badge ok", `${item.rule_count}r · ${item.deep_member_count}w`),
        );
        left.append(head);
        if (item.sample_members?.length) {
          left.append(mk("div", "dim", item.sample_members.slice(0, 6).join(", ")));
        }
        const addBtn = btn("+ Card", () => {
          if (!authorState.cardPayload) {
            setAuthorStatus("Load a Word Card on the left first to stage categories onto it.", "err");
            return;
          }
          authorState.cardPendingAdd.add(item.category);
          renderWordCard(authorState.cardPayload);
        });
        row.append(left, addBtn);
        list.append(row);
      }
      if (!(data.items || []).length) {
        list.append(mk("p", "dim", "No categories match the current filter."));
      }
    } catch (err) {
      setAuthorStatus(err.message, "err");
    }
  }

  async function runOverlayPreview(ev) {
    if (ev) ev.preventDefault();
    const name = getEl("author-overlay-name")?.value?.trim();
    if (!name) {
      setAuthorStatus("Enter an overlay pack name (e.g. warehouse-ops).", "err");
      return;
    }
    const requires = parseCsv(getEl("author-overlay-requires")?.value);
    const description = getEl("author-overlay-desc")?.value?.trim() || null;
    try {
      const data = await req("POST", "/api/author/overlay-scaffold", {
        name,
        requires: requires.length ? requires : null,
        description,
      });
      const host = getEl("author-overlay-preview");
      if (!host) return;
      host.replaceChildren();
      host.append(
        mk("div", "author-badge ok", `CLI: ${data.cli_command}`),
        mk("pre", "author-code", data.project_yaml_snippet),
      );
      for (const [fname, content] of Object.entries(data.files || {})) {
        const det = mk("details", "explore-disclosure");
        det.append(mk("summary", "mono", `${data.name}/${fname}`), mk("pre", "author-code", content));
        host.append(det);
      }
      setAuthorStatus(`Previewed overlay pack “${data.name}” (read-only). Run the CLI command to scaffold on disk.`, "ok");
    } catch (err) {
      setAuthorStatus(err.message, "err");
    }
  }

  /* ======================================================================== */
  /* CROSS-VIEW ENTRY POINTS & WIRING                                         */
  /* ======================================================================== */

  function openWordWizard({ word = "", analogues = "", sentence = "" } = {}) {
    ensureAuthorWorkspace("word");
    if (getEl("author-word-input")) getEl("author-word-input").value = word;
    if (getEl("author-analogues-input") && analogues) getEl("author-analogues-input").value = analogues;
    if (getEl("author-sentence-input") && sentence) getEl("author-sentence-input").value = sentence;
    if (word) runWordSuggest();
  }

  function openTriage(text = "") {
    ensureAuthorWorkspace("triage");
    if (text && getEl("author-triage-text")) {
      getEl("author-triage-text").value = text;
      runTriage();
    }
  }

  /* ======================================================================== */
  /* 2B. CHECK DRAFT YAML (STANDALONE / NEW FILE SIMILARITY & TEMPLATE REUSE) */
  /* ======================================================================== */

  async function loadDraftPacks(preferredPack = "") {
    const sel = getEl("author-draft-pack");
    if (!sel) return;
    if (!authorState.draftPacksLoaded) {
      if (!authorState.draftPacksPromise) {
        authorState.draftPacksPromise = req("GET", "/api/author/packs")
          .then((data) => {
            authorState.draftPacks = data.packs || [];
            authorState.draftPacksLoaded = true;
            sel.replaceChildren();
            for (const p of authorState.draftPacks) {
              const opt = document.createElement("option");
              opt.value = p.name;
              const reqs = (p.requires || []).length ? ` (requires: ${p.requires.join(", ")})` : "";
              opt.textContent = `${p.name}${reqs}`;
              sel.append(opt);
            }
          })
          .finally(() => {
            authorState.draftPacksPromise = null;
          });
      }
      try {
        await authorState.draftPacksPromise;
      } catch (err) {
        setAuthorStatus(`Could not load pack list: ${err.message}`, "err");
        return;
      }
    }
    const target = preferredPack || sel.value;
    if (target && authorState.draftPacks.some((p) => p.name === target)) {
      sel.value = target;
    } else if (authorState.draftPacks.some((p) => p.name === "arithmetic")) {
      sel.value = "arithmetic";
    } else if (authorState.draftPacks.length) {
      sel.value = authorState.draftPacks[0].name;
    }
  }

  function renderDraftAlignmentTrack(cells) {
    const wrap = mk("div", "author-draft-align-wrap");
    const strip = mk("div", "author-draft-align-strip");
    for (const c of cells || []) {
      const kind = c.kind || "exact";
      const col = mk("div", `pat-align-col kind-${kind}`);
      const boxA = mk("div", `pat-tok-box${c.a?.optional ? " optional" : ""}${!c.a ? " empty" : ""}`);
      boxA.textContent = c.a ? (c.a.label || c.a.lit || c.a.cat || c.a.type || "?") : "—";
      const mid = mk("div", `pat-align-bridge kind-${kind}`);
      if (kind === "lca_bridge" && c.lca_category) {
        mid.textContent = `LCA: ${c.lca_category}`;
      } else if (kind === "lit_to_cat" && c.category) {
        mid.textContent = `lit → ${c.category}`;
      } else {
        mid.textContent = kind.replaceAll("_", " ");
      }
      const boxB = mk("div", `pat-tok-box${c.b?.optional ? " optional" : ""}${!c.b ? " empty" : ""}`);
      boxB.textContent = c.b ? (c.b.label || c.b.lit || c.b.cat || c.b.type || "?") : "—";
      col.append(boxA, mid, boxB);
      strip.append(col);
    }
    wrap.append(strip);
    return wrap;
  }

  function renderDraftResults(res) {
    const host = getEl("author-draft-results");
    if (!host) return;
    host.replaceChildren();
    authorState.lastDraftCheck = res;

    if (!res?.ok) {
      const card = mk("div", "author-card author-card-err");
      card.append(mk("div", "pane-title", "Draft validation failed"));
      card.append(mk("p", "mono", res?.error || "Unknown error"));
      for (const prob of res?.syntax_problems || []) {
        card.append(
          mk("div", "author-list-item mono", `Line ${prob.line || 1}:${prob.column || 1} — ${prob.message || "syntax error"}`)
        );
      }
      host.append(card);
      return;
    }

    const isTmplMode = res.detected_format === "rulekit/templates@1";
    const s = res.summary || {};

    // 1. Summary KPI strip
    const kpiCard = mk("div", "author-card author-draft-kpi-strip");
    const kpis = isTmplMode
      ? [
          ["Absorbed Standalone", s.absorbed_standalone_rules || 0, (s.absorbed_standalone_rules || 0) ? "warn" : "dim"],
          ["Near-Miss Rules", s.near_miss_rules || 0, (s.near_miss_rules || 0) ? "accent" : "dim"],
          ["Exact Dup Templates", s.exact_duplicate_templates || 0, (s.exact_duplicate_templates || 0) ? "err" : "ok"],
          ["Pre-flight Errors", s.errors || 0, (s.errors || 0) ? "err" : "ok"],
        ]
      : [
          ["Exact Template Reuse", s.exact_template_matches || 0, (s.exact_template_matches || 0) ? "warn" : "dim"],
          ["Close Matches", s.close_matches || 0, (s.close_matches || 0) ? "accent" : "dim"],
          ["Novel & Clean", s.novel || 0, (s.novel || 0) ? "ok" : "dim"],
          ["Errors / Warnings", `${s.errors || 0} / ${s.warnings || 0}`, (s.errors || 0) ? "err" : ((s.warnings || 0) ? "warn" : "ok")],
        ];
    for (const [label, val, tone] of kpis) {
      const box = mk("div", "author-draft-kpi");
      box.append(mk("span", "dim", label), mk("strong", `mono author-tone-${tone}`, String(val)));
      kpiCard.append(box);
    }
    host.append(kpiCard);

    // 2. Pre-flight bar
    const pre = mk("div", "author-card author-draft-preflight");
    pre.append(
      mk("span", "mono dim", `${res.detected_format}${res.wrapped_fragment ? " (auto-wrapped)" : ""} · ${res.elapsed_ms ?? 0} ms`)
    );
    for (const chk of res.preflight || []) {
      pre.append(mk("span", `author-badge ${chk.ok ? "ok" : "warn"}`, `${chk.ok ? "✓" : "⚠"} ${chk.label}`));
    }
    host.append(pre);

    // Local template duplicate issues inside a rules@1 draft
    if ((res.local_template_issues || []).length) {
      const lt = mk("div", "author-card");
      lt.append(mk("div", "pane-title", "Local template issues"));
      for (const iss of res.local_template_issues) {
        lt.append(mk("div", "author-list-item mono", `[${iss.code}] ${iss.message}`));
      }
      host.append(lt);
    }

    // 3. Per-item result cards
    for (const item of res.items || []) {
      const card = mk("div", "author-card author-draft-item");
      const head = mk("div", "author-card-head");
      const left = mk("div", "author-draft-item-title");
      left.append(
        mk("strong", "mono", item.id),
        mk("span", "author-badge dim mono", item.kind),
      );
      if (item.semantic) left.append(mk("span", "author-badge dim mono", item.semantic));
      const vCls =
        item.verdict === "error" ? "err" :
        item.verdict === "exact_template_match" ? "warn" :
        item.verdict === "close_match" ? "accent" : "ok";
      head.append(left, mk("span", `author-badge ${vCls}`, item.verdict_label || item.verdict));
      card.append(head);

      // Hygiene issues
      if ((item.issues || []).length) {
        const issWrap = mk("div", "author-draft-sub");
        for (const iss of item.issues) {
          issWrap.append(
            mk("div", `author-list-item mono author-tone-${iss.level === "error" ? "err" : "warn"}`, `[${iss.code}] ${iss.message}`)
          );
        }
        card.append(issWrap);
      }

      // Exact shared template match (Mode A)
      if (item.exact_template_match) {
        const m = item.exact_template_match;
        const box = mk("div", "author-draft-highlight");
        const top = mk("div", "author-card-head");
        const info = mk("div", "");
        info.append(
          mk("strong", "", "Reuse existing shared template: "),
          mk("span", "mono", m.template_ref),
          mk("span", "dim", ` (${m.usage_count || 0} variants across ${(m.using_files || []).length} file(s))`),
        );
        const actions = mk("div", "author-btn-row");
        if (m.source) {
          actions.append(btn("Open Library YAML", () => window.RulekitAuthorHost?.openSource?.(m.source)));
        }
        actions.append(btn("Copy Variant YAML", () => {
          navigator.clipboard?.writeText(m.snippet || "");
          setAuthorStatus(`Copied variant snippet for ${item.id}.`, "ok");
        }, "primary"));
        top.append(info, actions);
        box.append(top, mk("pre", "author-code mono", m.snippet || ""));
        card.append(box);
      }

      // Absorbed standalone rules (Mode B: templates@1)
      if ((item.absorbed_standalone_rules || []).length) {
        const sec = mk("div", "author-draft-sub");
        const sh = mk("div", "author-card-head");
        sh.append(
          mk("strong", "", `Existing standalone rules absorbed (${item.absorbed_standalone_rules.length}) — migrate to avoid CI warnings`)
        );
        if (item.migration_yaml) {
          sh.append(btn("Copy All Migration Variants", () => {
            navigator.clipboard?.writeText(item.migration_yaml);
            setAuthorStatus(`Copied migration variants for ${item.id}.`, "ok");
          }, "primary"));
        }
        sec.append(sh);

        const tblWrap = mk("div", "pat-table-wrap");
        const tbl = mk("table", "pat-table");
        const thead = mk("thead");
        const htr = mk("tr");
        htr.append(mk("th", "", "Rule / Ask ID"), mk("th", "", "File"), mk("th", "", "Minimal Overrides"));
        thead.append(htr);
        const tb = mk("tbody");
        for (const r of item.absorbed_standalone_rules) {
          const tr = mk("tr");
          const tdId = mk("td", "mono", r.id);
          const tdFile = mk("td", "mono");
          if (r.source) {
            tdFile.append(btn(`${r.file}:${r.line}`, () => window.RulekitAuthorHost?.openSource?.(r.source), "author-link-btn mono"));
          } else {
            tdFile.textContent = `${r.file}:${r.line}`;
          }
          const tdArgs = mk("td", "mono dim", (r.override_keys || []).join(", ") || "(defaults only)");
          tr.append(tdId, tdFile, tdArgs);
          tb.append(tr);
        }
        tbl.append(thead, tb);
        tblWrap.append(tbl);
        sec.append(tblWrap);
        if (item.migration_yaml) {
          const det = mk("details", "pat-details");
          det.append(mk("summary", "", "Preview multi-file migration YAML"), mk("pre", "author-code mono", item.migration_yaml));
          sec.append(det);
        }
        card.append(sec);
      }

      // Similar existing templates (Mode A & B)
      if ((item.similar_templates || []).length) {
        const sec = mk("div", "author-draft-sub");
        sec.append(mk("strong", "", `Closest existing templates (${item.similar_templates.length})`));
        for (const t of item.similar_templates) {
          const row = mk("div", "author-draft-match-row");
          const top = mk("div", "author-card-head");
          const leftT = mk("div", "author-draft-item-title");
          leftT.append(
            mk("span", "author-badge dim mono", t.scope),
            mk("strong", "mono", t.name),
            mk("span", "dim mono", `${t.file}:${t.line}`),
          );
          const rightT = mk("div", "author-btn-row");
          rightT.append(mk("strong", "mono author-tone-accent", `${Math.round((t.similarity || 0) * 100)}%`));
          if (t.source) {
            rightT.append(btn("Open YAML", () => window.RulekitAuthorHost?.openSource?.(t.source)));
          }
          const alnBox = mk("div", "hidden");
          if ((t.cells || []).length) {
            alnBox.append(renderDraftAlignmentTrack(t.cells));
            const toggleBtn = btn("Align tokens", () => {
              const hidden = alnBox.classList.toggle("hidden");
              toggleBtn.textContent = hidden ? "Align tokens" : "Hide alignment";
            });
            rightT.append(toggleBtn);
          }
          top.append(leftT, rightT);
          row.append(top);
          if (t.hint) row.append(mk("div", "dim", t.hint));
          if ((t.cells || []).length) row.append(alnBox);
          sec.append(row);
        }
        card.append(sec);
      }

      // Similar existing rules (Mode A) or Near-miss standalone rules (Mode B)
      const ruleList = isTmplMode ? (item.near_miss_rules || []) : (item.similar_rules || []);
      const ruleListTitle = isTmplMode
        ? `Near-miss standalone rules (${ruleList.length}) — potential extra generalizations`
        : `Similar existing rules (${ruleList.length} ≥ ${Number(res.min_similarity || 0.65).toFixed(2)})`;
      if (ruleList.length) {
        const sec = mk("div", "author-draft-sub");
        sec.append(mk("strong", "", ruleListTitle));
        for (const r of ruleList) {
          const row = mk("div", "author-draft-match-row");
          const top = mk("div", "author-card-head");
          const leftR = mk("div", "author-draft-item-title");
          leftR.append(
            mk("strong", "mono", r.id),
            mk("span", "author-badge dim mono", r.bucket || "match"),
          );
          if (r.template_name) {
            leftR.append(mk("span", "author-badge warn mono", `via ${r.template_name}`));
          }
          if (r.file) leftR.append(mk("span", "dim mono", `${r.file}:${r.line || 1}`));
          const rightR = mk("div", "author-btn-row");
          rightR.append(mk("strong", "mono author-tone-accent", `${Math.round((r.similarity || 0) * 100)}%`));
          if (r.source) {
            rightR.append(btn("Open YAML", () => window.RulekitAuthorHost?.openSource?.(r.source)));
          }
          const alnBox = mk("div", "hidden");
          if ((r.cells || []).length) {
            alnBox.append(renderDraftAlignmentTrack(r.cells));
            const toggleBtn = btn("Align tokens", () => {
              const hidden = alnBox.classList.toggle("hidden");
              toggleBtn.textContent = hidden ? "Align tokens" : "Hide alignment";
            });
            rightR.append(toggleBtn);
          }
          top.append(leftR, rightR);
          row.append(top);
          const diffs = [
            (r.runtime_contract_differences || []).length
              ? `runtime diff: ${r.runtime_contract_differences.join(", ")}`
              : "same runtime contract",
            (r.generation_differences || []).length
              ? `gen-only: ${r.generation_differences.join(", ")}`
              : null,
          ].filter(Boolean).join(" · ");
          row.append(mk("div", "dim", `${r.abstraction_hint || ""} (${diffs})`));
          if ((r.cells || []).length) row.append(alnBox);
          sec.append(row);
        }
        card.append(sec);
      } else if (!isTmplMode && item.verdict === "novel") {
        const bestPct = Math.round((item.closest_rule_similarity || 0) * 100);
        card.append(
          mk("div", "dim", `No existing rules or templates meet the ${Number(res.min_similarity || 0.65).toFixed(2)} threshold (closest rule neighbor: ${bestPct}%).`)
        );
      }

      host.append(card);
    }

    if (!(res.items || []).length) {
      const empty = mk("div", "author-card");
      empty.append(mk("p", "dim", "Draft parsed cleanly, but contains no rules, asks, or templates."));
      host.append(empty);
    }
  }

  async function runCheckDraft(ev) {
    if (ev) ev.preventDefault();
    const yamlText = getEl("author-draft-yaml")?.value || "";
    const targetPack = getEl("author-draft-pack")?.value || "";
    const mode = getEl("author-draft-mode")?.value || "auto";
    const minSim = Number(getEl("author-draft-sim")?.value || 65) / 100;
    const includeLocal = Boolean(getEl("author-draft-local")?.checked);
    if (!yamlText.trim()) {
      setAuthorStatus("Paste or load a YAML draft first.", "err");
      return;
    }
    if (!targetPack) {
      await loadDraftPacks();
    }
    const packName = getEl("author-draft-pack")?.value || "arithmetic";
    setAuthorStatus(`Checking draft YAML against pack '${packName}'…`, "dim");
    try {
      const res = await req("POST", "/api/author/check-draft", {
        yaml_text: yamlText,
        target_pack: packName,
        mode,
        min_similarity: minSim,
        include_local_templates: includeLocal,
        draft_filename: authorState.draftFilename || "templates/draft.yaml",
      });
      renderDraftResults(res);
      if (!res.ok) {
        setAuthorStatus(res.error || "Draft check failed.", "err");
      } else {
        setAuthorStatus(
          `Checked ${(res.items || []).length} item(s) in ${res.elapsed_ms ?? 0} ms (read-only, zero disk writes).`,
          (res.summary?.errors || 0) ? "err" : "ok"
        );
      }
    } catch (err) {
      setAuthorStatus(`Draft check error: ${err.message}`, "err");
    }
  }

  async function openCheckDraft({ yamlText = "", targetPack = "", filename = "", autoRun = false } = {}) {
    ensureAuthorWorkspace("draft");
    await loadDraftPacks(targetPack);
    if (yamlText && getEl("author-draft-yaml")) {
      getEl("author-draft-yaml").value = yamlText;
    }
    if (filename) {
      authorState.draftFilename = filename;
      if (getEl("author-draft-filename")) getEl("author-draft-filename").textContent = shortPath(filename) || filename;
    }
    if (autoRun && (yamlText || getEl("author-draft-yaml")?.value?.trim())) {
      await runCheckDraft();
    }
  }

  function openWordCard(word = "") {
    ensureAuthorWorkspace("card");
    if (word) loadWordCard(word);
  }

  function activate() {
    setTab(authorState.activeTab);
  }

  function reload() {
    authorState.paletteLoaded = false;
    authorState.draftPacksLoaded = false;
    if (authorState.activeTab === "card" && !getEl("author")?.classList.contains("hidden")) {
      loadPalette();
    }
    if (authorState.activeTab === "draft" && !getEl("author")?.classList.contains("hidden")) {
      loadDraftPacks();
    }
  }

  function bindEvents() {
    const tablist = document.querySelector(".author-subtabs");
    for (const name of TABS) {
      const t = getEl(`author-tab-${name}`);
      if (t) t.onclick = () => setTab(name);
    }
    if (tablist) {
      tablist.addEventListener("keydown", (e) => {
        if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
        const idx = TABS.indexOf(authorState.activeTab);
        const next = TABS[(idx + (e.key === "ArrowRight" ? 1 : TABS.length - 1)) % TABS.length];
        setTab(next);
        getEl(`author-tab-${next}`)?.focus();
      });
    }

    const wf = getEl("author-word-form");
    if (wf) wf.onsubmit = runWordSuggest;
    const prevBtn = getEl("author-word-preview-btn");
    if (prevBtn) prevBtn.onclick = runWordPreview;
    const applyWordBtn = getEl("author-word-apply-btn");
    if (applyWordBtn) applyWordBtn.onclick = applyStagedOverrides;

    const tf = getEl("author-triage-form");
    if (tf) tf.onsubmit = runTriage;
    const decline = getEl("author-triage-decline");
    const expected = getEl("author-triage-expected");
    if (decline && expected) decline.onchange = () => { expected.disabled = decline.checked; };
    const fromAnalyze = getEl("author-triage-from-analyze-btn");
    if (fromAnalyze) {
      fromAnalyze.onclick = () => {
        const cur = window.RulekitCurrentTrace?.()?.text || getEl("trace-input")?.value?.trim() || "";
        if (!cur) {
          setAuthorStatus("Analyze has no text loaded yet.", "err");
          return;
        }
        if (getEl("author-triage-text")) getEl("author-triage-text").value = cur;
        runTriage();
      };
    }

    const fromEd = getEl("author-ripple-from-editor-btn");
    if (fromEd) {
      fromEd.onclick = () => {
        const draft = window.RulekitAuthorHost?.getEditorDraft?.();
        if (!draft?.path) {
          setAuthorStatus("Open a pack YAML document in the YAML Editor first.", "err");
          return;
        }
        runDryRunOverrides({ [draft.path]: draft.content }, `YAML Editor draft (${shortPath(draft.path)})`);
      };
    }
    const applyRipBtn = getEl("author-ripple-apply-btn");
    if (applyRipBtn) applyRipBtn.onclick = applyStagedOverrides;

    const df = getEl("author-draft-form");
    if (df) df.onsubmit = runCheckDraft;
    const dSim = getEl("author-draft-sim");
    const dSimVal = getEl("author-draft-sim-val");
    if (dSim && dSimVal) {
      dSim.oninput = () => { dSimVal.textContent = (Number(dSim.value) / 100).toFixed(2); };
    }
    const dFile = getEl("author-draft-file");
    if (dFile) {
      dFile.onchange = () => {
        const file = dFile.files?.[0];
        if (!file) return;
        const reader = new FileReader();
        reader.onload = () => {
          authorState.draftFilename = file.name;
          if (getEl("author-draft-filename")) getEl("author-draft-filename").textContent = file.name;
          if (getEl("author-draft-yaml")) getEl("author-draft-yaml").value = String(reader.result || "");
        };
        reader.readAsText(file);
      };
    }
    const dFromEd = getEl("author-draft-from-editor-btn");
    if (dFromEd) {
      dFromEd.onclick = () => {
        const draft = window.RulekitAuthorHost?.getEditorDraft?.();
        if (!draft?.content) {
          setAuthorStatus("Open a pack YAML document in the YAML Editor first.", "err");
          return;
        }
        const m = String(draft.path || "").match(/packs\/([^/]+)\//);
        openCheckDraft({
          yamlText: draft.content,
          targetPack: m ? m[1] : "",
          filename: draft.path || "editor-draft.yaml",
          autoRun: true,
        });
      };
    }
    const dYaml = getEl("author-draft-yaml");
    if (dYaml) {
      dYaml.addEventListener("keydown", (e) => {
        if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
          e.preventDefault();
          runCheckDraft();
        }
      });
    }

    const cf = getEl("author-card-form");
    if (cf) cf.onsubmit = (e) => { e.preventDefault(); loadWordCard(); };

    const pt = getEl("author-palette-tier");
    const ps = getEl("author-palette-sense");
    const pq = getEl("author-palette-query");
    if (pt) pt.onchange = loadPalette;
    if (ps) ps.onchange = loadPalette;
    if (pq) {
      pq.addEventListener("input", () => {
        clearTimeout(authorState.paletteTimer);
        authorState.paletteTimer = setTimeout(loadPalette, 160);
      });
    }

    const of = getEl("author-overlay-form");
    if (of) of.onsubmit = runOverlayPreview;
  }

  bindEvents();

  window.RulekitAuthor = {
    activate,
    setTab,
    openWordWizard,
    openTriage,
    openCheckDraft,
    openWordCard,
    runCheckDraft,
    runDryRunOverrides,
    applyStagedOverrides,
    loadPalette,
    reload,
    state: authorState,
    _helpers: { shortPath, parseCsv, renderRippleResults, renderTriageResults, renderDraftResults, renderWordCard },
  };
})();
