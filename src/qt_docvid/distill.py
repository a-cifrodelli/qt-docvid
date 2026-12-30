"""Smart Fast-Forward and Time Distillation engine for compressing slow real computations."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

from qt_docvid.easing import speed_ramp_positions


@dataclass
class SampledFrame:
    """A single sampled UI frame captured during a live/async operation."""

    timestamp_ms: float
    image_index: int
    content_hash: bytes


@dataclass
class DistilledFrame:
    """An output frame emitted after idle collapsing and speed-ramp resampling."""

    image_index: int
    source_timestamp_ms: float
    instant_speed: float
    progress: float  # 0.0 -> 1.0 across the distilled segment


@dataclass
class DistillResult:
    """Output of the time distillation pass with compression metadata."""

    frames: list[DistilledFrame]
    source_duration_ms: float
    active_duration_ms: float
    output_duration_ms: float
    idle_removed_ms: float
    effective_speed: float
    unique_images_count: int
    source_sample_count: int


class FrameBuffer:
    """
    Memory-efficient deduplicating buffer for sampled UI images during slow waits.
    Stores unique QImages keyed by fast blake2b content hash so long idle periods
    consume virtually zero RAM.
    """

    def __init__(self) -> None:
        self.images: list[Any] = []
        self._hash_to_index: dict[bytes, int] = {}
        self.samples: list[SampledFrame] = []

    def append(self, image: Any, raw_bytes: bytes, timestamp_ms: float) -> SampledFrame:
        digest = hashlib.blake2b(raw_bytes, digest_size=16).digest()
        idx = self._hash_to_index.get(digest)
        if idx is None:
            idx = len(self.images)
            self.images.append(image)
            self._hash_to_index[digest] = idx
        sample = SampledFrame(timestamp_ms=float(timestamp_ms), image_index=idx, content_hash=digest)
        self.samples.append(sample)
        return sample

    def get_image(self, image_index: int) -> Any:
        return self.images[image_index]

    def __len__(self) -> int:
        return len(self.samples)


def collapse_idle_runs(
    samples: list[SampledFrame],
    *,
    max_idle_ms: float = 300.0,
) -> tuple[list[SampledFrame], float]:
    """
    Collapses consecutive visually identical runs longer than `max_idle_ms`.
    Returns `(compacted_samples_with_rebased_timestamps, total_idle_removed_ms)`.
    """
    if len(samples) <= 2:
        return (list(samples), 0.0)

    max_idle = max(0.0, float(max_idle_ms))
    out: list[SampledFrame] = []
    removed_ms = 0.0

    i = 0
    n = len(samples)
    while i < n:
        j = i + 1
        while j < n and samples[j].content_hash == samples[i].content_hash:
            j += 1

        run_len = j - i
        if run_len == 1:
            s = samples[i]
            out.append(
                SampledFrame(
                    timestamp_ms=max(0.0, s.timestamp_ms - removed_ms),
                    image_index=s.image_index,
                    content_hash=s.content_hash,
                )
            )
        else:
            start_t = samples[i].timestamp_ms
            end_t = samples[j - 1].timestamp_ms
            run_dur = max(0.0, end_t - start_t)

            if run_dur <= max_idle:
                for k in range(i, j):
                    s = samples[k]
                    out.append(
                        SampledFrame(
                            timestamp_ms=max(0.0, s.timestamp_ms - removed_ms),
                            image_index=s.image_index,
                            content_hash=s.content_hash,
                        )
                    )
            else:
                # Keep samples within the allowed `max_idle` budget and trim the excess
                cutoff_t = start_t + max_idle
                kept_any = False
                for k in range(i, j):
                    s = samples[k]
                    if s.timestamp_ms <= cutoff_t or not kept_any:
                        out.append(
                            SampledFrame(
                                timestamp_ms=max(0.0, s.timestamp_ms - removed_ms),
                                image_index=s.image_index,
                                content_hash=s.content_hash,
                            )
                        )
                        kept_any = True
                excess = run_dur - max_idle
                removed_ms += excess
                # Keep the boundary frame at the end of the compacted idle window
                last_s = samples[j - 1]
                out.append(
                    SampledFrame(
                        timestamp_ms=max(0.0, last_s.timestamp_ms - removed_ms),
                        image_index=last_s.image_index,
                        content_hash=last_s.content_hash,
                    )
                )
        i = j

    return (out, removed_ms)


def distill_samples(
    samples: list[SampledFrame],
    *,
    fps: int = 60,
    target_duration_ms: float | None = None,
    speed: float | None = None,
    skip_idle: bool = True,
    max_idle_ms: float = 300.0,
    ramp_ratio: float = 0.18,
) -> DistillResult:
    """
    Compresses a sampled live-recording buffer into an exact sequence of `fps`-paced
    output frames with optional idle removal and smooth ease-in/ease-out speed ramping.
    """
    if not samples:
        return DistillResult(
            frames=[],
            source_duration_ms=0.0,
            active_duration_ms=0.0,
            output_duration_ms=0.0,
            idle_removed_ms=0.0,
            effective_speed=1.0,
            unique_images_count=0,
            source_sample_count=0,
        )

    unique_count = len({s.image_index for s in samples})
    t_start = samples[0].timestamp_ms
    t_end = samples[-1].timestamp_ms
    source_duration_ms = max(1000.0 / max(1, fps), t_end - t_start)

    if skip_idle:
        working, idle_removed_ms = collapse_idle_runs(samples, max_idle_ms=max_idle_ms)
    else:
        working, idle_removed_ms = list(samples), 0.0

    active_start = working[0].timestamp_ms
    active_end = working[-1].timestamp_ms
    active_duration_ms = max(1000.0 / max(1, fps), active_end - active_start)

    if target_duration_ms is not None and target_duration_ms > 0:
        # Don't artificially stretch a short active capture beyond its real duration
        desired_ms = min(float(target_duration_ms), source_duration_ms)
    elif speed is not None and speed > 0:
        desired_ms = active_duration_ms / float(speed)
    else:
        desired_ms = active_duration_ms

    min_output_ms = max(200.0, (1000.0 / max(1, fps)) * 2.0)
    output_duration_ms = max(min_output_ms, desired_ms)
    num_output = max(1, int(round((output_duration_ms / 1000.0) * fps)))
    effective_speed = max(1.0, source_duration_ms / max(1.0, output_duration_ms))

    # Build a timestamp-lookup list for mapping continuous time onto nearest sampled frame
    positions, rel_speeds = speed_ramp_positions(
        len(working),
        num_output,
        ramp_ratio=ramp_ratio,
    )

    # Normalize instant speeds around the true effective compression factor
    mean_rel = sum(rel_speeds) / max(1, len(rel_speeds))
    scale_to_effective = effective_speed / max(1e-6, mean_rel)

    frames: list[DistilledFrame] = []
    max_idx = len(working) - 1
    for out_i, (pos, r_spd) in enumerate(zip(positions, rel_speeds, strict=True)):
        src_idx = min(max_idx, max(0, int(round(pos))))
        sample = working[src_idx]
        progress = out_i / max(1, num_output - 1) if num_output > 1 else 1.0
        frames.append(
            DistilledFrame(
                image_index=sample.image_index,
                source_timestamp_ms=sample.timestamp_ms,
                instant_speed=max(1.0, round(r_spd * scale_to_effective, 2)),
                progress=progress,
            )
        )

    return DistillResult(
        frames=frames,
        source_duration_ms=round(source_duration_ms, 1),
        active_duration_ms=round(active_duration_ms, 1),
        output_duration_ms=round((num_output / max(1, fps)) * 1000.0, 1),
        idle_removed_ms=round(idle_removed_ms, 1),
        effective_speed=round(effective_speed, 2),
        unique_images_count=unique_count,
        source_sample_count=len(samples),
    )
