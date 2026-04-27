# Seedance Style Remake

用官方火山方舟 Seedance 2.0 做视频换风格：本地分段、上传 TOS、逐段以视频参考模式重制、拼接成片，并默认合回原音轨。目标是只改变画风，保留原片动作、表演、镜头运动、剪辑节奏、构图比例和音频。

## ArkClaw 一键安装

在火山 ArkClaw 环境中执行：

```bash
bash <(curl -fsSL https://gitee.com/bolecodex/seedance-style-remake/raw/main/scripts/setup-gitee.sh)
```

安装脚本会从 Gitee 拉取仓库，创建虚拟环境，安装 `seedance-style-remake` CLI，并同步中文技能到 `${CODEX_HOME:-${ARKCLAW_HOME:-$HOME/.codex}}/skills/seedance-style-remake`。

## 环境变量

安装完成后，推荐把配置写入安装目录的 `.env`：

```bash
vim "${SEEDANCE_STYLE_HOME:-$HOME/.local/share/seedance-style-remake}/.env"
```

完整模板如下，实际使用时把 `...` 换成你自己的火山方舟和 TOS 配置：

```bash
# Required: Volcengine Ark API key.
ARK_API_KEY="..."

# Optional: Ark gateway.
ARK_BASE_URL="https://ark.cn-beijing.volces.com"

# Seedance model or endpoint ID.
# 推荐使用 SEEDANCE_STYLE_MODEL；也兼容 SEEDANCE_MODEL / SEEDANCE_ENDPOINT。
SEEDANCE_STYLE_MODEL="doubao-seedance-2-0-260128"
# SEEDANCE_MODEL="..."
# SEEDANCE_ENDPOINT="..."
SEEDANCE_STYLE_RESOLUTION="720p"

# Polling and timeout settings, in seconds.
SEEDANCE_STYLE_REQUEST_TIMEOUT=120
SEEDANCE_STYLE_POLL_INTERVAL=10
SEEDANCE_STYLE_POLL_MAX_WAIT=1800

# TOS is required for video reference mode.
VOLC_ACCESSKEY="..."
VOLC_SECRETKEY="..."
TOS_BUCKET="..."
TOS_ENDPOINT="tos-cn-beijing.volces.com"
TOS_REGION="cn-beijing"
```

`SEEDANCE_STYLE_MODEL` 是本工具推荐变量名；CLI 也兼容已导出的 `SEEDANCE_MODEL` 或 `SEEDANCE_ENDPOINT`。配置优先级：Shell 已导出的环境变量最高，其次是 `SEEDANCE_STYLE_ENV=/path/to/.env`、当前工作目录或父目录 `.env`、安装目录 `.env`。

## 本地开发

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env

seedance-style-remake version
```

## 快速开始

一键水墨国风换风格：

```bash
seedance-style-remake run ./input.mp4 -o ./job_style \
  --style 水墨国风 \
  --prompt "宣纸质感更明显，整体青灰色调" \
  --keep-audio
```

默认 `--ratio auto` 会保持输入视频比例。只有显式传入 `--ratio 9:16` 或 `--ratio 16:9` 时才改变比例。

质量优先的一致性模式适合短剧、真人转动漫和强剧情连续镜头：

```bash
seedance-style-remake run ./input.mp4 -o ./job_style_consistent \
  --style 日系动漫 \
  --consistency high \
  --scene-threshold 0.30 \
  --max-segment-seconds 15 \
  --prompt "情节、人物动作、镜头运动、剪辑节奏、配音和原音轨保持不变；仅统一转成日系动漫风格。"
```

`--consistency high` 会启用场景感知切分、私域资产注册、上一段尾部短视频参考和尾帧保存，生成速度会更慢，但能显著降低分段之间的画风跳变。

## 分步恢复

长视频建议分步执行，失败后可重复运行 `remake` 恢复：

```bash
seedance-style-remake split ./input.mp4 -o ./job_style --style 赛博朋克 --no-upload
seedance-style-remake upload ./job_style/manifest.json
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

若 `quality.json` 标出疑似问题边界，可从该边界后一段开始级联修复，保留已上传 TOS/asset 引用，只重制问题段到结尾：

```bash
seedance-style-remake repair ./job_style_consistent/manifest.json --from-segment 3 --cascade --reason "boundary drift"
seedance-style-remake remake ./job_style_consistent/manifest.json \
  --continuity tail-frame --return-last-frame --previous-tail-reference
seedance-style-remake merge ./job_style_consistent/manifest.json -o ./final_style_consistent.mp4 --keep-audio
seedance-style-remake verify ./job_style_consistent/manifest.json \
  -o ./job_style_consistent/report_repair.html \
  --continuity-report \
  --quality-json ./job_style_consistent/quality_repair.json
```

如果没有配置 TOS，可使用首帧图片参考模式：

```bash
seedance-style-remake split ./input.mp4 -o ./job_style --style 油画 --no-upload
seedance-style-remake remake ./job_style/manifest.json --use-image
```

图片参考模式无法像视频参考模式一样保留完整动作和镜头运动，只适合作为回退方案。

## CLI 命令

| 命令 | 说明 |
| --- | --- |
| `run` | 一键全流程：分割、上传、重制、拼接 |
| `split` | 分割视频、压缩参考片段、提取首/尾帧、生成 manifest；可用 `--scene-aware` |
| `upload` | 将参考片段上传 TOS，写回公网 URL |
| `asset-register` | 将 TOS 参考视频注册为私域虚拟人像资产，写回 `asset://` URI |
| `remake` | 逐段调用 Seedance 2.0 重制并下载结果；可用 `--continuity tail-frame` |
| `merge` | 先按原片分段时长和帧率对齐成功片段，再拼接并按需合回原音轨 |
| `status` | 查看 manifest 状态，可刷新远端任务 |
| `verify` | 生成 HTML 效果对比报告；可用 `--continuity-report` 查看边界，`--quality-json` 输出结构化质量结果 |
| `repair` | 从指定片段开始重置为待重制，归档旧结果并保留 TOS/asset 引用 |
| `styles` | 列出内置画风 |
| `version` | 显示版本号 |

## 调用技能示例

在 Codex/ArkClaw 对话里可以这样说：

```text
调用 seedance-style-remake，把 ./video/demo.mp4 转成水墨国风，保留原镜头运动、人物动作和原配音，输出到 ./job_demo。
```

强调人物和场景一致性时：

```text
调用 seedance-style-remake，把 ./video/demo.mp4 转成日系动漫风格，剧情、声音、人物动作和镜头节奏保持不变；开启一致性模式，如果质量报告发现边界跳变，就从问题片段级联重跑。
```

也可以要求分步：

```text
使用 seedance-style-remake 分步处理 ./input.mp4：先 split --no-upload，再 upload 到 TOS，之后 remake，最后 merge 成 ./final_style.mp4，并生成 verify 报告。
```

质量闭环示例：

```text
使用 seedance-style-remake 对 ./input.mp4 做日系动漫转绘，启用 --consistency high，生成 report.html 和 quality.json；如果 quality.json 有 issue=true 的边界，使用 repair 从 suggested_repair_from_segment 级联重跑，最多重试 2 轮。
```
