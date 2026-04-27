"""Composable pipeline operations used by the Typer CLI."""

from __future__ import annotations

import html
import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

import typer

from seedance_style_remake.config import AppConfig
from seedance_style_remake.errors import ManifestError, PipelineError, UploadError
from seedance_style_remake.assets import AssetsClient
from seedance_style_remake.ffmpeg import (
    choose_cut_points,
    compare_image_signatures,
    concat_videos,
    detect_scene_changes,
    duration_for_generation,
    extract_first_frame,
    extract_last_frame,
    extract_multi_frames,
    extract_tail_clip,
    get_video_duration,
    get_video_fps,
    get_video_ratio,
    image_signature,
    image_to_data_url,
    mux_audio,
    normalize_video_duration,
    parse_ratio,
    split_video,
)
from seedance_style_remake.manifest import Manifest, SegmentEntry
from seedance_style_remake.seedance import (
    SeedanceClient,
    VideoGenerateRequest,
    download_file,
    normalize_status,
    poll_task,
)
from seedance_style_remake.styles import build_prompt
from seedance_style_remake.tos_upload import TOSConfig, upload_file


def _relative(path: Path, base: Path) -> str:
    return str(path.resolve().relative_to(base.resolve()))


def _client(config: AppConfig) -> SeedanceClient:
    if not config.api_key:
        raise PipelineError("缺少 ARK_API_KEY。提交 Seedance 任务前请先配置环境变量或 .env。")
    return SeedanceClient(
        api_key=config.api_key,
        base_url=config.base_url,
        submit_endpoint=config.submit_endpoint,
        status_endpoint_template=config.status_endpoint_template,
        timeout_s=config.request_timeout_s,
    )


def _tos_config(config: AppConfig) -> TOSConfig:
    if not config.tos_available:
        raise UploadError("视频参考模式需要 TOS：请配置 VOLC_ACCESSKEY、VOLC_SECRETKEY、TOS_BUCKET。")
    return TOSConfig(
        access_key=config.tos_access_key,
        secret_key=config.tos_secret_key,
        bucket=config.tos_bucket,
        endpoint=config.tos_endpoint,
        region=config.tos_region,
    )


def _segment_prompt(manifest: Manifest, index: int, job_dir: Path) -> str:
    prompt_file = job_dir / "prompts" / f"{index:03d}.txt"
    if prompt_file.exists():
        custom = prompt_file.read_text(encoding="utf-8").strip()
        if custom:
            return custom
    return manifest.prompt


def _continuity_prompt(base_prompt: str, *, has_previous_reference: bool) -> str:
    style_bible = (
        "全片使用同一套动漫风格设定：角色线稿粗细、肤色处理、服装色块、"
        "头发高光、场景材质、阴影层级、色彩饱和度和镜头颗粒保持一致。"
        "不要在分段之间改变人物年龄、五官比例、服装颜色、场景时代感或光照体系。"
    )
    continuity = (
        "本段必须延续上一段结尾的角色身份、服装、场景材质、线稿风格、色彩体系和镜头氛围；"
        "如果提供了上一段尾部参考视频，请把它作为本段开头的视觉锚点。"
        if has_previous_reference
        else "本段建立全片统一的角色、场景和动漫渲染基准，后续分段必须延续该基准。"
    )
    return "\n".join([base_prompt, style_bible, continuity])


