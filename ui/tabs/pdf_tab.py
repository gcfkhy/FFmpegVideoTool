# -*- coding: utf-8 -*-
import os
from ui.controls import (
    label, button, row, card, heading, field, Switch, Segments, page, finish_page, spin,
)
from ui.controls import WatermarkPreview
from functools import partial

from PySide6.QtWidgets import (
    QWidget, QLineEdit, QDoubleSpinBox, QFileDialog, QStackedWidget, QSizePolicy,
)

from pdf_tools import (
    PdfWorker, DOC_EXTS, PPT_EXTS, PDF_EXTS, font_path, collect_files,
    word_to_pdf, ppt_to_pdf, set_pdf_permissions, add_text_watermark,
    convert_to_image_pdf,
)
from ui.theme import msg_info, msg_warn
from ui.widgets import DropLineEdit, retint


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
        box = page(self)
        self.modes = Segments(["Word 转 PDF", "PPT 转 PDF", "PDF 权限限制", "PDF 文字水印",
                               "PDF 转图片并加水印"], height=34)
        self.mode_group_box = self.modes.group
        self.mode_btns = self.mode_group_box.buttons()
        box.addWidget(self.modes)
        self._picked_files = []
        self.txt_input = DropLineEdit()
        self.txt_input.textChanged.connect(lambda: self._picked_files.clear())
        self.txt_input.allow_directory = True
        self.txt_input.setPlaceholderText("拖入单个文件或文件夹，可递归处理")
        self.btn_browse_dir = button("选择文件夹", "folder")
        self.btn_browse_file = button("选择文件", "add", "add")
        box.addWidget(heading("文件与目录", None, self.btn_browse_dir))
        self.txt_output = QLineEdit()
        self.txt_output.setPlaceholderText("选择输出目录")
        self.btn_browse_out = button("浏览…", role="secondary")
        box.addWidget(card(row("输入文件", (self.txt_input, 1), self.btn_browse_file, height=55),
                           row("输出目录", (self.txt_output, 1), self.btn_browse_out, height=55)))
        self.lbl_out_hint = label("", "sub", True)
        box.addWidget(self.lbl_out_hint)
        self.section_name = label("转换设置", "heading")
        box.addWidget(self.section_name)
        self.stack = _FitStack()
        self.preview = WatermarkPreview(self, document=True)
        for detail in ["需要本机安装 Microsoft Word。转换时接受修订、移除批注，保留 Word 原件。",
                       "需要本机安装 Microsoft PowerPoint。原文件不会被修改。支持 PPT、PPTX 和 PPTM，可批量转换。"]:
            self.stack.addWidget(card(row(label(detail, wrap=True), height=90)))
        self.txt_password = QLineEdit()
        self.txt_password.setEchoMode(QLineEdit.Password)
        self.txt_password.setPlaceholderText("设置权限密码")
        self.btn_pw_toggle = button("显示")
        self.btn_pw_toggle.clicked.connect(self._toggle_password)
        checks = []
        for key, title in [("print", "打印"), ("copy", "复制内容"),
                           ("modify", "修改文档"), ("annot", "批注及表单")]:
            control = Switch(title)
            setattr(self, "chk_perm_" + key, control)
            checks.append(field("允许" + title, control))
        self.stack.addWidget(card(row("权限密码", (self.txt_password, 1), self.btn_pw_toggle,
                                      height=60), *checks, row(label("打开文件无需密码。"), height=40)))
        self.stack.addWidget(self._mark_panel("wm"))
        self.stack.addWidget(self._mark_panel("img"))
        self.side_preview = card(self.preview, row(label("页面示意  ·  非原文档"), None, height=40))
        self.stack.setMinimumWidth(350)
        box.addWidget(row((self.stack, 6), (self.side_preview, 4), gap=18))
        box.addStretch()
        self.btn_start = button("开始处理", "play", "primary")
        finish_page(self, self.btn_start, "处理文档")
        self.btn_browse_dir.clicked.connect(self._browse_dir)
        self.btn_browse_file.clicked.connect(self._browse_file)
        self.btn_browse_out.clicked.connect(self._browse_out)
        self.btn_start.clicked.connect(self._start)
        self.btn_cancel.clicked.connect(self._cancel)
        self.modes.currentIndexChanged.connect(self._on_mode_changed)
        self.txt_input.file_dropped.connect(self.txt_input.setText)
        self.txt_output.textChanged.connect(self._update_hint)
        self._on_mode_changed(0)

    def _mark_panel(self, tag):
        img = tag == "img"
        text = QLineEdit("示例水印文字")
        setattr(self, f"txt_{tag}_text", text)
        text.textChanged.connect(self.preview.update)
        def number(key, a, b, v, suffix=""):
            widget = spin(a, b, v, suffix)
            widget.valueChanged.connect(self.preview.update)
            setattr(self, f"spn_{tag}_{key}", widget)
            return widget

        rows = [row("水印文字", (text, 1), height=56),
                field("不透明度", number("alpha", 5, 100, 30 if img else 20, "%")),
                field("旋转角度", number("angle", 0, 90, 35, "°")),
                field("字号", number("size", 6, 200 if img else 120, 36 if img else 18)),
                field("平铺排列", number("rows", 1, 20, 5, " 行"),
                      number("cols", 1, 20, 2 if img else 3, " 列"))]
        if img:
            self.spn_img_zoom = QDoubleSpinBox()
            self.spn_img_zoom.setRange(1.0, 4.0)
            self.spn_img_zoom.setSingleStep(.1)
            self.spn_img_zoom.setValue(1.5)
            self.spn_img_zoom.setSuffix(" ×")
            rows += [field("图片质量", number("quality", 10, 100, 85, "%")),
                     field("渲染倍率", self.spn_img_zoom)]
        rows.append(row(label("页面转为图片后无法选择文字。" if img else "保留可选择的文字。"), height=40))
        if img:
            for item in rows:
                item.setMinimumHeight(41)
        return card(*rows)

    def _current_mode(self):
        return self.mode_group_box.checkedId()

    def _on_mode_changed(self, idx):
        self.stack.setCurrentIndex(idx)
        self.section_name.setText(("转换设置", "转换设置", "文档权限", "水印与预览", "图片与水印")[idx])
        self.side_preview.setVisible(idx >= 2)
        self._update_hint()
        self.preview.update()
        self._fit_stack()

    def _update_hint(self):
        overwrite = self._current_mode() >= 2 and not self.txt_output.text().strip()
        self.lbl_out_hint.setText("留空将替换原 PDF，建议先选择独立输出目录。" if overwrite else
                                  "输出到所选目录。" if self.txt_output.text().strip() else
                                  "默认在源目录旁新建 *_PDF 文件夹，保留原件。")
        self.lbl_out_hint.setProperty("tone", "warning" if overwrite else "")
        retint(self.lbl_out_hint)

    def _fit_stack(self):
        current = self.stack.currentIndex()
        for i in range(self.stack.count()):
            widget = self.stack.widget(i)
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
        self.preview.update()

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
            self.txt_input.setText(files[0] if len(files) == 1 else f"已选 {len(files)} 个文件")
            self._picked_files = list(files)
            self.txt_input.setToolTip("\n".join(files[:30]))
            self.config.set("last_output_dir", os.path.dirname(files[0]))

    def _browse_out(self):
        d = QFileDialog.getExistingDirectory(self, "选择输出目录")
        if d:
            self.txt_output.setText(d)

    def _collect_inputs(self):
        if self._picked_files:
            return list(self._picked_files)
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
        if mode in (self.MODE_WORD, self.MODE_PPT):
            files = [f for f in files
                     if not os.path.basename(f).startswith("~$")]
        if not files:
            msg_warn(self, "提示", "未找到待处理的文件")
            return
        out_dir = self.txt_output.text().strip()
        from pdf_tools import _batch_outputs
        try:
            targets = _batch_outputs(files, out_dir, office=mode < self.MODE_PERM)
        except ValueError as exc:
            msg_warn(self, "输出冲突", str(exc))
            return
        existing = sum(os.path.exists(path) for path in targets)
        if existing:
            from ui.theme import msg_question
            from PySide6.QtWidgets import QMessageBox
            if msg_question(self, "替换原 PDF？",
                            f"目标位置已有 {existing} 个同名文件，处理成功后会替换这些文件。",
                            confirm_text="替换 PDF") != QMessageBox.Yes:
                return

        if mode == self.MODE_WORD:
            task = partial(word_to_pdf, files, out_dir)
            label = "Word 转 PDF"
        elif mode == self.MODE_PPT:
            task = partial(ppt_to_pdf, files, out_dir)
            label = "PPT 转 PDF"
        elif mode == self.MODE_PERM:
            if not self.txt_password.text().strip():
                msg_warn(self, "提示", "请设置 PDF 权限密码")
                self.txt_password.setFocus()
                return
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

        self.worker = PdfWorker(task, label, total=len(files))
        self.worker.progress.connect(self.progress.setValue)
        self.worker.log.connect(self.log.appendPlainText)
        self.worker.finished_signal.connect(self._on_finished)
        self.body.setEnabled(False)
        self.taskbar.begin(self.worker, label)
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
        self.taskbar.end()
        self.body.setEnabled(True)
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
