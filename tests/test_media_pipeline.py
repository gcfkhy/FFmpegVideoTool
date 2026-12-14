"""使用短片验证时间基、流序、拼接顺序、缺音轨、校验与取消保护。"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import pytest

import debug_log
from ffmpeg_core import FFmpegWorker, FFmpegWrapper
from video_watermark import VideoWatermarkWorker, build_command, probe_video, _target_size


@pytest.fixture(scope="module")
def ff():
    def tool(name):
        bundled = Path(__file__).resolve().parents[1] / "ffmpeg_bin" / (name + ".exe")
        return str(bundled) if os.name == "nt" and bundled.exists() else shutil.which(name)
    wrapper = FFmpegWrapper(tool("ffmpeg"), tool("ffprobe"))
    if not wrapper.ffmpeg or not wrapper.ffprobe:
        pytest.skip("需要 ffmpeg 和 ffprobe")
    return wrapper


def run(cmd):
    return subprocess.run(cmd, capture_output=True, timeout=40, check=True).stdout


def clip(ff, path, color="red", size="160x120", audio=True, audio_first=False, scale=None):
    cmd = [ff.ffmpeg, "-nostdin", "-v", "error", "-f", "lavfi", "-i",
           f"color={color}:size={size}:rate=25:duration=1.2"]
    if audio:
        cmd += ["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=1.2",
                "-c:a", "aac"]
        if audio_first:
            cmd += ["-map", "1:a", "-map", "0:v"]
    if scale:
        cmd += ["-video_track_timescale", str(scale)]
    run(cmd + ["-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", str(path)])
    return str(path)


def merge(ff, inputs, out, reencode):
    ok, msg, infos = ff.check_compatibility(inputs)
    assert ok is not reencode, msg
    plan = ff.build_merge_plan(inputs, str(out), infos, re_encode=reencode,
                               codec="h264", speed="fast", use_nvenc=False)
    worker = FFmpegWorker(steps=plan["steps"], cleanup=plan["cleanup"], outputs=[str(out)])
    logs, progress = [], []
    worker.log.connect(logs.append)
    worker.progress.connect(progress.append)
    ok, msg = worker.execute()
    assert ok, (msg, logs[-15:])
    assert progress == sorted(set(progress)) and progress[-1] == 100
    assert all(not os.path.exists(p) for p in plan["cleanup"])
    result = ff.parse_probe(ff.probe(str(out)))
    assert abs(result["duration"] - 1.2 * len(inputs)) < 0.35
    assert result["audio"]["codec"] == "aac"
    run([ff.ffmpeg, "-nostdin", "-v", "error", "-xerror", "-i", str(out),
         "-fps_mode", "vfr", "-f", "null", "-"])
    return plan["steps"], logs


@pytest.mark.parametrize("odd", [0, 1, 2])
def test_flv_majority_real_concat(tmp_path, ff, odd):
    inputs = [clip(ff, tmp_path / f"录制 '{i}.flv", color,
                   size="320x240" if i == odd else "160x120")
              for i, color in enumerate(["red", "lime", "blue"])]
    out = tmp_path / "合并.mp4"
    steps, logs = merge(ff, inputs, out, True)
    assert len(steps) == 4
    assert not any("Non-monotonic DTS" in line for line in logs)
    for i, step in enumerate(steps[:-1]):
        cmd = step["cmd"]
        assert cmd[cmd.index("-c:v") + 1] == ("libx264" if i == odd else "copy")
        assert cmd[cmd.index("-video_track_timescale") + 1] == "90000"
        rgb = run([ff.ffmpeg, "-nostdin", "-v", "error", "-ss", str(1.2 * i + 0.5),
                   "-i", str(out), "-frames:v", "1", "-vf", "scale=1:1",
                   "-pix_fmt", "rgb24", "-f", "rawvideo", "-"])
        assert len(rgb) == 3 and rgb[i] > 200


def test_remux_mixed_time_bases_and_stream_order(tmp_path, ff):
    inputs = [clip(ff, tmp_path / "a.mp4", scale=12800),
              clip(ff, tmp_path / "b.mp4", scale=90000, audio_first=True),
              clip(ff, tmp_path / "c.flv")]
    steps, _ = merge(ff, inputs, tmp_path / "result.mp4", False)
    assert len(steps) == 4
    assert all("copy" in step["cmd"] for step in steps)


def test_same_layout_fast_path(tmp_path, ff):
    inputs = [clip(ff, tmp_path / f"{i}.flv") for i in range(2)]
    steps, _ = merge(ff, inputs, tmp_path / "result.mkv", False)
    assert len(steps) == 1 and "-movflags" not in steps[0]["cmd"]
    _, _, infos = ff.check_compatibility(inputs)
    with pytest.raises(ValueError, match="源文件"):
        ff.build_merge_plan(inputs, inputs[0], infos)


@pytest.mark.parametrize("silent", [0, 1])
def test_missing_audio_is_padded_not_dropped(tmp_path, ff, silent):
    inputs = [clip(ff, tmp_path / f"{i}.mp4", audio=i != silent) for i in range(2)]
    out = tmp_path / "mixed.mp4"
    steps, _ = merge(ff, inputs, out, True)
    assert "anullsrc" in " ".join(steps[0]["cmd"])
    for i in range(2):
        samples = run([ff.ffmpeg, "-nostdin", "-v", "error", "-ss", str(1.2*i+0.4),
                       "-i", str(out), "-t", "0.3", "-vn", "-f", "s16le", "-"])
        assert samples and any(samples) == (i != silent)


def test_dts_flood_stops_early_and_preserves_old_file(tmp_path, monkeypatch):
    log = tmp_path / "debug.txt"
    monkeypatch.setattr(debug_log, "_path_cache", str(log))
    output = tmp_path / "old.mp4"
    output.write_bytes(b"old")
    script = ("import sys; open(sys.argv[1], 'wb').write(b'partial');"
              "[print(f'Non-monotonic DTS; previous: {i}',file=sys.stderr) for i in range(50000)]")
    worker = FFmpegWorker([sys.executable, "-c", script, str(output)], outputs=[str(output)])
    worker.debug_ffmpeg = "ffmpeg"
    logs = []
    worker.log.connect(logs.append)
    ok, msg = worker.execute()
    assert not ok and "时间戳" in msg
    assert output.read_bytes() == b"old"
    assert len(logs) < 10 and log.stat().st_size < 4096
    assert worker._process is None


def test_false_success_with_wrong_duration_is_blocked(tmp_path, ff):
    src = clip(ff, tmp_path / "src.mp4")
    out = tmp_path / "out.mp4"
    out.write_bytes(b"old")
    worker = FFmpegWorker([ff.ffmpeg, "-i", src, "-c", "copy", str(out)], outputs=[str(out)])
    worker.steps[0]["validation"] = dict(ffprobe=ff.ffprobe, expected=5200, has_audio=True, segments=3)
    progress = []
    worker.progress.connect(progress.append)
    ok, msg = worker.execute()
    assert not ok and "时长异常" in msg
    assert 100 not in progress and out.read_bytes() == b"old"


def test_compression_and_watermark(tmp_path, ff):
    assert _target_size(1080, 1920) == (608, 1080)
    src = clip(ff, tmp_path / "源.mp4")
    compressed = str(tmp_path / "compressed.mp4")
    info = ff.parse_probe(ff.probe(src))
    cmd, _ = ff.build_compress_command(src, compressed, 0.1, info["duration"],
                                       codec="h264", use_nvenc=False,
                                       video_info=info["video"], audio_info=info["audio"])
    assert FFmpegWorker(cmd, outputs=[compressed]).execute()[0]
    probe = probe_video(ff.ffprobe, compressed)
    out = str(tmp_path / "水印.mp4")
    cmd, duration, extras = build_command(ff.ffmpeg, compressed, out, "", probe,
                                          codec="h264", text="MediaKit", use_nvenc=False)
    worker = VideoWatermarkWorker([(compressed, out, False, cmd, duration, extras)], ffprobe=ff.ffprobe)
    logs = []
    worker.log.connect(logs.append)
    worker.run()
    assert os.path.isfile(out), logs[-10:]
    assert probe_video(ff.ffprobe, out)["comment"] == "MediaKit"
    assert not any(os.path.exists(p) for p in extras)


def test_merge_tab_real_background_workflow(tmp_path, ff, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QStatusBar
    import ui.tabs.merge_tab as merge

    app = QApplication.instance() or QApplication([])
    result = []
    monkeypatch.setattr(merge, "msg_info", lambda *args: result.append(("ok", args[2])))
    monkeypatch.setattr(merge, "msg_warn", lambda *args: result.append(("warn", args[2])))
    monkeypatch.setattr(debug_log, "_enabled", False)
    tab = merge.MergeTab(dict(ffmpeg_path=ff.ffmpeg, ffprobe_path=ff.ffprobe,
                              merge_debug_log=False, use_nvenc=False), QStatusBar())
    files = [clip(ff, tmp_path / f"20261210-23340{i}.flv", size=size)
             for i, size in enumerate(["320x240", "160x120", "160x120"])]
    tab._add_file_paths(files)
    output = tmp_path / "out.mp4"
    tab.txt_output.setText(str(output))
    tab.btn_merge.click()
    assert not tab.btn_merge.isEnabled() and not tab.txt_output.isEnabled()
    limit = time.monotonic() + 30
    while not result and time.monotonic() < limit:
        app.processEvents()
        time.sleep(0.01)
    for worker in [tab.worker, *tab._compat_workers, *getattr(tab.file_list, "_detail_workers", [])]:
        assert worker.wait(5000)
    app.processEvents()
    assert result and result[0][0] == "ok", (result, tab.log.toPlainText())
    assert tab.progress.value() == 100 and output.is_file()
    assert tab.btn_merge.isEnabled() and tab.txt_output.isEnabled()
    assert "校验通过" in tab.log.toPlainText()
    assert "诊断日志" not in tab.log.toPlainText()
    tab.close()
