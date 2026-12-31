"""Unit and integration tests for smart polish, post-processing, quality audit, and QC sheets."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from qt_docvid import qt_compat
from qt_docvid.cli import main as cli_main
from qt_docvid.compositor import QtCompositor
from qt_docvid.context import VideoContext
from qt_docvid.postprocess import (
    PolishOptions,
    audit_recording,
    build_time_segments,
    polish_video,
    remap_timeline_dict,
)


@pytest.fixture(scope="module")
def qapp():
    QtWidgets = qt_compat.QtWidgets
    app = QtWidgets.QApplication.instance()
    if app is None:
        app = QtWidgets.QApplication(["pytest-qt-docvid-postprocess"])
    return app


def _make_ctx(qapp, tmp_path: Path, *, size=(640, 480), raw_sink=None, check_only=True) -> VideoContext:
    comp = QtCompositor(canvas_size=(960, 540), window_size=size, preset="showcase_dark")
    return VideoContext(
        app=qapp,
        scene_id="pp_test",
        theme="dark",
        size=size,
        canvas_size=(960, 540),
        fps=30,
        preset="showcase_dark",
        pacing="balanced",
        capture_scale=1.0,
        seed=7,
        tmp_dir=tmp_path,
        compositor=comp,
        frame_sink=lambda _b: None,
        raw_frame_sink=raw_sink,
        check_only=check_only,
    )


def test_auto_caption_avoids_bottom_widget(qapp, tmp_path: Path) -> None:
    QtWidgets = qt_compat.QtWidgets
    win = QtWidgets.QWidget()
    layout = QtWidgets.QVBoxLayout(win)
    top_btn = QtWidgets.QPushButton("Top")
    bot_btn = QtWidgets.QPushButton("Bottom")
    layout.addWidget(top_btn)
    layout.addStretch(1)
    layout.addWidget(bot_btn)

    ctx = _make_ctx(qapp, tmp_path, size=(640, 480), check_only=True)
    ctx.mount(win)
    with ctx.focus(top_btn, caption="Top widget caption"):
        assert ctx._caption.position == "bottom"
    with ctx.focus(bot_btn, caption="Bottom widget caption"):
        assert ctx._caption.position == "top"
    ctx.cleanup()

    focus_events = [e for e in ctx.track.events if e.kind == "focus"]
    assert len(focus_events) == 2
    assert focus_events[0].data["caption_position"] == "bottom"
    assert focus_events[1].data["caption_position"] == "top"


def test_mid_scene_remount_preserves_locked_raw_frame_size(qapp, tmp_path: Path) -> None:
    QtWidgets = qt_compat.QtWidgets
    raw_sizes: list[int] = []
    ctx = _make_ctx(
        qapp,
        tmp_path,
        size=(640, 480),
        raw_sink=lambda data: raw_sizes.append(len(data)),
        check_only=False,
    )
    w1 = QtWidgets.QLabel("Main window")
    w2 = QtWidgets.QLabel("Smaller dialog")
    ctx.mount(w1)
    ctx.hold(70)
    # Remount a differently sized dialog mid-recording
    ctx.mount(w2, size=(420, 300))
    ctx.hold(70)
    ctx.cleanup()

    expected_bytes = 640 * 480 * 4
    assert raw_sizes, "Expected raw frames to be emitted"
    assert all(n == expected_bytes for n in raw_sizes)


def test_type_text_subframe_caps_long_typing_duration(qapp, tmp_path: Path) -> None:
    QtWidgets = qt_compat.QtWidgets
    edit = QtWidgets.QLineEdit()
    ctx = _make_ctx(qapp, tmp_path, size=(640, 200), check_only=False)
    ctx.mount(edit)

    long_prompt = "A" * 300
    t0 = ctx._time_ms
    ctx.type_text(edit, long_prompt, move=False, max_duration_ms=2000.0, hold_after_ms=0)
    elapsed_ms = ctx._time_ms - t0
    ctx.cleanup()

    assert edit.text() == long_prompt
    # Previously at 30fps, 300 chars took >= 10,000ms (1 frame/char). Now <= ~2.6s!
    assert elapsed_ms < 3200.0


def test_audit_and_segment_planner_compress_slow_typing_and_trim_freezes(tmp_path: Path) -> None:
    timeline = {
        "schema_version": "1.0",
        "scene_id": "demo",
        "theme": "dark",
        "window_size": [1500, 920],
        "canvas_size": [1920, 1080],
        "fps": 30,
        "preset": "showcase_dark",
        "total_frames": 1800,
        "duration_ms": 60000.0,
        "events": [
            {"kind": "title_card", "start_ms": 0.0, "end_ms": 2000.0, "target": "", "rect": None, "data": {}},
            {
                "kind": "type_text",
                "start_ms": 5000.0,
                "end_ms": 25000.0,
                "target": "promptInput",
                "rect": {"x": 20, "y": 780, "w": 700, "h": 60},
                "data": {"char_count": 580},
            },
            {
                "kind": "focus",
                "start_ms": 30000.0,
                "end_ms": 35000.0,
                "target": "TestRunnerDock",
                "rect": {"x": 820, "y": 700, "w": 660, "h": 200},
                "data": {"caption": "Bottom dock caption", "caption_position": "bottom"},
            },
            {
                "kind": "fast_forward",
                "start_ms": 36000.0,
                "end_ms": 38000.0,
                "target": "",
                "rect": None,
                "data": {"badge": "Wait", "unique_images": 1},
            },
            {"kind": "outro_card", "start_ms": 58000.0, "end_ms": 60000.0, "target": "", "rect": None, "data": {}},
        ],
    }
    fake_video = tmp_path / "demo.mp4"
    fake_video.write_bytes(b"")
    tl_path = tmp_path / "demo_timeline.json"
    tl_path.write_text(json.dumps(timeline), encoding="utf-8")

    rep = audit_recording(
        fake_video,
        timeline_path=tl_path,
        max_typing_s=8.0,
        detect_video_freezes=False,
    )
    codes = {iss.code for iss in rep.issues}
    assert "slow_typing" in codes
    assert "caption_overlap" in codes
    assert "fast_forward_noop" in codes

    opts = PolishOptions(max_typing_s=5.0, trim_dead_air=True, max_freeze_s=3.5, keep_freeze_s=1.2)
    # Include a slate freeze (must be protected) and a mid-scene freeze (must be trimmed)
    freezes = [(0.1, 1.9), (42.0, 48.0)]
    segs = build_time_segments(60.0, timeline_data=timeline, freezes=freezes, options=opts)
    remapped = remap_timeline_dict(timeline, segs)

    # 20s typing -> 5s (-15s) and 6s freeze -> 1.2s (-4.8s) => ~40.2s total
    assert 39.5 <= remapped["duration_ms"] / 1000.0 <= 41.0
    outro_ev = [e for e in remapped["events"] if e["kind"] == "outro_card"][0]
    assert outro_ev["end_ms"] == pytest.approx(remapped["duration_ms"], abs=50.0)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not available on PATH")
def test_end_to_end_polish_cli_and_qc_sheet(qapp, tmp_path: Path) -> None:
    scene_file = tmp_path / "mini_scene.py"
    scene_file.write_text(
        """
