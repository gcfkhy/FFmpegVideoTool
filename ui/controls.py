"""共享 Qt 布局、分段选择、进度和预览。所有媒体操作均由后台任务触发。"""
import os
import time

from PySide6.QtCore import Qt, Signal, QSize, QTimer, QPropertyAnimation, Property, QEasingCurve
from PySide6.QtGui import QPainter, QColor, QFont, QPen
from PySide6.QtWidgets import (
    QFrame, QWidget, QHBoxLayout, QVBoxLayout, QLabel, QPushButton, QButtonGroup,
    QScrollArea, QProgressBar, QPlainTextEdit, QSizePolicy, QCheckBox,
    QSpinBox, QComboBox,
)
from ffmpeg_core import SPEED_LABELS, speed_index
from ui import theme


def label(text, role="sub", wrap=False):
    obj = QLabel(text)
    obj.setTextFormat(Qt.PlainText)
    obj.setObjectName(role)
    obj.setWordWrap(wrap)
    return obj


def button(text, symbol=None, role="link", tip=""):
    obj = QPushButton(text)
    obj.setObjectName(role)
    obj.setCursor(Qt.PointingHandCursor)
    obj.setAutoDefault(False)
    if tip:
        obj.setToolTip(tip)
        obj.setAccessibleName(tip)
    if symbol:
        color = {"add": "LINK", "primary": "#ffffff", "danger": "ERROR"}.get(role, "ARROW")
        theme.tint(obj, symbol, color)
    obj.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
    return obj


def layout(widget, horizontal=False, margins=(0, 0, 0, 0), gap=10):
    lay = (QHBoxLayout if horizontal else QVBoxLayout)(widget)
    lay.setContentsMargins(*margins)
    lay.setSpacing(gap)
    return lay


def row(*items, gap=10, margins=(0, 0, 0, 0), height=None):
    obj = QWidget()
    lay = layout(obj, True, margins, gap)
    for item in items:
        if item is None:
            lay.addStretch()
        elif isinstance(item, tuple):
            lay.addWidget(*item)
        elif isinstance(item, str):
            lay.addWidget(label(item, "normal"))
        else:
            lay.addWidget(item)
    if height:
        obj.setMinimumHeight(height)
    return obj


def rule(vertical=False):
    obj = QFrame()
    obj.setObjectName("rule")
    if vertical:
        obj.setFixedSize(1, 19)
    else:
        obj.setFixedHeight(1)
    return obj


def card(*items, inset=19, divided=True):
    obj = QFrame()
    obj.setObjectName("card")
    lay = layout(obj, margins=(inset, 1, inset, 1), gap=0)
    for i, child in enumerate(items):
        if i and divided:
            lay.addWidget(rule())
        lay.addWidget(child)
    obj.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
    return obj


def heading(title, *actions):
    return row(label(title, "heading"), *actions, height=35, gap=8)


def field(name, control, *more):
    return row(name, None, control, *more, height=56, gap=14)


class Segments(QFrame):
    currentIndexChanged = Signal(int)

    def __init__(self, texts, index=0, symbols=(), height=30):
        super().__init__()
        self.setObjectName("segment")
        self.setFixedHeight(height+6)
        self.group = QButtonGroup(self)
        lay = layout(self, True, (3, 3, 3, 3), 1)
        for i, name in enumerate(texts):
            b = button(name, symbols[i] if symbols else None, "choice")
            b.setCheckable(True)
            b.setFixedHeight(height)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            self.group.addButton(b, i)
            lay.addWidget(b)
        self.setCurrentIndex(index)
        self.group.idClicked.connect(self.currentIndexChanged.emit)

    def currentIndex(self):
        return self.group.checkedId()

    def setCurrentIndex(self, i):
        b = self.group.button(i)
        if b and not b.isChecked():
            b.setChecked(True)
            self.currentIndexChanged.emit(i)

    def currentText(self):
        return self.group.checkedButton().text()


def speeds(config):
    obj = Segments([s.replace("(", "").replace(")", "") for s in SPEED_LABELS],
                   speed_index(config.get("encode_speed", "balanced")))
    obj.setFixedWidth(308)
    obj.setToolTip("p1 优先速度，p6 优先画质。软件编码时自动选择对应预设。")
    return obj


