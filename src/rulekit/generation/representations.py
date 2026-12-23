"""Read-only static visual representations for Rulekit Designer & MCP.

Provides:
  - View 1+2: Fused Rule Blueprint (Formal Type Signature + Construction
    Railroad + Toggleable Slot-Mapped Specimens, supporting both saved
    review specimens and live analyzed sentences).
  - View 4: Selectional-Role & Compatibility Matrices (Phase 4).
  - View 5: Lexical Sense Prism (Phase 4).

Strictly read-only over the compiled frozen Registry and SourceIndex.
Never alters runtime solving or hardcodes English word lists.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from ..data.project import Project
from ..data.registry import Registry
from ..data.schemas import AskRule, MatchToken, PatternRule
from ..kernel.engine import solve
from ..kernel.model import Unit
from ..kernel.patterns import match_ask, subsumes, trace_pattern_positions
from .fillers import _leaf_tokens
from .reviews import read_review_history
from .rule_explorer import (
    ExploreIndex,
    UnknownExplorationTarget,
    _PREDICATE_CATEGORIES,
    _lexical_senses,
    _source,
    fold_form,
)

MatrixTable = Literal[
    "selectional_roles",
    "measure_holder_compatibility",
    "partitive_measure_compatibility",
    "attribute_compatibility",
    "adverb_verb_compatibility",
]
MatrixScope = Literal["exact", "family", "subtree"]

_SLOT_REF_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)(\.[a-zA-Z0-9_]+)?\}")

_PREDICATE_KINDS: dict[str, str] = {
    "number_compatible": "agreement",
    "same_number": "agreement",
    "same_lemma": "agreement",
    "same_surface": "agreement",
    "same_phrase": "agreement",
    "bound_requires_form": "agreement",
    "verb_roles_compatible": "roles",
    "verb_role_compatible": "roles",
    "modifier_host_compatible": "roles",
    "adverb_verb_compatible": "compatibility",
    "attribute_compatible": "compatibility",
    "measure_holder_compatible": "compatibility",
    "partitive_compatible": "compatibility",
    "polarity_compatible": "compatibility",
    "proportional_delta_compatible": "compatibility",
    "same_category_membership": "compatibility",
    "category_contains": "compatibility",
    "bound_requires_type": "conditional",
    "bound_requires_category": "conditional",
    "bound_rejects_category": "conditional",
    "category_requires_bound": "conditional",
    "unbound_requires_category": "conditional",
    "same_presence": "conditional",
    "mutually_exclusive": "conditional",
    "unbound": "exclusion",
    "slot_not_category": "exclusion",
    "absent": "exclusion",
    "distinct": "distinct",
    "distinct_measure": "distinct",
    "distinct_owner": "distinct",
    "distinct_from_owner": "distinct",
    "distinct_attribute": "distinct",
    "category_nonoverlap": "distinct",
    "smaller_unit": "order",
    "fits_period": "order",
    "subset_counts": "order",
    "less_than": "order",
    "whole_product": "order",
    "whole_partition": "order",
    "owner_matches": "agreement",
    "qualifier_matches": "agreement",
    "text_prefix_split": "compatibility",
    "preceding_verb_category": "roles",
    "name_count": "distinct",
}


def _path_key(path: tuple[int, ...]) -> str:
    return ".".join(str(part) for part in path)


def _compact_type_label(token: MatchToken) -> tuple[str | None, str]:
    """Return (signature_type_or_None_for_literal, railroad_subtitle)."""
    if token.lit is not None and not token.slot:
        return None, "literal"
    if token.cat:
        return token.cat, token.cat
    if token.common_noun_cat:
        sub = f"{token.type or 'entity'} · {token.common_noun_cat}"
        return token.common_noun_cat, sub
    if token.qualifier_cat:
        sub = f"{token.type or 'noun'} · {token.qualifier_cat}"
        return token.qualifier_cat, sub
    if token.enumeration_cat:
        return token.enumeration_cat, f"enum · {token.enumeration_cat}"
    if token.type:
        parts = [token.type]
        if token.number:
            parts.append(token.number)
        if token.counted:
            parts.append("counted")
        if token.uncounted:
            parts.append("uncounted")
        return token.type, " · ".join(parts)
    if token.lit is not None:
        return "literal", "literal"
    return "unit", "unit"


def _schema_summary(token: MatchToken) -> str:
    data = token.model_dump(exclude_defaults=True, exclude={"opt"})
    pieces: list[str] = []
    for key, val in data.items():
        if key == "slot":
            continue
        if val is True:
            pieces.append(key)
        else:
            pieces.append(f"{key}: {val}")
    return ", ".join(pieces) if pieces else "any unit"


def _token_samples(
    token: MatchToken,
    explore_index: ExploreIndex,
    reg: Registry,
    limit: int = 6,
) -> list[str]:
    if token.lit_options:
        return list(token.lit_options[:limit])
    for cat_field in ("cat", "common_noun_cat", "qualifier_cat", "enumeration_cat"):
        cat = getattr(token, cat_field, None)
        if isinstance(cat, str):
            members = explore_index.category_members_all.get(cat) or reg.category_members.get(cat, ())
            if members:
                return list(members[:limit])
    if token.type in ("number", "counted"):
        return ["1", "4", "12", "29"][:limit]
    if token.type in ("plural", "noun"):
        members = explore_index.category_members_all.get("noun", ())
        return list(members[:limit])
    if token.type == "pronoun":
        members = explore_index.category_members_all.get("pronoun", ())
        return list(members[:limit])
    if token.type in ("name", "entity", "proper_name"):
        return ["<proper name>", *list(explore_index.category_members_all.get("living_agent", ())[: max(0, limit - 1)])]
    return []


def _extract_predicate_slots(name: str, body: Any, known_slots: set[str]) -> list[str]:
    found: list[str] = []

    def add(value: Any) -> None:
        if isinstance(value, str):
            if value in known_slots and value not in found:
                found.append(value)
        elif isinstance(value, (list, tuple)):
            for item in value:
                add(item)
        elif isinstance(value, dict):
            for k, v in value.items():
                if k in ("cat", "bound_cat", "verb_cat", "role_cat", "excluded_role_cat",
                         "frame_categories", "categories", "direction_cat",
                         "proper_name_measure_categories", "form", "attribute"):
                    continue
                add(v)

    add(body)
    return found


def _predicate_short_label(name: str, body: Any) -> str:
    if name == "verb_roles_compatible" and isinstance(body, dict):
        roles = list((body.get("roles") or {}).keys())
        return f"verb_roles: {', '.join(roles)}" if roles else "verb_roles"
    if name == "category_requires_bound" and isinstance(body, dict):
        return f"{body.get('cat', 'cat')} → {body.get('bound', 'opt')}"
    if name == "bound_requires_category" and isinstance(body, dict):
        return f"{body.get('bound', 'opt')} → {body.get('cat', 'cat')}"
    if name == "bound_rejects_category" and isinstance(body, dict):
        return f"{body.get('bound', 'opt')} ⊥ {body.get('cat', 'cat')}"
    if name == "unbound_requires_category" and isinstance(body, dict):
        return f"¬{body.get('unbound', 'opt')} → {body.get('cat', 'cat')}"
    if name == "slot_not_category" and isinstance(body, dict):
        return f"{body.get('slot', 'slot')} ∉ {body.get('cat', 'cat')}"
    if name == "absent" and isinstance(body, dict):
        return f"absent({body.get('cat', 'cat')})"
    return name


def _predicate_detail(name: str, body: Any) -> str:
    if isinstance(body, list):
        return f"{name}: [{', '.join(str(x) for x in body)}]"
    if isinstance(body, dict):
        inner = ", ".join(f"{k}={v}" for k, v in body.items())
        return f"{name}({inner})"
    return f"{name}: {body}"


def _tokenize_template(raw: str, known_slots: set[str]) -> list[dict[str, Any]]:
    parts: list[dict[str, Any]] = []
    pos = 0
    for m in _SLOT_REF_RE.finditer(raw):
        if m.start() > pos:
            parts.append({"text": raw[pos : m.start()]})
        slot_name = m.group(1)
        suffix = m.group(2) or ""
        if slot_name in known_slots:
            parts.append({"slot": slot_name, "suffix": suffix})
        else:
            parts.append({"text": m.group(0)})
        pos = m.end()
    if pos < len(raw):
        parts.append({"text": raw[pos:]})
    return parts


def _build_conclusions(rule: PatternRule | AskRule, known_slots: set[str]) -> list[dict[str, Any]]:
    conclusions: list[dict[str, Any]] = []
    if isinstance(rule, PatternRule):
        if not rule.emits:
            label = "SafetyIntercept()" if rule.generation == "safety" else "NoFact()"
            conclusions.append({
                "kind": "safety" if rule.generation == "safety" else "none",
                "title": "SafetyIntercept" if rule.generation == "safety" else "NoFact",
                "parts": [{"text": label}],
            })
            return conclusions
        for emit in rule.emits:
            fact_title = "".join(part.capitalize() for part in emit.fact.split("_"))
            parts: list[dict[str, Any]] = [{"text": f"{fact_title}("}]
            items = list(emit.fields.items())
            for idx, (k, v) in enumerate(items):
                if idx > 0:
                    parts.append({"text": ", "})
                parts.append({"text": f"{k}="})
                if isinstance(v, str):
                    parts.extend(_tokenize_template(v, known_slots))
                else:
                    parts.append({"text": str(v)})
            parts.append({"text": ")"})
            if emit.when_bound:
                parts.append({"text": "  [if "})
                if emit.when_bound in known_slots:
                    parts.append({"slot": emit.when_bound, "suffix": ""})
                else:
                    parts.append({"text": emit.when_bound})
                parts.append({"text": " bound]"})
            conclusions.append({
                "kind": "fact",
                "title": fact_title,
                "fact": emit.fact,
                "parts": parts,
            })
        return conclusions

    # AskRule
    if rule.resolves:
        consumer = str(rule.resolves.get("consumer", "ask"))
        parts = [{"text": f"Query(consumer={consumer}"}]
        for k, v in rule.resolves.items():
            if k == "consumer":
                continue
            parts.append({"text": f", {k}="})
            if isinstance(v, str):
                parts.extend(_tokenize_template(v, known_slots))
            else:
                parts.append({"text": str(v)})
        parts.append({"text": ")"})
        conclusions.append({"kind": "ask", "title": consumer, "parts": parts})
    elif rule.interpretations:
        for interp in rule.interpretations:
            consumer = str(interp.resolves.get("consumer", interp.id))
            parts = [{"text": f"Option[{interp.id}](consumer={consumer}"}]
            for k, v in interp.resolves.items():
                if k == "consumer":
                    continue
                parts.append({"text": f", {k}="})
                if isinstance(v, str):
                    parts.extend(_tokenize_template(v, known_slots))
                else:
                    parts.append({"text": str(v)})
            parts.append({"text": ")"})
            conclusions.append({"kind": "ask", "title": interp.label, "parts": parts})
    return conclusions


def _unit_gloss(units: tuple[Unit, ...], token: MatchToken) -> str:
    if not units:
        return "∅"
    if len(units) > 1:
        return f"span ({len(units)} units)"
    u = units[0]
    f = u.features
    if token.lit is not None and not token.slot:
        return "lit ✓"
    parts: list[str] = []
    if f.get("value") is not None:
        val = f["value"]
        vstr = str(int(val)) if isinstance(val, float) and val.is_integer() else str(val)
        parts.append(f"val={vstr}")
    if f.get("lemma") and f.get("lemma") != u.surface.casefold():
        parts.append(str(f["lemma"]))
    elif u.senses():
        parts.append(u.senses()[0])
    if f.get("number"):
        parts.append("pl" if f["number"] == "plural" else "sg")
    if f.get("sub_senses"):
        parts.append("#" + "/".join(f["sub_senses"]))
    return " · ".join(parts[:2]) if parts else "bound ✓"


def _map_match_to_nodes(
    nodes: list[dict[str, Any]],
    tokens_by_id: dict[str, MatchToken],
    match: Any,
) -> dict[str, dict[str, Any]]:
    token_units: dict[tuple[int, ...], tuple[Unit, ...]] = getattr(match, "token_units", None) or {}
    path_lookup = {_path_key(path): units for path, units in token_units.items()}
    slots = getattr(match, "slots", {}) or {}
    mapping: dict[str, dict[str, Any]] = {}

    for node in nodes:
        nid = node["id"]
        token = tokens_by_id[nid]
        units = path_lookup.get(nid)
        if units is None and node["slot"] and node["slot"] in slots:
            raw = slots[node["slot"]]
            units = raw if isinstance(raw, tuple) else (raw,)
        if units:
            mapping[nid] = {
                "skipped": False,
                "text": " ".join(u.surface for u in units),
                "gloss": _unit_gloss(units, token),
                "uids": [u.uid for u in units],
            }
        elif node["optional"]:
            mapping[nid] = {
                "skipped": True,
                "text": "∅ bypassed",
                "gloss": "opt omitted",
                "uids": [],
            }
        else:
            mapping[nid] = {
                "skipped": False,
                "text": node["label"].strip('"'),
                "gloss": "lit ✓" if not node["slot"] else "bound",
                "uids": [],
            }
    return mapping


def _format_emitted_fact_line(fact: Any) -> str:
    cls = type(fact).__name__
    parts = []
    for k, v in fact.__dict__.items():
        if (
            k == "provenance"
            or k.endswith("_ref")
            or v is None
            or isinstance(v, (dict, list, tuple))
            or (isinstance(v, str) and not v.strip())
            or (k in ("per_member", "content_count", "subtotal", "offset", "position") and v == 0)
            or (k == "polarity" and v is True)
        ):
            continue
        if isinstance(v, float) and v.is_integer():
            v = int(v)
        parts.append(f"{k}={v}")
        if len(parts) >= 6:
            break
    return f"{cls}({', '.join(parts)})"


def _extract_rule_nodes_and_arcs(
    explore_index: ExploreIndex,
    rule: PatternRule | AskRule,
    ask_form: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, MatchToken], list[dict[str, Any]], list[dict[str, Any]], str]:
    """Build deterministic linear nodes, guard arcs, and conclusions for one rule."""
    reg = explore_index.project.registry
    scope = "question" if isinstance(rule, AskRule) else (
        "sentence" if "sentence" in rule.match else next(iter(rule.match))
    )
    raw_seq = rule.match[scope]
    # Flatten multi-sentence match lists into labeled segments if encountered
    if raw_seq and isinstance(raw_seq[0], list):
        flat_leaves: list[tuple[tuple[int, ...], MatchToken, tuple[MatchToken, ...]]] = []
        for s_idx, subseq in enumerate(raw_seq):
            for path, tok, parents in _leaf_tokens(subseq):
                flat_leaves.append(((s_idx, *path), tok, parents))
    else:
        flat_leaves = list(_leaf_tokens(raw_seq))

    nodes: list[dict[str, Any]] = []
    tokens_by_id: dict[str, MatchToken] = {}
    slot_to_node_id: dict[str, str] = {}
    node_order: dict[str, int] = {}

    for idx, (path, token, parents) in enumerate(flat_leaves):
        nid = _path_key(path)
        sig_type, sub = _compact_type_label(token)
        is_opt = bool(parents)
        opt_group = str(path[0]) if is_opt else None
        if token.slot:
            label = token.slot
        elif token.lit_options:
            label = '"' + (" | ".join(token.lit_options[:2]) + ("…" if len(token.lit_options) > 2 else "")) + '"'
        else:
            label = "token"

        pos_obj = explore_index.form_positions.get((rule.id, ask_form, scope, path))
        src_ref = explore_index.position_source(rule, pos_obj) if pos_obj else None

        cats: list[str] = []
        for cfield in ("cat", "common_noun_cat", "qualifier_cat", "enumeration_cat"):
            val = getattr(token, cfield, None)
            if isinstance(val, str) and val not in cats:
                cats.append(val)

        node = {
            "id": nid,
            "path": list(path),
            "slot": token.slot,
            "label": label,
            "sig_type": (f"{sig_type}?" if (sig_type and is_opt) else sig_type),
            "sub": f"opt: {sub}" if is_opt else sub,
            "optional": is_opt,
            "opt_group": opt_group,
            "literals": list(token.lit_options),
            "categories": cats,
            "schema": _schema_summary(token),
            "samples": _token_samples(token, explore_index, reg),
            "source": _source(src_ref),
        }
        nodes.append(node)
        tokens_by_id[nid] = token
        node_order[nid] = idx
        if token.slot and token.slot not in slot_to_node_id:
            slot_to_node_id[token.slot] = nid

    known_slots = set(slot_to_node_id)
    arcs: list[dict[str, Any]] = []
    for p_idx, predicate in enumerate(rule.where):
        dumped = predicate.model_dump(exclude_none=True)
        if not dumped:
            continue
        pname, pbody = next(iter(dumped.items()))
        slots = _extract_predicate_slots(pname, pbody, known_slots)
        ordered = sorted(
            (slot_to_node_id[s] for s in slots if s in slot_to_node_id),
            key=lambda nid: node_order[nid],
        )
        src_ref = explore_index._predicate_source(rule, p_idx)
        arc_cats: list[str] = []
        if isinstance(pbody, dict):
            for key in _PREDICATE_CATEGORIES.get(pname, ()):
                raw_cat = pbody.get(key)
                if isinstance(raw_cat, str) and raw_cat not in arc_cats:
                    arc_cats.append(raw_cat)
                elif isinstance(raw_cat, (list, tuple)):
                    for item in raw_cat:
                        if isinstance(item, str) and item not in arc_cats:
                            arc_cats.append(item)
        arc: dict[str, Any] = {
            "id": f"where_{p_idx}",
            "index": p_idx,
            "predicate": pname,
            "arguments": pbody,
            "categories": arc_cats,
            "kind": _PREDICATE_KINDS.get(pname, "compatibility"),
            "label": _predicate_short_label(pname, pbody),
            "detail": _predicate_detail(pname, pbody),
            "slots": slots,
            "from_node": ordered[0] if ordered else None,
            "to_node": ordered[-1] if len(ordered) >= 2 else (ordered[0] if ordered else None),
            "unary": len(ordered) <= 1,
            "source": _source(src_ref),
        }
        arcs.append(arc)

    conclusions = _build_conclusions(rule, known_slots)
    return nodes, tokens_by_id, arcs, conclusions, scope


def _replay_sentence_on_rule(
    project: Project,
    rule: PatternRule | AskRule,
    nodes: list[dict[str, Any]],
    tokens_by_id: dict[str, MatchToken],
    text: str,
    *,
    sentence_index: int | None = None,
    ask_form: str | None = None,
    reference_year: int | None = None,
) -> dict[str, Any]:
    """Replay text through ordinary solve() under trace_pattern_positions()."""
    reg = project.registry
    with trace_pattern_positions():
        result = solve(text, reg, reference_year=reference_year)
        if isinstance(rule, AskRule):
            ask = (
                match_ask(
                    result.question,
                    reg,
                    store=result.store,
                    target_id=rule.id,
                    target_form=ask_form,
                )
                if result.question is not None
                else None
            )
            if ask is None and result.question is not None:
                # Try structural ask match without store restriction
                ask = match_ask(
                    result.question,
                    reg,
                    target_id=rule.id,
                    target_form=ask_form,
                )
            sent_text = result.question.text if result.question is not None else text
            sent_idx = result.question.sentence_index if result.question is not None else 0
            if ask is not None:
                query_clean = {k: v for k, v in ask[1].items() if not k.startswith("__")}
                q_str = ", ".join(f"{k}={v}" for k, v in query_clean.items())
                return {
                    "matched": True,
                    "shadowed": False,
                    "sentence_index": sent_idx,
                    "sentence": sent_text,
                    "map": _map_match_to_nodes(nodes, tokens_by_id, ask[2]),
                    "emitted": f"Query({q_str})",
                    "summary": "Ask grammar matched",
                }
            return {
                "matched": False,
                "shadowed": False,
                "sentence_index": sent_idx,
                "sentence": sent_text,
                "map": {},
                "emitted": None,
                "summary": "Ask grammar did not match",
            }

        # PatternRule: search target sentence or all premises
        readings = result.premises + ([result.question] if result.question else [])
        target_readings = (
            [r for r in readings if r.sentence_index == sentence_index]
            if sentence_index is not None
            else readings
        )
        doc = result.document
        if doc is not None:
            for r in target_readings:
                res_list = doc.rule_results.get(r.sentence_index, [])
                hits = [res for res in res_list if res.match.rule.id == rule.id]
                if not hits:
                    continue
                ordinary = [res for res in res_list if res.match.rule.generation != "safety"]
                chosen = hits[0]
                is_shadowed = any(
                    other is not chosen and subsumes(other.match, chosen.match, reg)
                    for other in ordinary
                )
                emitted_facts = [
                    _format_emitted_fact_line(f)
                    for f in result.store.facts
                    if f.provenance.source == rule.id and f.provenance.sentence == r.sentence_index
                ]
                return {
                    "matched": True,
                    "shadowed": is_shadowed,
                    "sentence_index": r.sentence_index,
                    "sentence": r.text,
                    "map": _map_match_to_nodes(nodes, tokens_by_id, chosen.match),
                    "emitted": " ; ".join(emitted_facts) if emitted_facts else (
                        "Shadowed by a more specific rule" if is_shadowed else "Matched (no stored fact)"
                    ),
                    "summary": "Shadowed match" if is_shadowed else (
                        f"Emits {len(emitted_facts)} fact(s)" if emitted_facts else "Matched"
                    ),
                }
        fallback_sent = target_readings[0].text if target_readings else text
        fallback_idx = target_readings[0].sentence_index if target_readings else (sentence_index or 0)
        return {
            "matched": False,
            "shadowed": False,
            "sentence_index": fallback_idx,
            "sentence": fallback_sent,
            "map": {},
            "emitted": None,
            "summary": "Rule did not match this sentence",
        }


def build_rule_blueprint(
    project: Project,
    explore_index: ExploreIndex,
    rule_id: str,
    *,
    ask_form: str | None = None,
    max_specimens: int = 3,
    reference_year: int | None = None,
) -> dict[str, Any]:
    """Compile a full View 1+2 Rule Blueprint (signature + railroad + specimens)."""
    identifier = rule_id.strip()
    if identifier not in explore_index.rules:
        raise UnknownExplorationTarget(f"No rule with id {identifier!r} in the loaded project.")
    rule = explore_index._rule_for_form(identifier, ask_form)
    nodes, tokens_by_id, arcs, conclusions, scope = _extract_rule_nodes_and_arcs(
        explore_index, rule, ask_form=ask_form
    )

    # Pull saved valid / invalid review specimens from append-only reviews.jsonl
    history = read_review_history(project, 20_000)
    good_specimens: list[dict[str, Any]] = []
    bad_specimens: list[dict[str, Any]] = []
    seen_sentences: set[str] = set()

    for review in history:
        if len(good_specimens) >= max_specimens and len(bad_specimens) >= max_specimens:
            break
        verdict = review.get("verdict")
        if verdict not in ("valid", "invalid"):
            continue
        if isinstance(rule, AskRule):
            ask_sc = review.get("ask_scenario")
            if not isinstance(ask_sc, dict) or ask_sc.get("target_ask") != identifier:
                continue
            sentence = (ask_sc.get("question") or "").strip()
            premises = [p for p in (ask_sc.get("premises") or []) if isinstance(p, str)]
            replay_text = " ".join([*premises, sentence]).strip() if premises else sentence
            target_idx = len(premises) if premises else 0
        else:
            if review.get("target_rule") != identifier:
                continue
            sentence = (review.get("sentence") or "").strip()
            before = [p for p in (review.get("context_before") or []) if isinstance(p, str)]
            after = [p for p in (review.get("context_after") or []) if isinstance(p, str)]
            replay_text = " ".join([*before, sentence, *after]).strip() if (before or after) else sentence
            target_idx = len(before) if before else 0

        if not sentence or sentence in seen_sentences:
            continue

        if verdict == "valid" and len(good_specimens) < max_specimens:
            replay = _replay_sentence_on_rule(
                project, rule, nodes, tokens_by_id, replay_text,
                sentence_index=target_idx, ask_form=ask_form, reference_year=reference_year,
            )
            if not replay["matched"]:
                continue
            seen_sentences.add(sentence)
            good_specimens.append({
                "id": f"rev:{review.get('id', len(good_specimens))}",
                "source": "validated",
                "ok": True,
                "status": "shadowed" if replay["shadowed"] else "matched",
                "sentence": sentence,
                "text": replay_text,
                "summary": replay["summary"],
                "emitted": replay["emitted"],
                "map": replay["map"],
            })
        elif verdict == "invalid" and len(bad_specimens) < max_specimens:
            seen_sentences.add(sentence)
            replay = _replay_sentence_on_rule(
                project, rule, nodes, tokens_by_id, replay_text,
                sentence_index=target_idx, ask_form=ask_form, reference_year=reference_year,
            )
            note = (review.get("note") or "").strip()
            defects = review.get("defects") or []
            reason = note or (", ".join(defects) if defects else "Recorded as invalid specimen")
            entry: dict[str, Any] = {
                "id": f"rev:{review.get('id', len(bad_specimens))}",
                "source": "rejection",
                "ok": False,
                "status": "rejected" if not replay["matched"] else "still_matches",
                "sentence": sentence,
                "text": replay_text,
                "summary": f"Rejected · {reason[:80]}" if not replay["matched"] else f"Still matches (review invalid) · {reason[:70]}",
                "emitted": replay["emitted"],
                "fail_reason": reason,
                "fail_target": None,
                "map": replay["map"],
            }
            if not replay["matched"]:
                # Enrich with exact counterfactual near-miss alignment when available
                try:
                    from .analysis_diagnostics import diagnose_near_misses
                    reports = diagnose_near_misses(
                        project, replay_text, sentence_index=target_idx,
                        rule_id=identifier, ask_form=ask_form, limit=1,
                        reference_year=reference_year,
                    )
                    if reports and reports[0].get("blueprint_specimen"):
                        bs = reports[0]["blueprint_specimen"]
                        entry["map"] = bs.get("map") or entry["map"]
                        entry["fail_target"] = bs.get("fail_target")
                        entry["fail_reason"] = bs.get("fail_reason") or entry["fail_reason"]
                except Exception:  # noqa: BLE001
                    pass
            bad_specimens.append(entry)

    return {
        "fingerprint": explore_index.fingerprint,
        "id": identifier,
        "kind": "ask" if isinstance(rule, AskRule) else "pattern",
        "ask_form": ask_form,
        "alternate_forms": sorted(rule.alternate_forms) if isinstance(rule, AskRule) else [],
        "phase": rule.phase if isinstance(rule, PatternRule) else "ask",
        "generation": rule.generation if isinstance(rule, PatternRule) else "ask",
        "description": rule.description if isinstance(rule, PatternRule) else None,
        "scope": scope,
        "source": _source(explore_index.rule_source(rule)),
        "nodes": nodes,
        "arcs": arcs,
        "conclusions": conclusions,
        "specimens": [*good_specimens, *bad_specimens],
    }


def map_sentence_to_blueprint(
    project: Project,
    explore_index: ExploreIndex,
    rule_id: str,
    text: str,
    *,
    sentence_index: int = 0,
    ask_form: str | None = None,
    reference_year: int | None = None,
) -> dict[str, Any]:
    """Map one live analyzed sentence onto a rule's Blueprint in ✓ or ✗ mode."""
    identifier = rule_id.strip()
    if identifier not in explore_index.rules:
        raise UnknownExplorationTarget(f"No rule with id {identifier!r} in the loaded project.")
    rule = explore_index._rule_for_form(identifier, ask_form)
    nodes, tokens_by_id, _arcs, _conclusions, _scope = _extract_rule_nodes_and_arcs(
        explore_index, rule, ask_form=ask_form
    )
    replay = _replay_sentence_on_rule(
        project, rule, nodes, tokens_by_id, text,
        sentence_index=sentence_index, ask_form=ask_form, reference_year=reference_year,
    )
    if replay["matched"]:
        return {
            "id": f"analysis:s{replay['sentence_index']}",
            "source": "analysis",
            "ok": True,
            "status": "shadowed" if replay["shadowed"] else "matched",
            "sentence_index": replay["sentence_index"],
            "sentence": replay["sentence"],
            "text": text,
            "summary": f"From Analysis S{replay['sentence_index'] + 1} · {replay['summary']}",
            "emitted": replay["emitted"],
            "map": replay["map"],
            "fail_target": None,
            "fail_reason": None,
        }

    # Not matched: delegate to counterfactual near-miss inspector when available
    specimen: dict[str, Any] = {
        "id": f"analysis:s{replay['sentence_index']}",
        "source": "analysis",
        "ok": False,
        "status": "near_miss",
        "sentence_index": replay["sentence_index"],
        "sentence": replay["sentence"],
        "text": text,
        "summary": f"From Analysis S{replay['sentence_index'] + 1} · did not match",
        "emitted": None,
        "map": {},
        "fail_target": None,
        "fail_reason": f"Rule {identifier} did not match sentence {replay['sentence_index'] + 1}.",
    }
    try:
        from .analysis_diagnostics import diagnose_near_misses
        reports = diagnose_near_misses(
            project, text, sentence_index=sentence_index,
            rule_id=identifier, ask_form=ask_form, limit=1,
            reference_year=reference_year,
        )
        if reports and reports[0].get("blueprint_specimen"):
            specimen.update(reports[0]["blueprint_specimen"])
            specimen["id"] = f"analysis:s{replay['sentence_index']}"
            specimen["source"] = "analysis"
            specimen["sentence_index"] = replay["sentence_index"]
    except Exception:  # noqa: BLE001
        pass
    return specimen


