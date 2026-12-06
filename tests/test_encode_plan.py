# -*- coding: utf-8 -*-
"""命令拼装与智能合并启发式的轻量测试，不启动 GUI。"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from ffmpeg_core import (
    FFmpegWrapper, SPEED_KEYS, audio_encode_args, escape_filter_path,
    hwaccel_prefix, pick_majority, profile_key, resolve_encoder,
    speed_index, speed_key_at, video_encode_args,
)
from video_watermark import (
    _css_to_ass_color, build_ass, build_command, generate_positions,
)


def _info(codec, w, h, acodec="aac", ar=48000, ch=2, duration=10):
    return {
        "duration": duration,
        "video": {"codec": codec, "width": w, "height": h},
        "audio": {"codec": acodec, "sample_rate": ar, "channels": ch, "bit_rate": 128000},
    }


def test_encoder_mapping():
    assert resolve_encoder("hevc_nvenc", True) == "hevc_nvenc"
    assert resolve_encoder("hevc_nvenc", False) == "libx265"
    assert resolve_encoder("hevc", False) == "libx265"
    assert resolve_encoder("h264", True) == "h264_nvenc"
    assert resolve_encoder("h264_nvenc", False) == "libx264"


def test_presets():
    args = video_encode_args("hevc_nvenc", True, "fastest")
    assert args[:4] == ["-c:v", "hevc_nvenc", "-preset", "p1"]
    args = video_encode_args("hevc_nvenc", True, "balanced")
    assert "-preset" in args and "p4" in args
    args = video_encode_args("hevc_nvenc", True, "quality")
    assert "p6" in args
    args = video_encode_args("h264", False, "fastest")
    assert args[:4] == ["-c:v", "libx264", "-preset", "ultrafast"]
    assert speed_key_at(2) == "balanced"
    assert speed_index("quality") == 3
    assert len(SPEED_KEYS) == 4


def test_audio_copy():
    assert audio_encode_args({"codec": "aac"}) == ["-c:a", "copy"]
    assert audio_encode_args({"codec": "mp3"}) == ["-c:a", "aac", "-b:a", "128k"]
    assert audio_encode_args({"codec": ""}) == []
    assert audio_encode_args({"codec": "aac"}, force_reencode=True) == [
        "-c:a", "aac", "-b:a", "128k"]


def test_hwaccel():
    assert hwaccel_prefix(False) == []
    assert hwaccel_prefix(True, keep_on_gpu=True, vcodec="h264") == [
        "-hwaccel", "cuda", "-hwaccel_output_format", "cuda"]
    assert hwaccel_prefix(True, vcodec="wmv3") == []
    assert hwaccel_prefix(True, vcodec="") == []
    assert hwaccel_prefix(True, vcodec="hevc")[:2] == ["-hwaccel", "cuda"]


def test_majority():
    infos = [
        ("a.mp4", _info("h264", 1920, 1080)),
        ("b.mp4", _info("h264", 1920, 1080)),
        ("c.mp4", _info("hevc", 1920, 1080)),
    ]
    key, count = pick_majority(infos)
    assert key[0] == "h264" and count == 2
    mixed = infos + [("d.mp4", _info("h264", 1920, 1080, acodec=""))]
    assert pick_majority(mixed)[0] is None
    unique = [
        ("a.mp4", _info("h264", 1920, 1080)),
        ("b.mp4", _info("hevc", 1280, 720)),
    ]
    assert pick_majority(unique)[0] is None


def test_merge_plan_copy_and_smart():
    ff = FFmpegWrapper("ffmpeg", "ffprobe")
    matched = [
        ("a.mp4", _info("h264", 1920, 1080, duration=5)),
        ("b.mp4", _info("h264", 1920, 1080, duration=7)),
    ]
    plan = ff.build_merge_plan(list(p for p, _ in matched), "out.mp4", matched, re_encode=False)
    assert len(plan["steps"]) == 1
    assert "-c" in plan["steps"][0]["cmd"] and "copy" in plan["steps"][0]["cmd"]

    mixed = matched + [("c.mp4", _info("hevc", 1920, 1080, duration=3))]
    paths = [p for p, _ in mixed]
    plan = ff.build_merge_plan(paths, "out.mp4", mixed, re_encode=True, use_nvenc=True, speed="fastest")
    assert len(plan["steps"]) == 2
    transcode = plan["steps"][0]["cmd"]
    assert "hevc_nvenc" not in transcode or "h264_nvenc" in transcode
    assert "-preset" in transcode and "p1" in transcode
    assert plan["steps"][1]["cmd"][-4] == "copy" or "copy" in plan["steps"][1]["cmd"]

    all_diff = [
        ("a.mp4", _info("h264", 1920, 1080)),
        ("b.mp4", _info("hevc", 1280, 720)),
    ]
    plan = ff.build_merge_plan(
        [p for p, _ in all_diff], "out.mp4", all_diff, re_encode=True, speed="balanced")
    assert any(c == "-filter_complex" for c in plan["steps"][0]["cmd"])
    assert "p4" in plan["steps"][0]["cmd"]


def test_compress_command():
    ff = FFmpegWrapper("ffmpeg", "ffprobe")
    cmd, info = ff.build_compress_command(
        "in.mp4", "out.mp4", 100, 60,
        codec="hevc_nvenc", use_nvenc=True, speed="fast",
        audio_info={"codec": "aac", "bit_rate": 128000},
        video_info={"codec": "h264"},
    )
    assert cmd[:5] == ["ffmpeg", "-y", "-hwaccel", "cuda", "-hwaccel_output_format"]
    assert "p3" in cmd
    assert info["audio_copy"] is True
    assert info["needs_confirm"] is False
    assert "-c:a" in cmd and "copy" in cmd
    assert cmd[cmd.index("-fps_mode") + 1] == "passthrough"
    assert cmd[cmd.index("-tag:v") + 1] == "hvc1"
    assert int(cmd[cmd.index("-bufsize") + 1].rstrip("k")) > 2000
    assert resolve_encoder("hevc", False) in video_encode_args("hevc", False, "quality")


def _flag(cmd, name):
    return cmd[cmd.index(name) + 1]


def test_compress_long_low_fps_does_not_stall_nvenc():
    """39 小时、1.95 fps、音频 113 kbps、目标 1 GB。

    旧命令会复制音频并按 25 fps 把视频压到 100 kbps、bufsize 200k，NVENC 卡死。
    """
    ff = FFmpegWrapper("ffmpeg", "ffprobe")
    duration = 39 * 3600 + 37 * 60 + 11.18
    video = {
        "codec": "h264", "width": 720, "height": 1280,
        "fps": "25/1", "avg_fps": 1.95,
    }
    audio = {"codec": "aac", "bit_rate": 113000}
    cmd, info = ff.build_compress_command(
        "in.mp4", "out.mp4", 1024, duration,
        codec="hevc_nvenc", use_nvenc=True, speed="balanced",
        audio_bitrate=128, audio_info=audio, video_info=video,
    )
    assert info["audio_copy"] is False
    assert info["needs_confirm"] is True
    assert info["video_bitrate"] < 80
    assert info["audio_bitrate"] < 80
    assert info["total_bitrate"] < 100
    assert _flag(cmd, "-c:a") == "aac"
    assert _flag(cmd, "-b:v") != "100k"
    assert _flag(cmd, "-fps_mode") == "passthrough"
    assert int(_flag(cmd, "-bufsize").rstrip("k")) >= 2000
    assert _flag(cmd, "-extra_hw_frames") == "16"
    assert _flag(cmd, "-tag:v") == "hvc1"
    assert "1.95" in info["note"]
    assert "113" in info["note"]
    assert "copy" not in cmd

    soft, soft_info = ff.build_compress_command(
        "in.mp4", "out.mp4", 1024, duration,
        codec="hevc", use_nvenc=False, speed="balanced",
        audio_bitrate=128, audio_info=audio, video_info=video,
    )
    assert soft_info["audio_copy"] is False
    assert "-hwaccel" not in soft
    assert _flag(soft, "-fps_mode") == "passthrough"
    assert int(_flag(soft, "-bufsize").rstrip("k")) < 500


def test_compress_low_fps_keeps_audio_when_it_fits():
    ff = FFmpegWrapper("ffmpeg", "ffprobe")
    cmd, info = ff.build_compress_command(
        "in.mp4", "out.mp4", 200, 600,
        codec="hevc_nvenc", use_nvenc=True,
        audio_info={"codec": "aac", "bit_rate": 128000},
        video_info={"codec": "h264", "fps": "25/1", "avg_fps": 1.95},
    )
    assert info["audio_copy"] is True
    assert info["needs_confirm"] is False
    assert _flag(cmd, "-fps_mode") == "passthrough"
    assert "1.95" in info["note"]


def test_parse_probe_avg_fps():
    info = FFmpegWrapper.parse_probe(_probe([
        {
            "codec_type": "video", "codec_name": "h264",
            "width": 720, "height": 1280,
            "r_frame_rate": "25/1", "avg_frame_rate": "39/20",
        },
    ], duration="142631"))
    assert abs(info["video"]["avg_fps"] - 1.95) < 0.01
    assert info["video"]["fps"] == "25/1"


def test_ass_watermark():
    ass = build_ass(1920, 1080, 120, "", "测试水印", "#FF0000", 40, 0.3, 7)
    assert "[Events]" in ass
    assert r"\move(" in ass
    assert "测试水印" in ass
    assert _css_to_ass_color("#FF0000", 1.0).startswith("&H00")
    positions = generate_positions(90, 7, 1080)
    assert positions[0][0] == 0.0
    assert len(positions) >= 3
    probe = {
        "width": 1920, "height": 1080, "duration": 12, "codec": "h264",
        "audio": {"codec": "aac"},
    }
    cmd, dur, extras = build_command(
        "ffmpeg", "in.mp4", "out.mp4", os.path.join(ROOT, "msyh.ttc"), probe,
        speed="quality", use_nvenc=True,
    )
    try:
        assert dur == 12
        assert extras and extras[0].endswith(".ass")
        assert any("subtitles=" in c for c in cmd)
        assert "p6" in cmd
        assert "-hwaccel" in cmd and "cuda" in cmd
        joined = " ".join(cmd)
        assert "drawtext" not in joined
    finally:
        for p in extras:
            if os.path.exists(p):
                os.remove(p)


def test_filter_path_escape():
    escaped = escape_filter_path(r"C:\Temp\a b.ass")
    assert escaped.startswith("'")
    assert "\\:" in escaped or "C\\:" in escaped or "C:" not in escaped.replace("\\:", "")


def test_profile_key():
    assert profile_key(_info("H264", 1920, 1080))[0] == "h264"


def _probe(streams, duration="10"):
    return {"format": {"duration": duration, "bit_rate": "1000"}, "streams": streams}


def test_parse_probe_unreadable_video():
    audio = {"codec_type": "audio", "codec_name": "aac", "sample_rate": "48000", "channels": 2}
    normal = FFmpegWrapper.parse_probe(_probe([
        {"codec_type": "video", "codec_name": "h264", "width": 1920, "height": 1080},
        audio,
    ]))
    assert normal["video"]["present"] is True
    assert normal["video"]["unreadable"] is False
    assert normal["video"]["codec"] == "h264"

    audio_only = FFmpegWrapper.parse_probe(_probe([audio]))
    assert audio_only["video"]["present"] is False
    assert audio_only["video"]["unreadable"] is False

    # B 站 FLV codec id 12：ffprobe 给出视频流，但编码名为 null、宽高为 0
    legacy = FFmpegWrapper.parse_probe(_probe([
        {"codec_type": "video", "codec_name": None, "width": 0, "height": 0},
        audio,
    ]))
    assert legacy["video"]["present"] is True
    assert legacy["video"]["unreadable"] is True
    assert legacy["video"]["codec"] == ""

    missing_name = FFmpegWrapper.parse_probe(_probe([
        {"codec_type": "video", "width": 320, "height": 240},
    ]))
    assert missing_name["video"]["unreadable"] is True

    empty_name = FFmpegWrapper.parse_probe(_probe([
        {"codec_type": "video", "codec_name": "", "width": 320, "height": 240},
    ]))
    assert empty_name["video"]["unreadable"] is True

    zero_width = FFmpegWrapper.parse_probe(_probe([
        {"codec_type": "video", "codec_name": "hevc", "width": 0, "height": 1080},
    ]))
    assert zero_width["video"]["present"] is True
    assert zero_width["video"]["unreadable"] is True

    zero_height = FFmpegWrapper.parse_probe(_probe([
        {"codec_type": "video", "codec_name": "hevc", "width": 1920, "height": 0},
    ]))
    assert zero_height["video"]["unreadable"] is True

    ff = FFmpegWrapper("", "")
    bad = ff.find_unreadable_video([
        ("a.flv", legacy),
        ("b.mp4", normal),
        ("c.m4a", audio_only),
        ("d.flv", zero_width),
    ])
    assert bad == ["a.flv", "d.flv"]


def test_debug_log_collapses_duplicate_lines():
    import debug_log
    fd, path = tempfile.mkstemp(suffix=".txt")
    os.close(fd)
    old_path, old_line, old_repeat = debug_log._path_cache, debug_log._last_line, debug_log._repeat
    try:
        debug_log._path_cache = path
        debug_log._last_line = None
        debug_log._repeat = 0
        debug_log.write("warn")
        debug_log.write("warn")
        debug_log.write("warn")
        debug_log.flush()
        debug_log.write("next")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        assert text == "warn\n上一行重复 2 次\nnext\n"
    finally:
        debug_log._path_cache = old_path
        debug_log._last_line = old_line
        debug_log._repeat = old_repeat
        if os.path.exists(path):
            os.remove(path)


if __name__ == "__main__":
    tests = [v for k, v in list(globals().items()) if k.startswith("test_")]
    failed = 0
    for fn in tests:
        try:
            fn()
            print(f"ok  {fn.__name__}")
        except Exception as e:
            failed += 1
            print(f"FAIL {fn.__name__}: {e}")
    if failed:
        sys.exit(1)
    print(f"\n{len(tests)} passed")
