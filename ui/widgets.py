# -*- coding: utf-8 -*-
import os

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QPushButton, QComboBox, QSpinBox, QDoubleSpinBox,
    QAbstractItemView, QButtonGroup, QSizePolicy, QStyledItemDelegate,
    QStyle, QGroupBox,
)
from PySide6.QtCore import Qt, Signal, QSize, QRect, QThread
from PySide6.QtGui import QIcon, QPixmap, QPainter, QColor

from ffmpeg_core import SPEED_LABELS, speed_index
from ui.theme import APP_NAME, APP_TAGLINE, UI_ICONS, THEMES, UI_THEME

FORM_LABEL_WIDTH = 104
ROW_HEIGHT = 40


def _fill_speed_combo(cmb, config):
    cmb.addItems(SPEED_LABELS)
    cmb.setCurrentIndex(speed_index(config.get("encode_speed", "balanced")))
    cmb.setToolTip("NVENC 预设：p1 最快，p4 日常均衡，p6 偏画质。软编会映射到对应 x264/x265 预设。")


def _fix_input_heights(widget):
    """QSS 的 min-height 不参与布局计算，会导致控件重叠，
    这里统一用固定高度，保证行距正常。"""
    for kind in (QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox):
        for child in widget.findChildren(kind):
            child.setFixedHeight(ROW_HEIGHT)


def form_label(text):
    """表单标签列：固定宽度、右对齐，各页控件左边才能对齐。"""
    label = QLabel(text)
    label.setFixedWidth(FORM_LABEL_WIDTH)
    label.setFixedHeight(ROW_HEIGHT)
    label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    return label


def set_role(widget, role):
    """secondary / danger。不改 objectName，避免碰到已有样式名。"""
    widget.setProperty("role", role)
    widget.setCursor(Qt.PointingHandCursor)


def retint(widget):
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def hug_cards(root):
    """卡片按内容高度收拢，多余空间留给日志。"""
    for box in root.findChildren(QGroupBox):
        box.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)


class WrapLabel(QLabel):
    """换行提示按宽度算高度，避免窄窗口里文字被裁掉。"""

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self.setWordWrap(True)
        self.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        flags = Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft
        rect = self.fontMetrics().boundingRect(0, 0, max(1, width), 4000, flags, self.text())
        return rect.height() + 4

    def sizeHint(self):
        width = self.width() if self.width() > 80 else 480
        return QSize(width, self.heightForWidth(width))

    def minimumSizeHint(self):
        width = self.width() if self.width() > 80 else 240
        return QSize(0, self.heightForWidth(width))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.width() <= 0:
            return
        height = self.heightForWidth(self.width())
        if abs(self.minimumHeight() - height) > 1:
            self.setMinimumHeight(height)


def make_media_item(path):
    """列表行保存路径不变，另外记下时长和大小供绘制。"""
    from ffmpeg_core import FFmpegWrapper

    item = QListWidgetItem(os.path.basename(path))
    item.setData(Qt.UserRole, path)
    item.setData(Qt.UserRole + 1, "—")
    try:
        item.setData(Qt.UserRole + 2, FFmpegWrapper.format_size(os.path.getsize(path)))
    except OSError:
        item.setData(Qt.UserRole + 2, "—")
    item.setToolTip(path)
    item.setSizeHint(QSize(10, ROW_HEIGHT))
    return item


class _DurationWorker(QThread):
    """只读 ffprobe，用来补列表上的时长，不参与转码。"""

    found = Signal(str, str)

    def __init__(self, ffmpeg, ffprobe, paths):
        super().__init__()
        self._ffmpeg = ffmpeg
        self._ffprobe = ffprobe
        self._paths = list(paths)

    def run(self):
        from ffmpeg_core import FFmpegWrapper

        wrapper = FFmpegWrapper(self._ffmpeg or "", self._ffprobe or "")
        for path in self._paths:
            text = "—"
            try:
                info = wrapper.parse_probe(wrapper.probe(path))
            except Exception:
                info = None
            if info and info.get("duration"):
                text = FFmpegWrapper.format_duration(info["duration"])
            self.found.emit(path, text)


def schedule_durations(list_widget, config):
    paths = []
    for row in range(list_widget.count()):
        item = list_widget.item(row)
        path = item.data(Qt.UserRole)
        if not path or item.data(Qt.UserRole + 3):
            continue
        paths.append(path)
    if not paths:
        return
    ffprobe = (config.get("ffprobe_path", "") if config else "") or ""
    ffmpeg = (config.get("ffmpeg_path", "") if config else "") or ""
    if not ffprobe or not os.path.exists(ffprobe):
        return
    for row in range(list_widget.count()):
        item = list_widget.item(row)
        if item.data(Qt.UserRole) in paths:
            item.setData(Qt.UserRole + 3, True)
    worker = _DurationWorker(ffmpeg, ffprobe, paths)
    holder = getattr(list_widget, "_detail_workers", None)
    if holder is None:
        holder = []
        list_widget._detail_workers = holder

    def _apply(path, text, listing=list_widget):
        try:
            for row in range(listing.count()):
                item = listing.item(row)
                if item and item.data(Qt.UserRole) == path:
                    item.setData(Qt.UserRole + 1, text)
        except RuntimeError:
            return

    def _done(finished=worker):
        if finished in holder:
            holder.remove(finished)

    worker.found.connect(_apply)
    worker.finished.connect(_done)
    holder.append(worker)
    worker.start()


