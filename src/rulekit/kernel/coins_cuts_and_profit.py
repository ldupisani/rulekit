"""Phase 8 (GSM8K 201–300): Coin comparative chains (with `coin-sum-in-cents`),
cut-length sequential remainders (explicit section/length asks only; unitless
stays declined), and multi-piece production profit (with
`net-profit-over-stated-costs` and strict decline on progressive 'is having').
"""

from __future__ import annotations

from .answer import Answer, AnswerAssumption
from .assumptions import alternatives
from .consumers.stated import decline
from .evaluate import evaluate
from .model import BatchEvidence, Quantity, RegionEvidence, Relation
from .rate_calculation import convert_units


def _norm(reg, word: str) -> str:
    return reg.plural_to_singular.get(word, word)


def _is_personal_pronoun(reg, word: str) -> bool:
    return bool(word) and (
        reg.word_in_category(word, "clause_subject_personal_pronoun")
        or reg.word_in_category(word, "singular_animate_object_pronoun")
    )


def _match_participant(batches: list[BatchEvidence], ask_entity: str, reg) -> list[BatchEvidence]:
    named = {b.entity for b in batches if b.entity and not _is_personal_pronoun(reg, b.entity)}
    if ask_entity and not _is_personal_pronoun(reg, ask_entity):
        named.add(ask_entity)
    if len(named) > 1:
        return [b for b in batches if b.entity == ask_entity]
    return [
        b for b in batches
        if b.entity == ask_entity
        or _is_personal_pronoun(reg, b.entity)
        or _is_personal_pronoun(reg, ask_entity)
    ]


