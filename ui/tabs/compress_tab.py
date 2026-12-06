# -*- coding: utf-8 -*-
import os
import shutil

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QPushButton, QLabel,
    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QProgressBar,
    QPlainTextEdit, QGroupBox, QFileDialog, QScrollArea, QSizePolicy,
    QMessageBox,
)
from PySide6.QtCore import Qt

import debug_log
from ffmpeg_core import (
    CODEC_LABELS, FFmpegWrapper, FFmpegWorker, NVENC_FALLBACK_NOTE, SPEED_LABELS,
    codec_family_at, codec_family_index, effective_use_nvenc, encoder_label,
    resolve_encoder, speed_index, speed_key_at,
)
from ui.tabs.base_task_tab import BaseTaskTab
from ui.theme import msg_info, msg_question, msg_warn
from ui.widgets import (
    DropLineEdit, _fill_speed_combo, _fix_input_heights,
    form_label, set_role, hug_cards,
)

# ==================== 压缩页签 ====================
class CompressTab(BaseTaskTab):
    def start_button(self):
        return self.btn_compress

    def start_button_text(self):
        return "开始压缩"

    def finished_success_text(self, msg):
        return f"压缩完成\n{msg}"

    def finished_failure_text(self, msg):
        return f"压缩失败\n{msg}"

    def __init__(self, config, status_bar, parent=None):
        super().__init__(config, status_bar, parent)
        self.file_info = None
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
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(16)

        # 文件选择
        file_group = QGroupBox("文件")
        file_layout = QGridLayout(file_group)
        file_layout.setContentsMargins(0, 0, 0, 0)
        file_layout.setHorizontalSpacing(16)
        file_layout.setVerticalSpacing(8)
        file_layout.addWidget(form_label("源文件:"), 0, 0)
        self.txt_input = DropLineEdit()
        self.txt_input.setPlaceholderText("可拖拽文件到此处")
        self.btn_browse_in = QPushButton("浏览...")
        set_role(self.btn_browse_in, "secondary")
        file_layout.addWidget(self.txt_input, 0, 1)
        file_layout.addWidget(self.btn_browse_in, 0, 2)
        file_layout.addWidget(form_label("输出文件:"), 1, 0)
        self.txt_output = QLineEdit()
        self.txt_output.setPlaceholderText("留空则默认与源文件同目录")
        self.btn_browse_out = QPushButton("浏览...")
        set_role(self.btn_browse_out, "secondary")
        file_layout.addWidget(self.txt_output, 1, 1)
        file_layout.addWidget(self.btn_browse_out, 1, 2)
        file_layout.setColumnStretch(1, 1)
        layout.addWidget(file_group)

        # 压缩设置
        settings_group = QGroupBox("压缩设置")
        s_layout = QGridLayout(settings_group)
        s_layout.setContentsMargins(0, 0, 0, 0)
        s_layout.setHorizontalSpacing(16)
        s_layout.setVerticalSpacing(8)
        s_layout.addWidget(form_label("输出格式:"), 0, 0)
        self.cmb_format = QComboBox()
        self.cmb_format.addItems(["同源格式", "MP4", "MKV", "AVI", "TS"])
        s_layout.addWidget(self.cmb_format, 0, 1)
        s_layout.addWidget(form_label("视频编码:"), 1, 0)
        self.cmb_codec = QComboBox()
        self.cmb_codec.addItems(list(CODEC_LABELS))
        self.cmb_codec.setCurrentIndex(
            codec_family_index(self.config.get("default_codec", "hevc")))
        self.cmb_codec.setToolTip("用显卡还是软件编码，按设置页的「使用 NVENC 硬件编码」")
        s_layout.addWidget(self.cmb_codec, 1, 1)
        s_layout.addWidget(form_label("编码速度:"), 2, 0)
        self.cmb_speed = QComboBox()
        _fill_speed_combo(self.cmb_speed, self.config)
        s_layout.addWidget(self.cmb_speed, 2, 1)
        s_layout.addWidget(form_label("目标大小:"), 3, 0)
        size_row = QHBoxLayout()
        size_row.setSpacing(8)
        self.cmb_size = QComboBox()
        self.cmb_size.addItems(["500 MB", "1 GB", "2 GB", "自定义"])
        self.cmb_size.setCurrentText("1 GB")
        self.cmb_size.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.lbl_custom = QLabel("自定义:")
        self.lbl_custom.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.txt_custom = QSpinBox()
        self.txt_custom.setRange(10, 99999)
        self.txt_custom.setValue(1024)
        self.txt_custom.setSuffix(" MB")
        self.txt_custom.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.lbl_custom.setVisible(False)
        self.txt_custom.setVisible(False)
        size_row.addWidget(self.cmb_size, 1)
        size_row.addWidget(self.lbl_custom)
        size_row.addWidget(self.txt_custom, 1)
        s_layout.addLayout(size_row, 3, 1)
        s_layout.addWidget(form_label("音频码率:"), 4, 0)
        self.spn_audio = QSpinBox()
        self.spn_audio.setRange(32, 512)
        self.spn_audio.setValue(128)
        self.spn_audio.setSuffix(" kbps")
        self.spn_audio.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        s_layout.addWidget(self.spn_audio, 4, 1)
        s_layout.setColumnStretch(1, 1)
        layout.addWidget(settings_group)

        # 文件信息
        info_group = QGroupBox("文件信息")
        info_layout = QVBoxLayout(info_group)
        info_layout.setContentsMargins(0, 0, 0, 0)
        self.lbl_info = QLabel("尚未选择文件。选择或拖入视频后，这里会显示分辨率、时长、大小和编码。")
        self.lbl_info.setObjectName("info")
        self.lbl_info.setWordWrap(True)
        info_layout.addWidget(self.lbl_info)
        layout.addWidget(info_group)

        # 开始按钮 + 取消按钮
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.btn_compress = QPushButton("开始压缩")
        self.btn_compress.setObjectName("primary")
        self.btn_compress.setMinimumHeight(40)
        self.btn_compress.setCursor(Qt.PointingHandCursor)
        self.btn_cancel = QPushButton("取消")
        self.btn_cancel.setObjectName("cancel")
        self.btn_cancel.setMinimumHeight(40)
        self.btn_cancel.setVisible(False)
        btn_row.addWidget(self.btn_compress, 1)
        btn_row.addWidget(self.btn_cancel)
        layout.addLayout(btn_row)

        # 进度：放在开始按钮和日志之间，空闲时也占位
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setFormat("%p%")
        layout.addWidget(self.progress)

        # 日志占满窗口剩下的高度；窗口不够时整页滚动
        self.log = QPlainTextEdit()
        self.log.setMaximumBlockCount(2000)
        self.log.setMinimumHeight(120)
        self.log.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.log.setReadOnly(True)
        self.log.setPlaceholderText("处理日志会显示在这里")
        layout.addWidget(self.log, 1)

        # 信号
        self.btn_browse_in.clicked.connect(self._browse_input)
        self.btn_browse_out.clicked.connect(self._browse_output)
        self.btn_compress.clicked.connect(self._start_compress)
        self.btn_cancel.clicked.connect(self._cancel_task)
        self.cmb_size.currentTextChanged.connect(self._on_size_changed)
        self.txt_input.textChanged.connect(self._on_input_changed)
        self.txt_input.file_dropped.connect(self._on_file_dropped)
        self.cmb_format.currentTextChanged.connect(self._update_output_ext)
        content.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        hug_cards(content)
        _fix_input_heights(content)

        # 内容装入滚动区域，窗口不够高时可滚动，不再挤压重叠
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

    def _on_size_changed(self, text):
        is_custom = text == "自定义"
        self.lbl_custom.setVisible(is_custom)
        self.txt_custom.setVisible(is_custom)

    def _on_file_dropped(self, path):
        self.txt_input.setText(path)
        self.config.set("last_output_dir", os.path.dirname(path))

    def _browse_input(self):
        last_dir = self.config.get("last_output_dir", "")
        path, _ = QFileDialog.getOpenFileName(
            self, "选择源文件", last_dir,
            "视频文件 (*.mp4 *.mkv *.flv *.avi *.ts *.mov *.wmv);;所有文件 (*)"
        )
        if path:
            self.txt_input.setText(path)
            self.config.set("last_output_dir", os.path.dirname(path))

    def _on_input_changed(self):
        path = self.txt_input.text().strip()
        if path and os.path.exists(path):
            self._probe_file(path)
            self._update_output_path()

    def _probe_file(self, path):
        ff = FFmpegWrapper(
            self.config.get("ffmpeg_path", ""),
            self.config.get("ffprobe_path", "")
        )
        info = ff.parse_probe(ff.probe(path))
        if info:
            self.file_info = info
            size = os.path.getsize(path)
            dur = FFmpegWrapper.format_duration(info["duration"])
            res = f"{info['video']['width']}x{info['video']['height']}"
            codec = info["video"]["codec"]
            fps = (info.get("video") or {}).get("avg_fps") or 0
            if fps and abs(fps - round(fps)) < 0.05:
                fps_txt = f"  |  帧率: {int(round(fps))} fps"
            elif fps:
                fps_txt = f"  |  帧率: {fps:.2f} fps"
            else:
                fps_txt = ""
            self.lbl_info.setText(
                f"分辨率: {res}  |  时长: {dur}  |  "
                f"大小: {FFmpegWrapper.format_size(size)}  |  编码: {codec}{fps_txt}"
            )
            self.lbl_info.setObjectName("info")
            self.lbl_info.setProperty("tone", "")
        else:
            self.file_info = None
            self.lbl_info.setText("无法读取文件信息")
            self.lbl_info.setObjectName("warning")
            self.lbl_info.setProperty("tone", "")
        self.style().unpolish(self.lbl_info)
        self.style().polish(self.lbl_info)

    def _update_output_path(self):
        input_path = self.txt_input.text().strip()
        if not input_path:
            return
        base = os.path.splitext(input_path)[0]
        ext = self._get_output_ext()
        self.txt_output.setText(f"{base}_compressed{ext}")

    def _update_output_ext(self):
        if self.txt_output.text().strip():
            path = self.txt_output.text().strip()
            base = os.path.splitext(path)[0]
            self.txt_output.setText(f"{base}{self._get_output_ext()}")

    def _get_output_ext(self):
        fmt = self.cmb_format.currentText()
        if fmt == "同源格式":
            input_path = self.txt_input.text().strip()
            if input_path:
                return os.path.splitext(input_path)[1]
            return ".mp4"
        ext_map = {"MP4": ".mp4", "MKV": ".mkv", "AVI": ".avi", "TS": ".ts"}
        return ext_map.get(fmt, ".mp4")

    def _get_target_size_mb(self):
        text = self.cmb_size.currentText()
        if text == "自定义":
            return self.txt_custom.value()
        if text == "500 MB":
            return 500
        if text == "1 GB":
            return 1024
        if text == "2 GB":
            return 2048
        return 1024

    def _get_codec_info(self):
        """(编码格式, 是否请求 NVENC)。硬件开关统一看设置页。"""
        return (codec_family_at(self.cmb_codec.currentIndex()),
                bool(self.config.get("use_nvenc", True)))

    def sync_speed(self, speed):
        self.cmb_speed.setCurrentIndex(speed_index(speed))

    def sync_codec(self, codec):
        self.cmb_codec.setCurrentIndex(codec_family_index(codec))

    def _start_compress(self):
        input_path = self.txt_input.text().strip()
        if not input_path or not os.path.exists(input_path):
            msg_warn(self, "提示", "请选择有效的源文件")
            return
        output = self.txt_output.text().strip()
        if not output:
            # 输出为空时，默认使用源文件同目录
            base = os.path.splitext(input_path)[0]
            output = f"{base}_compressed{self._get_output_ext()}"
            self.txt_output.setText(output)
        ff_path = self.config.get("ffmpeg_path", "")
        if not ff_path or not os.path.exists(ff_path):
            msg_warn(self, "提示", "未找到可用的 FFmpeg")
            return

        if not self.file_info:
            self._probe_file(input_path)
        if not self.file_info or self.file_info["duration"] <= 0:
            msg_warn(self, "提示", "无法读取文件信息")
            return
        if (self.file_info.get("video") or {}).get("unreadable"):
            msg_warn(
                self, "提示",
                "该文件的视频流无法被 ffmpeg 识别，继续处理会丢失画面（只剩声音）：\n"
                f"{os.path.basename(input_path)}\n"
                "可能是平台非标准封装的 HEVC FLV。请改用 H.264/标准格式录制，"
                "或使用能读取该封装的其他工具转码后再压缩。",
            )
            return

        target_mb = self._get_target_size_mb()
        src_size = os.path.getsize(input_path)
        target_bytes = target_mb * 1024 * 1024
        if src_size <= target_bytes:
            same_path = os.path.normcase(os.path.abspath(input_path)) == \
                os.path.normcase(os.path.abspath(output))
            src_ext = os.path.splitext(input_path)[1].lower()
            out_ext = os.path.splitext(output)[1].lower()
            size_txt = FFmpegWrapper.format_size(src_size)
            if same_path:
                msg_info(self, "提示",
                         f"源文件已小于目标大小（{size_txt} ≤ {target_mb} MB），无需压缩")
                return
            if src_ext == out_ext:
                shutil.copy2(input_path, output)
                msg_info(self, "提示",
                         f"源文件已小于目标大小（{size_txt} ≤ {target_mb} MB），已直接复制到输出位置")
                return
            cmd = [ff_path, "-y", "-i", input_path, "-c", "copy",
                   "-movflags", "+faststart", output]
            self.log.clear()
            self.log.appendPlainText(
                f"源文件已小于目标大小（{size_txt} ≤ {target_mb} MB），仅封装复制")
            self._run_worker(cmd, self.file_info["duration"])
            return

        codec, use_nvenc = self._get_codec_info()
        audio_bitrate = self.spn_audio.value()

        ff = FFmpegWrapper(
            self.config.get("ffmpeg_path", ""),
            self.config.get("ffprobe_path", "")
        )
        nvenc_note = ""
        if use_nvenc and not effective_use_nvenc(ff, True):
            use_nvenc = False
            nvenc_note = NVENC_FALLBACK_NOTE
        cmd, info = ff.build_compress_command(
            input_path, output, target_mb,
            self.file_info["duration"],
            codec=codec, use_nvenc=use_nvenc,
            audio_bitrate=audio_bitrate,
            audio_info=self.file_info.get("audio"),
            video_info=self.file_info.get("video"),
            speed=speed_key_at(self.cmb_speed.currentIndex()),
        )

        if info.get("needs_confirm"):
            question = (info.get("note") or "按当前目标大小继续压缩。") + "\n\n仍要开始压缩吗？"
            if msg_question(self, "目标大小放不下", question) != QMessageBox.Yes:
                return

        self.log.clear()
        if nvenc_note:
            self.log.appendPlainText(nvenc_note)
            debug_log.write(nvenc_note)
        if info.get("audio_copy"):
            audio_note = "音频 copy"
        else:
            audio_note = f"音频 {info.get('audio_bitrate', audio_bitrate)} kbps"
        lines = [
            f"编码器: {encoder_label(resolve_encoder(codec, use_nvenc))}",
            f"目标大小: {target_mb} MB",
            f"预计视频码率: {info['video_bitrate']} kbps",
            f"预计总码率: {info['total_bitrate']} kbps",
            f"{audio_note}  |  速度: {SPEED_LABELS[self.cmb_speed.currentIndex()]}",
        ]
        if info.get("note"):
            lines.append(info["note"])
        self.log.appendPlainText("\n".join(lines))
        self._run_worker(cmd, self.file_info["duration"])

    def _run_worker(self, cmd, duration):
        output = self.txt_output.text().strip()
        self.worker = FFmpegWorker(
            cmd, duration, outputs=[output] if output else None)
        self.worker.progress.connect(self._on_progress)
        self.worker.log.connect(self._on_log)
        self.worker.finished_signal.connect(self._on_finished)
        self._arm_running_ui()
        self.worker.start()