class Switch(QCheckBox):
    def __init__(self, title):
        super().__init__()
        self.setFixedSize(43, 26)
        self.setAccessibleName(title)
        self.setCursor(Qt.PointingHandCursor)
        self._position = 0.0
        self.motion = QPropertyAnimation(self, b"position", self)
        self.motion.setDuration(135)
        self.motion.setEasingCurve(QEasingCurve.OutCubic)
        self.toggled.connect(self._animate)

    def _animate(self, on):
        self.motion.stop()
        if not self.isVisible():
            self.position = float(on)
            return
        self.motion.setStartValue(self.position)
        self.motion.setEndValue(float(on))
        self.motion.start()

    @Property(float)
    def position(self):
        return self._position

    @position.setter
    def position(self, value):
        self._position = value
        self.update()

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = theme.colors()
        p.setPen(QPen(QColor(c["LINK"]), 1) if self.hasFocus() else Qt.NoPen)
        p.setBrush(QColor(c["ACCENT"] if self.isChecked() else "#989eaa"))
        p.drawRoundedRect(1, 1, 41, 24, 12, 12)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("white"))
        p.drawEllipse(4 + round(17 * self.position), 4, 18, 18)
        p.end()


def page(tab):
    outer = layout(tab, gap=0)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    scroll.setFrameShape(QFrame.NoFrame)
    body = QWidget()
    body.setObjectName("canvas")
    tab.body = body
    tab.scroll = scroll
    inner = layout(body, margins=(29, 6, 29, 18), gap=11)
    inner.setAlignment(Qt.AlignTop)
    scroll.setWidget(body)
    outer.addWidget(scroll, 1)
    return inner


def finish_page(tab, start, stage, cancel=True):
    tab.taskbar = TaskBar(start, stage, cancel)
    tab.layout().addWidget(tab.taskbar)
    tab.btn_cancel = tab.taskbar.cancel
    tab.progress = tab.taskbar.progress
    tab.log = tab.taskbar.log


def clock(seconds):
    n = max(0, round(seconds))
    return (f"{n//3600}:" if n >= 3600 else "") + f"{n//60%60:02d}:{n%60:02d}"


