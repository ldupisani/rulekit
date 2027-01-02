/* rulekit designer — vanilla JS, no build step.
   The stepper replays the engine's serialized Decision stream: the engine
   records every mutation, so the UI needs no engine pauses — just a cursor. */

const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
};

const state = {
  trace: null,          // last /api/trace response
  decisions: [],        // flattened [{sentence, ...decision}]
  cursor: -1,
  currentDoc: null,     // path of the doc in the editor
  savedDocContent: null,
  editorBackStack: [],
  editorForwardStack: [],
  projectName: "",
  projectFingerprint: "",
  projectDocs: [],
  projectRules: [],
  projectAsks: [],
  lastAnalyzeView: "reading",
  generateTab: "premise",
  sidebarOpen: false,
  interpretation: null, // explicitly confirmed query reading
  readingText: null,
  premiseReadings: {},
  traceRequest: 0,
  generationRules: [],
  generationAsks: [],
  generationExploration: { rules: [], fillers: [], summary: {} },
  generationRevision: 0,
  generationLoad: null,
  stopProbeProgress: null,
  generationReady: false,
  generationPremisesReady: false,
  generationAsksReady: false,
  generationExplorationReady: false,
  candidate: null,
  askCandidate: null,
  askGenerating: false,
  askReviewVerdict: null,
  askReviewRecorded: false,
  lastGenerationSeed: null,
  lastAskGenerationSeed: null,
  reviewVerdict: null,
  reviewRecorded: false,
  hypotheses: [],
  minimalPair: null,
  reviews: [],
  reviewEvidence: { summary: {}, targets: {}, groups: [] },
  reviewView: "attention",
  coverageKind: "premise",
  reviewOffset: 0,
  reviewLimit: 100,
  reviewTotal: 0,
  reviewRequest: 0,
  reviewTimer: null,
  reviewProgress: "",
  reviewMetrics: null,
  recordedCoverage: null,
  coverageBrowse: {},
  reviewLoading: false,
  reviewChecking: false,
  reviewError: "",
  reviewSort: { key: "timestamp", dir: "desc" },
  reviewRetests: {},
  resolvingReview: null,
  editingReview: null,   // id of the row being corrected
  editorSaveBusy: false,
};

const GENERATION_DEFECTS = [
  [
    "premise_too_broad",
    "Premise too broad",
    "This premise accepts a word or structure that should fall outside the rule.",
  ],
  [
    "premise_too_narrow",
    "Premise too narrow",
    "This premise rejects an ordinary valid use that the rule should accept.",
  ],
  [
    "wrong_category_membership",
    "Wrong category membership",
    "The selected filler should not belong to the declared category that admitted it.",
  ],
  [
    "wrong_lexical_sense",
    "Wrong lexical sense",
    "The word was interpreted with a sense that is not justified in this sentence.",
  ],
  [
    "wrong_morphology_agreement",
    "Wrong morphology or agreement",
    "Number, tense, possessive form, inflection, or agreement is incorrect.",
  ],
  [
    "inappropriate_optional_branch",
    "Inappropriate optional branch",
    "An optional part was included or omitted in a way the rule should not permit.",
  ],
  [
    "missing_cross_slot_constraint",
    "Missing cross-slot constraint",
    "Two or more slot bindings need a relationship such as distinctness or shared identity.",
  ],
  [
    "sentence_ungrammatical",
    "Sentence ungrammatical",
    "The generated surface is not generally accepted ordinary English.",
  ],
  [
    "semantically_implausible",
    "Grammatical but implausible",
    "The sentence is grammatical, but its combination of meanings is unreasonable or unusable.",
  ],
  [
    "intended_rule_did_not_fire",
    "Intended rule did not fire",
    "The sentence should satisfy the selected rule, but the ordinary matcher did not retain it.",
  ],
  [
    "another_rule_interfered",
    "Another rule interfered",
    "A co-firing or more-specific rule changed, shadowed, or conflicted with the intended result.",
  ],
  [
    "generator_realization_defect",
    "Generator realization defect",
    "The premises look sound, but the generator assembled their surface forms incorrectly.",
  ],
  [
    "unexpected_fact",
    "Fact should not be emitted",
    "The attached surviving fact is not justified by this sentence.",
  ],
  [
    "incorrect_fact_field",
    "Fact type or field is wrong",
    "The fact is warranted, but its type, field mapping, or recorded value is incorrect.",
  ],
  [
    "missing_fact_context",
    "Fact omits needed context",
    "The fact drops an identity, qualifier, role, time, or other discriminator needed later.",
  ],
  [
    "other",
    "Other",
    "Use the review note to describe a defect that does not fit another choice.",
  ],
];
const ASK_GENERATION_DEFECTS = [
  [
    "sentence_ungrammatical",
    "Question ungrammatical",
    "The generated question is not generally accepted ordinary English.",
  ],
  [
    "intended_ask_did_not_fire",
    "Wrong ask match",
    "The intended ask did not win the ordinary matcher round trip.",
  ],
  [
    "incorrect_query_binding",
    "Incorrect query binding",
    "The ask matched, but one or more resolved query fields have the wrong identity or value.",
  ],
  [
    "irrelevant_premise_evidence",
    "Premise evidence defective",
    "Generated evidence is irrelevant, unnatural, insufficient, or should not be part of this scenario.",
  ],
  [
    "incorrect_answer",
    "Incorrect answer",
    "The ordinary solver committed, but its answer shape or value is not warranted by the scenario.",
  ],
  [
    "incorrect_decline",
    "Incorrect decline",
    "The solver declined or requested clarification even though the scenario supplies a unique answer.",
  ],
  [
    "scenario_not_minimal",
    "Scenario not minimal",
    "A generated premise can be removed without changing the intended answer.",
  ],
  [
    "other",
    "Other",
    "Use the review note to describe a defect that does not fit another choice.",
  ],
];
const HYPOTHESIS_STATUSES = ["open", "confirmed", "rejected", "inconclusive"];

