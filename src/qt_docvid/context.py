"""Director context for zero-mutation redaction, showcase effects, smart actions, and fast-forward distillation."""
from __future__ import annotations

import math
import time
from collections.abc import Callable, Generator, Iterable
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from qt_docvid import qt_compat
from qt_docvid.compositor import QtCompositor, VisualPreset, grab_widget_hidpi
from qt_docvid.distill import FrameBuffer, distill_samples
from qt_docvid.easing import (
    curved_cursor_path,
    ease_in_out_cubic,
    ease_out_cubic,
    lerp,
    resolve_easing,
    spring_ease,
    typing_delays_ms,
)
from qt_docvid.pacing import PacingProfile, resolve_pacing
from qt_docvid.redaction import VisualRedactionEngine
from qt_docvid.timeline import (
    BlurRegion,
    CameraState,
    CaptionState,
    ClickRipple,
    CursorState,
    FrameState,
    HighlightRegion,
    KeystrokeHudState,
    RectF,
    SlateCardState,
    SpeedBadgeState,
    SpotlightState,
    TimelineTrack,
    WatermarkState,
)


@dataclass
class _ActiveBlur:
    region_id: str
    widget: Any
    radius: float
    alpha: float = 0.0


@dataclass
class _ActiveHighlight:
    region_id: str
    widget: Any
    color: str | None
    pulse: bool = True
    alpha: float = 0.0
    phase: float = 0.0


@dataclass
class _FastForwardSession:
    buffer: FrameBuffer
    start_wall: float
    target_duration_ms: float | None
    speed: float | None
    skip_idle: bool
    max_idle_ms: float
    sample_fps: int
    badge: str
    show_badge: bool
    ramp_ratio: float


