# -*- coding: utf-8 -*-
import os

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QGridLayout, QPushButton, QLabel, QComboBox,
    QSpinBox, QCheckBox, QGroupBox, QScrollArea, QSizePolicy,
)
from PySide6.QtCore import Qt, Signal

from ffmpeg_core import (
    CODEC_LABELS, NvencProbeWorker, codec_family_at, codec_family_index,
    speed_index, speed_key_at,
)
from ui.theme import msg_info
from ui.widgets import _fill_speed_combo, _fix_input_heights, form_label, hug_cards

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

        appear = QGroupBox("外观")
        a_layout = QGridLayout(appear)
        a_layout.setContentsMargins(0, 0, 0, 0)
        a_layout.setHorizontalSpacing(16)
        a_layout.setVerticalSpacing(8)
        a_layout.addWidget(form_label("界面主题:"), 0, 0)
        self.cmb_theme = QComboBox()
        self.cmb_theme.addItems(["浅色", "深色"])
        a_layout.addWidget(self.cmb_theme, 0, 1)
        a_layout.setColumnStretch(1, 1)
        layout.addWidget(appear)

        # 默认设置
        defaults_group = QGroupBox("默认设置")
        d_layout = QGridLayout(defaults_group)
        d_layout.setContentsMargins(0, 0, 0, 0)
        d_layout.setHorizontalSpacing(16)
        d_layout.setVerticalSpacing(8)
        d_layout.addWidget(form_label("默认视频编码:"), 0, 0)
        self.cmb_codec = QComboBox()
        self.cmb_codec.addItems(list(CODEC_LABELS))
        d_layout.addWidget(self.cmb_codec, 0, 1)
        d_layout.addWidget(form_label("默认音频码率:"), 1, 0)
        self.spn_audio = QSpinBox()
        self.spn_audio.setRange(32, 512)
        self.spn_audio.setValue(128)
        self.spn_audio.setSuffix(" kbps")
        d_layout.addWidget(self.spn_audio, 1, 1)
        d_layout.addWidget(form_label("默认编码速度:"), 2, 0)
        self.cmb_speed = QComboBox()
        _fill_speed_combo(self.cmb_speed, self.config)
        d_layout.addWidget(self.cmb_speed, 2, 1)
        speed_hint = QLabel("最快 p1 / 较快 p3 / 均衡 p4 / 画质 p6，数字越小越快")
        speed_hint.setObjectName("info")
        d_layout.addWidget(speed_hint, 3, 0, 1, 2)
        self.chk_nvenc = QCheckBox("使用 NVENC 硬件编码")
        d_layout.addWidget(self.chk_nvenc, 4, 0, 1, 2)
        nvenc_hint = QLabel("合并、压缩、水印都按这里决定用显卡还是软件编码；"
                            "显卡不可用时自动改用软件编码")
        nvenc_hint.setObjectName("info")
        nvenc_hint.setWordWrap(True)
        d_layout.addWidget(nvenc_hint, 5, 0, 1, 2)
        d_layout.setColumnStretch(1, 1)
        layout.addWidget(defaults_group)

        # 运行状态
        status_group = QGroupBox("运行状态")
        s_layout = QVBoxLayout(status_group)
        s_layout.setContentsMargins(0, 0, 0, 0)
        s_layout.setSpacing(10)
        self.lbl_nvenc = QLabel()
        self.lbl_nvenc.setObjectName("info")
        s_layout.addWidget(self.lbl_nvenc)
        hint = QLabel("程序已内置 FFmpeg，无需配置。"
                      "如需更换版本，可将 ffmpeg.exe / ffprobe.exe "
                      "放入程序同目录的 ffmpeg_bin 文件夹")
        hint.setObjectName("info")
        hint.setWordWrap(True)
        s_layout.addWidget(hint)
        layout.addWidget(status_group)

        # 保存
        self.btn_save = QPushButton("保存设置")
        self.btn_save.setObjectName("primary")
        self.btn_save.setMinimumHeight(40)
        self.btn_save.setCursor(Qt.PointingHandCursor)
        layout.addWidget(self.btn_save)
        layout.addStretch()

        # 信号
        self.btn_save.clicked.connect(self._save)
        self.cmb_theme.currentIndexChanged.connect(self._on_theme_combo)

        # 内容装入滚动区域后，再统一输入控件高度
        content.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        hug_cards(content)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)
        _fix_input_heights(self)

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
        self.config.set("default_codec", codec_family_at(self.cmb_codec.currentIndex()))
        self.config.set("default_audio_bitrate", self.spn_audio.value())
        self.config.set("use_nvenc", self.chk_nvenc.isChecked())
        self.config.set("encode_speed", speed_key_at(self.cmb_speed.currentIndex()))
        self.settings_saved.emit()
        msg_info(self, "成功", "设置已保存")
