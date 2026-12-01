# -*- coding: utf-8 -*-
import os
import shutil
import tempfile
import time

from PyQt5.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
    QLineEdit, QListWidgetItem, QComboBox, QCheckBox, QProgressBar,
    QPlainTextEdit, QGroupBox, QFileDialog, QScrollArea,
)
from PyQt5.QtCore import Qt

import debug_log
from ffmpeg_core import (
    CompatCheckWorker, FFmpegWrapper, FileSorter, FFmpegWorker, FlvFixWorker,
    NVENC_FALLBACK_NOTE, effective_use_nvenc, speed_index, speed_key_at,
)
from flv_hevc_fix import detect_legacy_hevc_flv
from ui.theme import msg_info, msg_warn
from ui.widgets import FileListWidget, _fill_speed_combo, _fix_input_heights

# ==================== 合并页签 ====================
class MergeTab(QWidget):
    def __init__(self, config, status_bar, parent=None):
        super().__init__(parent)
        self.config = config
        self.status_bar = status_bar
        self.worker = None
        self._any_input_has_video = False
        self._merge_output = ""
        self._flv_temp_dir = ""
        self._orig_paths = []
        self._fix_sources = []
        self._fix_started = 0.0
        self._nvenc_note = ""
        self._compat_seq = 0
        self._compat_workers = []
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
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(14)

        # 文件卡片
        file_group = QGroupBox("文件列表")
        f_layout = QVBoxLayout(file_group)
        f_layout.setContentsMargins(0, 0, 0, 0)
        f_layout.setSpacing(10)

        # 工具栏
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.btn_add = QPushButton("＋ 添加文件")
        self.btn_remove = QPushButton("－ 删除选中")
        self.btn_clear = QPushButton("× 清空")
        self.btn_up = QPushButton("↑ 上移")
        self.btn_down = QPushButton("↓ 下移")
        self.btn_sort = QPushButton("⇅ 自动排序")
        for btn in (self.btn_add, self.btn_remove, self.btn_clear):
            toolbar.addWidget(btn)
        toolbar.addStretch()
        for btn in (self.btn_up, self.btn_down, self.btn_sort):
            toolbar.addWidget(btn)
        f_layout.addLayout(toolbar)

        # 提示
        hint = QLabel("拖入文件即可添加，列表内拖拽可调整顺序")
        hint.setObjectName("info")
        f_layout.addWidget(hint)

        # 文件列表
        self.file_list = FileListWidget(
            empty_text="拖拽视频到此处\n或点击「添加文件」")
        self.file_list.setMinimumHeight(240)
        f_layout.addWidget(self.file_list, 1)
        layout.addWidget(file_group)

        # 输出卡片
        out_group = QGroupBox("输出")
        o_layout = QVBoxLayout(out_group)
        o_layout.setContentsMargins(0, 0, 0, 0)
        o_layout.setSpacing(10)
        out_layout = QHBoxLayout()
        out_layout.setSpacing(10)
        out_layout.addWidget(QLabel("输出文件:"))
        self.txt_output = QLineEdit()
        self.btn_browse_out = QPushButton("浏览...")
        out_layout.addWidget(self.txt_output, 1)
        out_layout.addWidget(self.btn_browse_out)
        o_layout.addLayout(out_layout)
        opt_layout = QHBoxLayout()
        self.chk_reencode = QCheckBox("编码不一致时重编码合并")
        self.chk_reencode.setChecked(True)
        opt_layout.addWidget(self.chk_reencode)
        opt_layout.addSpacing(16)
        opt_layout.addWidget(QLabel("编码速度:"))
        self.cmb_speed = QComboBox()
        _fill_speed_combo(self.cmb_speed, self.config)
        opt_layout.addWidget(self.cmb_speed)
        opt_layout.addStretch()
        o_layout.addLayout(opt_layout)
        self.lbl_status = QLabel("")
        self.lbl_status.setObjectName("info")
        o_layout.addWidget(self.lbl_status)
        layout.addWidget(out_group)

        # 开始按钮 + 取消按钮
        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        self.btn_merge = QPushButton("开始合并")
        self.btn_merge.setObjectName("primary")
        self.btn_merge.setMinimumHeight(44)
        self.btn_cancel = QPushButton("取消")
        self.btn_cancel.setObjectName("cancel")
        self.btn_cancel.setMinimumHeight(44)
        self.btn_cancel.setVisible(False)
        btn_row.addWidget(self.btn_merge, 1)
        btn_row.addWidget(self.btn_cancel)
        layout.addLayout(btn_row)

        # 进度
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        layout.addWidget(self.progress)

        # 日志
        self.log = QPlainTextEdit()
        self.log.setMaximumBlockCount(2000)
        self.log.setMaximumHeight(140)
        self.log.setReadOnly(True)
        self.log.setPlaceholderText("处理日志会显示在这里")
        layout.addWidget(self.log)

        # 信号
        self.btn_add.clicked.connect(self._add_files)
        self.btn_remove.clicked.connect(self._remove_selected)
        self.btn_clear.clicked.connect(self._clear_all)
        self.btn_up.clicked.connect(lambda: self._move_item(-1))
        self.btn_down.clicked.connect(lambda: self._move_item(1))
        self.btn_sort.clicked.connect(self._auto_sort)
        self.btn_browse_out.clicked.connect(self._browse_output)
        self.btn_merge.clicked.connect(self._start_merge)
        self.btn_cancel.clicked.connect(self._cancel_merge)
        self.file_list.files_dropped.connect(self._add_file_paths)
        self.file_list.reordered.connect(self._update_indices)

        # 内容装入滚动区域后，再统一输入控件高度（content 需已是 self 的子控件）
        scroll.setWidget(content)
        outer.addWidget(scroll)
        _fix_input_heights(self)

    def _get_ff(self):
        return FFmpegWrapper(
            self.config.get("ffmpeg_path", ""),
            self.config.get("ffprobe_path", "")
        )

    def _add_files(self):
        last_dir = self.config.get("last_output_dir", "")
        files, _ = QFileDialog.getOpenFileNames(
            self, "选择文件", last_dir,
            "视频文件 (*.flv *.mp4 *.mkv *.avi *.ts *.mov *.wmv);;所有文件 (*)"
        )
        if files:
            self._add_file_paths(files)
            self.config.set("last_output_dir", os.path.dirname(files[0]))

    def _add_file_paths(self, files):
        for f in files:
            if f not in [self.file_list.item(i).data(Qt.UserRole)
                         for i in range(self.file_list.count())]:
                size = os.path.getsize(f)
                size_str = FFmpegWrapper.format_size(size)
                item = QListWidgetItem(f"{os.path.basename(f)}  ({size_str})")
                item.setData(Qt.UserRole, f)
                self.file_list.addItem(item)
        self._auto_sort()
        self._check_compatibility()
        if not self.txt_output.text():
            self._suggest_output()

    def _suggest_output(self):
        if self.file_list.count() == 0:
            return
        first = self.file_list.item(0).data(Qt.UserRole)
        base = os.path.splitext(os.path.basename(first))[0]
        # 去除时间戳前缀
        import re
        base = re.sub(r'^\d{8}[-_]?\d{6}[-_]', '', base)
        base = re.sub(r'^\d{4}[-_]\d{2}[-_]\d{2}([-_]\d{2}[-_]\d{2}[-_]\d{2})?', '', base)
        if not base:
            base = "output"
        out_dir = self.config.get("last_output_dir", "") or os.path.dirname(first)
        self.txt_output.setText(os.path.join(out_dir, f"{base}_合并.mp4"))

    def _update_indices(self):
        for i in range(self.file_list.count()):
            item = self.file_list.item(i)
            text = item.text()
            if ". " in text:
                text = text.split(". ", 1)[1]
            item.setText(f"{i+1}. {text}")

    def _remove_selected(self):
        for item in reversed(self.file_list.selectedItems()):
            self.file_list.takeItem(self.file_list.row(item))
        self._update_indices()
        self._check_compatibility()

    def _clear_all(self):
        self.file_list.clear()
        self.lbl_status.setText("")
        self.txt_output.clear()

    def _move_item(self, direction):
        row = self.file_list.currentRow()
        if row < 0:
            return
        new_row = row + direction
        if 0 <= new_row < self.file_list.count():
            item = self.file_list.takeItem(row)
            self.file_list.insertItem(new_row, item)
            self.file_list.setCurrentRow(new_row)
            self._update_indices()

    def _auto_sort(self):
        paths = [self.file_list.item(i).data(Qt.UserRole)
                 for i in range(self.file_list.count())]
        if not paths:
            return
        sorted_paths = FileSorter.sort_files(paths)
        self.file_list.clear()
        for f in sorted_paths:
            size = os.path.getsize(f)
            size_str = FFmpegWrapper.format_size(size)
            item = QListWidgetItem(f"{os.path.basename(f)}  ({size_str})")
            item.setData(Qt.UserRole, f)
            self.file_list.addItem(item)
        self._update_indices()

    def _check_compatibility(self):
        paths = [self.file_list.item(i).data(Qt.UserRole)
                 for i in range(self.file_list.count())]
        self._compat_seq += 1
        seq = self._compat_seq
        if len(paths) < 2:
            self.lbl_status.setText("")
            return
        ff = self._get_ff()
        if not ff.ffprobe or not os.path.exists(ff.ffprobe):
            self.lbl_status.setText("⚠ 未找到 FFprobe，无法检查编码")
            self.lbl_status.setObjectName("warning")
            self.style().unpolish(self.lbl_status)
            self.style().polish(self.lbl_status)
            return
        self.status_bar.showMessage("正在检查编码…")
        worker = CompatCheckWorker(ff, paths, seq)
        worker.result_ready.connect(self._on_compat_checked)
        self._compat_workers.append(worker)
        self._compat_workers = [
            item for item in self._compat_workers if item.isRunning() or item is worker]
        worker.start()

    def _on_compat_checked(self, seq, ok, msg, _infos):
        if seq != self._compat_seq:
            return
        self.status_bar.showMessage("就绪")
        if ok:
            self.lbl_status.setText(f"✓ {msg}")
            self.lbl_status.setObjectName("success")
        else:
            self.lbl_status.setText(f"⚠ {msg}")
            self.lbl_status.setObjectName("warning")
        self.style().unpolish(self.lbl_status)
        self.style().polish(self.lbl_status)

    def _browse_output(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "选择输出文件", "", "MP4 文件 (*.mp4);;MKV 文件 (*.mkv);;所有文件 (*)"
        )
        if path:
            self.txt_output.setText(path)

    def _start_merge(self):
        paths = [self.file_list.item(i).data(Qt.UserRole)
                 for i in range(self.file_list.count())]
        if len(paths) < 2:
            msg_warn(self, "提示", "请至少添加 2 个文件")
            return
        output = self.txt_output.text().strip()
        if not output:
            msg_warn(self, "提示", "请选择输出文件")
            return
        ff_path = self.config.get("ffmpeg_path", "")
        if not ff_path or not os.path.exists(ff_path):
            msg_warn(self, "提示", "未找到可用的 FFmpeg")
            return

        ff = self._get_ff()
        cache_miss = any(not ff.probe_is_cached(path) for path in paths)
        if cache_miss:
            QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            ok, msg, infos = ff.check_compatibility(paths)
        finally:
            if cache_miss:
                QApplication.restoreOverrideCursor()
        if not infos:
            msg_warn(self, "提示", msg or "无法读取文件信息")
            return
        # 以原始探测为准：旧式 HEVC FLV 的 codec 为空，但视频流仍然存在
        self._any_input_has_video = any(
            (info.get("video") or {}).get("present") for _, info in infos
        )
        self._merge_output = output
        self._orig_paths = list(paths)
        bad = ff.find_unreadable_video(infos)
        if not bad:
            self._merge_after_probe(paths, output, ff, ok, msg, infos)
            return
        legacy = [p for p in bad if detect_legacy_hevc_flv(p)]
        legacy_set = set(legacy)
        others = [p for p in bad if p not in legacy_set]
        debug_log.section("检测旧式 HEVC FLV")
        debug_log.write(f"检测到旧式 HEVC FLV: {'是' if legacy else '否'}")
        for path in bad:
            kind = "旧式 HEVC FLV" if path in legacy_set else "其他不可读"
            debug_log.write(f"  {kind}: {path}")
        if others:
            self._warn_unreadable(others)
            return
        self._begin_flv_fix(bad, output)

    def _warn_unreadable(self, paths):
        names = "\n".join(os.path.basename(p) for p in paths)
        debug_log.section("拦截：视频流无法识别")
        for path in paths:
            debug_log.write(f"视频流无法识别: {path}")
        msg_warn(
            self, "提示",
            "以下文件的视频流无法被 ffmpeg 识别，合并会丢失画面（只剩声音）：\n"
            f"{names}\n"
            "可能是平台非标准封装的 HEVC FLV。请改用 H.264/标准格式录制，"
            "或使用能读取该封装的其他工具转码后再合并。",
        )

    def _begin_flv_fix(self, sources, output):
        out_dir = os.path.dirname(os.path.abspath(output)) or os.getcwd()
        try:
            os.makedirs(out_dir, exist_ok=True)
            total = sum(os.path.getsize(p) for p in sources)
            need = int(total * 1.1) + 1
            free = shutil.disk_usage(out_dir).free
        except OSError as e:
            debug_log.write(f"无法准备修复目录: {e}")
            msg_warn(self, "提示", f"无法在输出目录准备修复空间：\n{e}")
            return
        debug_log.write(
            f"待转换 {len(sources)} 个，共 {total} 字节；"
            f"需要空间 {need} 字节，剩余 {free} 字节")
        if free < need:
            debug_log.write("磁盘空间不足，已终止")
            msg_warn(
                self, "提示",
                "输出磁盘剩余空间不足，无法修复 FLV 封装。\n"
                f"需要约 {FFmpegWrapper.format_size(need)}，"
                f"剩余 {FFmpegWrapper.format_size(free)}。",
            )
            return
        try:
            temp_dir = tempfile.mkdtemp(prefix=".flvfix_tmp_", dir=out_dir)
        except OSError as e:
            debug_log.write(f"创建临时目录失败: {e}")
            msg_warn(self, "提示", f"无法创建临时目录：\n{e}")
            return
        self._flv_temp_dir = temp_dir
        self._fix_sources = list(sources)
        self._fix_started = time.perf_counter()
        debug_log.write(f"临时目录: {temp_dir}")
        self.worker = FlvFixWorker(sources, temp_dir)
        self.worker.progress.connect(self._on_fix_progress)
        self.worker.log.connect(self._on_log)
        self.worker.finished_signal.connect(self._on_fix_finished)
        self.btn_merge.setEnabled(False)
        self.btn_merge.setText("正在修复 FLV 封装（0%）")
        self.btn_cancel.setVisible(True)
        self.btn_cancel.setEnabled(True)
        self.btn_cancel.setText("取消")
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.log.clear()
        self.log.appendPlainText(f"诊断日志: {debug_log.log_path()}")
        self.log.appendPlainText("正在把旧式 HEVC FLV 改写成 ffmpeg 可读的封装…")
        self.worker.start()

    def _on_fix_progress(self, pct):
        self.progress.setValue(pct)
        self.btn_merge.setText(f"正在修复 FLV 封装（{pct}%）")

    def _on_fix_finished(self, success, msg, outputs):
        if self._fix_started:
            debug_log.write(
                f"转换耗时: {time.perf_counter() - self._fix_started:.2f} 秒")
            self._fix_started = 0.0
        if not success or len(outputs) != len(self._fix_sources):
            debug_log.write(f"FLV 修复失败: {msg}")
            self._cleanup_flv_temp()
            self._reset_merge_buttons()
            if msg == "已取消":
                msg_warn(self, "提示", "已取消")
            else:
                msg_warn(self, "失败", f"FLV 封装修复失败\n{msg}")
            return
        mapping = dict(zip(self._fix_sources, outputs))
        paths = [mapping.get(p, p) for p in self._orig_paths]
        ff = self._get_ff()
        for path in outputs:
            debug_log.log_probe(ff.ffprobe, path, "转换后")
        ok, compat_msg, infos = ff.check_compatibility(paths)
        if not infos:
            debug_log.write(f"转换后无法探测: {compat_msg}")
            self._cleanup_flv_temp()
            self._reset_merge_buttons()
            msg_warn(self, "提示", compat_msg or "转换后无法读取文件信息")
            return
        still_bad = ff.find_unreadable_video(infos)
        if still_bad:
            debug_log.write("转换后仍有不可读视频流")
            rev = {dst: src for src, dst in zip(self._fix_sources, outputs)}
            shown = [rev.get(p, p) for p in still_bad]
            self._cleanup_flv_temp()
            self._reset_merge_buttons()
            self._warn_unreadable(shown)
            return
        self._merge_after_probe(paths, self._merge_output, ff, ok, compat_msg, infos, keep_log=True)

    def _merge_after_probe(self, paths, output, ff, ok, msg, infos, keep_log=False):
        re_encode = self.chk_reencode.isChecked() and not ok
        if not ok and not self.chk_reencode.isChecked():
            self._cleanup_flv_temp()
            self._reset_merge_buttons()
            msg_warn(self, "提示", "文件编码不一致。勾选「编码不一致时重编码合并」后再试。")
            return
        requested_nvenc = self.config.get("use_nvenc", True)
        use_nvenc = effective_use_nvenc(ff, requested_nvenc)
        self._nvenc_note = NVENC_FALLBACK_NOTE if requested_nvenc and not use_nvenc else ""
        plan = ff.build_merge_plan(
            paths, output, infos, re_encode=re_encode,
            codec=self.config.get("default_codec", "hevc_nvenc"),
            use_nvenc=use_nvenc,
            audio_bitrate=self.config.get("default_audio_bitrate", 128),
            speed=speed_key_at(self.cmb_speed.currentIndex()),
        )
        self._debug_log_start(ff, paths, output, ok, msg, re_encode, plan)
        self._run_worker(plan, output, keep_log=keep_log)

    def _cleanup_flv_temp(self):
        path = self._flv_temp_dir
        self._flv_temp_dir = ""
        if not path:
            return
        try:
            if os.path.isdir(path):
                shutil.rmtree(path)
            debug_log.write(f"临时目录清理成功: {path}")
        except Exception as e:
            debug_log.write(f"临时目录清理失败: {path}: {e}")

    def _reset_merge_buttons(self):
        self.btn_merge.setEnabled(True)
        self.btn_merge.setText("开始合并")
        self.btn_cancel.setVisible(False)
        self.btn_cancel.setEnabled(True)
        self.btn_cancel.setText("取消")

    def _debug_log_start(self, ff, paths, output, ok, msg, re_encode, plan):
        """把合并前的全部关键信息写入 merge_debug_log.txt。"""
        try:
            debug_log.section("开始合并")
            debug_log.log_environment(ff.ffmpeg, ff.ffprobe)
            debug_log.write(f"输出文件: {output}")
            debug_log.write(
                f"配置: use_nvenc={self.config.get('use_nvenc', True)} "
                f"default_codec={self.config.get('default_codec', 'hevc_nvenc')} "
                f"audio_bitrate={self.config.get('default_audio_bitrate', 128)} "
                f"speed={speed_key_at(self.cmb_speed.currentIndex())}")
            debug_log.write(f"兼容性检查: ok={ok}  消息={msg}")
            debug_log.write(f"勾选重编码={self.chk_reencode.isChecked()}  实际重编码={re_encode}")
            if self._nvenc_note:
                debug_log.write(self._nvenc_note)
            debug_log.write(f"输入文件 {len(paths)} 个（按合并顺序）:")
            for i, f in enumerate(paths, 1):
                debug_log.log_probe(ff.ffprobe, f, f"输入#{i}")
            debug_log.write(f"计划步骤数: {len(plan['steps'])}")
            for step in plan["steps"]:
                debug_log.write(f"  步骤: {step.get('label')}")
                lst = debug_log.read_concat_list(step["cmd"])
                if lst:
                    debug_log.write("  concat 清单:")
                    for p in lst:
                        debug_log.write(f"    {p}")
        except Exception as e:
            debug_log.write(f"写入开始日志异常: {e}")

    def sync_speed(self, speed):
        self.cmb_speed.setCurrentIndex(speed_index(speed))

    def _run_worker(self, plan, output=None, keep_log=False):
        self.worker = FFmpegWorker(
            steps=plan["steps"], cleanup=plan.get("cleanup"),
            outputs=[output] if output else None)
        ff = self._get_ff()
        self.worker.debug_ffmpeg = ff.ffmpeg
        self.worker.debug_ffprobe = ff.ffprobe
        self.worker.debug_output = output
        self.worker.debug_decode_test = bool(self.config.get("merge_decode_test", True))
        self.worker.progress.connect(self._on_progress)
        self.worker.log.connect(self._on_log)
        self.worker.finished_signal.connect(self._on_finished)
        self.btn_merge.setEnabled(False)
        self.btn_merge.setText("处理中...")
        self.btn_cancel.setVisible(True)
        self.btn_cancel.setEnabled(True)
        self.btn_cancel.setText("取消")
        self.progress.setVisible(True)
        self.progress.setValue(0)
        if not keep_log:
            self.log.clear()
        self.log.appendPlainText(f"诊断日志: {debug_log.log_path()}")
        if self._nvenc_note:
            self.log.appendPlainText(self._nvenc_note)
        self.worker.start()

    def _cancel_merge(self):
        if self.worker and self.worker.isRunning():
            self.btn_cancel.setEnabled(False)
            self.btn_cancel.setText("取消中...")
            self.worker.cancel()

    def _on_progress(self, pct):
        self.progress.setValue(pct)

    def _on_log(self, msg):
        self.log.appendPlainText(msg)

    def _on_finished(self, success, msg):
        lost = success and self._output_lost_video()
        if lost:
            debug_log.write(f"输出文件不含视频流: {self._merge_output}")
        else:
            debug_log.write(f"[{'成功' if success else '失败'}] {msg}")
        self._cleanup_flv_temp()
        self.btn_merge.setEnabled(True)
        self.btn_merge.setText("开始合并")
        self.btn_cancel.setVisible(False)
        self.btn_cancel.setEnabled(True)
        self.btn_cancel.setText("取消")
        log_tip = f"\n\n诊断日志:\n{debug_log.log_path()}"
        if lost:
            msg_warn(
                self, "失败",
                f"输出文件不含视频流\n{self._merge_output}{log_tip}",
            )
            return
        if success:
            self.progress.setValue(100)
            msg_info(self, "成功", f"合并完成\n{msg}{log_tip}")
        else:
            msg_warn(self, "失败", f"合并失败\n{msg}{log_tip}")

    def _output_lost_video(self):
        """输入里有视频流，但输出里已经没有。"""
        if not self._any_input_has_video or not self._merge_output:
            return False
        if not os.path.exists(self._merge_output):
            return True
        ff = self._get_ff()
        info = ff.parse_probe(ff.probe(self._merge_output))
        present = bool(info and (info.get("video") or {}).get("present"))
        return not present
