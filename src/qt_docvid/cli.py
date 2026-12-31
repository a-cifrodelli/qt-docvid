"""Command-line interface for `qt-docvid`."""
from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from qt_docvid.config import load_config, parse_formats
from qt_docvid.postprocess import (
    PolishOptions,
    audit_recording,
    generate_qc_sheet,
    polish_video,
)
from qt_docvid.registry import DEFAULT_REGISTRY, load_scene_sources
from qt_docvid.runner import VideoRunner


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="qt-docvid",
        description="Deterministic, programmatic showcase video generator for Qt (PySide6/PyQt6).",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path.cwd(),
        help="Project root containing pyproject.toml (default: current directory).",
    )
    parser.add_argument(
        "--scenes",
        action="append",
        default=None,
        help="Scene module or .py file to load (overrides pyproject.toml; repeatable).",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    # list
    p_list = sub.add_parser("list", help="List registered scenes and storyboards without rendering.")
    p_list.add_argument("--include-live", action="store_true", help="Include live=True scenes.")

    # record
    p_rec = sub.add_parser("record", help="Record showcase videos and storyboards.")
    _add_common_flags(p_rec)
    p_rec.add_argument(
        "--storyboard",
        action="append",
        dest="storyboard_filter",
        help="Record specific storyboard(s).",
    )
    p_rec.add_argument("--format", dest="formats", default=None, help="Comma-separated formats: mp4,webm,gif.")
    p_rec.add_argument("--fps", type=int, default=None, help="Override output frames per second (e.g. 60).")
    p_rec.add_argument(
        "--preset",
        default=None,
        help="Visual preset: showcase_dark, showcase_light, minimal_docs (or custom registered name).",
    )
    p_rec.add_argument(
        "--pacing",
        default=None,
        help="Pacing profile: snappy, balanced, cinematic (or custom registered name).",
    )
    p_rec.add_argument(
        "--export-track",
        action="store_true",
        default=None,
        help="Also export timeline.json and raw sanitized window clip for external compositors.",
    )
    p_rec.add_argument(
        "--polish",
        action="store_true",
        default=None,
        help="Run automatic post-processing polish pass (compress slow typing, trim dead-air if configured).",
    )
    p_rec.add_argument(
        "--audit",
        action="store_true",
        help="Run post-record visual & timing quality audit and print warnings.",
    )
    p_rec.add_argument(
        "--qc-sheet",
        action="store_true",
        default=None,
        help="Automatically generate a labeled beat keyframe contact sheet (*_qc_sheet.png).",
    )
    p_rec.add_argument("--gallery", action="store_true", help="Also generate GALLERY.md.")

    # check
    p_chk = sub.add_parser(
        "check",
        help="Dry-run scenes to verify widgets, redaction, and forbid_text guardrails without video encoding.",
    )
    _add_common_flags(p_chk)

    # polish
    p_pol = sub.add_parser(
        "polish",
        help="Audit, post-process, and generate QC sheets for an existing showcase MP4 without re-recording.",
    )
    p_pol.add_argument("video", type=Path, help="Path to an existing rendered MP4 clip.")
    p_pol.add_argument("--timeline", type=Path, default=None, help="Optional companion *_timeline.json path.")
    p_pol.add_argument("-o", "--output", type=Path, default=None, help="Output MP4 path (defaults to in-place).")
    p_pol.add_argument(
        "--max-typing-s",
        type=float,
        default=7.0,
        help="Compress any type_text segment longer than N seconds (0 to disable; default: 7.0).",
    )
    p_pol.add_argument(
        "--trim-dead-air",
        action="store_true",
        help="Trim accidental multi-second static freezes detected outside intro/outro slates.",
    )
    p_pol.add_argument(
        "--max-freeze-s",
        type=float,
        default=3.5,
        help="Minimum static freeze duration (s) flagged or trimmed as dead air (default: 3.5).",
    )
    p_pol.add_argument("--fade-in-ms", type=int, default=0, help="Optional fade-in duration in ms.")
    p_pol.add_argument("--fade-out-ms", type=int, default=0, help="Optional fade-out duration in ms.")
    p_pol.add_argument("--format", dest="formats", default="mp4", help="Comma-separated formats: mp4,webm,gif.")
    p_pol.add_argument("--qc-sheet", action="store_true", help="Generate labeled keyframe QC contact sheet PNG.")
    p_pol.add_argument("--audit-only", action="store_true", help="Only run quality audit (and optional QC sheet).")
    p_pol.add_argument("--audit-json", type=Path, default=None, help="Write structured audit report JSON here.")

    return parser


def _add_common_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--scene", action="append", dest="scene_filter", help="Run only specific scene id(s).")
    parser.add_argument("--theme", action="append", dest="theme_filter", help="Run only specific theme(s).")
    parser.add_argument("--output-dir", type=Path, default=None, help="Override output directory.")
    mode_grp = parser.add_mutually_exclusive_group()
    mode_grp.add_argument("--offscreen", action="store_true", help="Use QT_QPA_PLATFORM=offscreen.")
    mode_grp.add_argument("--native", action="store_true", help="Use native OS Qt rendering.")
    parser.add_argument("--include-live", action="store_true", help="Include scenes marked live=True.")
    parser.add_argument("--only-live", action="store_true", help="Run ONLY scenes marked live=True.")


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    root = args.root.resolve()
    cfg = load_config(root)

    if args.command == "polish":
        vpath = args.video.resolve()
        tpath = args.timeline.resolve() if args.timeline else None
        max_typing = float(args.max_typing_s) if args.max_typing_s and args.max_typing_s > 0 else None

        if args.audit_only:
            rep = audit_recording(
                vpath,
                timeline_path=tpath,
                max_typing_s=max_typing or 9.0,
                max_freeze_s=float(args.max_freeze_s),
                ffmpeg_path=cfg.ffmpeg_path,
            )
            print(rep.format_summary())
            if args.audit_json is not None:
                rep.write_json(args.audit_json.resolve())
            if args.qc_sheet:
                qc_path = generate_qc_sheet(
                    vpath,
                    timeline_path=tpath,
                    ffmpeg_path=cfg.ffmpeg_path,
                )
                print(f"[QC SHEET] {qc_path}")
            return 0

        opts = PolishOptions(
            max_typing_s=max_typing,
            trim_dead_air=bool(args.trim_dead_air),
            max_freeze_s=float(args.max_freeze_s),
            fade_in_ms=int(args.fade_in_ms),
            fade_out_ms=int(args.fade_out_ms),
            qc_sheet=bool(args.qc_sheet),
            formats=parse_formats(args.formats, ["mp4"]),
            ffmpeg_path=cfg.ffmpeg_path,
        )
        res = polish_video(
            vpath,
            output_path=args.output.resolve() if args.output else None,
            timeline_path=tpath,
            options=opts,
        )
        print(res.audit_report.format_summary())
        if args.audit_json is not None:
            res.audit_report.write_json(args.audit_json.resolve())
        outputs = ", ".join(res.output_paths.values())
        print(
            f"[POLISHED] {res.original_duration_s:.2f}s -> {res.polished_duration_s:.2f}s "
            f"({len(res.applied_transforms)} transform(s)) -> {outputs}"
        )
        if res.qc_sheet_path:
            print(f"[QC SHEET] {res.qc_sheet_path}")
        return 0

    if args.scenes:
        cfg.scenes = list(args.scenes)

    if not cfg.scenes:
        print(
            "qt-docvid: no scene sources configured. Set `scenes` in [tool.qt_docvid] "
            "or pass `--scenes path/to/scenes.py`.",
            file=sys.stderr,
        )
        return 2

    DEFAULT_REGISTRY.clear()
    load_scene_sources(cfg.scenes, project_root=root)

    if args.command == "list":
        specs = DEFAULT_REGISTRY.list_scenes(include_live=bool(args.include_live))
        boards = DEFAULT_REGISTRY.list_storyboards()
        if not specs and not boards:
            print("No scenes or storyboards registered.")
            return 0
        if specs:
            print("Scenes:")
            for sp in specs:
                themes = ", ".join(sp.themes or cfg.default_themes)
                size = sp.size or cfg.default_size
                live_tag = " [live]" if sp.live else ""
                print(f"  - {sp.scene_id}{live_tag} ({size[0]}x{size[1]} | themes: {themes})")
        if boards:
            print("Storyboards:")
            for sb in boards:
                themes = ", ".join(sb.themes or cfg.default_themes)
                seq = " -> ".join(sb.scenes)
                print(f"  - {sb.storyboard_id} [{seq}] (transition={sb.transition}, themes: {themes})")
        return 0

    if getattr(args, "output_dir", None) is not None:
        cfg.output_dir = args.output_dir

    mode_override: str | None = None
    if getattr(args, "offscreen", False):
        mode_override = "offscreen"
    elif getattr(args, "native", False):
        mode_override = "native"

    formats_override = parse_formats(args.formats, cfg.formats) if getattr(args, "formats", None) else None
    runner = VideoRunner(cfg, registry=DEFAULT_REGISTRY)
    is_check = args.command == "check"

    summary = runner.run(
        scene_filter=args.scene_filter,
        storyboard_filter=getattr(args, "storyboard_filter", None),
        theme_filter=args.theme_filter,
        mode_override=mode_override,
        fps_override=getattr(args, "fps", None),
        preset_override=getattr(args, "preset", None),
        pacing_override=getattr(args, "pacing", None),
        formats_override=formats_override,
        export_track_override=getattr(args, "export_track", None),
        postprocess_override=getattr(args, "polish", None),
        qc_sheet_override=getattr(args, "qc_sheet", None),
        audit_override=bool(getattr(args, "audit", False)),
        include_live=bool(args.include_live),
        only_live=bool(args.only_live),
        check_only=is_check,
        generate_gallery=bool(getattr(args, "gallery", False)),
    )

    for rec in summary.records:
        outputs = ", ".join(rec.output_paths.values()) if rec.output_paths else "(dry-run)"
        print(
            f"[{rec.status.upper():8s}] {rec.kind:10s} {rec.theme}/{rec.item_id} "
            f"({rec.width}x{rec.height}@{rec.fps}fps, {rec.duration_s:.2f}s, "
            f"{rec.render_time_ms:.0f}ms) -> {outputs}"
        )
        if rec.qc_sheet_path:
            print(f"           QC sheet -> {rec.qc_sheet_path}")
        for warn in rec.audit_warnings:
            print(f"           AUDIT    -> {warn}")

    for err in summary.errors:
        print(
            f"[ERROR   ] {err['theme']}/{err['item_id']}: {err['error']}",
            file=sys.stderr,
        )

    return 0 if summary.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
