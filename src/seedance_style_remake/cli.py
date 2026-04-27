"""Typer CLI for Seedance video style remake."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Optional

import typer

from seedance_style_remake import __version__
from seedance_style_remake.config import load_config
from seedance_style_remake.errors import SeedanceStyleError
from seedance_style_remake.manifest import Manifest
from seedance_style_remake.pipeline import (
    asset_register_job,
    merge_job,
    refresh_status,
    repair_job,
    remake_job,
    split_job,
    summarize_status,
    upload_job,
    verify_job,
)
from seedance_style_remake.styles import list_style_names

app = typer.Typer(
    add_completion=False,
    help=(
        "seedance-style-remake — Seedance 2.0 视频换风格工具\n\n"
        "分割 -> TOS 上传 -> 视频参考重制 -> 拼接 -> 合回原音轨 -> 验证报告"
    ),
)


@app.callback()
def root(
    ctx: typer.Context,
    api_key: str = typer.Option("", "--api-key", help="临时指定 ARK_API_KEY。"),
    base_url: str = typer.Option("", "--base-url", help="临时指定火山方舟 Base URL。"),
    model: str = typer.Option("", "--model", help="临时指定 Seedance 模型或接入点。"),
    resolution: str = typer.Option("", "--resolution", help="临时指定分辨率，例如 720p。"),
    output_json: bool = typer.Option(False, "--json", help="错误信息使用 JSON 输出。"),
) -> None:
    ctx.obj = load_config(
        {
            "api_key": api_key,
            "base_url": base_url,
            "model": model,
            "resolution": resolution,
        }
    )


@app.command()
def version() -> None:
    """显示版本号。"""
    typer.echo(f"seedance-style-remake {__version__}")


@app.command()
def styles() -> None:
    """列出内置画风。"""
    for name in list_style_names():
        typer.echo(name)


@app.command()
def split(
    ctx: typer.Context,
    video: Path = typer.Argument(..., help="输入视频路径。"),
    output: Path = typer.Option(..., "-o", "--output", help="任务输出目录。"),
    style: str = typer.Option("淡彩插画", "--style", help="目标画风，例如 水墨国风、赛博朋克。"),
    prompt: str = typer.Option("", "--prompt", help="补充画风要求。"),
    ratio: str = typer.Option("auto", "--ratio", help="auto、9:16、16:9 等；默认保持源比例。"),
    segment_seconds: int = typer.Option(15, "--segment-seconds", "-s", help="每段最大秒数，范围 2-15。"),
    scene_aware: bool = typer.Option(False, "--scene-aware", help="使用 FFmpeg 场景检测选择分段切点。"),
    scene_threshold: float = typer.Option(0.30, "--scene-threshold", help="场景检测阈值。"),
    max_segment_seconds: int = typer.Option(15, "--max-segment-seconds", help="场景感知分段的每段最长秒数，范围 2-15。"),
    no_upload: bool = typer.Option(False, "--no-upload", help="只生成本地片段和 manifest，不上传 TOS。"),
    keep_audio: bool = typer.Option(True, "--keep-audio/--no-keep-audio", help="merge 时默认合回原音轨。"),
) -> None:
    """分割视频、提取参考帧、按需上传 TOS，并生成 manifest.json。"""
    split_job(
        config=ctx.obj,
        video=video,
        output=output,
        style=style,
        prompt=prompt,
        ratio=ratio,
        segment_seconds=segment_seconds,
        scene_aware=scene_aware,
        scene_threshold=scene_threshold,
        max_segment_seconds=max_segment_seconds,
        no_upload=no_upload,
        keep_audio=keep_audio,
    )


@app.command()
def upload(
    ctx: typer.Context,
    manifest_path: Path = typer.Argument(..., help="manifest.json 路径。"),
    force: bool = typer.Option(False, "--force", help="重新上传已有 TOS URL 的片段；asset:// 不会被覆盖。"),
) -> None:
    """上传 manifest 中尚未上传的本地参考片段。"""
    upload_job(config=ctx.obj, manifest_path=manifest_path, force=force)


@app.command("asset-register")
def asset_register(
    ctx: typer.Context,
    manifest_path: Path = typer.Argument(..., help="manifest.json 路径。"),
    group_name: str = typer.Option("seedance-style-remake", "--group-name", "-g", help="资产组名称。"),
    no_wait: bool = typer.Option(False, "--no-wait", help="注册后不等待资产 Active。"),
) -> None:
    """将 TOS 参考视频注册为私域虚拟人像资产，并写回 asset:// URI。"""
    asset_register_job(
        config=ctx.obj,
        manifest_path=manifest_path,
        group_name=group_name,
        wait=not no_wait,
    )


