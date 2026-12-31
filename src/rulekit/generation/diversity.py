"""Per-form authoring measurements. Never used to infer an answer."""

from collections import Counter, defaultdict
from fractions import Fraction
import json

SEEDS = (17, 29, 43)
QUESTION_DRAWS = 8


def identity(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def source_ids(parts):
    return tuple(p["validated_review_id"] for p in parts)


def evidence(parts):
    """Use the reader's typed facts. Keep roles and source order, omit rendering positions."""
    def semantic(fact, events):
        fields = fact["fields"]
        if fact["type"] == "Declaration":
            return {"kind": fields["kind"], **dict(fields["fields"])}
        values = {k: v for k, v in fields.items() if k != "position"}
        # Preserve the links between predicates and their times, even
        # when wording moves a predicate to a different token position.
        if fact["type"] in {"VerbalRelation", "EventTime"} and fields.get("event"):
            values["event"] = events.setdefault(fields["event"], len(events))
        return values

    # A contextual declaration carries its antecedents in the saved reading.
    # Count each declaration at its own position only.
    result = []
    for part in parts:
        events = {}
        index = len(part.get("context_before") or ())
        result.append([(f["type"], semantic(f, events), f.get("scope")) for f in part["facts"]
                       if f["type"] != "Declaration" or f["sentence"] == index])
    return result


def _local_inputs(clause):
    """Use the resolved clause, including borrowed roles, without spelling or token offsets."""
    values = {k: clause.get(k) for k in ("reader", "kind", "role", "status", "fields")}
    for source in ("bindings", "borrowed"):
        values[source] = {k: v["references"] for k, v in clause.get(source, {}).items()
                          if v.get("references")}
    return values


def axes(sample):
    facts = evidence(sample.premises)
    fields = [f for step in facts for _, f, _ in step]
    fields.append(sample.query)
    clauses = [_local_inputs(c) for c in (sample.question_frame or {}).get("clauses", [])]
    for clause in clauses:
        fields.extend((clause["fields"] or {}, clause["bindings"], clause["borrowed"]))
    result = sample.answer
    inputs = [sample.query, clauses]
    values = dict(
        documents=sample.text, source_sets=source_ids(sample.premises),
        bindings=facts, question_inputs=inputs, combined_inputs=[facts, inputs],
        questions=sample.question,
        answers=[result.get(k) for k in ("kind", "value", "exact_value", "structured")],
        reasoning=[sample.consumer, [p["target_rule"] for p in sample.premises],
                   [s["rule"] for s in result.get("proof") or ()],
                   [a["id"] for a in result.get("assumptions", ())]],
    )
    # Measure scalar operands in their roles. Never extract digits from prose,
    # labels, formulas, proof steps or a rendered answer.
    quantities = []
    for index, field in enumerate(fields):
        for key, raw in sorted(field.items()):
            if not isinstance(raw, (str, int, float)) or isinstance(raw, bool):
                continue
            try:
                amount = Fraction(str(raw))
            except (ValueError, ZeroDivisionError):
                continue
            quantities.append((index, key, str(amount)))
    if quantities:
        values["quantities"] = quantities
    for name, keys in {
        "participants": ("actor", "owner", "entity", "entity_ref", "subject", "recipient", "person"),
        "times": ("marker", "day", "time", "elapsed", "period", "date", "deadline", "duration", "start", "end"),
        "places": ("site", "place", "location", "destination", "origin"),
    }.items():
        coordinates = [(i, k, f[k]) for i, f in enumerate(fields) for k in keys if f.get(k) not in (None, "")]
        if coordinates:
            values[name] = coordinates
    return values


class Diversity:
    """One request, one form. Track unsuccessful attempts separately from accepted examples."""

    def __init__(self, *, required=None, draw=None):
        if draw is not None and not 0 <= draw < QUESTION_DRAWS:
            raise ValueError("Question draw is outside the generation budget")
        self.required = tuple(required) if required is not None else None
        self.draw = draw
        self.question_draw = 0
        self.seen = defaultdict(set)
        self.attempted = set()
        self.rejections = []

    def choose_question(self, render):
        """Try unused question inputs before alternative spellings, then allow a repeat."""
        count = self.draw + 1 if self.draw is not None else QUESTION_DRAWS
        best = None
        for index in range(count):
            question, slots, inputs = render()
            if self.draw is not None and index < self.draw:
                continue
            score = (identity(inputs) in self.seen["draws"], identity(question) in self.seen["questions"])
            if best is None or score < best[0]:
                best = score, question, slots, inputs, index
            if not any(score):
                break
        _, question, slots, self.inputs, self.question_draw = best
        return question, slots

    def attempt(self, parts):
        self.attempted.add(source_ids(parts))

    def reject(self, parts, reason):
        self.rejections.append(dict(sources=source_ids(parts), reason=str(reason)[:350]))

    def record(self, sample):
        self.seen["draws"].add(identity(self.inputs))
        for name, value in axes(sample).items():
            self.seen[name].add(identity(value))

    def report(self, row):
        for name in ("documents", "source_sets", "bindings", "question_inputs", "combined_inputs",
                     "questions", "quantities", "participants", "times", "places", "answers", "reasoning"):
            row["distinct_" + name] = len(self.seen[name])
        row["attempted_combinations"] = len(self.attempted)
        row["rejections"] = self.rejections
        available = {tuple(ids) for ids in row["eligible_sources"]}
        row["untried_sources"] = sorted(available - self.attempted)
        row["untried_combinations"] = len(row["untried_sources"])
        row["diversity_status"] = _status(row, len(available))


def _status(row, available):
    if row["truncated"] or any(t["readiness"] == "search_limited" for t in row["trials"]):
        return "bounded_search"
    if not row["distinct_documents"]:
        return "no_answerable_sample"
    if len(row["trials"]) < 2:
        return "single_trial"
    if row["distinct_combined_inputs"] > 1:
        return "varied_evidence" if row["distinct_bindings"] > 1 else "varied_question_only"
    if row["distinct_documents"] > 1:
        return "wording_only"
    if row.get("fixed_inputs"):
        return "fixed_plan"
    if row["untried_combinations"]:
        return "untried_suppliers"
    if available < 2:
        return "single_reviewed_combination"
    return "rejected_alternatives" if row["rejections"] else "repeated_inputs"


def summary(rows):
    trials = [trial for row in rows for trial in row["trials"]]
    answered = [trial for trial in trials if trial["answered"]]
    verified = [trial for trial in answered if trial["verified_review"]]
    return dict(
        forms=len({(r["ask"], r["form"]) for r in rows}), paths=len(rows),
        trials=len(trials), answered=len(answered), verified=len(verified),
        distinct_documents=len({t["text"] for t in answered}),
        distinct_source_sets=len({tuple(t["sources"]) for t in answered}),
        verified_documents=len({t["text"] for t in verified}),
        verified_source_sets=len({tuple(t["sources"]) for t in verified}),
        readiness=dict(Counter(row["readiness"] for row in rows)),
        diversity=dict(Counter(row["diversity_status"] for row in rows)),
        forms_awaiting_sources=sum(row["awaiting_sources"] for row in rows),
        single_document_forms=sum(row["distinct_documents"] == 1 for row in rows),
        forms_by_document_count=dict(Counter(row["distinct_documents"] for row in rows)),
    )


def ranked(options, parts, rng, history, limit):
    """Rank a bounded set of *complete* joins. Never permute steps or consume question draws."""
    from copy import copy
    from itertools import islice

    choices = list(islice(options, limit))
    copy(rng).shuffle(choices)
    if history is not None:
        if history.required is not None:
            choices = [o for o in choices if source_ids(parts(o)) == history.required]

        def priority(option):
            rows = parts(option)
            return (identity(source_ids(rows)) in history.seen["source_sets"],
                    identity(evidence(rows)) in history.seen["bindings"])

        choices.sort(key=priority)
    return iter(choices)


def replay_trial(project, row, trial):
    """Reconstruct a single batch draw with the ordinary reader and current reviewed sources."""
    from .ask_generation import generate_ask_scenario
    from .fillers import GenerationError

    selection = Diversity(required=trial["sources"], draw=trial.get("question_draw", 0))
    case = generate_ask_scenario(project, ask_id=row["ask"], ask_form=row["form"],
                                 generation_path=row.get("generation_path"),
                                 scenario_mode="validated_premises", seed=trial["seed"],
                                 _diversity=selection)
    if case.text != trial["text"] or source_ids(case.premises) != selection.required:
        raise GenerationError("the recorded document or suppliers changed")
    return case
