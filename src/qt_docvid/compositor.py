"""Pure-Qt 60 fps showcase compositor using QPainter, QTextDocument, and native QGraphicsBlurEffect."""
from __future__ import annotations

import html
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from qt_docvid import qt_compat
from qt_docvid.timeline import (
    BlurRegion,
    FrameState,
    HighlightRegion,
    SlateCardState,
    WatermarkState,
)


@dataclass(frozen=True)
class VisualPreset:
    """Themeable visual styling for showcase video rendering."""

    name: str
    bg_start: str
    bg_mid: str
    bg_end: str
    glow_primary: str
    glow_secondary: str
    window_radius: float = 14.0
    window_border: str = "#334155"
    window_padding_ratio: float = 0.065
    shadow_opacity: float = 0.45
    accent_color: str = "#38BDF8"
    spotlight_color: str = "#020617"
    caption_bg: str = "#0F172A"
    caption_border: str = "#334155"
    caption_text: str = "#F8FAFC"
    hud_bg: str = "#0F172A"
    hud_border: str = "#475569"
    hud_text: str = "#E2E8F0"
    speed_bg: str = "#0F172A"
    speed_border: str = "#38BDF8"
    speed_text: str = "#F0F9FF"
    card_title_color: str = "#F8FAFC"
    card_subtitle_color: str = "#94A3B8"
    card_badge_bg: str = "#0EA5E9"
    card_badge_text: str = "#082F49"
    backdrop_image: str = ""
    backdrop_blur: float = 18.0
    backdrop_dim: float = 0.62
    watermark_image: str = ""
    watermark_position: str = "bottom_left"
    watermark_height: float = 34.0
    watermark_opacity: float = 0.68


PRESETS: dict[str, VisualPreset] = {
    "showcase_dark": VisualPreset(
        name="showcase_dark",
        bg_start="#090D1A",
        bg_mid="#111A30",
        bg_end="#0B1222",
        glow_primary="#0EA5E9",
        glow_secondary="#8B5CF6",
        window_radius=14.0,
        window_border="#334155",
        accent_color="#38BDF8",
    ),
    "showcase_light": VisualPreset(
        name="showcase_light",
        bg_start="#E0E7FF",
        bg_mid="#F8FAFC",
        bg_end="#E0F2FE",
        glow_primary="#38BDF8",
        glow_secondary="#818CF8",
        window_radius=14.0,
        window_border="#CBD5E1",
        shadow_opacity=0.22,
        accent_color="#2563EB",
        spotlight_color="#0F172A",
        caption_bg="#0F172A",
        caption_border="#334155",
        caption_text="#F8FAFC",
        hud_bg="#FFFFFF",
        hud_border="#CBD5E1",
        hud_text="#0F172A",
        speed_bg="#0F172A",
        speed_border="#2563EB",
        speed_text="#F8FAFC",
        card_title_color="#0F172A",
        card_subtitle_color="#475569",
        card_badge_bg="#2563EB",
        card_badge_text="#FFFFFF",
    ),
    "minimal_docs": VisualPreset(
        name="minimal_docs",
        bg_start="#11141C",
        bg_mid="#151923",
        bg_end="#11141C",
        glow_primary="#1E293B",
        glow_secondary="#1E293B",
        window_radius=10.0,
        window_border="#2A3142",
        window_padding_ratio=0.04,
        shadow_opacity=0.35,
        accent_color="#60A5FA",
    ),
}


def register_preset(preset: VisualPreset) -> VisualPreset:
    """Registers a custom `VisualPreset` by name so config, `@scene`, and CLI can use it."""
    PRESETS[preset.name.strip().lower()] = preset
    return preset


def resolve_preset(name_or_preset: str | VisualPreset) -> VisualPreset:
    if isinstance(name_or_preset, VisualPreset):
        return name_or_preset
    key = str(name_or_preset).strip().lower()
    if key not in PRESETS:
        raise ValueError(f"Unknown preset '{name_or_preset}'. Available: {', '.join(sorted(PRESETS))}.")
    return PRESETS[key]


def _qcolor(hex_str: str, alpha: float = 1.0) -> Any:
    c = qt_compat.QtGui.QColor(hex_str)
    c.setAlphaF(max(0.0, min(1.0, float(alpha))))
    return c


