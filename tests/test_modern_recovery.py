"""媒体恢复路径、取消、进度与新版 Qt 的回归测试。"""
import os
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

import ffmpeg_core as core
from config import Config

APP = QApplication.instance() or QApplication([])


def info(rate=48000, channels=2, width=160):
    return dict(duration=2, video=dict(codec="h264", width=width, height=120, pix_fmt="yuv420p"),
                audio=dict(codec="aac", sample_rate=rate, channels=channels))


def test_audio_difference_preserves_picture(tmp_path):
    ff = core.FFmpegWrapper("ffmpeg", "ffprobe")
    paths = ["a.flv", "b.mkv"]
    inputs = list(zip(paths, [info(), info(44100, 1)]))
    out = str(tmp_path / "audio.mp4")
    plan = ff.build_merge_plan(paths, out, inputs, re_encode=True)
    try:
        a, b, last = plan["steps"]
        for step in (a, b):
            cmd = step["cmd"]
            assert cmd[cmd.index("-c:v") + 1] == "copy"
        cmd = b["cmd"]
        assert cmd[cmd.index("-c:a") + 1] == "aac"
        assert cmd[cmd.index("-ar") + 1] == "48000"
        assert "-filter_complex" in last["filter_retry"]()
    finally:
        core.FFmpegWorker(cleanup=plan["cleanup"])._cleanup()


@pytest.mark.parametrize("failure,attempts", [
    ("OpenEncodeSessionEx failed", 2),
    ("[h264_nvenc] CUDA error: no device available", 2),
    ("[hevc_nvenc] CUDA error: Permission denied", 1),
    ("No space left on device", 1),
    ("bad filter parameter", 1),
])
def test_runtime_gpu_recovery(tmp_path, monkeypatch, failure, attempts):
    dst = tmp_path / "existing.mp4"
    dst.write_bytes(b"previous")
    cmd = ["ffmpeg", "-y", "-hwaccel", "cuda", "-hwaccel_output_format", "cuda",
           "-extra_hw_frames", "16", "-i", "first.mp4", "-hwaccel", "cuda", "-i", "second.mkv"]
    cmd += core.video_encode_args("h264", True, "quality", 512) + [str(dst)]
    worker = core.FFmpegWorker(cmd, 3, outputs=[str(dst)])
    seen = []
    monkeypatch.setattr(core.FFmpegWrapper, "probe_nvenc_runtime", lambda *_: True)

    def execute(step, *_):
        args = step["cmd"]
        seen.append(args)
        Path(args[-1]).write_bytes(b"software" if len(seen) > 1 else b"partial")
        return (False, failure) if len(seen) == 1 else (True, "完成")

    monkeypatch.setattr(worker, "_run_one", execute)
    assert worker.execute()[0] is (attempts == 2)
    assert len(seen) == attempts and "h264_nvenc" in cmd
    if attempts == 2:
        assert not set(seen[-1]).intersection({"cuda", "-rc", "-tune", "-extra_hw_frames"})
        assert {"medium", "512k", "libx264"}.issubset(seen[-1])
    assert dst.read_bytes() == (b"software" if attempts == 2 else b"previous")
    assert not list(tmp_path.glob(".mediakit_*"))


def test_join_accounts_for_reordering(tmp_path, monkeypatch):
    # 单看音轨结尾会令下一段视频 DTS 倒退 40 毫秒。
    edges = iter([(0, 1.92, .06, 1.95, -.02, 1.92, 2.08),
                  (0, 1.92, .04, 1.95, -.04, 1.92, 2.0)])
    monkeypatch.setattr(core, "_edge_times", lambda *_: next(edges))
    path = tmp_path / "concat.txt"
    step = dict(edges=[("a.mp4", 2), ("b.mp4", 2)], validation={"ffprobe": "probe"},
                cmd=["ffmpeg", "-i", str(path)])
    changes = core._align_joins(step, lambda: False)
    assert changes[0][1] == pytest.approx(.119)
    assert "duration 1.961000" in path.read_text(encoding="utf8")
    with pytest.raises(RuntimeError, match="取消"):
        core._align_joins(step, lambda: True)


def test_retry_validates_before_publishing(tmp_path, monkeypatch):
    dst = tmp_path / "target.mp4"
    dst.write_bytes(b"old")
    step = dict(cmd=["ffmpeg", "-c", "copy", str(dst)], duration=10, weight=1,
                validation={"expected": 10},
                filter_retry=lambda: ["ffmpeg", "-filter_complex", "concat", str(dst)])
    worker = core.FFmpegWorker(steps=[step], outputs=[str(dst)])
    commands, done = [], []
    worker.progress.connect(done.append)

    def execute(current, *_):
        assert dst.read_bytes() == b"old"
        commands.append(current["cmd"])
        Path(current["cmd"][-1]).write_bytes(b"fixed" if len(commands) > 1 else b"bad")
        return True, ""

    def check(path, **params):
        if Path(path).read_bytes() == b"bad":
            raise ValueError("输出时长异常")
        return 10

    monkeypatch.setattr(worker, "_run_one", execute)
    monkeypatch.setattr(core, "validate_media_output", check)
    assert worker.execute()[0]
    assert dst.read_bytes() == b"fixed"
    assert len(commands) == 2 and "-filter_complex" in commands[-1]
    assert done.count(100) == 1


