# -*- coding: utf-8 -*-
import os
import tempfile

from PySide6.QtWidgets import QMessageBox, QProxyStyle, QStyle
from PySide6.QtGui import QPalette, QColor, QPainter, QPen, QPolygonF
from PySide6.QtCore import Qt, QPointF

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
        "TEXT_MUTED": "#4f615c",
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
        "ARROW": "#aebbb6",
        "ARROW_HOVER": "#3c4e49",
        "SELECT_BG": "#d4f3ee",
        "RADIUS": "8px",
        "RADIUS_SM": "8px",
        "RADIUS_CARD": "12px",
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
        "TEXT_MUTED": "#b3c4bf",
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
        "ARROW": "#7f908b",
        "ARROW_HOVER": "#eef5f2",
        "SELECT_BG": "#1a4540",
        "RADIUS": "8px",
        "RADIUS_SM": "8px",
        "RADIUS_CARD": "12px",
    },
}


def _hex_rgba(value):
    value = value.lstrip("#")
    return (int(value[0:2], 16), int(value[2:4], 16),
            int(value[4:6], 16), 255)


def _gen_ui_icons(theme=None):
    """按当前主题生成对勾、导航、空状态和 PDF 分段图标。"""
    from PIL import Image, ImageDraw

    theme = theme or THEMES["light"]
    d = os.path.join(tempfile.gettempdir(), "MediaKit_ui")
    os.makedirs(d, exist_ok=True)
    check = _hex_rgba(theme["CHECK"])
    icon = _hex_rgba(theme["ICON"])
    on_accent = _hex_rgba(theme["ON_ACCENT"])

    def _save(name, size, draw_fn):
        img = Image.new("RGBA", size, (0, 0, 0, 0))
        draw_fn(ImageDraw.Draw(img))
        path = os.path.join(d, name)
        img.save(path)
        return path.replace("\\", "/")

    def _nav(name, draw_fn):
        return _save(name, (32, 32), lambda dr: draw_fn(dr, icon))

    def _chevron(name, direction, color):
        stroke = _hex_rgba(color)

        def draw(dr):
            if direction == "down":
                dr.line([(3, 5), (8, 10), (13, 5)], fill=stroke, width=2)
            else:
                dr.line([(3, 11), (8, 6), (13, 11)], fill=stroke, width=2)

        return _save(name, (16, 16), draw)

    def _pair(key, filename, draw_fn):
        normal = _save(filename + ".png", (32, 32), lambda dr: draw_fn(dr, icon))
        active = _save(filename + "_on.png", (32, 32),
                       lambda dr: draw_fn(dr, on_accent))
        return normal, active

    def _pdf_word(dr, c):
        dr.rounded_rectangle([6, 3, 26, 29], radius=2, outline=c, width=2)
        dr.line([(11, 11), (21, 11)], fill=c, width=2)
        dr.line([(11, 16), (21, 16)], fill=c, width=2)
        dr.line([(11, 21), (17, 21)], fill=c, width=2)

    def _pdf_ppt(dr, c):
        dr.rounded_rectangle([4, 5, 28, 21], radius=2, outline=c, width=2)
        dr.line([(11, 21), (11, 26)], fill=c, width=2)
        dr.line([(21, 21), (21, 26)], fill=c, width=2)
        dr.line([(8, 26), (24, 26)], fill=c, width=2)

    def _pdf_lock(dr, c):
        dr.arc([10, 3, 22, 16], 200, -20, fill=c, width=2)
        dr.line([(10, 10), (10, 15)], fill=c, width=2)
        dr.line([(21, 10), (21, 15)], fill=c, width=2)
        dr.rounded_rectangle([7, 14, 25, 29], radius=2, outline=c, width=2)

    def _pdf_type(dr, c):
        dr.line([(7, 8), (25, 8)], fill=c, width=2)
        dr.line([(16, 8), (16, 24)], fill=c, width=2)
        dr.line([(11, 24), (21, 24)], fill=c, width=2)

    def _pdf_image(dr, c):
        dr.rounded_rectangle([4, 5, 28, 27], radius=2, outline=c, width=2)
        dr.ellipse([19, 9, 24, 14], outline=c, width=2)
        dr.line([(6, 23), (12, 16)], fill=c, width=2)
        dr.line([(12, 16), (18, 22)], fill=c, width=2)
        dr.line([(18, 22), (23, 17)], fill=c, width=2)
        dr.line([(23, 17), (27, 22)], fill=c, width=2)

    word, word_on = _pair("__PDF_WORD__", "pdf_word", _pdf_word)
    ppt, ppt_on = _pair("__PDF_PPT__", "pdf_ppt", _pdf_ppt)
    lock, lock_on = _pair("__PDF_LOCK__", "pdf_lock", _pdf_lock)
    kind, kind_on = _pair("__PDF_TYPE__", "pdf_type", _pdf_type)
    image, image_on = _pair("__PDF_IMAGE__", "pdf_image", _pdf_image)

    icons = {
        "__ICON_CHECK__": _save(
            "check.png", (14, 12),
            lambda dr: dr.line([(2, 6), (5, 9), (12, 2)],
                               fill=check, width=2)),
        "__ICON_FILE__": _save(
            "file.png", (48, 48),
            lambda dr: (
                dr.rounded_rectangle([10, 4, 38, 44], radius=4, outline=icon, width=2),
                dr.line([(16, 18), (32, 18)], fill=icon, width=2),
                dr.line([(16, 26), (32, 26)], fill=icon, width=2),
                dr.line([(16, 34), (26, 34)], fill=icon, width=2),
            )),
        "__ICON_CHEVRON_DOWN__": _chevron("chevron_down.png", "down", theme["ARROW"]),
        "__ICON_CHEVRON_DOWN_HOVER__": _chevron(
            "chevron_down_hover.png", "down", theme["ARROW_HOVER"]),
        "__ICON_CHEVRON_UP__": _chevron("chevron_up.png", "up", theme["ARROW"]),
        "__ICON_CHEVRON_UP_HOVER__": _chevron(
            "chevron_up_hover.png", "up", theme["ARROW_HOVER"]),
        "__NAV_MERGE__": _nav("nav_merge.png", lambda dr, c: (
            dr.rounded_rectangle([3, 9, 18, 26], radius=2, outline=c, width=2),
            dr.rounded_rectangle([13, 5, 28, 22], radius=2, outline=c, width=2),
        )),
        "__NAV_COMPRESS__": _nav("nav_compress.png", lambda dr, c: (
            dr.line([(7, 8), (16, 16), (25, 8)], fill=c, width=2),
            dr.line([(7, 16), (16, 24), (25, 16)], fill=c, width=2),
        )),
        "__NAV_WATERMARK__": _nav("nav_watermark.png", lambda dr, c: (
            dr.line([(16, 4), (27, 16)], fill=c, width=2),
            dr.line([(27, 16), (16, 28)], fill=c, width=2),
            dr.line([(16, 28), (5, 16)], fill=c, width=2),
            dr.line([(5, 16), (16, 4)], fill=c, width=2),
            dr.ellipse([11, 11, 21, 21], outline=c, width=2),
        )),
        "__NAV_PDF__": _nav("nav_pdf.png", lambda dr, c: (
            dr.line([(7, 4), (18, 4)], fill=c, width=2),
            dr.line([(18, 4), (26, 12)], fill=c, width=2),
            dr.line([(26, 12), (26, 28)], fill=c, width=2),
            dr.line([(26, 28), (7, 28)], fill=c, width=2),
            dr.line([(7, 28), (7, 4)], fill=c, width=2),
            dr.line([(18, 4), (18, 12), (26, 12)], fill=c, width=2),
        )),
        "__NAV_SETTINGS__": _nav("nav_settings.png", lambda dr, c: (
            dr.ellipse([5, 5, 27, 27], outline=c, width=2),
            dr.ellipse([12, 12, 20, 20], outline=c, width=2),
        )),
        "__PDF_WORD__": word,
        "__PDF_WORD_ON__": word_on,
        "__PDF_PPT__": ppt,
        "__PDF_PPT_ON__": ppt_on,
        "__PDF_LOCK__": lock,
        "__PDF_LOCK_ON__": lock_on,
        "__PDF_TYPE__": kind,
        "__PDF_TYPE_ON__": kind_on,
        "__PDF_IMAGE__": image,
        "__PDF_IMAGE_ON__": image_on,
    }
    global UI_ICONS
    UI_ICONS.clear()
    UI_ICONS.update(icons)
    return UI_ICONS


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
    border-left: 3px solid transparent;
    border-radius: __RADIUS__;
    text-align: left;
    padding: 8px 12px 8px 12px;
    min-height: 28px;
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
    border-left: 3px solid __ACCENT__;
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

