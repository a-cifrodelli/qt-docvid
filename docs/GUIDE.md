# `qt-docvid` User & Director Guide

This guide covers how to customize visual style, modulate video pacing, protect sensitive data without mutating live Qt widgets, distill slow computations, and compose multi-scene showcase videos.

---

## 1. Customizing Visual Style (`VisualPreset`)

`qt-docvid` ships with three built-in visual presets:

| Preset | Best For |
| :--- | :--- |
| `showcase_dark` | Dark-theme product demos, social launch clips, hero videos |
| `showcase_light` | Light-theme desktop apps and bright documentation pages |
| `minimal_docs` | Compact, low-padding clips embedded in Markdown docs |

### Registering a Custom Brand Preset

You can register your own `VisualPreset` directly in your scene module and reference it from `[tool.qt_docvid]`, `@scene(..., preset="...")`, or `--preset`:

```python
from qt_docvid import VisualPreset, register_preset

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
        backdrop_image="assets/hero_artwork.jpg",  # Optional ambient stage wallpaper
        backdrop_blur=18.0,
        backdrop_dim=0.65,
        watermark_image="assets/app_icon_transparent.png",
        watermark_position="bottom_left",
        watermark_height=34.0,
        watermark_opacity=0.68,
    )
)
```

### Branded Intro/Outro Slates (`logo`, `background_image`, `ken_burns`)

```python
ctx.title_card(
    "My Desktop App",
    subtitle="100% Local · Fast · Deterministic",
    badge="Live Showcase",
    logo="assets/app_icon_transparent.png",
    logo_height=120,
    background_image="assets/hero_artwork.jpg",
    bg_dim=0.58,
    ken_burns=0.06,  # Subtle cinematic zoom over the hero artwork
)
```

---

## 2. Modulating Rhythm & Pacing (`PacingProfile`)

Instead of tweaking millisecond durations on every `click`, `move_to`, `focus`, or `type_text` call, `qt-docvid` lets you tune the rhythm globally, per scene, or even mid-scene:

| Profile | `speed_scale` | Typing (`cps`) | Best For |
| :--- | :---: | :---: | :--- |
| `snappy` | `0.80` | `22` | Fast 15–30s social / changelog clips |
| `balanced` | `1.00` | `15` | General feature demos and README previews *(default)* |
| `cinematic` | `1.22` | `12` | Calm keynote / landing-page walkthroughs |

### Switching Pacing via Config, Decorator, CLI, or Mid-Scene

```toml
[tool.qt_docvid]
preset = "showcase_dark"
pacing = "snappy"
```

```python
from qt_docvid import PacingProfile, register_pacing, scene

register_pacing(
    PacingProfile(
        name="ultra_crisp",
        speed_scale=0.65,
        move_ms=280,
        click_hold_ms=140,
        typing_cps=26.0,
        zoom_ms=340,
        focus_ms=320,
    )
)

@scene("quick_tour", pacing="ultra_crisp")
def record_quick_tour(ctx):
    ...
    # Slow down for a dramatic reveal mid-scene
    ctx.set_pacing("cinematic")
    with ctx.focus("result_card", zoom=1.6):
        ctx.hold(900)
```

From CLI:
```bash
qt-docvid record --preset emerald_studio --pacing snappy
```

---

## 3. Zero-Mutation Placeholder Masking vs. Selective Blur

`qt-docvid` separates **privacy obfuscation** from **visual focus**:

### A. Sensitive Data → Native Placeholders (Zero Blur, Zero Mutation)

Use `ctx.redact(...)` and `ctx.redact_pattern(...)` whenever a widget holds real credentials, paths, emails, IPs, or tokens. The substitution happens strictly at **paint time** (`QEvent.Paint` + `QStyledItemDelegate`), so:
- `widget.text()`, `widget.toPlainText()`, and Qt item models **never change** in memory.
- Live backend calls, validators, and signals continue reading the real values underneath.
- Typography, padding, QSS borders, and dark/light themes remain 100% native.

```python
# Global regex masks across labels, line edits, text boxes, and QTableView/QTreeView/QListView
ctx.redact_pattern(r"C:\\Users\\[^\\]+", "~")
ctx.redact_pattern(r"[a-zA-Z0-9._%+-]+@corp\.internal", "demo@example.com")

# Progressive typing mask: types the REAL secret into QLineEdit while visually revealing the placeholder
ctx.redact("api_token_edit", "sk-demo-token-9f2a", progressive=True)
ctx.type_text("api_token_edit", "sk-live-secret-9981")

# Fail-fast leak guardrail: aborts the run if any forbidden token leaks into rendered UI text
ctx.forbid_text(["sk-live-secret", "corp.internal", r"C:\Users"])
```

### B. Distracting Secondary Panels → Selective Blur & Protagonist Spotlight

Use `ctx.blur(...)`, `ctx.focus(...)`, and `ctx.highlight(...)` to guide the viewer's eye:

```python
with ctx.blur("noisy_log_sidebar", radius=12.0):
    with ctx.focus(
        "deploy_panel",
        zoom=1.5,
        dim=0.45,
        highlight=True,
        caption="Focus stays sharp while secondary panels stay out of the way",
    ):
        ctx.click("deploy_btn")
```

---

## 4. Compressing Slow Real Operations (`fast_forward`)

Real backend calls, builds, indexing, or streaming tasks can take tens of seconds. Wrapping them in `ctx.fast_forward(...)` or passing `fast_forward=True` to `ctx.wait_until(...)`:

1. Buffers sampled UI frames into a content-hash deduplicated `FrameBuffer` (minimal RAM even over multi-minute waits).
2. Collapses static idle periods longer than `max_idle_ms` (`skip_idle=True`).
3. Resamples active frames into `target_duration_ms` (or fixed `speed=8.0`) using a smooth `1x -> Nx -> 1x` speed ramp.
4. Renders an animated top-right `>>` speed badge with live speed readout.

```python
# Style 1: context manager
with ctx.fast_forward(target_duration_ms=1800, skip_idle=True, max_idle_ms=250, badge="Indexing"):
    ctx.click("reindex_btn")
    ctx.wait_until(lambda: win.index_ready, timeout_ms=60_000, record=True)

# Style 2: one-liner on wait_until
ctx.wait_until(
    lambda: win.job_finished,
    timeout_ms=60_000,
    record=True,
    fast_forward=True,
    target_duration_ms=2000,
    badge="Compiling",
)
```

---

## 5. Multi-Scene Storyboards & External Compositor Interop

### Stitching Multiple Scenes (`@storyboard`)

```python
from qt_docvid import storyboard

storyboard(
    "product_tour",
    scenes=["onboarding", "deploy_flow", "audit_table"],
    transition="crossfade",  # crossfade | fadeblack | dissolve | slideleft | wipeleft | none
    transition_ms=420,
    themes=["dark"],
)
```

### Exporting Raw Tracks (`--export-track`)

Pass `--export-track` (or `export_track = true` in `pyproject.toml`) to also emit:
- `<scene>_raw.mp4`: the clean, redacted Qt window without backdrop or overlays
- `<scene>_timeline.json`: frame-accurate timestamps, widget bounding boxes (`QRect`), cursor moves, clicks, focus targets, captions, and fast-forward telemetry

This keeps your scenes 100% portable if you ever want to feed a flagship trailer into an external motion-graphics tool.

---

## 6. Headless CI Validation

Run fast leak & scene health checks in CI without slow full-video encoding:

```bash
qt-docvid check --offscreen
```

This executes every non-`live` scene headlessly, verifies widget lookups, exercises UI interactions, applies visual redaction, and enforces all `ctx.forbid_text()` leak guardrails.