def _apply_qt_blur(source_image: Any, radius: float) -> Any:
    """Applies Qt's native C++ QGraphicsBlurEffect to a cropped QImage region."""
    QtCore = qt_compat.QtCore
    QtGui = qt_compat.QtGui
    QtWidgets = qt_compat.QtWidgets

    if radius <= 0.5 or source_image.isNull():
        return source_image

    # Normalize DPR to 1.0 so QGraphicsScene renders the full physical pixel patch 1:1
    flat_src = source_image.copy()
    flat_src.setDevicePixelRatio(1.0)

    scene = QtWidgets.QGraphicsScene()
    item = QtWidgets.QGraphicsPixmapItem(QtGui.QPixmap.fromImage(flat_src))
    effect = QtWidgets.QGraphicsBlurEffect()
    effect.setBlurRadius(float(radius))
    blur_hints = getattr(QtWidgets.QGraphicsBlurEffect, "BlurHint", QtWidgets.QGraphicsBlurEffect)
    if hasattr(blur_hints, "QualityHint"):
        effect.setBlurHints(blur_hints.QualityHint)
    item.setGraphicsEffect(effect)
    scene.addItem(item)

    fmt_rgba = qt_compat.qt_enum(QtGui.QImage, "Format", "Format_RGBA8888")
    out = QtGui.QImage(flat_src.size(), fmt_rgba)
    out.fill(QtGui.QColor(0, 0, 0, 0))

    painter = QtGui.QPainter(out)
    try:
        src_rect = QtCore.QRectF(0, 0, flat_src.width(), flat_src.height())
        scene.render(painter, src_rect, src_rect)
    finally:
        painter.end()
    return out


