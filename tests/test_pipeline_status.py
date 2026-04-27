from pathlib import Path

from seedance_style_remake.manifest import Manifest, SegmentEntry
from seedance_style_remake.pipeline import summarize_status


def test_summarize_status_includes_counts(tmp_path: Path):
    manifest = Manifest(
        source="/tmp/input.mp4",
        style="赛博朋克",
        source_ratio="16:9",
        target_ratio="16:9",
        segments=[
            SegmentEntry(
                index=0,
                start=0,
                duration=4,
                reference_duration=4,
                generation_duration=4,
                source_path="segments/000.mp4",
                frame_path="frames/000.jpg",
                reference_path="segments/000.mp4",
                status="succeeded",
            ),
            SegmentEntry(
                index=1,
                start=4,
                duration=4,
                reference_duration=4,
                generation_duration=4,
                source_path="segments/001.mp4",
                frame_path="frames/001.jpg",
                reference_path="segments/001.mp4",
                status="failed",
                error="boom",
            ),
        ],
    )

    lines = summarize_status(manifest)

    assert "画风：赛博朋克" in lines
    assert any("成功 1/2" in line for line in lines)
    assert any("boom" in line for line in lines)
