# -*- coding: utf-8 -*-
import os
import tempfile

from PySide6.QtWidgets import QMessageBox
from PySide6.QtGui import QPalette, QColor

APP_NAME = "媒体工具箱"
APP_TAGLINE = "视频 · PDF · 本地处理"

UI_ICONS = {}

THEMES = {
    "light": {
        "BG": "#eef3f1",
        "NAV_BG": "#ffffff",
        "CARD": "#ffffff",
        "INPUT_BG": "#f7faf9",
        "INPUT_FOCUS_BG": "#ffffff",
        "LOG_BG": "#f4f7f6",
        "BORDER": "#d7e0dd",
        "BORDER_HOVER": "#b7c7c2",
        "TEXT": "#1f2a28",
        "TEXT_MUTED": "#6b7c77",
        "TEXT_TITLE": "#2c3a37",
        "ACCENT": "#0d9f8a",
        "ACCENT_HOVER": "#0b8b79",
        "ACCENT_PRESSED": "#097365",
        "ACCENT_SOFT": "rgba(13, 159, 138, 0.12)",
        "ACCENT_SOFT2": "rgba(13, 159, 138, 0.18)",
        "ON_ACCENT": "#ffffff",
        "BTN_BG": "#ffffff",
        "BTN_TEXT": "#2c3a37",
        "BTN_HOVER": "#f3f8f6",
        "BTN_DISABLED_BG": "#eef3f1",
        "BTN_DISABLED_TEXT": "#9aa8a4",
        "DANGER": "#d45454",
        "DANGER_BORDER": "#f0b4b4",
        "DANGER_BG": "#fff6f6",
        "DANGER_HOVER": "#fdecec",
        "SUCCESS": "#1a9e6a",
        "WARNING": "#c9891a",
        "ERROR": "#d45454",
        "SCROLL": "#c5d2ce",
        "SCROLL_HOVER": "#9aada7",
        "HOVER_ITEM": "#f3f8f6",
        "SELECT_TEXT": "#0b8b79",
        "ICON": "#4a5d58",
        "CHECK": "#ffffff",
        "RADIUS": "8px",
        "RADIUS_SM": "6px",
    },
    "dark": {
        "BG": "#15191b",
        "NAV_BG": "#1a1f22",
        "CARD": "#1e2427",
        "INPUT_BG": "#15191b",
        "INPUT_FOCUS_BG": "#121618",
        "LOG_BG": "#121618",
        "BORDER": "#2c3438",
        "BORDER_HOVER": "#3d4a4e",
        "TEXT": "#e7eeec",
        "TEXT_MUTED": "#8b9a95",
        "TEXT_TITLE": "#d5e0dc",
        "ACCENT": "#2dd4bf",
        "ACCENT_HOVER": "#5eead4",
        "ACCENT_PRESSED": "#14b8a6",
        "ACCENT_SOFT": "rgba(45, 212, 191, 0.12)",
        "ACCENT_SOFT2": "rgba(45, 212, 191, 0.18)",
        "ON_ACCENT": "#042f2e",
        "BTN_BG": "#252c30",
        "BTN_TEXT": "#d5e0dc",
        "BTN_HOVER": "#2c3539",
        "BTN_DISABLED_BG": "#1a1f22",
        "BTN_DISABLED_TEXT": "#5c6b67",
        "DANGER": "#f0a0a0",
        "DANGER_BORDER": "#7f1d1d",
        "DANGER_BG": "#2a1616",
        "DANGER_HOVER": "#3a1c1c",
        "SUCCESS": "#34d399",
        "WARNING": "#fbbf24",
        "ERROR": "#f87171",
        "SCROLL": "#3d4a4e",
        "SCROLL_HOVER": "#5c6b67",
        "HOVER_ITEM": "#252c30",
        "SELECT_TEXT": "#5eead4",
        "ICON": "#c5d4cf",
        "CHECK": "#042f2e",
        "RADIUS": "8px",
        "RADIUS_SM": "6px",
    },
}


