# -*- coding: utf-8 -*-
"""parse_probe 对正常流、空编码名、零宽高、无视频流和纯音频的判断。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from ffmpeg_core import FFmpegWrapper


def _probe(streams, duration="10"):
    return {"format": {"duration": duration, "bit_rate": "1000"}, "streams": streams}


def test_parse_probe_present_and_unreadable_cases():
    audio = {
        "codec_type": "audio", "codec_name": "aac",
        "sample_rate": "48000", "channels": 2,
    }
    normal = FFmpegWrapper.parse_probe(_probe([
        {
            "codec_type": "video", "codec_name": "h264",
            "width": 1920, "height": 1080, "pix_fmt": "yuv420p",
        },
        audio,
    ]))
    assert normal["video"]["present"] is True
    assert normal["video"]["unreadable"] is False
    assert normal["video"]["codec"] == "h264"
    assert normal["video"]["width"] == 1920
    assert normal["video"]["pix_fmt"] == "yuv420p"
    assert normal["audio"]["channels"] == 2

    empty_name = FFmpegWrapper.parse_probe(_probe([
        {"codec_type": "video", "codec_name": "", "width": 320, "height": 240},
        audio,
    ]))
    assert empty_name["video"]["present"] is True
    assert empty_name["video"]["unreadable"] is True
    assert empty_name["video"]["codec"] == ""

    zero_size = FFmpegWrapper.parse_probe(_probe([
        {"codec_type": "video", "codec_name": "hevc", "width": 0, "height": 0},
    ]))
    assert zero_size["video"]["present"] is True
    assert zero_size["video"]["unreadable"] is True

    no_video = FFmpegWrapper.parse_probe(_probe([]))
    assert no_video["video"]["present"] is False
    assert no_video["video"]["unreadable"] is False
    assert no_video["audio"]["codec"] == ""

    audio_only = FFmpegWrapper.parse_probe(_probe([audio]))
    assert audio_only["video"]["present"] is False
    assert audio_only["video"]["unreadable"] is False
    assert audio_only["audio"]["codec"] == "aac"
    assert audio_only["audio"]["sample_rate"] == 48000

    assert FFmpegWrapper.parse_probe(None) is None
