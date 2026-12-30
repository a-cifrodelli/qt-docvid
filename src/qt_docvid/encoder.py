"""Direct FFmpeg stdin pipe encoder (MP4/WebM), 2-pass GIF converter, and storyboard xfade stitcher."""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any


class EncoderError(RuntimeError):
    """Raised when FFmpeg is missing or fails during video encoding/stitching."""


def ensure_ffmpeg(ffmpeg_path: str = "ffmpeg") -> str:
    """Resolves and validates `ffmpeg` on PATH or as an explicit executable path."""
    resolved = shutil.which(ffmpeg_path)
    if resolved:
        return resolved
    candidate = Path(ffmpeg_path)
    if candidate.is_file():
        return str(candidate)
    raise EncoderError(
        f"FFmpeg executable '{ffmpeg_path}' not found on PATH. "
        "Install FFmpeg (e.g. `choco install ffmpeg`, `brew install ffmpeg`, or `apt install ffmpeg`) "
        "or configure `ffmpeg_path` in `[tool.qt_docvid]`."
    )


def _resolve_ffprobe(ffmpeg_path: str) -> str | None:
    ff = Path(ensure_ffmpeg(ffmpeg_path))
    sibling = ff.with_name("ffprobe.exe" if ff.suffix.lower() == ".exe" else "ffprobe")
    if sibling.is_file():
        return str(sibling)
    return shutil.which("ffprobe")


def probe_video_info(video_path: Path, *, ffmpeg_path: str = "ffmpeg") -> dict[str, Any]:
    """Queries width, height, duration, fps, and codec via `ffprobe` if available."""
    ffprobe = _resolve_ffprobe(ffmpeg_path)
    if not ffprobe:
        return {}
    cmd = [
        ffprobe,
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=width,height,codec_name,pix_fmt,avg_frame_rate,nb_frames:format=duration",
        "-of",
        "json",
        str(video_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        return {}
    try:
        payload = json.loads(proc.stdout)
        streams = payload.get("streams") or []
        stream = streams[0] if streams else {}
        fmt = payload.get("format") or {}
        dur = float(fmt["duration"]) if fmt.get("duration") else 0.0
        return {
            "width": int(stream.get("width", 0)),
            "height": int(stream.get("height", 0)),
            "codec": str(stream.get("codec_name", "")),
            "pix_fmt": str(stream.get("pix_fmt", "")),
            "avg_frame_rate": str(stream.get("avg_frame_rate", "")),
            "duration_s": round(dur, 3),
        }
    except Exception:
        return {}


class FFmpegPipeEncoder:
    """
    Streams raw tightly packed RGBA frames straight to `ffmpeg` stdin — zero temporary PNGs on disk.
    Uses a temporary file for stderr so long encodings never deadlock on a full pipe buffer.
    """

    def __init__(
        self,
        output_path: Path,
        *,
        width: int,
        height: int,
        fps: int,
        codec_format: str = "mp4",
        ffmpeg_path: str = "ffmpeg",
    ) -> None:
        self.output_path = Path(output_path)
        self.width = int(width)
        self.height = int(height)
        self.fps = int(fps)
        self.codec_format = codec_format.lower().strip()
        self.ffmpeg_exe = ensure_ffmpeg(ffmpeg_path)
        self.frame_count: int = 0
        self._proc: subprocess.Popen[bytes] | None = None
        self._stderr_file: Any | None = None
        self._expected_len = self.width * self.height * 4

    def start(self) -> None:
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            self.ffmpeg_exe,
            "-y",
            "-loglevel",
            "error",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgba",
            "-s",
            f"{self.width}x{self.height}",
            "-r",
            str(self.fps),
            "-i",
            "pipe:0",
        ]
        if self.codec_format == "webm":
            cmd.extend(
                [
                    "-c:v",
                    "libvpx-vp9",
                    "-pix_fmt",
                    "yuv420p",
                    "-crf",
                    "28",
                    "-b:v",
                    "0",
                    "-row-mt",
                    "1",
                    str(self.output_path),
                ]
            )
        else:
            cmd.extend(
                [
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-crf",
                    "18",
                    "-preset",
                    "medium",
                    "-movflags",
                    "+faststart",
                    str(self.output_path),
                ]
            )

        self._stderr_file = tempfile.TemporaryFile(mode="w+b")
        self._proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=self._stderr_file,
        )

    def write_frame(self, rgba_bytes: bytes) -> None:
        if self._proc is None or self._proc.stdin is None:
            raise EncoderError("FFmpegPipeEncoder.start() must be called before write_frame().")
        if len(rgba_bytes) != self._expected_len:
            raise EncoderError(
                f"RGBA frame byte length mismatch: expected {self._expected_len}, got {len(rgba_bytes)}."
            )
        try:
            self._proc.stdin.write(rgba_bytes)
        except BrokenPipeError as exc:
            err = self._read_stderr()
            raise EncoderError(f"FFmpeg terminated early while writing frame {self.frame_count}: {err}") from exc
        self.frame_count += 1

    def finish(self) -> Path:
        if self._proc is None:
            return self.output_path
        try:
            if self._proc.stdin is not None:
                self._proc.stdin.flush()
                self._proc.stdin.close()
            rc = self._proc.wait()
            stderr_text = self._read_stderr()
            if rc != 0:
                raise EncoderError(f"FFmpeg exited with code {rc} for '{self.output_path}': {stderr_text}")
        finally:
            self._proc = None
            if self._stderr_file is not None:
                self._stderr_file.close()
                self._stderr_file = None
        return self.output_path

    def abort(self) -> None:
        if self._proc is not None:
            try:
                if self._proc.stdin is not None:
                    self._proc.stdin.close()
            except Exception:
                pass
            try:
                self._proc.terminate()
                self._proc.wait(timeout=3)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None
        if self._stderr_file is not None:
            self._stderr_file.close()
            self._stderr_file = None

    def _read_stderr(self) -> str:
        if self._stderr_file is None:
            return ""
        try:
            self._stderr_file.seek(0)
            return self._stderr_file.read().decode("utf-8", errors="replace").strip()
        except Exception:
            return ""


