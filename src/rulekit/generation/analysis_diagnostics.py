"""Read-only dynamic analysis diagnostics for the Rulekit Designer & MCP.

Contains pure projections over ordinary ``solve()`` runs — never alters
runtime reading, saturation, answering, or guard decisions.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from ..data.project import Project
from ..data.registry import Registry
from ..data.schemas import AskRule, MatchToken, PatternRule
from ..data.sources import SourceIndex
from ..kernel.engine import Result, solve
from ..kernel.model import Reading, Unit
from ..kernel.patterns import (
    SKIPPABLE_SENSES,
    _check_where,
    _consistent_sub_senses,
    _lemma_of,
    _licensed_object,
    _slot_ok,
    _try_match_at,
    is_bare_verb_form,
    is_finite_verb_form,
    is_past_participle_form,
    match_all,
    match_ask,
    subsumes,
    trace_pattern_positions,
)
from ..kernel.reference_bindings import construction_references, project_references
from .representations import (
    _extract_rule_nodes_and_arcs,
    _map_match_to_nodes,
    _path_key,
    _predicate_detail,
    _unit_gloss,
)
from .rule_explorer import ExploreIndex, UnknownExplorationTarget, _source


def _truncate(text: str, limit: int = 34) -> str:
    clean = " ".join(text.split())
    return clean if len(clean) <= limit else clean[: limit - 1].rstrip() + "…"


def _short_source(source: str) -> str:
    return source.split("/", 1)[1] if "/" in source else source


def _format_scalar(val: Any) -> str:
    if isinstance(val, float) and val.is_integer():
        return str(int(val))
    return str(val)


def _compact_fact_label(fact_payload: dict[str, Any]) -> str:
    kind = fact_payload.get("type", "Fact")
    fields = fact_payload.get("fields") or {}
    exact = fact_payload.get("exact_fields") or {}
    preferred = (
        "kind", "entity", "subject", "standard", "measure", "value",
        "fraction", "offset", "factor", "part", "whole", "verb", "time",
    )
    parts: list[str] = []
    for key in preferred:
        if key not in fields:
            continue
        val = exact.get(key, fields[key])
        if val is None or isinstance(val, (dict, list)) or (isinstance(val, str) and not val.strip()):
            continue
        if key == "factor" and val == 1:
            continue
        if key == "offset" and isinstance(val, (int, float)):
            if val == 0:
                continue
            parts.append(f"{val:+g}")
        elif key == "value" and isinstance(val, (int, float)):
            parts.append(_format_scalar(val))
        else:
            parts.append(_format_scalar(val))
        if len(parts) >= 3:
            break
    if not parts:
        for key, val in fields.items():
            if val is not None and not isinstance(val, (dict, list)) and not (isinstance(val, str) and not val.strip()):
                parts.append(f"{key}={_format_scalar(val)}")
            if len(parts) >= 2:
                break
    short_kind = {
        "Quantity": "Qty",
        "Relation": "Rel",
        "GroupTotal": "Total",
        "FractionQuantity": "Frac",
        "RatioQuantity": "Ratio",
        "PercentChange": "Pct",
        "ContainerContent": "Cont",
        "EventTime": "Time",
        "BatchEvidence": "Batch",
    }.get(kind, kind)
    return _truncate(f"{short_kind}({', '.join(parts)})", 30)


def _format_verdict_value(answer_payload: dict[str, Any]) -> str:
    val = answer_payload.get("exact_value") or answer_payload.get("value")
    if isinstance(val, float) and val.is_integer():
        return str(int(val))
    if isinstance(val, list):
        return f"{len(val)} items"
    return str(val) if val is not None else "—"


def build_provenance_dag(
    result: Result,
    trace_payload: dict[str, Any],
    source_index: SourceIndex | None = None,
) -> dict[str, Any]:
    """Project one solved trace into a layered, honest causal provenance DAG.

    Layers:
      0: clauses (premises + question)
      1: observed / knowledge facts
      2: synthesized / derived facts
      3: proof steps, consumer gate, or decline/veto/gap gates
      4: final epistemic verdict (COMMIT or SAFE DECLINE)

    Honesty rule: fact-to-fact synthesis edges are emitted ONLY from recorded
    ``result.log.derivation_links`` or explicit ``answer.proof.steps.evidence``.
    Uninstrumented synthesizers anchor to their named synthesizer origin rather
    than guessing parent fact links.
    """
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    node_ids: set[str] = set()
    edge_keys: set[tuple[str, str, str]] = set()

    def add_node(node: dict[str, Any]) -> None:
        if node["id"] in node_ids:
            return
        node_ids.add(node["id"])
        nodes.append(node)

    def add_edge(src: str, dst: str, label: str = "", kind: str = "flow") -> None:
        if src not in node_ids or dst not in node_ids or src == dst:
            return
        key = (src, dst, kind)
        if key in edge_keys:
            return
        edge_keys.add(key)
        edges.append({"from": src, "to": dst, "label": label, "kind": kind})

    # Map frozen Fact instances -> semantic fact IDs (f0, f1, ...)
    store_facts = list(result.store.facts)
    fact_obj_to_id: dict[int, str] = {}
    fact_val_to_id: list[tuple[Any, str]] = []
    semantic_facts = trace_payload.get("semantic", {}).get("facts") or []
    for fact_obj, fact_json in zip(store_facts, semantic_facts):
        fid = fact_json["id"]
        fact_obj_to_id[id(fact_obj)] = fid
        fact_val_to_id.append((fact_obj, fid))

    def resolve_fact_id(fact_obj: Any) -> str | None:
        direct = fact_obj_to_id.get(id(fact_obj))
        if direct is not None:
            return direct
        for candidate, fid in fact_val_to_id:
            if candidate == fact_obj:
                return fid
        return None

    # Layer 0: Clauses
    question_node_id: str | None = None
    sentences = trace_payload.get("sentences") or []
    ask_payload = trace_payload.get("ask")
    for sent in sentences:
        idx = sent["index"]
        nid = f"s{idx}"
        is_q = bool(sent.get("is_question"))
        if is_q:
            question_node_id = nid
            sub = _short_source(ask_payload["id"]) if ask_payload else "no ask matched"
            prefix = "Q"
        else:
            winners = [
                _short_source(m["rule_id"])
                for m in (sent.get("machine_matches") or [])
                if not m.get("shadowed")
            ]
            sub = ", ".join(dict.fromkeys(winners)) if winners else (
                "assumption" if sent.get("scope") == "question-assumption" else "fold / reader"
            )
            prefix = f"S{idx + 1}"
        add_node({
            "id": nid,
            "layer": 0,
            "kind": "question" if is_q else "clause",
            "label": _truncate(f"{prefix}: {sent['text']}", 28),
            "sub": _truncate(sub, 26),
            "detail": sent["text"],
            "sentence": idx,
            "source_ref": ask_payload.get("source_ref") if (is_q and ask_payload) else None,
        })

    # Layer 1 & 2: Facts (observed / knowledge vs. derived)
    observed_ids: list[str] = []
    derived_ids: list[str] = []
    for fjson in semantic_facts:
        fid = fjson["id"]
        role = fjson.get("role", "observed")
        source = fjson.get("source", "")
        layer = 2 if role == "derived" else 1
        kind = "synth" if role == "derived" else ("knowledge" if role == "knowledge" else "fact")
        if role == "derived":
            derived_ids.append(fid)
        else:
            observed_ids.append(fid)
        fields_str = ", ".join(
            f"{k}={_format_scalar(fjson.get('exact_fields', {}).get(k, v))}"
            for k, v in (fjson.get("fields") or {}).items()
            if v is not None
            and not isinstance(v, (dict, list))
            and not (isinstance(v, str) and not v.strip())
            and not (k in ("per_member", "content_count", "subtotal", "offset", "position") and v == 0)
            and not (k == "polarity" and v is True)
        )
        add_node({
            "id": fid,
            "layer": layer,
            "kind": kind,
            "label": _compact_fact_label(fjson),
            "sub": _truncate(f"{role} · {_short_source(source)}", 26),
            "detail": f"{fjson['type']}({fields_str}) — source: {source} (s{fjson['sentence']})",
            "sentence": fjson.get("sentence"),
            "fact_id": fid,
            "source_ref": fjson.get("source_ref"),
        })
        if role != "derived":
            sent_idx = fjson.get("sentence")
            if isinstance(sent_idx, int) and f"s{sent_idx}" in node_ids:
                add_edge(f"s{sent_idx}", fid, _short_source(source), "extract")

    # Connect derived facts using recorded trace-only derivation_links
    derived_linked: set[str] = set()
    for derived_obj, input_objs, src_label in getattr(result.log, "derivation_links", ()):
        dst_id = resolve_fact_id(derived_obj)
        if dst_id is None or dst_id not in node_ids:
            continue
        any_input = False
        for inp in input_objs:
            src_id = resolve_fact_id(inp)
            if src_id is not None and src_id in node_ids and src_id != dst_id:
                add_edge(src_id, dst_id, _short_source(src_label), "derive")
                any_input = True
        if any_input:
            derived_linked.add(dst_id)

    # Honest fallback for derived facts whose synthesizer didn't emit input links
    for fjson in semantic_facts:
        if fjson.get("role") != "derived":
            continue
        fid = fjson["id"]
        if fid in derived_linked:
            continue
        sent_idx = fjson.get("sentence")
        source = fjson.get("source", "synth")
        if isinstance(sent_idx, int) and f"s{sent_idx}" in node_ids:
            add_edge(f"s{sent_idx}", fid, _short_source(source), "derive")

    # Layer 3: Proof steps, consumer gate, or decline gates (veto / collision / gaps / clarification)
    answer = trace_payload.get("answer") or {}
    committed = bool(answer.get("committed"))
    proof = (trace_payload.get("semantic") or {}).get("proof")
    proof_steps = (proof or {}).get("steps") or []
    gate_outputs: list[str] = []

    scope = (trace_payload.get("semantic") or {}).get("interpretation")
    query_input = question_node_id
    if scope and scope.get("selected") and question_node_id is not None:
        query_input = "confirmed_interpretation"
        add_node({
            "id": query_input,
            "layer": 2,
            "kind": "query",
            "label": "Confirmed reading",
            "sub": scope["selected"],
            "detail": scope["label"],
        })
        add_edge(question_node_id, query_input, "confirmed", "query")

    if proof_steps:
        prev_step_id: str | None = None
        for idx, step in enumerate(proof_steps):
            sid = step["id"]
            concl = step.get("conclusion") or {}
            concl_label = concl.get("kind", "Step")
            add_node({
                "id": sid,
                "layer": 3,
                "kind": "proof",
                "label": _truncate(f"Step {idx + 1}: {concl_label}", 28),
                "sub": _truncate(_short_source(step.get("rule", "")), 26),
                "detail": step.get("detail") or f"{step.get('rule')}: {concl}",
                "source_ref": step.get("source_ref"),
            })
            for ev in step.get("evidence") or []:
                ev_id = ev.get("id")
                if ev_id and ev_id in node_ids:
                    add_edge(ev_id, sid, "evidence", "proof")
            if prev_step_id is not None:
                add_edge(prev_step_id, sid, "then", "proof")
            prev_step_id = sid
        if prev_step_id is not None:
            if query_input is not None:
                add_edge(query_input, proof_steps[0]["id"], "query", "query")
            gate_outputs.append(prev_step_id)

    # Decline / Veto / Collision / Gap / Clarification gates
    veto = trace_payload.get("veto")
    if veto:
        add_node({
            "id": "gate_veto",
            "layer": 3,
            "kind": "warn",
            "label": _truncate(f"Veto: {veto['guard']}", 28),
            "sub": _truncate(veto["reason"], 26),
            "detail": f"[{veto['guard']}] {veto['reason']}",
        })
        if question_node_id is not None:
            add_edge(question_node_id, "gate_veto", "checked", "warn")
        for fid in (derived_ids or observed_ids)[:6]:
            add_edge(fid, "gate_veto", "", "warn")
        gate_outputs.append("gate_veto")

    collisions = trace_payload.get("collisions") or []
    for ci, col in enumerate(collisions[:4]):
        cid = f"gate_col_{ci}"
        key_text = ", ".join(str(x) for x in (col.get("key") or []))
        add_node({
            "id": cid,
            "layer": 3,
            "kind": "warn",
            "label": _truncate(f"Collision: {key_text}", 28),
            "sub": _truncate(f"{col.get('a_value')} vs {col.get('b_value')}", 26),
            "detail": f"Conflict on ({key_text}): {col.get('a')}={col.get('a_value')} vs {col.get('b')}={col.get('b_value')}",
        })
        for fjson in semantic_facts:
            if fjson.get("source") in (col.get("a"), col.get("b")):
                add_edge(fjson["id"], cid, "conflict", "warn")
        gate_outputs.append(cid)

    gaps = trace_payload.get("gaps") or []
    if gaps and not committed:
        add_node({
            "id": "gate_gaps",
            "layer": 3,
            "kind": "warn",
            "label": f"Reader Gaps ({len(gaps)})",
            "sub": _truncate(gaps[0], 26),
            "detail": "; ".join(gaps),
        })
        for sent in sentences:
            if any(f"sentence {sent['index']}:" in g for g in gaps):
                add_edge(f"s{sent['index']}", "gate_gaps", "gap", "warn")
        gate_outputs.append("gate_gaps")

    clarification = answer.get("clarification")
    if clarification and not clarification.get("selected"):
        add_node({
            "id": "gate_clarify",
            "layer": 3,
            "kind": "warn",
            "label": "Clarification Needed",
            "sub": f"{len(clarification.get('options') or [])} interpretations",
            "detail": clarification.get("prompt", "Ambiguous question interpretation"),
        })
        if question_node_id is not None:
            add_edge(question_node_id, "gate_clarify", "ambiguous", "warn")
        gate_outputs.append("gate_clarify")

    # Consumer gate when committed (or cleanly declined by consumer) without proof steps
    if not gate_outputs:
        consumer_name = (
            (ask_payload or {}).get("query", {}).get("consumer")
            if isinstance((ask_payload or {}).get("query"), dict)
            else None
        ) or (ask_payload["id"] if ask_payload else "answer-consumer")
        eval_count = len(result.log.entries)
        add_node({
            "id": "gate_consumer",
            "layer": 3,
            "kind": "proof" if committed else "warn",
            "label": _truncate(f"Eval: {_short_source(str(consumer_name))}", 28),
            "sub": _truncate(
                f"{eval_count} eval op(s)" if eval_count else answer.get("reason", "consumer check"),
                26,
            ),
            "detail": answer.get("reason") or f"Consumer {consumer_name}",
            "source_ref": ask_payload.get("source_ref") if ask_payload else None,
        })
        if query_input is not None:
            add_edge(query_input, "gate_consumer", "ask", "query")
        # Connect leaf facts (derived facts + observed facts not superseded into a derived fact)
        consumed_as_input = {e["from"] for e in edges if e["kind"] == "derive"}
        leaf_facts = [
            fid for fid in (*derived_ids, *observed_ids)
            if fid not in consumed_as_input
        ] or list(observed_ids)
        for fid in leaf_facts[:10]:
            add_edge(fid, "gate_consumer", "", "proof" if committed else "warn")
        gate_outputs.append("gate_consumer")

    # Layer 4: Final Verdict
    if committed:
        verdict_label = _truncate(f"COMMIT: {_format_verdict_value(answer)}", 28)
        verdict_sub = f"{len(semantic_facts)} facts · {len(gaps)} gaps"
        verdict_kind = "ok"
    else:
        verdict_label = "SAFE DECLINE"
        verdict_sub = _truncate(answer.get("reason") or "underdetermined", 26)
        verdict_kind = "warn"

    add_node({
        "id": "verdict",
        "layer": 4,
        "kind": verdict_kind,
        "label": verdict_label,
        "sub": verdict_sub,
        "detail": (
            f"Committed {answer.get('kind')} = {_format_verdict_value(answer)}. {answer.get('reason', '')}"
            if committed
            else f"Safe Decline ({answer.get('kind', 'decline')}): {answer.get('reason', '')}"
        ),
    })

    for gid in gate_outputs:
        add_edge(gid, "verdict", "passes" if committed else "blocks", "ok" if committed else "warn")

    return {
        "committed": committed,
        "nodes": nodes,
        "edges": edges,
    }


# ========================================================================== #
# VIEW 8: COUNTERFACTUAL NEAR-MISS INSPECTOR ("Why Didn't Rule X Match?")    #
# ========================================================================== #

def _explain_slot_failure(unit: Unit, token: MatchToken, reg: Registry) -> str:
    """Pinpoint the specific MatchToken gate that rejected ``unit``."""
    surf = unit.surface
    lemma = _lemma_of(unit)
    fold = unit.features.get("fold") or surf.casefold()
    senses = unit.senses()

    if token.lit_options and fold not in set(token.lit_options):
        expected = " / ".join(repr(opt) for opt in token.lit_options[:4])
        return f"Expected literal {expected}, saw {surf!r}."
    if token.common_noun_cat is not None and unit.sense() == "noun":
        if not reg.unit_in_category(unit, token.common_noun_cat):
            return f"Common noun {surf!r} (lemma {lemma!r}) is not in category `{token.common_noun_cat}`."
    if token.cat is not None and not reg.unit_in_category(unit, token.cat):
        cats = reg.word_categories.get(lemma) or reg.word_categories.get(fold) or ()
        cat_note = f" (member of {', '.join(cats[:4])})" if cats else " (no matching category)"
        return f"{surf!r} (lemma {lemma!r}) ∉ `{token.cat}`{cat_note}."
    if token.type is not None:
        if token.type == "number" and unit.features.get("value") is None:
            return f"Expected numeric token (`type: number`), saw {surf!r} ({'/'.join(senses) or 'unknown'})."
        if token.type == "counted" and unit.features.get("value_kind") != "count":
            return f"Expected counted noun phrase (`type: counted`), saw {surf!r}."
        if token.type == "plural" and unit.features.get("number") != "plural":
            return f"Expected plural noun (`type: plural`), saw {surf!r} (number={unit.features.get('number') or 'unset'})."
        if token.type == "name" and unit.sense() != "name":
            return f"Expected proper name (`type: name`), saw {surf!r} ({'/'.join(senses) or 'unknown'})."
        if token.type == "entity" and unit.sense() not in ("name", "pronoun", "noun"):
            return f"Expected entity (`type: entity`), saw {surf!r} ({'/'.join(senses) or 'unknown'})."
        if token.type == "pronoun" and unit.sense() != "pronoun":
            return f"Expected pronoun (`type: pronoun`), saw {surf!r}."
    if token.finite_form and not is_finite_verb_form(fold, lemma, reg):
        return f"{surf!r} failed `finite_form: true` (not a finite inflection of {lemma!r})."
    if token.bare_form and not is_bare_verb_form(fold, lemma):
        return f"{surf!r} failed `bare_form: true` (expected bare infinitive {lemma!r})."
    if token.past_participle and not is_past_participle_form(fold, lemma, reg):
        return f"{surf!r} failed `past_participle: true`."
    if token.present_participle and (not fold.endswith("ing") or fold == lemma):
        return f"{surf!r} failed `present_participle: true`."
    if token.number and unit.features.get("number") != token.number:
        return f"{surf!r} has number={unit.features.get('number') or 'unset'}, expected `number: {token.number}`."
    if token.counted and unit.features.get("value_kind") != "count":
        return f"{surf!r} failed `counted: true` (value_kind={unit.features.get('value_kind')})."
    if token.uncounted and unit.features.get("value_kind") is not None:
        return f"{surf!r} failed `uncounted: true` (has numeric value {unit.features.get('value')})."
    if token.qualified and unit.features.get("qualifier") is None:
        return f"{surf!r} failed `qualified: true` (noun has no retained qualifier)."
    if token.qualifier_cat and not reg.word_in_category(unit.features.get("qualifier", ""), token.qualifier_cat):
        return f"Qualifier {unit.features.get('qualifier')!r} on {surf!r} ∉ `{token.qualifier_cat}`."
    if token.possessed and not unit.features.get("owner"):
        return f"{surf!r} failed `possessed: true` (no possessive owner)."
    return f"{surf!r} ({'/'.join(senses) or 'unknown'}) did not satisfy slot constraints."


def _explain_where_failure(
    pname: str,
    pbody: Any,
    slots: dict[str, Any],
    reg: Registry,
) -> str:
    """Produce a clear, human-readable diagnosis for a failing WherePredicate."""
    def slot_surf(name: str) -> str:
        val = slots.get(name)
        if isinstance(val, tuple):
            return " ".join(u.surface for u in val)
        return val.surface if isinstance(val, Unit) else "∅"

    if pname == "verb_roles_compatible" and isinstance(pbody, dict):
        vslot = pbody.get("verb", "verb")
        vunit = slots.get(vslot)
        vlemma = _lemma_of(vunit) if isinstance(vunit, Unit) else str(vslot)
        role_desc = ", ".join(
            f"{role}=[{', '.join(slot_surf(s) for s in (slist if isinstance(slist, list) else [slist]))}]"
            for role, slist in (pbody.get("roles") or {}).items()
        )
        return (
            f"FAILED `verb_roles_compatible`: verb {slot_surf(vslot)!r} (lemma `{vlemma}`) "
            f"declares incompatible selectional_roles for {role_desc}."
        )
    if pname == "category_requires_bound" and isinstance(pbody, dict):
        return (
            f"FAILED `category_requires_bound`: {slot_surf(pbody.get('slot', ''))!r} is in "
            f"`{pbody.get('cat')}`, so optional slot `{pbody.get('bound')}` MUST be bound."
        )
    if pname == "bound_requires_category" and isinstance(pbody, dict):
        return (
            f"FAILED `bound_requires_category`: because `{pbody.get('bound')}` bound "
            f"({slot_surf(pbody.get('bound', ''))!r}), `{pbody.get('slot')}` "
            f"({slot_surf(pbody.get('slot', ''))!r}) must belong to `{pbody.get('cat')}`."
        )
    if pname == "number_compatible" and isinstance(pbody, list):
        vals = ", ".join(
            f"{s}={slot_surf(s)!r} ({slots[s].features.get('number') or 'neutral'})"
            for s in pbody if isinstance(slots.get(s), Unit)
        )
        return f"FAILED `number_compatible`: grammatical number conflict between {vals}."
    if pname == "smaller_unit" and isinstance(pbody, list) and len(pbody) == 2:
        return (
            f"FAILED `smaller_unit`: {slot_surf(pbody[0])!r} is NOT strictly smaller than "
            f"{slot_surf(pbody[1])!r} under pack unit conversions."
        )
    if pname in ("distinct", "distinct_measure") and isinstance(pbody, list):
        vals = ", ".join(f"{s}={slot_surf(s)!r}" for s in pbody)
        return f"FAILED `{pname}`: slots must refer to distinct items ({vals})."
    if pname == "slot_not_category" and isinstance(pbody, dict):
        return (
            f"FAILED `slot_not_category`: {slot_surf(pbody.get('slot', ''))!r} belongs to "
            f"excluded category `{pbody.get('cat')}`."
        )
    return f"FAILED `{_predicate_detail(pname, pbody)}` on bound slots."


def _token_unit_matches(unit: Unit, tok: MatchToken, reg: Registry) -> bool:
    """Match one single-unit MatchToken (literal, typed, or category-gated)."""
    if tok.lit_options:
        fold = unit.features.get("fold") or unit.surface.casefold()
        return fold in set(tok.lit_options)
    if tok.type is not None or tok.cat is not None:
        return _slot_ok(unit, tok, reg)
    return False


def _audit_rule_on_reading(
    explore_index: ExploreIndex,
    rule: PatternRule | AskRule,
    reading: Reading,
    result: Result,
    *,
    ask_form: str | None = None,
    require_structural_min: bool = False,
) -> dict[str, Any] | None:
    """Audit one rule against one Reading and return a NearMissReport (or None if skipped)."""
    reg = explore_index.project.registry
    scope = "question" if isinstance(rule, AskRule) else (
        "sentence" if "sentence" in rule.match else next(iter(rule.match))
    )
    seq = rule.match.get(scope)
    if not seq or isinstance(seq[0], list):
        return None

    # Fast literal prefilter for auto-discovery mode (never skips explicit rule_id)
    sentence_folds = {u.features.get("fold") for u in reading.units}
    required_lits = [t for t in seq if t.lit is not None]
    missing_lits = [t for t in required_lits if not (set(t.lit_options) & sentence_folds)]
    if require_structural_min and missing_lits:
        return None

    nodes, tokens_by_id, arcs, _conclusions, _ = _extract_rule_nodes_and_arcs(
        explore_index, rule, ask_form=ask_form
    )
    node_by_slot = {n["slot"]: n for n in nodes if n["slot"]}
    rule_src = _source(explore_index.rule_source(rule))

    # Phase B check: did match_all() succeed structurally?
    with trace_pattern_positions():
        matches = match_all(
            reading,
            seq,
            reg,
            overlapping=getattr(rule, "overlapping", False),
            sentence_initial=getattr(rule, "sentence_initial", False),
        )

    if matches:
        # Evaluate the best (longest consumed) structural match across EVERY guard individually
        best_match = max(matches, key=lambda m: len(m.consumed))
        best_match.rule = rule  # type: ignore[assignment]
        bp_map = _map_match_to_nodes(nodes, tokens_by_id, best_match)
        checks: list[dict[str, Any]] = []
        for n in nodes:
            if not n["slot"]:
                continue
            entry = bp_map.get(n["id"])
            if entry and not entry.get("skipped"):
                checks.append({
                    "ok": True,
                    "gate": f"slot {n['label']}",
                    "bound": entry["text"],
                    "detail": f"Matched `{n['schema']}` ({entry['gloss']}).",
                    "target_id": n["id"],
                    "source_ref": n["source"],
                })

        effective_slots = project_references(
            construction_references(rule, best_match.slots),
            best_match.slots,
            reg,
            sentence_index=reading.sentence_index,
        )
        fail_target: str | None = None
        fail_reason: str | None = None
        status = "already_matched"

        if effective_slots is None:
            status = "blocked_reference"
            fail_reason = "Rule `references:` projection could not resolve required anaphoric link."
            checks.append({
                "ok": False,
                "gate": "references",
                "bound": ", ".join(f"{k}→{v}" for k, v in getattr(rule, "references", {}).items()),
                "detail": fail_reason,
                "target_id": None,
                "source_ref": rule_src,
            })
        else:
            # Non-short-circuiting audit of EVERY WherePredicate using the ONE runtime _check_where()!
            failed_where = 0
            for p_idx, pred in enumerate(rule.where):
                arc = arcs[p_idx] if p_idx < len(arcs) else None
                dumped = pred.model_dump(exclude_none=True)
                pname, pbody = next(iter(dumped.items()))
                single_rule = SimpleNamespace(match=rule.match, where=[pred])
                passed = _check_where(single_rule, effective_slots, reading, reg)  # type: ignore[arg-type]
                bound_desc = ", ".join(
                    f"{s}={( ' '.join(u.surface for u in effective_slots[s]) if isinstance(effective_slots[s], tuple) else effective_slots[s].surface )}"
                    for s in (arc["slots"] if arc else [])
                    if s in effective_slots
                ) or pname
                aid = f"where_{p_idx}"
                if passed:
                    checks.append({
                        "ok": True,
                        "gate": f"where: {pname}",
                        "bound": bound_desc,
                        "detail": f"Passed `{_predicate_detail(pname, pbody)}`.",
                        "target_id": aid,
                        "source_ref": arc["source"] if arc else rule_src,
                    })
                else:
                    failed_where += 1
                    reason = _explain_where_failure(pname, pbody, effective_slots, reg)
                    if fail_target is None:
                        fail_target = aid
                        fail_reason = reason
                        # Flag participant slot pills softly so the Blueprint highlights them too
                        for sname in (arc["slots"] if arc else []):
                            if sname in node_by_slot and node_by_slot[sname]["id"] in bp_map:
                                bp_map[node_by_slot[sname]["id"]]["warn"] = True
                    checks.append({
                        "ok": False,
                        "gate": f"where: {pname}",
                        "bound": bound_desc,
                        "detail": reason,
                        "target_id": aid,
                        "source_ref": arc["source"] if arc else rule_src,
                    })

            if failed_where:
                status = "blocked_where"
            else:
                # Check rate object and sub-sense consistency
                if isinstance(rule, PatternRule) and rule.object_from_rate and not _licensed_object(
                    rule.object_from_rate, effective_slots, reading, reg, result.document, result.log
                ):
                    status = "blocked_rate_object"
                    fail_reason = "Omitted object not uniquely licensed by a discourse activity rate (`object_from_rate`)."
                    checks.append({
                        "ok": False,
                        "gate": "object_from_rate",
                        "bound": str(rule.object_from_rate),
                        "detail": fail_reason,
                        "target_id": None,
                        "source_ref": rule_src,
                    })
                elif _consistent_sub_senses(rule, effective_slots, reg) is None:
                    status = "blocked_sub_sense"
                    fail_reason = "Incompatible lexical `#sub_sense` constraints across matched slots (`_consistent_sub_senses`)."
                    checks.append({
                        "ok": False,
                        "gate": "sub_sense_consistency",
                        "bound": ", ".join(effective_slots.keys()),
                        "detail": fail_reason,
                        "target_id": None,
                        "source_ref": rule_src,
                    })

        if require_structural_min and status == "already_matched":
            return None

        passed_count = sum(1 for c in checks if c["ok"])
        total_count = len(checks)
        failed_count = total_count - passed_count
        if status == "already_matched":
            verdict = f"Matched all {total_count} checks (check Span Chart for shadowing or emitted facts)"
        else:
            verdict = f"Blocked by {failed_count} gate{'s' if failed_count != 1 else ''} ({passed_count} / {total_count} checks passed)"

        return {
            "rule_id": rule.id,
            "ask_form": ask_form,
            "kind": "ask" if isinstance(rule, AskRule) else "pattern",
            "description": getattr(rule, "description", None),
            "status": status,
            "stage": "where" if status != "already_matched" else "matched",
            "verdict": verdict,
            "passed_count": passed_count,
            "total_count": total_count,
            "rank_score": (2, -failed_count, passed_count),
            "source_ref": rule_src,
            "checks": checks,
            "blueprint_specimen": {
                "id": f"nearmiss:{rule.id}:s{reading.sentence_index}",
                "source": "analysis",
                "ok": status == "already_matched",
                "status": "matched" if status == "already_matched" else "near_miss",
                "sentence_index": reading.sentence_index,
                "sentence": reading.text,
                "summary": f"From Analysis S{reading.sentence_index + 1} · {verdict}",
                "emitted": None,
                "map": bp_map,
                "fail_target": fail_target,
                "fail_reason": fail_reason or verdict,
            },
        }

    # Phase A: Structural slot/literal prefix audit across start positions
    units = reading.units
    req_tokens = [(idx, tok) for idx, tok in enumerate(seq) if tok.opt is None and not tok.context_role and not tok.lookahead]
    if not req_tokens:
        return None

    best_attempt: dict[str, Any] | None = None
    starts = [0] if getattr(rule, "sentence_initial", False) else list(range(len(units)))

    for begin in starts:
        ui = begin
        checks_a: list[dict[str, Any]] = []
        bp_map_a: dict[str, dict[str, Any]] = {}
        matched_req = 0
        fail_target_a: str | None = None
        fail_reason_a: str | None = None

        for ti, tok in enumerate(seq):
            if tok.context_role or tok.lookahead:
                continue
            if tok.opt is not None:
                opt_slots: dict[str, Unit] = {}
                opt_consumed: list[int] = []
                opt_tu: dict[tuple[int, ...], tuple[Unit, ...]] = {}
                end_opt = _try_match_at(
                    units, ui, tok.opt, reg, opt_slots, opt_consumed,
                    token_units=opt_tu, offset=0,
                )
                if end_opt is not None:
                    ui = end_opt
                    for sub_path, sub_units in opt_tu.items():
                        pk = _path_key((ti, *sub_path))
                        if pk in tokens_by_id:
                            bp_map_a[pk] = {
                                "skipped": False,
                                "text": " ".join(u.surface for u in sub_units),
                                "gloss": _unit_gloss(sub_units, tokens_by_id[pk]),
                                "uids": [u.uid for u in sub_units],
                            }
                else:
                    for sub_idx, _ in enumerate(tok.opt):
                        pk = _path_key((ti, sub_idx))
                        if pk in tokens_by_id:
                            bp_map_a[pk] = {
                                "skipped": True,
                                "text": "∅ bypassed",
                                "gloss": "opt omitted",
                                "uids": [],
                            }
                continue

            # Match single or multi-unit token via runtime matcher helper
            is_multi = bool(tok.span or tok.elapsed_time or tok.enumeration_cat)
            if not is_multi:
                while (
                    ui < len(units)
                    and units[ui].sense() in SKIPPABLE_SENSES
                    and not _token_unit_matches(units[ui], tok, reg)
                ):
                    ui += 1

            pk = _path_key((ti,))
            gate_name = f"slot {tok.slot}" if tok.slot else f"lit {'/'.join(tok.lit_options[:2])}"
            tok_src = next((n["source"] for n in nodes if n["id"] == pk), rule_src)

            if ui >= len(units):
                fail_target_a = pk
                fail_reason_a = f"Sentence ended before matching `{gate_name}`."
                bp_map_a[pk] = {"skipped": False, "text": "∅ end", "gloss": "missing!", "fail": True, "uids": []}
                checks_a.append({
                    "ok": False,
                    "gate": gate_name,
                    "bound": "∅ (end of sentence)",
                    "detail": fail_reason_a,
                    "target_id": pk,
                    "source_ref": tok_src,
                })
                break

            if is_multi:
                span_slots: dict[str, Any] = {}
                span_consumed: list[int] = []
                span_tu: dict[tuple[int, ...], tuple[Unit, ...]] = {}
                end_span = _try_match_at(
                    units, ui, [tok], reg, span_slots, span_consumed,
                    token_units=span_tu, offset=0,
                )
                if end_span is not None:
                    matched_req += 1
                    matched_units = span_tu.get((0,), tuple(units[ui:end_span]))
                    surf_str = " ".join(x.surface for x in matched_units)
                    bp_map_a[pk] = {
                        "skipped": False,
                        "text": surf_str,
                        "gloss": _unit_gloss(matched_units, tok),
                        "uids": [x.uid for x in matched_units],
                    }
                    checks_a.append({
                        "ok": True,
                        "gate": gate_name,
                        "bound": surf_str,
                        "detail": f"Matched span `{tok.slot}` ({len(matched_units)} unit(s)).",
                        "target_id": pk,
                        "source_ref": tok_src,
                    })
                    ui = end_span
                    continue
                u = units[ui]
                fail_target_a = pk
                fail_reason_a = f"Span token `{gate_name}` could not match starting at {u.surface!r}."
                bp_map_a[pk] = {"skipped": False, "text": u.surface, "gloss": "blocked ✗", "fail": True, "uids": [u.uid]}
                checks_a.append({
                    "ok": False,
                    "gate": gate_name,
                    "bound": u.surface,
                    "detail": fail_reason_a,
                    "target_id": pk,
                    "source_ref": tok_src,
                })
                break

            u = units[ui]
            if _token_unit_matches(u, tok, reg):
                matched_req += 1
                bp_map_a[pk] = {
                    "skipped": False,
                    "text": u.surface,
                    "gloss": _unit_gloss((u,), tok),
                    "uids": [u.uid],
                }
                checks_a.append({
                    "ok": True,
                    "gate": gate_name,
                    "bound": u.surface,
                    "detail": f"Matched `{tok.slot or tok.lit}` ({_unit_gloss((u,), tok)}).",
                    "target_id": pk,
                    "source_ref": tok_src,
                })
                ui += 1
            else:
                fail_target_a = pk
                fail_reason_a = _explain_slot_failure(u, tok, reg)
                bp_map_a[pk] = {
                    "skipped": False,
                    "text": u.surface,
                    "gloss": "blocked ✗",
                    "fail": True,
                    "uids": [u.uid],
                }
                checks_a.append({
                    "ok": False,
                    "gate": gate_name,
                    "bound": u.surface,
                    "detail": fail_reason_a,
                    "target_id": pk,
                    "source_ref": tok_src,
                })
                break

        if best_attempt is None or matched_req > best_attempt["matched_req"]:
            best_attempt = {
                "matched_req": matched_req,
                "total_req": len(req_tokens),
                "checks": checks_a,
                "map": bp_map_a,
                "fail_target": fail_target_a,
                "fail_reason": fail_reason_a,
            }

    if best_attempt is None:
        return None

    matched_req = best_attempt["matched_req"]
    total_req = best_attempt["total_req"]
    ratio = matched_req / max(1, total_req)
    if require_structural_min and (matched_req < 2 or ratio < 0.5):
        return None

    ended_early = bool(best_attempt["fail_reason"] and best_attempt["fail_reason"].startswith("Sentence ended"))
    verdict = f"Stopped at slot {matched_req + 1} of {total_req} ({matched_req} required tokens aligned)"
    return {
        "rule_id": rule.id,
        "ask_form": ask_form,
        "kind": "ask" if isinstance(rule, AskRule) else "pattern",
        "description": getattr(rule, "description", None),
        "status": "blocked_slot" if matched_req > 0 else "no_overlap",
        "stage": "slot",
        "verdict": verdict,
        "passed_count": matched_req,
        "total_count": total_req,
        "rank_score": (1, 0 if ended_early else 1, ratio, matched_req),
        "source_ref": rule_src,
        "checks": best_attempt["checks"],
        "blueprint_specimen": {
            "id": f"nearmiss:{rule.id}:s{reading.sentence_index}",
            "source": "analysis",
            "ok": False,
            "status": "near_miss",
            "sentence_index": reading.sentence_index,
            "sentence": reading.text,
            "summary": f"From Analysis S{reading.sentence_index + 1} · {verdict}",
            "emitted": None,
            "map": best_attempt["map"],
            "fail_target": best_attempt["fail_target"],
            "fail_reason": best_attempt["fail_reason"] or verdict,
        },
    }


def diagnose_near_misses(
    project: Project,
    text: str,
    *,
    sentence_index: int = 0,
    rule_id: str | None = None,
    ask_form: str | None = None,
    limit: int = 8,
    reference_year: int | None = None,
    explore_index: ExploreIndex | None = None,
) -> list[dict[str, Any]]:
    """Counterfactual near-miss audit for one sentence in ``text``.

    - If ``rule_id`` is given: audits that exact PatternRule or AskRule.
    - If ``rule_id`` is None: auto-discovers the closest non-matching rules
      (prioritizing Phase B 1-guard failures over Phase A slot failures).
    """
    reg = project.registry
    idx = explore_index or ExploreIndex(project)
    with trace_pattern_positions():
        result = solve(text, reg, reference_year=reference_year)

    readings = result.premises + ([result.question] if result.question else [])
    if not readings:
        return []
    reading = next((r for r in readings if r.sentence_index == sentence_index), readings[0])
    is_q = result.question is reading

    if rule_id is not None:
        identifier = rule_id.strip()
        if identifier not in idx.rules:
            raise UnknownExplorationTarget(f"No rule with id {identifier!r} in the loaded project.")
        rule = idx._rule_for_form(identifier, ask_form)
        report = _audit_rule_on_reading(
            idx, rule, reading, result, ask_form=ask_form, require_structural_min=False
        )
        if report is None:
            return []
        report.pop("rank_score", None)
        return [report]

    # Auto-discovery: exclude rules that already survived on this reading
    already_matched_ids: set[str] = set()
    if is_q:
        ask_hit = match_ask(reading, reg, store=result.store)
        if ask_hit is not None:
            already_matched_ids.add(ask_hit[0].id)
        candidates: list[tuple[PatternRule | AskRule, str | None]] = [
            (af, af.question_form if af.question_form != "default" else None)
            for af in reg.ask_forms
            if af.id not in already_matched_ids
        ]
    else:
        if result.document is not None:
            for res in result.document.rule_results.get(reading.sentence_index, []):
                already_matched_ids.add(res.match.rule.id)
        candidates = [
            (rule, None)
            for rule in reg.rules
            if rule.phase == "read"
            and rule.generation != "safety"
            and rule.id not in already_matched_ids
        ]

    found: list[dict[str, Any]] = []
    for cand_rule, cand_form in candidates:
        rep = _audit_rule_on_reading(
            idx, cand_rule, reading, result, ask_form=cand_form, require_structural_min=True
        )
        if rep is not None:
            found.append(rep)

    found.sort(key=lambda r: (r["rank_score"], r["rule_id"]), reverse=True)
    trimmed = found[: max(1, min(limit, 25))]
    for item in trimmed:
        item.pop("rank_score", None)
    return trimmed


# ========================================================================== #
# VIEW 10: INTERACTIVE WORD-SWAP PERTURBATION PROBE ("What If?")             #
# ========================================================================== #

def _splice_unit_text(reading: Reading, unit: Unit, replacement: str) -> str:
    """Re-render ``reading.text`` with only ``unit`` replaced by ``replacement``."""
    parts: list[str] = []
    target_indices = {w.index for w in unit.words}
    inserted = False
    for u in reading.units:
        for w in u.words:
            if w.index in target_indices:
                if not inserted:
                    lead = w.before if parts else ""
                    trail = unit.words[-1].after
                    # Preserve capitalization if the original started uppercase at sentence start
                    rep = replacement
                    if w.index == 0 and (w.source or w.surface)[:1].isupper() and rep[:1].islower():
                        rep = rep[0].upper() + rep[1:]
                    parts.append(lead + rep + trail)
                    inserted = True
                continue
            lead = w.before if parts else ""
            surf = w.source if w.source is not None else w.surface
            parts.append(lead + surf + w.after)
    return "".join(parts).strip()


def _replace_sentence_in_text(
    readings: list[Reading],
    target_sentence_index: int,
    new_sentence: str,
) -> str:
    pieces = [
        new_sentence if r.sentence_index == target_sentence_index else r.text
        for r in readings
    ]
    return " ".join(p.strip() for p in pieces if p.strip())


def _propose_pack_swaps(
    unit: Unit,
    reg: Registry,
    explore_index: ExploreIndex,
) -> list[tuple[str, str, str]]:
    """Generate up to 6 pack-driven linguistic contrast substitutions (zero word lists)."""
    surf = unit.surface
    fold = unit.features.get("fold") or surf.casefold()
    lemma = _lemma_of(unit)
    sense = unit.sense() or (unit.senses()[0] if unit.senses() else None)
    num = unit.features.get("number")
    is_counted = unit.features.get("value_kind") == "count" and unit.features.get("value") is not None
    count_prefix = ""
    if is_counted:
        val = unit.features["value"]
        vstr = str(int(val)) if isinstance(val, float) and val.is_integer() else str(val)
        count_prefix = f"{vstr} "

    proposals: list[tuple[str, str, str]] = []
    seen: set[str] = {fold, surf.casefold()}

    def add(word: str, strategy: str, note: str) -> None:
        cand = (count_prefix + word).strip() if (is_counted and not word[0].isdigit()) else word.strip()
        key = cand.casefold()
        if not cand or key in seen:
            return
        seen.add(key)
        proposals.append((cand, strategy, note))

    # Numeric token swap: test sign/scale boundary
    if unit.features.get("value") is not None and not is_counted:
        val = unit.features["value"]
        if isinstance(val, (int, float)) and val != 0:
            alt = int(val) + 1 if float(val).is_integer() else round(val + 1, 2)
            add(str(alt), "numeric_shift", "Numeric magnitude shift (+1)")
            if val != 1:
                add("1", "singular_num", "Unit value (1 — tests plural/singular agreement)")
        return proposals[:6]

    # Proper name swap: test common-noun animate vs inanimate container contrast
    if sense == "name":
        living = [w for w in explore_index.category_members_all.get("living_agent", ()) if w not in seen]
        if living:
            add(f"the {living[0]}", "animate_noun", f"Animate noun (`living_agent`: {living[0]})")
        containers = [
            w for w in explore_index.category_members_all.get("container", ())
            if w not in seen and not reg.word_in_category(w, "living_agent")
        ]
        if containers:
            add(f"the {containers[0]}", "inanimate_contrast", f"Inanimate container (`container`: {containers[0]})")
        return proposals[:6]

    direct_cats = list(reg.word_categories.get(lemma) or reg.word_categories.get(fold) or ())
    # Sort narrowest category first (fewest total members)
    direct_cats.sort(key=lambda c: len(explore_index.category_members_all.get(c, ())))

    # 1. Antonym / polarity flip (e.g. more <-> fewer)
    for cat in direct_cats:
        for anc in reg.cat_ancestors(cat):
            ant_cat = reg.category_antonyms.get(anc)
            if ant_cat:
                ant_members = [w for w in explore_index.category_members_all.get(ant_cat, ()) if w not in seen]
                if ant_members:
                    add(ant_members[0], "antonym_flip", f"Antonym category `{ant_cat}` (polarity flip)")
                    break
        if len(proposals) >= 1:
            break

    # 2. Inflection / grammatical number flip
    if sense == "noun":
        if num == "plural" and lemma != fold:
            add(lemma, "number_flip", "Singular form (tests plural agreement)")
        elif lemma in reg.singular_to_plural:
            pl = reg.singular_to_plural[lemma]
            if pl.casefold() != fold:
                add(pl, "number_flip", "Plural form (tests singular agreement)")
    elif sense == "verb":
        forms = sorted(explore_index.forms_by_lemma.get(("verb", lemma), ()))
        for f in forms:
            if f != fold:
                add(f, "inflection_flip", f"Alternate inflection of `{lemma}` (tests finite/bare/number)")
                break

    # 3. Same narrowest-category sibling
    if direct_cats:
        narrow = direct_cats[0]
        siblings = [
            w for w in explore_index.category_members_all.get(narrow, ())
            if w != lemma and w != fold and w not in seen
        ]
        if siblings:
            sib = siblings[0]
            if sense == "noun" and num == "plural" and sib in reg.singular_to_plural:
                sib = reg.singular_to_plural[sib]
            add(sib, "same_category", f"Same category sibling (`{narrow}`)")

    # 4. Disjoint-category contrast
    all_anc = [anc for c in direct_cats for anc in reg.cat_ancestors(c)]
    for anc in all_anc:
        for disj in reg.category_disjoint.get(anc, ()):
            d_members = [
                w for w in explore_index.category_members_all.get(disj, ())
                if w not in seen and not reg.word_in_category(w, anc)
            ]
            if d_members:
                dw = d_members[0]
                if sense == "noun" and num == "plural" and dw in reg.singular_to_plural:
                    dw = reg.singular_to_plural[dw]
                add(dw, "disjoint_contrast", f"Disjoint category `{disj}` (⊥ `{anc}`)")
                break
        if any(s == "disjoint_contrast" for _, s, _ in proposals):
            break

    # 5. Sibling-category contrast under same root sense (e.g. duration_measure or age_comparative)
    if sense:
        root_children = explore_index.category_children.get(sense, ())
        my_set = set(all_anc)
        for sib_cat in root_children:
            if sib_cat in my_set:
                continue
            members = [
                w for w in explore_index.category_members_all.get(sib_cat, ())
                if w not in seen and (not direct_cats or not reg.word_in_category(w, direct_cats[0]))
            ]
            if members:
                sw = members[0]
                if sense == "noun" and num == "plural" and sw in reg.singular_to_plural:
                    sw = reg.singular_to_plural[sw]
                add(sw, "branch_contrast", f"Contrasting `{sense}` branch (`{sib_cat}`)")
                break

    return proposals[:6]


def _summarize_solve_for_perturb(result: Result, sentence_index: int, reg: Registry) -> dict[str, Any]:
    winning_rules: list[str] = []
    if result.document is not None:
        res_list = result.document.rule_results.get(sentence_index, [])
        ordinary = [r for r in res_list if r.match.rule.generation != "safety"]
        winning_rules = sorted({
            r.match.rule.id
            for r in ordinary
            if not any(o is not r and subsumes(o.match, r.match, reg) for o in ordinary)
        })
    ask_hit = match_ask(result.question, reg, store=result.store) if result.question is not None else None
    sent_facts = [
        f"{type(f).__name__}({f.provenance.source})"
        for f in result.store.facts
        if f.provenance.sentence == sentence_index
    ]
    return {
        "winning_rules": winning_rules,
        "ask_id": ask_hit[0].id if ask_hit is not None else None,
        "committed": bool(result.answer.committed),
        "answer_value": result.answer.exact_value or result.answer.value,
        "answer_reason": result.answer.reason,
        "veto": f"[{result.veto.guard}] {result.veto.reason}" if result.veto else None,
        "fact_count": len(result.store.facts),
        "sentence_facts": sent_facts,
        "deficiencies": result.deficiencies()[:3],
    }


def perturb_sentence(
    project: Project,
    text: str,
    *,
    sentence_index: int = 0,
    unit_uid: int,
    custom_words: list[str] | None = None,
    reference_year: int | None = None,
    explore_index: ExploreIndex | None = None,
) -> dict[str, Any]:
    """Perturb one token in an analyzed sentence via pack-driven + custom swaps."""
    reg = project.registry
    idx = explore_index or ExploreIndex(project)
    base_result = solve(text, reg, reference_year=reference_year)
    readings = base_result.premises + ([base_result.question] if base_result.question else [])
    target_reading = next((r for r in readings if r.sentence_index == sentence_index), None)
    if target_reading is None:
        raise ValueError(f"Sentence index {sentence_index} not found in analyzed text.")
    target_unit = next((u for u in target_reading.units if u.uid == unit_uid), None)
    if target_unit is None:
        raise ValueError(f"Unit uid {unit_uid} not found in sentence {sentence_index}.")

    base_summary = _summarize_solve_for_perturb(base_result, sentence_index, reg)
    lemma = _lemma_of(target_unit)
    unit_cats = list(reg.word_categories.get(lemma) or reg.word_categories.get(target_unit.surface.casefold()) or ())

    candidates: list[tuple[str, str, str]] = [
        (target_unit.surface, "baseline", f"Original ({'/'.join(target_unit.senses()) or 'token'})"),
    ]
    seen_words: set[str] = {target_unit.surface.casefold()}
    for cw in (custom_words or [])[:4]:
        clean = cw.strip()
        if clean and clean.casefold() not in seen_words:
            seen_words.add(clean.casefold())
            candidates.append((clean, "custom", "Custom user substitution"))
    for word_rep, strategy, note in _propose_pack_swaps(target_unit, reg, idx):
        if word_rep.casefold() not in seen_words:
            seen_words.add(word_rep.casefold())
            candidates.append((word_rep, strategy, note))

    cases: list[dict[str, Any]] = []
    for word_rep, strategy, note in candidates:
        if strategy == "baseline":
            variant_text = text
            summary = base_summary
            outcome = "same"
            gate_detail = (
                f"Matched: {', '.join(summary['winning_rules'] or ([summary['ask_id']] if summary['ask_id'] else ['fold']))}"
            )
            sub_detail = (
                f"COMMIT: {summary['answer_value']}" if summary["committed"]
                else (summary["veto"] or summary["answer_reason"])
            )
        else:
            new_sent = _splice_unit_text(target_reading, target_unit, word_rep)
            variant_text = _replace_sentence_in_text(readings, sentence_index, new_sent)
            var_result = solve(variant_text, reg, reference_year=reference_year)
            summary = _summarize_solve_for_perturb(var_result, sentence_index, reg)

            same_rules = summary["winning_rules"] == base_summary["winning_rules"] and summary["ask_id"] == base_summary["ask_id"]
            if (base_summary["committed"] and not summary["committed"]) or (
                base_summary["winning_rules"] and not summary["winning_rules"] and not target_reading is base_result.question
            ):
                outcome = "decline"
            elif same_rules and summary["answer_value"] == base_summary["answer_value"]:
                outcome = "same"
            else:
                outcome = "shift"

            if outcome == "decline":
                gate_detail = summary["veto"] or (
                    summary["deficiencies"][0] if summary["deficiencies"]
                    else "Rule dropped — Safe Decline"
                )
                sub_detail = summary["answer_reason"]
            else:
                rules_now = summary["winning_rules"] or ([summary["ask_id"]] if summary["ask_id"] else ["fold"])
                gate_detail = f"Rules: {', '.join(rules_now)}"
                if summary["committed"]:
                    sub_detail = f"COMMIT: {summary['answer_value']}" + (
                        f" (was {base_summary['answer_value']})"
                        if summary["answer_value"] != base_summary["answer_value"]
                        else ""
                    )
                else:
                    sub_detail = summary["answer_reason"]

        cases.append({
            "word": word_rep,
            "strategy": strategy,
            "category_note": note,
            "outcome": outcome,
            "variant_text": variant_text,
            "gate_detail": gate_detail,
            "detail": sub_detail,
            "winning_rules": summary["winning_rules"],
            "committed": summary["committed"],
            "answer_value": summary["answer_value"],
        })

    return {
        "sentence_index": sentence_index,
        "sentence": target_reading.text,
        "token": {
            "uid": target_unit.uid,
            "surface": target_unit.surface,
            "lemma": lemma,
            "senses": target_unit.senses(),
            "categories": unit_cats[:8],
        },
        "cases": cases,
    }
