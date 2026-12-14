# -*- coding: utf-8 -*-
import os

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QComboBox,
    QSpinBox, QDoubleSpinBox, QAbstractItemView, QButtonGroup, QSizePolicy,
    QStyledItemDelegate, QStyle, QGroupBox,
)
from PySide6.QtCore import Qt, Signal, QSize, QRect, QThread
from PySide6.QtGui import QPainter, QColor

from ffmpeg_core import SPEED_LABELS, speed_index
import subprocess
from PySide6.QtWidgets import QFrame
from PySide6.QtGui import QFont, QPainterPath, QImage
from PySide6.QtCore import QPoint, QRectF
from ffmpeg_core import parse_rate
from ui import theme
from ui.controls import label, button, layout, row, rule, Segments

FORM_LABEL_WIDTH = 104
ROW_HEIGHT = 36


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
        size = os.path.getsize(path)
        item.setData(Qt.UserRole + 7, size)
        item.setData(Qt.UserRole + 2, FFmpegWrapper.format_size(size))
    except OSError:
        item.setData(Qt.UserRole + 2, "—")
    item.setToolTip(path)
    item.setSizeHint(QSize(10, 72))
    return item


class _DurationWorker(QThread):
    """后台串行探测，最多预取一屏附近的小图，避免占满内存。"""
    found = Signal(str, object, QImage)

    def __init__(self, ffmpeg, ffprobe, paths, limit=16):
        super().__init__()
        self.ffmpeg, self.ffprobe = ffmpeg, ffprobe
        self.paths, self.limit = paths, limit

    def run(self):
        from ffmpeg_core import FFmpegWrapper
        wrapper = FFmpegWrapper(self.ffmpeg, self.ffprobe)
        for i, path in enumerate(self.paths):
            if self.isInterruptionRequested():
                return
            info, img = None, QImage()
            try:
                info = wrapper.parse_probe(wrapper.probe(path))
                if (i < self.limit and info and info["video"]["present"]
                        and not self.isInterruptionRequested()):
                    img = thumbnail(self.ffmpeg, path)
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
            self.found.emit(path, info, img)


def thumbnail(ffmpeg, path):
    from ffmpeg_core import NO_WINDOW
    proc = subprocess.run([ffmpeg, "-nostdin", "-loglevel", "error", "-threads", "2",
                           "-i", path, "-an", "-frames:v", "1", "-vf",
                           "scale=480:270:force_original_aspect_ratio=decrease", "-c:v",
                           "mjpeg", "-f", "image2pipe", "-"], timeout=8, capture_output=True,
                          creationflags=NO_WINDOW)
    return QImage.fromData(proc.stdout) if not proc.returncode else QImage()


def schedule_durations(list_widget, config):
    paths = []
    if not os.path.isfile(config.get("ffprobe_path", "") or ""):
        return
    for i in range(list_widget.count()):
        item = list_widget.item(i)
        if not item.data(Qt.UserRole + 3):
            item.setData(Qt.UserRole + 3, True)
            paths.append(item.data(Qt.UserRole))
    if paths:
        list_widget._pending.extend(paths)
        list_widget.next_batch(config)


def meta_text(info):
    video = info["video"]
    codec = {"h264": "H.264", "hevc": "HEVC"}.get(video["codec"], video["codec"].upper())
    fps = video.get("avg_fps") or parse_rate(video.get("fps", ""))
    return f"{codec}   ·   {video['width']} × {video['height']}" + (
        f"   ·   {fps:.3g} fps" if fps else "")


