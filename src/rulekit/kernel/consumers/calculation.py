"""Dispatch only complete, typed calculation frames with local source records."""

from __future__ import annotations

from fractions import Fraction
from math import isfinite

from . import consumer
from .. import deixis
from ..answer import Answer, AnswerAssumption, AnswerProof, ProofStep, SemanticNode
from ..calculations.results import Computed
from ..calculations.capabilities import MATH_READERS
from ..operands import Declaration, bind_antecedents
from ..calculations import (
    values,
    references,
    science,
    states,
    accounts,
    finite,
    logic,
    structures,
    symbolic,
    scope,
    mathematics,
)
from ...numeric import ExactNumber
from ..evaluate import EvaluationError
from ..model import BatchEvidence, Price, Quantity
from ..properties import Measurement, evaluate_property


def geometry(ctx, data):
    owner, target = data["owner"].replace("_", " "), data["target"]
    axes = {}
    for role, value, unit in [("dim", "x", "unit"), ("other", "y", "unit2")]:
        if role in data:
            if data[role] in axes or Fraction(data[value]) <= 0:
                raise ValueError("expected distinct positive dimensions")
            axes[data[role]] = Measurement(float(data[value]), data.get(unit))
    if not axes.keys() <= set(ctx.reg.notation.shapes[data["owner"]]):
        raise ValueError("the axis does not belong to that shape")
    units = {a.unit for a in axes.values()}
    if len(units) != 1:
        raise ValueError("the dimensions need one common unit basis")
    unit = units.pop()
    if target in axes:
        return axes[target].value
    from .geometry import displayed_property

    computed = evaluate_property(ctx.reg, owner, target, axes, ctx.log, output_unit=unit)
    shown, detail = displayed_property(computed.value)
    return Computed(shown, structured=detail)


OPERATIONS = {
    "physicalState": states.physical_state,
    "geometry": geometry,
    **values.OPERATIONS,
    **references.OPERATIONS,
    **science.OPERATIONS,
    **accounts.OPERATIONS,
    "sets": finite.sets,
    "logic": logic.logic,
    "probability": finite.probability,
    "overlap": finite.overlap,
    "frequency": finite.frequency,
    "groups": structures.groups,
    "topology": structures.topology,
    "mathematics": mathematics.calculate,
    "calculus": symbolic.calculus,
    "algebra": symbolic.algebra,
}


def _input(ctx, row):
    if isinstance(row, Declaration):
        return row.kind, dict(row.fields)
    if isinstance(row, Price):
        from ..pricing import consume_unit_quotes
        from ..monetary import canonical_price

        capture = ctx.premises[row.provenance.sentence].native_operand
        fields = dict(capture.fields) if capture else {}
        if (
            fields.get("native") != "price"
            or fields.get("item") != row.item
            or row.qualifier
            or row.per
            or row.basis
            or row.occurrence not in (None, row.provenance.sentence)
            or canonical_price(row, ctx.reg, ctx.log) != float(fields["price"])
        ):
            raise ValueError("expected one unqualified unit quote")
        consume_unit_quotes([row], ctx.log)
        # A native unit price is a one-item lot. A generic bill declaration
        # lacks this guarantee and must never be used as a unit price.
        if ctx.query["operation"] == "scale" and ctx.query.get("action") == "lot":
            return "lot", {"price": fields["price"], "item": row.item, "count": "1", "unit_quote": True}
        return capture.kind, {"price": fields["price"], "item": row.item}
    if isinstance(row, BatchEvidence) and row.kind == "rectangle-area":
        from .stated import owns_measurement

        if not owns_measurement(ctx, row) or min(row.per_member, row.content_count) <= 0:
            raise ValueError("missing scoped rectangle dimensions")
        ctx.log.consumed_batch_keys.add(row.key())
        return "site", dict(
            owner=row.entity,
            x=str(row.per_member),
            y=str(row.content_count),
            unit=row.measure,
            unit2=row.measure,
        )
    raise ValueError("unsupported source for calculation")


def _describes_value(source, value):
    """Require a captured amount from this exact sentence, never a fixed role."""
    captured = {name for name, _, _ in source.spans}
    for name, literal in source.fields:
        if name not in captured:
            continue
        try:
            if Fraction(literal) == Fraction(str(value)):
                return True
        except (ValueError, ZeroDivisionError):
            continue
    return False


