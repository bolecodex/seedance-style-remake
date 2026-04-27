import pytest

from seedance_style_remake.errors import ConfigError
from seedance_style_remake.styles import build_prompt, normalize_style


def test_build_prompt_normalizes_alias_and_preserves_invariants():
    style, prompt = build_prompt("水墨", "青灰色调更强")

    assert style == "水墨国风"
    assert "严格保留原视频的动作" in prompt
    assert "目标画风：水墨插画风格" in prompt
    assert "用户补充要求：青灰色调更强" in prompt


def test_unknown_style_raises_clear_error():
    with pytest.raises(ConfigError) as exc:
        normalize_style("不存在的画风")

    assert "未知画风" in str(exc.value)
    assert "水墨国风" in str(exc.value)
