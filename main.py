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
        self.setMinimumSize(920, 680)
        self.resize(1040, 760)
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
        h.addWidget(self.stack, 1)
        self.setCentralWidget(root)

        self.nav.page_changed.connect(self.stack.setCurrentIndex)
        self.nav.theme_toggled.connect(self._toggle_theme)
        self.settings_tab.theme_changed.connect(self.set_theme)
        self.settings_tab.settings_saved.connect(self._sync_encode_speed)
        self.nav.set_theme_label(self._theme)

        ff_path = self.config.get("ffmpeg_path", "")
        ff_ok = bool(ff_path and os.path.exists(ff_path))
        self.nav.set_ffmpeg_status(ff_ok)
        if ff_ok:
            self.statusBar().showMessage("就绪")
        else:
            self.statusBar().showMessage("未找到可用的 FFmpeg")

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, lambda: _install_windows_frame_icon(self))

    def _sync_encode_speed(self):
        speed = self.config.get("encode_speed", "balanced")
        for tab in (self.merge_tab, self.compress_tab, self.watermark_tab):
            tab.sync_speed(speed)
        self.compress_tab.sync_codec(self.config.get("default_codec", "hevc"))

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
            self.config.set("theme", name)


def main():
    # Qt6 默认开启高 DPI。这两个属性只在 Qt5 里存在。
    for attr in ("AA_EnableHighDpiScaling", "AA_UseHighDpiPixmaps"):
        flag = getattr(Qt, attr, None)
        if flag is not None:
            QApplication.setAttribute(flag, True)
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
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
