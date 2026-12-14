# -*- coding: utf-8 -*-
"""合并与压缩页签共用的进度、日志和取消状态。"""
from PySide6.QtWidgets import QWidget, QFileDialog

from ui.theme import msg_info, msg_warn


class BaseTaskTab(QWidget):
    def __init__(self, config, status_bar, parent=None):
        super().__init__(parent)
        self.config = config
        self.status_bar = status_bar
        self.worker = None

    def start_button(self):
        raise NotImplementedError

    def start_button_text(self):
        return "开始"

    def success_title(self):
        return "成功"

    def finished_success_text(self, msg):
        return msg

    def finished_failure_text(self, msg):
        return msg

    def _on_success_extra(self, success, msg):
        """返回 True 时不再弹出基类的完成对话框。"""
        return False

    def _arm_running_ui(self):
        self.body.setEnabled(False)
        self.taskbar.begin(self.worker)
        button = self.start_button()
        button.setEnabled(False)
        button.setText("处理中…")
        self.btn_cancel.setVisible(True)
        self.btn_cancel.setEnabled(True)
        self.btn_cancel.setText("取消")
        self.progress.setVisible(True)
        self.progress.setValue(0)

    def _finish_ui_reset(self):
        self.body.setEnabled(True)
        self.taskbar.end()
        button = self.start_button()
        button.setEnabled(True)
        button.setText(self.start_button_text())
        self.btn_cancel.setVisible(False)
        self.btn_cancel.setEnabled(True)
        self.btn_cancel.setText("取消")

    def _cancel_task(self):
        if self.worker and self.worker.isRunning():
            self.btn_cancel.setEnabled(False)
            self.btn_cancel.setText("取消中...")
            self.worker.cancel()

    def _on_progress(self, pct):
        self.progress.setValue(pct)

    def _on_log(self, msg):
        self.log.appendPlainText(msg)

    def _on_finished(self, success, msg):
        self._finish_ui_reset()
        if self._on_success_extra(success, msg):
            return
        if success:
            self.progress.setValue(100)
            msg_info(self, self.success_title(), self.finished_success_text(msg))
        else:
            msg_warn(self, "失败", self.finished_failure_text(msg))

    def _browse_output(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "选择输出文件", "", "MP4 文件 (*.mp4);;MKV 文件 (*.mkv);;所有文件 (*)"
        )
        if path:
            self.txt_output.setText(path)
