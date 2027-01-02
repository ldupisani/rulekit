"""Assorted static checks: overrides hygiene, quarantine references,
unused categories, literal-token hygiene, and consumer/fact cross-references."""

from __future__ import annotations

import ast
import re
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

from ..data.registry import Registry
from ..data.schemas import PatternRule
from ..kernel.engine import solve
from ..kernel.model import Reading, Unit
from ..kernel.patterns import SKIPPABLE_SENSES, _check_where, is_finite_verb_form
from ..kernel.reference_bindings import construction_references, project_references
from .blast_radius import _rule_gates
from .overlap import Finding


@lru_cache(maxsize=1)
def _known_kernel_batch_kinds() -> frozenset[str]:
    """Require explicit contracts outside the legacy kernel read sites."""
    from .consumer_audit import legacy_kind_reads
    from ..kernel.consumers import DECLARED_BATCH_KINDS

    known: set[str] = set(DECLARED_BATCH_KINDS)
    kernel_root = Path(__file__).resolve().parents[1] / "kernel"
    for py_file in sorted(kernel_root.rglob("*.py")):
        try:
            tree = ast.parse(py_file.read_text(encoding="utf-8"))
        except (OSError, SyntaxError):
            continue
        known.update(legacy_kind_reads(tree))
    return frozenset(known)


def _consumer_and_batch_checks(reg: Registry) -> list[Finding]:
    """Cross-check YAML asks and batch_evidence kinds against registered kernel code."""
    from ..kernel.consumers import CONSUMERS, INTERNAL_CONSUMERS

    findings: list[Finding] = []
    ask_consumer_counts: Counter[str] = Counter()

    def _check_consumer(ask_id: str, name: str | None) -> None:
        if not name:
            return
        ask_consumer_counts[name] += 1
        if name not in CONSUMERS:
            findings.append(
                Finding(
                    "error",
                    "unknown-consumer",
                    f"{ask_id} routes to unregistered consumer {name!r}",
                )
            )
        elif name in INTERNAL_CONSUMERS:
            findings.append(
                Finding(
                    "error",
                    "internal-consumer-ask",
                    f"{ask_id} routes directly to internal consumer {name!r}",
                )
            )

    for ask in reg.asks:
        _check_consumer(ask.id, ask.resolves.get("consumer"))
        for choice in ask.interpretations or ():
            _check_consumer(ask.id, choice.resolves.get("consumer"))

    from .consumer_audit import domain_audits

    for name, handler, declared, audit in domain_audits():
        missing = audit.batch_kinds - declared
        if missing:
            findings.append(Finding(
                "error", "undeclared-domain-evidence",
                f"{name}/{handler.__name__} reads undeclared batch kinds {sorted(missing)!r}",
            ))

    known_batch = _known_kernel_batch_kinds()
    batch_subkinds: Counter[str] = Counter()
    for rule in reg.rules:
        for emit in rule.emits:
            if emit.fact != "batch_evidence":
                continue
            kind = emit.fields.get("kind")
            if not isinstance(kind, str) or not kind or kind.startswith("{"):
                continue
            batch_subkinds[kind] += 1
            if kind not in known_batch:
                findings.append(
                    Finding(
                        "error",
                        "batch-evidence-unknown-kind",
                        f"{rule.id} emits batch_evidence kind {kind!r} which is not "
                        "recognized by any kernel consumer or declared in batch_kinds",
                    )
                )

    if ask_consumer_counts:
        single_ask = sum(1 for count in ask_consumer_counts.values() if count == 1)
        findings.append(
            Finding(
                "info",
                "consumer-fan-in",
                f"{len(ask_consumer_counts)} distinct consumers across {len(reg.asks)} asks "
                f"({single_ask} single-ask); {len(batch_subkinds)} batch_evidence subkinds",
            )
        )
    return findings