def _hex_rgba(value):
    value = value.lstrip("#")
    return (int(value[0:2], 16), int(value[2:4], 16),
            int(value[4:6], 16), 255)


def _gen_ui_icons(theme=None):
    """按当前主题生成箭头 / 对勾 / 导航图标。"""
    from PIL import Image, ImageDraw

    theme = theme or THEMES["light"]
    d = os.path.join(tempfile.gettempdir(), "MediaKit_ui")
    os.makedirs(d, exist_ok=True)
    gray = _hex_rgba(theme["ICON"])
    accent = _hex_rgba(theme["ACCENT"])
    check = _hex_rgba(theme["CHECK"])
    icon = _hex_rgba(theme["ICON"])

    def _save(name, size, draw_fn):
        img = Image.new("RGBA", size, (0, 0, 0, 0))
        draw_fn(ImageDraw.Draw(img))
        path = os.path.join(d, name)
        img.save(path)
        return path.replace("\\", "/")

    def _stroke_icon(draw_fn):
        def _inner(dr):
            draw_fn(dr, icon)
        return _inner

    icons = {
        "__ICON_DOWN__": _save(
            "arrow_down.png", (12, 8),
            lambda dr: dr.polygon([(0, 0), (12, 0), (6, 8)], fill=gray)),
        "__ICON_DOWN_FOCUS__": _save(
            "arrow_down_focus.png", (12, 8),
            lambda dr: dr.polygon([(0, 0), (12, 0), (6, 8)], fill=accent)),
        "__ICON_UP__": _save(
            "arrow_up.png", (12, 8),
            lambda dr: dr.polygon([(0, 8), (12, 8), (6, 0)], fill=gray)),
        "__ICON_CHECK__": _save(
            "check.png", (14, 12),
            lambda dr: dr.line([(2, 6), (5, 9), (12, 2)],
                               fill=check, width=2)),
        "__NAV_MERGE__": _save(
            "nav_merge.png", (20, 20),
            _stroke_icon(lambda dr, c: (
                dr.rectangle([1, 5, 12, 16], outline=c, width=2),
                dr.rectangle([8, 3, 19, 14], outline=c, width=2),
            ))),
        "__NAV_COMPRESS__": _save(
            "nav_compress.png", (20, 20),
            _stroke_icon(lambda dr, c: (
                dr.line([(4, 5), (10, 11), (16, 5)], fill=c, width=2),
                dr.line([(4, 10), (10, 16), (16, 10)], fill=c, width=2),
            ))),
        "__NAV_WATERMARK__": _save(
            "nav_watermark.png", (20, 20),
            _stroke_icon(lambda dr, c: (
                dr.polygon([(10, 2), (17, 11), (10, 18), (3, 11)], outline=c),
                dr.ellipse([7, 8, 13, 14], outline=c, width=2),
            ))),
        "__NAV_PDF__": _save(
            "nav_pdf.png", (20, 20),
            _stroke_icon(lambda dr, c: (
                dr.polygon([(4, 2), (12, 2), (16, 6), (16, 18), (4, 18)],
                           outline=c),
                dr.line([(12, 2), (12, 6), (16, 6)], fill=c, width=2),
            ))),
        "__NAV_SETTINGS__": _save(
            "nav_settings.png", (20, 20),
            _stroke_icon(lambda dr, c: (
                dr.ellipse([3, 3, 17, 17], outline=c, width=2),
                dr.ellipse([7, 7, 13, 13], outline=c, width=2),
            ))),
        "__NAV_DOT__": _save(
            "nav_dot.png", (8, 8),
            lambda dr: dr.ellipse([0, 0, 7, 7], fill=gray)),
    }
    global UI_ICONS
    UI_ICONS = icons
    return icons