def split_job(
    *,
    config: AppConfig,
    video: Path,
    output: Path,
    style: str,
    prompt: str,
    ratio: str,
    segment_seconds: int,
    scene_aware: bool = False,
    scene_threshold: float = 0.30,
    max_segment_seconds: int = 15,
    no_upload: bool = False,
    keep_audio: bool = True,
    consistency: str = "standard",
) -> Path:
    if not video.exists():
        raise PipelineError(f"输入视频不存在：{video}")
    style_name, full_prompt = build_prompt(style, prompt)
    output.mkdir(parents=True, exist_ok=True)
    segments_dir = output / "segments"
    frames_dir = output / "frames"
    (output / "remade").mkdir(parents=True, exist_ok=True)
    (output / "prompts").mkdir(parents=True, exist_ok=True)

    source_ratio = get_video_ratio(video)
    target_ratio = parse_ratio(ratio, source_ratio)
    typer.echo(f"源视频比例：{source_ratio}，输出比例：{target_ratio}")
    cut_points: list[float] | None = None
    scene_times: list[float] = []
    effective_segment_seconds = max_segment_seconds if scene_aware else segment_seconds
    if consistency == "high" and scene_aware and effective_segment_seconds > 13:
        effective_segment_seconds = 13
        typer.echo("一致性模式：为上一段尾部参考预留时长预算，单段上限自动调整为 13s。")
    if scene_aware:
        scene_times = detect_scene_changes(video, threshold=scene_threshold)
        cut_points = choose_cut_points(
            get_video_duration(video),
            scene_times,
            max_segment_seconds=effective_segment_seconds,
        )
        typer.echo(f"场景感知分段：检测到 {len(scene_times)} 个候选转场，生成 {len(cut_points) - 1} 段")
    typer.echo(f"开始分段：每段最长 {effective_segment_seconds}s")
    segment_paths = split_video(video, segments_dir, effective_segment_seconds, cut_points=cut_points)
    typer.echo(f"已生成 {len(segment_paths)} 个参考片段")

    entries: list[SegmentEntry] = []
    for idx, segment in enumerate(segment_paths):
        frame = frames_dir / f"{idx:03d}.jpg"
        last_frame = frames_dir / f"{idx:03d}_last.jpg"
        extract_first_frame(segment, frame)
        extract_last_frame(segment, last_frame)
        duration = get_video_duration(segment)
        start = cut_points[idx] if cut_points else idx * segment_seconds
        end = (cut_points[idx + 1] if cut_points else start + duration)
        scene_cut = bool(scene_aware and idx + 1 < len(segment_paths) and any(abs(end - item) < 0.25 for item in scene_times))
        entries.append(
            SegmentEntry(
                index=idx,
                start=start,
                duration=duration,
                reference_duration=duration,
                generation_duration=duration_for_generation(segment),
                source_path=_relative(segment, output),
                frame_path=_relative(frame, output),
                reference_path=_relative(segment, output),
                source_first_frame_path=_relative(frame, output),
                source_last_frame_path=_relative(last_frame, output),
                scene_cut=scene_cut,
            )
        )

    manifest = Manifest(
        source=str(video.resolve()),
        source_ratio=source_ratio,
        target_ratio=target_ratio,
        style=style_name,
        prompt=full_prompt,
        model=config.model,
        resolution=config.resolution,
        segment_seconds=segment_seconds,
        split_strategy="scene-aware" if scene_aware else "fixed",
        scene_threshold=scene_threshold if scene_aware else None,
        max_segment_seconds=effective_segment_seconds,
        cut_points=cut_points or [seg.start for seg in entries] + ([entries[-1].start + entries[-1].duration] if entries else []),
        consistency=consistency,
        continuity="tail-frame" if consistency == "high" else "off",
        keep_audio=keep_audio,
        segments=entries,
    )
    manifest_path = output / "manifest.json"
    manifest.save(manifest_path)
    typer.echo(f"Manifest 已保存：{manifest_path}")

    if not no_upload:
        if config.tos_available:
            upload_job(config=config, manifest_path=manifest_path)
        else:
            typer.echo("Warning: TOS 未配置，已跳过上传；remake 会回退到首帧图片参考。", err=True)
    return manifest_path


def upload_job(*, config: AppConfig, manifest_path: Path, force: bool = False) -> None:
    manifest = Manifest.load(manifest_path)
    job_dir = manifest_path.parent
    tos_cfg = _tos_config(config)
    changed = False
    for seg in manifest.segments:
        if seg.reference_uri and not force:
            continue
        if seg.reference_uri and seg.reference_uri.startswith("asset://"):
            continue
        reference = job_dir / seg.reference_path
        uri = upload_file(reference, prefix="seedance-style-remake/segments", config=tos_cfg)
        seg.reference_uri = uri
        seg.error = None
        changed = True
        typer.echo(f"[{seg.index:03d}] 已上传：{uri}")
        manifest.save(manifest_path)
    if not changed:
        typer.echo("没有需要上传的片段。")


