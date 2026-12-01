# -*- coding: utf-8 -*-
"""ffprobe 结果按路径、大小、mtime 缓存。"""
import os
import subprocess
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PySide6.QtWidgets import QApplication

import ffmpeg_core
from ffmpeg_core import CompatCheckWorker, FFmpegWrapper

_APP = QApplication.instance() or QApplication([])


def test_probe_second_call_does_not_spawn(monkeypatch, tmp_path):
    ffmpeg_core._PROBE_CACHE.clear()
    media = tmp_path / "a.mp4"
    media.write_bytes(b"clip")
    ffprobe = tmp_path / "ffprobe.exe"
    ffprobe.write_bytes(b"x")
    calls = {"n": 0}
    payload = '{"format":{"duration":"1.5","bit_rate":"1000"},"streams":[]}'

    def fake_run(cmd, **kwargs):
        calls["n"] += 1

        class Result:
            returncode = 0
            stdout = payload
        return Result()

    monkeypatch.setattr(subprocess, "run", fake_run)
    ff = FFmpegWrapper("ffmpeg", str(ffprobe))
    try:
        assert ff.probe(str(media))["format"]["duration"] == "1.5"
        assert ff.probe(str(media))["format"]["duration"] == "1.5"
        assert calls["n"] == 1
        st = media.stat()
        os.utime(media, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
        ff.probe(str(media))
        assert calls["n"] == 2
    finally:
        ffmpeg_core._PROBE_CACHE.clear()


def test_probe_failure_is_not_cached(monkeypatch, tmp_path):
    ffmpeg_core._PROBE_CACHE.clear()
    media = tmp_path / "a.mp4"
    media.write_bytes(b"clip")
    ffprobe = tmp_path / "ffprobe.exe"
    ffprobe.write_bytes(b"x")
    calls = {"n": 0}

    def fake_run(cmd, **kwargs):
        calls["n"] += 1

        class Result:
            returncode = 1
            stdout = ""
        return Result()

    monkeypatch.setattr(subprocess, "run", fake_run)
    ff = FFmpegWrapper("ffmpeg", str(ffprobe))
    try:
        assert ff.probe(str(media)) is None
        assert ff.probe(str(media)) is None
        assert calls["n"] == 2
        assert ff.probe_is_cached(str(media)) is False
    finally:
        ffmpeg_core._PROBE_CACHE.clear()


def test_probe_cache_drops_oldest(monkeypatch, tmp_path):
    ffmpeg_core._PROBE_CACHE.clear()
    ffprobe = tmp_path / "ffprobe.exe"
    ffprobe.write_bytes(b"x")

    def fake_run(cmd, **kwargs):
        class Result:
            returncode = 0
            stdout = '{"streams":[]}'
        return Result()

    monkeypatch.setattr(subprocess, "run", fake_run)
    ff = FFmpegWrapper("ffmpeg", str(ffprobe))
    files = []
    try:
        for i in range(257):
            path = tmp_path / f"{i}.mp4"
            path.write_bytes(bytes([i % 256]))
            files.append(path)
            assert ff.probe(str(path)) is not None
        assert len(ffmpeg_core._PROBE_CACHE) == 256
        assert ff.probe_is_cached(str(files[0])) is False
        assert ff.probe_is_cached(str(files[-1])) is True
    finally:
        ffmpeg_core._PROBE_CACHE.clear()


def test_compat_worker_returns_seq(monkeypatch):
    ff = FFmpegWrapper("ffmpeg", "ffprobe")

    def fake_check(self, paths):
        return False, "无法探测文件: a.mp4", []

    monkeypatch.setattr(FFmpegWrapper, "check_compatibility", fake_check)
    worker = CompatCheckWorker(ff, ["a.mp4", "b.mp4"], 7)
    got = []
    worker.result_ready.connect(lambda *args: got.append(args))
    worker.run()
    assert got == [(7, False, "无法探测文件: a.mp4", [])]