def _all_tokens(rule) -> list:
    """Every match token, INCLUDING inside `opt:` groups.

    The recursion is the point, and it is FULLY recursive rather than one level
    deep: every dead literal found in this repo lived in an `opt:` group, where
    the no-op is invisible (the group simply never fires and the rule still
    matches without it) — and two of them are nested an `opt:` inside an `opt:`,
    which a single-level walk silently misses.
    """
    out: list = []

    def walk(tokens):
        for tok in tokens:
            out.append(tok)
            walk(getattr(tok, "opt", None) or ())

    for seq in rule.match.values():
        flat = seq if seq and not isinstance(seq[0], list) else [t for s in seq for t in s]
        walk(flat)
    return out


def _literal_checks(reg: Registry) -> list[Finding]:
    """Hygiene for `lit` tokens and `lit` ALTERNATIONS.

    Keep structural errors separate from category suggestions.

    A WHOLLY dead literal — every option skippable-sensed, no `consume_skipped`
    — is NOT a finding here: `compile_registry` refuses such a pack outright,
    so this module can never see one. That is the stronger enforcement and the
    only one, which is why nothing duplicates it.

    - `partially-dead-alternation`: SOME but not all options are dead. The
      token still fires, silently narrowed to its live options — a mistake the
      alternation primitive newly makes possible.
    - `alternation-should-be-category` flags undeclared same-sense choices.
      A pinned grammatical category or operator spelling must still pass its
      own consistency check, including when vocabulary changes.
    """
    findings: list[Finding] = []
    for rule in (*reg.rules, *reg.ask_forms):
        for tok in _all_tokens(rule):
            opts = tok.lit_options
            if not opts or tok.consume_skipped:
                continue
            entries = {o: reg.lexicon.get(o) for o in opts}
            # a word the lexicon does not know is not dead — it simply has no
            # sense to be skippable, and packs may rely on unlexicalised forms
            dead = {
                o for o, e in entries.items()
                if e is not None and set(e.senses) <= SKIPPABLE_SENSES
            }
            # NOTE: a WHOLLY dead literal is not reported here. `compile_registry`
            # refuses to build a registry containing one, and `rulekit lint`
            # needs a compiled registry — so a check for it could never fire.
            # One enforcement point, at load.
            if dead == set(opts):
                continue
            if dead:
                findings.append(
                    Finding("warning", "partially-dead-alternation",
                            f"{rule.id} alternation {list(opts)} has skippable-only "
                            f"option(s) {sorted(dead)} that can never match — the "
                            "token is silently narrowed to the rest")
                )
            if len(opts) > 1:
                roots = []
                for o, e in entries.items():
                    roots.append(set(e.senses) if e is not None else set())
                shared = set.intersection(*roots) if roots else set()
                # articles/punct are pure skeleton — 'a'/'an' sharing the
                # `article` sense is allomorphy, not a class worth naming
                shared -= SKIPPABLE_SENSES
                # Both declarations are enforceable contracts. Neither can
                # waive the independent dead-option diagnostics above.
                if tok.cat:
                    if (tok.cat not in reg.surface_only_categories
                            or set(opts) != set(reg.cat_members_deep(tok.cat))
                            or reg.root_sense(tok.cat) not in shared):
                        findings.append(Finding(
                            "error", "literal-category-mismatch",
                            f"{rule.id} {list(opts)} must exactly match the surface-only category {tok.cat!r}",
                        ))
                elif tok.operator_spelling:
                    op = getattr(rule, "resolves", {}).get("op")
                    if (not isinstance(op, str) or not op or not shared
                            or not tok.operator_spelling.startswith(op)
                            or set(opts) != {tok.operator_spelling, op}):
                        findings.append(Finding(
                            "error", "literal-operator-mismatch",
                            f"{rule.id} {list(opts)} must pair the operator spelling with its resolved abbreviation",
                        ))
                elif shared:
                    findings.append(
                        Finding("warning", "alternation-should-be-category",
                                f"{rule.id} alternation {list(opts)} shares the sense "
                                f"{sorted(shared)!r} — a CATEGORY would fit, and unlike "
                                "an alternation a category is refusable by `span_blocks` "
                                "and visible to blast-radius. Say why if not")
                    )
    return findings


_IDENT_RE = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*")