class FileRowDelegate(QStyledItemDelegate):
    """文件名靠左省略，时长和大小固定在右侧，避免被长文件名挤掉。"""

    def sizeHint(self, option, index):
        hint = super().sizeHint(option, index)
        hint.setHeight(ROW_HEIGHT)
        return hint

    def paint(self, painter, option, index):
        import ui.theme as theme_mod
        theme = theme_mod.THEMES.get(theme_mod.UI_THEME, theme_mod.THEMES["light"])
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        if selected:
            background = theme["SELECT_BG"]
            name_color = theme["SELECT_TEXT"]
            meta_color = theme["SELECT_TEXT"]
        elif hover:
            background = theme["HOVER_ITEM"]
            name_color = theme["TEXT"]
            meta_color = theme["TEXT_MUTED"]
        else:
            background = None
            name_color = theme["TEXT"]
            meta_color = theme["TEXT_MUTED"]

        painter.save()
        painter.setClipRect(option.rect)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = option.rect.adjusted(4, 2, -4, -2)
        if background:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(background))
            painter.drawRoundedRect(rect, 8, 8)
        if selected:
            painter.setBrush(QColor(theme["ACCENT"]))
            bar = QRect(rect.left() + 2, rect.top() + 8, 3, max(8, rect.height() - 16))
            painter.drawRoundedRect(bar, 1, 1)

        name = index.data(Qt.ItemDataRole.DisplayRole) or ""
        duration = index.data(Qt.ItemDataRole.UserRole + 1) or "—"
        size = index.data(Qt.ItemDataRole.UserRole + 2) or "—"
        meta = "%s    %s" % (duration, size)
        content = rect.adjusted(16 if selected else 12, 0, -12, 0)
        painter.setFont(option.font)
        metrics = painter.fontMetrics()
        meta_width = metrics.horizontalAdvance(meta) + 8
        name_width = max(24, content.width() - meta_width - 12)
        name_rect = QRect(content.left(), content.top(), name_width, content.height())
        meta_rect = QRect(content.right() - meta_width + 1, content.top(),
                          meta_width, content.height())
        elided = metrics.elidedText(str(name), Qt.TextElideMode.ElideMiddle, name_rect.width())
        painter.setPen(QColor(name_color))
        painter.drawText(name_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)
        painter.setPen(QColor(meta_color))
        painter.drawText(meta_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, meta)
        painter.restore()


# ==================== 自定义控件 ====================
class FileListWidget(QListWidget):
    """支持外部文件拖放和内部拖拽排序的列表控件"""
    files_dropped = Signal(list)
    reordered = Signal()

    def __init__(self, parent=None, empty_text="拖拽文件到此处\n或点击「添加文件」"):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setDragEnabled(True)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.viewport().setAttribute(Qt.WA_Hover, True)
        self.setItemDelegate(FileRowDelegate(self))
        self.setProperty("dragHot", "false")
        self._empty = QWidget(self.viewport())
        self._empty.setObjectName("emptyOverlay")
        self._empty.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        empty_layout = QVBoxLayout(self._empty)
        empty_layout.setContentsMargins(16, 16, 16, 16)
        empty_layout.setSpacing(8)
        empty_layout.addStretch(1)
        self._empty_icon = QLabel()
        self._empty_icon.setObjectName("emptyIcon")
        self._empty_icon.setAlignment(Qt.AlignCenter)
        self._empty_icon.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._empty_text = QLabel(empty_text)
        self._empty_text.setObjectName("emptyHint")
        self._empty_text.setAlignment(Qt.AlignCenter)
        self._empty_text.setWordWrap(True)
        self._empty_text.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        empty_layout.addWidget(self._empty_icon)
        empty_layout.addWidget(self._empty_text)
        empty_layout.addStretch(1)
        self.refresh_empty_icon()
        self.model().rowsInserted.connect(self._sync_empty)
        self.model().rowsRemoved.connect(self._sync_empty)
        self.model().modelReset.connect(self._sync_empty)
        self._sync_empty()

    def refresh_empty_icon(self):
        import ui.theme as theme_mod
        path = theme_mod.UI_ICONS.get("__ICON_FILE__", "")
        if path and os.path.exists(path):
            pixmap = QPixmap(path).scaled(
                40, 40, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self._empty_icon.setPixmap(pixmap)
            self._empty_icon.setFixedHeight(40)
        else:
            self._empty_icon.clear()
            self._empty_icon.setFixedHeight(0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place_empty()

    def showEvent(self, event):
        super().showEvent(event)
        self._place_empty()
        self._sync_empty()

    def _place_empty(self):
        self._empty.setGeometry(self.viewport().rect())
        self._empty.raise_()

    def _sync_empty(self, *args):
        has = self.count() > 0
        self._empty.setVisible(not has)
        self.setProperty("hasItems", "true" if has else "false")
        self.style().unpolish(self)
        self.style().polish(self)
        self._place_empty()

    def _set_drag_hot(self, hot):
        value = "true" if hot else "false"
        if self.property("dragHot") == value:
            return
        self.setProperty("dragHot", value)
        self.style().unpolish(self)
        self.style().polish(self)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            self._set_drag_hot(True)
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            self._set_drag_hot(True)
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dragLeaveEvent(self, event):
        self._set_drag_hot(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        self._set_drag_hot(False)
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
    file_dropped = Signal(str)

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
    page_changed = Signal(int)
    theme_toggled = Signal()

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
        layout.setContentsMargins(16, 24, 16, 16)
        layout.setSpacing(8)

        brand = QLabel(APP_NAME)
        brand.setObjectName("brandTitle")
        sub = QLabel(APP_TAGLINE)
        sub.setObjectName("brandSub")
        layout.addWidget(brand)
        layout.addWidget(sub)
        layout.addSpacing(16)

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
            btn.setIconSize(QSize(20, 20))
        return btn

    def refresh_icons(self, icons):
        for btn, key in zip(self._nav_btns, self._nav_keys):
            path = icons.get(key, "")
            if path:
                btn.setIcon(QIcon(path))
                btn.setIconSize(QSize(20, 20))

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
