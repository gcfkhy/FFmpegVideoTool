# -*- coding: utf-8 -*-
"""取消或失败后删除本次写出的半成品，保留更早的同名文件。"""
import os
import sys
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import debug_log
from PySide6.QtWidgets import QApplication

from ffmpeg_core import FFmpegWorker

_APP = QApplication.instance() or QApplication([])


def _isolate_log(monkeypatch, tmp_path):
    monkeypatch.setattr(debug_log, "_path_cache", str(tmp_path / "merge_debug_log.txt"))
    monkeypatch.setattr(debug_log, "_last_line", None)
    monkeypatch.setattr(debug_log, "_repeat", 0)


def _run(cmd, outputs):
    worker = FFmpegWorker(cmd=cmd, duration=0, outputs=outputs)
    logs = []
    worker.log.connect(logs.append)
    worker.run()
    return worker, logs


def test_failure_deletes_output_written_this_run(tmp_path, monkeypatch):
    _isolate_log(monkeypatch, tmp_path)
    out = tmp_path / "out.mp4"
    script = "import sys; open(sys.argv[1], 'wb').write(b'partial'); raise SystemExit(1)"
    _worker, logs = _run([sys.executable, "-c", script, str(out)], [str(out)])
    assert not out.exists()
    assert not list(tmp_path.glob(".mediakit_*"))


def test_cancel_deletes_output_written_this_run(tmp_path, monkeypatch):
    _isolate_log(monkeypatch, tmp_path)
    out = tmp_path / "out.mp4"
    script = "import sys, time; open(sys.argv[1], 'wb').write(b'partial'); time.sleep(30)"
    worker = FFmpegWorker(
        cmd=[sys.executable, "-c", script, str(out)], outputs=[str(out)])

    def killer():
        for _ in range(100):
            if list(tmp_path.glob(".mediakit_*/output.mp4")):
                worker.cancel()
                return
            time.sleep(0.05)
        worker.cancel()

    thread = threading.Thread(target=killer)
    thread.start()
    worker.run()
    thread.join(5)
    assert worker._cancelled
    assert not out.exists()
    assert not list(tmp_path.glob(".mediakit_*"))


def test_failure_keeps_file_older_than_this_run(tmp_path, monkeypatch):
    _isolate_log(monkeypatch, tmp_path)
    out = tmp_path / "out.mp4"
    out.write_bytes(b"keep-me")
    old = time.time() - 30
    os.utime(out, (old, old))
    script = "import sys; raise SystemExit(1)"
    _run([sys.executable, "-c", script], [str(out)])
    assert out.read_bytes() == b"keep-me"


def test_failure_after_open_keeps_recent_output(tmp_path):
    out = tmp_path / "old.mp4"
    out.write_bytes(b"original")
    script = "import sys; open(sys.argv[1], 'wb').write(b'partial'); raise SystemExit(1)"
    _run([sys.executable, "-c", script, str(out)], [str(out)])
    assert out.read_bytes() == b"original"
    assert not list(tmp_path.glob(".mediakit_*"))


def test_publish_failure_is_reported_and_does_not_delete_old_file(tmp_path, monkeypatch):
    out = tmp_path / "locked.mp4"
    out.write_bytes(b"old")
    script = "import sys; open(sys.argv[1], 'wb').write(b'new')"

    def deny(*args):
        raise PermissionError("locked")

    monkeypatch.setattr(os, "replace", deny)
    worker = FFmpegWorker([sys.executable, "-c", script, str(out)], outputs=[str(out)])
    assert worker.execute() == (False, "locked")
    assert out.read_bytes() == b"old"
    assert not list(tmp_path.glob(".mediakit_*"))
