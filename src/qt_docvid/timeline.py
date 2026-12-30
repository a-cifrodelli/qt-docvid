"""Structured timeline state and JSON track export for compositor & external tool interop."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class RectF:
    """Logical window-space rectangle."""

    x: float
    y: float
    w: float
    h: float

    @property
    def cx(self) -> float:
        return self.x + self.w * 0.5

    @property
    def cy(self) -> float:
        return self.y + self.h * 0.5

    def expanded(self, pad: float) -> RectF:
        return RectF(self.x - pad, self.y - pad, self.w + pad * 2.0, self.h + pad * 2.0)

    def to_dict(self) -> dict[str, float]:
        return {
            "x": round(self.x, 2),
            "y": round(self.y, 2),
            "w": round(self.w, 2),
            "h": round(self.h, 2),
        }


@dataclass
class ClickRipple:
    """Active expanding translucent click ripple ring in window coordinates."""

    x: float
    y: float
    progress: float = 0.0  # 0.0 -> 1.0


@dataclass
class CursorState:
    """Current virtual pointer pose and ripple effects in window coordinates."""

    x: float = 0.0
    y: float = 0.0
    visible: bool = False
    pressed: bool = False
    press_scale: float = 1.0
    ripples: list[ClickRipple] = field(default_factory=list)


@dataclass
class CameraState:
    """Virtual camera center (window coordinates) and zoom factor."""

    center_x: float
    center_y: float
    zoom: float = 1.0


@dataclass
class BlurRegion:
    """Active selective blur over an ignored/secondary widget."""

    region_id: str
    rect: RectF
    radius: float = 12.0
    alpha: float = 1.0


@dataclass
class HighlightRegion:
    """Active vector glow highlight around a featured widget."""

    region_id: str
    rect: RectF
    color: str | None = None
    alpha: float = 1.0
    pulse: bool = True
    phase: float = 0.0


@dataclass
class SpotlightState:
    """Spotlight focus dimming everywhere outside the protagonist rect(s)."""

    rects: list[RectF] = field(default_factory=list)
    dim_opacity: float = 0.0
    padding: float = 8.0
    corner_radius: float = 10.0


@dataclass
class CaptionState:
    """Floating bottom/top caption pill overlay."""

    text: str = ""
    position: str = "bottom"  # "bottom" | "top"
    alpha: float = 0.0


@dataclass
class KeystrokeHudState:
    """Corner keystroke badge (e.g. 'Ctrl + Enter')."""

    label: str = ""
    alpha: float = 0.0


@dataclass
class SpeedBadgeState:
    """Animated fast-forward / distillation pill overlay."""

    label: str = "Fast-forward"
    speed_multiplier: float = 1.0
    alpha: float = 0.0
    phase: float = 0.0


@dataclass
class WatermarkState:
    """Optional subtle corner brand icon/watermark rendered over the canvas."""

    image_path: str = ""
    position: str = "bottom_left"  # "top_left" | "top_right" | "bottom_left" | "bottom_right"
    height: float = 34.0
    opacity: float = 0.68


@dataclass
class SlateCardState:
    """Full-canvas intro/outro HTML/CSS title card with optional logo, hero image, and Ken Burns zoom."""

    kind: str = "title"  # "title" | "outro"
    title: str = ""
    subtitle: str = ""
    badge: str = ""
    alpha: float = 0.0
    slide_px: float = 0.0
    logo_path: str = ""
    logo_height: float = 112.0
    background_image: str = ""
    bg_dim: float = 0.58
    bg_blur: float = 0.0
    bg_zoom: float = 1.0


@dataclass
class FrameState:
    """Complete compositor state for a single rendered output frame."""

    time_ms: float
    camera: CameraState
    cursor: CursorState
    blurs: list[BlurRegion] = field(default_factory=list)
    highlights: list[HighlightRegion] = field(default_factory=list)
    spotlight: SpotlightState = field(default_factory=SpotlightState)
    caption: CaptionState = field(default_factory=CaptionState)
    keystroke: KeystrokeHudState = field(default_factory=KeystrokeHudState)
    speed_badge: SpeedBadgeState = field(default_factory=SpeedBadgeState)
    watermark: WatermarkState | None = None
    card: SlateCardState | None = None


@dataclass
class TrackEvent:
    """Structured event recorded into `timeline.json` for external tool interoperability."""

    kind: str
    start_ms: float
    end_ms: float
    target: str = ""
    rect: dict[str, float] | None = None
    data: dict[str, Any] = field(default_factory=dict)


class TimelineTrack:
    """Accumulates semantic timeline metadata for `--export-track`."""

    def __init__(
        self,
        *,
        scene_id: str,
        theme: str,
        window_size: tuple[int, int],
        canvas_size: tuple[int, int],
        fps: int,
        preset: str,
    ) -> None:
        self.scene_id = scene_id
        self.theme = theme
        self.window_size = list(window_size)
        self.canvas_size = list(canvas_size)
        self.fps = fps
        self.preset = preset
        self.events: list[TrackEvent] = []
        self.total_frames: int = 0

    def add_event(
        self,
        kind: str,
        *,
        start_ms: float,
        end_ms: float,
        target: str = "",
        rect: RectF | None = None,
        data: dict[str, Any] | None = None,
    ) -> TrackEvent:
        ev = TrackEvent(
            kind=kind,
            start_ms=round(start_ms, 2),
            end_ms=round(end_ms, 2),
            target=target,
            rect=rect.to_dict() if rect is not None else None,
            data=dict(data or {}),
        )
        self.events.append(ev)
        return ev

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": "1.0",
            "scene_id": self.scene_id,
            "theme": self.theme,
            "window_size": self.window_size,
            "canvas_size": self.canvas_size,
            "fps": self.fps,
            "preset": self.preset,
            "total_frames": self.total_frames,
            "duration_ms": round((self.total_frames / max(1, self.fps)) * 1000.0, 2),
            "events": [asdict(ev) for ev in self.events],
        }

    def write_json(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")
        return path