_PAYLOAD_TYPES = frozenset({
    "counted",
    "number",
    "fraction",
    "multiplier",
    "nonunit_multiplier",
    "currency",
})

_PAYLOAD_SLOT_NAMES = frozenset({
    "period",
    "container",
    "lot",
    "other",
    "who",
    "first",
    "second",
    "recipient",
    "standard",
    "std",
})

_SYMMETRIC_ROLE_PAIRS = (
    ("who", "standard"),
    ("who", "std"),
    ("who", "recipient"),
    ("standard", "recipient"),
    ("item", "other"),
    ("item", "standard"),
    ("item", "base"),
    ("target", "reference"),
    ("target", "base"),
    ("solvent", "component"),
)


def _referenced_slots(rule) -> set[str]:
    used: set[str] = set()
    for emit in rule.emits:
        for val in emit.fields.values():
            used.update(_IDENT_RE.findall(str(val)))
        if getattr(emit, "attribution", None):
            used.update(_IDENT_RE.findall(str(emit.attribution)))
    for pred in rule.where:
        used.update(_IDENT_RE.findall(str(pred.model_dump(exclude_none=True))))
    for key, val in (rule.references or {}).items():
        used.add(key)
        used.add(val)
    for key, val in (rule.bindings or {}).items():
        used.add(key)
        if isinstance(val, dict):
            used.update(val.values())
    for key, val in (rule.satisfies or {}).items():
        used.add(key)
        if isinstance(val, list):
            used.update(val)
    return used


def _cat_admits_nonfinite(reg: Registry, cat: str) -> bool:
    has_fin = False
    has_nonfin = False
    for member in reg.cat_members_deep(cat):
        entry = reg.lexicon.get(member)
        if entry is None:
            continue
        lemma = entry.verb.lemma if entry.verb and entry.verb.lemma else member
        if is_finite_verb_form(member, lemma, reg):
            has_fin = True
        else:
            has_nonfin = True
        if has_fin and has_nonfin:
            return True
    return False


def _has_distinct_guard(rule, a: str, b: str) -> bool:
    for pred in rule.where:
        dumped = pred.model_dump(exclude_none=True)
        for key, val in dumped.items():
            if "distinct" in key:
                toks = set(_IDENT_RE.findall(str(val)))
                if a in toks and b in toks:
                    return True
    return False


def _refers_to_prior_sentence(slot: object, prior: Reading) -> bool:
    return isinstance(slot, Unit) and any(
        obligation.need == "refers" and obligation.target in prior.units
        for obligation in slot.obligations()
    )


def _excluded_preferences(rule: PatternRule, reg: Registry, text: str) -> set[int]:
    """Return the lexical filters that would exclude this clean reader match."""
    result = solve(text, reg, tracing=False)
    if (result.document is None or result.question is not None or result.deficiencies()
            or result.store.collisions or result.store.quarantined):
        return set()
    index = 0
    prior = None
    context = rule.generation_context
    if context is not None:
        if len(result.premises) != 1 + len(context.before) + len(context.after):
            return set()
        if context.missing_fact_counts(result.store.facts):
            return set()
        index = len(context.before)
    elif len(result.premises) == 2 and rule.generation == "premise":
        # Only an omitted reference can use an extra antecedent sentence.
        prior = result.premises[0]
        index = 1
    elif len(result.premises) != 1:
        return set()
    reading = result.premises[index]
    excluded = set()
    for hit in result.document.rule_results.get(reading.sentence_index, ()):
        if hit.match.rule.id != rule.id:
            continue
        # A proposed fact can be superseded during document resolution.
        if not any(fact in result.store.facts for fact in hit.facts):
            continue
        slots = project_references(
            construction_references(rule, hit.match.slots), hit.match.slots, reg,
            sentence_index=reading.sentence_index,
        )
        if slots is None:
            continue
        for i, predicate in enumerate(rule.generation_where, start=1):
            if prior is not None and not any(
                _refers_to_prior_sentence(slots.get(name), prior) for name in predicate.unbound or ()
            ):
                continue
            # A preference needs a real contrast in the reader. Missing
            # optional material cannot witness a lexical choice.
            gate = predicate.bound_requires_category
            agreement = predicate.same_category_membership
            if gate is not None:
                if gate.slot not in slots:
                    continue
            elif agreement is not None:
                if not all(name in slots for name in agreement.slots):
                    continue
            elif predicate.less_than:
                # Only two stated quantities can demonstrate a sampling
                # preference for their order. A missing operand cannot.
                if not all(isinstance(unit := slots.get(name), Unit)
                           and unit.features.get("value") is not None
                           for name in predicate.less_than):
                    continue
            elif predicate.whole_product:
                if not all(name in slots for name in predicate.whole_product):
                    continue
            elif predicate.distinct_owner:
                if not all(isinstance(unit := slots.get(name), Unit)
                           and unit.features.get("owner") for name in predicate.distinct_owner):
                    continue
            elif predicate.same_lemma or predicate.distinct:
                if not all(name in slots for name in (predicate.same_lemma or predicate.distinct)):
                    continue
            elif not predicate.unbound or not any(name in slots for name in predicate.unbound):
                continue
            probe = rule.model_copy(update={"where": [predicate]})
            if not _check_where(probe, slots, reading, reg):
                excluded.add(i)
    return excluded


