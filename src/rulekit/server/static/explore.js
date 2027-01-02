// The Explore pane uses its own requests so opening it leaves generation and reviews idle.
(() => {
  const search = $("explore-query");
  const status = $("explore-status");
  const results = $("explore-results");
  const savedQueries = { category: "", word: "", rule: "", patterns: "" };
  let mode = "category";
  let displayMode = "list";
  let pendingBlueprintOpts = null;
  let pendingPatternTab = null;
  try {
    const savedDisplay = localStorage.getItem("rulekit.explore.display");
    if (savedDisplay === "graph" || savedDisplay === "visual") displayMode = savedDisplay;
  } catch {}
  let wordView = "focused";
  let related = null;
  let offset = 0;
  let request = 0;
  let suggestionRequest = 0;
  let suggestionTimer;
  let dirty = true;
  let renderedQuery = "";

  const relationshipLabels = {
    parent: "Taxonomy",
    includes: "Membership unions",
    disjoint: "Disjoint categories",
    antonym: "Antonyms",
    selectional_role: "Selectional roles",
    adposition_role: "Adposition roles",
  };
  const routeLabels = {
    literal: "Literal",
    category: "Category slot",
    type: "Typed slot",
    qualifier: "Qualifier",
    span: "Phrase span",
    boundary: "Lookahead",
    condition: "Condition reference",
  };
  const wordViews = {
    focused: "Focused uses",
    broad: "Broad matches",
    conditions: "Rule conditions",
  };
  const verificationLabels = {
    confirmed: "Confirmed by trace",
    safety_match: "Safety pattern matched",
    shadowed: "Shadowed by another rule",
    needs_context: "Needs context",
    no_match: "Use not found in trace",
    search_exhausted: "Generation search exhausted",
    unavailable: "Verification unavailable",
  };

  const humanize = (value) => value.replaceAll("_", " ");
  const isActive = () => !$("explore").classList.contains("hidden");
  const currentQuery = () => search.value.trim();
  const referenceYear = () => new Date().getFullYear();

  function button(label, action, cls = "") {
    const node = el("button", cls, label);
    node.type = "button";
    node.onclick = action;
    return node;
  }

  function addSource(container, source, label = "YAML") {
    if (source) container.append(generationSourceControl(source, label));
  }

  function visit(nextMode, query, options = {}) {
    if (nextMode === "word" && query !== savedQueries.word) resetWordView();
    savedQueries[mode] = currentQuery();
    mode = nextMode;
    if (options.display === "list" || options.display === "graph" || options.display === "visual") {
      displayMode = options.display;
      try { localStorage.setItem("rulekit.explore.display", displayMode); } catch {}
    }
    related = null;
    offset = 0;
    search.value = query;
    savedQueries[mode] = query;
    renderMode();
    updateSuggestions();
    return load();
  }

  function syncSearch(nextMode, query) {
    savedQueries[mode] = currentQuery();
    mode = nextMode;
    search.value = query;
    renderedQuery = query;
    savedQueries[mode] = query;
    renderMode();
    updateSuggestions();
  }

  function setDisplayMode(nextDisplay) {
    if (displayMode === nextDisplay) return;
    displayMode = nextDisplay;
    try { localStorage.setItem("rulekit.explore.display", displayMode); } catch {}
    renderMode();
    load();
  }

  function renderMode() {
    for (const name of ["category", "word", "rule", "patterns"]) {
      const control = $("explore-mode-" + name);
      if (!control) continue;
      control.classList.toggle("on", mode === name);
      control.setAttribute("aria-pressed", String(mode === name));
    }
    const dispToggle = $("explore-display-toggle");
    if (dispToggle) dispToggle.classList.toggle("hidden", mode === "patterns");
    for (const name of ["list", "visual", "graph"]) {
      const control = $("explore-display-" + name);
      if (!control) continue;
      control.classList.toggle("on", displayMode === name);
      control.setAttribute("aria-pressed", String(displayMode === name));
    }
    const visualBtn = $("explore-display-visual");
    if (visualBtn) {
      visualBtn.textContent = mode === "rule" ? "Blueprint" : (mode === "word" ? "Sense Prism" : "Matrix");
    }
    $("explore").classList.toggle("explore-graph-active", displayMode === "graph" && mode !== "patterns");
    $("explore-word-filters").classList.toggle("hidden", mode !== "word");
    const labels = {
      category: ["Category name", "e.g. component_measure"],
      word: ["Word or lexical phrase", "e.g. grams"],
      rule: ["Rule or ask ID", "e.g. arithmetic/acquired-batch-counted-classify"],
      patterns: ["Filter patterns (optional)", "e.g. duration, population, ask/..."],
    };
    const [label, placeholder] = labels[mode] || labels.category;
    $("explore-search-label").textContent = label;
    search.placeholder = placeholder;
  }

  function categoryLink(name) {
    return button(name, () => visit("category", name), "explore-node");
  }

  function ruleLink(ruleId) {
    return button(ruleId, () => visit("rule", ruleId), "explore-node");
  }

  function updateSuggestions() {
    clearTimeout(suggestionTimer);
    if (mode === "patterns") {
      $("explore-suggestions").replaceChildren();
      return;
    }
    const id = ++suggestionRequest;
    const params = new URLSearchParams({ mode, q: currentQuery() });
    suggestionTimer = setTimeout(async () => {
      try {
        const { suggestions = [] } = await api("GET", "/api/explore/search?" + params);
        if (id !== suggestionRequest) return;
        $("explore-suggestions").replaceChildren(...suggestions.map((value) => {
          const option = el("option");
          option.value = value;
          return option;
        }));
      } catch {
        if (id === suggestionRequest) $("explore-suggestions").replaceChildren();
      }
    }, 120);
  }

  async function load() {
    dirty = false;
    const id = ++request;
    const query = currentQuery();
    renderedQuery = query;
    const emptyHints = {
      category: "Choose a category to see its relationships.",
      word: "Enter a word to find its uses.",
      rule: "Choose a pattern or ask rule ID to inspect its categories and slots.",
    };
    if (mode === "patterns") {
      if (window.RulekitExplorePatterns?.mountPatternsWorkspace) {
        status.textContent = "";
        const tab = pendingPatternTab;
        pendingPatternTab = null;
        return window.RulekitExplorePatterns.mountPatternsWorkspace(results, {
          tab,
          query,
          onExploreRule: (rid, disp = "visual") => visit("rule", rid, { display: disp }),
          onExploreCategory: (cat) => visit("category", cat, { display: "list" }),
          onOpenSource: (source) => navigateToEditorSource(source),
          onOpenExport: (title, content, filename) => window.RulekitExportModal?.open(title, content, filename),
        });
      }
      return;
    }
    if (displayMode === "visual") {
      if (mode === "rule") {
        if (!query) {
          results.replaceChildren();
          status.textContent = "Choose a pattern or ask rule ID to open its fused Rule Blueprint.";
          return;
        }
        if (window.RulekitRuleBlueprint) {
          status.textContent = "";
          const opts = pendingBlueprintOpts || {};
          pendingBlueprintOpts = null;
          return window.RulekitRuleBlueprint.mount(results, {
            ruleId: query,
            askForm: opts.askForm || null,
            liveContext: opts.liveContext || null,
            onOpenSource: (source) => navigateToEditorSource(source),
            onExploreCategory: (cat) => visit("category", cat, { display: "list" }),
            onExploreRule: (rid, disp = "visual") => visit("rule", rid, { display: disp }),
            onExploreWord: (w) => visit("word", w, { display: "visual" }),
            onExportSvg: (title, content, filename) => openExportModal(title, content, filename),
          });
        }
      } else if (mode === "category" && window.RulekitExploreViews?.mountMatrix) {
        status.textContent = "";
        return window.RulekitExploreViews.mountMatrix(results, {
          query,
          onOpenSource: (source) => navigateToEditorSource(source),
          onExploreCategory: (cat) => visit("category", cat, { display: "list" }),
        });
      } else if (mode === "word" && window.RulekitExploreViews?.mountSensePrism) {
        if (!query) {
          results.replaceChildren();
          status.textContent = "Enter a word (e.g. pound, chicken, charge) to inspect its Lexical Sense Prism.";
          return;
        }
        status.textContent = "";
        return window.RulekitExploreViews.mountSensePrism(results, {
          word: query,
          onOpenSource: (source) => navigateToEditorSource(source),
          onExploreCategory: (cat) => visit("category", cat, { display: "list" }),
          onOpenBlueprint: (rid) => visit("rule", rid, { display: "visual" }),
        });
      }
    }

    if (!query) {
      results.replaceChildren();
      status.textContent = displayMode === "graph"
        ? "Enter a category, word, or rule ID to explore its graph."
        : emptyHints[mode];
      if (mode === "category" && displayMode === "list") {
        const bar = el("div", "explore-node-row");
        bar.style.marginTop = "8px";
        bar.append(
          el("span", "dim", "Not sure where to start?"),
          button("Browse Curated Entry-Point Palette →", () => {
            window.RulekitAuthorHost?.switchToAuthor?.();
            window.RulekitAuthor?.setTab("card");
          }),
        );
        results.append(bar);
      }
      return;
    }

    if (displayMode === "graph" && window.RulekitExploreGraph) {
      window.RulekitExploreGraph.mount(results);
      return window.RulekitExploreGraph.loadRoot({
        mode,
        query,
        includeForms: $("explore-forms").checked,
        kind: $("explore-kind").value,
        route: $("explore-route").value,
        wordView,
        referenceYear: referenceYear(),
      });
    }

    results.replaceChildren();
    status.textContent = "Loading…";

    const params = new URLSearchParams();
    if (mode === "category") {
      params.set("name", query);
      params.set("offset", String(offset));
      if (related) params.set("related", related);
    } else if (mode === "rule") {
      params.set("id", query);
    } else {
      params.set("word", query);
      params.set("offset", String(offset));
      params.set("include_forms", String($("explore-forms").checked));
      params.set("kind", $("explore-kind").value);
      params.set("route", $("explore-route").value);
      params.set("view", wordView);
      params.set("reference_year", String(referenceYear()));
    }
    try {
      const payload = await api("GET", "/api/explore/" + mode + "?" + params);
      if (id !== request) return;
      if (payload.detail) throw new Error(errorMessage(payload.detail));
      status.textContent = "";
      if (mode === "category") renderCategory(payload);
      else if (mode === "rule") renderRule(payload);
      else renderWord(payload);
    } catch (error) {
      if (id === request) status.textContent = error.message;
    }
  }

  function errorMessage(detail) {
    return typeof detail === "string" ? detail : "Check the submitted values and try again.";
  }

  function section(title, className = "") {
    const node = el("section", "explore-section " + className);
    node.append(el("h2", "", title));
    return node;
  }

  function disclosure(label, items, limit = 8) {
    const details = el("details", "explore-disclosure");
    details.append(el("summary", "", label + " (" + items.length + ")"));
    const list = el("div", "explore-stack");
    details.append(list);
    let shown = 0;
    function reveal() {
      more.remove();
      const end = Math.min(shown + limit, items.length);
      for (; shown < end; shown++) list.append(items[shown]());
      if (shown < items.length) list.append(more);
    }
    const more = button("Show more", reveal);
    details.addEventListener("toggle", () => {
      if (details.open && !shown) reveal();
    });
    return details;
  }

  function categoryEdge(name, edge) {
    const row = el("div", "explore-edge");
    const participants = el("div", "explore-node-row");
    for (const [role, category] of edge.participants) {
      const node = el("span", "explore-edge-node");
      node.append(el("span", "dim", humanize(role)),
        category === name ? el("b", "explore-current", category) : categoryLink(category));
      participants.append(node);
    }
    row.append(participants);
    if (edge.role) row.append(el("span", "dim", edge.role));
    addSource(row, edge.source);
    return row;
  }

  function renderCategory(payload) {
    const detail = section(payload.category);
    const ancestry = el("div", "explore-node-row");
    for (const category of [...payload.ancestry].reverse()) {
      if (ancestry.children.length) ancestry.append(el("span", "dim", "›"));
      ancestry.append(category === payload.category ?
        el("b", "explore-current", category) : categoryLink(category));
    }
    addSource(ancestry, payload.source, "Category YAML");
    ancestry.append(button("View in Graph", () => visit("category", payload.category, { display: "graph" })));
    detail.append(ancestry);

    const groups = new Map();
    for (const edge of payload.relationships) {
      const group = relationshipLabels[edge.kind] || humanize(edge.kind);
      if (!groups.has(group)) groups.set(group, []);
      groups.get(group).push(() => categoryEdge(payload.category, edge));
    }
    const graph = section("Relationships", "explore-relationships");
    if (!groups.size && !payload.inherited_roles.length) {
      graph.append(el("p", "dim", "No category relationships declared."));
    }
    for (const [group, entries] of groups) {
      const branch = disclosure(group, entries);
      branch.open = entries.length <= 8;
      graph.append(branch);
    }
    if (payload.inherited_roles.length) {
      graph.append(disclosure("Inherited roles", payload.inherited_roles.map((role) => () => {
        const row = el("div", "explore-node-row");
        row.append(el("span", "dim", role.role), categoryLink(role.category),
          el("span", "dim", "from"), categoryLink(role.from));
        addSource(row, role.source);
        return row;
      })));
    }

    const members = new Set(payload.direct_members);
    if (payload.members.length) {
      detail.append(disclosure("Member surfaces", payload.members.map((word) => () => {
        const row = el("div", "explore-node-row");
        row.append(button(word, () => visit("word", word), "explore-node"));
        if (members.has(word)) row.append(el("span", "dim", "Declared here"));
        return row;
      }), 24));
    }

    const rules = section("Rules using this category");
    if (payload.co_uses.length) {
      const coUse = disclosure("Used together", payload.co_uses.map(([category, count]) => () => {
        const row = el("div", "explore-node-row");
        row.append(categoryLink(category), button(count + (count === 1 ? " shared rule" : " shared rules"), () => {
          related = category;
          offset = 0;
          load();
        }));
        return row;
      }), 16);
      rules.append(coUse);
    }
    if (related) {
      const row = el("div", "explore-node-row");
      row.append(el("span", "dim", "Also references"), categoryLink(related),
        button("Clear filter", () => { related = null; offset = 0; load(); }));
      rules.append(row);
    }
    renderRules(rules, payload, false);
    results.append(detail, graph, rules);
  }

  function membershipPath(membership) {
    const row = el("div", "explore-node-row");
    row.append(el("span", "dim", membership.path[0]));
    for (const category of membership.path.slice(1)) {
      row.append(el("span", "dim", "→"), categoryLink(category));
    }
    for (const ref of membership.sources) addSource(row, ref, ref.label);
    return row;
  }

  function renderWord(payload) {
    const detail = section(payload.word);
    const wordActions = el("div", "explore-node-row");
    wordActions.append(
      button("View in Graph", () => visit("word", payload.word, { display: "graph" })),
      button("Open Word Card →", () => window.RulekitAuthor?.openWordCard(payload.word)),
    );
    detail.append(wordActions);
    if (!payload.known) detail.append(el("p", "dim", "No lexical form or rule literal found."));
    for (const form of payload.forms) {
      const row = el("div", "explore-form");
      const labels = el("div", "explore-node-row");
      labels.append(el("b", "", form.word));
      for (const [sense, lemma] of Object.entries(form.senses)) {
        labels.append(el("span", "dim", sense + (lemma === form.word ? "" : " · " + lemma)));
      }
      addSource(labels, form.source, "Lexicon YAML");
      row.append(labels);
      if (form.memberships.length) {
        row.append(disclosure("Category paths", form.memberships.map((membership) =>
          () => membershipPath(membership))));
      }
      detail.append(row);
    }
    const rules = section("Uses in rules");
    const views = el("div", "explore-node-row explore-word-views");
    views.setAttribute("role", "group");
    views.setAttribute("aria-label", "Use evidence");
    for (const [view, label] of Object.entries(wordViews)) {
      const control = button(label + " (" + payload.counts[view] + ")", () => {
        if (wordView === view) return;
        wordView = view;
        offset = 0;
        load();
      });
      control.classList.toggle("on", payload.view === view);
      control.setAttribute("aria-pressed", String(payload.view === view));
      views.append(control);
    }
    rules.append(views);
    if (payload.view === "broad") {
      rules.append(el("p", "dim", "These open slots accept many words. Use a complete sentence or question to check the fit."));
    } else if (payload.view === "conditions") {
      rules.append(el("p", "dim", "These rules test for, exclude, or refer to the word or one of its categories."));
    }
    renderRules(rules, payload, true);
    results.append(detail, rules);
  }

  function renderRule(payload) {
    const detail = section(payload.id);
    const head = el("div", "explore-node-row");
    head.append(el("span", "explore-tag", payload.kind));
    if (payload.generation) head.append(el("span", "dim", payload.generation));
    if (payload.alternate_forms?.length) {
      head.append(el("span", "dim", "Alternate forms: " + payload.alternate_forms.join(", ")));
    }
    addSource(head, payload.source, "Rule YAML");
    head.append(button("View in Graph", () => visit("rule", payload.id, { display: "graph" })));
    detail.append(head);
    if (payload.description) detail.append(el("p", "", payload.description));

    if (payload.productions) {
      for (const form of payload.availability.forms || []) {
        detail.append(el("div", "mono", [form.operation, form.scope, form.supported_modes.join(", ")].join(" · ")));
      }
      for (const production of payload.productions) {
        detail.append(el("div", "mono", production));
      }
    }
    const matchSec = section("Match positions (" + payload.positions.length + ")");
    const byScope = new Map();
    for (const pos of payload.positions) {
      const key = pos.ask_form ? pos.scope + " · " + pos.ask_form : pos.scope;
      if (!byScope.has(key)) byScope.set(key, []);
      byScope.get(key).push(pos);
    }
    for (const [scopeLabel, tokens] of byScope) {
      matchSec.append(el("div", "dim mono", scopeLabel));
      const ribbon = el("div", "explore-rule-token-ribbon");
      for (const pos of tokens) {
        const cls = "explore-rule-token" +
          (pos.optional ? " optional" : "") +
          (pos.unbound_guard?.runtime ? " guarded" : "");
        const card = el("div", cls);
        const top = el("div", "explore-node-row");
        top.append(el("b", "mono", pos.slot || "literal"));
        if (pos.optional) top.append(el("span", "dim", "optional"));
        if (pos.type) top.append(el("code", "", pos.type));
        addSource(top, pos.source, "YAML");
        card.append(top);
        if (pos.literals?.length) {
          const litRow = el("div", "explore-node-row");
          for (const lit of pos.literals) {
            litRow.append(button("“" + lit + "”", () => visit("word", lit), "explore-node"));
          }
          card.append(litRow);
        }
        const catEntries = Object.entries(pos.categories || {});
        if (catEntries.length) {
          const catRow = el("div", "explore-node-row");
          for (const [field, vals] of catEntries) {
            const list = Array.isArray(vals) ? vals : [vals];
            catRow.append(el("span", "dim", humanize(field) + ":"));
            for (const cat of list) catRow.append(categoryLink(cat));
          }
          card.append(catRow);
        }
        if (pos.requirements && Object.keys(pos.requirements).length) {
          card.append(el("code", "dim", Object.entries(pos.requirements)
            .map(([k, v]) => humanize(k) + (v === true ? "" : "=" + JSON.stringify(v))).join(" · ")));
        }
        if (pos.unbound_guard) card.append(el("span", "dim", pos.unbound_guard.detail));
        ribbon.append(card);
      }
      matchSec.append(ribbon);
    }

    const catSec = section("Referenced categories (" + payload.categories.length + ")");
    if (!payload.categories.length) {
      catSec.append(el("p", "dim", "No category references declared."));
    } else {
      for (const item of payload.categories) {
        const row = el("div", "explore-node-row");
        row.append(
          categoryLink(item.category),
          el("span", "dim", item.root_sense + " · " + item.roles.map(humanize).join(", ")),
          el("span", "dim", item.direct_member_count + " direct / " + item.member_count + " total members · " + item.rule_count + " rules"),
        );
        addSource(row, item.source, "Category YAML");
        catSec.append(row);
      }
    }

    const condSec = section("Runtime conditions (" + payload.conditions.length + ")");
    if (!payload.conditions.length) {
      condSec.append(el("p", "dim", "No where conditions declared."));
    } else {
      const stack = el("div", "fv-stack");
      payload.conditions.forEach((condition, idx) => {
        if (window.RulekitFactView?.renderConditionCard) {
          stack.append(window.RulekitFactView.renderConditionCard(condition, {
            indexLabel: "W" + (idx + 1),
            sourceControl: condition.source ? generationSourceControl(condition.source, "YAML") : null,
            onExploreCategory: (cat) => visit("category", cat),
          }));
        } else {
          const row = el("div", "explore-condition");
          if (condition.ask_form) row.append(el("span", "dim", condition.ask_form + " · "));
          row.append(el("code", "", condition.name + " " + JSON.stringify(condition.arguments)));
          for (const cat of condition.categories || []) row.append(" ", categoryLink(cat));
          addSource(row, condition.source);
          stack.append(row);
        }
      });
      condSec.append(stack);
    }

    const neighborsHost = el("div", "pat-neighbors-host");
    results.append(detail, matchSec, catSec, condSec, neighborsHost);
    if (window.RulekitExplorePatterns?.mountRuleNeighbors) {
      window.RulekitExplorePatterns.mountRuleNeighbors(neighborsHost, {
        ruleId: payload.id,
        onExploreRule: (rid, disp = "visual") => visit("rule", rid, { display: disp }),
        onExploreCategory: (cat) => visit("category", cat, { display: "list" }),
        onOpenSource: (source) => navigateToEditorSource(source),
        onOpenExport: (title, content, filename) => window.RulekitExportModal?.open(title, content, filename),
      });
    }
  }

  function renderRules(container, payload, wordMode) {
    const navigation = el("div", "explore-pager");
    const start = payload.total ? offset + 1 : 0;
    navigation.append(el("span", "dim", payload.total ?
      start + "–" + (offset + payload.rules.length) + " of " + payload.total + " rules" : "No matching rules"));
    if (offset) navigation.append(button("Previous", () => { offset -= 20; load(); }));
    if (offset + payload.rules.length < payload.total) {
      navigation.append(button("Next", () => { offset += 20; load(); }));
    }
    container.append(navigation);
    for (const rule of payload.rules) {
      const card = el("details", "explore-rule");
      const summary = el("summary", "", rule.id);
      summary.append(el("span", "dim", " · " + rule.kind + " · " + rule.positions.length +
        (rule.positions.length === 1 ? " position" : " positions")));
      const body = el("div", "explore-rule-body");
      card.append(summary, body);
      container.append(card);
      card.addEventListener("toggle", () => {
        if (!card.open || body.children.length) return;
        const line = el("div", "explore-node-row");
        if (rule.generation) line.append(el("span", "dim", rule.generation));
        addSource(line, rule.source, "Rule YAML");
        line.append(ruleLink(rule.id));
        line.append(button("Graph", () => visit("rule", rule.id, { display: "graph" })));
        body.append(line);
        if (rule.description) body.append(el("p", "", rule.description));
        for (const hit of [...rule.positions, ...(rule.related_positions || [])]) {
          body.append(renderPosition(rule, hit, wordMode, payload.fingerprint));
        }
        if (rule.conditions.length) body.append(disclosure("Runtime conditions", rule.conditions.map(
          (condition, idx) => () => {
            if (window.RulekitFactView?.renderConditionCard) {
              return window.RulekitFactView.renderConditionCard(condition, {
                compact: true,
                indexLabel: "W" + (idx + 1),
                sourceControl: condition.source ? generationSourceControl(condition.source, "YAML") : null,
                onExploreCategory: (cat) => visit("category", cat),
              });
            }
            const note = el("div", "explore-condition");
            if (condition.ask_form) note.append(el("span", "dim", condition.ask_form + " · "));
            note.append(el("code", "", condition.name + " " + JSON.stringify(condition.arguments)));
            addSource(note, condition.source);
            return note;
          },
        )));
      });
    }
  }

  function renderPosition(rule, hit, wordMode, fingerprint) {
    const row = el("div", "explore-position");
    const line = el("div", "explore-node-row");
    if (wordMode) line.append(el("b", "", hit.form), el("span", "explore-tag", routeLabels[hit.route]));
    const evidenceTag = el("span", "explore-tag", "Confirmed by trace");
    if (hit.confirmation) line.append(evidenceTag);
    line.append(el("span", "dim", hit.label));
    if (hit.ask_form) line.append(el("span", "dim", "Question form · " + hit.ask_form));
    if (!wordMode) line.append(categoryLink(hit.category), el("span", "dim", humanize(hit.role)));
    if (hit.type) line.append(el("code", "", hit.type));
    const guard = hit.unbound_guard;
    if (guard?.runtime) line.append(el("span", "explore-tag", "Negative lookahead"));
    else if (hit.optional) line.append(el("span", "dim", "Optional"));
    if (hit.lexical_senses?.length) line.append(el("span", "dim", hit.lexical_senses.join(" / ")));
    addSource(line, hit.source, "Position YAML");
    row.append(line);
    if (hit.membership) row.append(membershipPath(hit.membership));
    if (hit.requirements && Object.keys(hit.requirements).length) {
      row.append(el("code", "explore-condition dim", Object.entries(hit.requirements)
        .map(([key, value]) => humanize(key) + (value === true ? "" : " = " + JSON.stringify(value))).join(" · ")));
    }
    if (guard) {
      const note = el("div", "explore-node-row dim");
      note.append(el("span", "", guard.detail));
      for (const source of guard.sources) addSource(note, source, "Guard YAML");
      row.append(note);
    }
    for (const constraint of hit.constraints || []) {
      const note = el("div", "explore-node-row dim");
      note.append(el("span", "", constraint.detail));
      for (const source of constraint.sources || [constraint.source]) {
        addSource(note, source, "Condition YAML");
      }
      row.append(note);
    }
    if (hit.example?.status === "unavailable" && !guard) {
      row.append(el("p", "dim", hit.example.detail));
    }
    if (wordMode && hit.path && hit.evidence !== "condition") {
      const verify = el("details", "explore-verify");
      verify.append(el("summary", "", "Verify this use"));
      verify.addEventListener("toggle", () => {
        if (verify.open && verify.children.length === 1) {
          verify.append(verificationForm(rule, hit, fingerprint, () => line.append(evidenceTag)));
        }
      });
      row.append(verify);
    }
    return row;
  }

  function verificationForm(rule, hit, fingerprint, confirmed) {
    const wrap = el("div", "explore-verification-form");
    const field = el("label", "", "Sentence or question with context");
    const input = el("textarea");
    input.rows = 3;
    input.maxLength = 4000;
    input.value = hit.confirmation?.text ?? "";
    field.append(input);
    const actions = el("div", "explore-node-row");
    const output = el("div", "explore-verification-status");
    output.setAttribute("role", "status");

    const traceButton = button("Check trace", () => verify(false), "primary");
    const generateButton = button("Generate example", () => verify(true));
    actions.append(traceButton);
    if (hit.example?.status === "can_try") actions.append(generateButton);
    wrap.append(field, actions, output);

    async function verify(generate) {
      if (!generate && !input.value.trim()) {
        output.textContent = "Enter text to check.";
        input.focus();
        return;
      }
      const id = request;
      traceButton.disabled = generateButton.disabled = true;
      output.textContent = generate ? "Searching for an example…" : "Running the reader…";
      try {
        const payload = await api("POST", "/api/explore/verify", {
          fingerprint, rule_id: rule.id, word: hit.spelling, route: hit.route, scope: hit.scope,
          path: hit.path, senses: hit.lexical_senses || [], ask_form: hit.ask_form, text: generate ? null : input.value.trim(),
          reference_year: referenceYear(),
        });
        if (id !== request) return;
        if (payload.detail && !payload.status) throw new Error(errorMessage(payload.detail));
        if (payload.status === "confirmed") confirmed();
        if (payload.text) input.value = payload.text;
        output.replaceChildren(el("b", "", verificationLabels[payload.status]));
        if (payload.ask_form) output.append(el("p", "dim", "Matched question form · " + payload.ask_form));
        if (payload.bindings?.length) output.append(el("p", "", payload.bindings.join(" · ")));
        if (payload.detail) output.append(el("p", "dim", payload.detail));
        if (payload.text || ["confirmed", "safety_match", "shadowed"].includes(payload.status)) {
          const exploredText = payload.text || input.value.trim();
          output.append(button("Open in Reading", () => {
            $("trace-input").value = exploredText;
            setView("reading");
            runTrace();
          }));
        }
      } catch (error) {
        if (id === request) output.textContent = error.message;
      } finally {
        traceButton.disabled = generateButton.disabled = false;
      }
    }
    return wrap;
  }

  $("explore-mode-category").onclick = () => visit("category", savedQueries.category);
  $("explore-mode-word").onclick = () => visit("word", savedQueries.word);
  $("explore-mode-rule").onclick = () => visit("rule", savedQueries.rule);
  if ($("explore-mode-patterns")) {
    $("explore-mode-patterns").onclick = () => visit("patterns", savedQueries.patterns);
  }
  $("explore-display-list").onclick = () => setDisplayMode("list");
  if ($("explore-display-visual")) $("explore-display-visual").onclick = () => setDisplayMode("visual");
  $("explore-display-graph").onclick = () => setDisplayMode("graph");

  window.RulekitExploreGraph?.configure({
    visit,
    syncSearch,
    addSource,
    verificationForm,
    setStatus: (msg) => { status.textContent = msg; },
    errorMessage,
    routeLabels,
    humanize,
  });
  $("explore-search-form").onsubmit = (event) => {
    event.preventDefault();
    related = null;
    if (currentQuery() !== renderedQuery) resetWordView();
    offset = 0;
    load();
  };
  search.oninput = updateSuggestions;
  search.onchange = () => {
    if (currentQuery() !== renderedQuery) {
      related = null;
      resetWordView();
      offset = 0;
      load();
    }
  };
  function resetWordView() {
    const route = $("explore-route").value;
    wordView = ["boundary", "condition"].includes(route) ? "conditions" :
      ["type", "span"].includes(route) ? "broad" : "focused";
  }

  $("explore-route").onchange = () => {
    resetWordView();
    offset = 0;
    load();
  };
  for (const id of ["explore-kind", "explore-forms"]) {
    $(id).onchange = () => { offset = 0; load(); };
  }
  window.RulekitExplore = {
    visit,
    openCategory(cat, opts = {}) {
      return visit("category", cat, opts);
    },
    openWord(w, opts = {}) {
      return visit("word", w, opts);
    },
    openRuleBlueprint(ruleId, opts = {}) {
      pendingBlueprintOpts = opts || null;
      return visit("rule", ruleId, { display: "visual" });
    },
    openPatterns(tab = null, query = "") {
      pendingPatternTab = tab || null;
      return visit("patterns", query || "");
    },
    activate() {
      if (!dirty) return;
      renderMode();
      updateSuggestions();
      load();
    },
    reload() {
      dirty = true;
      offset = 0;
      ++request;
      if (isActive()) {
        if (displayMode === "graph" && window.RulekitExploreGraph && currentQuery()) {
          dirty = false;
          window.RulekitExploreGraph.reload();
        } else {
          this.activate();
        }
      }
    },
  };
})();
