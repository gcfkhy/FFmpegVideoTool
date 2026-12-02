# -*- coding: utf-8 -*-
"""FFmpegWorker 子进程调用不依赖 Windows 专有常量。"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QApplication

from ffmpeg_core import FFmpegWorker, NO_WINDOW, command_for_popen

_APP = QApplication.instance() or QApplication([])


class _Sink(QObject):
    def __init__(self):
        super().__init__()
        self.results = []

    def on_finished(self, ok, msg):
        self.results.append((ok, msg))


def test_command_for_popen_inserts_nostdin_without_mutating():
    original = ["ffmpeg", "-y", "-i", "a.mp4"]
    run_cmd = command_for_popen(original)
    assert run_cmd == ["ffmpeg", "-nostdin", "-y", "-i", "a.mp4"]
    assert original == ["ffmpeg", "-y", "-i", "a.mp4"]
    assert command_for_popen(["ffmpeg.exe", "-nostdin", "-version"]) == [
        "ffmpeg.exe", "-nostdin", "-version"]
    assert command_for_popen([sys.executable, "-c", "pass"])[0] == sys.executable


def test_worker_fake_command_succeeds():
    script = "import sys; print('hello-from-stderr', file=sys.stderr)"
    worker = FFmpegWorker(cmd=[sys.executable, "-c", script], duration=0)
    sink = _Sink()
    worker.finished_signal.connect(sink.on_finished)
    worker.run()
    assert sink.results == [(True, "完成")]
    assert worker.steps[0]["cmd"] == [sys.executable, "-c", script]
    assert NO_WINDOW == 0 or os.name == "nt"
