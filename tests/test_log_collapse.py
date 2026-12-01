# -*- coding: utf-8 -*-
"""界面日志不接收 ffmpeg 进度刷屏，连续相同行折叠。"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PySide6.QtWidgets import QApplication

from ffmpeg_core import FFmpegWorker

_APP = QApplication.instance() or QApplication([])


def _capture(cmd, duration=0):
    worker = FFmpegWorker(cmd=cmd, duration=duration)
    logs = []
    progress = []
    worker.log.connect(logs.append)
    worker.progress.connect(progress.append)
    worker.run()
    return logs, progress


def test_identical_warnings_collapse_under_ten_signals():
    script = "import sys;[print('x',file=sys.stderr) for _ in range(100000)]"
    logs, _progress = _capture([sys.executable, "-c", script])
    assert len(logs) < 10
    assert any(line == "x" for line in logs)
    assert any("上一行重复 99999 次" in line for line in logs)


def test_progress_line_updates_bar_and_skips_log():
    line = "frame=10 fps=30 time=00:00:01.00 bitrate=1k speed=1.5x"
    script = "import sys; print(%r, file=sys.stderr); print('real warning', file=sys.stderr)" % line
    logs, progress = _capture([sys.executable, "-c", script], duration=10)
    assert line not in logs
    assert any(item == "real warning" for item in logs)
    assert progress and progress[-1] >= 10
