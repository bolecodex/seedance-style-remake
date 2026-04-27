"""FFmpeg helpers for local video preparation and verification."""

from __future__ import annotations

import base64
import json
import math
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path

from seedance_style_remake.errors import FFmpegError


def ensure_ffmpeg() -> None:
    missing = [cmd for cmd in ("ffmpeg", "ffprobe") if not shutil.which(cmd)]
    if missing:
        raise FFmpegError(f"缺少命令：{', '.join(missing)}。请先安装 FFmpeg。")


def _run(cmd: list[str]) -> None:
    ensure_ffmpeg()
    proc = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip()
        raise FFmpegError(f"FFmpeg 执行失败：{' '.join(cmd)}\n{detail}")


def _capture(cmd: list[str]) -> bytes:
    ensure_ffmpeg()
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", errors="replace").strip()
        raise FFmpegError(f"FFmpeg 执行失败：{' '.join(cmd)}\n{detail}")
    return proc.stdout


def _probe(path: Path) -> dict:
    ensure_ffmpeg()
    proc = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        raise FFmpegError(f"ffprobe 失败：{path}\n{proc.stderr.strip()}")
    return json.loads(proc.stdout)


def get_video_duration(path: Path) -> float:
    data = _probe(path)
    try:
        return float(data["format"]["duration"])
    except (KeyError, TypeError, ValueError) as exc:
        raise FFmpegError(f"无法读取视频时长：{path}") from exc


def get_video_size(path: Path) -> tuple[int, int]:
    data = _probe(path)
    for stream in data.get("streams", []):
        if stream.get("codec_type") == "video":
            return int(stream["width"]), int(stream["height"])
    raise FFmpegError(f"找不到视频流：{path}")


def get_video_fps(path: Path) -> Fraction:
    data = _probe(path)
    for stream in data.get("streams", []):
        if stream.get("codec_type") != "video":
            continue
        for field in ("avg_frame_rate", "r_frame_rate"):
            raw = stream.get(field)
            if not raw or raw == "0/0":
                continue
            try:
                fps = Fraction(raw)
            except (ValueError, ZeroDivisionError):
                continue
            if fps > 0:
                return fps
    raise FFmpegError(f"无法读取视频帧率：{path}")


def get_video_ratio(path: Path) -> str:
    width, height = get_video_size(path)
    gcd = math.gcd(width, height)
    w = width // gcd
    h = height // gcd
    if abs(width / height - 16 / 9) < 0.04:
        return "16:9"
    if abs(width / height - 9 / 16) < 0.04:
        return "9:16"
    if abs(width / height - 1) < 0.04:
        return "1:1"
    return f"{w}:{h}"


def detect_scene_changes(video: Path, *, threshold: float = 0.30) -> list[float]:
    ensure_ffmpeg()
    proc = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-i",
            str(video),
            "-vf",
            f"select='gt(scene,{threshold})',showinfo",
            "-an",
            "-f",
            "null",
            "-",
        ],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        raise FFmpegError(f"场景检测失败：{video}\n{proc.stderr.strip()}")
    times: list[float] = []
    for line in proc.stderr.splitlines():
        marker = "pts_time:"
        if marker not in line:
            continue
        tail = line.split(marker, 1)[1].split()[0]
        try:
            value = float(tail)
        except ValueError:
            continue
        if value > 0.25 and (not times or abs(value - times[-1]) > 0.25):
            times.append(value)
    return times


def choose_cut_points(
    duration: float,
    scene_times: list[float],
    *,
    max_segment_seconds: int,
    min_segment_seconds: float = 2.0,
) -> list[float]:
    if max_segment_seconds < 2 or max_segment_seconds > 15:
        raise FFmpegError("max_segment_seconds 必须在 2 到 15 秒之间。")
    cuts = [0.0]
    start = 0.0
    scene_times = sorted(t for t in scene_times if 0 < t < duration)
    while duration - start > max_segment_seconds:
        limit = start + max_segment_seconds
        candidates = [t for t in scene_times if start + min_segment_seconds <= t <= limit]
        cut = candidates[-1] if candidates else limit
        if cut <= start + 0.1:
            cut = min(duration, start + max_segment_seconds)
        cuts.append(round(cut, 3))
        start = cut
    cuts.append(round(duration, 3))
    return cuts