# ==================== 明暗主题（小圆角卡片） ====================
STYLE_TEMPLATE = """
/* === 基础 === */
QMainWindow, QDialog {
    background-color: __BG__;
}
QWidget {
    color: __TEXT__;
    font-family: "Segoe UI", "Microsoft YaHei UI", "PingFang SC", sans-serif;
    font-size: 13px;
    background-color: transparent;
}

/* === 侧栏 === */
QWidget#navRail {
    background-color: __NAV_BG__;
    border-right: 1px solid __BORDER__;
}
QLabel#brandTitle {
    color: __TEXT__;
    font-size: 16px;
    font-weight: 700;
    padding: 0px;
}
QLabel#brandSub {
    color: __TEXT_MUTED__;
    font-size: 11px;
    padding: 0px 0px 4px 0px;
}
QLabel#navStatus {
    color: __TEXT_MUTED__;
    font-size: 11px;
    padding: 8px 4px 0px 4px;
}
QPushButton#navItem {
    background-color: transparent;
    color: __TEXT_MUTED__;
    border: none;
    border-radius: __RADIUS_SM__;
    text-align: left;
    padding: 9px 12px;
    min-height: 20px;
    font-weight: 500;
    font-size: 13px;
}
QPushButton#navItem:hover {
    background-color: __HOVER_ITEM__;
    color: __TEXT__;
}
QPushButton#navItem:checked {
    background-color: __ACCENT_SOFT__;
    color: __ACCENT__;
    font-weight: 600;
}
QPushButton#navItem:pressed {
    background-color: __ACCENT_SOFT__;
}
QPushButton#themeToggle {
    background-color: __BTN_BG__;
    color: __BTN_TEXT__;
    border: 1px solid __BORDER__;
    border-radius: __RADIUS_SM__;
    padding: 6px 10px;
    min-height: 18px;
    font-weight: 500;
}
QPushButton#themeToggle:hover {
    border-color: __ACCENT__;
    color: __ACCENT__;
}

/* === 功能平铺卡片（互斥选择） === */
QPushButton#modeCard {
    background-color: __BTN_BG__;
    color: __TEXT_MUTED__;
    border: 1px solid __BORDER__;
    border-radius: __RADIUS__;
    padding: 12px 10px;
    min-height: 24px;
    font-weight: 600;
    font-size: 13px;
}
QPushButton#modeCard:hover {
    border-color: __ACCENT__;
    color: __TEXT__;
    background-color: __HOVER_ITEM__;
}
QPushButton#modeCard:checked {
    background-color: __ACCENT_SOFT2__;
    border: 1px solid __ACCENT__;
    color: __ACCENT__;
    font-weight: 700;
}

/* === 按钮 === */
QPushButton {
    background-color: __BTN_BG__;
    color: __BTN_TEXT__;
    border: 1px solid __BORDER__;
    padding: 7px 14px;
    border-radius: __RADIUS_SM__;
    min-height: 22px;
    font-weight: 500;
}
QPushButton:hover {
    background-color: __BTN_HOVER__;
    border-color: __ACCENT__;
    color: __TEXT__;
}
QPushButton:pressed {
    background-color: __HOVER_ITEM__;
    border-color: __ACCENT__;
}
QPushButton:disabled {
    background-color: __BTN_DISABLED_BG__;
    color: __BTN_DISABLED_TEXT__;
    border-color: __BORDER__;
}
QPushButton#primary {
    background-color: __ACCENT__;
    color: __ON_ACCENT__;
    border: none;
    min-height: 24px;
    font-weight: 700;
    border-radius: __RADIUS__;
}
QPushButton#primary:hover {
    background-color: __ACCENT_HOVER__;
}
QPushButton#primary:pressed {
    background-color: __ACCENT_PRESSED__;
}
QPushButton#primary:disabled {
    background-color: __ACCENT_SOFT2__;
    color: __TEXT_MUTED__;
}
QPushButton#cancel {
    background-color: __DANGER_BG__;
    color: __DANGER__;
    border: 1px solid __DANGER_BORDER__;
    font-weight: 500;
}
QPushButton#cancel:hover {
    background-color: __DANGER_HOVER__;
}

/* === 列表 === */
QListWidget {
    background-color: __INPUT_BG__;
    border: 1px dashed __BORDER_HOVER__;
    border-radius: __RADIUS__;
    padding: 8px;
    outline: none;
}
QListWidget[hasItems="true"] {
    border: 1px solid __BORDER__;
    border-style: solid;
}
QListWidget::item {
    padding: 9px 12px;
    border-radius: __RADIUS_SM__;
    color: __TEXT__;
    margin: 2px 0px;
}
QListWidget::item:selected {
    background-color: __ACCENT_SOFT2__;
    color: __SELECT_TEXT__;
}
QListWidget::item:hover:!selected {
    background-color: __HOVER_ITEM__;
}
QLabel#emptyHint {
    color: __TEXT_MUTED__;
    font-size: 13px;
    background: transparent;
}

/* === 输入框 === */
QLineEdit, QAbstractSpinBox, QComboBox {
    background-color: __INPUT_BG__;
    border: 1px solid __BORDER__;
    border-radius: __RADIUS_SM__;
    padding: 0px 12px;
    color: __TEXT__;
    selection-background-color: __ACCENT_SOFT2__;
    selection-color: __SELECT_TEXT__;
}
QLineEdit:hover, QAbstractSpinBox:hover, QComboBox:hover {
    border-color: __BORDER_HOVER__;
}
QLineEdit:focus, QAbstractSpinBox:focus, QComboBox:focus {
    border: 1px solid __ACCENT__;
    background-color: __INPUT_FOCUS_BG__;
}
QLineEdit:disabled, QAbstractSpinBox:disabled, QComboBox:disabled {
    color: __BTN_DISABLED_TEXT__;
    border-color: __BORDER__;
    background-color: __BTN_DISABLED_BG__;
}

/* === 下拉框 === */
QComboBox::drop-down {
    border: none;
    width: 32px;
}
QComboBox::drop-down:hover {
    background-color: __ACCENT_SOFT__;
    border-top-right-radius: __RADIUS_SM__;
    border-bottom-right-radius: __RADIUS_SM__;
}
QComboBox::down-arrow {
    image: url("__ICON_DOWN__");
    width: 12px;
    height: 8px;
}
QComboBox QAbstractItemView {
    background-color: __CARD__;
    border: 1px solid __BORDER__;
    border-radius: __RADIUS__;
    color: __TEXT__;
    selection-background-color: __ACCENT_SOFT2__;
    selection-color: __SELECT_TEXT__;
    outline: none;
    padding: 6px;
}
QComboBox QAbstractItemView::item {
    padding: 8px 12px;
    border-radius: __RADIUS_SM__;
    min-height: 20px;
}
QComboBox QAbstractItemView::item:hover {
    background-color: __HOVER_ITEM__;
}
QComboBox QAbstractItemView::item:selected {
    background-color: __ACCENT_SOFT2__;
    color: __SELECT_TEXT__;
}

QAbstractSpinBox {
    padding-right: 30px;
}

/* === 数字框箭头 === */
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {
    background-color: transparent;
    border: none;
    width: 24px;
    height: 18px;
    border-radius: 4px;
}
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover {
    background-color: __ACCENT_SOFT__;
}
QAbstractSpinBox::up-button {
    subcontrol-origin: border;
    subcontrol-position: top right;
}
QAbstractSpinBox::down-button {
    subcontrol-origin: border;
    subcontrol-position: bottom right;
}
QAbstractSpinBox::up-arrow {
    image: url("__ICON_UP__");
    width: 12px;
    height: 8px;
}
QAbstractSpinBox::down-arrow {
    image: url("__ICON_DOWN__");
    width: 12px;
    height: 8px;
}

/* === 进度条 === */
QProgressBar {
    background-color: __INPUT_BG__;
    border: 1px solid __BORDER__;
    border-radius: __RADIUS_SM__;
    text-align: center;
    color: __TEXT__;
    min-height: 18px;
    font-weight: 600;
    font-size: 11px;
}
QProgressBar::chunk {
    background-color: __ACCENT__;
    border-radius: __RADIUS_SM__;
}

/* === 日志框 === */
QPlainTextEdit {
    background-color: __LOG_BG__;
    border: 1px solid __BORDER__;
    border-radius: __RADIUS__;
    color: __TEXT_MUTED__;
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 12px;
    padding: 8px;
}

/* === 卡片 === */
QGroupBox {
    background-color: __CARD__;
    border: 1px solid __BORDER__;
    border-radius: __RADIUS__;
    margin-top: 10px;
    padding-top: 34px;
    padding-bottom: 14px;
    padding-left: 14px;
    padding-right: 14px;
    color: __TEXT__;
    font-weight: 600;
    font-size: 13px;
}
QGroupBox::title {
    subcontrol-origin: padding;
    subcontrol-position: top left;
    top: 10px;
    left: 12px;
    background-color: transparent;
    color: __TEXT_TITLE__;
    font-size: 13px;
    font-weight: 700;
}

/* === 滚动区域 === */
QScrollArea {
    background-color: __BG__;
    border: none;
}
QScrollArea > QWidget {
    background-color: __BG__;
}
QWidget#pageContent {
    background-color: __BG__;
}

/* === 复选框 === */
QCheckBox {
    color: __TEXT__;
    spacing: 10px;
    padding: 4px 0px;
}
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid __BORDER_HOVER__;
    background-color: __INPUT_BG__;
}
QCheckBox::indicator:checked {
    background-color: __ACCENT__;
    border-color: __ACCENT__;
    image: url("__ICON_CHECK__");
}
QCheckBox::indicator:hover {
    border-color: __ACCENT__;
}
QCheckBox::indicator:checked:hover {
    background-color: __ACCENT_HOVER__;
    border-color: __ACCENT_HOVER__;
}

/* === 标签状态色 === */
QLabel#info { color: __TEXT_MUTED__; }
QLabel#success { color: __SUCCESS__; font-weight: 600; }
QLabel#warning { color: __WARNING__; font-weight: 600; }
QLabel#error { color: __ERROR__; font-weight: 600; }

/* === 状态栏 === */
QStatusBar {
    background-color: __NAV_BG__;
    color: __TEXT_MUTED__;
    border-top: 1px solid __BORDER__;
    padding: 4px 14px;
    font-size: 12px;
}

/* === 滚动条 === */
QScrollBar:vertical {
    background-color: transparent;
    width: 10px;
    border: none;
    margin: 4px 2px;
}
QScrollBar::handle:vertical {
    background-color: __SCROLL__;
    border-radius: 5px;
    min-height: 40px;
}
QScrollBar::handle:vertical:hover {
    background-color: __SCROLL_HOVER__;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: none;
}
QScrollBar:horizontal {
    background-color: transparent;
    height: 10px;
    border: none;
    margin: 2px 4px;
}
QScrollBar::handle:horizontal {
    background-color: __SCROLL__;
    border-radius: 5px;
    min-width: 40px;
}
QScrollBar::handle:horizontal:hover {
    background-color: __SCROLL_HOVER__;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0;
}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    background: none;
}

/* === 工具提示 === */
QToolTip {
    background-color: __CARD__;
    color: __TEXT__;
    border: 1px solid __BORDER__;
    border-radius: __RADIUS_SM__;
    padding: 6px 10px;
    font-size: 12px;
}

/* === 菜单 / 对话框 === */
QMenu {
    background-color: __CARD__;
    color: __TEXT__;
    border: 1px solid __BORDER__;
    border-radius: __RADIUS__;
    padding: 6px;
}
QMenu::item {
    padding: 8px 24px;
    border-radius: __RADIUS_SM__;
}
QMenu::item:selected {
    background-color: __ACCENT_SOFT2__;
    color: __SELECT_TEXT__;
}
QMessageBox {
    background-color: __CARD__;
}
QMessageBox QLabel {
    color: __TEXT__;
}

QStackedWidget {
    background: transparent;
}
QStackedWidget > QWidget > QWidget {
    background: transparent;
}
"""