# ========================================================================== #
# VIEW 4: SELECTIONAL-ROLE & COMPATIBILITY MATRICES                          #
# ========================================================================== #

_MATRIX_META: dict[str, dict[str, str]] = {
    "selectional_roles": {
        "title": "Selectional Roles (Verb Frames)",
        "row_header": "Verb Category",
        "col_header": "Role Target Category",
    },
    "measure_holder_compatibility": {
        "title": "Measure × Holder Compatibility",
        "row_header": "Measure Category",
        "col_header": "Holder Category",
    },
    "partitive_measure_compatibility": {
        "title": "Partitive Container / Unit × Substance",
        "row_header": "Container / Unit Category",
        "col_header": "Substance / Content Category",
    },
    "attribute_compatibility": {
        "title": "Attribute × Noun Compatibility",
        "row_header": "Attribute Category",
        "col_header": "Noun Category",
    },
    "adverb_verb_compatibility": {
        "title": "Adverb × Verb Compatibility",
        "row_header": "Adverb Category",
        "col_header": "Verb Category",
    },
}


def _category_ancestors_with_unions(
    cat: str, reg: Registry, explore_index: ExploreIndex
) -> set[str]:
    """Every category ``cat`` belongs to via ``parent:`` or ``includes:`` unions."""
    seen: set[str] = set()
    stack = [cat]
    while stack:
        cur = stack.pop()
        if cur in seen:
            continue
        seen.add(cur)
        for anc in reg.cat_ancestors(cur):
            if anc not in seen:
                stack.append(anc)
        for union in explore_index.category_included_by.get(cur, ()):
            if union not in seen:
                stack.append(union)
    return seen


