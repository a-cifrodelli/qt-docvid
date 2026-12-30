"""Unit tests for easing curves, curved cursor paths, typing cadence, and time distillation."""
from __future__ import annotations

from qt_docvid.compositor import VisualPreset, register_preset, resolve_preset
from qt_docvid.distill import FrameBuffer, SampledFrame, collapse_idle_runs, distill_samples
from qt_docvid.easing import (
    curved_cursor_path,
    ease_in_out_cubic,
    ease_out_cubic,
    resolve_easing,
    speed_ramp_positions,
    spring_ease,
    typing_delays_ms,
)
from qt_docvid.pacing import PACING_PROFILES, PacingProfile, register_pacing, resolve_pacing


def test_pacing_profiles_and_custom_registration():
    assert set(PACING_PROFILES).issuperset({"snappy", "balanced", "cinematic"})
    assert resolve_pacing("snappy").scaled_ms(500) < resolve_pacing("balanced").scaled_ms(500)
    assert resolve_pacing("cinematic").scaled_ms(500) > resolve_pacing("balanced").scaled_ms(500)

    custom = register_pacing(PacingProfile(name="test_fast", speed_scale=0.5, move_ms=200))
    assert resolve_pacing("test_fast") == custom
    assert custom.scaled_ms(400) == 200

    custom_preset = register_preset(
        VisualPreset(
            name="test_brand",
            bg_start="#010203",
            bg_mid="#040506",
            bg_end="#070809",
            glow_primary="#10B981",
            glow_secondary="#38BDF8",
        )
    )
    assert resolve_preset("test_brand") == custom_preset


def test_easing_endpoints_and_monotonicity():
    for name in ("linear", "ease_in_out", "ease_out", "ease_out_quint", "spring"):
        fn = resolve_easing(name)
        assert abs(fn(0.0) - 0.0) < 1e-6
        assert abs(fn(1.0) - 1.0) < 1e-6
        assert 0.0 < fn(0.5) < 1.2

    assert ease_in_out_cubic(0.5) == 0.5
    assert ease_out_cubic(0.5) > 0.5
    assert abs(spring_ease(1.0) - 1.0) < 1e-6


def test_curved_cursor_path_hits_endpoints_with_lateral_arc():
    p0 = (100.0, 100.0)
    p1 = (500.0, 100.0)
    assert curved_cursor_path(p0, p1, 0.0) == p0
    assert curved_cursor_path(p0, p1, 1.0) == p1

    mid = curved_cursor_path(p0, p1, 0.5, arc=0.15)
    assert 250.0 < mid[0] < 350.0
    # Non-zero lateral arc avoids robotic straight line
    assert abs(mid[1] - 100.0) > 5.0


def test_typing_delays_are_deterministic_and_bounded():
    d1 = typing_delays_ms("hello, world!", cps=15.0, seed=42)
    d2 = typing_delays_ms("hello, world!", cps=15.0, seed=42)
    assert d1 == d2
    assert len(d1) == len("hello, world!")
    assert all(18 <= ms <= 250 for ms in d1)


def test_speed_ramp_positions_monotonic_and_smooth():
    positions, speeds = speed_ramp_positions(100, 30, ramp_ratio=0.2)
    assert len(positions) == 30
    assert len(speeds) == 30
    assert positions[0] == 0.0
    assert abs(positions[-1] - 99.0) < 1e-6
    assert all(positions[i] <= positions[i + 1] for i in range(len(positions) - 1))
    # Middle cruise speed should exceed entry/exit ramp speed
    assert speeds[15] > speeds[0]
    assert speeds[15] > speeds[-1]


def test_frame_buffer_deduplicates_identical_bytes():
    buf = FrameBuffer()
    buf.append("imgA", b"AAAA", 0.0)
    buf.append("imgA_dup", b"AAAA", 100.0)
    buf.append("imgB", b"BBBB", 200.0)
    assert len(buf) == 3
    assert len(buf.images) == 2
    assert buf.samples[0].image_index == buf.samples[1].image_index
    assert buf.samples[2].image_index != buf.samples[0].image_index


def test_collapse_idle_runs_and_distill_samples():
    # 0..2000ms identical idle run, then 2100..2600ms active ticks
    samples: list[SampledFrame] = []
    for i in range(21):
        samples.append(SampledFrame(timestamp_ms=float(i * 100), image_index=0, content_hash=b"idle"))
    for j in range(1, 7):
        samples.append(
            SampledFrame(timestamp_ms=2000.0 + j * 100.0, image_index=j, content_hash=f"act{j}".encode())
        )

    compacted, removed = collapse_idle_runs(samples, max_idle_ms=250.0)
    assert removed >= 1700.0
    assert compacted[-1].image_index == 6
    assert len(compacted) < len(samples)

    result = distill_samples(samples, fps=30, target_duration_ms=800.0, skip_idle=True, max_idle_ms=250.0)
    assert len(result.frames) == 24  # 0.8s @ 30fps
    assert result.idle_removed_ms >= 1700.0
    assert result.effective_speed > 2.5
    assert result.frames[0].image_index == 0
    assert result.frames[-1].image_index == 6
