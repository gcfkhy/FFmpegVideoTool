# -*- coding: utf-8 -*-
import os

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QPushButton, QLabel,
    QLineEdit, QListWidgetItem, QComboBox, QSpinBox, QCheckBox, QProgressBar,
    QPlainTextEdit, QGroupBox, QFileDialog, QScrollArea, QMessageBox,
)
from PySide6.QtCore import Qt

import debug_log
from app_log import logger
from ffmpeg_core import (
    FFmpegWrapper, NVENC_FALLBACK_NOTE, effective_use_nvenc, speed_index,
    speed_key_at,
)
from pdf_tools import font_path
from video_watermark import (
    VideoWatermarkWorker, collect_videos, probe_videos, is_marked,
    build_command, suggest_output,
)
from ui.theme import msg_info, msg_warn, msg_question
from ui.widgets import FileListWidget, _fill_speed_combo, _fix_input_heights

# ==================== 视频水印页签 ====================
class WatermarkTab(QWidget):
    def __init__(self, config, status_bar, parent=None):
        super().__init__(parent)
        self.config = config
        self.status_bar = status_bar
        self.worker = None
        self._init_ui()

    def _init_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("pageContent")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(14)

        # 文件卡片
        file_group = QGroupBox("文件列表")
        f_layout = QVBoxLayout(file_group)
        f_layout.setContentsMargins(0, 0, 0, 0)
        f_layout.setSpacing(10)
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.btn_add = QPushButton("＋ 添加文件")
        self.btn_add_dir = QPushButton("＋ 添加目录")
        self.btn_remove = QPushButton("－ 删除选中")
        self.btn_clear = QPushButton("× 清空")
        for btn in (self.btn_add, self.btn_add_dir, self.btn_remove,
                    self.btn_clear):
            toolbar.addWidget(btn)
        toolbar.addStretch()
        f_layout.addLayout(toolbar)

        hint = QLabel("拖入视频即可添加；已加水印的文件可自动跳过")
        hint.setObjectName("info")
        f_layout.addWidget(hint)

        # 文件列表
        self.file_list = FileListWidget(
            empty_text="拖拽视频到此处\n或点击「添加文件」")
        self.file_list.setMinimumHeight(200)
        f_layout.addWidget(self.file_list, 1)
        layout.addWidget(file_group)

        # 参数
        params = QGroupBox("水印设置")
        g = QGridLayout(params)
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(12)
        g.setVerticalSpacing(12)
        g.addWidget(QLabel("水印文字:"), 0, 0)
        self.txt_text = QLineEdit("示例水印文字")
        g.addWidget(self.txt_text, 0, 1)
        g.addWidget(QLabel("颜色:"), 0, 2)
        self.txt_color = QLineEdit("#FF0000")
        g.addWidget(self.txt_color, 0, 3)
        g.addWidget(QLabel("字号:"), 1, 0)
        self.spn_size = QSpinBox()
        self.spn_size.setRange(8, 200)
        self.spn_size.setValue(40)
        g.addWidget(self.spn_size, 1, 1)
        g.addWidget(QLabel("透明度(%):"), 1, 2)
        self.spn_alpha = QSpinBox()
        self.spn_alpha.setRange(5, 100)
        self.spn_alpha.setValue(30)
        g.addWidget(self.spn_alpha, 1, 3)
        g.addWidget(QLabel("出现频率:"), 2, 0)
        self.spn_freq = QSpinBox()
        self.spn_freq.setRange(1, 30)
        self.spn_freq.setValue(7)
        g.addWidget(self.spn_freq, 2, 1)
        g.addWidget(QLabel("视频码率:"), 2, 2)
        self.spn_bitrate = QSpinBox()
        self.spn_bitrate.setRange(500, 50000)
        self.spn_bitrate.setValue(2000)
        self.spn_bitrate.setSuffix(" kbps")
        g.addWidget(self.spn_bitrate, 2, 3)
        g.addWidget(QLabel("编码速度:"), 3, 0)
        self.cmb_speed = QComboBox()
        _fill_speed_combo(self.cmb_speed, self.config)
        g.addWidget(self.cmb_speed, 3, 1)
        self.chk_skip = QCheckBox("跳过已加水印的视频（按元数据标记识别）")
        self.chk_skip.setChecked(True)
        g.addWidget(self.chk_skip, 4, 0, 1, 2)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(QLabel("输出方式:"))
        self.cmb_output = QComboBox()
        self.cmb_output.addItems(["替换原文件", "另存为新文件"])
        row.addWidget(self.cmb_output)
        row.addStretch()
        g.addLayout(row, 4, 2, 1, 2)
        g.setColumnStretch(1, 1)
        layout.addWidget(params)

        # 开始按钮 + 取消按钮
        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        self.btn_start = QPushButton("开始加水印")
        self.btn_start.setObjectName("primary")
        self.btn_start.setMinimumHeight(44)
        self.btn_cancel = QPushButton("取消")
        self.btn_cancel.setObjectName("cancel")
        self.btn_cancel.setMinimumHeight(44)
        self.btn_cancel.setVisible(False)
        btn_row.addWidget(self.btn_start, 1)
        btn_row.addWidget(self.btn_cancel)
        layout.addLayout(btn_row)

        # 进度与日志
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        layout.addWidget(self.progress)
        self.log = QPlainTextEdit()
        self.log.setMaximumBlockCount(2000)
        self.log.setMaximumHeight(140)
        self.log.setReadOnly(True)
        self.log.setPlaceholderText("处理日志会显示在这里")
        layout.addWidget(self.log)

        # 信号
        self.btn_add.clicked.connect(self._add_files)
        self.btn_add_dir.clicked.connect(self._add_dir)
        self.btn_remove.clicked.connect(self._remove_selected)
        self.btn_clear.clicked.connect(self.file_list.clear)
        self.btn_start.clicked.connect(self._start)
        self.btn_cancel.clicked.connect(self._cancel)
        self.file_list.files_dropped.connect(self._add_paths)
        _fix_input_heights(content)

        # 内容装入滚动区域，窗口不够高时可滚动，避免卡片被挤压导致控件重叠
        scroll.setWidget(content)
        outer.addWidget(scroll)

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
            item = QListWidgetItem(f"{os.path.basename(f)}")
            item.setData(Qt.UserRole, f)
            self.file_list.addItem(item)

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
        jobs = []
        skipped = 0
        self.log.clear()
        requested_nvenc = self.config.get("use_nvenc", True)
        use_nvenc = effective_use_nvenc(FFmpegWrapper(ffmpeg, ffprobe), requested_nvenc)
        if requested_nvenc and not use_nvenc:
            self.log.appendPlainText(NVENC_FALLBACK_NOTE)
            debug_log.write(NVENC_FALLBACK_NOTE)
        probes = probe_videos(ffprobe, files)
        speed = speed_key_at(self.cmb_speed.currentIndex())
        for f, probe in zip(files, probes):
            if not probe:
                self.log.appendPlainText(f"✗ 无法读取视频流，跳过: {f}")
                skipped += 1
                continue
            if self.chk_skip.isChecked() and is_marked(probe):
                self.log.appendPlainText(f"– 已加水印，跳过: {f}")
                skipped += 1
                continue
            temp = suggest_output(f, as_new)
            cmd, dur, extras = build_command(
                ffmpeg, f, temp, font_path(), probe,
                text=self.txt_text.text().strip() or "水印",
                color=self.txt_color.text().strip() or "#FF0000",
                fontsize=self.spn_size.value(),
                alpha=self.spn_alpha.value() / 100,
                frequency_factor=self.spn_freq.value(),
                video_bitrate_k=self.spn_bitrate.value(),
                codec=self.config.get("default_codec", "hevc_nvenc"),
                use_nvenc=use_nvenc,
                speed=speed,
            )
            jobs.append((f, temp, not as_new, cmd, dur, extras))

        if not jobs:
            msg_info(
                self, "提示", "没有需要处理的文件"
                + (f"（跳过 {skipped} 个）" if skipped else ""))
            return

        if not as_new:
            ret = msg_question(
                self, "确认",
                f"将替换 {len(jobs)} 个原视频文件（不可恢复），是否继续？",
                QMessageBox.Yes | QMessageBox.No)
            if ret != QMessageBox.Yes:
                for job in jobs:
                    extras = job[5] if len(job) > 5 else []
                    for path in extras:
                        try:
                            if path and os.path.exists(path):
                                os.remove(path)
                        except Exception:
                            logger.debug("取消前删除水印临时文件失败", exc_info=True)
                return

        self.worker = VideoWatermarkWorker(jobs)
        self.worker.progress.connect(self.progress.setValue)
        self.worker.file_progress.connect(
            lambda pct: self.status_bar.showMessage(f"当前文件进度 {pct}%"))
        self.worker.log.connect(self.log.appendPlainText)
        self.worker.finished_signal.connect(self._on_finished)
        self.btn_start.setEnabled(False)
        self.btn_start.setText("处理中...")
        self.btn_cancel.setVisible(True)
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.log.appendPlainText(f"共 {len(jobs)} 个文件待处理"
                                 + (f"，跳过 {skipped} 个" if skipped else ""))
        self.worker.start()

    def sync_speed(self, speed):
        self.cmb_speed.setCurrentIndex(speed_index(speed))

    def _cancel(self):
        if self.worker and self.worker.isRunning():
            self.btn_cancel.setEnabled(False)
            self.btn_cancel.setText("取消中...")
            self.worker.cancel()

    def _on_finished(self, success, msg):
        self.btn_start.setEnabled(True)
        self.btn_start.setText("开始加水印")
        self.btn_cancel.setVisible(False)
        self.btn_cancel.setEnabled(True)
        self.btn_cancel.setText("取消")
        self.status_bar.showMessage("")
        if success:
            self.progress.setValue(100)
            msg_info(self, "成功", msg)
        else:
            msg_warn(self, "失败", msg)