class TaskBar(QFrame):
    def __init__(self, start, stage, cancel):
        super().__init__()
        self.start_button, self.default_stage = start, stage
        self.setObjectName("bottom")
        root = layout(self, margins=(29, 13, 29, 13), gap=8)
        self.stage = label("", "heading")
        self.stage.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.pct = label("0%", "stat")
        self.cancel = button("取消", None, "danger")
        self.top = row((self.stage, 1), self.pct, self.cancel, gap=16)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(8)
        self.progress.setValue(0)
        self.progress.valueChanged.connect(self._changed)
        self.toggle = button("处理日志  ⌃", "logs")
        self.toggle.setVisible(cancel)
        self.toggle.setCheckable(True)
        self.toggle.toggled.connect(self._toggle)
        self.detail = label("")
        self.message = label("")
        self.message.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(1600)
        self.log.setFixedHeight(106)
        self.log.setPlaceholderText("任务开始后会在这里显示详细信息")
        self.log.hide()
        self.folder = button("打开目录", "folder")
        self.folder.hide()
        self.folder.clicked.connect(self.open_folder)
        self.actions = row(self.detail, self.toggle, (self.message, 1), self.folder, start)
        root.addWidget(self.top)
        root.addWidget(self.progress)
        root.addWidget(self.actions)
        root.addWidget(self.log)
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.tick)
        self.end()

    def _toggle(self, opened):
        self.log.setVisible(opened)
        self.toggle.setText("处理日志  ⌄" if opened else "处理日志  ⌃")

    def show_output(self, path, message):
        self.output_dir = os.path.dirname(os.path.abspath(path))
        self.message.setText(message)
        self.folder.show()

    def open_folder(self):
        from PySide6.QtGui import QDesktopServices
        from PySide6.QtCore import QUrl
        QDesktopServices.openUrl(QUrl.fromLocalFile(self.output_dir))

    def begin(self, worker=None, stage=None):
        self.folder.hide()
        if not self.timer.isActive():
            self.started = time.monotonic()
            self.progress.setValue(0)
            self.timer.start()
        self.start_button.hide()
        self.message.clear()
        self.top.show()
        self.detail.show()
        self.progress.show()
        self.cancel.show()
        self.cancel.setEnabled(True)
        self.cancel.setText("取消")
        if worker is not None and hasattr(worker, "metrics"):
            worker.metrics.connect(self.update_metrics)
        self.update_metrics(stage or self.default_stage, 0, -1)

    def end(self, message=""):
        self.timer.stop()
        self.top.hide()
        self.cancel.hide()
        self.progress.hide()
        self.detail.hide()
        self.start_button.show()
        self.message.setText(message)

    def _changed(self, value):
        self.pct.setText(f"{value}%")
        if self.timer.isActive():
            self.tick()

    def update_metrics(self, stage, speed, eta):
        self.stage.setToolTip(stage)
        self.stage.setText(self.stage.fontMetrics().elidedText(
            stage, Qt.ElideMiddle, max(290, self.width() - 244)))
        self.speed, self.eta, self.updated = speed, eta, time.monotonic()
        if self.timer.isActive():
            self.tick()

    def tick(self):
        now = time.monotonic()
        elapsed = now - self.started
        delta = now - getattr(self, "updated", now)
        value = self.progress.value()
        if delta > 12 and self.stage.toolTip() and self.speed > 0:
            self.stage.setText("正在等待 FFmpeg 更新进度，可取消任务")
        eta = getattr(self, "eta", -1)
        if not getattr(self, "speed", 0) and 0 < value < 99 and elapsed > 2:
            eta = elapsed * (100 - value) / value
        remaining = clock(max(1, eta - delta)) if eta > 0 and delta < 5 else "估算中"
        speed = f"{self.speed:.2f}×" if getattr(self, "speed", 0) and delta < 4 else "—"
        self.detail.setText(f"速度  {speed}      已用  {clock(elapsed)}      预计剩余  {remaining}      ")