def _encode_segment(video: Path, output: Path, *, start: float, duration: float, crf: int, max_width: int | None = None) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    vf: list[str] = []
    if max_width:
        vf = ["-vf", f"scale='min({max_width},iw)':-2"]
    _run(
        [
            "ffmpeg",
            "-y",
            "-ss",
            f"{start:.3f}",
            "-i",
            str(video),
            "-t",
            f"{duration:.3f}",
            "-map",
            "0:v:0",
            "-an",
            *vf,
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            str(crf),
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(output),
        ]
    )


def split_video(
    video: Path,
    output_dir: Path,
    segment_seconds: int,
    *,
    max_reference_mb: int = 50,
    cut_points: list[float] | None = None,
) -> list[Path]:
    if segment_seconds < 2 or segment_seconds > 15:
        raise FFmpegError("segment_seconds 必须在 2 到 15 秒之间。")
    duration = get_video_duration(video)
    if cut_points:
        spans = [
            (max(0.0, cut_points[idx]), max(0.1, cut_points[idx + 1] - cut_points[idx]))
            for idx in range(len(cut_points) - 1)
            if cut_points[idx + 1] > cut_points[idx]
        ]
    else:
        count = max(1, math.ceil(duration / segment_seconds))
        spans = [
            (idx * segment_seconds, min(segment_seconds, max(0.1, duration - idx * segment_seconds)))
            for idx in range(count)
        ]
    output_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    max_bytes = max_reference_mb * 1024 * 1024
    for idx, (start, seg_duration) in enumerate(spans):
        output = output_dir / f"{idx:03d}.mp4"
        _encode_segment(video, output, start=start, duration=seg_duration, crf=23)
        if output.stat().st_size > max_bytes:
            _encode_segment(video, output, start=start, duration=seg_duration, crf=30, max_width=1280)
        if output.stat().st_size > max_bytes:
            _encode_segment(video, output, start=start, duration=seg_duration, crf=36, max_width=960)
        if output.stat().st_size > max_bytes:
            raise FFmpegError(f"片段超过 {max_reference_mb}MB：{output}")
        paths.append(output)
    return paths


def extract_frame(video: Path, output: Path, timestamp: float) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    duration = get_video_duration(video)
    seek = min(max(0.0, timestamp), max(0.0, duration - 0.04))
    _run(
        [
            "ffmpeg",
            "-y",
            "-ss",
            f"{seek:.3f}",
            "-i",
            str(video),
            "-frames:v",
            "1",
            "-q:v",
            "2",
            str(output),
        ]
    )
    return output


def extract_first_frame(video: Path, output: Path) -> Path:
    return extract_frame(video, output, 0.1)


def extract_last_frame(video: Path, output: Path) -> Path:
    return extract_frame(video, output, max(0.1, get_video_duration(video) - 0.12))


def extract_tail_clip(video: Path, output: Path, *, seconds: float = 2.0) -> Path:
    duration = get_video_duration(video)
    start = max(0.0, duration - seconds)
    clip_duration = max(0.1, duration - start)
    _encode_segment(video, output, start=start, duration=clip_duration, crf=23)
    return output


def extract_multi_frames(video: Path, output_dir: Path, *, prefix: str) -> list[Path]:
    duration = get_video_duration(video)
    points = [0.1, max(0.1, duration / 2), max(0.1, duration - 0.2)]
    outputs: list[Path] = []
    for idx, point in enumerate(points):
        output = output_dir / f"{prefix}_{idx}.jpg"
        output.parent.mkdir(parents=True, exist_ok=True)
        _run(
            [
                "ffmpeg",
                "-y",
                "-ss",
                f"{point:.3f}",
                "-i",
                str(video),
                "-frames:v",
                "1",
                "-q:v",
                "2",
                str(output),
            ]
        )
        outputs.append(output)
    return outputs


def image_to_data_url(path: Path) -> str:
    mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"


