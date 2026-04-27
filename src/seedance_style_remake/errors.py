"""Typed errors rendered by the CLI."""

from __future__ import annotations


class SeedanceStyleError(Exception):
    """Base exception with a stable code and CLI exit code."""

    code = "seedance_style_error"
    exit_code = 1

    def __init__(self, message: str, *, request_id: str | None = None, exit_code: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.request_id = request_id
        if exit_code is not None:
            self.exit_code = exit_code


class ConfigError(SeedanceStyleError):
    code = "config_error"


class ManifestError(SeedanceStyleError):
    code = "manifest_error"


class FFmpegError(SeedanceStyleError):
    code = "ffmpeg_error"


class UploadError(SeedanceStyleError):
    code = "upload_error"


class ArkError(SeedanceStyleError):
    code = "ark_error"


class PipelineError(SeedanceStyleError):
    code = "pipeline_error"