def asset_register_job(
    *,
    config: AppConfig,
    manifest_path: Path,
    group_name: str,
    wait: bool = True,
    reset_failed: bool = True,
) -> None:
    manifest = Manifest.load(manifest_path)
    client = AssetsClient(config.tos_access_key, config.tos_secret_key, config.tos_region)

    groups = client.list_asset_groups()
    group_id = ""
    for group in groups:
        if group.get("Name") == group_name:
            group_id = str(group["Id"])
            typer.echo(f"已有 AssetGroup：{group_id}")
            break
    if not group_id:
        group_id = client.create_asset_group(group_name, description="seedance-style-remake trusted video references")
        typer.echo(f"已创建 AssetGroup：{group_id}")

    changed = False
    for seg in manifest.segments:
        if not seg.reference_uri:
            typer.echo(f"[{seg.index:03d}] 跳过：没有参考视频 URL，请先 upload。")
            continue
        if seg.reference_uri.startswith("asset://"):
            typer.echo(f"[{seg.index:03d}] 已是资产 URI：{seg.reference_uri}")
            continue
        typer.echo(f"[{seg.index:03d}] 注册资产：{seg.reference_uri}")
        asset_id = client.create_asset(
            group_id,
            seg.reference_uri,
            asset_type="Video",
            name=f"{Path(manifest.source).stem}-{seg.index:03d}",
        )
        if wait:
            typer.echo(f"[{seg.index:03d}] asset_id={asset_id}，等待 Active...")
            client.wait_asset_active(asset_id)
        seg.reference_uri = f"asset://{asset_id}"
        seg.task_id = None
        seg.generated_url = None
        seg.remade_path = None
        if reset_failed and seg.status == "failed":
            seg.status = "pending"
            seg.error = None
        changed = True
        manifest.save(manifest_path)
        typer.echo(f"[{seg.index:03d}] OK：{seg.reference_uri}")

    if changed:
        manifest.save(manifest_path)
        typer.echo(f"Manifest 已更新：{manifest_path}")
    else:
        typer.echo("Manifest 无需更新。")


def remake_job(
    *,
    config: AppConfig,
    manifest_path: Path,
    style: str = "",
    prompt: str = "",
    ratio: str = "",
    model: str = "",
    resolution: str = "",
    use_image: bool = False,
    continuity: str = "",
    return_last_frame: bool = False,
    previous_tail_reference: bool = False,
    stop_on_error: bool = False,
) -> None:
    manifest = Manifest.load(manifest_path)
    job_dir = manifest_path.parent
    if style or prompt:
        style_name, full_prompt = build_prompt(style or manifest.style, prompt)
        manifest.style = style_name
        manifest.prompt = full_prompt
    if ratio:
        manifest.target_ratio = parse_ratio(ratio, manifest.source_ratio)
    if model:
        manifest.model = model
    if resolution:
        manifest.resolution = resolution
    if continuity:
        manifest.continuity = continuity
    if previous_tail_reference:
        manifest.continuity = "tail-frame"
    manifest.save(manifest_path)

    pending = manifest.pending_segments()
    if not pending:
        typer.echo("没有待处理片段。")
        return

    client = _client(config)
    ref_mode = "image" if use_image else "video"
    if not use_image and not any(seg.reference_uri for seg in pending):
        ref_mode = "image"
        typer.echo("Warning: manifest 中没有参考视频 URL，回退到首帧图片参考，动态保真会下降。", err=True)
    typer.echo(
        f"开始重制 {len(pending)} 个片段：style={manifest.style}, ratio={manifest.target_ratio}, ref={ref_mode}"
    )

    for seg in pending:
        typer.echo(f"\n── 片段 {seg.index:03d} ──")
        try:
            _remake_segment(
                client=client,
                config=config,
                manifest=manifest,
                manifest_path=manifest_path,
                job_dir=job_dir,
                seg=seg,
                use_image=(use_image or ref_mode == "image" or not seg.reference_uri),
                return_last_frame=return_last_frame,
                previous_tail_reference=previous_tail_reference or manifest.continuity == "tail-frame",
            )
        except Exception as exc:
            seg.status = "failed"
            seg.error = str(exc)
            manifest.save(manifest_path)
            typer.echo(f"[FAIL] {exc}", err=True)
            if stop_on_error:
                raise

    succeeded = len(manifest.succeeded_segments())
    typer.echo(f"\n重制完成：{succeeded}/{len(manifest.segments)} 成功")