class VideoContext:
    """
    Ergonomic showcase director passed to every `@scene` function.
    Mirrors `qt-docshot`'s `SceneContext` while adding zero-mutation visual placeholder redaction,
    60 fps camera/cursor/spotlight/blur/highlight effects, and smart fast-forward distillation.
    """

    def __init__(
        self,
        *,
        app: Any,
        scene_id: str,
        theme: str,
        size: tuple[int, int],
        canvas_size: tuple[int, int],
        fps: int,
        preset: str | VisualPreset,
        pacing: str | PacingProfile = "balanced",
        capture_scale: float,
        seed: int,
        tmp_dir: Path,
        compositor: QtCompositor,
        frame_sink: Callable[[bytes], None],
        raw_frame_sink: Callable[[bytes], None] | None = None,
        check_only: bool = False,
    ) -> None:
        self.app = app
        self.scene_id = scene_id
        self.theme = theme
        self.size = (int(size[0]), int(size[1]))
        self._raw_window_size = (int(size[0]), int(size[1]))
        self.canvas_size = (int(canvas_size[0]), int(canvas_size[1]))
        self.fps = max(10, int(fps))
        self.preset = preset.name if isinstance(preset, VisualPreset) else str(preset)
        self.pacing: PacingProfile = resolve_pacing(pacing)
        self.capture_scale = float(capture_scale)
        self.seed = int(seed)
        self.tmp_dir = tmp_dir
        self._compositor = compositor
        self._frame_sink = frame_sink
        self._raw_frame_sink = raw_frame_sink
        self._check_only = bool(check_only)

        self._mounted: list[Any] = []
        self._primary_widget: Any | None = None
        self.redactor = VisualRedactionEngine()
        self.track = TimelineTrack(
            scene_id=scene_id,
            theme=theme,
            window_size=self.size,
            canvas_size=self.canvas_size,
            fps=self.fps,
            preset=self.preset,
        )

        # Director state
        self._dt_ms = 1000.0 / float(self.fps)
        self._time_ms = 0.0
        self.frame_count = 0
        self._ui_version = 0
        self._last_ui_image: Any | None = None
        self._last_raw_bytes: bytes | None = None
        self._region_seq = 0

        self._camera = CameraState(center_x=self.size[0] * 0.5, center_y=self.size[1] * 0.5, zoom=1.0)
        self._cursor = CursorState(x=self.size[0] * 0.5, y=self.size[1] * 0.5, visible=False)
        self._blurs: dict[str, _ActiveBlur] = {}
        self._highlights: dict[str, _ActiveHighlight] = {}
        self._spotlight_widgets: list[Any] = []
        self._spotlight_dim: float = 0.0
        self._caption = CaptionState()
        self._keystroke = KeystrokeHudState()
        self._keystroke_hold_ms: float = 0.0
        self._speed_badge = SpeedBadgeState()
        self._watermark: WatermarkState | None = None
        self._card: SlateCardState | None = None
        self._ff_session: _FastForwardSession | None = None

    def set_pacing(self, pacing: str | PacingProfile) -> PacingProfile:
        """Modulates the scene's active pacing profile on the fly (e.g. 'snappy', 'balanced', 'cinematic')."""
        self.pacing = resolve_pacing(pacing)
        return self.pacing

    def set_watermark(
        self,
        image_path: str | Path | None,
        *,
        position: str = "bottom_left",
        height: float = 34.0,
        opacity: float = 0.68,
    ) -> None:
        """Configures (or clears with `None`) a subtle corner brand watermark over the canvas."""
        if not image_path:
            self._watermark = None
            return
        self._watermark = WatermarkState(
            image_path=str(Path(image_path).resolve()),
            position=position,
            height=float(height),
            opacity=float(opacity),
        )

    # ------------------------------------------------------------------
    # Mounting, lookup & event loop helpers (qt-docshot dialect)
    # ------------------------------------------------------------------

    def mount(self, widget: Any, *, size: tuple[int, int] | None = None) -> Any:
        """Resizes, shows off-viewport (preserving real native layout events), and grabs initial UI."""
        w, h = size or self.size
        self.size = (int(w), int(h))
        self._compositor.win_w = self.size[0]
        self._compositor.win_h = self.size[1]
        self._camera = CameraState(center_x=self.size[0] * 0.5, center_y=self.size[1] * 0.5, zoom=1.0)
        self._cursor = CursorState(x=self.size[0] * 0.5, y=self.size[1] * 0.5, visible=False)
        self.track.window_size = [self.size[0], self.size[1]]

        wa_enum = getattr(qt_compat.QtCore.Qt, "WidgetAttribute", qt_compat.QtCore.Qt)
        if hasattr(wa_enum, "WA_ShowWithoutActivating"):
            widget.setAttribute(wa_enum.WA_ShowWithoutActivating, True)
        widget.move(-32000, -32000)
        widget.resize(self.size[0], self.size[1])
        widget.show()
        self._primary_widget = widget
        if widget not in self._mounted:
            self._mounted.append(widget)
        self.app.sendPostedEvents(None, 0)
        self.wait(40)
        if widget.layout() is not None:
            widget.layout().activate()
        self._grab_ui()
        return widget

    def wait(self, ms: int) -> None:
        """Processes Qt events for `ms` milliseconds without emitting video frames."""
        self.app.processEvents()
        if ms <= 0:
            return
        deadline = time.perf_counter() + (ms / 1000.0)
        while time.perf_counter() < deadline:
            self.app.processEvents()
            remaining = deadline - time.perf_counter()
            if remaining > 0:
                time.sleep(min(0.012, remaining))
        self.app.processEvents()

    def find(self, object_name: str, root: Any | None = None) -> Any:
        """Finds a descendant QWidget by its Qt `objectName`."""
        base = root or self._primary_widget
        if base is None:
            raise RuntimeError("No mounted widget to search. Call `ctx.mount(widget)` first.")
        found = base.findChild(qt_compat.QtWidgets.QWidget, object_name)
        if found is None:
            raise LookupError(f"Widget with objectName='{object_name}' not found under {base!r}.")
        return found

    def _resolve_widget(self, target: Any) -> Any:
        if isinstance(target, str):
            return self.find(target)
        return target

    def _widget_rect(self, widget: Any) -> RectF:
        """Returns `widget`'s bounding rectangle in logical primary-window coordinates."""
        root = self._primary_widget
        if root is None or widget is root:
            return RectF(0.0, 0.0, float(self.size[0]), float(self.size[1]))
        QtCore = qt_compat.QtCore
        top_left = widget.mapTo(root, QtCore.QPoint(0, 0))
        return RectF(float(top_left.x()), float(top_left.y()), float(widget.width()), float(widget.height()))

    def _widget_label(self, widget: Any) -> str:
        name = str(widget.objectName() or "") if qt_compat.is_qobject_valid(widget) else ""
        return name or type(widget).__name__

    # ------------------------------------------------------------------
    # Zero-mutation visual placeholder redaction + leak guardrail
    # ------------------------------------------------------------------

    def redact(self, target: Any, placeholder: str, *, progressive: bool = False) -> None:
        """
        Visually masks `target` with `placeholder` at paint time WITHOUT altering the widget's
        real underlying text/value. Set `progressive=True` to reveal placeholder chars while typing.
        """
        widget = self._resolve_widget(target)
        self.redactor.redact_widget(widget, placeholder, progressive=progressive)
        self.track.add_event(
            "redact",
            start_ms=self._time_ms,
            end_ms=self._time_ms,
            target=self._widget_label(widget),
            rect=self._widget_rect(widget) if self._primary_widget is not None else None,
            data={"progressive": bool(progressive)},
        )
        if self._primary_widget is not None:
            self._grab_ui()

    def unredact(self, target: Any) -> None:
        """Removes an explicit visual placeholder mask from `target`."""
        widget = self._resolve_widget(target)
        self.redactor.unredact_widget(widget)
        if self._primary_widget is not None:
            self._grab_ui()

    def redact_pattern(self, pattern: str, replacement: str, *, flags: int = 0) -> None:
        """Registers a zero-mutation visual regex substitution across widgets and item views."""
        self.redactor.redact_pattern(pattern, replacement, flags=flags)
        if self._primary_widget is not None:
            self._grab_ui()

    def forbid_text(self, needles: Iterable[str], *, regex: bool = False) -> None:
        """Registers forbidden strings verified against effective rendered text before every grab."""
        self.redactor.forbid_text(needles, regex=regex)

    # ------------------------------------------------------------------
    # Frame capture & emission pipeline
    # ------------------------------------------------------------------

    def refresh(self) -> Any:
        """Captures a fresh HiDPI UI snapshot after programmatic widget/layout changes."""
        return self._grab_ui()

    def _grab_ui(self) -> Any:
        root = self._primary_widget
        if root is None:
            return None
        self.redactor.sync_tree(root)
        self.app.sendPostedEvents(None, 0)
        self.app.processEvents()
        self.redactor.check_leaks(root)
        img = grab_widget_hidpi(root, capture_scale=self.capture_scale)
        self._last_ui_image = img
        self._ui_version += 1
        self._last_raw_bytes = None
        return img

    def _ui_bytes_for_window(self, img: Any) -> bytes:
        """Returns tightly packed RGBA bytes matching the locked raw window dimensions."""
        target_w, target_h = self._raw_window_size
        if img.width() == target_w and img.height() == target_h:
            return qt_compat.qimage_to_rgba_bytes(img)
        smooth = qt_compat.qt_enum(qt_compat.QtCore.Qt, "TransformationMode", "SmoothTransformation")
        if self.size == self._raw_window_size:
            ignore_ar = qt_compat.qt_enum(qt_compat.QtCore.Qt, "AspectRatioMode", "IgnoreAspectRatio")
            scaled = img.scaled(target_w, target_h, ignore_ar, smooth)
            return qt_compat.qimage_to_rgba_bytes(scaled)
        # Mid-scene dialog mounted at a different size: letterbox cleanly onto the locked raw frame
        QtCore = qt_compat.QtCore
        QtGui = qt_compat.QtGui
        keep_ar = qt_compat.qt_enum(QtCore.Qt, "AspectRatioMode", "KeepAspectRatio")
        fmt_rgba = qt_compat.qt_enum(QtGui.QImage, "Format", "Format_RGBA8888")
        fitted = img.scaled(target_w, target_h, keep_ar, smooth)
        canvas = QtGui.QImage(target_w, target_h, fmt_rgba)
        canvas.fill(QtGui.QColor(0, 0, 0, 0))
        painter = QtGui.QPainter(canvas)
        try:
            ox = (target_w - fitted.width()) // 2
            oy = (target_h - fitted.height()) // 2
            painter.drawImage(ox, oy, fitted)
        finally:
            painter.end()
        return qt_compat.qimage_to_rgba_bytes(canvas)

    def _build_frame_state(self) -> FrameState:
        blurs = [
            BlurRegion(
                region_id=b.region_id,
                rect=self._widget_rect(b.widget),
                radius=b.radius,
                alpha=b.alpha,
            )
            for b in self._blurs.values()
            if qt_compat.is_qobject_valid(b.widget) and b.alpha > 0.01
        ]
        highlights = [
            HighlightRegion(
                region_id=h.region_id,
                rect=self._widget_rect(h.widget),
                color=h.color,
                alpha=h.alpha,
                pulse=h.pulse,
                phase=h.phase,
            )
            for h in self._highlights.values()
            if qt_compat.is_qobject_valid(h.widget) and h.alpha > 0.01
        ]
        spot_rects = [
            self._widget_rect(w) for w in self._spotlight_widgets if qt_compat.is_qobject_valid(w)
        ]
        return FrameState(
            time_ms=self._time_ms,
            camera=CameraState(self._camera.center_x, self._camera.center_y, self._camera.zoom),
            cursor=CursorState(
                x=self._cursor.x,
                y=self._cursor.y,
                visible=self._cursor.visible,
                pressed=self._cursor.pressed,
                press_scale=self._cursor.press_scale,
                ripples=[ClickRipple(r.x, r.y, r.progress) for r in self._cursor.ripples],
            ),
            blurs=blurs,
            highlights=highlights,
            spotlight=SpotlightState(rects=spot_rects, dim_opacity=self._spotlight_dim),
            caption=CaptionState(self._caption.text, self._caption.position, self._caption.alpha),
            keystroke=KeystrokeHudState(self._keystroke.label, self._keystroke.alpha),
            speed_badge=SpeedBadgeState(
                self._speed_badge.label,
                self._speed_badge.speed_multiplier,
                self._speed_badge.alpha,
                self._speed_badge.phase,
            ),
            watermark=WatermarkState(
                self._watermark.image_path,
                self._watermark.position,
                self._watermark.height,
                self._watermark.opacity,
            )
            if self._watermark is not None
            else None,
            card=SlateCardState(
                kind=self._card.kind,
                title=self._card.title,
                subtitle=self._card.subtitle,
                badge=self._card.badge,
                alpha=self._card.alpha,
                slide_px=self._card.slide_px,
                logo_path=self._card.logo_path,
                logo_height=self._card.logo_height,
                background_image=self._card.background_image,
                bg_dim=self._card.bg_dim,
                bg_blur=self._card.bg_blur,
                bg_zoom=self._card.bg_zoom,
            )
            if self._card is not None
            else None,
        )

    def _tick_ambient_animations(self) -> None:
        # Advance click ripples
        alive: list[ClickRipple] = []
        for r in self._cursor.ripples:
            r.progress += self._dt_ms / 420.0
            if r.progress < 1.0:
                alive.append(r)
        self._cursor.ripples = alive

        # Advance highlight pulse phase
        for h in self._highlights.values():
            h.phase += (self._dt_ms / 1000.0) * math.tau * 0.85

        # Auto-fade keystroke HUD after hold duration
        if self._keystroke.alpha > 0.0:
            if self._keystroke_hold_ms > 0.0:
                self._keystroke_hold_ms = max(0.0, self._keystroke_hold_ms - self._dt_ms)
            else:
                self._keystroke.alpha = max(0.0, self._keystroke.alpha - self._dt_ms / 240.0)

    def _emit_frame(self, *, ui_image: Any | None = None, ui_version: int | None = None) -> None:
        self._tick_ambient_animations()
        img = self._last_ui_image if ui_image is None else ui_image
        ver = self._ui_version if ui_version is None else ui_version

        if not self._check_only:
            state = self._build_frame_state()
            rendered = self._compositor.render_frame(img, state, ui_version=ver)
            rgba = qt_compat.qimage_to_rgba_bytes(rendered)
            self._frame_sink(rgba)
            if self._raw_frame_sink is not None and img is not None:
                if ui_image is None:
                    if self._last_raw_bytes is None:
                        self._last_raw_bytes = self._ui_bytes_for_window(img)
                    self._raw_frame_sink(self._last_raw_bytes)
                else:
                    self._raw_frame_sink(self._ui_bytes_for_window(img))

        self.frame_count += 1
        self._time_ms += self._dt_ms
        self.track.total_frames = self.frame_count

    def _frames_for_ms(self, duration_ms: float) -> int:
        if duration_ms <= 0:
            return 0
        if self._check_only:
            return 1
        return max(1, int(round((float(duration_ms) / 1000.0) * self.fps)))

    def _animate(
        self,
        duration_ms: float,
        step_fn: Callable[[float], None],
        *,
        live_ui: bool = False,
    ) -> None:
        steps = self._frames_for_ms(duration_ms)
        if steps <= 0:
            step_fn(1.0)
            return
        for i in range(1, steps + 1):
            t = i / float(steps)
            step_fn(t)
            if live_ui:
                self._grab_ui()
            self._emit_frame()

    # ------------------------------------------------------------------
    # Smart Fast-Forward / Time Distillation FX
    # ------------------------------------------------------------------

    @contextmanager
    def fast_forward(
        self,
        *,
        target_duration_ms: float | None = 2200.0,
        speed: float | None = None,
        skip_idle: bool = True,
        max_idle_ms: float = 300.0,
        sample_fps: int = 15,
        badge: str = "Fast-forward",
        show_badge: bool = True,
        ramp_ratio: float = 0.18,
    ) -> Generator[None, None, None]:
        """
        Records slow live/async interactions inside the block into a deduplicated buffer,
        then distills idle stretches and speed-ramps active frames smoothly with an animated `>>` pill.
        """
        if self._ff_session is not None:
            # Nested fast_forward simply yields into the active session
            yield
            return

        session = _FastForwardSession(
            buffer=FrameBuffer(),
            start_wall=time.perf_counter(),
            target_duration_ms=target_duration_ms,
            speed=speed,
            skip_idle=bool(skip_idle),
            max_idle_ms=float(max_idle_ms),
            sample_fps=max(5, int(sample_fps)),
            badge=str(badge),
            show_badge=bool(show_badge),
            ramp_ratio=float(ramp_ratio),
        )
        self._ff_session = session
        # Capture initial boundary sample
        self._sample_for_fast_forward()
        try:
            yield
            # Capture final settled boundary sample
            self._sample_for_fast_forward()
        finally:
            self._ff_session = None

        self._flush_fast_forward(session)

    def _sample_for_fast_forward(self) -> None:
        session = self._ff_session
        if session is None or self._primary_widget is None:
            return
        img = self._grab_ui()
        if img is None:
            return
        raw_bytes = qt_compat.qimage_to_rgba_bytes(img)
        elapsed_ms = (time.perf_counter() - session.start_wall) * 1000.0
        session.buffer.append(img, raw_bytes, elapsed_ms)

    def _flush_fast_forward(self, session: _FastForwardSession) -> None:
        if len(session.buffer) == 0:
            return

        start_ms = self._time_ms
        result = distill_samples(
            session.buffer.samples,
            fps=self.fps,
            target_duration_ms=session.target_duration_ms,
            speed=session.speed,
            skip_idle=session.skip_idle,
            max_idle_ms=session.max_idle_ms,
            ramp_ratio=session.ramp_ratio,
        )

        total_out = len(result.frames)
        if total_out == 0:
            return

        fade_in_frames = max(1, int(round(0.18 * self.fps)))
        fade_out_frames = max(1, int(round(0.22 * self.fps)))

        frames_to_emit = result.frames[:2] if self._check_only else result.frames
        for i, df in enumerate(frames_to_emit):
            img = session.buffer.get_image(df.image_index)
            if session.show_badge:
                a_in = min(1.0, (i + 1) / float(fade_in_frames))
                a_out = min(1.0, (total_out - i) / float(fade_out_frames))
                self._speed_badge.label = session.badge
                self._speed_badge.speed_multiplier = df.instant_speed
                self._speed_badge.alpha = ease_out_cubic(min(a_in, a_out))
                self._speed_badge.phase += (self._dt_ms / 1000.0) * math.tau * 1.4
            else:
                self._speed_badge.alpha = 0.0
            self._ui_version += 1
            self._last_ui_image = img
            self._emit_frame(ui_image=img, ui_version=self._ui_version)

        self._speed_badge.alpha = 0.0
        self.track.add_event(
            "fast_forward",
            start_ms=start_ms,
            end_ms=self._time_ms,
            data={
                "badge": session.badge,
                "source_duration_ms": result.source_duration_ms,
                "active_duration_ms": result.active_duration_ms,
                "output_duration_ms": result.output_duration_ms,
                "idle_removed_ms": result.idle_removed_ms,
                "effective_speed": result.effective_speed,
                "unique_images": result.unique_images_count,
                "source_samples": result.source_sample_count,
            },
        )

    # ------------------------------------------------------------------
    # Director actions (smart defaults + smooth pacing)
    # ------------------------------------------------------------------

    def hold(self, ms: int, *, live_ui: bool = False) -> None:
        """Holds the current view for `ms` milliseconds at full compositor FPS."""
        if self._ff_session is not None:
            self.record_for(ms)
            return
        if self._primary_widget is not None:
            self._grab_ui()
        if live_ui:
            self.record_for(ms)
            return
        steps = self._frames_for_ms(ms)
        for _ in range(steps):
            self._emit_frame()

    def record_for(self, ms: int, *, ui_fps: int = 30) -> None:
        """
        Actively pumps the Qt event loop for `ms` milliseconds, grabbing live UI animations
        while emitting smooth output frames (or buffering inside `with ctx.fast_forward(...)`).
        """
        if ms <= 0:
            return
        if self._ff_session is not None:
            interval_s = 1.0 / float(self._ff_session.sample_fps)
            deadline = time.perf_counter() + (ms / 1000.0)
            while True:
                self.app.processEvents()
                self._sample_for_fast_forward()
                rem = deadline - time.perf_counter()
                if rem <= 0:
                    break
                time.sleep(min(interval_s, rem))
            return

        total_frames = self._frames_for_ms(ms)
        grab_every = max(1, int(round(self.fps / max(1, int(ui_fps)))))
        step_sleep = (ms / 1000.0) / max(1, total_frames)
        for i in range(total_frames):
            self.app.processEvents()
            if i % grab_every == 0 or i == total_frames - 1:
                self._grab_ui()
            self._emit_frame()
            if not self._check_only and step_sleep > 0.002:
                time.sleep(min(0.02, step_sleep))

    def wait_until(
        self,
        predicate: Callable[[], bool],
        *,
        timeout_ms: int = 10000,
        poll_ms: int = 25,
        record: bool = False,
        fast_forward: bool = False,
        target_duration_ms: float | None = 2200.0,
        speed: float | None = None,
        skip_idle: bool = True,
        max_idle_ms: float = 300.0,
        badge: str = "Processing",
        show_badge: bool = True,
    ) -> bool:
        """
        Spins the Qt event loop until `predicate()` returns truthy.
        Set `record=True` to capture live progress, and `fast_forward=True` to auto-distill slow waits.
        """
        if fast_forward and self._ff_session is None:
            with self.fast_forward(
                target_duration_ms=target_duration_ms,
                speed=speed,
                skip_idle=skip_idle,
                max_idle_ms=max_idle_ms,
                badge=badge,
                show_badge=show_badge,
            ):
                return self.wait_until(predicate, timeout_ms=timeout_ms, poll_ms=poll_ms, record=True)

        deadline = time.perf_counter() + (max(1, timeout_ms) / 1000.0)
        sample_interval = (
            1.0 / float(self._ff_session.sample_fps) if self._ff_session is not None else self._dt_ms / 1000.0
        )
        last_sample = 0.0

        while True:
            self.app.processEvents()
            now = time.perf_counter()
            if record and (now - last_sample) >= sample_interval:
                if self._ff_session is not None:
                    self._sample_for_fast_forward()
                else:
                    self._grab_ui()
                    self._emit_frame()
                last_sample = now

            if predicate():
                if record:
                    if self._ff_session is not None:
                        self._sample_for_fast_forward()
                    else:
                        self._grab_ui()
                        self._emit_frame()
                return True

            if now >= deadline:
                raise TimeoutError(
                    f"Scene '{self.scene_id}': wait_until() timed out after {timeout_ms}ms."
                )
            time.sleep(min(poll_ms / 1000.0, max(0.005, deadline - now)))

    def move_to(
        self,
        target: Any,
        *,
        duration_ms: int | None = None,
        offset: tuple[float, float] = (0.5, 0.5),
        easing: str | Callable[[float], float] = "ease_in_out",
        arc: float | None = None,
    ) -> None:
        """Smoothly glides the virtual cursor along a curved Bezier path to `target`."""
        widget = self._resolve_widget(target)
        if self._primary_widget is not None and self._ff_session is None:
            self._grab_ui()
        rect = self._widget_rect(widget)
        tx = rect.x + rect.w * offset[0]
        ty = rect.y + rect.h * offset[1]
        eff_ms = self.pacing.scaled_ms(self.pacing.move_ms) if duration_ms is None else int(duration_ms)
        eff_arc = self.pacing.cursor_arc if arc is None else float(arc)

        if not self._cursor.visible:
            # Enter smoothly from a gentle offset near the first target
            self._cursor.x = max(12.0, min(self.size[0] - 12.0, tx - 90.0))
            self._cursor.y = max(12.0, min(self.size[1] - 12.0, ty + 70.0))
            self._cursor.visible = True

        p0 = (self._cursor.x, self._cursor.y)
        p1 = (tx, ty)
        ease_fn = resolve_easing(easing)
        start_ms = self._time_ms

        def _step(u: float) -> None:
            e = ease_fn(u)
            self._cursor.x, self._cursor.y = curved_cursor_path(p0, p1, e, arc=eff_arc)

        self._animate(eff_ms, _step)
        self.track.add_event(
            "move",
            start_ms=start_ms,
            end_ms=self._time_ms,
            target=self._widget_label(widget),
            rect=rect,
        )

    def click(
        self,
        target: Any,
        *,
        move: bool = True,
        move_ms: int | None = None,
        ripple: bool = True,
        hold_after_ms: int | None = None,
    ) -> None:
        """
        Smart click: smoothly glides the cursor to `target`, plays a tactile press + ripple,
        executes a real `QTest.mouseClick`, and captures the updated UI.
        """
        widget = self._resolve_widget(target)
        if move:
            self.move_to(widget, duration_ms=move_ms)
        else:
            rect = self._widget_rect(widget)
            self._cursor.x, self._cursor.y = rect.cx, rect.cy
            self._cursor.visible = True

        eff_hold = (
            self.pacing.scaled_ms(self.pacing.click_hold_ms)
            if hold_after_ms is None
            else int(hold_after_ms)
        )
        start_ms = self._time_ms
        # Press down animation (~70ms)
        self._cursor.pressed = True
        self._animate(70, lambda u: setattr(self._cursor, "press_scale", lerp(1.0, 0.86, ease_out_cubic(u))))

        # Trigger click ripple & real Qt click
        if ripple:
            self._cursor.ripples.append(ClickRipple(self._cursor.x, self._cursor.y, 0.01))

        left_btn = qt_compat.qt_enum(qt_compat.QtCore.Qt, "MouseButton", "LeftButton")
        qt_compat.QtTest.QTest.mouseClick(widget, left_btn)
        self.app.processEvents()

        if self._ff_session is not None:
            self._sample_for_fast_forward()
        else:
            self._grab_ui()

        # Release bounce (~90ms)
        self._cursor.pressed = False
        self._animate(90, lambda u: setattr(self._cursor, "press_scale", lerp(0.86, 1.0, ease_out_cubic(u))))

        if eff_hold > 0 and self._ff_session is None:
            self.hold(eff_hold)

        self.track.add_event(
            "click",
            start_ms=start_ms,
            end_ms=self._time_ms,
            target=self._widget_label(widget),
            rect=self._widget_rect(widget),
        )

    def type_text(
        self,
        target: Any,
        text: str,
        *,
        move: bool = True,
        move_ms: int | None = None,
        cps: float | None = None,
        max_duration_ms: float | None = None,
        clear: bool = False,
        hold_after_ms: int | None = None,
    ) -> None:
        """
        Focuses `target` and types `text` character-by-character with natural deterministic cadence.
        Works seamlessly with zero-mutation redaction (including `progressive=True` placeholders).
        Long strings automatically respect `max_duration_ms` (or `pacing.max_typing_duration_ms`
        when `cps` is omitted) so multi-sentence prompts never drag unnecessarily.
        """
        widget = self._resolve_widget(target)
        if move:
            self.click(widget, move=True, move_ms=move_ms, ripple=True, hold_after_ms=90)
        else:
            widget.setFocus()
            self.app.processEvents()

        if clear and hasattr(widget, "clear"):
            widget.clear()
            self.app.processEvents()
            self._grab_ui()

        eff_cps = self.pacing.typing_cps if cps is None else float(cps)
        cap_ms = (
            float(max_duration_ms)
            if max_duration_ms is not None
            else (self.pacing.max_typing_duration_ms if cps is None else None)
        )
        if cap_ms is not None and cap_ms > 0.0 and len(text) > 0:
            min_cps = len(text) / (cap_ms / 1000.0)
            eff_cps = max(eff_cps, min_cps)
        eff_hold = (
            self.pacing.scaled_ms(self.pacing.click_hold_ms)
            if hold_after_ms is None
            else int(hold_after_ms)
        )
        start_ms = self._time_ms
        delays = typing_delays_ms(text, cps=eff_cps, seed=self.seed)
        pending_ms = 0.0
        for idx, (ch, delay_ms) in enumerate(zip(text, delays, strict=True)):
            qt_compat.QtTest.QTest.keyClicks(widget, ch)
            self.app.processEvents()
            is_last = idx == len(text) - 1
            if self._ff_session is not None:
                self._grab_ui()
                self._sample_for_fast_forward()
            else:
                pending_ms += float(delay_ms)
                if pending_ms >= self._dt_ms * 0.999 or is_last:
                    self._grab_ui()
                    emit_frames = max(1, int(pending_ms // self._dt_ms)) if pending_ms >= self._dt_ms else 1
                    pending_ms = max(0.0, pending_ms - emit_frames * self._dt_ms)
                    for _ in range(emit_frames):
                        self._emit_frame()

        if eff_hold > 0 and self._ff_session is None:
            self.hold(eff_hold)

        self.track.add_event(
            "type_text",
            start_ms=start_ms,
            end_ms=self._time_ms,
            target=self._widget_label(widget),
            rect=self._widget_rect(widget),
            data={"char_count": len(text)},
        )

    def press_key(
        self,
        target: Any,
        key: Any,
        *,
        modifiers: Any | None = None,
        label: str | None = None,
        show_hud: bool = True,
        hud_ms: int = 900,
        hold_after_ms: int = 220,
    ) -> None:
        """Sends a Qt key press to `target` and optionally displays a sleek corner keystroke HUD."""
        widget = self._resolve_widget(target)
        if isinstance(key, str):
            key_enum = getattr(qt_compat.QtCore.Qt, "Key", qt_compat.QtCore.Qt)
            attr_name = key if key.startswith("Key_") else f"Key_{key}"
            key_val = getattr(key_enum, attr_name)
            pretty = label or key.replace("Key_", "")
        else:
            key_val = key
            pretty = label or str(key)

        start_ms = self._time_ms
        if show_hud:
            self._keystroke.label = pretty
            self._keystroke.alpha = 1.0
            self._keystroke_hold_ms = float(hud_ms)

        if modifiers is not None:
            qt_compat.QtTest.QTest.keyClick(widget, key_val, modifiers)
        else:
            qt_compat.QtTest.QTest.keyClick(widget, key_val)
        self.app.processEvents()

        if self._ff_session is not None:
            self._sample_for_fast_forward()
        else:
            self._grab_ui()
            if hold_after_ms > 0:
                self.hold(hold_after_ms)

        self.track.add_event(
            "press_key",
            start_ms=start_ms,
            end_ms=self._time_ms,
            target=self._widget_label(widget),
            data={"label": pretty},
        )

    # ------------------------------------------------------------------
    # Camera zoom & pan
    # ------------------------------------------------------------------

    def zoom_to(
        self,
        target: Any,
        *,
        scale: float = 1.75,
        duration_ms: int | None = None,
        easing: str | Callable[[float], float] = "spring",
    ) -> None:
        """Smoothly pans and zooms the virtual camera onto `target`."""
        widget = self._resolve_widget(target)
        if self._primary_widget is not None and self._ff_session is None:
            self._grab_ui()
        rect = self._widget_rect(widget)
        c0 = (self._camera.center_x, self._camera.center_y, self._camera.zoom)
        c1 = (rect.cx, rect.cy, max(1.0, float(scale)))
        ease_fn = resolve_easing(easing)
        eff_ms = self.pacing.scaled_ms(self.pacing.zoom_ms) if duration_ms is None else int(duration_ms)
        start_ms = self._time_ms

        def _step(u: float) -> None:
            e = ease_fn(u)
            self._camera.center_x = lerp(c0[0], c1[0], e)
            self._camera.center_y = lerp(c0[1], c1[1], e)
            self._camera.zoom = max(1.0, lerp(c0[2], c1[2], e))

        self._animate(eff_ms, _step)
        self.track.add_event(
            "zoom_to",
            start_ms=start_ms,
            end_ms=self._time_ms,
            target=self._widget_label(widget),
            rect=rect,
            data={"scale": c1[2]},
        )

    def zoom_reset(
        self,
        *,
        duration_ms: int | None = None,
        easing: str | Callable[[float], float] = "ease_in_out",
    ) -> None:
        """Smoothly returns the virtual camera to the full-window framing (zoom = 1.0)."""
        c0 = (self._camera.center_x, self._camera.center_y, self._camera.zoom)
        c1 = (self.size[0] * 0.5, self.size[1] * 0.5, 1.0)
        ease_fn = resolve_easing(easing)
        eff_ms = self.pacing.scaled_ms(self.pacing.zoom_ms) if duration_ms is None else int(duration_ms)
        start_ms = self._time_ms

        def _step(u: float) -> None:
            e = ease_fn(u)
            self._camera.center_x = lerp(c0[0], c1[0], e)
            self._camera.center_y = lerp(c0[1], c1[1], e)
            self._camera.zoom = max(1.0, lerp(c0[2], c1[2], e))

        self._animate(eff_ms, _step)
        self.track.add_event("zoom_reset", start_ms=start_ms, end_ms=self._time_ms)

    # ------------------------------------------------------------------
    # Ergonomic visual effect context managers (focus, blur, highlight, caption)
    # ------------------------------------------------------------------

    @contextmanager
    def blur(
        self,
        target: Any,
        *,
        radius: float = 12.0,
        transition_ms: int | None = None,
    ) -> Generator[None, None, None]:
        """Selectively blurs an ignored/secondary widget for the duration of the `with` block."""
        widget = self._resolve_widget(target)
        if self._primary_widget is not None and self._ff_session is None:
            self._grab_ui()
        self._region_seq += 1
        rid = f"blur_{self._region_seq}"
        entry = _ActiveBlur(region_id=rid, widget=widget, radius=float(radius), alpha=0.0)
        self._blurs[rid] = entry
        eff_ms = self.pacing.scaled_ms(self.pacing.effect_fade_ms) if transition_ms is None else int(transition_ms)
        start_ms = self._time_ms

        self._animate(eff_ms, lambda u: setattr(entry, "alpha", ease_in_out_cubic(u)))
        try:
            yield
        finally:
            self._animate(eff_ms, lambda u: setattr(entry, "alpha", 1.0 - ease_in_out_cubic(u)))
            self._blurs.pop(rid, None)
            self.track.add_event(
                "blur",
                start_ms=start_ms,
                end_ms=self._time_ms,
                target=self._widget_label(widget),
                rect=self._widget_rect(widget),
                data={"radius": float(radius)},
            )

    @contextmanager
    def highlight(
        self,
        target: Any,
        *,
        color: str | None = None,
        pulse: bool = True,
        transition_ms: int | None = None,
    ) -> Generator[None, None, None]:
        """Draws a glowing accent outline around `target` for the duration of the `with` block."""
        widget = self._resolve_widget(target)
        if self._primary_widget is not None and self._ff_session is None:
            self._grab_ui()
        self._region_seq += 1
        rid = f"hl_{self._region_seq}"
        entry = _ActiveHighlight(region_id=rid, widget=widget, color=color, pulse=bool(pulse), alpha=0.0)
        self._highlights[rid] = entry
        eff_ms = self.pacing.scaled_ms(self.pacing.effect_fade_ms) if transition_ms is None else int(transition_ms)
        start_ms = self._time_ms

        self._animate(eff_ms, lambda u: setattr(entry, "alpha", ease_out_cubic(u)))
        try:
            yield
        finally:
            self._animate(eff_ms, lambda u: setattr(entry, "alpha", 1.0 - ease_out_cubic(u)))
            self._highlights.pop(rid, None)
            self.track.add_event(
                "highlight",
                start_ms=start_ms,
                end_ms=self._time_ms,
                target=self._widget_label(widget),
                rect=self._widget_rect(widget),
            )

    def _resolve_caption_position(self, position: str, target_rect: RectF | None = None) -> str:
        """
        Resolves `'auto'` caption placement so floating pills avoid obscuring bottom-anchored
        focused widgets (e.g. bottom docks, terminals, prompt bars).
        """
        pos = str(position or "bottom").strip().lower()
        if pos in ("top", "bottom"):
            return pos
        rect = target_rect
        if rect is None and self._spotlight_widgets:
            valid = [self._widget_rect(w) for w in self._spotlight_widgets if qt_compat.is_qobject_valid(w)]
            if valid:
                min_x = min(r.x for r in valid)
                min_y = min(r.y for r in valid)
                max_x = max(r.x + r.w for r in valid)
                max_y = max(r.y + r.h for r in valid)
                rect = RectF(min_x, min_y, max_x - min_x, max_y - min_y)
        if rect is not None and self.size[1] > 0:
            win_h = float(self.size[1])
            bottom_edge = rect.y + rect.h
            # Bottom-anchored widget (not a tall full-height sidebar/chat pane)
            if bottom_edge >= win_h * 0.72 and rect.y >= win_h * 0.30:
                return "top"
        return "bottom"

    @contextmanager
    def caption(
        self,
        text: str,
        *,
        position: str = "auto",
        transition_ms: int | None = None,
    ) -> Generator[None, None, None]:
        """Displays a floating caption pill with smooth fade/slide for the duration of the block."""
        resolved_pos = self._resolve_caption_position(position)
        prev = CaptionState(self._caption.text, self._caption.position, self._caption.alpha)
        self._caption.text = str(text)
        self._caption.position = resolved_pos
        eff_ms = self.pacing.scaled_ms(self.pacing.effect_fade_ms) if transition_ms is None else int(transition_ms)
        start_ms = self._time_ms

        self._animate(eff_ms, lambda u: setattr(self._caption, "alpha", ease_out_cubic(u)))
        try:
            yield
        finally:
            self._animate(eff_ms, lambda u: setattr(self._caption, "alpha", 1.0 - ease_out_cubic(u)))
            self._caption = prev
            self.track.add_event(
                "caption",
                start_ms=start_ms,
                end_ms=self._time_ms,
                data={"text": str(text), "position": resolved_pos},
            )

    @contextmanager
    def focus(
        self,
        target: Any,
        *,
        zoom: float = 1.75,
        dim: float = 0.48,
        highlight: bool = True,
        highlight_color: str | None = None,
        caption: str | None = None,
        caption_position: str = "auto",
        transition_ms: int | None = None,
    ) -> Generator[None, None, None]:
        """
        Spotlight focus on a protagonist widget: smoothly zooms camera, dims the rest of the window
        with a rounded cutout, optionally adds a pulsing highlight glow and smart-placed caption,
        and smoothly restores everything on exit.
        """
        widget = self._resolve_widget(target)
        if self._primary_widget is not None and self._ff_session is None:
            self._grab_ui()
        rect = self._widget_rect(widget)
        eff_ms = self.pacing.scaled_ms(self.pacing.focus_ms) if transition_ms is None else int(transition_ms)
        start_ms = self._time_ms

        prev_cam = (self._camera.center_x, self._camera.center_y, self._camera.zoom)
        prev_spot_widgets = list(self._spotlight_widgets)
        prev_spot_dim = self._spotlight_dim
        prev_caption = CaptionState(self._caption.text, self._caption.position, self._caption.alpha)

        hl_entry: _ActiveHighlight | None = None
        if highlight:
            self._region_seq += 1
            hl_id = f"focus_hl_{self._region_seq}"
            hl_entry = _ActiveHighlight(
                region_id=hl_id, widget=widget, color=highlight_color, pulse=True, alpha=0.0
            )
            self._highlights[hl_id] = hl_entry

        self._spotlight_widgets = [widget]
        resolved_cap_pos = self._resolve_caption_position(caption_position, rect)
        if caption is not None:
            self._caption.text = str(caption)
            self._caption.position = resolved_cap_pos

        target_zoom = max(1.0, float(zoom))
        target_dim = max(0.0, min(0.85, float(dim)))

        def _enter(u: float) -> None:
            e_cam = spring_ease(u)
            e_ui = ease_in_out_cubic(u)
            self._camera.center_x = lerp(prev_cam[0], rect.cx, e_cam)
            self._camera.center_y = lerp(prev_cam[1], rect.cy, e_cam)
            self._camera.zoom = max(1.0, lerp(prev_cam[2], target_zoom, e_cam))
            self._spotlight_dim = lerp(prev_spot_dim, target_dim, e_ui)
            if hl_entry is not None:
                hl_entry.alpha = e_ui
            if caption is not None:
                self._caption.alpha = e_ui

        self._animate(eff_ms, _enter)
        try:
            yield
        finally:
            cur_cam = (self._camera.center_x, self._camera.center_y, self._camera.zoom)
            cur_dim = self._spotlight_dim

            def _exit(u: float) -> None:
                e = ease_in_out_cubic(u)
                self._camera.center_x = lerp(cur_cam[0], prev_cam[0], e)
                self._camera.center_y = lerp(cur_cam[1], prev_cam[1], e)
                self._camera.zoom = max(1.0, lerp(cur_cam[2], prev_cam[2], e))
                self._spotlight_dim = lerp(cur_dim, prev_spot_dim, e)
                if hl_entry is not None:
                    hl_entry.alpha = 1.0 - e
                if caption is not None:
                    self._caption.alpha = lerp(1.0, prev_caption.alpha, e)

            self._animate(eff_ms, _exit)
            if hl_entry is not None:
                self._highlights.pop(hl_entry.region_id, None)
            self._spotlight_widgets = prev_spot_widgets
            self._spotlight_dim = prev_spot_dim
            if caption is not None:
                self._caption = prev_caption

            self.track.add_event(
                "focus",
                start_ms=start_ms,
                end_ms=self._time_ms,
                target=self._widget_label(widget),
                rect=rect,
                data={
                    "zoom": target_zoom,
                    "dim": target_dim,
                    "caption": caption or "",
                    "caption_position": resolved_cap_pos if caption is not None else "",
                },
            )

    # ------------------------------------------------------------------
    # Title & Outro cards
    # ------------------------------------------------------------------

    def title_card(
        self,
        title: str,
        *,
        subtitle: str = "",
        badge: str = "",
        logo: str | Path | None = None,
        logo_height: float = 112.0,
        background_image: str | Path | None = None,
        bg_dim: float = 0.58,
        bg_blur: float = 0.0,
        ken_burns: float = 0.06,
        duration_ms: int | None = None,
        fade_ms: int = 320,
    ) -> None:
        """Displays a styled full-canvas intro title slate (with optional logo & hero image) and fades in."""
        eff_ms = self.pacing.scaled_ms(self.pacing.card_ms) if duration_ms is None else int(duration_ms)
        self._play_card(
            "title",
            title,
            subtitle=subtitle,
            badge=badge,
            logo=logo,
            logo_height=logo_height,
            background_image=background_image,
            bg_dim=bg_dim,
            bg_blur=bg_blur,
            ken_burns=ken_burns,
            duration_ms=eff_ms,
            fade_ms=fade_ms,
        )

    def outro_card(
        self,
        title: str,
        *,
        subtitle: str = "",
        badge: str = "",
        logo: str | Path | None = None,
        logo_height: float = 112.0,
        background_image: str | Path | None = None,
        bg_dim: float = 0.58,
        bg_blur: float = 0.0,
        ken_burns: float = 0.06,
        duration_ms: int | None = None,
        fade_ms: int = 320,
    ) -> None:
        """Displays a styled full-canvas closing slate (with optional logo & hero image)."""
        eff_ms = self.pacing.scaled_ms(self.pacing.card_ms) if duration_ms is None else int(duration_ms)
        self._play_card(
            "outro",
            title,
            subtitle=subtitle,
            badge=badge,
            logo=logo,
            logo_height=logo_height,
            background_image=background_image,
            bg_dim=bg_dim,
            bg_blur=bg_blur,
            ken_burns=ken_burns,
            duration_ms=eff_ms,
            fade_ms=fade_ms,
        )

    def _play_card(
        self,
        kind: str,
        title: str,
        *,
        subtitle: str,
        badge: str,
        logo: str | Path | None,
        logo_height: float,
        background_image: str | Path | None,
        bg_dim: float,
        bg_blur: float,
        ken_burns: float,
        duration_ms: int,
        fade_ms: int,
    ) -> None:
        start_ms = self._time_ms
        if self._primary_widget is not None:
            self._grab_ui()
        card = SlateCardState(
            kind=kind,
            title=title,
            subtitle=subtitle,
            badge=badge,
            alpha=0.0,
            slide_px=18.0,
            logo_path=str(Path(logo).resolve()) if logo else "",
            logo_height=float(logo_height),
            background_image=str(Path(background_image).resolve()) if background_image else "",
            bg_dim=float(bg_dim),
            bg_blur=float(bg_blur),
            bg_zoom=1.0,
        )
        self._card = card

        in_ms = min(fade_ms, max(120, duration_ms // 3))
        out_ms = min(fade_ms, max(120, duration_ms // 3))
        hold_ms = max(0, duration_ms - in_ms - out_ms)
        kb = max(0.0, float(ken_burns))
        total_ms = max(1.0, float(in_ms + hold_ms + out_ms))

        def _kb(elapsed_ms: float) -> float:
            return 1.0 + kb * min(1.0, max(0.0, elapsed_ms / total_ms))

        def _in(u: float) -> None:
            e = ease_out_cubic(u)
            card.alpha = e
            card.slide_px = lerp(18.0, 0.0, e)
            card.bg_zoom = _kb(u * in_ms)

        def _hold(u: float) -> None:
            card.bg_zoom = _kb(in_ms + u * hold_ms)

        def _out(u: float) -> None:
            e = ease_in_out_cubic(u)
            card.alpha = 1.0 - e
            card.slide_px = lerp(0.0, -10.0, e)
            card.bg_zoom = _kb(in_ms + hold_ms + u * out_ms)

        self._animate(in_ms, _in)
        if hold_ms > 0:
            self._animate(hold_ms, _hold)
        if kind == "title":
            self._animate(out_ms, _out)
            self._card = None
        else:
            self._animate(out_ms, lambda u: setattr(card, "bg_zoom", _kb(in_ms + hold_ms + u * out_ms)))
            self._card = None

        self.track.add_event(
            f"{kind}_card",
            start_ms=start_ms,
            end_ms=self._time_ms,
            data={"title": title, "subtitle": subtitle, "badge": badge},
        )

    # ------------------------------------------------------------------
    # Teardown
    # ------------------------------------------------------------------

    def cleanup(self) -> None:
        """Restores all visual redaction filters/delegates and closes mounted widgets cleanly."""
        self.redactor.restore_all()
        for widget in reversed(self._mounted):
            try:
                if not qt_compat.is_qobject_valid(widget):
                    continue
                wa_enum = getattr(qt_compat.QtCore.Qt, "WidgetAttribute", qt_compat.QtCore.Qt)
                deletes_on_close = bool(
                    hasattr(wa_enum, "WA_DeleteOnClose")
                    and widget.testAttribute(wa_enum.WA_DeleteOnClose)
                )
                widget.close()
                if not deletes_on_close:
                    widget.deleteLater()
            except Exception:
                pass
        self._mounted.clear()
        self._primary_widget = None
        self.app.processEvents()
