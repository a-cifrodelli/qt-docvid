"""qt-docvid: Deterministic, programmatic showcase video generator for PySide6 and PyQt6 applications."""
from __future__ import annotations

from qt_docvid import qt_compat
from qt_docvid.compositor import PRESETS, QtCompositor, VisualPreset, register_preset
from qt_docvid.config import DocvidConfig, load_config
from qt_docvid.context import VideoContext
from qt_docvid.distill import DistillResult, FrameBuffer, distill_samples
from qt_docvid.encoder import EncoderError
from qt_docvid.pacing import PACING_PROFILES, PacingProfile, register_pacing
from qt_docvid.redaction import RedactionError, VisualRedactionEngine
from qt_docvid.registry import (
    DEFAULT_REGISTRY,
    SceneRegistry,
    SceneSpec,
    StoryboardSpec,
    scene,
    storyboard,
    theme_applier,
)
from qt_docvid.runner import RunSummary, VideoRecord, VideoRunner

__all__ = [
    "DEFAULT_REGISTRY",
    "DistillResult",
    "DocvidConfig",
    "EncoderError",
    "FrameBuffer",
    "PACING_PROFILES",
    "PRESETS",
    "PacingProfile",
    "QtCompositor",
    "RedactionError",
    "RunSummary",
    "SceneRegistry",
    "SceneSpec",
    "StoryboardSpec",
    "VideoContext",
    "VideoRecord",
    "VideoRunner",
    "VisualPreset",
    "VisualRedactionEngine",
    "distill_samples",
    "load_config",
    "qt_compat",
    "register_pacing",
    "register_preset",
    "scene",
    "storyboard",
    "theme_applier",
]

__version__ = "0.2.0"
