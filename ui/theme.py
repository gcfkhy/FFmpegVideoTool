"""原生 Qt 主题、线性图标与系统弹窗。"""
from functools import lru_cache

from PySide6.QtWidgets import QMessageBox, QProxyStyle, QPushButton, QStyle
from PySide6.QtGui import QPalette, QColor, QPainter, QPen, QPolygonF, QIcon, QPixmap
from PySide6.QtCore import Qt, QPointF, QByteArray, QSize, QLibraryInfo, QTranslator
from PySide6.QtSvg import QSvgRenderer

APP_NAME = "媒体工具箱"
UI_THEME = "light"
UI_ICONS = {}
THEMES = {
    "light": dict(BG="#f6f7fa", NAV="#eaf0fd", CARD="#ffffff", BAR="#ffffff",
                  TEXT="#191c23", MUTED="#646d7e", BORDER="#e1e4eb", FIELD="#f3f5f8",
                  SOFT="#e9edf4", RAISED="#ffffff", ACCENT="#007aff", LINK="#0068db",
                  SELECT="#e7f2ff", HOVER="#f2f6fe", ACTIVE="#ffffff", ARROW="#687489",
                  ERROR="#ce352e", SUCCESS="#167646", WARNING="#a85a00"),
    "dark": dict(BG="#1b1d22", NAV="#282d3b", CARD="#272a31", BAR="#22252b",
                 TEXT="#f4f5f8", MUTED="#afb6c4", BORDER="#393e48", FIELD="#32353d",
                 SOFT="#363a44", RAISED="#454954", ACCENT="#0a84ff", LINK="#65afff",
                 SELECT="#253d5a", HOVER="#303948", ACTIVE="#3e495f", ARROW="#b4bdd1",
                 ERROR="#ff827d", SUCCESS="#62d99a", WARNING="#ffbc5d"),
}
_PATHS = {
'merge':'M6.5 7H4Q2 7 2 9V19Q2 21 4 21H14Q16 21 16 19V17M10 3H20Q22 3 22 5V15Q22 17 20 17H10Q8 17 8 15V5Q8 3 10 3Z M13 7.5L17.5 10L13 12.5Z',
'shrink':'M3 3L10 10M4 10H10V4 M21 21L14 14M14 20V14H20M15.5 3H21V8.5M8.5 21H3V15.5',
'water':'M12 2Q16 8 18.5 12A7.5 7.5 0 1 1 5.5 12Q8 8 12 2Z M8 14Q8 17 11 18',
'doc':'M6.5 2H14L20 8V20Q20 22 18 22H6.5Q4.5 22 4.5 20V4Q4.5 2 6.5 2Z M14 2V8H20 M8.5 12H16 M8.5 16H14',
'settings':'M10 2H14L14.7 4.7L17 6L19.7 5.3L21.7 8.7L19.7 10.8V13.2L21.7 15.3L19.7 18.7L17 18L14.7 19.3L14 22H10L9.3 19.3L7 18L4.3 18.7L2.3 15.3L4.3 13.2V10.8L2.3 8.7L4.3 5.3L7 6L9.3 4.7Z M15.5 12a3.5 3.5 0 1 0-7 0a3.5 3.5 0 1 0 7 0',
'sun':'M12 1.5v2M12 20.5v2M1.5 12h2M20.5 12h2M4.5 4.5l1.4 1.4M18.1 18.1l1.4 1.4M4.5 19.5l1.4-1.4M18.1 5.9l1.4-1.4M17 12a5 5 0 1 1-10 0a5 5 0 1 1 10 0',
'moon':'M20.8 15A9 9 0 0 1 9 3.2A9 9 0 1 0 20.8 15Z',
'side':'M5 4H19Q22 4 22 7V17Q22 20 19 20H5Q2 20 2 17V7Q2 4 5 4ZM9 4V20M5.3 8H5.7M5.3 12H5.7',
'min':'M4.5 12H19.5','max':'M5 5H19V19H5Z','x':'M5 5L19 19M5 19L19 5',
'add':'M12 4V20M4 12H20','dots':'M9 5h.01M15 5h.01M9 12h.01M15 12h.01M9 19h.01M15 19h.01',
'sort':'M7 20V4M3 8L7 4L11 8 M14 5H22M14 11H20M14 17H17',
'trash':'M3 6H21 M9 6V3H15V6 M5 6L6 20Q6 21 8 21H16Q18 21 18 20L19 6M10 10V17 M14 10V17',
'tray':'M4 9L2 14V19Q2 21 4 21H20Q22 21 22 19V14L20 9 M2 14H8Q8 17 12 17Q16 17 16 14H22 M12 2V12M8.5 8.5L12 12L15.5 8.5',
'info':'M22 12a10 10 0 1 1-20 0a10 10 0 1 1 20 0 M11 11h1v5h1 M12 7.5v.3',
'done':'M22 12a10 10 0 1 1-20 0a10 10 0 1 1 20 0 M7.5 12l3 3 6-6',
'gpu':'M5 5H19V19H5ZM9 9H15V15H9ZM8.5 2v3M15.5 2v3M8.5 19v3M15.5 19v3M2 8.5h3M2 15.5h3M19 8.5h3M19 15.5h3',
'folder':'M2 6Q2 4 4 4H9L11 6.5H20Q22 6.5 22 8.5V18Q22 20 20 20H4Q2 20 2 18ZM2 10H22',
'logs':'M4.5 4H19.5Q22 4 22 6.5V17.5Q22 20 19.5 20H4.5Q2 20 2 17.5V6.5Q2 4 4.5 4Z M6 9L9 12L6 15M12 15H17',
'up':'M5 15L12 8L19 15','down':'M5 9L12 16L19 9',
'play':'M6 5Q6 3 8 4L20 11Q21.5 12 20 13L8 20Q6 21 6 19Z',
'go':'M4 12H20 M14 6L20 12L14 18','back':'M4 10a8.5 8.5 0 1 1 1.2 7M4 4V10H10'
}
_LOGO = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 42 42" class="logo" aria-hidden="true"><defs><linearGradient id="lg" x2=".55" y2="1"><stop stop-color="#48c0ff"/><stop offset="1" stop-color="#0654ed"/></linearGradient></defs><rect width="42" height="42" rx="11" fill="url(#lg)"/><rect x="8" y="13" width="19" height="18" rx="4.5" fill="none" stroke="white" opacity=".69" stroke-width="2"/><rect x="14" y="9" width="20" height="18" rx="4.6" fill="white"/><path fill="#157aff" d="M21 14Q21 13 22 13.5L29 17.5Q29.8 18 29 18.5L22 22.5Q21 23 21 22Z"/></svg>'


