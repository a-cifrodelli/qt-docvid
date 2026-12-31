"""Organic easing curves, curved cursor trajectories, speed-ramping, and deterministic typing cadence."""
from __future__ import annotations

import math
import random
from collections.abc import Callable


def clamp01(t: float) -> float:
    """Clamps a normalized time value into [0.0, 1.0]."""
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0
    return float(t)


def linear(t: float) -> float:
    return clamp01(t)


def ease_in_out_cubic(t: float) -> float:
    t = clamp01(t)
    if t < 0.5:
        return 4.0 * t * t * t
    return 1.0 - ((-2.0 * t + 2.0) ** 3) / 2.0


def ease_out_cubic(t: float) -> float:
    t = clamp01(t)
    return 1.0 - (1.0 - t) ** 3


def ease_out_quint(t: float) -> float:
    t = clamp01(t)
    return 1.0 - (1.0 - t) ** 5


def ease_out_back(t: float, overshoot: float = 1.25) -> float:
    t = clamp01(t)
    c1 = overshoot
    c3 = c1 + 1.0
    return 1.0 + c3 * ((t - 1.0) ** 3) + c1 * ((t - 1.0) ** 2)


def spring_ease(t: float, *, damping: float = 0.86, frequency: float = 1.45) -> float:
    """
    Smooth damped spring curve normalized to hit exact endpoints: f(0)=0, f(1)=1.
    At damping ~0.86 it yields an organic, Screen-Studio-like settle with negligible overshoot.
    """
    t = clamp01(t)
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0

    omega = frequency * math.pi * 2.0
    decay = math.exp(-damping * omega * t)
    raw = 1.0 - decay * math.cos(omega * math.sqrt(max(0.01, 1.0 - damping * damping)) * t)

    # Normalize endpoint so t=1 hits exactly 1.0 smoothly
    end_decay = math.exp(-damping * omega)
    end_raw = 1.0 - end_decay * math.cos(omega * math.sqrt(max(0.01, 1.0 - damping * damping)))
    if abs(end_raw) < 1e-6:
        return ease_out_cubic(t)
    return raw / end_raw


EASINGS: dict[str, Callable[[float], float]] = {
    "linear": linear,
    "ease_in_out": ease_in_out_cubic,
    "ease_in_out_cubic": ease_in_out_cubic,
    "ease_out": ease_out_cubic,
    "ease_out_cubic": ease_out_cubic,
    "ease_out_quint": ease_out_quint,
    "ease_out_back": ease_out_back,
    "spring": spring_ease,
}


def resolve_easing(name_or_fn: str | Callable[[float], float]) -> Callable[[float], float]:
    if callable(name_or_fn):
        return name_or_fn
    key = str(name_or_fn).strip().lower()
    if key not in EASINGS:
        raise ValueError(f"Unknown easing '{name_or_fn}'. Available: {', '.join(sorted(EASINGS))}.")
    return EASINGS[key]


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def curved_cursor_path(
    p0: tuple[float, float],
    p1: tuple[float, float],
    t: float,
    *,
    arc: float = 0.14,
) -> tuple[float, float]:
    """
    Evaluates a cubic Bezier path between `p0` and `p1` with a subtle lateral arc,
    avoiding robotic straight-line pointer movements.
    """
    u = clamp01(t)
    x0, y0 = p0
    x1, y1 = p1
    dx = x1 - x0
    dy = y1 - y0
    dist = math.hypot(dx, dy)
    if dist < 1.0:
        return (lerp(x0, x1, u), lerp(y0, y1, u))

    # Unit perpendicular vector (gentle downward/rightward human wrist curve)
    nx = -dy / dist
    ny = dx / dist
    offset = min(dist * arc, 95.0)
    if ny < 0:
        nx, ny = -nx, -ny

    c1x = x0 + dx * 0.28 + nx * offset
    c1y = y0 + dy * 0.28 + ny * offset
    c2x = x0 + dx * 0.72 + nx * offset * 0.55
    c2y = y0 + dy * 0.72 + ny * offset * 0.55

    inv = 1.0 - u
    x = (
        inv**3 * x0
        + 3.0 * inv**2 * u * c1x
        + 3.0 * inv * u**2 * c2x
        + u**3 * x1
    )
    y = (
        inv**3 * y0
        + 3.0 * inv**2 * u * c1y
        + 3.0 * inv * u**2 * c2y
        + u**3 * y1
    )
    return (x, y)


def speed_ramp_positions(
    num_source: int,
    num_output: int,
    *,
    ramp_ratio: float = 0.18,
) -> tuple[list[float], list[float]]:
    """
    Maps `num_output` output frame indices onto continuous positions in `[0, num_source - 1]`
    with a smooth ease-in / cruise / ease-out speed ramp (1x -> N x -> 1x).

    Returns `(positions, instant_speeds)` where `instant_speeds[i]` is the relative speed
    multiplier at frame `i` (normalized against the average uniform speed).
    """
    if num_output <= 0:
        return ([], [])
    if num_source <= 1 or num_output == 1:
        return ([float(max(0, num_source - 1))] * num_output, [1.0] * num_output)

    ramp = max(0.0, min(0.45, float(ramp_ratio)))
    # Smooth velocity profile v(u): ramps up from 0.25 to 1.0 over [0, ramp], cruises at 1.0,
    # ramps down to 0.25 over [1-ramp, 1].
    min_vel = 0.25
    raw_vels: list[float] = []
    for i in range(num_output):
        u = i / max(1, num_output - 1)
        if ramp > 0.0 and u < ramp:
            s = ease_in_out_cubic(u / ramp)
            v = lerp(min_vel, 1.0, s)
        elif ramp > 0.0 and u > 1.0 - ramp:
            s = ease_in_out_cubic((1.0 - u) / ramp)
            v = lerp(min_vel, 1.0, s)
        else:
            v = 1.0
        raw_vels.append(v)

    # Integrate velocity profile cumulatively and normalize onto [0, num_source - 1]
    cum: list[float] = [0.0]
    for i in range(1, num_output):
        cum.append(cum[-1] + 0.5 * (raw_vels[i - 1] + raw_vels[i]))

    total_area = cum[-1] if cum[-1] > 0.0 else 1.0
    max_src = float(num_source - 1)
    positions = [(c / total_area) * max_src for c in cum]

    mean_vel = sum(raw_vels) / len(raw_vels)
    avg_speed = max_src / max(1, num_output - 1)
    instant_speeds = [max(1.0, (v / max(1e-6, mean_vel)) * avg_speed) for v in raw_vels]
    return (positions, instant_speeds)


def typing_delays_ms(
    text: str,
    *,
    cps: float = 14.0,
    seed: int = 42,
) -> list[int]:
    """
    Generates deterministic, human-like per-character delays in milliseconds.
    Spaces and punctuation add subtle natural rhythm without ever feeling sluggish.
    """
    if not text:
        return []
    base_ms = 1000.0 / max(1.0, float(cps))
    rng = random.Random(seed ^ (len(text) * 2654435761))
    delays: list[int] = []
    min_delay = max(1, int(round(min(18.0, base_ms * 0.55))))
    for idx, ch in enumerate(text):
        jitter = rng.uniform(0.72, 1.28)
        delay = base_ms * jitter
        if ch in (" ", "\t"):
            delay *= 1.15
        elif ch in (".", ",", ":", ";", "/", "-", "_"):
            delay *= 1.32
        elif idx > 0 and text[idx - 1] == ch:
            delay *= 0.82
        delays.append(max(min_delay, int(round(delay))))
    return delays