from qt_docvid import qt_compat, scene

@scene("mini_pp", size=(480, 320), canvas_size=(640, 360), fps=20, pacing="snappy", themes=["dark"])
def scene_mini(ctx):
    QtWidgets = qt_compat.QtWidgets
    box = QtWidgets.QWidget()
    lay = QtWidgets.QVBoxLayout(box)
    inp = QtWidgets.QLineEdit()
    lay.addWidget(inp)
    ctx.mount(box)
    ctx.title_card("Demo", subtitle="Postprocess Test", duration_ms=500)
    with ctx.focus(inp, zoom=1.2, caption="Typing sample"):
        ctx.type_text(inp, "Hello world from qt-docvid postprocess!", move=False, cps=12.0, hold_after_ms=100)
    ctx.outro_card("Done", duration_ms=400)
    yield box
""".lstrip(),
        encoding="utf-8",
    )

    out_dir = tmp_path / "out"
    rc = cli_main(
        [
            "--scenes",
            str(scene_file),
            "record",
            "--scene",
            "mini_pp",
            "--output-dir",
            str(out_dir),
            "--export-track",
            "--audit",
            "--qc-sheet",
        ]
    )
    assert rc == 0

    mp4 = out_dir / "dark" / "mini_pp.mp4"
    tl = out_dir / "dark" / "mini_pp_timeline.json"
    qc = out_dir / "dark" / "mini_pp_qc_sheet.png"
    assert mp4.is_file() and mp4.stat().st_size > 1000
    assert tl.is_file()
    assert qc.is_file() and qc.stat().st_size > 1000

    # Now polish in-place with an aggressive typing cap and verify duration shrinks cleanly
    polished_mp4 = out_dir / "dark" / "mini_pp_polished.mp4"
    res = polish_video(
        mp4,
        polished_mp4,
        timeline_path=tl,
        options=PolishOptions(max_typing_s=1.0, fade_in_ms=150, fade_out_ms=150, qc_sheet=True),
    )
    assert polished_mp4.is_file()
    assert res.polished_duration_s < res.original_duration_s
    assert res.qc_sheet_path and Path(res.qc_sheet_path).is_file()
