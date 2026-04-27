from seedance_style_remake.seedance import VideoGenerateRequest


def test_seedance_payload_uses_reference_video_role():
    req = VideoGenerateRequest(
        model="doubao-seedance-2-0-260128",
        prompt="保持动作，仅改变画风",
        ratio="16:9",
        duration=8,
        resolution="720p",
        video_urls=["https://example.com/segment.mp4"],
    )

    payload = req.to_payload()

    assert payload["generate_audio"] is False
    assert payload["watermark"] is False
    assert payload["content"][1]["type"] == "video_url"
    assert payload["content"][1]["role"] == "reference_video"
    assert payload["content"][1]["video_url"]["url"] == "https://example.com/segment.mp4"


def test_seedance_payload_supports_multi_reference_and_last_frame_request():
    req = VideoGenerateRequest(
        model="m",
        prompt="p",
        ratio="9:16",
        duration=4,
        video_urls=["https://example.com/prev.mp4", "asset://asset-001"],
        return_last_frame=True,
    )

    payload = req.to_payload()

    assert payload["return_last_frame"] is True
    assert [item["video_url"]["url"] for item in payload["content"][1:]] == [
        "https://example.com/prev.mp4",
        "asset://asset-001",
    ]


def test_seedance_payload_can_use_image_reference():
    req = VideoGenerateRequest(
        model="m",
        prompt="p",
        ratio="9:16",
        duration=4,
        images=["data:image/jpeg;base64,abc"],
    )

    payload = req.to_payload()

    assert payload["content"][1]["type"] == "image_url"