def _identify(ctx, rows, inputs, data):
    """Resolve an explicit referring description before merging any field values."""
    parsed = ctx.question.calculation
    if parsed.kind == "geometry" and rows:
        candidates = [
            deixis.Referent(
                deixis.DISCOURSE,
                (kind, fields.get("owner"), fields.get("figure"), row.provenance.sentence),
                fields,
                row.provenance.sentence,
            )
            for row, (kind, fields) in zip(rows, inputs, strict=True)
        ]

        def identifies(ref, origin):
            return all(data[k] == ref.payload.get(k) for k in ("owner", "figure") if k in data)

        selected = deixis.resolve(
            candidates,
            deixis.Origo(ctx.question.sentence_index),
            filters=(identifies,),
            dimension=deixis.DISCOURSE,
            journal=ctx.log.journal,
            source=ctx.reg.notation.readers[parsed.kind].id,
        )
        if not selected:
            raise ValueError("no unique figure for this description")
    for marker, start, end in parsed.components:
        if marker.startswith(("^reference.", "^backref.")):
            kind = marker.partition(".")[2]
        elif marker.startswith("^marker.") and "reference" in data:
            kind = data["reference"]
        else:
            continue
        candidates = [
            deixis.Referent(
                deixis.DISCOURSE, (kind, row.provenance.sentence), fields, row.provenance.sentence
            )
            for row, (source, fields) in zip(rows, inputs, strict=True)
            if source == kind
        ]

        def compatible(ref, origin):
            if marker.startswith("^marker.") and ctx.premises[ref.sentence].assumption:
                # Local declarations are evaluated first even when written later.
                # A pronoun still requires an earlier textual antecedent.
                antecedent = ctx.premises[ref.sentence].operand_span
                if not antecedent or antecedent.end > start:
                    return False
            if marker.startswith("^backref."):
                antecedent = ctx.premises[ref.sentence].operand_span
                cues = (
                    [
                        t.partition(".")[2]
                        for t, _, _ in antecedent.components
                        if t.startswith("^definite.")
                    ]
                    if antecedent
                    else []
                )
                form = ctx.question.text[start - parsed.start : end - parsed.start].casefold()
                required = (
                    "singular"
                    if ctx.reg.word_in_category(form, "impersonal_possessive_reference")
                    else "plural"
                )
                if cues != [required]:
                    return False
            return all(data[k] == ref.payload.get(k) for k in ("owner", "label") if k in data)

        selected = deixis.resolve(
            candidates,
            deixis.Origo(ctx.question.sentence_index),
            filters=(compatible,),
            dimension=deixis.DISCOURSE,
            journal=ctx.log.journal,
            source=ctx.reg.notation.readers[parsed.kind].id,
        )
        if selected is None:
            raise ValueError("no unique compatible referent for " + kind)
        if data.get("reference") == kind and "owner" in selected.payload:
            data["owner"] = selected.payload["owner"]


def operands(ctx):
    data = dict(ctx.question.calculation.fields)
    rows = sorted(ctx.store.facts, key=lambda row: row.provenance.sentence)
    # Co-descriptions of one amount cannot supply a second operand. Keep
    # the lexical fact in the store for ordinary consumers and proof replay.
    shared = {
        r.provenance.sentence: r
        for r in rows
        if isinstance(r, Declaration) and r.kind in ctx.reg.notation.shared
    }
    for row in rows:
        if isinstance(row, Quantity):
            source = shared.get(row.provenance.sentence)
            if (
                not source
                or source.provenance.assumption != row.provenance.assumption
                or not _describes_value(source, row.value)
            ):
                raise ValueError("unaccounted measurement")
    rows = [row for row in rows if not isinstance(row, Quantity)]
    if [r.provenance.sentence for r in rows] != list(range(len(ctx.premises))):
        raise ValueError("each declaration must be independently established")
    sources = []
    contexts = ctx.reg.notation.contexts[ctx.query["operation"]]
    inputs = [_input(ctx, row) for row in rows]
    kinds = {kind for kind, _ in inputs}
    if not any(kinds <= group for group in contexts):
        raise ValueError("incompatible declarations for this calculation")
    if "requires" in data and data["requires"] not in kinds:
        raise ValueError("missing required statement of type " + data["requires"])
    actor = data.get("actor")
    participants = {fields["actor"] for _, fields in inputs if "actor" in fields}
    if any(person.startswith("reference:") for person in (*participants, actor or "")):
        raise ValueError("unresolved calculation participant")
    if any(
        ("joint" in fields) != (fields.get("actor") == "speaker_group")
        for _, fields in inputs
        if "actor" in fields
    ):
        raise ValueError("a group amount needs an explicit joint reading")
    if actor and actor not in participants:
        raise ValueError("no declaration for the requested participant")
    if len(participants) > 1 and (not actor or any("actor" not in fields for _, fields in inputs)):
        raise ValueError("competing participants for an unassigned declaration")
    owner = data.get("owner")
    if any(row.provenance.assumption and not ctx.owns_local(row.provenance) for row in rows):
        raise ValueError("condition belongs to a different question")
    if ctx.query["operation"] == "mechanical" and "body" in kinds:
        if "axis" in data:
            # A question can select an axis, but only a declaration can supply one.
            data["requestedAxis"] = data.pop("axis")
        if sum(kind == "body" for kind, _ in inputs) != 1:
            raise ValueError("identify one body before combining measurements")
    if ctx.query["operation"] == "physicalState":
        states.check_scope(data, inputs)
    _identify(ctx, rows, inputs, data)
    bind_antecedents(ctx.reg.notation, rows, ctx.log.journal)
    if ctx.query["operation"] == "mathematics" or (
        ctx.query["operation"] == "calculus" and rows
    ):
        return scope.resolve(ctx, rows, inputs, data)
    for row, (kind, supplied) in zip(rows, inputs):
        if (
            "figure" in data
            and data["figure"] != supplied.get("figure")
            and ctx.query["operation"] == "geometry"
        ):
            if row.provenance.assumption:
                raise ValueError("condition is about a different figure")
            continue
        if actor and "actor" in supplied and actor != supplied["actor"]:
            if row.provenance.assumption:
                raise ValueError("condition belongs to a different participant")
            continue
        if kind == data.get("requires") and ("owner" in data or "owner" in supplied):
            if supplied.get("owner") != data.get("owner") and ctx.query["operation"] == "mechanical":
                raise ValueError("the requested measurement belongs to a different subject")
        if kind in ("point", "globe"):
            supplied = {kind + "_" + supplied["label"]: (supplied["x"], supplied["y"])}
        fields = {
            "set": ("set", "set"),
            "binding": ("symbol", "x"),
            "valuation": ("truth", "truth"),
            "classCount": ("class", "size"),
        }
        if kind in fields:
            prefix, key = fields[kind]
            supplied = {prefix + "_" + supplied["label"]: supplied[key]}
        if "owner" in data and "owner" in supplied and data["owner"] != supplied["owner"]:
            if owner is None or row.provenance.assumption:
                raise ValueError("condition is about a different subject")
            continue
        for key, value in supplied.items():
            if key in data and (
                key
                not in (
                    "owner",
                    "actor",
                    "figure",
                    "participant",
                    "formula",
                    "substance",
                    "asset",
                    "years",
                    "item",
                    "ingredient",
                    "rateUnit",
                    "first",
                    "second",
                    "event",
                    "label",
                    "variable",
                    "universe",
                )
                or value != data[key]
            ):
                raise ValueError(f"multiple sources for {key}")
            data[key] = value
        sources.append(row)
    if "topology" in kinds and "set_" + data["family"] in data:
        raise ValueError("the family name has multiple definitions")
    if rows and not sources:
        raise ValueError("no compatible source")
    return data, tuple(sources)