def _remake_segment(
    *,
    client: SeedanceClient,
    config: AppConfig,
    manifest: Manifest,
    manifest_path: Path,
    job_dir: Path,
    seg: SegmentEntry,
    use_image: bool,
    return_last_frame: bool,
    previous_tail_reference: bool,
) -> None:
    if seg.task_id:
        status = client.status(seg.task_id)
        normalized = normalize_status(status.status)
        if normalized == "succeeded" and status.file_url:
            _save_generated_segment(status.file_url, job_dir, seg, config.request_timeout_s, last_frame_url=status.last_frame_url)
            manifest.save(manifest_path)
            typer.echo(f"已恢复完成任务：{seg.task_id}")
            return
        if normalized == "running":
            typer.echo(f"恢复轮询已有任务：{seg.task_id}")
            result = poll_task(
                client.status,
                seg.task_id,
                interval_s=config.poll_interval_s,
                max_wait_s=config.poll_max_wait_s,
                on_update=lambda resp, state: typer.echo(f"轮询：{resp.status} -> {state}"),
            )
            _handle_polled_result(result, job_dir, seg, config.request_timeout_s)
            manifest.save(manifest_path)
            return
        seg.task_id = None

    previous_uri = ""
    first_frame_url = None
    if previous_tail_reference and not use_image and seg.index > 0:
        previous_uri = _prepare_previous_tail_reference(
            config=config,
            manifest=manifest,
            manifest_path=manifest_path,
            job_dir=job_dir,
            seg=seg,
        )
        if not previous_uri and seg.previous_tail_frame_uri:
            first_frame_url = seg.previous_tail_frame_uri

    prompt = _continuity_prompt(
        _segment_prompt(manifest, seg.index, job_dir),
        has_previous_reference=bool(previous_uri),
    ) if manifest.continuity == "tail-frame" else _segment_prompt(manifest, seg.index, job_dir)
    if use_image:
        frame_path = job_dir / seg.frame_path
        req = VideoGenerateRequest(
            model=manifest.model,
            prompt=prompt,
            ratio=manifest.target_ratio,
            duration=seg.generation_duration,
            resolution=manifest.resolution,
            images=[image_to_data_url(frame_path)],
            return_last_frame=return_last_frame,
        )
        typer.echo("参考模式：首帧图片")
    else:
        video_urls = [url for url in [previous_uri, seg.reference_uri] if url]
        req = VideoGenerateRequest(
            model=manifest.model,
            prompt=prompt,
            ratio=manifest.target_ratio,
            duration=seg.generation_duration,
            resolution=manifest.resolution,
            video_urls=video_urls,
            first_frame_url=first_frame_url,
            return_last_frame=return_last_frame,
        )
        typer.echo(f"参考视频：{', '.join(video_urls)}")
        if first_frame_url:
            typer.echo(f"首帧锚点：{first_frame_url}")

    try:
        submitted = client.submit(req)
    except Exception as exc:
        message = str(exc)
        if first_frame_url and ("first/last frame" in message or "cannot be mixed" in message):
            typer.echo("Warning: 当前模型不支持首帧锚点与视频参考混用，改用视频参考继续。", err=True)
            req.first_frame_url = None
            submitted = client.submit(req)
        elif return_last_frame and "return_last_frame" in message:
            typer.echo("Warning: 当前模型不支持 return_last_frame，改用本地尾帧抽取。", err=True)
            req.return_last_frame = False
            submitted = client.submit(req)
        else:
            raise
    seg.task_id = submitted.task_id
    seg.status = "running"
    seg.attempts += 1
    seg.error = None
    manifest.save(manifest_path)
    typer.echo(f"已提交 task_id={submitted.task_id}")
    result = poll_task(
        client.status,
        submitted.task_id,
        interval_s=config.poll_interval_s,
        max_wait_s=config.poll_max_wait_s,
        on_update=lambda resp, state: typer.echo(f"轮询：{resp.status} -> {state}"),
    )
    _handle_polled_result(result, job_dir, seg, config.request_timeout_s)
    manifest.save(manifest_path)


def _handle_polled_result(result, job_dir: Path, seg: SegmentEntry, timeout_s: int) -> None:
    normalized = normalize_status(result.status)
    if normalized != "succeeded" or not result.file_url:
        reason = result.fail_reason or result.status
        if "real person" in reason.lower() or "human" in reason.lower() or "人像" in reason:
            reason = f"{reason}。含真人素材时请完成官方授权素材流程，使用 asset://<asset_id> 后重试。"
        raise PipelineError(f"生成失败：{reason}")
    _save_generated_segment(result.file_url, job_dir, seg, timeout_s, last_frame_url=result.last_frame_url)


def _save_generated_segment(file_url: str, job_dir: Path, seg: SegmentEntry, timeout_s: int, *, last_frame_url: str | None = None) -> None:
    output = job_dir / "remade" / f"{seg.index:03d}.mp4"
    download_file(file_url, output, timeout_s=timeout_s)
    tail_frame = job_dir / "continuity" / "tail_frames" / f"{seg.index:03d}.jpg"
    if last_frame_url:
        download_file(last_frame_url, tail_frame, timeout_s=timeout_s)
    else:
        extract_last_frame(output, tail_frame)
    seg.generated_url = file_url
    seg.generated_tail_frame_url = last_frame_url
    seg.generated_tail_frame_path = _relative(tail_frame, job_dir)
    seg.remade_path = _relative(output, job_dir)
    seg.status = "succeeded"
    seg.error = None
    typer.echo(f"[OK] 已保存：{seg.remade_path}")