def _render_style(theme, icons):
    style = STYLE_TEMPLATE
    for key, value in theme.items():
        style = style.replace("__" + key + "__", str(value))
    for key, path in icons.items():
        style = style.replace(key, path)
    return style


def _apply_palette(app, theme):
    pal = app.palette()
    pal.setColor(QPalette.Window, QColor(theme["BG"]))
    pal.setColor(QPalette.WindowText, QColor(theme["TEXT"]))
    pal.setColor(QPalette.Base, QColor(theme["INPUT_BG"]))
    pal.setColor(QPalette.AlternateBase, QColor(theme["CARD"]))
    pal.setColor(QPalette.ToolTipBase, QColor(theme["CARD"]))
    pal.setColor(QPalette.ToolTipText, QColor(theme["TEXT"]))
    pal.setColor(QPalette.Text, QColor(theme["TEXT"]))
    pal.setColor(QPalette.Button, QColor(theme["BTN_BG"]))
    pal.setColor(QPalette.ButtonText, QColor(theme["BTN_TEXT"]))
    pal.setColor(QPalette.Highlight, QColor(theme["ACCENT"]))
    pal.setColor(QPalette.HighlightedText, QColor(theme["ON_ACCENT"]))
    pal.setColor(QPalette.PlaceholderText, QColor(theme["TEXT_MUTED"]))
    app.setPalette(pal)


