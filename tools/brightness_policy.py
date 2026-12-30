# SPDX-License-Identifier: GPL-3.0-or-later
"""Tablet brightness policy using the already-settled SensorProxy light level."""
from dataclasses import dataclass
import math


def clamp(level):
    return min(1.0, max(0.0, level))


@dataclass(frozen=True)
class Curve:
    panel_connector: str
    panel_min: int
    panel_max: int
    points: list
    panel_tick_ms: int
    takeover_s: float
    idle_ramp_s: float
    idle_delay_fraction: float
    idle_delay_if_blanking_disabled_s: float

    def __post_init__(self):
        if not (1 <= self.panel_min < self.panel_max and 25 <= self.panel_tick_ms <= 200
                and all(math.isfinite(x) and 0 < x <= 10 for x in (self.takeover_s, self.idle_ramp_s))
                and 0 < self.idle_delay_fraction < 1 and self.idle_delay_if_blanking_disabled_s > 0):
            raise ValueError("Invalid panel or transition limits")
        if (len(self.points) < 2 or not all(math.isfinite(x) and math.isfinite(y) and x >= 0 and 0 <= y <= 1
                                             for x, y in self.points)
                or self.points[0][1] != 0 or self.points[-1][1] != 1
                or any(x1 >= x2 or y1 > y2 for (x1, y1), (x2, y2) in zip(self.points, self.points[1:]))):
            raise ValueError("Expected increasing lux and nondecreasing levels from zero to one")

    def ambient(self, lux):
        if lux <= self.points[0][0]:
            return 0.0
        for (x1, y1), (x2, y2) in zip(self.points, self.points[1:]):
            if lux <= x2:
                at = (math.log1p(lux) - math.log1p(x1)) / (math.log1p(x2) - math.log1p(x1))
                return y1 + (y2 - y1) * at
        return 1.0

    def raw(self, level):
        return self.panel_min + round(clamp(level) * (self.panel_max - self.panel_min))


class Transition:
    """A time-based change of mode. Ambient lux already glides upstream."""
    def __init__(self, value):
        self.target = self.start = value
        self.since = 0

    def value(self, now, seconds):
        t = clamp((now - self.since) / seconds)
        weight = t * t * (3 - 2 * t)
        return self.start + (self.target - self.start) * weight

    def retarget(self, now, seconds, value):
        if value != self.target:
            self.start = self.value(now, seconds)
            self.target, self.since = value, now
        return self.value(now, seconds)


class Policy:
    def __init__(self, curve, raw_initial):
        self.curve = curve
        self.initial = clamp((raw_initial - curve.panel_min) / (curve.panel_max - curve.panel_min))
        self.start = Transition(0.0)
        self.idle = Transition(0.0)
        self.offset = 0.0

    def step(self, now, lux, manual, dim, idle_cap):
        ambient = self.curve.ambient(lux)
        if manual is not None:
            self.offset = clamp(manual) - ambient
        active = clamp(ambient + self.offset)
        weight = self.idle.retarget(now, self.curve.idle_ramp_s, float(dim))
        desired = active + (min(active, idle_cap) - active) * weight
        takeover = self.start.retarget(now, self.curve.takeover_s, 1.0)
        level = self.initial + (desired - self.initial) * takeover
        return {
            "raw_target": self.curve.raw(level),
            "ambient_level": round(ambient, 5),
            "manual_offset": round(self.offset, 5),
            "idle_weight": round(weight, 5),
        }