def _prepare_previous_tail_reference(
    *,
    config: AppConfig,
    manifest: Manifest,
    manifest_path: Path,
    job_dir: Path,
    seg: SegmentEntry,
) -> str:
    if seg.previous_tail_reference_uri:
        return seg.previous_tail_reference_uri
    previous = next((item for item in manifest.segments if item.index == seg.index - 1), None)
    if not previous or not previous.remade_path:
        return ""
    if not config.tos_available:
        typer.echo("Warning: TOS 未配置，无法上传上一段尾部参考。", err=True)
        return ""
    if not seg.previous_tail_frame_uri and previous.generated_tail_frame_path:
        tail_frame = job_dir / previous.generated_tail_frame_path
        if tail_frame.exists():
            seg.previous_tail_frame_uri = upload_file(
                tail_frame,
                prefix="seedance-style-remake/continuity",
                config=_tos_config(config),
            )

    budget = 14.8 - float(seg.reference_duration)
    if budget < 0.75:
        manifest.save(manifest_path)
        typer.echo("上一段尾部参考：当前片段接近 15s 上限，改用上一段尾帧锚点。")
        return ""

    tail_seconds = max(0.75, min(2.0, budget))
    tail_path = job_dir / "continuity" / "tail_clips" / f"{previous.index:03d}_tail.mp4"
    extract_tail_clip(job_dir / previous.remade_path, tail_path, seconds=tail_seconds)
    uri = upload_file(tail_path, prefix="seedance-style-remake/continuity", config=_tos_config(config))
    seg.previous_tail_reference_path = _relative(tail_path, job_dir)
    seg.previous_tail_reference_uri = uri
    if not seg.previous_tail_frame_uri and previous.generated_tail_frame_url:
        seg.previous_tail_frame_uri = previous.generated_tail_frame_url
    manifest.save(manifest_path)
    typer.echo(f"上一段尾部参考：{uri} ({tail_seconds:.2f}s)")
    return uri


def refresh_status(*, config: AppConfig, manifest_path: Path) -> None:
    manifest = Manifest.load(manifest_path)
    client = _client(config)
    for seg in manifest.segments:
        if not seg.task_id or seg.status == "succeeded":
            continue
        try:
            status = client.status(seg.task_id)
        except Exception as exc:
            seg.error = str(exc)
            continue
        normalized = normalize_status(status.status)
        if normalized == "succeeded" and status.file_url:
            seg.generated_url = status.file_url
            _save_generated_segment(status.file_url, manifest_path.parent, seg, config.request_timeout_s, last_frame_url=status.last_frame_url)
            seg.status = "succeeded"
            seg.error = None
        elif normalized == "failed":
            seg.status = "failed"
            seg.error = status.fail_reason or status.status
        else:
            seg.status = "running"
            seg.error = None
    manifest.save(manifest_path)


def summarize_status(manifest: Manifest) -> list[str]:
    total = len(manifest.segments)
    succeeded = len(manifest.succeeded_segments())
    failed = sum(1 for seg in manifest.segments if seg.status == "failed")
    running = sum(1 for seg in manifest.segments if seg.status == "running")
    pending = total - succeeded - failed - running
    lines = [
        f"源视频：{manifest.source}",
        f"画风：{manifest.style}",
        f"比例：{manifest.source_ratio} -> {manifest.target_ratio}",
        f"进度：成功 {succeeded}/{total}，运行中 {running}，待处理 {pending}，失败 {failed}",
    ]
    for seg in manifest.segments:
        error = f" | {seg.error}" if seg.error else ""
        lines.append(f"[{seg.index:03d}] {seg.status} task={seg.task_id or '-'}{error}")
    return lines


def merge_job(*, manifest_path: Path, output: Path | None, keep_audio: bool | None) -> Path:
    manifest = Manifest.load(manifest_path)
    job_dir = manifest_path.parent
    succeeded = manifest.succeeded_segments()
    if len(succeeded) != len(manifest.segments):
        raise ManifestError("仍有片段未成功，不能拼接。请先运行 status 或 remake。")
    aligned_dir = job_dir / "aligned"
    paths: list[Path] = []
    source = Path(manifest.source)
    source_fps = get_video_fps(source) if source.exists() else None
    for seg in sorted(succeeded, key=lambda item: item.index):
        if not seg.remade_path:
            continue
        remade = job_dir / seg.remade_path
        aligned = aligned_dir / f"{seg.index:03d}.mp4"
        target_duration = seg.duration
        if source_fps:
            fps_float = float(source_fps)
            start_frame = round(seg.start * fps_float)
            end_frame = round((seg.start + seg.duration) * fps_float)
            target_duration = max(1, end_frame - start_frame) / fps_float
        normalize_video_duration(remade, aligned, target_duration, fps=source_fps)
        paths.append(aligned)
    typer.echo(f"已按原片分段时长对齐 {len(paths)} 个重制片段")
    final = output or (job_dir / "final.mp4")
    concat_videos(paths, final)
    use_audio = manifest.keep_audio if keep_audio is None else keep_audio
    if use_audio and Path(manifest.source).exists():
        muxed = final.with_name(final.stem + "_audio" + final.suffix)
        mux_audio(final, Path(manifest.source), muxed)
        muxed.replace(final)
        typer.echo("已合回原始音轨")
    typer.echo(f"成片已保存：{final}")
    return final


