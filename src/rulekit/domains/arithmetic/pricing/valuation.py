"""Value a comparative chain of coin counts using pack denominations."""

from __future__ import annotations

from ....kernel.answer import Answer, AnswerAssumption
from ....kernel.assumptions import alternatives
from ....kernel.evaluate import evaluate
from ....kernel.evidence_selection import (
    decline,
    is_personal_pronoun,
    matching_participant,
    singular_form,
)
from ....kernel.model import BatchEvidence, Quantity, Relation
from ....kernel.monetary import major_currency_for
from ....kernel.rate_calculation import convert_units


def resolve_coin_chain_monetary_total(ctx, entity: str, measure: str, ask_verb: str) -> Answer | None:
    """Resolve coin comparative chain + anchor coin count into cents or dollars."""
    singular = singular_form(ctx.reg, measure)
    is_money_ask = (
        singular == "currency"
        or ctx.reg.word_in_category(singular, "mass_currency_noun")
        or ctx.reg.word_in_category(singular, "currency_unit")
    ) and not ctx.reg.word_in_category(singular, "coin")
    if not is_money_ask:
        return None

    offsets = matching_participant(
        [b for b in ctx.store.by_kind(BatchEvidence) if b.kind == "coin-count-offset"],
        entity,
        ctx.reg,
    )
    coin_rels = [
        r
        for r in ctx.store.by_kind(Relation)
        if r.factor == 1.0
        and ctx.reg.word_in_category(r.measure, "coin")
        and ctx.reg.word_in_category(r.standard, "coin")
        and (
            r.subject == entity
            or is_personal_pronoun(ctx.reg, r.subject)
            or is_personal_pronoun(ctx.reg, entity)
        )
    ]
    if not offsets and not coin_rels:
        return None

    if ctx.query.get("start_state") == "true" or not ctx.reg.word_in_category(ask_verb, "state"):
        return decline("the holding does not establish that activity or opening balance")

    # Decline if the holder has any coin or currency loss/spend events that
    # a pure holding-chain valuation would ignore.
    if any(
        (q.entity == entity or is_personal_pronoun(ctx.reg, q.entity) or is_personal_pronoun(ctx.reg, entity))
        and (ctx.reg.word_in_category(q.measure, "coin") or ctx.reg.word_in_category(q.measure, "currency"))
        and (ctx.reg.word_in_category(q.verb, "lose") or ctx.reg.word_in_category(q.verb, "spend_verb"))
        for q in ctx.store.by_kind(Quantity)
    ):
        return decline("coin chain total does not apply alongside coin/currency loss or spending events")

    coin_qs = [
        q
        for q in ctx.store.by_kind(Quantity)
        if ctx.reg.word_in_category(q.measure, "coin")
        and (q.is_state or ctx.reg.word_in_category(q.verb, "acquire"))
        and (
            q.entity == entity
            or is_personal_pronoun(ctx.reg, q.entity)
            or is_personal_pronoun(ctx.reg, entity)
        )
    ]
    if not coin_qs:
        return decline("coin chain requires at least one anchored coin count")

    known: dict[str, float] = {}
    for q in coin_qs:
        if q.measure in known and abs(known[q.measure] - q.value) > 1e-6:
            return decline(f"conflicting stated counts for coin {q.measure!r}")
        known[q.measure] = q.value

    edges: list[tuple[str, str, int, float]] = []
    mentioned_coins: set[str] = set(known)
    for b in offsets:
        sign = ctx.reg.attrs.get(b.marker, {}).get("count_dir_sign")
        if sign is None:
            return decline(f"unsupported coin comparative marker {b.marker!r}")
        edges.append((b.measure, b.container, int(sign), b.value))
        mentioned_coins.add(b.measure)
        mentioned_coins.add(b.container)
    for r in coin_rels:
        sign = 1 if r.offset >= 0 else -1
        edges.append((r.measure, r.standard, sign, abs(r.offset)))
        mentioned_coins.add(r.measure)
        mentioned_coins.add(r.standard)

    changed = True
    while changed:
        changed = False
        for c1, c2, sign, off in edges:
            if c2 in known and c1 not in known:
                expr = f"{known[c2]} + {off}" if sign > 0 else f"{known[c2]} - {off}"
                val = evaluate(expr, {}, ctx.log, source=f"coin-chain-{c1}")
                if val < 0:
                    return decline(f"coin chain yields negative count for {c1!r}")
                known[c1] = val
                changed = True
            elif c1 in known and c2 not in known:
                expr = f"{known[c1]} - {off}" if sign > 0 else f"{known[c1]} + {off}"
                val = evaluate(expr, {}, ctx.log, source=f"coin-chain-{c2}")
                if val < 0:
                    return decline(f"coin chain yields negative count for {c2!r}")
                known[c2] = val
                changed = True

    if not mentioned_coins.issubset(known):
        return decline("coin comparative chain does not determine every stated coin denomination")

    # Verify consistency of all edges
    for c1, c2, sign, off in edges:
        expected_c1 = known[c2] + sign * off
        if abs(known[c1] - expected_c1) > 1e-6:
            return decline("inconsistent coin comparative chain")

    cent_subtotals: list[float] = []
    for coin in sorted(known):
        cents_each = ctx.reg.attrs.get(coin, {}).get("cents")
        if cents_each is None or cents_each <= 0:
            return decline(f"coin {coin!r} lacks a positive cents face-value attribute")
        sub = evaluate(f"{known[coin]} * {cents_each}", {}, ctx.log, source=f"coin-value-{coin}")
        cent_subtotals.append(sub)

    total_cents = cent_subtotals[0]
    for sub in cent_subtotals[1:]:
        total_cents = evaluate(f"{total_cents} + {sub}", {}, ctx.log, source="coin-total-cents")

    # Find sub-unit name ('cent') and major currency unit ('dollar') purely via pack categories
    sub_units = [u for u in ctx.reg.category_members.get("coin_face_value_unit", ())]
    if len(sub_units) != 1:
        return decline("no unique coin face-value unit declared")
    cent_unit = sub_units[0]
    dollar_unit = major_currency_for(cent_unit, ctx.reg)
    if not dollar_unit:
        return decline("no unique major currency conversion from coin face-value unit")
    total_dollars = convert_units(
        total_cents, cent_unit, dollar_unit, ctx.reg, ctx.log, source="coin-total-dollars"
    )

    ctx.log.consumed_batch_keys.update(b.key() for b in offsets)
    sentences = tuple(
        sorted(
            {b.provenance.sentence for b in offsets}
            | {r.provenance.sentence for r in coin_rels}
            | {q.provenance.sentence for q in coin_qs}
        )
    )

    req_unit = ctx.query.get("req_unit") or (
        singular if ctx.reg.word_in_category(singular, "currency_unit") else None
    )
    if req_unit:
        req_norm = singular_form(ctx.reg, req_unit)
        if req_norm == cent_unit:
            return Answer("number", total_cents, f"total coin value in {cent_unit}s")
        converted = convert_units(
            total_cents, cent_unit, req_norm, ctx.reg, ctx.log, source="coin-requested-unit"
        )
        if converted is None:
            return decline(f"cannot convert {cent_unit!r} to requested unit {req_norm!r}")
        return Answer("number", converted, f"total coin value in {req_norm}s")

    if ctx.reg.assumption_reading == "ordinary":
        req = alternatives(
            ctx,
            f"Should the coin total be reported in {cent_unit}s ({total_cents:g}) or in {dollar_unit}s ({total_dollars:g})?",
            [
                (
                    "cents",
                    f"In {cent_unit}s ({total_cents:g})",
                    f"Report the all-coin monetary sum in {cent_unit}s.",
                ),
                (
                    "dollars",
                    f"In {dollar_unit}s ({total_dollars:g})",
                    f"Report the all-coin monetary sum in {dollar_unit}s.",
                ),
            ],
        )
        if not req.selected:
            return Answer("decline", None, req.prompt, clarification=req)
        choice = req.selected.partition("/")[0]
        if choice == "dollars":
            return Answer("number", total_dollars, f"total coin value in {dollar_unit}s", clarification=req)
        return Answer(
            "number",
            total_cents,
            f"total coin value in {cent_unit}s",
            clarification=req,
            assumptions=(
                AnswerAssumption(
                    "coin-sum-in-cents",
                    f"Report the all-coin monetary total in {cent_unit}s.",
                    sentences,
                    origin="confirmed",
                ),
            ),
        )

    return Answer(
        "number",
        total_cents,
        f"total coin value in {cent_unit}s",
        assumptions=(
            AnswerAssumption(
                "coin-sum-in-cents",
                f"Report the all-coin monetary total in {cent_unit}s when no currency unit is named in the question.",
                sentences,
            ),
        ),
    )
