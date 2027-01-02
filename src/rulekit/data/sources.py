"""Source locations retained from round-trip YAML for authoring tools.

This metadata never enters Registry compilation or inference. Pack loading
already uses ruamel's round-trip nodes, so indexing their line/column data here
keeps the YAML document as the one source of truth.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .schemas import (
    CategoriesDoc,
    ExpenditureClass,
    ContractionsDoc,
    LexiconDoc,
    NumbersDoc,
    RulesDoc,
    TemplatesDoc,
)


@dataclass(frozen=True)
class SourceRef:
    """One editable declaration, using 1-based editor coordinates."""

    path: Path
    line: int
    column: int
    kind: str
    label: str

    def to_json(self) -> dict[str, str | int]:
        return {
            "path": str(self.path),
            "line": self.line,
            "column": self.column,
            "kind": self.kind,
            "label": self.label,
        }


@dataclass
class SourceIndex:
    """Authoring lookup tables merged across a project's loaded packs."""

    rules: dict[str, SourceRef] = field(default_factory=dict)
    asks: dict[str, SourceRef] = field(default_factory=dict)
    rule_templates: dict[str, SourceRef] = field(default_factory=dict)
    template_defs: dict[tuple[str, str], SourceRef] = field(default_factory=dict)
    ask_forms: dict[tuple[str, str], SourceRef] = field(default_factory=dict)
    ask_form_tokens: dict[tuple[str, str, tuple[int, ...]], SourceRef] = field(default_factory=dict)
    ask_form_where: dict[tuple[str, str, int], SourceRef] = field(default_factory=dict)
    # Both premise and ask IDs use the token/predicate lookup tables.
    rule_tokens: dict[tuple[str, int], SourceRef] = field(default_factory=dict)
    rule_token_paths: dict[tuple[str, tuple[int, ...]], SourceRef] = field(
        default_factory=dict
    )
    pattern_question_paths: dict[tuple[str, tuple[int, ...]], SourceRef] = field(
        default_factory=dict
    )
    rule_where: dict[tuple[str, int], SourceRef] = field(default_factory=dict)
    lexicon: dict[str, SourceRef] = field(default_factory=dict)
    morphology: dict[tuple[str, str], SourceRef] = field(default_factory=dict)
    contractions: dict[str, SourceRef] = field(default_factory=dict)
    categories: dict[str, SourceRef] = field(default_factory=dict)
    category_members: dict[tuple[str, str], SourceRef] = field(default_factory=dict)
    qualified_category_members: dict[tuple[str, str, str], SourceRef] = field(default_factory=dict)
    attribute_compatibility: dict[tuple[str, str], SourceRef] = field(
        default_factory=dict
    )
    adverb_verb_compatibility: dict[tuple[str, str], SourceRef] = field(
        default_factory=dict
    )
    measure_holder_compatibility: dict[tuple[str, str], SourceRef] = field(
        default_factory=dict
    )
    partitive_measure_compatibility: dict[tuple[str, str], SourceRef] = field(
        default_factory=dict
    )
    subject_role_derivations: dict[tuple[str, str], SourceRef] = field(
        default_factory=dict
    )
    expenditure_classes: dict[ExpenditureClass, SourceRef] = field(default_factory=dict)
    adposition_roles: dict[str, SourceRef] = field(default_factory=dict)
    temporal_offsets: dict[str, SourceRef] = field(default_factory=dict)
    properties: dict[tuple[str, str, str], SourceRef] = field(default_factory=dict)
    numeric: dict[tuple[str, str], SourceRef] = field(default_factory=dict)

    def merge(self, other: "SourceIndex") -> None:
        """Merge one pack, preserving the first declaration for duplicate data."""

        for name in (
            "rules",
            "asks",
            "rule_templates",
            "template_defs",
            "ask_forms",
            "ask_form_tokens",
            "ask_form_where",
            "rule_tokens",
            "rule_token_paths",
            "pattern_question_paths",
            "rule_where",
            "lexicon",
            "morphology",
            "contractions",
            "categories",
            "category_members",
            "qualified_category_members",
            "attribute_compatibility",
            "adverb_verb_compatibility",
            "measure_holder_compatibility",
            "partitive_measure_compatibility",
            "subject_role_derivations",
            "expenditure_classes",
            "adposition_roles",
            "temporal_offsets",
            "properties",
            "numeric",
        ):
            target = getattr(self, name)
            for key, ref in getattr(other, name).items():
                target.setdefault(key, ref)


