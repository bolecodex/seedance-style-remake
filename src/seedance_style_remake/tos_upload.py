"""Volcengine TOS upload helper."""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

from seedance_style_remake.errors import UploadError


@dataclass
class TOSConfig:
    access_key: str
    secret_key: str
    bucket: str
    endpoint: str = "tos-cn-beijing.volces.com"
    region: str = "cn-beijing"


def upload_file(path: Path, *, prefix: str, config: TOSConfig) -> str:
    try:
        import tos
    except ImportError as exc:
        raise UploadError("缺少 tos 依赖，请先安装 seedance-style-remake。") from exc

    if not path.exists():
        raise UploadError(f"上传文件不存在：{path}")
    if not (config.access_key and config.secret_key and config.bucket):
        raise UploadError("缺少 TOS 配置：VOLC_ACCESSKEY、VOLC_SECRETKEY、TOS_BUCKET。")

    safe_prefix = prefix.strip("/")
    key = f"{safe_prefix}/{int(time.time())}-{path.name}" if safe_prefix else path.name
    try:
        client = tos.TosClientV2(
            ak=config.access_key,
            sk=config.secret_key,
            endpoint=config.endpoint,
            region=config.region,
        )
        client.put_object_from_file(
            config.bucket,
            key,
            str(path),
            acl=tos.ACLType.ACL_Public_Read,
            content_type="video/mp4" if path.suffix.lower() in {".mp4", ".mov"} else None,
        )
    except Exception as exc:
        raise UploadError(f"TOS 上传失败：{path}：{exc}") from exc

    endpoint = config.endpoint.removeprefix("https://").removeprefix("http://")
    return f"https://{config.bucket}.{endpoint}/{key}"
