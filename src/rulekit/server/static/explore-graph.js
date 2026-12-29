// Zero-dependency deterministic SVG graph workbench for RuleKit Explore.
(() => {
  const SVG_NS = "http://www.w3.org/2000/svg";

  const ALL_FAMILIES = [
    "membership",
    "taxonomy",
    "semantic_roles",
    "contrast",
    "compatibility",
    "rule_focused",
    "rule_broad",
    "rule_conditions",
    "co_use",
  ];

  const FAMILY_META = [
    { id: "membership", label: "Membership" },
    { id: "taxonomy", label: "Taxonomy" },
    { id: "semantic_roles", label: "Roles" },
    { id: "contrast", label: "Contrast" },
    { id: "rule_focused", label: "Rules" },
    { id: "rule_conditions", label: "Cond / Excl" },
    { id: "rule_broad", label: "Broad" },
    { id: "compatibility", label: "Compat" },
    { id: "co_use", label: "Co-use" },
  ];

  const LENSES = {
    focused: {
      label: "Focused",
      families: ["membership", "taxonomy", "semantic_roles", "contrast", "rule_focused", "rule_conditions"],
    },
    taxonomy: {
      label: "Taxonomy",
      families: ["membership", "taxonomy", "semantic_roles", "contrast", "compatibility"],
    },
    blast_radius: {
      label: "Blast radius",
      families: ["membership", "taxonomy", "rule_focused", "rule_conditions"],
    },
    all: {
      label: "All",
      families: [...ALL_FAMILIES],
    },
  };

  const ARROW_TIP_OFFSET = 9.5; // 8.5px marker reach beyond refX=1 + 1px border clearance

  const MARKERS = [
    { id: "eg-arrow-accent", cssVar: "--accent", fallback: "#1d4e78" },
    { id: "eg-arrow-amber", cssVar: "--amber", fallback: "#8f5b10" },
    { id: "eg-arrow-green", cssVar: "--green", fallback: "#1f6845" },
    { id: "eg-arrow-purple", cssVar: "--purple", fallback: "#5b3f8c" },
    { id: "eg-arrow-red", cssVar: "--red", fallback: "#9b2c3d" },
    { id: "eg-arrow-dim", cssVar: "--dim", fallback: "#69707d" },
  ];

  function resolveCssColor(cssVar, fallback) {
    try {
      const val = getComputedStyle(document.documentElement).getPropertyValue(cssVar).trim();
      if (val) return val;
    } catch {}
    return fallback;
  }

  function syncMarkerColors() {
    if (!dom || !dom.svg) return;
    for (const m of MARKERS) {
      const path = dom.svg.querySelector(`#${m.id} path`);
      if (path) path.setAttribute("fill", resolveCssColor(m.cssVar, m.fallback));
    }
  }

  function exportStandaloneSvg() {
    if (!dom || !dom.svg) return;
    const clone = dom.svg.cloneNode(true);
    clone.setAttribute("xmlns", SVG_NS);
    const rect = dom.svg.getBoundingClientRect();
    const w = Math.max(400, Math.round(rect.width || 900));
    const h = Math.max(300, Math.round(rect.height || 520));
    clone.setAttribute("width", String(w));
    clone.setAttribute("height", String(h));
    clone.setAttribute("viewBox", `0 0 ${w} ${h}`);

    // Inline computed SVG styling so exported file renders identically outside the Designer
    const origEls = dom.svg.querySelectorAll("*");
    const cloneEls = clone.querySelectorAll("*");
    const styleProps = [
      "fill", "fill-opacity", "stroke", "stroke-width", "stroke-dasharray",
      "stroke-linecap", "stroke-opacity", "opacity", "font-family",
      "font-size", "font-weight", "text-anchor", "dominant-baseline",
    ];
    for (let i = 0; i < origEls.length && i < cloneEls.length; i++) {
      const cs = getComputedStyle(origEls[i]);
      for (const prop of styleProps) {
        const val = cs.getPropertyValue(prop);
        if (val && val !== "none" && val !== "normal" && val !== "auto") {
          cloneEls[i].style.setProperty(prop, val);
        }
      }
      if (cs.getPropertyValue("fill") === "none") cloneEls[i].style.setProperty("fill", "none");
      if (cs.getPropertyValue("stroke") === "none") cloneEls[i].style.setProperty("stroke", "none");
    }

    const bgRect = svgEl("rect", {
      x: 0, y: 0, width: w, height: h,
      fill: resolveCssColor("--bg", "#f7f5f0"),
    });
    const defsNode = clone.querySelector("defs");
    if (defsNode && defsNode.nextSibling) clone.insertBefore(bgRect, defsNode.nextSibling);
    else clone.prepend(bgRect);

    const serialized = new XMLSerializer().serializeToString(clone);
    const slug = (state?.root?.label || currentParams?.rootId || "ontology")
      .toLowerCase().replace(/[^a-z0-9_-]+/g, "-").replace(/^-|-$/g, "");
    window.RulekitExportModal?.open(
      `Explore Graph — Standalone SVG (${document.documentElement.dataset.theme || "paper"} theme)`,
      serialized,
      `rulekit-graph-${slug || "ontology"}.svg`,
    );
  }

  window.addEventListener("rulekit:themechange", syncMarkerColors);

  let helpers = null;
  let host = null;
  let graphReq = 0;

  // Graph UI preferences persisted across queries in the session.
  let activeLens = "focused";
  let activeFamilies = new Set(LENSES.focused.families);
  let depth = 1;
  let layoutMode = "layered"; // "layered" | "radial"
  let highlightText = "";

  // Current focal query context + live graph state.
  let currentParams = null;
  let state = null; // { fingerprint, root, layoutHint, summary, nodes: Map, edges: Map, overflows: Map }
  let hiddenNodes = new Set();
  let expandedNodes = new Set(); // node ids whose 1-hop neighborhood was merged in
  let pinnedPositions = new Map(); // nodeId -> { x, y }
  let computedPositions = new Map(); // nodeId -> { x, y, w, h, layer }
  let selected = null; // { type: "node" | "edge" | "overflow", id: string }
  let hovered = null; // { type: "node" | "edge" | "overflow", id: string }
  let detailCache = new Map(); // `${fingerprint}:${kind}:${key}` -> payload

  // Navigation history stack.
  let history = [];
  let historyIndex = -1;

  // Viewport camera state.
  let view = { tx: 40, ty: 200, scale: 1 };

  // DOM references inside the mounted workbench.
  let dom = null;

  function svgEl(tag, attrs = {}, text = null) {
    const node = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v !== null && v !== undefined) node.setAttribute(k, String(v));
    }
    if (text !== null) node.textContent = text;
    return node;
  }

  function btn(label, onClick, cls = "") {
    const b = el("button", cls, label);
    b.type = "button";
    b.onclick = onClick;
    return b;
  }

  function truncate(text, maxChars) {
    if (!text || text.length <= maxChars) return text || "";
    return text.slice(0, maxChars - 1) + "…";
  }

  function edgeMarkerId(edge) {
    if (!edge.directed) return null;
    if (edge.evidence === "confirmed") return "url(#eg-arrow-green)";
    switch (edge.kind) {
      case "direct_member":
      case "inherited_member":
      case "rule_literal":
      case "rule_condition":
      case "antonym":
        return "url(#eg-arrow-amber)";
      case "selectional_role":
      case "adposition_role":
      case "rule_slot":
        return "url(#eg-arrow-green)";
      case "disjoint":
      case "rule_excluded":
        return "url(#eg-arrow-red)";
      case "rule_broad":
        return "url(#eg-arrow-dim)";
      default:
        return edge.family === "compatibility" || edge.kind === "co_use"
          ? "url(#eg-arrow-purple)"
          : "url(#eg-arrow-accent)";
    }
  }

  function nodeSublabel(node) {
    const m = node.meta || {};
    if (node.kind === "word") {
      const senses = Object.keys(m.senses || {});
      if (senses.length) return senses.join(" · ");
      return m.is_literal ? "literal" : (m.known === false ? "unknown" : "surface");
    }
    if (node.kind === "category") {
      const parts = [];
      if (m.root_sense) parts.push(m.root_sense);
      if (typeof m.all_members === "number") parts.push(m.all_members + "w");
      if (typeof m.rule_count === "number") parts.push(m.rule_count + "r");
      return parts.join(" · ");
    }
    if (node.kind === "rule") {
      const parts = [m.rule_kind || "pattern"];
      if (m.pack) parts.push(m.pack);
      if (m.generation && m.generation !== "normal") parts.push(m.generation);
      return parts.join(" · ");
    }
    if (node.kind === "frame") {
      return (m.frame_kind || "frame").replaceAll("_", " ");
    }
    return "";
  }

  function measureNodeBox(item) {
    if (item.kind === "overflow") {
      const label = truncate(item.label, 28);
      return { w: Math.max(122, Math.min(220, label.length * 7.4 + 26)), h: 30, display: label, sub: "" };
    }
    if (item.kind === "frame") {
      const label = truncate(item.label, 20);
      return { w: Math.max(106, Math.min(180, label.length * 7.4 + 30)), h: 36, display: label, sub: "" };
    }
    const maxChars = item.kind === "rule" ? 30 : 26;
    const display = truncate(item.label, maxChars);
    const sub = truncate(nodeSublabel(item), 30);
    const textW = Math.max(display.length * 7.6, sub.length * 6.0);
    const w = Math.max(128, Math.min(256, Math.ceil(textW + 26)));
    const h = sub ? 44 : 34;
    return { w, h, display, sub };
  }

  function buildGraphUrl(params) {
    const q = new URLSearchParams({
      root_kind: params.rootKind,
      root_id: params.rootId,
      depth: String(params.depth ?? depth),
      rule_kind: params.ruleKind || "all",
      word_view: params.wordView || "focused",
      route: params.route || "all",
      include_forms: String(Boolean(params.includeForms)),
      edge_families: [...activeFamilies].join(","),
      max_nodes: String(params.maxNodes || 70),
      max_edges: String(params.maxEdges || 180),
      bucket_limit: String(params.bucketLimit || 12),
    });
    if (params.referenceYear) q.set("reference_year", String(params.referenceYear));
    if (params.expandBucket) {
      q.set("expand_bucket", params.expandBucket);
      q.set("offset", String(params.offset || 0));
    }
    return "/api/explore/graph?" + q;
  }

  function buildWorkbench(container) {
    host = container;
    container.replaceChildren();
    const wrap = el("div", "eg-workbench");

    // Toolbar
    const toolbar = el("div", "eg-toolbar");
    const row1 = el("div", "eg-toolbar-row");

    // Lenses
    const lensGroup = el("div", "eg-toolbar-group");
    lensGroup.append(el("span", "eg-toolbar-label", "Lens"));
    const lensButtons = {};
    for (const [lensId, spec] of Object.entries(LENSES)) {
      const b = btn(spec.label, () => applyLens(lensId), "eg-chip");
      lensButtons[lensId] = b;
      lensGroup.append(b);
    }

    // Depth toggle
    const depthGroup = el("div", "eg-toolbar-group");
    depthGroup.append(el("span", "eg-toolbar-label", "Depth"));
    const depthBtns = {};
    for (const d of [1, 2]) {
      const b = btn(d + (d === 1 ? " hop" : " hops"), () => {
        if (depth === d) return;
        depth = d;
        syncToolbarState();
        if (currentParams) fetchRoot(currentParams, { pushHistory: false });
      }, "eg-chip");
      depthBtns[d] = b;
      depthGroup.append(b);
    }

    // Layout toggle
    const layoutGroup = el("div", "eg-toolbar-group");
    layoutGroup.append(el("span", "eg-toolbar-label", "Layout"));
    const layoutBtns = {};
    for (const [id, label] of [["layered", "Layered"], ["radial", "Radial ego"]]) {
      const b = btn(label, () => {
        if (layoutMode === id) return;
        layoutMode = id;
        pinnedPositions.clear();
        syncToolbarState();
        renderCanvas(true);
      }, "eg-chip");
      layoutBtns[id] = b;
      layoutGroup.append(b);
    }

    // Quick in-graph highlight filter
    const filterInput = el("input", "eg-filter-input");
    filterInput.type = "search";
    filterInput.placeholder = "Highlight in graph…";
    filterInput.setAttribute("aria-label", "Highlight nodes in graph");
    filterInput.value = highlightText;
    filterInput.oninput = () => {
      highlightText = filterInput.value.trim().toLowerCase();
      applyHighlightClasses();
    };

    row1.append(lensGroup, depthGroup, layoutGroup, filterInput);

    // Row 2: edge family toggles
    const row2 = el("div", "eg-toolbar-row");
    const famGroup = el("div", "eg-toolbar-group");
    famGroup.append(el("span", "eg-toolbar-label", "Edges"));
    const familyButtons = {};
    for (const fam of FAMILY_META) {
      const b = btn(fam.label, () => toggleFamily(fam.id), "eg-chip fam-" + fam.id);
      familyButtons[fam.id] = b;
      famGroup.append(b);
    }
    row2.append(famGroup);

    // Row 3: history breadcrumbs + camera controls
    const row3 = el("div", "eg-toolbar-row");
    const backBtn = btn("←", () => navigateHistory(-1), "");
    backBtn.title = "Previous graph root";
    backBtn.setAttribute("aria-label", "Previous graph root");
    const fwdBtn = btn("→", () => navigateHistory(1), "");
    fwdBtn.title = "Next graph root";
    fwdBtn.setAttribute("aria-label", "Next graph root");
    const crumbs = el("div", "eg-breadcrumbs");

    const camera = el("div", "eg-camera");
    const zoomOutBtn = btn("−", () => zoomBy(0.82));
    zoomOutBtn.title = "Zoom out (-)";
    const fitBtn = btn("Fit", () => fitToView());
    fitBtn.title = "Fit graph to view (0)";
    const zoomInBtn = btn("+", () => zoomBy(1.22));
    zoomInBtn.title = "Zoom in (+)";
    const resetBtn = btn("Reset", () => {
      pinnedPositions.clear();
      hiddenNodes.clear();
      expandedNodes.clear();
      selected = null;
      highlightText = "";
      filterInput.value = "";
      if (currentParams) fetchRoot(currentParams, { pushHistory: false });
    });
    resetBtn.title = "Reset expansions, hidden nodes, and layout";
    const exportSvgBtn = btn("Export SVG", () => exportStandaloneSvg());
    exportSvgBtn.title = "Export current graph as a standalone theme-matched SVG";
    camera.append(zoomOutBtn, fitBtn, zoomInBtn, resetBtn, exportSvgBtn);
    row3.append(backBtn, fwdBtn, crumbs, camera);

    toolbar.append(row1, row2, row3);

    // Main split body: SVG canvas + docked inspector drawer
    const body = el("div", "eg-body");
    const canvasWrap = el("div", "eg-canvas-wrap");
    const svg = svgEl("svg", {
      class: "eg-svg",
      tabindex: "0",
      role: "region",
      "aria-label": "RuleKit word, category, and rule graph",
    });

    const defs = svgEl("defs");
    for (const m of MARKERS) {
      const marker = svgEl("marker", {
        id: m.id,
        viewBox: "0 0 10 8",
        refX: "1",
        refY: "4",
        markerWidth: "10",
        markerHeight: "8",
        markerUnits: "userSpaceOnUse",
        orient: "auto-start-reverse",
      });
      marker.append(svgEl("path", { d: "M 0 0.75 L 9.5 4 L 0 7.25 z", fill: resolveCssColor(m.cssVar, m.fallback) }));
      defs.append(marker);
    }
    svg.append(defs);

    const viewport = svgEl("g", { class: "eg-viewport" });
    const edgesLayer = svgEl("g", { class: "eg-edges" });
    const labelsLayer = svgEl("g", { class: "eg-edge-labels" });
    const nodesLayer = svgEl("g", { class: "eg-nodes" });
    viewport.append(edgesLayer, labelsLayer, nodesLayer);
    svg.append(viewport);

    // Floating legend
    const legend = el("div", "eg-legend");
    for (const [cls, label] of [
      ["word", "Word"],
      ["category", "Category"],
      ["pattern", "Pattern"],
      ["ask", "Ask"],
      ["frame", "3-way frame"],
      ["excluded", "Excluded"],
    ]) {
      const item = el("span", "eg-legend-item");
      item.append(el("span", "eg-swatch " + cls), document.createTextNode(label));
      legend.append(item);
    }

    const tooltip = el("div", "eg-tooltip hidden");
    canvasWrap.append(svg, legend, tooltip);

    const inspector = el("aside", "eg-inspector");
    inspector.setAttribute("aria-label", "Graph selection details");

    body.append(canvasWrap, inspector);
    wrap.append(toolbar, body);
    container.append(wrap);

    dom = {
      wrap,
      lensButtons,
      depthBtns,
      layoutBtns,
      familyButtons,
      filterInput,
      backBtn,
      fwdBtn,
      crumbs,
      canvasWrap,
      svg,
      viewport,
      edgesLayer,
      labelsLayer,
      nodesLayer,
      tooltip,
      inspector,
    };

    wireCanvasInteractions();
    syncToolbarState();
  }

  function syncToolbarState() {
    if (!dom) return;
    for (const [lensId, b] of Object.entries(dom.lensButtons)) {
      const on = activeLens === lensId;
      b.classList.toggle("on", on);
      b.setAttribute("aria-pressed", String(on));
    }
    for (const [d, b] of Object.entries(dom.depthBtns)) {
      const on = depth === Number(d);
      b.classList.toggle("on", on);
      b.setAttribute("aria-pressed", String(on));
    }
    for (const [id, b] of Object.entries(dom.layoutBtns)) {
      const on = layoutMode === id;
      b.classList.toggle("on", on);
      b.setAttribute("aria-pressed", String(on));
    }
    for (const [famId, b] of Object.entries(dom.familyButtons)) {
      const on = activeFamilies.has(famId);
      b.classList.toggle("on", on);
      b.setAttribute("aria-pressed", String(on));
    }
    dom.backBtn.disabled = historyIndex <= 0;
    dom.fwdBtn.disabled = historyIndex >= history.length - 1;
    dom.crumbs.replaceChildren();
    const start = Math.max(0, history.length - 6);
    for (let i = start; i < history.length; i++) {
      if (i > start) dom.crumbs.append(el("span", "dim", "›"));
      const item = history[i];
      const crumb = btn(
        item.rootId,
        () => jumpToHistory(i),
        "eg-crumb" + (i === historyIndex ? " current" : ""),
      );
      crumb.title = item.rootKind + ": " + item.rootId;
      dom.crumbs.append(crumb);
    }
  }

  function applyLens(lensId) {
    const spec = LENSES[lensId];
    if (!spec) return;
    activeLens = lensId;
    activeFamilies = new Set(spec.families);
    if (lensId === "blast_radius") depth = 2;
    syncToolbarState();
    if (currentParams) fetchRoot(currentParams, { pushHistory: false });
  }

  function toggleFamily(famId) {
    if (activeFamilies.has(famId)) {
      if (activeFamilies.size === 1) return; // keep at least one family active
      activeFamilies.delete(famId);
    } else {
      activeFamilies.add(famId);
    }
    // Match against presets if exact, otherwise mark custom.
    activeLens = null;
    for (const [lensId, spec] of Object.entries(LENSES)) {
      if (spec.families.length === activeFamilies.size && spec.families.every((f) => activeFamilies.has(f))) {
        activeLens = lensId;
        break;
      }
    }
    syncToolbarState();
    if (currentParams) fetchRoot(currentParams, { pushHistory: false });
  }

  function pushHistoryEntry(params) {
    const key = params.rootKind + ":" + params.rootId;
    const curr = history[historyIndex];
    if (curr && curr.rootKind + ":" + curr.rootId === key) {
      history[historyIndex] = { ...params };
      return;
    }
    history = history.slice(0, historyIndex + 1);
    history.push({ ...params });
    if (history.length > 25) history.shift();
    historyIndex = history.length - 1;
  }

  function navigateHistory(delta) {
    const next = historyIndex + delta;
    if (next < 0 || next >= history.length) return;
    jumpToHistory(next);
  }

  function jumpToHistory(index) {
    if (index < 0 || index >= history.length) return;
    historyIndex = index;
    const item = history[index];
    helpers.syncSearch(item.rootKind, item.rootId);
    fetchRoot(item, { pushHistory: false });
  }

  async function fetchRoot(params, { pushHistory = true, preserveExpansions = false } = {}) {
    currentParams = { ...params };
    if (pushHistory) pushHistoryEntry(currentParams);
    if (!dom || !host?.contains(dom.wrap)) buildWorkbench(host);
    syncToolbarState();
    const id = ++graphReq;
    helpers.setStatus("Loading graph…");
    if (!preserveExpansions) {
      expandedNodes.clear();
      hiddenNodes.clear();
      pinnedPositions.clear();
      selected = null;
    }
    hovered = null;
    try {
      const payload = await api("GET", buildGraphUrl(currentParams));
      if (id !== graphReq) return;
      if (payload.detail) throw new Error(helpers.errorMessage(payload.detail));
      state = {
        fingerprint: payload.fingerprint,
        root: payload.root,
        layoutHint: payload.layout_hint,
        summary: payload.summary,
        nodes: new Map(payload.nodes.map((n) => [n.id, n])),
        edges: new Map(payload.edges.map((e) => [e.id, e])),
        overflows: new Map((payload.overflows || []).map((o) => [o.id, o])),
      };
      if (preserveExpansions && expandedNodes.size) {
        const toReExpand = [...expandedNodes];
        expandedNodes.clear();
        for (const nodeId of toReExpand) {
          const existing = state.nodes.get(nodeId);
          if (existing && existing.expandable && nodeId !== state.root.id) {
            await expandNodeById(nodeId, { quiet: true, reqId: id });
          }
        }
        if (id !== graphReq) return;
      }
      updateStatusLine();
      renderCanvas(true);
      renderInspector();
    } catch (error) {
      if (id !== graphReq) return;
      helpers.setStatus(error.message);
      state = null;
      if (dom) {
        dom.edgesLayer.replaceChildren();
        dom.labelsLayer.replaceChildren();
        dom.nodesLayer.replaceChildren();
        dom.inspector.replaceChildren(el("p", "dim", error.message));
      }
    }
  }

  function updateStatusLine(extra = "") {
    if (!state) return;
    const visNodes = [...state.nodes.values()].filter((n) => !hiddenNodes.has(n.id)).length;
    const visEdges = [...state.edges.values()].filter(
      (e) => !hiddenNodes.has(e.source_id) && !hiddenNodes.has(e.target_id),
    ).length;
    const ovTotal = [...state.overflows.values()].reduce((acc, o) => acc + (o.remaining || 0), 0);
    let msg = `${state.root.kind} “${state.root.key}” · ${visNodes} nodes, ${visEdges} edges`;
    if (ovTotal > 0) msg += ` · ${state.overflows.size} expandable group${state.overflows.size === 1 ? "" : "s"}`;
    if (extra) msg += " · " + extra;
    helpers.setStatus(msg);
  }

  function mergeSubgraph(payload, { replaceOverflowId = null, sourceNodeId = null } = {}) {
    if (!state) return;
    state.fingerprint = payload.fingerprint;
    let addedNodes = 0;
    for (const node of payload.nodes || []) {
      const existing = state.nodes.get(node.id);
      if (!existing) {
        // Place newly expanded nodes near an existing layer without clobbering root flag.
        state.nodes.set(node.id, { ...node, is_root: false });
        addedNodes += 1;
      } else {
        state.nodes.set(node.id, { ...existing, meta: { ...existing.meta, ...node.meta } });
      }
    }
    for (const edge of payload.edges || []) {
      const existing = state.edges.get(edge.id);
      if (!existing) {
        state.edges.set(edge.id, edge);
      } else {
        const mergedPositions = [...(existing.positions || [])];
        for (const p of edge.positions || []) {
          if (!mergedPositions.some((q) => q.label === p.label && q.form === p.form && q.route === p.route)) {
            mergedPositions.push(p);
          }
        }
        state.edges.set(edge.id, { ...existing, ...edge, positions: mergedPositions });
      }
    }
    if (replaceOverflowId) {
      state.overflows.delete(replaceOverflowId);
    }
    for (const ov of payload.overflows || []) {
      if (replaceOverflowId) {
        if (ov.id === replaceOverflowId) state.overflows.set(ov.id, ov);
      } else if (!state.overflows.has(ov.id) && (!sourceNodeId || ov.owner_id === sourceNodeId)) {
        state.overflows.set(ov.id, ov);
      }
    }
    return addedNodes;
  }

  async function expandNodeById(nodeId, { quiet = false, reqId = null } = {}) {
    if (!state) return;
    const node = state.nodes.get(nodeId);
    if (!node || !node.expandable) return;
    if (!quiet) helpers.setStatus(`Expanding ${node.label}…`);
    try {
      const payload = await api("GET", buildGraphUrl({
        rootKind: node.kind,
        rootId: node.key,
        depth: 1,
        ruleKind: currentParams?.ruleKind || "all",
        wordView: currentParams?.wordView || "focused",
        route: currentParams?.route || "all",
        includeForms: currentParams?.includeForms || false,
        referenceYear: currentParams?.referenceYear,
        maxNodes: 40,
        maxEdges: 90,
        bucketLimit: 8,
      }));
      if (reqId !== null && reqId !== graphReq) return;
      if (payload.detail) throw new Error(helpers.errorMessage(payload.detail));
      expandedNodes.add(nodeId);
      const added = mergeSubgraph(payload, { sourceNodeId: nodeId });
      if (!quiet) {
        updateStatusLine(added ? `+${added} nodes from ${node.label}` : `No new neighbors for ${node.label}`);
        renderCanvas(false);
        renderInspector();
      }
    } catch (error) {
      if (!quiet) helpers.setStatus(error.message);
    }
  }

  async function expandOverflow(overflowId) {
    if (!state) return;
    const ov = state.overflows.get(overflowId);
    if (!ov) return;
    const owner = state.nodes.get(ov.owner_id);
    if (!owner) return;
    helpers.setStatus(`Loading ${ov.label}…`);
    try {
      const payload = await api("GET", buildGraphUrl({
        rootKind: owner.kind,
        rootId: owner.key,
        depth: 1,
        ruleKind: currentParams?.ruleKind || "all",
        wordView: ov.bucket === "broad_rules" ? "broad" : (currentParams?.wordView || "focused"),
        route: currentParams?.route || "all",
        includeForms: currentParams?.includeForms || false,
        referenceYear: currentParams?.referenceYear,
        maxNodes: 80,
        maxEdges: 180,
        bucketLimit: 12,
        expandBucket: ov.bucket,
        offset: ov.next_offset || 0,
      }));
      if (payload.detail) throw new Error(helpers.errorMessage(payload.detail));
      if (ov.bucket === "broad_rules" && !activeFamilies.has("rule_broad")) {
        activeFamilies.add("rule_broad");
        activeLens = null;
        syncToolbarState();
      }
      const added = mergeSubgraph(payload, { replaceOverflowId: overflowId });
      if (selected?.type === "overflow" && selected.id === overflowId && !state.overflows.has(overflowId)) {
        selected = null;
      }
      updateStatusLine(`+${added} nodes loaded`);
      renderCanvas(false);
      renderInspector();
    } catch (error) {
      helpers.setStatus(error.message);
    }
  }

  // ---------- deterministic layout engine ----------

  function visibleItems() {
    if (!state) return { nodes: [], edges: [], overflows: [] };
    const nodes = [...state.nodes.values()].filter((n) => !hiddenNodes.has(n.id));
    const nodeSet = new Set(nodes.map((n) => n.id));
    const edges = [...state.edges.values()].filter(
      (e) => nodeSet.has(e.source_id) && nodeSet.has(e.target_id),
    );
    const overflows = [...state.overflows.values()].filter((o) => nodeSet.has(o.owner_id));
    return { nodes, edges, overflows };
  }

  function computeLayout() {
    computedPositions.clear();
    if (!state) return { items: [], edges: [], boxes: new Map() };
    const { nodes, edges, overflows } = visibleItems();
    const ovNodes = overflows.map((ov) => ({
      id: ov.id,
      kind: "overflow",
      key: ov.bucket,
      label: ov.label,
      layer: ov.layer,
      owner_id: ov.owner_id,
      overflow: ov,
    }));
    const allItems = [...nodes, ...ovNodes];
    const boxes = new Map(allItems.map((item) => [item.id, measureNodeBox(item)]));

    // Virtual edges connecting each overflow cluster to its owner for layout ordering & drawing.
    const layoutEdges = [
      ...edges,
      ...ovNodes.map((ov) => ({
        id: "e:ov:" + ov.id,
        source_id: ov.owner_id,
        target_id: ov.id,
        kind: "overflow_link",
        family: "overflow",
        directed: false,
        label: "",
        virtual: true,
      })),
    ];

    if (layoutMode === "radial") {
      layoutRadial(allItems, layoutEdges, boxes);
    } else {
      layoutLayered(allItems, layoutEdges, boxes);
    }

    // Re-apply user-pinned coordinates.
    for (const [id, pin] of pinnedPositions) {
      const pos = computedPositions.get(id);
      if (pos) {
        pos.x = pin.x;
        pos.y = pin.y;
      }
    }
    return { items: allItems, edges: layoutEdges, boxes };
  }

  function layoutLayered(items, edges, boxes) {
    const byLayer = new Map();
    for (const item of items) {
      const col = typeof item.layer === "number" ? item.layer : 2;
      if (!byLayer.has(col)) byLayer.set(col, []);
      byLayer.get(col).push(item);
    }
    const cols = [...byLayer.keys()].sort((a, b) => a - b);
    const colOrder = new Map(cols.map((c, idx) => [c, idx]));

    // Initial deterministic sort within each column.
    for (const col of cols) {
      byLayer.get(col).sort((a, b) => {
        if (Boolean(a.is_root) !== Boolean(b.is_root)) return a.is_root ? -1 : 1;
        if ((a.kind === "overflow") !== (b.kind === "overflow")) return a.kind === "overflow" ? 1 : -1;
        if (a.kind !== b.kind) return a.kind.localeCompare(b.kind);
        return a.id.localeCompare(b.id);
      });
    }

    // Build undirected neighbor lookup for barycenter crossing minimization.
    const neighbors = new Map(items.map((i) => [i.id, []]));
    for (const e of edges) {
      neighbors.get(e.source_id)?.push(e.target_id);
      neighbors.get(e.target_id)?.push(e.source_id);
    }

    const rowIndex = new Map();
    const refreshRowIndex = () => {
      for (const col of cols) {
        byLayer.get(col).forEach((item, idx) => rowIndex.set(item.id, idx));
      }
    };
    refreshRowIndex();

    // 3 deterministic forward+backward barycenter sweeps.
    for (let pass = 0; pass < 3; pass++) {
      const sweep = pass % 2 === 0 ? cols : [...cols].reverse();
      for (const col of sweep) {
        const list = byLayer.get(col);
        const myColIdx = colOrder.get(col);
        const scored = list.map((item, idx) => {
          const adj = (neighbors.get(item.id) || []).filter((nid) => {
            const other = items.find((it) => it.id === nid);
            return other && colOrder.get(other.layer ?? 2) !== myColIdx;
          });
          let score = idx;
          if (adj.length) {
            score = adj.reduce((acc, nid) => acc + (rowIndex.get(nid) ?? idx), 0) / adj.length;
          }
          if (item.kind === "overflow") score += 1000;
          return { item, score, idx };
        });
        scored.sort((a, b) => a.score - b.score || a.item.id.localeCompare(b.item.id));
        byLayer.set(col, scored.map((s) => s.item));
        refreshRowIndex();
      }
    }

    // Assign pixel coordinates with generous horizontal spacing between columns.
    const COL_GAP = 98;
    const ROW_GAP = 16;
    let xCursor = 0;
    for (const col of cols) {
      const list = byLayer.get(col);
      const colW = list.reduce((max, item) => Math.max(max, boxes.get(item.id).w), 130);
      const totalH = list.reduce((sum, item) => sum + boxes.get(item.id).h, 0) + Math.max(0, list.length - 1) * ROW_GAP;
      let yCursor = -totalH / 2;
      for (const item of list) {
        const b = boxes.get(item.id);
        computedPositions.set(item.id, {
          x: xCursor + colW / 2,
          y: yCursor + b.h / 2,
          w: b.w,
          h: b.h,
          layer: col,
        });
        yCursor += b.h + ROW_GAP;
      }
      xCursor += colW + COL_GAP;
    }
  }

  function layoutRadial(items, edges, boxes) {
    const rootId = state.root.id;
    const adj = new Map(items.map((i) => [i.id, []]));
    for (const e of edges) {
      adj.get(e.source_id)?.push(e.target_id);
      adj.get(e.target_id)?.push(e.source_id);
    }
    const dist = new Map([[rootId, 0]]);
    const queue = [rootId];
    while (queue.length) {
      const curr = queue.shift();
      const d = dist.get(curr);
      for (const nxt of adj.get(curr) || []) {
        if (!dist.has(nxt)) {
          dist.set(nxt, d + 1);
          queue.push(nxt);
        }
      }
    }
    const rings = new Map();
    for (const item of items) {
      const r = dist.has(item.id) ? dist.get(item.id) : 2;
      if (!rings.has(r)) rings.set(r, []);
      rings.get(r).push(item);
    }
    const kindOrder = { word: 0, category: 1, frame: 2, rule: 3, overflow: 4 };
    for (const [ring, list] of [...rings.entries()].sort((a, b) => a[0] - b[0])) {
      if (ring === 0) {
        for (const item of list) {
          const b = boxes.get(item.id);
          computedPositions.set(item.id, { x: 0, y: 0, w: b.w, h: b.h, layer: 0 });
        }
        continue;
      }
      list.sort((a, b) => (kindOrder[a.kind] ?? 9) - (kindOrder[b.kind] ?? 9) || a.id.localeCompare(b.id));
      const minRadius = Math.max(ring * 245, (list.length * 145) / (2 * Math.PI));
      const step = (2 * Math.PI) / list.length;
      const offset = -Math.PI / 2;
      list.forEach((item, idx) => {
        const angle = offset + idx * step;
        const b = boxes.get(item.id);
        computedPositions.set(item.id, {
          x: Math.cos(angle) * minRadius,
          y: Math.sin(angle) * minRadius,
          w: b.w,
          h: b.h,
          layer: ring,
        });
      });
    }
  }

  function rectBorderDistance(box, ux, uy) {
    const tx = Math.abs(ux) > 1e-6 ? (box.w / 2) / Math.abs(ux) : Infinity;
    const ty = Math.abs(uy) > 1e-6 ? (box.h / 2) / Math.abs(uy) : Infinity;
    return Math.min(tx, ty);
  }

  function edgeGeometry(edge) {
    const a = computedPositions.get(edge.source_id);
    const b = computedPositions.get(edge.target_id);
    if (!a || !b) return null;

    const hasArrow = Boolean(edgeMarkerId(edge));
    const arrowOffset = hasArrow ? ARROW_TIP_OFFSET : 0;

    if (layoutMode === "radial") {
      const dx = b.x - a.x;
      const dy = b.y - a.y;
      const dist = Math.hypot(dx, dy) || 1;
      const ux = dx / dist;
      const uy = dy / dist;
      const startOffset = rectBorderDistance(a, ux, uy);
      const endOffset = rectBorderDistance(b, ux, uy) + arrowOffset;
      const sx = a.x + ux * startOffset;
      const sy = a.y + uy * startOffset;
      const usableEnd = Math.min(endOffset, Math.max(0, dist - startOffset - 2));
      const ex = b.x - ux * usableEnd;
      const ey = b.y - uy * usableEnd;
      const mx = (sx + ex) / 2;
      const my = (sy + ey) / 2;
      return { d: `M ${sx} ${sy} L ${ex} ${ey}`, lx: mx, ly: my };
    }

    const sameColumn = Math.abs(a.x - b.x) < 28;
    if (sameColumn) {
      const dir = a.layer >= 2 ? 1 : -1;
      const sx = a.x + dir * (a.w / 2);
      const sy = a.y;
      const tx = b.x + dir * (b.w / 2);
      const ty = b.y;
      const ex = tx + dir * arrowOffset;
      const neck = hasArrow ? 8 : 0;
      const neckX = ex + dir * neck;
      const outerX = dir > 0 ? Math.max(sx, neckX) : Math.min(sx, neckX);
      const bow = dir * Math.min(115, Math.max(48, Math.abs(ty - sy) * 0.35));
      const cx = outerX + bow;
      const ly = (sy + ty) / 2;
      const lx = (sx + neckX) / 8 + 0.75 * cx;
      const d = neck > 0
        ? `M ${sx} ${sy} C ${cx} ${sy}, ${cx} ${ty}, ${neckX} ${ty} L ${ex} ${ty}`
        : `M ${sx} ${sy} C ${cx} ${sy}, ${cx} ${ty}, ${ex} ${ty}`;
      return { d, lx, ly };
    }

    const leftToRight = a.x < b.x;
    const sign = leftToRight ? 1 : -1;
    const sx = a.x + sign * (a.w / 2);
    const sy = a.y;
    const tx = b.x - sign * (b.w / 2);
    const ty = b.y;
    const ex = tx - sign * arrowOffset;
    const rawSpan = (ex - sx) * sign;
    const neck = hasArrow ? (rawSpan >= 20 ? Math.min(10, rawSpan * 0.18) : 8) : 0;
    const neckX = ex - sign * neck;
    const curve = (rawSpan >= 20 ? Math.max(28, Math.abs(neckX - sx) * 0.46) : 42) * sign;
    const lx = (sx + neckX) / 2;
    const ly = (sy + ty) / 2;
    const d = neck > 0
      ? `M ${sx} ${sy} C ${sx + curve} ${sy}, ${neckX - curve} ${ty}, ${neckX} ${ty} L ${ex} ${ty}`
      : `M ${sx} ${sy} C ${sx + curve} ${sy}, ${neckX - curve} ${ty}, ${ex} ${ty}`;
    return { d, lx, ly };
  }

  // ---------- rendering & highlight paths ----------

  function renderCanvas(autoFit = false) {
    if (!dom || !state) return;
    const { items, edges, boxes } = computeLayout();
    dom.edgesLayer.replaceChildren();
    dom.labelsLayer.replaceChildren();
    dom.nodesLayer.replaceChildren();

    // Draw edges + optional labels
    for (const edge of edges) {
      const geom = edgeGeometry(edge);
      if (!geom) continue;
      const g = svgEl("g", {
        class: "eg-edge-group kind-" + edge.kind + " fam-" + edge.family +
          (edge.evidence ? " ev-" + edge.evidence : "") +
          (edge.virtual ? " eg-virtual" : ""),
        "data-edge-id": edge.id,
      });
      if (!edge.virtual) {
        g.append(svgEl("path", { class: "eg-edge-hit", d: geom.d }));
      }
      const pathAttrs = { class: "eg-edge-path", d: geom.d };
      const marker = edgeMarkerId(edge);
      if (marker) pathAttrs["marker-end"] = marker;
      if (edge.virtual) {
        pathAttrs.stroke = "#4c525e";
        pathAttrs["stroke-dasharray"] = "3 4";
      }
      g.append(svgEl("path", pathAttrs));
      if (!edge.virtual) {
        g.onclick = (ev) => {
          ev.stopPropagation();
          selectItem("edge", edge.id);
        };
        g.onpointerenter = (ev) => {
          hovered = { type: "edge", id: edge.id };
          applyHighlightClasses();
          showTooltip(ev, edgeTooltipText(edge));
        };
        g.onpointermove = (ev) => moveTooltip(ev);
        g.onpointerleave = () => {
          hovered = null;
          hideTooltip();
          applyHighlightClasses();
        };
      }
      dom.edgesLayer.append(g);

      if (edge.label && !edge.virtual) {
        const text = truncate(edge.evidence === "confirmed" ? "✓ " + edge.label : edge.label, 18);
        const lw = Math.max(30, text.length * 6.4 + 10);
        const lh = 16;
        const lg = svgEl("g", {
          class: "eg-edge-label",
          "data-edge-id": edge.id,
        });
        lg.append(
          svgEl("rect", {
            class: "eg-edge-label-bg",
            x: geom.lx - lw / 2,
            y: geom.ly - lh / 2,
            width: lw,
            height: lh,
            rx: 4,
          }),
          svgEl("text", { class: "eg-edge-label-text", x: geom.lx, y: geom.ly }, text),
        );
        dom.labelsLayer.append(lg);
      }
    }

    // Draw nodes
    for (const item of items) {
      const pos = computedPositions.get(item.id);
      const box = boxes.get(item.id);
      if (!pos || !box) continue;
      const cls = [
        "eg-node",
        "kind-" + item.kind,
        item.is_root ? "eg-root" : "",
        item.kind === "rule" && item.meta?.rule_kind === "ask" ? "rule-ask" : "",
        item.kind === "rule" && item.meta?.generation && item.meta.generation !== "normal" ? "rule-muted" : "",
      ].filter(Boolean).join(" ");

      const ariaLabel = item.kind === "overflow"
        ? `Expand ${item.label}`
        : `${item.kind} ${item.label}${box.sub ? " (" + box.sub + ")" : ""}`;

      const g = svgEl("g", {
        class: cls,
        transform: `translate(${pos.x}, ${pos.y})`,
        tabindex: "0",
        role: "button",
        "aria-label": ariaLabel,
        "data-node-id": item.id,
        "data-node-kind": item.kind,
      });

      const x0 = -pos.w / 2;
      const y0 = -pos.h / 2;
      if (item.is_root) {
        g.append(svgEl("rect", {
          class: "eg-root-ring",
          x: x0 - 4,
          y: y0 - 4,
          width: pos.w + 8,
          height: pos.h + 8,
          rx: item.kind === "word" ? 22 : 9,
        }));
      }

      if (item.kind === "frame") {
        const hw = pos.w / 2;
        const hh = pos.h / 2;
        const cut = 12;
        const pts = [
          `${-hw + cut},${-hh}`,
          `${hw - cut},${-hh}`,
          `${hw},0`,
          `${hw - cut},${hh}`,
          `${-hw + cut},${hh}`,
          `${-hw},0`,
        ].join(" ");
        g.append(svgEl("polygon", { class: "eg-node-shape", points: pts }));
      } else {
        const rx = item.kind === "word" ? pos.h / 2 : (item.kind === "overflow" ? 15 : 6);
        g.append(svgEl("rect", {
          class: "eg-node-shape",
          x: x0,
          y: y0,
          width: pos.w,
          height: pos.h,
          rx,
        }));
      }

      if (item.kind === "rule") {
        g.append(svgEl("rect", {
          class: "eg-node-accent",
          x: x0 + 1,
          y: y0 + 1,
          width: 4,
          height: pos.h - 2,
          rx: 2,
          fill: item.meta?.rule_kind === "ask" ? "#a78bd6" : "#66c28f",
        }));
      }

      const labelY = box.sub ? -5 : 4;
      g.append(svgEl("text", {
        class: "eg-node-label",
        x: 0,
        y: labelY,
        "text-anchor": "middle",
      }, box.display));

      if (box.sub) {
        g.append(svgEl("text", {
          class: "eg-node-sub",
          x: 0,
          y: 12,
          "text-anchor": "middle",
        }, box.sub));
      }

      if (pinnedPositions.has(item.id)) {
        g.append(svgEl("circle", {
          class: "eg-node-pin",
          cx: pos.w / 2 - 7,
          cy: -pos.h / 2 + 7,
          r: 3,
        }));
      }

      wireNodeEvents(g, item);
      dom.nodesLayer.append(g);
    }

    applyHighlightClasses();
    if (autoFit) fitToView();
    else applyViewportTransform();
  }

  function wireNodeEvents(g, item) {
    let dragState = null;

    g.addEventListener("pointerdown", (ev) => {
      if (ev.button !== 0) return;
      ev.stopPropagation();
      const pos = computedPositions.get(item.id);
      if (!pos) return;
      dragState = {
        pointerId: ev.pointerId,
        startX: ev.clientX,
        startY: ev.clientY,
        origX: pos.x,
        origY: pos.y,
        moved: false,
      };
      g.setPointerCapture(ev.pointerId);
    });

    g.addEventListener("pointermove", (ev) => {
      if (!dragState || ev.pointerId !== dragState.pointerId) return;
      const dx = (ev.clientX - dragState.startX) / view.scale;
      const dy = (ev.clientY - dragState.startY) / view.scale;
      if (!dragState.moved && Math.hypot(dx, dy) < 4) return;
      dragState.moved = true;
      const nx = dragState.origX + dx;
      const ny = dragState.origY + dy;
      const pos = computedPositions.get(item.id);
      if (pos) {
        pos.x = nx;
        pos.y = ny;
      }
      pinnedPositions.set(item.id, { x: nx, y: ny });
      g.setAttribute("transform", `translate(${nx}, ${ny})`);
      updateIncidentEdgesLive(item.id);
    });

    g.addEventListener("pointerup", (ev) => {
      if (!dragState || ev.pointerId !== dragState.pointerId) return;
      const wasDrag = dragState.moved;
      dragState = null;
      try { g.releasePointerCapture(ev.pointerId); } catch {}
      if (wasDrag) {
        renderCanvas(false);
        return;
      }
      if (ev.shiftKey && item.kind !== "overflow" && item.kind !== "frame") {
        focusNodeAsRoot(item);
        return;
      }
      selectItem(item.kind === "overflow" ? "overflow" : "node", item.id);
    });

    g.addEventListener("dblclick", (ev) => {
      ev.stopPropagation();
      if (item.kind === "overflow") {
        expandOverflow(item.id);
      } else if (item.expandable) {
        expandNodeById(item.id);
      }
    });

    g.addEventListener("pointerenter", (ev) => {
      hovered = { type: item.kind === "overflow" ? "overflow" : "node", id: item.id };
      applyHighlightClasses();
      showTooltip(ev, nodeTooltipText(item));
    });
    g.addEventListener("pointermove", (ev) => {
      if (!dragState?.moved) moveTooltip(ev);
    });
    g.addEventListener("pointerleave", () => {
      hovered = null;
      hideTooltip();
      applyHighlightClasses();
    });

    g.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        if (item.kind === "overflow") expandOverflow(item.id);
        else selectItem("node", item.id);
      } else if (ev.key === "e" && item.expandable) {
        ev.preventDefault();
        expandNodeById(item.id);
      } else if (ev.key === "f" && item.kind !== "overflow" && item.kind !== "frame") {
        ev.preventDefault();
        focusNodeAsRoot(item);
      } else if (["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"].includes(ev.key)) {
        ev.preventDefault();
        moveNodeFocus(item.id, ev.key);
      }
    });
  }

  function updateIncidentEdgesLive(nodeId) {
    if (!dom || !state) return;
    const { edges } = visibleItems();
    for (const edge of edges) {
      if (edge.source_id !== nodeId && edge.target_id !== nodeId) continue;
      const geom = edgeGeometry(edge);
      if (!geom) continue;
      const g = dom.edgesLayer.querySelector(`[data-edge-id="${CSS.escape(edge.id)}"]`);
      if (g) {
        for (const p of g.querySelectorAll("path")) p.setAttribute("d", geom.d);
      }
      const lg = dom.labelsLayer.querySelector(`[data-edge-id="${CSS.escape(edge.id)}"]`);
      if (lg) {
        const rect = lg.querySelector("rect");
        const txt = lg.querySelector("text");
        if (rect && txt) {
          const w = Number(rect.getAttribute("width"));
          const h = Number(rect.getAttribute("height"));
          rect.setAttribute("x", String(geom.lx - w / 2));
          rect.setAttribute("y", String(geom.ly - h / 2));
          txt.setAttribute("x", String(geom.lx));
          txt.setAttribute("y", String(geom.ly));
        }
      }
    }
  }

  function moveNodeFocus(currentId, key) {
    const pos = computedPositions.get(currentId);
    if (!pos || !dom) return;
    const entries = [...computedPositions.entries()].filter(([id]) => id !== currentId);
    let best = null;
    let bestScore = Infinity;
    for (const [id, p] of entries) {
      const dx = p.x - pos.x;
      const dy = p.y - pos.y;
      if (key === "ArrowRight" && dx <= 20) continue;
      if (key === "ArrowLeft" && dx >= -20) continue;
      if (key === "ArrowDown" && (dy <= 8 || Math.abs(dx) > 120)) continue;
      if (key === "ArrowUp" && (dy >= -8 || Math.abs(dx) > 120)) continue;
      const score = (key === "ArrowLeft" || key === "ArrowRight")
        ? Math.abs(dx) + Math.abs(dy) * 1.8
        : Math.abs(dy) + Math.abs(dx) * 2.5;
      if (score < bestScore) {
        bestScore = score;
        best = id;
      }
    }
    if (best) {
      const target = dom.nodesLayer.querySelector(`[data-node-id="${CSS.escape(best)}"]`);
      target?.focus();
    }
  }

  function computeProvenanceHighlight(focus) {
    const hlNodes = new Set();
    const hlEdges = new Set();
    if (!state) return { hlNodes, hlEdges };
    const { edges } = visibleItems();
    const rootId = state.root.id;

    // Collect directed paths between start and goal (BFS forward from start, reverse from goal).
    function traceDirectedPaths(startId, goalId) {
      const fwd = new Map();
      const rev = new Map();
      for (const e of edges) {
        if (!fwd.has(e.source_id)) fwd.set(e.source_id, []);
        fwd.get(e.source_id).push(e);
        if (!rev.has(e.target_id)) rev.set(e.target_id, []);
        rev.get(e.target_id).push(e);
        if (!e.directed) {
          if (!fwd.has(e.target_id)) fwd.set(e.target_id, []);
          fwd.get(e.target_id).push({ ...e, source_id: e.target_id, target_id: e.source_id });
          if (!rev.has(e.source_id)) rev.set(e.source_id, []);
          rev.get(e.source_id).push({ ...e, source_id: e.target_id, target_id: e.source_id });
        }
      }
      const reachFromStart = new Set([startId]);
      const q1 = [startId];
      while (q1.length) {
        const u = q1.shift();
        for (const e of fwd.get(u) || []) {
          if (!reachFromStart.has(e.target_id)) {
            reachFromStart.add(e.target_id);
            q1.push(e.target_id);
          }
        }
      }
      if (!reachFromStart.has(goalId)) return;
      const reachToGoal = new Set([goalId]);
      const q2 = [goalId];
      while (q2.length) {
        const v = q2.shift();
        for (const e of rev.get(v) || []) {
          if (reachFromStart.has(e.source_id) && !reachToGoal.has(e.source_id)) {
            reachToGoal.add(e.source_id);
            q2.push(e.source_id);
          }
        }
      }
      for (const n of reachToGoal) hlNodes.add(n);
      for (const e of edges) {
        if (reachToGoal.has(e.source_id) && reachToGoal.has(e.target_id)) {
          hlEdges.add(e.id);
        }
      }
    }

    if (focus.type === "edge") {
      const edge = state.edges.get(focus.id);
      if (edge) {
        hlEdges.add(edge.id);
        hlNodes.add(edge.source_id);
        hlNodes.add(edge.target_id);
        traceDirectedPaths(rootId, edge.source_id);
        traceDirectedPaths(edge.target_id, rootId);
      }
    } else if (focus.type === "overflow") {
      const ov = state.overflows.get(focus.id);
      if (ov) {
        hlNodes.add(ov.id);
        hlNodes.add(ov.owner_id);
        hlEdges.add("e:ov:" + ov.id);
      }
    } else if (focus.type === "node") {
      hlNodes.add(focus.id);
      for (const e of edges) {
        if (e.source_id === focus.id || e.target_id === focus.id) {
          hlEdges.add(e.id);
          hlNodes.add(e.source_id);
          hlNodes.add(e.target_id);
        }
      }
      if (focus.id !== rootId) {
        traceDirectedPaths(rootId, focus.id);
        traceDirectedPaths(focus.id, rootId);
      }
    }
    return { hlNodes, hlEdges };
  }

  function applyHighlightClasses() {
    if (!dom || !state) return;
    let activeFocus = hovered || selected;
    let hlNodes = null;
    let hlEdges = null;

    if (highlightText) {
      hlNodes = new Set();
      hlEdges = new Set();
      for (const node of state.nodes.values()) {
        const hay = `${node.label} ${node.key} ${node.kind} ${node.meta?.pack || ""} ${node.meta?.root_sense || ""}`.toLowerCase();
        if (hay.includes(highlightText)) hlNodes.add(node.id);
      }
      for (const edge of state.edges.values()) {
        const hay = `${edge.label} ${edge.kind} ${edge.family}`.toLowerCase();
        if (hay.includes(highlightText) || hlNodes.has(edge.source_id) || hlNodes.has(edge.target_id)) {
          hlEdges.add(edge.id);
          if (hay.includes(highlightText)) {
            hlNodes.add(edge.source_id);
            hlNodes.add(edge.target_id);
          }
        }
      }
    } else if (activeFocus) {
      ({ hlNodes, hlEdges } = computeProvenanceHighlight(activeFocus));
    }

    for (const g of dom.nodesLayer.children) {
      const id = g.getAttribute("data-node-id");
      const isSel = selected && selected.id === id;
      const isHl = hlNodes ? hlNodes.has(id) : false;
      g.classList.toggle("eg-selected", Boolean(isSel));
      g.classList.toggle("eg-hl", Boolean(isHl));
      g.classList.toggle("eg-dim", Boolean(hlNodes && !isHl));
    }
    for (const g of dom.edgesLayer.children) {
      const id = g.getAttribute("data-edge-id");
      const isSel = selected?.type === "edge" && selected.id === id;
      const isHl = hlEdges ? hlEdges.has(id) : false;
      g.classList.toggle("eg-selected", Boolean(isSel));
      g.classList.toggle("eg-hl", Boolean(isHl));
      g.classList.toggle("eg-dim", Boolean(hlEdges && !isHl));
    }
    for (const lg of dom.labelsLayer.children) {
      const id = lg.getAttribute("data-edge-id");
      const isSel = selected?.type === "edge" && selected.id === id;
      const isHl = hlEdges ? hlEdges.has(id) : false;
      lg.classList.toggle("eg-selected", Boolean(isSel));
      lg.classList.toggle("eg-hl", Boolean(isHl));
      lg.classList.toggle("eg-dim", Boolean(hlEdges && !isHl));
    }
  }

  function nodeTooltipText(item) {
    if (item.kind === "overflow") return `${item.label} · click to inspect or double-click to load`;
    if (item.kind === "word") {
      const senses = Object.entries(item.meta?.senses || {})
        .map(([s, lem]) => (lem === item.key ? s : `${s} (${lem})`))
        .join(", ");
      return `Word: ${item.key}${senses ? " · " + senses : ""} · double-click to expand`;
    }
    if (item.kind === "category") {
      const m = item.meta || {};
      return `Category: ${item.key} (${m.root_sense || "?"}) · ${m.all_members ?? 0} members, ${m.rule_count ?? 0} rules`;
    }
    if (item.kind === "rule") {
      return `${item.meta?.rule_kind || "pattern"}: ${item.key} · ${item.meta?.category_count ?? 0} categories`;
    }
    if (item.kind === "frame") {
      const parts = (item.meta?.participants || []).map((p) => `${p.role}: ${p.category}`).join(", ");
      return `${item.label} (${parts})`;
    }
    return item.label;
  }

  function edgeTooltipText(edge) {
    const src = state?.nodes.get(edge.source_id)?.label || edge.source_id;
    const dst = state?.nodes.get(edge.target_id)?.label || edge.target_id;
    const arrow = edge.directed ? " → " : " ↔ ";
    return `${src}${arrow}${dst} · ${edge.kind.replaceAll("_", " ")}${edge.label ? " (" + edge.label + ")" : ""}`;
  }

  function showTooltip(ev, text) {
    if (!dom) return;
    dom.tooltip.textContent = text;
    dom.tooltip.classList.remove("hidden");
    moveTooltip(ev);
  }

  function moveTooltip(ev) {
    if (!dom || dom.tooltip.classList.contains("hidden")) return;
    const rect = dom.canvasWrap.getBoundingClientRect();
    const x = Math.min(rect.width - 180, Math.max(8, ev.clientX - rect.left + 12));
    const y = Math.min(rect.height - 44, Math.max(8, ev.clientY - rect.top + 12));
    dom.tooltip.style.left = x + "px";
    dom.tooltip.style.top = y + "px";
  }

  function hideTooltip() {
    dom?.tooltip.classList.add("hidden");
  }

  // ---------- pan, zoom, and canvas keyboard shortcuts ----------

  function applyViewportTransform() {
    if (!dom) return;
    dom.viewport.setAttribute("transform", `translate(${view.tx}, ${view.ty}) scale(${view.scale})`);
  }

  function fitToView() {
    if (!dom || !computedPositions.size) return;
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    for (const p of computedPositions.values()) {
      minX = Math.min(minX, p.x - p.w / 2);
      maxX = Math.max(maxX, p.x + p.w / 2);
      minY = Math.min(minY, p.y - p.h / 2);
      maxY = Math.max(maxY, p.y + p.h / 2);
    }
    const rect = dom.canvasWrap.getBoundingClientRect();
    const cw = Math.max(320, rect.width || 680);
    const ch = Math.max(300, rect.height || 480);
    const pad = 36;
    const gw = Math.max(1, maxX - minX);
    const gh = Math.max(1, maxY - minY);
    const scale = Math.min(1.25, Math.max(0.28, Math.min((cw - pad * 2) / gw, (ch - pad * 2) / gh)));
    view.scale = scale;
    view.tx = (cw - gw * scale) / 2 - minX * scale;
    view.ty = (ch - gh * scale) / 2 - minY * scale;
    applyViewportTransform();
  }

  function zoomBy(factor, clientX = null, clientY = null) {
    if (!dom) return;
    const rect = dom.canvasWrap.getBoundingClientRect();
    const cx = clientX !== null ? clientX - rect.left : rect.width / 2;
    const cy = clientY !== null ? clientY - rect.top : rect.height / 2;
    const next = Math.min(2.6, Math.max(0.24, view.scale * factor));
    const ratio = next / view.scale;
    view.tx = cx - (cx - view.tx) * ratio;
    view.ty = cy - (cy - view.ty) * ratio;
    view.scale = next;
    applyViewportTransform();
  }

  function wireCanvasInteractions() {
    let pan = null;

    dom.svg.addEventListener("pointerdown", (ev) => {
      if (ev.button !== 0 || ev.target.closest(".eg-node")) return;
      pan = {
        pointerId: ev.pointerId,
        startX: ev.clientX,
        startY: ev.clientY,
        origTx: view.tx,
        origTy: view.ty,
        moved: false,
      };
      dom.svg.classList.add("panning");
      dom.svg.setPointerCapture(ev.pointerId);
    });

    dom.svg.addEventListener("pointermove", (ev) => {
      if (!pan || ev.pointerId !== pan.pointerId) return;
      const dx = ev.clientX - pan.startX;
      const dy = ev.clientY - pan.startY;
      if (Math.hypot(dx, dy) > 3) pan.moved = true;
      view.tx = pan.origTx + dx;
      view.ty = pan.origTy + dy;
      applyViewportTransform();
    });

    const endPan = (ev) => {
      if (!pan || ev.pointerId !== pan.pointerId) return;
      const wasPan = pan.moved;
      pan = null;
      dom.svg.classList.remove("panning");
      try { dom.svg.releasePointerCapture(ev.pointerId); } catch {}
      if (!wasPan && !ev.target.closest(".eg-edge-group")) {
        selected = null;
        applyHighlightClasses();
        renderInspector();
      }
    };
    dom.svg.addEventListener("pointerup", endPan);
    dom.svg.addEventListener("pointercancel", endPan);

    dom.svg.addEventListener("wheel", (ev) => {
      ev.preventDefault();
      zoomBy(ev.deltaY < 0 ? 1.12 : 0.89, ev.clientX, ev.clientY);
    }, { passive: false });

    dom.svg.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape") {
        selected = null;
        highlightText = "";
        dom.filterInput.value = "";
        applyHighlightClasses();
        renderInspector();
      } else if (ev.key === "+" || ev.key === "=") {
        ev.preventDefault();
        zoomBy(1.18);
      } else if (ev.key === "-") {
        ev.preventDefault();
        zoomBy(0.84);
      } else if (ev.key === "0") {
        ev.preventDefault();
        fitToView();
      }
    });
  }

  // ---------- inspector drawer ----------

  function selectItem(type, id) {
    selected = { type, id };
    applyHighlightClasses();
    renderInspector();
  }

  function focusNodeAsRoot(node) {
    helpers.syncSearch(node.kind, node.key);
    fetchRoot({
      rootKind: node.kind,
      rootId: node.key,
      includeForms: currentParams?.includeForms || false,
      ruleKind: currentParams?.ruleKind || "all",
      wordView: currentParams?.wordView || "focused",
      route: currentParams?.route || "all",
      referenceYear: currentParams?.referenceYear,
    }, { pushHistory: true });
  }

  function renderInspector() {
    if (!dom) return;
    const box = dom.inspector;
    box.replaceChildren();
    if (!state) {
      box.append(el("p", "dim", "Search for a category, word, or rule to inspect its graph."));
      return;
    }

    if (!selected) {
      renderRootOverview(box);
      return;
    }
    if (selected.type === "edge") {
      const edge = state.edges.get(selected.id);
      if (edge) renderEdgeInspector(box, edge);
      else renderRootOverview(box);
      return;
    }
    if (selected.type === "overflow") {
      const ov = state.overflows.get(selected.id);
      if (ov) renderOverflowInspector(box, ov);
      else renderRootOverview(box);
      return;
    }
    const node = state.nodes.get(selected.id);
    if (!node) {
      renderRootOverview(box);
      return;
    }
    renderNodeInspector(box, node);
  }

  function renderRootOverview(box) {
    const rootNode = state.nodes.get(state.root.id);
    const head = el("div", "eg-kv");
    head.append(el("span", "eg-badge " + state.root.kind, state.root.kind));
    if (rootNode?.source) helpers.addSource(head, rootNode.source, "YAML");
    box.append(head, el("h2", "", state.root.key));

    const s = state.summary || {};
    const stats = el("div", "eg-inspector-card");
    stats.append(el("div", "", `${state.nodes.size} visible nodes · ${state.edges.size} edges`));
    if (s.word_counts) {
      stats.append(el("div", "dim",
        `Focused: ${s.word_counts.focused} · Broad: ${s.word_counts.broad} · Conditions: ${s.word_counts.conditions}`));
    } else if (typeof s.total_rules === "number") {
      stats.append(el("div", "dim",
        `Members: ${s.direct_members} direct / ${s.all_members} total · ${s.total_rules} matching rules`));
    } else if (typeof s.category_count === "number") {
      stats.append(el("div", "dim",
        `${s.category_count} categories · ${s.literal_count} literals · ${s.related_rule_count} related rules`));
    }
    box.append(stats);

    const actions = el("div", "eg-inspector-actions");
    if (depth === 1) {
      actions.append(btn("Expand to 2 hops", () => {
        depth = 2;
        syncToolbarState();
        fetchRoot(currentParams, { pushHistory: false });
      }, "primary"));
    }
    actions.append(btn("Open in List view", () => {
      helpers.visit(state.root.kind, state.root.key, { display: "list" });
    }));
    box.append(actions);

    if (state.overflows.size) {
      box.append(el("h3", "", "Expandable groups"));
      const list = el("div", "eg-inspector-list");
      for (const ov of state.overflows.values()) {
        const row = el("div", "eg-kv");
        row.append(btn(ov.label, () => expandOverflow(ov.id)));
        list.append(row);
      }
      box.append(list);
    }

    const shortcuts = el("div", "eg-shortcuts");
    shortcuts.textContent = "Click node/edge to inspect & highlight paths · Double-click to expand · Drag to pin · Shift+click to re-root · +/-/0 zoom & fit · Esc clears.";
    box.append(shortcuts);
  }

  function renderNodeInspector(box, node) {
    const head = el("div", "eg-kv");
    const badgeCls = node.kind === "rule" ? (node.meta?.rule_kind || "pattern") : node.kind;
    head.append(el("span", "eg-badge " + badgeCls, node.kind === "rule" ? (node.meta?.rule_kind || "pattern") : node.kind));
    if (node.is_root) head.append(el("span", "eg-badge", "root"));
    if (node.source) helpers.addSource(head, node.source, "YAML");
    box.append(head, el("h2", "", node.key));

    const m = node.meta || {};
    const actions = el("div", "eg-inspector-actions");
    if (node.kind !== "frame") {
      if (!node.is_root) {
        actions.append(btn("Focus as root", () => focusNodeAsRoot(node), "primary"));
      }
      if (node.expandable) {
        actions.append(btn("Expand neighbors", () => expandNodeById(node.id)));
      }
      actions.append(btn("Open in List", () => {
        helpers.visit(node.kind, node.key, { display: "list" });
      }));
      if (!node.is_root) {
        actions.append(btn("Hide", () => {
          hiddenNodes.add(node.id);
          selected = null;
          updateStatusLine();
          renderCanvas(false);
          renderInspector();
        }));
      }
    }
    if (actions.children.length) box.append(actions);

    if (node.kind === "word") {
      const card = el("div", "eg-inspector-card");
      const senses = Object.entries(m.senses || {});
      if (senses.length) {
        card.append(el("div", "", "Senses: " + senses.map(([s, lem]) => (lem === node.key ? s : `${s} (lemma ${lem})`)).join(", ")));
      } else {
        card.append(el("div", "dim", m.is_literal ? "Authored literal token" : "No lexicon senses recorded."));
      }
      if (typeof m.total_categories === "number") {
        card.append(el("div", "dim", `Categories: ${m.direct_categories ?? 0} direct · ${m.total_categories} total`));
      }
      box.append(card);
    } else if (node.kind === "category") {
      const card = el("div", "eg-inspector-card");
      card.append(el("div", "", `Root sense: ${m.root_sense || "unknown"}`));
      card.append(el("div", "dim", `Members: ${m.direct_members ?? 0} direct · ${m.all_members ?? 0} total · ${m.child_count ?? 0} children · ${m.rule_count ?? 0} rules`));
      box.append(card);
      const asyncSlot = el("div", "eg-inspector-list");
      asyncSlot.append(el("span", "dim", "Loading category detail…"));
      box.append(asyncSlot);
      loadNodeDetail("category", node.key, asyncSlot);
    } else if (node.kind === "rule") {
      const card = el("div", "eg-inspector-card");
      if (m.generation) card.append(el("div", "dim", `Generation: ${m.generation}`));
      if (m.description) card.append(el("p", "", m.description));
      card.append(el("div", "dim", `References ${m.category_count ?? 0} categories`));
      box.append(card);
      const asyncSlot = el("div", "eg-inspector-list");
      asyncSlot.append(el("span", "dim", "Loading rule structure…"));
      box.append(asyncSlot);
      loadNodeDetail("rule", node.key, asyncSlot);
    } else if (node.kind === "frame") {
      const card = el("div", "eg-inspector-card");
      card.append(el("div", "", `Ternary relation: ${helpers.humanize(m.frame_kind || "frame")}`));
      if (m.role) card.append(el("div", "dim", `Role: ${m.role}`));
      for (const p of m.participants || []) {
        const row = el("div", "eg-kv");
        row.append(el("span", "dim", helpers.humanize(p.role) + ":"),
          btn(p.category, () => focusNodeAsRoot({ kind: "category", key: p.category }), "explore-node"));
        card.append(row);
      }
      box.append(card);
    }

    // Connected edges in current graph
    const incident = [...state.edges.values()].filter(
      (e) => (e.source_id === node.id || e.target_id === node.id) &&
        !hiddenNodes.has(e.source_id) && !hiddenNodes.has(e.target_id),
    );
    if (incident.length) {
      box.append(el("h3", "", `Visible connections (${incident.length})`));
      const list = el("div", "eg-inspector-list");
      for (const edge of incident.slice(0, 16)) {
        const otherId = edge.source_id === node.id ? edge.target_id : edge.source_id;
        const other = state.nodes.get(otherId);
        const dir = !edge.directed ? "↔" : (edge.source_id === node.id ? "→" : "←");
        const row = el("div", "eg-kv");
        row.append(
          el("span", "dim", dir),
          btn(other?.label || otherId, () => selectItem("edge", edge.id), "explore-node"),
          el("span", "dim", edge.label || edge.kind.replaceAll("_", " ")),
        );
        list.append(row);
      }
      box.append(list);
    }
  }

  function notationCard(expansions) {
    const groups = new Map();
    for (const item of expansions) {
      if (!groups.has(item.pattern)) groups.set(item.pattern, []);
      groups.get(item.pattern).push(item);
    }
    const card = el("div", "eg-inspector-card");
    card.append(el("div", "dim", `Notation · ${groups.size} patterns · ${expansions.length} expansions`));
    for (const [pattern, options] of groups) {
      const detail = el("details");
      const planned = options.filter(o => o.planned).length;
      const usage = planned ? `${planned}/${options.length} planned` : "reader only";
      detail.append(el("summary", "mono", `${pattern} · ${usage}`));
      // A single pattern can expand to dozens of unit and model alternatives.
      detail.addEventListener("toggle", () => {
        if (!detail.open || detail.childElementCount > 1) return;
        if (options[0].operation_terms?.length) {
          detail.append(el("div", "dim", `Operation terms · ${options[0].operation_terms.join(", ")}`));
        }
        for (const {components: parts, planned, omissions} of options) {
          const choice = options.length === 1 ? detail : el("details");
          if (choice !== detail) {
            choice.append(el("summary", "mono", `${planned ? "Planned" : "Reader only"} · ${parts.map(p => p.token).join(" ")}`));
            detail.append(choice);
          }
          for (const omission of omissions || []) {
            choice.append(el("div", "dim", `Omitted ${omission.role} article before ${parts[omission.before].token}`));
          }
          for (const part of parts) {
            const path = part.fragments.map(f => "$" + f).join(" → ");
            const row = el("div", "eg-kv");
            const label = part.term_source ? `${part.term_source} term` : part.kind;
            row.append(el("span", "eg-badge", label), el("code", "mono", part.token));
            if (part.grammar.length) row.append(el("span", "dim", part.grammar.join(", ")));
            for (const category of part.categories) {
              row.append(btn(category, () => focusNodeAsRoot({kind: "category", key: category}), "explore-node"));
            }
            if (path) row.append(el("span", "dim", path));
            choice.append(row);
            for (const form of part.forms) {
              choice.append(el("div", "dim", `${form.surface} → ${form.value}${form.case_sensitive ? " (exact case)" : ""}`));
            }
          }
        }
      });
      card.append(detail);
    }
    return card;
  }

  async function loadNodeDetail(kind, key, container) {
    const cacheKey = `${state.fingerprint}:${kind}:${key}`;
    let data = detailCache.get(cacheKey);
    if (!data) {
      try {
        const url = kind === "category"
          ? "/api/explore/category?" + new URLSearchParams({ name: key, offset: "0", limit: "1" })
          : "/api/explore/rule?" + new URLSearchParams({ id: key });
        data = await api("GET", url);
        if (data.detail) throw new Error(helpers.errorMessage(data.detail));
        detailCache.set(cacheKey, data);
      } catch (err) {
        if (container.isConnected) container.replaceChildren(el("span", "dim", err.message));
        return;
      }
    }
    if (!container.isConnected) return;
    container.replaceChildren();
    if (kind === "category") {
      if (data.ancestry?.length > 1) {
        const card = el("div", "eg-inspector-card");
        card.append(el("div", "dim", "Ancestry"));
        const chain = el("div", "eg-kv");
        for (const anc of [...data.ancestry].reverse()) {
          if (chain.children.length) chain.append(el("span", "dim", "›"));
          chain.append(anc === key
            ? el("b", "mono", anc)
            : btn(anc, () => focusNodeAsRoot({ kind: "category", key: anc }), "explore-node"));
        }
        card.append(chain);
        container.append(card);
      }
      if (data.inherited_roles?.length) {
        const card = el("div", "eg-inspector-card");
        card.append(el("div", "dim", "Inherited roles"));
        for (const r of data.inherited_roles) {
          const row = el("div", "eg-kv");
          row.append(el("span", "dim", r.role + " →"),
            btn(r.category, () => focusNodeAsRoot({ kind: "category", key: r.category }), "explore-node"),
            el("span", "dim", "from " + r.from));
          card.append(row);
        }
        container.append(card);
      }
      if (data.direct_members?.length) {
        const card = el("div", "eg-inspector-card");
        card.append(el("div", "dim", `Direct members (${data.direct_members.length})`));
        const row = el("div", "eg-kv");
        for (const w of data.direct_members.slice(0, 18)) {
          row.append(btn(w, () => focusNodeAsRoot({ kind: "word", key: w }), "explore-node"));
        }
        if (data.direct_members.length > 18) {
          row.append(el("span", "dim", `+${data.direct_members.length - 18} more`));
        }
        card.append(row);
        container.append(card);
      }
    } else if (kind === "rule") {
      if (data.notation?.length) container.append(notationCard(data.notation));
      if (data.positions?.length) {
        const card = el("div", "eg-inspector-card");
        card.append(el("div", "dim", `Match tokens (${data.positions.length})`));
        const ribbon = el("div", "eg-kv");
        for (const pos of data.positions.slice(0, 16)) {
          const cats = Object.values(pos.categories || {}).flat();
          const label = pos.literals?.length
            ? `“${pos.literals.slice(0, 2).join("|")}”`
            : `${pos.slot || "?"}:${cats[0] || pos.type || "*"}`;
          ribbon.append(el("span", "eg-badge", (pos.optional ? "?" : "") + label));
        }
        if (data.positions.length > 16) ribbon.append(el("span", "dim", `+${data.positions.length - 16} more`));
        card.append(ribbon);
        container.append(card);
      }
      if (data.conditions?.length) {
        const card = el("div", "eg-inspector-card");
        card.append(el("div", "dim", `Where conditions (${data.conditions.length})`));
        for (const cond of data.conditions.slice(0, 8)) {
          const row = el("div", "eg-kv");
          row.append(el("code", "mono", cond.name));
          helpers.addSource(row, cond.source, "YAML");
          card.append(row);
        }
        container.append(card);
      }
    }
  }

  function renderOverflowInspector(box, ov) {
    const owner = state.nodes.get(ov.owner_id);
    const head = el("div", "eg-kv");
    head.append(el("span", "eg-badge", "overflow"));
    box.append(head, el("h2", "", ov.label));

    const card = el("div", "eg-inspector-card");
    card.append(el("div", "", `${ov.remaining} additional ${ov.target_kind} item(s) available for ${owner?.key || ov.owner_id}.`));
    box.append(card);

    const actions = el("div", "eg-inspector-actions");
    actions.append(btn(`Load next batch into graph`, () => expandOverflow(ov.id), "primary"));
    if (owner) {
      actions.append(btn("Open full List view", () => {
        helpers.visit(owner.kind, owner.key, { display: "list" });
      }));
    }
    box.append(actions);
  }

  function renderEdgeInspector(box, edge) {
    const src = state.nodes.get(edge.source_id);
    const dst = state.nodes.get(edge.target_id);
    const head = el("div", "eg-kv");
    const badgeCls = edge.evidence === "confirmed"
      ? "confirmed"
      : (edge.kind === "rule_excluded" || edge.kind === "disjoint" ? "excluded" : "");
    head.append(el("span", "eg-badge " + badgeCls, helpers.humanize(edge.kind)));
    if (edge.evidence) head.append(el("span", "eg-badge " + (edge.evidence === "confirmed" ? "confirmed" : ""), edge.evidence));
    box.append(head);

    const endpoints = el("div", "eg-inspector-card");
    const row = el("div", "eg-kv");
    row.append(
      btn(src?.key || edge.source_id, () => selectItem("node", edge.source_id), "explore-node"),
      el("span", "dim", edge.directed ? "→" : "↔"),
      btn(dst?.key || edge.target_id, () => selectItem("node", edge.target_id), "explore-node"),
    );
    endpoints.append(row);
    if (edge.kind === "includes" && edge.meta?.union && edge.meta?.included) {
      endpoints.append(el("div", "dim", `${edge.meta.union} includes ${edge.meta.included}`));
    } else if (edge.kind === "parent") {
      endpoints.append(el("div", "dim", `${src?.key} has parent ${dst?.key}`));
    } else if (edge.kind === "selectional_role" && edge.meta?.role) {
      endpoints.append(el("div", "dim", `Selectional role “${edge.meta.role}” constrains target to ${dst?.key}`));
    } else if (edge.kind === "co_use" && edge.meta?.shared_rules) {
      endpoints.append(el("div", "dim", `Co-used together in ${edge.meta.shared_rules} rule(s)`));
    }
    if (edge.sources?.length) {
      const srcRow = el("div", "eg-kv");
      for (const ref of edge.sources) helpers.addSource(srcRow, ref, ref.label || "YAML");
      endpoints.append(srcRow);
    }
    box.append(endpoints);

    const positions = edge.positions || [];
    if (positions.length) {
      box.append(el("h3", "", `Positions (${positions.length})`));
      const list = el("div", "eg-inspector-list");
      const ruleId = dst?.kind === "rule" ? dst.key : (src?.kind === "rule" ? src.key : null);
      for (const pos of positions) {
        const card = el("div", "eg-inspector-card");
        const top = el("div", "eg-kv");
        if (pos.form) top.append(el("b", "mono", pos.form));
        if (pos.route) top.append(el("span", "eg-badge", helpers.routeLabels[pos.route] || pos.route));
        if (pos.label) top.append(el("span", "dim", pos.label));
        if (pos.source) helpers.addSource(top, pos.source, "Position YAML");
        card.append(top);
        if (pos.unbound_guard) {
          card.append(el("div", "dim", pos.unbound_guard.detail));
        }
        for (const c of pos.constraints || []) {
          card.append(el("div", "dim", c.detail));
        }
        // Embed existing Verify this use form for verifiable word positions!
        if (ruleId && pos.path && pos.spelling && pos.route && pos.evidence !== "condition" && pos.route !== "condition") {
          const verify = el("details", "explore-verify");
          verify.append(el("summary", "", "Verify this use"));
          verify.addEventListener("toggle", () => {
            if (verify.open && verify.children.length === 1) {
              const canGenerate = ["literal", "category", "type"].includes(pos.route);
              const hitWithExample = { ...pos, example: { status: canGenerate ? "can_try" : "unavailable" } };
              verify.append(helpers.verificationForm(
                { id: ruleId },
                hitWithExample,
                state.fingerprint,
                () => {
                  edge.evidence = "confirmed";
                  renderCanvas(false);
                  renderInspector();
                },
              ));
            }
          });
          card.append(verify);
        }
        list.append(card);
      }
      box.append(list);
    }
  }

  window.RulekitExploreGraph = {
    configure(nextHelpers) {
      helpers = nextHelpers;
    },
    mount(container) {
      buildWorkbench(container);
    },
    loadRoot(params) {
      if (!host) return;
      if (!dom || !host.contains(dom.wrap)) buildWorkbench(host);
      return fetchRoot({
        rootKind: params.mode,
        rootId: params.query,
        includeForms: params.includeForms,
        ruleKind: params.kind,
        wordView: params.wordView,
        route: params.route,
        referenceYear: params.referenceYear,
      }, { pushHistory: true });
    },
    reload() {
      detailCache.clear();
      if (!currentParams || !host) return;
      return fetchRoot(currentParams, { pushHistory: false, preserveExpansions: true });
    },
  };
})();