def _position(node: Any, *, key: Any = None, item: int | None = None) -> tuple[int, int]:
    """Read a ruamel coordinate and convert it to an editor coordinate."""

    try:
        if key is not None:
            line, column = node.lc.key(key)
        elif item is not None:
            line, column = node.lc.item(item)
        else:
            line, column = node.lc.line, node.lc.col
    except (AttributeError, KeyError, TypeError):
        line, column = 0, 0
    return line + 1, column + 1


def _ref(
    path: Path,
    node: Any,
    *,
    kind: str,
    label: str,
    key: Any = None,
    item: int | None = None,
) -> SourceRef:
    line, column = _position(node, key=key, item=item)
    return SourceRef(
        path=path.resolve(),
        line=line,
        column=column,
        kind=kind,
        label=label,
    )


def _index_rules(
    index: SourceIndex,
    path: Path,
    raw: Any,
    doc: RulesDoc,
    *,
    imported_template_sources: dict[str, tuple[Path, Any, Any, str]] | None = None,
) -> None:
    def index_tokens(
        rule_id: str,
        raw_tokens: Any,
        token_path: tuple[int, ...] = (),
        kind: str = "rule",
        scope: str = "sentence",
        form: str | None = None,
    ) -> None:
        if not isinstance(raw_tokens, list):
            return
        for token_no, raw_token in enumerate(raw_tokens):
            current_path = (*token_path, token_no)
            ref = _ref(
                path,
                raw_tokens,
                kind=f"{kind}-token",
                label=(
                    f"{rule_id} token "
                    + ".".join(str(part + 1) for part in current_path)
                ),
                item=token_no,
            )
            if form is not None:
                index.ask_form_tokens[(rule_id, form, current_path)] = ref
            elif kind == "ask" or scope == "sentence":
                index.rule_token_paths[(rule_id, current_path)] = ref
                if len(current_path) == 1:
                    index.rule_tokens[(rule_id, token_no)] = ref
            else:
                index.pattern_question_paths[(rule_id, current_path)] = ref
            if isinstance(raw_token, dict):
                index_tokens(rule_id, raw_token.get("opt"), current_path, kind, scope, form)

    def index_where(rule_id: str, raw_where: Any, kind: str = "rule", form: str | None = None) -> None:
        if isinstance(raw_where, list):
            for where_no in range(len(raw_where)):
                ref = _ref(
                    path, raw_where, kind=f"{kind}-where",
                    label=f"{rule_id} where {where_no + 1}", item=where_no,
                )
                if form is None:
                    index.rule_where[(rule_id, where_no)] = ref
                else:
                    index.ask_form_where[(rule_id, form, where_no)] = ref

    raw_rules = raw.get("rules", [])
    for rule_no, rule in enumerate(doc.rules):
        if rule_no >= len(raw_rules):
            continue
        raw_rule = raw_rules[rule_no]
        index.rules[rule.id] = _ref(
            path, raw_rules, kind="rule", label=rule.id, item=rule_no
        )
        for scope, raw_sequence in raw_rule.get("match", {}).items():
            if scope != "sentences":
                index_tokens(rule.id, raw_sequence, scope=scope)
        index_where(rule.id, raw_rule.get("where", []))

    raw_asks = raw.get("asks", [])
    for ask_no, ask in enumerate(doc.asks):
        if ask_no >= len(raw_asks):
            continue
        index.asks[ask.id] = _ref(
            path, raw_asks, kind="ask", label=ask.id, item=ask_no
        )
        raw_ask = raw_asks[ask_no]
        index_tokens(ask.id, raw_ask.get("match", {}).get("question"), kind="ask", scope="question")
        index_where(ask.id, raw_ask.get("where", []), kind="ask")
        for name, form in raw_ask.get("alternate_forms", {}).items():
            index.ask_forms[(ask.id, name)] = _ref(path, form, kind="ask", label=f"{ask.id} · {name}")
            index_tokens(ask.id, form.get("question"), kind="ask", scope="question", form=name)
            index_where(ask.id, form.get("where", []), kind="ask", form=name)

    # Expanded rules keep their variant's public identity, while token and
    # predicate links open the actual shared template or argument declaration.
    from .rule_templates import expand_rule_template_with_owners
    from .schemas import RuleTemplate, RuleVariant, AskVariant

    resolved_imports = imported_template_sources or {}

    def index_variant(raw_variant, *, kind, variant_model, sequence):
        variant = variant_model.model_validate(raw_variant)
        if "/" in variant.template and variant.template in resolved_imports:
            tmpl_path, tmpl_model, raw_templates_map, tmpl_name = resolved_imports[variant.template]
            raw_templates = raw_templates_map or {}
            template = (
                RuleTemplate.model_validate(raw_templates[tmpl_name])
                if tmpl_name in raw_templates
                else tmpl_model
            )
        else:
            tmpl_path = path
            tmpl_name = variant.template
            raw_templates = raw.get("templates", {})
            template = RuleTemplate.model_validate(raw_templates[variant.template])

        expanded, origins, owners = expand_rule_template_with_owners(template, variant)
        rule_id = variant.id
        declarations = index.asks if kind == "ask" else index.rules
        declarations[rule_id] = _ref(path, raw_variant, kind=kind, label=rule_id)
        index.rule_templates[rule_id] = _ref(
            tmpl_path,
            raw_templates if tmpl_name in raw_templates else raw_variant,
            kind="template",
            label=tmpl_name,
            key=tmpl_name if tmpl_name in raw_templates else None,
        )

        def node_path(origin_path):
            return tmpl_path if owners.get(origin_path) == "template" else path

        def expanded_tokens(tokens, token_path=(), raw_path=None, form=None):
            if raw_path is None:
                raw_path = ("match", sequence)
            for number, token in enumerate(tokens):
                current = (*token_path, number)
                origin_path = (*raw_path, number)
                ref = _ref(node_path(origin_path), origins[origin_path], kind=f"{kind}-token",
                           label=f"{rule_id} token " + ".".join(str(i + 1) for i in current))
                if form is not None:
                    index.ask_form_tokens[(rule_id, form, current)] = ref
                else:
                    index.rule_token_paths[(rule_id, current)] = ref
                    if len(current) == 1:
                        index.rule_tokens[(rule_id, number)] = ref
                if isinstance(token, dict) and "opt" in token:
                    expanded_tokens(token["opt"], current, (*origin_path, "opt"), form)

        expanded_tokens(expanded.get("match", {}).get(sequence, []))
        for number, _ in enumerate(expanded.get("where", [])):
            wp = ("where", number)
            index.rule_where[(rule_id, number)] = _ref(
                node_path(wp), origins[wp], kind=f"{kind}-where",
                label=f"{rule_id} where {number + 1}",
            )
        for name, form in expanded.get("alternate_forms", {}).items():
            origin = ("alternate_forms", name)
            index.ask_forms[(rule_id, name)] = _ref(
                node_path(origin), origins[origin], kind="ask", label=f"{rule_id} · {name}",
            )
            expanded_tokens(form["question"], raw_path=(*origin, "question"), form=name)
            for number, _ in enumerate(form.get("where", [])):
                awp = (*origin, "where", number)
                index.ask_form_where[(rule_id, name, number)] = _ref(
                    node_path(awp), origins[awp], kind="ask-where",
                    label=f"{rule_id} · {name} where {number + 1}",
                )

    for raw_variant in raw.get("variants", []):
        index_variant(raw_variant, kind="rule", variant_model=RuleVariant, sequence="sentence")
    for raw_variant in raw.get("ask_variants", []):
        index_variant(raw_variant, kind="ask", variant_model=AskVariant, sequence="question")


