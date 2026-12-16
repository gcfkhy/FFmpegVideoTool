# -*- coding: utf-8 -*-
import os
from ui import theme
from ui.controls import (
    label, button, layout, row, card, heading, field, Switch, page, speeds, finish_page,
    output_row, spin, combo, confirm_output,
)

from PySide6.QtWidgets import QWidget, QFileDialog, QMessageBox
from PySide6.QtCore import Qt

from ffmpeg_core import (
    CODEC_LABELS, FFmpegWrapper, FFmpegWorker, SPEED_LABELS, codec_family_at,
    codec_family_index, encoder_label, mux_args, resolve_encoder, speed_index, speed_key_at,
)
from paths import same_file
from ui.tabs.base_task_tab import BaseTaskTab
from ui.theme import msg_question, msg_warn
from ui.widgets import DropLineEdit

# ==================== 压缩页签 ====================
class CompressTab(BaseTaskTab):
    def start_button(self):
        return self.btn_compress

    def start_button_text(self):
        return "开始压缩"

    def finished_success_text(self, msg):
        output = self.txt_output.text().strip()
        if output and os.path.isfile(output):
            size = FFmpegWrapper.format_size(os.path.getsize(output))
            self.taskbar.show_output(output, f"已完成   {size}")
            return f"压缩完成\n{size}\n{output}"
        return f"压缩完成\n{msg}"

    def finished_failure_text(self, msg):
        return f"压缩失败\n{msg}"

    def __init__(self, config, status_bar, parent=None):
        super().__init__(config, status_bar, parent)
        self.file_info = None
        self._init_ui()

    def _init_ui(self):
        box = page(self)
        self._probes = []
        self._pending_path = ""
        self._resume = False
        self.txt_input = DropLineEdit()
        self.txt_input.setPlaceholderText("拖入视频或点击右侧按钮选择")
        self.btn_browse_in = button("选择视频", "add", "add")
        self.lbl_info = label("添加视频后可查看尺寸、编码、时长和帧率。", "info", True)
        self.preview = label("")
        self.preview.setFixedSize(134, 78)
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setPixmap(theme.icon("tray", "LINK", 43).pixmap(43, 43))
        meta = QWidget()
        inner = layout(meta)
        inner.addWidget(row((self.txt_input, 1), self.btn_browse_in))
        inner.addWidget(self.lbl_info)
        box.addWidget(heading("源视频", None))
        box.addWidget(card(row(self.preview, (meta, 1), height=118, gap=18)))
        box.addSpacing(7)
        self.cmb_format = combo(["同源格式", "MP4", "MKV", "AVI", "TS"])
        self.cmb_codec = combo(CODEC_LABELS)
        self.cmb_speed = speeds(self.config)
        self.cmb_size = combo(["500 MB", "1 GB", "2 GB", "自定义"], 1)
        self.lbl_custom = label("自定义大小", "normal")
        self.txt_custom = spin(10, 99999, 1024, " MB")
        self.custom_row = field(self.lbl_custom, self.txt_custom)
        self.custom_row.hide()
        self.spn_audio = spin(32, 512, 128, " kbps")
        self.hw = Switch("硬件加速")
        self.hw.clicked.connect(lambda: setattr(self, "_hw_changed", True))
        self.sync_defaults()
        box.addWidget(heading("压缩设置", None, label("本次任务的设置")))
        left = card(field("目标大小", self.cmb_size), field("封装格式", self.cmb_format),
                    self.custom_row)
        right = card(field("视频编码", self.cmb_codec), field("音频码率", self.spn_audio))
        box.addWidget(row((left, 1), (right, 1), gap=18))
        box.addSpacing(7)
        box.addWidget(heading("输出设置", None))
        box.addWidget(card(output_row(self), row("硬件加速", self.hw, None,
                                                  "编码速度", self.cmb_speed, height=62)))
        box.addStretch()
        self.btn_compress = button("开始压缩", "play", "primary")
        finish_page(self, self.btn_compress, "正在压缩视频")
        self.btn_browse_in.clicked.connect(self._browse_input)
        self.btn_compress.clicked.connect(self._start_compress)
        self.btn_cancel.clicked.connect(self._cancel_task)
        self.cmb_size.currentTextChanged.connect(self._on_size_changed)
        self.txt_input.textChanged.connect(self._on_input_changed)
        self.txt_input.file_dropped.connect(self._on_file_dropped)
        self.cmb_format.currentTextChanged.connect(self._update_output_ext)

    def _on_size_changed(self, text):
        self.custom_row.setVisible(text == "自定义")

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
        self.file_info = None
        self._resume = False
        self.preview.setPixmap(theme.icon("tray", "LINK", 43).pixmap(43, 43))
        if path and os.path.isfile(path):
            self._probe_file(path)
            self._update_output_path()
        else:
            self.lbl_info.setText("请选择有效的视频文件")

    def _probe_file(self, path):
        from ui.widgets import _DurationWorker
        self._pending_path = path
        self.lbl_info.setText("正在读取媒体信息…")
        if self._probes:
            return
        worker = _DurationWorker(self.config.get("ffmpeg_path", ""),
                                 self.config.get("ffprobe_path", ""), [path])
        self._pending_path = ""
        self._probes.append(worker)
        worker.found.connect(self._show_probe)
        worker.finished.connect(self._probe_done)
        worker.start()

    def _probe_done(self):
        self._probes.clear()
        if self._pending_path and self._pending_path == self.txt_input.text().strip():
            self._probe_file(self._pending_path)

    def _show_probe(self, path, info, image):
        from PySide6.QtGui import QPixmap
        if path != self.txt_input.text().strip() or self._pending_path:
            return
        if not image.isNull():
            self.preview.setPixmap(QPixmap.fromImage(image).scaled(
                self.preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        if not os.path.isfile(path):
            info = None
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
        if self._resume:
            self._resume = False
            if info:
                self._start_compress()
            else:
                msg_warn(self, "文件不可用", "无法读取视频信息。")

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
                self.hw.isChecked() if self._hw_changed else bool(self.config.get("use_nvenc", True)))

    def sync_speed(self, speed):
        self.cmb_speed.setCurrentIndex(speed_index(speed))

    def sync_codec(self, codec):
        self.cmb_codec.setCurrentIndex(codec_family_index(codec))

    def sync_defaults(self):
        self._hw_changed = False
        self.hw.setChecked(bool(self.config.get("use_nvenc", True)))
        self.sync_codec(self.config.get("default_codec", "hevc"))
        self.spn_audio.setValue(self.config.get("default_audio_bitrate", 128))

    def _start_compress(self):
        input_path = self.txt_input.text().strip()
        if not input_path or not os.path.isfile(input_path):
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

        wrapper = FFmpegWrapper(ff_path, self.config.get("ffprobe_path", ""))
        if not self.file_info or not wrapper.probe_is_cached(input_path):
            self._resume = True
            if not self._probes:
                self._probe_file(input_path)
            return
        if not self.file_info or self.file_info["duration"] <= 0:
            msg_warn(self, "提示", "无法读取文件信息")
            return
        if not self.file_info["video"]["present"] or self.file_info["video"]["unreadable"]:
            msg_warn(
                self, "提示",
                "该文件的视频流无法被 ffmpeg 识别，继续处理会丢失画面（只剩声音）：\n"
                f"{os.path.basename(input_path)}\n"
                "可能是平台非标准封装的 HEVC FLV。请改用 H.264/标准格式录制，"
                "或使用能读取该封装的其他工具转码后再压缩。",
            )
            return

        target_mb = self._get_target_size_mb()
        if same_file(input_path, output):
            msg_warn(self, "提示", "输出文件不能与源文件相同")
            return
        if not confirm_output(self, output):
            return
        src_size = os.path.getsize(input_path)
        target_bytes = target_mb * 1024 * 1024
        if src_size <= target_bytes:
            src_ext = os.path.splitext(input_path)[1].lower()
            out_ext = os.path.splitext(output)[1].lower()
            size_txt = FFmpegWrapper.format_size(src_size)
            if src_ext == out_ext:
                self.log.clear()
                self.log.appendPlainText(f"源文件已小于目标大小（{size_txt} ≤ {target_mb} MB），正在复制")
                self._run_worker([output], 0, copy_source=input_path)
                return
            cmd = [ff_path, "-y", "-i", input_path, "-c", "copy",
                   *mux_args(self.file_info["video"]["codec"], output), output]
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
            if msg_question(self, "目标大小放不下", question,
                            confirm_text="继续压缩") != QMessageBox.Yes:
                return

        self.log.clear()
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

    def _run_worker(self, cmd, duration, copy_source=None):
        output = self.txt_output.text().strip()
        self.worker = FFmpegWorker(
            cmd, duration, outputs=[output] if output else None)
        if copy_source:
            self.worker.steps[0]["copy_source"] = copy_source
        else:
            self.worker.steps[0]["validation"] = dict(
                ffprobe=self.config.get("ffprobe_path", ""), expected=duration,
                has_audio=bool(self.file_info["audio"]["codec"]), segments=1)
        self.worker.steps[0]["label"] = "复制源文件" if copy_source else ("正在压缩视频" if "-c:v" in cmd else "正在无损转封装")
        self.worker.progress.connect(self._on_progress)
        self.worker.log.connect(self._on_log)
        self.worker.finished_signal.connect(self._on_finished)
        self._arm_running_ui()
        self.worker.start()