def apply_app_theme(app, name):
    """应用浅色或深色主题，并刷新图标。"""
    global UI_THEME
    if name not in THEMES:
        name = "light"
    UI_THEME = name
    theme = THEMES[name]
    icons = _gen_ui_icons(theme)
    _apply_palette(app, theme)
    app.setStyleSheet(_render_style(theme, icons))
    return name, icons


UI_THEME = "light"


def _dialog_style(theme):
    """弹窗专用样式：显式覆盖 top-level 背景，避免 Windows 深色模式擦除成黑底。"""
    return (
        "QMessageBox { background-color: %s; }\n"
        "QMessageBox QLabel { color: %s; background: transparent; }\n"
        "QMessageBox QPushButton { background-color: %s; color: %s; "
        "border: 1px solid %s; border-radius: 6px; padding: 7px 18px; min-width: 64px; }\n"
        "QMessageBox QPushButton:hover { background-color: %s; }\n"
        "QMessageBox QPushButton:default { border: 1px solid %s; }"
        % (
            theme["CARD"], theme["TEXT"], theme["BTN_BG"], theme["BTN_TEXT"],
            theme["BORDER"], theme["BTN_HOVER"], theme["ACCENT"],
        )
    )


def _style_dialog(box):
    theme = THEMES[UI_THEME]
    pal = box.palette()
    pal.setColor(QPalette.Window, QColor(theme["CARD"]))
    pal.setColor(QPalette.WindowText, QColor(theme["TEXT"]))
    pal.setColor(QPalette.Text, QColor(theme["TEXT"]))
    pal.setColor(QPalette.Button, QColor(theme["BTN_BG"]))
    pal.setColor(QPalette.ButtonText, QColor(theme["BTN_TEXT"]))
    box.setPalette(pal)
    box.setStyleSheet(_dialog_style(theme))
    return box


def msg_info(parent, title, text):
    return _style_dialog(QMessageBox(
        QMessageBox.Information, title, text, QMessageBox.Ok, parent)).exec()


def msg_warn(parent, title, text):
    return _style_dialog(QMessageBox(
        QMessageBox.Warning, title, text, QMessageBox.Ok, parent)).exec()


def msg_question(parent, title, text,
                 buttons=QMessageBox.Yes | QMessageBox.No):
    return _style_dialog(QMessageBox(
        QMessageBox.Question, title, text, buttons, parent)).exec()
