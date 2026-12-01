# -*- coding: utf-8 -*-
"""合并/压缩基类的按钮、进度和取消状态。"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PySide6.QtWidgets import QApplication

_APP = QApplication.instance() or QApplication([])


class _FakeWorker:
    def __init__(self, running=True):
        self.running = running
        self.cancelled = False

    def isRunning(self):
        return self.running

    def cancel(self):
        self.cancelled = True


def _compress(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from config import Config
    from ui.tabs.compress_tab import CompressTab
    return CompressTab(Config(), None)


def _merge(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from config import Config
    from ui.tabs.merge_tab import MergeTab
    return MergeTab(Config(), None)


def test_compress_arm_reset_and_cancel(tmp_path, monkeypatch):
    tab = _compress(tmp_path, monkeypatch)
    tab.show()
    assert tab.btn_compress.isEnabled()
    assert tab.btn_compress.text() == "开始压缩"
    assert not tab.btn_cancel.isVisible()

    tab._arm_running_ui()
    assert not tab.btn_compress.isEnabled()
    assert tab.btn_compress.text() == "处理中..."
    assert tab.btn_cancel.isVisible()
    assert tab.btn_cancel.isEnabled()
    assert tab.btn_cancel.text() == "取消"
    assert tab.progress.isVisible()
    assert tab.progress.value() == 0

    tab._finish_ui_reset()
    assert tab.btn_compress.isEnabled()
    assert tab.btn_compress.text() == "开始压缩"
    assert not tab.btn_cancel.isVisible()
    assert tab.btn_cancel.isEnabled()
    assert tab.btn_cancel.text() == "取消"

    idle = _FakeWorker(running=False)
    tab.worker = idle
    tab._cancel_task()
    assert not idle.cancelled
    assert tab.btn_cancel.text() == "取消"

    running = _FakeWorker(running=True)
    tab.worker = running
    tab._cancel_task()
    assert running.cancelled
    assert not tab.btn_cancel.isEnabled()
    assert tab.btn_cancel.text() == "取消中..."


def test_compress_finished_uses_compress_copy(tmp_path, monkeypatch):
    import ui.tabs.base_task_tab as base
    calls = []
    monkeypatch.setattr(base, "msg_info", lambda *args: calls.append(("info", args)))
    monkeypatch.setattr(base, "msg_warn", lambda *args: calls.append(("warn", args)))
    tab = _compress(tmp_path, monkeypatch)
    tab._arm_running_ui()
    tab._on_finished(True, "完成")
    assert tab.btn_compress.isEnabled()
    assert tab.btn_compress.text() == "开始压缩"
    assert tab.progress.value() == 100
    assert calls == [("info", (tab, "成功", "压缩完成\n完成"))]

    calls.clear()
    tab._arm_running_ui()
    tab._on_finished(False, "出错")
    assert tab.progress.value() == 0
    assert calls == [("warn", (tab, "失败", "压缩失败\n出错"))]


def test_merge_buttons_and_keeps_own_finished_copy(tmp_path, monkeypatch):
    import ui.tabs.merge_tab as merge_mod
    calls = []
    monkeypatch.setattr(merge_mod, "msg_info", lambda *args: calls.append(("info", args)))
    monkeypatch.setattr(merge_mod, "msg_warn", lambda *args: calls.append(("warn", args)))
    tab = _merge(tmp_path, monkeypatch)
    tab.show()
    assert tab.btn_merge.text() == "开始合并"
    tab._arm_running_ui()
    assert tab.btn_merge.text() == "处理中..."
    assert tab.btn_cancel.isVisible()
    tab._on_finished(True, "完成")
    assert tab.btn_merge.isEnabled()
    assert tab.btn_merge.text() == "开始合并"
    assert not tab.btn_cancel.isVisible()
    assert tab.progress.value() == 100
    kind, args = calls[0]
    assert kind == "info"
    assert args[1] == "成功"
    assert args[2].startswith("合并完成\n完成")
    assert "诊断日志:" in args[2]