def _generation_drift(rule: PatternRule, reg: Registry) -> list[Finding]:
    """Require evidence for each lexical preference and reject stale examples."""
    covered = set()
    findings = []
    for index, text in enumerate(rule.generation_where_examples, start=1):
        excluded = _excluded_preferences(rule, reg, text)
        if not excluded:
            findings.append(Finding(
                "error", "generation-where-drift",
                f"{rule.id} generation_where_examples #{index} needs a clean reading with "
                "declared context and an admitted target fact excluded by a generation-only preference",
            ))
        covered.update(excluded)
    missing = set(range(1, len(rule.generation_where) + 1)) - covered
    if missing:
        findings.append(Finding(
            "error", "generation-where-drift",
            f"{rule.id} generation_where constraints {sorted(missing)} lack evidence "
            "of a lexical preference. Put semantic constraints in reader `where`.",
        ))
    return findings


def _ambiguity_checks(reg: Registry) -> list[Finding]:
    """Anti-ambiguity guards covering silent slot drops, unguarded bare
    verbs, non-finite main-clause verbs, missing symmetric distinctness, and
    reader/generator `generation_where` drift."""
    findings: list[Finding] = []
    for rule in reg.rules:
        if rule.generation == "safety":
            continue
        toks = _all_tokens(rule)
        cat_slots = {t.slot for t in toks if t.slot and t.cat}

        # 1. generation_where drift
        if rule.generation_where:
            findings.extend(_generation_drift(rule, reg))

        # 2. unguarded bare type: verb
        for tok in toks:
            if not (tok.slot and tok.type == "verb" and not tok.cat):
                continue
            guarded = False
            for pred in rule.where:
                if pred.bound_requires_category and pred.bound_requires_category.slot == tok.slot:
                    guarded = True
                elif (
                    pred.same_lemma
                    and tok.slot in pred.same_lemma
                    and any(s in cat_slots for s in pred.same_lemma if s != tok.slot)
                ):
                    guarded = True
                elif (
                    pred.verb_roles_compatible
                    and pred.verb_roles_compatible.verb == tok.slot
                    and pred.verb_roles_compatible.require_declared_frame
                ):
                    guarded = True
            if not guarded:
                findings.append(
                    Finding(
                        "error",
                        "unguarded-bare-verb",
                        f"{rule.id} slot {tok.slot!r} uses bare `type: verb` without a "
                        "positive verb category or declared-frame guard",
                    )
                )

        # 3. non-finite main-clause verb category without form flag
        for seq in rule.match.values():
            flat = seq if seq and not isinstance(seq[0], list) else [t for s in seq for t in s]
            prev = None
            for tok in flat:
                if (
                    tok.slot
                    and tok.cat
                    and (tok.cat == "verb" or "verb" in reg.cat_ancestors(tok.cat))
                    and not (
                        tok.finite_form
                        or tok.bare_form
                        or tok.present_participle
                        or tok.past_participle
                    )
                ):
                    prev_aux = False
                    if prev is not None:
                        if prev.lit and "to" in (
                            prev.lit if isinstance(prev.lit, list) else [prev.lit]
                        ):
                            prev_aux = True
                        if prev.cat and any(
                            k in prev.cat
                            for k in ("modal", "copula", "infinitival", "auxiliary", "be_")
                        ):
                            prev_aux = True
                    if not prev_aux and _cat_admits_nonfinite(reg, tok.cat):
                        form_gated = any(
                            (p.unbound_requires_category and p.unbound_requires_category.slot == tok.slot)
                            or (p.bound_requires_form and p.bound_requires_form.slot == tok.slot)
                            for p in rule.where
                        )
                        if not form_gated:
                            findings.append(
                                Finding(
                                    "error",
                                    "nonfinite-main-verb",
                                    f"{rule.id} slot {tok.slot!r} (cat {tok.cat!r}) admits "
                                    "non-finite forms without `finite_form`/participle/bare_form",
                                )
                            )
                prev = tok

        # 4. silent dropped payload slot
        if rule.emits:
            used = _referenced_slots(rule)
            for tok in toks:
                if not tok.slot or tok.elapsed_time or tok.slot in used:
                    continue
                if (
                    tok.counted
                    or tok.type in _PAYLOAD_TYPES
                    or tok.slot in _PAYLOAD_SLOT_NAMES
                ):
                    findings.append(
                        Finding(
                            "error",
                            "silent-dropped-slot",
                            f"{rule.id} matches payload slot {tok.slot!r} "
                            f"({tok.cat or tok.type or 'slot'}) but never references it",
                        )
                    )

        # 5. missing symmetric distinctness guard
        by_slot = {t.slot: t for t in toks if t.slot}
        for a, b in _SYMMETRIC_ROLE_PAIRS:
            if a not in by_slot or b not in by_slot:
                continue
            ta, tb = by_slot[a], by_slot[b]
            if ta.cat and tb.cat:
                if ta.cat != tb.cat and not reg.category_terms_overlap(ta.cat, tb.cat):
                    continue
            elif ta.type != tb.type and not (
                ta.type in ("entity", "name") and tb.type in ("entity", "name")
            ):
                continue
            if not _has_distinct_guard(rule, a, b):
                if a == "item" and b in ("base", "standard") and (
                    _has_distinct_guard(rule, "who", "standard")
                    or _has_distinct_guard(rule, "who", "std")
                    or (
                        "other" in by_slot
                        and _has_distinct_guard(rule, "item", "other")
                        and _has_distinct_guard(rule, "other", b)
                    )
                ):
                    continue
                findings.append(
                    Finding(
                        "error",
                        "missing-symmetric-distinct",
                        f"{rule.id} pairs symmetric slots ({a!r}, {b!r}) without a "
                        "`distinct*` anti-reflexivity guard",
                    )
                )

    return findings


