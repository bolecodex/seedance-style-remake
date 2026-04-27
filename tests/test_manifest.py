from pathlib import Path

import pytest

from seedance_style_remake.errors import ManifestError
from seedance_style_remake.manifest import MANIFEST_VERSION, Manifest, SegmentEntry


def test_manifest_round_trips(tmp_path: Path):
    path = tmp_path / "manifest.json"
    manifest = Manifest(
        source="/tmp/input.mp4",
        source_ratio="16:9",
        target_ratio="16:9",
        style="水墨国风",
        prompt="prompt",
        segments=[
            SegmentEntry(
                index=0,
                start=0,
                duration=2.1,
                reference_duration=2.1,
                generation_duration=4,
                source_path="segments/000.mp4",
                frame_path="frames/000.jpg",
                reference_path="segments/000.mp4",
            )
        ],
    )

    manifest.save(path)
    loaded = Manifest.load(path)

    assert loaded.style == "水墨国风"
    assert loaded.version == MANIFEST_VERSION
    assert loaded.segments[0].generation_duration == 4
    assert loaded.pending_segments()[0].index == 0


def test_manifest_upgrades_v1(tmp_path: Path):
    path = tmp_path / "manifest.json"
    path.write_text(
        """{
          "version": 1,
          "source": "/tmp/input.mp4",
          "segments": [{
            "index": 0,
            "start": 0,
            "duration": 4,
            "reference_duration": 4,
            "generation_duration": 4,
            "source_path": "segments/000.mp4",
            "frame_path": "frames/000.jpg",
            "reference_path": "segments/000.mp4"
          }]
        }""",
        encoding="utf-8",
    )

    loaded = Manifest.load(path)

    assert loaded.version == MANIFEST_VERSION
    assert loaded.split_strategy == "fixed"
    assert loaded.cut_points == [0, 4]
    assert loaded.repair_round == 0
    assert loaded.repair_history == []


def test_manifest_v2_defaults_repair_fields(tmp_path: Path):
    path = tmp_path / "manifest.json"
    path.write_text(
        """{
          "version": 2,
          "source": "/tmp/input.mp4",
          "segments": []
        }""",
        encoding="utf-8",
    )

    loaded = Manifest.load(path)

    assert loaded.repair_round == 0
    assert loaded.repair_history == []


def test_manifest_rejects_unknown_version(tmp_path: Path):
    path = tmp_path / "manifest.json"
    path.write_text('{"version": 999, "segments": []}', encoding="utf-8")

    with pytest.raises(ManifestError):
        Manifest.load(path)
