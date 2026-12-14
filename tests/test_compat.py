# -*- coding: utf-8 -*-
"""编码一致性、多数派参数，以及像素格式和声道数不同时的对齐命令。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from ffmpeg_core import FFmpegWrapper, pick_majority, profile_key


def _raw(vcodec="h264", w=1920, h=1080, acodec="aac", ar="48000", ch=2,
         pix="yuv420p"):
    streams = []
    if vcodec is not None:
        streams.append({
            "codec_type": "video",
            "codec_name": vcodec,
            "width": w,
            "height": h,
            "pix_fmt": pix,
        })
    if acodec is not None:
        streams.append({
            "codec_type": "audio",
            "codec_name": acodec,
            "sample_rate": ar,
            "channels": ch,
        })
    return {"format": {"duration": "8", "bit_rate": "1000"}, "streams": streams}


def _parsed(**kwargs):
    return FFmpegWrapper.parse_probe(_raw(**kwargs))


def test_check_compatibility_consistent_inconsistent_and_unreadable(monkeypatch):
    ff = FFmpegWrapper("ffmpeg", "ffprobe")
    table = {
        "a.mp4": _raw(),
        "b.mp4": _raw(),
        "codec.mp4": _raw(vcodec="hevc"),
        "pix.mp4": _raw(pix="yuv420p10le"),
        "ch.mp4": _raw(ch=1),
    }

    def fake_probe(path):
        return table.get(path)

    monkeypatch.setattr(ff, "probe", fake_probe)

    ok, msg, infos = ff.check_compatibility(["a.mp4", "b.mp4"])
    assert ok is True
    assert "无损" in msg
    assert len(infos) == 2

    ok, msg, infos = ff.check_compatibility(["a.mp4", "codec.mp4"])
    assert ok is False
    assert msg == "文件编码参数不一致，需要重编码合并"
    assert len(infos) == 2

    ok, msg, _infos = ff.check_compatibility(["a.mp4", "pix.mp4"])
    assert ok is False and "不一致" in msg
    ok, msg, _infos = ff.check_compatibility(["a.mp4", "ch.mp4"])
    assert ok is False and "不一致" in msg

    ok, msg, infos = ff.check_compatibility(["a.mp4", "missing.mp4"])
    assert ok is False
    assert msg == "无法探测文件: missing.mp4"
    assert infos == []


def test_pick_majority_codec_and_pix_fmt():
    same = [
        ("a.mp4", _parsed()),
        ("b.mp4", _parsed()),
        ("c.mp4", _parsed(vcodec="hevc")),
    ]
    key, count = pick_majority(same)
    assert count == 2
    assert key[0] == "h264"
    assert key[-1] == "yuv420p"

    pix = [
        ("a.mp4", _parsed(pix="yuv420p")),
        ("b.mp4", _parsed(pix="yuv420p")),
        ("c.mp4", _parsed(pix="yuv444p")),
    ]
    key, count = pick_majority(pix)
    assert count == 2 and key[-1] == "yuv420p"

    split = [
        ("a.mp4", _parsed(pix="yuv420p")),
        ("b.mp4", _parsed(pix="yuv444p")),
    ]
    assert pick_majority(split)[0] is None
    assert profile_key(_parsed(ch=1))[5] == 1


def test_transcode_sets_majority_pix_fmt_and_channels(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    ff = FFmpegWrapper("ffmpeg", "ffprobe")
    majority = profile_key(_parsed(pix="yuv420p", ch=2))
    ten_bit = _parsed(pix="yuv420p10le", ch=2)
    cmd = ff._transcode_to_profile_cmd(
        "c.mp4", "part.mp4", ten_bit, majority, False, "fastest", 128)
    assert cmd[cmd.index("-pix_fmt") + 1] == "yuv420p"
    assert "copy" not in cmd[cmd.index("-c:v") + 1:cmd.index("-c:v") + 2]

    mono = _parsed(pix="yuv420p", ch=1)
    cmd = ff._transcode_to_profile_cmd(
        "m.mp4", "part.mp4", mono, majority, False, "fastest", 128)
    assert "-pix_fmt" not in cmd
    assert cmd[cmd.index("-c:v") + 1] == "copy"
    assert cmd[cmd.index("-ac") + 1] == "2"

    infos = [
        ("a.mp4", _parsed()),
        ("b.mp4", _parsed()),
        ("c.mp4", ten_bit),
    ]
    plan = ff.build_merge_plan(
        [path for path, _info in infos], "out.mp4", infos,
        re_encode=True, use_nvenc=False, speed="fastest")
    assert len(plan["steps"]) == 4
    for step in plan["steps"][:2]:
        cmd = step["cmd"]
        assert cmd[cmd.index("-c:v") + 1] == "copy"
        assert cmd[cmd.index("-c:a") + 1] == "copy"
    transcode = plan["steps"][2]["cmd"]
    assert "c.mp4" in transcode
    assert transcode[transcode.index("-pix_fmt") + 1] == "yuv420p"
    assert "-filter_complex" not in plan["steps"][-1]["cmd"]