def _expand_taxonomy_scope(
    query_cat: str,
    scope: MatrixScope,
    reg: Registry,
    explore_index: ExploreIndex,
) -> tuple[set[str], dict[str, str]]:
    """Return (expanded_category_set, relation_to_query_map) for an exact category."""
    rels: dict[str, str] = {query_cat: "query"}
    if scope == "exact":
        return {query_cat}, rels

    if scope == "family":
        parent = reg.category_parents.get(query_cat)
        if parent:
            rels.setdefault(parent, "ancestor")
        for child in explore_index.category_children.get(query_cat, ()):
            rels.setdefault(child, "descendant")
        for inc in explore_index.category_includes.get(query_cat, ()):
            rels.setdefault(inc, "included")
        for union in explore_index.category_included_by.get(query_cat, ()):
            rels.setdefault(union, "union")
        return set(rels), rels

    # Full subtree: all ancestors, all descendants, and includes/union neighbors
    for anc in reg.cat_ancestors(query_cat)[1:]:
        rels.setdefault(anc, "ancestor")
    for desc in reg.cat_descendants(query_cat):
        if desc != query_cat:
            rels.setdefault(desc, "descendant")
    for member in list(rels):
        for inc in explore_index.category_includes.get(member, ()):
            rels.setdefault(inc, "included")
        for union in explore_index.category_included_by.get(member, ()):
            rels.setdefault(union, "union")
    return set(rels), rels


