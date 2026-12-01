# -*- coding: utf-8 -*-
"""NVENC 运行时探测与软件编码回退。"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import ffmpeg_core
from ffmpeg_core import (
    FFmpegWrapper, effective_use_nvenc, nvenc_status, resolve_encoder,
)


def test_probe_disabled_by_env(monkeypatch):
    monkeypatch.setenv("MEDIAKIT_DISABLE_NVENC", "1")
    ff = FFmpegWrapper(sys.executable, sys.executable)
    assert ff.probe_nvenc_runtime() is False


def test_effective_use_nvenc_follows_probe(monkeypatch):
    ff = FFmpegWrapper("ffmpeg", "ffprobe")
    monkeypatch.setattr(
        FFmpegWrapper, "probe_nvenc_runtime",
        lambda self, encoder="hevc_nvenc": False)
    assert effective_use_nvenc(ff, True) is False
    assert effective_use_nvenc(ff, False) is False
    monkeypatch.setattr(
        FFmpegWrapper, "probe_nvenc_runtime",
        lambda self, encoder="hevc_nvenc": True)
    assert effective_use_nvenc(ff, True) is True


def test_software_encoder_names():
    assert resolve_encoder("hevc_nvenc", False) == "libx265"
    assert resolve_encoder("h264_nvenc", False) == "libx264"
    assert resolve_encoder("hevc", False) == "libx265"
    assert resolve_encoder("h264", False) == "libx264"


def test_probe_runtime_is_cached(monkeypatch, tmp_path):
    monkeypatch.delenv("MEDIAKIT_DISABLE_NVENC", raising=False)
    ffmpeg_core._NVENC_RUNTIME_CACHE.clear()
    exe = tmp_path / "ffmpeg.exe"
    exe.write_bytes(b"x")
    calls = {"n": 0}

    def fake_run(cmd, **kwargs):
        calls["n"] += 1

        class Result:
            returncode = 1
            stdout = ""
            stderr = "Cannot load libcuda.so.1"
        return Result()

    monkeypatch.setattr(subprocess, "run", fake_run)
    ff = FFmpegWrapper(str(exe), str(exe))
    try:
        assert ff.probe_nvenc_runtime("hevc_nvenc") is False
        assert ff.probe_nvenc_runtime("hevc_nvenc") is False
        assert calls["n"] == 1
    finally:
        ffmpeg_core._NVENC_RUNTIME_CACHE.clear()


def test_nvenc_status_texts(monkeypatch, tmp_path):
    exe = tmp_path / "ffmpeg.exe"
    exe.write_bytes(b"x")
    ff = FFmpegWrapper(str(exe), str(exe))
    missing = FFmpegWrapper("", "")
    assert nvenc_status(missing) == ("✗ 未找到 FFmpeg", "error")

    monkeypatch.setattr(FFmpegWrapper, "has_nvenc_encoder", lambda self: False)
    assert nvenc_status(ff)[0] == "✗ 此 FFmpeg 不含 NVENC"

    monkeypatch.setattr(FFmpegWrapper, "has_nvenc_encoder", lambda self: True)
    monkeypatch.setattr(FFmpegWrapper, "probe_nvenc_runtime", lambda self, encoder="hevc_nvenc": False)
    text, name = nvenc_status(ff)
    assert text == "✗ 未检测到可用的 NVIDIA 显卡/驱动，将自动使用软件编码"
    assert name == "warning"

    monkeypatch.setattr(FFmpegWrapper, "probe_nvenc_runtime", lambda self, encoder="hevc_nvenc": True)
    assert nvenc_status(ff) == ("✓ NVENC 硬件加速可用", "success")