def repair_job(
    *,
    manifest_path: Path,
    from_segment: int,
    cascade: bool = True,
    reason: str = "quality repair",
    archive: bool = True,
) -> None:
    manifest = Manifest.load(manifest_path)
    job_dir = manifest_path.parent
    if from_segment < 0 or from_segment >= len(manifest.segments):
        raise ManifestError(f"from_segment 超出范围：{from_segment}")
    affected = [seg for seg in manifest.segments if seg.index >= from_segment] if cascade else [
        seg for seg in manifest.segments if seg.index == from_segment
    ]
    if not affected:
        raise ManifestError(f"没有可修复片段：{from_segment}")

    round_no = manifest.repair_round + 1
    archive_dir = job_dir / "repairs" / f"round_{round_no:02d}"
    archived: dict[str, list[str]] = {}

    def archive_relative(rel_path: str | None, *, key: str) -> None:
        if not archive or not rel_path:
            return
        source = job_dir / rel_path
        if not source.exists():
            return
        target = archive_dir / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            target.unlink()
        shutil.move(str(source), str(target))
        archived.setdefault(key, []).append(_relative(target, job_dir))

    for seg in affected:
        archive_relative(seg.remade_path, key=f"{seg.index:03d}")
        archive_relative(seg.generated_tail_frame_path, key=f"{seg.index:03d}")
        archive_relative(seg.previous_tail_reference_path, key=f"{seg.index:03d}")
        archive_relative(f"aligned/{seg.index:03d}.mp4", key=f"{seg.index:03d}")
        seg.task_id = None
        seg.generated_url = None
        seg.remade_path = None
        seg.generated_tail_frame_url = None
        seg.generated_tail_frame_path = None
        seg.previous_tail_frame_uri = None
        seg.previous_tail_reference_path = None
        seg.previous_tail_reference_uri = None
        seg.continuity_score = None
        seg.status = "pending"
        seg.error = None

    if not cascade:
        next_seg = next((seg for seg in manifest.segments if seg.index == from_segment + 1), None)
        if next_seg:
            next_seg.previous_tail_frame_uri = None
            next_seg.previous_tail_reference_path = None
            next_seg.previous_tail_reference_uri = None
            next_seg.continuity_score = None
            typer.echo("Warning: 非级联修复会使下一段连续性参考失效，建议重新 verify。", err=True)

    manifest.repair_round = round_no
    manifest.repair_history.append(
        {
            "round": round_no,
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "from_segment": from_segment,
            "cascade": cascade,
            "reason": reason,
            "segments": [seg.index for seg in affected],
            "archived": archived,
        }
    )
    manifest.save(manifest_path)
    scope = "到结尾" if cascade else "单段"
    typer.echo(f"已创建修复轮次 {round_no}：从片段 {from_segment:03d} {scope} 重置为 pending")


