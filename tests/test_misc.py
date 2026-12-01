# -*- coding: utf-8 -*-
"""HEVC 标签、concat 清单转义和滤镜路径转义。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from ffmpeg_core import escape_concat_path, escape_filter_path, hevc_mp4_tag_args


def test_hevc_mp4_tag_args():
    assert hevc_mp4_tag_args("hevc", "out.mp4") == ["-tag:v", "hvc1"]
    assert hevc_mp4_tag_args("libx265", "out.mov") == ["-tag:v", "hvc1"]
    assert hevc_mp4_tag_args("hevc_nvenc", "out.m4v") == ["-tag:v", "hvc1"]
    assert hevc_mp4_tag_args("hevc", "out.mkv") == []
    assert hevc_mp4_tag_args("h264", "out.mp4") == []
    assert hevc_mp4_tag_args("libx264", "out.mov") == []


def test_escape_concat_path():
    assert escape_concat_path(r"C:\it's a.mp4") == "C:/it'\\''s a.mp4"
    assert escape_concat_path("plain.mp4") == "plain.mp4"


def test_escape_filter_path():
    raw = os.path.join("dir", "it's a.mp4")
    text = escape_filter_path(raw)
    expected = os.path.abspath(raw).replace("\\", "/")
    expected = expected.replace(":", "\\:").replace("'", r"\'")
    assert text == f"'{expected}'"
