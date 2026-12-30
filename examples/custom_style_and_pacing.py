"""
Example demonstrating custom visual styling (`VisualPreset`) and rhythm modulation (`PacingProfile`),
including mid-scene pacing changes via `ctx.set_pacing(...)`.

Run from the repository root:
    qt-docvid --scenes examples/custom_style_and_pacing.py record --offscreen --output-dir .demo_out
"""
from __future__ import annotations

from qt_docvid import (
    PacingProfile,
    VideoContext,
    VisualPreset,
    qt_compat,
    register_pacing,
    register_preset,
    scene,
)

register_preset(
    VisualPreset(
        name="emerald_studio",
        bg_start="#04120E",
        bg_mid="#0A1F1A",
        bg_end="#061410",
        glow_primary="#10B981",
        glow_secondary="#06B6D4",
        window_radius=16.0,
        window_border="#1F3A33",
        accent_color="#34D399",
        speed_border="#34D399",
        card_badge_bg="#10B981",
        card_badge_text="#022C22",
    )
)

register_pacing(
    PacingProfile(
        name="punchy_social",
        speed_scale=0.72,
        move_ms=320,
        click_hold_ms=150,
        typing_cps=24.0,
        zoom_ms=360,
        focus_ms=340,
        effect_fade_ms=160,
        card_ms=900,
    )
)


@scene(
    "custom_brand_tour",
    size=(900, 520),
    canvas_size=(1280, 720),
    fps=30,
    preset="emerald_studio",
    pacing="punchy_social",
    themes=["dark"],
)
def record_custom_brand_tour(ctx: VideoContext):
    QtWidgets = qt_compat.QtWidgets

    win = QtWidgets.QWidget()
    win.setStyleSheet(
        "QWidget { background: #071914; color: #ecfdf5; font-size: 14px; }"
        "QLineEdit { background: #04120e; border: 1px solid #1f3a33; border-radius: 6px; padding: 8px; }"
        "QPushButton { background: #10b981; color: #022c22; border-radius: 6px; "
        "padding: 8px 16px; font-weight: 700; }"
    )
    lay = QtWidgets.QVBoxLayout(win)
    lay.setContentsMargins(24, 24, 24, 24)
    lay.setSpacing(14)

    hdr = QtWidgets.QLabel("Custom Style & Pacing Demo")
    hdr.setStyleSheet("font-size: 20px; font-weight: 700;")
    name_edit = QtWidgets.QLineEdit()
    name_edit.setObjectName("project_name")
    name_edit.setPlaceholderText("Project name...")
    status = QtWidgets.QLabel("Waiting for input")
    status.setObjectName("result_status")
    btn = QtWidgets.QPushButton("Create Workspace")
    btn.setObjectName("create_btn")
    btn.clicked.connect(lambda: status.setText(f"Workspace '{name_edit.text()}' created!"))

    lay.addWidget(hdr)
    lay.addWidget(name_edit)
    lay.addWidget(btn)
    lay.addWidget(status)
    lay.addStretch(1)

    ctx.mount(win)
    ctx.title_card("Custom Style & Pacing", subtitle="Brand Preset + Dynamic Rhythm", badge="Showcase")

    # Fast punchy interaction
    with ctx.focus(name_edit, zoom=1.45, caption="Snappy pacing for quick data entry"):
        ctx.type_text(name_edit, "acme-analytics")

    ctx.click(btn)

    # Switch to cinematic pacing for the final reveal
    ctx.set_pacing("cinematic")
    with ctx.highlight(status, color="#34D399"):
        with ctx.caption("Smoothly switch pacing mid-scene for key reveals"):
            ctx.hold(750)

    yield win
