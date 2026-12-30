"""Command-line interface for `qt-docvid`."""
from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from qt_docvid.config import load_config, parse_formats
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
    p_rec.add_argument("--gallery", action="store_true", help="Also generate GALLERY.md.")

    # check
    p_chk = sub.add_parser(
        "check",
        help="Dry-run scenes to verify widgets, redaction, and forbid_text guardrails without video encoding.",
    )
    _add_common_flags(p_chk)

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

    for err in summary.errors:
        print(
            f"[ERROR   ] {err['theme']}/{err['item_id']}: {err['error']}",
            file=sys.stderr,
        )

    return 0 if summary.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
