"""Apply a scoped frequency to a horizon under the caller's conversion policy."""

from __future__ import annotations

from dataclasses import dataclass

from ....kernel.evaluate import evaluate
from ....kernel.rate_calculation import apply_rate, duration_with_cadence


@dataclass(frozen=True)
class RecurringSchedule:
    value: float
    period: str

    def total(
        self,
        ctx,
        duration: float,
        unit: str,
        *,
        allow_cadence: bool,
        periods_source: str,
        source: str,
        agents: float | None = None,
    ) -> float | None:
        """Keep the period conversion and all multipliers visible to accounting."""
        if allow_cadence:
            periods = duration_with_cadence(
                duration, unit, self.period, ctx.reg, ctx.log, source=periods_source
            )
        else:
            # A stock loss requires a fixed conversion. Never assume a month length.
            factor = ctx.reg.unit_conversion_factor(unit, self.period, allow_cadence=False)
            if factor is None:
                return None
            periods = evaluate(
                "duration * factor", dict(duration=duration, factor=factor), ctx.log, source=periods_source
            )
        if periods is None or periods <= 0:
            return None
        if agents is None:
            return apply_rate(self, periods, ctx.log, source=source)
        return evaluate(
            "agents * rate * periods",
            dict(agents=agents, rate=self.value, periods=periods),
            ctx.log,
            source=source,
        )
