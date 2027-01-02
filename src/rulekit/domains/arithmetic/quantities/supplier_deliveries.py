"""One missing contributor to a complete measured shipment of uniform containers."""
from ....kernel.answer import Answer
from ....kernel.composition_evidence import closed_batch_rows, finish_batch_answer
from ....kernel.consumers import consumer
from ....kernel.ordinals import ordinal_index
from ....kernel.rate_calculation import apply_ratio, convert_units
from ....kernel.resource_equations import resource_residual


@consumer("remaining-supplier-packages",
    batch_kinds=("delivery-plan", "shipment-total", "supplier-delivery"),
    fact_kinds=(),
    supporting_kinds=("purchaser-context", "supplier-arrival"),
)
def consume(ctx):
    rows = closed_batch_rows(ctx, {"delivery-plan": ("value", "per_member"), "shipment-total": ("value", "per_member"),
                                  "purchaser-context": (), "supplier-arrival": (), "supplier-delivery": ("value",)},
                             additional_kinds=("attributive_count",))
    if not rows:
        return Answer("decline", None, "all suppliers, container sizes and measured deliveries need a single scope")
    plans = [r for r in rows if r.kind == "delivery-plan"]
    totals = [r for r in rows if r.kind == "shipment-total"]
    if len(plans) != 1 or len(totals) != 1:
        return Answer("decline", None, "one container specification and one measured whole are required")
    plan, total = plans[0], totals[0]
    purchasers = [r for r in rows if r.kind == "purchaser-context"]
    if (len(purchasers) > 1 or (not plan.entity_ref.resolved and not purchasers)
            or (purchasers and (purchasers[0].source_position >= plan.source_position
                                or (plan.entity_ref.resolved and plan.entity_ref != purchasers[0].entity_ref)))):
        return Answer("decline", None, "the order must identify a single purchaser")
    requested = ordinal_index(ctx.query["index"], ctx.reg)
    if (plan.per_member != total.per_member or not float(plan.per_member).is_integer()
            or plan.container != total.entity or plan.container != ctx.query["supplier"]
            or plan.acquisition_ref != total.acquisition_ref or plan.measure != ctx.query["unit"]
            or plan.value <= 0 or requested is None or not 1 <= requested <= plan.per_member):
        return Answer("decline", None, "the total and the requested supplier must identify this container order")
    known = {}
    for row in rows:
        if row.kind not in {"supplier-arrival", "supplier-delivery"}:
            continue
        index = ordinal_index(row.marker, ctx.reg)
        if row.entity != plan.container or index is None or not 1 <= index <= plan.per_member:
            return Answer("decline", None, "the shipment must belong to a member of the stated supplier group")
        if row.kind == "supplier-delivery":
            if index in known or index == requested or row.measure != plan.measure or not float(row.value).is_integer():
                return Answer("decline", None, "each other supplier needs one identified container count")
            known[index] = row.value
    if len(known) != plan.per_member - 1:
        return Answer("decline", None, "the requested supplier must be the only missing contribution")
    mass = convert_units(total.value, total.measure, plan.marker, ctx.reg, ctx.log, source="container-mass-unit")
    count = None if mass is None else apply_ratio(1, plan.value, mass, ctx.log, source="whole-shipment-containers")
    if count is None or not float(count).is_integer():
        return Answer("decline", None, "the measured shipment must consist of whole containers")
    remainder = resource_residual([count], list(known.values()), ctx.log, source="outstanding-container-count")
    if remainder < 0:
        return Answer("decline", None, "the known container counts exceed the shipment")
    return finish_batch_answer(ctx, rows, remainder, "convert the shipment mass to a container count and subtract the other suppliers' deliveries")