class FileRowDelegate(QStyledItemDelegate):
    def paint(self, p, option, index):
        p.save()
        c = theme.colors()
        r = option.rect
        p.setRenderHint(QPainter.Antialiasing)
        selected = option.state & QStyle.State_Selected
        if selected or option.state & QStyle.State_MouseOver:
            p.fillRect(r, QColor(c["SELECT" if selected else "HOVER"]))
        if index.row():
            p.setPen(QColor(c["BORDER"]))
            p.drawLine(r.left()+46, r.top(), r.right()-14, r.top())
        y = r.center().y()
        theme.icon("dots", "MUTED").paint(p, 13, y-8, 16, 16)
        tile = QRect(43, y-23, 74, 46)
        path = QPainterPath()
        path.addRoundedRect(QRectF(tile), 8, 8)
        p.save()
        p.setClipPath(path)
        p.fillRect(tile, QColor(c["SOFT"]))
        img = index.data(Qt.UserRole + 5)
        if isinstance(img, QImage) and not img.isNull():
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            size = img.size().scaled(tile.size(), Qt.KeepAspectRatio)
            target = QRect(QPoint(), size)
            target.moveCenter(tile.center())
            p.drawImage(target, img)
        else:
            theme.icon("play", "ARROW").paint(p, 72, y-9, 18, 18)
        p.restore()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(13, 20, 37, 165))
        p.drawRoundedRect(46, y+4, 22, 16, 4, 4)
        font = QFont(option.font)
        font.setPixelSize(11)
        p.setFont(font)
        p.setPen(Qt.white)
        p.drawText(QRect(46, y+3, 22, 17), Qt.AlignCenter, str(index.row()+1))
        font.setPixelSize(14)
        p.setFont(font)
        p.setPen(QColor(c["TEXT"]))
        text = os.path.basename(index.data(Qt.UserRole) or index.data())
        width = r.width()
        right = width - 51
        show_size = width >= 590
        end = right - (96 if show_size else 0)
        span = max(20, end-218)
        p.drawText(QRect(131, y-21, span, 22), Qt.AlignVCenter,
                   p.fontMetrics().elidedText(text, Qt.ElideMiddle, span))
        flags = Qt.AlignVCenter | Qt.AlignRight
        p.drawText(QRect(end-82, y-15, 82, 30), flags, index.data(Qt.UserRole+1) or "—")
        p.setPen(QColor(c["MUTED"]))
        if show_size:
            p.drawText(QRect(right-90, y-15, 90, 30), flags, index.data(Qt.UserRole+2) or "—")
        font.setPixelSize(12)
        p.setFont(font)
        meta = index.data(Qt.UserRole + 4) or ""
        p.drawText(QRect(131, y+2, span, 20), Qt.AlignVCenter,
                   p.fontMetrics().elidedText(meta, Qt.ElideRight, span))
        theme.icon("x", "MUTED").paint(p, width-32, y-7, 14, 14)
        p.restore()


class FileListWidget(QListWidget):
    """支持外部文件拖放和内部拖拽排序的列表控件"""
    files_dropped = Signal(list)
    reordered = Signal()
    details_changed = Signal()
    remove_requested = Signal()
    browse_requested = Signal()

    def __init__(self, parent=None, empty_text="拖拽文件到此处\n或点击「添加文件」"):
        super().__init__(parent)
        self._detail_workers, self._pending = [], []
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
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

    def next_batch(self, config):
        if self._detail_workers or not self._pending:
            return
        entries = {self.item(i).data(Qt.UserRole) for i in range(self.count())}
        paths = [p for p in dict.fromkeys(self._pending) if p in entries]
        self._pending.clear()
        if not paths:
            return
        worker = _DurationWorker(config.get("ffmpeg_path", ""), config.get("ffprobe_path", ""),
                                 paths, max(0, 16 - (len(entries)-len(paths))))
        self._config = config
        self._detail_workers.append(worker)
        worker.found.connect(self._detail)
        worker.finished.connect(self._done)
        worker.start()

    def _done(self):
        self._detail_workers.clear()
        self.next_batch(self._config)

    def _detail(self, path, info, img):
        from ffmpeg_core import FFmpegWrapper
        if not info:
            return
        for n in range(self.count()):
            item = self.item(n)
            if item.data(Qt.UserRole) == path:
                item.setData(Qt.UserRole+1, FFmpegWrapper.format_duration(info["duration"]))
                item.setData(Qt.UserRole+4, meta_text(info))
                item.setData(Qt.UserRole+5, img)
                item.setData(Qt.UserRole+6, info["duration"])
                self.details_changed.emit()
                break

    def mousePressEvent(self, event):
        pos = event.position().toPoint()
        item = self.itemAt(pos)
        if item and event.button() == Qt.LeftButton and pos.x() > self.viewport().width()-42:
            self.clearSelection()
            item.setSelected(True)
            self.remove_requested.emit()
            return
        if not self.count() and event.button() == Qt.LeftButton:
            self.browse_requested.emit()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Delete:
            self.remove_requested.emit()
            return
        super().keyPressEvent(event)

    def refresh_empty_icon(self):
        self._empty_icon.setPixmap(theme.icon("tray", "LINK", 48).pixmap(48, 48))
        self._empty_icon.setFixedHeight(50)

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
                    if os.path.isfile(fp) or (getattr(self, "allow_directory", False) and os.path.isdir(fp)):
                        self.file_dropped.emit(fp)
                        event.acceptProposedAction()
                        break
        else:
            super().dropEvent(event)

