---
name: seedance-style-remake
description: 使用本项目的 seedance-style-remake CLI 调用火山方舟 Seedance 2.0，对本地视频做 AI 换风格或转绘。适用于水墨国风、赛博朋克、油画、动漫、像素风等视频风格转换，并通过分段、TOS 上传、视频参考模式、拼接和合回原音轨保持原片动作、镜头运动、节奏和音频。
metadata:
  short-description: Seedance 视频换风格
---

# Seedance 视频换风格

使用 `seedance-style-remake` 将本地视频转成指定画风。工具会先在本地拆分并压缩参考片段，再批量上传 TOS，随后用 Seedance 2.0 视频参考模式逐段重制、下载、拼接，并默认合回原音轨。

核心目标：**只改变视觉风格，保留原片动作、表演、人物位置、镜头运动、剪辑节奏、构图比例和音频**。

## ArkClaw 安装

```bash
bash <(curl -fsSL https://gitee.com/bolecodex/seedance-style-remake/raw/main/scripts/setup-gitee.sh)
```

安装脚本会安装 CLI，并同步本中文技能到 `${CODEX_HOME:-$HOME/.codex}/skills/seedance-style-remake`。

## 前置检查

```bash
which ffmpeg && which ffprobe
seedance-style-remake version
test -n "$ARK_API_KEY"
test -n "$VOLC_ACCESSKEY" && test -n "$VOLC_SECRETKEY" && test -n "$TOS_BUCKET"
```

推荐在安装目录 `.env` 填写：

```bash
ARK_API_KEY="..."
SEEDANCE_STYLE_MODEL="doubao-seedance-2-0-260128"
SEEDANCE_STYLE_RESOLUTION="720p"
VOLC_ACCESSKEY="..."
VOLC_SECRETKEY="..."
TOS_BUCKET="..."
TOS_ENDPOINT="tos-cn-beijing.volces.com"
TOS_REGION="cn-beijing"
```

`SEEDANCE_STYLE_MODEL` 是本工具推荐变量名；CLI 也兼容已导出的 `SEEDANCE_MODEL` 或 `SEEDANCE_ENDPOINT`。配置优先级：Shell 环境变量最高，其次是 `SEEDANCE_STYLE_ENV` 指定文件、当前项目 `.env`、安装目录 `.env`。

## 调用技能示例

用户可以这样要求：

```text
调用 seedance-style-remake，把 ./video/demo.mp4 转成水墨国风，保留原镜头运动、人物动作和原配音，输出到 ./job_demo。
```

较长视频推荐分步表达：

```text
使用 seedance-style-remake 分步处理 ./input.mp4：先 split --no-upload，再 upload，之后 remake，最后 merge 输出 ./final_style.mp4，并生成 verify 报告。
```

## 一键换风格

```bash
seedance-style-remake run ./input.mp4 -o ./job_style \
  --style 水墨国风 \
  --prompt "宣纸质感更明显，整体青灰色调" \
  --keep-audio
```

默认 `--ratio auto` 会保持源视频比例。只有用户明确要求横竖屏变化时，才传 `--ratio 9:16` 或 `--ratio 16:9`。

## 一致性模式

当用户强调“人物和场景风格不能跳”“分镜切换首尾要一致”“短剧连续性优先”时，使用质量优先的一致性模式：

```bash
seedance-style-remake run ./input.mp4 -o ./job_style_consistent \
  --style 日系动漫 \
  --consistency high \
  --scene-threshold 0.30 \
  --max-segment-seconds 15 \
  --prompt "情节、人物动作、镜头运动、剪辑节奏、配音和原音轨保持不变；仅统一转成日系动漫风格。"
```

该模式会：

- 用 `--scene-aware` 优先在原片画面变化处切分，避免固定 15 秒硬切。
- 将真人参考视频注册为私域资产 `asset://...`。
- 每段生成后保存尾帧，并抽取上一段最后 1-2 秒作为下一段额外参考。
- 在 prompt 中锁定全片角色线稿、服装色块、场景材质、光影强度和色彩体系。

一致性模式更慢、调用更多，但适合短剧和真人转动漫。若只做快速预览，可继续使用普通 `run`。

内置画风：

```bash
seedance-style-remake styles
```

常用画风：`淡彩插画`、`水墨国风`、`赛博朋克`、`油画`、`吉卜力`、`日系动漫`、`像素风`、`铅笔素描`。更多 prompt 模板见 `references/style-prompts.md`。

## 分步恢复

长视频建议分步执行，便于失败后恢复：

```bash
seedance-style-remake split ./input.mp4 -o ./job_style --style 赛博朋克 --no-upload
seedance-style-remake upload ./job_style/manifest.json
seedance-style-remake asset-register ./job_style/manifest.json --group-name seedance-style-remake
seedance-style-remake remake ./job_style/manifest.json
seedance-style-remake status ./job_style/manifest.json --refresh
seedance-style-remake merge ./job_style/manifest.json -o ./final_style.mp4 --keep-audio
seedance-style-remake verify ./job_style/manifest.json -o ./job_style/report.html
```

一致性分步执行：