def _index_lexicon(
    index: SourceIndex, path: Path, raw: Any, doc: LexiconDoc
) -> None:
    raw_entries = raw.get("entries", {})
    for surface in doc.entries:
        if surface not in raw_entries:
            continue
        index.lexicon[surface] = _ref(
            path,
            raw_entries,
            kind="lexicon",
            label=surface,
            key=surface,
        )
        raw_entry = raw_entries[surface]
        for field_name in ("plural", "number", "verb"):
            if field_name in raw_entry:
                index.morphology[(surface, field_name)] = _ref(
                    path,
                    raw_entry,
                    kind="morphology",
                    label=f"{surface}.{field_name}",
                    key=field_name,
                )
        raw_verb = raw_entry.get("verb")
        if isinstance(raw_verb, dict) and "lemma" in raw_verb:
            index.morphology[(surface, "verb.lemma")] = _ref(
                path,
                raw_verb,
                kind="morphology",
                label=f"{surface}.verb.lemma",
                key="lemma",
            )
        raw_subs = raw_entry.get("sub_senses")
        if isinstance(raw_subs, dict):
            for sub_name in raw_subs:
                index.morphology[(surface, f"sub_senses.{sub_name}")] = _ref(
                    path,
                    raw_subs,
                    kind="morphology",
                    label=f"{surface}#{sub_name}",
                    key=sub_name,
                )


