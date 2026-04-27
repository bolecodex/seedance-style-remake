import json
import shutil
import subprocess
from pathlib import Path

import pytest

from seedance_style_remake.ffmpeg import (
    choose_cut_points,
    concat_videos,
    extract_first_frame,
    get_video_duration,
    mux_audio,
    normalize_video_duration,
    split_video,
)
from seedance_style_remake.manifest import Manifest, SegmentEntry
from seedance_style_remake.pipeline import verify_job


pytestmark = pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"),
    reason="ffmpeg/ffprobe not installed",
)


def _make_video(path: Path) -> None:
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=320x180:rate=24",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=1000:sample_rate=44100",
            "-t",
            "3",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            str(path),
        ],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def test_ffmpeg_split_frame_concat_and_mux(tmp_path: Path):
    source = tmp_path / "source.mp4"
    _make_video(source)

    segments = split_video(source, tmp_path / "segments", 2)
    frame = extract_first_frame(segments[0], tmp_path / "frames" / "000.jpg")
    merged = concat_videos(segments, tmp_path / "merged.mp4")
    muxed = mux_audio(merged, source, tmp_path / "muxed.mp4")

    assert len(segments) == 2
    assert frame.exists()
    assert merged.exists()
    assert muxed.exists()


def test_normalize_video_duration_retims_segment(tmp_path: Path):
    source = tmp_path / "source.mp4"
    _make_video(source)

    normalized = normalize_video_duration(source, tmp_path / "normalized.mp4", 1.5)

    assert normalized.exists()
    assert abs(get_video_duration(normalized) - 1.5) < 0.08


def test_choose_cut_points_prefers_scene_before_limit():
    cuts = choose_cut_points(
        67.0,
        [14.52, 31.36, 45.6, 60.24],
        max_segment_seconds=15,
    )

    assert cuts == [0.0, 14.52, 28.84, 43.84, 58.84, 67.0] or all(
        cuts[idx + 1] - cuts[idx] <= 15.001 for idx in range(len(cuts) - 1)
    )
    assert cuts[1] == 14.52


def test_verify_writes_quality_json(tmp_path: Path):
    segments_dir = tmp_path / "segments"
    remade_dir = tmp_path / "remade"
    segments_dir.mkdir()
    remade_dir.mkdir()
    for idx in range(2):
        _make_video(segments_dir / f"{idx:03d}.mp4")
        shutil.copyfile(segments_dir / f"{idx:03d}.mp4", remade_dir / f"{idx:03d}.mp4")
    manifest_path = tmp_path / "manifest.json"
    Manifest(
        source="/tmp/input.mp4",
        segments=[
            SegmentEntry(
                index=idx,
                start=idx * 3,
                duration=3,
                reference_duration=3,
                generation_duration=4,
                source_path=f"segments/{idx:03d}.mp4",
                frame_path=f"frames/{idx:03d}.jpg",
                reference_path=f"segments/{idx:03d}.mp4",
                remade_path=f"remade/{idx:03d}.mp4",
                status="succeeded",
            )
            for idx in range(2)
        ],
    ).save(manifest_path)

    quality_json = tmp_path / "quality.json"
    verify_job(
        manifest_path=manifest_path,
        output=tmp_path / "report.html",
        continuity_report=True,
        quality_json=quality_json,
    )

    payload = json.loads(quality_json.read_text(encoding="utf-8"))
    assert payload["summary"]["boundaries"] == 1
    assert "source_delta" in payload["boundaries"][0]
    assert "remade_delta" in payload["boundaries"][0]
