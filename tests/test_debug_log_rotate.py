# -*- coding: utf-8 -*-
"""诊断日志超过 5MB 轮转；轮转失败不抛异常；关闭开关后不再写入。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import debug_log

_BIG = 5 * 1024 * 1024 + 32


def _bind(monkeypatch, path, enabled=True):
    monkeypatch.setattr(debug_log, "_path_cache", str(path))
    monkeypatch.setattr(debug_log, "_last_line", None)
    monkeypatch.setattr(debug_log, "_repeat", 0)
    monkeypatch.setattr(debug_log, "_enabled", enabled)


def test_section_rotates_when_larger_than_5mb(tmp_path, monkeypatch):
    path = tmp_path / "merge_debug_log.txt"
    path.write_bytes(b"x" * _BIG)
    _bind(monkeypatch, path)
    debug_log.section("旋转测试")
    rotated = tmp_path / "merge_debug_log.txt.1"
    assert rotated.is_file()
    assert rotated.stat().st_size == _BIG
    text = path.read_text(encoding="utf-8")
    assert "旋转测试" in text
    assert path.stat().st_size < 5 * 1024 * 1024


def test_rotate_failure_does_not_raise(tmp_path, monkeypatch):
    path = tmp_path / "merge_debug_log.txt"
    path.write_bytes(b"y" * _BIG)
    _bind(monkeypatch, path)

    def boom(*_args, **_kwargs):
        raise OSError("read-only")

    monkeypatch.setattr(os, "replace", boom)
    debug_log.section("仍然继续")
    assert path.is_file()
    assert "仍然继续" in path.read_text(encoding="utf-8")


def test_disabled_log_writes_nothing(tmp_path, monkeypatch):
    path = tmp_path / "merge_debug_log.txt"
    _bind(monkeypatch, path, enabled=False)
    debug_log.write("nope")
    debug_log.section("nope")
    debug_log.log_environment("ffmpeg", "ffprobe")
    debug_log.log_probe("ffprobe", str(tmp_path / "missing.mp4"), "x")
    debug_log.log_decode_test("ffmpeg", str(tmp_path / "missing.mp4"))
    assert not path.exists()


def test_rotation_during_same_step(tmp_path, monkeypatch):
    path = tmp_path / "merge_debug_log.txt"
    _bind(monkeypatch, path)
    monkeypatch.setattr(debug_log, "_MAX_LOG_BYTES", 16)
    debug_log.write("x" * 18)
    debug_log.write("next")
    assert path.read_text().strip() == "next"
    assert (tmp_path / (path.name + ".1")).read_text().strip() == "x" * 18