def _index_categories(
    index: SourceIndex, path: Path, raw: Any, doc: CategoriesDoc
) -> None:
    raw_categories = raw.get("categories", {})
    for category in doc.categories:
        if category in raw_categories:
            index.categories[category] = _ref(
                path,
                raw_categories,
                kind="category",
                label=category,
                key=category,
            )
            for family in ("attrs", "formulas", "parameter_bindings"):
                values = raw_categories[category].get(family, {})
                for key in values:
                    property_key = "binding:" + key if family == "parameter_bindings" else key
                    index.properties[("category", category, property_key)] = _ref(
                        path, values, kind="category-property", label=f"{category}.{property_key}", key=key)

    for family in ("attrs", "formulas", "parameter_bindings"):
        for word, values in raw.get(family, {}).items():
            for key in values:
                property_key = "binding:" + key if family == "parameter_bindings" else key
                index.properties[("word", word, property_key)] = _ref(
                    path, values, kind="word-property", label=f"{word}.{property_key}", key=key)
    for key in raw.get("formula_constants", {}):
        index.numeric[("formula_constants", key)] = _ref(
            path, raw["formula_constants"], kind="formula-constant", label=key, key=key)

    raw_members = raw.get("members", {})
    for category, members in doc.members.items():
        raw_values = raw_members.get(category, [])
        for member_no, member in enumerate(members):
            if member_no >= len(raw_values):
                continue
            ref = _ref(
                path,
                raw_values,
                kind="category-member",
                label=f"{member} ∈ {category}",
                item=member_no,
            )
            base_word, sep, sub_sense = member.partition("#")
            index.category_members.setdefault((category, base_word), ref)
            if sep and sub_sense:
                index.qualified_category_members[(category, base_word, sub_sense)] = ref

    raw_compatibility = raw.get("attribute_compatibility", {})
    for attribute, nouns in doc.attribute_compatibility.items():
        raw_values = raw_compatibility.get(attribute, [])
        for noun_no, noun in enumerate(nouns):
            if noun_no >= len(raw_values):
                continue
            index.attribute_compatibility[(attribute, noun)] = _ref(
                path,
                raw_values,
                kind="attribute-compatibility",
                label=f"{attribute} → {noun}",
                item=noun_no,
            )

    raw_measure_holders = raw.get("measure_holder_compatibility", {})
    raw_partitive_measures = raw.get("partitive_measure_compatibility", {})

    raw_adverb_verbs = raw.get("adverb_verb_compatibility", {})
    for adverb, verbs in doc.adverb_verb_compatibility.items():
        raw_values = raw_adverb_verbs.get(adverb, [])
        for verb_no, verb in enumerate(verbs):
            if verb_no >= len(raw_values):
                continue
            index.adverb_verb_compatibility[(adverb, verb)] = _ref(
                path,
                raw_values,
                kind="adverb-verb-compatibility",
                label=f"{adverb} → {verb}",
                item=verb_no,
            )

    for measure, holders in doc.measure_holder_compatibility.items():
        raw_values = raw_measure_holders.get(measure, [])
        for holder_no, holder in enumerate(holders):
            if holder_no >= len(raw_values):
                continue
            index.measure_holder_compatibility[(measure, holder)] = _ref(
                path,
                raw_values,
                kind="measure-holder-compatibility",
                label=f"{measure} → {holder}",
                item=holder_no,
            )

    for measure, substances in doc.partitive_measure_compatibility.items():
        raw_values = raw_partitive_measures.get(measure, [])
        for substance_no, substance in enumerate(substances):
            if substance_no >= len(raw_values):
                continue
            index.partitive_measure_compatibility[(measure, substance)] = _ref(
                path,
                raw_values,
                kind="partitive-measure-compatibility",
                label=f"{measure} → {substance}",
                item=substance_no,
            )

    raw_role_derivations = raw.get("subject_role_derivations", {})
    for verb, derivation in doc.subject_role_derivations.items():
        raw_derivation = raw_role_derivations.get(verb, {})
        raw_prepositions = raw_derivation.get("preserve_prepositions", [])
        for prep_no, prep in enumerate(derivation.preserve_prepositions):
            if prep_no >= len(raw_prepositions):
                continue
            index.subject_role_derivations[(verb, prep)] = _ref(
                path,
                raw_prepositions,
                kind="subject-role-derivation",
                label=f"{verb} + {prep} → {derivation.role}",
                item=prep_no,
            )

    declarations = raw.get("expenditure_classes", [])
    for i, frame in enumerate(doc.expenditure_classes):
        index.expenditure_classes[frame] = _ref(
            path, declarations, kind="expenditure-class", label=frame.purpose, item=i,
        )

    raw_adposition_roles = raw.get("adposition_roles", {})
    for role in doc.adposition_roles:
        if role not in raw_adposition_roles:
            continue
        index.adposition_roles[role] = _ref(
            path,
            raw_adposition_roles,
            kind="adposition-role",
            label=role,
            key=role,
        )

    raw_temporal_offsets = raw.get("temporal_offsets", {})
    for marker in doc.temporal_offsets:
        if marker not in raw_temporal_offsets:
            continue
        index.temporal_offsets[marker] = _ref(
            path,
            raw_temporal_offsets,
            kind="temporal-offset",
            label=f"{marker} @ {doc.temporal_offsets[marker]:+g}",
            key=marker,
        )


