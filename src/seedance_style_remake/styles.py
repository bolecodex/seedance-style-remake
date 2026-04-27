"""Style prompt templates for video style remake."""

from __future__ import annotations

from dataclasses import dataclass

from seedance_style_remake.errors import ConfigError


@dataclass(frozen=True)
class StyleTemplate:
    name: str
    prompt: str


STYLE_TEMPLATES: dict[str, StyleTemplate] = {
    "淡彩插画": StyleTemplate(
        "淡彩插画",
        "淡彩插画风格，笔触轻柔，色调和谐，干净的手绘质感，保留原片场景氛围。",
    ),
    "水墨国风": StyleTemplate(
        "水墨国风",
        "水墨插画风格，写意笔触，宣纸质感，青灰色调，留白意境，东方美学。",
    ),
    "赛博朋克": StyleTemplate(
        "赛博朋克",
        "赛博朋克风格，霓虹灯光，暗色调，高反差，科幻城市质感，画面层次丰富。",
    ),
    "油画": StyleTemplate(
        "油画",
        "印象派油画风格，厚重笔触，油彩肌理，色彩鲜明，柔和而有层次的光影。",
    ),
    "吉卜力": StyleTemplate(
        "吉卜力",
        "温暖手绘动画风格，柔和色彩，细腻背景，清澈自然光，角色轮廓友好。",
    ),
    "日系动漫": StyleTemplate(
        "日系动漫",
        "日系赛璐璐动漫风格，清晰线稿，平涂上色，鲜明配色，干净阴影。",
    ),
    "像素风": StyleTemplate(
        "像素风",
        "像素艺术风格，复古游戏画面，8bit 色彩，清晰块面，怀旧电子质感。",
    ),
    "铅笔素描": StyleTemplate(
        "铅笔素描",
        "铅笔素描风格，黑白灰调，细腻线条，纸张纹理，明暗关系清楚。",
    ),
}

STYLE_ALIASES: dict[str, str] = {
    "水墨": "水墨国风",
    "国风": "水墨国风",
    "cyberpunk": "赛博朋克",
    "动漫": "日系动漫",
    "漫画": "日系动漫",
    "素描": "铅笔素描",
    "默认": "淡彩插画",
    "default": "淡彩插画",
}

STYLE_INVARIANTS = (
    "严格保留原视频的动作、表演、人物相对位置、镜头运动、剪辑节奏、"
    "场景布局和叙事内容；不要新增剧情，不改变人物数量，不改变原片构图比例。"
)


def list_style_names() -> list[str]:
    return sorted(STYLE_TEMPLATES)


def normalize_style(style: str) -> str:
    key = (style or "淡彩插画").strip()
    key = STYLE_ALIASES.get(key, key)
    if key not in STYLE_TEMPLATES:
        choices = "、".join(list_style_names())
        raise ConfigError(f"未知画风：{style}。可选：{choices}")
    return key


def build_prompt(style: str, prompt: str = "") -> tuple[str, str]:
    """Return normalized style name and full prompt."""
    style_name = normalize_style(style)
    base = STYLE_TEMPLATES[style_name].prompt
    pieces = [STYLE_INVARIANTS, f"目标画风：{base}"]
    extra = prompt.strip()
    if extra:
        pieces.append(f"用户补充要求：{extra}")
    return style_name, "\n".join(pieces)
