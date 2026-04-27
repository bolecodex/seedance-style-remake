from pathlib import Path

from seedance_style_remake.manifest import Manifest, SegmentEntry
from seedance_style_remake.pipeline import classify_quality_boundary, repair_job


def _segment(index: int) -> SegmentEntry:
    return SegmentEntry(
        index=index,
        start=float(index * 4),
        duration=4,
        reference_duration=4,
        generation_duration=4,
        source_path=f"segments/{index:03d}.mp4",
        frame_path=f"frames/{index:03d}.jpg",
        reference_path=f"segments/{index:03d}.mp4",
        reference_uri=f"asset://asset-{index}",
        generated_tail_frame_path=f"continuity/tail_frames/{index:03d}.jpg",
        previous_tail_reference_path=f"continuity/tail_clips/{index:03d}_tail.mp4" if index else None,
        previous_tail_reference_uri=f"https://example.com/{index}_tail.mp4" if index else None,
        continuity_score=0.4,
        task_id=f"task-{index}",
        generated_url=f"https://example.com/{index}.mp4",
        remade_path=f"remade/{index:03d}.mp4",
        status="succeeded",
    )


def test_classify_quality_boundary_uses_source_delta_margin():
    assert classify_quality_boundary(0.12, 0.35, threshold=0.32, margin=0.08) == (
        True,
        "generated_boundary_exceeds_source",
    )
    assert classify_quality_boundary(0.31, 0.35, threshold=0.32, margin=0.08) == (
        False,
        "source_boundary_also_changes",
    )
    assert classify_quality_boundary(0.10, 0.20, threshold=0.32, margin=0.08) == (
        False,
        "remade_score_below_threshold",
    )


def test_repair_job_cascade_preserves_assets_and_archives_outputs(tmp_path: Path):
    manifest_path = tmp_path / "manifest.json"
    manifest = Manifest(source="/tmp/input.mp4", segments=[_segment(idx) for idx in range(4)])
    manifest.save(manifest_path)
    for seg in manifest.segments:
        for rel in [seg.remade_path, seg.generated_tail_frame_path, seg.previous_tail_reference_path]:
            if not rel:
                continue
            path = tmp_path / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("old", encoding="utf-8")
        aligned = tmp_path / "aligned" / f"{seg.index:03d}.mp4"
        aligned.parent.mkdir(parents=True, exist_ok=True)
        aligned.write_text("old aligned", encoding="utf-8")

    repair_job(manifest_path=manifest_path, from_segment=2, cascade=True, reason="bad boundary")
    loaded = Manifest.load(manifest_path)

    assert loaded.repair_round == 1
    assert loaded.repair_history[0]["segments"] == [2, 3]
    assert loaded.segments[1].status == "succeeded"
    assert loaded.segments[2].status == "pending"
    assert loaded.segments[2].reference_uri == "asset://asset-2"
    assert loaded.segments[2].task_id is None
    assert loaded.segments[2].remade_path is None
    assert loaded.segments[2].previous_tail_reference_uri is None
    assert (tmp_path / "repairs" / "round_01" / "remade" / "002.mp4").exists()
    assert (tmp_path / "repairs" / "round_01" / "aligned" / "002.mp4").exists()
