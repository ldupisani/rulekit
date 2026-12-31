"""Authoring-only replay of finite, reviewed compositions, independent of the sample."""

from collections import Counter

from pydantic import Field

from ..data.schemas import StrictModel
from ..kernel.engine import solve
from .ask_generation import _json_value
from .ask_verification import LocalSource
from .diversity import source_ids
from .fillers import GenerationError
from .scenario import _unresolved_reason
from .reviews import review_replay


class DeclineControl(StrictModel):
    """A checked refusal for one document. Never a supplier or an answer approval."""

    ask: str
    form: str
    sources: list[str] = Field(min_length=1)
    text: str = Field(min_length=1)
    query: dict
    local: list[LocalSource]
    reason: str = Field(min_length=1)
    unresolved: list[str]
    basis: str = Field(min_length=1)

    def replay(self, registry):
        result = solve(self.text, registry, retain_ask=True, tracing=False)
        hit = result.matched_ask(registry)
        if not hit or (hit[0].id, hit[0].question_form) != (self.ask, self.form):
            return "Decline reader changed"
        if (result.answer.committed or result.answer.clarification or result.answer.reason != self.reason
                or result.store.collisions or result.store.quarantined):
            return "Decline outcome changed"
        if (_json_value(hit[1]) != self.query
                or result.question_status()["unresolved_references"] != self.unresolved
                or len(result.deficiencies()) != len(self.unresolved)):
            return "Decline query or unresolved references changed"
        frame = result.question_frame
        actual = [c.record(frame.source) for c in frame.clauses] if frame else []
        if len(actual) != len(self.local) or any(
            any(record[k] != getattr(expected, k) for k in ("reader", "kind", "role", "status", "text"))
            for record, expected in zip(actual, self.local, strict=True)
        ):
            return "Decline question evidence changed"
        if solve(self.text, registry.without_ask(self.ask), tracing=False).answer.committed:
            return "Another reader answers the declined document"
        return None


def _declines(project, ask_id):
    path = project.root / "generation" / "composition-declines.jsonl"
    controls = {}
    if path.exists():
        for line in path.read_text().splitlines():
            control = DeclineControl.model_validate_json(line)
            if ask_id is not None and control.ask != ask_id:
                continue
            key = control.ask, control.form, tuple(control.sources), control.text
            if key in controls:
                raise ValueError(f"Duplicate decline control for {control.text}")
            controls[key] = control
    return controls


def collect_questions(row, parts, questions):
    """A question may be supplied by multiple paths. Only identical evidence can merge."""
    entry = row.setdefault("_inputs", {}).setdefault(source_ids(parts), dict(texts=set(), errors=[]))
    try:
        for question in questions:
            entry["texts"].add(" ".join([*(p["sentence"] for p in parts), question]))
    except GenerationError as exc:
        entry["errors"].append(str(exc))


def _outcome(index, controls, key, operation=None):
    ask, form, ids, text = key
    status, approval = index.inspect(ask, form, text, ids, operation=operation)
    control = controls.pop(key, None)
    if control:
        issue = "Conflicting judgments" if approval else control.replay(index.project.registry)
        if issue:
            return dict(status="unresolved", reason=issue)
        return dict(status="verified_decline", proof_status="verified_decline",
                    reason=control.reason, basis=control.basis,
                    query=control.query, unresolved_references=control.unresolved)
    if status == "unresolved":
        replay = review_replay(index.project, approval)
        issue = replay.get("proof_status")
        return dict(status=status, review=approval["id"], proof_status=issue,
                    reason=replay["detail"] if issue else "Independent judgment no longer passes replay")
    if status == "verified":
        scenario = approval["ask_scenario"]
        check = scenario["verification"]
        proof = scenario["answer"].get("proof")
        return dict(status=status, review=approval["id"], basis=check["source"],
                    proof_status="complete" if proof else "awaiting_proof",
                    proof_steps=proof if proof and "facts" in proof[0] else None,
                    expected=check["expected"], exact=check.get("expected_exact"),
                    structured=check.get("expected_structured"), query=scenario["query"],
                    assumptions=check["expected_assumptions"], proof=bool(proof),
                    controls=check["removals"], alternatives=check["alternatives"])
    # New inputs require an independent judgment even if the reader commits.
    reg = index.project.registry
    result = solve(text, reg, tracing=True, retain_ask=True)
    if reason := _unresolved_reason(result):
        return dict(status="unresolved", reason=reason,
                    unresolved_references=result.question_status()["unresolved_references"])
    hit = result.matched_ask(reg)
    if operation and result.answer.committed and result.answer.calculation_operation != operation:
        return dict(status="unresolved", reason="A different mathematical operation answered")
    if (not hit or (hit[0].id, hit[0].question_form) != (ask, form)
            or result.deficiencies() or not result.answer.committed):
        return dict(status="unresolved", reason=result.answer.reason or "Missing or competing reader")
    return dict(status=status)


def verify_combinations(index, rows, ask_id):
    controls = _declines(index.project, ask_id)
    for row in rows:
        groups = []
        untried = set(row["untried_sources"])
        for ids, inputs in row.pop("_inputs", {}).items():
            docs = [dict(text=text, **_outcome(index, controls, (row["ask"], row["form"], ids, text),
                                              row.get("operation")))
                    for text in sorted(inputs["texts"])]
            errors = inputs["errors"]
            states = {d["status"] for d in docs}
            if errors or not docs or "unresolved" in states:
                status = "unresolved"
            elif "unexplored_inputs" in states:
                status = "unexplored_inputs"
            elif "awaiting_verification" in states:
                status = "awaiting_verification"
            elif "verified" in states:
                status = "verified"
            else:
                status = "verified_decline"
            groups.append(dict(sources=ids, sampled=ids not in untried, status=status,
                               documents=docs, errors=errors))
        row["verification"] = dict(
            groups=groups, combinations=dict(Counter(g["status"] for g in groups)),
            documents=dict(Counter(d["status"] for g in groups for d in g["documents"])),
        )
    if controls:
        raise ValueError(f"{len(controls)} decline controls lost their exact suppliers or question, "
                         f"including {next(iter(controls.values())).text}")


def audit_summary(rows):
    groups = [g for row in rows for g in row["verification"]["groups"]]
    documents = [doc for group in groups for doc in group["documents"]]
    return dict(
        combinations=len(groups), documents=len(documents),
        by_combination=dict(Counter(g["status"] for g in groups)),
        by_document=dict(Counter(d["status"] for d in documents)),
        outside_sample=dict(Counter(g["status"] for g in groups if not g["sampled"])),
        reference_declines=sum(bool(d.get("unresolved_references")) for d in documents),
        proof_statuses=dict(Counter(d["proof_status"] for d in documents if d.get("proof_status"))),
        with_proof=sum(bool(d.get("proof")) for d in documents),
    )


def audit_failures(rows):
    for row in rows:
        label = f'{row["ask"]} {row["form"]}'
        groups = row["verification"]["groups"]
        if (row["truncated"] or not groups
                or {tuple(g["sources"]) for g in groups} != {tuple(ids) for ids in row["eligible_sources"]}):
            yield f"{label} incomplete supplier enumeration"
        for group in groups:
            if group["status"] not in {"verified", "verified_decline"}:
                problems = [*group["errors"], *(d["text"] for d in group["documents"]
                            if d["status"] not in {"verified", "verified_decline"})]
                yield f'{label} {group["status"]} for {group["sources"]} · {", ".join(problems)}'
