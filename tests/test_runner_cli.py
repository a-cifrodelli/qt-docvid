"""End-to-end CLI and VideoRunner tests (list, check, record MP4+GIF, storyboard xfade, export-track)."""
from __future__ import annotations

import json
from pathlib import Path

from qt_docvid.cli import main
from qt_docvid.encoder import probe_video_info

REPO_ROOT = Path(__file__).resolve().parents[1]
DEMO_SCENES = REPO_ROOT / "examples" / "demo_showcase.py"


def test_cli_list_and_check_offscreen(capsys):
    rc_list = main(["--root", str(REPO_ROOT), "--scenes", str(DEMO_SCENES), "list"])
    assert rc_list == 0
    out = capsys.readouterr().out
    assert "deploy_flow" in out
    assert "audit_table" in out
    assert "full_showcase" in out

    rc_chk = main(
        [
            "--root",
            str(REPO_ROOT),
            "--scenes",
            str(DEMO_SCENES),
            "check",
            "--offscreen",
            "--theme",
            "dark",
        ]
    )
    assert rc_chk == 0


def test_cli_record_full_showcase_mp4_gif_track_and_storyboard(tmp_path):
    out_dir = tmp_path / "videos"
    rc = main(
        [
            "--root",
            str(REPO_ROOT),
            "--scenes",
            str(DEMO_SCENES),
            "record",
            "--offscreen",
            "--theme",
            "dark",
            "--format",
            "mp4,gif",
            "--fps",
            "20",
            "--export-track",
            "--gallery",
            "--output-dir",
            str(out_dir),
        ]
    )
    assert rc == 0

    deploy_mp4 = out_dir / "dark" / "deploy_flow.mp4"
    deploy_gif = out_dir / "dark" / "deploy_flow.gif"
    deploy_raw = out_dir / "dark" / "deploy_flow_raw.mp4"
    deploy_track = out_dir / "dark" / "deploy_flow_timeline.json"
    audit_mp4 = out_dir / "dark" / "audit_table.mp4"
    full_mp4 = out_dir / "dark" / "full_showcase.mp4"
    full_gif = out_dir / "dark" / "full_showcase.gif"

    for p in (deploy_mp4, deploy_gif, deploy_raw, deploy_track, audit_mp4, full_mp4, full_gif):
        assert p.is_file(), f"Missing expected artifact: {p}"
        assert p.stat().st_size > 1000

    # Verify GIF magic header
    assert deploy_gif.read_bytes()[:6] in (b"GIF89a", b"GIF87a")

    # Verify MP4 metadata via ffprobe
    info = probe_video_info(full_mp4)
    assert info["codec"] == "h264"
    assert info["pix_fmt"] == "yuv420p"
    assert info["width"] == 1280
    assert info["height"] == 720
    assert info["duration_s"] > 4.0

    # Verify timeline.json contains fast_forward compression telemetry & redact event
    track_data = json.loads(deploy_track.read_text(encoding="utf-8"))
    kinds = [ev["kind"] for ev in track_data["events"]]
    assert "redact" in kinds
    assert "fast_forward" in kinds
    assert "focus" in kinds
    assert "blur" in kinds
    ff_ev = next(ev for ev in track_data["events"] if ev["kind"] == "fast_forward")
    assert ff_ev["data"]["idle_removed_ms"] > 0.0

    # Verify manifest.json and GALLERY.md
    manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["errors"] == []
    assert manifest["total_videos"] == 3  # deploy_flow, audit_table, full_showcase
    gallery = (out_dir / "GALLERY.md").read_text(encoding="utf-8")
    assert "full_showcase.mp4" in gallery
    assert "deploy_flow.gif" in gallery