/* === PDF 分段选择器 === */
QToolButton#modeCard {
    background-color: __BTN_BG__;
    color: __TEXT_MUTED__;
    border: 1px solid __BORDER__;
    border-left-width: 0px;
    border-radius: 0px;
    padding: 6px 2px 6px 2px;
    min-height: 52px;
    font-weight: 600;
    font-size: 11px;
}
QToolButton#modeCard[seg="first"] {
    border-left-width: 1px;
    border-top-left-radius: __RADIUS__;
    border-bottom-left-radius: __RADIUS__;
}
QToolButton#modeCard[seg="last"] {
    border-top-right-radius: __RADIUS__;
    border-bottom-right-radius: __RADIUS__;
}
QToolButton#modeCard:hover:!checked {
    background-color: __HOVER_ITEM__;
    color: __TEXT__;
}
QToolButton#modeCard:checked {
    background-color: __ACCENT__;
    border-color: __ACCENT__;
    color: __ON_ACCENT__;
    font-weight: 700;
}
QToolButton#modeCard:pressed {
    background-color: __ACCENT_PRESSED__;
    color: __ON_ACCENT__;
}

/* === 按钮 === */
QPushButton {
    background-color: __BTN_BG__;
    color: __BTN_TEXT__;
    border: 1px solid __BORDER__;
    padding: 6px 12px;
    border-radius: __RADIUS__;
    min-height: 24px;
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
    min-height: 36px;
    font-weight: 700;
    border-radius: __RADIUS__;
    padding: 8px 16px;
}
QPushButton#primary:hover {
    background-color: __ACCENT_HOVER__;
    color: __ON_ACCENT__;
}
QPushButton#primary:pressed {
    background-color: __ACCENT_PRESSED__;
    color: __ON_ACCENT__;
}
QPushButton#primary:disabled {
    background-color: __BTN_DISABLED_BG__;
    color: __BTN_DISABLED_TEXT__;
}
QPushButton[role="secondary"] {
    background-color: transparent;
    color: __BTN_TEXT__;
    border: 1px solid __BORDER__;
    font-weight: 500;
}
QPushButton[role="secondary"]:hover {
    background-color: __HOVER_ITEM__;
    border-color: __ACCENT__;
    color: __TEXT__;
}
QPushButton[role="secondary"]:pressed {
    background-color: __ACCENT_SOFT__;
    border-color: __ACCENT__;
    color: __TEXT__;
}
QPushButton[role="secondary"]:disabled {
    background-color: transparent;
    color: __BTN_DISABLED_TEXT__;
    border-color: __BORDER__;
}
QPushButton[role="danger"] {
    background-color: transparent;
    color: __DANGER__;
    border: 1px solid transparent;
    font-weight: 600;
}
QPushButton[role="danger"]:hover {
    background-color: __DANGER_HOVER__;
    color: __DANGER__;
    border-color: __DANGER_BORDER__;
}
QPushButton[role="danger"]:pressed {
    background-color: __DANGER_HOVER__;
    color: __DANGER__;
    border-color: __DANGER_BORDER__;
}
QPushButton[role="danger"]:disabled {
    background-color: transparent;
    color: __BTN_DISABLED_TEXT__;
    border-color: transparent;
}
QPushButton#cancel {
    background-color: __DANGER_BG__;
    color: __DANGER__;
    border: 1px solid __DANGER_BORDER__;
    font-weight: 500;
}
QPushButton#cancel:hover {
    background-color: __DANGER_HOVER__;
    color: __DANGER__;
}
QPushButton#cancel:pressed {
    background-color: __DANGER_HOVER__;
    color: __DANGER__;
}
QPushButton#cancel:disabled {
    background-color: __BTN_DISABLED_BG__;
    color: __BTN_DISABLED_TEXT__;
    border-color: __BORDER__;
}

