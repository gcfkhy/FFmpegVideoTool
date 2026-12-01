# -*- coding: utf-8 -*-
"""配置迁移、原子保存、损坏回退和默认值合并。"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import paths
from config import Config


def _use_appdata(tmp_path, monkeypatch):
    appdata = tmp_path / "appdata"
    appdata.mkdir()
    monkeypatch.setenv("APPDATA", str(appdata))
    return appdata


def test_legacy_config_migrates_once(tmp_path, monkeypatch):
    appdata = _use_appdata(tmp_path, monkeypatch)
    legacy = appdata / "FFmpegVideoTool"
    legacy.mkdir()
    (legacy / "config.json").write_text(
        '{"theme": "dark", "extra": 1}', encoding="utf-8")

    cfg = Config()
    assert cfg.get("theme") == "dark"
    assert cfg.data["extra"] == 1
    new_cfg = appdata / "MediaKit" / "config.json"
    assert json.loads(new_cfg.read_text(encoding="utf-8"))["theme"] == "dark"

    (legacy / "config.json").write_text('{"theme": "light"}', encoding="utf-8")
    again = Config()
    assert again.get("theme") == "dark"


def test_save_is_atomic(tmp_path, monkeypatch):
    appdata = _use_appdata(tmp_path, monkeypatch)
    cfg = Config()
    cfg.set("theme", "dark")
    path = appdata / "MediaKit" / "config.json"
    assert json.loads(path.read_text(encoding="utf-8"))["theme"] == "dark"
    assert not (appdata / "MediaKit" / "config.json.tmp").exists()

    seen = {}
    real_replace = os.replace

    def wrapped(src, dst):
        text = open(src, encoding="utf-8").read()
        parsed = json.loads(text)
        assert parsed["theme"] == "light"
        assert json.loads(path.read_text(encoding="utf-8"))["theme"] == "dark"
        seen["src"] = src
        real_replace(src, dst)

    monkeypatch.setattr(os, "replace", wrapped)
    cfg.data["theme"] = "light"
    cfg.save()
    assert seen["src"].endswith("config.json.tmp")
    assert not os.path.exists(seen["src"])
    assert json.loads(path.read_text(encoding="utf-8"))["theme"] == "light"

    def boom(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", boom)
    cfg.data["theme"] = "broken"
    try:
        cfg.save()
    except OSError:
        pass
    else:
        raise AssertionError("替换失败时应把异常抛出，不能写成半个文件")
    assert json.loads(path.read_text(encoding="utf-8"))["theme"] == "light"


def test_corrupt_config_renamed_and_defaults_used(tmp_path, monkeypatch):
    appdata = _use_appdata(tmp_path, monkeypatch)
    folder = appdata / "MediaKit"
    folder.mkdir()
    (folder / "config.json").write_text("{not json", encoding="utf-8")
    cfg = Config()
    assert cfg.get("theme") == "light"
    assert cfg.get("use_nvenc") is True
    assert (folder / "config.json.bad").read_text(encoding="utf-8") == "{not json"
    assert not (folder / "config.json").exists()


def test_missing_keys_use_defaults(tmp_path, monkeypatch):
    appdata = _use_appdata(tmp_path, monkeypatch)
    folder = appdata / "MediaKit"
    folder.mkdir()
    (folder / "config.json").write_text('{"theme": "dark"}', encoding="utf-8")
    cfg = Config()
    assert cfg.get("theme") == "dark"
    assert cfg.get("merge_debug_log") is True
    assert cfg.get("merge_decode_test") is True
    assert cfg.get("encode_speed") == "balanced"
    assert cfg.get("default_audio_bitrate") == 128


def test_portable_flag_uses_exe_dir(tmp_path, monkeypatch):
    exe = tmp_path / "exe"
    exe.mkdir()
    (exe / "portable.flag").write_text("", encoding="utf-8")
    monkeypatch.setattr(paths, "exe_dir", lambda: str(exe))
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    cfg = Config()
    cfg.set("theme", "dark")
    saved = json.loads((exe / "config.json").read_text(encoding="utf-8"))
    assert saved["theme"] == "dark"
    assert not (tmp_path / "appdata").exists()


def test_writable_dirs_order(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "exe_dir", lambda: str(tmp_path / "exe"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "roam"))
    assert list(paths.writable_dirs()) == [
        str(tmp_path / "exe"),
        str(tmp_path / "roam" / "MediaKit"),
        tempfile.gettempdir(),
    ]
    monkeypatch.delenv("APPDATA", raising=False)
    assert list(paths.writable_dirs()) == [
        str(tmp_path / "exe"),
        tempfile.gettempdir(),
    ]
