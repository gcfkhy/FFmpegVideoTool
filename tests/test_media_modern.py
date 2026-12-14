"""本地合成跨编码、同步、压缩和水印样例。"""
import os
from pathlib import Path
import shutil
import subprocess
import time

import pytest
from PySide6.QtWidgets import QApplication

from ffmpeg_core import FFmpegWrapper, FFmpegWorker


@pytest.fixture(scope="module")
def media():
    def exe(name):
        local = Path(__file__).resolve().parents[1] / "ffmpeg_bin" / (name + ".exe")
        return str(local) if local.is_file() and os.name == "nt" else shutil.which(name)
    wrapper = FFmpegWrapper(exe("ffmpeg"), exe("ffprobe"))
    if not wrapper.ffmpeg or not wrapper.ffprobe:
        pytest.skip("需要 FFmpeg 和 FFprobe")
    return wrapper


def generate(media, path, codec="libx264", resolution="240x180", fps=25, ar=48000, ch=2):
    subprocess.run([media.ffmpeg, "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                    f"testsrc2=size={resolution}:rate={fps}:duration=2", "-f", "lavfi",
                    "-i", f"sine=frequency=880:sample_rate={ar}:duration=2",
                    "-c:v", codec, "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-ac", str(ch), str(path)],
                   capture_output=True, check=True, timeout=40)
    return str(path)


@pytest.mark.parametrize("mixed", [False, True])
def test_mixed_sources_actual(media, tmp_path, mixed, monkeypatch):
    monkeypatch.setenv("MEDIAKIT_DISABLE_NVENC", "1")
    src = [generate(media, tmp_path / "A.mp4"),
           generate(media, tmp_path / "B.mkv", "libx265" if mixed else "libx264",
                    "320x240" if mixed else "240x180", 30, 44100, 1)]
    dst = str(tmp_path / "拼接测试.mp4")
    ok, _, infos = media.check_compatibility(src)
    assert not ok
    plan = media.build_merge_plan(src, dst, infos, re_encode=True, use_nvenc=True, codec="h264")
    w = FFmpegWorker(steps=plan["steps"], cleanup=plan["cleanup"], outputs=[dst])
    stats, logs = [], []
    w.metrics.connect(lambda *args: stats.append(args))
    w.log.connect(logs.append)
    assert w.execute()[0], logs[-10:]
    info = media.parse_probe(media.probe(dst))
    assert abs(info["duration"] - 4) < .3
    assert info["audio"]["sample_rate"] == 48000
    assert info["video"]["width"] == (320 if mixed else 240)
    if mixed:
        assert any("libx264" in line for line in logs)
    else:
        assert all("libx264" not in line for line in logs if line.startswith("命令"))
    assert not any(line.startswith(("out_time=", "progress=", "stream_0_")) for line in logs)
    assert stats and any(rate > 0 for _, rate, _ in stats)
    subprocess.run([media.ffmpeg, "-nostdin", "-v", "error", "-xerror", "-i", dst,
                    "-fps_mode", "passthrough", "-f", "null", "-"],
                   check=True, timeout=30, capture_output=True)


def test_active_tabs_end_to_end(media, tmp_path, monkeypatch):
    import ui.tabs.compress_tab as compress
    import ui.tabs.base_task_tab as base
    import ui.tabs.watermark_tab as watermark
    from PySide6.QtWidgets import QStatusBar

    app = QApplication.instance() or QApplication([])
    results = []
    for module in (base, watermark, compress):
        monkeypatch.setattr(module, "msg_info", lambda *a: results.append((True, a[2])), raising=False)
        monkeypatch.setattr(module, "msg_warn", lambda *a: results.append((False, a[2])))
    cfg = dict(ffmpeg_path=media.ffmpeg, ffprobe_path=media.ffprobe, use_nvenc=False,
               default_codec="h264")
    src = generate(media, tmp_path / "sample.mp4")
    for cls in (compress.CompressTab, watermark.WatermarkTab):
        results.clear()
        status = QStatusBar()
        tab = cls(cfg, status)
        if cls == compress.CompressTab:
            tab.txt_input.setText(src)
            dest = tmp_path / "same.mp4"
            tab.txt_output.setText(str(dest))
            tab.btn_compress.click()
        else:
            dest = tmp_path / "sample_watermarked.mp4"
            tab._add_paths([src])
            tab.btn_start.click()
        limit = time.monotonic() + 40
        while not results and time.monotonic() < limit:
            app.processEvents()
            time.sleep(.01)
        for thread in [tab.worker, *getattr(tab, "_probes", []),
                       *getattr(getattr(tab, "file_list", None), "_detail_workers", [])]:
            if thread:
                assert thread.wait(8000)
        app.processEvents()
        assert results and results[0][0], (results, tab.log.toPlainText()[-500:])
        assert dest.is_file() and tab.progress.value() == 100
        if cls == compress.CompressTab:
            assert dest.read_bytes() == Path(src).read_bytes()
        else:
            assert media.parse_probe(media.probe(str(dest)))["video"]["codec"] == "h264"
        tab.close()
