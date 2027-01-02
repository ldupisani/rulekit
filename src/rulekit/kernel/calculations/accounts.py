"""Period-specific schedules and exact adjustments on a single identified bill."""

from fractions import Fraction as F
from math import ceil

from .references import factor
from .results import Computed
from .values import require


def finance(ctx, d):
    op = d["action"]

    def n(key):
        return F(d[key])

    for key in ("principal", "cost", "selling", "variable", "contribution", "residual", "proceeds"):
        if key in d:
            require(n(key) >= 0)
    if op in ("cost", "residual", "proceeds"):
        return n(op)
    if op in ("break_even", "margin"):
        margin = n("selling") - n("variable")
        if op == "margin":
            return margin
        require(margin > 0 and n("fixed") >= 0)
        return Computed(ceil(n("fixed") / margin), (("unit-contribution", margin),))
    if op == "return":
        require(n("cost") > 0)
        return Computed((n("proceeds") - n("cost")) * 100 / n("cost"), unit="%")
    years = int(d["years"])
    require(0 < years <= 100, "invalid or out-of-range horizon")
    if op == "growth":
        require(n("cost") > 0 and n("proceeds") >= 0)
        return Computed((float(n("proceeds") / n("cost")) ** (1 / years) - 1) * 100, unit="%")
    if op == "depreciate":
        require(n("cost") >= n("residual") >= 0)
        return (n("cost") - n("residual")) / years
    months = years * 12
    if op == "payments":
        return months
    if op == "contributions":
        return months * n("contribution")
    r = n("rate") / 100
    require(0 <= r <= 10)
    if op == "present":
        return Computed(
            n("proceeds") / (1 + r) ** years,
            conventions=()
            if ctx.premises
            else (("effective-rate", "Discount annually at the given effective rate."),),
        )
    monthly = r / 12
    schedule = (
        (
            (
                "end-month",
                "Use nominal annual interest compounded monthly and equal end-of-month payments.",
            ),
        )
        if not ctx.premises or "cadence" in d
        else ()
    )
    if ctx.premises and "cadence" not in d:
        require("timing" in d and "schedule" in d)
    # Keep period arithmetic exact, but avoid unbounded ratios in the display.
    require(monthly.denominator <= 10**6)
    growth = (1 + monthly) ** months
    annuity = (growth - 1) / monthly if monthly else F(months)
    steps = (("monthly-rate", monthly), ("period-count", months))
    if op == "savings":
        if "opening" not in d:
            schedule += (("initial-zero", "The savings account starts at zero."),)
        total = F(d.get("opening", 0)) * growth + n("contribution") * annuity
    else:
        total = n("principal") * growth / annuity
    if max(total.numerator.bit_length(), total.denominator.bit_length()) > 1000:
        total = float(total)
    return Computed(total, steps, schedule)


def invoice(ctx, d):
    from ..evaluate import evaluate

    count = int(d.get("count", 1))
    base = F(d["price"]) * count
    evaluate("price * count", {"price": float(d["price"]), "count": count},
             ctx.log, source="invoice")
    require(base >= 0 and count > 0)
    require(d.get("basis") != "net" or "discount" in d, "missing discount for the stated tax basis")
    if "tax" in d and "tip" in d:
        raise ValueError("specify the basis for the combined tip and tax")
    action = d["action"]
    parts = adjustments(
        base, {key: F(d[key]) / 100 for key in ("discount", "tax", "tip") if key in d}
    )
    if action == "share":
        return split_bill(ctx, d, parts)
    return Computed(parts[action], tuple(parts.items()), unit="$")


def adjustments(base, rates):
    """Each adjustment has a basis. The discount precedes a net-price tax."""
    parts = {"original": base}
    for role in ("discount", "tax", "tip"):
        if role in rates:
            pct = rates[role]
            require(0 <= pct <= 1)
            parts[role] = base * pct
            if role == "discount":
                base -= parts[role]
                parts["subtotal"] = base
    total = base + parts.get("tax", 0) + parts.get("tip", 0)
    parts["total"] = total
    return parts


def split_bill(ctx, d, parts):
    total = parts["total"]
    assumptions = ()
    allocation = None
    size = int(d["people"])
    require(size > 0)
    if "allocation" not in d or not ctx.premises:
        assumptions = (
            (
                "equal-share",
                "Split the adjusted total equally. The exact share precedes cent allocation.",
            ),
        )
    value = total / size
    # A labelled payment illustration never changes the exact mathematical share.
    if (value * 100).denominator != 1:
        cents = round(100 * total)
        low, extra = divmod(cents, size)
        allocation = {
            "kind": "payment-example",
            "rounding": "nearest cent, ties to even",
            "total_cents": cents,
            "lower_cents": low,
            "lower_count": size - extra,
            "upper_cents": low + 1,
            "upper_count": extra,
        }
        parts["illustrative-cent-allocation"] = allocation
    return Computed(value, tuple(parts.items()), assumptions, "$", allocation)


def scale(ctx, d):
    recipe = d["action"] == "recipe"
    size = int(d["servings" if recipe else "count"])
    amount = F(d["amount" if recipe else "price"])
    requested = int(d["requested"])
    require(size > 0 and requested > 0 and amount >= 0)
    assumptions = (
        ()
        if requested == size or d.get("unit_quote")
        else (("proportional-scaling", "Assume a constant unit rate for the specified batch."),)
    )
    return Computed(amount * requested / size, (("unit-rate", amount / size),), assumptions)


def measured(ctx, d):
    op = d["action"]
    if op in ("distance", "fare"):
        require(F(d["distance"]) >= 0)
        quantity = F(d["distance"]) * factor(ctx, d["unit"], d["rateUnit"], "length")
        if op == "distance":
            return quantity
    else:
        require("unit" in d, "state a physical length unit for the site")
        unit = d["unit"]
        x = F(d["x"])
        require(x > 0)
        if op == "fill":
            power, quantity = 3, x**3
        else:
            y = F(d["y"])
            require(y > 0 and unit == d["unit2"])
            if op in ("area", "tile"):
                power, quantity = 2, x * y
            else:
                power, quantity = 1, 2 * (x + y)
            if op in ("area", "perimeter"):
                return quantity
        quantity *= factor(ctx, unit, d["rateUnit"], "length") ** power
    rate = F(d["rate"])
    require(rate >= 0)
    return Computed(rate * quantity, (("billable-measure", quantity), ("rate", rate)), unit="$")


OPERATIONS = {"finance": finance, "invoice": invoice, "scale": scale, "measured": measured}