```bash
seedance-style-remake split ./input.mp4 -o ./job_style_consistent \
  --style 日系动漫 --scene-aware --scene-threshold 0.30 --max-segment-seconds 15 --no-upload
seedance-style-remake upload ./job_style_consistent/manifest.json
seedance-style-remake asset-register ./job_style_consistent/manifest.json --group-name seedance-style-remake-consistent
seedance-style-remake remake ./job_style_consistent/manifest.json \
  --continuity tail-frame --return-last-frame --previous-tail-reference
seedance-style-remake merge ./job_style_consistent/manifest.json -o ./final_style_consistent.mp4 --keep-audio
seedance-style-remake verify ./job_style_consistent/manifest.json \
  -o ./job_style_consistent/report.html \
  --continuity-report \
  --quality-json ./job_style_consistent/quality.json
```

`merge` 会先将每个重制片段按 manifest 中的原片分段时长重定时，并统一到源视频帧率，再拼接和合回原音轨，避免 Seedance 返回片段时长取整造成音画逐段漂移。

若用户要求“检测出问题就重新生成问题片段”，采用质量闭环：

```bash
seedance-style-remake verify ./job_style_consistent/manifest.json \
  -o ./job_style_consistent/report.html \
  --continuity-report \
  --quality-json ./job_style_consistent/quality.json
seedance-style-remake repair ./job_style_consistent/manifest.json --from-segment 3 --cascade --reason "boundary drift"
seedance-style-remake remake ./job_style_consistent/manifest.json \
  --continuity tail-frame --return-last-frame --previous-tail-reference
seedance-style-remake merge ./job_style_consistent/manifest.json -o ./final_style_consistent.mp4 --keep-audio
```

`quality.json` 会同时记录源片边界差异和生成边界差异，只有生成边界明显高于源片边界时才自动标记疑似问题。重跑时优先从最早问题边界的后一段开始 `--cascade` 到结尾，避免后续尾部参考链断裂。

`remake` 可以重复运行。已有 `task_id` 会继续轮询，已成功的片段不会重复提交。

逐段自定义 prompt：

```bash
mkdir -p ./job_style/prompts
printf '特写镜头保持赛博朋克霓虹面光，肤色自然。' > ./job_style/prompts/003.txt
seedance-style-remake remake ./job_style/manifest.json
```

## Prompt 写法

转绘 prompt 只描述目标风格，不复述视频内容。内容、动作和镜头由参考视频提供。

好用结构：

```text
保持原片镜头运动、表演节奏和人物位置不变。
目标画风为水墨国风，写意笔触，宣纸质感，青灰色调，留白意境。
角色轮廓保持原片，场景氛围一致。
```

避免写“一个人走在街上”这类内容描述，避免让模型重新编排剧情。

## TOS 与图片参考回退

视频参考模式必须配置 TOS，因为 Seedance 需要公网可访问的片段 URL。没有 TOS 时可以回退到首帧图片参考：

```bash
seedance-style-remake split ./input.mp4 -o ./job_style --style 油画 --no-upload
seedance-style-remake remake ./job_style/manifest.json --use-image
```

图片参考模式只看静态首帧，无法稳定保留动作和镜头运动，效果通常弱于视频参考模式。

## 真人素材

Seedance 2.0 对含真人人脸的参考图/视频有官方授权要求。如果视频包含已授权真人素材，优先在火山方舟获取对应素材 ID，并在 manifest 的 `reference_uri` 中使用 `asset://<asset_id>` 后重试。

如果审核失败，不要尝试规避审核；应完成官方人像授权流程后再生成。接口要点见 `references/seedance-api.md`。

若账号已开通私域虚拟人像素材资产库，可将已上传的 TOS 参考视频注册成官方资产 URI 后重试：

```bash
seedance-style-remake asset-register ./job_style/manifest.json --group-name seedance-style-remake
seedance-style-remake remake ./job_style/manifest.json
```

`asset-register` 会把每段 `reference_uri` 从 TOS URL 更新为 `asset://<asset_id>`，并将失败片段重置为 `pending`。

## 效果验证

```bash
seedance-style-remake verify ./job_style/manifest.json -o ./job_style/report.html
```

检查相邻分段首尾连续性：

```bash
seedance-style-remake verify ./job_style/manifest.json -o ./job_style/report.html --continuity-report
```

重点检查：

- 画风是否统一。
- 原片动作、表演和镜头运动是否保留。
- 分段之间是否跳风格。
- 音频是否正常合回。
- 相邻分段上一段尾帧和下一段首帧是否风格一致。
- `quality.json` 中是否有 `issue: true` 的边界；有的话从 `suggested_repair_from_segment` 级联修复。

## 排障

- `缺少 ARK_API_KEY`：提交 Seedance 前配置 `.env` 或 Shell 环境变量。
- `视频参考模式需要 TOS`：配置 `VOLC_ACCESSKEY`、`VOLC_SECRETKEY`、`TOS_BUCKET`。
- `manifest 中没有参考视频 URL`：先运行 `upload`，或用 `--use-image` 回退。
- `仍有片段未成功，不能拼接`：先运行 `status --refresh`，再重复运行 `remake`。
- 成片音画不同步：重新运行 `merge --keep-audio`，确认日志出现“已按原片分段时长对齐”。不要直接拼接 `remade/*.mp4` 后再手动合音轨。
- `quality.json` 标记疑似跳变：运行 `repair --from-segment N --cascade` 后重新 `remake`、`merge`、`verify`，最多按用户预算重试。
- `未知画风`：运行 `seedance-style-remake styles` 查看内置画风，或用最接近的内置画风加 `--prompt`。