_CLOSED_CLASS_SENSES = frozenset({
    "preposition", "particle", "pronoun", "conjunction",
    "article", "adverb", "comparative",
})
_FUNCTION_CLOSED_CLASS_SENSES = frozenset({
    "auxiliary", "conjunction", "determiner", "preposition",
    "pronoun", "quantifier",
})


def _ontology_checks(reg: Registry) -> list[Finding]:
    """Static taxonomy hygiene: disjoint overlaps, redundant includes, alias twins,
    closed-class wrappers, verb inflection drift, unit/measure symmetry, and
    conversion-table completeness."""
    findings: list[Finding] = []
    members_by_cat: dict[str, list[str]] = defaultdict(list)
    for word in sorted(reg._surface_categories):
        for cat in reg._surface_categories[word]:
            members_by_cat[cat].append(word)

    # 1. Disjointness overlap check over the full compiled surface/sub-sense closure.
    sense_members_by_cat: dict[str, set[str]] = defaultdict(set)
    for word in sorted(reg._surface_categories):
        noun_subs = [
            sub
            for sub in reg.word_sub_senses.get(word, ())
            if (d := reg.word_sub_sense_defs.get((word, sub))) is None
            or d.base_sense == "noun"
        ]
        if noun_subs:
            for sub in noun_subs:
                for cat in reg._sense_categories.get((word, sub), ()):
                    sense_members_by_cat[cat].add(f"{word}#{sub}")
        else:
            for cat in reg._surface_categories[word]:
                sense_members_by_cat[cat].add(word)
    seen_pairs: set[tuple[str, str]] = set()
    for left, others in sorted(reg.category_disjoint.items()):
        left_set = sense_members_by_cat.get(left, set())
        if not left_set:
            continue
        for right in others:
            pair = (left, right) if left < right else (right, left)
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            overlap = sorted(left_set & sense_members_by_cat.get(right, set()))
            if overlap:
                findings.append(
                    Finding(
                        "error",
                        "category-disjoint-overlap",
                        f"disjoint categories {pair[0]!r} and {pair[1]!r} share surfaces {overlap[:8]}",
                    )
                )

    # 2. Redundant includes pointing at an existing parent descendant.
    for union, sources in sorted(reg.category_includes.items()):
        for src in sources:
            if union in reg.cat_ancestors(src):
                findings.append(
                    Finding(
                        "warning",
                        "category-redundant-include",
                        f"category {union!r} redundantly includes descendant {src!r}",
                    )
                )

    # 3. Identical-extension duplicate categories (same compiled member set & flags).
    surface_only = getattr(reg, "surface_only_categories", frozenset())
    by_signature: dict[tuple, list[str]] = defaultdict(list)
    for cat in sorted(reg.category_parents):
        mems = tuple(members_by_cat.get(cat, ()))
        if len(mems) < 2:
            continue
        roles = tuple(sorted(reg.selectional_roles.get(cat, {}).items()))
        flags = (
            reg.category_polarity.get(cat),
            cat in reg.interchangeable_categories,
            cat in reg.superordinate_categories,
            cat in reg.coordinated_superordinate_categories,
            cat in reg.dimension_categories,
            cat in surface_only,
            roles,
        )
        by_signature[(mems, flags)].append(cat)
    for (mems, _), cats in sorted(by_signature.items(), key=lambda item: (-len(item[1]), item[1])):
        if len(cats) > 1:
            findings.append(
                Finding(
                    "info",
                    "category-duplicate-extension",
                    f"categories {cats} have identical {len(mems)}-surface extension {list(mems[:4])}",
                )
            )

    # 4. Closed-class single-word alias clusters.
    single_by_word: dict[str, list[str]] = defaultdict(list)
    for cat in sorted(reg.category_parents):
        if reg.root_sense(cat) not in _CLOSED_CLASS_SENSES:
            continue
        mems = members_by_cat.get(cat, ())
        if len(mems) == 1:
            single_by_word[mems[0]].append(cat)
    for word, cats in sorted(single_by_word.items()):
        if len(cats) >= 2:
            findings.append(
                Finding(
                    "info",
                    "category-single-word-literal-wrapper",
                    f"closed-class word {word!r} has {len(cats)} separate 1-word categories: {cats}",
                )
            )

    # 5. Verb inflection asymmetry across finite/bare forms of one lemma.
    finite_by_lemma: dict[str, set[str]] = defaultdict(set)
    for surface, entry in reg.lexicon.items():
        if "verb" not in entry.senses:
            continue
        verb = entry.verb
        lemma = verb.lemma if verb is not None and verb.lemma else surface
        if not reg._is_finite_or_bare_verb_inflection(surface, lemma):
            continue
        finite_by_lemma[lemma].add(surface)
    multi_lemmas = {lemma: forms for lemma, forms in finite_by_lemma.items() if len(forms) >= 2}
    for cat in sorted(reg.category_parents):
        if reg.root_sense(cat) != "verb" or cat in surface_only:
            continue
        cat_mems = set(members_by_cat.get(cat, ()))
        if not cat_mems:
            continue
        partial = [
            lemma for lemma, forms in sorted(multi_lemmas.items())
            if (cat_mems & forms) and not forms.issubset(cat_mems)
        ]
        if partial:
            findings.append(
                Finding(
                    "warning",
                    "verb-inflection-asymmetry",
                    f"verb category {cat!r} has partial finite/bare membership for {len(partial)} "
                    f"lemma(s): {partial[:5]}",
                )
            )

    # 6. Conversion units must belong to `measure_unit` (excluding currency units).
    if "measure_unit" in reg.category_parents and reg.conversions:
        currency_cats = tuple(
            cat for cat in ("currency", "currency_unit") if cat in reg.category_parents
        )
        conv_units = sorted({unit for pair in reg.conversions for unit in pair})
        for unit in conv_units:
            if any(reg.word_in_category(unit, cat) for cat in currency_cats):
                continue
            if not reg.word_in_category(unit, "measure_unit"):
                findings.append(
                    Finding(
                        "error",
                        "conversion-unit-missing-from-measure-unit",
                        f"conversion unit {unit!r} is not in 'measure_unit'",
                    )
                )

    # 7. Concrete `X_unit` paired with a `dimension: true` `X_measure` must descend from it.
    for meas in sorted(reg.dimension_categories):
        if not meas.endswith("_measure"):
            continue
        unit_cat = f"{meas[:-8]}_unit"
        if unit_cat in reg.category_parents and meas not in reg.cat_ancestors(unit_cat):
            findings.append(
                Finding(
                    "warning",
                    "detached-unit-measure-pair",
                    f"unit category {unit_cat!r} is detached from dimension family "
                    f"{meas!r} (parent={reg.category_parents[unit_cat]!r})",
                )
            )

    # 8. Explicit members already covered by a category's own `includes:` (sub-sense aware).
    explicit_by_cat = getattr(reg, "explicit_category_members", {})
    for cat, sources in sorted(reg.category_includes.items()):
        if cat in surface_only:
            continue
        explicit = explicit_by_cat.get(cat, ())
        if not explicit:
            continue
        redundant: list[str] = []
        for raw_member in explicit:
            if "#" in raw_member:
                base, sub = raw_member.split("#", 1)
                if any(reg.word_in_category(base, src, sub_sense=sub) for src in sources):
                    redundant.append(raw_member)
            else:
                subs = reg.word_sub_senses.get(raw_member, ())
                if subs:
                    if all(
                        any(reg.word_in_category(raw_member, src, sub_sense=sub) for src in sources)
                        for sub in subs
                    ):
                        redundant.append(raw_member)
                elif any(reg.word_in_category(raw_member, src) for src in sources):
                    redundant.append(raw_member)
        if redundant:
            findings.append(
                Finding(
                    "warning",
                    "redundant-included-category-member",
                    f"category {cat!r} explicitly lists member(s) already inherited via "
                    f"includes {list(sources)}: {redundant[:8]}",
                )
            )

    # 9. Detached duplicate closed-class function-word categories with identical signatures.
    adp_by_cat: dict[str, set[tuple]] = defaultdict(set)
    for frames in reg.adposition_roles.values():
        for prep, obj, verb, flag in frames:
            adp_by_cat[prep].add((obj, verb, flag))
    nom_adp_by_cat: dict[str, set[tuple]] = defaultdict(set)
    for frames in reg.nominal_adposition_roles.values():
        for prep, obj, host in frames:
            nom_adp_by_cat[prep].add((obj, host))
    fn_by_sig: dict[tuple, list[str]] = defaultdict(list)
    for cat in sorted(reg.category_parents):
        root = reg.root_sense(cat)
        if root not in _FUNCTION_CLOSED_CLASS_SENSES:
            continue
        mems = tuple(members_by_cat.get(cat, ()))
        if len(mems) < 2:
            continue
        compat_sig = (
            tuple(sorted(reg.attribute_compatibility.get(cat, ()))),
            tuple(sorted(adp_by_cat.get(cat, ()))),
            tuple(sorted(nom_adp_by_cat.get(cat, ()))),
        )
        fn_by_sig[(root, mems, cat in surface_only, reg.category_polarity.get(cat), compat_sig)].append(cat)
    for (root, mems, _, _, _), cats in sorted(fn_by_sig.items()):
        if len(cats) < 2:
            continue
        detached = [
            c for c in cats
            if not any(
                other != c and (other in reg.cat_ancestors(c) or c in reg.cat_ancestors(other))
                for other in cats
            )
        ]
        if len(detached) >= 2:
            findings.append(
                Finding(
                    "warning",
                    "duplicate-closed-class-category",
                    f"detached {root} categories {detached} share identical extension {list(mems)}",
                )
            )

    return findings


