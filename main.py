import sys
import os

# 必须在导入 PySide6 之前设置
os.environ['QT_AUTO_SCREEN_SCALE_FACTOR'] = '1'
os.environ['QT_ENABLE_HIGHDPI_SCALING'] = '1'

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QHBoxLayout, QStackedWidget,
)
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QIcon

import debug_log
from app_log import logger
from config import Config
from ui import theme
from ui.controls import label, layout, row, button, rule
from ui.widgets import NavRail
from ui.tabs.merge_tab import MergeTab
from ui.tabs.compress_tab import CompressTab
from ui.tabs.pdf_tab import PdfTab
from ui.tabs.watermark_tab import WatermarkTab
from ui.tabs.settings_tab import SettingsTab

def _asset_path(name):
    """打包后资源在解包目录，开发时在源码目录。"""
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.executable)))
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, "assets", name)


def _window_icon():
    new_icon = _asset_path("mediakit.ico")
    if os.path.isfile(new_icon):
        return QIcon(new_icon)
    jpg = _asset_path("icon.jpg")
    ico = _asset_path("icon.ico")
    if os.path.exists(jpg):
        icon = QIcon(jpg)
        if not icon.isNull():
            return icon
    if os.path.exists(ico):
        return QIcon(ico)
    return QIcon()


def _install_windows_frame_icon(widget):
    """任务栏用的是窗口图标，不是 exe 文件里的图标资源。

    Qt 只会按系统小图标尺寸生成一张 HICON，Windows 再拉到任务栏就会发糊。
    这里改成装入 256 的图标，让系统缩小。
    """
    if sys.platform != "win32":
        return
    ico = _asset_path("mediakit.ico")
    if not os.path.exists(ico):
        ico = _asset_path("icon.ico")
    if not os.path.exists(ico):
        return
    import ctypes
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.LoadImageW.argtypes = [
        ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint,
        ctypes.c_int, ctypes.c_int, ctypes.c_uint,
    ]
    user32.LoadImageW.restype = ctypes.c_void_p
    user32.SendMessageW.argtypes = [
        ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_void_p,
    ]
    user32.SendMessageW.restype = ctypes.c_void_p
    user32.DestroyIcon.argtypes = [ctypes.c_void_p]
    user32.DestroyIcon.restype = ctypes.c_int

    hicon = user32.LoadImageW(None, ico, 1, 256, 256, 0x0010)
    if not hicon:
        return
    hwnd = int(widget.winId())
    user32.SendMessageW(hwnd, 0x0080, 0, hicon)
    user32.SendMessageW(hwnd, 0x0080, 1, hicon)
    old = getattr(widget, "_frame_hicon", None)
    widget._frame_hicon = hicon
    if old and old != hicon:
        user32.DestroyIcon(old)


