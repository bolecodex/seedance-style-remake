"""Manifest contract shared by split, upload, remake, merge, and status."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

from seedance_style_remake.errors import ManifestError

MANIFEST_VERSION = 2


@dataclass
class SegmentEntry:
    index: int
    start: float
    duration: float
    reference_duration: float
    generation_duration: int
    source_path: str
    frame_path: str
    reference_path: str
    reference_uri: str | None = None
    source_first_frame_path: str | None = None
    source_last_frame_path: str | None = None
    generated_tail_frame_url: str | None = None
    generated_tail_frame_path: str | None = None
    previous_tail_frame_uri: str | None = None
    previous_tail_reference_path: str | None = None
    previous_tail_reference_uri: str | None = None
    continuity_score: float | None = None
    scene_cut: bool = False
    task_id: str | None = None
    generated_url: str | None = None
    remade_path: str | None = None
    status: str = "pending"
    attempts: int = 0
    error: str | None = None


@dataclass
class Manifest:
    version: int = MANIFEST_VERSION
    source: str = ""
    source_ratio: str = "auto"
    target_ratio: str = "auto"
    style: str = "淡彩插画"
    prompt: str = ""
    model: str = "doubao-seedance-2-0-260128"
    resolution: str = "720p"
    segment_seconds: int = 15
    split_strategy: str = "fixed"
    scene_threshold: float | None = None
    max_segment_seconds: int = 15
    cut_points: list[float] = field(default_factory=list)
    consistency: str = "standard"
    continuity: str = "off"
    repair_round: int = 0
    repair_history: list[dict[str, Any]] = field(default_factory=list)
    keep_audio: bool = True
    segments: list[SegmentEntry] = field(default_factory=list)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)

    @classmethod
    def load(cls, path: Path) -> "Manifest":
        if not path.exists():
            raise ManifestError(f"Manifest 不存在：{path}")
        try:
            raw: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ManifestError(f"Manifest JSON 无效：{exc}") from exc
        version = int(raw.get("version", 0))
        if version not in (1, MANIFEST_VERSION):
            raise ManifestError(f"不支持的 manifest 版本：{version}")
        segment_fields = {item.name for item in fields(SegmentEntry)}
        segments = [
            SegmentEntry(**{key: value for key, value in item.items() if key in segment_fields})
            for item in raw.pop("segments", [])
        ]
        manifest_fields = {item.name for item in fields(cls)}
        raw = {key: value for key, value in raw.items() if key in manifest_fields}
        if version == 1:
            raw["version"] = MANIFEST_VERSION
            raw.setdefault("split_strategy", "fixed")
            raw.setdefault("max_segment_seconds", raw.get("segment_seconds", 15))
            raw.setdefault("cut_points", [seg.start for seg in segments] + ([segments[-1].start + segments[-1].duration] if segments else []))
            raw.setdefault("consistency", "standard")
            raw.setdefault("continuity", "off")
            raw.setdefault("repair_round", 0)
            raw.setdefault("repair_history", [])
        return cls(**raw, segments=segments)

    def succeeded_segments(self) -> list[SegmentEntry]:
        return [seg for seg in self.segments if seg.status == "succeeded"]

    def pending_segments(self) -> list[SegmentEntry]:
        return [seg for seg in self.segments if seg.status in ("pending", "failed", "running")]