class Check(QCheckBox):
    """复选框的可点击范围与文本、勾选标记保持一致。"""
    def paintEvent(self, event):
        c = theme.colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        y = (self.height()-17)//2
        p.setPen(QPen(QColor(c["LINK" if self.hasFocus() or self.underMouse() else "ARROW"]), 1))
        p.setBrush(QColor(c["ACCENT" if self.isChecked() else "CARD"]))
        p.drawRoundedRect(1, y, 17, 17, 4, 4)
        if self.isChecked():
            p.setPen(QPen(Qt.white, 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawLine(5, y+9, 8, y+12)
            p.drawLine(8, y+12, 14, y+5)
        p.setPen(QColor(c["TEXT"]))
        p.drawText(self.rect().adjusted(27, 0, 0, 0), Qt.AlignVCenter, self.text())
        p.end()

    def sizeHint(self):
        return QSize(self.fontMetrics().horizontalAdvance(self.text())+32, 26)


class Combo(QComboBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        theme.icon("down").paint(p, self.width()-24, self.height()//2-7, 14, 14)
        p.end()


class Spin(QSpinBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        center = self.height()//2
        theme.icon("up").paint(p, self.width()-20, center-12, 12, 12)
        theme.icon("down").paint(p, self.width()-20, center, 12, 12)
        p.end()


def spin(lo, hi, value, suffix=""):
    obj = Spin()
    obj.lineEdit().setTextMargins(7, 0, 0, 0)
    obj.setRange(lo, hi)
    obj.setValue(value)
    obj.setSuffix(suffix)
    obj.setMinimumWidth(100)
    return obj


def combo(items, index=0):
    obj = Combo()
    obj.addItems(list(items))
    obj.setCurrentIndex(index)
    obj.setMinimumWidth(120)
    return obj


def output_row(tab):
    from PySide6.QtWidgets import QLineEdit
    tab.txt_output = QLineEdit()
    tab.txt_output.setPlaceholderText("选择输出位置")
    tab.txt_output.addAction(theme.icon("folder", "LINK"), QLineEdit.LeadingPosition)
    tab.btn_browse_out = button("浏览…", role="secondary")
    tab.btn_browse_out.clicked.connect(tab._browse_output)
    return row("输出文件", (tab.txt_output, 1), tab.btn_browse_out, height=62, gap=14)


def confirm_output(tab, output):
    from PySide6.QtWidgets import QMessageBox
    return not os.path.exists(output) or theme.msg_question(
        tab, "替换现有文件？", f"验证成功后将替换此文件。\n{output}",
        confirm_text="替换文件") == QMessageBox.Yes


class WatermarkPreview(QWidget):
    """视频帧预览或纸面排版示意。避免在绘制回调里做磁盘读写。"""

    def __init__(self, tab, document=False):
        super().__init__()
        self.tab = tab
        self.document = document
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumHeight(200)
        self.setMinimumWidth(215)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        if self.document:
            self.draw_paper(p)
        else:
            self.draw_media(p)
        p.end()

    def draw_media(self, p):
        listing = self.tab.file_list
        item = listing.currentItem() or listing.item(0)
        image = item.data(Qt.UserRole + 5) if item else None
        bounds = self.rect().adjusted(4, 4, -4, -4)
        p.setBrush(QColor("#203856" if theme.UI_THEME == "light" else "#172436"))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(bounds, 12, 12)
        if image and not image.isNull():
            bounds.setSize(image.size().scaled(bounds.size(), Qt.KeepAspectRatio))
            bounds.moveCenter(self.rect().center())
            p.drawImage(bounds, image)
        else:
            p.setBrush(QColor("#375780"))
            p.drawEllipse(bounds.center(), 60, 60)
            theme.icon("play", "#7ba7d8", 40).paint(p, self.width()//2-20, self.height()//2-20, 40, 40)
        p.setClipRect(bounds)
        f = QFont(self.font())
        f.setPixelSize(max(8, int(self.tab.spn_size.value()*bounds.height()/600)))
        p.setFont(f)
        p.setOpacity(self.tab.spn_alpha.value()/100)
        color = QColor(self.tab.txt_color.text().strip())
        p.setPen(color if color.isValid() else QColor("red"))
        p.drawText(bounds, Qt.AlignCenter, self.tab.txt_text.text() or "水印")

    def draw_paper(self, p):
        t = self.tab
        p.fillRect(self.rect(), QColor(theme.colors()["SOFT"]))
        size = QSize(210, 297).scaled(self.width()-34, self.height()-22, Qt.KeepAspectRatio)
        p.translate((self.width()-size.width())/2, (self.height()-size.height())/2)
        p.scale(size.width()/420, size.height()/594)
        p.fillRect(0, 0, 420, 594, QColor("#ffffff"))
        p.setPen(QColor("#253353"))
        f = QFont(self.font())
        f.setPixelSize(29)
        f.setBold(True)
        p.setFont(f)
        p.drawText(36, 80, "山野旅行手册")
        for y in [120, 392]:
            for i in range(10):
                p.fillRect(38, y + i*14, 270 if i == 9 else 340, 4, QColor("#d3d9e4"))
        for i, h in enumerate([43, 60, 37, 72, 86, 65, 98, 88]):
            p.fillRect(40+i*43, 363-h, 32, h, QColor("#85a8ee"))
        p.setClipRect(0, 0, 420, 594)
        if t._current_mode() >= t.MODE_WM:
            tag = "wm" if t._current_mode() == t.MODE_WM else "img"
            def value(key):
                return getattr(t, f"spn_{tag}_{key}").value()
            rows, cols = value("rows"), value("cols")
            p.setOpacity(value("alpha")/100)
            f.setPixelSize(round(value("size")*.9))
            p.setFont(f)
            for r in range(rows):
                for col in range(cols):
                    p.save()
                    p.translate((col+.5)*420/cols, (r+.5)*594/rows)
                    p.rotate(-value("angle"))
                    p.drawText(-300, -60, 600, 120, Qt.AlignCenter,
                               getattr(t, f"txt_{tag}_text").text()[:120] or "水印")
                    p.restore()