def test_filter_keeps_relative_start():
    ff = core.FFmpegWrapper("ffmpeg", "ffprobe")
    a, b = info(), info(width=320)
    a["video"]["start"], a["audio"]["start"] = .1, .35
    b["video"]["start"], b["audio"]["start"] = .3, .1
    cmd = ff._concat_filter_cmd(["a", "b"], [("a", a), ("b", b)], "final.mp4",
                                "h264", False, "balanced", 128)
    graph = cmd[cmd.index("-filter_complex")+1]
    assert "adelay=250:all=1" in graph
    assert "tpad=start_duration=0.200000" in graph


def test_native_pages(tmp_path, monkeypatch):
    from main import MainWindow
    from ui import theme
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("MEDIAKIT_DISABLE_NVENC", "1")
    window = MainWindow()
    try:
        window.show()
        for style in ["dark", "light"]:
            window.set_theme(style, persist=False)
            for i in range(5):
                window.nav.group.button(i).click()
                APP.processEvents()
                assert window.stack.currentIndex() == i
                assert window.title.text() == window.nav.titles[i]
            window.nav.group.button(3).click()
            for i in range(5):
                window.pdf_tab.mode_btns[i].click()
                APP.processEvents()
                assert window.pdf_tab.stack.currentIndex() == i
        assert theme.UI_THEME == "light"
        tab = window.merge_tab
        window.nav.group.button(0).click()
        assert tab.chk_reencode.isChecked()
        assert tab.log.isHidden()
        tab.taskbar.toggle.click()
        assert not tab.log.isHidden()
        tab.cmb_speed.group.button(3).click()
        assert tab.cmb_speed.currentIndex() == 3
        tab._arm_running_ui()
        tab.taskbar.update_metrics("正在合并", 2.5, 30)
        assert "2.50×" in tab.taskbar.detail.text()
        assert not tab.body.isEnabled()
        tab._finish_ui_reset()
        assert tab.body.isEnabled()
    finally:
        window.settings_tab._nvenc_worker.wait(15000)
        window.close()
        window.deleteLater()
        APP.processEvents()


def test_pdf_multi_selection(tmp_path, monkeypatch):
    from ui.tabs.pdf_tab import PdfTab, QFileDialog
    monkeypatch.setenv("APPDATA", str(tmp_path))
    paths = [str(tmp_path / f"{i}.pdf") for i in range(3)]
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *_: (paths, ""))
    tab = PdfTab(Config(), None)
    tab._browse_file()
    assert tab._collect_inputs() == paths
    tab.txt_input.setText(str(tmp_path))
    assert tab._collect_inputs() == [str(tmp_path)]


def test_destination_changed_during_processing(tmp_path):
    from paths import staged_output
    out = tmp_path / "result.mp4"
    with pytest.raises(FileExistsError):
        with staged_output(str(out)) as temp:
            Path(temp).write_bytes(b"my output")
            out.write_bytes(b"other output")
    assert out.read_bytes() == b"other output"
    assert not list(tmp_path.glob(".mediakit_*"))


def test_negative_stream_starts_are_not_clamped():
    assert core._timestamp("-0.021") == -0.021
    for unknown in ("N/A", None, "inf", "nan"):
        assert core._timestamp(unknown) == 0


def test_bad_decode_blocks_publish_even_without_log(tmp_path, monkeypatch):
    dst = tmp_path / "movie.mp4"
    dst.write_bytes(b"old")
    ffmpeg = str(Path(__file__).resolve().parents[1] / "ffmpeg_bin" / "ffmpeg.exe")
    if not os.path.isfile(ffmpeg):
        pytest.skip("需要项目内置 FFmpeg")
    step = dict(cmd=[ffmpeg, "-c", "copy", str(dst)], duration=2, weight=1,
                validation={"expected": 2}, decode_points=[0])
    worker = core.FFmpegWorker(steps=[step], outputs=[str(dst)])
    worker.debug_output = str(dst)
    worker.debug_ffmpeg = None

    def fake_transcode(current, *_):
        Path(current["cmd"][-1]).write_bytes(b"broken")
        return True, ""

    monkeypatch.setattr(worker, "_run_one", fake_transcode)
    monkeypatch.setattr(core, "validate_media_output", lambda *_a, **_kw: 2)
    ok, msg = worker.execute()
    assert not ok and "解码失败" in msg
    assert dst.read_bytes() == b"old"