_INPUT_FACTS = (Declaration, BatchEvidence, Price, Quantity)


@consumer("calculation", require_clean_store=True, allowed_fact_kinds=_INPUT_FACTS,
    batch_kinds=("rectangle-area",),
    fact_kinds=("Declaration", "Price", "Quantity"),
)
def calculate(ctx):
    op = ctx.query["operation"]
    try:
        data, sources = operands(ctx)
        choice = ctx.reg.notation.clarifications.get(op)
        clarification = None
        if choice and data.get("action") in choice.actions and choice.missing not in data:
            from ..assumptions import alternatives

            required = set(choice.prerequisites.get(data["action"], ()))
            if choice.borrow:
                required.add(choice.borrow)
            absent = required.difference(data)
            if absent:
                raise ValueError(
                    "missing operands before clarification " + ", ".join(sorted(absent))
                )
            clarification = alternatives(
                ctx, choice.prompt, [(op, choice.label, choice.description)]
            )
            if not clarification.selected:
                return Answer("decline", None, choice.prompt, clarification=clarification)
            data[choice.missing] = choice.value if choice.value is not None else data[choice.borrow]
        value = OPERATIONS[op](ctx, data)
        if isinstance(value, Answer):
            return value
        output = value if isinstance(value, Computed) else Computed(value)
        value = output.value
        if isinstance(value, bool):
            value = "yes" if value else "no"
            kind = "verdict"
        elif isinstance(value, str):
            kind = "text"
        else:
            if isinstance(value, (Fraction, int)):
                value = ExactNumber(value)
            if not isfinite(value):
                raise ValueError("non-finite result")
            kind = "number"
        query = SemanticNode(op, tuple(ctx.question.calculation.fields))
        step = ProofStep(
            "calculation/" + op, SemanticNode("result", (("value", value),)), sources, str(data)
        )
        for clause in ctx.question.question_frame.clauses:
            ctx.question.used_clauses.add((clause.start, clause.end))
        steps = tuple(
            ProofStep("calculation/" + label, SemanticNode(label, (("value", str(v)),)), sources)
            for label, v in output.steps
        )
        origin = tuple(r.provenance.sentence for r in sources) + (ctx.question.sentence_index,)
        assumptions = tuple(AnswerAssumption(key, note, origin) for key, note in output.conventions)
        if clarification:
            assumptions += (AnswerAssumption(clarification.selected, choice.description, origin),)
        return Answer(
            kind,
            value,
            f"{op} = {value} {output.unit}".rstrip(),
            AnswerProof(query, (*steps, step), symbolic=output.symbolic),
            clarification=clarification,
            assumptions=assumptions,
            structured=output.structured,
            calculation_operation=(
                (output.structured or {}).get("operation", data["action"])
                if op in MATH_READERS else None
            ),
        )
    except (KeyError, ArithmeticError, ValueError, EvaluationError) as exc:
        return Answer("decline", None, f"{op} needs unique compatible inputs ({exc})")