def build_compatibility_matrix(
    project: Project,
    explore_index: ExploreIndex,
    *,
    table: MatrixTable = "selectional_roles",
    role: str | None = None,
    query: str | None = None,
    scope: MatrixScope = "subtree",
    include_shared_cols: bool = False,
    pin_row: str | None = None,
    pin_col: str | None = None,
    limit: int = 24,
) -> dict[str, Any]:
    """Project a compiled Registry compatibility or selectional-role table as a matrix.

    When ``query`` names an exact category in the project, filters by taxonomy
    ``scope`` (``exact`` / ``family`` / ``subtree``) instead of substring match,
    and evaluates target membership against the effective role of a verb
    or the additive declarations of a compatibility table.
    """
    reg = project.registry
    idx = project.source_index
    meta = _MATRIX_META[table]
    q = fold_form(query or "").replace(" ", "_")
    bounded_limit = max(4, min(limit, 60))

    available_roles: list[str] = []
    active_role: str | None = None
    # Direct table declarations: row_cat -> col_cat -> metadata
    direct_pairs: dict[str, dict[str, dict[str, Any]]] = {}

    if table == "selectional_roles":
        role_set = sorted({
            rname
            for roles_map in reg.selectional_roles.values()
            for rname in roles_map
        })
        available_roles = role_set
        active_role = role if role in role_set else (
            "theme" if "theme" in role_set else (role_set[0] if role_set else None)
        )
        for vcat, roles_map in sorted(reg.selectional_roles.items()):
            if active_role and active_role not in roles_map:
                continue
            target = roles_map[active_role] if active_role else next(iter(roles_map.values()))
            own_rels = explore_index.relationships.get(vcat, ())
            declared_here = any(
                row["kind"] == "selectional_role"
                and row["role"] == active_role
                and row["participants"] == [("verb", vcat), ("target", target)]
                for row in own_rels
            )
            inherited_from: str | None = None
            if not declared_here:
                for anc in reg.cat_ancestors(vcat)[1:]:
                    if any(
                        row["kind"] == "selectional_role"
                        and row["role"] == active_role
                        and row["participants"] == [("verb", anc), ("target", target)]
                        for row in explore_index.relationships.get(anc, ())
                    ):
                        inherited_from = anc
                        break
            role_num = (reg.selectional_role_numbers.get(vcat) or {}).get(active_role or "")
            explicit_only = vcat in reg.explicit_frame_categories
            direct_pairs.setdefault(vcat, {})[target] = {
                "status": "inherited" if inherited_from else "declared",
                "inherited_from": inherited_from,
                "explicit_only": explicit_only,
                "role": active_role,
                "role_number": role_num,
                "source": _source(idx.categories.get(inherited_from or vcat)),
            }
    else:
        raw_table = getattr(reg, table)
        src_table = getattr(idx, table, {})
        for row_cat, targets in sorted(raw_table.items()):
            for col_cat in targets:
                direct_pairs.setdefault(row_cat, {})[col_cat] = {
                    "status": "declared",
                    "inherited_from": None,
                    "explicit_only": False,
                    "role": None,
                    "role_number": None,
                    "source": _source(src_table.get((row_cat, col_cat)) or idx.categories.get(row_cat)),
                }

    # Inclusion extends membership, never the set of frames inherited by a verb.
    anc_cache: dict[str, set[str]] = {}

    def ancs(cat: str) -> set[str]:
        if cat not in anc_cache:
            anc_cache[cat] = _category_ancestors_with_unions(cat, reg, explore_index)
        return anc_cache[cat]

    def row_chain(r: str) -> list[str]:
        chain = reg.cat_ancestors(r)
        if table == "selectional_roles":
            # The compiler has already applied every narrowing and number
            # restriction. An unframed descendant can use its nearest frame.
            return [ra for ra in chain if ra in direct_pairs][:1]
        return chain + sorted(ancs(r).difference(chain))

    def resolve_cell(r: str, c: str) -> dict[str, Any] | None:
        direct = direct_pairs.get(r, {}).get(c)
        if direct is not None:
            return direct
        cols = reg.cat_ancestors(c)
        cols.extend(sorted(ancs(c).difference(cols)))
        for ra in row_chain(r):
            targets = direct_pairs.get(ra)
            if not targets:
                continue
            for ca in cols:
                hit = targets.get(ca)
                if hit is not None:
                    via = (
                        f"{hit['inherited_from']} × {ca}"
                        if hit.get("inherited_from")
                        else f"{ra} × {ca}"
                    )
                    return {
                        **hit,
                        "status": "inherited",
                        "inherited_from": via,
                    }
        return None

    def role_boundary(r: str, c: str) -> dict[str, Any]:
        """Explain an unlicensed role without treating a shared spelling as a shared sense."""
        target, contract = next(iter(direct_pairs[row_chain(r)[0]].items()))
        superseded = next((
            {"category": parent, "target": broad, "source": info["source"]}
            for parent in reg.cat_ancestors(r)[1:]
            for broad, info in direct_pairs.get(parent, {}).items()
            if broad != target and broad in ancs(c) and not info["inherited_from"]
        ), None)
        disjoint = c in reg.category_disjoint.get(target, ())
        overlap = []
        if not disjoint:
            for word in explore_index.category_members_all.get(c, ()):
                lemma = reg.plural_to_singular.get(word, word)
                if lemma in overlap:
                    continue
                if any(
                    reg.word_in_category(lemma, target, sub_sense=sense)
                    and reg.word_in_category(lemma, c, sub_sense=sense)
                    for sense in reg.word_sub_senses.get(lemma) or (None,)
                ):
                    overlap.append(lemma)
                    if len(overlap) == 3:
                        break
        note = f"The effective {active_role} requires {target}."
        if superseded:
            note += f" This replaces {superseded['category']} × {superseded['target']}."
        if disjoint:
            note += f" {c} is explicitly disjoint from {target}."
        elif overlap:
            note += f" Shared members include {', '.join(overlap)}. The whole category is not licensed."
        else:
            note += " Outside this frame. No disjointness established."
        return {
            "status": "disjoint" if disjoint else "overlap" if overlap else "outside",
            "effective_target": target,
            "superseded": superseded,
            "overlap_samples": overlap,
            "disjoint": disjoint,
            "explicit_only": contract["explicit_only"],
            "role_number": contract["role_number"],
            "source": contract["source"],
            "note": note,
        }

    all_table_rows = sorted(direct_pairs)
    all_table_cols = sorted({c for targets in direct_pairs.values() for c in targets})
    known_categories = set(explore_index.categories)

    match_mode = "all"
    taxonomy_rels: dict[str, str] = {}
    row_origins: dict[str, str] = {}
    forced_cols: list[str] = []

    if q and q in known_categories:
        match_mode = "taxonomy"
        expanded, taxonomy_rels = _expand_taxonomy_scope(q, scope, reg, explore_index)
        # Rows that are in the expanded taxonomy AND have direct OR inherited compatibility
        matched_rows: list[str] = []
        matched_row_set: set[str] = set()
        for r in all_table_rows:
            if r in expanded:
                matched_rows.append(r)
                matched_row_set.add(r)
                row_origins[r] = taxonomy_rels.get(r, "taxonomy")
            elif any(c in expanded for c in direct_pairs[r]):
                matched_rows.append(r)
                matched_row_set.add(r)
                row_origins[r] = "targets_query"
        # Also include the queried category itself if it inherits compatibility from an ancestor!
        if q not in matched_row_set:
            q_ancs = ancs(q)
            if any(ra in direct_pairs for ra in row_chain(q)):
                matched_rows.insert(0, q)
                matched_row_set.add(q)
                row_origins[q] = "query"
            elif any(ca in set(all_table_cols) for ca in q_ancs):
                # Queried category sits on the COLUMN axis (e.g. mass_unit ⊂ mass_measure)!
                forced_cols.append(q)
                for r in all_table_rows:
                    if resolve_cell(r, q) is not None and r not in matched_row_set:
                        matched_rows.append(r)
                        matched_row_set.add(r)
                        row_origins[r] = "targets_query"
        # Prioritize query -> direct descendants -> ancestors -> targets_query
        origin_rank = {"query": 0, "descendant": 1, "included": 2, "ancestor": 3, "union": 4, "targets_query": 5}
        matched_rows.sort(key=lambda r: (origin_rank.get(row_origins.get(r, ""), 9), r))
        filtered_rows = matched_rows
    elif q:
        match_mode = "substring"
        filtered_rows = [
            r for r in all_table_rows
            if q in r or any(q in c for c in direct_pairs[r])
        ]
    else:
        filtered_rows = all_table_rows

    # Rank over the full filtered set so display caps cannot erase the other
    # endpoint. A pin can also bring a comparison from outside the filter.
    row_options = sorted(set(all_table_rows).union(filtered_rows))
    col_options = sorted(set(all_table_cols).union(forced_cols))
    for pin, options, axis in ((pin_row, row_options, "row"), (pin_col, col_options, "column")):
        if pin is not None and pin not in options:
            raise UnknownExplorationTarget(f"Unknown {axis} for this matrix: {pin!r}")

    def columns_for(r: str) -> list[str]:
        if r in direct_pairs:
            return list(direct_pairs[r])
        return [c for c in all_table_cols if resolve_cell(r, c) is not None]

    col_counts: dict[str, int] = {}
    for r in filtered_rows:
        for c in columns_for(r):
            col_counts[c] = col_counts.get(c, 0) + 1
    for c in set(taxonomy_rels).intersection(col_options):
        col_counts[c] = col_counts.get(c, 0) + 10

    if include_shared_cols:
        # One step only. A sibling's other targets must not pull in more rows.
        shared = set(col_counts)
        if pin_col:
            shared.add(pin_col)
        matched = set(filtered_rows)
        for r in all_table_rows:
            if r not in matched and shared.intersection(direct_pairs[r]):
                filtered_rows.append(r)
                row_origins[r] = "shared_col"
                for c in direct_pairs[r]:
                    col_counts[c] = col_counts.get(c, 0) + 1

    outside_rows = sorted(set(row_options).difference(filtered_rows))
    outside_cols = sorted(set(col_options).difference(col_counts))
    if pin_row:
        if pin_row in filtered_rows:
            filtered_rows.remove(pin_row)
        filtered_rows.insert(0, pin_row)
        for c in columns_for(pin_row):
            col_counts.setdefault(c, 0)
    if pin_col:
        col_counts.setdefault(pin_col, 0)
    selected_rows = filtered_rows[:bounded_limit]
    # Prefer a pinned target, the query, then targets of the visible rows.
    visible_cols = {c for r in selected_rows for c in columns_for(r)}
    selected_cols = sorted(
        col_counts,
        key=lambda c: (c != pin_col, c != q, c not in visible_cols, -col_counts[c], c),
    )[:min(16, bounded_limit)]

    rows_payload: list[dict[str, Any]] = []
    for r in selected_rows:
        row_members = list(explore_index.category_members_all.get(r, ()))[:5]
        cells: list[dict[str, Any]] = []
        for c in selected_cols:
            hit = resolve_cell(r, c)
            col_members = list(explore_index.category_members_all.get(c, ()))[:5]
            disjoint = c in set(reg.category_disjoint.get(r, ())) or r in set(reg.category_disjoint.get(c, ()))
            if hit is not None:
                note_parts = [
                    f"Inherited via `{hit['inherited_from']}`" if hit.get("inherited_from") else "Declared directly",
                ]
                if hit.get("explicit_only"):
                    note_parts.append("explicit-frame-only")
                if hit.get("role_number"):
                    note_parts.append(f"number={hit['role_number']}")
                cells.append({
                    "col": c,
                    "status": hit["status"],
                    "explicit_only": bool(hit.get("explicit_only")),
                    "inherited_from": hit.get("inherited_from"),
                    "role_number": hit.get("role_number"),
                    "disjoint": disjoint,
                    "note": " · ".join(note_parts),
                    "source": hit.get("source"),
                    "row_samples": row_members,
                    "col_samples": col_members,
                })
            elif table == "selectional_roles":
                cells.append({
                    "col": c,
                    "row_samples": row_members,
                    "col_samples": col_members,
                    "inherited_from": None,
                    **role_boundary(r, c),
                })
            else:
                cells.append({
                    "col": c,
                    "status": "disjoint" if disjoint else "blocked",
                    "explicit_only": False,
                    "inherited_from": None,
                    "role_number": None,
                    "disjoint": disjoint,
                    "note": "Explicitly disjoint (`disjoint_with`)." if disjoint else "Not licensed in this table.",
                    "source": None,
                    "row_samples": row_members,
                    "col_samples": col_members,
                })
        rows_payload.append({
            "category": r,
            "origin": row_origins.get(r, "direct"),
            "samples": row_members,
            "source": _source(idx.categories.get(r)),
            "cells": cells,
        })

    return {
        "fingerprint": explore_index.fingerprint,
        "table": table,
        "title": meta["title"],
        "row_header": meta["row_header"],
        "col_header": meta["col_header"],
        "tables": list(_MATRIX_META.keys()),
        "available_roles": available_roles,
        "active_role": active_role,
        "query": q,
        "scope": scope,
        "match_mode": match_mode,
        "include_shared_cols": include_shared_cols,
        "pin_row": pin_row,
        "pin_col": pin_col,
        "row_options": row_options,
        "col_options": col_options,
        "outside_rows": outside_rows,
        "outside_cols": outside_cols,
        "total_rows": len(filtered_rows),
        "total_cols": len(col_counts),
        "cols": [
            {
                "category": c,
                "origin": taxonomy_rels.get(c, "target"),
                "samples": list(explore_index.category_members_all.get(c, ()))[:5],
                "source": _source(idx.categories.get(c)),
            }
            for c in selected_cols
        ],
        "rows": rows_payload,
    }


