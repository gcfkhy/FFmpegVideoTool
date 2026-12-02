# -*- coding: utf-8 -*-
"""转码对齐：像素格式相同不追加 -pix_fmt，不同时不把帧留在 GPU。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from ffmpeg_core import FFmpegWrapper, profile_key


def _info(vcodec="h264", w=1920, h=1080, pix="yuv420p",
          acodec="aac", ar=48000, ch=2):
    return {
        "video": {"codec": vcodec, "width": w, "height": h, "pix_fmt": pix},
        "audio": {"codec": acodec, "sample_rate": ar, "channels": ch},
    }


def _cmd(info, majority, use_nvenc):
    ff = FFmpegWrapper("ffmpeg", "ffprobe")
    return ff._transcode_to_profile_cmd(
        "in.mp4", "part.mp4", info, majority, use_nvenc, "balanced", 128)


def test_nvenc_same_pix_fmt_stays_on_gpu_without_pix_fmt():
    majority = profile_key(_info(vcodec="h264", pix="yuv420p"))
    info = _info(vcodec="hevc", pix="yuv420p")
    cmd = _cmd(info, majority, True)
    assert "-hwaccel_output_format" in cmd
    assert cmd[cmd.index("-hwaccel_output_format") + 1] == "cuda"
    assert "-pix_fmt" not in cmd


def test_nvenc_different_pix_fmt_downloads_and_sets_pix_fmt():
    majority = profile_key(_info(vcodec="h264", pix="yuv420p"))
    info = _info(vcodec="h264", pix="yuv420p10le")
    cmd = _cmd(info, majority, True)
    assert "-hwaccel_output_format" not in cmd
    assert cmd[cmd.index("-pix_fmt") + 1] == "yuv420p"


def test_software_encode_has_no_hwaccel():
    majority = profile_key(_info(vcodec="h264", pix="yuv420p"))
    same_pix = _cmd(_info(vcodec="hevc", pix="yuv420p"), majority, False)
    assert "-hwaccel" not in same_pix
    assert "-pix_fmt" not in same_pix
    assert same_pix[same_pix.index("-c:v") + 1] == "libx264"

    other_pix = _cmd(_info(vcodec="h264", pix="yuv420p10le"), majority, False)
    assert "-hwaccel" not in other_pix
    assert other_pix[other_pix.index("-pix_fmt") + 1] == "yuv420p"


def test_matching_profile_copies_video():
    info = _info()
    cmd = _cmd(info, profile_key(info), True)
    assert cmd[cmd.index("-c:v") + 1] == "copy"
    assert "-pix_fmt" not in cmd
    assert "-hwaccel" not in cmd