# ==================== 左侧导航 ====================
class NavRail(QFrame):
    page_changed = Signal(int)
    theme_toggled = Signal()
    titles = ("合并视频", "压缩视频", "视频水印", "PDF 工具", "设置")
    symbols = ("merge", "shrink", "water", "doc", "settings")

    def __init__(self, icons, parent=None):
        super().__init__(parent)
        self.setObjectName("rail")
        self.setFixedWidth(210)
        box = layout(self, margins=(13, 23, 13, 18), gap=5)
        self.logo = QLabel()
        self.logo.setPixmap(theme.icon("logo", size=38).pixmap(38, 38))
        self.brand = label("媒体工具箱", "brand")
        box.addWidget(row(self.logo, self.brand, None, margins=(10, 0, 0, 17)))
        self.group = QButtonGroup(self)
        self.headers = []
        for i, title in enumerate(self.titles):
            if i in (0, 3):
                header = label("   视频" if not i else "   文档", "muted")
                self.headers.append(header)
                box.addSpacing(9)
                box.addWidget(header)
            if i == 4:
                box.addStretch()
            btn = button("  " + title, self.symbols[i], "nav", title)
            btn.setCheckable(True)
            btn.setIconSize(QSize(20, 20))
            self.group.addButton(btn, i)
            box.addWidget(btn)
        self.group.button(0).setChecked(True)
        self.group.idClicked.connect(self.page_changed.emit)
        self.group.idClicked.connect(self.refresh_icons)
        self.themes = Segments(["浅色", "深色"], symbols=["sun", "moon"])
        self.themes.currentIndexChanged.connect(
            lambda i: self.theme_toggled.emit() if bool(i) != (theme.UI_THEME == "dark") else None)
        box.addWidget(self.themes)
        box.addSpacing(9)
        box.addWidget(rule())
        self.status = label("", "muted")
        self.status.setMargin(9)
        box.addWidget(self.status)
        self.refresh_icons(icons)

    def compact(self, enabled):
        self.setFixedWidth(77 if enabled else 210)
        for i, title in enumerate(self.titles):
            self.group.button(i).setText("" if enabled else "  " + title)
        for item in [self.brand, self.themes, self.status, *self.headers]:
            item.setVisible(not enabled)

    def refresh_icons(self, icons=None):
        for i, name in enumerate(self.symbols):
            b = self.group.button(i)
            theme.tint(b, name, "LINK" if b.isChecked() else "ARROW", 20)

    def set_theme_label(self, name):
        self.themes.blockSignals(True)
        self.themes.setCurrentIndex(int(name == "dark"))
        self.themes.blockSignals(False)

    def set_ffmpeg_status(self, ok):
        self.status.setTextFormat(Qt.RichText)
        color = theme.colors()["SUCCESS" if ok else "ERROR"]
        self.status.setText(f'<span style="color:{color}">●</span>　FFmpeg ' +
                            ("已就绪" if ok else "不可用"))
