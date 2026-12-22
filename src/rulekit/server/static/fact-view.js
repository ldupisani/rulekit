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

  /* ---------- Unified Structured Runtime Condition Card ---------- */

  const CONDITION_KINDS = {
    number_compatible: "agreement",
    same_number: "agreement",
    same_lemma: "agreement",
    same_surface: "agreement",
    same_phrase: "agreement",
    bound_requires_form: "agreement",
    owner_matches: "agreement",
    qualifier_matches: "agreement",
    verb_roles_compatible: "roles",
    verb_role_compatible: "roles",
    modifier_host_compatible: "roles",
    preceding_verb_category: "roles",
    adverb_verb_compatible: "compatibility",
    attribute_compatible: "compatibility",
    measure_holder_compatible: "compatibility",
    partitive_compatible: "compatibility",
    polarity_compatible: "compatibility",
    proportional_delta_compatible: "compatibility",
    same_category_membership: "compatibility",
    category_contains: "compatibility",
    text_prefix_split: "compatibility",
    unmarked_present: "compatibility",
    bound_requires_type: "conditional",
    bound_requires_category: "conditional",
    bound_rejects_category: "conditional",
    category_requires_bound: "conditional",
    unbound_requires_category: "conditional",
    same_presence: "conditional",
    mutually_exclusive: "conditional",
    unbound: "exclusion",
    slot_not_category: "exclusion",
    absent: "exclusion",
    distinct: "distinct",
    distinct_measure: "distinct",
    distinct_owner: "distinct",
    distinct_from_owner: "distinct",
    distinct_attribute: "distinct",
    category_nonoverlap: "distinct",
    name_count: "distinct",
    smaller_unit: "order",
    fits_period: "order",
    subset_counts: "order",
    less_than: "order",
    whole_product: "order",
    whole_partition: "order",
  };

  const CONDITION_CATEGORY_KEYS = {
    absent: new Set(["cat"]),
    slot_not_category: new Set(["cat"]),
    preceding_verb_category: new Set(["cat"]),
    same_category_membership: new Set(["cat"]),
    bound_requires_category: new Set(["cat", "bound_cat"]),
    bound_rejects_category: new Set(["cat"]),
    category_requires_bound: new Set(["cat"]),
    unbound_requires_category: new Set(["cat"]),
    polarity_compatible: new Set(["categories"]),
    proportional_delta_compatible: new Set(["direction_cat"]),
    verb_role_compatible: new Set(["verb_cat", "role_cat", "excluded_role_cat"]),
    verb_roles_compatible: new Set(["frame_categories"]),
    measure_holder_compatible: new Set(["proper_name_measure_categories"]),
    attribute_compatible: new Set(["routes"]),
  };

  const CONDITION_SLOT_KEYS = new Set([
    "attribute", "noun", "bound", "unbound", "slot", "slots",
    "measure", "holders", "verb", "entity", "possessed", "owner",
    "qualified", "qualifier", "adverb", "modifier", "host",
    "nominal_host", "object", "substance", "collection", "members",
    "fraction", "direction", "text", "prefix", "complement",
  ]);

  const CONDITION_KEY_LABELS = {
    cat: "category",
    bound_cat: "bound category",
    verb_cat: "verb category",
    role_cat: "required category",
    excluded_role_cat: "excluded category",
    direction_cat: "direction category",
    attr: "attribute",
  };

  const POSITIONAL_ARRAY_LABELS = {
    smaller_unit: ["smaller", "larger"],
    less_than: ["left", "right"],
    subset_counts: ["population", "subset"],
    fits_period: ["duration", "period", "multiplier"],
    whole_product: ["left", "right"],
    whole_partition: ["population", "first share", "second share"],
  };

  const CONDITION_PRIORITY_KEYS = [
    "bound", "unbound", "bound_cat", "verb", "roles", "verb_cat",
    "attribute", "measure", "noun", "holders", "substance",
    "modifier", "host", "nominal_host", "object", "adverb",
    "slot", "slots", "collection", "members", "entity", "possessed",
    "owner", "qualified", "qualifier", "fraction", "direction", "direction_cat",
    "text", "prefix", "complement", "required", "type", "form", "attr",
    "cat", "role_cat", "excluded_role_cat", "frame_categories",
    "proper_name_measure_categories", "routes",
    "allow_proper_name", "allow_plural_class", "allow_plural_pronoun",
    "require_declared_frame", "when_declared", "use_qualifier",
    "same_lemma_outside", "allow_unbound_trigger",
  ];
  const CONDITION_PRIORITY_RANK = new Map(CONDITION_PRIORITY_KEYS.map((k, i) => [k, i]));

  function joinProse(items) {
    const list = Array.isArray(items) ? items.map(String) : [];
    if (!list.length) return "";
    if (list.length === 1) return list[0];
    if (list.length === 2) return `${list[0]} and ${list[1]}`;
    return `${list.slice(0, -1).join(", ")}, and ${list[list.length - 1]}`;
  }

  function summarizeCondition(name, args) {
    if (Array.isArray(args)) {
      const list = joinProse(args);
      switch (name) {
        case "number_compatible": return `Slots ${list} must not conflict in grammatical number.`;
        case "same_number": return `Slots ${list} must share identical singular/plural number.`;
        case "same_lemma": return `Slots ${list} must share the same canonical lemma.`;
        case "same_surface": return `Slots ${list} must share the same written form.`;
        case "same_phrase": return `Slots ${list} must share the same rendered phrase.`;
        case "distinct": return `Slots ${list} must denote distinct identities.`;
        case "distinct_measure": return `Slots ${list} must denote distinct qualified measures.`;
        case "distinct_owner": return `Possessed slots ${list} must have distinct owners.`;
        case "category_nonoverlap": return `Slots ${list} must not form an unqualified category/member overlap.`;
        case "same_presence": return `Optional slots ${list} must bind or be omitted together.`;
        case "mutually_exclusive": return `At most one of optional slots ${list} may bind.`;
        case "unbound": return `Optional slot${args.length === 1 ? "" : "s"} ${list} must remain unbound.`;
        case "smaller_unit": return `Unit ${args[0]} must convert strictly inside ${args[1]}.`;
        case "less_than": return `Numeric value of ${args[0]} must be strictly less than ${args[1]}.`;
        case "subset_counts": return `Subset count ${args[1]} must not exceed population ${args[0]}.`;
        case "fits_period": return `Duration ${args[0]} must fit inside period ${args[1]}${args[2] ? ` (× ${args[2]})` : ""}.`;
        case "whole_product": return `Product of ${args[0]} and ${args[1]} must be a whole integer.`;
        case "whole_partition": return `Successive shares ${args[1]} and ${args[2]} of ${args[0]} must produce whole counts.`;
        default: return "";
      }
    }
    if (!args || typeof args !== "object") return "";
    switch (name) {
      case "attribute_compatible":
        return `Descriptor ${args.attribute} must be licensed for noun ${args.noun}${args.when_declared ? " (when declared)" : ""}.`;
      case "measure_holder_compatible":
        return `Holder${args.holders?.length === 1 ? "" : "s"} ${joinProse(args.holders)} must be licensed to bear measure ${args.measure}${args.attribute ? ` via ${args.attribute}` : ""}${args.when_declared ? " (when declared)" : ""}.`;
      case "partitive_compatible":
        return `Measure ${args.measure}${args.use_qualifier ? " (qualifier)" : ""} and substance ${args.substance} must form a licensed partitive pair.`;
      case "verb_roles_compatible":
        return `Verb ${args.verb} checks mapped semantic roles against category-owned selectional frames${args.require_declared_frame ? " (declared frame required)" : ""}.`;
      case "verb_role_compatible":
        return `When ${args.verb} is in ${args.verb_cat}, ${joinProse(args.roles)} ${args.role_cat ? `must belong to ${args.role_cat}` : `must not belong to ${args.excluded_role_cat}`}.`;
      case "adverb_verb_compatible":
        return `Adverb ${args.adverb} must be licensed for verb ${args.verb}.`;
      case "modifier_host_compatible":
        return `Preposition ${args.modifier} must be licensed for ${args.host_type || "noun"} host ${args.host}${args.object ? ` with object ${args.object}` : ""}.`;
      case "bound_requires_category":
        return `When ${args.bound}${args.bound_cat ? ` (in ${args.bound_cat})` : ""} binds, ${args.slot} must belong to ${args.cat}${args.allow_proper_name ? " or be a proper name" : ""}.`;
      case "bound_rejects_category":
        return `When ${args.bound} binds, ${args.slot} must not belong to ${args.cat}.`;
      case "bound_requires_type":
        return `When ${args.bound} binds, ${args.slot} must satisfy built-in type ${args.type}.`;
      case "bound_requires_form":
        return `When ${args.bound} binds, verb ${args.slot} must be in ${args.form} form.`;
      case "category_requires_bound":
        return `When ${args.slot} belongs to ${args.cat}, optional ${args.bound} must bind.`;
      case "unbound_requires_category":
        return `When optional ${args.unbound} is omitted, ${args.slot} must belong to ${args.cat}.`;
      case "slot_not_category":
        return `Slot ${args.slot} must not belong to ${args.cat}.`;
      case "absent":
        return `No word in the sentence may belong to ${args.cat}.`;
      case "preceding_verb_category":
        return `Nearest preceding verb before ${args.slot} must belong to ${args.cat}.`;
      case "same_category_membership":
        return `Slots ${joinProse(args.slots)} must agree on membership in ${args.cat}${args.same_lemma_outside ? " (same lemma outside)" : ""}.`;
      case "distinct_attribute":
        return `Slots ${joinProse(args.slots)} must carry distinct values for ${args.attr}.`;
      case "distinct_from_owner":
        return `Entity ${args.entity} must differ from the owner of ${args.possessed}.`;
      case "owner_matches":
        return `Determiner ${args.owner} must match the owner of ${args.possessed}.`;
      case "qualifier_matches":
        return `Qualifier of ${args.qualified} must match lemma of ${args.qualifier}.`;
      case "category_contains":
        return `Collection ${args.collection} must name a category containing ${joinProse(args.members)}.`;
      case "polarity_compatible":
        return "Declared polarities must not conflict across scoped slots.";
      case "proportional_delta_compatible":
        return `Proportional delta ${args.fraction} with direction ${args.direction} (${args.direction_cat}) must stay non-negative.`;
      case "unmarked_present":
        return `Verb ${args.verb} with complement ${args.complement} ${args.required ? "must be" : "must not be"} an unmarked simple present.`;
      case "text_prefix_split":
        return `Text ${args.text} must split cleanly after ${args.prefix} (${args.layout || "two-part"}).`;
      case "name_count":
        return `Sentence must contain ${Object.entries(args).map(([k, v]) => `${k} ${v}`).join(", ")} distinct proper name(s).`;
      default:
        return "";
    }
  }

  function isConditionDefault(name, key, value) {
    if (value === null || value === undefined) return true;
    if (typeof value === "string" && value.trim() === "") return true;
    if (Array.isArray(value) && value.length === 0) return true;
    if (typeof value === "boolean" && value === false) {
      if (name === "unmarked_present" && key === "required") return false;
      return true;
    }
    return false;
  }

  function partitionConditionArgs(name, args) {
    const primary = [];
    const defaults = [];
    const renderedCats = new Set();

    if (Array.isArray(args)) {
      const posLabels = POSITIONAL_ARRAY_LABELS[name];
      if (posLabels) {
        args.forEach((slotName, idx) => {
          primary.push({
            label: posLabels[idx] || `slot ${idx + 1}`,
            kind: "slot",
            value: String(slotName),
          });
        });
      } else {
        primary.push({
          label: args.length === 1 ? "slot" : "slots",
          kind: "slots",
          value: args.map(String),
        });
      }
      return { primary, defaults, renderedCats };
    }

    if (!args || typeof args !== "object") {
      if (args !== null && args !== undefined) {
        primary.push({ label: "value", kind: "text", value: String(args) });
      }
      return { primary, defaults, renderedCats };
    }

    const catKeys = CONDITION_CATEGORY_KEYS[name] || new Set();

    // Special paired presentation for polarity_compatible scopes
    if (
      name === "polarity_compatible" &&
      Array.isArray(args.slots) &&
      Array.isArray(args.categories) &&
      args.slots.length === args.categories.length
    ) {
      args.slots.forEach((slotName, idx) => {
        const cat = String(args.categories[idx]);
        renderedCats.add(cat);
        primary.push({
          label: `scope ${idx + 1}`,
          kind: "scope_pair",
          slot: String(slotName),
          category: cat,
        });
      });
      return { primary, defaults, renderedCats };
    }

    const entries = Object.entries(args);
    entries.sort(([a], [b]) => {
      const ra = CONDITION_PRIORITY_RANK.has(a) ? CONDITION_PRIORITY_RANK.get(a) : 999;
      const rb = CONDITION_PRIORITY_RANK.has(b) ? CONDITION_PRIORITY_RANK.get(b) : 999;
      return ra - rb || a.localeCompare(b);
    });

    for (const [k, v] of entries) {
      // verb_roles_compatible roles map -> one clean tile per semantic role
      if (name === "verb_roles_compatible" && k === "roles" && v && typeof v === "object" && !Array.isArray(v)) {
        for (const [roleName, roleSlots] of Object.entries(v)) {
          const list = Array.isArray(roleSlots) ? roleSlots.map(String) : [String(roleSlots)];
          primary.push({
            label: `role · ${roleName.replaceAll("_", " ")}`,
            kind: "slots",
            value: list,
          });
        }
        continue;
      }

      const label = (CONDITION_KEY_LABELS[k] || k).replaceAll("_", " ");
      if (isConditionDefault(name, k, v)) {
        defaults.push({
          key: k,
          label,
          display: Array.isArray(v) ? "[]" : (v === null || v === undefined ? "∅" : String(v)),
        });
        continue;
      }

      if (catKeys.has(k)) {
        const list = Array.isArray(v) ? v.map(String) : [String(v)];
        for (const cat of list) renderedCats.add(cat);
        primary.push({ label, kind: "categories", value: list });
      } else if (
        CONDITION_SLOT_KEYS.has(k) ||
        (name === "verb_role_compatible" && k === "roles") ||
        (name === "verb_roles_compatible" && (k === "allow_proper_name" || k === "allow_plural_class" || k === "allow_plural_pronoun"))
      ) {
        if (Array.isArray(v)) {
          primary.push({ label, kind: "slots", value: v.map(String) });
        } else {
          primary.push({ label, kind: "slot", value: String(v) });
        }
      } else if (typeof v === "boolean") {
        primary.push({ label, kind: "flag", value: v ? "true" : "false", accent: true });
      } else if (Array.isArray(v)) {
        primary.push({ label, kind: "list", value: v.map(String) });
      } else if (typeof v === "object") {
        primary.push({ label, kind: "text", value: formatRefObject(v) });
      } else {
        primary.push({
          label,
          kind: "text",
          value: String(v),
          accent: k === "type" || k === "form" || k === "exactly",
        });
      }
    }

    return { primary, defaults, renderedCats };
  }

  function makeCategoryChip(cat, onExploreCategory) {
    if (onExploreCategory) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "cv-cat-chip mono";
      btn.textContent = cat;
      btn.title = `Explore category ${cat}`;
      btn.onclick = () => onExploreCategory(cat);
      return btn;
    }
    const span = document.createElement("span");
    span.className = "cv-cat-chip cv-cat-chip-static mono";
    span.textContent = cat;
    return span;
  }

  function makeSlotChip(slotName) {
    const span = document.createElement("span");
    span.className = "cv-slot-chip mono";
    span.textContent = slotName;
    return span;
  }

  function renderConditionCard(condition, options = {}) {
    const {
      compact = false,
      indexLabel = null,
      sourceControl = null,
      onOpenSource = null,
      sourceLabel = "YAML",
      onExploreCategory = null,
      statusNode = null,
      showSummary = true,
      extraClass = "",
      extraNodes = [],
    } = options;

    const name = condition?.name || condition?.predicate || "condition";
    const args = condition?.arguments;
    const kind = condition?.kind || CONDITION_KINDS[name] || "compatibility";
    const { primary, defaults, renderedCats } = partitionConditionArgs(name, args);

    // Defensive fallback: if condition.categories carries any category not yet
    // rendered inline inside a tile, expose it as a clickable category tile.
    const extraCats = (condition?.categories || []).filter((c) => !renderedCats.has(c));
    if (extraCats.length) {
      primary.push({ label: "categories", kind: "categories", value: extraCats });
    }

    const card = document.createElement("div");
    card.className = `fv-card fv-cond-card fv-cond-${kind}${compact ? " fv-compact" : ""}${extraClass ? ` ${extraClass}` : ""}`;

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
    const nameEl = document.createElement("span");
    nameEl.className = "fv-type mono";
    nameEl.textContent = name;
    headLeft.append(nameEl);

    const kindEl = document.createElement("span");
    kindEl.className = `fv-role fv-cond-badge-${kind}`;
    kindEl.textContent = kind;
    headLeft.append(kindEl);

    if (condition?.ask_form) {
      const formEl = document.createElement("span");
      formEl.className = "fv-kind mono";
      formEl.textContent = condition.ask_form;
      headLeft.append(formEl);
    }
    head.append(headLeft);

    const headRight = document.createElement("div");
    headRight.className = "fv-head-right";
    if (statusNode) headRight.append(statusNode);
    if (sourceControl) {
      headRight.append(sourceControl);
    } else if (condition?.source && onOpenSource) {
      const yBtn = document.createElement("button");
      yBtn.type = "button";
      yBtn.className = "fv-action-btn";
      yBtn.textContent = sourceLabel;
      yBtn.onclick = () => onOpenSource(condition.source);
      headRight.append(yBtn);
    }
    if (headRight.childNodes.length) head.append(headRight);
    card.append(head);

    // Optional plain-English gloss
    const summaryText = showSummary ? summarizeCondition(name, args) : "";
    if (summaryText) {
      const note = document.createElement("div");
      note.className = "fv-note";
      note.textContent = summaryText;
      card.append(note);
    }

    // Structured parameter grid
    if (primary.length) {
      const grid = document.createElement("dl");
      grid.className = "fv-grid";
      for (const item of primary) {
        const cell = document.createElement("div");
        cell.className = `fv-kv${item.accent ? " fv-kv-accent" : ""}`;
        const dt = document.createElement("dt");
        dt.textContent = item.label;
        const dd = document.createElement("dd");
        dd.className = "mono";

        if (item.kind === "slot") {
          dd.append(makeSlotChip(item.value));
        } else if (item.kind === "slots") {
          const grp = document.createElement("span");
          grp.className = "cv-chip-group";
          for (const s of item.value) grp.append(makeSlotChip(s));
          dd.append(grp);
        } else if (item.kind === "categories") {
          const grp = document.createElement("span");
          grp.className = "cv-chip-group";
          for (const c of item.value) grp.append(makeCategoryChip(c, onExploreCategory));
          dd.append(grp);
        } else if (item.kind === "scope_pair") {
          const pair = document.createElement("span");
          pair.className = "cv-scope-pair";
          const arrow = document.createElement("span");
          arrow.className = "cv-arrow";
          arrow.textContent = "∈";
          pair.append(makeSlotChip(item.slot), arrow, makeCategoryChip(item.category, onExploreCategory));
          dd.append(pair);
        } else if (item.kind === "list") {
          dd.textContent = item.value.join(", ");
        } else {
          dd.textContent = item.value;
        }
        cell.append(dt, dd);
        grid.append(cell);
      }
      card.append(grid);
    }

    // Collapsible disclosure for default/empty condition flags (matches Fact cards)
    if (defaults.length) {
      const det = document.createElement("details");
      det.className = "fv-hidden-details";
      const sum = document.createElement("summary");
      sum.textContent = `${defaults.length} default${defaults.length === 1 ? "" : "s"}`;
      det.append(sum);

      const dGrid = document.createElement("dl");
      dGrid.className = "fv-grid fv-grid-muted";
      for (const d of defaults) {
        const cell = document.createElement("div");
        cell.className = "fv-kv fv-kv-muted";
        const dt = document.createElement("dt");
        dt.textContent = d.label;
        const dd = document.createElement("dd");
        dd.className = "mono";
        dd.textContent = d.display;
        cell.append(dt, dd);
        dGrid.append(cell);
      }
      det.append(dGrid);
      card.append(det);
    }

    for (const extra of extraNodes) {
      if (extra) card.append(extra);
    }
    return card;
  }

  window.RulekitFactView = {
    renderFactCard,
    renderConditionCard,
    summarizeFact,
    summarizeCondition,
    renderFieldsSummary,
    formatValue,
    partitionFields,
    partitionConditionArgs,
  };
})();
