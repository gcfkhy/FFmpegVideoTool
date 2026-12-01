# -*- coding: utf-8 -*-
"""被吞掉的异常要写进 mediakit.log，滤镜路径只转义一次反斜杠。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app_log import logger
from ffmpeg_core import FFmpegWrapper, escape_filter_path


def _log_text():
    for handler in logger.handlers:
        path = getattr(handler, "baseFilename", "")
        if path and os.path.isfile(path):
            handler.flush()
            with open(path, encoding="utf-8", errors="replace") as handle:
                return handle.read()
    return ""


def test_probe_exception_is_written_to_mediakit_log(tmp_path):
    marker = tmp_path / "probe-marker-unique"
    marker.mkdir()
    ffprobe = marker / "ffprobe.exe"
    ffprobe.write_bytes(b"not a program")
    wrapper = FFmpegWrapper("", str(ffprobe))
    assert wrapper.probe(str(marker / "clip.mp4")) is None
    text = _log_text()
    assert "ffprobe 失败:" in text
    assert "probe-marker-unique" in text
    assert "mediakit.log" in logger.handlers[0].baseFilename


def test_escape_filter_path_converts_backslash_once():
    raw = os.path.join("dir", "it's a.mp4")
    text = escape_filter_path(raw)
    expected = os.path.abspath(raw).replace("\\", "/")
    expected = expected.replace(":", "\\:").replace("'", r"\'")
    assert text == f"'{expected}'"
