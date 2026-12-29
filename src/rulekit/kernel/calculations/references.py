"""Calendar periods, measured rates, points and angular reference systems."""

from __future__ import annotations

import calendar
from datetime import date, timedelta
from fractions import Fraction as F
import math

from .results import Computed, conventions
from .values import require
from ..dimensions import conversion_factor


def label(ctx, table, value):
    return next(
        " ".join(words) for words, key in ctx.reg.notation.terms[table].items() if key == str(value)
    )


def civil(ctx, d):
    action = d["action"]
    if action in ("leap", "days"):
        y = int(d["year"])
        require(1 <= y <= 9999)
        leap = calendar.isleap(y)
        return leap if action == "leap" else 365 + int(leap)

    def point(key, i):
        if key in d:
            return date.fromisoformat(d[key])
        return date(*[int(d[x + i]) for x in "ymd"])

    start = point("start", "1")
    if action == "weekday":
        return label(ctx, "weekdayLabel", start.weekday()).capitalize()
    if action == "ordinal":
        return start.timetuple().tm_yday
    if action == "recall":
        return start.isoformat()
    if action == "shift":
        amount = int(d["amount"]) * int(d["direction"])
        if d["period"] in ("month", "year"):
            y, m = divmod(
                start.year * 12 + start.month - 1 + amount * (12 if d["period"] == "year" else 1),
                12,
            )
            return date(y, m + 1, start.day).isoformat()
        return (start + timedelta(days=amount * (7 if d["period"] == "week" else 1))).isoformat()
    end = point("end", "2")
    if action == "end":
        return end.isoformat()
    return elapsed(start, end, d["period"])


def elapsed(start, end, period):
    a, b = sorted((start, end))
    if period in ("month", "year"):
        require(a.day == b.day, "specify the partial calendar period convention")
        months = (b.year - a.year) * 12 + b.month - a.month
        return F(months, 12) if period == "year" else months
    return F((b - a).days, 7 if period == "week" else 1)


def minutes(pair, mer):
    h, m = map(int, pair.split(":"))
    require(m < 60 and (1 <= h <= 12 if mer is not None else h < 24))
    return ((h % 12 + int(mer)) if mer is not None else h) * 60 + m