class QtCompositor:
    """
    Renders showcase frames into tightly packed RGBA QImages using Qt's native 2D engine.
    Caches backdrop gradients and selective blur patches for high 60 fps throughput.
    """

    def __init__(
        self,
        *,
        canvas_size: tuple[int, int],
        window_size: tuple[int, int],
        preset: str | VisualPreset = "showcase_dark",
    ) -> None:
        self.canvas_w, self.canvas_h = int(canvas_size[0]), int(canvas_size[1])
        self.win_w, self.win_h = int(window_size[0]), int(window_size[1])
        self.preset = resolve_preset(preset)

        self._backdrop_image: Any | None = None
        # Cache loaded external image assets: (path_str, blur_radius) -> QImage
        self._asset_cache: dict[tuple[str, float], Any] = {}
        # Cache blurred sub-regions: (ui_version, region_id, rounded_radius) -> QImage
        self._blur_cache: dict[tuple[int, str, float], Any] = {}
        self._last_ui_version: int = -1

    def _load_asset_image(self, image_path: str, *, blur_radius: float = 0.0) -> Any | None:
        clean = str(image_path or "").strip()
        if not clean:
            return None
        key = (clean, round(max(0.0, float(blur_radius)), 1))
        if key in self._asset_cache:
            return self._asset_cache[key]

        p = Path(clean)
        if not p.is_file():
            return None
        img = qt_compat.QtGui.QImage(str(p))
        if img.isNull():
            return None
        fmt_rgba = qt_compat.qt_enum(qt_compat.QtGui.QImage, "Format", "Format_RGBA8888")
        if img.format() != fmt_rgba:
            img = img.convertToFormat(fmt_rgba)
        img.setDevicePixelRatio(1.0)
        if blur_radius > 0.5:
            img = _apply_qt_blur(img, blur_radius)
        self._asset_cache[key] = img
        return img

    def _draw_cover_image(self, painter: Any, image: Any, *, zoom: float = 1.0, dim: float = 0.0) -> None:
        """Draws `image` scaled aspect-fill (`cover`) across the canvas with optional Ken Burns zoom & scrim."""
        QtCore = qt_compat.QtCore
        iw = max(1.0, float(image.width()))
        ih = max(1.0, float(image.height()))
        base_scale = max(self.canvas_w / iw, self.canvas_h / ih) * max(1.0, float(zoom))
        dw = iw * base_scale
        dh = ih * base_scale
        dx = (self.canvas_w - dw) * 0.5
        dy = (self.canvas_h - dh) * 0.5
        painter.drawImage(
            QtCore.QRectF(dx, dy, dw, dh),
            image,
            QtCore.QRectF(0.0, 0.0, iw, ih),
        )
        if dim > 0.01:
            painter.fillRect(0, 0, self.canvas_w, self.canvas_h, _qcolor(self.preset.bg_start, dim))

    def _ensure_backdrop(self) -> Any:
        if self._backdrop_image is not None:
            return self._backdrop_image

        QtCore = qt_compat.QtCore
        QtGui = qt_compat.QtGui
        fmt_rgba = qt_compat.qt_enum(QtGui.QImage, "Format", "Format_RGBA8888")
        aa = qt_compat.qt_enum(QtGui.QPainter, "RenderHint", "Antialiasing")

        img = QtGui.QImage(self.canvas_w, self.canvas_h, fmt_rgba)
        painter = QtGui.QPainter(img)
        painter.setRenderHint(aa, True)
        try:
            grad = QtGui.QLinearGradient(0, 0, self.canvas_w, self.canvas_h)
            grad.setColorAt(0.0, _qcolor(self.preset.bg_start))
            grad.setColorAt(0.5, _qcolor(self.preset.bg_mid))
            grad.setColorAt(1.0, _qcolor(self.preset.bg_end))
            painter.fillRect(0, 0, self.canvas_w, self.canvas_h, grad)

            # Subtle ambient radial glows for depth
            no_pen = qt_compat.qt_enum(QtCore.Qt, "PenStyle", "NoPen")
            painter.setPen(no_pen)

            r1 = max(self.canvas_w, self.canvas_h) * 0.55
            g1 = QtGui.QRadialGradient(self.canvas_w * 0.18, self.canvas_h * 0.15, r1)
            g1.setColorAt(0.0, _qcolor(self.preset.glow_primary, 0.14))
            g1.setColorAt(1.0, _qcolor(self.preset.glow_primary, 0.0))
            painter.fillRect(0, 0, self.canvas_w, self.canvas_h, g1)

            r2 = max(self.canvas_w, self.canvas_h) * 0.52
            g2 = QtGui.QRadialGradient(self.canvas_w * 0.85, self.canvas_h * 0.88, r2)
            g2.setColorAt(0.0, _qcolor(self.preset.glow_secondary, 0.13))
            g2.setColorAt(1.0, _qcolor(self.preset.glow_secondary, 0.0))
            painter.fillRect(0, 0, self.canvas_w, self.canvas_h, g2)

            # Optional ambient backdrop artwork (blurred + dimmed so foreground UI always pops)
            if self.preset.backdrop_image:
                smooth_pix = qt_compat.qt_enum(QtGui.QPainter, "RenderHint", "SmoothPixmapTransform")
                painter.setRenderHint(smooth_pix, True)
                bg_asset = self._load_asset_image(
                    self.preset.backdrop_image,
                    blur_radius=self.preset.backdrop_blur,
                )
                if bg_asset is not None:
                    self._draw_cover_image(painter, bg_asset, zoom=1.04, dim=self.preset.backdrop_dim)
        finally:
            painter.end()

        self._backdrop_image = img
        return img

    def _compute_window_transform(self, state: FrameState) -> tuple[float, float, float]:
        """
        Computes `(origin_x, origin_y, total_scale)` mapping logical window coordinates
        `(wx, wy)` to canvas coordinates `(origin_x + wx * total_scale, origin_y + wy * total_scale)`.
        """
        pad_x = self.canvas_w * self.preset.window_padding_ratio
        pad_y = self.canvas_h * self.preset.window_padding_ratio
        avail_w = max(64.0, self.canvas_w - pad_x * 2.0)
        avail_h = max(64.0, self.canvas_h - pad_y * 2.0)
        base_scale = min(avail_w / max(1.0, self.win_w), avail_h / max(1.0, self.win_h))

        zoom = max(1.0, float(state.camera.zoom))
        scale = base_scale * zoom

        drawn_w = self.win_w * scale
        drawn_h = self.win_h * scale

        # Target canvas placement placing camera center at canvas center
        ox = self.canvas_w * 0.5 - state.camera.center_x * scale
        oy = self.canvas_h * 0.5 - state.camera.center_y * scale

        if zoom <= 1.001:
            ox = (self.canvas_w - drawn_w) * 0.5
            oy = (self.canvas_h - drawn_h) * 0.5
        else:
            # Clamp gently so the zoomed window fills the stage without stray empty margins
            margin_x = min(pad_x * 0.5, 36.0)
            margin_y = min(pad_y * 0.5, 36.0)
            if drawn_w >= self.canvas_w - margin_x * 2.0:
                ox = min(margin_x, max(self.canvas_w - margin_x - drawn_w, ox))
            else:
                ox = (self.canvas_w - drawn_w) * 0.5
            if drawn_h >= self.canvas_h - margin_y * 2.0:
                oy = min(margin_y, max(self.canvas_h - margin_y - drawn_h, oy))
            else:
                oy = (self.canvas_h - drawn_h) * 0.5

        return (ox, oy, scale)

    def render_frame(self, ui_image: Any | None, state: FrameState, *, ui_version: int = 0) -> Any:
        """Composites one complete RGBA QImage frame at `canvas_size`."""
        QtCore = qt_compat.QtCore
        QtGui = qt_compat.QtGui

        if ui_version != self._last_ui_version:
            self._blur_cache.clear()
            self._last_ui_version = ui_version

        aa = qt_compat.qt_enum(QtGui.QPainter, "RenderHint", "Antialiasing")
        text_aa = qt_compat.qt_enum(QtGui.QPainter, "RenderHint", "TextAntialiasing")
        smooth_pix = qt_compat.qt_enum(QtGui.QPainter, "RenderHint", "SmoothPixmapTransform")

        canvas = self._ensure_backdrop().copy()
        painter = QtGui.QPainter(canvas)
        painter.setRenderHint(aa, True)
        painter.setRenderHint(text_aa, True)
        painter.setRenderHint(smooth_pix, True)

        try:
            ox, oy, scale = self._compute_window_transform(state)
            win_rect = QtCore.QRectF(ox, oy, self.win_w * scale, self.win_h * scale)
            radius = self.preset.window_radius * max(1.0, min(1.5, scale))

            # 1. Soft multi-layer drop shadow behind the window
            if ui_image is not None and not ui_image.isNull():
                self._draw_window_shadow(painter, win_rect, radius)

                # 2. Clipped rounded window with HiDPI UI image + window-space effects
                clip_path = QtGui.QPainterPath()
                clip_path.addRoundedRect(win_rect, radius, radius)

                painter.save()
                painter.setClipPath(clip_path)

                src_rect = QtCore.QRectF(0, 0, ui_image.width(), ui_image.height())
                painter.drawImage(win_rect, ui_image, src_rect)

                # 2a. Selective blur on ignored/secondary widgets
                for blur in state.blurs:
                    if blur.alpha > 0.01 and blur.radius > 0.5:
                        self._draw_blur_region(painter, ui_image, blur, ox, oy, scale, ui_version)

                # 2b. Spotlight dimming everywhere outside protagonist widget(s)
                if state.spotlight.dim_opacity > 0.01 and state.spotlight.rects:
                    self._draw_spotlight(painter, win_rect, state, ox, oy, scale)

                # 2c. Highlight glow rings around featured widgets
                for hl in state.highlights:
                    if hl.alpha > 0.01:
                        self._draw_highlight(painter, hl, ox, oy, scale)

                # 2d. Click ripples inside the window
                for ripple in state.cursor.ripples:
                    self._draw_ripple(painter, ripple.x, ripple.y, ripple.progress, ox, oy, scale)

                painter.restore()

                # 2e. Subtle crisp border around the rounded window
                pen = QtGui.QPen(_qcolor(self.preset.window_border, 0.75), 1.25)
                painter.setPen(pen)
                no_brush = qt_compat.qt_enum(QtCore.Qt, "BrushStyle", "NoBrush")
                painter.setBrush(no_brush)
                painter.drawRoundedRect(win_rect, radius, radius)

                # 3. Vector cursor (drawn above window border so it never clips awkwardly)
                if state.cursor.visible:
                    cx = ox + state.cursor.x * scale
                    cy = oy + state.cursor.y * scale
                    self._draw_cursor(painter, cx, cy, state.cursor.press_scale)

            # 4. Floating showcase overlays (Watermark, Caption, Keystroke HUD, Fast-Forward pill)
            wm = state.watermark
            if wm is None and self.preset.watermark_image:
                wm = WatermarkState(
                    image_path=self.preset.watermark_image,
                    position=self.preset.watermark_position,
                    height=self.preset.watermark_height,
                    opacity=self.preset.watermark_opacity,
                )
            if wm is not None and wm.image_path and wm.opacity > 0.01:
                self._draw_watermark(painter, wm)

            if state.caption.alpha > 0.01 and state.caption.text:
                self._draw_caption(painter, state.caption.text, state.caption.position, state.caption.alpha)

            if state.keystroke.alpha > 0.01 and state.keystroke.label:
                self._draw_keystroke_hud(painter, state.keystroke.label, state.keystroke.alpha)

            if state.speed_badge.alpha > 0.01:
                self._draw_speed_badge(
                    painter,
                    state.speed_badge.label,
                    state.speed_badge.speed_multiplier,
                    state.speed_badge.alpha,
                    state.speed_badge.phase,
                )

            # 5. Full-canvas intro / outro slate card
            if state.card is not None and state.card.alpha > 0.01:
                self._draw_slate_card(painter, state.card)
        finally:
            painter.end()

        return canvas

    def _draw_window_shadow(self, painter: Any, win_rect: Any, radius: float) -> None:
        QtCore = qt_compat.QtCore
        no_pen = qt_compat.qt_enum(QtCore.Qt, "PenStyle", "NoPen")
        painter.save()
        painter.setPen(no_pen)
        layers = 7
        for i in range(layers, 0, -1):
            spread = i * 5.5
            y_off = i * 3.0
            alpha = (self.preset.shadow_opacity / layers) * (1.0 - (i - 1) / (layers + 2))
            painter.setBrush(_qcolor("#000000", alpha))
            r = win_rect.adjusted(-spread, -spread * 0.5 + y_off, spread, spread + y_off)
            painter.drawRoundedRect(r, radius + spread * 0.4, radius + spread * 0.4)
        painter.restore()

    def _draw_blur_region(
        self,
        painter: Any,
        ui_image: Any,
        blur: BlurRegion,
        ox: float,
        oy: float,
        scale: float,
        ui_version: int,
    ) -> None:
        QtCore = qt_compat.QtCore
        QtGui = qt_compat.QtGui

        img_sx = ui_image.width() / max(1.0, float(self.win_w))
        img_sy = ui_image.height() / max(1.0, float(self.win_h))

        px = max(0, int(math.floor(blur.rect.x * img_sx)))
        py = max(0, int(math.floor(blur.rect.y * img_sy)))
        pw = min(ui_image.width() - px, max(1, int(math.ceil(blur.rect.w * img_sx))))
        ph = min(ui_image.height() - py, max(1, int(math.ceil(blur.rect.h * img_sy))))
        if pw <= 1 or ph <= 1:
            return

        cache_key = (ui_version, blur.region_id, round(blur.radius, 1))
        blurred = self._blur_cache.get(cache_key)
        if blurred is None:
            patch = ui_image.copy(px, py, pw, ph)
            blurred = _apply_qt_blur(patch, blur.radius * max(1.0, img_sx * 0.75))
            self._blur_cache[cache_key] = blurred

        dst = QtCore.QRectF(
            ox + blur.rect.x * scale,
            oy + blur.rect.y * scale,
            blur.rect.w * scale,
            blur.rect.h * scale,
        )
        painter.save()
        clip = QtGui.QPainterPath()
        clip.addRoundedRect(dst, 6.0 * scale, 6.0 * scale)
        painter.setClipPath(clip)
        painter.setOpacity(max(0.0, min(1.0, blur.alpha)))
        painter.drawImage(dst, blurred, QtCore.QRectF(0, 0, blurred.width(), blurred.height()))
        # Subtle veil to signal "de-emphasized / ignored area"
        painter.fillRect(dst, _qcolor(self.preset.spotlight_color, 0.14 * blur.alpha))
        painter.restore()

    def _draw_spotlight(
        self,
        painter: Any,
        win_rect: Any,
        state: FrameState,
        ox: float,
        oy: float,
        scale: float,
    ) -> None:
        QtCore = qt_compat.QtCore
        QtGui = qt_compat.QtGui
        no_pen = qt_compat.qt_enum(QtCore.Qt, "PenStyle", "NoPen")

        outer = QtGui.QPainterPath()
        outer.addRect(win_rect)

        pad = state.spotlight.padding * scale
        cr = state.spotlight.corner_radius * scale
        for r in state.spotlight.rects:
            cutout = QtGui.QPainterPath()
            cr_rect = QtCore.QRectF(
                ox + r.x * scale - pad,
                oy + r.y * scale - pad,
                r.w * scale + pad * 2.0,
                r.h * scale + pad * 2.0,
            )
            cutout.addRoundedRect(cr_rect, cr, cr)
            outer = outer.subtracted(cutout)

        painter.save()
        painter.setPen(no_pen)
        painter.setBrush(_qcolor(self.preset.spotlight_color, state.spotlight.dim_opacity))
        painter.drawPath(outer)
        painter.restore()

    def _draw_highlight(
        self,
        painter: Any,
        hl: HighlightRegion,
        ox: float,
        oy: float,
        scale: float,
    ) -> None:
        QtCore = qt_compat.QtCore
        QtGui = qt_compat.QtGui
        no_brush = qt_compat.qt_enum(QtCore.Qt, "BrushStyle", "NoBrush")

        color_hex = hl.color or self.preset.accent_color
        pulse_mul = (0.82 + 0.18 * math.sin(hl.phase)) if hl.pulse else 1.0
        eff_alpha = max(0.0, min(1.0, hl.alpha * pulse_mul))
        pad = 5.0 * scale
        dst = QtCore.QRectF(
            ox + hl.rect.x * scale - pad,
            oy + hl.rect.y * scale - pad,
            hl.rect.w * scale + pad * 2.0,
            hl.rect.h * scale + pad * 2.0,
        )
        cr = 9.0 * scale

        painter.save()
        painter.setBrush(no_brush)
        # Soft outer glow rings
        for width, a_scale in ((12.0, 0.10), (7.0, 0.22), (3.5, 0.45)):
            pen = QtGui.QPen(_qcolor(color_hex, eff_alpha * a_scale), width)
            painter.setPen(pen)
            painter.drawRoundedRect(dst, cr, cr)
        # Crisp inner accent outline
        painter.setPen(QtGui.QPen(_qcolor(color_hex, eff_alpha * 0.95), 2.0))
        painter.drawRoundedRect(dst, cr, cr)
        painter.restore()

    def _draw_ripple(
        self,
        painter: Any,
        wx: float,
        wy: float,
        progress: float,
        ox: float,
        oy: float,
        scale: float,
    ) -> None:
        QtCore = qt_compat.QtCore
        QtGui = qt_compat.QtGui
        if progress <= 0.0 or progress >= 1.0:
            return
        cx = ox + wx * scale
        cy = oy + wy * scale
        ease = 1.0 - (1.0 - progress) ** 3
        radius = (8.0 + 36.0 * ease) * max(0.85, min(1.4, scale))
        alpha = (1.0 - progress) * 0.72

        painter.save()
        painter.setBrush(_qcolor(self.preset.accent_color, alpha * 0.28))
        painter.setPen(QtGui.QPen(_qcolor(self.preset.accent_color, alpha), 2.4))
        painter.drawEllipse(QtCore.QPointF(cx, cy), radius, radius)
        painter.restore()

    def _draw_cursor(self, painter: Any, x: float, y: float, press_scale: float) -> None:
        QtCore = qt_compat.QtCore
        QtGui = qt_compat.QtGui
        no_pen = qt_compat.qt_enum(QtCore.Qt, "PenStyle", "NoPen")

        # Classic sleek pointer silhouette normalized at ~26px height
        pts = [
            (0.0, 0.0),
            (0.0, 22.5),
            (5.4, 17.4),
            (9.3, 25.4),
            (12.6, 23.8),
            (8.7, 15.8),
            (16.2, 15.4),
        ]
        path = QtGui.QPainterPath()
        path.moveTo(pts[0][0], pts[0][1])
        for px, py in pts[1:]:
            path.lineTo(px, py)
        path.closeSubpath()

        s = max(0.75, min(1.25, press_scale)) * (self.canvas_h / 960.0)
        painter.save()
        painter.translate(x, y)
        painter.scale(s, s)

        # Drop shadow
        painter.save()
        painter.translate(1.8, 2.6)
        painter.setPen(no_pen)
        painter.setBrush(_qcolor("#000000", 0.38))
        painter.drawPath(path)
        painter.restore()

        # Crisp pointer with white halo border and dark fill
        join_round = qt_compat.qt_enum(QtCore.Qt, "PenJoinStyle", "RoundJoin")
        pen = QtGui.QPen(_qcolor("#FFFFFF", 0.96), 2.1)
        pen.setJoinStyle(join_round)
        painter.setPen(pen)
        painter.setBrush(_qcolor("#0F172A", 0.98))
        painter.drawPath(path)
        painter.restore()

    def _draw_caption(self, painter: Any, text: str, position: str, alpha: float) -> None:
        QtCore = qt_compat.QtCore
        QtGui = qt_compat.QtGui

        doc = QtGui.QTextDocument()
        doc.setDocumentMargin(0)
        safe = html.escape(text)
        font_px = max(18, int(round(self.canvas_h * 0.022)))
        doc.setHtml(
            f"<div style='font-family: Segoe UI, Inter, Arial, sans-serif; "
            f"font-size: {font_px}px; font-weight: 600; color: {self.preset.caption_text}; "
            f"text-align: center;'>{safe}</div>"
        )
        max_w = self.canvas_w * 0.72
        doc.setTextWidth(-1)
        ideal_w = min(max_w, doc.idealWidth())
        doc.setTextWidth(ideal_w)
        text_size = doc.size()

        pad_x = 28.0
        pad_y = 14.0
        pill_w = text_size.width() + pad_x * 2.0
        pill_h = text_size.height() + pad_y * 2.0
        px = (self.canvas_w - pill_w) * 0.5
        slide = (1.0 - alpha) * 14.0
        if position == "top":
            py = self.canvas_h * 0.038 - slide
        else:
            py = self.canvas_h - pill_h - self.canvas_h * 0.042 + slide

        pill_rect = QtCore.QRectF(px, py, pill_w, pill_h)
        painter.save()
        painter.setOpacity(max(0.0, min(1.0, alpha)))
        painter.setBrush(_qcolor(self.preset.caption_bg, 0.88))
        painter.setPen(QtGui.QPen(_qcolor(self.preset.caption_border, 0.85), 1.4))
        painter.drawRoundedRect(pill_rect, pill_h * 0.5, pill_h * 0.5)

        painter.translate(px + pad_x, py + pad_y)
        doc.drawContents(painter)
        painter.restore()

    def _draw_keystroke_hud(self, painter: Any, label: str, alpha: float) -> None:
        QtCore = qt_compat.QtCore
        QtGui = qt_compat.QtGui

        doc = QtGui.QTextDocument()
        doc.setDocumentMargin(0)
        safe = html.escape(label)
        font_px = max(16, int(round(self.canvas_h * 0.019)))
        doc.setHtml(
            f"<div style='font-family: Consolas, Cascadia Code, monospace; "
            f"font-size: {font_px}px; font-weight: 700; color: {self.preset.hud_text};'>{safe}</div>"
        )
        doc.setTextWidth(-1)
        sz = doc.size()

        pad_x = 18.0
        pad_y = 10.0
        box_w = sz.width() + pad_x * 2.0
        box_h = sz.height() + pad_y * 2.0
        bx = self.canvas_w - box_w - self.canvas_w * 0.035
        by = self.canvas_h - box_h - self.canvas_h * 0.045 + (1.0 - alpha) * 10.0

        painter.save()
        painter.setOpacity(max(0.0, min(1.0, alpha)))
        painter.setBrush(_qcolor(self.preset.hud_bg, 0.90))
        painter.setPen(QtGui.QPen(_qcolor(self.preset.hud_border, 0.9), 1.5))
        painter.drawRoundedRect(QtCore.QRectF(bx, by, box_w, box_h), 10.0, 10.0)
        painter.translate(bx + pad_x, by + pad_y)
        doc.drawContents(painter)
        painter.restore()

    def _draw_speed_badge(
        self,
        painter: Any,
        label: str,
        speed_multiplier: float,
        alpha: float,
        phase: float,
    ) -> None:
        """Draws a sleek animated fast-forward pill using vector chevrons (zero emoji font risk)."""
        QtCore = qt_compat.QtCore
        QtGui = qt_compat.QtGui
        no_pen = qt_compat.qt_enum(QtCore.Qt, "PenStyle", "NoPen")

        spd_str = f"{speed_multiplier:.1f}x" if speed_multiplier < 10.0 else f"{int(round(speed_multiplier))}x"
        text = f"{label}  ·  {spd_str}" if label else spd_str

        doc = QtGui.QTextDocument()
        doc.setDocumentMargin(0)
        font_px = max(15, int(round(self.canvas_h * 0.0175)))
        doc.setHtml(
            f"<div style='font-family: Segoe UI, Inter, Arial, sans-serif; "
            f"font-size: {font_px}px; font-weight: 700; color: {self.preset.speed_text};'>"
            f"{html.escape(text)}</div>"
        )
        doc.setTextWidth(-1)
        sz = doc.size()

        icon_w = 28.0
        pad_x = 18.0
        pad_y = 9.0
        pill_w = icon_w + sz.width() + pad_x * 2.0
        pill_h = max(sz.height() + pad_y * 2.0, 38.0)
        px = self.canvas_w - pill_w - self.canvas_w * 0.032
        py = self.canvas_h * 0.035 - (1.0 - alpha) * 8.0

        painter.save()
        painter.setOpacity(max(0.0, min(1.0, alpha)))
        painter.setBrush(_qcolor(self.preset.speed_bg, 0.90))
        painter.setPen(QtGui.QPen(_qcolor(self.preset.speed_border, 0.90), 1.5))
        painter.drawRoundedRect(QtCore.QRectF(px, py, pill_w, pill_h), pill_h * 0.5, pill_h * 0.5)

        # Draw 2 animated fast-forward vector triangles (>> icon)
        painter.setPen(no_pen)
        cy = py + pill_h * 0.5
        base_x = px + pad_x
        for i in range(2):
            pulse = 0.55 + 0.45 * math.sin(phase * 2.0 - i * 1.1)
            painter.setBrush(_qcolor(self.preset.accent_color, pulse))
            tri = QtGui.QPainterPath()
            tx = base_x + i * 10.5
            tri.moveTo(tx, cy - 6.0)
            tri.lineTo(tx + 9.0, cy)
            tri.lineTo(tx, cy + 6.0)
            tri.closeSubpath()
            painter.drawPath(tri)

        painter.translate(px + pad_x + icon_w, py + (pill_h - sz.height()) * 0.5)
        doc.drawContents(painter)
        painter.restore()

    def _draw_watermark(self, painter: Any, wm: WatermarkState) -> None:
        QtCore = qt_compat.QtCore
        img = self._load_asset_image(wm.image_path)
        if img is None:
            return
        ih = max(1.0, float(img.height()))
        iw = max(1.0, float(img.width()))
        target_h = max(16.0, float(wm.height) * (self.canvas_h / 1080.0))
        target_w = target_h * (iw / ih)
        margin_x = self.canvas_w * 0.024
        margin_y = self.canvas_h * 0.028

        pos = wm.position.strip().lower()
        x = (self.canvas_w - target_w - margin_x) if "right" in pos else margin_x
        y = (self.canvas_h - target_h - margin_y) if "bottom" in pos else margin_y

        painter.save()
        painter.setOpacity(max(0.0, min(1.0, wm.opacity)))
        painter.drawImage(
            QtCore.QRectF(x, y, target_w, target_h),
            img,
            QtCore.QRectF(0.0, 0.0, iw, ih),
        )
        painter.restore()

    def _draw_slate_card(self, painter: Any, card: SlateCardState) -> None:
        QtCore = qt_compat.QtCore
        QtGui = qt_compat.QtGui

        painter.save()
        painter.setOpacity(max(0.0, min(1.0, card.alpha)))
        # Backdrop: custom hero artwork with Ken Burns zoom + scrim, or preset gradient backdrop
        bg_asset = (
            self._load_asset_image(card.background_image, blur_radius=card.bg_blur)
            if card.background_image
            else None
        )
        if bg_asset is not None:
            self._draw_cover_image(painter, bg_asset, zoom=card.bg_zoom, dim=card.bg_dim)
            # Subtle radial vignette so centered typography stays ultra-legible
            vig = QtGui.QRadialGradient(
                self.canvas_w * 0.5,
                self.canvas_h * 0.5,
                max(self.canvas_w, self.canvas_h) * 0.62,
            )
            vig.setColorAt(0.0, _qcolor(self.preset.bg_start, 0.10))
            vig.setColorAt(1.0, _qcolor("#000000", 0.55))
            painter.fillRect(0, 0, self.canvas_w, self.canvas_h, vig)
        else:
            painter.drawImage(0, 0, self._ensure_backdrop())

        logo_img = self._load_asset_image(card.logo_path) if card.logo_path else None
        logo_h = 0.0
        logo_w = 0.0
        logo_gap = 0.0
        if logo_img is not None:
            logo_h = max(32.0, float(card.logo_height) * (self.canvas_h / 1080.0))
            logo_w = logo_h * (max(1.0, float(logo_img.width())) / max(1.0, float(logo_img.height())))
            logo_gap = 26.0

        title_px = max(36, int(round(self.canvas_h * 0.056)))
        sub_px = max(18, int(round(self.canvas_h * 0.024)))
        badge_px = max(13, int(round(self.canvas_h * 0.015)))

        badge_html = ""
        if card.badge:
            badge_html = (
                f"<div style='margin-bottom: 18px;'>"
                f"<span style='background-color: {self.preset.card_badge_bg}; "
                f"color: {self.preset.card_badge_text}; padding: 6px 16px; "
                f"font-size: {badge_px}px; font-weight: 800; letter-spacing: 1.5px;'>"
                f"{html.escape(card.badge.upper())}</span></div>"
            )

        sub_html = ""
        if card.subtitle:
            sub_html = (
                f"<div style='margin-top: 16px; font-size: {sub_px}px; font-weight: 400; "
                f"color: {self.preset.card_subtitle_color};'>{html.escape(card.subtitle)}</div>"
            )

        doc = QtGui.QTextDocument()
        doc.setDocumentMargin(0)
        doc.setTextWidth(self.canvas_w * 0.78)
        doc.setHtml(
            f"<div style='font-family: Segoe UI, Inter, Arial, sans-serif; text-align: center;'>"
            f"{badge_html}"
            f"<div style='font-size: {title_px}px; font-weight: 800; "
            f"color: {self.preset.card_title_color};'>{html.escape(card.title)}</div>"
            f"{sub_html}</div>"
        )
        sz = doc.size()
        total_h = logo_h + logo_gap + sz.height()
        top_y = (self.canvas_h - total_h) * 0.5 + card.slide_px
        dx = (self.canvas_w - doc.textWidth()) * 0.5
        dy = top_y + logo_h + logo_gap

        if logo_img is not None:
            lx = (self.canvas_w - logo_w) * 0.5
            painter.drawImage(
                QtCore.QRectF(lx, top_y, logo_w, logo_h),
                logo_img,
                QtCore.QRectF(0.0, 0.0, float(logo_img.width()), float(logo_img.height())),
            )
        else:
            # Subtle horizontal accent bar above title when no logo is supplied
            no_pen = qt_compat.qt_enum(QtCore.Qt, "PenStyle", "NoPen")
            painter.setPen(no_pen)
            bar_w = 88.0
            painter.setBrush(_qcolor(self.preset.accent_color, 0.9))
            painter.drawRoundedRect(
                QtCore.QRectF((self.canvas_w - bar_w) * 0.5, dy - 26.0, bar_w, 4.0),
                2.0,
                2.0,
            )

        painter.translate(dx, dy)
        doc.drawContents(painter)
        painter.restore()


def grab_widget_hidpi(widget: Any, *, capture_scale: float = 2.0) -> Any:
    """
    Captures `widget` into a crisp HiDPI RGBA QImage for sharp zooms (works native and offscreen).
    """
    QtCore = qt_compat.QtCore
    QtGui = qt_compat.QtGui

    w = max(1, int(widget.width()))
    h = max(1, int(widget.height()))
    scale = max(1.0, min(3.0, float(capture_scale)))

    fmt_rgba = qt_compat.qt_enum(QtGui.QImage, "Format", "Format_RGBA8888")
    pw = max(1, int(round(w * scale)))
    ph = max(1, int(round(h * scale)))

    image = QtGui.QImage(pw, ph, fmt_rgba)
    image.setDevicePixelRatio(scale)
    image.fill(QtGui.QColor(0, 0, 0, 0))

    painter = QtGui.QPainter(image)
    try:
        widget.render(painter, QtCore.QPoint(0, 0))
    finally:
        painter.end()

    return image
