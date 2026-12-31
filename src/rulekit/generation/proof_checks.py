"""Authoring checks on the ordinary reader's proof, independent of the expected value."""

from ..kernel.model import BatchEvidence, Quantity
from ..kernel.projection_proof import clause_fields


PROOF_MESSAGES = {
    "awaiting_proof": "the verified answer awaits a reviewed proof",
    "incomplete": "the proof has incomplete evidence or scope",
    "changed": "the reviewed proof changed",
}


def requires_projection(query, facts):
    """A holding with a price and a dimension have different evidence contracts."""
    consumer = query.get("consumer")
    if consumer in {"adjusted-unit-rate", "nested-content-share"}:
        return True
    return (consumer == "quantity-projection" and query.get("mode") == "savings"
            and any(isinstance(f, BatchEvidence) and f.kind == "projected-pay" for f in facts))


def proof_record(answer):
    """Preserve the original calculation format, extending quantitative projections by fact."""
    from .ask_generation import _json_value

    proof = answer.proof
    if not proof:
        return None
    records = []
    for step in proof.steps:
        item = dict(rule=step.rule, kind=step.conclusion.kind,
                    conclusion=_json_value(dict(step.conclusion.fields)),
                    sources=[f.provenance.sentence for f in step.evidence])
        if proof.query.kind == "quantitative-projection":
            if not records:
                item["query"] = _json_value(dict(proof.query.fields))
            item["facts"] = [
                dict(source=f.provenance.source, sentence=f.provenance.sentence,
                     position=getattr(f, "position", None), type=type(f).__name__,
                     kind=getattr(f, "kind", None), assumption=f.provenance.assumption)
                for f in step.evidence
            ]
        records.append(item)
    return records


def covers_premises(steps, count):
    """Every linked occurrence must contribute, including equal-valued occurrences."""
    if not isinstance(steps, list) or not steps:
        return False
    cited = set()
    for step in steps:
        if not isinstance(step, dict) or not isinstance(step.get("sources"), list):
            return False
        if any(type(i) is not int for i in step["sources"]):
            return False
        cited.update(step["sources"])
    return set(range(count)) <= cited


def _complete_projection(result, scenario):
    proof = result.answer.proof
    if not proof or not proof.steps or proof.query.kind != "quantitative-projection":
        return False
    query = dict(proof.query.fields)
    if (query.get("ask") != scenario["target_ask"]
            or query.get("question") != result.question.sentence_index
            or query.get("consumer") != scenario["query"].get("consumer")):
        return False
    facts = [f for f in result.store.facts if isinstance(f, (BatchEvidence, Quantity))]
    cited = [f for step in proof.steps for f in step.evidence]
    if (not facts or any(f.provenance.assumption for f in cited)
            or set(map(id, facts)) != set(map(id, cited))):
        return False
    fields = [dict(step.conclusion.fields) for step in proof.steps]
    if fields[-1].get("value") != result.value or fields[-1].get("value_exact") != result.answer.exact_value:
        return False
    frame = result.question_frame
    linked = [f for f in fields if "clause" in f]
    clauses = frame.clauses if frame else ()
    if len(linked) != len(clauses) or any(
        not clause_fields(clause).items() <= recorded.items()
        for clause, recorded in zip(clauses, linked, strict=True)
    ):
        return False
    return {f["assumption"] for f in fields if f.get("assumption")} == {
        a.id for a in result.answer.assumptions
    }


def proof_issue(result, scenario):
    """Classify missing, partial and changed proofs separately from answer regressions."""
    stored = (scenario.get("answer") or {}).get("proof")
    if not result.answer.committed:
        if stored is not None and proof_record(result.answer) != stored:
            return "changed"
        return None
    required = requires_projection(scenario.get("query") or {}, result.store.facts)
    if required and not _complete_projection(result, scenario):
        return "incomplete"
    if stored is None:
        if required and scenario.get("verification"):
            return "awaiting_proof"
        return None
    links = scenario.get("premise_review_ids") or []
    if not covers_premises(stored, len(links) if all(links) else 0):
        return "incomplete"
    live = proof_record(result.answer)
    if required:
        if not stored[0].get("query") or len(stored) < len(live):
            return "incomplete"
        for saved, current in zip(stored, live):
            if (not isinstance(saved.get("facts"), list) or not saved["facts"]
                    or not isinstance(saved.get("conclusion"), dict)):
                return "incomplete"
            if saved.get("rule") == current["rule"] and (
                len(saved["facts"]) < len(current["facts"])
                or not current["conclusion"].keys() <= saved["conclusion"].keys()
            ):
                return "incomplete"
    if live != stored:
        return "changed"
    return None
