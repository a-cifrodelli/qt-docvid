"""Automatic post-processing, timing polish, quality audit, and QC contact-sheet generator."""
from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from qt_docvid import qt_compat
from qt_docvid.encoder import (
    EncoderError,
    encode_gif,
    ensure_ffmpeg,
    transcode_webm,
)

_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
_FREEZE_START_RE = re.compile(r"freeze_start:\s*([0-9]+(?:\.[0-9]+)?)")
_FREEZE_END_RE = re.compile(r"freeze_end:\s*([0-9]+(?:\.[0-9]+)?)")


@dataclass
class AuditIssue:
    """Single visual or timing issue detected by the post-record quality audit."""

    code: str
    severity: str  # "info" | "warning" | "error"
    start_ms: float
    end_ms: float
    message: str
    auto_fixable: bool = False
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class PostProcessReport:
    """Structured diagnostic audit produced from a recording and its timeline track."""

    video_path: str
    timeline_path: str | None
    duration_s: float
    issues: list[AuditIssue] = field(default_factory=list)
    freezes: list[tuple[float, float]] = field(default_factory=list)

    @property
    def has_warnings(self) -> bool:
        return any(i.severity in ("warning", "error") for i in self.issues)

    def to_dict(self) -> dict[str, Any]:
        return {
            "video_path": self.video_path,
            "timeline_path": self.timeline_path,
            "duration_s": round(self.duration_s, 3),
            "freezes": [[round(a, 3), round(b, 3)] for a, b in self.freezes],
            "issues": [asdict(i) for i in self.issues],
        }

    def write_json(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")
        return path

    def format_summary(self) -> str:
        if not self.issues:
            return f"Audit OK ({self.duration_s:.2f}s) — no visual or timing glitches detected."
        lines = [f"Audit found {len(self.issues)} item(s) in {self.duration_s:.2f}s:"]
        for iss in self.issues:
            tag = "AUTO-FIX" if iss.auto_fixable else iss.severity.upper()
            lines.append(
                f"  [{tag:8s}] {iss.start_ms / 1000.0:6.2f}s-{iss.end_ms / 1000.0:6.2f}s "
                f"{iss.code}: {iss.message}"
            )
        return "\n".join(lines)


@dataclass
class PolishOptions:
    """Configurable automatic post-process & QC pipeline options."""

    max_typing_s: float | None = 7.0
    trim_dead_air: bool = False
    max_freeze_s: float = 3.5
    keep_freeze_s: float = 1.2
    freeze_noise: float = 0.002
    fade_in_ms: int = 0
    fade_out_ms: int = 0
    speed_segments: list[tuple[float, float, float]] = field(default_factory=list)
    qc_sheet: bool = False
    qc_max_tiles: int = 16
    qc_columns: int = 4
    formats: list[str] = field(default_factory=lambda: ["mp4"])
    crf: int = 18
    preset: str = "medium"
    ffmpeg_path: str = "ffmpeg"


@dataclass
class PolishResult:
    """Result summary returned by `polish_video()`."""

    source_video: str
    output_paths: dict[str, str]
    timeline_path: str | None
    qc_sheet_path: str | None
    audit_report: PostProcessReport
    original_duration_s: float
    polished_duration_s: float
    applied_transforms: list[dict[str, Any]] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Timeline & Video Probing Helpers
# ---------------------------------------------------------------------------


def resolve_timeline_path(video_path: Path, timeline_path: Path | None = None) -> Path | None:
    """Finds the companion `*_timeline.json` next to `video_path` when not passed explicitly."""
    if timeline_path is not None:
        return timeline_path if timeline_path.is_file() else None
    candidate = video_path.with_name(f"{video_path.stem}_timeline.json")
    if candidate.is_file():
        return candidate
    if video_path.stem.endswith("_raw"):
        alt = video_path.with_name(f"{video_path.stem[:-4]}_timeline.json")
        if alt.is_file():
            return alt
    return None


def load_timeline_json(timeline_path: Path | None) -> dict[str, Any] | None:
    if timeline_path is None or not timeline_path.is_file():
        return None
    return json.loads(timeline_path.read_text(encoding="utf-8"))


def probe_video_duration_s(
    video_path: Path,
    *,
    timeline_data: dict[str, Any] | None = None,
    ffmpeg_path: str = "ffmpeg",
) -> float:
    """Returns video duration in seconds via `ffmpeg -i` (falling back to timeline metadata)."""
    exe = shutil.which(ffmpeg_path) or ffmpeg_path
    try:
        proc = subprocess.run(
            [exe, "-hide_banner", "-i", str(video_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        m = _DURATION_RE.search(proc.stderr or "")
        if m:
            hrs, mins, secs = int(m.group(1)), int(m.group(2)), float(m.group(3))
            return hrs * 3600.0 + mins * 60.0 + secs
    except OSError:
        pass
    if timeline_data and timeline_data.get("duration_ms"):
        return float(timeline_data["duration_ms"]) / 1000.0
    return 0.0


def detect_freezes(
    video_path: Path,
    *,
    min_duration_s: float = 3.5,
    noise: float = 0.002,
    duration_s: float | None = None,
    ffmpeg_path: str = "ffmpeg",
) -> list[tuple[float, float]]:
    """Uses `ffmpeg`'s `freezedetect` filter to locate static stretches in an encoded clip."""
    exe = ensure_ffmpeg(ffmpeg_path)
    cmd = [
        exe,
        "-hide_banner",
        "-i",
        str(video_path),
        "-vf",
        f"freezedetect=n={noise:.5f}:d={max(0.5, float(min_duration_s)):.2f}",
        "-map",
        "0:v:0",
        "-f",
        "null",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    stderr = proc.stderr or ""
    freezes: list[tuple[float, float]] = []
    cur_start: float | None = None
    for line in stderr.splitlines():
        ms = _FREEZE_START_RE.search(line)
        if ms:
            cur_start = float(ms.group(1))
            continue
        me = _FREEZE_END_RE.search(line)
        if me and cur_start is not None:
            end_val = float(me.group(1))
            if end_val > cur_start:
                freezes.append((cur_start, end_val))
            cur_start = None
    if cur_start is not None:
        end_val = duration_s if (duration_s and duration_s > cur_start) else probe_video_duration_s(
            video_path, ffmpeg_path=exe
        )
        if end_val > cur_start + 0.1:
            freezes.append((cur_start, end_val))
    return freezes


# ---------------------------------------------------------------------------
# Quality Audit
# ---------------------------------------------------------------------------


def _overlaps_any(a0: float, a1: float, spans: list[tuple[float, float]]) -> bool:
    return any(min(a1, b1) > max(a0, b0) for b0, b1 in spans)


def audit_recording(
    video_path: Path | str,
    *,
    timeline_path: Path | str | None = None,
    max_typing_s: float = 9.0,
    max_freeze_s: float = 3.5,
    freeze_noise: float = 0.002,
    detect_video_freezes: bool = True,
    ffmpeg_path: str = "ffmpeg",
) -> PostProcessReport:
    """
    Audits a recorded showcase clip and its companion timeline for common visual & timing glitches:
      - Overlong `type_text` blocks that drag viewer pacing (`slow_typing`, auto-fixable)
      - Bottom captions placed over bottom-anchored focused widgets (`caption_overlap`)
      - No-op `fast_forward` blocks with <= 1 unique UI frame (`fast_forward_noop`)
      - Unexpected multi-second static freezes outside title/outro slates (`dead_air_freeze`, auto-fixable)
    """
    vpath = Path(video_path).resolve()
    tpath = resolve_timeline_path(vpath, Path(timeline_path).resolve() if timeline_path else None)
    tdata = load_timeline_json(tpath)
    duration_s = probe_video_duration_s(vpath, timeline_data=tdata, ffmpeg_path=ffmpeg_path)

    issues: list[AuditIssue] = []
    slate_spans: list[tuple[float, float]] = []

    if tdata:
        win_size = tdata.get("window_size") or [1280, 760]
        win_h = float(win_size[1]) if len(win_size) >= 2 else 760.0
        events = tdata.get("events") or []

        for ev in events:
            kind = str(ev.get("kind", ""))
            s_ms = float(ev.get("start_ms", 0.0))
            e_ms = float(ev.get("end_ms", s_ms))
            dur_ms = max(0.0, e_ms - s_ms)
            data = ev.get("data") or {}

            if kind in ("title_card", "outro_card"):
                slate_spans.append((s_ms / 1000.0, e_ms / 1000.0))

            elif kind == "type_text" and max_typing_s > 0 and dur_ms > max_typing_s * 1000.0:
                speedup = round((dur_ms / 1000.0) / max_typing_s, 2)
                issues.append(
                    AuditIssue(
                        code="slow_typing",
                        severity="warning",
                        start_ms=s_ms,
                        end_ms=e_ms,
                        message=(
                            f"Typing into '{ev.get('target', '')}' lasted {dur_ms / 1000.0:.1f}s "
                            f"(recommended <= {max_typing_s:.1f}s; auto-polish can speed up {speedup:.2f}x)."
                        ),
                        auto_fixable=True,
                        details={"duration_s": round(dur_ms / 1000.0, 2), "suggested_speed": speedup},
                    )
                )

            elif kind == "focus":
                cap_text = str(data.get("caption") or "").strip()
                cap_pos = str(data.get("caption_position") or "bottom").strip().lower()
                rect = ev.get("rect")
                if cap_text and cap_pos == "bottom" and isinstance(rect, dict) and win_h > 0:
                    ry = float(rect.get("y", 0.0))
                    rh = float(rect.get("h", 0.0))
                    if (ry + rh) >= win_h * 0.72 and ry >= win_h * 0.30:
                        issues.append(
                            AuditIssue(
                                code="caption_overlap",
                                severity="warning",
                                start_ms=s_ms,
                                end_ms=e_ms,
                                message=(
                                    f"Bottom caption on '{ev.get('target', '')}' may overlap lower widget content "
                                    f"(use `caption_position='auto'` or `'top'`)."
                                ),
                                auto_fixable=False,
                                details={"target": ev.get("target", ""), "rect": rect},
                            )
                        )

            elif kind == "fast_forward":
                uniq = int(data.get("unique_images", 2))
                if uniq <= 1:
                    issues.append(
                        AuditIssue(
                            code="fast_forward_noop",
                            severity="info",
                            start_ms=s_ms,
                            end_ms=e_ms,
                            message=(
                                f"Fast-forward '{data.get('badge', '')}' captured only {uniq} unique UI frame; "
                                f"consider reducing hold or checking live UI updates."
                            ),
                            auto_fixable=False,
                            details={"unique_images": uniq},
                        )
                    )

    freezes: list[tuple[float, float]] = []
    if detect_video_freezes and vpath.is_file() and max_freeze_s > 0:
        try:
            freezes = detect_freezes(
                vpath,
                min_duration_s=max_freeze_s,
                noise=freeze_noise,
                duration_s=duration_s,
                ffmpeg_path=ffmpeg_path,
            )
        except EncoderError:
            freezes = []

        for f0, f1 in freezes:
            if _overlaps_any(f0, f1, slate_spans):
                continue
            issues.append(
                AuditIssue(
                    code="dead_air_freeze",
                    severity="warning",
                    start_ms=f0 * 1000.0,
                    end_ms=f1 * 1000.0,
                    message=(
                        f"Static freeze of {f1 - f0:.2f}s detected outside slates "
                        f"(auto-polish `--trim-dead-air` can trim excess frames)."
                    ),
                    auto_fixable=True,
                    details={"freeze_duration_s": round(f1 - f0, 3)},
                )
            )

    issues.sort(key=lambda item: item.start_ms)
    return PostProcessReport(
        video_path=str(vpath),
        timeline_path=str(tpath) if tpath else None,
        duration_s=duration_s,
        issues=issues,
        freezes=freezes,
    )


# ---------------------------------------------------------------------------
# Deterministic Time-Segment Planner & Timeline Remapper
# ---------------------------------------------------------------------------


def build_time_segments(
    total_duration_s: float,
    *,
    timeline_data: dict[str, Any] | None = None,
    freezes: list[tuple[float, float]] | None = None,
    options: PolishOptions | None = None,
) -> list[dict[str, Any]]:
    """
    Plans contiguous non-overlapping segments across `[0, total_duration_s]` for `ffmpeg`
    trim/setpts/concat post-processing.

    Each returned segment is a dict:
      `{"start_s": float, "end_s": float, "speed": float, "drop": bool, "reason": str}`
    """
    opts = options or PolishOptions()
    dur = max(0.0, float(total_duration_s))
    if dur <= 0.0:
        return []

    edits: list[dict[str, Any]] = []
    slate_spans: list[tuple[float, float]] = []

    if timeline_data:
        for ev in timeline_data.get("events") or []:
            kind = str(ev.get("kind", ""))
            s_s = max(0.0, min(dur, float(ev.get("start_ms", 0.0)) / 1000.0))
            e_s = max(s_s, min(dur, float(ev.get("end_ms", 0.0)) / 1000.0))
            if kind in ("title_card", "outro_card"):
                slate_spans.append((s_s, e_s))
            elif (
                kind == "type_text"
                and opts.max_typing_s is not None
                and opts.max_typing_s > 0.5
                and (e_s - s_s) > opts.max_typing_s * 1.05
            ):
                speed = (e_s - s_s) / float(opts.max_typing_s)
                edits.append(
                    {
                        "start_s": s_s,
                        "end_s": e_s,
                        "speed": round(speed, 4),
                        "drop": False,
                        "reason": f"compress_typing:{ev.get('target', 'input')}",
                    }
                )

    if opts.trim_dead_air and freezes:
        keep_s = max(0.4, float(opts.keep_freeze_s))
        for f0, f1 in freezes:
            s_s = max(0.0, min(dur, float(f0)))
            e_s = max(s_s, min(dur, float(f1)))
            if _overlaps_any(s_s, e_s, slate_spans):
                continue
            if (e_s - s_s) > max(keep_s + 0.5, float(opts.max_freeze_s)):
                cut_start = s_s + keep_s * 0.5
                cut_end = e_s - keep_s * 0.5
                if cut_end > cut_start + 0.25:
                    edits.append(
                        {
                            "start_s": cut_start,
                            "end_s": cut_end,
                            "speed": 1.0,
                            "drop": True,
                            "reason": "trim_dead_air",
                        }
                    )

    for s_s, e_s, mult in opts.speed_segments:
        a = max(0.0, min(dur, float(s_s)))
        b = max(a, min(dur, float(e_s)))
        if b - a > 0.05 and float(mult) > 0.05:
            edits.append(
                {
                    "start_s": a,
                    "end_s": b,
                    "speed": float(mult),
                    "drop": False,
                    "reason": "custom_speed",
                }
            )

    if not edits:
        return [{"start_s": 0.0, "end_s": dur, "speed": 1.0, "drop": False, "reason": "passthrough"}]

    # Sort and clamp overlapping edits cleanly
    edits.sort(key=lambda item: (item["start_s"], item["end_s"]))
    merged_edits: list[dict[str, Any]] = []
    for ed in edits:
        if merged_edits and ed["start_s"] < merged_edits[-1]["end_s"]:
            ed = dict(ed)
            ed["start_s"] = merged_edits[-1]["end_s"]
        if ed["end_s"] - ed["start_s"] > 0.05:
            merged_edits.append(ed)

    segments: list[dict[str, Any]] = []
    cursor = 0.0
    for ed in merged_edits:
        if ed["start_s"] - cursor > 0.02:
            segments.append(
                {
                    "start_s": round(cursor, 4),
                    "end_s": round(ed["start_s"], 4),
                    "speed": 1.0,
                    "drop": False,
                    "reason": "normal",
                }
            )
        segments.append(
            {
                "start_s": round(ed["start_s"], 4),
                "end_s": round(ed["end_s"], 4),
                "speed": float(ed["speed"]),
                "drop": bool(ed["drop"]),
                "reason": str(ed["reason"]),
            }
        )
        cursor = ed["end_s"]

    if dur - cursor > 0.02:
        segments.append(
            {
                "start_s": round(cursor, 4),
                "end_s": round(dur, 4),
                "speed": 1.0,
                "drop": False,
                "reason": "normal",
            }
        )
    return segments


def _map_time_s(t_s: float, segments: list[dict[str, Any]]) -> float:
    """Maps an original timestamp (seconds) onto the polished output timeline."""
    out = 0.0
    for seg in segments:
        s0 = float(seg["start_s"])
        s1 = float(seg["end_s"])
        if t_s <= s0:
            return out
        span = min(t_s, s1) - s0
        if not seg.get("drop"):
            out += span / max(0.01, float(seg.get("speed", 1.0)))
        if t_s <= s1:
            return out
    return out


def remap_timeline_dict(
    timeline_data: dict[str, Any],
    segments: list[dict[str, Any]],
) -> dict[str, Any]:
    """Produces a new timeline dict with all event timestamps shifted to match `segments`."""
    remapped = json.loads(json.dumps(timeline_data))
    fps = max(1, int(remapped.get("fps", 30)))
    orig_dur_s = float(remapped.get("duration_ms", 0.0)) / 1000.0
    new_dur_s = _map_time_s(orig_dur_s, segments)
    remapped["duration_ms"] = round(new_dur_s * 1000.0, 2)
    remapped["total_frames"] = int(round(new_dur_s * fps))

    for ev in remapped.get("events") or []:
        s_s = float(ev.get("start_ms", 0.0)) / 1000.0
        e_s = float(ev.get("end_ms", s_s * 1000.0)) / 1000.0
        ev["start_ms"] = round(_map_time_s(s_s, segments) * 1000.0, 2)
        ev["end_ms"] = round(_map_time_s(e_s, segments) * 1000.0, 2)
    return remapped


# ---------------------------------------------------------------------------
# Video Polish Execution (ffmpeg filtergraph)
# ---------------------------------------------------------------------------


def polish_video(
    video_path: Path | str,
    output_path: Path | str | None = None,
    *,
    timeline_path: Path | str | None = None,
    options: PolishOptions | None = None,
) -> PolishResult:
    """
    Applies non-destructive timing polish, fade-in/out, web-ready encoding, companion timeline
    remapping, optional GIF/WebM export, and optional QC contact-sheet generation to an existing
    showcase video WITHOUT re-running the Qt application or live backend.
    """
    opts = options or PolishOptions()
    exe = ensure_ffmpeg(opts.ffmpeg_path)
    src = Path(video_path).resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Video file not found: {src}")

    dst = Path(output_path).resolve() if output_path is not None else src
    tpath = resolve_timeline_path(src, Path(timeline_path).resolve() if timeline_path else None)
    tdata = load_timeline_json(tpath)

    report = audit_recording(
        src,
        timeline_path=tpath,
        max_typing_s=opts.max_typing_s if opts.max_typing_s is not None else 9.0,
        max_freeze_s=opts.max_freeze_s,
        freeze_noise=opts.freeze_noise,
        detect_video_freezes=opts.trim_dead_air or True,
        ffmpeg_path=exe,
    )
    orig_dur_s = report.duration_s

    segments = build_time_segments(
        orig_dur_s,
        timeline_data=tdata,
        freezes=report.freezes,
        options=opts,
    )
    kept_segments = [seg for seg in segments if not seg.get("drop")]
    applied_transforms = [
        seg
        for seg in segments
        if seg.get("drop") or abs(float(seg.get("speed", 1.0)) - 1.0) > 0.02
    ]
    needs_reencode = bool(applied_transforms) or opts.fade_in_ms > 0 or opts.fade_out_ms > 0 or (dst != src)

    polished_dur_s = (
        sum((float(s["end_s"]) - float(s["start_s"])) / max(0.01, float(s["speed"])) for s in kept_segments)
        if kept_segments
        else orig_dur_s
    )

    dst.parent.mkdir(parents=True, exist_ok=True)
    if needs_reencode and kept_segments:
        filter_parts: list[str] = []
        concat_inputs: list[str] = []
        for idx, seg in enumerate(kept_segments):
            s0 = float(seg["start_s"])
            s1 = float(seg["end_s"])
            spd = max(0.05, float(seg["speed"]))
            pts_factor = 1.0 / spd
            lbl = f"v{idx}"
            filter_parts.append(
                f"[0:v]trim=start={s0:.4f}:end={s1:.4f},setpts=(PTS-STARTPTS)*{pts_factor:.6f}[{lbl}]"
            )
            concat_inputs.append(f"[{lbl}]")

        if len(concat_inputs) == 1:
            last_lbl = concat_inputs[0]
        else:
            filter_parts.append(f"{''.join(concat_inputs)}concat=n={len(concat_inputs)}:v=1:a=0[vcat]")
            last_lbl = "[vcat]"

        post_filters: list[str] = []
        if opts.fade_in_ms > 0:
            post_filters.append(f"fade=t=in:st=0:d={opts.fade_in_ms / 1000.0:.3f}")
        if opts.fade_out_ms > 0 and polished_dur_s > (opts.fade_out_ms / 1000.0):
            st_out = max(0.0, polished_dur_s - opts.fade_out_ms / 1000.0)
            post_filters.append(f"fade=t=out:st={st_out:.3f}:d={opts.fade_out_ms / 1000.0:.3f}")
        if post_filters:
            filter_parts.append(f"{last_lbl}{','.join(post_filters)}[vout]")
            map_lbl = "[vout]"
        else:
            map_lbl = last_lbl

        fps_out = int(tdata.get("fps", 30)) if tdata else 30
        with tempfile.TemporaryDirectory(prefix="qt_docvid_polish_") as tmp:
            tmp_mp4 = Path(tmp) / "polished.mp4"
            cmd = [
                exe,
                "-y",
                "-v",
                "error",
                "-i",
                str(src),
                "-filter_complex",
                ";".join(filter_parts),
                "-map",
                map_lbl,
                "-r",
                str(fps_out),
                "-c:v",
                "libx264",
                "-preset",
                opts.preset,
                "-crf",
                str(int(opts.crf)),
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(tmp_mp4),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
            if proc.returncode != 0:
                raise EncoderError(
                    f"Post-process ffmpeg polish failed (code {proc.returncode}): {proc.stderr.strip()}"
                )
            shutil.move(str(tmp_mp4), str(dst))
    elif dst != src:
        shutil.copy2(src, dst)

    # Update companion timeline JSON so timestamps stay synchronized with the polished video
    out_timeline_path: Path | None = None
    if tdata is not None:
        remapped = remap_timeline_dict(tdata, segments) if applied_transforms else tdata
        out_timeline_path = dst.with_name(f"{dst.stem}_timeline.json")
        out_timeline_path.write_text(json.dumps(remapped, indent=2), encoding="utf-8")

    output_paths: dict[str, str] = {"mp4": str(dst)}
    for fmt in opts.formats:
        low = fmt.strip().lower()
        if low == "gif":
            gif_out = dst.with_suffix(".gif")
            encode_gif(dst, gif_out, ffmpeg_path=exe)
            output_paths["gif"] = str(gif_out)
        elif low == "webm":
            webm_out = dst.with_suffix(".webm")
            transcode_webm(dst, webm_out, ffmpeg_path=exe)
            output_paths["webm"] = str(webm_out)

    actual_dur_s = probe_video_duration_s(dst, ffmpeg_path=exe) or polished_dur_s

    qc_path: Path | None = None
    if opts.qc_sheet:
        qc_path = generate_qc_sheet(
            dst,
            timeline_path=out_timeline_path or tpath,
            max_tiles=opts.qc_max_tiles,
            columns=opts.qc_columns,
            ffmpeg_path=exe,
        )

    return PolishResult(
        source_video=str(src),
        output_paths=output_paths,
        timeline_path=str(out_timeline_path) if out_timeline_path else None,
        qc_sheet_path=str(qc_path) if qc_path else None,
        audit_report=report,
        original_duration_s=orig_dur_s,
        polished_duration_s=actual_dur_s,
        applied_transforms=applied_transforms,
    )


# ---------------------------------------------------------------------------
# Automatic QC Keyframe Contact-Sheet Generator
# ---------------------------------------------------------------------------


def _select_qc_beats(
    timeline_data: dict[str, Any] | None,
    duration_s: float,
    *,
    max_tiles: int = 16,
) -> list[tuple[float, str, str]]:
    """Selects representative `(timestamp_s, badge, label)` beats for a QC contact sheet."""
    beats: list[tuple[float, str, str]] = []
    priority_kinds = ("title_card", "focus", "fast_forward", "highlight", "caption", "outro_card")

    if timeline_data and timeline_data.get("events"):
        candidates: list[tuple[float, str, str]] = []
        for ev in timeline_data["events"]:
            kind = str(ev.get("kind", ""))
            if kind not in priority_kinds:
                continue
            s_s = float(ev.get("start_ms", 0.0)) / 1000.0
            e_s = float(ev.get("end_ms", s_s * 1000.0)) / 1000.0
            mid_s = max(0.05, min(max(0.05, duration_s - 0.08), (s_s + e_s) * 0.5))
            data = ev.get("data") or {}
            label = str(
                data.get("caption")
                or data.get("text")
                or data.get("badge")
                or data.get("title")
                or ev.get("target")
                or kind
            ).strip()
            candidates.append((mid_s, kind.upper(), label))

        candidates.sort(key=lambda item: item[0])
        for mid_s, badge, label in candidates:
            # Deduplicate beats closer than 0.85s
            if beats and abs(mid_s - beats[-1][0]) < 0.85:
                continue
            beats.append((mid_s, badge, label))

    if not beats:
        n = max(1, min(max_tiles, 8))
        step = duration_s / float(n + 1)
        beats = [(step * (i + 1), "FRAME", f"Sample #{i + 1}") for i in range(n)]

    if len(beats) > max_tiles:
        # Preserve first & last beats and sample evenly in between
        idxs = [0] + [
            int(round(i * (len(beats) - 1) / float(max_tiles - 1)))
            for i in range(1, max_tiles - 1)
        ] + [len(beats) - 1]
        seen: set[int] = set()
        sampled: list[tuple[float, str, str]] = []
        for idx in idxs:
            if idx not in seen:
                seen.add(idx)
                sampled.append(beats[idx])
        beats = sampled
    return beats


def generate_qc_sheet(
    video_path: Path | str,
    *,
    timeline_path: Path | str | None = None,
    output_path: Path | str | None = None,
    max_tiles: int = 16,
    columns: int = 4,
    tile_width: int = 440,
    ffmpeg_path: str = "ffmpeg",
) -> Path:
    """
    Extracts keyframe thumbnails for each timeline beat and composites a labeled dark-theme
    QC contact sheet PNG (`<stem>_qc_sheet.png`) using Qt's native `QPainter`.
    """
    exe = ensure_ffmpeg(ffmpeg_path)
    vpath = Path(video_path).resolve()
    tpath = resolve_timeline_path(vpath, Path(timeline_path).resolve() if timeline_path else None)
    tdata = load_timeline_json(tpath)
    duration_s = probe_video_duration_s(vpath, timeline_data=tdata, ffmpeg_path=exe)
    beats = _select_qc_beats(tdata, duration_s, max_tiles=max(1, int(max_tiles)))

    out_path = (
        Path(output_path).resolve()
        if output_path is not None
        else vpath.with_name(f"{vpath.stem}_qc_sheet.png")
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)

    # Ensure Qt binding & QGuiApplication exist for QPainter contact-sheet rendering
    qt_compat.ensure_qt_loaded()
    QtCore = qt_compat.QtCore
    QtGui = qt_compat.QtGui
    QtWidgets = qt_compat.QtWidgets
    app = QtWidgets.QApplication.instance() or QtGui.QGuiApplication.instance()
    created_app = False
    if app is None:
        app = QtWidgets.QApplication(["qt-docvid-qc"])
        created_app = True

    with tempfile.TemporaryDirectory(prefix="qt_docvid_qc_") as tmp:
        tmp_dir = Path(tmp)
        thumbs: list[tuple[Any, float, str, str]] = []
        for idx, (ts_s, badge, label) in enumerate(beats):
            frame_png = tmp_dir / f"beat_{idx:02d}.png"
            proc = subprocess.run(
                [
                    exe,
                    "-y",
                    "-v",
                    "error",
                    "-ss",
                    f"{ts_s:.3f}",
                    "-i",
                    str(vpath),
                    "-frames:v",
                    "1",
                    str(frame_png),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode == 0 and frame_png.is_file():
                img = QtGui.QImage(str(frame_png))
                if not img.isNull():
                    thumbs.append((img, ts_s, badge, label))

        if not thumbs:
            raise EncoderError(f"Could not extract any QC keyframes from {vpath}")

        cols = max(1, min(int(columns), len(thumbs)))
        rows = math.ceil(len(thumbs) / float(cols))
        first_img = thumbs[0][0]
        aspect = float(first_img.height()) / max(1.0, float(first_img.width()))
        tw = max(240, int(tile_width))
        th = max(135, int(round(tw * aspect)))
        label_h = 44
        pad = 16
        header_h = 54

        sheet_w = cols * tw + (cols + 1) * pad
        sheet_h = header_h + rows * (th + label_h) + (rows + 1) * pad

        fmt_rgba = qt_compat.qt_enum(QtGui.QImage, "Format", "Format_RGBA8888")
        aa = qt_compat.qt_enum(QtGui.QPainter, "RenderHint", "Antialiasing")
        smooth = qt_compat.qt_enum(QtGui.QPainter, "RenderHint", "SmoothPixmapTransform")
        elide_right = qt_compat.qt_enum(QtCore.Qt, "TextElideMode", "ElideRight")

        sheet = QtGui.QImage(sheet_w, sheet_h, fmt_rgba)
        sheet.fill(QtGui.QColor("#090D1A"))
        painter = QtGui.QPainter(sheet)
        painter.setRenderHint(aa, True)
        painter.setRenderHint(smooth, True)

        try:
            # Header banner
            painter.fillRect(0, 0, sheet_w, header_h, QtGui.QColor("#111A30"))
            title_font = QtGui.QFont("Segoe UI", 13)
            title_font.setBold(True)
            painter.setFont(title_font)
            painter.setPen(QtGui.QColor("#F8FAFC"))
            scene_name = (tdata or {}).get("scene_id") or vpath.stem
            painter.drawText(
                QtCore.QRectF(pad, 0, sheet_w - pad * 2, header_h),
                qt_compat.qt_enum(QtCore.Qt, "AlignmentFlag", "AlignVCenter"),
                f"qt-docvid QC Sheet  ·  {scene_name}  ·  {duration_s:.2f}s  ·  {len(thumbs)} beats",
            )

            meta_font = QtGui.QFont("Segoe UI", 9)
            meta_font.setBold(True)
            cap_font = QtGui.QFont("Segoe UI", 9)
            cap_fm = QtGui.QFontMetrics(cap_font)

            for i, (img, ts_s, badge, label) in enumerate(thumbs):
                r = i // cols
                c = i % cols
                x = pad + c * (tw + pad)
                y = header_h + pad + r * (th + label_h + pad)

                # Tile card container
                card_rect = QtCore.QRectF(x, y, tw, th + label_h)
                painter.setBrush(QtGui.QColor("#0F172A"))
                painter.setPen(QtGui.QPen(QtGui.QColor("#334155"), 1.0))
                painter.drawRoundedRect(card_rect, 8.0, 8.0)

                # Thumbnail image
                painter.drawImage(QtCore.QRectF(x + 1, y + 1, tw - 2, th - 2), img)

                # Timestamp + badge line
                mins = int(ts_s // 60)
                secs = ts_s - mins * 60.0
                ts_txt = f"{mins:02d}:{secs:04.1f}  ·  {badge}"
                painter.setFont(meta_font)
                painter.setPen(QtGui.QColor("#38BDF8"))
                painter.drawText(int(x + 10), int(y + th + 17), ts_txt)

                # Elided caption / target label
                painter.setFont(cap_font)
                painter.setPen(QtGui.QColor("#E2E8F0"))
                elided = cap_fm.elidedText(label, elide_right, tw - 20)
                painter.drawText(int(x + 10), int(y + th + 35), elided)
        finally:
            painter.end()

        sheet.save(str(out_path))

    if created_app:
        app.processEvents()
    return out_path
