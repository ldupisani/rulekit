// Dynamic visual lenses for the Analyze workspace:
//   - View 7: Span-Aligned Interlinear Rule Chart
//   - View 8: Near-Miss Counterfactual Inspector (Phase 3)
//   - View 9: End-to-End Epistemic Provenance DAG
//   - View 10: Interactive Word-Swap Perturbation Probe (Phase 4)
(() => {
  const esc = (value) => String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");

  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

  const shortId = (id) => (typeof id === "string" && id.includes("/") ? id.split("/", 2)[1] : String(id || ""));

  const trunc = (text, max = 32) => {
    const s = String(text || "");
    return s.length <= max ? s : s.slice(0, max - 1) + "…";
  };

  function makeBtn(label, onclick, cls = "") {
    const b = document.createElement("button");
    b.type = "button";
    b.className = cls;
    b.textContent = label;
    b.onclick = onclick;
    return b;
  }

  /* ======================================================================== */
  /* VIEW 7: SPAN-ALIGNED INTERLINEAR RULE CHART                              */
  /* ======================================================================== */
  const spanState = {
    sentenceIndex: 0,
    selectedBarId: null,
  };

  function unitTag(u) {
    if (u.unknown) return "unknown!";
    if (u.value !== null && u.value !== undefined) {
      const kind = u.value_kind ? `${u.value_kind}=` : "";
      return `${kind}${u.value}`;
    }
    const senses = u.senses || [];
    if (u.ambiguous && senses.length > 1) return senses.slice(0, 2).join("|") + "?";
    const s0 = senses[0] || "unit";
    if (u.number && (s0 === "noun" || s0 === "pronoun" || s0 === "verb")) {
      return `${s0}·${u.number === "plural" ? "pl" : "sg"}`;
    }
    return s0;
  }

  function buildSentenceBars(sentence, trace) {
    const bars = [];
    const factsById = new Map((trace.semantic?.facts || []).map((f) => [f.id, f]));
    const uidToIdx = new Map((sentence.units || []).map((u, idx) => [u.uid, idx]));

    const resolveIndices = (obj) => {
      if (Array.isArray(obj.unit_indices) && obj.unit_indices.length) return obj.unit_indices;
      const fromConsumed = (obj.consumed || [])
        .map((uid) => uidToIdx.get(uid))
        .filter((idx) => idx !== undefined);
      if (fromConsumed.length) return fromConsumed;
      const bindingSurfs = new Set(
        Object.values(obj.bindings || {}).map((v) => String(v || "").toLowerCase()),
      );
      if (bindingSurfs.size) {
        const matched = (sentence.units || [])
          .map((u, idx) => (bindingSurfs.has(String(u.surface || "").toLowerCase()) ? idx : -1))
          .filter((idx) => idx >= 0);
        if (matched.length) return matched;
      }
      return (sentence.units || []).length ? [0, sentence.units.length - 1] : [];
    };

    if (sentence.is_question && trace.ask) {
      const ask = trace.ask;
      const idxs = resolveIndices(ask);
      if (idxs.length) {
        bars.push({
          id: `ask:${ask.id}`,
          kind: "ask",
          ruleId: ask.id,
          askForm: ask.ask_form || null,
          minIdx: Math.min(...idxs),
          maxIdx: Math.max(...idxs),
          label: `ASK · ${ask.id}${ask.ask_form ? ` [${ask.ask_form}]` : ""}`,
          detail: ask.query
            ? `Resolved query: ${Object.entries(ask.query).map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(", ")}`
            : "Matched question grammar.",
          bindings: ask.bindings || {},
          sourceRef: ask.source_ref || null,
          isAsk: true,
        });
      }
    }

    const matches = sentence.machine_matches || [];
    const ordered = [
      ...matches.filter((m) => !m.shadowed),
      ...matches.filter((m) => m.shadowed),
    ];

    ordered.forEach((m, i) => {
      const idxs = resolveIndices(m);
      if (!idxs.length) return;
      const minIdx = Math.min(...idxs);
      const maxIdx = Math.max(...idxs);
      bars.push({
        id: `m:${i}:${m.rule_id}`,
        kind: m.shadowed ? "shad" : "win",
        ruleId: m.rule_id,
        askForm: null,
        minIdx,
        maxIdx,
        label: `${m.shadowed ? "SHADOWED" : "WINNER"} · ${m.rule_id} (${minIdx}..${maxIdx})`,
        detail: m.shadowed
          ? `Shadowed by ${(m.shadowed_by || []).join(", ") || "more specific rule"}. ${m.description || ""}`
          : (m.description || "Surviving premise match."),
        bindings: m.bindings || {},
        emittedFactIds: m.emitted_fact_ids || [],
        shadowedBy: m.shadowed_by || [],
        sourceRef: m.source_ref || null,
        isAsk: false,
      });

      if (!m.shadowed) {
        const emittedFacts = (m.emitted_fact_ids || []).length
          ? m.emitted_fact_ids.map((fid) => factsById.get(fid)).filter(Boolean)
          : (trace.facts || []).filter((f) => f.source === m.rule_id && f.sentence === sentence.index);
        const summaries = emittedFacts.map((f) => (
          window.RulekitFactView
            ? window.RulekitFactView.summarizeFact(f, 5)
            : `${f.type}(...)`
        ));
        if (summaries.length) {
          bars.push({
            id: `emit:${i}:${m.rule_id}`,
            kind: "fact",
            ruleId: m.rule_id,
            askForm: null,
            minIdx,
            maxIdx,
            label: `EMITS · ${summaries.join("  ;  ")}`,
            detail: `Emitted by ${m.rule_id}`,
            emittedFacts,
            bindings: m.bindings || {},
            sourceRef: m.source_ref || null,
            isAsk: false,
          });
        }
      }
    });

    for (const s of sentence.safety_interceptions || []) {
      bars.push({
        id: `safe:${s.rule_id}`,
        kind: "safety",
        ruleId: s.rule_id,
        askForm: null,
        minIdx: 0,
        maxIdx: Math.max(0, (sentence.units || []).length - 1),
        label: `SAFETY · ${s.rule_id}`,
        detail: s.description || "Safety interception blocked emission.",
        bindings: {},
        sourceRef: s.source_ref || null,
        isAsk: false,
      });
    }

    return bars;
  }

  function renderSpanChart(container, trace, callbacks = {}) {
    container.replaceChildren();
    if (!trace || !trace.sentences?.length) {
      const empty = document.createElement("div");
      empty.className = "vis-empty";
      empty.textContent = "Analyze a problem above to inspect span-aligned rule coverage and shadowing.";
      container.append(empty);
      return;
    }

    const sentences = trace.sentences;
    if (!sentences.some((s) => s.index === spanState.sentenceIndex)) {
      spanState.sentenceIndex = sentences[0].index;
      spanState.selectedBarId = null;
    }
    const activeSent = sentences.find((s) => s.index === spanState.sentenceIndex) || sentences[0];
    const units = activeSent.units || [];
    const bars = buildSentenceBars(activeSent, trace);
    if (!bars.some((b) => b.id === spanState.selectedBarId)) {
      spanState.selectedBarId = bars[0]?.id || null;
    }

    // Top bar: sentence selector pills
    const head = document.createElement("div");
    head.className = "vis-toolbar";
    const pills = document.createElement("div");
    pills.className = "vis-pill-row";
    for (const s of sentences) {
      const nWin = (s.machine_matches || []).filter((m) => !m.shadowed).length;
      const nShad = (s.machine_matches || []).filter((m) => m.shadowed).length;
      const tag = s.is_question
        ? `Q${trace.ask ? " · 1 ask" : " · 0 asks"}`
        : `S${s.index + 1} · ${nWin} win${nShad ? `, ${nShad} shad` : ""}`;
      const b = makeBtn(tag, () => {
        spanState.sentenceIndex = s.index;
        spanState.selectedBarId = null;
        renderSpanChart(container, trace, callbacks);
      }, `vis-pill${s.index === activeSent.index ? " on" : ""}`);
      b.title = s.text;
      pills.append(b);
    }
    head.append(pills);

    const legend = document.createElement("div");
    legend.className = "vis-legend";
    legend.innerHTML = `
      <span><i class="vis-dot dot-green"></i> Winner</span>
      <span><i class="vis-dot dot-amber"></i> Shadowed</span>
      <span><i class="vis-dot dot-accent"></i> Emitted Fact</span>
      <span><i class="vis-dot dot-purple"></i> Ask</span>
    `;
    head.append(legend);
    container.append(head);

    // Sentence quote
    const quote = document.createElement("div");
    quote.className = "vis-quote";
    quote.textContent = activeSent.text;
    container.append(quote);

    // Compute deterministic horizontal geometry for units
    const padX = 16;
    const gapX = 8;
    let curX = padX;
    const boxes = units.map((u, idx) => {
      const surf = u.surface || "";
      const tag = unitTag(u);
      const w = Math.max(66, Math.min(200, Math.max(surf.length * 8.4, tag.length * 7.6) + 22));
      const box = { idx, u, surf, tag, x: curX, w };
      curX += w + gapX;
      return box;
    });
    const totalW = Math.max(620, curX + padX - gapX);

    // Check local unit-to-unit obligation arcs with collision-free lane packing
    const surfaceToIndices = new Map();
    boxes.forEach((b) => {
      if (!surfaceToIndices.has(b.surf)) surfaceToIndices.set(b.surf, []);
      surfaceToIndices.get(b.surf).push(b.idx);
    });
    const rawObArcs = [];
    const seenObKey = new Set();
    for (const b of boxes) {
      for (const ob of b.u.obligations || []) {
        if (ob.met && ob.target && ob.target !== "<pattern>" && typeof ob.target === "string") {
          const candidates = (surfaceToIndices.get(ob.target) || []).filter((i) => i !== b.idx);
          if (!candidates.length) continue;
          const ti = candidates.reduce((best, cur) =>
            Math.abs(cur - b.idx) < Math.abs(best - b.idx) ? cur : best,
          );
          const key = `${b.idx}:${ti}:${ob.need}`;
          if (seenObKey.has(key)) continue;
          seenObKey.add(key);
          const b1 = boxes[b.idx];
          const b2 = boxes[ti];
          const x1 = b1.x + b1.w / 2;
          const x2 = b2.x + b2.w / 2;
          const midX = (x1 + x2) / 2;
          const label = `${ob.need} ✓`;
          const lw = Math.max(54, label.length * 7.6 + 14);
          rawObArcs.push({
            from: b.idx,
            to: ti,
            x1,
            x2,
            midX,
            label,
            lw,
            left: Math.min(x1, x2, midX - lw / 2),
            right: Math.max(x1, x2, midX + lw / 2),
            span: Math.abs(x2 - x1),
          });
        }
      }
    }
    rawObArcs.sort((a, b) => a.span - b.span || a.left - b.left);
    const obLanes = [];
    for (const arc of rawObArcs) {
      let lane = -1;
      for (let li = 0; li < obLanes.length; li++) {
        const collides = obLanes[li].some((other) => !(arc.right + 8 < other.left || arc.left > other.right + 8));
        if (!collides) {
          lane = li;
          break;
        }
      }
      if (lane === -1) {
        lane = obLanes.length;
        obLanes.push([arc]);
      } else {
        obLanes[lane].push(arc);
      }
      arc.lane = lane;
    }

    const tokenTop = 14;
    const tokenH = 52;
    const obLaneStep = 28;
    const obBand = obLanes.length ? obLanes.length * obLaneStep + 22 : 14;
    const barsTop = tokenTop + tokenH + obBand;
    const barH = 30;
    const barGap = 8;
    const totalH = Math.max(132, barsTop + bars.length * (barH + barGap) + 18);

    const cBg = css("--bg");
    const cSurface = css("--panel");
    const cBorder = css("--border-strong");
    const cText = css("--text");
    const cDim = css("--dim");
    const cAccent = css("--accent");
    const cAccentSoft = css("--accent-soft");
    const cGreen = css("--green");
    const cGreenSoft = css("--green-soft");
    const cAmber = css("--amber");
    const cAmberSoft = css("--amber-soft");
    const cRed = css("--red");
    const cRedSoft = css("--red-soft");
    const cPurple = css("--purple");
    const cPurpleSoft = css("--purple-soft");

    let svg = "";
    // Row 1: Unit boxes
    for (const b of boxes) {
      const unk = b.u.unknown;
      const stroke = unk ? cRed : cBorder;
      const fill = unk ? cRedSoft : cSurface;
      svg += `
        <g>
          <rect x="${b.x}" y="${tokenTop}" width="${b.w}" height="${tokenH}" rx="7"
                fill="${fill}" stroke="${stroke}" stroke-width="1.2" />
          <text x="${b.x + b.w / 2}" y="${tokenTop + 21}" text-anchor="middle"
                font-size="13" font-weight="600" fill="${unk ? cRed : cText}"
                font-family="Georgia, serif">${esc(trunc(b.surf, 22))}</text>
          <text x="${b.x + b.w / 2}" y="${tokenTop + 41}" text-anchor="middle"
                font-size="12" fill="${unk ? cRed : cDim}"
                font-family="SF Mono, ui-monospace, monospace">${esc(trunc(b.tag, 20))}</text>
        </g>`;
    }

    // Obligation arcs: curves first, pill-backed labels on top so lines never cross text
    const y0 = tokenTop + tokenH + 3;
    for (const arc of rawObArcs) {
      const yApex = y0 + 20 + arc.lane * obLaneStep;
      svg += `<path d="M ${arc.x1} ${y0} Q ${arc.x1} ${yApex}, ${arc.midX} ${yApex} Q ${arc.x2} ${yApex}, ${arc.x2} ${y0}" fill="none" stroke="${cAccent}" stroke-width="1.4" opacity="0.82" />`;
    }
    for (const arc of rawObArcs) {
      const yApex = y0 + 20 + arc.lane * obLaneStep;
      svg += `
        <rect x="${arc.midX - arc.lw / 2}" y="${yApex - 9}" width="${arc.lw}" height="18" rx="5"
              fill="${cBg}" stroke="${cAccent}" stroke-width="0.9" opacity="0.96" />
        <text x="${arc.midX}" y="${yApex + 4}" text-anchor="middle" font-size="12" fill="${cAccent}"
              font-family="SF Mono, ui-monospace, monospace">${esc(arc.label)}</text>`;
    }

    // Stacked span bars
    bars.forEach((bar, i) => {
      const y = barsTop + i * (barH + barGap);
      const leftBox = boxes[bar.minIdx] || boxes[0];
      const rightBox = boxes[bar.maxIdx] || boxes[boxes.length - 1];
      const x = leftBox ? leftBox.x : padX;
      const w = leftBox && rightBox ? Math.max(140, rightBox.x + rightBox.w - x) : totalW - padX * 2;
      const sel = bar.id === spanState.selectedBarId;
      const palette = {
        win: [cGreenSoft, cGreen],
        shad: [cAmberSoft, cAmber],
        fact: [cAccentSoft, cAccent],
        ask: [cPurpleSoft, cPurple],
        safety: [cRedSoft, cRed],
      }[bar.kind] || [cSurface, cBorder];
      const maxChars = Math.max(18, Math.floor((w - 22) / 7.4));
      svg += `
        <g class="vis-svg-click" data-span-bar="${esc(bar.id)}">
          <rect x="${x}" y="${y}" width="${w}" height="${barH}" rx="6"
                fill="${palette[0]}" stroke="${palette[1]}"
                stroke-width="${sel ? 2.4 : 1.3}"
                stroke-dasharray="${bar.kind === "shad" ? "5 3" : "none"}" />
          <text x="${x + 11}" y="${y + 19}" font-size="12" font-weight="600" fill="${palette[1]}"
                font-family="SF Mono, ui-monospace, monospace">${esc(trunc(bar.label, maxChars))}</text>
        </g>`;
    });

    if (!bars.length) {
      svg += `<text x="${padX}" y="${barsTop + 20}" font-size="13" fill="${cDim}" font-family="-apple-system, sans-serif">No pattern or ask rule matched this sentence — switch to Near-Miss to diagnose why.</text>`;
    }

    const svgWrap = document.createElement("div");
    svgWrap.className = "vis-svg-wrap";
    svgWrap.innerHTML = `<svg viewBox="0 0 ${totalW} ${totalH}" width="${totalW}" height="${totalH}" class="vis-svg">${svg}</svg>`;
    svgWrap.querySelectorAll("[data-span-bar]").forEach((el) => {
      el.addEventListener("click", () => {
        spanState.selectedBarId = el.getAttribute("data-span-bar");
        renderSpanChart(container, trace, callbacks);
      });
    });
    container.append(svgWrap);

    // Selected bar detail + Analyze -> Rule Blueprint inline drawer handoff
    const chosen = bars.find((b) => b.id === spanState.selectedBarId);
    const detail = document.createElement("div");
    detail.className = "vis-detail";
    if (chosen) {
      const top = document.createElement("div");
      top.className = "vis-detail-head";
      const title = document.createElement("span");
      title.className = "mono vis-detail-title";
      title.textContent = chosen.label;
      top.append(title);

      const actions = document.createElement("div");
      actions.className = "vis-detail-actions";
      if (chosen.ruleId && (callbacks.openBlueprint || callbacks.openBlueprintDrawer)) {
        const launch = callbacks.openBlueprint || callbacks.openBlueprintDrawer;
        actions.append(makeBtn("Open in Explore →", () => {
          launch({
            ruleId: chosen.ruleId,
            askForm: chosen.askForm || null,
            sentenceIndex: activeSent.index,
            sentenceText: activeSent.text,
            status: chosen.kind === "shad" ? "shadowed" : "matched",
          });
        }, "primary"));
      }
      if (chosen.sourceRef && callbacks.openSource) {
        actions.append(makeBtn("Open YAML", () => callbacks.openSource(chosen.sourceRef)));
      }
      top.append(actions);
      detail.append(top);

      if (chosen.emittedFacts?.length && window.RulekitFactView) {
        const fList = document.createElement("div");
        fList.className = "fv-stack";
        for (const ef of chosen.emittedFacts) {
          fList.append(window.RulekitFactView.renderFactCard(ef, {
            showSource: false,
            onOpenSource: callbacks.openSource || null,
          }));
        }
        detail.append(fList);
      } else {
        const desc = document.createElement("div");
        desc.className = "vis-detail-body";
        desc.textContent = chosen.detail;
        detail.append(desc);
      }

      const bindingEntries = Object.entries(chosen.bindings || {});
      if (bindingEntries.length) {
        const chips = document.createElement("div");
        chips.className = "vis-chip-row";
        for (const [slot, val] of bindingEntries) {
          const chip = document.createElement("span");
          chip.className = "vis-slot-chip mono";
          chip.textContent = `${slot} = "${val}"`;
          chips.append(chip);
        }
        detail.append(chips);
      }
    } else {
      detail.textContent = "No matched rule bars on this sentence.";
      if (callbacks.openNearMiss) {
        detail.append(" ", makeBtn("Diagnose in Near-Miss →", () => callbacks.openNearMiss(activeSent.index)));
      }
    }
    container.append(detail);
  }

  /* ======================================================================== */
  /* VIEW 9: END-TO-END EPISTEMIC PROVENANCE DAG                              */
  /* ======================================================================== */
  const dagState = {
    focusId: "verdict",
    lastSvg: "",
  };

  function upstreamSet(edges, start) {
    const seen = new Set([start]);
    let changed = true;
    while (changed) {
      changed = false;
      for (const e of edges) {
        if (seen.has(e.to) && !seen.has(e.from)) {
          seen.add(e.from);
          changed = true;
        }
      }
    }
    return seen;
  }

  function renderProvenanceDag(container, trace, callbacks = {}) {
    container.replaceChildren();
    const dag = trace?.provenance_dag;
    if (!dag || !dag.nodes?.length) {
      const empty = document.createElement("div");
      empty.className = "vis-empty";
      empty.textContent = "Analyze a problem above to trace its end-to-end provenance DAG from clauses through synthesis and guards.";
      container.append(empty);
      return;
    }

    if (!dag.nodes.some((n) => n.id === dagState.focusId)) {
      dagState.focusId = dag.nodes.some((n) => n.id === "verdict") ? "verdict" : dag.nodes[0].id;
    }

    const head = document.createElement("div");
    head.className = "vis-toolbar";
    const statusBadge = document.createElement("span");
    statusBadge.className = `vis-status-pill ${dag.committed ? "ok" : "warn"}`;
    statusBadge.textContent = dag.committed ? "COMMIT PATH" : "SAFE DECLINE PATH";
    const hint = document.createElement("span");
    hint.className = "dim";
    hint.textContent = "Click any node to highlight its causal upstream cone.";
    const left = document.createElement("div");
    left.className = "vis-pill-row";
    left.append(statusBadge, hint);
    head.append(left);

    const actions = document.createElement("div");
    actions.className = "vis-detail-actions";
    actions.append(makeBtn("Focus Verdict", () => {
      dagState.focusId = "verdict";
      renderProvenanceDag(container, trace, callbacks);
    }));
    if (callbacks.exportSvg) {
      actions.append(makeBtn("Export SVG", () => callbacks.exportSvg("Provenance DAG (SVG)", dagState.lastSvg, "provenance-dag.svg")));
    }
    head.append(actions);
    container.append(head);

    // Group nodes into present layers (compact out empty middle layers)
    const layerOrder = [0, 1, 2, 3, 4].filter((L) => dag.nodes.some((n) => n.layer === L));
    const layerNames = {
      0: "Clauses",
      1: "Observed / Knowledge",
      2: "Synthesized",
      3: "Proof / Guard Gate",
      4: "Verdict",
    };

    const nodeW = 204;
    const nodeH = 50;
    const colGap = 52;
    const rowGap = 22;
    const padX = 20;
    const topHead = 34;

    const byLayer = new Map(layerOrder.map((L) => [L, dag.nodes.filter((n) => n.layer === L)]));
    const maxRows = Math.max(1, ...layerOrder.map((L) => byLayer.get(L).length));
    const contentH = maxRows * nodeH + (maxRows - 1) * rowGap;
    const totalW = padX * 2 + layerOrder.length * nodeW + Math.max(0, layerOrder.length - 1) * colGap;
    const totalH = topHead + contentH + 28;

    const pos = new Map();
    layerOrder.forEach((L, colIdx) => {
      const items = byLayer.get(L);
      const colH = items.length * nodeH + (items.length - 1) * rowGap;
      const startY = topHead + (contentH - colH) / 2;
      const x = padX + colIdx * (nodeW + colGap);
      items.forEach((n, rowIdx) => {
        pos.set(n.id, { x, y: startY + rowIdx * (nodeH + rowGap), w: nodeW, h: nodeH, node: n });
      });
    });

    const up = upstreamSet(dag.edges, dagState.focusId);

    const palette = {
      clause: [css("--panel"), css("--border-strong"), css("--text")],
      question: [css("--purple-soft"), css("--purple"), css("--purple")],
      fact: [css("--accent-soft"), css("--accent"), css("--accent")],
      knowledge: [css("--accent-soft"), css("--accent"), css("--accent")],
      synth: [css("--purple-soft"), css("--purple"), css("--purple")],
      proof: [css("--accent-soft"), css("--accent"), css("--accent")],
      ok: [css("--green-soft"), css("--green"), css("--green")],
      warn: [css("--amber-soft"), css("--amber"), css("--amber")],
    };
    const cDim = css("--dim");
    const cAccent = css("--accent");
    const cBorder = css("--border-strong");
    const cAmber = css("--amber");
    const cGreen = css("--green");
    const cBg = css("--bg");

    let svg = "";
    // Column headers
    layerOrder.forEach((L, colIdx) => {
      const x = padX + colIdx * (nodeW + colGap) + nodeW / 2;
      svg += `<text x="${x}" y="20" text-anchor="middle" font-size="12" font-weight="700" fill="${cDim}" font-family="-apple-system, sans-serif">${esc(layerNames[L].toUpperCase())}</text>`;
    });

    // Bezier edges
    for (const e of dag.edges) {
      const a = pos.get(e.from);
      const b = pos.get(e.to);
      if (!a || !b) continue;
      const x1 = a.x + a.w;
      const y1 = a.y + a.h / 2;
      const x2 = b.x;
      const y2 = b.y + b.h / 2;
      const cx = (x1 + x2) / 2;
      const hot = up.has(e.from) && up.has(e.to);
      const stroke = hot
        ? (e.kind === "warn" ? cAmber : e.kind === "ok" ? cGreen : cAccent)
        : cBorder;
      svg += `<path d="M ${x1} ${y1} C ${cx} ${y1}, ${cx} ${y2}, ${x2} ${y2}" fill="none" stroke="${stroke}" stroke-width="${hot ? 2.3 : 1.3}" opacity="${hot ? 1 : 0.3}" />`;
    }

    // Nodes
    for (const [id, box] of pos.entries()) {
      const n = box.node;
      const [fill, stroke, textCol] = palette[n.kind] || palette.clause;
      const hot = up.has(id);
      const sel = dagState.focusId === id;
      svg += `
        <g class="vis-svg-click" data-dag-node="${esc(id)}" opacity="${hot ? 1 : 0.36}">
          <rect x="${box.x}" y="${box.y}" width="${box.w}" height="${box.h}" rx="8"
                fill="${fill}" stroke="${stroke}" stroke-width="${sel ? 2.8 : 1.4}" />
          <text x="${box.x + box.w / 2}" y="${box.y + 21}" text-anchor="middle"
                font-size="12" font-weight="700" fill="${textCol}"
                font-family="SF Mono, ui-monospace, monospace">${esc(trunc(n.label, 26))}</text>
          <text x="${box.x + box.w / 2}" y="${box.y + 39}" text-anchor="middle"
                font-size="12" fill="${cDim}"
                font-family="-apple-system, sans-serif">${esc(trunc(n.sub, 28))}</text>
        </g>`;
    }

    const svgStr = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${totalW} ${totalH}" width="${totalW}" height="${totalH}" style="background:${cBg}" class="vis-svg">${svg}</svg>`;
    dagState.lastSvg = svgStr;

    const wrap = document.createElement("div");
    wrap.className = "vis-svg-wrap";
    wrap.innerHTML = svgStr;
    wrap.querySelectorAll("[data-dag-node]").forEach((el) => {
      el.addEventListener("click", () => {
        dagState.focusId = el.getAttribute("data-dag-node");
        renderProvenanceDag(container, trace, callbacks);
      });
    });
    container.append(wrap);

    // Detail readout for focused node (uses shared Fact Card for fact/synth nodes!)
    const cur = dag.nodes.find((n) => n.id === dagState.focusId) || dag.nodes[0];
    const matchedFact = cur.fact_id
      ? (trace.semantic?.facts || []).find((f) => f.id === cur.fact_id)
      : null;

    if (matchedFact && window.RulekitFactView) {
      const wrapDetail = document.createElement("div");
      wrapDetail.className = "fv-stack";
      const coneNote = document.createElement("div");
      coneNote.className = "dim mono";
      coneNote.style.fontSize = "0.7rem";
      coneNote.textContent = `${up.size} causal node${up.size === 1 ? "" : "s"} highlighted in upstream provenance cone`;
      wrapDetail.append(
        coneNote,
        window.RulekitFactView.renderFactCard(matchedFact, {
          indexLabel: cur.fact_id,
          onOpenSource: callbacks.openSource || null,
          onOpenBlueprint: callbacks.openBlueprint
            ? (ruleId, sentIdx) => callbacks.openBlueprint({
                ruleId,
                sentenceIndex: sentIdx,
                sentenceText: (trace.sentences || []).find((s) => s.index === sentIdx)?.text || "",
                status: "matched",
              })
            : null,
        }),
      );
      container.append(wrapDetail);
    } else {
      const detail = document.createElement("div");
      detail.className = "vis-detail";
      const dHead = document.createElement("div");
      dHead.className = "vis-detail-head";
      const dTitle = document.createElement("span");
      dTitle.className = "mono vis-detail-title";
      dTitle.textContent = `${cur.label}  (${up.size} causal node${up.size === 1 ? "" : "s"} in upstream cone)`;
      dHead.append(dTitle);
      const dActs = document.createElement("div");
      dActs.className = "vis-detail-actions";
      if (cur.source_ref && callbacks.openSource) {
        dActs.append(makeBtn("Open YAML", () => callbacks.openSource(cur.source_ref)));
      }
      dHead.append(dActs);
      detail.append(dHead);
      const dBody = document.createElement("div");
      dBody.className = "vis-detail-body";
      dBody.textContent = cur.detail || cur.sub || "";
      detail.append(dBody);
      container.append(detail);
    }
  }

  /* ======================================================================== */
  /* VIEW 8: NEAR-MISS COUNTERFACTUAL INSPECTOR                               */
  /* ======================================================================== */
  const nmState = {
    sentenceIndex: 0,
    ruleQuery: "",
    reports: [],
    selectedRuleId: null,
    lastKey: "",
    reqSeq: 0,
    loading: false,
    error: "",
  };

  async function fetchNearMisses(container, trace, callbacks, { force = false } = {}) {
    const text = (window.RulekitCurrentTrace?.()?.text || "").trim();
    if (!text || !trace?.sentences?.length) return;
    const ruleId = nmState.ruleQuery.trim() || null;
    const key = `${text}||${nmState.sentenceIndex}||${ruleId || ""}`;
    if (!force && key === nmState.lastKey && !nmState.error) {
      drawNearMiss(container, trace, callbacks);
      return;
    }
    nmState.lastKey = key;
    nmState.loading = true;
    nmState.error = "";
    drawNearMiss(container, trace, callbacks);

    const seq = ++nmState.reqSeq;
    try {
      const res = await api("POST", "/api/analyze/near-miss", {
        text,
        sentence_index: nmState.sentenceIndex,
        rule_id: ruleId,
        limit: 8,
        reference_year: new Date().getFullYear(),
      });
      if (seq !== nmState.reqSeq) return;
      if (res.detail) throw new Error(typeof res.detail === "string" ? res.detail : "Near-miss audit failed.");
      nmState.reports = res.reports || [];
      nmState.selectedRuleId = nmState.reports[0]?.rule_id || null;
      nmState.loading = false;
      drawNearMiss(container, trace, callbacks);
    } catch (err) {
      if (seq !== nmState.reqSeq) return;
      nmState.loading = false;
      nmState.reports = [];
      nmState.error = err.message || "Near-miss audit failed.";
      drawNearMiss(container, trace, callbacks);
    }
  }

  function drawNearMiss(container, trace, callbacks) {
    container.replaceChildren();
    if (!trace || !trace.sentences?.length) {
      const empty = document.createElement("div");
      empty.className = "vis-empty";
      empty.textContent = "Analyze a problem above to inspect why specific rules failed or nearly matched.";
      container.append(empty);
      return;
    }

    const panel = document.createElement("div");
    panel.className = "vis-panel";

    // Sentence selector + specific rule audit form
    const bar = document.createElement("div");
    bar.className = "vis-toolbar";
    const pills = document.createElement("div");
    pills.className = "vis-pill-row";
    for (const s of trace.sentences) {
      const label = s.is_question ? "Q" : `S${s.index + 1}`;
      const b = makeBtn(label, () => {
        nmState.sentenceIndex = s.index;
        nmState.lastKey = "";
        fetchNearMisses(container, trace, callbacks, { force: true });
      }, `vis-pill${s.index === nmState.sentenceIndex ? " on" : ""}`);
      b.title = s.text;
      pills.append(b);
    }
    bar.append(pills);

    const form = document.createElement("form");
    form.className = "nm-search-form";
    const dlId = "nm-rule-datalist";
    let dl = document.getElementById(dlId);
    if (!dl) {
      dl = document.createElement("datalist");
      dl.id = dlId;
      document.body.append(dl);
    }
    const proj = typeof state !== "undefined" ? state.project : null;
    if (!dl.children.length && proj) {
      const allIds = [...(proj.rules || []), ...(proj.asks || [])];
      dl.replaceChildren(...allIds.map((rid) => {
        const opt = document.createElement("option");
        opt.value = rid;
        return opt;
      }));
    }
    const input = document.createElement("input");
    input.type = "search";
    input.setAttribute("list", dlId);
    input.placeholder = "Rule or ask ID (blank = auto-discover)…";
    input.value = nmState.ruleQuery;
    input.oninput = () => { nmState.ruleQuery = input.value; };
    const runBtn = document.createElement("button");
    runBtn.type = "submit";
    runBtn.className = "primary";
    runBtn.textContent = "Audit";
    const autoBtn = makeBtn("Auto-discover", () => {
      nmState.ruleQuery = "";
      input.value = "";
      fetchNearMisses(container, trace, callbacks, { force: true });
    });
    form.onsubmit = (ev) => {
      ev.preventDefault();
      nmState.ruleQuery = input.value.trim();
      fetchNearMisses(container, trace, callbacks, { force: true });
    };
    form.append(input, runBtn, autoBtn);
    bar.append(form);
    panel.append(bar);

    const activeSent = trace.sentences.find((s) => s.index === nmState.sentenceIndex) || trace.sentences[0];
    const quote = document.createElement("div");
    quote.className = "vis-quote";
    quote.textContent = `“${activeSent.text}”`;
    panel.append(quote);

    if (nmState.loading) {
      const load = document.createElement("div");
      load.className = "vis-empty";
      load.textContent = "Running counterfactual near-miss audit…";
      panel.append(load);
      container.append(panel);
      return;
    }

    if (nmState.error) {
      const err = document.createElement("div");
      err.className = "bp-inst-bar bad";
      err.textContent = nmState.error;
      panel.append(err);
      container.append(panel);
      return;
    }

    if (!nmState.reports.length) {
      const empty = document.createElement("div");
      empty.className = "vis-empty";
      empty.textContent = "No close near-miss rules found automatically. Enter a specific rule ID above to audit it gate-by-gate.";
      panel.append(empty);
      container.append(panel);
      return;
    }

    // Ranked near-miss pills
    const candRow = document.createElement("div");
    candRow.className = "vis-pill-row";
    for (const r of nmState.reports) {
      const stageTag = r.stage === "where" ? "where ✗" : (r.stage === "matched" ? "matched ✓" : "slot ✗");
      const b = makeBtn(`${r.rule_id} (${r.passed_count}/${r.total_count} · ${stageTag})`, () => {
        nmState.selectedRuleId = r.rule_id;
        drawNearMiss(container, trace, callbacks);
      }, `vis-pill${r.rule_id === nmState.selectedRuleId ? " on" : ""}`);
      candRow.append(b);
    }
    panel.append(candRow);

    const report = nmState.reports.find((r) => r.rule_id === nmState.selectedRuleId) || nmState.reports[0];
    const header = document.createElement("div");
    header.className = `bp-inst-bar ${report.status === "already_matched" ? "ok" : "bad"}`;
    const hLeft = document.createElement("div");
    hLeft.className = "bp-inst-left";
    hLeft.innerHTML = `<strong class="mono">${esc(report.rule_id)}</strong><span>${esc(report.verdict)}</span>`;
    header.append(hLeft);

    const hActs = document.createElement("div");
    hActs.className = "vis-detail-actions";
    if (callbacks.openBlueprint || callbacks.openBlueprintDrawer) {
      const launch = callbacks.openBlueprint || callbacks.openBlueprintDrawer;
      hActs.append(makeBtn(
        report.status === "already_matched" ? "Open in Explore →" : "Open in Explore (✗) →",
        () => launch({
          ruleId: report.rule_id,
          askForm: report.ask_form || null,
          sentenceIndex: activeSent.index,
          sentenceText: activeSent.text,
          status: report.status === "already_matched" ? "matched" : "near_miss",
          specimen: report.blueprint_specimen,
        }),
        "primary",
      ));
    }
    if (report.source_ref && callbacks.openSource) {
      hActs.append(makeBtn("Open Rule YAML", () => callbacks.openSource(report.source_ref)));
    }
    header.append(hActs);
    panel.append(header);

    // Gate-by-gate checklist
    const list = document.createElement("div");
    list.className = "nm-check-list";
    for (const c of report.checks || []) {
      const row = document.createElement("div");
      row.className = `nm-check-row ${c.ok ? "ok" : "bad"}`;
      const gate = document.createElement("div");
      gate.className = "nm-check-gate mono";
      gate.innerHTML = `<span class="nm-mark">${c.ok ? "✓" : "✗"}</span><span>${esc(c.gate)}</span>`;
      const bound = document.createElement("span");
      bound.className = "vis-slot-chip mono";
      bound.textContent = c.bound;
      const det = document.createElement("span");
      det.className = "nm-check-detail";
      det.textContent = c.detail;
      row.append(gate, bound, det);
      if (c.source_ref && callbacks.openSource) {
        row.append(makeBtn("YAML", () => callbacks.openSource(c.source_ref)));
      }
      list.append(row);
    }
    panel.append(list);
    container.append(panel);
  }

  function renderNearMiss(container, trace, callbacks = {}) {
    if (!trace || !trace.sentences?.length) {
      drawNearMiss(container, trace, callbacks);
      return;
    }
    if (!trace.sentences.some((s) => s.index === nmState.sentenceIndex)) {
      nmState.sentenceIndex = trace.sentences[0].index;
    }
    // Only run network audit when Near-Miss tab is actually visible!
    if (container.classList.contains("hidden")) {
      nmState.lastKey = "";
      return;
    }
    fetchNearMisses(container, trace, callbacks);
  }

  /* ======================================================================== */
  /* VIEW 10: INTERACTIVE WORD-SWAP PERTURBATION PROBE ("What If?")           */
  /* ======================================================================== */
  const ptState = {
    sentenceIndex: 0,
    unitUid: null,
    customWords: [],
    payload: null,
    lastKey: "",
    reqSeq: 0,
    loading: false,
    error: "",
  };

  async function fetchPerturb(container, trace, callbacks, { force = false } = {}) {
    const text = (window.RulekitCurrentTrace?.()?.text || "").trim();
    if (!text || !trace?.sentences?.length || ptState.unitUid === null) return;
    const key = `${text}||${ptState.sentenceIndex}||${ptState.unitUid}||${ptState.customWords.join(",")}`;
    if (!force && key === ptState.lastKey && !ptState.error) {
      drawWordSwap(container, trace, callbacks);
      return;
    }
    ptState.lastKey = key;
    ptState.loading = true;
    ptState.error = "";
    drawWordSwap(container, trace, callbacks);

    const seq = ++ptState.reqSeq;
    try {
      const res = await api("POST", "/api/analyze/perturb", {
        text,
        sentence_index: ptState.sentenceIndex,
        unit_uid: ptState.unitUid,
        custom_words: ptState.customWords,
        reference_year: new Date().getFullYear(),
      });
      if (seq !== ptState.reqSeq) return;
      if (res.detail) throw new Error(typeof res.detail === "string" ? res.detail : "Perturbation probe failed.");
      ptState.payload = res;
      ptState.loading = false;
      drawWordSwap(container, trace, callbacks);
    } catch (err) {
      if (seq !== ptState.reqSeq) return;
      ptState.loading = false;
      ptState.payload = null;
      ptState.error = err.message || "Perturbation probe failed.";
      drawWordSwap(container, trace, callbacks);
    }
  }

  function drawWordSwap(container, trace, callbacks) {
    container.replaceChildren();
    if (!trace || !trace.sentences?.length) {
      const empty = document.createElement("div");
      empty.className = "vis-empty";
      empty.textContent = "Analyze a problem above, then click any word in a sentence to probe how swaps affect rule matching and the final verdict.";
      container.append(empty);
      return;
    }

    const panel = document.createElement("div");
    panel.className = "vis-panel";

    // Sentence selector + custom swap input
    const bar = document.createElement("div");
    bar.className = "vis-toolbar";
    const pills = document.createElement("div");
    pills.className = "vis-pill-row";
    for (const s of trace.sentences) {
      const b = makeBtn(s.is_question ? "Q" : `S${s.index + 1}`, () => {
        ptState.sentenceIndex = s.index;
        const nextSent = trace.sentences.find((x) => x.index === s.index) || trace.sentences[0];
        const firstTok = (nextSent.units || []).find((u) => !(u.senses || []).includes("punct"));
        ptState.unitUid = firstTok ? firstTok.uid : null;
        ptState.customWords = [];
        ptState.lastKey = "";
        fetchPerturb(container, trace, callbacks, { force: true });
      }, `vis-pill${s.index === ptState.sentenceIndex ? " on" : ""}`);
      b.title = s.text;
      pills.append(b);
    }
    bar.append(pills);

    const cForm = document.createElement("form");
    cForm.className = "nm-search-form";
    const cInput = document.createElement("input");
    cInput.type = "text";
    cInput.placeholder = "Test custom word swap…";
    cInput.maxLength = 80;
    const cBtn = document.createElement("button");
    cBtn.type = "submit";
    cBtn.textContent = "Test swap";
    cForm.onsubmit = (ev) => {
      ev.preventDefault();
      const w = cInput.value.trim();
      if (!w) return;
      ptState.customWords = [w, ...ptState.customWords.filter((x) => x !== w)].slice(0, 4);
      cInput.value = "";
      fetchPerturb(container, trace, callbacks, { force: true });
    };
    cForm.append(cInput, cBtn);
    bar.append(cForm);
    panel.append(bar);

    // Interactive token strip
    const activeSent = trace.sentences.find((s) => s.index === ptState.sentenceIndex) || trace.sentences[0];
    const strip = document.createElement("div");
    strip.className = "swap-strip";
    for (const u of activeSent.units || []) {
      const isPunct = (u.senses || []).includes("punct");
      if (isPunct) {
        const sp = document.createElement("span");
        sp.className = "swap-punct";
        sp.textContent = u.surface;
        strip.append(sp);
        continue;
      }
      const btn = makeBtn(u.surface, () => {
        ptState.unitUid = u.uid;
        ptState.customWords = [];
        ptState.lastKey = "";
        fetchPerturb(container, trace, callbacks, { force: true });
      }, `swap-tok${u.uid === ptState.unitUid ? " active" : ""}`);
      strip.append(btn);
    }
    panel.append(strip);

    if (ptState.loading) {
      const load = document.createElement("div");
      load.className = "vis-empty";
      load.textContent = "Running pack-driven word-swap perturbations…";
      panel.append(load);
      container.append(panel);
      return;
    }

    if (ptState.error) {
      const err = document.createElement("div");
      err.className = "bp-inst-bar bad";
      err.textContent = ptState.error;
      panel.append(err);
      container.append(panel);
      return;
    }

    const data = ptState.payload;
    if (!data || !data.cases?.length) {
      const empty = document.createElement("div");
      empty.className = "vis-empty";
      empty.textContent = "Click any word above to test automatic category, inflection, antonym, and disjoint-contrast substitutions.";
      panel.append(empty);
      container.append(panel);
      return;
    }

    const tokInfo = document.createElement("div");
    tokInfo.className = "dim mono";
    tokInfo.style.fontSize = "0.72rem";
    tokInfo.textContent = `Probing “${data.token.surface}” (lemma=${data.token.lemma}, senses=${(data.token.senses || []).join("/") || "unknown"}`
      + ((data.token.categories || []).length ? `, cats=${data.token.categories.slice(0, 4).join(", ")}` : "") + ")";
    panel.append(tokInfo);

    const wrap = document.createElement("div");
    wrap.className = "mx-table-wrap";
    const table = document.createElement("table");
    table.className = "swap-table";
    table.innerHTML = `<thead><tr>
      <th>Substitution</th>
      <th>Contrast / Category</th>
      <th>Outcome</th>
      <th>Rule / Verdict Impact</th>
      <th></th>
    </tr></thead>`;
    const tbody = document.createElement("tbody");
    for (const c of data.cases) {
      const tr = document.createElement("tr");
      const cls = c.outcome === "same" ? "ok" : (c.outcome === "shift" ? "purple" : "warn");
      const lbl = c.outcome === "same" ? "Commits (Same)" : (c.outcome === "shift" ? "Rule / Value Shift" : "Safe Decline");
      tr.innerHTML = `
        <td class="swap-word-cell">${esc(c.word)}</td>
        <td>${esc(c.category_note)}</td>
        <td><span class="vis-status-pill ${cls}">${lbl}</span></td>
        <td><div class="mono" style="font-size:0.72rem;">${esc(c.gate_detail)}</div><div class="dim" style="font-size:0.72rem;">${esc(c.detail)}</div></td>
        <td></td>
      `;
      if (c.strategy !== "baseline" && callbacks.analyzeVariant) {
        tr.lastElementChild.append(makeBtn("Analyze →", () => callbacks.analyzeVariant(c.variant_text)));
      }
      tbody.append(tr);
    }
    table.append(tbody);
    wrap.append(table);
    panel.append(wrap);
    container.append(panel);
  }

  function renderWordSwap(container, trace, callbacks = {}) {
    if (!trace || !trace.sentences?.length) {
      drawWordSwap(container, trace, callbacks);
      return;
    }
    if (!trace.sentences.some((s) => s.index === ptState.sentenceIndex)) {
      ptState.sentenceIndex = trace.sentences[0].index;
      ptState.unitUid = null;
    }
    const activeSent = trace.sentences.find((s) => s.index === ptState.sentenceIndex) || trace.sentences[0];
    if (ptState.unitUid === null || !(activeSent.units || []).some((u) => u.uid === ptState.unitUid)) {
      const first = (activeSent.units || []).find((u) => !(u.senses || []).includes("punct"));
      ptState.unitUid = first ? first.uid : null;
    }
    if (container.classList.contains("hidden")) {
      ptState.lastKey = "";
      return;
    }
    fetchPerturb(container, trace, callbacks);
  }

  window.RulekitAnalyzeViews = {
    renderSpanChart,
    renderProvenanceDag,
    renderNearMiss,
    renderWordSwap,
    focusNearMissSentence(index = 0) {
      nmState.sentenceIndex = index;
      nmState.ruleQuery = "";
      nmState.lastKey = "";
    },
    resetSpanSentence(index = 0) {
      spanState.sentenceIndex = index;
      spanState.selectedBarId = null;
    },
  };
})();
