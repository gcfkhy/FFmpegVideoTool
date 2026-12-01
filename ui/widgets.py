# -*- coding: utf-8 -*-
import os

from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QLabel, QLineEdit, QListWidget, QPushButton,
    QComboBox, QSpinBox, QDoubleSpinBox, QAbstractItemView, QButtonGroup,
    QSizePolicy,
)
from PyQt5.QtCore import Qt, pyqtSignal, QSize
from PyQt5.QtGui import QIcon

from ffmpeg_core import SPEED_LABELS, speed_index
from ui.theme import APP_NAME, APP_TAGLINE

def _fill_speed_combo(cmb, config):
    cmb.addItems(SPEED_LABELS)
    cmb.setCurrentIndex(speed_index(config.get("encode_speed", "balanced")))
    cmb.setToolTip("NVENC 预设：p1 最快，p4 日常均衡，p6 偏画质。软编会映射到对应 x264/x265 预设。")


def _fix_input_heights(widget):
    """QSS 的 min-height 不参与布局计算，会导致控件重叠，
    这里统一用固定高度，保证行距正常。"""
    for w in widget.findChildren((QLineEdit, QComboBox, QSpinBox,
                                  QDoubleSpinBox)):
        w.setFixedHeight(36)

# ==================== 自定义控件 ====================
class FileListWidget(QListWidget):
    """支持外部文件拖放和内部拖拽排序的列表控件"""
    files_dropped = pyqtSignal(list)
    reordered = pyqtSignal()

    def __init__(self, parent=None, empty_text="拖拽文件到此处\n或点击「添加文件」"):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setDragEnabled(True)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self._empty = QLabel(empty_text, self)
        self._empty.setObjectName("emptyHint")
        self._empty.setAlignment(Qt.AlignCenter)
        self._empty.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.model().rowsInserted.connect(self._sync_empty)
        self.model().rowsRemoved.connect(self._sync_empty)
        self.model().modelReset.connect(self._sync_empty)
        self._sync_empty()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._empty.setGeometry(self.viewport().rect())

    def showEvent(self, event):
        super().showEvent(event)
        self._empty.setGeometry(self.viewport().rect())
        self._sync_empty()

    def _sync_empty(self, *args):
        has = self.count() > 0
        self._empty.setVisible(not has)
        self.setProperty("hasItems", "true" if has else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        if event.mimeData().hasUrls():
            files = []
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    fp = url.toLocalFile()
                    if os.path.isfile(fp):
                        files.append(fp)
            if files:
                self.files_dropped.emit(files)
                event.acceptProposedAction()
        else:
            super().dropEvent(event)
            self.reordered.emit()


class DropLineEdit(QLineEdit):
    """支持拖放文件的单行输入框"""
    file_dropped = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    fp = url.toLocalFile()
                    if os.path.isfile(fp):
                        self.file_dropped.emit(fp)
                        event.acceptProposedAction()
                        break
        else:
            super().dropEvent(event)

# ==================== 左侧导航 ====================
class NavRail(QWidget):
    page_changed = pyqtSignal(int)
    theme_toggled = pyqtSignal()

    def __init__(self, icons, parent=None):
        super().__init__(parent)
        self.setObjectName("navRail")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedWidth(208)
        self._nav_keys = [
            "__NAV_MERGE__", "__NAV_COMPRESS__",
            "__NAV_WATERMARK__", "__NAV_PDF__", "__NAV_SETTINGS__",
        ]
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 22, 14, 16)
        layout.setSpacing(4)

        brand = QLabel(APP_NAME)
        brand.setObjectName("brandTitle")
        sub = QLabel(APP_TAGLINE)
        sub.setObjectName("brandSub")
        layout.addWidget(brand)
        layout.addWidget(sub)
        layout.addSpacing(18)

        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        labels = ["合并视频", "压缩视频", "视频水印", "PDF 工具"]
        self._nav_btns = []
        for i, text in enumerate(labels):
            btn = self._make_item(icons.get(self._nav_keys[i], ""), text)
            self.group.addButton(btn, i)
            self._nav_btns.append(btn)
            layout.addWidget(btn)

        layout.addStretch(1)
        btn_set = self._make_item(icons.get("__NAV_SETTINGS__", ""), "设置")
        self.group.addButton(btn_set, 4)
        self._nav_btns.append(btn_set)
        layout.addWidget(btn_set)

        self.btn_theme = QPushButton("切换为深色")
        self.btn_theme.setObjectName("themeToggle")
        self.btn_theme.setCursor(Qt.PointingHandCursor)
        self.btn_theme.clicked.connect(self.theme_toggled.emit)
        layout.addWidget(self.btn_theme)

        self.lbl_ff = QLabel()
        self.lbl_ff.setObjectName("navStatus")
        self.lbl_ff.setWordWrap(True)
        layout.addWidget(self.lbl_ff)

        self.group.button(0).setChecked(True)
        self.group.buttonClicked.connect(
            lambda btn: self.page_changed.emit(self.group.id(btn)))

    def _make_item(self, icon_path, text):
        btn = QPushButton("  " + text)
        btn.setObjectName("navItem")
        btn.setCheckable(True)
        btn.setCursor(Qt.PointingHandCursor)
        btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        if icon_path:
            btn.setIcon(QIcon(icon_path))
            btn.setIconSize(QSize(16, 16))
        return btn

    def refresh_icons(self, icons):
        for btn, key in zip(self._nav_btns, self._nav_keys):
            path = icons.get(key, "")
            if path:
                btn.setIcon(QIcon(path))

    def set_theme_label(self, name):
        if name == "dark":
            self.btn_theme.setText("切换为浅色")
        else:
            self.btn_theme.setText("切换为深色")

    def set_ffmpeg_status(self, ok):
        if ok:
            self.lbl_ff.setText("FFmpeg 已就绪")
        else:
            self.lbl_ff.setText("未找到 FFmpeg")