def transcode_webm(
    mp4_path: Path,
    webm_path: Path,
    *,
    ffmpeg_path: str = "ffmpeg",
) -> Path:
    """Converts a rendered MP4 clip to WebM (VP9)."""
    exe = ensure_ffmpeg(ffmpeg_path)
    webm_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        exe,
        "-y",
        "-loglevel",
        "error",
        "-i",
        str(mp4_path),
        "-c:v",
        "libvpx-vp9",
        "-pix_fmt",
        "yuv420p",
        "-crf",
        "28",
        "-b:v",
        "0",
        "-row-mt",
        "1",
        str(webm_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise EncoderError(f"FFmpeg WebM transcode failed: {proc.stderr.strip()}")
    return webm_path


def encode_gif(
    source_video: Path,
    gif_path: Path,
    *,
    fps: int = 20,
    width: int = 960,
    ffmpeg_path: str = "ffmpeg",
) -> Path:
    """Produces a crisp, compact README GIF using FFmpeg's 2-pass palettegen/paletteuse filter."""
    exe = ensure_ffmpeg(ffmpeg_path)
    gif_path.parent.mkdir(parents=True, exist_ok=True)
    vf = (
        f"fps={max(5, int(fps))},scale={max(160, int(width))}:-1:flags=lanczos,"
        "split[s0][s1];[s0]palettegen=max_colors=256:stats_mode=diff[p];"
        "[s1][p]paletteuse=dither=bayer:bayer_scale=3"
    )
    cmd = [
        exe,
        "-y",
        "-loglevel",
        "error",
        "-i",
        str(source_video),
        "-vf",
        vf,
        "-loop",
        "0",
        str(gif_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise EncoderError(f"FFmpeg GIF export failed: {proc.stderr.strip()}")
    return gif_path


_XFADE_MAP = {
    "crossfade": "fade",
    "fade": "fade",
    "fadeblack": "fadeblack",
    "fadewhite": "fadewhite",
    "dissolve": "dissolve",
    "slideleft": "slideleft",
    "slideright": "slideright",
    "wipeleft": "wipeleft",
    "wiperight": "wiperight",
    "none": "none",
}


def stitch_storyboard(
    clip_paths: Sequence[Path],
    output_path: Path,
    *,
    durations_s: Sequence[float] | None = None,
    transition: str = "crossfade",
    transition_ms: int = 450,
    fps: int = 60,
    ffmpeg_path: str = "ffmpeg",
) -> Path:
    """
    Stitches multiple rendered MP4 clips into one seamless showcase video using FFmpeg `xfade`.
    """
    if not clip_paths:
        raise EncoderError("Cannot stitch an empty storyboard.")
    exe = ensure_ffmpeg(ffmpeg_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    if len(clip_paths) == 1:
        shutil.copy2(clip_paths[0], output_path)
        return output_path

    xfade_name = _XFADE_MAP.get(transition.strip().lower(), "fade")
    durs: list[float] = []
    for idx, p in enumerate(clip_paths):
        if durations_s is not None and idx < len(durations_s) and durations_s[idx] > 0:
            durs.append(float(durations_s[idx]))
        else:
            info = probe_video_info(p, ffmpeg_path=exe)
            durs.append(max(0.2, float(info.get("duration_s", 1.0))))

    trans_s = max(0.0, float(transition_ms) / 1000.0)
    cmd: list[str] = [exe, "-y", "-loglevel", "error"]
    for p in clip_paths:
        cmd.extend(["-i", str(p)])

    if xfade_name == "none" or trans_s <= 0.01:
        inputs = "".join(f"[{i}:v]" for i in range(len(clip_paths)))
        filt = f"{inputs}concat=n={len(clip_paths)}:v=1:a=0[vout]"
    else:
        # Normalize timebase across clips and chain xfade nodes
        parts: list[str] = [f"[{i}:v]settb=AVTB,fps={fps}[v{i}]" for i in range(len(clip_paths))]
        prev_label = "v0"
        accum_dur = durs[0]
        for i in range(1, len(clip_paths)):
            eff_trans = min(trans_s, max(0.05, durs[i - 1] * 0.45), max(0.05, durs[i] * 0.45))
            offset = max(0.0, accum_dur - eff_trans)
            out_label = "vout" if i == len(clip_paths) - 1 else f"xf{i}"
            parts.append(
                f"[{prev_label}][v{i}]xfade=transition={xfade_name}:"
                f"duration={eff_trans:.3f}:offset={offset:.3f}[{out_label}]"
            )
            prev_label = out_label
            accum_dur = offset + durs[i]
        filt = ";".join(parts)

    cmd.extend(
        [
            "-filter_complex",
            filt,
            "-map",
            "[vout]",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "18",
            "-preset",
            "medium",
            "-movflags",
            "+faststart",
            str(output_path),
        ]
    )
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise EncoderError(f"FFmpeg storyboard stitch failed: {proc.stderr.strip()}")
    return output_path