# ==================== 主窗口 ====================
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.config = Config()
        self._theme = self.config.get("theme", "light")
        self.setWindowTitle(theme.APP_NAME)
        self.setMinimumSize(844, 590)
        self.resize(1180, 800)
        self.setWindowIcon(_window_icon())

        root = QWidget()
        root.setObjectName("pageContent")
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)

        self.nav = NavRail(theme.UI_ICONS)
        self.stack = QStackedWidget()
        self.merge_tab = MergeTab(self.config, self.statusBar())
        self.compress_tab = CompressTab(self.config, self.statusBar())
        self.watermark_tab = WatermarkTab(self.config, self.statusBar())
        self.pdf_tab = PdfTab(self.config, self.statusBar())
        self.settings_tab = SettingsTab(self.config)
        for page in (self.merge_tab, self.compress_tab, self.watermark_tab,
                     self.pdf_tab, self.settings_tab):
            self.stack.addWidget(page)

        h.addWidget(self.nav)
        right = QWidget()
        content = layout(right, gap=0)
        self.collapse = button("", "side", "tiny", "切换侧栏")
        self.collapse.clicked.connect(lambda: self.nav.setVisible(self.nav.isHidden()))
        self.title = label(NavRail.titles[0], "title")
        self.notice = label("", "sub")
        self.notice.setSizePolicy(self.stack.sizePolicy())
        self.statusBar().messageChanged.connect(self.notice.setText)
        self.statusBar().hide()
        content.addWidget(row(self.collapse, rule(True), self.title, None, self.notice,
                              gap=13, margins=(21, 0, 29, 0), height=65))
        content.addWidget(self.stack, 1)
        h.addWidget(right, 1)
        self.setCentralWidget(root)

        self.nav.page_changed.connect(self.stack.setCurrentIndex)
        self.stack.currentChanged.connect(lambda i: self.title.setText(NavRail.titles[i]))
        self.nav.theme_toggled.connect(self._toggle_theme)
        self.settings_tab.theme_changed.connect(self.set_theme)
        self.settings_tab.settings_saved.connect(self._sync_encode_speed)
        self.nav.set_theme_label(self._theme)

        ff_path = self.config.get("ffmpeg_path", "")
        ff_ok = bool(ff_path and os.path.isfile(ff_path) and
                     os.path.isfile(self.config.get("ffprobe_path", "") or ""))
        self.nav.set_ffmpeg_status(ff_ok)
        if ff_ok:
            self.statusBar().showMessage("就绪")
        else:
            self.statusBar().showMessage("请检查 FFmpeg 和 FFprobe")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "nav"):
            self.nav.compact(event.size().width() < 1010)

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, lambda: _install_windows_frame_icon(self))

    def closeEvent(self, event):
        # 避免销毁运行中的 QThread，或让 ffmpeg 在主窗口关闭后继续写入。
        tabs = (self.merge_tab, self.compress_tab, self.watermark_tab, self.pdf_tab)
        if any(tab.worker and tab.worker.isRunning() for tab in tabs):
            event.ignore()
            self.statusBar().showMessage("任务仍在运行，请先取消或等待完成再关闭窗口。")
            return
        probes = [self.settings_tab._nvenc_worker, *self.merge_tab._compat_workers]
        for tab in (self.merge_tab, self.watermark_tab):
            probes.extend(getattr(tab.file_list, "_detail_workers", []))
        probes.extend(getattr(self.compress_tab, "_probes", []))
        probes = [worker for worker in probes if worker is not None]
        if any(worker.isRunning() for worker in probes):
            event.ignore()
            for worker in probes:
                worker.requestInterruption()
            self.statusBar().showMessage("正在结束媒体检测…")
            QTimer.singleShot(150, self.close)
            return
        super().closeEvent(event)

    def _sync_encode_speed(self):
        self.compress_tab.sync_defaults()
        self.merge_tab._summary()
        speed = self.config.get("encode_speed", "balanced")
        for tab in (self.merge_tab, self.compress_tab, self.watermark_tab):
            tab.sync_speed(speed)


    def _toggle_theme(self):
        self.set_theme("light" if self._theme == "dark" else "dark")

    def set_theme(self, name, persist=True):
        app = QApplication.instance()
        name, icons = theme.apply_app_theme(app, name)
        self._theme = name
        self.nav.refresh_icons(icons)
        self.nav.set_theme_label(name)
        self.settings_tab.sync_theme(name)
        self.pdf_tab.refresh_icons(icons)
        self.merge_tab.refresh_theme_chrome()
        self.watermark_tab.refresh_theme_chrome()
        if persist:
            try:
                self.config.set("theme", name)
            except OSError as exc:
                theme.msg_warn(self, "主题已切换，无法保存设置", str(exc))


def _self_test(app, window):
    """供便携包验收使用，检查页面、弹窗和随包程序，不写入用户偏好。"""
    import subprocess
    from PySide6.QtWidgets import QMessageBox

    window.setAttribute(Qt.WA_DontShowOnScreen)
    window.show()
    try:
        for mode in ("light", "dark"):
            window.set_theme(mode, persist=False)
            for index in range(window.stack.count()):
                window.nav.group.button(index).click()
                app.processEvents()
                if window.stack.currentIndex() != index:
                    return 2
                if window.stack.currentWidget() is window.pdf_tab:
                    for j, btn in enumerate(window.pdf_tab.mode_btns):
                        btn.click()
                        app.processEvents()
                        if window.pdf_tab.stack.currentIndex() != j:
                            return 3
                if window.grab().isNull():
                    return 4
            for flags in (QMessageBox.Ok, QMessageBox.Yes | QMessageBox.No):
                box = theme._make_message_box(window, "按钮自检", "检查文字布局", "LINK", flags)
                try:
                    box.setAttribute(Qt.WA_DontShowOnScreen)
                    box.show()
                    app.processEvents()
                    for button in box.buttons():
                        label = button.text().strip()
                        if (not label or not button.isVisible() or button.grab().isNull()
                                or button.width() < button.fontMetrics().horizontalAdvance(label) + 20):
                            return 5
                finally:
                    box.close()
                    box.deleteLater()
        for key in ("ffmpeg_path", "ffprobe_path"):
            subprocess.run([window.config.get(key), "-version"], timeout=15, check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return 0
    except Exception:
        logger.exception("程序自检失败")
        return 1
    finally:
        worker = window.settings_tab._nvenc_worker
        if worker:
            worker.wait()
        window.close()


def main():
    try:
        QApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )
    except Exception:
        logger.debug("当前 Qt 不支持高精度缩放取整策略", exc_info=True)

    app = QApplication(sys.argv)
    theme.install_base_style(app)
    app.setWindowIcon(_window_icon())
    config = Config()
    debug_log.set_enabled(bool(config.get("merge_debug_log", True)))
    theme.apply_app_theme(app, config.get("theme", "light"))
    window = MainWindow()
    if "--self-test" in sys.argv:
        sys.exit(_self_test(app, window))
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