/* === 列表 === */
QListWidget {
    background-color: __INPUT_BG__;
    border: 1px dashed __BORDER_HOVER__;
    border-radius: __RADIUS_CARD__;
    padding: 8px;
    outline: none;
}
QListWidget[hasItems="true"] {
    border: 1px solid __BORDER__;
    border-style: solid;
}
QListWidget[dragHot="true"] {
    border: 1px dashed __ACCENT__;
    background-color: __ACCENT_SOFT__;
}
QListWidget::item {
    padding: 0px;
    margin: 0px;
    border: none;
    background: transparent;
    color: __TEXT__;
}
QListWidget::item:selected {
    background: transparent;
    color: __SELECT_TEXT__;
}
QListWidget::item:hover:!selected {
    background: transparent;
}
QWidget#emptyOverlay,
QLabel#emptyIcon,
QLabel#emptyHint {
    background: transparent;
    border: none;
}
QLabel#emptyHint {
    color: __TEXT_MUTED__;
    font-size: 13px;
}

/* === 输入框 === */
QLineEdit, QAbstractSpinBox, QComboBox {
    background-color: __INPUT_BG__;
    border: 1px solid __BORDER__;
    border-radius: __RADIUS__;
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
    subcontrol-origin: padding;
    subcontrol-position: center right;
    border: none;
    width: 28px;
    background: transparent;
}
QComboBox::drop-down:hover {
    background-color: __ACCENT_SOFT__;
    border-top-right-radius: __RADIUS__;
    border-bottom-right-radius: __RADIUS__;
}
QComboBox::down-arrow {
    image: url("__ICON_CHEVRON_DOWN__");
    width: 12px;
    height: 12px;
}
QComboBox::down-arrow:hover,
QComboBox::down-arrow:on {
    image: url("__ICON_CHEVRON_DOWN_HOVER__");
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
    border-radius: __RADIUS__;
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
    width: 22px;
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
    image: url("__ICON_CHEVRON_UP__");
    width: 10px;
    height: 10px;
}
QAbstractSpinBox::down-arrow {
    image: url("__ICON_CHEVRON_DOWN__");
    width: 10px;
    height: 10px;
}
QAbstractSpinBox::up-arrow:hover,
QAbstractSpinBox::up-arrow:pressed {
    image: url("__ICON_CHEVRON_UP_HOVER__");
}
QAbstractSpinBox::down-arrow:hover,
QAbstractSpinBox::down-arrow:pressed {
    image: url("__ICON_CHEVRON_DOWN_HOVER__");
}