@app.command()
def remake(
    ctx: typer.Context,
    manifest_path: Path = typer.Argument(..., help="manifest.json 路径。"),
    style: str = typer.Option("", "--style", help="覆盖 manifest 中的目标画风。"),
    prompt: str = typer.Option("", "--prompt", help="覆盖/补充所有段的提示词。"),
    ratio: str = typer.Option("", "--ratio", help="auto、9:16、16:9 等；默认沿用 manifest。"),
    model: str = typer.Option("", "--model", help="临时覆盖 Seedance 模型。"),
    resolution: str = typer.Option("", "--resolution", help="临时覆盖分辨率。"),
    use_image: bool = typer.Option(False, "--use-image", help="强制使用首帧图片参考。"),
    continuity: str = typer.Option("", "--continuity", help="连续性模式：off 或 tail-frame。"),
    return_last_frame: bool = typer.Option(False, "--return-last-frame", help="请求 Seedance 返回尾帧；若无返回则本地抽取。"),
    previous_tail_reference: bool = typer.Option(False, "--previous-tail-reference", help="把上一段生成结果的最后 1-2 秒作为下一段参考。"),
    stop_on_error: bool = typer.Option(False, "--stop-on-error", help="任一片段失败后停止。"),
) -> None:
    """提交或恢复 Seedance 任务，并下载生成片段。"""
    remake_job(
        config=ctx.obj,
        manifest_path=manifest_path,
        style=style,
        prompt=prompt,
        ratio=ratio,
        model=model,
        resolution=resolution,
        use_image=use_image,
        continuity=continuity,
        return_last_frame=return_last_frame,
        previous_tail_reference=previous_tail_reference,
        stop_on_error=stop_on_error,
    )


@app.command()
def merge(
    manifest_path: Path = typer.Argument(..., help="manifest.json 路径。"),
    output: Optional[Path] = typer.Option(None, "-o", "--output", help="输出视频路径，默认 job/final.mp4。"),
    keep_audio: Optional[bool] = typer.Option(None, "--keep-audio/--no-keep-audio", help="是否合回原音轨。"),
) -> None:
    """拼接成功片段，并按需合回原音轨。"""
    merge_job(manifest_path=manifest_path, output=output, keep_audio=keep_audio)


@app.command()
def status(
    ctx: typer.Context,
    manifest_path: Path = typer.Argument(..., help="manifest.json 路径。"),
    refresh: bool = typer.Option(False, "--refresh", help="调用火山方舟刷新远端任务状态。"),
) -> None:
    """查看 manifest 状态和失败原因。"""
    if refresh:
        refresh_status(config=ctx.obj, manifest_path=manifest_path)
    manifest = Manifest.load(manifest_path)
    for line in summarize_status(manifest):
        typer.echo(line)


@app.command()
def verify(
    manifest_path: Path = typer.Argument(..., help="manifest.json 路径。"),
    output: Optional[Path] = typer.Option(None, "-o", "--output", help="HTML 报告输出路径。"),
    continuity_report: bool = typer.Option(False, "--continuity-report", help="增加相邻分段首尾帧连续性对比。"),
    quality_json: Optional[Path] = typer.Option(None, "--quality-json", help="输出结构化质量检测 JSON。"),
    quality_threshold: float = typer.Option(0.32, "--quality-threshold", help="生成边界疑似跳变阈值。"),
    quality_margin: float = typer.Option(0.08, "--quality-margin", help="生成边界相对源片边界的最小超出分数。"),
) -> None:
    """生成源片段与换风格片段的 HTML 对比报告。"""
    verify_job(
        manifest_path=manifest_path,
        output=output,
        continuity_report=continuity_report,
        quality_json=quality_json,
        quality_threshold=quality_threshold,
        quality_margin=quality_margin,
    )


