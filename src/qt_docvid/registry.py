"""Declarative scene, storyboard, and theme-applier registry."""
from __future__ import annotations

import importlib
import importlib.util
import sys
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class SceneSpec:
    """Metadata and callable for a registered showcase video scene."""

    scene_id: str
    fn: Callable[..., Any]
    size: tuple[int, int] | None = None
    canvas_size: tuple[int, int] | None = None
    fps: int | None = None
    themes: list[str] | None = None
    preset: str | None = None
    pacing: str | None = None
    live: bool = False
    caption: str = ""
    tags: list[str] = field(default_factory=list)


@dataclass
class StoryboardSpec:
    """Metadata for a multi-scene stitched showcase storyboard."""

    storyboard_id: str
    scenes: list[str]
    transition: str = "crossfade"
    transition_ms: int = 450
    themes: list[str] | None = None
    caption: str = ""
    tags: list[str] = field(default_factory=list)


class SceneRegistry:
    """Holds registered video scenes, storyboards, and optional theme-applier callback."""

    def __init__(self) -> None:
        self._scenes: dict[str, SceneSpec] = {}
        self._storyboards: dict[str, StoryboardSpec] = {}
        self._theme_applier: Callable[[Any, str], None] | None = None

    def register_scene(self, spec: SceneSpec) -> SceneSpec:
        self._scenes[spec.scene_id] = spec
        return spec

    def register_storyboard(self, spec: StoryboardSpec) -> StoryboardSpec:
        self._storyboards[spec.storyboard_id] = spec
        return spec

    def set_theme_applier(self, fn: Callable[[Any, str], None]) -> Callable[[Any, str], None]:
        self._theme_applier = fn
        return fn

    @property
    def theme_applier(self) -> Callable[[Any, str], None] | None:
        return self._theme_applier

    def get_scene(self, scene_id: str) -> SceneSpec | None:
        return self._scenes.get(scene_id)

    def list_scenes(
        self,
        *,
        scene_filter: Sequence[str] | None = None,
        include_live: bool = False,
        only_live: bool = False,
    ) -> list[SceneSpec]:
        wanted = set(scene_filter) if scene_filter else None
        out: list[SceneSpec] = []
        for spec in self._scenes.values():
            if wanted is not None and spec.scene_id not in wanted:
                continue
            if only_live and not spec.live:
                continue
            if not include_live and not only_live and spec.live:
                continue
            out.append(spec)
        return out

    def list_storyboards(
        self,
        *,
        storyboard_filter: Sequence[str] | None = None,
    ) -> list[StoryboardSpec]:
        wanted = set(storyboard_filter) if storyboard_filter else None
        out: list[StoryboardSpec] = []
        for spec in self._storyboards.values():
            if wanted is not None and spec.storyboard_id not in wanted:
                continue
            out.append(spec)
        return out

    def clear(self) -> None:
        self._scenes.clear()
        self._storyboards.clear()
        self._theme_applier = None


DEFAULT_REGISTRY = SceneRegistry()


def scene(
    scene_id: str,
    *,
    size: tuple[int, int] | None = None,
    canvas_size: tuple[int, int] | None = None,
    fps: int | None = None,
    themes: Iterable[str] | None = None,
    preset: str | None = None,
    pacing: str | None = None,
    live: bool = False,
    caption: str = "",
    tags: Iterable[str] | None = None,
    registry: SceneRegistry | None = None,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Decorator registering an external scene function for showcase video recording."""

    def _decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        target_reg = registry or DEFAULT_REGISTRY
        spec = SceneSpec(
            scene_id=scene_id,
            fn=fn,
            size=size,
            canvas_size=canvas_size,
            fps=fps,
            themes=list(themes) if themes is not None else None,
            preset=preset,
            pacing=pacing,
            live=bool(live),
            caption=caption,
            tags=list(tags) if tags is not None else [],
        )
        target_reg.register_scene(spec)
        return fn

    return _decorator


def storyboard(
    storyboard_id: str,
    *,
    scenes: Sequence[str],
    transition: str = "crossfade",
    transition_ms: int = 450,
    themes: Iterable[str] | None = None,
    caption: str = "",
    tags: Iterable[str] | None = None,
    registry: SceneRegistry | None = None,
) -> StoryboardSpec:
    """Declares a multi-scene stitched showcase storyboard."""
    target_reg = registry or DEFAULT_REGISTRY
    spec = StoryboardSpec(
        storyboard_id=storyboard_id,
        scenes=[str(s) for s in scenes],
        transition=transition,
        transition_ms=max(0, int(transition_ms)),
        themes=list(themes) if themes is not None else None,
        caption=caption,
        tags=list(tags) if tags is not None else [],
    )
    return target_reg.register_storyboard(spec)


def theme_applier(
    fn: Callable[[Any, str], None] | None = None,
    *,
    registry: SceneRegistry | None = None,
) -> Any:
    """Decorator registering the host project's theme switcher `(app, theme) -> None`."""

    def _register(func: Callable[[Any, str], None]) -> Callable[[Any, str], None]:
        target_reg = registry or DEFAULT_REGISTRY
        target_reg.set_theme_applier(func)
        return func

    if fn is not None:
        return _register(fn)
    return _register


def load_scene_sources(sources: Sequence[str], project_root: Path) -> None:
    """Imports scene modules (dotted names) or standalone `.py` files."""
    root_str = str(project_root.resolve())
    if root_str not in sys.path:
        sys.path.insert(0, root_str)

    for src in sources:
        clean = str(src).strip()
        if not clean:
            continue
        candidate_path = Path(clean)
        if not candidate_path.is_absolute():
            candidate_path = (project_root / candidate_path).resolve()

        if clean.endswith(".py") or candidate_path.is_file():
            if not candidate_path.is_file():
                raise FileNotFoundError(f"Scene file not found: {clean}")
            mod_name = f"_qt_docvid_scene_{candidate_path.stem}_{abs(hash(str(candidate_path)))}"
            spec = importlib.util.spec_from_file_location(mod_name, str(candidate_path))
            if spec is None or spec.loader is None:
                raise ImportError(f"Unable to load scene file: {candidate_path}")
            module = importlib.util.module_from_spec(spec)
            sys.modules[mod_name] = module
            spec.loader.exec_module(module)
        else:
            importlib.import_module(clean)
