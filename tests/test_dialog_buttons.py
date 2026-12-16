"""对弹窗的实际渲染、键盘默认动作和长日志布局做回归检查。"""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton

from ui import theme


@pytest.fixture(scope="module")
def app():
    instance = QApplication.instance() or QApplication([])
    if not hasattr(theme, "_CHEVRON_STYLE"):
        theme.install_base_style(instance)
    return instance


@pytest.fixture(params=["light", "dark"])
def dialog(request, app):
    previous = theme.UI_THEME
    theme.apply_app_theme(app, request.param)
    opened = []

    def create(flags, text="磁盘上的原文件会保留。", action="清空列表"):
        box = theme._make_message_box(None, "操作提示", text, "LINK", flags, action)
        opened.append(box)
        box.setAttribute(Qt.WA_DontShowOnScreen)
        box.show()
        app.processEvents()
        return box

    yield create
    for box in opened:
        box.close()
        box.deleteLater()
    theme.apply_app_theme(app, previous)


def _luminance(color):
    def linear(c):
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    return sum(k * linear(c) for k, c in zip((.2126, .7152, .0722), color.getRgbF()[:3]))


def _check_render(button, primary):
    # 文字属性非空也可能画不出来，检查实际按钮中心的像素，排除圆角和焦点边框。
    assert button.isVisible() and button.text().strip()
    img = button.grab().toImage()
    w, h = img.width(), img.height()
    bg = img.pixelColor(w // 2, h // 7)
    fg = QColor("white" if primary else theme.colors()["TEXT"])
    lo, hi = sorted((_luminance(fg), _luminance(bg)))
    assert (hi + .05) / (lo + .05) >= 4.5
    if primary:
        assert bg.blue() > bg.red() + 80
    ink = 0
    for y in range(h // 4, 3 * h // 4):
        for x in range(w // 6, 5 * w // 6):
            if abs(_luminance(img.pixelColor(x, y)) - _luminance(bg)) > (hi - lo) * .5:
                ink += 1
    assert ink > 5, f"按钮没有画出可见文字，{button.text()}"


@pytest.mark.parametrize("flags,flag,caption", [
    (QMessageBox.Ok, QMessageBox.Ok, "确定"),
    (QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes, "清空列表"),
    (QMessageBox.Yes | QMessageBox.No, QMessageBox.No, "取消"),
])
def test_button_contrast_and_text_in_every_state(dialog, app, flags, flag, caption):
    box = dialog(flags)
    button = box.button(flag)
    assert button.text() == caption
    size = button.size()
    assert size.width() >= button.fontMetrics().horizontalAdvance(caption) + 20
    for hover, pressed in [(False, False), (True, False), (True, True)]:
        button.setAttribute(Qt.WA_UnderMouse, hover)
        app.sendEvent(button, QEvent(QEvent.Enter if hover else QEvent.Leave))
        button.setDown(pressed)
        app.processEvents()
        _check_render(button, flag != QMessageBox.No)
        assert button.size() == size
    button.setDown(False)
    button.click()
    assert box.result() == flag


@pytest.mark.parametrize("key", [Qt.Key_Return, Qt.Key_Escape])
def test_overwrite_defaults_to_cancel(dialog, key):
    box = dialog(QMessageBox.Yes | QMessageBox.No, action="替换原视频")
    cancel, confirm = box.button(QMessageBox.No), box.button(QMessageBox.Yes)
    assert box.defaultButton() is cancel and box.escapeButton() is cancel
    assert confirm.text() == "替换原视频"
    assert confirm.width() >= confirm.fontMetrics().horizontalAdvance(confirm.text()) + 20
    assert confirm.height() == cancel.height()
    QTest.keyClick(box, key)
    assert box.result() == QMessageBox.No


def test_log_details_leave_buttons_visible(dialog, app):
    message = "日志内容：输入时间戳异常。\n" * 80
    box = dialog(QMessageBox.Ok, message)
    assert box.detailedText() == message
    assert len(box.informativeText().splitlines()) <= 6
    details = next(b for b in box.findChildren(QPushButton)
                   if box.standardButton(b) == QMessageBox.NoButton)
    initial = details.text()
    for expanded in (True, False):
        details.click()
        app.processEvents()
        assert (details.text() != initial) == expanded
        for b in (details, box.button(QMessageBox.Ok)):
            assert b.isVisible()
            assert b.width() >= b.fontMetrics().horizontalAdvance(b.text()) + 20
            assert b.mapTo(box, b.rect().bottomRight()).y() < box.height()


def test_long_path_keeps_extension_and_full_details(dialog):
    target = "D:\\media\\" + "A" * 150 + ".mp4"
    message = "验证成功后将替换此文件。\n" + target
    box = dialog(QMessageBox.Yes | QMessageBox.No, message, "替换文件")
    assert box.detailedText() == message
    assert box.informativeText().endswith(".mp4")
    assert len(box.informativeText()) < len(message)
    for button in box.findChildren(QPushButton):
        assert button.width() >= button.fontMetrics().horizontalAdvance(button.text()) + 30
    _check_render(box.button(QMessageBox.Yes), True)
