# -*- coding: utf-8 -*-
"""concat 清单路径转义。有 ffmpeg 时再跑一次真实拼接。"""
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from ffmpeg_core import FFmpegWrapper, escape_concat_path


def test_escape_concat_path_quote():
    assert escape_concat_path("/a/it's b.mp4") == "/a/it'\\''s b.mp4"
    assert escape_concat_path("/a/plain.mp4") == "/a/plain.mp4"
    assert escape_concat_path(r"C:\vid\it's a.mp4") == "C:/vid/it'\\''s a.mp4"


def test_write_concat_list_uses_escape(tmp_path):
    ff = FFmpegWrapper("ffmpeg", "ffprobe")
    quoted = str(tmp_path / "000_it's a.flv")
    plain = str(tmp_path / "b.mp4")
    list_file = ff._write_concat_list([quoted, plain])
    try:
        with open(list_file, encoding="utf-8") as f:
            text = f.read()
    finally:
        os.remove(list_file)
    assert "it'\\''s a.flv" in text
    assert text.count("file '") == 2
    assert "\\" not in text.replace("'\\''", "")


def _tool(name):
    bundled = os.path.join(ROOT, "ffmpeg_bin", name + ".exe")
    exe = bundled if os.name == "nt" and os.path.isfile(bundled) else shutil.which(name)
    if not exe:
        pytest.skip(f"{name} not on PATH")
    return exe


def _make_clip(ffmpeg, path):
    cmd = [
        ffmpeg, "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=c=black:s=160x120:r=10:d=0.3",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=0.3",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-shortest", path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr


def test_concat_filename_with_quote(tmp_path):
    ffmpeg = _tool("ffmpeg")
    ffprobe = _tool("ffprobe")
    quoted = tmp_path / "it's a.mp4"
    other = tmp_path / "b.mp4"
    output = tmp_path / "out.mp4"
    _make_clip(ffmpeg, str(quoted))
    _make_clip(ffmpeg, str(other))
    ff = FFmpegWrapper(ffmpeg, ffprobe)
    cmd, list_file = ff._concat_copy_cmd(
        [str(quoted), str(other)], str(output), vcodec="h264")
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        assert result.returncode == 0, result.stderr
        assert output.is_file() and output.stat().st_size > 0
        probe = subprocess.run(
            [
                ffprobe, "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=codec_type", "-of", "csv=p=0",
                str(output),
            ],
            capture_output=True, text=True, timeout=30,
        )
        assert probe.returncode == 0, probe.stderr
        assert "video" in probe.stdout
    finally:
        if os.path.exists(list_file):
            os.remove(list_file)
