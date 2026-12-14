# -*- coding: utf-8 -*-
import os
from ui import theme
from ui.controls import (
    label, button, row, card, heading, field, Switch, Segments, page, speeds, finish_page,
    spin, combo,
)

from PySide6.QtWidgets import QWidget
from PySide6.QtCore import Signal

from ffmpeg_core import (
    CODEC_LABELS, NvencProbeWorker, codec_family_at, codec_family_index,
    speed_index, speed_key_at,
)
from ui.theme import msg_info

# ==================== 设置页签 ====================
class SettingsTab(QWidget):
    theme_changed = Signal(str)
    settings_saved = Signal()

    def __init__(self, config, parent=None):
        super().__init__(parent)
        self.config = config
        self._init_ui()
        self._load_settings()

    def _init_ui(self):
        box = page(self)
        self.cmb_theme = Segments(["浅色", "深色"], symbols=("sun", "moon"), height=40)
        self.cmb_theme.setFixedWidth(248)
        self.cmb_codec = combo(CODEC_LABELS)
        self.spn_audio = spin(32, 512, 128, " kbps")
        self.cmb_speed = speeds(self.config)
        self.chk_nvenc = Switch("优先使用 NVIDIA 硬件加速")
        box.addWidget(heading("外观", None))
        box.addWidget(card(row("界面主题", None, self.cmb_theme, height=82)))
        box.addSpacing(6)
        box.addWidget(heading("默认编码", None))
        box.addWidget(card(field("优先使用 NVIDIA 硬件加速", self.chk_nvenc),
                           field("视频编码", self.cmb_codec), field("音频码率", self.spn_audio),
                           field("编码速度", self.cmb_speed)))
        box.addSpacing(6)
        box.addWidget(heading("运行环境", None))
        self.lbl_nvenc = label("正在检测…", "info", True)
        ok = all(os.path.isfile(self.config.get(k, "") or "") for k in ("ffmpeg_path", "ffprobe_path"))
        box.addWidget(card(row("FFmpeg 与 FFprobe", label("已就绪" if ok else "不可用",
                                                            "success" if ok else "error"),
                               None, self.lbl_nvenc, height=60)))
        box.addWidget(label("硬件不可用时自动切换软件编码。可在程序目录的 ffmpeg_bin 文件夹中更换视频工具。", wrap=True))
        box.addStretch()
        self.btn_save = button("保存设置", "done", "primary")
        finish_page(self, self.btn_save, "", False)
        self.btn_save.clicked.connect(self._save)
        self.cmb_theme.currentIndexChanged.connect(self._on_theme_combo)

    def _check_nvenc(self):
        self.lbl_nvenc.setText("检测中…")
        self.lbl_nvenc.setObjectName("info")
        self.style().unpolish(self.lbl_nvenc)
        self.style().polish(self.lbl_nvenc)
        self._nvenc_worker = NvencProbeWorker(
            self.config.get("ffmpeg_path", ""),
            self.config.get("ffprobe_path", ""),
        )
        self._nvenc_worker.result_ready.connect(self._apply_nvenc_status)
        self._nvenc_worker.start()

    def _apply_nvenc_status(self, text, object_name):
        self.lbl_nvenc.setMinimumWidth(200)
        self.lbl_nvenc.setText(text)
        self.lbl_nvenc.setObjectName(object_name)
        self.style().unpolish(self.lbl_nvenc)
        self.style().polish(self.lbl_nvenc)

    def _load_settings(self):
        self.cmb_codec.setCurrentIndex(
            codec_family_index(self.config.get("default_codec", "hevc")))
        self.spn_audio.setValue(self.config.get("default_audio_bitrate", 128))
        self.cmb_speed.setCurrentIndex(
            speed_index(self.config.get("encode_speed", "balanced")))
        self.chk_nvenc.setChecked(self.config.get("use_nvenc", True))
        self.sync_theme(self.config.get("theme", "light"))
        self._check_nvenc()

    def sync_theme(self, name):
        self.cmb_theme.blockSignals(True)
        self.cmb_theme.setCurrentIndex(0 if name != "dark" else 1)
        self.cmb_theme.blockSignals(False)

    def _on_theme_combo(self, idx):
        self.theme_changed.emit("light" if idx == 0 else "dark")

    def _save(self):
        try:
            self.config.update(default_codec=codec_family_at(self.cmb_codec.currentIndex()),
                               default_audio_bitrate=self.spn_audio.value(),
                               use_nvenc=self.chk_nvenc.isChecked(),
                               encode_speed=speed_key_at(self.cmb_speed.currentIndex()))
        except OSError as exc:
            theme.msg_warn(self, "无法保存设置", str(exc))
            return
        self.settings_saved.emit()
        msg_info(self, "成功", "设置已保存")