@app.command()
def repair(
    manifest_path: Path = typer.Argument(..., help="manifest.json 路径。"),
    from_segment: int = typer.Option(..., "--from-segment", help="从该片段开始重置，例如 3。"),
    cascade: bool = typer.Option(True, "--cascade/--single", help="级联重置到结尾，或只重置单段。"),
    reason: str = typer.Option("quality repair", "--reason", help="写入 repair_history 的修复原因。"),
    archive: bool = typer.Option(True, "--archive/--no-archive", help="归档旧 remade/aligned/连续性文件。"),
) -> None:
    """将问题片段重置为 pending，保留上传和 asset 引用，便于重新 remake。"""
    repair_job(
        manifest_path=manifest_path,
        from_segment=from_segment,
        cascade=cascade,
        reason=reason,
        archive=archive,
    )


@app.command()
def run(
    ctx: typer.Context,
    video: Path = typer.Argument(..., help="输入视频路径。"),
    output: Path = typer.Option(..., "-o", "--output", help="任务输出目录。"),
    style: str = typer.Option("淡彩插画", "--style", help="目标画风，例如 水墨国风、赛博朋克。"),
    prompt: str = typer.Option("", "--prompt", help="补充画风要求。"),
    ratio: str = typer.Option("auto", "--ratio", help="auto、9:16、16:9 等；默认保持源比例。"),
    segment_seconds: int = typer.Option(15, "--segment-seconds", "-s", help="每段最大秒数，范围 2-15。"),
    scene_aware: bool = typer.Option(False, "--scene-aware", help="使用 FFmpeg 场景检测选择分段切点。"),
    scene_threshold: float = typer.Option(0.30, "--scene-threshold", help="场景检测阈值。"),
    max_segment_seconds: int = typer.Option(15, "--max-segment-seconds", help="场景感知分段的每段最长秒数，范围 2-15。"),
    consistency: str = typer.Option("standard", "--consistency", help="standard 或 high；high 会启用连续性模式。"),
    keep_audio: bool = typer.Option(True, "--keep-audio/--no-keep-audio", help="合回原音轨。"),
    final_output: Optional[Path] = typer.Option(None, "--final-output", help="最终成片路径，默认 job/final.mp4。"),
    no_upload: bool = typer.Option(False, "--no-upload", help="跳过 TOS 上传，使用首帧图片参考。"),
    use_image: bool = typer.Option(False, "--use-image", help="强制使用首帧图片参考。"),
    stop_on_error: bool = typer.Option(False, "--stop-on-error", help="任一片段失败后停止。"),
) -> None:
    """一键执行：split -> upload -> remake -> merge。"""
    manifest_path = split_job(
        config=ctx.obj,
        video=video,
        output=output,
        style=style,
        prompt=prompt,
        ratio=ratio,
        segment_seconds=segment_seconds,
        scene_aware=(scene_aware or consistency == "high"),
        scene_threshold=scene_threshold,
        max_segment_seconds=max_segment_seconds,
        no_upload=True,
        keep_audio=keep_audio,
        consistency=consistency,
    )
    if not no_upload:
        upload_job(config=ctx.obj, manifest_path=manifest_path)
        if consistency == "high":
            asset_register_job(
                config=ctx.obj,
                manifest_path=manifest_path,
                group_name=f"seedance-style-remake-{output.name}",
            )
    remake_job(
        config=ctx.obj,
        manifest_path=manifest_path,
        use_image=(use_image or no_upload),
        continuity="tail-frame" if consistency == "high" else "",
        return_last_frame=(consistency == "high"),
        previous_tail_reference=(consistency == "high"),
        stop_on_error=stop_on_error,
    )
    merge_job(manifest_path=manifest_path, output=final_output, keep_audio=keep_audio)


def _render_error(error: SeedanceStyleError, as_json: bool) -> None:
    if as_json:
        typer.echo(
            json.dumps(
                {"code": error.code, "message": error.message, "request_id": error.request_id},
                ensure_ascii=False,
            ),
            err=True,
        )
        return
    request = f" request_id={error.request_id}" if error.request_id else ""
    typer.echo(f"[{error.code}] {error.message}{request}", err=True)


def main() -> None:
    try:
        app()
    except SeedanceStyleError as exc:
        _render_error(exc, as_json="--json" in sys.argv)
        raise typer.Exit(exc.exit_code) from None


if __name__ == "__main__":
    main()
