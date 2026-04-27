from pathlib import Path

from typer.testing import CliRunner

from seedance_style_remake.cli import app
from seedance_style_remake.manifest import Manifest, SegmentEntry


runner = CliRunner()


def test_version_command_does_not_require_api_key(monkeypatch):
    monkeypatch.delenv("ARK_API_KEY", raising=False)

    result = runner.invoke(app, ["version"])

    assert result.exit_code == 0
    assert "seedance-style-remake" in result.stdout


def test_status_reads_local_manifest_without_api_key(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("ARK_API_KEY", raising=False)
    path = tmp_path / "manifest.json"
    Manifest(
        source="/tmp/input.mp4",
        style="油画",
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
            )
        ],
    ).save(path)

    result = runner.invoke(app, ["status", str(path)])

    assert result.exit_code == 0
    assert "画风：油画" in result.stdout


def test_remake_accepts_continuity_flags(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("ARK_API_KEY", raising=False)
    path = tmp_path / "missing.json"

    result = runner.invoke(
        app,
        [
            "remake",
            str(path),
            "--continuity",
            "tail-frame",
            "--return-last-frame",
            "--previous-tail-reference",
        ],
    )

    assert result.exit_code != 0


def test_missing_input_file_is_reported(tmp_path: Path):
    result = runner.invoke(
        app,
        ["split", str(tmp_path / "missing.mp4"), "-o", str(tmp_path / "job"), "--no-upload"],
    )

    assert result.exit_code != 0
    assert isinstance(result.exception, Exception)


def test_verify_accepts_quality_json_option(tmp_path: Path, monkeypatch):
    calls = {}

    def fake_verify_job(**kwargs):
        calls.update(kwargs)
        return tmp_path / "report.html"

    monkeypatch.setattr("seedance_style_remake.cli.verify_job", fake_verify_job)

    result = runner.invoke(
        app,
        [
            "verify",
            str(tmp_path / "manifest.json"),
            "--continuity-report",
            "--quality-json",
            str(tmp_path / "quality.json"),
        ],
    )

    assert result.exit_code == 0
    assert calls["continuity_report"] is True
    assert calls["quality_json"] == tmp_path / "quality.json"


def test_repair_command_passes_options(tmp_path: Path, monkeypatch):
    calls = {}

    def fake_repair_job(**kwargs):
        calls.update(kwargs)

    monkeypatch.setattr("seedance_style_remake.cli.repair_job", fake_repair_job)

    result = runner.invoke(
        app,
        [
            "repair",
            str(tmp_path / "manifest.json"),
            "--from-segment",
            "3",
            "--reason",
            "boundary drift",
        ],
    )

    assert result.exit_code == 0
    assert calls["from_segment"] == 3
    assert calls["cascade"] is True
    assert calls["reason"] == "boundary drift"
