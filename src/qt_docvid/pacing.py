"""Configurable pacing profiles to modulate showcase rhythm globally or per scene."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PacingProfile:
    """
    Controls default animation durations and typing cadence across a showcase scene.
    Use `speed_scale < 1.0` for snappier clips or `> 1.0` for calmer cinematic pacing.
    """

    name: str
    speed_scale: float = 1.0
    move_ms: int = 480
    click_hold_ms: int = 240
    typing_cps: float = 15.0
    zoom_ms: int = 540
    focus_ms: int = 520
    effect_fade_ms: int = 230
    card_ms: int = 1350
    cursor_arc: float = 0.14
    max_typing_duration_ms: float | None = 8000.0

    def scaled_ms(self, ms: int) -> int:
        return max(0, int(round(float(ms) * max(0.15, float(self.speed_scale)))))


PACING_PROFILES: dict[str, PacingProfile] = {
    "snappy": PacingProfile(
        name="snappy",
        speed_scale=0.80,
        move_ms=340,
        click_hold_ms=160,
        typing_cps=22.0,
        zoom_ms=380,
        focus_ms=360,
        effect_fade_ms=170,
        card_ms=950,
        cursor_arc=0.11,
        max_typing_duration_ms=5500.0,
    ),
    "balanced": PacingProfile(
        name="balanced",
        speed_scale=1.0,
        move_ms=480,
        click_hold_ms=240,
        typing_cps=15.0,
        zoom_ms=540,
        focus_ms=520,
        effect_fade_ms=230,
        card_ms=1350,
        cursor_arc=0.14,
        max_typing_duration_ms=8000.0,
    ),
    "cinematic": PacingProfile(
        name="cinematic",
        speed_scale=1.22,
        move_ms=620,
        click_hold_ms=340,
        typing_cps=12.0,
        zoom_ms=700,
        focus_ms=680,
        effect_fade_ms=300,
        card_ms=1700,
        cursor_arc=0.17,
        max_typing_duration_ms=11000.0,
    ),
}


def register_pacing(profile: PacingProfile) -> PacingProfile:
    """Registers a custom `PacingProfile` by name so config, `@scene`, and CLI can reference it."""
    PACING_PROFILES[profile.name.strip().lower()] = profile
    return profile


def resolve_pacing(name_or_profile: str | PacingProfile) -> PacingProfile:
    if isinstance(name_or_profile, PacingProfile):
        return name_or_profile
    key = str(name_or_profile).strip().lower()
    if key not in PACING_PROFILES:
        raise ValueError(
            f"Unknown pacing profile '{name_or_profile}'. Available: {', '.join(sorted(PACING_PROFILES))}."
        )
    return PACING_PROFILES[key]
