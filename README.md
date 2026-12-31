# qt-docvid

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Qt: PySide6 / PyQt6](https://img.shields.io/badge/Qt-PySide6%20%7C%20PyQt6-41CD52?logo=qt&logoColor=white)](https://www.qt.io/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Code style: Ruff](https://img.shields.io/badge/code%20style-ruff-261230?logo=ruff)](https://docs.astral.sh/ruff/)

**Deterministic, programmatic showcase video generator for PySide6 and PyQt6 applications.**

Sibling project to [`qt-docshot`](https://github.com/a-cifrodelli/qt-docshot), sharing the same zero-invasion philosophy, declarative scene dialect, and offscreen CI readiness — purpose-built for smooth, non-robotic product showcase videos without manual screen recording or Node/browser stacks.

<p align="center">
  <img src="docs/assets/videos/full_showcase.gif" alt="qt-docvid programmatic showcase demo" width="96%" />
</p>
<p align="center">
  <sub>
    Generated 100% programmatically from <a href="examples/demo_showcase.py"><code>examples/demo_showcase.py</code></a> — featuring zero-mutation placeholder masking (real token validated underneath), selective sidebar blur, protagonist spotlight focus, smart fast-forward distillation, <code>QStyledItemDelegate</code> table redaction, and multi-scene crossfade storyboard.
    · <a href="docs/assets/videos/full_showcase.mp4">Watch full 60 fps MP4</a>
  </sub>
</p>

---

## Why `qt-docvid`?

- **Zero invasion in `src/`**: scenes live in external files (just like `tests/`). Your production app never imports `qt_docvid`.
- **Zero-mutation visual placeholder obfuscation**: mask sensitive inputs, labels, rich text, and item views (`QTableView` / `QTreeView` / `QListView`) strictly at **paint time** (`QEvent.Paint` + `QStyledItemDelegate`). Underlying widget values and Qt models stay **100% intact** so live backend calls, auth tokens, and file paths keep working uninterrupted underneath — with **no ugly blur** over sensitive text and a fail-fast `ctx.forbid_text()` leak guardrail.
- **Smart Fast-Forward & Time Distillation**: compress slow real-world computations (builds, indexing, streaming, network waits) via `with ctx.fast_forward(...)` — automatically deduplicating idle stretches (`skip_idle=True`), resampling active bursts with smooth `1x -> Nx -> 1x` speed ramping, and rendering an animated `>>` speed pill.
- **Showcase-grade 60 fps pure-Qt compositor**: gradient backdrop, rounded window frame with soft shadow, curved Bézier cursor with click ripple, spring-eased camera `zoom_to`/`pan`, protagonist `focus` spotlight, pulsing `highlight` glow, selective `blur` on distracting secondary widgets, HTML/CSS `caption`/`title_card`/`outro_card`, and corner keystroke HUD.
- **Customizable Style & Pacing**: pick or register custom `VisualPreset`s (`showcase_dark`, `showcase_light`, `minimal_docs`) and `PacingProfile`s (`snappy`, `balanced`, `cinematic`), or modulate pacing dynamically mid-scene via `ctx.set_pacing(...)`.
- **Multi-scene `@storyboard` stitching**: combine individual scenes into one continuous showcase video with FFmpeg `xfade` transitions (`crossfade`, `fadeblack`, `slideleft`, etc.).
- **Zero lock-in (`--export-track`)**: optionally exports `timeline.json` (timestamps, live widget `QRect`s, cursor/camera/fast-forward events) + `raw.mp4` for downstream external compositors.
- **Minimal & binding-agnostic**: works with whichever Qt6 binding (`PySide6` or `PyQt6`) is already installed, plus `ffmpeg` on `PATH`. Zero extra Python packages required.

---

## Installation

Add `qt-docvid` to your project's optional `docs` or `dev` dependencies in `pyproject.toml`:

```toml
[project.optional-dependencies]
docs = [
    "qt-docvid @ git+https://github.com/a-cifrodelli/qt-docvid.git",
]
```

Or install directly with `pip`:

```bash
pip install "qt-docvid @ git+https://github.com/a-cifrodelli/qt-docvid.git"
```

Ensure `ffmpeg` is available on your `PATH` (or configure `ffmpeg_path` in `[tool.qt_docvid]`).

---

## Quickstart

### 1. Configure `[tool.qt_docvid]` in `pyproject.toml`

```toml
[tool.qt_docvid]
scenes = ["docs/video_scenes.py"]
output_dir = "docs/assets/videos"
default_size = [1280, 760]
canvas_size = [1920, 1080]
fps = 60
formats = ["mp4", "gif"]
default_themes = ["dark"]
preset = "showcase_dark"   # showcase_dark | showcase_light | minimal_docs | custom
pacing = "balanced"        # snappy | balanced | cinematic | custom
mode = "native"            # "native" for crisp desktop renders, "offscreen" for headless CI
capture_scale = 2.0        # HiDPI supersampling for razor-sharp zooms
```

### 2. Write declarative showcase scenes (`docs/video_scenes.py`)

```python
from qt_docvid import VideoContext, scene, storyboard, theme_applier


@scene("deploy_flow", size=(1280, 760), themes=["dark"])
def record_deploy(ctx: VideoContext):
    # Pure paint-time regex masks + fail-fast leak guardrail
    ctx.redact_pattern(r"C:\\Users\\[^\\]+", "~")
    ctx.forbid_text(["sk-live-secret"])

    win = build_my_window()
    ctx.mount(win)

    # Underlying QLineEdit receives the REAL secret while screen renders the placeholder
    ctx.redact("token_input", "sk-demo-token-9f2a", progressive=True)

    ctx.title_card("One-Click Release", subtitle="Fast · Deterministic · Secure", badge="Showcase")

    with ctx.blur("telemetry_sidebar", radius=12):
        with ctx.focus("deploy_card", zoom=1.5, caption="Type real credentials safely"):
            ctx.type_text("token_input", "sk-live-secret-9981")
            ctx.click("deploy_btn")

        # Compress slow real computation into a crisp 1.8s highlight
        with ctx.fast_forward(target_duration_ms=1800, skip_idle=True, badge="Deploying"):
            ctx.wait_until(lambda: win.is_deployed(), timeout_ms=30_000, record=True)

    with ctx.highlight("status_badge", color="#10B981"):
        ctx.hold(900)

    yield win


storyboard("product_tour", scenes=["deploy_flow"], transition="crossfade")
```

### 3. Record & verify via CLI

```bash
# List registered scenes and storyboards
qt-docvid list

# Fast CI dry-run (verifies widgets, redaction, and forbid_text leak guardrails)
qt-docvid check --offscreen

# Record MP4 + GIF + GALLERY.md + timeline.json/raw.mp4
qt-docvid record --format mp4,gif --pacing snappy --export-track --gallery

# Record a single scene or storyboard with a specific preset
qt-docvid record --scene deploy_flow --preset showcase_dark --theme dark
```

---

## Director API Cheat Sheet

| Category | Methods / Context Managers |
| :--- | :--- |
| **Mounting & Lookup** | `ctx.mount(win)`, `ctx.find("object_name")`, `ctx.wait(ms)`, `ctx.wait_until(pred, record=True, fast_forward=True)` |
| **Zero-Mutation Privacy** | `ctx.redact(target, placeholder, progressive=False)`, `ctx.unredact(target)`, `ctx.redact_pattern(regex, repl)`, `ctx.forbid_text([...])` |
| **Smart Interactions** | `ctx.move_to(target)`, `ctx.click(target)`, `ctx.type_text(target, text)`, `ctx.press_key(target, key, label=..., show_hud=True)` |
| **Focus & Visual FX** | `with ctx.focus(target, zoom=1.7, dim=0.45, caption=..., caption_position="auto")`, `with ctx.highlight(target)`, `with ctx.blur(target, radius=12)`, `with ctx.caption(text, position="auto")` |
| **Camera & Slates** | `ctx.zoom_to(target, scale=1.8)`, `ctx.zoom_reset()`, `ctx.title_card(...)`, `ctx.outro_card(...)`, `ctx.hold(ms)`, `ctx.record_for(ms)` |
| **Time Compression** | `with ctx.fast_forward(target_duration_ms=2000, skip_idle=True, badge="Running")` |
| **Style & Rhythm** | `register_preset(VisualPreset(...))`, `register_pacing(PacingProfile(...))`, `ctx.set_pacing("snappy")`, `ctx.type_text(..., max_duration_ms=6000)` |
| **Post-Process & QC** | `qt-docvid polish clip.mp4 --max-typing-s 6 --trim-dead-air --qc-sheet`, `qt-docvid record --polish --audit --qc-sheet`, `audit_recording()`, `polish_video()`, `generate_qc_sheet()` |

See the full **[User & Director Guide](docs/GUIDE.md)** for recipes, custom presets, CI workflows, and external compositor interop.

---

## Examples

- [`examples/demo_showcase.py`](examples/demo_showcase.py) — End-to-end showcase featuring live backend token validation underneath progressive placeholder redaction, selective sidebar blur, protagonist spotlight focus, `QTableWidget` delegate masking, smart fast-forward distillation, and multi-scene `@storyboard` stitching.
- [`examples/custom_style_and_pacing.py`](examples/custom_style_and_pacing.py) — Custom brand `VisualPreset`, custom `PacingProfile`, and mid-scene pacing changes.

Try the bundled demo:

```bash
pip install -e ".[pyside6,dev]"
qt-docvid --scenes examples/demo_showcase.py record --offscreen --theme dark --format mp4,gif --export-track --gallery --output-dir .demo_out
```

---

## Repository Structure

```text
qt-docvid/
├── pyproject.toml                     # Package metadata, CLI entrypoint, Ruff & Pytest config
├── LICENSE                            # MIT License
├── README.md
├── docs/
│   └── GUIDE.md                       # Styling, pacing, privacy, fast-forward & CI guide
├── examples/
│   ├── demo_showcase.py               # Full multi-scene showcase + storyboard demo
│   └── custom_style_and_pacing.py     # Custom VisualPreset + PacingProfile demo
├── src/qt_docvid/
│   ├── __init__.py                    # Public API exports
│   ├── qt_compat.py                   # Lazy PySide6 / PyQt6 auto-detection & helpers
│   ├── config.py                      # [tool.qt_docvid] loader from pyproject.toml
│   ├── registry.py                    # @scene, @storyboard, @theme_applier registry
│   ├── easing.py                      # Bezier cursor, spring curves, speed ramps, typing cadence
│   ├── pacing.py                      # PacingProfile presets (snappy, balanced, cinematic)
│   ├── distill.py                     # Deduplicating FrameBuffer & smart fast-forward distiller
│   ├── timeline.py                    # FrameState & timeline.json export schema
│   ├── redaction.py                   # Zero-mutation paint-time masking & leak guardrail
│   ├── compositor.py                  # Pure-Qt 60fps QPainter + QTextDocument compositor
│   ├── encoder.py                     # Direct FFmpeg stdin pipe encoder, GIF & xfade stitcher
│   ├── postprocess.py                 # Quality audit, timing polish, dead-air trim & QC sheets
│   ├── context.py                     # VideoContext director API
│   ├── runner.py                      # VideoRunner, manifest & GALLERY.md writer
│   └── cli.py                         # `qt-docvid` CLI (list, record, check, polish)
└── tests/
    ├── test_easing_distill.py
    ├── test_postprocess.py
    ├── test_redaction.py
    ├── test_compositor.py
    └── test_runner_cli.py
```

---

## License

Released under the [MIT License](LICENSE).
