# -*- coding: utf-8 -*-
import os
from ui import theme
from ui.controls import (
    Check, label, button, row, card, heading, field, page, speeds, finish_page, spin, combo,
)
from ui.controls import WatermarkPreview

from PySide6.QtWidgets import QWidget, QLineEdit, QFileDialog, QMessageBox, QColorDialog
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor

from ffmpeg_core import speed_index, speed_key_at
from pdf_tools import font_path
from video_watermark import (
    WatermarkBatch, collect_videos, suggest_output,
)
from ui.theme import msg_info, msg_warn, msg_question
from ui.widgets import FileListWidget, make_media_item, schedule_durations

# ==================== 视频水印页签 ====================
class WatermarkTab(QWidget):
    def __init__(self, config, status_bar, parent=None):
        super().__init__(parent)
        self.config = config
        self.status_bar = status_bar
        self.worker = None
        self._init_ui()

    def _init_ui(self):
        box = page(self)
        self.btn_add = button("添加文件", "add", "add")
        self.btn_add_dir = button("添加目录", "folder")
        self.btn_remove = button("移除", "x")
        self.btn_clear = button("", "trash", "tiny", "清空列表")
        box.addWidget(heading("视频列表", None, self.btn_remove, self.btn_clear,
                              self.btn_add_dir, self.btn_add))
        self.file_list = FileListWidget(empty_text="拖入视频或点击选择文件")
        self.file_list.setFixedHeight(146)
        box.addWidget(card(self.file_list, inset=1))
        self.txt_text = QLineEdit("示例水印文字")
        self.txt_color = QLineEdit("#FF0000")
        self.btn_color = button("", role="secondary", tip="选择颜色")
        self.btn_color.setFixedSize(38, 34)
        self.spn_size = spin(8, 200, 40, " px")
        self.spn_alpha = spin(5, 100, 30, "%")
        self.spn_freq = spin(1, 30, 7)
        self.lbl_freq = label("", "muted")
        self.spn_bitrate = spin(500, 50000, 2000, " kbps")
        self.cmb_speed = speeds(self.config)
        self.chk_skip = Check("跳过已加水印的视频")
        self.chk_skip.setChecked(True)
        self.cmb_output = combo(["替换原文件", "另存为新文件"], 1)
        self.lbl_replace_warn = label("将覆盖原文件", "warning")
        self._sync_freq_hint(7)
        self._sync_color_swatch()
        self._sync_output_warning()
        self.preview = WatermarkPreview(self)
        box.addWidget(heading("水印与预览", None, label("位置示意，实际按设定频率变换")))
        props = card(row("水印文字", (self.txt_text, 1), height=50),
                     row("文字颜色", (self.txt_color, 1), self.btn_color, height=50),
                     row("字号", self.spn_size, None, "不透明度", self.spn_alpha, height=50),
                     row("出现频率", self.spn_freq, None, self.lbl_freq, height=50))
        box.addWidget(row((props, 6), (self.preview, 5), gap=14))
        box.addWidget(heading("输出设置", None, self.lbl_replace_warn, self.chk_skip))
        box.addWidget(card(row("保存方式", self.cmb_output, None, "视频码率", self.spn_bitrate,
                               height=54), field("编码速度", self.cmb_speed)))
        box.addStretch()
        self.btn_start = button("开始加水印", "play", "primary")
        finish_page(self, self.btn_start, "正在添加水印")
        self.btn_add.clicked.connect(self._add_files)
        self.btn_add_dir.clicked.connect(self._add_dir)
        self.btn_remove.clicked.connect(self._remove_selected)
        self.btn_clear.clicked.connect(self._ask_clear)
        self.btn_start.clicked.connect(self._start)
        self.btn_cancel.clicked.connect(self._cancel)
        self.file_list.files_dropped.connect(self._add_paths)
        self.file_list.browse_requested.connect(self._add_files)
        self.file_list.remove_requested.connect(self._remove_selected)
        self.file_list.details_changed.connect(self.preview.update)
        self.file_list.currentRowChanged.connect(self.preview.update)
        self.btn_color.clicked.connect(self._pick_watermark_color)
        self.txt_color.textChanged.connect(self._sync_color_swatch)
        self.spn_freq.valueChanged.connect(self._sync_freq_hint)
        self.cmb_output.currentIndexChanged.connect(self._sync_output_warning)
        for control in (self.txt_text, self.txt_color):
            control.textChanged.connect(self.preview.update)
        for control in (self.spn_size, self.spn_alpha):
            control.valueChanged.connect(self.preview.update)

    def _ask_clear(self):
        if self.file_list.count() and msg_question(
                self, "清空文件列表？", "磁盘上的原文件会保留。",
                confirm_text="清空列表") == QMessageBox.Yes:
            self.file_list.clear()

    def _add_files(self):
        last_dir = self.config.get("last_output_dir", "")
        files, _ = QFileDialog.getOpenFileNames(
            self, "选择视频文件", last_dir,
            "视频文件 (*.mp4 *.mkv *.avi *.mov *.flv *.ts *.wmv);;所有文件 (*)")
        if files:
            self._add_paths(files)
            self.config.set("last_output_dir", os.path.dirname(files[0]))

    def _add_dir(self):
        d = QFileDialog.getExistingDirectory(self, "选择目录（递归扫描视频）")
        if d:
            self._add_paths([d])

    def _add_paths(self, paths):
        existing = {self.file_list.item(i).data(Qt.UserRole)
                    for i in range(self.file_list.count())}
        for f in collect_videos(paths):
            if f in existing:
                continue
            self.file_list.addItem(make_media_item(f))
        schedule_durations(self.file_list, self.config)

    def _remove_selected(self):
        for item in reversed(self.file_list.selectedItems()):
            self.file_list.takeItem(self.file_list.row(item))

    def _start(self):
        files = [self.file_list.item(i).data(Qt.UserRole)
                 for i in range(self.file_list.count())]
        if not files:
            msg_warn(self, "提示", "请先添加视频文件")
            return
        ffmpeg = self.config.get("ffmpeg_path", "")
        ffprobe = self.config.get("ffprobe_path", "")
        if not ffmpeg or not os.path.exists(ffmpeg):
            msg_warn(self, "提示", "未找到可用的 FFmpeg")
            return

        as_new = self.cmb_output.currentIndex() == 1
        targets = [suggest_output(path, True) for path in files] if as_new else files
        if as_new:
            sources = {os.path.normcase(os.path.realpath(p)) for p in files}
            if any(os.path.normcase(os.path.realpath(p)) in sources for p in targets):
                msg_warn(self, "输出冲突", "输出文件与批次内的源文件重名，请分开处理。")
                return
        existing = sum(os.path.isfile(p) for p in targets)
        if existing and msg_question(
                self, "确认替换文件？",
                f"最多将替换 {existing} 个{'同名输出' if as_new else '原视频'}文件，是否继续？",
                confirm_text="替换文件" if as_new else "替换原视频") != QMessageBox.Yes:
            return
        self.log.clear()
        options = dict(
            text=self.txt_text.text().strip() or "水印",
            color=self.txt_color.text().strip() or "#FF0000",
            fontsize=self.spn_size.value(), alpha=self.spn_alpha.value()/100,
            frequency_factor=self.spn_freq.value(), video_bitrate_k=self.spn_bitrate.value(),
            codec=self.config.get("default_codec", "hevc"),
            audio_bitrate_k=self.config.get("default_audio_bitrate", 128),
            use_nvenc=self.config.get("use_nvenc", True),
            speed=speed_key_at(self.cmb_speed.currentIndex()),
        )
        self.worker = WatermarkBatch(files, ffmpeg, ffprobe, font_path(), as_new,
                                     self.chk_skip.isChecked(), options)
        self.worker.progress.connect(self.progress.setValue)
        self.worker.log.connect(self.log.appendPlainText)
        self.worker.finished_signal.connect(self._on_finished)
        self.body.setEnabled(False)
        self.taskbar.begin(self.worker)
        self.btn_start.setEnabled(False)
        self.btn_start.setText("处理中…")
        self.btn_cancel.setVisible(True)
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.log.appendPlainText(f"共选择 {len(files)} 个视频")
        self.worker.start()

    def sync_speed(self, speed):
        self.cmb_speed.setCurrentIndex(speed_index(speed))

    def refresh_theme_chrome(self):
        self.file_list.refresh_empty_icon()
        self.file_list.viewport().update()
        self._sync_color_swatch()

    def _sync_freq_hint(self, value):
        # 与 generate_positions 里的 interval 公式一致，只用于界面说明。
        interval = max(30, min(180, 180 / max(int(value), 1)))
        self.lbl_freq.setText("约每 %d 秒出现一次" % int(interval))

    def _sync_output_warning(self, _index=None):
        self.lbl_replace_warn.setVisible(self.cmb_output.currentIndex() == 0)

    def _sync_color_swatch(self, *_args):
        from ui.theme import THEMES, UI_THEME

        theme = THEMES.get(UI_THEME, THEMES["light"])
        color = QColor(self.txt_color.text().strip())
        if not color.isValid():
            color = QColor("#FF0000")
        self.btn_color.setStyleSheet(
            "QPushButton { background-color: %s; border: 1px solid %s; "
            "border-radius: 8px; padding: 0px; min-height: 0px; }"
            "QPushButton:hover { border-color: %s; }"
            % (color.name(), theme["BORDER"], theme["ACCENT"])
        )

    def _pick_watermark_color(self):
        current = QColor(self.txt_color.text().strip())
        if not current.isValid():
            current = QColor("#FF0000")
        picked = QColorDialog.getColor(current, self, "选择水印颜色")
        if picked.isValid():
            self.txt_color.setText(picked.name().upper())

    def _cancel(self):
        if self.worker and self.worker.isRunning():
            self.btn_cancel.setEnabled(False)
            self.btn_cancel.setText("取消中...")
            self.worker.cancel()

    def _on_finished(self, success, msg):
        self.taskbar.end()
        self.body.setEnabled(True)
        self.btn_start.setEnabled(True)
        self.btn_start.setText("开始加水印")
        self.btn_cancel.setVisible(False)
        self.btn_cancel.setEnabled(True)
        self.btn_cancel.setText("取消")
        if self.status_bar is not None:
            self.status_bar.showMessage("")
        if success:
            self.progress.setValue(100)
            msg_info(self, "成功", msg)
        else:
            msg_warn(self, "失败", msg)
