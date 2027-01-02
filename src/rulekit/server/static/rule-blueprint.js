// Reusable View 1+2 Component: Fused Rule Blueprint
// Combines Formal Type Signature (Premise ⊢ Conclusion) + Construction Railroad
// + Toggleable Per-Slot Word Mapping for both saved ✓/✗ specimens and live
// analyzed sentences (mounts inside both Explore -> Rules and Analyze inline drawer).
(() => {
  const esc = (v) => String(v ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");

  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

  const trunc = (text, max = 24) => {
    const s = String(text || "");
    return s.length <= max ? s : s.slice(0, max - 1) + "…";
  };

  const ARC_COLOR_VAR = {
    agreement: "--accent",
    roles: "--green",
    compatibility: "--green",
    conditional: "--purple",
    distinct: "--amber",
    order: "--amber",
    exclusion: "--red",
  };

  // Track mounted instances so theme changes re-render every active Blueprint cleanly
  const mountedInstances = new Set();

  window.addEventListener("rulekit:themechange", () => {
    for (const inst of mountedInstances) {
      if (inst.container && document.body.contains(inst.container)) {
        inst.render();
      } else {
        mountedInstances.delete(inst);
      }
    }
  });

  function readMapPref() {
    try {
      const saved = localStorage.getItem("rulekit.blueprint.map");
      return saved === null ? true : saved === "true";
    } catch {
      return true;
    }
  }

  function saveMapPref(val) {
    try {
      localStorage.setItem("rulekit.blueprint.map", String(Boolean(val)));
    } catch {}
  }

  // Greedy horizontal interval packing so guard arc labels never collide
  function packArcLanes(items) {
    const laneEnds = [];
    for (const item of items) {
      let chosen = -1;
      for (let i = 0; i < laneEnds.length; i++) {
        if (item.left >= laneEnds[i] + 10) {
          chosen = i;
          break;
        }
      }
      if (chosen === -1) {
        chosen = laneEnds.length;
        laneEnds.push(item.right);
      } else {
        laneEnds[chosen] = item.right;
      }
      item.lane = chosen;
    }
    return laneEnds.length;
  }

  function findLiveTraceMatch(ruleId) {
    const current = window.RulekitCurrentTrace?.();
    if (!current || !current.trace || !current.text) return null;
    const t = current.trace;
    if (t.ask && t.ask.id === ruleId) {
      const qSent = (t.sentences || []).find((s) => s.is_question);
      return {
        text: current.text,
        sentenceIndex: qSent ? qSent.index : (t.sentences?.length || 1) - 1,
        sentenceText: qSent ? qSent.text : current.text,
        askForm: t.ask.ask_form || null,
        status: "matched",
      };
    }
    for (const s of t.sentences || []) {
      const hit = (s.machine_matches || []).find((m) => m.rule_id === ruleId);
      if (hit) {
        return {
          text: current.text,
          sentenceIndex: s.index,
          sentenceText: s.text,
          askForm: null,
          status: hit.shadowed ? "shadowed" : "matched",
        };
      }
    }
    return null;
  }

  async function mount(container, options = {}) {
    const inst = {
      container,
      ruleId: options.ruleId,
      askForm: options.askForm || null,
      liveContext: options.liveContext || null,
      onOpenSource: options.onOpenSource || null,
      onExploreCategory: options.onExploreCategory || null,
      onExploreRule: options.onExploreRule || null,
      onExploreWord: options.onExploreWord || null,
      onExportSvg: options.onExportSvg || null,
      neighborsHost: document.createElement("div"),
      neighborsLoaded: false,
      blueprint: null,
      specimens: [],
      activeSpecimenId: null,
      showExamples: readMapPref(),
      hideBypassed: false,
      showAllArcs: false,
      focusId: null,
      lastSvg: "",
      requestSeq: 0,
      render() {},
    };
    mountedInstances.add(inst);

    container.replaceChildren();
    const loading = document.createElement("div");
    loading.className = "vis-empty";
    loading.textContent = `Loading Rule Blueprint for ${inst.ruleId}…`;
    container.append(loading);

    async function loadBlueprint(askForm = inst.askForm) {
      const seq = ++inst.requestSeq;
      inst.askForm = askForm || null;
      const params = new URLSearchParams({
        id: inst.ruleId,
        reference_year: String(new Date().getFullYear()),
      });
      if (inst.askForm) params.set("ask_form", inst.askForm);

      let bp;
      try {
        bp = await api("GET", "/api/explore/blueprint?" + params);
        if (seq !== inst.requestSeq) return;
        if (bp.detail) throw new Error(typeof bp.detail === "string" ? bp.detail : "Failed to load blueprint.");
      } catch (err) {
        if (seq !== inst.requestSeq) return;
        container.replaceChildren();
        const box = document.createElement("div");
        box.className = "vis-empty";
        box.textContent = err.message || "Failed to load blueprint.";
        container.append(box);
        return;
      }

      inst.blueprint = bp;
      inst.specimens = [...(bp.specimens || [])];

      // Auto-detect or map live Analyze sentence as pinned top specimen!
      const live = inst.liveContext || findLiveTraceMatch(inst.ruleId);
      if (live) {
        if (live.precomputedSpecimen) {
          inst.specimens.unshift(live.precomputedSpecimen);
          inst.activeSpecimenId = live.precomputedSpecimen.id;
        } else if (live.text) {
          try {
            const mapped = await api("POST", "/api/explore/blueprint/map", {
              rule_id: inst.ruleId,
              text: live.text,
              sentence_index: live.sentenceIndex ?? 0,
              ask_form: live.askForm ?? inst.askForm,
              reference_year: new Date().getFullYear(),
            });
            if (seq !== inst.requestSeq) return;
            if (mapped && !mapped.detail) {
              inst.specimens.unshift(mapped);
              inst.activeSpecimenId = mapped.id;
            }
          } catch {}
        }
      }

      if (!inst.activeSpecimenId && inst.specimens.length) {
        inst.activeSpecimenId = inst.specimens[0].id;
      }
      const active = activeSpecimen();
      if (active && !active.ok && active.fail_target) {
        inst.focusId = active.fail_target;
      } else {
        inst.focusId = bp.nodes?.[0]?.id || null;
      }
      inst.render();
    }

    function activeSpecimen() {
      return inst.specimens.find((s) => s.id === inst.activeSpecimenId) || inst.specimens[0] || null;
    }

    function render() {
      const bp = inst.blueprint;
      if (!bp) return;
      container.replaceChildren();

      const spec = activeSpecimen();
      const showEx = Boolean(inst.showExamples && spec);
      const nodes = bp.nodes || [];
      const arcs = bp.arcs || [];
      const nodeBySlot = new Map();
      for (const n of nodes) {
        if (n.slot && !nodeBySlot.has(n.slot)) nodeBySlot.set(n.slot, n);
      }

      const root = document.createElement("div");
      root.className = "bp-root";

      /* -------- Header Controls Bar -------- */
      const topBar = document.createElement("div");
      topBar.className = "vis-toolbar";
      const metaLeft = document.createElement("div");
      metaLeft.className = "vis-pill-row";
      const kindPill = document.createElement("span");
      kindPill.className = `vis-status-pill ${bp.kind === "ask" ? "purple" : "accent"}`;
      kindPill.textContent = bp.kind === "ask" ? "ASK GRAMMAR" : `${bp.phase} · ${bp.generation}`;
      metaLeft.append(kindPill);

      if (bp.alternate_forms && bp.alternate_forms.length) {
        const formSel = document.createElement("select");
        formSel.className = "bp-form-select";
        formSel.setAttribute("aria-label", "Ask question form");
        const defOpt = document.createElement("option");
        defOpt.value = "";
        defOpt.textContent = "default form";
        defOpt.selected = !inst.askForm;
        formSel.append(defOpt);
        for (const af of bp.alternate_forms) {
          const opt = document.createElement("option");
          opt.value = af;
          opt.textContent = `form: ${af}`;
          opt.selected = inst.askForm === af;
          formSel.append(opt);
        }
        formSel.onchange = () => loadBlueprint(formSel.value || null);
        metaLeft.append(formSel);
      }

      if (bp.source && inst.onOpenSource) {
        const yamlBtn = document.createElement("button");
        yamlBtn.type = "button";
        yamlBtn.textContent = "Open Rule YAML";
        yamlBtn.onclick = () => inst.onOpenSource(bp.source);
        metaLeft.append(yamlBtn);
      }
      topBar.append(metaLeft);

      const metaRight = document.createElement("div");
      metaRight.className = "vis-pill-row";

      // Master toggle: Map example to slots
      const mapToggle = document.createElement("button");
      mapToggle.type = "button";
      mapToggle.className = `bp-toggle-btn${inst.showExamples ? " on" : ""}`;
      mapToggle.setAttribute("aria-pressed", String(inst.showExamples));
      mapToggle.innerHTML = `<span class="bp-switch${inst.showExamples ? " on" : ""}"><span></span></span><span>Map example to slots</span>`;
      mapToggle.onclick = () => {
        inst.showExamples = !inst.showExamples;
        saveMapPref(inst.showExamples);
        render();
      };
      metaRight.append(mapToggle);

      const skippedCount = showEx
        ? nodes.filter((n) => n.optional && (spec.map || {})[n.id]?.skipped && spec.fail_target !== n.id && !(spec.map || {})[n.id]?.fail).length
        : 0;
      if (skippedCount >= 3) {
        const bypassBtn = document.createElement("button");
        bypassBtn.type = "button";
        bypassBtn.className = `vis-pill${inst.hideBypassed ? " on" : ""}`;
        bypassBtn.textContent = inst.hideBypassed ? `Show bypassed (${skippedCount})` : `Hide bypassed (${skippedCount})`;
        bypassBtn.onclick = () => {
          inst.hideBypassed = !inst.hideBypassed;
          render();
        };
        metaRight.append(bypassBtn);
      }

      if (inst.onExportSvg) {
        const expBtn = document.createElement("button");
        expBtn.type = "button";
        expBtn.textContent = "Export SVG";
        expBtn.onclick = () => inst.onExportSvg(`Rule Blueprint — ${bp.id}`, inst.lastSvg, `${bp.id.replaceAll("/", "-")}.svg`);
        metaRight.append(expBtn);
      }
      topBar.append(metaRight);
      root.append(topBar);

      if (bp.description) {
        const desc = document.createElement("div");
        desc.className = "bp-desc";
        desc.textContent = bp.description;
        root.append(desc);
      }

      /* -------- BAND 1: UNIFIED FORMAL TYPE SIGNATURE -------- */
      const sigCard = document.createElement("section");
      sigCard.className = "bp-section";
      const sigHead = document.createElement("div");
      sigHead.className = "vis-toolbar";
      const sigTitle = document.createElement("span");
      sigTitle.className = "pane-title";
      sigTitle.style.margin = "0";
      sigTitle.textContent = "Formal Type Signature (Premise ⊢ Conclusion)";
      const sigHint = document.createElement("span");
      sigHint.className = "dim";
      sigHint.style.fontSize = "0.72rem";
      sigHint.textContent = showEx
        ? `Mapped: “${trunc(spec.sentence, 72)}”`
        : (spec ? "Abstract grammar mode (toggle “Map example to slots” to align words)" : "Abstract grammar mode (map a sentence below to instantiate)");
      sigHead.append(sigTitle, sigHint);
      sigCard.append(sigHead);

      const sigBox = document.createElement("div");
      sigBox.className = "bp-sig-box";

      // Premise chips
      const premRow = document.createElement("div");
      premRow.className = "bp-sig-premise";
      for (const n of nodes) {
        const isFocus = inst.focusId === n.id;
        const m = showEx ? (spec.map || {})[n.id] : null;
        const isFail = showEx && !spec.ok && (spec.fail_target === n.id || spec.fail_target === n.slot || m?.fail);
        const btn = document.createElement("button");
        btn.type = "button";
        let cls = "bp-sig-chip mono";
        if (!n.sig_type) cls += " lit";
        else if (n.optional) cls += " opt";
        if (isFail) cls += " fail";
        if (isFocus) cls += " active";
        btn.className = cls;

        if (!n.sig_type) {
          btn.textContent = n.label;
        } else {
          const boundHtml = showEx && m && !m.skipped
            ? `<span class="bp-chip-word">“${esc(trunc(m.text, 18))}”</span>`
            : (showEx && m && m.skipped ? `<span class="bp-chip-skip">∅</span>` : "");
          btn.innerHTML = `<span>[${esc(n.label)}:</span><span class="bp-chip-type">${esc(n.sig_type)}</span><span>]</span>${boundHtml}`;
        }
        btn.onclick = () => {
          inst.focusId = n.id;
          render();
        };
        premRow.append(btn);
      }
      sigBox.append(premRow);

      // Conclusion row(s)
      const turnstileOk = !showEx || spec.ok;
      for (const concl of bp.conclusions || []) {
        const cRow = document.createElement("div");
        cRow.className = "bp-sig-conclusion mono";
        const ts = document.createElement("span");
        ts.className = `bp-turnstile ${turnstileOk ? "ok" : "bad"}`;
        ts.textContent = turnstileOk ? "⊢" : "⊬";
        cRow.append(ts);

        const body = document.createElement("span");
        body.className = "bp-concl-parts";
        for (const p of concl.parts || []) {
          if (!p.slot) {
            const s = document.createElement("span");
            s.className = "dim";
            s.textContent = p.text;
            body.append(s);
          } else {
            const targetNode = nodeBySlot.get(p.slot);
            const targetId = targetNode ? targetNode.id : p.slot;
            const m = showEx && targetNode ? (spec.map || {})[targetNode.id] : null;
            const vBtn = document.createElement("button");
            vBtn.type = "button";
            vBtn.className = `bp-sig-var mono${inst.focusId === targetId ? " active" : ""}`;
            const suffix = p.suffix || "";
            const valHint = showEx && m && !m.skipped ? ` (${trunc(m.text, 16)})` : "";
            vBtn.innerHTML = `${esc(p.slot + suffix)}${valHint ? `<span class="dim">${esc(valHint)}</span>` : ""}`;
            vBtn.onclick = () => {
              inst.focusId = targetId;
              render();
            };
            body.append(vBtn);
          }
        }
        cRow.append(body);
        sigBox.append(cRow);
      }
      sigCard.append(sigBox);

      // Instantiated ground fact / rejection readout bar
      if (showEx && spec) {
        const bar = document.createElement("div");
        bar.className = `bp-inst-bar ${spec.ok ? "ok" : "bad"}`;
        const left = document.createElement("div");
        left.className = "bp-inst-left";
        const tag = document.createElement("strong");
        tag.className = "mono";
        tag.textContent = spec.ok
          ? (spec.status === "shadowed" ? "✓ MATCHED (SHADOWED)" : "✓ EMITS")
          : "✗ BLOCKED (⊬)";
        const msg = document.createElement("span");
        msg.className = spec.ok ? "mono" : "bp-serif";
        msg.textContent = spec.ok
          ? (spec.emitted || spec.summary || "Matched")
          : (spec.fail_reason || spec.summary || "Blocked by rule constraint");
        left.append(tag, msg);
        bar.append(left);

        if (!spec.ok && spec.fail_target) {
          const jump = document.createElement("button");
          jump.type = "button";
          jump.className = "mono bp-fail-jump";
          jump.textContent = "Inspect failing gate →";
          jump.onclick = () => {
            inst.focusId = spec.fail_target;
            render();
          };
          bar.append(jump);
        }
        sigCard.append(bar);
      }
      root.append(sigCard);

      /* -------- BAND 2: DETERMINISTIC SVG RAILROAD + DOCKED WORD MAPPING -------- */
      const rrCard = document.createElement("section");
      rrCard.className = "bp-section";
      const rrHead = document.createElement("div");
      rrHead.className = "vis-toolbar";
      const rrTitle = document.createElement("span");
      rrTitle.className = "pane-title";
      rrTitle.style.margin = "0";
      rrTitle.textContent = "Construction Railroad & Cross-Slot Guards";
      const rrLegend = document.createElement("div");
      rrLegend.className = "vis-legend";
      rrLegend.innerHTML = `
        <span><i class="vis-dot dot-accent"></i> Agreement</span>
        <span><i class="vis-dot dot-green"></i> Roles / Compat</span>
        <span><i class="vis-dot dot-purple"></i> Optional Gate</span>
        <span><i class="vis-dot dot-amber"></i> Distinct / Order</span>
        <span><i class="vis-dot dot-red"></i> Failure / Exclusion</span>
      `;
      rrHead.append(rrTitle, rrLegend);
      rrCard.append(rrHead);

      // Filter nodes when Hide bypassed is active (never hiding a failing or focused node)
      const visibleNodes = (showEx && inst.hideBypassed)
        ? nodes.filter((n) => {
            const m = (spec.map || {})[n.id];
            const isSkipped = n.optional && m && m.skipped;
            const keep = !isSkipped || inst.focusId === n.id || spec.fail_target === n.id || m?.fail;
            return keep;
          })
        : nodes;

      // Compute slot box x/w geometry
      const padX = 24;
      const gapX = 20;
      let curX = padX;
      const geom = new Map();
      for (const n of visibleNodes) {
        const m = showEx ? (spec.map || {})[n.id] : null;
        const textLen = Math.max(
          n.label.length * 8.2,
          n.sub.length * 6.9,
          m ? Math.max((m.text || "").length * 8.2, (m.gloss || "").length * 7.2) : 0,
        );
        const w = Math.max(n.sig_type ? 96 : 62, Math.min(182, Math.round(textLen + 24)));
        geom.set(n.id, { x: curX, w, cx: curX + w / 2, node: n });
        curX += w + gapX;
      }
      const totalW = Math.max(580, curX - gapX + padX);

      // Partition arcs into top-track arcs, bottom-track arcs, and unary/global guards
      const allBinaryArcs = [];
      const unaryArcs = [];
      for (const a of arcs) {
        if (!a.unary && a.from_node && a.to_node && a.from_node !== a.to_node && geom.has(a.from_node) && geom.has(a.to_node)) {
          const g1 = geom.get(a.from_node);
          const g2 = geom.get(a.to_node);
          const x1 = Math.min(g1.cx, g2.cx);
          const x2 = Math.max(g1.cx, g2.cx);
          const midX = (x1 + x2) / 2;
          const isFailArc = showEx && !spec.ok && spec.fail_target === a.id;
          const prefix = showEx ? (isFailArc ? "✗ " : "✓ ") : "";
          const fullLabel = prefix + trunc(a.label, 28);
          const rw = Math.max(108, fullLabel.length * 7.6 + 18);
          allBinaryArcs.push({
            arc: a, x1, x2, midX, fullLabel, rw,
            left: midX - rw / 2, right: midX + rw / 2,
            below: a.kind === "distinct" || a.kind === "order" || a.kind === "exclusion",
            isFailArc,
          });
        } else {
          unaryArcs.push(a);
        }
      }
      let binaryArcs = allBinaryArcs;
      if (allBinaryArcs.length > 8 && !inst.showAllArcs) {
        const picked = new Set();
        for (const item of allBinaryArcs) {
          if (item.isFailArc || inst.focusId === item.arc.id || item.arc.from_node === inst.focusId || item.arc.to_node === inst.focusId) {
            picked.add(item);
          }
        }
        for (const item of allBinaryArcs) {
          if (picked.size >= 7) break;
          picked.add(item);
        }
        binaryArcs = allBinaryArcs.filter((item) => picked.has(item));
      }
      if (allBinaryArcs.length > 8) {
        const arcToggle = document.createElement("button");
        arcToggle.type = "button";
        arcToggle.className = `vis-pill${inst.showAllArcs ? " on" : ""}`;
        arcToggle.textContent = inst.showAllArcs
          ? `Focused guards only`
          : `Show all ${allBinaryArcs.length} guards (showing ${binaryArcs.length})`;
        arcToggle.onclick = () => {
          inst.showAllArcs = !inst.showAllArcs;
          render();
        };
        rrLegend.append(arcToggle);
      }

      const topArcs = binaryArcs.filter((item) => !item.below).sort((a, b) => (a.x2 - a.x1) - (b.x2 - b.x1));
      const botArcs = binaryArcs.filter((item) => item.below).sort((a, b) => (a.x2 - a.x1) - (b.x2 - b.x1));
      const topLaneCount = packArcLanes(topArcs);
      const botLaneCount = packArcLanes(botArcs);

      const laneStep = 32;
      const topSpace = topLaneCount ? 22 + topLaneCount * laneStep + 14 : 26;
      const trackY = topSpace + 25;
      const hasAnyOpt = visibleNodes.some((n) => n.optional);
      const bypassOffset = hasAnyOpt ? 38 : 0;
      const pillTop = trackY + Math.max(46, bypassOffset + 14);
      const pillH = 44;
      const botBaseY = showEx ? pillTop + pillH + 34 : trackY + Math.max(54, bypassOffset + 26);
      const totalH = botLaneCount ? botBaseY + (botLaneCount - 1) * laneStep + 26 : (showEx ? pillTop + pillH + 22 : trackY + Math.max(44, bypassOffset + 18));

      const cBg = css("--bg");
      const cSurface = css("--panel");
      const cSurface2 = css("--panel2");
      const cBorderStrong = css("--border-strong");
      const cText = css("--text");
      const cDim = css("--dim");
      const cAccent = css("--accent");
      const cAccentBorder = css("--accent-border");
      const cGreen = css("--green");
      const cGreenSoft = css("--green-soft");
      const cGreenBorder = css("--green-border");
      const cAmber = css("--amber");
      const cAmberSoft = css("--amber-soft");
      const cRed = css("--red");
      const cRedSoft = css("--red-soft");
      const cPurple = css("--purple");
      const cHl = css("--hl");
      const cHlBorder = css("--hl-border");

      let svg = "";
      // Main rail
      svg += `<line x1="10" y1="${trackY}" x2="${totalW - 10}" y2="${trackY}" stroke="${cBorderStrong}" stroke-width="2" />`;
      svg += `<circle cx="10" cy="${trackY}" r="4.5" fill="${cAccent}" />`;
      svg += `<circle cx="${totalW - 10}" cy="${trackY}" r="4.5" fill="${showEx && !spec.ok ? cRed : cGreen}" />`;

      // Contiguous optional-group bypass curves
      let gi = 0;
      while (gi < visibleNodes.length) {
        if (!visibleNodes[gi].optional) { gi++; continue; }
        const grp = visibleNodes[gi].opt_group;
        let gj = gi;
        while (gj + 1 < visibleNodes.length && visibleNodes[gj + 1].optional && visibleNodes[gj + 1].opt_group === grp) gj++;
        const firstG = geom.get(visibleNodes[gi].id);
        const lastG = geom.get(visibleNodes[gj].id);
        const allSkipped = showEx && visibleNodes.slice(gi, gj + 1).every((n) => (spec.map || {})[n.id]?.skipped);
        const anyFail = showEx && !spec.ok && visibleNodes.slice(gi, gj + 1).some((n) => spec.fail_target === n.id || (spec.map || {})[n.id]?.fail);
        const bx1 = firstG.x - 10;
        const bx2 = lastG.x + lastG.w + 10;
        const by = trackY + 38;
        const bCol = anyFail ? cRed : (allSkipped ? cPurple : cBorderStrong);
        svg += `<path d="M ${bx1} ${trackY} Q ${bx1 + 6} ${by}, ${bx1 + 18} ${by} L ${bx2 - 18} ${by} Q ${bx2 - 6} ${by}, ${bx2} ${trackY}" fill="none" stroke="${bCol}" stroke-width="${allSkipped || anyFail ? 2.2 : 1.3}" stroke-dasharray="${allSkipped ? "none" : "4 3"}" />`;
        gi = gj + 1;
      }

      // Draw top and bottom guard arcs
      const drawArc = (item, isBelow) => {
        const a = item.arc;
        const arcY = isBelow
          ? botBaseY + item.lane * laneStep
          : (trackY - 25 - 24 - item.lane * laneStep);
        const yStart = isBelow ? (showEx ? pillTop + pillH : trackY + 25) : trackY - 25;
        const sel = inst.focusId === a.id;
        const c = item.isFailArc ? cRed : css(ARC_COLOR_VAR[a.kind] || "--accent");
        svg += `
          <g class="vis-svg-click" data-bp-pick="${esc(a.id)}">
            <path d="M ${item.x1} ${yStart} Q ${item.x1} ${arcY}, ${item.midX} ${arcY} Q ${item.x2} ${arcY}, ${item.x2} ${yStart}"
                  fill="none" stroke="${c}" stroke-width="${item.isFailArc || sel ? 2.7 : 1.6}"
                  stroke-dasharray="${isBelow && !item.isFailArc ? "5 3" : "none"}" />
            <rect x="${item.midX - item.rw / 2}" y="${arcY - 11}" width="${item.rw}" height="22" rx="6"
                  fill="${item.isFailArc ? cRedSoft : cSurface}" stroke="${c}" stroke-width="${item.isFailArc || sel ? 2.1 : 1.2}" />
            <text x="${item.midX}" y="${arcY + 4}" text-anchor="middle" font-size="12"
                  font-weight="${item.isFailArc ? 700 : 600}" fill="${c}"
                  font-family="SF Mono, ui-monospace, monospace">${esc(item.fullLabel)}</text>
          </g>`;
      };
      topArcs.forEach((item) => drawArc(item, false));
      botArcs.forEach((item) => drawArc(item, true));

      // Draw slot boxes + docked word-mapping gloss pills
      for (const n of visibleNodes) {
        const g = geom.get(n.id);
        const m = showEx ? (spec.map || {})[n.id] : null;
        const isSkipped = Boolean(showEx && m && m.skipped);
        const isFailSlot = Boolean(showEx && !spec.ok && (spec.fail_target === n.id || spec.fail_target === n.slot || m?.fail));
        const isWarnSlot = Boolean(showEx && !spec.ok && m?.warn);
        const sel = inst.focusId === n.id;

        let fill = cSurface;
        let stroke = cAccentBorder;
        if (!n.sig_type) { fill = cAmberSoft; stroke = cAmber; }
        else if (n.optional) { fill = cSurface2; stroke = cPurple; }
        if (isFailSlot) { fill = cRedSoft; stroke = cRed; }
        else if (isWarnSlot) { fill = cAmberSoft; stroke = cAmber; }
        if (sel) { fill = cHl; stroke = cHlBorder; }

        svg += `
          <g class="vis-svg-click" data-bp-pick="${esc(n.id)}" opacity="${isSkipped && !isFailSlot ? 0.55 : 1}">
            <rect x="${g.x}" y="${trackY - 25}" width="${g.w}" height="50" rx="8"
                  fill="${fill}" stroke="${stroke}" stroke-width="${sel || isFailSlot ? 2.5 : 1.5}"
                  stroke-dasharray="${n.optional ? "5 3" : "none"}" />
            <text x="${g.cx}" y="${trackY - 5}" text-anchor="middle" font-size="13" font-weight="700"
                  fill="${isFailSlot ? cRed : cText}" font-family="SF Mono, ui-monospace, monospace">${esc(trunc(n.label, 20))}</text>
            <text x="${g.cx}" y="${trackY + 14}" text-anchor="middle" font-size="12"
                  fill="${cDim}" font-family="-apple-system, sans-serif">${esc(trunc(n.sub, 22))}</text>
          </g>`;

        if (showEx && m) {
          const pFill = isFailSlot ? cRedSoft : (isWarnSlot ? cAmberSoft : (isSkipped ? cSurface2 : (sel ? cHl : cGreenSoft)));
          const pStroke = isFailSlot ? cRed : (isWarnSlot ? cAmber : (isSkipped ? cBorderStrong : (sel ? cHlBorder : cGreenBorder)));
          const tCol = isFailSlot ? cRed : (isSkipped ? cDim : cText);
          const gCol = isFailSlot ? cRed : (isWarnSlot ? cAmber : (isSkipped ? cDim : cGreen));
          const stemTop = (n.optional && isSkipped) ? trackY + 38 : trackY + 25;

          svg += `<line x1="${g.cx}" y1="${stemTop}" x2="${g.cx}" y2="${pillTop}" stroke="${pStroke}" stroke-width="1.5" stroke-dasharray="${isSkipped ? "3 3" : "none"}" />`;
          svg += `<circle cx="${g.cx}" cy="${pillTop}" r="3" fill="${pStroke}" />`;
          svg += `
            <g class="vis-svg-click" data-bp-pick="${esc(n.id)}">
              <rect x="${g.x}" y="${pillTop}" width="${g.w}" height="${pillH}" rx="7"
                    fill="${pFill}" stroke="${pStroke}" stroke-width="${sel || isFailSlot ? 2.2 : 1.3}"
                    stroke-dasharray="${isSkipped && !isFailSlot ? "4 3" : "none"}" />
              <text x="${g.cx}" y="${pillTop + 19}" text-anchor="middle" font-size="13" font-weight="700"
                    fill="${tCol}" font-family="Georgia, serif">${esc(trunc(m.text, 20))}</text>
              <text x="${g.cx}" y="${pillTop + 36}" text-anchor="middle" font-size="12"
                    fill="${gCol}" font-family="SF Mono, ui-monospace, monospace">${esc(trunc(m.gloss, 22))}</text>
            </g>`;
        }
      }

      const svgStr = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${totalW} ${totalH}" width="${totalW}" height="${totalH}" style="background:${cBg}" class="vis-svg">${svg}</svg>`;
      inst.lastSvg = svgStr;

      const svgWrap = document.createElement("div");
      svgWrap.className = "vis-svg-wrap";
      svgWrap.innerHTML = svgStr;
      svgWrap.querySelectorAll("[data-bp-pick]").forEach((el) => {
        el.addEventListener("click", () => {
          inst.focusId = el.getAttribute("data-bp-pick");
          render();
        });
      });
      rrCard.append(svgWrap);

      // Unary / global where: predicates strip (e.g. absent, name_count, slot_not_category)
      if (unaryArcs.length) {
        const uRow = document.createElement("div");
        uRow.className = "vis-pill-row";
        const uLbl = document.createElement("span");
        uLbl.className = "dim";
        uLbl.style.fontSize = "0.7rem";
        uLbl.textContent = "Additional guards:";
        uRow.append(uLbl);
        for (const a of unaryArcs) {
          const isFail = showEx && !spec.ok && spec.fail_target === a.id;
          const b = document.createElement("button");
          b.type = "button";
          b.className = `vis-pill${inst.focusId === a.id ? " on" : ""}${isFail ? " fail" : ""}`;
          b.textContent = (showEx ? (isFail ? "✗ " : "✓ ") : "") + a.label;
          b.onclick = () => {
            inst.focusId = a.id;
            render();
          };
          uRow.append(b);
        }
        rrCard.append(uRow);
      }

      // Focused Slot / Guard Inspector
      const insp = document.createElement("div");
      insp.className = "vis-detail";
      const fNode = nodes.find((n) => n.id === inst.focusId);
      const fArc = arcs.find((a) => a.id === inst.focusId);
      if (fNode) {
        const m = showEx ? (spec.map || {})[fNode.id] : null;
        const head = document.createElement("div");
        head.className = "vis-detail-head";
        const title = document.createElement("span");
        title.className = "mono vis-detail-title";
        title.textContent = `${fNode.slot ? `slot ${fNode.label}` : `literal ${fNode.label}`} · ${fNode.schema}`;
        head.append(title);
        const acts = document.createElement("div");
        acts.className = "vis-detail-actions";
        if (m) {
          const pill = document.createElement("span");
          pill.className = `vis-status-pill ${m.fail ? "bad" : (m.skipped ? "warn" : "ok")}`;
          pill.textContent = `Bound: ${m.text} (${m.gloss})`;
          acts.append(pill);
        }
        if (fNode.source && inst.onOpenSource) {
          const yb = document.createElement("button");
          yb.type = "button";
          yb.textContent = "Slot YAML";
          yb.onclick = () => inst.onOpenSource(fNode.source);
          acts.append(yb);
        }
        head.append(acts);
        insp.append(head);

        if (fNode.categories && fNode.categories.length) {
          const catRow = document.createElement("div");
          catRow.className = "vis-chip-row";
          const lbl = document.createElement("span");
          lbl.className = "dim";
          lbl.style.fontSize = "0.7rem";
          lbl.textContent = "Categories:";
          catRow.append(lbl);
          for (const cat of fNode.categories) {
            const cb = document.createElement("button");
            cb.type = "button";
            cb.className = "vis-slot-chip mono";
            cb.textContent = cat;
            if (inst.onExploreCategory) cb.onclick = () => inst.onExploreCategory(cat);
            catRow.append(cb);
          }
          insp.append(catRow);
        }
        if (fNode.samples && fNode.samples.length) {
          const sRow = document.createElement("div");
          sRow.className = "vis-chip-row";
          const lbl = document.createElement("span");
          lbl.className = "dim";
          lbl.style.fontSize = "0.7rem";
          lbl.textContent = "Lexicon samples:";
          sRow.append(lbl);
          for (const w of fNode.samples) {
            const wb = document.createElement("button");
            wb.type = "button";
            wb.className = "vis-slot-chip mono";
            wb.textContent = w;
            if (inst.onExploreWord && !w.startsWith("<")) wb.onclick = () => inst.onExploreWord(w);
            sRow.append(wb);
          }
          insp.append(sRow);
        }
      } else if (fArc) {
        const isFail = showEx && !spec.ok && spec.fail_target === fArc.id;
        let statusPill = null;
        if (showEx) {
          statusPill = document.createElement("span");
          statusPill.className = `vis-status-pill ${isFail ? "bad" : "ok"}`;
          statusPill.textContent = isFail ? "✗ FAILED on active specimen" : "✓ PASSED on active specimen";
        }
        const failNodes = [];
        if (isFail && spec.fail_reason) {
          const body = document.createElement("div");
          body.className = "vis-detail-body";
          body.textContent = spec.fail_reason;
          failNodes.push(body);
        }
        if (window.RulekitFactView?.renderConditionCard && fArc.arguments !== undefined) {
          insp.append(window.RulekitFactView.renderConditionCard(
            {
              name: fArc.predicate,
              arguments: fArc.arguments,
              categories: fArc.categories || [],
              kind: fArc.kind,
              source: fArc.source,
            },
            {
              compact: true,
              indexLabel: `W${(fArc.index ?? 0) + 1}`,
              statusNode: statusPill,
              onOpenSource: inst.onOpenSource,
              sourceLabel: "Guard YAML",
              onExploreCategory: inst.onExploreCategory,
              extraNodes: failNodes,
            },
          ));
        } else {
          const head = document.createElement("div");
          head.className = "vis-detail-head";
          const title = document.createElement("span");
          title.className = "mono vis-detail-title";
          title.textContent = `where: ${fArc.detail}`;
          head.append(title);
          const acts = document.createElement("div");
          acts.className = "vis-detail-actions";
          if (statusPill) acts.append(statusPill);
          if (fArc.source && inst.onOpenSource) {
            const yb = document.createElement("button");
            yb.type = "button";
            yb.textContent = "Guard YAML";
            yb.onclick = () => inst.onOpenSource(fArc.source);
            acts.append(yb);
          }
          head.append(acts);
          insp.append(head);
          for (const n of failNodes) insp.append(n);
        }
      }
      rrCard.append(insp);
      root.append(rrCard);

      /* -------- BAND 3: SPECIMEN LIBRARY + AD-HOC MAPPER -------- */
      const specCard = document.createElement("section");
      specCard.className = "bp-section";
      const specHead = document.createElement("div");
      specHead.className = "vis-toolbar";
      const specTitle = document.createElement("span");
      specTitle.className = "pane-title";
      specTitle.style.margin = "0";
      specTitle.textContent = "Specimens — Click Any Sentence to Map Onto Signature & Railroad";
      specHead.append(specTitle);

      // Ad-hoc custom sentence mapper
      const customForm = document.createElement("form");
      customForm.className = "bp-custom-form";
      const customInput = document.createElement("input");
      customInput.type = "text";
      customInput.placeholder = "Test any sentence on this rule…";
      customInput.maxLength = 1000;
      const customBtn = document.createElement("button");
      customBtn.type = "submit";
      customBtn.textContent = "Map sentence";
      customForm.onsubmit = async (ev) => {
        ev.preventDefault();
        const txt = customInput.value.trim();
        if (!txt) return;
        customBtn.disabled = true;
        try {
          const mapped = await api("POST", "/api/explore/blueprint/map", {
            rule_id: inst.ruleId,
            text: txt,
            sentence_index: 0,
            ask_form: inst.askForm,
            reference_year: new Date().getFullYear(),
          });
          if (mapped && !mapped.detail) {
            mapped.id = `custom:${Date.now()}`;
            mapped.source = "custom";
            inst.specimens = [mapped, ...inst.specimens.filter((s) => s.source !== "custom")];
            inst.activeSpecimenId = mapped.id;
            inst.showExamples = true;
            saveMapPref(true);
            if (!mapped.ok && mapped.fail_target) inst.focusId = mapped.fail_target;
            render();
          }
        } finally {
          customBtn.disabled = false;
        }
      };
      customForm.append(customInput, customBtn);
      specHead.append(customForm);
      specCard.append(specHead);

      const liveSpecs = inst.specimens.filter((s) => s.source === "analysis" || s.source === "custom");
      const goodSpecs = inst.specimens.filter((s) => s.source === "validated");
      const badSpecs = inst.specimens.filter((s) => s.source === "rejection");

      const mkSpecBtn = (s) => {
        const b = document.createElement("button");
        b.type = "button";
        const sel = inst.showExamples && inst.activeSpecimenId === s.id;
        b.className = `bp-spec-btn${sel ? (s.ok ? " sel-ok" : " sel-bad") : ""}`;
        const badge = s.source === "analysis"
          ? `<span class="vis-status-pill accent">From Analysis</span> `
          : (s.source === "custom" ? `<span class="vis-status-pill purple">Custom</span> ` : "");
        b.innerHTML = `
          <div class="bp-spec-sent">${badge}${s.ok ? "✓" : "✗"} ${esc(s.sentence)}</div>
          <div class="bp-spec-sub mono ${s.ok ? "ok" : "bad"}">${esc(s.summary || "")}</div>
        `;
        b.onclick = () => {
          inst.activeSpecimenId = s.id;
          inst.showExamples = true;
          saveMapPref(true);
          if (!s.ok && s.fail_target) inst.focusId = s.fail_target;
          render();
        };
        return b;
      };

      if (liveSpecs.length) {
        const lWrap = document.createElement("div");
        lWrap.className = "bp-spec-col";
        liveSpecs.forEach((s) => lWrap.append(mkSpecBtn(s)));
        specCard.append(lWrap);
      }

      const grid = document.createElement("div");
      grid.className = "bp-spec-grid";

      const gCol = document.createElement("div");
      gCol.className = "bp-spec-col";
      const gHead = document.createElement("div");
      gHead.className = "bp-spec-col-head ok";
      gHead.textContent = `✓ Validated Positive Specimens (${goodSpecs.length})`;
      gCol.append(gHead);
      if (goodSpecs.length) goodSpecs.forEach((s) => gCol.append(mkSpecBtn(s)));
      else {
        const empty = document.createElement("div");
        empty.className = "dim";
        empty.style.fontSize = "0.74rem";
        empty.textContent = "No validated reviews recorded yet for this rule — use “Map sentence” above or Generate to record one.";
        gCol.append(empty);
      }

      const bCol = document.createElement("div");
      bCol.className = "bp-spec-col";
      const bHead = document.createElement("div");
      bHead.className = "bp-spec-col-head bad";
      bHead.textContent = `✗ Boundary Rejections (${badSpecs.length})`;
      bCol.append(bHead);
      if (badSpecs.length) badSpecs.forEach((s) => bCol.append(mkSpecBtn(s)));
      else {
        const empty = document.createElement("div");
        empty.className = "dim";
        empty.style.fontSize = "0.74rem";
        empty.textContent = "No invalid boundary reviews recorded yet — test a near-miss sentence via “Map sentence” or Near-Miss tab.";
        bCol.append(empty);
      }

      grid.append(gCol, bCol);
      specCard.append(grid);
      root.append(specCard);

      if (window.RulekitExplorePatterns?.mountRuleNeighbors) {
        inst.neighborsHost.className = "pat-neighbors-host";
        root.append(inst.neighborsHost);
        if (!inst.neighborsLoaded) {
          inst.neighborsLoaded = true;
          window.RulekitExplorePatterns.mountRuleNeighbors(inst.neighborsHost, {
            ruleId: inst.ruleId,
            onExploreRule: (rid, disp = "visual") => {
              if (inst.onExploreRule) inst.onExploreRule(rid, disp);
              else window.RulekitExplore?.visit?.("rule", rid, { display: disp });
            },
            onExploreCategory: inst.onExploreCategory,
            onOpenSource: inst.onOpenSource,
            onOpenExport: inst.onExportSvg,
          });
        }
      }

      container.append(root);
    }

    inst.render = render;
    await loadBlueprint(inst.askForm);
    return inst;
  }

  window.RulekitRuleBlueprint = { mount };
})();