def _relation_referenced_categories(reg: Registry) -> set[str]:
    """Categories participating in any semantic relation, role frame, or compatibility table."""
    refs: set[str] = set()
    for union, sources in reg.category_includes.items():
        refs.add(union)
        refs.update(sources)
    for verb, roles in reg.selectional_roles.items():
        refs.add(verb)
        refs.update(roles.values())
    for frames in reg.adposition_roles.values():
        for prep, obj, verb, _ in frames:
            refs.update((prep, obj, verb))
    for frames in reg.nominal_adposition_roles.values():
        for prep, obj, host in frames:
            refs.add(prep)
            refs.add(host)
            if obj is not None:
                refs.add(obj)
    for left, others in reg.category_disjoint.items():
        refs.add(left)
        refs.update(others)
    refs.update(reg.category_antonyms.keys())
    refs.update(reg.category_antonyms.values())
    for table_name in (
        "attribute_compatibility",
        "measure_holder_compatibility",
        "partitive_measure_compatibility",
        "adverb_verb_compatibility",
    ):
        table = getattr(reg, table_name, {})
        for origin, targets in table.items():
            refs.add(origin)
            refs.update(targets)
    refs.update(reg.property_formulas.keys())
    refs.update(reg.parameter_bindings.keys())
    refs.update(reg.formula_unit_categories.values())
    refs.update(reg.interchangeable_categories)
    refs.update(reg.superordinate_categories)
    refs.update(reg.coordinated_superordinate_categories)
    refs.update(reg.dimension_categories)
    return refs


