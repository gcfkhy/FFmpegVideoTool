# -*- coding: utf-8 -*-
import os
from functools import partial

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QPushButton, QLabel,
    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QCheckBox, QProgressBar,
    QPlainTextEdit, QGroupBox, QFileDialog, QScrollArea, QStackedWidget,
    QButtonGroup, QSizePolicy, QToolButton,
)
from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QIcon

from pdf_tools import (
    PdfWorker, DOC_EXTS, PPT_EXTS, PDF_EXTS, font_path, collect_files,
    word_to_pdf, ppt_to_pdf, set_pdf_permissions, add_text_watermark,
    convert_to_image_pdf,
)
from ui import theme as theme_mod
from ui.theme import msg_info, msg_warn
from ui.widgets import (
    DropLineEdit, _fix_input_heights, form_label, set_role, hug_cards,
    WrapLabel, retint,
)


class _Page(QWidget):
    """未选中的子页不参与高度计算，否则卡片会被最高的子页撑开。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._active = True

    def set_active(self, active):
        if self._active == active:
            return
        self._active = active
        self.updateGeometry()

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        if not self._active:
            return 0
        layout = self.layout()
        if layout is not None and layout.hasHeightForWidth():
            return layout.heightForWidth(max(1, width))
        return super().sizeHint().height()

    def sizeHint(self):
        if not self._active:
            return QSize(0, 0)
        return super().sizeHint()

    def minimumSizeHint(self):
        if not self._active:
            return QSize(0, 0)
        return super().minimumSizeHint()


class _FitStack(QStackedWidget):
    """高度跟着当前子页走，避免短页面被最高的子页撑出大块空白。"""

    def _page(self):
        return self.currentWidget()

    def hasHeightForWidth(self):
        page = self._page()
        if page is None:
            return False
        return page.hasHeightForWidth()

    def heightForWidth(self, width):
        page = self._page()
        if page is None:
            return super().heightForWidth(width)
        if page.hasHeightForWidth():
            return page.heightForWidth(width)
        return page.sizeHint().height()

    def sizeHint(self):
        page = self._page()
        if page is None:
            return super().sizeHint()
        return page.sizeHint()

    def minimumSizeHint(self):
        page = self._page()
        if page is None:
            return super().minimumSizeHint()
        return page.minimumSizeHint()

# ==================== PDF 工具页签 ====================
class PdfTab(QWidget):
    MODE_WORD, MODE_PPT, MODE_PERM, MODE_WM, MODE_IMG = range(5)

    def __init__(self, config, status_bar, parent=None):
        super().__init__(parent)
        self.config = config
        self.status_bar = status_bar
        self.worker = None
        self._init_ui()

    def _init_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("pageContent")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(16)

        # 处理功能：平铺直选卡片 + 对应参数
        mode_group = QGroupBox("处理功能")
        mv = QVBoxLayout(mode_group)
        mv.setContentsMargins(0, 0, 0, 0)
        mv.setSpacing(8)
        self.mode_btns = []
        self._mode_icon_keys = [
            "__PDF_WORD__", "__PDF_PPT__", "__PDF_LOCK__",
            "__PDF_TYPE__", "__PDF_IMAGE__",
        ]
        self.mode_group_box = QButtonGroup(self)
        self.mode_group_box.setExclusive(True)
        cards = QHBoxLayout()
        cards.setSpacing(0)
        names = ["Word 转 PDF", "PPT 转 PDF", "PDF 权限限制",
                 "PDF 文字水印", "PDF 转图片并加水印"]
        for i, name in enumerate(names):
            btn = QToolButton()
            btn.setObjectName("modeCard")
            btn.setText(name)
            btn.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            btn.setIconSize(QSize(18, 18))
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            btn.setMinimumHeight(64)
            btn.setProperty("iconKey", self._mode_icon_keys[i])
            if i == 0:
                btn.setProperty("seg", "first")
            elif i == len(names) - 1:
                btn.setProperty("seg", "last")
            else:
                btn.setProperty("seg", "mid")
            btn.toggled.connect(lambda _checked, b=btn: self._apply_mode_icon(b))
            self.mode_group_box.addButton(btn, i)
            cards.addWidget(btn, 1)
            self.mode_btns.append(btn)
        mv.addLayout(cards)
        self.stack = _FitStack()
        self.stack.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        mv.addWidget(self.stack)
        self.stack.addWidget(self._build_word_page())
        self.stack.addWidget(self._build_ppt_page())
        self.stack.addWidget(self._build_perm_page())
        self.stack.addWidget(self._build_wm_page())
        self.stack.addWidget(self._build_img_page())
        layout.addWidget(mode_group)

        # 输入输出（位于功能选择与参数下方）
        io_group = QGroupBox("输入 / 输出")
        g = QGridLayout(io_group)
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(16)
        g.setVerticalSpacing(8)
        g.addWidget(form_label("源路径:"), 0, 0)
        self.txt_input = DropLineEdit()
        self.txt_input.setPlaceholderText("可拖入文件或文件夹，文件夹将递归处理")
        self.btn_browse_dir = QPushButton("选目录...")
        self.btn_browse_file = QPushButton("选文件...")
        set_role(self.btn_browse_dir, "secondary")
        set_role(self.btn_browse_file, "secondary")
        g.addWidget(self.txt_input, 0, 1)
        g.addWidget(self.btn_browse_dir, 0, 2)
        g.addWidget(self.btn_browse_file, 0, 3)
        g.addWidget(form_label("输出目录:"), 1, 0)
        self.txt_output = QLineEdit()
        self.btn_browse_out = QPushButton("浏览...")
        set_role(self.btn_browse_out, "secondary")
        g.addWidget(self.txt_output, 1, 1)
        g.addWidget(self.btn_browse_out, 1, 2)
        self.lbl_out_hint = QLabel("")
        self.lbl_out_hint.setObjectName("info")
        self.lbl_out_hint.setWordWrap(True)
        g.addWidget(self.lbl_out_hint, 2, 1, 1, 3)
        g.setColumnStretch(1, 1)
        layout.addWidget(io_group)

        # 开始按钮 + 取消按钮
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.btn_start = QPushButton("开始处理")
        self.btn_start.setObjectName("primary")
        self.btn_start.setMinimumHeight(40)
        self.btn_start.setCursor(Qt.PointingHandCursor)
        self.btn_cancel = QPushButton("取消")
        self.btn_cancel.setObjectName("cancel")
        self.btn_cancel.setMinimumHeight(40)
        self.btn_cancel.setVisible(False)
        btn_row.addWidget(self.btn_start, 1)
        btn_row.addWidget(self.btn_cancel)
        layout.addLayout(btn_row)

        # 进度与日志
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setFormat("%p%")
        layout.addWidget(self.progress)
        self.log = QPlainTextEdit()
        self.log.setMaximumBlockCount(2000)
        self.log.setMinimumHeight(120)
        self.log.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.log.setReadOnly(True)
        self.log.setPlaceholderText("处理日志会显示在这里")
        layout.addWidget(self.log, 1)

        # 信号
        self.btn_browse_dir.clicked.connect(self._browse_dir)
        self.btn_browse_file.clicked.connect(self._browse_file)
        self.btn_browse_out.clicked.connect(self._browse_out)
        self.btn_start.clicked.connect(self._start)
        self.btn_cancel.clicked.connect(self._cancel)
        self.mode_group_box.idClicked.connect(self._on_mode_changed)
        self.txt_input.file_dropped.connect(
            lambda p: self.txt_input.setText(p))
        self.refresh_icons(theme_mod.UI_ICONS)
        self.mode_btns[0].setChecked(True)
        self._on_mode_changed(0)
        content.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        hug_cards(content)
        _fix_input_heights(content)

        # 内容装入滚动区域，窗口不够高时可滚动，避免卡片被挤压导致控件重叠
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

    def _build_word_page(self):
        page = _Page()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        hint = WrapLabel("需要本机安装 Microsoft Word；自动接受修订并删除批注，"
                         "原 Word 文件不会被修改。输出目录留空时输出到源目录旁的 *_PDF 文件夹")
        hint.setObjectName("info")
        v.addWidget(hint)
        return page

    def _build_ppt_page(self):
        page = _Page()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        hint = WrapLabel("需要本机安装 Microsoft PowerPoint；原 PPT 文件不会被修改。"
                         "可选单个文件，或选择文件夹递归批量转换 ppt、pptx、pptm。"
                         "输出目录留空时输出到源目录旁的 *_PDF 文件夹")
        hint.setObjectName("info")
        v.addWidget(hint)
        return page

    def _build_perm_page(self):
        page = _Page()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(16)
        row.addWidget(form_label("权限密码:"))
        self.txt_password = QLineEdit()
        self.txt_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.txt_password.setText("1234567890")
        self.btn_pw_toggle = QPushButton("显示")
        set_role(self.btn_pw_toggle, "secondary")
        self.btn_pw_toggle.setFixedHeight(40)
        self.btn_pw_toggle.setFixedWidth(72)
        self.btn_pw_toggle.clicked.connect(self._toggle_password)
        row.addWidget(self.txt_password, 1)
        row.addWidget(self.btn_pw_toggle)
        v.addLayout(row)
        perms_row = QHBoxLayout()
        perms_row.setSpacing(16)
        perms_row.addWidget(form_label("允许操作:"))
        self.chk_perm_print = QCheckBox("打印")
        self.chk_perm_copy = QCheckBox("复制内容")
        self.chk_perm_modify = QCheckBox("修改文档")
        self.chk_perm_annot = QCheckBox("批注/表单")
        for c in (self.chk_perm_print, self.chk_perm_copy,
                  self.chk_perm_modify, self.chk_perm_annot):
            perms_row.addWidget(c)
        perms_row.addStretch()
        v.addLayout(perms_row)
        hint = WrapLabel("未勾选的操作将被禁止，打开 PDF 始终无需密码")
        hint.setObjectName("info")
        v.addWidget(hint)
        warn = WrapLabel("输出目录留空时将覆盖原文件，建议先备份")
        warn.setObjectName("warning")
        v.addWidget(warn)
        return page

    def _build_wm_page(self):
        page = _Page()
        g = QGridLayout(page)
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(16)
        g.setVerticalSpacing(8)
        g.addWidget(form_label("水印文字:"), 0, 0)
        self.txt_wm_text = QLineEdit("示例水印文字")
        g.addWidget(self.txt_wm_text, 0, 1)
        g.addWidget(form_label("字号:"), 0, 2)
        self.spn_wm_size = QSpinBox()
        self.spn_wm_size.setRange(6, 120)
        self.spn_wm_size.setValue(18)
        g.addWidget(self.spn_wm_size, 0, 3)
        g.addWidget(form_label("行数:"), 1, 0)
        self.spn_wm_rows = QSpinBox()
        self.spn_wm_rows.setRange(1, 20)
        self.spn_wm_rows.setValue(5)
        g.addWidget(self.spn_wm_rows, 1, 1)
        g.addWidget(form_label("列数:"), 1, 2)
        self.spn_wm_cols = QSpinBox()
        self.spn_wm_cols.setRange(1, 20)
        self.spn_wm_cols.setValue(3)
        g.addWidget(self.spn_wm_cols, 1, 3)
        g.addWidget(form_label("角度:"), 2, 0)
        self.spn_wm_angle = QSpinBox()
        self.spn_wm_angle.setRange(0, 90)
        self.spn_wm_angle.setValue(35)
        g.addWidget(self.spn_wm_angle, 2, 1)
        g.addWidget(form_label("透明度(%):"), 2, 2)
        self.spn_wm_alpha = QSpinBox()
        self.spn_wm_alpha.setRange(5, 100)
        self.spn_wm_alpha.setValue(20)
        g.addWidget(self.spn_wm_alpha, 2, 3)
        hint = WrapLabel("文字保留可选中，文件体积几乎不变")
        hint.setObjectName("info")
        g.addWidget(hint, 3, 0, 1, 4)
        warn = WrapLabel("输出目录留空时将覆盖原文件，建议先备份")
        warn.setObjectName("warning")
        g.addWidget(warn, 4, 0, 1, 4)
        g.setColumnStretch(1, 1)
        g.setColumnStretch(3, 1)
        return page

    def _build_img_page(self):
        page = _Page()
        g = QGridLayout(page)
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(16)
        g.setVerticalSpacing(8)
        g.addWidget(form_label("水印文字:"), 0, 0)
        self.txt_img_text = QLineEdit("示例水印文字")
        g.addWidget(self.txt_img_text, 0, 1)
        g.addWidget(form_label("字号:"), 0, 2)
        self.spn_img_size = QSpinBox()
        self.spn_img_size.setRange(6, 200)
        self.spn_img_size.setValue(36)
        g.addWidget(self.spn_img_size, 0, 3)
        g.addWidget(form_label("行数:"), 1, 0)
        self.spn_img_rows = QSpinBox()
        self.spn_img_rows.setRange(1, 20)
        self.spn_img_rows.setValue(5)
        g.addWidget(self.spn_img_rows, 1, 1)
        g.addWidget(form_label("列数:"), 1, 2)
        self.spn_img_cols = QSpinBox()
        self.spn_img_cols.setRange(1, 20)
        self.spn_img_cols.setValue(2)
        g.addWidget(self.spn_img_cols, 1, 3)
        g.addWidget(form_label("角度:"), 2, 0)
        self.spn_img_angle = QSpinBox()
        self.spn_img_angle.setRange(0, 90)
        self.spn_img_angle.setValue(35)
        g.addWidget(self.spn_img_angle, 2, 1)
        g.addWidget(form_label("透明度(%):"), 2, 2)
        self.spn_img_alpha = QSpinBox()
        self.spn_img_alpha.setRange(5, 100)
        self.spn_img_alpha.setValue(30)
        g.addWidget(self.spn_img_alpha, 2, 3)
        g.addWidget(form_label("清晰度:"), 3, 0)
        self.spn_img_quality = QSpinBox()
        self.spn_img_quality.setRange(10, 100)
        self.spn_img_quality.setValue(85)
        g.addWidget(self.spn_img_quality, 3, 1)
        g.addWidget(form_label("渲染倍率:"), 3, 2)
        self.spn_img_zoom = QDoubleSpinBox()
        self.spn_img_zoom.setRange(1.0, 4.0)
        self.spn_img_zoom.setSingleStep(0.1)
        self.spn_img_zoom.setValue(1.5)
        g.addWidget(self.spn_img_zoom, 3, 3)
        hint = WrapLabel("每页转为图片后加水印，文字无法选中提取，防止二次编辑")
        hint.setObjectName("info")
        g.addWidget(hint, 4, 0, 1, 4)
        warn = WrapLabel("输出目录留空时将覆盖原文件，建议先备份")
        warn.setObjectName("warning")
        g.addWidget(warn, 5, 0, 1, 4)
        g.setColumnStretch(1, 1)
        g.setColumnStretch(3, 1)
        return page

    def _current_mode(self):
        btn = self.mode_group_box.checkedButton()
        return self.mode_btns.index(btn) if btn else self.MODE_WORD

    def _on_mode_changed(self, idx):
        self.stack.setCurrentIndex(idx)
        hints = {
            self.MODE_WORD: "输出目录留空时，输出到源目录旁的 *_PDF 文件夹",
            self.MODE_PPT: "输出目录留空时，输出到源目录旁的 *_PDF 文件夹",
            self.MODE_PERM: "输出目录留空时，将覆盖原 PDF 文件",
            self.MODE_WM: "输出目录留空时，将覆盖原 PDF 文件",
            self.MODE_IMG: "输出目录留空时，将覆盖原 PDF 文件",
        }
        self.lbl_out_hint.setText(hints.get(idx, ""))
        overwrite = idx in (self.MODE_PERM, self.MODE_WM, self.MODE_IMG)
        self.lbl_out_hint.setProperty("tone", "warning" if overwrite else "")
        retint(self.lbl_out_hint)
        self._fit_stack()

    def _fit_stack(self):
        current = self.stack.currentIndex()
        for i in range(self.stack.count()):
            widget = self.stack.widget(i)
            if isinstance(widget, _Page):
                widget.set_active(i == current)
            if i == current:
                widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            else:
                widget.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.stack.updateGeometry()
        parent = self.stack.parentWidget()
        if parent is not None:
            parent.updateGeometry()

    def _toggle_password(self):
        hidden = self.txt_password.echoMode() == QLineEdit.EchoMode.Password
        self.txt_password.setEchoMode(
            QLineEdit.EchoMode.Normal if hidden else QLineEdit.EchoMode.Password)
        self.btn_pw_toggle.setText("隐藏" if hidden else "显示")

    def refresh_icons(self, icons):
        self._mode_icons = icons or {}
        for btn in self.mode_btns:
            self._apply_mode_icon(btn)

    def _apply_mode_icon(self, btn):
        icons = getattr(self, "_mode_icons", None) or {}
        key = btn.property("iconKey") or ""
        on_key = key[:-2] + "_ON__" if key.endswith("__") else key
        path = icons.get(on_key if btn.isChecked() else key, "") or icons.get(key, "")
        if path:
            btn.setIcon(QIcon(path))
            btn.setIconSize(QSize(18, 18))

    def _browse_dir(self):
        d = QFileDialog.getExistingDirectory(self, "选择目录")
        if d:
            self.txt_input.setText(d)

    def _browse_file(self):
        last_dir = self.config.get("last_output_dir", "")
        mode = self._current_mode()
        if mode == self.MODE_WORD:
            flt = "Word 文件 (*.docx *.doc);;所有文件 (*)"
        elif mode == self.MODE_PPT:
            flt = "PowerPoint 文件 (*.pptx *.ppt *.pptm);;所有文件 (*)"
        else:
            flt = "PDF 文件 (*.pdf);;所有文件 (*)"
        files, _ = QFileDialog.getOpenFileNames(self, "选择文件", last_dir, flt)
        if files:
            self.txt_input.setText(files[0])
            self.config.set("last_output_dir", os.path.dirname(files[0]))

    def _browse_out(self):
        d = QFileDialog.getExistingDirectory(self, "选择输出目录")
        if d:
            self.txt_output.setText(d)

    def _collect_inputs(self):
        src = self.txt_input.text().strip()
        if not src:
            return []
        return [src]

    def _start(self):
        mode = self._current_mode()
        if mode == self.MODE_WORD:
            exts = DOC_EXTS
        elif mode == self.MODE_PPT:
            exts = PPT_EXTS
        else:
            exts = PDF_EXTS
        files = collect_files(self._collect_inputs(), exts)
        if mode == self.MODE_PPT:
            files = [f for f in files
                     if not os.path.basename(f).startswith("~$")]
        if not files:
            msg_warn(self, "提示", "未找到待处理的文件")
            return
        out_dir = self.txt_output.text().strip()

        if mode == self.MODE_WORD:
            task = partial(word_to_pdf, files, out_dir)
            label = "Word 转 PDF"
        elif mode == self.MODE_PPT:
            task = partial(ppt_to_pdf, files, out_dir)
            label = "PPT 转 PDF"
        elif mode == self.MODE_PERM:
            task = partial(set_pdf_permissions, files, out_dir,
                           self.txt_password.text().strip(),
                           allow_print=self.chk_perm_print.isChecked(),
                           allow_copy=self.chk_perm_copy.isChecked(),
                           allow_modify=self.chk_perm_modify.isChecked(),
                           allow_annotate=self.chk_perm_annot.isChecked())
            label = "PDF 权限设置"
        elif mode == self.MODE_WM:
            task = partial(
                add_text_watermark, files, out_dir,
                text=self.txt_wm_text.text().strip() or "水印",
                font=font_path(), rows=self.spn_wm_rows.value(),
                cols=self.spn_wm_cols.value(),
                font_size=self.spn_wm_size.value(),
                opacity=self.spn_wm_alpha.value() / 100,
                angle=self.spn_wm_angle.value())
            label = "PDF 文字水印"
        elif mode == self.MODE_IMG:
            task = partial(
                convert_to_image_pdf, files, out_dir,
                text=self.txt_img_text.text().strip() or "水印",
                font=font_path(), rows=self.spn_img_rows.value(),
                cols=self.spn_img_cols.value(),
                font_size=self.spn_img_size.value(),
                opacity=self.spn_img_alpha.value() / 100,
                angle=self.spn_img_angle.value(),
                zoom=self.spn_img_zoom.value(),
                quality=self.spn_img_quality.value())
            label = "PDF 转图片并加水印"

        self.worker = PdfWorker(task, label)
        self.worker.progress.connect(self.progress.setValue)
        self.worker.log.connect(self.log.appendPlainText)
        self.worker.finished_signal.connect(self._on_finished)
        self.btn_start.setEnabled(False)
        self.btn_start.setText("处理中…")
        self.btn_cancel.setVisible(True)
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.log.clear()
        self.log.appendPlainText(f"{label}，共 {len(files)} 个文件")
        self.worker.start()

    def _cancel(self):
        if self.worker and self.worker.isRunning():
            self.btn_cancel.setEnabled(False)
            self.btn_cancel.setText("取消中...")
            self.worker.cancel()

    def _on_finished(self, success, msg):
        self.btn_start.setEnabled(True)
        self.btn_start.setText("开始处理")
        self.btn_cancel.setVisible(False)
        self.btn_cancel.setEnabled(True)
        self.btn_cancel.setText("取消")
        if success:
            self.progress.setValue(100)
            msg_info(self, "成功", msg)
        else:
            msg_warn(self, "失败", msg)