def verify_job(
    *,
    manifest_path: Path,
    output: Path | None,
    continuity_report: bool = False,
    quality_json: Path | None = None,
    quality_threshold: float = 0.32,
    quality_margin: float = 0.08,
) -> Path:
    manifest = Manifest.load(manifest_path)
    job_dir = manifest_path.parent
    succeeded = manifest.succeeded_segments()
    if not succeeded:
        raise ManifestError("没有成功片段可验证。")
    analysis_dir = job_dir / "analysis"
    analysis_dir.mkdir(parents=True, exist_ok=True)
    cards: list[dict] = []
    for seg in succeeded:
        src = job_dir / seg.source_path
        remade = job_dir / seg.remade_path if seg.remade_path else None
        source_frames = extract_multi_frames(src, analysis_dir, prefix=f"src_{seg.index:03d}") if src.exists() else []
        remade_frames = extract_multi_frames(remade, analysis_dir, prefix=f"remade_{seg.index:03d}") if remade and remade.exists() else []
        cards.append({"segment": seg, "source": source_frames, "remade": remade_frames})
    boundaries: list[dict] = []
    if continuity_report or quality_json:
        for prev, curr in zip(succeeded, succeeded[1:]):
            if not (prev.remade_path and curr.remade_path):
                continue
            src_prev_tail = analysis_dir / f"source_boundary_{prev.index:03d}_{curr.index:03d}_prev_tail.jpg"
            src_curr_head = analysis_dir / f"source_boundary_{prev.index:03d}_{curr.index:03d}_curr_head.jpg"
            prev_tail = analysis_dir / f"boundary_{prev.index:03d}_{curr.index:03d}_prev_tail.jpg"
            curr_head = analysis_dir / f"boundary_{prev.index:03d}_{curr.index:03d}_curr_head.jpg"
            extract_last_frame(job_dir / prev.source_path, src_prev_tail)
            extract_first_frame(job_dir / curr.source_path, src_curr_head)
            extract_last_frame(job_dir / prev.remade_path, prev_tail)
            extract_first_frame(job_dir / curr.remade_path, curr_head)
            source_delta = compare_image_signatures(image_signature(src_prev_tail), image_signature(src_curr_head))
            remade_delta = compare_image_signatures(image_signature(prev_tail), image_signature(curr_head))
            issue, reason = classify_quality_boundary(
                source_delta["score"],
                remade_delta["score"],
                threshold=quality_threshold,
                margin=quality_margin,
            )
            curr.continuity_score = remade_delta["score"]
            boundaries.append(
                {
                    "prev": prev,
                    "curr": curr,
                    "source_prev_tail": src_prev_tail,
                    "source_curr_head": src_curr_head,
                    "prev_tail": prev_tail,
                    "curr_head": curr_head,
                    "source_delta": source_delta,
                    "delta": remade_delta,
                    "issue": issue,
                    "reason": reason,
                    "excess_score": round(remade_delta["score"] - source_delta["score"], 4),
                }
            )
        manifest.save(manifest_path)
    if quality_json:
        payload = _quality_payload(
            manifest=manifest,
            manifest_path=manifest_path,
            job_dir=job_dir,
            boundaries=boundaries,
            threshold=quality_threshold,
            margin=quality_margin,
        )
        quality_json.parent.mkdir(parents=True, exist_ok=True)
        quality_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        typer.echo(f"质量 JSON 已生成：{quality_json}")
    html_text = _render_report(manifest, cards, boundaries=boundaries)
    out = output or (job_dir / "report.html")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html_text, encoding="utf-8")
    typer.echo(f"验证报告已生成：{out}")
    return out


def classify_quality_boundary(
    source_score: float,
    remade_score: float,
    *,
    threshold: float = 0.32,
    margin: float = 0.08,
) -> tuple[bool, str]:
    if remade_score < threshold:
        return False, "remade_score_below_threshold"
    if remade_score - source_score < margin:
        return False, "source_boundary_also_changes"
    return True, "generated_boundary_exceeds_source"


def _quality_payload(
    *,
    manifest: Manifest,
    manifest_path: Path,
    job_dir: Path,
    boundaries: list[dict],
    threshold: float,
    margin: float,
) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    for item in boundaries:
        issue = bool(item["issue"])
        record = {
            "boundary": f"{item['prev'].index:03d}->{item['curr'].index:03d}",
            "prev_index": item["prev"].index,
            "curr_index": item["curr"].index,
            "issue": issue,
            "reason": item["reason"],
            "source_delta": item["source_delta"],
            "remade_delta": item["delta"],
            "excess_score": item["excess_score"],
            "suggested_repair_from_segment": item["curr"].index if issue else None,
            "frames": {
                "source_prev_tail": _relative(item["source_prev_tail"], job_dir),
                "source_curr_head": _relative(item["source_curr_head"], job_dir),
                "remade_prev_tail": _relative(item["prev_tail"], job_dir),
                "remade_curr_head": _relative(item["curr_head"], job_dir),
            },
        }
        items.append(record)
    issue_items = [item for item in items if item["issue"]]
    earliest = min((item["curr_index"] for item in issue_items), default=None)
    return {
        "version": 1,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "manifest": str(manifest_path),
        "source": manifest.source,
        "style": manifest.style,
        "threshold": threshold,
        "margin": margin,
        "summary": {
            "segments": len(manifest.segments),
            "succeeded": len(manifest.succeeded_segments()),
            "boundaries": len(items),
            "issues": len(issue_items),
            "earliest_repair_from_segment": earliest,
        },
        "boundaries": items,
    }


def _img_data_uri(path: Path) -> str:
    import base64

    return f"data:image/jpeg;base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"


