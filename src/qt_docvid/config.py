"""Configuration loader for `[tool.qt_docvid]` in `pyproject.toml`."""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib  # type: ignore[import-not-found]


VALID_FORMATS = ("mp4", "webm", "gif")


@dataclass
class DocvidConfig:
    """Declarative configuration for a `qt-docvid` showcase recording run."""

    project_root: Path = field(default_factory=Path.cwd)
    scenes: list[str] = field(default_factory=list)
    output_dir: Path = field(default_factory=lambda: Path("docs/assets/videos"))
    default_size: tuple[int, int] = (1280, 760)
    canvas_size: tuple[int, int] = (1920, 1080)
    fps: int = 60
    formats: list[str] = field(default_factory=lambda: ["mp4"])
    default_themes: list[str] = field(default_factory=lambda: ["dark"])
    preset: str = "showcase_dark"
    pacing: str = "balanced"
    filename_template: str = "{theme}/{id}.{ext}"
    mode: str = "native"  # "native" | "offscreen"
    capture_scale: float = 2.0
    ffmpeg_path: str = "ffmpeg"
    export_track: bool = False
    postprocess: bool = False
    qc_sheet: bool = False
    max_typing_s: float | None = 7.0
    trim_dead_air: bool = False
    max_freeze_s: float = 3.5
    seed: int = 42
    manifest_name: str = "manifest.json"

    def resolved_output_dir(self) -> Path:
        if self.output_dir.is_absolute():
            return self.output_dir
        return (self.project_root / self.output_dir).resolve()


def _parse_size(raw: Any, fallback: tuple[int, int]) -> tuple[int, int]:
    if isinstance(raw, (list, tuple)) and len(raw) == 2:
        try:
            w = max(64, int(raw[0]))
            h = max(64, int(raw[1]))
            # Ensure even dimensions for H.264 yuv420p compatibility
            return (w + (w % 2), h + (h % 2))
        except (TypeError, ValueError):
            return fallback
    return fallback


def parse_formats(raw: Any, fallback: list[str] | None = None) -> list[str]:
    """Normalizes a comma-separated string or list of output formats."""
    default = list(fallback or ["mp4"])
    if raw is None:
        return default
    if isinstance(raw, str):
        items = [part.strip().lower() for part in raw.split(",") if part.strip()]
    elif isinstance(raw, (list, tuple)):
        items = [str(part).strip().lower() for part in raw if str(part).strip()]
    else:
        return default

    out: list[str] = []
    for item in items:
        if item not in VALID_FORMATS:
            raise ValueError(f"Unsupported output format '{item}'. Valid formats: {', '.join(VALID_FORMATS)}.")
        if item not in out:
            out.append(item)
    return out or default


def load_config(project_root: Path | None = None) -> DocvidConfig:
    """Loads `[tool.qt_docvid]` from `<project_root>/pyproject.toml` if present."""
    root = (project_root or Path.cwd()).resolve()
    cfg = DocvidConfig(project_root=root)
    pyproject = root / "pyproject.toml"
    if not pyproject.is_file():
        return cfg

    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    section = data.get("tool", {}).get("qt_docvid", {})
    if not isinstance(section, dict):
        return cfg

    raw_scenes = section.get("scenes")
    if isinstance(raw_scenes, str):
        cfg.scenes = [raw_scenes]
    elif isinstance(raw_scenes, list):
        cfg.scenes = [str(s) for s in raw_scenes if str(s).strip()]

    if section.get("output_dir"):
        cfg.output_dir = Path(str(section["output_dir"]))

    cfg.default_size = _parse_size(section.get("default_size"), cfg.default_size)
    cfg.canvas_size = _parse_size(section.get("canvas_size"), cfg.canvas_size)

    if section.get("fps") is not None:
        cfg.fps = max(10, min(120, int(section["fps"])))

    if section.get("formats") is not None:
        cfg.formats = parse_formats(section.get("formats"), cfg.formats)

    raw_themes = section.get("default_themes") or section.get("themes")
    if isinstance(raw_themes, str):
        cfg.default_themes = [raw_themes]
    elif isinstance(raw_themes, list) and raw_themes:
        cfg.default_themes = [str(t) for t in raw_themes if str(t).strip()]

    if section.get("preset"):
        cfg.preset = str(section["preset"]).strip()

    if section.get("pacing"):
        cfg.pacing = str(section["pacing"]).strip()

    if section.get("filename_template"):
        cfg.filename_template = str(section["filename_template"])

    raw_mode = str(section.get("mode", cfg.mode)).strip().lower()
    if raw_mode in ("native", "offscreen"):
        cfg.mode = raw_mode

    if section.get("capture_scale") is not None:
        cfg.capture_scale = max(1.0, min(3.0, float(section["capture_scale"])))

    if section.get("ffmpeg_path"):
        cfg.ffmpeg_path = str(section["ffmpeg_path"])

    if section.get("export_track") is not None:
        cfg.export_track = bool(section["export_track"])

    if section.get("postprocess") is not None:
        cfg.postprocess = bool(section["postprocess"])

    if section.get("qc_sheet") is not None:
        cfg.qc_sheet = bool(section["qc_sheet"])

    if section.get("max_typing_s") is not None:
        val = float(section["max_typing_s"])
        cfg.max_typing_s = val if val > 0 else None

    if section.get("trim_dead_air") is not None:
        cfg.trim_dead_air = bool(section["trim_dead_air"])

    if section.get("max_freeze_s") is not None:
        cfg.max_freeze_s = max(0.5, float(section["max_freeze_s"]))

    if section.get("seed") is not None:
        cfg.seed = int(section["seed"])

    if section.get("manifest_name"):
        cfg.manifest_name = str(section["manifest_name"])

    return cfg
