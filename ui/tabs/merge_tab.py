# -*- coding: utf-8 -*-
import json
import os
from ui.controls import (
    Check, label, button, row, card, heading, page, speeds, finish_page, output_row,
    confirm_output, rule,
)
import shutil
import tempfile
import time

from PySide6.QtWidgets import QFileDialog, QSizePolicy
from PySide6.QtCore import Qt

import debug_log
from ffmpeg_core import (
    CompatCheckWorker, FFmpegWrapper, FileSorter, FFmpegWorker, FlvFixWorker, pick_majority,
    speed_index, speed_key_at,
)
from paths import same_file
from flv_hevc_fix import detect_legacy_hevc_flv
from ui.tabs.base_task_tab import BaseTaskTab
from ui.theme import msg_info, msg_warn
from ui.widgets import FileListWidget, make_media_item, schedule_durations

# ==================== 合并页签 ====================
class MergeTab(BaseTaskTab):
    def start_button(self):
        return self.btn_merge

    def start_button_text(self):
        return "开始合并"

    def __init__(self, config, status_bar, parent=None):
        super().__init__(config, status_bar, parent)
        self._merge_output = ""
        self._flv_temp_dir = ""
        self._orig_paths = []
        self._fix_sources = []
        self._fix_started = 0.0
        self._compat_seq = 0
        self._compat_workers = []
        self._init_ui()

    def _init_ui(self):
        box = page(self)
        self.btn_add = button("添加文件", "add", "add")
        self.btn_remove = button("移除", "x")
        self.btn_clear = button("", "trash", "tiny", "清空列表")
        self.btn_up = button("", "up", "tiny", "上移")
        self.btn_down = button("", "down", "tiny", "下移")
        self.btn_sort = button("自动排序", "sort")
        self.summary = label("")
        self.summary.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        box.addWidget(heading("文件列表", (self.summary, 1), self.btn_up, self.btn_down,
                              self.btn_remove, self.btn_sort, self.btn_clear, self.btn_add))
        self.file_list = FileListWidget(empty_text="将视频拖到这里，或点击选择文件\n支持 FLV、MP4、MKV、MOV 等格式")
        self.file_list.setMinimumHeight(218)
        self.file_list.setMaximumHeight(320)
        self.file_list.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        columns = row("     文件名", None, label("时长           文件大小         ", "muted"),
                      margins=(23, 0, 17, 0), height=36)
        drop = button("拖入视频以添加，拖动列表项可排序", "tray", "drop")
        self.drop = drop
        drop.clicked.connect(self._add_files)
        media = card(columns, self.file_list, drop, inset=1, divided=False)
        media.layout().insertWidget(1, rule())
        media.layout().setStretch(2, 1)
        media.setMaximumHeight(401)
        box.addWidget(media, 1)
        self.lbl_status = label("至少添加两段视频即可开始合并", "info", True)
        box.addWidget(self.lbl_status)
        box.addSpacing(4)
        self.encoder = label("")
        box.addWidget(heading("输出设置", None, self.encoder))
        self.chk_reencode = Check("编码不一致时重编码合并")
        self.chk_reencode.setChecked(True)
        self.cmb_speed = speeds(self.config)
        box.addWidget(card(output_row(self), row(self.chk_reencode, None, "编码速度",
                                                   self.cmb_speed, height=62)))
        self.btn_merge = button("开始合并", "play", "primary")
        finish_page(self, self.btn_merge, "正在检查视频参数")
        self.btn_add.clicked.connect(self._add_files)
        self.btn_remove.clicked.connect(self._remove_selected)
        self.btn_clear.clicked.connect(self._ask_clear)
        self.btn_up.clicked.connect(lambda: self._move_item(-1))
        self.btn_down.clicked.connect(lambda: self._move_item(1))
        self.btn_sort.clicked.connect(self._auto_sort)
        self.btn_merge.clicked.connect(self._start_merge)
        self.btn_cancel.clicked.connect(self._cancel_task)
        self.file_list.files_dropped.connect(self._add_file_paths)
        self.file_list.reordered.connect(self._order_changed)
        self.file_list.remove_requested.connect(self._remove_selected)
        self.file_list.browse_requested.connect(self._add_files)
        self.file_list.details_changed.connect(self._summary)
        self.file_list.itemSelectionChanged.connect(self._selection)
        self.chk_reencode.toggled.connect(self._check_compatibility)
        self._selection()
        self._summary()

    def _arm_running_ui(self):
        super()._arm_running_ui()
        self.drop.hide()

    def _finish_ui_reset(self):
        super()._finish_ui_reset()
        self.drop.show()

    def _selection(self):
        selected = self.file_list.selectedItems()
        for b in (self.btn_up, self.btn_down):
            b.setVisible(len(selected) == 1)
        self.btn_remove.setVisible(bool(selected))

    def _summary(self):
        items = [self.file_list.item(i) for i in range(self.file_list.count())]
        self.btn_sort.setVisible(len(items) > 1)
        self.btn_clear.setVisible(bool(items))
        text = f"{len(items)} 个文件" if items else ""
        if items and all(item.data(Qt.UserRole+6) for item in items):
            secs = sum(item.data(Qt.UserRole+6) for item in items)
            size = sum(item.data(Qt.UserRole+7) or 0 for item in items)
            text += f"    ·    {FFmpegWrapper.format_duration(secs)}    ·    {FFmpegWrapper.format_size(size)}"
        self.summary.setText(text)
        self.summary.setToolTip(text)
        self.encoder.setText("优先 NVIDIA NVENC" if self.config.get("use_nvenc", True)
                             else "软件编码")

    def _order_changed(self):
        self._update_indices()
        self._check_compatibility()

    def _ask_clear(self):
        from PySide6.QtWidgets import QMessageBox
        from ui.theme import msg_question
        if msg_question(self, "清空文件列表？", "磁盘上的原文件会保留。",
                        confirm_text="清空列表") == QMessageBox.Yes:
            self._clear_all()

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
                self.file_list.addItem(make_media_item(f))
        self._auto_sort()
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
            path = item.data(Qt.UserRole) or ""
            base = os.path.basename(path) if path else item.text()
            item.setText(f"{i + 1}. {base}")

    def refresh_theme_chrome(self):
        self.file_list.refresh_empty_icon()
        self.file_list.viewport().update()

    def _remove_selected(self):
        for item in reversed(self.file_list.selectedItems()):
            self.file_list.takeItem(self.file_list.row(item))
        self._update_indices()
        self._check_compatibility()

    def _clear_all(self):
        self.file_list.clear()
        self._check_compatibility()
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
            self._order_changed()

    def _auto_sort(self):
        paths = [self.file_list.item(i).data(Qt.UserRole)
                 for i in range(self.file_list.count())]
        if not paths:
            return
        sorted_paths = FileSorter.sort_files(paths)
        items = {item.data(Qt.UserRole): item for item in
                 (self.file_list.takeItem(0) for _ in paths)}
        for f in sorted_paths:
            self.file_list.addItem(items[f])
        self._order_changed()
        schedule_durations(self.file_list, self.config)

    def _check_compatibility(self):
        self._summary()
        for worker in self._compat_workers:
            if worker.isRunning():
                worker.requestInterruption()
        paths = [self.file_list.item(i).data(Qt.UserRole)
                 for i in range(self.file_list.count())]
        self._compat_seq += 1
        seq = self._compat_seq
        if len(paths) < 2:
            self.lbl_status.setText("")
            if self.status_bar is not None:
                self.status_bar.showMessage("就绪")
            return
        ff = self._get_ff()
        if not ff.ffprobe or not os.path.exists(ff.ffprobe):
            self.lbl_status.setText("⚠ 未找到 FFprobe，无法检查编码")
            self.lbl_status.setObjectName("warning")
            self.style().unpolish(self.lbl_status)
            self.style().polish(self.lbl_status)
            return
        if self.status_bar is not None:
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
        if self.status_bar is not None:
            self.status_bar.showMessage("就绪")
        if not ok and _infos and self.chk_reencode.isChecked():
            from ffmpeg_core import profile_key
            target, count = pick_majority(_infos)
            if target and target[0] == "h264" and not self._get_ff().find_unreadable_video(_infos):
                changed = [str(i + 1) for i, (_, item) in enumerate(_infos) if profile_key(item) != target]
                if changed:
                    msg = (f"第 {'、'.join(changed)} 段将对齐到 {target[1]} × {target[2]}，"
                           f"其余 {count} 段无损合并。")
                    ok = True
            elif not self._get_ff().find_unreadable_video(_infos):
                msg = "参数不同，将统一处理不兼容的音视频流。"
                ok = True
        if ok:
            self.lbl_status.setText(f"✓ {msg}")
            self.lbl_status.setObjectName("success")
        else:
            self.lbl_status.setText(f"⚠ {msg}")
            self.lbl_status.setObjectName("warning")
        self.style().unpolish(self.lbl_status)
        self.style().polish(self.lbl_status)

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
        if any(same_file(p, output) for p in paths):
            msg_warn(self, "提示", "输出文件不能与任一源文件相同")
            return
        ff_path = self.config.get("ffmpeg_path", "")
        if not ff_path or not os.path.exists(ff_path):
            msg_warn(self, "提示", "未找到可用的 FFmpeg")
            return

        ff = self._get_ff()
        if not confirm_output(self, output):
            return
        self._merge_output = output
        self._fix_sources = []
        self._orig_paths = list(paths)
        self._compat_seq += 1
        for old in self._compat_workers:
            old.requestInterruption()
        self.worker = CompatCheckWorker(ff, paths, self._compat_seq)
        self._arm_running_ui()
        self.btn_merge.setText("正在检查编码…")
        if self.status_bar is not None:
            self.status_bar.showMessage("正在检查编码…")
        self._compat_workers = [w for w in self._compat_workers if w.isRunning()]
        self._compat_workers.append(self.worker)
        self.worker.result_ready.connect(self._on_start_checked)
        self.worker.start()

    def _on_start_checked(self, seq, ok, msg, infos):
        if seq != self._compat_seq:
            self._reset_merge_buttons()
            return
        self._on_compat_checked(seq, ok, msg, infos)
        if not infos:
            self._reset_merge_buttons()
            msg_warn(self, "提示", msg or "无法读取文件信息")
            return
        paths, output, ff = self._orig_paths, self._merge_output, self._get_ff()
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
            self._reset_merge_buttons()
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
            self._reset_merge_buttons()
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
            self._reset_merge_buttons()
            return
        try:
            temp_dir = tempfile.mkdtemp(prefix=".flvfix_tmp_", dir=out_dir)
        except OSError as e:
            debug_log.write(f"创建临时目录失败: {e}")
            msg_warn(self, "提示", f"无法创建临时目录：\n{e}")
            self._reset_merge_buttons()
            return
        self._flv_temp_dir = temp_dir
        self._fix_sources = list(sources)
        self._fix_started = time.perf_counter()
        debug_log.write(f"临时目录: {temp_dir}")
        self.worker = FlvFixWorker(sources, temp_dir)
        self._compat_workers.append(self.worker)
        self.worker.progress.connect(self._on_fix_progress)
        self.worker.log.connect(self._on_log)
        self.worker.finished_signal.connect(self._on_fix_finished)
        self._arm_running_ui()
        self.btn_merge.setText("正在修复 FLV 封装（0%）")
        self.log.clear()
        if self.config.get("merge_debug_log", True):
            self.log.appendPlainText(f"诊断日志: {debug_log.log_path()}")
        self.log.appendPlainText("正在把旧式 HEVC FLV 改写成 ffmpeg 可读的封装…")
        self.worker.start()

    def _on_fix_progress(self, pct):
        self.progress.setValue(pct // 10)
        self.taskbar.update_metrics("修复 FLV 封装", 0, -1)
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
        self._fixed_paths = paths
        self._fixed_sources = {out: src for src, out in mapping.items()}
        self.taskbar.update_metrics("检查修复后的视频", 0, -1)
        self.worker = CompatCheckWorker(self._get_ff(), paths, self._compat_seq)
        self._compat_workers.append(self.worker)
        self.worker.result_ready.connect(self._on_fixed_checked)
        self.worker.start()

    def _on_fixed_checked(self, seq, ok, compat_msg, infos):
        ff = self._get_ff()
        paths = self._fixed_paths
        if not infos or seq != self._compat_seq:
            debug_log.write(f"转换后无法探测: {compat_msg}")
            self._cleanup_flv_temp()
            self._reset_merge_buttons()
            msg_warn(self, "提示", compat_msg or "转换后无法读取文件信息")
            return
        still_bad = ff.find_unreadable_video(infos)
        if still_bad:
            debug_log.write("转换后仍有不可读视频流")
            shown = [self._fixed_sources.get(p, p) for p in still_bad]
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
        codec = self.config.get("default_codec", "hevc_nvenc")
        use_nvenc = bool(self.config.get("use_nvenc", True))
        try:
            plan = ff.build_merge_plan(
                paths, output, infos, re_encode=re_encode, codec=codec,
                allow_fallback=self.chk_reencode.isChecked(),
                use_nvenc=use_nvenc,
                audio_bitrate=self.config.get("default_audio_bitrate", 128),
                speed=speed_key_at(self.cmb_speed.currentIndex()),
            )
        except (OSError, ValueError) as exc:
            self._cleanup_flv_temp()
            self._reset_merge_buttons()
            msg_warn(self, "无法开始合并", str(exc))
            return
        if self.config.get("merge_debug_log", True):
            self._debug_log_start(ff, infos, output, ok, msg, re_encode, plan)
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
        self._finish_ui_reset()

    def _debug_log_start(self, ff, infos, output, ok, msg, re_encode, plan):
        """把合并前的全部关键信息写入 merge_debug_log.txt。"""
        try:
            debug_log.section("开始合并")
            debug_log.write(f"输出文件: {output}")
            debug_log.write(
                f"配置: use_nvenc={self.config.get('use_nvenc', True)} "
                f"default_codec={self.config.get('default_codec', 'hevc_nvenc')} "
                f"audio_bitrate={self.config.get('default_audio_bitrate', 128)} "
                f"speed={speed_key_at(self.cmb_speed.currentIndex())}")
            debug_log.write(f"兼容性检查: ok={ok}  消息={msg}")
            debug_log.write(f"勾选重编码={self.chk_reencode.isChecked()}  实际重编码={re_encode}")
            debug_log.write(f"输入文件 {len(infos)} 个（按合并顺序）:")
            for i, (path, info) in enumerate(infos, 1):
                debug_log.write(f"输入#{i} {path}")
                debug_log.write(json.dumps(info, ensure_ascii=False))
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

    def _on_progress(self, pct):
        self.progress.setValue((10 + pct*90//100) if self._fix_sources else pct)

    def _run_worker(self, plan, output=None, keep_log=False):
        self.worker = FFmpegWorker(
            steps=plan["steps"], cleanup=plan.get("cleanup"),
            outputs=[output] if output else None)
        ff = self._get_ff()
        self.worker.debug_ffmpeg = ff.ffmpeg if self.config.get("merge_debug_log", True) else None
        self.worker.debug_ffprobe = ff.ffprobe
        self.worker.debug_output = output
        self.worker.debug_decode_test = bool(self.config.get("merge_decode_test", True))
        self.worker.progress.connect(self._on_progress)
        self.worker.log.connect(self._on_log)
        self.worker.finished_signal.connect(self._on_finished)
        self._arm_running_ui()
        if keep_log:
            self.progress.setValue(10)
        if not keep_log:
            self.log.clear()
        if self.worker.debug_ffmpeg:
            self.log.appendPlainText(f"诊断日志: {debug_log.log_path()}")
        self.worker.start()

    def _on_finished(self, success, msg):
        debug_log.write(f"[{'成功' if success else '失败'}] {msg}")
        self._cleanup_flv_temp()
        self._finish_ui_reset()
        log_tip = (f"\n\n诊断日志:\n{debug_log.log_path()}"
                   if self.config.get("merge_debug_log", True) else "")
        if success:
            self.progress.setValue(100)
            detail = ""
            if self._merge_output and os.path.isfile(self._merge_output):
                size = FFmpegWrapper.format_size(os.path.getsize(self._merge_output))
                duration = FFmpegWrapper.format_duration(round(getattr(self.worker, "output_duration", 0)))
                detail = f"\n{duration}    ·    {size}\n{self._merge_output}"
                self.taskbar.show_output(self._merge_output, f"已完成   {duration}    ·    {size}")
            msg_info(self, "成功", f"合并完成\n{msg}{detail}{log_tip}")
        else:
            msg_warn(self, "失败", f"合并失败\n{msg}{log_tip}")
