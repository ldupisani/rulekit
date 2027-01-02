"""Read-only authoring help; never a general filesystem document endpoint."""

from __future__ import annotations

import dataclasses
import functools
import html
import inspect
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse
from markdown_it import MarkdownIt

from rulekit.data.schemas import KIND_MODELS, SLOT_TYPES


DOCUMENTS = {
    "getting-started": ("getting-started.md", "Getting started"),
    "glossary": ("glossary.md", "Glossary"),
    "selectional-frames": ("selectional-frames.md", "Selectional frames"),
    "yaml-reference": ("yaml-reference.md", "YAML reference"),
    "calculations": ("calculations.md", "Scoped calculations"),
    "calculation-migration": ("calculation-migration.md", "Calculation migration audit"),
    "architecture": ("architecture.md", "Architecture"),
}


def document_path(name: str) -> Path:
    """Resolve only bundled, explicitly named help documents."""
    if name not in DOCUMENTS:
        raise HTTPException(404, "Unknown help document")
    filename = DOCUMENTS[name][0]
    packaged = Path(__file__).parent / "docs" / filename
    if packaged.is_file():
        return packaged
    # Editable/source checkout: the Markdown under docs/ is the authored copy.
    root = Path(__file__).resolve().parents[3]
    if (root / "src/rulekit/server/help.py").resolve() == Path(__file__).resolve():
        source = root / "docs" / filename
        if source.is_file():
            return source
    raise HTTPException(503, "Help document is missing from this installation")


