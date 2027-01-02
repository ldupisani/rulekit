"""`superlative` — Unique extremum holder asks over counted quantities and scalar dimensions.

Handles:
- `mode: quantity`  ("Who has the most/fewest apples?")
- `mode: dimension` ("Who is the oldest/youngest/tallest/heaviest/...?")

Strict unique extremum only: declines on ties, fewer than two comparable
participants, non-convertible units, or conflicting store facts. Zero English
words are enumerated in Python — direction and dimension family are read from
pack categories.
"""

from __future__ import annotations

from . import ConsumerContext, consumer
from ..totals import _entity_total

_DIM_FAMILY_CATEGORIES: tuple[tuple[str, str], ...] = (
    ("age_superlative", "age_measure"),
    ("linear_superlative", "length_measure"),
    ("mass_superlative", "mass_measure"),
)


def _original_entity_surface(premises, entity_fold: str) -> str:
    """Recover the written casing of an entity name from its premise mention."""
    for reading in premises:
        for u in reading.units:
            if u.sense() == "name" and u.features.get("fold", u.surface.casefold()) == entity_fold:
                return u.surface
    return entity_fold.title() if entity_fold else entity_fold


def _unique_extremum(scores: dict[str, float], direction: int) -> tuple[str, float] | None:
    """Return `(entity, value)` iff a strict unique max (+1) or min (-1) exists."""
    if len(scores) < 2:
        return None
    target = max(scores.values()) if direction > 0 else min(scores.values())
    winners = [e for e, v in scores.items() if abs(v - target) <= 1e-9]
    if len(winners) != 1:
        return None
    w = winners[0]
    return w, scores[w]


@consumer("superlative", time_scoped=True, batch_kinds=(), fact_kinds=("Rate",),
          selectors=(_entity_total,))