def image_signature(path: Path) -> dict[str, object]:
    rgb = _capture(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(path),
            "-vf",
            "scale=8:8,format=rgb24",
            "-frames:v",
            "1",
            "-f",
            "rawvideo",
            "-",
        ]
    )
    pixels = [tuple(rgb[idx : idx + 3]) for idx in range(0, len(rgb), 3)]
    if len(pixels) != 64:
        raise FFmpegError(f"无法计算图像签名：{path}")
    gray = [int(0.299 * r + 0.587 * g + 0.114 * b) for r, g, b in pixels]
    avg_gray = sum(gray) / len(gray)
    ahash = "".join("1" if item >= avg_gray else "0" for item in gray)
    avg_rgb = tuple(sum(pixel[channel] for pixel in pixels) / len(pixels) for channel in range(3))
    return {"ahash": ahash, "avg_rgb": avg_rgb}


def compare_image_signatures(left: dict[str, object], right: dict[str, object]) -> dict[str, float]:
    left_hash = str(left["ahash"])
    right_hash = str(right["ahash"])
    hamming = sum(1 for a, b in zip(left_hash, right_hash) if a != b) / max(1, len(left_hash))
    left_rgb = left["avg_rgb"]
    right_rgb = right["avg_rgb"]
    color = math.sqrt(sum((float(left_rgb[idx]) - float(right_rgb[idx])) ** 2 for idx in range(3))) / 441.67295593
    score = min(1.0, 0.65 * hamming + 0.35 * color)
    return {"hash_delta": round(hamming, 4), "color_delta": round(color, 4), "score": round(score, 4)}


def concat_videos(video_paths: list[Path], output: Path) -> Path:
    if not video_paths:
        raise FFmpegError("没有可拼接的视频片段。")
    output.parent.mkdir(parents=True, exist_ok=True)
    list_file = output.with_suffix(".concat.txt")
    list_file.write_text(
        "".join(f"file '{path.resolve().as_posix()}'\n" for path in video_paths),
        encoding="utf-8",
    )
    try:
        _run(
            [
                "ffmpeg",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(list_file),
                "-c",
                "copy",
                str(output),
            ]
        )
    finally:
        list_file.unlink(missing_ok=True)
    return output


def normalize_video_duration(
    input_path: Path,
    output: Path,
    target_duration: float,
    *,
    fps: Fraction | None = None,
) -> Path:
    if target_duration <= 0:
        raise FFmpegError(f"目标时长无效：{target_duration}")
    source_duration = get_video_duration(input_path)
    if source_duration <= 0:
        raise FFmpegError(f"无法重定时零时长视频：{input_path}")
    output.parent.mkdir(parents=True, exist_ok=True)
    scale = target_duration / source_duration
    duration = f"{target_duration:.6f}"
    fps_filter = f",fps={fps.numerator}/{fps.denominator}" if fps else ""
    vf = (
        f"setpts={scale:.12f}*(PTS-STARTPTS),"
        f"{fps_filter.lstrip(',') + ',' if fps_filter else ''}"
        f"tpad=stop_mode=clone:stop_duration={duration},"
        f"trim=duration={duration},"
        "setpts=PTS-STARTPTS,format=yuv420p"
    )
    _run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(input_path),
            "-vf",
            vf,
            "-t",
            duration,
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "18",
            "-movflags",
            "+faststart",
            str(output),
        ]
    )
    return output


def mux_audio(video: Path, source: Path, output: Path) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    _run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(video),
            "-i",
            str(source),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0?",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-shortest",
            str(output),
        ]
    )
    return output


def duration_for_generation(path: Path) -> int:
    duration = get_video_duration(path)
    return max(4, min(15, math.ceil(duration)))


def parse_ratio(value: str, source_ratio: str) -> str:
    ratio = (value or "auto").strip()
    if ratio == "auto":
        return source_ratio
    if ratio in {"16:9", "9:16", "1:1", "4:3", "3:4"}:
        return ratio
    try:
        parsed = Fraction(ratio.replace(":", "/"))
    except (ValueError, ZeroDivisionError) as exc:
        raise FFmpegError(f"无效输出比例：{value}") from exc
    return f"{parsed.numerator}:{parsed.denominator}"
