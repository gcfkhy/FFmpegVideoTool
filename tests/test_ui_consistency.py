# -*- coding: utf-8 -*-
"""合并页清空后丢弃过期检查、水印子进程与日志、编码格式与 NVENC 开关分离。"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PySide6.QtWidgets import QApplication

_APP = QApplication.instance() or QApplication([])

from ffmpeg_core import (  # noqa: E402
    LogCollapser, codec_family, codec_family_at, codec_family_index,
    is_progress_line, parse_progress_time, resolve_encoder,
)


def _config(tmp_path, monkeypatch, **values):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from config import Config
    cfg = Config()
    for key, value in values.items():
        cfg.set(key, value)
    return cfg


# ---------- 合并页：清空后丢弃晚到的编码检查结果 ----------

def test_clear_drops_late_compat_result(tmp_path, monkeypatch):
    from ui.tabs.merge_tab import MergeTab
    tab = MergeTab(_config(tmp_path, monkeypatch), None)
    pending_seq = tab._compat_seq
    tab._clear_all()
    tab._on_compat_checked(pending_seq, True, "所有文件编码一致，可无损合并", [])
    assert tab.lbl_status.text() == ""


def test_current_compat_result_still_shows(tmp_path, monkeypatch):
    from ui.tabs.merge_tab import MergeTab
    tab = MergeTab(_config(tmp_path, monkeypatch), None)
    tab._on_compat_checked(tab._compat_seq, True, "所有文件编码一致，可无损合并", [])
    assert "所有文件编码一致" in tab.lbl_status.text()


# ---------- 日志折叠与进度行 ----------

def test_log_collapser_folds_repeats():
    out = []
    log = LogCollapser(out.append)
    for line in ("a", "a", "a", "b", "b", "c"):
        log.push(line)
    log.flush()
    assert out == ["a", "（上一行重复 2 次）", "b", "（上一行重复 1 次）", "c"]


def test_progress_helpers():
    line = "frame=10 fps=30 time=01:02:03.50 bitrate=1k speed=1.5x"
    assert is_progress_line(line)
    assert not is_progress_line("[aac] some warning")
    assert parse_progress_time(line) == 3723.5
    assert parse_progress_time("no time here") is None


# ---------- 水印子进程 ----------

def test_watermark_worker_folds_logs_and_skips_progress(tmp_path):
    from video_watermark import VideoWatermarkWorker
    progress = "frame=10 fps=30 time=00:00:05.00 bitrate=1k speed=1.5x"
    script = (
        "import sys\n"
        "data = sys.stdin.read()\n"
        "print('stdin=%r' % data, file=sys.stderr)\n"
        "[print('warn', file=sys.stderr) for _ in range(5000)]\n"
        f"print({progress!r}, file=sys.stderr)\n"
    )
    src = tmp_path / "in.mp4"
    src.write_bytes(b"x")
    temp = tmp_path / "out.mp4"
    # 模拟与生产命令相同的输出契约，最后一个参数由 worker 换成暂存文件。
    script += "from pathlib import Path; Path(sys.argv[1]).write_bytes(b'done')\n"
    cmd = [sys.executable, "-c", script, str(temp)]
    worker = VideoWatermarkWorker([(str(src), str(temp), False, cmd, 10, [])])
    logs, file_pct = [], []
    worker.log.connect(logs.append)
    worker.file_progress.connect(file_pct.append)
    worker.run()
    # stdin 接的是空设备，读到空串而不是卡住
    assert "stdin=''" in logs
    assert logs.count("warn") == 1
    assert any("上一行重复 4999 次" in line for line in logs)
    assert progress not in logs
    assert 50 in file_pct and file_pct[-1] == 100
    assert temp.read_bytes() == b"done"
    assert len(logs) < 10


def test_watermark_worker_inserts_nostdin(monkeypatch, tmp_path):
    import video_watermark
    seen = {}

    class _FakeProc:
        stderr = iter(())
        returncode = 0

        def wait(self):
            return 0

    def fake_popen(cmd, **kwargs):
        seen["cmd"] = cmd
        seen["kwargs"] = kwargs
        return _FakeProc()

    monkeypatch.setattr(video_watermark.subprocess, "Popen", fake_popen)
    cmd = ["ffmpeg", "-y", "-i", "in.mp4", "out.mp4"]
    worker = video_watermark.VideoWatermarkWorker(
        [(str(tmp_path / "in.mp4"), str(tmp_path / "out.mp4"), False, cmd, 1, [])])
    worker.run()
    assert seen["cmd"][:2] == ["ffmpeg", "-nostdin"]
    assert cmd == ["ffmpeg", "-y", "-i", "in.mp4", "out.mp4"]
    assert seen["kwargs"]["stdin"] is video_watermark.subprocess.DEVNULL
    assert seen["kwargs"]["stdout"] is video_watermark.subprocess.DEVNULL


# ---------- 编码格式与 NVENC 开关 ----------

def test_codec_family_reads_old_values():
    for old in ("hevc_nvenc", "hevc", "libx265", "HEVC (H.265)"):
        assert codec_family(old) == "hevc"
    for old in ("h264_nvenc", "h264", "libx264"):
        assert codec_family(old) == "h264"
    assert codec_family("") == "hevc"
    assert codec_family_at(codec_family_index("h264_nvenc")) == "h264"
    # 硬件还是软件只看开关
    assert resolve_encoder("h264", True) == "h264_nvenc"
    assert resolve_encoder("h264_nvenc", False) == "libx264"


def test_settings_loads_old_codec_and_saves_family(tmp_path, monkeypatch):
    from ui.tabs.settings_tab import SettingsTab
    from ui import theme
    monkeypatch.setattr(theme, "msg_info", lambda *a, **k: None)
    import ui.tabs.settings_tab as settings_mod
    monkeypatch.setattr(settings_mod, "msg_info", lambda *a, **k: None)
    cfg = _config(tmp_path, monkeypatch, default_codec="h264_nvenc", use_nvenc=False)
    tab = SettingsTab(cfg)
    assert tab.cmb_codec.count() == 2
    assert tab.cmb_codec.currentText() == "H.264"
    assert tab.chk_nvenc.isChecked() is False
    tab._save()
    assert cfg.get("default_codec") == "h264"
    assert cfg.get("use_nvenc") is False
    if tab._nvenc_worker is not None:
        tab._nvenc_worker.wait(5000)


def test_compress_codec_follows_settings_switch(tmp_path, monkeypatch):
    from ui.tabs.compress_tab import CompressTab
    cfg = _config(tmp_path, monkeypatch, default_codec="h264", use_nvenc=False)
    tab = CompressTab(cfg, None)
    assert tab.cmb_codec.count() == 2
    assert tab._get_codec_info() == ("h264", False)
    cfg.set("use_nvenc", True)
    assert tab._get_codec_info() == ("h264", True)
    tab.sync_codec("hevc_nvenc")
    assert tab._get_codec_info() == ("hevc", True)