def _render_report(manifest: Manifest, cards: list[dict], *, boundaries: list[dict] | None = None) -> str:
    total = len(manifest.segments)
    succeeded = len(manifest.succeeded_segments())
    failed = sum(1 for seg in manifest.segments if seg.status == "failed")
    labels = ["首帧", "中帧", "尾帧"]
    body = []
    for card in cards:
        seg = card["segment"]
        src_imgs = "".join(
            f'<figure><img src="{_img_data_uri(path)}"><figcaption>{labels[idx]}</figcaption></figure>'
            for idx, path in enumerate(card["source"])
        )
        remade_imgs = "".join(
            f'<figure><img src="{_img_data_uri(path)}"><figcaption>{labels[idx]}</figcaption></figure>'
            for idx, path in enumerate(card["remade"])
        )
        body.append(
            f"""
<section class="segment">
  <header><h2>片段 {seg.index:03d}</h2><span>{html.escape(seg.status)}</span></header>
  <p>Task ID: <code>{html.escape(seg.task_id or "-")}</code></p>
  <div class="compare">
    <div><h3>源片段</h3><div class="frames">{src_imgs}</div></div>
    <div><h3>换风格后</h3><div class="frames">{remade_imgs}</div></div>
  </div>
</section>"""
        )
    boundary_html = ""
    if boundaries:
        rows = []
        for item in boundaries:
            delta = item["delta"]
            source_delta = item.get("source_delta", {})
            flag = "疑似跳变" if item.get("issue") else "基本连续"
            excess = item.get("excess_score", round(delta["score"] - float(source_delta.get("score", 0)), 4))
            rows.append(
                f"""
<section class="segment boundary">
  <header><h2>边界 {item['prev'].index:03d} -> {item['curr'].index:03d}</h2><span>{flag}</span></header>
  <p>生成连续性分数：<code>{delta['score']}</code>，源片边界分数：<code>{source_delta.get('score', '-')}</code>，超出源片：<code>{excess}</code></p>
  <p>生成色彩差异：<code>{delta['color_delta']}</code>，生成结构差异：<code>{delta['hash_delta']}</code>，判定原因：<code>{html.escape(str(item.get('reason', '-')))}</code></p>
  <div class="compare">
    <div><h3>上一段尾帧</h3><div class="frames one"><figure><img src="{_img_data_uri(item['prev_tail'])}"><figcaption>tail</figcaption></figure></div></div>
    <div><h3>下一段首帧</h3><div class="frames one"><figure><img src="{_img_data_uri(item['curr_head'])}"><figcaption>head</figcaption></figure></div></div>
  </div>
</section>"""
            )
        boundary_html = "<h1>相邻边界连续性</h1>" + "".join(rows)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    prompt_preview = html.escape(manifest.prompt[:260] + ("..." if len(manifest.prompt) > 260 else ""))
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Seedance 视频换风格验证报告</title>
<style>
body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; margin: 0; background: #f6f7f9; color: #20242a; }}
main {{ max-width: 1200px; margin: 0 auto; padding: 28px; }}
h1 {{ font-size: 28px; margin: 0 0 8px; }}
.meta {{ color: #64707d; margin-bottom: 22px; line-height: 1.6; }}
.summary {{ display: flex; gap: 12px; flex-wrap: wrap; margin: 18px 0 28px; }}
.summary div {{ background: white; border: 1px solid #e2e6eb; border-radius: 8px; padding: 14px 18px; min-width: 120px; }}
.summary strong {{ display: block; font-size: 26px; }}
.segment {{ background: white; border: 1px solid #e2e6eb; border-radius: 8px; padding: 18px; margin-bottom: 18px; }}
.segment header {{ display: flex; justify-content: space-between; align-items: center; }}
.segment h2 {{ margin: 0; font-size: 18px; }}
.compare {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 18px; }}
.frames {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }}
.frames.one {{ grid-template-columns: 1fr; }}
.boundary header span {{ background: #eef1f4; padding: 3px 8px; border-radius: 5px; }}
figure {{ margin: 0; }}
img {{ width: 100%; border: 1px solid #d9dee5; border-radius: 6px; background: #eef1f4; }}
figcaption {{ text-align: center; color: #7b8794; font-size: 12px; margin-top: 4px; }}
code {{ background: #eef1f4; padding: 2px 5px; border-radius: 4px; }}
@media (max-width: 760px) {{ .compare {{ grid-template-columns: 1fr; }} }}
</style>
</head>
<body>
<main>
<h1>Seedance 视频换风格验证报告</h1>
<div class="meta">生成时间：{now}<br>源视频：{html.escape(Path(manifest.source).name)}<br>画风：{html.escape(manifest.style)}<br>比例：{html.escape(manifest.source_ratio)} -> {html.escape(manifest.target_ratio)}<br>Prompt：{prompt_preview}</div>
<div class="summary"><div><strong>{total}</strong>总片段</div><div><strong>{succeeded}</strong>成功</div><div><strong>{failed}</strong>失败</div></div>
{boundary_html}
{''.join(body)}
</main>
</body>
</html>"""