def _page(title: str, body: str, navigation: str = "") -> str:
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)} · RuleKit</title>
<link rel="stylesheet" href="/static/help.css"></head>
<body><header><strong>RuleKit authoring help</strong><nav aria-label="Help">
<a href="/help/getting-started">Getting started</a>
<a href="/help/glossary">Glossary</a>
<a href="/help/selectional-frames">Selectional frames</a>
<a href="/help/yaml-reference">YAML reference</a>
<a href="/help/schemas">Live schemas</a>
<a href="/help/architecture">Architecture</a>
</nav></header><div class="help-layout">
<aside aria-label="On this page">{navigation}</aside>
<main id="content">{body}</main></div></body></html>"""


def render_document(name: str, source: str) -> str:
    """Render trusted local prose with raw HTML and unsafe URLs disabled."""
    md = MarkdownIt("commonmark", {"html": False}).enable("table")
    tokens = md.parse(source)
    toc = []
    used: dict[str, int] = {}
    for index, token in enumerate(tokens):
        if token.type == "heading_open":
            label = tokens[index + 1].content
            base = re.sub(r"[^\w\- ]", "", label.lower()).replace(" ", "-")
            number = used.get(base, 0)
            used[base] = number + 1
            anchor = f"{base}-{number}" if number else base
            token.attrSet("id", anchor)
            if token.tag in {"h2", "h3"}:
                toc.append(
                    f'<a class="{token.tag}" href="#{anchor}">'
                    f"{html.escape(label)}</a>"
                )
        # Repo-relative links must not turn into a filesystem-serving route.
        for child in token.children or []:
            if child.type != "link_open":
                continue
            href = child.attrGet("href") or ""
            parsed = urlsplit(href)
            if parsed.scheme or parsed.netloc or not parsed.path:
                continue
            target = next(
                (key for key, (file, _) in DOCUMENTS.items() if parsed.path == file),
                None,
            )
            if target:
                child.attrSet("href", f"/help/{target}" + (
                    f"#{parsed.fragment}" if parsed.fragment else ""
                ))
            else:
                # Keep checkout-only references legible, without dead links.
                child.attrs.pop("href", None)
                child.attrSet("title", f"Repository reference: {href}")
                child.attrSet("class", "checkout-reference")
    return _page(
        DOCUMENTS[name][1], md.renderer.render(tokens, md.options, {}),
        '<p class="hint">Find text with Ctrl/Cmd + F.</p>' + "".join(toc),
    )


def schema_catalog() -> dict:
    return {
        "slot_types": list(SLOT_TYPES),
        "documents": {
            kind: model.model_json_schema(by_alias=True)
            for kind, model in sorted(KIND_MODELS.items())
        },
    }


def render_schemas() -> str:
    catalog = schema_catalog()
    models = {}
    for schema in catalog["documents"].values():
        models[schema["title"]] = {k: v for k, v in schema.items() if k != "$defs"}
        models.update(schema.get("$defs", {}))
    navigation = []
    sections = []
    for name, schema in sorted(models.items()):
        escaped = html.escape(name)
        navigation.append(f'<a href="#{escaped}">{escaped}</a>')
        required = set(schema.get("required", []))
        rows = []
        for field, contract in schema.get("properties", {}).items():
            rows.append(
                f"<tr><th scope=row><code>{html.escape(field)}</code>"
                f'<br><small>{"required" if field in required else "optional"}</small></th>'
                f"<td><pre>{html.escape(json.dumps(contract, indent=2))}</pre></td></tr>"
            )
        extra = schema.get("additionalProperties", True)
        sections.append(
            f'<section id="{escaped}"><h2>{escaped}</h2>'
            f'<p>{html.escape(schema.get("description", ""))}</p>'
            f'<p>Additional properties: <code>{html.escape(str(extra))}</code></p>'
            '<table><thead><tr><th>YAML field</th><th>JSON Schema contract</th></tr>'
            f'</thead><tbody>{"".join(rows)}</tbody></table></section>'
        )
    body = (
        "<h1>Live YAML schemas</h1>"
        "<p>Generated from the running Pydantic models, not a copied field list. "
        "References such as <code>#/$defs/MatchToken</code> name the corresponding "
        "model section below. Python validators, registry checks and runtime "
        "restrictions still apply; schema acceptance alone is not execution support.</p>"
        '<p><a href="/help/schemas.json">Download JSON schemas</a></p>'
        '<h2 id="slot-types">Built-in slot types</h2><p><code>'
        + html.escape(", ".join(catalog["slot_types"])) + "</code></p>"
        + "".join(sections)
    )
    return _page("Live YAML schemas", body, "".join(navigation))


_MODEL_DOC_ANCHORS: dict[str, str] = {
    "LexiconDoc": "lexicon",
    "LexiconEntry": "lexicon",
    "SubSenseDef": "lexicon",
    "VerbInfo": "lexicon",
    "AnaphoricForm": "lexicon",
    "CategoriesDoc": "taxonomy-and-members",
    "CategoryDef": "taxonomy-and-members",
    "DerivedAttributeDef": "scalar-and-derived-category-properties",
    "ContextSynonym": "taxonomy-and-members",
    "SubjectRoleDerivation": "compatibility-tables",
    "AdpositionRoleDef": "compatibility-tables",
    "FormulaUnitDef": "scalar-and-derived-category-properties",
    "ElapsedTimeGrammar": "compatibility-tables",
    "NumbersDoc": "numbers-and-grammatical-obligations",
    "ObligationsDoc": "numbers-and-grammatical-obligations",
    "RoleObligation": "numbers-and-grammatical-obligations",
    "RulesDoc": "premise-rules",
    "PatternRule": "premise-rules",
    "MatchToken": "match-tokens",
    "WherePredicate": "cross-slot-predicates",
    "AttributeCompatibilityPredicate": "cross-slot-predicates",
    "ModifierHostCompatibilityPredicate": "cross-slot-predicates",
    "AdverbVerbCompatibilityPredicate": "cross-slot-predicates",
    "BoundRequiresTypePredicate": "cross-slot-predicates",
    "BoundRequiresCategoryPredicate": "cross-slot-predicates",
    "BoundRejectsCategoryPredicate": "cross-slot-predicates",
    "CategoryRequiresBoundPredicate": "cross-slot-predicates",
    "BoundRequiresFormPredicate": "cross-slot-predicates",
    "OwnerMatchesPredicate": "cross-slot-predicates",
    "QualifierMatchesPredicate": "cross-slot-predicates",
    "PolarityCompatibilityPredicate": "cross-slot-predicates",
    "ProportionalDeltaCompatibilityPredicate": "cross-slot-predicates",
    "VerbRoleCompatibilityPredicate": "cross-slot-predicates",
    "VerbRolesCompatibilityPredicate": "cross-slot-predicates",
    "MeasureHolderCompatibilityPredicate": "cross-slot-predicates",
    "PartitiveCompatibilityPredicate": "cross-slot-predicates",
    "DistinctFromOwnerPredicate": "cross-slot-predicates",
    "SameCategoryMembershipPredicate": "cross-slot-predicates",
    "DistinctAttributePredicate": "cross-slot-predicates",
    "UnboundRequiresCategoryPredicate": "cross-slot-predicates",
    "CategoryContainsPredicate": "cross-slot-predicates",
    "TextPrefixSplitPredicate": "cross-slot-predicates",
    "FactEmit": "facts-and-rendering",
    "AttributionSlots": "facts-and-rendering",
    "GenerationContextDef": "premises",
    "GenerationContextSentence": "premises",
    "TargetCategoryMembershipLink": "premises",
    "RateObject": "premise-rules",
    "AskRule": "ask-rules",
    "AskForm": "ask-rules",
    "AskInterpretation": "ask-rules",
    "AskGenerationDef": "asks-and-evidence",
    "AskEvidenceRule": "asks-and-evidence",
    "AskValidatedSlotBinding": "asks-and-evidence",
    "PropertyGenerationDef": "asks-and-evidence",
    "PropertyParameterSlot": "asks-and-evidence",
    "RuleTemplate": "templates-and-variants",
    "TemplateVariant": "templates-and-variants",
    "RuleVariant": "templates-and-variants",
    "SynthDoc": "synthesis",
    "SynthRule": "synthesis",
    "FactShape": "synthesis",
    "ConversionsDoc": "units-and-domain-data",
    "ConversionDef": "units-and-domain-data",
    "AffineConversionsDoc": "units-and-domain-data",
    "AffineScaleDef": "units-and-domain-data",
    "GeometryDoc": "units-and-domain-data",
    "FormulaDef": "units-and-domain-data",
    "FormulasDoc": "units-and-domain-data",
    "QuantityFormulaDef": "units-and-domain-data",
    "CalendarDoc": "units-and-domain-data",
    "ElementsDoc": "units-and-domain-data",
    "ContractionsDoc": "units-and-domain-data",
    "QuarantineDoc": "units-and-domain-data",
    "QuarantineEntry": "units-and-domain-data",
    "ReferenceDoc": "units-and-domain-data",
    "ReferenceTableDef": "units-and-domain-data",
    "ReferenceAttrDef": "units-and-domain-data",
    "RequirementsDoc": "guard-settings-and-reserved-seams",
    "RequirementShape": "guard-settings-and-reserved-seams",
    "GuardsDoc": "guard-settings-and-reserved-seams",
    "GuardSetting": "guard-settings-and-reserved-seams",
    "PackDoc": "projects-and-packs",
    "ProjectDoc": "projects-and-packs",
}

_FIELD_DOC_ANCHORS: dict[tuple[str, str], str] = {
    ("CategoryDef", "includes"): "nominal-family-composition",
    ("CategoryDef", "disjoint_with"): "nominal-family-composition",
    ("CategoryDef", "selectional_roles"): "category-owned-verb-frames",
    ("CategoryDef", "explicit_frame_only"): "category-owned-verb-frames",
    ("CategoryDef", "selectional_role_numbers"): "category-owned-verb-frames",
    ("CategoryDef", "interchangeable"): "behavioral-flags",
    ("CategoryDef", "superordinate"): "behavioral-flags",
    ("CategoryDef", "coordinated_superordinate"): "behavioral-flags",
    ("CategoryDef", "dimension"): "behavioral-flags",
    ("CategoryDef", "surface_only"): "behavioral-flags",
    ("CategoryDef", "attrs"): "scalar-and-derived-category-properties",
    ("CategoryDef", "formulas"): "scalar-and-derived-category-properties",
    ("CategoryDef", "parameter_bindings"): "scalar-and-derived-category-properties",
    ("CategoriesDoc", "attribute_compatibility"): "compatibility-tables",
    ("CategoriesDoc", "adverb_verb_compatibility"): "compatibility-tables",
    ("CategoriesDoc", "measure_holder_compatibility"): "compatibility-tables",
    ("CategoriesDoc", "partitive_measure_compatibility"): "compatibility-tables",
    ("CategoriesDoc", "adposition_roles"): "compatibility-tables",
    ("CategoriesDoc", "subject_role_derivations"): "compatibility-tables",
    ("RulesDoc", "asks"): "ask-rules",
    ("RulesDoc", "templates"): "templates-and-variants",
    ("RulesDoc", "variants"): "templates-and-variants",
    ("RulesDoc", "ask_variants"): "templates-and-variants",
    ("PatternRule", "generation"): "premises",
    ("PatternRule", "generation_context"): "premises",
    ("PatternRule", "generation_where"): "premises",
    ("PatternRule", "generation_quantities"): "premises",
    ("PatternRule", "generation_profiles"): "premises",
    ("PatternRule", "generation_where_examples"): "premises",
    ("PatternRule", "emits"): "facts-and-rendering",
    ("PatternRule", "where"): "cross-slot-predicates",
    ("PatternRule", "match"): "match-tokens",
    ("AskRule", "match"): "match-tokens",
    ("AskRule", "where"): "cross-slot-predicates",
    ("AskRule", "generation"): "asks-and-evidence",
}

# Semantic value hints so the editor knows which live registry namespace to inspect
# when the caret sits on a field's scalar or list value.
_FIELD_VALUE_HINTS: dict[tuple[str, str], str] = {
    # MatchToken
    ("MatchToken", "type"): "slot_type",
    ("MatchToken", "lit"): "word",
    ("MatchToken", "cat"): "category",
    ("MatchToken", "common_noun_cat"): "category",
    ("MatchToken", "qualifier_cat"): "category",
    ("MatchToken", "multiplier_cat"): "category",
    ("MatchToken", "generation_qualifier_cat"): "category",
    ("MatchToken", "bare_reference_category"): "category",
    ("MatchToken", "determinerless_category"): "category",
    ("MatchToken", "enumeration_cat"): "category",
    ("MatchToken", "span_blocks"): "category",
    ("MatchToken", "blocks_skipped"): "category",
    # CategoryDef & CategoriesDoc
    ("CategoryDef", "parent"): "category",
    ("CategoryDef", "includes"): "category",
    ("CategoryDef", "disjoint_with"): "category",
    ("CategoryDef", "antonym"): "category",
    ("CategoryDef", "selectional_roles"): "category",
    ("AdpositionRoleDef", "preposition_category"): "category",
    ("AdpositionRoleDef", "object_category"): "category",
    ("AdpositionRoleDef", "verb_category"): "category",
    ("AdpositionRoleDef", "host_category"): "category",
    ("CategoriesDoc", "members"): "word",
    ("CategoriesDoc", "attribute_compatibility"): "category",
    ("CategoriesDoc", "adverb_verb_compatibility"): "category",
    ("CategoriesDoc", "measure_holder_compatibility"): "category",
    ("CategoriesDoc", "partitive_measure_compatibility"): "category",
    ("CategoriesDoc", "temporal_offsets"): "word",
    ("CategoriesDoc", "attrs"): "word",
    ("CategoriesDoc", "formulas"): "word",
    ("CategoriesDoc", "part_counts"): "word",
    ("ContextSynonym", "gate"): "category",
    ("ContextSynonym", "forms"): "word",
    ("FormulaUnitDef", "unit"): "word",
    ("FormulaUnitDef", "category"): "category",
    # Lexicon
    ("LexiconEntry", "plural"): "word",
    ("VerbInfo", "lemma"): "word",
    # Rules & predicates
    ("PatternRule", "id"): "rule",
    ("AskRule", "id"): "rule",
    ("RuleVariant", "id"): "rule",
    ("TemplateVariant", "id"): "rule",
    ("RuleVariant", "template"): "template",
    ("TemplateVariant", "template"): "template",
    ("AskEvidenceRule", "rule"): "rule",
    ("AskGenerationDef", "slot_categories"): "category",
    ("FactEmit", "fact"): "fact_kind",
    ("FactShape", "fact"): "fact_kind",
    ("BoundRequiresTypePredicate", "type"): "slot_type",
    ("BoundRequiresCategoryPredicate", "cat"): "category",
    ("BoundRequiresCategoryPredicate", "bound_cat"): "category",
    ("BoundRejectsCategoryPredicate", "cat"): "category",
    ("CategoryRequiresBoundPredicate", "cat"): "category",
    ("UnboundRequiresCategoryPredicate", "cat"): "category",
    ("SameCategoryMembershipPredicate", "cat"): "category",
    ("VerbRoleCompatibilityPredicate", "verb_cat"): "category",
    ("VerbRoleCompatibilityPredicate", "role_cat"): "category",
    ("VerbRoleCompatibilityPredicate", "excluded_role_cat"): "category",
    ("VerbRolesCompatibilityPredicate", "frame_categories"): "category",
    ("MeasureHolderCompatibilityPredicate", "proper_name_measure_categories"): "category",
    ("PolarityCompatibilityPredicate", "categories"): "category",
    ("ProportionalDeltaCompatibilityPredicate", "direction_cat"): "category",
    ("AttributeCompatibilityPredicate", "routes"): "category",
    ("TargetCategoryMembershipLink", "cat"): "category",
}

_SLOT_TYPE_DESCRIPTIONS: dict[str, str] = {
    "adjective": "Adjective-sensed lexical unit.",
    "auxiliary": "Auxiliary verb (e.g., do/does/did, be, have, modal).",
    "bare_plural": "Bare plural noun without determiner or count, naming an open class.",
    "common_noun": "Common noun (excludes proper names and resolved pronouns).",
    "counted": "Condensed counted noun phrase carrying a numeric value and unit/measure (e.g., '3 apples').",
    "date": "Structured calendar date unit.",
    "entity": "General participant or holder: proper name, resolved pronoun, or common noun (optionally gated by common_noun_cat).",
    "formula": "Parsed chemical or mathematical formula unit.",
    "fraction": "Fraction or percentage scalar unit.",
    "future_modal": "Future-tense modal auxiliary (e.g., will, would).",
    "generic_plural": "Generic plural class reference (not an arbitrary definite plural).",
    "modal": "Modal auxiliary verb (e.g., can, may, must, should, will).",
    "multiplier": "Lexical or counted multiplier (e.g., twice, thrice, 3 times).",
    "name": "Proper name or resolved personal pronoun referring to a named participant.",
    "nonstate_verb": "Verb outside the static possession/state category.",
    "nonunit_multiplier": "Multiplier strictly different from 1 (excludes 'once').",
    "noun": "Any noun-sensed unit.",
    "number": "Numeric scalar (or condensed counted unit unless standalone: true).",
    "ordinal": "Productive numeric ordinal (e.g., 1st, 2nd, 3rd), distinct from lexical ordinal modifiers.",
    "percent": "Percentage scalar unit (e.g., '25%').",
    "plural": "Plural-marked noun unit.",
    "point": "Structured coordinate point unit.",
    "possessed": "Condensed possessive noun phrase carrying an owner (e.g., 'Mary's books').",
    "preposition": "Preposition-sensed lexical unit.",
    "pronoun": "Pronoun-sensed lexical unit.",
    "proper_name": "Explicit proper name only (excludes resolved pronouns).",
    "qualified": "Condensed noun phrase carrying a retained adjective or compound noun modifier.",
    "ratio": "Complete fraction or multiplier scaling a referenced quantity.",
    "scale_label": "Uppercase label introduced by an ordered assessment and a preposition.",
    "verb": "Any verb-sensed unit.",
    "word": "Any single lexical word unit.",
}


def _first_sentence(text: str | None) -> str:
    if not text:
        return ""
    cleaned = " ".join(line.strip() for line in text.strip().splitlines() if line.strip())
    return cleaned


def _extract_ref(schema: dict[str, Any]) -> str | None:
    if "$ref" in schema:
        return str(schema["$ref"]).rsplit("/", 1)[-1]
    if schema.get("type") == "array" and isinstance(schema.get("items"), dict):
        return _extract_ref(schema["items"])
    if schema.get("type") == "object" and isinstance(schema.get("additionalProperties"), dict):
        return _extract_ref(schema["additionalProperties"])
    for key in ("anyOf", "oneOf"):
        for branch in schema.get(key, ()):
            if isinstance(branch, dict) and branch.get("type") != "null":
                ref = _extract_ref(branch)
                if ref:
                    return ref
    return None


def _extract_enum(schema: dict[str, Any]) -> list[Any] | None:
    if "enum" in schema:
        return list(schema["enum"])
    if "const" in schema:
        return [schema["const"]]
    for key in ("anyOf", "oneOf"):
        vals: list[Any] = []
        for branch in schema.get(key, ()):
            if not isinstance(branch, dict) or branch.get("type") == "null":
                continue
            sub = _extract_enum(branch)
            if sub:
                vals.extend(sub)
        if vals:
            return vals
    if schema.get("type") == "array" and isinstance(schema.get("items"), dict):
        return _extract_enum(schema["items"])
    return None


def _summarize_schema_type(schema: dict[str, Any]) -> str:
    if "$ref" in schema:
        return str(schema["$ref"]).rsplit("/", 1)[-1]
    if "const" in schema:
        return json.dumps(schema["const"])
    if "enum" in schema:
        vals = schema["enum"]
        if len(vals) <= 5:
            return " | ".join(json.dumps(v) for v in vals)
        return f"enum ({len(vals)} values)"
    if "anyOf" in schema:
        parts = [
            _summarize_schema_type(branch)
            for branch in schema["anyOf"]
            if isinstance(branch, dict)
        ]
        dedup = list(dict.fromkeys(parts))
        return " | ".join(dedup)
    t = schema.get("type")
    if t == "array":
        items = schema.get("items")
        if isinstance(items, dict):
            return f"list[{_summarize_schema_type(items)}]"
        if isinstance(schema.get("prefixItems"), list):
            inner = ", ".join(
                _summarize_schema_type(item)
                for item in schema["prefixItems"]
                if isinstance(item, dict)
            )
            return f"tuple[{inner}]"
        return "list"
    if t == "object":
        addl = schema.get("additionalProperties")
        if isinstance(addl, dict):
            return f"dict[str, {_summarize_schema_type(addl)}]"
        return "object"
    return str(t or "any")


@functools.lru_cache(maxsize=1)
def editor_catalog() -> dict[str, Any]:
    """Single-source authoring catalog derived from live Pydantic models, facts, and consumers."""
    from rulekit.kernel import answer as _answer_mod  # noqa: F401 - registers consumers
    from rulekit.kernel.consumers import CONSUMER_CONTRACTS, CONSUMERS
    from rulekit.kernel.patterns import _FACT_CLASSES

    raw_catalog = schema_catalog()
    raw_models: dict[str, dict[str, Any]] = {}
    formats: dict[str, str] = {}
    for fmt, doc_schema in raw_catalog["documents"].items():
        title = doc_schema["title"]
        formats[fmt] = title
        raw_models[title] = {k: v for k, v in doc_schema.items() if k != "$defs"}
        raw_models.update(doc_schema.get("$defs", {}))

    models: dict[str, dict[str, Any]] = {}
    for name, schema in sorted(raw_models.items()):
        required = set(schema.get("required", ()))
        model_anchor = _MODEL_DOC_ANCHORS.get(name, "files-and-validation")
        fields_out: dict[str, dict[str, Any]] = {}
        for field_name, prop in schema.get("properties", {}).items():
            field_anchor = _FIELD_DOC_ANCHORS.get((name, field_name), model_anchor)
            entry: dict[str, Any] = {
                "type": _summarize_schema_type(prop),
                "required": field_name in required,
                "description": _first_sentence(prop.get("description")),
                "doc_anchor": field_anchor,
            }
            if "default" in prop:
                entry["default"] = prop["default"]
            enum_vals = _extract_enum(prop)
            if enum_vals is not None and len(enum_vals) <= 12:
                entry["enum"] = enum_vals
            ref_model = _extract_ref(prop)
            if ref_model and ref_model in raw_models:
                entry["ref_model"] = ref_model
            value_hint = _FIELD_VALUE_HINTS.get((name, field_name))
            if value_hint:
                entry["value_hint"] = value_hint
            fields_out[field_name] = entry
        models[name] = {
            "description": _first_sentence(schema.get("description")),
            "doc_anchor": model_anchor,
            "schema_href": f"/help/schemas#{name}",
            "fields": fields_out,
        }

    slot_types = {
        slot_type: {
            "description": _SLOT_TYPE_DESCRIPTIONS.get(
                slot_type, f"Built-in MatchToken slot type '{slot_type}'."
            ),
            "doc_anchor": "match-tokens",
        }
        for slot_type in raw_catalog["slot_types"]
    }

    _internal_fact_fields = {"provenance", "sentence", "source", "occurrence", "segment"}
    fact_kinds: dict[str, dict[str, Any]] = {}
    for kind, cls in sorted(_FACT_CLASSES.items()):
        doc = _first_sentence(inspect.getdoc(cls))
        if len(doc) > 220:
            doc = doc[:217].rstrip() + "..."
        field_names = [
            f.name
            for f in dataclasses.fields(cls)
            if f.name not in _internal_fact_fields and not f.name.endswith("_ref")
        ]
        fact_kinds[kind] = {
            "class": cls.__name__,
            "description": doc or f"Fact payload {cls.__name__}.",
            "fields": field_names,
            "doc_anchor": "facts-and-rendering",
        }

    consumers: dict[str, dict[str, Any]] = {}
    for cname, fn in sorted(CONSUMERS.items()):
        doc = _first_sentence(inspect.getdoc(fn))
        if len(doc) > 220:
            doc = doc[:217].rstrip() + "..."
        contract = CONSUMER_CONTRACTS.get(cname)
        consumers[cname] = {
            "description": doc or f"Answer consumer '{cname}'.",
            "time_scoped": bool(contract.time_scoped) if contract else False,
            "batch_kinds": list(contract.batch_kinds) if contract else [],
            "fact_kinds": sorted({kind for path in (contract, *contract.projections)
                                  for kind in path.evidence.fact_names()}) if contract else [],
            "doc_anchor": "ask-rules",
        }

    return {
        "formats": formats,
        "models": models,
        "slot_types": slot_types,
        "fact_kinds": fact_kinds,
        "consumers": consumers,
    }


def build_help_router() -> APIRouter:
    router = APIRouter()

    @router.get("/help/schemas", response_class=HTMLResponse)
    def schemas():
        return render_schemas()

    @router.get("/help/schemas.json")
    def schemas_json():
        return schema_catalog()

    @router.get("/help/editor-catalog.json")
    def editor_catalog_json():
        return editor_catalog()

    @router.get("/help/{name}", response_class=HTMLResponse)
    def document(name: str):
        return render_document(name, document_path(name).read_text(encoding="utf-8"))

    return router