def resolve_coin_chain_monetary_total(ctx, entity: str, measure: str, ask_verb: str) -> Answer | None:
    """Resolve coin comparative chain + anchor coin count into cents or dollars (r0=218)."""
    singular = _norm(ctx.reg, measure)
    is_money_ask = (
        (
            singular == "currency"
            or ctx.reg.word_in_category(singular, "mass_currency_noun")
            or ctx.reg.word_in_category(singular, "currency_unit")
        )
        and not ctx.reg.word_in_category(singular, "coin")
    )
    if not is_money_ask:
        return None

    offsets = _match_participant(
        [b for b in ctx.store.by_kind(BatchEvidence) if b.kind == "coin-count-offset"],
        entity,
        ctx.reg,
    )
    coin_rels = [
        r for r in ctx.store.by_kind(Relation)
        if r.factor == 1.0
        and ctx.reg.word_in_category(r.measure, "coin")
        and ctx.reg.word_in_category(r.standard, "coin")
        and (
            r.subject == entity
            or _is_personal_pronoun(ctx.reg, r.subject)
            or _is_personal_pronoun(ctx.reg, entity)
        )
    ]
    if not offsets and not coin_rels:
        return None

    # Decline if the holder has any coin or currency loss/spend events that
    # a pure holding-chain valuation would ignore.
    if any(
        (
            q.entity == entity
            or _is_personal_pronoun(ctx.reg, q.entity)
            or _is_personal_pronoun(ctx.reg, entity)
        )
        and (
            ctx.reg.word_in_category(q.measure, "coin")
            or ctx.reg.word_in_category(q.measure, "currency")
        )
        and (
            ctx.reg.word_in_category(q.verb, "lose")
            or ctx.reg.word_in_category(q.verb, "spend_verb")
        )
        for q in ctx.store.by_kind(Quantity)
    ):
        return decline("coin chain total does not apply alongside coin/currency loss or spending events")

    coin_qs = [
        q for q in ctx.store.by_kind(Quantity)
        if ctx.reg.word_in_category(q.measure, "coin")
        and (q.is_state or ctx.reg.word_in_category(q.verb, "acquire"))
        and (q.entity == entity or _is_personal_pronoun(ctx.reg, q.entity) or _is_personal_pronoun(ctx.reg, entity))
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
    major_targets = [
        dst for (src, dst), factor in ctx.reg.conversions.items()
        if src == cent_unit
        and factor < 1.0
        and ctx.reg.word_in_category(dst, "currency_unit")
        and not ctx.reg.word_in_category(dst, "coin")
    ]
    if len(major_targets) != 1:
        return decline("no unique major currency conversion from coin face-value unit")
    dollar_unit = major_targets[0]
    total_dollars = convert_units(total_cents, cent_unit, dollar_unit, ctx.reg, ctx.log, source="coin-total-dollars")

    ctx.log.consumed_batch_keys.update(b.key() for b in offsets)
    sentences = tuple(sorted(
        {b.provenance.sentence for b in offsets}
        | {r.provenance.sentence for r in coin_rels}
        | {q.provenance.sentence for q in coin_qs}
    ))

    req_unit = ctx.query.get("req_unit") or (singular if ctx.reg.word_in_category(singular, "currency_unit") else None)
    if req_unit:
        req_norm = _norm(ctx.reg, req_unit)
        if req_norm == cent_unit:
            return Answer("number", total_cents, f"total coin value in {cent_unit}s")
        converted = convert_units(total_cents, cent_unit, req_norm, ctx.reg, ctx.log, source="coin-requested-unit")
        if converted is None:
            return decline(f"cannot convert {cent_unit!r} to requested unit {req_norm!r}")
        return Answer("number", converted, f"total coin value in {req_norm}s")

    if ctx.reg.assumption_reading == "ordinary":
        req = alternatives(
            ctx,
            f"Should the coin total be reported in {cent_unit}s ({total_cents:g}) or in {dollar_unit}s ({total_dollars:g})?",
            [
                ("cents", f"In {cent_unit}s ({total_cents:g})", f"Report the all-coin monetary sum in {cent_unit}s."),
                ("dollars", f"In {dollar_unit}s ({total_dollars:g})", f"Report the all-coin monetary sum in {dollar_unit}s."),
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


def resolve_cut_length_remainder(ctx) -> Answer:
    """Remaining sections or length after cutting a length and removing sequential fractions (r0=229* clean)."""
    mode = ctx.query["mode"]
    entity = ctx.query["entity"]

    regions = [
        r for r in ctx.store.by_kind(RegionEvidence)
        if r.stage == "opening" and r.quantity == "length"
    ]
    if len(regions) != 1:
        return decline("cut-length remainder requires one opening length measurement")
    opening = regions[0]

    batches = list(ctx.store.by_kind(BatchEvidence))
    cuts = _match_participant([b for b in batches if b.kind == "cut-length-into-sections"], entity, ctx.reg)
    rems = _match_participant([b for b in batches if b.kind == "sequential-fraction-removal"], entity, ctx.reg)
    if len(cuts) != 1 or not rems:
        return decline("cut-length remainder requires one cut specification and at least one fractional removal")
    cut = cuts[0]

    opening_in_cut = convert_units(opening.value, opening.unit, cut.measure, ctx.reg, ctx.log, source="cut-opening-unit")
    if opening_in_cut is None or cut.value <= 0:
        return decline(f"cannot convert {opening.unit!r} to cut unit {cut.measure!r}")
    current = evaluate(f"{opening_in_cut} / {cut.value}", {}, ctx.log, source="cut-initial-sections")

    ordered_rems = sorted(rems, key=lambda b: (b.provenance.sentence, b.position))
    for step_idx, rem in enumerate(ordered_rems, start=1):
        if not (0.0 < rem.fraction < 1.0):
            return decline("removal fraction must be strictly between 0 and 1")
        taken = evaluate(f"{current} * {rem.fraction}", {}, ctx.log, source=f"cut-removal-{step_idx}")
        current = evaluate(f"{current} - {taken}", {}, ctx.log, source=f"cut-remaining-{step_idx}")
        if current < 0:
            return decline("remaining sections cannot be negative")

    ctx.log.consumed_component_keys.add(opening.key())
    ctx.log.consumed_batch_keys.update(b.key() for b in (cut, *ordered_rems))

    if mode == "sections":
        asked_sec = _norm(ctx.reg, ctx.query["section"])
        if asked_sec != cut.container:
            return decline(f"asked unit {asked_sec!r} differs from cut unit {cut.container!r}")
        return Answer("number", current, f"remaining {asked_sec}s on hand")

    if mode == "length":
        asked_unit = _norm(ctx.reg, ctx.query["unit"])
        asked_mat = _norm(ctx.reg, ctx.query["material"])
        if asked_mat != opening.material:
            return decline(f"asked material {asked_mat!r} differs from opening material {opening.material!r}")
        rem_len_cut = evaluate(f"{current} * {cut.value}", {}, ctx.log, source="cut-remaining-length")
        rem_len = convert_units(rem_len_cut, cut.measure, asked_unit, ctx.reg, ctx.log, source="cut-remaining-length-unit")
        if rem_len is None:
            return decline(f"cannot convert {cut.measure!r} into {asked_unit!r}")
        return Answer("number", rem_len, f"remaining {asked_unit}s of {asked_mat} on hand")

    return decline("unsupported cut-length remainder mode")


def resolve_piece_production_profit(ctx) -> Answer:
    """Net profit or gross revenue from multi-piece production output (r0=251* clean; declines on 'is having')."""
    asked_metric = _norm(ctx.reg, ctx.query["metric"])

    batches = list(ctx.store.by_kind(BatchEvidence))
    policies = [b for b in batches if b.kind == "sell-all-pieces-policy"]
    if len(policies) != 1:
        return decline("missing sell-all-pieces condition")
    policy = policies[0]
    maker = _norm(ctx.reg, policy.entity)
    piece_noun = _norm(ctx.reg, policy.measure)
    whole_qual = _norm(ctx.reg, policy.container or "")

    prices = [b for b in batches if b.kind == "piece-unit-price" and b.attribute == piece_noun]
    outputs = [b for b in batches if b.kind == "timed-production-output" and b.entity == maker]
    costs = [b for b in batches if b.kind == "unit-creation-cost" and (not b.entity or b.entity == maker)]

    def _is_progressive_stative_have(q: Quantity) -> bool:
        idx = q.provenance.sentence
        if idx < 0 or idx >= len(ctx.premises):
            return False
        units = ctx.premises[idx].units
        return any(
            u.sense() == "verb"
            and ctx.reg.word_in_category(u.features.get("fold", ""), "copula")
            and pos + 1 < len(units)
            and units[pos + 1].sense() == "verb"
            and ctx.reg.word_in_category(units[pos + 1].features.get("lemma", ""), "plain_have_state")
            for pos, u in enumerate(units)
        )

    splits = [
        q for q in ctx.store.by_kind(Quantity)
        if q.measure == piece_noun
        and ctx.reg.word_in_category(q.entity, "baked_food_item")
        and ctx.reg.word_in_category(q.verb, "plain_have_state")
        and q.provenance.distributive
        and not _is_progressive_stative_have(q)
    ]
    if len(prices) != 1 or len(splits) != 1 or len(outputs) != 1 or len(costs) != 1:
        return decline("piece production profit requires one piece price, one finite piece-per-whole fact, one output count, and one unit cost")
    price, split, output, cost = prices[0], splits[0], outputs[0], costs[0]

    whole_item = output.measure
    if whole_qual and whole_qual != whole_item:
        return decline("question piece qualifier differs from produced whole item")
    if price.container != whole_item or split.entity != whole_item or cost.container != whole_item:
        return decline("whole item noun does not agree across price, split, output, and cost")
    if price.measure != cost.measure:
        return decline("piece sale price and creation cost use different currency units")

    total_pieces = evaluate(f"{output.value} * {split.value}", {}, ctx.log, source="piece-prod-total-pieces")
    gross_rev = evaluate(f"{total_pieces} * {price.value}", {}, ctx.log, source="piece-prod-gross-revenue")
    total_cost = evaluate(f"{output.value} * {cost.value}", {}, ctx.log, source="piece-prod-total-cost")
    net_profit = evaluate(f"{gross_rev} - {total_cost}", {}, ctx.log, source="piece-prod-net-profit")

    used = (price, output, cost, policy)
    ctx.log.consumed_batch_keys.update(b.key() for b in used)
    sentences = tuple(sorted({b.provenance.sentence for b in used} | {split.provenance.sentence}))

    if ctx.reg.word_in_category(asked_metric, "profit_measure"):
        return Answer("number", net_profit, f"net profit in {price.measure}s")

    if ctx.reg.word_in_category(asked_metric, "mass_currency_noun"):
        if ctx.reg.assumption_reading == "ordinary":
            req = alternatives(
                ctx,
                f"Does 'how much {asked_metric}' ask for net profit after costs ({net_profit:g}) or gross sales revenue ({gross_rev:g})?",
                [
                    ("net-profit", f"Net profit ({net_profit:g})", f"Subtract stated creation costs ({total_cost:g}) from sales revenue ({gross_rev:g})."),
                    ("gross-revenue", f"Gross revenue ({gross_rev:g})", f"Total sales revenue ({gross_rev:g}) before creation costs."),
                ],
            )
            if not req.selected:
                return Answer("decline", None, req.prompt, clarification=req)
            choice = req.selected.partition("/")[0]
            if choice == "gross-revenue":
                return Answer("number", gross_rev, f"gross revenue in {price.measure}s", clarification=req)
            return Answer(
                "number",
                net_profit,
                f"net profit in {price.measure}s",
                clarification=req,
                assumptions=(
                    AnswerAssumption(
                        "net-profit-over-stated-costs",
                        f"Treat 'how much {asked_metric}' as net profit (revenue minus stated creation costs).",
                        sentences,
                        origin="confirmed",
                    ),
                ),
            )
        return Answer(
            "number",
            net_profit,
            f"net profit in {price.measure}s",
            assumptions=(
                AnswerAssumption(
                    "net-profit-over-stated-costs",
                    f"Treat 'how much {asked_metric}' as net profit (sales revenue minus stated creation costs).",
                    sentences,
                ),
            ),
        )

    return decline(f"unsupported earnings metric {asked_metric!r}")