def clock(ctx, d):
    def render(t, fmt):
        h, m = divmod(t, 60)
        require(fmt in (12, 24))
        if fmt == 24:
            return f"{h:02}:{m:02}"
        return f"{h % 12 or 12}:{m:02} " + label(ctx, "meridian", 12 * (h // 12)).upper()

    start = minutes(d["time"], d.get("mer"))
    action = d["action"]
    if action == "format":
        return render(start, int(d["display"]))
    if action == "offset":
        n = int(d["amount"]) * int(d["scale"]) * int(d["direction"])
        days, t = divmod(start + n, 1440)
        return Computed(
            render(t, 12 if "mer" in d else 24) + (f" ({days:+} d)" if days else ""),
            structured={"kind": "clock", "minutes": t, "day_offset": days},
        )
    end = minutes(d["end"], d.get("endMer"))
    if action == "end":
        return render(end, 12 if "endMer" in d else 24)
    require(end >= start, "an overnight interval needs a day boundary")
    if action == "minutes":
        return end - start
    return "%d h %02d min" % divmod(end - start, 60)


def coordinates(ctx, d):
    action = d["action"]
    if "first" in d:
        prefix = "globe_" if action in ("bearing", "latitude", "longitude") else "point_"
        x, y = d[prefix + d["first"]]
        if action in ("latitude", "longitude"):
            require(abs(F(x)) <= 90 and abs(F(y)) <= 180)
            return F(x if action == "latitude" else y)
        u, v = d[prefix + d["second"]]
    else:
        x, y, u, v = [d[k] for k in "xyuv"]
    x, y, u, v = map(F, (x, y, u, v))
    if action == "distance":
        return math.hypot(u - x, v - y)
    if action == "slope":
        return (v - y) / (u - x)
    if action == "midpoint":
        a, b = (x + u) / 2, (y + v) / 2
        return Computed(
            f"({a}, {b})", structured={"kind": "point", "coordinates": [str(a), str(b)]}
        )
    require(max(abs(x), abs(u)) < 90 and max(abs(y), abs(v)) <= 180)
    a, b, c = map(math.radians, (x, u, v - y))
    north = math.cos(a) * math.sin(b) - math.sin(a) * math.cos(b) * math.cos(c)
    east = math.sin(c) * math.cos(b)
    require(math.hypot(east, north) > 1e-12, "no unique initial direction")
    return Computed(
        math.degrees(math.atan2(east, north)) % 360,
        unit="°",
        conventions=(
            (
                (
                    "latitude-first",
                    "Use latitude, longitude in degrees and an initial bearing clockwise from north.",
                ),
            )
            if "first" not in d
            else ()
        ),
    )


def factor(ctx, source, target, dimension):
    category = {
        "length": "length_measure",
        "time": "time_unit",
        "mass": "mass_unit",
        "volume": "volume_unit",
        "data": "data_storage_unit",
    }.get(dimension)
    require(category or dimension == "angle")
    if dimension == "angle":
        require({source, target} <= set(ctx.reg.notation.terms["angleScale"].values()))
    f = conversion_factor(ctx.reg, source, target, category=category)
    require(f is not None, "no compatible conversion path")
    # The conversion graph stores doubles, including rounded inverse edges.
    # Only exact integral multipliers preserve the rational input here.
    return F(int(f)) if f.is_integer() and abs(f) < 2**53 else f


def conversion(ctx, d):
    action = d.get("action")
    if action == "decimal":
        m, s = F(d["arcmin"]), F(d["arcsec"])
        require(0 <= m < 60 and 0 <= s < 60)
        sign = -1 if d["angle"].startswith("-") else 1
        return F(d["angle"]) + sign * (m / 60 + s / 3600)
    if action == "components":
        require(d["source"] == "degree")
        n, r = divmod(abs(F(d.get("angle", d.get("amount", "")))) * 3600, 3600)
        m, s = divmod(r, 60)
        negative = d.get("angle", d.get("amount", "")).startswith("-")
        return Computed(
            ("-" if negative else "") + f"{n}° {m}′ {s}″",
            structured={
                "kind": "dms",
                "negative": negative,
                "degrees": int(n),
                "minutes": int(m),
                "seconds": str(s),
            },
        )
    dim = d.get("measure", "speed")
    require(d.get("requested", dim) == dim)
    if "amount" not in d and "angle" in d:
        require(action == "recall")
        return conversion(ctx, {**d, "action": "decimal"})
    n, src = F(d["amount"]), d["source"]
    if dim == "temperature":
        require(src in ctx.reg.notation.terms["temperatureScale"].values())
    elif dim == "speed":
        factor(ctx, src, src, "length")
        factor(ctx, d["clockUnit"], d["clockUnit"], "time")
    else:
        factor(ctx, src, src, dim)
        require("clockUnit" not in d)
    if action == "recall":
        return Computed(n, unit=src + ("/" + d["clockUnit"] if "clockUnit" in d else ""))
    if action in ("sin", "cos", "tan"):
        require(dim == "angle" and src in ("degree", "radian"))
        arg = math.radians(n) if src == "degree" else float(n)
        require(action != "tan" or abs(math.cos(arg)) > 1e-14)
        return getattr(math, action)(arg)
    target = d["target"]
    if dim == "temperature":
        offset, scale = ctx.reg.affine_scales[src, target]
        return Computed((float(n) + offset) * scale, unit=target)
    if dim == "speed":
        return Computed(
            n
            * factor(ctx, src, target, "length")
            / factor(ctx, d["clockUnit"], d["perUnit"], "time"),
            unit=target + "/" + d["perUnit"],
        )
    result = n * factor(ctx, src, target, dim)
    policy = conventions(ctx.reg, "unit", src, target)
    policy += (
        (("storage-binary", "Apply the project’s binary storage factors."),)
        if dim == "data"
        else ()
    )
    return Computed(result if dim != "angle" else float(result), unit=target, conventions=policy)


OPERATIONS = {"civil": civil, "clock": clock, "coordinates": coordinates, "conversion": conversion}