def _index_numbers(
    index: SourceIndex, path: Path, raw: Any, doc: NumbersDoc
) -> None:
    for family in (
        "numbers",
        "scales",
        "multipliers",
        "fractions",
        "fraction_plurals",
        "operators",
        "currencies",
        "percents",
    ):
        raw_values = raw.get(family, {})
        values = getattr(doc, family)
        for surface in values:
            if surface in raw_values:
                index.numeric[(family, surface)] = _ref(
                    path,
                    raw_values,
                    kind=f"number-{family}",
                    label=surface,
                    key=surface,
                )


def _index_contractions(
    index: SourceIndex, path: Path, raw: Any, doc: ContractionsDoc
) -> None:
    raw_expansions = raw.get("expansions", {})
    for clitic in doc.expansions:
        if clitic in raw_expansions:
            index.contractions[clitic] = _ref(
                path,
                raw_expansions,
                kind="contraction",
                label=clitic,
                key=clitic,
            )


def _index_templates(
    index: SourceIndex, path: Path, raw: Any, doc: TemplatesDoc
) -> None:
    resolved = str(path.resolve())
    raw_templates = raw.get("templates", {})
    for name in doc.templates:
        if name in raw_templates:
            index.template_defs[(resolved, name)] = _ref(
                path,
                raw_templates,
                kind="template",
                label=name,
                key=name,
            )


def index_document(
    path: Path,
    raw: Any,
    doc: Any,
    *,
    imported_template_sources: dict[str, tuple[Path, Any, Any, str]] | None = None,
) -> SourceIndex:
    """Build source metadata for the document families G2 links into."""

    index = SourceIndex()
    if isinstance(doc, RulesDoc):
        _index_rules(index, path, raw, doc, imported_template_sources=imported_template_sources)
    elif isinstance(doc, TemplatesDoc):
        _index_templates(index, path, raw, doc)
    elif isinstance(doc, LexiconDoc):
        _index_lexicon(index, path, raw, doc)
    elif isinstance(doc, CategoriesDoc):
        _index_categories(index, path, raw, doc)
    elif isinstance(doc, NumbersDoc):
        _index_numbers(index, path, raw, doc)
    elif isinstance(doc, ContractionsDoc):
        _index_contractions(index, path, raw, doc)
    return index


def merge_pack_sources(packs: list[Any]) -> SourceIndex:
    """Build one project index in declared pack order."""

    merged = SourceIndex()
    for pack in packs:
        merged.merge(pack.source_index)
    return merged
