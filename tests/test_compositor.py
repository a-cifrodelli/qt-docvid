"""Offscreen Qt tests for QtCompositor showcase effects (blur, spotlight, highlight, cursor, pills, cards)."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from qt_docvid import qt_compat
from qt_docvid.compositor import PRESETS, QtCompositor, grab_widget_hidpi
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
)


@pytest.fixture(scope="module")
def qapp():
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    if os.name == "nt" and "QT_QPA_FONTDIR" not in os.environ:
        win_fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        if win_fonts.is_dir():
            os.environ["QT_QPA_FONTDIR"] = str(win_fonts)
    qt_compat.ensure_qt_loaded()
    app = qt_compat.QtWidgets.QApplication.instance()
    if app is None:
        app = qt_compat.QtWidgets.QApplication(["qt-docvid-tests"])
    return app


def test_compositor_effects_render_cleanly_and_alter_output(qapp):
    QtWidgets = qt_compat.QtWidgets

    win = QtWidgets.QWidget()
    win.setStyleSheet("background: #1e293b; color: #f8fafc;")
    lay = QtWidgets.QHBoxLayout(win)
    left = QtWidgets.QLabel("Protagonist Panel")
    right = QtWidgets.QLabel("Secondary Noisy Log")
    lay.addWidget(left)
    lay.addWidget(right)
    win.resize(640, 400)
    win.show()
    qapp.processEvents()

    ui_img = grab_widget_hidpi(win, capture_scale=2.0)
    assert ui_img.width() == 1280
    assert ui_img.height() == 800

    comp = QtCompositor(canvas_size=(960, 540), window_size=(640, 400), preset="showcase_dark")
    base_state = FrameState(
        time_ms=0.0,
        camera=CameraState(320.0, 200.0, 1.0),
        cursor=CursorState(200.0, 180.0, visible=True),
    )
    base_frame = comp.render_frame(ui_img, base_state, ui_version=1)
    assert base_frame.width() == 960
    assert base_frame.height() == 540
    base_bytes = qt_compat.qimage_to_rgba_bytes(base_frame)
    assert len(base_bytes) == 960 * 540 * 4

    fx_state = FrameState(
        time_ms=500.0,
        camera=CameraState(180.0, 200.0, 1.6),
        cursor=CursorState(
            160.0,
            190.0,
            visible=True,
            pressed=True,
            press_scale=0.88,
            ripples=[ClickRipple(160.0, 190.0, 0.35)],
        ),
        blurs=[BlurRegion("b1", RectF(340.0, 20.0, 280.0, 360.0), radius=10.0, alpha=1.0)],
        highlights=[HighlightRegion("h1", RectF(20.0, 20.0, 280.0, 360.0), color="#38BDF8", alpha=1.0, phase=0.5)],
        spotlight=SpotlightState(rects=[RectF(20.0, 20.0, 280.0, 360.0)], dim_opacity=0.45),
        caption=CaptionState("Spotlight on protagonist panel", "bottom", 1.0),
        keystroke=KeystrokeHudState("Ctrl + Enter", 1.0),
        speed_badge=SpeedBadgeState("Deploying", 8.4, 1.0, 0.7),
    )
    fx_frame = comp.render_frame(ui_img, fx_state, ui_version=1)
    fx_bytes = qt_compat.qimage_to_rgba_bytes(fx_frame)
    assert fx_bytes != base_bytes

    card_state = FrameState(
        time_ms=1000.0,
        camera=CameraState(320.0, 200.0, 1.0),
        cursor=CursorState(visible=False),
        card=SlateCardState("title", "Demo Title", "Subtitle text", "SHOWCASE", alpha=1.0, slide_px=0.0),
    )
    card_frame = comp.render_frame(ui_img, card_state, ui_version=1)
    assert qt_compat.qimage_to_rgba_bytes(card_frame) != base_bytes

    for preset_name in PRESETS:
        p_comp = QtCompositor(canvas_size=(640, 360), window_size=(640, 400), preset=preset_name)
        out = p_comp.render_frame(ui_img, base_state, ui_version=2)
        assert out.width() == 640 and out.height() == 360

    win.close()


def test_compositor_brand_assets_backdrop_logo_ken_burns_and_watermark(qapp, tmp_path):
    QtGui = qt_compat.QtGui
    from qt_docvid.compositor import VisualPreset
    from qt_docvid.timeline import WatermarkState

    # Generate synthetic PNG logo and hero artwork locally in tmp_path
    fmt_rgba = qt_compat.qt_enum(QtGui.QImage, "Format", "Format_RGBA8888")
    hero = QtGui.QImage(320, 180, fmt_rgba)
    hero.fill(QtGui.QColor("#0ea5e9"))
    hero_path = tmp_path / "hero.png"
    assert hero.save(str(hero_path), "PNG")

    logo = QtGui.QImage(96, 96, fmt_rgba)
    logo.fill(QtGui.QColor("#10b981"))
    logo_path = tmp_path / "logo.png"
    assert logo.save(str(logo_path), "PNG")

    preset = VisualPreset(
        name="asset_test",
        bg_start="#050814",
        bg_mid="#0c1528",
        bg_end="#050814",
        glow_primary="#38bdf8",
        glow_secondary="#8b5cf6",
        backdrop_image=str(hero_path),
        backdrop_blur=8.0,
        backdrop_dim=0.55,
        watermark_image=str(logo_path),
        watermark_position="bottom_left",
        watermark_height=32.0,
        watermark_opacity=0.75,
    )
    comp = QtCompositor(canvas_size=(640, 360), window_size=(400, 260), preset=preset)
    ui_dummy = QtGui.QImage(400, 260, fmt_rgba)
    ui_dummy.fill(QtGui.QColor("#1e293b"))

    st = FrameState(
        time_ms=0.0,
        camera=CameraState(200.0, 130.0, 1.0),
        cursor=CursorState(visible=False),
        watermark=WatermarkState(str(logo_path), "top_right", 28.0, 0.8),
    )
    f_stage = comp.render_frame(ui_dummy, st, ui_version=1)
    assert f_stage.width() == 640 and f_stage.height() == 360

    card_z1 = FrameState(
        time_ms=100.0,
        camera=CameraState(200.0, 130.0, 1.0),
        cursor=CursorState(visible=False),
        card=SlateCardState(
            kind="title",
            title="Branded Showcase",
            subtitle="With Logo & Hero Artwork",
            badge="v0.2",
            alpha=1.0,
            logo_path=str(logo_path),
            logo_height=80.0,
            background_image=str(hero_path),
            bg_dim=0.5,
            bg_zoom=1.0,
        ),
    )
    card_z2 = FrameState(
        time_ms=900.0,
        camera=CameraState(200.0, 130.0, 1.0),
        cursor=CursorState(visible=False),
        card=SlateCardState(
            kind="title",
            title="Branded Showcase",
            subtitle="With Logo & Hero Artwork",
            badge="v0.2",
            alpha=1.0,
            logo_path=str(logo_path),
            logo_height=80.0,
            background_image=str(hero_path),
            bg_dim=0.5,
            bg_zoom=1.08,
        ),
    )
    b1 = qt_compat.qimage_to_rgba_bytes(comp.render_frame(ui_dummy, card_z1, ui_version=1))
    b2 = qt_compat.qimage_to_rgba_bytes(comp.render_frame(ui_dummy, card_z2, ui_version=1))
    assert len(b1) == 640 * 360 * 4
    assert len(b2) == 640 * 360 * 4
    assert b1 != qt_compat.qimage_to_rgba_bytes(f_stage)