# ========================================================================== #
# VIEW 5: LEXICAL SENSE PRISM                                                #
# ========================================================================== #

def build_sense_prism(
    project: Project,
    explore_index: ExploreIndex,
    word: str,
    *,
    reference_year: int | None = None,
) -> dict[str, Any]:
    """Project one word through surface forms -> base/#sub_senses -> disambiguating rules."""
    reg = project.registry
    idx = project.source_index
    form = fold_form(word)
    if not form:
        raise ValueError("Enter a word or lexical phrase.")

    # Gather all related surface morphology forms sharing any lemma with `form`
    base_senses = _lexical_senses(form, reg)
    related_forms: dict[str, dict[str, str]] = {form: dict(base_senses)}
    for sense, lemma in base_senses.items():
        for surface in sorted(explore_index.forms_by_lemma.get((sense, lemma), ())):
            related_forms.setdefault(surface, {})[sense] = lemma

    forms_payload: list[dict[str, Any]] = []
    for surf in sorted(related_forms, key=lambda s: (s != form, s)):
        tags: list[str] = []
        if surf in reg.plural_to_singular:
            tags.append(f"pl of {reg.plural_to_singular[surf]}")
        if surf in reg.singular_to_plural:
            tags.append(f"sg (pl: {reg.singular_to_plural[surf]})")
        if surf in reg.verb_lemmas and reg.verb_lemmas[surf] != surf:
            tags.append(f"verb form of {reg.verb_lemmas[surf]}")
        if not tags:
            tags.append(" / ".join(sorted(related_forms[surf])) or "surface")
        forms_payload.append({
            "surface": surf,
            "senses": related_forms[surf],
            "morphology": " · ".join(tags),
            "source": _source(
                idx.lexicon.get(surf)
                or idx.lexicon.get(reg.plural_to_singular.get(surf, ""))
                or idx.lexicon.get(reg.verb_lemmas.get(surf, ""))
            ),
        })

    # Collect word rule matches (including forms) via ExploreIndex so prism & explorer stay 100% consistent
    _, _, _, _, raw_matches, _ = explore_index._collect_word_matches(
        word, include_forms=True, kind="all", route="all", reference_year=reference_year,
    )

    # Index rules by sense/category + flag explicit `disambiguates:` rules
    rules_by_cat: dict[str, list[dict[str, Any]]] = {}
    rules_by_sense: dict[str, list[dict[str, Any]]] = {}
    for rid, hits in raw_matches:
        rule_obj = explore_index.rules.get(rid)
        disamb_slots = set(getattr(rule_obj, "disambiguates", ()))
        for h in hits:
            is_disamb = bool(h.get("slot") and h["slot"] in disamb_slots)
            info = {
                "rule_id": rid,
                "slot": h.get("slot"),
                "route": h.get("route"),
                "evidence": h.get("evidence"),
                "disambiguates": is_disamb,
                "source": _source(explore_index.rule_source(rule_obj)) if rule_obj else None,
            }
            cat = h.get("category")
            if isinstance(cat, str):
                rules_by_cat.setdefault(cat, []).append(info)
            for ls in h.get("lexical_senses") or ():
                rules_by_sense.setdefault(ls, []).append(info)

    def dedupe_rules(items: list[dict[str, Any]], cap: int = 10) -> list[dict[str, Any]]:
        seen: set[str] = set()
        ordered = sorted(
            items,
            key=lambda x: (
                not x["disambiguates"],
                x["evidence"] not in ("confirmed", "focused", "direct"),
                x["rule_id"],
            ),
        )
        out: list[dict[str, Any]] = []
        for item in ordered:
            if item["rule_id"] in seen:
                continue
            seen.add(item["rule_id"])
            out.append(item)
            if len(out) >= cap:
                break
        return out

    # Build sense branches: explicit #sub_senses first, then remaining base lexicon senses
    branches: list[dict[str, Any]] = []
    sub_sense_lemmas: set[str] = set()

    candidate_lemmas = sorted({form, *base_senses.values()})
    for lemma in candidate_lemmas:
        sub_list = reg.word_sub_senses.get(lemma, ())
        if not sub_list:
            continue
        sub_sense_lemmas.add(lemma)
        for sub in sub_list:
            sub_def = reg.word_sub_sense_defs.get((lemma, sub))
            cats = sorted(reg.sense_word_categories.get((lemma, sub), ()))
            # Include ancestor categories for disjoint lookup
            all_anc = {anc for c in cats for anc in reg.cat_ancestors(c)}
            disjoint_walls = sorted({
                d for c in all_anc for d in reg.category_disjoint.get(c, ())
            })[:6]
            matched_rules = []
            for c in all_anc:
                matched_rules.extend(rules_by_cat.get(c, ()))
            branches.append({
                "id": f"{lemma}#{sub}",
                "tag": f"{lemma}#{sub}",
                "kind": "sub_sense",
                "base_sense": sub_def.base_sense if sub_def else "noun",
                "countability": sub_def.countability if sub_def else None,
                "number": sub_def.number if sub_def else None,
                "notes": sub_def.notes if sub_def else None,
                "categories": cats,
                "disjoint_with": disjoint_walls,
                "rules": dedupe_rules(matched_rules),
                "source": _source(idx.lexicon.get(lemma)),
            })

    for sense, lemma in sorted(base_senses.items()):
        # Skip plain 'noun' branch if sub-senses already split that noun lemma completely
        if sense == "noun" and lemma in sub_sense_lemmas and not reg.unqualified_word_categories.get(lemma):
            continue
        raw_cats = [
            c for c in reg.word_categories.get(lemma, ())
            if reg.root_sense(c) == sense
        ]
        all_anc = {anc for c in raw_cats for anc in reg.cat_ancestors(c)} | {sense}
        disjoint_walls = sorted({
            d for c in all_anc for d in reg.category_disjoint.get(c, ())
        })[:6]
        matched_rules = list(rules_by_sense.get(sense, ()))
        for c in all_anc:
            matched_rules.extend(rules_by_cat.get(c, ()))
        entry = reg.lexicon.get(lemma)
        branches.append({
            "id": f"{lemma}:{sense}",
            "tag": f"{lemma} ({sense})",
            "kind": "base_sense",
            "base_sense": sense,
            "number": entry.number if entry else None,
            "notes": None,
            "categories": sorted(set(raw_cats)) or [sense],
            "disjoint_with": disjoint_walls,
            "rules": dedupe_rules(matched_rules),
            "source": _source(idx.lexicon.get(lemma)),
        })

    return {
        "fingerprint": explore_index.fingerprint,
        "word": form,
        "known": bool(base_senses or form in explore_index.literals),
        "is_literal": form in explore_index.literals,
        "forms": forms_payload,
        "branches": branches,
    }
