# Seedance 2.0 API 要点

本项目面向官方火山方舟 Seedance 2.0。

## 接口

- 创建任务：`POST /api/v3/contents/generations/tasks`
- 查询任务：`GET /api/v3/contents/generations/tasks/{task_id}`
- 鉴权：`Authorization: Bearer $ARK_API_KEY`
- 默认 Base URL：`https://ark.cn-beijing.volces.com`

## 默认模型

- `doubao-seedance-2-0-260128`
- 可用 `SEEDANCE_STYLE_MODEL` 或 CLI `--model` 覆盖。
- 为兼容既有 ArkCLaw 配置，CLI 也会读取 `SEEDANCE_MODEL` 或 `SEEDANCE_ENDPOINT`。

## 视频参考请求

```json
{
  "model": "doubao-seedance-2-0-260128",
  "content": [
    {"type": "text", "text": "保持原视频动作、镜头、节奏不变，仅改变画风。"},
    {
      "type": "video_url",
      "video_url": {"url": "https://bucket.tos-cn-beijing.volces.com/segment.mp4"},
      "role": "reference_video"
    }
  ],
  "ratio": "16:9",
  "duration": 12,
  "resolution": "720p",
  "watermark": false,
  "generate_audio": false,
  "return_last_frame": true
}
```

授权素材也使用同一字段：

```json
{
  "type": "video_url",
  "video_url": {"url": "asset://asset-20260222234430-example"},
  "role": "reference_video"
}
```

## 关键限制

- 参考视频：单个 `2-15s`，最多 3 个，总时长不超过 15s。
- 参考视频大小：单个不超过 50MB。
- 参考视频格式：mp4、mov。
- 输出时长：Seedance 2.0 支持 `4-15s` 或 `-1`；本工具使用每段实际时长向上取整，并限制在 `4-15s`。
- 输出比例：默认保持源比例；用户可显式传 `9:16` 或 `16:9`。
- 输出音频：本工具设置 `generate_audio: false`，最终用 FFmpeg 合回原始音轨。
- 尾帧：一致性模式会请求 `return_last_frame`；如果接口未返回尾帧 URL，工具会从已生成视频本地抽取尾帧。
- 真人素材：含真人人脸的参考图/视频需走官方授权素材流程，使用 `asset://<asset_id>`。

## 连续性模式请求

第 N 段可同时提供上一段生成结果的尾部短视频和当前原始片段：

```json
{
  "model": "doubao-seedance-2-0-260128",
  "content": [
    {"type": "text", "text": "延续上一段角色、服装、场景材质、线稿和色彩体系。"},
    {
      "type": "video_url",
      "video_url": {"url": "https://bucket.tos-cn-beijing.volces.com/prev-tail.mp4"},
      "role": "reference_video"
    },
    {
      "type": "video_url",
      "video_url": {"url": "asset://asset-xxx"},
      "role": "reference_video"
    }
  ],
  "ratio": "9:16",
  "duration": 15,
  "resolution": "720p",
  "watermark": false,
  "generate_audio": false,
  "return_last_frame": true
}
```

## 私域虚拟人像素材资产库

当账号开通私域虚拟人像素材资产库后，可通过 Ark OpenAPI 创建资产组、注册视频资产、等待资产 `Active`，再在 Seedance 请求里使用 `asset://<asset_id>` 作为 `video_url.url`。本工具的 `asset-register` 命令会执行这一步。
