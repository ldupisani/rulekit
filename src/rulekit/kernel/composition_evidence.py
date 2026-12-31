"""Complete-source and operand auditing shared by quantitative compositions.

Callers supply admissible facts and their exact source operands. This module
never decides event scope, resource identity or which assumptions are valid.
"""

from collections import Counter, defaultdict
from math import isfinite

from .answer import Answer
from .model import BatchEvidence
from .numeric_evidence import audit_numeric_mentions, elapsed_numeric_mentions
from .source_coverage import uncovered_document_units


def expected_fact_values(facts, attr: str = "value") -> defaultdict[int, Counter]:
    """Collect one expected numeric mention per fact at its originating sentence."""
    expected: defaultdict[int, Counter] = defaultdict(Counter)
    for fact in facts:
        expected[fact.provenance.sentence][getattr(fact, attr)] += 1
    return expected


def audit_document_evidence(
    ctx,
    expected,
    *,
    uncovered_reason: str,
    missing: str = "missing",
    duplicate: str = "duplicate",
    additional_kinds: tuple[str, ...] = (),
) -> Answer | None:
    """Audit full document coverage and numeric mentions, returning a decline Answer on failure."""
    if uncovered_document_units(ctx.premises, ctx.question, ctx.match.consumed):
        return Answer("decline", None, uncovered_reason)
    error = audit_numeric_mentions(
        (*ctx.premises, ctx.question),
        expected,
        missing=missing,
        duplicate=duplicate,
        additional_kinds=additional_kinds,
    )
    if error:
        return Answer("decline", None, error)
    return None


def evidence_complete(
    ctx,
    expected,
    *,
    additional_kinds: tuple[str, ...] = (),
    covered: tuple[int, tuple[int, ...]] | None = None,
) -> bool:
    """Return True when every unit is covered and every numeric mention matches ``expected``.

    ``covered`` names one sentence and the units a folded fact accounts for there.
    """
    sentence, units = covered or (None, ())
    return not (
        any(index != sentence or unit.uid not in units for index, unit in
            uncovered_document_units(ctx.premises, ctx.question, ctx.match.consumed))
        or audit_numeric_mentions(
            (*ctx.premises, ctx.question),
            expected,
            missing="missing",
            duplicate="duplicate",
            additional_kinds=additional_kinds,
        )
    )


def closed_evidence(ctx, rows, operands, *, additional_kinds=(), covered=None, question_values=()):
    if (
        ctx.store.collisions
        or ctx.store.quarantined
        or len(rows) != len(ctx.store.facts)
    ):
        return False
    expected = defaultdict(Counter)
    for row, values in operands:
        if any(not isfinite(v) or v < 0 for v in values):
            return False
        expected[row.provenance.sentence].update(values)
    for sentence, amount in elapsed_numeric_mentions(rows):
        expected[sentence][amount] += 1
    if "span_value" in ctx.query:
        expected[ctx.question.sentence_index].update([float(ctx.query["span_value"])])
    if question_values:
        expected[ctx.question.sentence_index].update(question_values)
    covered = covered or {}
    from .source_coverage import uncovered_units

    return not (
        audit_numeric_mentions(
            (*ctx.premises, ctx.question),
            expected,
            missing="missing",
            duplicate="duplicate",
            additional_kinds=additional_kinds,
        )
        or any(
            uncovered_units(
                r,
                (
                    ctx.match.consumed
                    if r is ctx.question
                    else covered.get(r.sentence_index, ())
                ),
            )
            for r in (*ctx.premises, ctx.question)
        )
    )


def finish_batch_answer(ctx, rows, value, reason, *, assumptions=(), proof=None):
    if value is None or not isfinite(value):
        return Answer("decline", None, "the calculated result must be finite")
    ctx.log.consumed_batch_keys.update(
        r.key() for r in rows if isinstance(r, BatchEvidence)
    )
    return Answer("number", value, reason, proof=proof, assumptions=tuple(assumptions))


def closed_batch_rows(ctx, numeric_fields, *, annotations=(), **audit_options):
    """Select a closed ledger and audit each source's explicitly stated operands.

    A field list may be a function of the row when a grammar distinguishes
    an explicit number from an implicit unit count.
    """
    rows = sorted(ctx.store.by_kind(BatchEvidence), key=lambda row: row.source_position)
    operands = []
    for row in rows:
        if row.kind not in numeric_fields:
            return None
        fields = numeric_fields[row.kind]
        if callable(fields):
            fields = fields(row)
        operands.append((row, [getattr(row, field) for field in fields]))
    evidence = batch_evidence_with_descriptions(ctx.store, rows, annotations)
    return rows if rows and closed_evidence(ctx, evidence, operands, **audit_options) else None


def batch_evidence_with_descriptions(store, rows, annotations=()):
    """Count only the exact linked readings that survived admission.

    Callers opt in for selected batch rows. A replacement, duplicate,
    unrelated clause or other fact stays outside the closed ledger.
    """
    evidence = [*rows, *annotations]
    for row, description in store.batch_descriptions:
        if (any(row is item for item in rows)
                and any(row is item for item in store.facts)
                and any(description is item for item in store.facts)
                and not any(description is item for item in evidence)):
            evidence.append(description)
    return evidence