async function api(method, path, body) {
  const res = await fetch(path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  return res.json();
}

function setStatus(text, cls) {
  const s = $("status");
  s.textContent = text;
  s.style.color = cls === "err" ? "var(--red)" : cls === "ok" ? "var(--green)" : "var(--dim)";
}

/* ---------- project / file tree ---------- */

function docRoleLabel(name) {
  const n = (name || "").toLowerCase();
  if (n.startsWith("rules/") || n.includes("/rules/")) return "Rules";
  if (n.startsWith("categories/") || n.includes("/categories/")) return "Categories";
  if (n.startsWith("lexicon/") || n.includes("/lexicon/")) return "Lexicon";
  if (n.startsWith("synth/") || n.includes("/synth/")) return "Synth";
  if (n.includes("conversion")) return "Units";
  if (n.includes("obligation")) return "Obligations";
  if (n.includes("number")) return "Numbers";
  if (n.includes("guard")) return "Guards";
  if (n.includes("reference")) return "Reference";
  if (n.includes("formula") || n.includes("geometry") || n.includes("element") || n.includes("calendar")) return "Domain";
  if (n.includes("quarantine")) return "Quarantine";
  return "Pack";
}

function renderFileTree(filterText = "") {
  const tree = $("file-tree");
  if (!tree) return;
  tree.replaceChildren();
  const q = filterText.trim().toLowerCase();
  const byPack = new Map();
  for (const doc of state.projectDocs) {
    if (!byPack.has(doc.pack)) byPack.set(doc.pack, []);
    byPack.get(doc.pack).push(doc);
  }
  for (const [pack, docs] of byPack.entries()) {
    const visibleDocs = q
      ? docs.filter((d) =>
          d.name.toLowerCase().includes(q) ||
          d.pack.toLowerCase().includes(q) ||
          docRoleLabel(d.name).toLowerCase().includes(q))
      : docs;
    if (q && !visibleDocs.length) continue;
    const group = el("details", "pack-group");
    group.open = Boolean(q) || byPack.size <= 3 || docs.some((d) => d.path === state.currentDoc);
    const sum = el("summary", "", `${pack} (${visibleDocs.length})`);
    group.append(sum);
    const list = el("div", "pack-group-files");
    for (const doc of visibleDocs) {
      const f = el("div", `file${doc.path === state.currentDoc ? " active" : ""}`);
      f.dataset.path = doc.path;
      f.title = `${doc.pack}/${doc.name}`;
      f.append(
        el("span", "file-name", doc.name),
        el("span", "file-role", docRoleLabel(doc.name)),
      );
      f.onclick = () => openDoc(doc.path, f);
      list.append(f);
    }
    group.append(list);
    tree.append(group);
  }
}

function updateUnsavedIndicator() {
  const dot = $("editor-unsaved-dot");
  if (dot) dot.classList.toggle("hidden", !editorHasUnsavedChanges());
}

function renderProjectDocuments(p) {
  state.projectName = p.name || "";
  state.projectFingerprint = p.fingerprint || "";
  state.projectDocs = p.docs || [];
  state.projectRules = p.rules || [];
  state.projectAsks = p.asks || [];
  $("project-name").textContent = p.name;
  $("fingerprint").textContent = p.fingerprint;
  renderFileTree($("file-tree-filter")?.value || "");
  state.currentDoc = null;
  state.savedDocContent = null;
  $("editor").value = "";
  $("editor-title").textContent = "editor";
  $("save-result").textContent = "";
  $("lint-box").replaceChildren();
  window.RulekitEditor?.refresh();
  window.RulekitEditorHelp?.onDocOpened(null, "");
  window.RulekitEditorHelp?.onRegistryReloaded(p.fingerprint);
  updateSaveRetestState();
  updateEditorHistoryButtons();
  updateUnsavedIndicator();
}

async function loadProject() {
  const p = await api("GET", "/api/project");
  renderProjectDocuments(p);
  const safety = new Set(p.safety_rules || []);
  const pending = (id) => ({ id, supported: null, blockers: [] });
  if (!state.generationPremisesReady) {
    state.generationPremiseRules = (p.rules || []).filter((id) => !safety.has(id)).map(pending);
    state.generationSafetyRules = [...safety].map(pending);
    $("generation-rule").disabled = false;
    populateGenerationRuleSelect();
  }
  if (!state.generationAsksReady) populateGenerationAskSelect((p.asks || []).map(pending));
  const target = $("impact-target");
  target.replaceChildren();
  for (const t of p.impact_targets) {
    const opt = el("option", "", t);
    opt.value = t;
    target.append(opt);
  }
  target.onchange = () => {
    $("spend-look").classList.toggle("hidden", target.value !== "test");
    $("spend-look-cb").checked = false;
  };
}

function editorHasUnsavedChanges() {
  return Boolean(
    state.currentDoc &&
    state.savedDocContent !== null &&
    $("editor").value !== state.savedDocContent,
  );
}

function editorCurrentLine() {
  const ta = $("editor");
  const text = ta.value;
  const pos = ta.selectionStart || 0;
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

function updateEditorHistoryButtons() {
  const back = $("editor-back-btn");
  const fwd = $("editor-fwd-btn");
  if (back) back.disabled = state.editorBackStack.length === 0;
  if (fwd) fwd.disabled = state.editorForwardStack.length === 0;
}

function pushEditorLocation(loc) {
  if (!loc || !loc.path) return;
  const top = state.editorBackStack[state.editorBackStack.length - 1];
  if (top && top.path === loc.path && top.line === loc.line) return;
  state.editorBackStack.push(loc);
  if (state.editorBackStack.length > 50) state.editorBackStack.shift();
  state.editorForwardStack.length = 0;
  updateEditorHistoryButtons();
}

function pushCurrentEditorLocation() {
  if (!state.currentDoc) return;
  pushEditorLocation({ path: state.currentDoc, line: editorCurrentLine() });
}

async function openDoc(path, node, { skipUnsavedConfirm = false } = {}) {
  if (!skipUnsavedConfirm && path !== state.currentDoc && editorHasUnsavedChanges()) {
    const targetName = path.split("/").slice(-2).join("/");
    if (!window.confirm(`You have unsaved edits in ${state.currentDoc.split("/").slice(-2).join("/")}. Discard them and open ${targetName}?`)) {
      return false;
    }
  }
  document.querySelectorAll("#file-tree .file.active").forEach((n) => n.classList.remove("active"));
  if (node) node.classList.add("active");
  const doc = await api(
    "GET",
    `/api/doc?path=${encodeURIComponent(path)}`,
  );
  if (doc.detail) {
    setStatus(doc.detail, "err");
    return false;
  }
  state.currentDoc = path;
  state.savedDocContent = doc.content;
  $("editor").value = doc.content;
  $("editor-title").textContent = path.split("/").slice(-2).join("/");
  $("save-result").textContent = "";
  window.RulekitEditor?.refresh();  // repaint highlighting + syntax lint
  window.RulekitEditorHelp?.onDocOpened(path, doc.content);
  updateSaveRetestState();
  updateEditorHistoryButtons();
  updateUnsavedIndicator();
  if (node) {
    const parentDetails = node.closest("details");
    if (parentDetails) parentDetails.open = true;
  }
  return true;
}

function updateSaveRetestState() {
  $("save-btn").disabled = state.editorSaveBusy;
  $("save-retest-btn").disabled =
    state.editorSaveBusy || !state.currentDoc || !state.candidate
    || !state.candidate.target_rule;
}

async function saveCurrentDoc({ rerunTrace = true } = {}) {
  if (!state.currentDoc) return;
  setStatus("validating…");
  const res = await api(
    "PUT",
    "/api/doc",
    { path: state.currentDoc, content: $("editor").value },
  );
  const out = $("save-result");
  const lintBox = $("lint-box");
  lintBox.replaceChildren();
  if (!res.ok) {
    out.textContent = "✗ rejected (file rolled back)";
    out.style.color = "var(--red)";
    lintBox.append(el("div", "lint-item error", res.error));
    setStatus("compile failed — previous registry still live", "err");
    return res;
  }
  out.textContent = "✓ compiled";
  out.style.color = "var(--green)";
  state.savedDocContent = $("editor").value;
  state.projectFingerprint = res.fingerprint;
  $("fingerprint").textContent = res.fingerprint;
  updateUnsavedIndicator();
  window.RulekitExplore?.reload();
  window.RulekitAuthor?.reload();
  window.RulekitEditorHelp?.onRegistryReloaded(res.fingerprint);
  for (const f of res.lint) {
    lintBox.append(el("div", `lint-item ${f.level}`, `[${f.code}] ${f.message}`));
  }
  state.generationRevision++;
  state.stopProbeProgress?.();
  state.generationLoad = null;
  state.generationReady = false;
  state.generationPremisesReady = false;
  state.generationAsksReady = false;
  state.generationExplorationReady = false;
  for (const id of ["generation-rule", "generation-ask", "generation-filler"]) {
    $(id).disabled = true;
  }
  updateGenerationRuleState();
  updateAskGenerationState();
  if (document.body.classList.contains("generate-mode")) loadGenerationPane();
  setStatus(`saved · ${res.lint.length} lint finding(s)`, "ok");
  if (rerunTrace && $("trace-input").value.trim()) runTrace();  // live re-read
  return res;
}

async function saveDoc() {
  if (state.editorSaveBusy) return;
  state.editorSaveBusy = true;
  updateSaveRetestState();
  try {
    await saveCurrentDoc();
  } finally {
    state.editorSaveBusy = false;
    updateSaveRetestState();
  }
}

/* ---------- trace ---------- */

async function runTrace(interpretation = null, readings = null) {
  const text = $("trace-input").value.trim();
  const storyDate = $("trace-date").value;
  if (!text) return;
  setStatus("reading…");
  const request = ++state.traceRequest;
  const current = () => request === state.traceRequest && text === $("trace-input").value.trim()
    && storyDate === $("trace-date").value;
  const trace = premise_readings => api("POST", "/api/trace", {
    text, interpretation, premise_readings,
    ...(storyDate ? { reference_date: storyDate, reference_year: Number(storyDate.slice(0, 4)) }
                  : { reference_year: new Date().getFullYear() }),
  });
  const changed = state.readingText !== text || state.storyDate !== storyDate;
  let t = await trace(readings ?? (changed ? {} : state.premiseReadings));
  if (!current()) return;
  if (changed && !readings && !t.error) {
    // On a new question, replay only choices for surviving premise occurrences.
    // The server owns the identities and the supported interpretations.
    const retained = {};
    for (const r of t.premise_readings || []) {
      const choice = state.premiseReadings[r.id];
      if (r.options.length && (choice === "unresolved" || r.options.includes(choice))) {
        retained[r.id] = choice;
      }
    }
    if (Object.keys(retained).length) t = await trace(retained);
    if (!current()) return;
  }
  if (t.error) {
    setStatus(t.error, "err");
    return;
  }
  state.readingText = text;
  state.storyDate = storyDate;
  state.premiseReadings = Object.fromEntries((t.premise_readings || [])
    .filter(r => r.origin === "confirmed").map(r => [r.id, r.selected ?? "unresolved"]));
  state.interpretation = interpretation;
  state.trace = t;
  state.decisions = t.sentences.flatMap((s) =>
    s.decisions.map((d) => ({ ...d, sentence: s.index, is_question: s.is_question }))
  );
  state.cursor = state.decisions.length - 1;
  renderPipelineStepper(t);
  renderAnswer(t);
  renderClarification(t);
  renderSentences(t);
  renderDecisions();
  renderFacts(t);
  renderGaps(t);
  renderSemantic(t);
  renderField(t);
  renderProof(t);
  renderAnalyzeVisuals(t);
  selectDecision(state.cursor, false);
  const declines = (t.deixis?.observations || []).filter((o) => o.outcome === "declined").length;
  setStatus(
    `read in ${t.rounds} round(s) · ${state.decisions.length} decisions` +
    (declines ? ` · ${declines} deictic decline(s)` : ""),
    "ok",
  );
}

function renderPipelineStepper(t) {
  const bar = $("pipeline-stepper");
  if (!bar) return;
  bar.replaceChildren();
  bar.classList.remove("hidden");

  let totalTokens = 0;
  let unknownTokens = 0;
  let totalObs = 0;
  let metObs = 0;
  for (const s of t.sentences || []) {
    for (const u of s.units || []) {
      if ((u.senses || []).includes("punct")) continue;
      totalTokens++;
      if (u.unknown) unknownTokens++;
      for (const ob of u.obligations || []) {
        totalObs++;
        if (ob.met) metObs++;
      }
    }
  }
  const unmetObs = totalObs - metObs;
  const ruleMatches = (state.decisions || []).filter((d) =>
    String(d.kind || "").includes("rule") || String(d.kind || "").includes("pattern")
  ).length;
  const factCount = (t.facts || []).length;
  const collisionCount = (t.collisions || []).length;
  const gapCount = (t.gaps || []).length + (t.deficiencies || []).length;
  const ans = t.answer || {};
  const clarPending = Boolean(ans.clarification && !ans.clarification.selected);
  const verdictState = clarPending
    ? "warn"
    : ans.kind === "decline" || (ans.kind === "verdict" && ans.value === "undetermined")
      ? "warn"
      : "ok";
  const verdictText = clarPending
    ? "Needs clarification"
    : ans.kind === "decline"
      ? "Safe decline"
      : `${formatAnswerValue(ans, t.ask?.query?.measure_surface)}`;

  const stages = [
    {
      label: "1. Lexical Analysis",
      meta: `${totalTokens} tokens · ${unknownTokens} unknown`,
      cls: unknownTokens > 0 ? "warn" : "ok",
      target: "reading",
    },
    {
      label: "2. Obligations",
      meta: totalObs ? `${metObs}/${totalObs} met` : "0 required",
      cls: unmetObs > 0 ? "warn" : "ok",
      target: "reading",
    },
    {
      label: "3. Rule Matching",
      meta: `${ruleMatches || state.decisions.length} decisions · ${t.rounds || 1} rd`,
      cls: gapCount > 0 ? "warn" : "ok",
      target: "reading",
    },
    {
      label: "4. Fact Store",
      meta: `${factCount} fact${factCount === 1 ? "" : "s"}${collisionCount ? ` · ${collisionCount} collision` : ""}`,
      cls: collisionCount > 0 ? "err" : "ok",
      target: "semantic",
    },
    {
      label: "5. Verdict",
      meta: verdictText,
      cls: verdictState,
      target: "proof",
    },
  ];

  for (const st of stages) {
    const btn = el("button", `pipe-stage ${st.cls}`);
    btn.type = "button";
    const head = el("div", "pipe-stage-head");
    head.append(el("span", "pipe-dot"), el("span", "", st.label));
    btn.append(head, el("div", "pipe-stage-meta", st.meta));
    btn.onclick = () => setView(st.target);
    bar.append(btn);
  }
}

function renderAnswer(t) {
  const b = $("answer-banner");
  b.classList.remove("hidden", "number", "decline", "clarify", "undetermined");
  const clarification = t.answer.clarification;
  if (clarification && !clarification.selected) {
    b.classList.add("clarify");
    b.replaceChildren(
      el("span", "big", "needs clarification"),
      el("span", "reason", t.answer.reason),
    );
    return;
  }
  const isUndetermined =
    t.answer.kind === "verdict" && t.answer.value === "undetermined";
  const isSeries =
    t.answer.kind === "series" && Array.isArray(t.answer.value);
  const isWitnesses =
    t.answer.kind === "witnesses" && Array.isArray(t.answer.value);
  const isAnswer =
    t.answer.kind === "number" ||
    t.answer.kind === "text" ||
    isSeries ||
    isWitnesses ||
    (t.answer.kind === "verdict" && !isUndetermined);
  b.classList.add(
    isUndetermined ? "undetermined" : isAnswer ? "number" : "decline",
  );
  const confirmed = clarification?.selected
    ? `   ·   confirmed ${clarification.options.find(o => o.id === clarification.selected)?.label ?? clarification.selected}`
    : "";
  const askLabel = t.ask && [t.ask.id, t.ask.ask_form].filter(Boolean).join(" · ");
  const reason = el(
    "span",
    "reason",
    t.answer.reason +
      confirmed +
      (t.ask ? `   ·   ask ${askLabel} → ${JSON.stringify(t.ask.query)}` : ""),
  );
  if (t.ask?.source_ref) {
    reason.append(
      " ",
      generationSourceControl(t.ask.source_ref, "Open ask YAML"),
    );
  }
  const valueNode = isSeries
    ? renderAnswerSeries(t.answer.value, t.ask?.query?.measure_surface)
    : isWitnesses
      ? renderAnswerWitnesses(t.answer.value)
    : el(
        "span",
        "big",
        isUndetermined
          ? "undetermined"
          : isAnswer
            ? formatAnswerValue(t.answer)
            : "declined",
      );
  b.replaceChildren(valueNode, reason);
  if (!isAnswer) {
    const fixBtn = el("button", "author-triage-cta", "Diagnose & Fix in Author →");
    fixBtn.type = "button";
    fixBtn.onclick = () => {
      const txt = $("trace-input")?.value?.trim() || state.readingText || "";
      window.RulekitAuthor?.openTriage(txt);
    };
    b.append(fixBtn);
  }
  if (isAnswer) showAssumptions(b, t.answer);
}

function inferenceSourceLabel(source) {
  return [source.participant, source.action, source.recipient, source.amount,
    source.measure, source.item, ...(source.details || []), source.period, source.site]
    .filter(value => value || value === 0).join(" ") || source.kind;
}

function selectionLabel(scope) {
  if (scope.sources) {
    const cites = new Set(scope.sources.map(row => "s" + row.sentence + " · " + inferenceSourceLabel(row)));
    return [scope.activity, ...cites].join(" · ");
  }
  if (scope.purpose_sentence !== undefined) {
    return [titleAnswerEntity(scope.actor), scope.item, scope.site,
      purchaseTiming(scope.basis), `${scope.opening} → ${scope.closing} ${scope.currency}`].filter(Boolean).join(" · ");
  }
  const basis = {
    "activity-total": "Entire activity",
    "explicit-span": "Matching duration",
    "per-period": "Per " + scope.period,
  }[scope.basis];
  const target = scope.target === "whole" ? "all items" : scope.target + " items";
  return `${basis} · ${scope.selected_periods} of ${scope.activity_periods} periods · ${target}`;
}

function purchaseTiming(basis) {
  return {"prior-preparation": "Prior preparation, present departure",
    "narrative-present": "Narrative present", past: "Past visit"}[basis];
}

function showAssumptions(box, answer) {
  if (!answer.assumptions?.length) return;
  const assumptions = el("div", "answer-assumptions");
  assumptions.append(el("strong", "", "Assumptions"));
  const list = el("ul");
  for (const assumption of answer.assumptions) {
    const item = el("li", "", assumption.description);
    if (assumption.scope) {
      const origin = assumption.origin === "confirmed" ? "Confirmed" : "Assumed";
      item.append(el("div", "dim", origin + " · " + selectionLabel(assumption.scope)));
    }
    list.append(item);
  }
  assumptions.append(list);
  if (answer.can_review_assumptions && !answer.clarification?.selected) {
    const review = el("button", "mini", "Review assumptions");
    review.type = "button";
    review.onclick = () => {
      if (state.readingText !== $("trace-input").value.trim() || state.storyDate !== $("trace-date").value) return runTrace();
      return runTrace("review-assumptions", state.premiseReadings);
    };
    assumptions.append(review);
  }
  box.append(assumptions);
}

function titleAnswerEntity(value) {
  return String(value || "").replace(
    /(^|\s)(\p{L})/gu,
    (_match, space, letter) => space + letter.toUpperCase(),
  );
}

function formatAnswerNumber(value) {
  const number = Number(value);
  return Number.isFinite(number) ? String(number) : String(value);
}

function formatSeriesRow(row, measureSurface = "") {
  const measure = measureSurface || row?.measure || "";
  return (
    `${titleAnswerEntity(row?.entity)}: ${formatAnswerNumber(row?.value)}` +
    (measure ? ` ${measure}` : "")
  );
}

function renderAnswerSeries(rows, measureSurface = "") {
  const list = el("span", "big answer-series");
  for (const row of rows) {
    list.append(el("span", "answer-series-row", formatSeriesRow(row, measureSurface)));
  }
  return list;
}

function renderAnswerWitnesses(rows) {
  const list = el("span", "big answer-witnesses");
  for (const row of rows) {
    list.append(
      el(
        "span",
        `answer-witness-row ${row?.status || "unknown"}`,
        `${titleAnswerEntity(row?.entity)}: ${row?.status || "unknown"}`,
      ),
    );
  }
  return list;
}

function formatAnswerValue(answer, measureSurface = "") {
  if (answer.kind === "series" && Array.isArray(answer.value)) {
    return answer.value
      .map((row) => formatSeriesRow(row, measureSurface))
      .join("; ");
  }
  if (answer.kind === "witnesses" && Array.isArray(answer.value)) {
    return answer.value
      .map((row) => `${titleAnswerEntity(row?.entity)}: ${row?.status || "unknown"}`)
      .join("; ");
  }
  const math = answer.symbolic;
  if (math?.solutions?.length) {
    return math.solutions.map(({exact, approximate, rational}) => {
      const label = answer.kind === "text" && !math.unit ? math.target + " = " : "";
      const decimal = !rational || exact.includes("/") ? " (≈ " + formatAnswerNumber(approximate) + ")" : "";
      return label + exact + decimal + (math.unit ? " " + math.unit : "");
    }).join(", ");
  }
  if (answer.exact_value?.includes("/")) {
    return `${answer.exact_value} (≈ ${formatAnswerNumber(answer.value)})`;
  }
  return String(answer.value);
}

function renderClarification(t) {
  const box = $("clarification");
  box.replaceChildren();
  const request = t.answer.clarification;
  box.classList.toggle("hidden", !request);
  if (!request) return;

  const head = el("div", "clarification-head");
  head.append(
    el("span", "clarification-kicker", request.selected ? "Interpretation confirmed" : "More information needed"),
    el("span", "clarification-prompt", request.prompt),
  );
  box.append(head);

  const choices = el("div", "clarification-options");
  for (const option of request.options) {
    const selected = option.id === request.selected;
    const button = el(
      "button",
      `clarification-option${selected ? " selected" : ""}`,
    );
    button.type = "button";
    button.setAttribute("aria-pressed", String(selected));
    button.append(
      el("span", "clarification-option-label", option.label),
      el("span", "clarification-option-description", option.description),
      semanticNodeCard(option.query, "clarification-query"),
    );
    button.onclick = () => {
      if (state.readingText !== $("trace-input").value.trim() || state.storyDate !== $("trace-date").value) return runTrace();
      if (!request.premise_id) return runTrace(option.id);
      return runTrace(state.interpretation, { ...state.premiseReadings, [request.premise_id]: option.id });
    };
    choices.append(button);
  }
  box.append(choices);
}

function senseBadgeClass(s) {
  return { name: "sense-name", verb: "sense-verb", noun: "sense-noun" }[s] || "";
}

function renderSentences(t) {
  const box = $("sentences");
  box.replaceChildren();
  for (const s of t.sentences) {
    const card = el("div", "sentence");
    card.dataset.sentenceIndex = String(s.index);
    const label = el("div", "label");
    label.append(
      s.is_question ? el("span", "q", "question · ") : el("span", "", `sentence ${s.index} · `),
      el("span", "", s.text),
    );
    card.append(label);
    const ribbon = el("div", "ribbon");
    for (const u of s.units) {
      const chip = el("div", "chip");
      chip.dataset.uid = `${s.index}:${u.uid}`;
      if (u.senses.includes("punct")) chip.classList.add("punct");
      if (u.unknown) chip.classList.add("unknown");
      if (u.ambiguous) chip.classList.add("ambiguous");
      if (u.pattern_consumed) chip.classList.add("consumed");
      if (!u.senses.includes("punct")) {
        const highlightMatches = (on) => {
          state.decisions.forEach((d, idx) => {
            if (d.sentence === s.index && d.target === u.uid) {
              document.querySelector(`.decision[data-index="${idx}"]`)?.classList.toggle("dec-hl", on);
            }
          });
        };
        chip.addEventListener("mouseenter", () => highlightMatches(true));
        chip.addEventListener("mouseleave", () => highlightMatches(false));
        chip.addEventListener("click", (ev) => {
          if (ev.target.closest("details")) return;
          const idx = state.decisions.findIndex((d) => d.sentence === s.index && d.target === u.uid);
          if (idx >= 0) selectDecision(idx, true);
        });
      }
      chip.append(el("div", "", u.surface));
      const badges = el("div", "badges");
      for (const sense of u.senses.slice(0, 3)) {
        if (sense === "punct") continue;
        badges.append(el("span", `badge ${senseBadgeClass(sense)}`, sense));
      }
      if (u.value !== null && u.value !== undefined) {
        badges.append(el("span", "badge val", `${u.value_kind || "value"}=${u.value}`));
      }
      if (u.attributes.length) badges.append(el("span", "badge", `+${u.attributes.join("+")}`));
      if (badges.children.length) chip.append(badges);
      const obs = el("div", "obs");
      for (const ob of u.obligations) {
        obs.append(el("span", `ob ${ob.met ? "met" : "unmet"}`,
          ob.met ? `${ob.need}→${ob.target}` : `${ob.need}?${ob.optional ? " (opt)" : ""}`));
      }
      if (obs.children.length) chip.append(obs);
      if (!u.senses.includes("punct") && u.written) {
        const menu = el("details", "reading-explore-word");
        menu.append(el("summary", "", "Explore word"));
        for (const word of new Set([u.written, ...u.words])) {
          const button = el("button", "", word);
          button.type = "button";
          button.onclick = () => {
            setView("explore");
            window.RulekitExplore?.visit("word", word);
          };
          const graphBtn = el("button", "", "graph");
          graphBtn.type = "button";
          graphBtn.title = "Explore " + word + " in Graph view";
          graphBtn.onclick = () => {
            setView("explore");
            window.RulekitExplore?.visit("word", word, { display: "graph" });
          };
          menu.append(button, graphBtn);
        }
        chip.append(menu);
      }
      ribbon.append(chip);
    }
    card.append(ribbon);
    for (const reading of (t.premise_readings || []).filter(r => r.sentence === s.index && r.options.length)) {
      const row = el("label", "reading-review");
      const select = el("select", "reading-review-target");
      const group = reading.dimension === "distribution";
      const amount = group && ["shared-lot", "quantity"].includes(reading.kind);
      const retention = reading.dimension === "retention";
      const event = reading.dimension === "event";
      const temporal = reading.dimension === "temporal";
      const reports = reading.dimension === "reports";
      const title = temporal ? "Day of " + reading.anchor : reports ? "Relationship between reports" : event ? "Collection reference" : retention ? "Collection retained" : group ? "Group participation" : "Premise interpretation";
      const calendar = reading.dimension === "calendar";
      const nominal = ["nominal", "collection", "extent"].includes(reading.dimension);
      const caption = calendar || nominal ? reading.anchor : title;
      select.setAttribute("aria-label", `${caption} for sentence ${s.index + 1}`);
      const labels = {
        complete: "All and only the original items",
        partial: "Only some of the original items",
        collective: amount ? "One total for the group" : "Acting together",
        distributive: amount ? "The stated amount for each member" : "Acting individually",
        "class-wide": "Every member",
        generic: "Class tendency, allowing exceptions",
        existential: "Some members",
        unresolved: "Leave unresolved",
      };
      if (calendar || nominal) {
        labels[""] = "Use the wording";
        reading.options.forEach((id, i) => { labels[id] = reading.labels[i]; });
      }
      if (temporal || reports) {
        labels[""] = "Use the wording";
        labels["other-day"] = "Another day";
        labels.separate = "Separate counts";
        labels.repeated = "The same count reported twice";
        for (const id of reading.options) labels[id] ??= id[0].toUpperCase() + id.slice(1);
      }
      if (event) {
        labels[""] = "Use the wording";
        for (const id of reading.options) {
          const target = t.premise_readings.find(r => r.event === id);
          if (target) labels[id] = `Sentence ${target.sentence + 1} · ${t.sentences[target.sentence].text}`;
        }
      }
      for (const id of ["", ...reading.options, "unresolved"]) {
        const option = el("option", "", labels[id] ?? (group ? "Use the wording" : "Use project setting"));
        option.value = id;
        select.append(option);
      }
      select.value = state.premiseReadings[reading.id] ?? "";
      select.onchange = () => {
        if (state.readingText !== $("trace-input").value.trim() || state.storyDate !== $("trace-date").value) return runTrace();
        const next = { ...state.premiseReadings };
        if (select.value) next[reading.id] = select.value;
        else delete next[reading.id];
        if (temporal || calendar) {
          // Rebinding the day can remove a report pair or an anaphoric tie.
          for (const old of t.premise_readings) {
            if (["reports", "event"].includes(old.dimension)) delete next[old.id];
          }
        }
        return runTrace(temporal || reports || calendar || nominal ? null : state.interpretation, next);
      };
      const current = labels[reading.selected] ?? "Unresolved";
      row.append(el("span", "dim", calendar || nominal || temporal || reports || event || group || retention ? caption : "Premise meaning"), select,
                 el("span", "dim", `${current} · ${reading.origin}`));
      card.append(row);
    }
    if (!s.is_question) {
      const review = el("div", "reading-review");
      const targets = s.review_targets || [];
      if (targets.length) {
        const select = el("select", "reading-review-target");
        select.setAttribute(
          "aria-label",
          `Premise rule to review for sentence ${s.index}`,
        );
        for (const target of targets) {
          const option = el(
            "option",
            "",
            `${target.rule_id} · ${target.status}${target.target_units ? " · " + target.target_units.join(",") + " · " + Object.values(target.bindings).join(" ") : ""}`,
          );
          option.value = target.rule_id;
          option.title = target.description || target.rule_id;
          select.append(option);
        }
        const button = el("button", "reading-review-button", "Review premise");
        button.type = "button";
        if (new Set(targets.map(target => target.rule_id)).size < targets.length) {
          select.selectedIndex = -1;
        }
        button.onclick = () => promoteReadingSentence(
          s, select.value, button, targets[select.selectedIndex].target_units, t.sentences,
        );
        const source = el("span", "reading-review-source");
        const updateSource = () => {
          const target = targets[select.selectedIndex];
          button.disabled = !target;
          source.replaceChildren();
          if (target?.source_ref) {
            source.append(
              generationSourceControl(target.source_ref, "Open rule YAML"),
            );
          }
        };
        select.onchange = updateSource;
        updateSource();
        review.append(source);
        review.append(
          el("span", "dim", "Matched premise"),
          select,
          button,
        );
      } else {
        review.append(
          el(
            "span",
            "dim",
            "No matched premise rule is available for review.",
          ),
        );
      }
      const safetyInterceptions = s.safety_interceptions || [];
      if (safetyInterceptions.length) {
        const safety = el("div", "reading-safety-interceptions");
        safety.append(
          el(
            "span",
            "dim",
            "Fact-free safety interception — not a premise match:",
          ),
        );
        for (const interception of safetyInterceptions) {
          const item = el("span", "reading-safety-interception");
          item.title = interception.description || interception.rule_id;
          item.append(el("span", "mono", interception.rule_id));
          if (interception.source_ref) {
            item.append(
              generationSourceControl(
                interception.source_ref,
                "Open safety rule YAML",
              ),
            );
          }
          safety.append(item);
        }
        review.append(safety);
      }
      const sentenceButton = el(
        "button",
        "reading-review-button",
        "Review sentence meaning",
      );
      sentenceButton.type = "button";
      sentenceButton.title =
        "Record an intended interpretation or suggest a missing premise rule without claiming an existing rule matched.";
      sentenceButton.onclick = () => promoteReadingSentence(
        s,
        null,
        sentenceButton,
      );
      review.append(sentenceButton);
      card.append(review);
    }
    box.append(card);
  }
}

async function promoteReadingSentence(sentence, ruleId, button, units = [], sentences = []) {
  button.disabled = true;
  const subject = ruleId || "sentence meaning";
  setStatus(`opening ${subject} for human review…`);
  try {
    const candidate = await api("POST", "/api/generation/from-reading", {
      rule_id: ruleId,
      target_units: units,
      context_before: sentences.filter(s => !s.is_question && s.scope !== "question-assumption" && s.index < sentence.index).map(s => s.text),
      context_after: sentences.filter(s => !s.is_question && s.scope !== "question-assumption" && s.index > sentence.index).map(s => s.text),
      sentence: sentence.text,
    });
    if (candidate.detail) {
      setStatus(candidate.detail, "err");
      return;
    }
    if (
      state.generationRules.some((rule) => rule.id === candidate.target_rule)
    ) {
      $("generation-rule").value = candidate.target_rule;
      updateGenerationRuleState();
    }
    renderGenerationCandidate(candidate);
    setGenerateTab("premise");
    setView("generate");
    const source = reviewSource({
      target_rule: candidate.target_rule,
      source_ref: candidate.target_source,
    });
    if (source) {
      await openGenerationSource(source);
    }
    setStatus(
      `${candidate.target_rule || "sentence meaning"}: Reading sentence ready for review · ${candidate.target_status}`,
      "ok",
    );
  } catch (exc) {
    setStatus(`could not open Reading sentence for review: ${exc}`, "err");
  } finally {
    button.disabled = false;
  }
}

function renderDecisions() {
  const box = $("decisions");
  box.replaceChildren();
  $("decision-count").textContent = `(${state.decisions.length})`;
  state.decisions.forEach((d, i) => {
    const row = el("div", "decision");
    row.dataset.index = i;
    row.append(
      el("span", "seq", `${d.sentence}·${String(d.seq).padStart(2, "0")}`),
      el("span", "kind", d.kind),
      el("span", "tgt", d.target_surface),
    );
    row.onclick = () => selectDecision(i, true);
    box.append(row);
  });
}

function fmtFeatures(obj) {
  if (!obj || !Object.keys(obj).length) return "∅";
  return Object.entries(obj)
    .map(([k, v]) => `${k}: ${JSON.stringify(v)}`)
    .join("\n");
}

function selectDecision(i, scroll) {
  if (i < 0 || i >= state.decisions.length) return;
  state.cursor = i;
  document.querySelectorAll(".decision.active").forEach((n) => n.classList.remove("active"));
  const row = document.querySelector(`.decision[data-index="${i}"]`);
  if (row) {
    row.classList.add("active");
    if (scroll !== false) row.scrollIntoView({ block: "nearest" });
  }
  const d = state.decisions[i];
  document.querySelectorAll(".chip.hl").forEach((n) => n.classList.remove("hl"));
  const chip = document.querySelector(`.chip[data-uid="${d.sentence}:${d.target}"]`);
  if (chip) chip.classList.add("hl");

  const detail = $("decision-detail");
  detail.classList.remove("dim");
  detail.replaceChildren();
  const kv = (k, v, cls) => {
    const row = el("div", "kv");
    row.append(
      el("span", "k", k),
      v instanceof Node ? v : el("span", cls || "", v),
    );
    detail.append(row);
  };
  kv("kind", d.kind);
  kv("target", `${d.target_surface}  (u${d.target}, sentence ${d.sentence})`);
  kv("reason", d.reason);
  if (d.rule_id) {
    const rule = el("span", "reading-identified-source");
    rule.append(el("span", "mono", d.rule_id));
    if (d.source_ref) {
      rule.append(generationSourceControl(d.source_ref, "Open rule YAML"));
    }
    kv("rule", rule);
  }
  const diff = el("div", "diff");
  const minus = el("div", "minus", `− ${fmtFeatures(d.before).replaceAll("\n", "\n− ")}`);
  const plus = el("div", "plus", `+ ${fmtFeatures(d.after).replaceAll("\n", "\n+ ")}`);
  diff.append(minus, plus);
  detail.append(diff);
}

function appendElapsedTime(card, fact) {
  const delay = fact.attribution?.elapsed_time;
  if (!delay) return;
  const location = ([sentence, token]) => `sentence ${sentence + 1}, token ${token + 1}`;
  const candidates = delay.candidates.map(location);
  const reference = delay.anchor ? `from ${location(delay.anchor)}`
    : candidates.length ? `possible reference: ${candidates.join(" or ")}` : "reference unspecified";
  card.append(el("div", "reading-fact-fields", `“${delay.phrase}” · ${delay.precision} · ${reference}`));
}

function renderFacts(t) {
  const box = $("facts");
  box.replaceChildren();
  $("fact-count").textContent = `(${t.facts.length})`;
  for (const f of t.facts) {
    const card = window.RulekitFactView
      ? window.RulekitFactView.renderFactCard(f, {
          extraClass: "fact",
          onOpenSource: (src) => navigateToEditorSource(src),
          onOpenBlueprint: (ruleId, sentIdx) => openRuleBlueprintInExplore({
            ruleId,
            sentenceIndex: sentIdx,
            sentenceText: (t.sentences || []).find((s) => s.index === sentIdx)?.text || "",
            status: "matched",
          }),
        })
      : el("div", "fact", f.type);
    if (f.sentence !== undefined && f.sentence !== null) {
      card.addEventListener("mouseenter", () => {
        document.querySelector(`.sentence[data-sentence-index="${f.sentence}"]`)?.classList.add("sent-hl");
      });
      card.addEventListener("mouseleave", () => {
        document.querySelector(`.sentence[data-sentence-index="${f.sentence}"]`)?.classList.remove("sent-hl");
      });
    }
    box.append(card);
  }
  for (const c of t.collisions) {
    const card = el("div", "fact collision");
    card.append(
      el("span", "type", "COLLISION"),
      el("span", "", `${c.a}=${c.a_value} vs ${c.b}=${c.b_value} on ${JSON.stringify(c.key)}`),
    );
    box.append(card);
  }
}

function renderGaps(t) {
  const box = $("gaps");
  box.replaceChildren();
  const seen = new Set();
  for (const g of [...t.gaps, ...t.deficiencies]) {
    if (seen.has(g)) continue;
    seen.add(g);
    box.append(el("div", "gap", g));
  }
  if (!box.children.length) box.append(el("div", "dim", "none — the reading is saturated"));
}

/* ---------- semantic field ---------- */

function semanticFields(fields, exactFields = null) {
  if (window.RulekitFactView) return window.RulekitFactView.renderFieldsSummary(fields, exactFields);
  return Object.entries(fields || {})
    .filter(([k, v]) => !(k === "polarity" && v === true))
    .map(([k, v]) => `${k}=${v && typeof v === "object" ? JSON.stringify(v) : v}`)
    .join("  ");
}

function semanticFactCard(f, compact = false) {
  if (window.RulekitFactView) {
    return window.RulekitFactView.renderFactCard(f, {
      compact,
      indexLabel: f.id || null,
      showSource: !compact,
      extraClass: `sem-fact role-${f.role || "observed"} repr-${f.representation || "structured"}`,
      onOpenSource: !compact ? (src) => navigateToEditorSource(src) : null,
      onOpenBlueprint: !compact
        ? (ruleId, sentIdx) => openRuleBlueprintInExplore({
            ruleId,
            sentenceIndex: sentIdx,
            sentenceText: (state.trace?.sentences || []).find((s) => s.index === sentIdx)?.text || "",
            status: "matched",
          })
        : null,
    });
  }
  const card = el("div", `sem-fact role-${f.role} repr-${f.representation}`);
  if (f.id) card.dataset.factId = f.id;
  card.append(el("span", "sem-type", f.type));
  return card;
}

function semanticNodeCard(node, cls = "") {
  const card = el("div", `sem-node ${cls}`);
  card.append(el("span", "sem-type", node?.kind || "unrecognized query"));
  card.append(el("span", "sem-fields mono", semanticFields(node?.fields)));
  return card;
}

function showInterpretationScope(section, scope) {
  if (!scope) return;
  const perspective = scope.query?.fields?.evidence_temporal_perspective;
  section.append(el("div", "dim", scope.selected
    ? [`Confirmed · ${scope.selected}`, scope.label, perspective].filter(Boolean).join(" · ")
    : "Interpretation pending"));
}

function renderSemantic(t) {
  const box = $("semantic");
  box.replaceChildren();
  const sem = t.semantic;
  if (!sem) {
    box.append(el("div", "dim", "no semantic projection supplied"));
    return;
  }

  const query = el("section", "sem-section query-section");
  query.append(el("div", "pane-title", "Query projection"));
  showInterpretationScope(query, t.semantic?.interpretation);
  if (sem.query) query.append(semanticNodeCard(sem.query, "query-node"));
  else query.append(el("div", "dim", "no question was projected"));
  box.append(query);

  if (sem.interpretations?.length) {
    const candidates = el("section", "sem-section interpretation-section");
    candidates.append(el("div", "pane-title", "Supported interpretations"));
    const grid = el("div", "interpretation-grid");
    for (const option of sem.interpretations) {
      const card = el(
        "div",
        `interpretation-card${option.selected ? " selected" : ""}`,
      );
      card.append(
        el("div", "interpretation-label", option.label),
        semanticNodeCard(option.query),
        el("div", "sem-note", option.description),
      );
      grid.append(card);
    }
    candidates.append(grid);
    box.append(candidates);
  }

  const groups = [
    {
      title: "Observed · exact",
      note: "lossless phrase-keyed propositions read directly from the text",
      select: (f) => f.role === "observed" && f.representation === "exact",
    },
    {
      title: "Observed · structured",
      note: "typed relations, quantifiers, quantities, and other fielded assertions",
      select: (f) => f.role === "observed" && f.representation === "structured",
    },
    {
      title: "Knowledge",
      note: "explicitly enabled world or domain knowledge; parser categories do not appear here",
      select: (f) => f.role === "knowledge",
    },
    {
      title: "Derived",
      note: "facts produced by named inference rules from observed or knowledge facts",
      select: (f) => f.role === "derived",
    },
  ];

  for (const group of groups) {
    const section = el("section", "sem-section");
    const facts = sem.facts.filter(group.select);
    const title = el("div", "sem-section-title");
    title.append(
      el("span", "", group.title),
      el("span", "sem-count mono", String(facts.length)),
    );
    section.append(title, el("div", "sem-note", group.note));
    const grid = el("div", "sem-grid");
    for (const fact of facts) grid.append(semanticFactCard(fact));
    if (!facts.length) {
      grid.append(el(
        "div",
        "sem-empty",
        group.title === "Knowledge"
          ? "∅ no ontology or world-knowledge facts are enabled for this run"
          : "∅ none",
      ));
    }
    section.append(grid);
    box.append(section);
  }
}

/* ---------- proof ---------- */

function linkProofEvidence(node, factId) {
  if (!factId) return node;
  node.classList.add("linked");
  const target = () => document.querySelector(
    `#semantic [data-fact-id="${factId}"]`,
  );
  node.addEventListener("mouseenter", () => target()?.classList.add("sem-hl"));
  node.addEventListener("mouseleave", () => target()?.classList.remove("sem-hl"));
  node.title = `${factId} in semantic field`;
  return node;
}

function renderProof(t) {
  const box = $("proof-steps-panel") || $("proof");
  box.replaceChildren();
  const proof = t.semantic?.proof;

  const query = el("section", "proof-query");
  query.append(el("div", "pane-title", "Normalized question"));
  showInterpretationScope(query, t.semantic?.interpretation);
  if (t.semantic?.query) query.append(semanticNodeCard(t.semantic.query, "query-node"));
  else query.append(el("div", "dim", "no recognized question"));
  if (proof) showAssumptions(query, t.answer);
  box.append(query);

  const clarification = t.answer.clarification;
  if (clarification && !clarification.selected) {
    box.append(el(
      "div",
      "proof-empty clarification-paused",
      "REASONING PAUSED · choose an interpretation before asking the proof system to commit.",
    ));
    return;
  }

  if (!proof) {
    box.append(el(
      "div",
      "proof-empty",
      `No structured proof is available for this consumer. ${t.answer.reason}`,
    ));
    if ((t.facts || []).length) {
      const card = el("section", "proof-summary-card");
      card.append(el("div", "pane-title", "Fact derivation summary"));
      const list = el("div", "fv-stack");
      const semFacts = t.semantic?.facts || t.facts;
      semFacts.forEach((f, idx) => {
        if (window.RulekitFactView) {
          list.append(window.RulekitFactView.renderFactCard(f, {
            indexLabel: `P${idx + 1}`,
            onOpenSource: (src) => navigateToEditorSource(src),
            onOpenBlueprint: (ruleId, sentIdx) => openRuleBlueprintInExplore({
              ruleId,
              sentenceIndex: sentIdx,
              sentenceText: (t.sentences || []).find((s) => s.index === sentIdx)?.text || "",
              status: "matched",
            }),
          }));
        } else {
          list.append(el("div", "fact", `P${idx + 1} · ${f.type}`));
        }
      });
      card.append(list);
      box.append(card);
    }
    return;
  }
  if (!proof.steps.length) {
    box.append(el(
      "div",
      "proof-empty undetermined",
      `UNDETERMINED · ${t.answer.reason}`,
    ));
    return;
  }

  const flow = el("div", "proof-flow");
  for (const [i, step] of proof.steps.entries()) {
    const card = el("section", "proof-step");
    const head = el("div", "proof-step-head");
    head.append(
      el("span", "proof-index mono", String(i + 1)),
      el("span", "proof-rule mono", step.rule),
    );
    if (step.source_ref) {
      head.append(generationSourceControl(step.source_ref, "Open rule YAML"));
    }
    card.append(head);

    const evidence = el("div", "proof-evidence");
    evidence.append(el("div", "proof-label", "Evidence"));
    const evidenceGrid = el("div", "proof-evidence-grid");
    for (const fact of step.evidence) {
      evidenceGrid.append(linkProofEvidence(semanticFactCard(fact, true), fact.id));
    }
    if (!step.evidence.length) evidenceGrid.append(el("span", "dim", "no stored evidence"));
    evidence.append(evidenceGrid);
    card.append(evidence);

    card.append(el("div", "proof-arrow", "↓"));
    const conclusion = el("div", "proof-conclusion");
    conclusion.append(el("div", "proof-label", "Conclusion"));
    conclusion.append(semanticNodeCard(step.conclusion, "conclusion-node"));
    card.append(conclusion);
    if (step.detail) card.append(el("div", "proof-detail", step.detail));
    flow.append(card);
  }
  box.append(flow);

  const outcome = el("div", `proof-outcome ${proof.status}`);
  outcome.append(
    el("span", "proof-outcome-label", proof.status === "proved" && t.answer.assumptions?.length
      ? "PROVED UNDER ASSUMPTIONS" : proof.status.toUpperCase()),
    el(
      "span",
      "mono",
      `${t.answer.kind}:${formatAnswerValue(t.answer, t.ask?.query?.measure_surface)}`,
    ),
    el("span", "dim", [t.answer.operation, t.answer.reason].filter(Boolean).join(" · ")),
  );
  box.append(outcome);
}

/* ---------- the deictic field ----------

   A deictic expression ("she", "the rest", "that many", "in the jar") denotes nothing
   until you know the reference point it is measured from — the ORIGO. This view draws
   that: where the engine was standing, what it could see from there, how far away each
   candidate was, and what it decided.

   The engine's Decision trace cannot show any of this, because a DECLINE mutates
   nothing and is therefore invisible to it. The declines are where the information is.

   THE HONESTY RULE. Three of the four dimensions have no coordinates at all, and this
   view renders that absence AS an absence: opaque time labels get no axis, place gets
   an empty strip, and candidates that are bare strings get no position. Relative event
   markers are the exception because their signed coordinates are declared in pack
   data; only those events may appear on an ordered time axis. */

const DIM_CLASS = {
  person: "d-person", discourse: "d-discourse", time: "d-time", place: "d-place",
};

function crossLink(node, dataUid) {
  if (!dataUid) return node;
  node.classList.add("linked");
  const chip = () => document.querySelector(`.chip[data-uid="${dataUid}"]`);
  node.addEventListener("mouseenter", () => chip()?.classList.add("hl"));
  node.addEventListener("mouseleave", () => chip()?.classList.remove("hl"));
  return node;
}

function participantDetails(pill, candidate) {
  for (const r of candidate.roles || []) {
    const label = `${r.role} · ${r.scope} · ${r.predicate} (s${r.sentence})`;
    pill.append(crossLink(el("span", "cand-meta", label), `${r.sentence}:${r.predicate_uid}`));
  }
  if (candidate.attribution) pill.append(el("span", "cand-meta", candidate.attribution));
}

function collectionCard(item) {
  const {identity: c, count} = item;
  const card = el("span", "cand d-discourse");
  const owners = c.holders.map(h => [h.owner?.head, ...h.qualifiers, h.head, h.label].filter(Boolean).join(" "));
  const title = [...owners, c.verb, ...c.qualifiers, c.measure, c.unit].filter(Boolean).join(" · ");
  const uid = c.mention ?? c.predicate;
  const heading = el("span", "cand-key", title);
  card.append(uid == null ? heading : crossLink(heading, c.sentence + ":" + uid));
  const bounds = {exact: count.lower, lower: "≥ " + count.lower, upper: "≤ " + count.upper,
    interval: count.lower + "–" + count.upper, unknown: "unknown"};
  card.append(el("span", "cand-meta", "Count · " + bounds[count.kind] + " · " + c.basis));
  card.append(el("span", "cand-meta", [item.membership, item.completeness, item.relationship, item.authority].join(" · ")));
  if (c.assumption) card.append(el("span", "cand-meta", "Question assumption"));
  for (const [marker, place] of c.site) {
    card.append(el("span", "cand-meta", [marker, place.owner?.head, ...place.qualifiers, place.head].filter(Boolean).join(" ")));
  }
  if (c.time.length) card.append(el("span", "cand-meta", c.time.join(" · ")));
  if (item.reason) card.append(el("span", "cand-meta", item.reason));
  card.append(el("span", "cand-meta mono", item.evidence.map(i => "s" + i).join(" + ") + " · " + c.source));
  return card;
}

function nominalNumberCard(item) {
  const card = el("span", "cand d-discourse");
  card.append(crossLink(el("span", "cand-key", item.surface + " · " + item.status), item.data_uid));
  if (item.assumption) card.append(el("span", "cand-meta", "Question assumption"));
  if (item.owner) card.append(el("span", "cand-meta", "Owner · " + item.owner));
  if (item.count != null) card.append(el("span", "cand-meta", "Stated count · " + item.count));
  if (item.existential) card.append(el("span", "cand-meta", "Existence only · total unknown"));
  if (item.event_count != null) {
    card.append(crossLink(el("span", "cand-meta", "This event only · " + item.event_count), item.predicate_uid));
  }
  for (const source of [...item.sources, ...(item.candidates || [])]) {
    const evidence = source.kind === "shared-form" ? "singular or plural" : source.number;
    const label = `${source.kind} · ${source.surface} · ${evidence} (s${source.sentence})`;
    card.append(crossLink(el("span", "cand-meta", label), `${source.sentence}:${source.uid}`));
  }
  return card;
}

function renderResolution(obs) {
  const card = el("div", `res ${obs.outcome}`);

  const head = el("div", "res-head");
  head.append(el("span", `dim-tag ${DIM_CLASS[obs.dimension] || ""}`, obs.dimension || "—"));
  head.append(el("span", "res-src", obs.source));
  head.append(el("span", "res-metric mono", obs.metric));
  if (obs.attempts > 1) {
    head.append(el("span", "res-attempts",
      `×${obs.attempts} · same result on repeated checks`));
  }
  card.append(head);

  const origo = el("div", "res-origo");
  origo.append(el("span", "lbl", "origo"));
  origo.append(el("span", "mono",
    `sentence ${obs.origo.sentence}` + (obs.origo.span ? ` · token ${obs.origo.span[0]}` : "")));
  card.append(origo);
  for (const link of obs.constraints || []) {
    const relation = {
      same: "must refer to",
      distinct: "must differ from",
      permitted: "may share an identity with",
    }[link.relationship];
    const row = el("div", "res-origo");
    const token = (word, uid) => crossLink(el("span", "mono", word), `${obs.origo.sentence}:${uid}`);
    row.append(el("span", "lbl", link.role));
    if (link.predicate != null) row.append(token(link.predicate, link.predicate_uid));
    row.append(el("span", "dim", relation), token(link.peer, link.peer_uid));
    if (link.sources?.includes("form") && link.predicate != null)
      row.append(el("span", "dim", "also required by reference forms"));
    card.append(row);
  }
  const proof = obs.assignment;
  if (proof) {
    const details = el("details", "participant-proof");
    const status = {
      unique: "One supported identity", ambiguous: "Multiple supported identities",
      empty: "No eligible identity", contradiction: "No joint assignment",
      incomplete: "Joint search incomplete",
    }[proof.status];
    details.append(el("summary", "", `${status} · ${proof.mentions.length} mention(s) · ${proof.branches} search step(s)`));
    const show = (label, value) => {
      const row = el("div", "res-origo");
      row.append(el("span", "lbl", label), el("span", "mono", value));
      details.append(row);
    };
    show("Original", obs.candidates.map(c => c.key).join(", ") || "none");
    for (const [label, keys] of [["Eligible", proof.eligible], ["After identity links", proof.merged],
      ["After propagation", proof.reduced], ["Proven possible", proof.witnessed],
      ["Still untested", proof.unproven]]) {
      if (keys.length || label !== "Still untested") show(label, keys.join(", ") || "none");
    }
    show("Component", `${proof.variables} identity variables · ${proof.edges} distinctions · ${proof.cyclic} in residual cores`);
    show("Work", `${proof.checks} compatibility checks · ${proof.branches} branches · depth ${proof.depth}`);
    if (proof.limit) show("Limit reached", `${proof.limit} (${proof.limit_value})`);
    card.append(details);
  }

  // The distance track. Candidates sit at their measured distance from the origo — so
  // under the constant metric, where every candidate is equidistant, they all collapse
  // onto the origin. That collapse IS the thesis: with nothing to rank by, "more than
  // one" can only mean "ambiguous".
  const survivors = obs.candidates.filter((c) => !c.eliminated_by);
  const dists = survivors.map((c) => c.distance ?? 0);
  const maxD = Math.max(0, ...dists);
  const flat = survivors.length > 1 && maxD === 0;

  const track = el("div", "track");
  track.append(el("div", "track-origin", "▲"));
  const lane = el("div", "lane");
  for (const c of obs.candidates) {
    const pill = el("span", `cand ${DIM_CLASS[c.dimension] || ""}`);
    pill.append(el("span", "cand-key", c.key));
    if (c.eliminated_by) {
      pill.classList.add("out");
      pill.append(el("span", "cand-meta", FILTER_GLOSS[c.eliminated_by] || c.eliminated_by));
    } else {
      pill.append(el("span", "cand-meta mono", `d=${c.distance ?? "—"}`));
      if (maxD > 0) pill.style.marginLeft = `${(c.distance / maxD) * 60}%`;
    }
    participantDetails(pill, c);
    if (c.binding_block) {
      pill.append(el("span", "cand-meta", DECLINE_GLOSS[c.binding_block] || c.binding_block));
    }
    if (c.span === null) {
      // A bare measure/entity string. It has no position in the text, and we refuse to
      // invent one — the site that produced it threw the position away (or never had it).
      pill.classList.add("unanchored");
      pill.title = "no span — this site's candidates are bare strings, not units";
    }
    lane.append(crossLink(pill, c.data_uid));
  }
  if (!obs.candidates.length) lane.append(el("span", "dim", "no candidates in scope"));
  track.append(lane);
  card.append(track);

  if (flat) {
    card.append(el("div", "flat-note",
      `${survivors.length} equally near candidates. The evidence does not select one.`));
  }

  const out = el("div", "res-out");
  if (obs.outcome === "bound") {
    out.classList.add("ok");
    out.append(el("span", "verdict", "BOUND"));
    out.append(el("span", "mono", obs.winner));
    out.append(el("span", "dim", `(${obs.arbitration})`));
  } else {
    out.classList.add("no");
    out.append(el("span", "verdict", "DECLINE"));
    out.append(el("span", "mono", obs.reason || "—"));
    out.append(el("span", "dim", DECLINE_GLOSS[obs.reason] || ""));
  }
  card.append(out);
  return card;
}

const FILTER_GLOSS = {
  "filter:reflexive-anchor": "reflexive does not match the subject’s role",
  "filter:reference-form": "incompatible reference forms or number",
  "filter:distinct-participants": "already occupies the other role",
  "filter:no-compatible-assignment": "no compatible assignment of the linked participants",
  "filter:outside-nearest-assumption": "outside the nearest assumption",
  "filter:assignment-limit": "participant search incomplete",
};

const DECLINE_GLOSS = {
  "repeated-introduction": "another individual was introduced with the same description",
  "unlicensed-person-role": "possible participant · this role alone cannot establish a personal reference",
  "assignment-limit": "the search stopped before this identity could be established",
  "tie": "two or more candidates, none strictly nearer — ambiguity declines",
  "no-candidates": "nothing in scope to bind to",
  "filtered-out": "every candidate removed by a precision filter",
  "dimension-mismatch":
    "candidates existed, but none of the right KIND — cross-dimension pollution",
};

function renderField(t) {
  const box = $("field");
  box.replaceChildren();
  const d = t.deixis;
  if (!d) return;
  const f = d.field;

  const note = el("details", "academic-note");
  note.append(
    el("summary", "", "Why are degenerate deictic axes shown without coordinates?"),
    el("p", "", "Rulekit's epistemic honesty rule renders ungrounded axes as absences rather than plotting synthetic coordinates. Only explicitly declared temporal or discourse relations appear on an ordered track."),
  );
  box.append(note);

  const sources = new Map();
  const spineWrap = el("div", "axis");
  spineWrap.append(el("div", "axis-name", "NARRATIVE"));
  const spine = el("div", "spine");
  for (const n of f.narrative) {
    const node = el("div", `snode${n.is_question ? " ask" : ""}`);
    node.append(el("span", "snode-id mono", n.is_question ? "ASK" : `s${n.sentence}`));
    node.append(el("span", "snode-text", n.text));
    node.tabIndex = -1;
    sources.set(n.sentence, node);
    spine.append(node);
  }
  spineWrap.append(spine);
  box.append(spineWrap);
  if (t.question_status) box.append(el("p", "dim", questionStatusText(t.question_status)));
  if (t.question_frame) {
    const frame = t.question_frame;
    const panel = el("div", "axis");
    panel.append(el("div", "axis-name", "QUESTION EVIDENCE"));
    panel.append(el("p", "", frame.original), el("p", "mono", frame.ask + " · " + frame.core));
    for (const c of frame.clauses) {
      const links = Object.values(c.bindings || {})
        .filter(b => b.references?.length)
        .map(b => b.surface + " → " + b.references.join(", "));
      const borrowed = Object.entries(c.borrowed || {})
        .map(([slot, b]) => slot + " from question · " + b.surface);
      const detail = el("details", "academic-note");
      detail.append(el("summary", "", [c.status, c.role, c.kind, c.text].filter(Boolean).join(" · ")),
        el("p", "mono", c.reader + " · s" + c.sentence + " · " + c.span.join("–")),
        el("pre", "mono", JSON.stringify({fields: c.fields, bindings: c.bindings, borrowed: c.borrowed}, null, 2)));
      if (links.length || borrowed.length) {
        panel.append(el("p", "mono", [...links, ...borrowed].join(" · ")));
      }
      panel.append(detail);
    }
    if (frame.failure) panel.append(el("p", "error", frame.failure));
    box.append(panel);
  }

  function evidence(row, dimension, text, detail) {
    const source = sources.get(row.sentence);
    const pill = el("button", "cand field-source " + dimension);
    pill.type = "button";
    pill.append(el("span", "cand-key", text));
    pill.append(el("span", "cand-meta mono",
      [detail, row.assumed && "conditional", "s" + row.sentence].filter(Boolean).join(" · ")));
    if (source) {
      pill.title = source.querySelector(".snode-text").textContent;
      pill.addEventListener("click", () => {
        for (const n of sources.values()) n.classList.toggle("selected", n === source);
        source.focus();
      });
    }
    return pill;
  }
  function relation(row, dimension) {
    if (row.role === "participant-group" || row.role === "group-scope") {
      const statement = [row.subject, row.polarity === false && "not", row.relation, row.value, row.object]
        .filter(part => part || part === 0).join(" ");
      const size = row.cardinality && `${row.cardinality} participants`;
      return evidence(row, dimension, statement,
        [row.distribution, row.allocation, size, row.quantifier, row.origin, row.perspective,
          row.site && [row.site_relation, row.site].filter(Boolean).join(" "), row.anchor,
          row.antecedent && `refers to ${row.antecedent}`, row.completeness && `retention ${row.completeness}`, row.source_event && `from ${row.source_event}`]
          .filter(Boolean).join(" · "));
    }
    if (row.role === "class-scope") {
      const statement = [row.subject, row.polarity === false && "not", row.genericity,
        row.predicate_polarity === false && "not", row.relation].filter(Boolean).join(" ");
      return evidence(row, dimension, statement, row.object);
    }
    if (row.role === "class-location" || row.role === "predicate-location") {
      const subject = row.role === "class-location" ? row.subject : row.activity;
      return evidence(row, dimension, subject, [row.role, row.scope].join(" · "));
    }
    if (row.role === "activity-restriction") {
      return evidence(row, dimension, [row.subject, row.polarity === false && "not", row.activity]
        .filter(Boolean).join(" "), row.scope);
    }
    const owner = row.reference?.resolved && row.reference.owner;
    const object = owner?.resolved ? [owner.head, row.object].join(" · ") : row.object;
    const label = [row.subject, row.polarity === false && "not", row.relation,
      row.indefinite && "a", row.value, object].filter(part => part || part === 0).join(" ");
    return evidence(row, dimension, label, row.role);
  }

  const person = el("div", "axis");
  person.append(el("div", "axis-name d-person", "PERSON"));
  const prow = el("div", "axis-row");
  for (const c of f.person.candidates) {
    const pill = el("span", "cand d-person");
    pill.append(el("span", "cand-key", c.surface));
    pill.append(el("span", "cand-meta mono", `s${c.sentence}·t${c.span[0]}`));
    participantDetails(pill, c);
    prow.append(crossLink(pill, c.data_uid));
  }
  if (!f.person.candidates.length) prow.append(el("span", "dim", "no personal mentions"));
  person.append(prow);
  box.append(person);

  if (f.discourse.collections?.length) {
    const collections = el("div", "axis");
    collections.append(el("div", "axis-name d-discourse", "COLLECTIONS"));
    const row = el("div", "axis-row");
    for (const item of f.discourse.collections) row.append(collectionCard(item));
    collections.append(row);
    box.append(collections);
  }

  // Number evidence has unit links. Measures and entities below have sentence bands.
  const disc = el("div", "axis");
  disc.append(el("div", "axis-name d-discourse", "DISCOURSE"));
  const drow = el("div", "axis-row");
  for (const item of f.discourse.nominal_numbers || []) drow.append(nominalNumberCard(item));
  for (const [label, items] of [["measure", f.discourse.measures], ["entity", f.discourse.entities]]) {
    for (const b of items) {
      const pill = el("span", "cand d-discourse unanchored");
      pill.append(el("span", "cand-key", b.key));
      pill.append(el("span", "cand-meta mono", b.sentences.map((s) => `s${s}`).join(",")));
      pill.title = `${label} — a bare string. Its only coordinate is the sentence its facts came from: a band, not a position.`;
      drow.append(pill);
    }
  }
  for (const group of f.discourse.groups || []) {
    if (group.fraction == null) {
      drow.append(relation(group, "d-discourse"));
      continue;
    }
    const share = Number((100 * group.fraction).toFixed(4));
    const state = group.visibility ? (group.visibility > 0 ? "visible" : "not visible") : "";
    const descriptor = state && !group.boundary ? "" : group.object;
    drow.append(evidence(group, "d-discourse",
      [share + "% " + group.subject, descriptor, state].filter(Boolean).join(" · "),
      [group.role, group.observer].filter(Boolean).join(" · ")));
  }
  for (const assumption of f.discourse.assumptions || []) {
    drow.append(el("span", "axis-note", assumption.origin + " · " + assumption.description));
    for (const row of assumption.scope.sources) {
      drow.append(evidence(row, "d-discourse", inferenceSourceLabel(row), row.kind));
    }
  }
  if (!drow.children.length) drow.append(el("span", "dim", "no measures or entities"));
  disc.append(drow);
  box.append(disc);

  // --- TIME: only declared relative offsets receive positions. ---
  const hasTime = f.time.ordered || f.time.periods?.length;
  const time = el("div", `axis${hasTime ? "" : " degenerate"}`);
  time.append(el("div", "axis-name d-time", "TIME"));
  const trow = el("div", "axis-row");
  const calendar = f.time.calendar;
  if (calendar) {
    const anchors = calendar.sentences.map(i => t.sentences[i].text);
    const weekdays = (calendar.weekday_options || []).map(i => calendar.weekday_names?.[i] || i);
    const origin = [calendar.conflict && "Conflicting " + (calendar.conflicts || ["dates"]).join(", "),
      calendar.date, ...anchors, !calendar.conflict && weekdays.length > 0 && "Possible weekdays " + weekdays.join(", ")];
    trow.append(el("span", "cand d-time", origin.filter(Boolean).join(" · ")));
    for (const choice of calendar.confirmations || []) {
      trow.append(el("span", "cand d-time", choice.question + " · " + choice.label));
    }
    for (const decision of calendar.decisions || []) {
      const where = decision.event || "Sentence " + (decision.sentence + 1);
      trow.append(el("span", "cand d-time", [where, decision.observed || "unknown time",
        decision.relation, decision.requested, decision.decision].join(" · ")));
    }
  }
  for (const event of f.time.events || []) {
    const object = event.object ? " → " + event.object : "";
    trow.append(evidence(event, "d-time", event.entity + " · " + event.verb + object,
      event.marker + " · " + (event.offset >= 0 ? "+" : "") + event.offset));
  }
  const byEvent = new Map((f.time.events || []).map(e => [e.event, e]));
  for (const edge of f.time.before || []) {
    const earlier = byEvent.get(edge.earlier);
    const later = byEvent.get(edge.later);
    if (!earlier || !later) continue;
    const label = e => [e.entity, e.verb, e.marker].join(" · ");
    const pair = el("span", "field-order");
    pair.append(evidence(earlier, "d-time", label(earlier), "earlier"),
      el("span", "dim", "before"), evidence(later, "d-time", label(later), "later"));
    trow.append(pair);
  }
  for (const period of f.time.periods || []) {
    if (period.temporal) {
      const { period: window, weekday, part, antecedent, origin } = period.temporal;
      const relative = window && window.unit + " " + (window.offset > 0 ? "+" : "") + window.offset;
      const order = period.source_time_relation;
      const link = order && order !== "unknown" && period.source_event &&
        [period.source_event, order, period.event].join(" ");
      trow.append(evidence(period, "d-time",
        [period.subject, period.relation, period.object].filter(Boolean).join(" · "),
        [relative, weekday, part, origin, antecedent && "from " + antecedent, link].filter(Boolean).join(" · ")));
    } else if (period.role === "purchase-purpose") {
      trow.append(evidence(period, "d-time", `${titleAnswerEntity(period.subject)} · intends to buy ${period.object}`,
        purchaseTiming(period.basis)));
    } else if (period.role === "purchase-expense") {
      const label = [titleAnswerEntity(period.subject), period.object, period.item].filter(Boolean).join(" · ");
      trow.append(evidence(period, "d-time", label,
        period.deduction == null ? "Separate payment" : "Deducted from the cash decrease"));
    } else if (period.role === "purchase-cash-opening" || period.role === "purchase-cash-closing") {
      trow.append(evidence(period, "d-time", `${period.relation} · ${period.object}`,
        (period.role === "purchase-cash-opening" ? "Opening cash" : "Closing cash") + " · " + titleAnswerEntity(period.subject)));
    } else if (period.role === "recurrence") {
      trow.append(evidence(period, "d-time", `${period.value} ${period.surface} per ${period.period}`,
        `Recurrence · ${titleAnswerEntity(period.subject)}`));
    } else if (period.role === "activity-duration") {
      trow.append(evidence(period, "d-time", `${period.duration} ${period.surface}`,
        `Activity duration · ${titleAnswerEntity(period.subject)}`));
    } else if (period.role === "comparison-standard-duration") {
      trow.append(evidence(period, "d-time",
        [period.subject, period.relation, period.measure, period.object].filter(Boolean).join(" · "),
        "duration of standard for " + period.compared));
    } else trow.append(relation(period, "d-time"));
  }
  for (const selection of f.time.selections || []) {
    trow.append(evidence(selection, "d-time", selectionLabel(selection.scope), "Question scope"));
    trow.append(el("span", "axis-note", "Assumption · " + selection.description));
  }
  for (const label of f.time.labels) {
    const pill = el("span", "cand d-time unanchored floating");
    pill.append(el("span", "cand-key", label));
    pill.title = "opaque quantity-time label — equality only";
    trow.append(pill);
  }
  if (!trow.children.length) trow.append(el("span", "dim", "no time coordinates in this document"));
  time.append(trow);
  time.append(el("div", "axis-note", `${hasTime ? "✓" : "⚠"} ${f.time.note}`));
  box.append(time);

  const loci = f.place.loci || [];
  const place = el("div", loci.length ? "axis" : "axis degenerate");
  place.append(el("div", "axis-name d-place", "PLACE"));
  const lrow = el("div", "axis-row");
  for (const loc of loci) lrow.append(relation(loc, "d-place"));
  place.append(lrow, el("div", "axis-note", f.place.note));
  box.append(place);

  if (f.selection?.counts.length || f.selection?.failure) {
    const selection = el("div", "axis");
    selection.append(el("div", "axis-name", "EVENT COUNTS"));
    const row = el("div", "axis-row");
    for (const count of f.selection.counts) {
      const label = [count.entity, count.verb, count.value + " " + count.measure,
        ...count.places, ...count.times].filter(Boolean).join(" · ");
      const assumption = count.assumption && "assumes " + count.assumption.replaceAll("-", " ");
      const detail = [count.outcome, count.reason, assumption].filter(Boolean).join(" · ");
      row.append(evidence(count, count.outcome || "", label, detail));
    }
    selection.append(row);
    if (f.selection.failure) selection.append(el("div", "axis-note", f.selection.failure));
    box.append(selection);
  }

  // --- the resolutions ---
  const res = el("div", "resolutions");
  res.append(el("div", "pane-title", `Resolutions (${d.observations.length})`));
  if (!d.observations.length) {
    res.append(el("div", "dim",
      "No reference arbitration was recorded. Explicit statements can supply evidence directly."));
  }
  for (const obs of d.observations) res.append(renderResolution(obs));
  box.append(res);
}

const ANALYZE_VIEWS = new Set(["reading", "proof", "nearmiss", "perturb", "semantic", "field"]);

function analyzeVisualCallbacks() {
  return {
    openSource: (source) => navigateToEditorSource(source),
    openNearMiss: (sentenceIndex) => {
      setView("nearmiss");
      window.RulekitAnalyzeViews?.focusNearMissSentence?.(sentenceIndex);
    },
    openBlueprint: (opts) => openRuleBlueprintInExplore(opts),
    openBlueprintDrawer: (opts) => openRuleBlueprintInExplore(opts),
    exportSvg: (title, content, filename) => openExportModal(title, content, filename),
    analyzeVariant: (text) => {
      $("trace-input").value = text;
      setView("reading");
      runTrace();
    },
  };
}

function renderAnalyzeVisuals(t = state.trace) {
  const views = window.RulekitAnalyzeViews;
  if (!views) return;
  const cb = analyzeVisualCallbacks();
  const spanBox = $("reading-span-chart");
  if (spanBox) views.renderSpanChart(spanBox, t, cb);
  const dagBox = $("proof-dag-panel");
  if (dagBox) views.renderProvenanceDag(dagBox, t, cb);
  const nmBox = $("nearmiss");
  if (nmBox && views.renderNearMiss) views.renderNearMiss(nmBox, t, cb);
  const ptBox = $("perturb");
  if (ptBox && views.renderWordSwap) views.renderWordSwap(ptBox, t, cb);
}

function setReadingMode(mode) {
  const next = mode === "spans" ? "spans" : "decisions";
  state.readingMode = next;
  $("reading-mode-decisions")?.classList.toggle("on", next === "decisions");
  $("reading-mode-decisions")?.setAttribute("aria-pressed", String(next === "decisions"));
  $("reading-mode-spans")?.classList.toggle("on", next === "spans");
  $("reading-mode-spans")?.setAttribute("aria-pressed", String(next === "spans"));
  $("reading-decisions-cols")?.classList.toggle("hidden", next !== "decisions");
  $("reading-span-chart")?.classList.toggle("hidden", next !== "spans");
  if (next === "spans") renderAnalyzeVisuals(state.trace);
}

function setProofMode(mode) {
  const next = mode === "dag" ? "dag" : "steps";
  state.proofMode = next;
  $("proof-mode-steps")?.classList.toggle("on", next === "steps");
  $("proof-mode-steps")?.setAttribute("aria-pressed", String(next === "steps"));
  $("proof-mode-dag")?.classList.toggle("on", next === "dag");
  $("proof-mode-dag")?.setAttribute("aria-pressed", String(next === "dag"));
  $("proof-steps-panel")?.classList.toggle("hidden", next !== "steps");
  $("proof-dag-panel")?.classList.toggle("hidden", next !== "dag");
  if (next === "dag") renderAnalyzeVisuals(state.trace);
}

function updateExploreBackButton() {
  const btn = $("explore-back-analyze");
  if (!btn) return;
  const ret = state.returnToAnalyze;
  if (!ret) {
    btn.classList.add("hidden");
    return;
  }
  const labelMap = {
    reading: ret.readingMode === "spans" ? "Span Chart" : "Reading Trace",
    proof: ret.proofMode === "dag" ? "Provenance DAG" : "Proof & Summary",
    nearmiss: "Near-Miss",
    perturb: "What-If Probe",
    semantic: "Semantic Field",
    field: "Deictic Field",
  };
  btn.textContent = `← Back to ${labelMap[ret.view] || "Analyze"}`;
  btn.classList.remove("hidden");
}

function openRuleBlueprintInExplore(opts) {
  state.returnToAnalyze = {
    view: state.lastAnalyzeView || "reading",
    readingMode: state.readingMode || "decisions",
    proofMode: state.proofMode || "steps",
  };
  updateExploreBackButton();
  setView("explore");
  window.RulekitExplore?.openRuleBlueprint?.(opts.ruleId, {
    askForm: opts.askForm || null,
    liveContext: {
      text: $("trace-input")?.value?.trim() || opts.sentenceText || "",
      sentenceIndex: opts.sentenceIndex ?? 0,
      sentenceText: opts.sentenceText || "",
      status: opts.status || "matched",
      precomputedSpecimen: opts.specimen || null,
    },
  });
}

function returnToAnalyzeFromExplore() {
  const ret = state.returnToAnalyze;
  state.returnToAnalyze = null;
  updateExploreBackButton();
  if (!ret) {
    setView(state.lastAnalyzeView || "reading");
    return;
  }
  setView(ret.view || "reading");
  if (ret.view === "reading" && ret.readingMode) setReadingMode(ret.readingMode);
  if (ret.view === "proof" && ret.proofMode) setProofMode(ret.proofMode);
}

function setView(which) {
  for (const view of ["reading", "generate", "reviews", "explore", "author", "semantic", "field", "proof", "nearmiss", "perturb"]) {
    $(view)?.classList.toggle("hidden", which !== view);
    $(`view-${view}`)?.classList.toggle("on", which === view);
  }
  const isAnalyze = ANALYZE_VIEWS.has(which);
  if (isAnalyze) state.lastAnalyzeView = which;
  if (which !== "explore") {
    state.returnToAnalyze = null;
    updateExploreBackButton();
  }
  $("ws-analyze-btn")?.classList.toggle("on", isAnalyze);
  document.body.classList.toggle("generate-mode", which === "generate");
  document.body.classList.toggle("reviews-mode", which === "reviews");
  document.body.classList.toggle("explore-mode", which === "explore");
  document.body.classList.toggle("author-mode", which === "author");
  if (which === "explore") window.RulekitExplore?.activate();
  if (which === "author") window.RulekitAuthor?.activate();
  if (which === "reviews") loadReviews();
  else {
    clearTimeout(state.reviewTimer);
    state.reviewRequest++;
  }
  if (which === "generate") loadGenerationPane();
  if (which === "nearmiss" || which === "perturb") renderAnalyzeVisuals(state.trace);
}

function setGenerateTab(tab) {
  const next = tab === "ask" ? "ask" : "premise";
  state.generateTab = next;
  $("gen-tab-premise")?.classList.toggle("on", next === "premise");
  $("gen-tab-premise")?.setAttribute("aria-selected", String(next === "premise"));
  $("gen-tab-ask")?.classList.toggle("on", next === "ask");
  $("gen-tab-ask")?.setAttribute("aria-selected", String(next === "ask"));
  $("gen-panel-premise")?.classList.toggle("hidden", next !== "premise");
  $("gen-panel-ask")?.classList.toggle("hidden", next !== "ask");
}

function setTheme(theme, { persist = true } = {}) {
  const next = theme === "dark" ? "dark" : "paper";
  document.documentElement.dataset.theme = next;
  if (persist) {
    try { localStorage.setItem("rulekit.ui.theme", next); } catch {}
  }
  $("theme-paper")?.classList.toggle("on", next === "paper");
  $("theme-paper")?.setAttribute("aria-pressed", String(next === "paper"));
  $("theme-dark")?.classList.toggle("on", next === "dark");
  $("theme-dark")?.setAttribute("aria-pressed", String(next === "dark"));
  window.dispatchEvent(new CustomEvent("rulekit:themechange", { detail: { theme: next } }));
}

function setDensity(density, { persist = true } = {}) {
  const next = ["compact", "standard", "presentation"].includes(density) ? density : "standard";
  document.documentElement.dataset.density = next;
  if (persist) {
    try { localStorage.setItem("rulekit.ui.density", next); } catch {}
  }
  const sel = $("density-select");
  if (sel && sel.value !== next) sel.value = next;
}

function setSidebarOpen(open, { persist = true } = {}) {
  state.sidebarOpen = Boolean(open);
  document.body.classList.toggle("editor-collapsed", !state.sidebarOpen);
  const btn = $("sidebar-toggle");
  if (btn) {
    btn.classList.toggle("on", state.sidebarOpen);
    btn.setAttribute("aria-pressed", String(state.sidebarOpen));
  }
  if (persist) {
    try { localStorage.setItem("rulekit.ui.editorOpen", String(state.sidebarOpen)); } catch {}
  }
  if (state.sidebarOpen) window.RulekitEditor?.refresh();
}

/* ---------- review history ----------

   Edits and deletes POST corrections to the append-only ledger, so every
   mutation here is a round trip: we never patch the local array and hope it
   matches disk. `supersedes` on a record means it is itself a correction. */

const VERDICTS = ["valid", "invalid", "unclear"];
// worst-first, so sorting by verdict groups what still needs attention
const VERDICT_RANK = { invalid: 0, unclear: 1, valid: 2 };

async function loadReviews() {
  clearTimeout(state.reviewTimer);
  const request = ++state.reviewRequest;
  state.reviewLoading = true;
  state.reviewChecking = false;
  state.reviewError = "";
  state.reviews = [];
  state.reviewTotal = 0;
  state.reviewEvidence = {};
  state.reviewMetrics = null;
  state.recordedCoverage = null;
  renderReviews();
  const query = new URLSearchParams({
    limit: String(state.reviewLimit),
    offset: String(state.reviewOffset),
    view: state.reviewView,
  });

  async function poll() {
    if (request !== state.reviewRequest) return;
    const initial = !query.has("since");
    try {
      const data = await api("GET", `/api/generation/review-panel?${query}`);
      if (request !== state.reviewRequest) return;
      if (data.detail || typeof data.ready !== "boolean") {
        throw new Error(data.detail === "Not Found" ? "Restart Designer to load the updated Reviews panel." :
          data.detail || "Unexpected review response");
      }
      state.reviewLoading = false;
      state.reviewChecking = !data.ready && !data.error;
      state.reviewError = data.error ? `Current checks failed. ${data.error}` : "";
      state.reviewMetrics = data.metrics || null;
      if (data.page) {
        state.reviews = data.page.reviews;
        state.reviewTotal = data.page.total;
      }
      if (data.recorded) state.recordedCoverage = data.recorded;
      if (data.coverage) {
        state.reviewEvidence = data.coverage;
        state.recordedCoverage = null;
      }
      if (state.reviewChecking) {
        const prefix = state.reviewView === "attention" && !state.reviewTotal
          ? "No issues found so far." : "Showing saved reviews.";
        const progress = data.total && data.completed < data.total
          ? `Checking current rules · ${data.completed.toLocaleString()} of ${data.total.toLocaleString()}`
          : data.total ? "Preparing coverage…" : "Preparing checks…";
        state.reviewProgress = `${prefix} ${progress}`;
        query.set("since", data.token);
        state.reviewTimer = setTimeout(poll, initial ? 350 : 1000);
      }
      // A progress tick must not collapse cards, move focus or discard edits.
      if (!data.page && !data.recorded && state.reviewChecking) {
        const progress = $("review-progress");
        if (progress) progress.textContent = state.reviewProgress;
        return;
      }
    } catch (error) {
      if (request !== state.reviewRequest) return;
      state.reviewLoading = state.reviewChecking = false;
      state.reviewError = `Could not refresh reviews. ${error.message}`;
    }
    if (initial || (!state.editingReview && !state.resolvingReview)) {
      const focused = document.activeElement?.id === "review-search";
      renderReviews();
      if (focused) $("review-search")?.focus();
    }
  }
  await poll();
}

function setReviewView(view) {
  state.reviewView = view;
  state.reviewOffset = 0;
  state.editingReview = null;
  state.resolvingReview = null;
  loadReviews();
}

function sortedReviews() {
  const { key, dir } = state.reviewSort;
  const sign = dir === "asc" ? 1 : -1;
  const of = (r) =>
    key === "verdict" ? VERDICT_RANK[r.verdict] ?? 9
    : key === "target_rule" ? r.target_rule || r.ask_scenario?.target_ask || ""
    : r.timestamp;
  return [...state.reviews].sort((a, b) => {
    const x = of(a), y = of(b);
    return x < y ? -sign : x > y ? sign : 0;
  });
}

function sortHeader(label, key) {
  const { key: active, dir } = state.reviewSort;
  const node = el("th", `rv-sort${active === key ? " on" : ""}`,
                  `${label}${active === key ? (dir === "asc" ? " ▲" : " ▼") : ""}`);
  node.onclick = () => {
    state.reviewSort = active === key
      ? { key, dir: dir === "asc" ? "desc" : "asc" }
      : { key, dir: key === "timestamp" ? "desc" : "asc" };
    renderReviews();
  };
  return node;
}

function reviewTiming(metrics) {
  const panel = el("details", "rv-timing");
  const seconds = n => `${n.toFixed(2)}s`;
  const wall = metrics.total_s ?? metrics.checked_s;
  panel.append(el("summary", "dim", `Review timing · ${seconds(wall)} · ${metrics.hits} reused · ${metrics.misses} checked`));
  const stages = [["History", metrics.history_s], ["Queue preparation", metrics.prepare_s],
    ["Replay", metrics.replay_s],
    ["Premise availability", metrics.premise_availability_s],
    ["Ask availability", metrics.ask_availability_s], ["Report", metrics.report_s]];
  panel.append(el("p", "dim", stages.filter(([, n]) => n != null)
    .map(([label, n]) => `${label} ${seconds(n)}`).join(" · ")));
  for (const kind of ["premise", "ask"]) {
    if (metrics.replays[kind]) panel.append(el("p", "dim",
      `${metrics.replays[kind]} ${kind} replays · ${seconds(metrics.worker_s[kind])} across workers`));
  }
  const controls = Object.entries(metrics.controls).map(([kind, count]) =>
    `${kind.replaceAll("_", " ")} ${count}`);
  if (controls.length) panel.append(el("p", "dim", controls.join(" · ")));
  panel.append(el("p", "dim",
    `Refresh reason · ${metrics.refresh} · ${metrics.invalidated || 0} invalidated. Stages may overlap.`));
  return panel;
}

function renderReviews() {
  const box = $("reviews");
  box.replaceChildren();
  const head = el("div", "rv-head");
  head.append(el("div", "pane-title", "Review evidence"));
  box.append(head);

  const views = el("div", "rv-views");
  for (const [value, label] of [
    ["attention", "Needs attention"],
    ["validated", "Validated coverage"],
    ["archive", "Evidence archive"],
  ]) {
    const button = el("button", state.reviewView === value ? "on" : "", label);
    button.onclick = () => setReviewView(value);
    views.append(button);
  }
  box.append(views);
  box.append(el("p", "dim", state.reviewView === "validated"
    ? "Validation covers the reviewed variations shown. Expand a rule to inspect its examples, scope and archived issues."
    : "VALID is your verdict. Attention reasons track issues separately. Retest a saved example or mark an issue resolved."));
  if (state.reviewLoading || state.reviewChecking || state.reviewError) {
    const message = el("div", "rv-empty", state.reviewError ||
      (state.reviewLoading ? "Loading reviews…" : state.reviewProgress));
    message.id = "review-progress";
    message.setAttribute("role", "status");
    box.append(message);
    if (state.reviewLoading) return;
    if (state.reviewError) {
      const retry = el("button", "", "Retry checks");
      retry.onclick = loadReviews;
      box.append(retry);
      if (state.reviewView === "validated" && !state.recordedCoverage) return;
    }
  }

  if (state.reviewMetrics) box.append(reviewTiming(state.reviewMetrics));
  if (state.reviewView === "validated") {
    renderValidatedCoverage(box);
    return;
  }

  if (!state.reviews.length) {
    if (!state.reviewChecking && !state.reviewError) box.append(el("div", "rv-empty",
      state.reviewView === "attention"
        ? "No unresolved invalid, unclear, or regressed reviews need attention."
        : "No reviews recorded for this project yet."));
    return;
  }

  const table = el("table", "rv-table");
  const thead = el("thead");
  const hrow = el("tr");
  hrow.append(sortHeader("Verdict", "verdict"));
  hrow.append(sortHeader("Recorded", "timestamp"));
  hrow.append(sortHeader("Target", "target_rule"));
  hrow.append(el("th", "", "Sentence"));
  hrow.append(el("th", "", "Note"));
  hrow.append(el("th", "", ""));
  thead.append(hrow);
  table.append(thead);

  const body = el("tbody");
  for (const r of sortedReviews()) {
    body.append(
      state.editingReview === r.id ? reviewEditRow(r) : reviewRow(r)
    );
  }
  table.append(body);
  box.append(table);
  if (state.reviewTotal > state.reviewLimit || state.reviewOffset) {
    renderReviewPager(box);
  }
}

function renderValidatedCoverage(box) {
  const recorded = state.recordedCoverage;
  const data = state.reviewEvidence;
  if (!recorded && (!data.premise_coverage || !data.ask_coverage)) {
    box.append(el("p", "rv-empty", "This Designer server predates rule-level coverage. Restart Designer to load the updated report."));
    return;
  }
  const tabs = el("div", "rv-views");
  const content = el("div");
  box.append(tabs, content);
  for (const [kind, label, report, groups] of [
    ["premise", "Premises", data.premise_coverage, data.premise_groups],
    ["ask", "Asks", data.ask_coverage, data.groups],
  ]) {
    const coverage = recorded ? {
      pending: true, rules: recorded[kind], former_rules: [],
      summary: {total: recorded[kind].length, statuses: {}},
    } : report;
    const button = el("button", "", `${label} (${coverage.summary.total})`);
    button.onclick = () => {
      state.coverageKind = kind;
      for (const child of tabs.children) {
        child.className = child === button ? "on" : "";
        child.setAttribute("aria-pressed", String(child === button));
      }
      content.replaceChildren();
      renderRuleCoverage(content, coverage, groups || [], kind);
    };
    tabs.append(button);
  }
  tabs.children[state.coverageKind === "ask" ? 1 : 0].click();
}

function renderRuleCoverage(box, coverage, groups, kind) {
  const {summary, rules, former_rules: former, examples} = coverage;
  const bySignature = new Map(groups.map(group => [group.signature, group]));
  const identifiers = new Set([...rules, ...former].map(rule => rule.id.toLowerCase()));
  const metrics = el("div", "rv-coverage-summary");
  for (const [label, value] of [
    [`compiled ${kind} rules`, summary.total],
    ["rules with passing evidence", summary.with_evidence],
    ["rules never reviewed", summary.never_reviewed],
    ["active variations validated", `${summary.validated_variations} / ${summary.active_variations}`],
    ["archived reviews", summary.archived_reviews],
    ...(summary.checks ? [
      ["question only", summary.checks.surface_only],
      ["answer replayed", summary.checks.answered],
      ["independent expectation", summary.checks.verified],
      ["contrasting examples", summary.checks.contrast],
    ] : []),
  ]) {
    const card = el("div", "rv-metric");
    card.append(el("strong", "", String(value)), el("span", "dim", label));
    metrics.append(card);
  }
  if (!coverage.pending) box.append(metrics);
  const controls = el("div", "rv-filters");
  const search = el("input");
  search.type = "search";
  state.coverageBrowse ??= {};
  const browse = state.coverageBrowse[kind] ??= {query: "", offset: 0, open: new Set()};
  search.id = "review-search";
  search.value = browse.query;
  search.placeholder = "Find a rule or review ID";
  search.setAttribute("aria-label", search.placeholder);
  const status = el("select");
  status.setAttribute("aria-label", "Rule status");
  status.add(new Option("All statuses", ""));
  for (const [key, label] of [
    ["unvalidated", "Unvalidated"], ["partially_validated", "Partially validated"],
    ["validated", "Validated"], ["regressed", "Regressed"],
    ["reader_only", "Reader-only"], ["intentional_diagnostic", "Intentional diagnostic"],
  ]) {
    status.add(new Option(`${label} (${summary.statuses[key] || 0})`, key));
  }
  const evidence = el("select");
  evidence.setAttribute("aria-label", "Review history or generation");
  for (const [value, label] of [
    ["", "All rules"], ["new", "Never reviewed"], ["history", "Has archived reviews"],
    ["supported", "Generation supported"], ["blocked", "Generation unavailable"],
    ...(summary.checks ? [
      ["surface", "Question only"], ["pending", "No answer replayed"],
      ["unchecked", "No independent expectation"], ["contrast", "No contrasting example"],
      ["shared", "Alternate reader gives same answer"],
      ["same_contract", "Same observed query and evidence"],
      ["same_value", "Different reasoning or proof"],
      ["scope_changed", "Different scope or query fields"],
      ["incomplete", "Unresolved fallback obligations"],
      ["conflict", "Conflicting fallback answer"],
    ] : []),
  ]) evidence.add(new Option(label, value));
  const previous = el("button", "", "Previous");
  const next = el("button", "", "Next");
  const count = el("span", "dim");
  count.setAttribute("aria-live", "polite");
  const list = el("div", "rv-coverage-groups");
  const past = el("details", "rv-retired-section");
  const pageSize = 50;
  let start = 0;
  function draw(offset) {
    const query = search.value.trim().toLowerCase();
    browse.query = search.value;
    function matches(rule) {
      if (identifiers.has(query)) return rule.id.toLowerCase() === query;
      if (!query || rule.id.toLowerCase().includes(query)) return true;
      if (coverage.pending) return rule.examples.some(row => row.id.includes(query));
      return rule.signatures.some(sig => Object.keys(bySignature.get(sig).review_statuses)
        .some(id => id.includes(query) || examples[id].resolves?.includes(query) ||
          examples[id].earlier_review_ids?.some(earlier => earlier.includes(query))));
    }
    const filtered = rules.filter(rule =>
      matches(rule) && (!status.value || rule.status === status.value) &&
      (!evidence.value || (evidence.value === "new" && !rule.signatures.length)
        || (evidence.value === "history" && rule.archived_count > 0)
        || (evidence.value === "supported" && rule.supported)
        || (evidence.value === "blocked" && !rule.supported)
        || (evidence.value === "surface" && rule.checks.surface_only)
        || (evidence.value === "pending" && !rule.checks.answered)
        || (evidence.value === "unchecked" && !rule.checks.verified)
        || (evidence.value === "contrast" && !rule.checks.contrast)
        || (evidence.value === "shared" && rule.checks.shared_with.length)
        || rule.checks?.overlap_statuses?.includes(evidence.value)));
    start = offset < filtered.length ? offset : 0;
    browse.offset = coverage.pending ? start : 0;
    previous.disabled = start === 0;
    next.disabled = start + pageSize >= filtered.length;
    count.textContent = filtered.length
      ? `${start + 1}–${Math.min(start + pageSize, filtered.length)} of ${filtered.length}`
      : "No matching compiled rules";
    list.replaceChildren();
    for (const rule of filtered.slice(start, start + pageSize)) {
      const card = coverage.pending ? recordedRuleCard(rule) : coverageRuleCard(rule, bySignature, examples);
      if (coverage.pending) {
        card.ontoggle = () => card.open ? browse.open.add(rule.id) : browse.open.delete(rule.id);
      }
      if (browse.open.has(rule.id)) card.open = true;
      list.append(card);
    }
    const old = former.filter(matches);
    past.hidden = !old.length || !!status.value || !!evidence.value;
    past.replaceChildren(el("summary", "", `Rules outside this registry (${old.length})`));
    for (const rule of old) past.append(coverageRuleCard(rule, bySignature, examples));
  }
  search.oninput = status.onchange = evidence.onchange = () => draw(0);
  previous.onclick = () => draw(Math.max(0, start - pageSize));
  next.onclick = () => draw(start + pageSize);
  controls.append(search);
  if (!coverage.pending) controls.append(status, evidence);
  controls.append(count, previous, next);
  box.append(controls, list, past);
  draw(browse.offset);
  if (!coverage.pending) browse.open.clear();
}

function recordedRuleCard(rule) {
  const card = el("details", "rv-coverage-group pending");
  const title = el("summary");
  const count = rule.examples.length;
  title.append(el("span", "mono", rule.id), el("span", "dim",
    `${count} saved review${count === 1 ? "" : "s"} · awaiting checks`));
  card.append(title);
  for (const example of rule.examples) {
    const labels = [example.id, `recorded ${example.verdict}`, example.status];
    if (example.interpretation) labels.push(example.interpretation);
    if (example.reference_year != null) labels.push(`reference year ${example.reference_year}`);
    card.append(el("p", "rv-coverage-detail dim", labels.join(" · ")),
      el("p", "rv-coverage-detail", example.text));
  }
  return card;
}

function overlapLabel(status) {
  return ({
    same_contract: "Same observed contract",
    same_value: "Same value, different reasoning",
    scope_changed: "Same value, different query scope",
    incomplete: "Incomplete fallback reading",
    conflict: "Conflicting answer",
  })[status] || status;
}

function coverageRuleCard(rule, bySignature, examples) {
  const card = el("details", `rv-coverage-group ${rule.status}`);
  const title = el("summary");
  const labels = [];
  if (rule.generation) labels.push(rule.supported ? rule.generation : `${rule.generation} · generation unavailable`);
  if (rule.active_count) labels.push(`${rule.validated_count}/${rule.active_count} variations validated`);
  if (rule.checks) {
    const checks = rule.checks;
    if (checks.verified) labels.push("Verified · " + checks.sources.join(", "));
    else if (checks.answered) labels.push("Answer replayed");
    else if (checks.surface_only) labels.push("Question only");
    else labels.push("Answer pending");
    if (checks.missing_context) labels.push("Missing context checked");
    if (checks.contrast) labels.push("Contrast checked");
    if (checks.shared_with.length) labels.push("Same value from " + checks.shared_with.join(", "));
    for (const status of checks.overlap_statuses || []) labels.push(overlapLabel(status));
    if (rule.interpretations.length) labels.push(
      checks.verified_choices.length + "/" + rule.interpretations.length + " choices verified");
  }
  if (rule.issue_count) labels.push(`${rule.issue_count} unresolved review${rule.issue_count === 1 ? "" : "s"}`);
  if (!rule.signatures.length) labels.push("Never reviewed");
  if (rule.archived_count) labels.push(`${rule.archived_count} archived`);
  title.append(el("span", "mono", rule.id), coverageStatus(rule.status),
    el("span", "dim", labels.join(" · ")));
  card.append(title);
  card.ontoggle = () => {
    if (!card.open) return;
    card.ontoggle = null;
    const variants = rule.signatures.map(id => bySignature.get(id));
    for (const form of rule.forms || []) {
      card.append(el("p", "rv-coverage-detail dim", [
        generationFormLabel(form), form.id,
        form.validated_reviews ? form.validated_reviews + " passing reviews" : "unvalidated",
      ].join(" · ")));
      for (const path of form.paths || []) {
        card.append(el("div", "rv-coverage-detail dim", generationFormLabel(path) +
          " · Explicit operation checks · " + path.verified_examples));
      }
    }
    if (rule.diagnostic) card.append(el("p", "rv-coverage-detail", rule.diagnostic));
    if (rule.supported_modes) {
      const modes = items => items.map(item => item.replaceAll("_", " ")).join(", ") || "none";
      card.append(el("p", "rv-coverage-detail dim", `Available scenario modes · ${modes(rule.supported_modes)}`));
      if (rule.evidence_strategy) {
        card.append(el("p", "rv-coverage-detail dim",
          "Automatic evidence plan · " + rule.evidence_strategy + " · independent of review status"));
      }
      for (const choice of rule.interpretations) {
        card.append(el("p", "rv-coverage-detail dim", `${choice.id} · ${choice.description} · ${modes(choice.supported_modes)}`));
      }
    }
    for (const blocker of rule.blockers) {
      card.append(el("p", "rv-coverage-detail dim", (rule.supported_modes ? "Standalone · " : "") + blocker));
    }
    renderVariations(card, variants, rule, examples);
  };
  return card;
}

function coverageStatus(status) {
  return el("span", `rv-evidence-status ${status}`, status.replaceAll("_", " "));
}

function renderCoverageExample(box, example, status, rule, group) {
  const section = el("article", "rv-example");
  section.id = `example-${example.id}`;
  section.tabIndex = -1;
  const header = el("div", "rv-example-head");
  header.append(coverageStatus(status), el("span", "dim", [
    example.verdict, example.review_status, example.naturalness,
    example.id === group.canonical_review_id ? "representative example" : "",
  ].filter(Boolean).join(" · ")), el("code", "", example.id));
  section.append(header);
  const scenario = example.scenario;
  const context = scenario?.premises?.length ? scenario.premises : example.context_before || [];
  for (const before of context) section.append(el("p", "dim", before));
  section.append(el("p", "rv-example-text", scenario?.question || example.sentence));
  for (const after of example.context_after || []) section.append(el("p", "dim", after));
  if (scenario) {
    section.append(el("p", "dim", [
      scenario.reference_year && `Reference year ${scenario.reference_year}`,
      scenario.premises?.length > 0 && (scenario.minimal ? "Removal-minimal" : "Minimality unverified"),
      scenario.answer?.kind, scenario.answer?.value,
    ].filter(value => value != null && value !== false && value !== "").join(" · ")));
  }
  if (scenario?.verification) {
    const check = scenario.verification;
    section.append(el("p", "rv-coverage-detail", [
      check.source, check.kind, "Expected " + JSON.stringify(check.expected),
      scenario.interpretation && "Choice " + scenario.interpretation,
      check.premise_rule && check.premise_rule + " · " + check.evidence,
      check.shared_with ? "Recorded same value from " + check.shared_with : "Recorded decline without this ask",
    ].filter(Boolean).join(" · ")));
    for (const [index, item] of (group.alternatives?.[example.id] || []).entries()) {
      section.append(el("p", item.status === "conflict" ? "rv-issues" : "rv-coverage-detail", [
        "Fallback " + (index + 1), item.reader, overlapLabel(item.status),
        "Result " + (item.exact_value || JSON.stringify(item.value)),
        item.differences.length && "Changed " + item.differences.join(", "),
        ...item.deficiencies,
      ].filter(Boolean).join(" · ")));
    }
    for (const text of check.declines) {
      section.append(el("p", "dim", "Expected decline with and without this ask · " + text));
    }
  }
  const bindings = example.target_bindings || example.requested_bindings || {};
  const optional = rule.optional_slots.filter(name => Object.hasOwn(bindings, name));
  if (optional.length) section.append(el("p", "dim", `Optional bindings present · ${optional.join(", ")}`));
  if (example.issues.length) section.append(el("p", "rv-issues", example.issues.join(" · ")));
  const change = group.review_changes[example.id];
  if (change) section.append(el("p", "rv-issues", change));
  if (example.note) section.append(el("p", "", example.note));
  if (example.resolution_note) section.append(el("p", "rv-resolution-note", `Resolution · ${example.resolution_note}`));
  for (const link of example.links || []) {
    const jump = el("button", "rv-example-link", `${link.relation} · ${link.id}`);
    jump.onclick = () => {
      const target = $(`example-${link.id}`);
      if (!target) return;
      const history = target.closest(".rv-retired-section");
      if (history) history.open = true;
      target.focus({preventScroll: true});
      target.scrollIntoView({block: "center"});
    };
    section.append(jump);
  }
  const snapshot = el("details", "rv-snapshot");
  snapshot.append(el("summary", "", "Recorded bindings and evidence"));
  snapshot.ontoggle = () => {
    if (!snapshot.open) return;
    snapshot.ontoggle = null;
    const {target_units, requested_bindings, target_bindings, facts} = example;
    snapshot.append(el("pre", "", JSON.stringify({target_units, requested_bindings, target_bindings, facts, scenario}, null, 2)));
  };
  section.append(snapshot);
  box.append(section);
}

function renderVariations(card, variants, rule, examples) {
  const history = el("details", "rv-retired-section");
  history.append(el("summary", "", `Archived examples (${rule.archived_count})`),
    el("div", "dim", "Retired / superseded coverage shapes and resolved issues are preserved here."));
  const active = variants.filter(group => group.replay_status !== "retired" && group.replay_status !== "archived");
  if (!active.length) card.append(el("p", "rv-coverage-detail dim", "No active review evidence."));
  if (rule.optional_slots.length) card.append(el("p", "rv-coverage-detail dim",
    `Optional slots in the current grammar · ${rule.optional_slots.join(", ")}`));
  for (const group of variants) {
    const entries = Object.entries(group.review_statuses);
    const historical = status => status === "archived" || status === "retired";
    for (const archived of [false, true]) {
      const rows = entries.filter(([, status]) => historical(status) === archived);
      if (!rows.length) continue;
      const block = el("section", "rv-variation");
      const fields = group.binding_fields.join(", ") || "none";
      const title = el("div", "rv-example-head");
      if (!archived) title.append(coverageStatus(group.replay_status));
      const dimensions = group.target_ask
        ? [group.scenario_mode.replaceAll("_", " "), group.interpretation, group.consumer, group.answer_shape].filter(Boolean)
        : [group.generation_mode, `${group.context_before} before · ${group.context_after} after`,
          group.fact_types.join(" + ") || "No recorded facts"];
      title.append(el("strong", "", dimensions.join(" · ")));
      block.append(title, el("div", "mono dim", `Binding fields · ${fields}`));
      if (group.target_ask) {
        block.append(el("div", "mono dim", `Query fields · ${group.query_fields.join(", ") || "none"}`),
          el("div", "mono dim", `Premise rules · ${group.premise_rules.join(", ") || "none"}`));
      }
      if ((!archived || historical(group.replay_status)) && !group.review_changes[group.canonical_review_id]) {
        block.append(el("div", "dim", group.replay_detail));
      }
      for (const [id, status] of rows) {
        renderCoverageExample(block, examples[id], status, rule, group);
      }
      (archived ? history : card).append(block);
    }
  }
  if (rule.archived_count) card.append(history);
}

function renderReviewPager(box) {
  const pager = el("div", "rv-pager");
  const previous = el("button", "", "Previous");
  previous.disabled = state.reviewOffset === 0;
  previous.onclick = () => {
    state.reviewOffset = Math.max(0, state.reviewOffset - state.reviewLimit);
    loadReviews();
  };
  const next = el("button", "", "Next");
  next.disabled = state.reviewOffset + state.reviews.length >= state.reviewTotal;
  next.onclick = () => {
    state.reviewOffset += state.reviewLimit;
    loadReviews();
  };
  const start = state.reviewTotal ? state.reviewOffset + 1 : 0;
  const end = state.reviewOffset + state.reviews.length;
  pager.append(previous, el("span", "dim", `${start}–${end} of ${state.reviewTotal}`), next);
  box.append(pager);
}

function reviewRow(r) {
  const isResolved = r.review_status === "resolved" || Boolean(r.resolves);
  const row = el("tr", `rv-row${isResolved ? " resolved" : ""}`);

  const verdict = el("td");
  verdict.append(el("span", `rv-verdict ${r.verdict}`, r.verdict));
  if (r.supersedes) {
    const tag = el("span", "rv-edited", "edited");
    tag.title = "this verdict supersedes an earlier one, still on disk";
    verdict.append(tag);
  }
  if (isResolved) {
    const tag = el("span", "rv-resolved", "resolved");
    tag.title = r.resolution_note || "the reported issue has been reconciled";
    verdict.append(tag);
  }
  const regression = (r.attention_reasons || []).find(
    (reason) => reason.code === "regressed" && reason.source === "current_replay",
  );
  if (regression) {
    const tag = el("span", "rv-regressed", "regressed");
    tag.title = regression.detail;
    verdict.append(tag);
  }
  row.append(verdict);

  row.append(el("td", "rv-when mono", (r.timestamp || "").replace("T", " ").slice(0, 19)));
  const rule = el("td", "rv-rule mono");
  rule.append(
    document.createTextNode(
      r.target_rule || r.ask_scenario?.target_ask || "No target rule",
    ),
    el("span", "rv-origin", r.origin || "generated"),
    el("span", "rv-origin", r.id),
    el(
      "span",
      "rv-origin",
      (
        r.review_kind === "ask"
          ? r.ask_scenario?.scenario_mode || "ask"
          : r.generation_mode || "strict"
      ).replaceAll("_", " "),
    ),
  );
  row.append(rule);
  row.append(el("td", "rv-sentence", r.ask_scenario?.question || r.sentence));
  const note = el("td", "rv-note");
  note.append(document.createTextNode(r.note || "—"));
  if (r.safety_outcome) note.append(el("div", "rv-structured", generationStatus(r)));
  if (r.updates_review_id) note.append(el("div", "rv-structured mono", `Updated evidence for ${r.updates_review_id}`));
  if (r.replacement_review_id) note.append(el("div", "rv-structured mono", `Replaced by ${r.replacement_review_id}`));
  if (r.resolution_note) note.append(el("div", "rv-structured", `Resolution: ${r.resolution_note}`));
  if (r.attention_reasons?.length) {
    const reasons = el("ul", "rv-attention-reasons");
    reasons.setAttribute("aria-label", isResolved ? "Recorded issue reasons" : "Attention reasons");
    for (const reason of r.attention_reasons) {
      reasons.append(el("li", "", `${reason.source === "current_replay" ? "Current regression" : "Recorded issue"}: ${reason.detail}`));
    }
    note.append(reasons);
  }
  if (state.reviewRetests[r.id]) note.append(reviewRetestPanel(r, state.reviewRetests[r.id]));
  if (state.resolvingReview === r.id) note.append(reviewResolutionForm(r));
  if (r.interpretation) {
    note.append(el("div", "rv-structured", `interpretation: ${r.interpretation}`));
  }
  if (r.suggested_rule) {
    note.append(el("div", "rv-structured", `missing rule: ${r.suggested_rule}`));
  }
  if (r.ask_scenario) {
    note.append(
      el(
        "div",
        "rv-structured",
        `ask scenario: ${r.ask_scenario.answer_shape} · ` +
        `${r.ask_scenario.premises.length} premise(s) · ` +
        `${r.ask_scenario.minimal ? "removal-minimal" : "not proven minimal"}`,
      ),
      el(
        "div",
        "rv-structured mono",
        `query: ${JSON.stringify(r.ask_scenario.query)}`,
      ),
    );
  }
  const judgments = [
    r.interpretation_judgment && r.interpretation_judgment !== "not_reviewed"
      ? `interpretation ${r.interpretation_judgment.replaceAll("_", " ")}` : null,
    r.result_judgment && r.result_judgment !== "not_reviewed"
      ? `result ${r.result_judgment.replaceAll("_", " ")}` : null,
    r.naturalness ? `naturalness ${r.naturalness}` : null,
  ].filter(Boolean);
  if (judgments.length) note.append(el("div", "rv-structured", judgments.join(" · ")));
  if (r.defects?.length) {
    note.append(el("div", "rv-structured",
      `defects: ${r.defects.map((defect) =>
        `${defect.kind.replaceAll("_", " ")} → ` +
        (
          defect.attachment.kind === "sentence"
            ? "whole sentence"
            : `${defect.attachment.kind} ${defect.attachment.index + 1}`
        ) +
        (
          defect.fact
            ? ` (${defect.fact.type} ${JSON.stringify(defect.fact.fields)})`
            : ""
        )).join(" · ")}`));
  }
  if (r.hypotheses?.length) {
    note.append(el("div", "rv-structured",
      `hypotheses: ${r.hypotheses.map((hypothesis) =>
        `${hypothesis.kind.replaceAll("_", " ")} [${hypothesis.status}]`).join(" · ")}`));
  }
  row.append(note);

  const actions = el("td", "rv-actions");
  const open = el("button", "", "Open in reader");
  open.onclick = () => openReviewInReader(r);
  const retest = el("button", "", "Retest saved example");
  retest.onclick = () => retestSavedReview(r, retest);
  actions.append(open, retest);
  if (!isResolved && r.ask_scenario?.answer?.committed && r.verdict === "valid") {
    const inspect = el("button", "", "Check individual premises");
    inspect.onclick = () => inspectReviewedPremises(r, inspect, note);
    actions.append(inspect);
  }
  const origin = r.premise_evidence?.extracted_from;
  if (origin) note.append(el("div", "dim", "Extracted from " + origin.review_id +
    " · sentence " + (origin.sentence_index + 1)));
  if (!isResolved) {
    const resolve = el("button", "", "Mark resolved");
    resolve.onclick = () => { state.resolvingReview = r.id; renderReviews(); };
    actions.append(resolve);
  }
  if (isResolved) {
    const tombstone = el("button", "rv-danger", "Exclude evidence");
    tombstone.title = "Hide this judgment and remove it from validated coverage.";
    tombstone.onclick = () => {
      if (tombstone.dataset.armed) return deleteReview(r);
      tombstone.dataset.armed = "1";
      tombstone.textContent = "Confirm?";
      setTimeout(() => {
        if (!tombstone.isConnected) return;
        delete tombstone.dataset.armed;
        tombstone.textContent = "Exclude evidence";
      }, 4000);
    };
    actions.append(tombstone);
    row.append(actions);
    return row;
  }
  const edit = el("button", "", "Edit");
  edit.onclick = () => { state.editingReview = r.id; renderReviews(); };
  const del = el("button", "rv-danger", "Exclude evidence");
  del.title = "Hide this judgment and remove it from validated coverage.";
  // two-step in place: a modal confirm() would block the page
  del.onclick = () => {
    if (del.dataset.armed) return deleteReview(r);
    del.dataset.armed = "1";
    del.textContent = "Confirm?";
    setTimeout(() => {
      if (!del.isConnected) return;
      delete del.dataset.armed;
      del.textContent = "Exclude evidence";
    }, 4000);
  };
  actions.append(edit, del);
  row.append(actions);
  return row;
}

async function inspectReviewedPremises(r, button, note) {
  const pane = el("div", "rv-workflow-form", "Checking independent readings…");
  note.querySelector(".extraction-results")?.remove();
  pane.classList.add("extraction-results");
  note.append(pane);
  button.disabled = true;
  try {
    const result = await api("POST", "/api/generation/review/" + encodeURIComponent(r.id) + "/premises");
    pane.textContent = result.detail || (result.drafts?.length
      ? "Each candidate requires a separate judgment." : "No independent premise occurrences.");
    for (const draft of result.drafts || []) {
      pane.append(el("div", "mono", draft.rule), el("div", "", draft.sentence));
      if (!draft.candidate) {
        pane.append(el("div", "dim", draft.reason));
        continue;
      }
      const open = el("button", "", "Review independent reading");
      open.onclick = () => {
        $("generation-rule").value = draft.rule;
        updateGenerationRuleState();
        renderGenerationCandidate(draft.candidate);
        setGenerateTab("premise");
        setView("generate");
      };
      pane.append(open);
    }
  } catch (error) {
    pane.textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

function reviewResolutionForm(r) {
  const form = el("div", "rv-workflow-form");
  form.append(el("strong", "", "Close this issue"),
    el("div", "dim", "Resolution preserves the judgment and evidence. It does not validate the example."));
  const note = el("textarea", "rv-edit-note");
  note.maxLength = 4000;
  note.placeholder = "Why can this issue be closed?";
  note.setAttribute("aria-label", "Resolution note");
  const replacement = el("input", "mono");
  replacement.placeholder = "Replacement review ID (optional)";
  replacement.setAttribute("aria-label", replacement.placeholder);
  replacement.maxLength = 128;
  replacement.hidden = !r.target_rule && !r.ask_scenario;
  if (state.reviewRetests[r.id]?.recordedReviewId) {
    const id = state.reviewRetests[r.id].recordedReviewId;
    const useUpdate = el("button", "", `Link update ${id}`);
    useUpdate.onclick = () => { replacement.value = id; };
    if (!replacement.hidden) form.append(useUpdate);
  }
  const save = el("button", "", "Mark resolved");
  save.disabled = true;
  note.oninput = () => { save.disabled = !note.value.trim(); };
  save.onclick = async () => {
    save.disabled = true;
    try {
      const result = await api("POST", `/api/generation/review/${encodeURIComponent(r.id)}/resolve`, {
        note: note.value, replacement_review_id: replacement.value.trim() || undefined,
      });
      if (!result.ok) throw new Error(result.detail || "Resolution rejected");
      state.resolvingReview = null;
      await loadReviews();
      setStatus("Issue resolved; its judgment and evidence remain in the archive.", "ok");
    } catch (error) {
      setStatus(String(error), "err");
      save.disabled = false;
    }
  };
  const cancel = el("button", "", "Cancel");
  cancel.onclick = () => { state.resolvingReview = null; renderReviews(); };
  form.append(note, replacement, save, cancel);
  return form;
}

async function retestSavedReview(r, button) {
  button.disabled = true;
  try {
    const result = await api("POST", `/api/generation/review/${encodeURIComponent(r.id)}/retest`);
    if (result.detail) throw new Error(result.detail);
    state.reviewRetests[r.id] = result;
    renderReviews();
    setStatus("Saved text retested. Review the current evidence before recording a new judgment.", "ok");
  } catch (error) {
    setStatus(String(error), "err");
  } finally {
    button.disabled = false;
  }
}

function appendReaderDiagnostics(panel, current) {
  if (current.context_requirements?.length) {
    panel.append(el("strong", "", "Unresolved references"),
      el("div", "dim", "These need a supported antecedent in the saved text or context. A VALID sentence can still need context."));
    const requirements = el("ul", "rv-attention-reasons");
    for (const requirement of current.context_requirements) {
      requirements.append(el("li", "", `Sentence ${requirement.sentence_index + 1}: “${requirement.surface}” has no resolved antecedent.`));
    }
    panel.append(requirements);
  }
  const grammarDeficiencies = current.grammar_deficiencies ?? current.deficiencies ?? [];
  if (grammarDeficiencies.length) {
    panel.append(el("strong", "", "Grammar deficiencies"));
    const gaps = el("ul", "rv-attention-reasons");
    for (const gap of grammarDeficiencies) gaps.append(el("li", "", gap));
    panel.append(gaps);
  }
}

function reviewRetestPanel(r, retest) {
  const panel = el("section", "rv-retest");
  panel.append(el("strong", "", "Retest of saved example"),
    el("div", "mono dim", `Recorded ${r.registry_fingerprint.slice(0, 12)} → current ${retest.registry_fingerprint.slice(0, 12)}`),
    el("div", "rv-retest-text", retest.current.text || r.sentence));
  if (retest.changes?.length) {
    const differences = el("ul", "rv-attention-reasons");
    for (const change of retest.changes) differences.append(el("li", "", change));
    panel.append(el("strong", "", "Changes since review"), differences);
  }
  appendReaderDiagnostics(panel, retest.current);
  const blockers = el("ul", "rv-attention-reasons");
  for (const reason of retest.validation_blockers) {
    if (!retest.current.deficiencies?.includes(reason)) blockers.append(el("li", "", reason));
  }
  panel.append(blockers.childNodes.length ? blockers
    : el("div", "dim", retest.validation_blockers.length
      ? "Unresolved reader requirements prevent premise validation."
      : "Target checks pass. Inspect the current evidence before making a fresh human judgment."));
  if (r.ask_scenario) panel.append(el("div", "dim", "This judgment covers the ask, query and result. It does not validate the premises."));
  for (const [label, evidence] of [
    ["Recorded evidence", r.premise_evidence || r.ask_scenario || { sentence: r.sentence }],
    ["Current evidence", retest.current],
  ]) {
    const detail = el("details", "rv-evidence-detail");
    detail.append(el("summary", "", label), el("pre", "", JSON.stringify(evidence, null, 2)));
    panel.append(detail);
  }
  panel.append(el("div", "dim", "Recording updated evidence appends a linked judgment. The original issue stays open until you resolve it."));
  if (retest.recordedReviewId) {
    panel.append(el("div", "", `Updated evidence recorded: ${retest.recordedReviewId}`));
    return panel;
  }
  const form = el("div", "rv-workflow-form");
  const select = (label, options) => {
    const wrapper = el("label");
    wrapper.append(el("span", "", label));
    const input = el("select");
    for (const [value, title] of options) {
      const option = el("option", "", title);
      option.value = value;
      input.append(option);
    }
    wrapper.append(input);
    form.append(wrapper);
    return input;
  };
  const verdict = select("New verdict", [["", "Choose a verdict"], ...VERDICTS.map(v => [v, v])]);
  const interpretation = select("Current interpretation", [
    ["not_reviewed", "Not reviewed"], ["correct", "Correct"], ["incorrect", "Incorrect"], ["unclear", "Unclear"],
  ]);
  const result = select("Current facts, answer or decline", [
    ["not_reviewed", "Not reviewed"], ["correct_facts", "Correct facts"], ["correct_answer", "Correct answer"],
    ["correct_decline", "Correct decline"], ["incorrect", "Incorrect"], ["unclear", "Unclear"], ["not_applicable", "Not applicable"],
  ]);
  const naturalness = select("Naturalness", [["", "Not rated"], ["preferred", "Preferred"], ["acceptable", "Acceptable"], ["marginal", "Marginal"]]);
  const note = el("textarea", "rv-edit-note");
  note.maxLength = 4000;
  note.placeholder = "What does the current evidence show?";
  note.setAttribute("aria-label", "Updated evidence note");
  const save = el("button", "primary", "Record updated evidence");
  save.disabled = true;
  const update = () => {
    save.disabled = !verdict.value || interpretation.value === "not_reviewed"
      || result.value === "not_reviewed" || (verdict.value === "valid" && retest.validation_blockers.length > 0);
  };
  for (const control of [verdict, interpretation, result]) control.onchange = update;
  save.onclick = async () => {
    save.disabled = true;
    try {
      const response = await api("POST", `/api/generation/review/${encodeURIComponent(r.id)}/evidence`, {
        retest_token: retest.retest_token, verdict: verdict.value,
        interpretation_judgment: interpretation.value, result_judgment: result.value,
        naturalness: naturalness.value || null, note: note.value,
      });
      if (!response.ok) throw new Error(response.detail || "Updated evidence rejected");
      retest.recordedReviewId = response.review.id;
      await loadReviews();
      await loadGenerationExploration();
      setStatus("Updated evidence recorded separately. Resolve the original issue when it is complete.", "ok");
    } catch (error) {
      setStatus(String(error), "err");
      update();
    }
  };
  form.append(note, save);
  panel.append(form);
  return panel;
}

function reviewEditRow(r) {
  const row = el("tr", "rv-row editing");
  const cell = el("td");
  cell.colSpan = 6;

  const form = el("div", "rv-edit");
  form.append(el("div", "rv-edit-sentence", r.sentence));

  let verdict = r.verdict;
  const picker = el("div", "review-verdicts");
  for (const v of VERDICTS) {
    const b = el("button", v === verdict ? "selected" : "", v);
    b.dataset.verdict = v;
    b.onclick = () => {
      verdict = v;
      picker.querySelectorAll("button").forEach((n) =>
        n.classList.toggle("selected", n.dataset.verdict === v));
    };
    picker.append(b);
  }
  form.append(picker);

  const judgmentRow = el("div", "rv-edit-judgments");
  const judgmentSelect = (label, values, selected) => {
    const control = el("label");
    control.append(el("span", "pane-title", label));
    const select = el("select");
    for (const [value, text] of values) {
      const option = el("option", "", text);
      option.value = value;
      option.selected = value === selected;
      select.append(option);
    }
    control.append(select);
    judgmentRow.append(control);
    return select;
  };
  const interpretationJudgment = judgmentSelect("Interpretation", [
    ["not_reviewed", "Not reviewed"], ["correct", "Correct"],
    ["incorrect", "Incorrect"], ["unclear", "Unclear"],
  ], r.interpretation_judgment || "not_reviewed");
  const resultJudgment = judgmentSelect("Answer or decline", [
    ["not_reviewed", "Not reviewed"], ["correct_answer", "Correct answer"],
    ["correct_decline", "Correct decline"], ["correct_facts", "Correct facts"],
    ["incorrect", "Incorrect"],
    ["unclear", "Unclear"], ["not_applicable", "Not applicable"],
  ], r.result_judgment || "not_reviewed");
  const naturalness = judgmentSelect("Naturalness", [
    ["", "Not rated"], ["preferred", "Preferred"],
    ["acceptable", "Acceptable"], ["marginal", "Marginal"],
  ], r.naturalness || "");
  form.append(judgmentRow);

  let interpretation = null;
  let suggestedRule = null;
  if ((r.review_kind || "premise") === "sentence") {
    interpretation = el("textarea", "rv-edit-note");
    interpretation.maxLength = 4000;
    interpretation.value = r.interpretation || "";
    interpretation.placeholder = "In ordinary language, what does this sentence mean?";
    form.append(el("div", "pane-title", "Intended interpretation"), interpretation);

    suggestedRule = el("textarea", "rv-edit-note");
    suggestedRule.maxLength = 4000;
    suggestedRule.value = r.suggested_rule || "";
    suggestedRule.placeholder = "What sentence shape or premise rule should recognize it?";
    form.append(el("div", "pane-title", "Missing rule suggestion"), suggestedRule);
  }

  const note = el("textarea", "rv-edit-note");
  note.maxLength = 4000;
  note.value = r.note || "";
  note.placeholder = "why this verdict…";
  form.append(note);

  const hypotheses = (r.hypotheses || []).map((hypothesis) => ({
    ...hypothesis,
    observations: [...hypothesis.observations],
    sources: [...hypothesis.sources],
    premise: { ...hypothesis.premise },
  }));
  if (hypotheses.length) {
    const hypothesisBox = el("div", "rv-edit-hypotheses");
    for (const hypothesis of hypotheses) {
      const item = el("label", "rv-edit-hypothesis");
      item.append(el("span", "", hypothesis.claim));
      const status = el("select");
      for (const value of HYPOTHESIS_STATUSES) {
        const option = el("option", "", value);
        option.value = value;
        option.selected = value === hypothesis.status;
        status.append(option);
      }
      status.onchange = () => { hypothesis.status = status.value; };
      item.append(status);
      hypothesisBox.append(item);
    }
    form.append(hypothesisBox);
  }

  const actions = el("div", "rv-actions");
  const save = el("button", "primary", "Save correction");
  save.onclick = async () => {
    save.disabled = true;
    const res = await api("PATCH", `/api/generation/review/${encodeURIComponent(r.id)}`,
                          {
                            verdict,
                            note: note.value,
                            hypotheses,
                            interpretation_judgment: interpretationJudgment.value,
                            result_judgment: resultJudgment.value,
                            naturalness: naturalness.value || null,
                            ...(interpretation
                              ? { interpretation: interpretation.value }
                              : {}),
                            ...(suggestedRule
                              ? { suggested_rule: suggestedRule.value }
                              : {}),
                          });
    if (!res.ok) {
      setStatus(res.detail || "correction rejected", "err");
      save.disabled = false;
      return;
    }
    state.editingReview = null;
    await loadReviews();
    setStatus(`review corrected to ${verdict} — the previous verdict is still on disk`, "ok");
  };
  const cancel = el("button", "", "Cancel");
  cancel.onclick = () => { state.editingReview = null; renderReviews(); };
  actions.append(save, cancel);
  form.append(actions);

  cell.append(form);
  row.append(cell);
  return row;
}

async function deleteReview(r) {
  const res = await api("DELETE", `/api/generation/review/${encodeURIComponent(r.id)}`);
  if (!res.ok) {
    setStatus(res.detail || "delete rejected", "err");
    return;
  }
  await loadReviews();
  setStatus("review excluded from active evidence — its append-only record remains recoverable", "ok");
}

function reviewSource(r) {
  return r.source_ref;
}

async function openReviewInReader(r) {
  $("trace-input").value = r.ask_scenario?.text || r.sentence;
  setView("reading");
  $("view-reading").classList.add("on");
  const source = reviewSource(r);
  if (source) await openGenerationSource(source);
  await runTrace(r.ask_scenario?.interpretation ?? null);
}

/* ---------- generation and human review ---------- */

function loadGenerationPane() {
  if (state.generationReady || state.generationLoad) return;
  const revision = state.generationRevision;
  const progressId = newProbeProgressId();
  $("generation-coverage").textContent = "Checking premise rules…";
  $("generation-ask-coverage").textContent = "Checking ask rules…";
  state.generationLoad = Promise.allSettled([
    loadGenerationRules(revision, progressId), loadGenerationAsks(revision, progressId),
    loadGenerationExploration(revision, progressId),
  ]).then((results) => {
    if (revision !== state.generationRevision) return;
    state.generationLoad = null;
    state.generationReady = results.every((item) => item.status === "fulfilled");
    const [premises, asks, probes] = results;
    if (premises.status === "rejected" || probes.status === "rejected") {
      const coverage = $("generation-coverage");
      const failed = probes.status === "rejected" ? "lexicon probes" : "premise rules";
      coverage.textContent = `Could not load ${failed}. ${(probes.reason || premises.reason).message} `;
      const retry = el("button", "", "Retry");
      retry.type = "button";
      retry.onclick = loadGenerationPane;
      coverage.append(retry);
    }
    if (asks.status === "rejected") {
      $("generation-ask-coverage").textContent =
        `Could not load ask rules. Reopen Generate to retry. ${asks.reason.message}`;
    }
  });
}

async function loadGenerationRules(revision, progressId) {
  const payload = await api("GET", `/api/generation/rules?progress_id=${progressId}`);
  if (revision !== state.generationRevision) return;
  if (payload.detail) throw new Error(payload.detail);
  state.generationPremiseRules = payload.rules || [];
  state.generationSafetyRules = payload.safety_rules || [];
  state.generationPremisesReady = true;
  $("generation-rule").disabled = false;
  populateGenerationRuleSelect();
  if (!state.generationExplorationReady) {
    $("generation-coverage").textContent =
      `${payload.supported}/${payload.total} premise rules currently realizable · ` +
      `${payload.safety_total || 0} safety consumers available as negative boundaries`;
  }
}

function populateGenerationRuleSelect() {
  const select = $("generation-rule");
  const priorSelection = select.value || state.candidate?.target_rule;
  const safetyMode = selectedGenerationMode() === "safety_boundary";
  state.generationRules = safetyMode
    ? state.generationSafetyRules || []
    : state.generationPremiseRules || [];
  select.replaceChildren();
  const random = el(
    "option",
    "",
    safetyMode ? "Random safety boundary" : "Random supported rule",
  );
  random.value = "";
  select.append(random);
  for (const rule of state.generationRules) {
    const kind = rule.generation === "contextual" ? " · contextual" : "";
    const suffix = rule.supported === null
      ? " · checking availability"
      : safetyMode
      ? " · negative boundary"
      : rule.supported
      ? kind
      : ` — blocked: ${rule.blockers.join("; ")}`;
    const option = el("option", "", rule.id + suffix);
    option.value = rule.id;
    option.dataset.supported = String(rule.supported);
    select.append(option);
  }
  if (state.generationRules.some((rule) => rule.id === priorSelection)) {
    select.value = priorSelection;
  }
  $("generation-rule-title").textContent = safetyMode
    ? "Target safety rule"
    : "Target premise rule";
  select.onchange = updateGenerationRuleState;
  updateGenerationRuleState();
}

function initializeAskGenerationDefects() {
  const box = $("generation-ask-defects");
  for (const [kind, label, help] of ASK_GENERATION_DEFECTS) {
    const control = el("label", "generation-defect");
    control.title = help;
    const input = document.createElement("input");
    input.type = "checkbox";
    input.value = kind;
    input.title = help;
    input.setAttribute("aria-label", `${label}. ${help}`);
    input.onchange = updateAskGenerationReviewState;
    const hint = el("span", "generation-defect-help", "?");
    hint.title = help;
    hint.setAttribute("aria-label", help);
    control.append(input, document.createTextNode(label), hint);
    box.append(control);
  }
}

function selectedAskGenerationDefects() {
  return Array.from(
    document.querySelectorAll("#generation-ask-defects input:checked"),
  ).map((input) => ({
    kind: input.value,
    attachment: { kind: "sentence", index: null },
  }));
}

function updateAskGenerationReviewState() {
  const unavailable = !state.askCandidate || state.askReviewRecorded;
  document.querySelectorAll("#generation-ask-verdicts button").forEach(
    (button) => { button.disabled = unavailable; },
  );
  document.querySelectorAll("#generation-ask-defects input").forEach(
    (input) => { input.disabled = unavailable; },
  );
  document.querySelectorAll(".ask-premise-validation input").forEach(
    (input) => { input.disabled = unavailable; },
  );
  for (const id of [
    "generation-ask-interpretation-judgment",
    "generation-ask-result-judgment",
    "generation-ask-naturalness",
  ]) $(id).disabled = unavailable;
  $("generation-ask-note").disabled = unavailable;
  $("generation-ask-save-review").disabled =
    unavailable || !state.askReviewVerdict;
}

function selectAskReviewVerdict(verdict, button) {
  if (state.askReviewRecorded) return;
  state.askReviewVerdict = verdict;
  document.querySelectorAll("#generation-ask-verdicts button").forEach(
    (node) => node.classList.toggle("selected", node === button),
  );
  updateAskGenerationReviewState();
}

async function saveAskGenerationReview() {
  const candidate = state.askCandidate;
  if (!candidate || !state.askReviewVerdict) return;
  $("generation-ask-save-review").disabled = true;
  const premiseSentences = (candidate.premises || []).map(
    (premise) => premise.sentence,
  );
  const premiseSelections = new Set(
    Array.from(
      document.querySelectorAll(".ask-premise-validation input:checked"),
    ).map((input) => Number(input.dataset.premiseIndex)),
  );
  const premiseReviewIds = Array(premiseSentences.length).fill(null);
  const recordedPremises = [];
  const premiseFailures = [];
  for (const [premiseIndex, premise] of (candidate.premises || []).entries()) {
    if (premise.validated_review_id) {
      premiseReviewIds[premiseIndex] = premise.validated_review_id;
      continue;
    }
    if (!premiseSelections.has(premiseIndex)) continue;
    const premisePayload = await api("POST", "/api/generation/review", {
      candidate_id: premise.id,
      origin: premise.origin || "generated",
      generation_mode: premise.generation_mode || "strict",
      lexical_relaxations: premise.lexical_relaxations || [],
      review_kind: "premise",
      sentence: premise.sentence,
      context_before: premise.context_before || [],
      context_after: premise.context_after || [],
      target_rule: premise.target_rule,
      premise_evidence: {
        target_status: premise.target_status,
        target_units: premise.target_units || [],
        target_bindings: premise.target_bindings,
        actual_rule_ids: premise.actual_rule_ids,
        facts: premise.facts,
        collisions: premise.collisions,
        deficiencies: premise.deficiencies,
      },
      seed: premise.seed,
      registry_fingerprint: premise.registry_fingerprint,
      verdict: "valid",
      interpretation_judgment: "correct",
      result_judgment: "correct_facts",
      naturalness: null,
      requested_bindings: premise.requested_bindings,
      defects: [],
      hypotheses: [],
      interpretation: "",
      suggested_rule: "",
      note: `Validated while reviewing ask ${candidate.target_ask}.`,
    });
    if (premisePayload.ok) {
      premiseReviewIds[premiseIndex] = premisePayload.review.id;
      recordedPremises.push(premise.target_rule);
    } else {
      premiseFailures.push(premise.target_rule);
    }
  }
  const payload = await api("POST", "/api/generation/review", {
    candidate_id: candidate.id,
    origin: "generated",
    generation_mode: "strict",
    lexical_relaxations: [],
    review_kind: "ask",
    sentence: candidate.question,
    context_before: premiseSentences,
    context_after: [],
    target_rule: null,
    ask_scenario: {
      interpretation: candidate.interpretation ?? null,
      reference_year: candidate.reference_year ?? null,
      target_ask: candidate.target_ask,
      ...(candidate.ask_form ? {ask_form: candidate.ask_form} : {}),
      scenario_mode: candidate.scenario_mode,
      question: candidate.question,
      text: candidate.text,
      consumer: candidate.consumer,
      ...(candidate.question_frame ? {question_frame: candidate.question_frame} : {}),
      query: candidate.query,
      premises: premiseSentences,
      premise_rules: (candidate.premises || []).map(
        (premise) => premise.target_rule,
      ),
      premise_review_ids: premiseReviewIds.some(Boolean)
        ? premiseReviewIds
        : [],
      answer: candidate.answer,
      answer_shape: candidate.answer_shape,
      minimal: candidate.minimal,
    },
    seed: candidate.seed,
    registry_fingerprint: candidate.registry_fingerprint,
    verdict: state.askReviewVerdict,
    interpretation_judgment: $("generation-ask-interpretation-judgment").value,
    result_judgment: $("generation-ask-result-judgment").value,
    naturalness: $("generation-ask-naturalness").value || null,
    requested_bindings: candidate.requested_bindings,
    defects: selectedAskGenerationDefects(),
    hypotheses: [],
    interpretation: "",
    suggested_rule: "",
    note: $("generation-ask-note").value,
  });
  if (!payload.ok) {
    $("generation-ask-review-result").textContent =
      payload.detail || "ask review rejected";
    updateAskGenerationReviewState();
    return;
  }
  state.askReviewRecorded = true;
  $("generation-ask-review-result").textContent =
    `recorded ${state.askReviewVerdict} · ${payload.review.timestamp}` +
    (recordedPremises.length
      ? ` · validated ${recordedPremises.length} premise(s)`
      : "") +
    (premiseFailures.length
      ? ` · ${premiseFailures.length} premise validation(s) failed`
      : "");
  updateAskGenerationReviewState();
  setStatus("ask scenario review recorded in project generation history", "ok");
}

async function loadGenerationAsks(revision, progressId) {
  const query = new URLSearchParams({ include_evidence: "false", progress_id: progressId });
  const payload = await api("GET", "/api/generation/asks" + `?${query}`);
  if (revision !== state.generationRevision) return;
  if (payload.detail) throw new Error(payload.detail);
  state.generationAsksReady = true;
  populateGenerationAskSelect(payload.asks || []);
  $("generation-ask-coverage").textContent =
    `${payload.supported}/${payload.total} independent ask surfaces`;
}

function populateGenerationAskSelect(asks) {
  state.generationAsks = asks;
  const select = $("generation-ask");
  select.disabled = state.askGenerating;
  const priorSelection = select.value;
  select.replaceChildren();
  const random = el("option", "", "Random supported ask");
  random.textContent = "Least validated supported ask";
  random.value = "";
  select.append(random);
  for (const ask of state.generationAsks) {
    const consumer = ask.consumer ? ` · ${ask.consumer}` : "";
    const suffix = ask.supported === null
      ? " · checking availability"
      : ask.forms?.length
      ? (ask.supported ? consumer : " · needs context")
      : ask.supported
      ? consumer
      : ` — blocked: ${ask.blockers.join("; ")}`;
    const context = ask.contextual_forms?.length ? " · needs context (" + ask.contextual_forms.join(", ") + ")" : "";
    const plan = (ask.evidence_strategy ? " · automatic plan (" + ask.evidence_strategy + ")" : "") + context;
    const option = el("option", "", ask.id + suffix + plan);
    option.value = ask.id;
    option.dataset.supported = String(ask.supported);
    select.append(option);
  }
  if (state.generationAsks.some((ask) => ask.id === priorSelection)) {
    select.value = priorSelection;
  }
  select.onchange = updateAskGenerationState;
  updateAskGenerationState();
}

function selectedGenerationAsk() {
  const id = $("generation-ask").value;
  return state.generationAsks.find((ask) => ask.id === id) || null;
}

function generationPaths(ask) {
  return (ask?.forms || []).flatMap(form => form.paths?.length
    ? form.paths.map(path => ({...form, ...path, option: form.id + "/" + path.generation_path}))
    : [{...form, option: form.id}]);
}

function selectedGenerationForm(ask) {
  return generationPaths(ask).find(form => form.option === $("generation-ask-form").value);
}

function generationFormLabel(form) {
  const scope = form.clarification ? "needs clarification" : form.scope;
  return [form.capability?.family, form.operation.replaceAll("_", " "), scope].filter(Boolean).join(" · ");
}

function updateGenerationForms(ask) {
  const select = $("generation-ask-form");
  const forms = generationPaths(ask);
  $("generation-form-control").classList.toggle("hidden", !forms.length);
  const signature = JSON.stringify([ask?.id, forms]);
  if (select.dataset.options !== signature) {
    select.dataset.options = signature;
    select.replaceChildren(new Option("Any compatible operation", ""));
    for (const form of forms) {
      const label = generationFormLabel(form);
      const duplicate = forms.some((f) => f !== form && generationFormLabel(f) === label);
      select.add(new Option(duplicate ? label + " · " + form.id : label, form.option));
    }
  }
  if (!forms.length) return;
  const form = selectedGenerationForm(ask);
  const info = $("generation-form-context");
  const modes = form?.supported_modes || ask?.supported_modes || [];
  const labels = Array.from($("generation-ask-mode").options)
    .filter((option) => modes.includes(option.value)).map((option) => option.text);
  const sources = form?.contexts.map((group) => group.join(" + ")).join(" or ");
  info.textContent = [
    labels.join(" · "),
    form?.capability && "Result · " + form.capability.result,
    form?.capability && "Check · " + form.capability.verification,
    form?.math_property && "Operand · " + form.math_property.kind.replaceAll("_", " ") +
      (form.math_property.degrees.length ? " of degree " + form.math_property.degrees.join(" or ") : ""),
    form?.local_source && "Question-local evidence · " + form.local_source,
    sources && "Premises · " + sources,
    form?.clarification && "Confirm the assumption in Analyze.",
    $("generation-ask-mode").value === "validated_premises" && "Requires compatible, replay-valid reviews.",
  ].filter(Boolean).join(" — ");
}

function generationAskSupportsSelectedMode(ask) {
  if (!ask) return true;
  const mode = $("generation-ask-mode").value || "ask_only";
  const choice = ask.interpretations?.find(
    (entry) => entry.id === $("generation-ask-choice").value,
  );
  return (selectedGenerationForm(ask)?.supported_modes || choice?.supported_modes || ask.supported_modes || []).includes(mode);
}

function updateAskGenerationState() {
  const ask = selectedGenerationAsk();
  updateGenerationForms(ask);
  const panel = $("composition-panel");
  panel.classList.toggle("hidden", !ask?.composition);
  $("evidence-worklist").classList.toggle("hidden", ask?.evidence_strategy !== "typed");
  $("math-coverage").classList.toggle("hidden", !ask?.forms?.some(f => f.paths?.length));
  if (panel.dataset.target !== (ask?.id || "")) {
    panel.dataset.target = ask?.id || "";
    $("composition-results").replaceChildren();
  }
  const selector = $("generation-ask-choice");
  const options = ask?.interpretations || [];
  const signature = JSON.stringify([ask?.id, options]);
  if (selector.dataset.options !== signature) {
    selector.dataset.options = signature;
    selector.replaceChildren(new Option("Leave open for clarification", ""));
    for (const choice of options) {
      selector.add(new Option(choice.description || choice.id, choice.id));
    }
  }
  $("generation-choice-control").classList.toggle("hidden", !options.length);
  const modeSupported = !state.generationAsksReady || generationAskSupportsSelectedMode(ask);
  const blocker = $("generation-ask-blocker");
  blocker.classList.toggle("hidden", !ask || modeSupported);
  blocker.textContent = ask && !modeSupported
    ? `Unavailable in ${$("generation-ask-mode").selectedOptions[0].text}: ` +
      (options.length && !selector.value
        ? "Choose an interpretation before selecting evidence."
        : ask.forms?.length ? "Choose a compatible operation or scenario." : ask.blockers.join(" · "))
    : "";
  $("generation-ask-next").disabled = state.askGenerating || !state.generationAsksReady || Boolean(ask && !modeSupported);
}

// The two reports share a pane. A slow reply must never replace a newer selection.
let evidenceRequest = 0;

function appendVerificationControls(box, trial) {
  for (const [i, removal] of (trial.controls || []).entries()) {
    const state = [removal.status.replaceAll("_", " "), removal.reader, removal.exact_value ?? removal.value?.toString(),
      ...(removal.assumptions || []).map(a => a.id)].filter(Boolean);
    box.append(el("div", "dim", "Without premise " + (i + 1) + " · " + state.join(" · ")));
  }
  for (const alt of trial.alternatives || []) {
    box.append(el("div", "dim", "Alternative · " + alt.reader + " · " +
      alt.status.replaceAll("_", " ") + " · " + alt.differences.join(", ")));
  }
}

async function checkMathCoverage() {
  const ask = selectedGenerationAsk();
  const pane = $("composition-results");
  const revision = state.generationRevision;
  const request = ++evidenceRequest;
  const current = () => request === evidenceRequest && revision === state.generationRevision &&
    ask?.id === selectedGenerationAsk()?.id;
  pane.textContent = "Generating examples and checking reviewed evidence…";
  try {
    const data = await api("GET", "/api/generation/mathematics?ask_id=" + encodeURIComponent(ask.id));
    if (!current()) return;
    pane.textContent = data.operations.length + " operations · seed " + data.seed +
      " · Verification applies to the reviewed document when premises are required, otherwise to the generated question.";
    for (const op of data.operations) {
      const box = el("div", "academic-note");
      box.append(el("strong", "", [op.operation, op.specializes && "via " + op.specializes,
        op.readers.join(", ")].filter(Boolean).join(" · ")));
      if (op.bounds) box.append(el("p", "", op.bounds));
      if (!op.paths.length) box.append(el("p", "", "No generation plan"));
      for (const path of op.paths) {
        const details = el("details");
        details.append(el("summary", "", [path.scope, path.fresh ? "Fresh generation passed" : "Fresh generation failed",
          path.compatible != null && path.compatible + " compatible premise combinations",
          path.verified_review || "Awaiting independent verification"].filter(Boolean).join(" · ")));
        details.append(el("div", "mono", path.form));
        if (path.fresh_document) details.append(el("p", "", "Generated · " + path.fresh_document));
        if (path.reviewed_document) details.append(el("p", "", "From reviewed premises · " + path.reviewed_document));
        for (const error of [path.failure, path.fresh_failure]) {
          if (error) details.append(el("p", "dim", error));
        }
        box.append(details);
      }
      pane.append(box);
    }
  } catch (error) {
    if (current()) pane.textContent = error.message;
  }
}

async function loadEvidenceWorklist() {
  const ask = selectedGenerationAsk();
  if (ask?.evidence_strategy !== "typed") return;
  const pane = $("composition-results");
  const revision = state.generationRevision;
  const request = ++evidenceRequest;
  pane.textContent = "Replaying premise drafts…";
  const current = () => request === evidenceRequest && revision === state.generationRevision &&
    ask.id === selectedGenerationAsk()?.id;
  try {
    const result = await api("GET", "/api/generation/evidence-worklist?ask_id=" + encodeURIComponent(ask.id));
    if (!current()) return;
    pane.textContent = result.detail || (result.reviewed + " of " + result.drafts.length + " occurrences reviewed");
    if (result.paths?.length) {
      const paths = el("details");
      const checked = result.paths.filter(p => p.verified_review).length;
      const documents = new Set(result.paths.map(p => p.text)).size;
      paths.append(el("summary", "", "Verified trials · " + checked + " of " + result.paths.length +
        " · Distinct documents · " + documents));
      for (const path of result.paths) {
        const box = el("div", "academic-note");
        box.append(el("strong", "", [path.operation, path.form].filter(Boolean).join(" · ") + " · seed " + path.seed +
          (path.contrast ? " · " + path.contrast : "") + " · " + (path.verified_review || "Awaiting verification")));
        box.append(el("p", "", path.text));
        box.append(el("div", "mono", path.sources.map(id => id || "Awaiting source").join(" · ")));
        appendVerificationControls(box, path);
        paths.append(box);
      }
      pane.append(paths);
    }
    for (const draft of result.drafts || []) {
      const item = draft.candidate;
      const box = el("div", "academic-note");
      box.append(el("strong", "", "Batch " + draft.batch + " · " + item.target_rule +
        " · Distinct forms · " + draft.form_count));
      for (const link of draft.dependencies || []) {
        box.append(el("div", "dim", (link.antecedent ? "Antecedent" : "Preceding context") +
          " · " + link.sentence + " · " + (link.review_id || "awaiting review")));
      }
      box.append(el("p", "", item.sentence), el("div", "mono", JSON.stringify(item.target_bindings)));
      for (const line of new Set(draft.uses.map(use => use.form + " · " + use.question))) {
        box.append(el("div", "dim", line));
      }
      if (draft.review_id) box.append(el("div", "mono", "Reviewed · " + draft.review_id));
      else {
        const open = el("button", "", "Review occurrence");
        open.onclick = () => {
          $("generation-rule").value = item.target_rule;
          updateGenerationRuleState();
          renderGenerationCandidate(item);
          setGenerateTab("premise");
        };
        box.append(open);
      }
      pane.append(box);
    }
  } catch (error) {
    if (current()) pane.textContent = error.message;
  }
}

const proofLabels = {
  complete: "Proof verified", awaiting_proof: "Awaiting reviewed proof",
  incomplete: "Incomplete proof", changed: "Proof changed",
  verified_decline: "Verified decline",
};

function showCompositionAudit(box, verification) {
  const describe = counts => Object.entries(counts)
    .map(([label, count]) => count + " " + label.replaceAll("_", " ")).join(" · ");
  box.append(el("p", "", "All combinations · " + (describe(verification.combinations) || "None")));
  box.append(el("div", "", "Exact documents · " + (describe(verification.documents) || "None")));
  for (const group of verification.groups) {
    const details = el("details");
    details.append(el("summary", "", (group.sampled ? "Tried in sample" : "Outside sample") +
      " · " + group.status.replaceAll("_", " ") + " · " + group.documents.length + " documents"));
    details.append(el("div", "mono", group.sources.join(" · ")));
    for (const error of group.errors) details.append(el("div", "", error));
    for (const doc of group.documents) {
      details.append(el("p", "", doc.text));
      details.append(el("div", "mono", [doc.status.replaceAll("_", " "), doc.review, doc.reason]
        .filter(Boolean).join(" · ")));
      if (doc.expected != null) details.append(el("div", "mono", "Expected · " + (doc.exact ?? doc.expected)));
      if (doc.structured) details.append(el("div", "mono", JSON.stringify(doc.structured)));
      if (doc.query) details.append(el("div", "mono", JSON.stringify(doc.query)));
      if (doc.basis) details.append(el("div", "dim", doc.basis));
      if (doc.unresolved_references?.length) details.append(el("div", "dim",
        "Unresolved references · " + doc.unresolved_references.join(", ")));
      if (doc.proof_status) details.append(el("div", "dim", proofLabels[doc.proof_status]));
      if (doc.proof_steps?.length) {
        const trace = el("details", "academic-note");
        trace.append(el("summary", "", "Inspect proof · " + doc.proof_steps.length + " steps"));
        for (const step of doc.proof_steps) {
          if (step.query) trace.append(el("div", "mono", JSON.stringify(step.query)));
          trace.append(el("strong", "", step.rule), el("div", "mono", JSON.stringify(step.conclusion)));
          for (const fact of step.facts) trace.append(el("div", "mono",
            ["s" + fact.sentence, fact.source, fact.kind || fact.type,
              fact.position != null ? "position " + fact.position : null].filter(Boolean).join(" · ")));
        }
        details.append(trace);
      }
      for (const id of doc.assumptions || []) details.append(el("div", "dim", "Assumption · " + id));
      appendVerificationControls(details, doc);
    }
    box.append(details);
  }
}

async function checkReviewedEvidence(exhaustive = false) {
  const ask = selectedGenerationAsk();
  if (!ask?.composition) return;
  const revision = state.generationRevision;
  const pane = $("composition-results");
  const button = $(exhaustive ? "composition-audit" : "composition-check");
  const request = ++evidenceRequest;
  const current = () => request === evidenceRequest && revision === state.generationRevision &&
    ask.id === selectedGenerationAsk()?.id;
  button.disabled = true;
  pane.textContent = exhaustive ? "Replaying all reviewed combinations and question inputs…" :
    "Checking reviewed evidence…";
  try {
    const data = await api("GET", "/api/generation/composition?ask_id=" + encodeURIComponent(ask.id) +
      (exhaustive ? "&exhaustive=true" : ""));
    if (!current()) return;
    pane.textContent = data.detail || "";
    const totals = data.summary;
    if (totals) pane.append(el("p", "", totals.verified + " of " + totals.trials +
      " trials verified · " + totals.distinct_documents + " distinct documents · " +
      totals.distinct_source_sets + " ordered premise combinations"));
    if (totals?.verification) {
      const audit = totals.verification;
      pane.append(el("p", "", audit.combinations + " compatible combinations · " + audit.documents +
        " documents · " + audit.reference_declines + " declines with unresolved references"));
      if (audit.proof_statuses) pane.append(el("p", "", Object.entries(proofLabels)
        .map(([id, label]) => label + " " + (audit.proof_statuses[id] || 0)).join(" · ")));
    }
    for (const form of data.forms || []) {
      const box = el("div", "academic-note");
      box.append(el("strong", "", [form.operation, form.form].filter(Boolean).join(" · ") + " · " + form.combinations +
        (form.truncated ? "+" : "") + " combinations with matching fields"));
      if (form.readiness) box.append(el("div", "dim", "Status · " + form.readiness.replaceAll("_", " ")));
      if (form.verification) showCompositionAudit(box, form.verification);
      if (form.diversity_status) {
        box.append(el("div", "", form.diversity_status.replaceAll("_", " ") + " · " +
          form.distinct_documents + " distinct documents · " + form.distinct_bindings +
          " premise readings · " + form.distinct_question_inputs + " question inputs · " +
          form.distinct_answers + " answers"));
        const counts = el("details");
        counts.append(el("summary", "", form.attempted_combinations + " combinations tried · " +
          form.untried_combinations + " untried within the search limit · " +
          form.rejections.length + " rejected attempts"));
        counts.append(el("div", "dim", "Distinct combinations by dimension · " +
          ["quantities", "participants", "times", "places", "reasoning"].map(
            name => name + " " + form["distinct_" + name]).join(" · ")));
        for (const ids of form.untried_sources) counts.append(el("div", "mono", "Untried · " + ids.join(" · ")));
        for (const item of form.rejections) counts.append(el("div", "mono",
          item.reason + " · " + item.sources.join(" · ")));
        box.append(counts);
      }
      if (form.awaiting_sources) {
        box.append(el("div", "dim", "Awaiting reviewed premises. Use Smallest answerable to generate evidence for review."));
      }
      const contexts = form.contexts || [form.steps];
      for (const [index, steps] of contexts.entries()) {
        if (contexts.length > 1) box.append(el("strong", "", "Evidence option " + (index + 1)));
        const path = form.paths?.[index];
        if (path) box.append(el("div", "dim", path.readiness.replaceAll("_", " ")));
        for (const link of path?.dependencies || []) {
          box.append(el("div", "dim", "Required context · " + link.text.join(" ")),
            el("div", "mono", link.dependent + " requires " + link.context.join(" · ") +
              (link.antecedent ? " · antecedent " + link.antecedent : "")));
        }
        for (const step of steps) {
          if (step.required) box.append(el("div", "mono", Object.entries(step.required)
            .map(([k, v]) => k + "=" + v).join(" · ")));
          box.append(el("div", "mono", [step.rule, ...step.alternatives].join(" or ")),
            el("div", "dim", Object.keys(step.fields).join(", ") + " · " + step.validated +
              " validated · " + step.contextual + " contextual · " + step.reusable.length + " reusable"));
        }
      }
      for (const trial of form.trials) {
        box.append(el("div", "", "Seed " + trial.seed +
          (trial.answered ? " · question draw " + (1 + trial.question_draw) : "") + " · " + (trial.answered
          ? "answered · " + (trial.verified_review ? "verified " + trial.verified_review : "awaiting independent verification")
          : trial.reason)));
        if (trial.answered) box.append(el("div", "", trial.text), el("div", "mono", trial.sources.join(" · ")));
        for (const assumption of trial.assumptions || []) {
          box.append(el("div", "dim", "Assumption · " + assumption.id));
        }
        appendVerificationControls(box, trial);
        const reasons = [...form.conflicts, ...(trial.diagnostics || []).flatMap(d => d.failures)];
        if (reasons.length) {
          const details = el("details");
          details.append(el("summary", "", "Rejected combinations"));
          for (const line of new Set(reasons.map(r => [r.stage, r.reason, r.rules.join(" + "),
            r.sources?.join(" + ")].filter(Boolean).join(" · ")))) {
            details.append(el("div", "dim", line));
          }
          box.append(details);
        }
      }
      pane.append(box);
    }
  } catch (error) {
    if (current()) pane.textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

function questionStatusText({reader, unresolved_references: gaps, answered}) {
  return (reader ? "Recognized by " + reader : "No active reader") +
    " · " + (gaps.length ? "unresolved references (" + gaps.join(", ") + ")" : "no missing references") +
    " · " + (answered ? "answered" : "unanswered");
}

function renderAskGenerationCandidate(candidate) {
  state.askCandidate = candidate;
  state.askReviewVerdict = null;
  state.askReviewRecorded = false;
  document.querySelectorAll("#generation-ask-verdicts button").forEach(
    (button) => button.classList.remove("selected"),
  );
  document.querySelectorAll("#generation-ask-defects input").forEach(
    (input) => { input.checked = false; },
  );
  $("generation-ask-interpretation-judgment").value = "not_reviewed";
  $("generation-ask-result-judgment").value = "not_reviewed";
  $("generation-ask-naturalness").value = "";
  $("generation-ask-note").value = "";
  $("generation-ask-review-result").textContent = "";
  $("generation-empty").classList.add("hidden");
  $("generation-candidate").classList.add("hidden");
  const box = $("generation-ask-candidate");
  box.classList.remove("hidden");
  $("generation-ask-target").textContent = [candidate.target_ask, candidate.ask_form, candidate.answer?.operation, candidate.interpretation].filter(Boolean).join(" · ");
  $("generation-ask-consumer").textContent = candidate.consumer
    ? `consumer: ${candidate.consumer}`
    : "consumer selected by ask interpretation";
  $("generation-ask-question").textContent = candidate.question;
  const status = $("generation-ask-status");
  status.textContent = candidate.answer_shape;
  status.className = `generation-status ${candidate.answer.committed
    ? "committed"
    : candidate.answer_shape}`;
  $("generation-ask-meta").textContent =
    `${candidate.scenario_mode.replaceAll("_", " ")} · ` +
    `${candidate.generator_version} · seed ${candidate.seed} · ` +
    `${candidate.reference_year ? `reference year ${candidate.reference_year} · ` : ""}` +
    `${candidate.attempts} ask attempt(s) · ` +
    `${candidate.search_attempts} evidence check(s) · ` +
    `${candidate.minimal ? "removal-minimal" : "not proven minimal"}`;
  if (candidate.question_status) {
    $("generation-ask-meta").textContent += " · " + questionStatusText(candidate.question_status);
  }
  $("generation-ask-seed").value = candidate.seed;
  state.lastAskGenerationSeed = candidate.seed;

  const source = $("generation-ask-source");
  source.replaceChildren();
  if (candidate.target_source) {
    source.append(generationSourceControl(candidate.target_source, "Open ask YAML"));
  }

  const premises = $("generation-ask-premises");
  premises.replaceChildren();
  (candidate.premises || []).forEach((premise, premiseIndex) => {
    const card = el("div", "ask-generation-premise");
    card.append(
      el("div", "mono", premise.target_rule),
      el("div", "", premise.sentence),
    );
    if (premise.target_source) {
      card.append(generationSourceControl(premise.target_source, "Open premise YAML"));
    }
    if (premise.validated_review_id) {
      card.append(
        el(
          "div",
          "ask-premise-validation dim mono",
          `validated evidence · ${premise.validated_review_id}`,
        ),
      );
    } else if (premise.scenario_context) {
      card.append(el("div", "dim", "Generated in this document · no independent premise validation"));
    } else if (candidate.scenario_mode === "answerable") {
      const validation = el("label", "ask-premise-validation");
      validation.title =
        "Explicitly record this generated premise as valid reusable evidence. " +
        "It will only enter the validated-premise pool after this confirmation.";
      const input = document.createElement("input");
      input.type = "checkbox";
      input.dataset.premiseIndex = String(premiseIndex);
      validation.append(
        input,
        document.createTextNode(" Validate as reusable premise evidence"),
      );
      card.append(validation);
    }
    premises.append(card);
  });
  if (!(candidate.premises || []).length) {
    premises.append(
      el(
        "div",
        "dim",
        candidate.scenario_mode === "missing_evidence"
          ? "No premises by design; the question must remain uncommitted."
          : candidate.scenario_mode === "validated_premises"
            ? "No replay-valid reviewed premise could be selected."
          : candidate.scenario_mode === "answerable" && candidate.answer.committed
            ? "The question supplies its own evidence."
            : "No premise evidence requested.",
      ),
    );
  }

  $("generation-ask-query").textContent = JSON.stringify(
    candidate.query,
    null,
    2,
  );
  const answer = $("generation-ask-answer");
  answer.replaceChildren(
    el(
      "div",
      "mono",
      `${candidate.answer.kind} · ${candidate.answer.committed
        ? "committed"
        : "uncommitted"}`,
    ),
  );
  if (candidate.answer.value !== null && candidate.answer.value !== undefined) {
    answer.append(
      el(
        "div",
        "ask-generation-answer-value mono",
        candidate.answer.exact_value || candidate.answer.symbolic
          ? formatAnswerValue(candidate.answer)
          : JSON.stringify(candidate.answer.value),
      ),
    );
  }
  for (const [label, data] of [
    ["Symbolic calculation", candidate.answer.symbolic],
    ["Structured answer", candidate.answer.structured],
    ["Assumptions", candidate.answer.assumptions?.length && candidate.answer.assumptions],
    ["Question evidence", candidate.question_frame],
    ["Proof and source sentences", candidate.answer.proof],
  ]) {
    if (!data) continue;
    const details = el("details");
    details.append(el("summary", "", label), el("pre", "mono", JSON.stringify(data, null, 2)));
    answer.append(details);
  }
  if (candidate.answer.clarification?.selected) {
    const selected = candidate.answer.clarification.options.find(
      (choice) => choice.id === candidate.interpretation,
    );
    answer.append(el("div", "ask-generation-answer-value", selected?.label || candidate.interpretation));
  } else if (candidate.answer.clarification) {
    answer.append(
      el(
        "div",
        "ask-generation-answer-value",
        candidate.answer.clarification.prompt,
      ),
    );
    for (const option of candidate.answer.clarification.options || []) {
      answer.append(
        el("div", "dim mono", `${option.label} — ${option.description}`),
      );
    }
  }
  answer.append(
    el("div", "ask-generation-answer-reason", candidate.answer.reason),
  );
  updateAskGenerationReviewState();
}

async function generateAskScenario() {
  if (state.askGenerating || !state.generationAsksReady) return;
  const selected = selectedGenerationAsk();
  if (selected && !generationAskSupportsSelectedMode(selected)) return;
  const seedInput = $("generation-ask-seed");
  const prior = Number(seedInput.value);
  const seed = Number.isSafeInteger(prior) && seedInput.value !== ""
    ? prior + (prior === state.lastAskGenerationSeed ? 1 : 0)
    : Math.floor(Math.random() * Number.MAX_SAFE_INTEGER);
  seedInput.value = seed;
  state.lastAskGenerationSeed = seed;
  const revision = state.generationRevision;
  const mode = $("generation-ask-mode");
  const controls = [$("generation-ask"), $("generation-ask-choice"), $("generation-ask-form"), mode, seedInput];
  const message = $("generation-ask-progress");
  state.askGenerating = true;
  state.askCandidate = null;
  $("generation-ask-candidate").classList.add("hidden");
  for (const control of controls) control.disabled = true;
  $("generation-ask-next").disabled = true;
  message.textContent = `Generating ${mode.selectedOptions[0].text} · seed ${seed}…`;
  setStatus("generating and round-tripping an ask scenario…");
  try {
    const candidate = await api("POST", "/api/generation/ask", {
      ask_id: selected?.id || null,
      ask_form: selectedGenerationForm(selected)?.id || null,
      generation_path: selectedGenerationForm(selected)?.generation_path || null,
      interpretation: $("generation-ask-choice").value || null,
      scenario_mode: $("generation-ask-mode").value || "ask_only",
      reference_year: new Date().getFullYear(),
      seed,
      locked_bindings: {},
    });
    if (revision !== state.generationRevision || selected?.id !== selectedGenerationAsk()?.id) return;
    if (candidate.detail) {
      message.textContent = `Ask seed ${seed} · ${candidate.detail}`;
      if (mode.value === "validated_premises" && selected?.evidence_strategy &&
          selected.supported_modes.includes("answerable")) {
        const fresh = el("button", "", "Generate fresh evidence for review");
        fresh.type = "button";
        fresh.onclick = () => {
          mode.value = "answerable";
          updateAskGenerationState();
          generateAskScenario();
        };
        message.append(fresh);
      }
      for (const report of candidate.diagnostics || []) {
        const details = el("details", "academic-note");
        details.append(el("summary", "", `${report.ask} · ${report.form} · ${report.used}/${report.limit} checks · ` +
          (report.exhausted ? "budget exhausted" : "search stopped early")));
        for (const entry of report.failures) {
          details.append(el("div", "", [entry.stage, entry.rules.join(" + "), entry.reason,
            entry.count > 1 ? "× " + entry.count : ""].filter(Boolean).join(" · ")));
        }
        message.append(details);
      }
      setStatus(`ask seed ${seed}: ${candidate.detail}`, "err");
      return;
    }
    message.textContent = "";
    renderAskGenerationCandidate(candidate);
    setStatus(
      `${candidate.target_ask}: ${candidate.answer_shape} · ` +
      `${candidate.premises.length} generated premise(s)`,
      "ok",
    );
  } catch (exc) {
    if (revision !== state.generationRevision) return;
    message.textContent = `Ask generation failed for seed ${seed} · ${exc}`;
    setStatus(`ask generation failed for seed ${seed}: ${exc}`, "err");
  } finally {
    state.askGenerating = false;
    for (const control of controls) control.disabled = false;
    if (revision !== state.generationRevision || selected?.id !== selectedGenerationAsk()?.id) {
      message.textContent = "";
      $("generation-ask").disabled = !state.generationAsksReady;
    }
    updateAskGenerationState();
  }
}

function inspectAskGenerationReading() {
  if (!state.askCandidate) return;
  $("trace-input").value = state.askCandidate.text;
  setView("reading");
  runTrace(state.askCandidate.interpretation ?? null);
}

function explorationLabel(item) {
  if (item.status === "never_generated") return `untouched — ${item.identity}`;
  if (item.status === "attempted_failed") {
    return `attempted ${item.failed_count}×, not realized — ${item.identity}`;
  }
  if (item.status === "generated_unreviewed") {
    return (
      `generated ${item.generated_count}×` +
      `${item.failed_count ? ` · failed ${item.failed_count}×` : ""}` +
      ` — ${item.identity}`
    );
  }
  return (
    `reviewed ${item.reviewed_count}×` +
    `${item.validated_count ? ` · validated ${item.validated_count}×` : ""}` +
    `${item.failed_count ? ` · failed ${item.failed_count}×` : ""}` +
    ` — ${item.identity}`
  );
}

function selectedGenerationFilters() {
  return [...document.querySelectorAll(
    "#generation-filter-groups input[data-filter]:checked",
  )].map((node) => node.dataset.filter).sort();
}

function selectedGenerationObjective() {
  return $("generation-objective").value || "least_covered_structure";
}

function generationRuleFilterTags(rule) {
  const profile = rule?.profile || {};
  return new Set([
    ...(profile.phenomena || []).map((value) => `phenomenon:${value}`),
    ...(profile.categories || []).map((value) => `category:${value}`),
    ...(profile.fact_types || []).map((value) => `fact:${value}`),
    ...(profile.slot_types || []).map((value) => `slot_type:${value}`),
  ]);
}

function generationRuleMatchesFilters(rule, filters = selectedGenerationFilters()) {
  const tags = generationRuleFilterTags(rule);
  return filters.every((filter) => tags.has(filter));
}

function renderGenerationFilterGroup(title, prefix, values, selected) {
  if (!values.length) return null;
  const group = el("details", "generation-filter-group");
  const active = values.filter((value) => selected.has(`${prefix}:${value}`)).length;
  group.open = active > 0;
  group.append(el("summary", "", `${title}${active ? ` · ${active} selected` : ""}`));
  const options = el("div", "generation-filter-options");
  for (const value of values) {
    const label = el("label", "generation-filter-option");
    const input = document.createElement("input");
    input.type = "checkbox";
    input.dataset.filter = `${prefix}:${value}`;
    input.checked = selected.has(input.dataset.filter);
    input.onchange = updateGenerationRuleState;
    label.append(input, el("span", "mono", value.replaceAll("_", " ")));
    options.append(label);
  }
  group.append(options);
  return group;
}

function renderGenerationFilters(payload) {
  const selected = new Set(selectedGenerationFilters());
  const options = payload.filter_options || {};
  const groups = $("generation-filter-groups");
  groups.replaceChildren();
  for (const group of [
    renderGenerationFilterGroup("Phenomena", "phenomenon", options.phenomena || [], selected),
    renderGenerationFilterGroup("Declared categories", "category", options.categories || [], selected),
    renderGenerationFilterGroup("Emitted fact types", "fact", options.fact_types || [], selected),
    renderGenerationFilterGroup("Slot types", "slot_type", options.slot_types || [], selected),
  ]) {
    if (group) groups.append(group);
  }

  const health = payload.health || {};
  const panel = $("generation-health");
  panel.replaceChildren(
    el(
      "div",
      "generation-health-summary mono",
      `Structural coverage ${health.structural_covered || 0}/${health.structural_total || 0} ` +
      `(${((health.structural_coverage || 0) * 100).toFixed(1)}%) · ` +
      `${health.failed_attempts || 0} failed fresh attempts · ` +
      `${((health.failure_rate || 0) * 100).toFixed(1)}% failure rate`,
    ),
  );
  if ((health.top_failures || []).length) {
    const failures = el("details", "generation-health-failures");
    failures.append(el("summary", "", "Most frequent generation blockers"));
    for (const failure of health.top_failures) {
      failures.append(
        el(
          "div",
          "generation-health-failure",
          `${failure.count}× · ${failure.cause} · ${failure.rules.length} rule(s)`,
        ),
      );
    }
    panel.append(failures);
  }
}

function newProbeProgressId() {
  return crypto.getRandomValues(new Uint32Array(3)).join("-");
}

function watchProbeProgress(progressId) {
  state.stopProbeProgress?.();
  const box = $("generation-probe-progress");
  const label = $("generation-probe-stage");
  const bar = $("generation-probe-bar");
  const count = $("generation-probe-count");
  const elapsed = $("generation-probe-elapsed");
  const detail = $("generation-probe-slot");
  const select = $("generation-filler");
  const refreshing = state.generationExplorationReady;
  if (!refreshing && !select.value) select.replaceChildren(new Option("Loading lexicon probes…", ""));
  const title = refreshing ? "Refreshing lexicon probes" : "Loading lexicon probes";
  const stages = {
    premises: "Checking premise rules", asks: "Checking ask rules",
    history: "Reading generation history", cache: "Checking saved probes",
    compatibility: "Matching entries to rules", sorting: "Sorting matches",
    saving: "Saving matches", grouping: "Grouping entries", entries: "Preparing entries",
  };
  const started = performance.now();
  let polling = false;
  let canPoll = true;
  function show({stage, completed, total, rule, slot, checked, candidates}) {
    const text = stages[stage] ? `${title} · ${stages[stage]}` : `${title}…`;
    if (label.textContent !== text) label.textContent = text;
    detail.hidden = stage !== "compatibility";
    detail.textContent = rule && slot && candidates
      ? `${rule} · ${slot} · ${checked.toLocaleString()} / ${candidates.toLocaleString()} candidates checked`
      : "";
    if (total > 0) {
      bar.max = total;
      bar.value = completed;
      count.textContent = `${completed.toLocaleString()} / ${total.toLocaleString()} ` +
        `${stage === "entries" ? "entries" : "rules"} · ${Math.floor(100 * completed / total)}%`;
    } else {
      bar.removeAttribute("value");
      count.textContent = "";
    }
  }
  async function tick() {
    if (document.hidden || state.generateTab !== "premise" ||
        !document.body.classList.contains("generate-mode")) return;
    box.classList.remove("hidden");
    elapsed.textContent = `${Math.floor((performance.now() - started) / 1000)}s elapsed`;
    if (polling || !canPoll) return;
    polling = true;
    try {
      const snapshot = await api("GET", `/api/generation/exploration/progress?progress_id=${progressId}`);
      if (state.stopProbeProgress !== stop) return;
      if (snapshot.detail) canPoll = false; // Older Designer servers still serve the catalogue.
      else show(snapshot);
    } catch {
      // Progress is optional. Only the catalogue request can fail the load.
    } finally {
      polling = false;
    }
  }
  const timer = setInterval(tick, 500);
  function stop() {
    clearInterval(timer);
    state.stopProbeProgress = null;
    select.removeAttribute("aria-busy");
    box.classList.add("hidden");
  }
  state.stopProbeProgress = stop;
  select.setAttribute("aria-busy", "true");
  show({});
  elapsed.textContent = "0s elapsed";
  // Skip the flash on short updates after generating or reviewing a specimen.
  if (!refreshing) box.classList.remove("hidden");
  return stop;
}

async function loadGenerationExploration(revision = state.generationRevision, progressId = newProbeProgressId()) {
  const stop = watchProbeProgress(progressId);
  const current = () => revision === state.generationRevision && state.stopProbeProgress === stop;
  try {
    const payload = await api("GET", `/api/generation/exploration?view=workbench&progress_id=${progressId}`);
    if (!current()) return;
    if (payload.detail) throw new Error(payload.detail);
    renderGenerationExploration(payload);
  } catch (error) {
    if (!current()) return;
    if (!state.generationExplorationReady) {
      const select = $("generation-filler");
      if (!select.value) select.replaceChildren(new Option("Lexicon probes unavailable", ""));
      throw error;
    }
    setStatus(error.message, "err");
  } finally {
    if (state.stopProbeProgress === stop) stop();
  }
}

function renderGenerationExploration(payload) {
  for (const filler of payload.fillers) {
    filler.compatible_rules = filler.compatible_rule_indices.map((index) => payload.rules[index].id);
    delete filler.compatible_rule_indices;
  }
  state.generationExploration = payload;
  renderGenerationFilters(payload);
  const select = $("generation-filler");
  const priorSelection = select.value;
  const options = document.createDocumentFragment();
  const automatic = el(
    "option",
    "",
    "Least-explored compatible lexicon entry",
  );
  automatic.value = "";
  options.append(automatic);
  const rank = {
    never_generated: 0,
    attempted_failed: 1,
    generated_unreviewed: 2,
    reviewed: 3,
  };
  const fillers = [...(payload.fillers || [])].sort((a, b) =>
    (a.attempt_count || 0) - (b.attempt_count || 0)
    || (rank[a.status] ?? 9) - (rank[b.status] ?? 9)
    || a.identity.localeCompare(b.identity)
  );
  for (const filler of fillers) {
    const option = el("option", "", explorationLabel(filler));
    option.value = filler.identity;
    options.append(option);
  }
  select.replaceChildren(options);
  if (fillers.some((filler) => filler.identity === priorSelection)) {
    select.value = priorSelection;
  }
  select.onchange = updateGenerationRuleState;

  const ruleCounts = payload.summary?.rules || {};
  const fillerCounts = payload.summary?.fillers || {};
  const premiseRules = (payload.rules || []).filter((rule) => rule.generation !== "safety");
  const supported = premiseRules.filter((rule) => rule.supported).length;
  $("generation-coverage").textContent =
    `${supported}/${premiseRules.length} premise rules realizable · ` +
    `${(payload.rules || []).length - premiseRules.length} safety boundaries · ` +
    `${ruleCounts.never_generated || 0} untouched rules · ` +
    `${ruleCounts.attempted_failed || 0} attempted, not realized · ` +
    `${ruleCounts.generated_unreviewed || 0} generated, unreviewed · ` +
    `${ruleCounts.reviewed || 0} reviewed · ` +
    `${fillerCounts.never_generated || 0}/${(payload.fillers || []).length} ` +
    `reachable lexicon entries untouched · ` +
    `${fillerCounts.attempted_failed || 0} attempted, not realized · ` +
    `${payload.health?.structural_covered || 0}/${payload.health?.structural_total || 0} structural outcomes covered`;
  state.generationExplorationReady = true;
  updateGenerationRuleState();
}

function selectedGenerationRule() {
  const id = $("generation-rule").value;
  return state.generationRules.find((rule) => rule.id === id) || null;
}

function selectedGenerationMode() {
  return $("generation-mode").value || "strict";
}

function selectedGenerationFiller() {
  const identity = $("generation-filler").value;
  return (state.generationExploration.fillers || [])
    .find((filler) => filler.identity === identity) || null;
}

function renderGenerationExplorationSelection(rule, filler) {
  const box = $("generation-exploration-selection");
  box.replaceChildren();
  const ruleStatus = (state.generationExploration.rules || [])
    .find((item) => item.id === rule?.id);
  const mode = selectedGenerationMode();
  const filters = selectedGenerationFilters();
  const objective = selectedGenerationObjective().replaceAll("_", " ");
  box.append(
    el(
      "span",
      "mono",
      mode === "lexical_boundary"
        ? "lexical boundary: one category-gated slot may draw from its broader declared root sense"
        : mode === "safety_boundary"
        ? "negative boundary: generate an invalid surface that a consume-only safety rule must intercept"
        : ruleStatus
        ? `rule ${ruleStatus.status.replaceAll("_", " ")} · generated ${ruleStatus.generated_count} · failed ${ruleStatus.failed_count || 0} · reviewed ${ruleStatus.reviewed_count} · validated ${ruleStatus.validated_count || 0} · structure ${ruleStatus.structural_covered}/${ruleStatus.structural_total}`
        : `rule frontier: ${objective}, with seeded tie-breaking`,
    ),
  );
  if (mode === "lexical_boundary") {
    box.append(
      el(
        "span",
        "mono",
        "boundary probes do not count as strict rule or lexicon coverage",
      ),
    );
  } else if (filler) {
    box.append(
      el(
        "span",
        "mono",
        `lexicon ${filler.status.replaceAll("_", " ")} · generated ${filler.generated_count} · failed ${filler.failed_count || 0} · reviewed ${filler.reviewed_count}`,
      ),
      generationSourceControl(filler.source),
    );
  } else {
    box.append(
      el("span", "mono", "lexicon frontier: least generated compatible entry"),
    );
  }
  if (mode === "strict" && filters.length) {
    box.append(
      el("span", "mono", `all filters required: ${filters.join(" · ")}`),
    );
  }
}

function updateGenerationRuleState() {
  const rule = selectedGenerationRule();
  const filler = selectedGenerationFiller();
  const strict = selectedGenerationMode() === "strict";
  const safetyMode = selectedGenerationMode() === "safety_boundary";
  const filters = selectedGenerationFilters();
  const ruleStatus = (state.generationExploration.rules || [])
    .find((item) => item.id === rule?.id);
  const blocker = $("generation-blocker");
  const blocked = rule && rule.supported === false && !(
    safetyMode && rule.generation === "safety"
  );
  const incompatible = Boolean(
    strict && rule && filler && !filler.compatible_rules.includes(rule.id),
  );
  const filteredOut = Boolean(
    strict && ruleStatus && !generationRuleMatchesFilters(ruleStatus, filters),
  );
  const eligibleRules = (state.generationExploration.rules || []).filter(
    (item) => item.supported && generationRuleMatchesFilters(item, filters),
  );
  const fillerFilteredOut = Boolean(
    strict && !rule && filler && !eligibleRules.some(
      (item) => filler.compatible_rules.includes(item.id),
    ),
  );
  blocker.classList.toggle(
    "hidden", !blocked && !incompatible && !filteredOut && !fillerFilteredOut,
  );
  blocker.textContent = blocked
    ? rule.blockers.join(" · ")
    : incompatible
      ? `${filler.identity} cannot fill a supported slot in ${rule.id}`
      : filteredOut
        ? `${rule.id} does not satisfy every selected structural filter`
        : fillerFilteredOut
          ? `${filler.identity} cannot fill any rule left by the selected filters`
      : "";
  $("generation-next").disabled = Boolean(
    !state.generationPremisesReady || (strict && !state.generationExplorationReady) ||
    blocked || incompatible || filteredOut || fillerFilteredOut ||
    (strict && !rule && !eligibleRules.length) ||
    (safetyMode && !rule && !state.generationRules.length),
  );
  $("generation-filler").disabled = !strict || !state.generationExplorationReady;
  $("generation-objective").disabled = !strict || !state.generationExplorationReady;
  document.querySelectorAll(
    "#generation-filter-groups input[data-filter]",
  ).forEach((node) => { node.disabled = !strict || !state.generationExplorationReady; });
  renderGenerationExplorationSelection(rule, filler);
}

function generationFactCard(fact, index) {
  const extraNodes = [];
  if (fact.derivation) {
    const detail = el("details", "generation-fact-derivation");
    detail.append(el("summary", "", "How this fact was derived"));
    const templates = fact.derivation.templates || {};
    for (const [field, expression] of Object.entries(templates)) {
      const resolved = Object.prototype.hasOwnProperty.call(fact.fields, field)
        ? fact.fields[field]
        : null;
      detail.append(
        el(
          "code",
          "generation-fact-derivation-row",
          `${field}: ${JSON.stringify(expression)} → ${JSON.stringify(resolved)}`,
        ),
      );
    }
    const bindings = fact.derivation.bindings || {};
    if (Object.keys(bindings).length) {
      detail.append(
        el(
          "code",
          "generation-fact-derivation-bindings",
          `bindings: ${JSON.stringify(bindings)}`,
        ),
      );
    }
    extraNodes.push(detail);
  }
  if (window.RulekitFactView) {
    return window.RulekitFactView.renderFactCard(fact, {
      indexLabel: `fact ${index + 1}`,
      extraClass: "fact generation-fact",
      onOpenSource: (src) => openGenerationSource(src),
      extraNodes,
    });
  }
  const card = el("div", "fact generation-fact");
  card.append(el("span", "type", fact.type), ...extraNodes);
  return card;
}

function editableSourceNode(source) {
  if (!source || !source.path) return null;
  const domNode = Array.from(document.querySelectorAll("#file-tree .file"))
    .find((node) => node.dataset.path === source.path);
  if (domNode) return domNode;
  return state.projectDocs.some((d) => d.path === source.path) ? { dataset: { path: source.path }, _virtual: true } : null;
}

async function navigateToEditorSource(source, { pushHistory = true } = {}) {
  if (!source || !source.path) return false;
  let node = editableSourceNode(source);
  if (!node) return false;
  if (node._virtual) {
    const filter = $("file-tree-filter");
    if (filter && filter.value) {
      filter.value = "";
      renderFileTree("");
    }
    node = Array.from(document.querySelectorAll("#file-tree .file"))
      .find((n) => n.dataset.path === source.path) || null;
  }
  setSidebarOpen(true);
  const targetLine = source.line || 1;
  const prevLoc = state.currentDoc ? { path: state.currentDoc, line: editorCurrentLine() } : null;
  const sameDoc = source.path === state.currentDoc;
  if (!sameDoc) {
    const ok = await openDoc(source.path, node);
    if (!ok) return false;
  }
  if (pushHistory && prevLoc && (!sameDoc || prevLoc.line !== targetLine)) {
    pushEditorLocation(prevLoc);
  }
  window.RulekitEditor?.gotoLine(targetLine);
  window.RulekitEditorHelp?.refresh();
  return true;
}

async function editorHistoryBack() {
  if (!state.editorBackStack.length) return;
  const target = state.editorBackStack[state.editorBackStack.length - 1];
  const current = state.currentDoc
    ? { path: state.currentDoc, line: editorCurrentLine() }
    : null;
  const ok = await navigateToEditorSource(target, { pushHistory: false });
  if (!ok) return;
  state.editorBackStack.pop();
  if (current) state.editorForwardStack.push(current);
  updateEditorHistoryButtons();
}

async function editorHistoryForward() {
  if (!state.editorForwardStack.length) return;
  const target = state.editorForwardStack[state.editorForwardStack.length - 1];
  const current = state.currentDoc
    ? { path: state.currentDoc, line: editorCurrentLine() }
    : null;
  const ok = await navigateToEditorSource(target, { pushHistory: false });
  if (!ok) return;
  state.editorForwardStack.pop();
  if (current) state.editorBackStack.push(current);
  updateEditorHistoryButtons();
}

async function openRuleInGenerate(ruleId, ruleKind) {
  setGenerateTab(ruleKind === "ask" ? "ask" : "premise");
  setView("generate");
  const selectRule = () => {
    if (ruleKind === "ask") {
      const sel = $("generation-ask");
      if (sel && Array.from(sel.options).some((o) => o.value === ruleId)) {
        sel.value = ruleId;
        updateAskGenerationState();
      }
    } else {
      const sel = $("generation-rule");
      if (sel && Array.from(sel.options).some((o) => o.value === ruleId)) {
        sel.value = ruleId;
        updateGenerationRuleState();
      }
    }
  };
  selectRule();
  if (state.generationLoad) {
    try { await state.generationLoad; } catch {}
    selectRule();
  }
}

async function openGenerationSource(source) {
  await navigateToEditorSource(source, { pushHistory: true });
}

window.RulekitEditorBridge = {
  navigateToSource: navigateToEditorSource,
  pushCurrentLocation: pushCurrentEditorLocation,
  historyBack: editorHistoryBack,
  historyForward: editorHistoryForward,
  openExplore(mode, query, display = null) {
    setView("explore");
    window.RulekitExplore?.visit(mode, query, display ? { display } : {});
  },
  openInGenerate: openRuleInGenerate,
};

function generationSourceControl(source, compactLabel = null) {
  const fullLabel = `${source.label} · ${source.path.split("/").pop()}:${source.line}`;
  const label = compactLabel || fullLabel;
  const node = editableSourceNode(source);
  if (!node) {
    const unavailable = el("span", "generation-source unavailable", label);
    unavailable.title = `${fullLabel}. Source is outside the editable pack-document allowlist`;
    return unavailable;
  }
  const button = el("button", "generation-source", label);
  button.type = "button";
  if (compactLabel) button.title = fullLabel;
  button.onclick = () => openGenerationSource(source);
  return button;
}

function initializeGenerationDefects() {
  const box = $("generation-defects");
  for (const [kind, label, help] of GENERATION_DEFECTS) {
    const control = el("label", "generation-defect");
    control.title = help;
    const input = document.createElement("input");
    input.type = "checkbox";
    input.value = kind;
    input.title = help;
    input.setAttribute("aria-label", `${label}. ${help}`);
    input.dataset.requiresFact = String(
      ["unexpected_fact", "incorrect_fact_field", "missing_fact_context"].includes(kind),
    );
    input.onchange = () => {
      clearGenerationHypotheses();
      updateGenerationReviewState();
    };
    const hint = el("span", "generation-defect-help", "?");
    hint.title = help;
    hint.setAttribute("aria-label", help);
    control.append(input, document.createTextNode(label), hint);
    box.append(control);
  }
  $("generation-attachment").onchange = () => {
    clearGenerationHypotheses();
    updateGenerationReviewState();
  };
}

function selectedGenerationAttachment() {
  const raw = $("generation-attachment").value || "sentence";
  if (raw === "sentence") return { kind: "sentence", index: null };
  const [kind, index] = raw.split(":");
  return { kind, index: Number(index) };
}

function selectedGenerationDefects() {
  const attachment = selectedGenerationAttachment();
  const displayedFact = attachment.kind === "fact"
    ? state.candidate?.facts[attachment.index]
    : null;
  const fact = displayedFact
    ? {
        type: displayedFact.type,
        fields: displayedFact.fields,
        source: displayedFact.source,
        sentence: displayedFact.sentence,
        ...(displayedFact.source_ref
          ? { source_ref: displayedFact.source_ref }
          : {}),
        ...(displayedFact.derivation
          ? { derivation: displayedFact.derivation }
          : {}),
      }
    : null;
  return Array.from(
    document.querySelectorAll("#generation-defects input:checked"),
  ).filter((input) =>
    !input.disabled
    && (input.dataset.requiresFact !== "true" || attachment.kind === "fact")
  ).map((input) => ({
    kind: input.value,
    attachment,
    ...(fact ? { fact } : {}),
  }));
}

function populateGenerationAttachments(candidate) {
  const select = $("generation-attachment");
  select.replaceChildren();
  const sentence = el("option", "", "Whole sentence");
  sentence.value = "sentence";
  select.append(sentence);
  for (const premise of candidate.premises) {
    const option = el(
      "option",
      "",
      `${premise.kind} ${premise.index + 1}: ${premise.expression}`,
    );
    option.value = `${premise.kind}:${premise.index}`;
    select.append(option);
  }
  candidate.facts.forEach((fact, index) => {
    const option = el(
      "option",
      "",
      `fact ${index + 1}: ${fact.type} ${JSON.stringify(fact.fields)}`,
    );
    option.value = `fact:${index}`;
    select.append(option);
  });
}

function clearGenerationHypotheses(detail = "") {
  state.hypotheses = [];
  $("generation-hypotheses").classList.toggle("hidden", !detail);
  $("generation-hypothesis-summary").textContent = detail;
  $("generation-hypothesis-list").replaceChildren();
}

function updateGenerationReviewState() {
  const hasVerdict = Boolean(state.reviewVerdict);
  const hasDefects = selectedGenerationDefects().length > 0;
  const locked = state.reviewRecorded;
  const unavailable = !state.candidate || locked;
  document.querySelectorAll(
    ".generation-review .review-verdicts button",
  ).forEach((button) => {
    button.disabled = unavailable;
  });
  const attachmentKind = selectedGenerationAttachment().kind;
  document.querySelectorAll("#generation-defects input").forEach((input) => {
    input.disabled = unavailable
      || (input.dataset.requiresFact === "true" && attachmentKind !== "fact");
  });
  $("generation-attachment").disabled = unavailable;
  $("generation-note").disabled = unavailable;
  for (const id of [
    "generation-premise-interpretation-judgment",
    "generation-premise-result-judgment",
    "generation-premise-naturalness",
  ]) $(id).disabled = unavailable;
  $("generation-interpretation").disabled = unavailable;
  $("generation-rule-suggestion").disabled = unavailable;
  $("generation-form-hypotheses").disabled =
    unavailable || !state.candidate?.target_rule || !hasVerdict || !hasDefects;
  $("generation-save-review").disabled = unavailable || !hasVerdict
    || (state.reviewVerdict === "valid" && state.candidate?.target_status === "ambiguous");
}

function generationStatus(candidate) {
  switch (candidate.safety_outcome) {
    case "intercepted": return "Intercepted · no target facts";
    case "leaked": return "Safety failure · premise or fact admitted";
    case "missed": return "Safety failure · target did not intercept";
    default: return candidate.target_status;
  }
}

function generationStatusClass(candidate) {
  if (!candidate.safety_outcome) return candidate.target_status;
  return candidate.safety_outcome === "intercepted" ? "intercepted" : "absent";
}

function renderGenerationPremises(candidate) {
  const summary = $("generation-premise-summary");
  const sentenceReview = !candidate.target_rule;
  const boundary = candidate.generation_mode === "lexical_boundary";
  $("generation-premise-title").textContent = sentenceReview
    ? "Reading evidence"
    : boundary
      ? "Target premise boundary"
      : candidate.target_status === "matched"
        ? "Why the target premise matched"
        : "Target premise result";
  const specificity = candidate.target_specificity
    ? candidate.target_specificity.join("/")
    : "unavailable";
  summary.textContent = sentenceReview
    ? "no target rule selected · no rule coverage claimed"
    : boundary
      ? `${candidate.lexical_relaxations?.length || 0} lexical gate(s) relaxed · target ${candidate.target_status}`
      : `specificity ${specificity} · ${candidate.consumed_units.length} consumed unit(s)`;

  if (candidate.safety_outcome) {
    $("generation-premise-title").textContent = "Negative control · safety rule";
    summary.textContent = generationStatus(candidate) + " · excluded from positive premise coverage";
  }
  const list = $("generation-premise-list");
  list.replaceChildren();
  if (sentenceReview) {
    list.append(
      el(
        "div",
        "generation-premise unverified",
        "This review preserves the sentence and its ordinary Reading evidence without asserting that any premise rule consumed it.",
      ),
    );
    return;
  }
  if (candidate.target_source) {
    const target = el("div", "generation-target-source");
    target.append(el("span", "dim", "Target declaration"), generationSourceControl(candidate.target_source));
    list.append(target);
  }
  const targetAvailability = state.generationRules.find(
    (rule) => rule.id === candidate.target_rule,
  );
  for (const premise of candidate.premises) {
    const card = el("article", `generation-premise ${premise.status}`);
    const heading = el("div", "generation-premise-row");
    heading.append(
      el("span", `generation-premise-status ${premise.status}`, premise.status),
      el("code", "", premise.expression),
    );
    if (premise.binding) {
      heading.append(el("span", "generation-binding mono", `→ ${premise.binding}`));
    }
    card.append(heading, el("div", "generation-premise-reason", premise.reason));
    if (premise.category_path.length) {
      card.append(
        el("div", "generation-category-path mono", premise.category_path.join(" → ")),
      );
    }
    if (premise.consumed.length) {
      card.append(
        el("div", "dim mono", `consumed unit ${premise.consumed.join(", ")}`),
      );
    }
    if (premise.sources.length) {
      const sources = el("div", "generation-sources");
      for (const source of premise.sources) {
        sources.append(generationSourceControl(source));
      }
      card.append(sources);
    }
    if (
      targetAvailability?.supported
      && candidate.generation_mode !== "lexical_boundary"
      && premise.slot
      && candidate.requested_bindings[premise.slot]
    ) {
      const reroll = el(
        "button",
        "generation-reroll-slot",
        `Reroll only ${premise.slot}`,
      );
      reroll.type = "button";
      reroll.onclick = () => generateMinimalPair(premise.slot, reroll);
      card.append(reroll);
    }
    list.append(card);
  }
}

function minimalPairSide(label, candidate, rerollSlot) {
  const side = el("article", "generation-pair-side");
  const heading = el("div", "generation-pair-heading");
  heading.append(
    el("span", "pane-title", label),
    el("span", `generation-status ${generationStatusClass(candidate)}`, generationStatus(candidate)),
  );
  side.append(
    heading,
    el("div", "generation-pair-sentence", candidate.sentence),
    el(
      "div",
      "dim mono",
      `${rerollSlot} = ${candidate.requested_bindings[rerollSlot] ?? "unbound"}`,
    ),
  );
  const table = el("div", "generation-pair-premises");
  for (const premise of candidate.premises) {
    const row = el("div", `generation-pair-premise ${premise.status}`);
    row.append(
      el("span", `generation-premise-status ${premise.status}`, premise.status),
      el("code", "", premise.expression),
      el("span", "mono", premise.binding || "—"),
    );
    table.append(row);
  }
  side.append(table);
  return side;
}

function renderMinimalPair(before, response) {
  const after = response.candidate;
  state.minimalPair = { before, after, rerollSlot: response.reroll_slot };
  $("generation-minimal-pair-summary").textContent =
    `${response.reroll_slot} changed · ${Object.keys(response.locked_bindings).length} other slot(s) locked`;
  const grid = $("generation-minimal-pair-grid");
  grid.replaceChildren(
    minimalPairSide("Pinned specimen", before, response.reroll_slot),
    minimalPairSide("One-slot reroll", after, response.reroll_slot),
  );
  $("generation-minimal-pair").classList.remove("hidden");
}

async function generateMinimalPair(slot, button) {
  const before = state.candidate;
  if (!before) return;
  button.disabled = true;
  setStatus(`rerolling ${slot} while every other slot stays locked…`);
  try {
    const response = await api("POST", "/api/generation/minimal-pair", {
      rule_id: before.target_rule,
      base_seed: before.seed,
      original_bindings: before.requested_bindings,
      reroll_slot: slot,
    });
    if (response.detail) {
      setStatus(response.detail, "err");
      return;
    }
    renderMinimalPair(before, response);
    await loadGenerationExploration();
    setStatus(
      `${slot}: ${before.requested_bindings[slot]} → ${response.candidate.requested_bindings[slot]}`,
      "ok",
    );
  } catch (exc) {
    setStatus(`minimal-pair generation failed: ${exc}`, "err");
  } finally {
    button.disabled = false;
  }
}

function canonicalValue(value) {
  if (Array.isArray(value)) return value.map(canonicalValue);
  if (value && typeof value === "object") {
    return Object.fromEntries(
      Object.keys(value).sort().map((key) => [key, canonicalValue(value[key])]),
    );
  }
  return value;
}

function sameValue(left, right) {
  return JSON.stringify(canonicalValue(left)) === JSON.stringify(canonicalValue(right));
}

function premiseDiffValue(candidate) {
  return candidate.premises.map((premise) => ({
    kind: premise.kind,
    index: premise.index,
    expression: premise.expression,
    status: premise.status,
    binding: premise.binding,
    reason: premise.reason,
    category_path: premise.category_path,
  }));
}

function describePremises(candidate) {
  return candidate.premises.map((premise) =>
    `${premise.expression}=${premise.status}${premise.binding ? ` → ${premise.binding}` : ""}`
  ).join(" · ") || "none";
}

function describeFacts(candidate) {
  return candidate.facts.map((fact) => {
    const evidence = {...fact.fields};
    if (fact.attribution) evidence.attribution = fact.attribution;
    if (fact.scope) evidence.scope = fact.scope;
    return `${fact.type} ${JSON.stringify(canonicalValue(evidence))} @ ${fact.source}`;
  }).join(" · ") || "none";
}

function describeCollisions(candidate) {
  return candidate.collisions.map((collision) =>
    `${collision.a_source} ↔ ${collision.b_source}: ${JSON.stringify(collision.key)}`
  ).join(" · ") || "none";
}

function renderGenerationRetest(before, after) {
  const rows = [
    {
      label: "Registry",
      beforeValue: before.registry_fingerprint,
      afterValue: after.registry_fingerprint,
      beforeText: before.registry_fingerprint.slice(0, 16),
      afterText: after.registry_fingerprint.slice(0, 16),
    },
    {
      label: "Target rule",
      beforeValue: [generationStatus(before), before.target_specificity],
      afterValue: [generationStatus(after), after.target_specificity],
      beforeText: `${generationStatus(before)} · specificity ${before.target_specificity?.join("/") || "n/a"}`,
      afterText: `${generationStatus(after)} · specificity ${after.target_specificity?.join("/") || "n/a"}`,
    },
    {
      label: "Premises",
      beforeValue: premiseDiffValue(before),
      afterValue: premiseDiffValue(after),
      beforeText: describePremises(before),
      afterText: describePremises(after),
    },
    {
      label: "Co-firing rules",
      beforeValue: before.actual_rule_ids,
      afterValue: after.actual_rule_ids,
      beforeText: before.actual_rule_ids.join(", ") || "none",
      afterText: after.actual_rule_ids.join(", ") || "none",
    },
    {
      label: "Emitted facts",
      beforeValue: before.facts,
      afterValue: after.facts,
      beforeText: describeFacts(before),
      afterText: describeFacts(after),
    },
    {
      label: "Collisions",
      beforeValue: before.collisions,
      afterValue: after.collisions,
      beforeText: describeCollisions(before),
      afterText: describeCollisions(after),
    },
    {
      label: "Deficiencies",
      beforeValue: before.deficiencies,
      afterValue: after.deficiencies,
      beforeText: before.deficiencies.join(" · ") || "none",
      afterText: after.deficiencies.join(" · ") || "none",
    },
  ];
  const changed = rows.filter((row) =>
    !sameValue(row.beforeValue, row.afterValue)
  ).length;
  $("generation-retest-summary").textContent =
    `${changed}/${rows.length} changed · identical sentence preserved`;
  const diff = $("generation-retest-diff");
  diff.replaceChildren();
  const head = el("div", "generation-diff-row generation-diff-head");
  head.append(el("div", "", "Surface"), el("div", "", "Before"), el("div", "", "After"));
  diff.append(head);
  for (const row of rows) {
    const rowChanged = !sameValue(row.beforeValue, row.afterValue);
    const line = el("div", `generation-diff-row ${rowChanged ? "changed" : "unchanged"}`);
    const label = el("div", "generation-diff-label", row.label);
    label.append(el("span", "generation-diff-badge", rowChanged ? "changed" : "same"));
    line.append(
      label,
      el("div", "generation-diff-value", row.beforeText),
      el("div", "generation-diff-value", row.afterText),
    );
    diff.append(line);
  }
  $("generation-retest").classList.remove("hidden");
}

function renderGenerationHypotheses(detail = "") {
  const section = $("generation-hypotheses");
  const list = $("generation-hypothesis-list");
  list.replaceChildren();
  section.classList.remove("hidden");
  $("generation-hypothesis-summary").textContent = state.hypotheses.length
    ? (
      `${state.hypotheses.length} source-linked suggestion(s) · ` +
      (
        state.reviewRecorded
          ? "recorded; use Review history → Edit for corrections"
          : "no automatic edits"
      )
    )
    : detail;

  for (const hypothesis of state.hypotheses) {
    const card = el("article", "generation-hypothesis");
    card.append(
      el("div", "generation-hypothesis-claim", hypothesis.claim),
      el(
        "div",
        "dim mono",
        `attached to ${hypothesis.premise.kind}` +
          (hypothesis.premise.index === null
            ? ""
            : ` ${hypothesis.premise.index + 1}`),
      ),
    );
    const observations = el("ul", "generation-hypothesis-observations");
    for (const observation of hypothesis.observations) {
      observations.append(el("li", "", observation));
    }
    card.append(observations);

    if (hypothesis.sources.length) {
      const sources = el("div", "generation-sources");
      for (const source of hypothesis.sources) {
        sources.append(generationSourceControl(source));
      }
      card.append(sources);
    }

    const controls = el("div", "generation-hypothesis-controls");
    const editableSource = hypothesis.sources.find(
      (source) => editableSourceNode(source),
    );
    if (editableSource) {
      const open = el("button", "generation-hypothesis-open", "Open in editor");
      open.type = "button";
      open.onclick = () => openGenerationSource(editableSource);
      controls.append(open);
    }
    const status = el("div", "generation-hypothesis-statuses");
    for (const value of HYPOTHESIS_STATUSES) {
      const button = el(
        "button",
        value === hypothesis.status ? "selected" : "",
        value,
      );
      button.type = "button";
      button.disabled = state.reviewRecorded;
      button.onclick = () => {
        if (state.reviewRecorded) return;
        hypothesis.status = value;
        renderGenerationHypotheses();
      };
      status.append(button);
    }
    const note = el("textarea", "generation-hypothesis-note");
    note.maxLength = 4000;
    note.placeholder = "Optional hypothesis note";
    note.value = hypothesis.note || "";
    note.disabled = state.reviewRecorded;
    note.oninput = () => { hypothesis.note = note.value; };
    controls.append(status, note);
    card.append(controls);
    list.append(card);
  }
}

async function formGenerationHypotheses() {
  const candidate = state.candidate;
  const defects = selectedGenerationDefects();
  if (!candidate?.target_rule || !state.reviewVerdict || !defects.length) return;
  const button = $("generation-form-hypotheses");
  button.disabled = true;
  setStatus("replaying matcher evidence and forming bounded hypotheses…");
  try {
    const response = await api("POST", "/api/generation/hypotheses", {
      rule_id: candidate.target_rule,
      target_units: candidate.target_units || [],
      sentence: candidate.sentence,
      seed: candidate.seed,
      requested_bindings: candidate.requested_bindings,
      attempts: candidate.attempts,
      origin: candidate.origin || "generated",
      generation_mode: candidate.generation_mode || "strict",
      lexical_relaxations: candidate.lexical_relaxations || [],
      context_before: candidate.context_before || [],
      context_after: candidate.context_after || [],
      verdict: state.reviewVerdict,
      defects,
    });
    if (response.detail && !response.hypotheses) {
      throw new Error(response.detail);
    }
    state.hypotheses = response.hypotheses || [];
    renderGenerationHypotheses(response.detail || "");
    setStatus(
      state.hypotheses.length
        ? `${state.hypotheses.length} advisory hypothesis suggestion(s)`
        : response.detail,
      state.hypotheses.length ? "ok" : undefined,
    );
  } catch (exc) {
    clearGenerationHypotheses(String(exc));
    setStatus(`hypothesis formation failed: ${exc}`, "err");
  } finally {
    updateGenerationReviewState();
  }
}

function renderGenerationCandidate(
  candidate,
  { resetRetest = true, preserveReview = false } = {},
) {
  const sentenceReview = !candidate.target_rule;
  const generationMode = candidate.generation_mode || "strict";
  const priorAttachment = preserveReview
    ? $("generation-attachment").value
    : "sentence";
  state.candidate = candidate;
  updateSaveRetestState();
  state.minimalPair = null;
  $("generation-minimal-pair").classList.add("hidden");
  $("generation-minimal-pair-grid").replaceChildren();
  $("generation-minimal-pair-summary").textContent = "";
  if (resetRetest) {
    $("generation-retest").classList.add("hidden");
    $("generation-retest-diff").replaceChildren();
    $("generation-retest-summary").textContent = "";
  }
  $("generation-empty").classList.add("hidden");
  $("generation-candidate").classList.remove("hidden");
  $("generation-target").textContent =
    candidate.target_rule || "Sentence-level interpretation review";
  $("generation-description").textContent = candidate.target_description || "";
  $("generation-review-title").textContent = sentenceReview
    ? "Sentence meaning review"
    : "Human review";
  $("generation-note").placeholder = sentenceReview
    ? "What is ambiguous, unsupported, or otherwise worth preserving?"
    : "What premise or emitted fact appears correct or defective?";
  if (candidate.safety_outcome) {
    $("generation-review-title").textContent = "Safety check review";
    $("generation-note").placeholder = "Did the rule block the unsupported reading without admitting a fact?";
  }
  const sentenceBox = $("generation-sentence");
  sentenceBox.replaceChildren();
  for (const context of candidate.context_before || []) {
    sentenceBox.append(el("div", "generation-context-sentence", context));
  }
  sentenceBox.append(
    el(
      "div",
      candidate.context_before?.length || candidate.context_after?.length
        ? "generation-target-sentence contextual"
        : "generation-target-sentence",
      candidate.sentence,
    ),
  );
  for (const context of candidate.context_after || []) {
    sentenceBox.append(el("div", "generation-context-sentence", context));
  }
  const status = $("generation-status");
  status.textContent = candidate.generation_mode === "strict" && candidate.clean_reading === false && ["matched", "shadowed"].includes(candidate.target_status)
    ? `${candidate.target_status} · incomplete evidence`
    : generationStatus(candidate);
  status.className = `generation-status ${generationStatusClass(candidate)}`;
  $("generation-meta").textContent =
    `${candidate.origin || "generated"} · ${candidate.generator_version} · ` +
    `${generationMode.replaceAll("_", " ")} · ` +
    `seed ${candidate.seed} · ` +
    `${candidate.attempts} attempt(s) · ${candidate.registry_fingerprint.slice(0, 16)}`;
  if (candidate.origin === "generated") {
    $("generation-mode").value = generationMode;
    updateGenerationRuleState();
  }
  const modeNote = $("generation-mode-note");
  modeNote.replaceChildren();
  if (generationMode === "lexical_boundary") {
    const relaxations = candidate.lexical_relaxations || [];
    modeNote.append(
      el(
        "div",
        "mono",
        relaxations.length
          ? `Lexical boundary probe · ${relaxations.map((item) =>
              `${item.slot}=${item.surface}: ${item.requirement} → ${item.broader_domain}`
            ).join(" · ")}`
          : "Lexical boundary mode found no active category gate with an outside filler; this specimen remained strict.",
      ),
      el(
        "div",
        "",
        "A missing target match is an expected boundary observation, not proof that the sentence itself is invalid.",
      ),
    );
    modeNote.classList.remove("hidden");
  } else if (generationMode === "safety_boundary") {
    modeNote.append(
      el("div", "mono", "Negative safety boundary"),
      el(
        "div",
        "",
        "This intentionally invalid surface should be intercepted without emitting a premise fact.",
      ),
    );
    modeNote.classList.remove("hidden");
  } else if (candidate.exploration_target_signature) {
    const observed = candidate.structural_signatures || [];
    const covered = observed.includes(candidate.exploration_target_signature);
    modeNote.append(
      el(
        "div",
        "mono",
        `Structural target · ${candidate.exploration_target_signature}`,
      ),
      el(
        "div",
        covered ? "" : "generation-issue",
        covered
          ? "The generated round trip covered this least-covered outcome."
          : `The sentence realized, but the target outcome was not observed. Observed: ${observed.join(", ") || "none"}.`,
      ),
    );
    modeNote.classList.remove("hidden");
  } else {
    modeNote.classList.add("hidden");
  }
  const probe = $("generation-probe");
  probe.replaceChildren();
  if (candidate.exploration_probe) {
    probe.append(
      el(
        "span",
        "mono",
        `focused lexicon probe: ${candidate.exploration_probe.identity} → ` +
        `${candidate.exploration_probe.surface} in ${candidate.exploration_probe.slot}`,
      ),
      generationSourceControl(candidate.exploration_probe.source),
    );
    probe.classList.remove("hidden");
  } else {
    probe.classList.add("hidden");
  }
  $("generation-seed").value = candidate.seed;
  state.lastGenerationSeed = candidate.seed;
  $("generation-sentence-review-fields").classList.toggle(
    "hidden",
    !sentenceReview,
  );
  $("generation-premise-review-dimensions").classList.toggle(
    "hidden",
    sentenceReview,
  );
  renderGenerationPremises(candidate);
  populateGenerationAttachments(candidate);
  if (
    preserveReview
    && Array.from($("generation-attachment").options)
      .some((option) => option.value === priorAttachment)
  ) {
    $("generation-attachment").value = priorAttachment;
  }

  const matches = $("generation-matches");
  matches.replaceChildren();
  for (const match of candidate.actual_matches) {
    const card = el("div", `generation-match${match.shadowed ? " shadowed" : ""}`);
    card.append(
      el("span", "mono", match.rule_id),
      el("span", "dim", match.shadowed ? "shadowed" : "survived"),
      el("code", "", JSON.stringify(match.bindings)),
      el("span", "dim mono", `consumed: ${match.consumed_surfaces.join(" · ")}`),
    );
    matches.append(card);
  }
  if (!candidate.actual_matches.length) {
    matches.append(el("div", "dim", "no premise rule matched"));
  }

  const safetySection = $("generation-safety-section");
  const safetyBox = $("generation-safety-interceptions");
  const safetyInterceptions = candidate.safety_interceptions || [];
  safetyBox.replaceChildren();
  safetySection.classList.toggle("hidden", !safetyInterceptions.length);
  for (const match of safetyInterceptions) {
    const card = el("div", "generation-match safety");
    card.append(
      el("span", "mono", match.rule_id),
      el("span", "dim", candidate.safety_outcome === "leaked"
        ? "Guard fired but the reading still admitted evidence"
        : "intercepted · emitted no facts"),
      el("code", "", JSON.stringify(match.bindings)),
      el("span", "dim mono", `consumed: ${match.consumed_surfaces.join(" · ")}`),
    );
    safetyBox.append(card);
  }

  const facts = $("generation-facts");
  facts.replaceChildren();
  candidate.facts.forEach((fact, index) => {
    facts.append(generationFactCard(fact, index));
  });
  if (!candidate.facts.length) facts.append(el("div", "dim", "no surviving facts"));

  const issues = $("generation-deficiencies");
  issues.replaceChildren();
  for (const collision of candidate.collisions) {
    issues.append(
      el("div", "generation-issue collision",
        `collision ${collision.a_source} ↔ ${collision.b_source}: ${JSON.stringify(collision.key)}`),
    );
  }
  appendReaderDiagnostics(issues, candidate);
  if (!candidate.collisions.length && !candidate.deficiencies.length) {
    issues.append(el("div", "dim", "none"));
  }

  if (!preserveReview) {
    state.reviewVerdict = null;
    state.reviewRecorded = false;
    document.querySelectorAll(
      ".generation-review .review-verdicts button",
    ).forEach((button) => {
      button.classList.remove("selected");
    });
    document.querySelectorAll("#generation-defects input").forEach((input) => {
      input.checked = false;
    });
    $("generation-note").value = "";
    $("generation-premise-interpretation-judgment").value = "not_reviewed";
    $("generation-premise-result-judgment").value = "not_reviewed";
    $("generation-premise-naturalness").value = "";
    $("generation-interpretation").value = "";
    $("generation-rule-suggestion").value = "";
    $("generation-review-result").textContent = "";
    clearGenerationHypotheses();
  } else if (state.hypotheses.length) {
    renderGenerationHypotheses();
  }
  updateGenerationReviewState();
}

async function saveAndRetest() {
  if (state.editorSaveBusy || !state.currentDoc || !state.candidate) return;
  const before = state.candidate;
  state.editorSaveBusy = true;
  updateSaveRetestState();
  try {
    const saved = await saveCurrentDoc({ rerunTrace: false });
    if (!saved?.ok) return;
    setStatus("retesting the identical pinned sentence…");
    const after = await api("POST", "/api/generation/retest", {
      rule_id: before.target_rule,
      target_units: before.target_units || [],
      sentence: before.sentence,
      seed: before.seed,
      requested_bindings: before.requested_bindings,
      attempts: before.attempts,
      origin: before.origin || "generated",
      generation_mode: before.generation_mode || "strict",
      lexical_relaxations: before.lexical_relaxations || [],
      context_before: before.context_before || [],
      context_after: before.context_after || [],
    });
    if (after.detail) {
      $("generation-retest").classList.remove("hidden");
      $("generation-retest-summary").textContent = "retest failed";
      $("generation-retest-diff").replaceChildren(
        el("div", "generation-issue", after.detail),
      );
      setStatus(`retest failed: ${after.detail}`, "err");
      return;
    }
    if (after.sentence !== before.sentence) {
      throw new Error("retest changed the pinned sentence");
    }
    renderGenerationCandidate(
      after,
      { resetRetest: false, preserveReview: true },
    );
    renderGenerationRetest(before, after);
    setView("generate");
    setStatus(
      `${after.target_rule}: ${generationStatus(before)} → ${generationStatus(after)} on the pinned sentence`,
      "ok",
    );
  } catch (exc) {
    $("generation-retest").classList.remove("hidden");
    $("generation-retest-summary").textContent = "retest failed";
    $("generation-retest-diff").replaceChildren(
      el("div", "generation-issue", String(exc)),
    );
    setStatus(`retest failed: ${exc}`, "err");
  } finally {
    state.editorSaveBusy = false;
    updateSaveRetestState();
  }
}

async function generateNext() {
  const selected = selectedGenerationRule();
  const generationMode = selectedGenerationMode();
  if (
    selected && !selected.supported &&
    !(generationMode === "safety_boundary" && selected.generation === "safety")
  ) return;
  const seedInput = $("generation-seed");
  const prior = Number(seedInput.value);
  const seed = Number.isSafeInteger(prior) && seedInput.value !== ""
    ? prior + (prior === state.lastGenerationSeed ? 1 : 0)
    : Math.floor(Math.random() * Number.MAX_SAFE_INTEGER);
  // Consume the seed before realization.  A failed request must not leave the
  // next click pinned to the same deterministically impossible candidate.
  seedInput.value = seed;
  state.lastGenerationSeed = seed;
  state.askCandidate = null;
  $("generation-ask-candidate").classList.add("hidden");
  setStatus("generating and round-tripping…");
  $("generation-next").disabled = true;
  try {
    const candidate = await api("POST", "/api/generation/candidate", {
      rule_id: selected?.id || null,
      filler_identity: generationMode === "strict"
        ? selectedGenerationFiller()?.identity || null
        : null,
      seed,
      generation_mode: generationMode,
      objective: generationMode === "strict"
        ? selectedGenerationObjective()
        : "least_attempted_rule",
      filters: generationMode === "strict"
        ? selectedGenerationFilters()
        : [],
    });
    if (candidate.detail) {
      await loadGenerationExploration();
      setStatus(`seed ${seed}: ${candidate.detail}`, "err");
      return;
    }
    renderGenerationCandidate(candidate);
    if (generationMode === "strict") await loadGenerationExploration();
    setStatus(
      `${candidate.target_rule}: ${generationStatus(candidate)} · ${candidate.actual_rule_ids.length} actual rule(s)`,
      "ok",
    );
  } catch (exc) {
    setStatus(`generation failed for seed ${seed}: ${exc}`, "err");
  } finally {
    updateGenerationRuleState();
  }
}

function selectReviewVerdict(verdict, button) {
  if (state.reviewRecorded) return;
  state.reviewVerdict = verdict;
  document.querySelectorAll(
    ".generation-review .review-verdicts button",
  ).forEach((node) => {
    node.classList.toggle("selected", node === button);
  });
  clearGenerationHypotheses();
  updateGenerationReviewState();
}

async function saveGenerationReview() {
  const candidate = state.candidate;
  if (!candidate || !state.reviewVerdict) return;
  $("generation-save-review").disabled = true;
  const payload = await api("POST", "/api/generation/review", {
    candidate_id: candidate.id,
    origin: candidate.origin || "generated",
    generation_mode: candidate.generation_mode || "strict",
    lexical_relaxations: candidate.lexical_relaxations || [],
    review_kind: candidate.target_rule ? "premise" : "sentence",
    sentence: candidate.sentence,
    context_before: candidate.context_before || [],
    context_after: candidate.context_after || [],
    target_rule: candidate.target_rule,
    premise_evidence: candidate.target_rule ? {
      extracted_from: candidate.extracted_from || null,
      target_status: candidate.target_status,
      target_units: candidate.target_units || [],
      target_bindings: candidate.target_bindings,
      actual_rule_ids: candidate.actual_rule_ids,
      facts: candidate.facts,
      collisions: candidate.collisions,
      deficiencies: candidate.deficiencies,
    } : null,
    seed: candidate.seed,
    registry_fingerprint: candidate.registry_fingerprint,
    verdict: state.reviewVerdict,
    interpretation_judgment:
      $("generation-premise-interpretation-judgment").value,
    result_judgment: $("generation-premise-result-judgment").value,
    naturalness: $("generation-premise-naturalness").value || null,
    requested_bindings: candidate.requested_bindings,
    defects: selectedGenerationDefects(),
    hypotheses: state.hypotheses,
    interpretation: candidate.target_rule
      ? ""
      : $("generation-interpretation").value,
    suggested_rule: candidate.target_rule
      ? ""
      : $("generation-rule-suggestion").value,
    note: $("generation-note").value,
  });
  if (!payload.ok) {
    $("generation-review-result").textContent = payload.detail || "review rejected";
    $("generation-save-review").disabled = false;
    return;
  }
  $("generation-review-result").textContent =
    `recorded ${state.reviewVerdict} · ${payload.review.timestamp}`;
  state.reviewRecorded = true;
  await loadGenerationExploration();
  if (state.hypotheses.length) renderGenerationHypotheses();
  updateGenerationReviewState();
  setStatus("review recorded in project generation history", "ok");
}

function inspectGeneratedReading() {
  if (!state.candidate) return;
  $("trace-input").value = state.candidate.text || state.candidate.sentence;
  setView("reading");
  runTrace();
}

/* ---------- impact ---------- */

function impactBody() {
  return {
    target: $("impact-target").value || "suite",
    spend_test_look: $("spend-look-cb").checked,
  };
}

let impactRunning = false;

function setImpactBusy(busy, label) {
  impactRunning = busy;
  for (const id of ["impact-btn", "baseline-btn", "impact-target", "spend-look-cb"]) {
    $(id).disabled = busy;
  }
  $("impact-btn").textContent = busy && label === "impact" ? "Running…" : "Run impact";
  $("baseline-btn").textContent = busy && label === "baseline" ? "Snapshotting…" : "Set baseline";
  document.body.classList.toggle("impact-busy", busy);
}

function scoreLabels(a) {
  const labels = [`Raw wrong answers ${a.wrong}`];
  if (a.approved_discrepancies !== undefined) {
    labels.push(`Approved discrepancies ${a.approved_discrepancies}`, `Unresolved wrong answers ${a.unresolved_wrong}`);
  }
  if (a.errored) labels.push(`${a.errored} errors`);
  return labels;
}

function needsReview(a) {
  return (a.unresolved_wrong ?? a.wrong) > 0 || a.errored > 0;
}

async function runImpact() {
  if (impactRunning) return;
  const body = impactBody();
  setImpactBusy(true, "impact");
  setStatus(`running ${body.target}… (full slices take ~10s)`);
  const started = performance.now();
  let r;
  try {
    r = await api("POST", "/api/impact", body);
  } catch (exc) {
    setStatus(`impact failed: ${exc}`, "err");
    return;
  } finally {
    setImpactBusy(false);
  }
  if (r.error) { setStatus(r.error, "err"); return; }
  const s = $("impact-summary");
  s.replaceChildren();
  const a = r.aggregates;
  s.append(el("span", "bucket", `[${r.target}]`));
  s.append(el("span", "bucket", `✓ ${a.correct}`));
  for (const label of scoreLabels(a)) s.append(el("span", "bucket", label));
  s.append(el("span", "bucket", `− ${a.declined} declined`));
  s.append(el("span", "bucket", `precision ${a.precision === null ? "n/a" : (a.precision * 100).toFixed(1) + "%"}`));
  s.append(el("span", "bucket", `coverage ${(a.coverage * 100).toFixed(1)}%`));
  if (r.diff) {
    s.append(el("span", "bucket", `SOLVED ${r.diff.solved.length}`));
    s.append(el("span", "bucket", `BROKE ${r.diff.broke.length}`));
    s.append(el("span", "bucket", `DECL→WRONG ${r.diff.decl_to_wrong.length}`));
    s.append(el("span", `bucket ${r.diff.verdict.toLowerCase()}`, r.diff.verdict));
    const names = [...r.diff.solved.map((x) => `SOLVED ${x}`), ...r.diff.broke.map((x) => `BROKE ${x}`),
                   ...r.diff.decl_to_wrong.map((x) => `DECL→WRONG ${x}`)];
    if (names.length) s.append(el("span", "dim", "· " + names.slice(0, 6).join(", ")));
  } else if (r.target !== "test") {
    s.append(el("span", "dim", "· no baseline for this target yet"));
  }
  if (r.note) s.append(el("span", "dim", `· ${r.note}`));
  if (r.items) {
    const wrongs = Object.entries(r.items).filter(([, v]) => v.outcome === "wrong" && !v.approval);
    for (const [id, item] of Object.entries(r.items)) {
      if (!item.approval) continue;
      const { approved_by, approved_on, justification } = item.approval;
      s.append(el("span", "dim", `· ${id} published ${item.expected}, accepted ${item.got} (${approved_by}, ${approved_on}) ${justification}`));
      for (const [key, scope] of Object.entries(item.approval.assumption_scopes || {})) {
        s.append(el("span", "dim", `${key} · ${selectionLabel(scope)}`));
      }
    }
    if (wrongs.length) {
      s.append(el("span", "dim",
        "· wrongs: " + wrongs.slice(0, 5).map(([id, v]) => `${id} (${v.expected}→${v.got})`).join(", ")));
    }
  }
  const secs = ((performance.now() - started) / 1000).toFixed(1);
  const regression = r.diff && (r.diff.broke.length || r.diff.decl_to_wrong.length);
  setStatus(`${r.target} · ${a.items} items in ${secs}s · ${scoreLabels(a).join(" · ")}`,
    needsReview(a) || regression ? "err" : "ok");
  $("spend-look-cb").checked = false;
}

async function setBaseline() {
  if (impactRunning) return;
  const body = impactBody();
  setImpactBusy(true, "baseline");
  setStatus(`snapshotting ${body.target} baseline…`);
  let r;
  try {
    r = await api("POST", "/api/baseline", body);
  } catch (exc) {
    setStatus(`baseline failed: ${exc}`, "err");
    return;
  } finally {
    setImpactBusy(false);
  }
  if (r.error) { setStatus(r.error, "err"); return; }
  const a = r.aggregates;
  setStatus(`Baseline [${r.target}] · ${a.correct}/${a.items} correct · ${scoreLabels(a).join(" · ")}`,
    needsReview(a) ? "err" : "ok");
}

/* ---------- export modal (LaTeX / Markdown / SVG) ---------- */

const exportModalState = { content: "", filename: null };

function openExportModal(title, content, filename = null) {
  const dlg = $("export-modal");
  if (!dlg) return;
  exportModalState.content = content || "";
  exportModalState.filename = filename;
  $("export-modal-title").textContent = title;
  $("export-modal-code").textContent = exportModalState.content;
  const dlBtn = $("export-download-btn");
  if (dlBtn) dlBtn.classList.toggle("hidden", !filename);
  const copyBtn = $("export-copy-btn");
  if (copyBtn) copyBtn.textContent = "Copy to clipboard";
  if (typeof dlg.showModal === "function") dlg.showModal();
  else dlg.setAttribute("open", "");
}

window.RulekitExportModal = { open: openExportModal };

function formatTraceExport(kind) {
  const t = state.trace;
  if (!t) {
    setStatus("Run Read on a problem first before exporting.", "err");
    return null;
  }
  const inputText = (t.sentences || []).map((s) => s.text).join(" ");
  const ans = t.answer || {};
  const val = ans.kind === "decline"
    ? "Declined"
    : formatAnswerValue(ans, t.ask?.query?.measure_surface);
  const proof = t.semantic?.proof;
  const stamp = `${state.projectName || "rulekit"} · ${state.projectFingerprint || ""}`.trim();

  if (kind === "latex") {
    const esc = (s) => String(s || "").replace(/[\\_{}&%$#]/g, (ch) => `\\${ch}`);
    const rows = [];
    if (proof && proof.steps && proof.steps.length) {
      proof.steps.forEach((step, idx) => {
        const conc = `${step.conclusion?.kind || ""}(${semanticFields(step.conclusion?.fields)})`;
        rows.push(`  \\text{Step ${idx + 1}} &: && \\texttt{${esc(conc)}} && \\text{(${esc(step.rule)})}`);
      });
    } else {
      (t.facts || []).forEach((f, idx) => {
        const flds = Object.entries(f.fields || {})
          .filter(([k]) => k !== "polarity" || f.fields[k] !== true)
          .map(([k, v]) => `${k}=${f.exact_fields?.[k] || v}`).join(", ");
        rows.push(`  \\text{P${idx + 1}} &: && \\texttt{${esc(f.type)}(${esc(flds)})} && \\text{(${esc(f.source)})}`);
      });
    }
    rows.push(`  \\vdash\\ \\text{Verdict} &: && \\textbf{${esc(val)}} && \\text{(${esc(ans.reason || ans.kind)})}`);
    return [
      `% Rulekit Deterministic Derivation (${stamp})`,
      `% Input: ${inputText}`,
      "\\begin{align*}",
      rows.join(" \\\\\n"),
      "\\end{align*}",
    ].join("\n");
  }

  const lines = [
    `> ${inputText}`,
    "",
    `**Verdict:** ${val} (${ans.kind || "unknown"} — ${ans.reason || ""})`,
    `**Registry:** \`${stamp}\``,
    "",
  ];
  if (proof && proof.steps && proof.steps.length) {
    lines.push("### Proof Steps");
    proof.steps.forEach((step, idx) => {
      const conc = `${step.conclusion?.kind || ""}(${semanticFields(step.conclusion?.fields)})`;
      lines.push(`${idx + 1}. \`${conc}\` — \`${step.rule}\`${step.detail ? ` (${step.detail})` : ""}`);
    });
  } else if ((t.facts || []).length) {
    lines.push("### Surviving Facts");
    t.facts.forEach((f, idx) => {
      const flds = Object.entries(f.fields || {})
        .filter(([k]) => k !== "polarity" || f.fields[k] !== true)
        .map(([k, v]) => `${k}=${f.exact_fields?.[k] || v}`).join(", ");
      lines.push(`${idx + 1}. **P${idx + 1}** \`${f.type}(${flds})\` ← \`${f.source}\` (s${f.sentence})`);
    });
  }
  return lines.join("\n");
}

/* ---------- Quick Jump Command Palette (Cmd/Ctrl+K) ---------- */

let paletteItems = [];
let paletteIndex = 0;
let paletteTimer = null;
let paletteReq = 0;

function collectLocalPaletteItems(q) {
  const needle = q.trim().toLowerCase();
  const out = [];
  const push = (item) => { if (out.length < 40) out.push(item); };

  const views = [
    { kind: "View", label: "Analyze · Proof & Summary", detail: "Formal derivation and verdict", action: () => setView("proof") },
    { kind: "View", label: "Analyze · Reading Trace", detail: "Decision stepper, facts, and obligations", action: () => setView("reading") },
    { kind: "View", label: "Analyze · Semantic Field", detail: "FactStore epistemic roles", action: () => setView("semantic") },
    { kind: "View", label: "Analyze · Deictic Field", detail: "Deictic axes and arbitration", action: () => setView("field") },
    { kind: "View", label: "Explore · Grammar & Graph", detail: "Categories, word uses, rules, SVG graph", action: () => setView("explore") },
    { kind: "View", label: "Explore · Rule Patterns & Similarity", detail: "Clusters, alignment diffs, motifs, symmetry matrix & consolidation", action: () => { setView("explore"); window.RulekitExplore?.openPatterns("clusters", ""); } },
    { kind: "View", label: "Author · Add Word (“Behaves Like…”)", detail: "Suggest categories & preview shadow patch", action: () => window.RulekitAuthor?.openWordWizard() },
    { kind: "View", label: "Author · Passage Triage", detail: "Diagnose declined passages across 4 stages", action: () => window.RulekitAuthor?.openTriage() },
    { kind: "View", label: "Author · Check Draft YAML", detail: "Check standalone or new YAML against existing rules & templates", action: () => window.RulekitAuthor?.openCheckDraft() },
    { kind: "View", label: "Author · Dry-Run Ripple", detail: "Shadow compile, readiness & scoped canary", action: () => { setView("author"); window.RulekitAuthor?.setTab("ripple"); } },
    { kind: "View", label: "Author · Word Card & Overlays", detail: "Cross-file Word Card, Palette & overlay scaffold", action: () => { setView("author"); window.RulekitAuthor?.setTab("card"); } },
    { kind: "View", label: "Generate · Premise Specimens", detail: "Synthesize and review premise rules", action: () => { setGenerateTab("premise"); setView("generate"); } },
    { kind: "View", label: "Generate · Ask Scenarios", detail: "Synthesize and review ask rules", action: () => { setGenerateTab("ask"); setView("generate"); } },
    { kind: "View", label: "Reviews & Impact", detail: "Review ledger & regression gate", action: () => setView("reviews") },
  ];
  for (const v of views) {
    if (!needle || v.label.toLowerCase().includes(needle) || v.detail.toLowerCase().includes(needle)) push(v);
  }

  for (const doc of state.projectDocs) {
    const label = `${doc.pack}/${doc.name}`;
    if (!needle || label.toLowerCase().includes(needle)) {
      push({
        kind: "File",
        kindCls: "kind-file",
        label,
        detail: docRoleLabel(doc.name),
        action: () => navigateToEditorSource({ path: doc.path, line: 1 }),
      });
    }
  }

  if (needle) {
    for (const id of state.projectRules) {
      if (id.toLowerCase().includes(needle)) {
        push({
          kind: "Rule",
          kindCls: "kind-rule",
          label: id,
          detail: "Explore rule in Graph",
          action: () => window.RulekitEditorBridge.openExplore("rule", id),
        });
      }
    }
    for (const id of state.projectAsks) {
      if (id.toLowerCase().includes(needle)) {
        push({
          kind: "Ask",
          kindCls: "kind-rule",
          label: id,
          detail: "Explore ask rule",
          action: () => window.RulekitEditorBridge.openExplore("rule", id),
        });
      }
    }
  }
  return out;
}

function renderPaletteList(items) {
  paletteItems = items;
  if (paletteIndex >= paletteItems.length) paletteIndex = 0;
  const host = $("palette-results");
  if (!host) return;
  host.replaceChildren();
  if (!paletteItems.length) {
    host.append(el("div", "dim", "No matching pack files, symbols, or views."));
    return;
  }
  paletteItems.forEach((it, idx) => {
    const btn = el("button", `palette-item${idx === paletteIndex ? " active" : ""}`);
    btn.type = "button";
    btn.setAttribute("role", "option");
    const left = el("span", "palette-item-left");
    left.append(
      el("span", `palette-kind ${it.kindCls || ""}`, it.kind),
      el("span", "palette-label", it.label),
    );
    btn.append(left, el("span", "palette-detail", it.detail || ""));
    btn.onclick = () => {
      $("cmd-palette")?.close();
      it.action();
    };
    host.append(btn);
  });
}

function updatePalette(query) {
  const local = collectLocalPaletteItems(query);
  paletteIndex = 0;
  renderPaletteList(local);

  clearTimeout(paletteTimer);
  const q = query.trim();
  if (q.length < 2) return;
  const reqId = ++paletteReq;
  paletteTimer = setTimeout(async () => {
    try {
      const [catRes, wordRes] = await Promise.all([
        api("GET", `/api/explore/search?mode=category&q=${encodeURIComponent(q)}&limit=8`),
        api("GET", `/api/explore/search?mode=word&q=${encodeURIComponent(q)}&limit=8`),
      ]);
      if (reqId !== paletteReq) return;
      const remote = [];
      for (const c of catRes.suggestions || []) {
        remote.push({
          kind: "Category",
          label: c,
          detail: "Explore category",
          action: () => window.RulekitEditorBridge.openExplore("category", c),
        });
      }
      for (const w of wordRes.suggestions || []) {
        remote.push({
          kind: "Word",
          kindCls: "kind-word",
          label: w,
          detail: "Explore word uses",
          action: () => window.RulekitEditorBridge.openExplore("word", w),
        });
      }
      renderPaletteList([...remote, ...local].slice(0, 40));
    } catch {}
  }, 110);
}

function openCommandPalette() {
  const dlg = $("cmd-palette");
  const input = $("palette-input");
  if (!dlg || !input) return;
  input.value = "";
  paletteIndex = 0;
  updatePalette("");
  if (typeof dlg.showModal === "function") dlg.showModal();
  else dlg.setAttribute("open", "");
  input.focus();
}

/* ---------- wiring ---------- */

$("trace-btn").onclick = () => runTrace();
$("trace-date").onchange = () => runTrace();
$("trace-input").addEventListener("keydown", (e) => { if (e.key === "Enter") runTrace(); });
document.querySelectorAll(".example-pill").forEach((btn) => {
  btn.onclick = () => {
    $("trace-input").value = btn.dataset.example || "";
    runTrace();
  };
});
if ($("editor-checkdraft-btn")) {
  $("editor-checkdraft-btn").onclick = () => {
    const text = $("editor")?.value || "";
    if (!text.trim()) {
      setStatus("YAML editor is empty", "err");
      return;
    }
    const m = String(state.currentDoc || "").match(/packs\/([^/]+)\//);
    window.RulekitAuthor?.openCheckDraft({
      yamlText: text,
      targetPack: m ? m[1] : "",
      filename: state.currentDoc || "editor-draft.yaml",
      autoRun: true,
    });
  };
}
if ($("editor-dryrun-btn")) {
  $("editor-dryrun-btn").onclick = () => {
    if (!state.currentDoc) {
      setStatus("Open a pack YAML file in the editor first", "err");
      return;
    }
    window.RulekitAuthor?.runDryRunOverrides(
      { [state.currentDoc]: $("editor").value },
      `YAML Editor (${state.currentDoc.split("/").slice(-2).join("/")})`,
    );
  };
}
$("save-btn").onclick = saveDoc;
$("save-retest-btn").onclick = saveAndRetest;
if ($("editor-back-btn")) $("editor-back-btn").onclick = editorHistoryBack;
if ($("editor-fwd-btn")) $("editor-fwd-btn").onclick = editorHistoryForward;
if ($("file-tree-filter")) {
  $("file-tree-filter").addEventListener("input", (e) => renderFileTree(e.target.value));
}
$("editor").addEventListener("input", updateUnsavedIndicator);
$("editor").addEventListener("keydown", (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key === "s") {
    e.preventDefault();
    if (e.shiftKey) saveAndRetest();
    else saveDoc();
  }
});
$("impact-btn").onclick = runImpact;
$("baseline-btn").onclick = setBaseline;

if ($("ws-analyze-btn")) $("ws-analyze-btn").onclick = () => setView(state.lastAnalyzeView || "reading");
$("view-reading").onclick = () => setView("reading");
$("view-generate").onclick = () => setView("generate");
$("view-reviews").onclick = () => setView("reviews");
$("view-explore").onclick = () => setView("explore");
if ($("view-author")) $("view-author").onclick = () => setView("author");
$("view-semantic").onclick = () => setView("semantic");
$("view-field").onclick = () => setView("field");
$("view-proof").onclick = () => setView("proof");
if ($("view-nearmiss")) $("view-nearmiss").onclick = () => setView("nearmiss");
if ($("view-perturb")) $("view-perturb").onclick = () => setView("perturb");
if ($("reading-mode-decisions")) $("reading-mode-decisions").onclick = () => setReadingMode("decisions");
if ($("reading-mode-spans")) $("reading-mode-spans").onclick = () => setReadingMode("spans");
if ($("proof-mode-steps")) $("proof-mode-steps").onclick = () => setProofMode("steps");
if ($("proof-mode-dag")) $("proof-mode-dag").onclick = () => setProofMode("dag");
if ($("explore-back-analyze")) $("explore-back-analyze").onclick = returnToAnalyzeFromExplore;
window.addEventListener("rulekit:themechange", () => {
  if (state.trace) renderAnalyzeVisuals(state.trace);
});
window.RulekitCurrentTrace = () => ({
  text: $("trace-input")?.value?.trim() || "",
  trace: state.trace || null,
});
window.RulekitAuthorHost = {
  switchToAuthor: () => setView("author"),
  openExplore: (mode, query) => window.RulekitEditorBridge?.openExplore(mode, query),
  openSource: (source) => navigateToEditorSource(source),
  openAnalyzeText: (text) => {
    if ($("trace-input")) $("trace-input").value = text;
    setView(state.lastAnalyzeView || "reading");
    runTrace();
  },
  getEditorDraft: () => (state.currentDoc ? { path: state.currentDoc, content: $("editor").value } : null),
  onProjectMutated: (res) => {
    if (res?.fingerprint) {
      state.projectFingerprint = res.fingerprint;
      $("fingerprint").textContent = res.fingerprint;
    }
    if (state.currentDoc && (res?.written || []).includes(state.currentDoc)) {
      openDoc(state.currentDoc, null, { skipUnsavedConfirm: true });
    }
    window.RulekitExplore?.reload();
    window.RulekitAuthor?.reload();
    window.RulekitEditorHelp?.onRegistryReloaded(res?.fingerprint || "");
    state.generationRevision++;
    state.generationReady = false;
    state.generationPremisesReady = false;
    state.generationAsksReady = false;
    state.generationExplorationReady = false;
    if ($("trace-input")?.value?.trim()) runTrace();
  },
};

if ($("gen-tab-premise")) $("gen-tab-premise").onclick = () => setGenerateTab("premise");
if ($("gen-tab-ask")) $("gen-tab-ask").onclick = () => setGenerateTab("ask");

if ($("theme-paper")) $("theme-paper").onclick = () => setTheme("paper");
if ($("theme-dark")) $("theme-dark").onclick = () => setTheme("dark");
if ($("density-select")) {
  $("density-select").onchange = (e) => setDensity(e.target.value);
}
if ($("sidebar-toggle")) $("sidebar-toggle").onclick = () => setSidebarOpen(!state.sidebarOpen);
if ($("sidebar-close-btn")) $("sidebar-close-btn").onclick = () => setSidebarOpen(false);

if ($("export-latex-btn")) {
  $("export-latex-btn").onclick = () => {
    const out = formatTraceExport("latex");
    if (out) openExportModal("Derivation Export — LaTeX", out, "rulekit-derivation.tex");
  };
}
if ($("export-md-btn")) {
  $("export-md-btn").onclick = () => {
    const out = formatTraceExport("markdown");
    if (out) openExportModal("Derivation Export — Markdown", out, "rulekit-derivation.md");
  };
}
if ($("export-close-btn")) $("export-close-btn").onclick = () => $("export-modal")?.close();
if ($("export-copy-btn")) {
  $("export-copy-btn").onclick = async () => {
    try { await navigator.clipboard.writeText(exportModalState.content); } catch {}
    $("export-copy-btn").textContent = "Copied ✓";
    setTimeout(() => { $("export-copy-btn").textContent = "Copy to clipboard"; }, 1200);
  };
}
if ($("export-download-btn")) {
  $("export-download-btn").onclick = () => {
    if (!exportModalState.filename) return;
    const mime = exportModalState.filename.endsWith(".svg") ? "image/svg+xml" : "text/plain;charset=utf-8";
    const blob = new Blob([exportModalState.content], { type: mime });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = exportModalState.filename;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
}

if ($("palette-btn")) $("palette-btn").onclick = openCommandPalette;
if ($("palette-close-btn")) $("palette-close-btn").onclick = () => $("cmd-palette")?.close();
if ($("palette-input")) {
  $("palette-input").addEventListener("input", (e) => updatePalette(e.target.value));
  $("palette-input").addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      if (paletteItems.length) {
        paletteIndex = (paletteIndex + 1) % paletteItems.length;
        renderPaletteList(paletteItems);
      }
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      if (paletteItems.length) {
        paletteIndex = (paletteIndex - 1 + paletteItems.length) % paletteItems.length;
        renderPaletteList(paletteItems);
      }
    } else if (e.key === "Enter" && paletteItems[paletteIndex]) {
      e.preventDefault();
      const act = paletteItems[paletteIndex].action;
      $("cmd-palette")?.close();
      act();
    }
  });
}

// Restore persisted theme, density, and sidebar state
try {
  setTheme(localStorage.getItem("rulekit.ui.theme") || "paper", { persist: false });
  setDensity(localStorage.getItem("rulekit.ui.density") || "standard", { persist: false });
  setSidebarOpen(localStorage.getItem("rulekit.ui.editorOpen") === "true", { persist: false });
} catch {}
$("generation-next").onclick = generateNext;
$("generation-ask-next").onclick = generateAskScenario;
$("composition-check").onclick = () => checkReviewedEvidence();
$("composition-audit").onclick = () => checkReviewedEvidence(true);
$("evidence-worklist").onclick = loadEvidenceWorklist;
$("math-coverage").onclick = checkMathCoverage;
$("generation-ask-reading").onclick = inspectAskGenerationReading;
$("generation-ask-mode").onchange = updateAskGenerationState;
$("generation-ask-choice").onchange = updateAskGenerationState;
$("generation-ask-form").onchange = updateAskGenerationState;
$("generation-ask-save-review").onclick = saveAskGenerationReview;
$("generation-ask-seed").addEventListener("input", () => {
  state.lastAskGenerationSeed = null;
});
$("generation-objective").onchange = updateGenerationRuleState;
$("generation-clear-filters").onclick = () => {
  document.querySelectorAll(
    "#generation-filter-groups input[data-filter]",
  ).forEach((node) => { node.checked = false; });
  updateGenerationRuleState();
};
$("generation-mode").onchange = () => {
  if (selectedGenerationMode() !== "strict") {
    $("generation-filler").value = "";
  }
  populateGenerationRuleSelect();
};
$("generation-seed").addEventListener("input", () => {
  // A user-entered seed is an explicit request to try that exact seed once.
  state.lastGenerationSeed = null;
});
$("generation-reading").onclick = inspectGeneratedReading;
$("generation-form-hypotheses").onclick = formGenerationHypotheses;
$("generation-save-review").onclick = saveGenerationReview;
initializeGenerationDefects();
initializeAskGenerationDefects();
document.querySelectorAll(
  ".generation-review .review-verdicts button",
).forEach((button) => {
  button.onclick = () => selectReviewVerdict(button.dataset.verdict, button);
});
document.querySelectorAll("#generation-ask-verdicts button").forEach((button) => {
  button.onclick = () => selectAskReviewVerdict(
    button.dataset.verdict,
    button,
  );
});
updateGenerationReviewState();
updateAskGenerationReviewState();
document.addEventListener("keydown", (e) => {
  if ((e.metaKey || e.ctrlKey) && !e.shiftKey && !e.altKey) {
    const k = e.key.toLowerCase();
    if (k === "k") {
      e.preventDefault();
      openCommandPalette();
      return;
    }
    if (k === "b") {
      e.preventDefault();
      setSidebarOpen(!state.sidebarOpen);
      return;
    }
  }
  if (e.target.tagName === "TEXTAREA" || e.target.tagName === "INPUT") return;
  if (e.key === "ArrowDown" || e.key === "j") { e.preventDefault(); selectDecision(state.cursor + 1); }
  if (e.key === "ArrowUp" || e.key === "k") { e.preventDefault(); selectDecision(state.cursor - 1); }
});
for (const dlgId of ["cmd-palette", "export-modal"]) {
  const dlg = $(dlgId);
  if (dlg) {
    dlg.addEventListener("click", (e) => {
      if (e.target === dlg) dlg.close();
    });
  }
}

/* ---------- resizable sidebar ---------- */

(function initResize() {
  const sidebar = $("sidebar");
  const handle = $("drag-handle");
  const saved = localStorage.getItem("rulekit.sidebarWidth");
  if (saved) sidebar.style.width = `${saved}px`;
  handle.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    handle.classList.add("dragging");
    document.body.classList.add("resizing");
    try { handle.setPointerCapture(e.pointerId); } catch { /* synthetic pointer */ }
    const move = (ev) => {
      const width = Math.min(window.innerWidth * 0.75, Math.max(240, ev.clientX));
      sidebar.style.width = `${width}px`;
    };
    const up = () => {
      handle.classList.remove("dragging");
      document.body.classList.remove("resizing");
      localStorage.setItem("rulekit.sidebarWidth", parseInt(sidebar.style.width, 10));
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
    };
    // window-level listeners: no dependence on pointer capture, and the
    // drag keeps tracking even when the cursor leaves the 5px handle
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  });
})();

loadProject();