def lint_checks(reg: Registry) -> list[Finding]:
    findings: list[Finding] = _literal_checks(reg)
    findings.extend(_consumer_and_batch_checks(reg))
    findings.extend(_ambiguity_checks(reg))
    findings.extend(_ontology_checks(reg))
    rule_ids = {r.id for r in reg.rules}

    for rule in reg.rules:
        if rule.overrides:
            target = rule.overrides.get("rule")
            reason = rule.overrides.get("reason")
            if target not in rule_ids:
                findings.append(
                    Finding("error", "override-dangling",
                            f"{rule.id} overrides unknown rule {target!r}")
                )
            if not reason:
                findings.append(
                    Finding("error", "override-unreasoned",
                            f"{rule.id} overrides {target!r} without a reason")
                )
            else:
                findings.append(
                    Finding("info", "override",
                            f"{rule.id} overrides {target} — goal is zero of these")
                )

    used_gates: set[str] = set()
    if reg.notation:
        for p in reg.notation.productions():
            used_gates.update(cat for _, cat in reg.notation.category_roles(p))
    for rule in (*reg.rules, *reg.ask_forms):
        used_gates.update(_rule_gates(rule))
    relation_refs = _relation_referenced_categories(reg)
    for cat in sorted(reg.category_parents):
        in_hierarchy_of_used = any(
            cat in reg.cat_ancestors(g) or g in reg.cat_ancestors(cat)
            for g in used_gates
            if g in reg.category_parents
        )
        has_polarity = cat in reg.category_polarity
        has_ctx = any(gate == cat for gate, _ in reg.context_synonyms.values())
        if not in_hierarchy_of_used and not has_polarity and not has_ctx and cat not in relation_refs:
            findings.append(
                Finding("info", "category-unused",
                        f"category {cat!r} has no gating rule, relation, polarity, or "
                        "context synonym yet")
            )
    return findings