def colors():
    return THEMES[UI_THEME]


@lru_cache(maxsize=160)
def _svg(name, color, size):
    fill = color if name == "play" else "none"
    data = _LOGO if name == "logo" else (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        f'<path d="{_PATHS[name]}" stroke="{color}" fill="{fill}" stroke-width="1.8" '
        'stroke-linecap="round" stroke-linejoin="round"/></svg>')
    image = QPixmap(size * 3, size * 3)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    QSvgRenderer(QByteArray(data.encode())).render(painter)
    painter.end()
    image.setDevicePixelRatio(3)
    return QIcon(image)


def icon(name, color="ARROW", size=20):
    return _svg(name, colors().get(color, color), size)


def tint(widget, name, color="ARROW", size=18):
    widget.setProperty("symbol", name)
    widget.setProperty("tint", color)
    widget.setIconSize(QSize(size, size))
    widget.setIcon(icon(name, color, size))


_STYLE = """
QMainWindow, QWidget#pageContent, QWidget#canvas, QScrollArea {background: @BG; border: none;}
QWidget {color: @TEXT; font-family: "Segoe UI Variable Text","Segoe UI","Microsoft YaHei UI"; font-size:14px;}
QLabel, QCheckBox, QStackedWidget, QWidget#emptyOverlay {background: transparent; border:0;}
QLabel#title {font-size:21px; font-weight:700;}
QLabel#brand {font-size:18px; font-weight:700;}
QLabel#heading {font-size:16px; font-weight:650;}
QLabel#sub, QLabel#info, QLabel#emptyHint {color:@MUTED; font-size:13px;}
QLabel#muted {color:@MUTED; font-size:12px;}
QLabel#stat {color:@LINK; font-weight:650; font-size:19px;}
QLabel#success {color:@SUCCESS; font-size:13px;}
QLabel#warning, QLabel[tone="warning"] {color:@WARNING; font-size:13px;}
QLabel#error {color:@ERROR;}
QFrame#rule {background:@BORDER; border:0;}
QFrame#card {background:@CARD; border:1px solid @BORDER; border-radius:15px;}
QFrame#bottom {background:@BAR; border:0; border-top:1px solid @BORDER;}
QFrame#rail {background:qlineargradient(x1:0,y1:0,x2:0.5,y2:1,stop:0 @NAV,stop:1 @BG);border-right:1px solid @BORDER;}
QPushButton {background:@RAISED; border:1px solid @BORDER; border-radius:9px; padding:0 13px; min-height:32px; font-size:13px; font-weight:500;}
QPushButton:hover {background:@HOVER; border-color:@ARROW;}
QPushButton:pressed {background:@SELECT; color:@LINK;}
QPushButton:focus {border-color:@ACCENT;}
QPushButton#add {color:@LINK; font-weight:600;}
QPushButton#link, QPushButton#tiny, QPushButton#drop {color:@MUTED; padding:0 7px; border:0; background:transparent;}
QPushButton#drop {border-top:1px dashed @BORDER; border-radius:0; font-size:12px;min-height:38px;}
QPushButton#link:hover, QPushButton#tiny:hover, QPushButton#drop:hover {background:@SELECT;color:@LINK;}
QPushButton#danger {color:@ERROR;}
QPushButton#primary {background:@ACCENT; color:white; font-size:15px; font-weight:600; border:none; padding:0 26px; min-height:41px; border-radius:11px;}
QPushButton#primary:hover {background:#238cff;}
QPushButton#primary:pressed {background:#0065df;}
QPushButton:disabled, QPushButton#primary:disabled {color:@MUTED; background:@SOFT;}
QPushButton#nav {background:transparent; text-align:left; padding:0 13px; border:0; font-size:15px; min-height:42px; border-radius:11px;}
QPushButton#nav:hover {background:@HOVER;}
QPushButton#nav:checked {background:@ACTIVE; color:@LINK;font-weight:600;}
QFrame#segment {background:@SOFT; border-radius:10px; border:none;}
QPushButton#choice {background:transparent; color:@MUTED; border:1px solid transparent; padding:0 6px; min-height:27px; border-radius:8px; font-size:13px;}
QPushButton#choice:hover {color:@TEXT; background:@HOVER;}
QPushButton#choice:checked {background:@RAISED;color:@TEXT; border-color:@BORDER; font-weight:600;}
QPushButton#choice:focus {border-color:@ACCENT;}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {background:@FIELD; color:@TEXT; border:1px solid transparent; border-radius:9px; padding:0 10px; min-height:33px; selection-background-color:@ACCENT;}
QSpinBox QLineEdit, QDoubleSpinBox QLineEdit {padding:0 2px 0 7px; min-height:0; border:none; background:transparent;}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {border-color:@ACCENT;}
QComboBox::down-arrow, QSpinBox::up-arrow, QSpinBox::down-arrow { image: none; width:0; height:0; }
QComboBox::drop-down {width:24px; border:none;}
QComboBox QAbstractItemView {background:@CARD; border:1px solid @BORDER; selection-background-color:@SELECT; selection-color:@LINK; padding:4px;}
QSpinBox::up-button,QSpinBox::down-button,QDoubleSpinBox::up-button,QDoubleSpinBox::down-button {width:25px; border:0;}
QCheckBox {spacing:8px;}
QCheckBox::indicator {width:17px; height:17px;}
QListWidget {background:transparent; border:none; outline:0;}
QListWidget[dragHot="true"] {background:@SELECT; border:1px dashed @ACCENT; border-radius:12px;}
QPlainTextEdit {background:@FIELD; color:@MUTED; font-family:"Cascadia Mono","Consolas","Microsoft YaHei UI"; font-size:12px; border:none; padding:10px; border-radius:10px;}
QProgressBar {background:@SOFT; border:0; border-radius:4px;}
QProgressBar::chunk {background:@ACCENT; border-radius:4px;}
QScrollBar:vertical {background:transparent; width:9px; margin:1px;}
QScrollBar::handle:vertical {background:@BORDER; min-height:32px; border-radius:3px;}
QScrollBar::handle:vertical:hover {background:@MUTED;}
QScrollBar::sub-line:vertical,QScrollBar::add-line:vertical {height:0;}
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:transparent;}
QMessageBox,QDialog {background:@CARD;}
QMessageBox QLabel#qt_msgbox_label {font-size:16px; font-weight:600; min-width:208px;}
QMessageBox QLabel#qt_msgbox_informativelabel {color:@TEXT;}
/* 键盘默认按钮可能在布局后变化。各状态保持相同内边距和边框宽度。 */
QDialogButtonBox QPushButton {
    background:@RAISED; color:@TEXT; border:1px solid @BORDER; border-radius:9px;
    min-width:72px; min-height:34px; padding:0 14px; font-size:14px; font-weight:500;
}
QDialogButtonBox QPushButton:hover {background:@HOVER; color:@TEXT; border-color:@ARROW;}
QDialogButtonBox QPushButton:pressed {background:@SELECT; color:@TEXT;}
QDialogButtonBox QPushButton:focus {border-color:@ACCENT;}
QMessageBox QPushButton#dialogAction {background:#0864ce; color:#ffffff; border-color:#0864ce;}
QMessageBox QPushButton#dialogAction:hover {background:#096bd8; color:#ffffff;}
QMessageBox QPushButton#dialogAction:pressed {background:#064fa8; color:#ffffff;}
QMessageBox QPushButton#dialogAction:focus {border-color:#004da6;}
QDialogButtonBox QPushButton:disabled, QMessageBox QPushButton#dialogAction:disabled {
    background:@SOFT; color:@MUTED; border-color:@BORDER;
}
QToolTip {background:@CARD; color:@TEXT; border:1px solid @BORDER; padding:6px;}
"""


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
            color = QColor(theme["MUTED"])
        elif hover:
            color = QColor(theme["TEXT"])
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
    # Qt 会在展开、收起详情时重新生成按钮文字，同时翻译 Qt 文件与颜色对话框。
    if not hasattr(app, "_mediakit_translator"):
        translator = QTranslator(app)
        if translator.load("qtbase_zh_CN", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
            app.installTranslator(translator)
            app._mediakit_translator = translator



def apply_app_theme(app, name):
    global UI_THEME
    UI_THEME = name if name in THEMES else "light"
    c = colors()
    palette = app.palette()
    for role, key in [(QPalette.Window, "BG"), (QPalette.WindowText, "TEXT"),
                      (QPalette.Text, "TEXT"), (QPalette.Base, "CARD"),
                      (QPalette.Button, "RAISED"), (QPalette.ButtonText, "TEXT"),
                      (QPalette.Highlight, "ACCENT"), (QPalette.PlaceholderText, "MUTED")]:
        palette.setColor(role, QColor(c[key]))
    palette.setColor(QPalette.HighlightedText, QColor("white"))
    app.setPalette(palette)
    style = _STYLE
    for key in sorted(c, key=len, reverse=True):
        style = style.replace("@" + key, c[key])
    app.setStyleSheet(style)
    for obj in app.allWidgets():
        name = obj.property("symbol")
        if name:
            obj.setIcon(icon(name, obj.property("tint"), obj.iconSize().width()))
    return UI_THEME, UI_ICONS


def _make_message_box(parent, title, text, kind, buttons, confirm_text="继续"):
    box = QMessageBox(parent)
    box.setOption(QMessageBox.Option.DontUseNativeDialog, True)
    box.setWindowTitle(APP_NAME)
    box.setTextFormat(Qt.PlainText)
    box.setText(title)
    # 多行日志会把按钮推出较矮的屏幕，把完整内容放进可滚动的详情区。
    lines = text.splitlines()
    # 长路径中的连续字符不能可靠换行。保留路径两端和扩展名，详情中可复制原文。
    metrics = box.fontMetrics()
    preview = [metrics.elidedText(line, Qt.ElideMiddle, 380)
               if "\\" in line or "/" in line else line for line in lines[:6]]
    summary = "\n".join(preview)
    if len(summary) > 180 or len(lines) > 6:
        summary = summary[:180].rstrip() + "…"
    if summary != "\n".join(lines):
        box.setInformativeText(summary)
        box.setDetailedText(text)
    else:
        box.setInformativeText(text)
    box.setIconPixmap(icon("done" if kind == "SUCCESS" else "info", kind, 34).pixmap(34, 34))
    box.setStandardButtons(buttons)
    for flag, label in ((QMessageBox.Yes, confirm_text), (QMessageBox.No, "取消"),
                        (QMessageBox.Ok, "确定"), (QMessageBox.Cancel, "取消")):
        button = box.button(flag)
        if button is not None:
            button.setText(label)
            if flag in (QMessageBox.Ok, QMessageBox.Yes):
                button.setObjectName("dialogAction")
                # Qt 创建标准按钮时可能已经缓存了未指定主操作的样式。
                button.style().unpolish(button)
                button.style().polish(button)
    # 视觉主操作与回车默认行为分开，避免误按回车清空或覆盖文件。
    for flag in (QMessageBox.Cancel, QMessageBox.No, QMessageBox.Ok):
        if buttons & flag:
            box.setDefaultButton(flag)
            box.setEscapeButton(flag)
            break
    # 紧凑弹窗会把详情等按钮压到统一的最小宽度，保留字体和样式实测所需的空间。
    for button in box.findChildren(QPushButton):
        button.ensurePolished()
        button.setMinimumWidth(button.sizeHint().width())
    return box


def _message(parent, title, text, kind, buttons, confirm_text="继续"):
    box = _make_message_box(parent, title, text, kind, buttons, confirm_text)
    try:
        return box.exec()
    finally:
        box.deleteLater()


def msg_info(parent, title, text):
    return _message(parent, title, text, "SUCCESS", QMessageBox.Ok)


def msg_warn(parent, title, text):
    return _message(parent, title, text, "WARNING", QMessageBox.Ok)


def msg_question(parent, title, text, buttons=QMessageBox.Yes | QMessageBox.No,
                 *, confirm_text="继续"):
    return _message(parent, title, text, "LINK", buttons, confirm_text)