def superlative(ctx: ConsumerContext):
    from ..answer import Answer, AnswerProof, ProofStep, SemanticNode
    from ..model import Quantity
    from ..totals import _entity_total

    if ctx.store.collisions or ctx.store.quarantined:
        return Answer("decline", None, "conflicting facts prevent superlative comparison")

    mode = ctx.query.get("mode", "")
    marker = ctx.query.get("marker", "")

    if mode == "quantity":
        if ctx.reg.word_in_category(marker, "superlative_max_quantity_marker"):
            direction = 1
        elif ctx.reg.word_in_category(marker, "superlative_min_quantity_marker"):
            direction = -1
        else:
            return Answer("decline", None, f"unknown superlative quantity marker {marker!r}")

        measure = ctx.reg.plural_to_singular.get(ctx.query.get("measure", ""), ctx.query.get("measure", ""))
        entities = sorted({
            q.entity
            for q in ctx.store.by_kind(Quantity)
            if q.measure.split("[", 1)[0] == measure
            and q.entity != "world"
            and q.entity_ref.resolved
            and not q.entity_ref.described
            and not q.provenance.modal
            and not q.provenance.assumption
        })
        if len(entities) < 2:
            return Answer("decline", None, "superlative quantity comparison needs at least two comparable entities")

        scores: dict[str, float] = {}
        for ent in entities:
            total = _entity_total(ctx.store, ctx.reg, ent, measure, ctx.log)
            if total is None:
                return Answer("decline", None, "superlative quantity comparison needs at least two comparable entities")
            scores[ent] = float(total)

        winner = _unique_extremum(scores, direction)
        if winner is None:
            return Answer("decline", None, "superlative quantity comparison is tied")

        ent, val = winner
        written = _original_entity_surface(ctx.premises, ent)
        evidence = tuple(
            q for q in ctx.store.by_kind(Quantity)
            if q.entity in scores and q.measure.split("[", 1)[0] == measure
        )
        qn = SemanticNode("superlative", (("mode", mode), ("marker", marker), ("measure", measure)))
        cn = SemanticNode("extremum", (("entity", written), ("value", val)))
        detail = f"{written!r} holds the {marker!r} {measure!r} ({val:g})"
        return Answer("text", written, detail, AnswerProof(qn, (ProofStep("superlative-quantity", cn, evidence, detail),)))

    if mode == "dimension":
        if ctx.reg.word_in_category(marker, "superlative_max_dimension"):
            direction = 1
        elif ctx.reg.word_in_category(marker, "superlative_min_dimension"):
            direction = -1
        else:
            return Answer("decline", None, f"unknown superlative dimension marker {marker!r}")

        if ctx.reg.word_in_category(marker, "speed_superlative"):
            from ..dimensions import conversion_factor
            from ..model import Rate

            rates_by_entity: dict[str, list[Rate]] = {}
            for r in ctx.store.by_kind(Rate):
                if (
                    r.entity != "world"
                    and not r.provenance.modal
                    and not r.provenance.assumption
                    and ctx.reg.word_in_category(r.measure, "length_measure")
                    and ctx.reg.word_in_category(r.per, "duration_measure")
                ):
                    rates_by_entity.setdefault(r.entity, []).append(r)

            if len(rates_by_entity) < 2 or any(len(rs) != 1 for rs in rates_by_entity.values()):
                return Answer("decline", None, "superlative speed comparison needs at least two compatible speed rates")

            first_rate = next(iter(rates_by_entity.values()))[0]
            first_num, first_den = first_rate.measure, first_rate.per
            scores = {}
            rate_evidence: list[Rate] = []
            for ent, rs in sorted(rates_by_entity.items()):
                r = rs[0]
                rate_evidence.append(r)
                num_f = 1.0 if r.measure == first_num else conversion_factor(ctx.reg, r.measure, first_num)
                den_f = 1.0 if r.per == first_den else conversion_factor(ctx.reg, r.per, first_den)
                if num_f is None or den_f is None or den_f == 0:
                    return Answer("decline", None, "superlative speed comparison needs convertible speed units")
                scores[ent] = float(r.value) * float(num_f) / float(den_f)

            winner = _unique_extremum(scores, direction)
            if winner is None:
                return Answer("decline", None, "superlative speed comparison is tied")

            for r in rate_evidence:
                ctx.log.consumed_rate_keys.add((r.entity, r.measure))
            ent, val = winner
            written = _original_entity_surface(ctx.premises, ent)
            qn = SemanticNode("superlative", (("mode", mode), ("marker", marker), ("dimension", "speed")))
            cn = SemanticNode("extremum", (("entity", written), ("value", val), ("unit", f"{first_num}/{first_den}")))
            detail = f"{written!r} is the {marker!r} ({val:g} {first_num} per {first_den})"
            return Answer("text", written, detail, AnswerProof(qn, (ProofStep("superlative-speed", cn, tuple(rate_evidence), detail),)))

        dim_cat = next(
            (m_cat for s_cat, m_cat in _DIM_FAMILY_CATEGORIES if ctx.reg.word_in_category(marker, s_cat)),
            None,
        )
        if dim_cat is None:
            return Answer("decline", None, f"unknown superlative dimension marker {marker!r}")

        by_entity: dict[str, list[Quantity]] = {}
        for q in ctx.store.by_kind(Quantity):
            if (
                q.entity != "world"
                and q.entity_ref.resolved
                and not q.entity_ref.described
                and not q.provenance.modal
                and not q.provenance.assumption
                and ctx.reg.word_in_category(q.measure, dim_cat)
            ):
                by_entity.setdefault(q.entity, []).append(q)

        if len(by_entity) < 2 or any(len(qs) != 1 for qs in by_entity.values()):
            return Answer("decline", None, "superlative dimension comparison needs at least two compatible measurements")

        first_unit = next(iter(by_entity.values()))[0].measure
        scores = {}
        evidence_list: list[Quantity] = []
        for ent, qs in sorted(by_entity.items()):
            q = qs[0]
            evidence_list.append(q)
            if q.measure == first_unit:
                scores[ent] = float(q.value)
            else:
                factor = ctx.reg.conversions.get((q.measure, first_unit))
                if factor is None:
                    return Answer("decline", None, "superlative dimension comparison needs at least two compatible measurements")
                scores[ent] = float(q.value) * float(factor)

        winner = _unique_extremum(scores, direction)
        if winner is None:
            return Answer("decline", None, "superlative dimension comparison is tied")

        ent, val = winner
        written = _original_entity_surface(ctx.premises, ent)
        qn = SemanticNode("superlative", (("mode", mode), ("marker", marker), ("dimension", dim_cat)))
        cn = SemanticNode("extremum", (("entity", written), ("value", val), ("unit", first_unit)))
        detail = f"{written!r} is the {marker!r} ({val:g} {first_unit})"
        return Answer("text", written, detail, AnswerProof(qn, (ProofStep("superlative-dimension", cn, tuple(evidence_list), detail),)))

    return Answer("decline", None, f"unsupported superlative mode {mode!r}")