/* === 进度条 === */
QProgressBar {
    background-color: __INPUT_BG__;
    border: 1px solid __BORDER__;
    border-radius: __RADIUS__;
    text-align: center;
    color: __TEXT__;
    min-height: 16px;
    max-height: 16px;
    font-weight: 600;
    font-size: 11px;
}
QProgressBar::chunk {
    background-color: __ACCENT__;
    border-radius: 7px;
}

/* === 日志框 === */
QPlainTextEdit {
    background-color: __LOG_BG__;
    border: 1px solid __BORDER__;
    border-radius: __RADIUS_CARD__;
    color: __TEXT_MUTED__;
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 12px;
    padding: 8px;
}

/* === 卡片 === */
QGroupBox {
    background-color: __CARD__;
    border: 1px solid __BORDER__;
    border-radius: __RADIUS_CARD__;
    margin-top: 8px;
    padding-top: 32px;
    padding-bottom: 16px;
    padding-left: 16px;
    padding-right: 16px;
    color: __TEXT__;
    font-weight: 600;
    font-size: 13px;
}
QGroupBox::title {
    subcontrol-origin: padding;
    subcontrol-position: top left;
    top: 8px;
    left: 16px;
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
QLabel#info[tone="warning"] { color: __WARNING__; font-weight: 600; }
QLabel#success { color: __SUCCESS__; font-weight: 600; }
QLabel#warning,
QLabel[tone="warning"] { color: __WARNING__; font-weight: 600; }
QLabel#error { color: __ERROR__; font-weight: 600; }

/* === 状态栏 === */
QStatusBar {
    background-color: __NAV_BG__;
    color: __TEXT_MUTED__;
    border-top: 1px solid __BORDER__;
    padding: 4px 16px;
    min-height: 22px;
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
    border-radius: __RADIUS_CARD__;
    padding: 6px;
}
QMenu::item {
    padding: 8px 24px;
    border-radius: __RADIUS__;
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


def _qss_url(path):
    """样式表图片用带引号的正斜杠路径。这套 Qt 加载不了 file:/// 地址。"""
    return path.replace("\\", "/")


def _render_style(theme, icons):
    style = STYLE_TEMPLATE
    # 先替换更长的键，避免 __ACCENT__ 吃掉 __ACCENT_HOVER__ 这类名字。
    for key, value in sorted(theme.items(), key=lambda item: len(item[0]), reverse=True):
        style = style.replace("__" + key + "__", str(value))
    for key, path in sorted(icons.items(), key=lambda item: len(item[0]), reverse=True):
        style = style.replace(key, _qss_url(path))
    return style


class ChevronStyle(QProxyStyle):
    """下拉框和数字框用细线箭头，悬停时加深。不用实心三角。"""

    _ARROWS = None

    def _kind(self, element):
        if ChevronStyle._ARROWS is None:
            pe = QStyle.PrimitiveElement
            ChevronStyle._ARROWS = {
                pe.PE_IndicatorArrowDown: "down",
                pe.PE_IndicatorArrowUp: "up",
                pe.PE_IndicatorSpinDown: "down",
                pe.PE_IndicatorSpinUp: "up",
            }
        try:
            element = QStyle.PrimitiveElement(element)
        except (TypeError, ValueError):
            return None
        return ChevronStyle._ARROWS.get(element)

    def drawPrimitive(self, element, option, painter, widget=None):
        kind = self._kind(element)
        if kind is None:
            super().drawPrimitive(element, option, painter, widget)
            return
        self._draw_chevron(painter, option, kind, widget)

    def _draw_chevron(self, painter, option, kind, widget):
        theme = THEMES.get(UI_THEME, THEMES["light"])
        state = option.state
        enabled = bool(state & QStyle.StateFlag.State_Enabled)
        hover = bool(state & QStyle.StateFlag.State_MouseOver) or bool(
            state & QStyle.StateFlag.State_Sunken)
        if widget is not None:
            try:
                hover = hover or widget.underMouse()
            except RuntimeError:
                pass
        if not enabled:
            color = QColor(theme["BTN_DISABLED_TEXT"])
        elif hover:
            color = QColor(theme["ARROW_HOVER"])
        else:
            color = QColor(theme["ARROW"])
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(color)
        pen.setWidthF(1.5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        rect = option.rect
        cx = rect.center().x() + 0.5
        cy = rect.center().y() + 0.5
        span = min(rect.width(), rect.height())
        half_w = 4.5 if span >= 12 else 3.5
        half_h = 2.5 if span >= 10 else 1.8
        if kind == "down":
            points = [
                QPointF(cx - half_w, cy - half_h),
                QPointF(cx, cy + half_h),
                QPointF(cx + half_w, cy - half_h),
            ]
        else:
            points = [
                QPointF(cx - half_w, cy + half_h),
                QPointF(cx, cy - half_h),
                QPointF(cx + half_w, cy + half_h),
            ]
        painter.drawPolyline(QPolygonF(points))
        painter.restore()


def install_base_style(app):
    """Fusion 打底，箭头改成细线。

    必须留住 Python 引用。否则样式对象被回收后，下拉框和数字框就不再画箭头。
    """
    global _CHEVRON_STYLE
    _CHEVRON_STYLE = ChevronStyle("Fusion")
    app.setStyle(_CHEVRON_STYLE)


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
