# -*- coding: utf-8 -*-
"""合并问题诊断日志：写入 exe 同目录的 merge_debug_log.txt。

所有函数内部吞掉异常，日志失败绝不影响正常功能。
"""
import json
import os
import platform
import subprocess
import sys
import tempfile
import threading
from datetime import datetime

LOG_NAME = "merge_debug_log.txt"
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
_MAX_LOG_BYTES = 5 * 1024 * 1024
_lock = threading.Lock()
_path_cache = None
_last_line = None
_repeat = 0
_enabled = True


def set_enabled(enabled):
    """关闭后 write/section/log_probe/log_decode_test/log_environment 直接返回。"""
    global _enabled
    _enabled = bool(enabled)


def _candidate_dirs():
    if getattr(sys, "frozen", False):
        yield os.path.dirname(os.path.abspath(sys.executable))
    else:
        yield os.path.dirname(os.path.abspath(__file__))
    appdata = os.environ.get("APPDATA")
    if appdata:
        yield os.path.join(appdata, "MediaKit")
    yield tempfile.gettempdir()


def log_path():
    """第一个可写目录下的日志路径（exe 同目录优先）。"""
    global _path_cache
    if _path_cache:
        return _path_cache
    for d in _candidate_dirs():
        try:
            os.makedirs(d, exist_ok=True)
            p = os.path.join(d, LOG_NAME)
            with open(p, "a", encoding="utf-8"):
                pass
            _path_cache = p
            return p
        except Exception:
            continue
    return ""


def _emit(text):
    p = log_path()
    if not p:
        return
    with open(p, "a", encoding="utf-8", errors="replace") as f:
        f.write(str(text) + "\n")


def _flush_locked():
    """把连续重复行的次数写出去。调用方必须已持有 _lock。"""
    global _repeat
    if _repeat > 0:
        _emit(f"上一行重复 {_repeat} 次")
        _repeat = 0


def flush():
    """结束一段连续输出时调用，避免最后一批重复行没有计数。"""
    try:
        with _lock:
            _flush_locked()
    except Exception:
        pass


def _rotate_if_needed():
    """超过 5MB 时 merge_debug_log.txt → .1 → .2，失败不影响主流程。"""
    try:
        path = log_path()
        if not path or not os.path.exists(path):
            return
        if os.path.getsize(path) <= _MAX_LOG_BYTES:
            return
        previous = path + ".1"
        oldest = path + ".2"
        if os.path.exists(oldest):
            os.remove(oldest)
        if os.path.exists(previous):
            os.replace(previous, oldest)
        os.replace(path, previous)
    except Exception:
        pass


def write(text=""):
    """写入一行。连续相同的行只保留第一次，其余折叠成「上一行重复 N 次」。"""
    if not _enabled:
        return
    global _last_line, _repeat
    try:
        line = str(text)
        with _lock:
            if _last_line is not None and line == _last_line:
                _repeat += 1
                return
            _flush_locked()
            _emit(line)
            _last_line = line
    except Exception:
        pass


def section(title):
    if not _enabled:
        return
    _rotate_if_needed()
    write("")
    write("=" * 70)
    write(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {title}")
    write("=" * 70)


def _run(cmd, timeout=60):
    try:
        r = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=timeout, creationflags=NO_WINDOW)
        return r.returncode, r.stdout, r.stderr
    except Exception as e:
        return -1, "", f"{type(e).__name__}: {e}"


def log_environment(ffmpeg, ffprobe):
    if not _enabled:
        return
    write(f"系统: {platform.platform()}  Python: {platform.python_version()}")
    write(f"ffmpeg : {ffmpeg}")
    write(f"ffprobe: {ffprobe}")
    if ffmpeg:
        _, out, err = _run([ffmpeg, "-hide_banner", "-version"], 15)
        write("ffmpeg 版本: " + ((out or err).splitlines() or ["?"])[0])


def log_probe(ffprobe, path, label=""):
    """完整记录一个文件的流信息（编码、标签 tag、像素格式、disposition 等）。"""
    if not _enabled:
        return
    write(f"--- ffprobe {label}: {path}")
    try:
        write(f"    文件大小: {os.path.getsize(path)} 字节")
    except Exception as e:
        write(f"    文件不存在/无法读取: {e}")
        return
    if not ffprobe or not os.path.exists(ffprobe):
        write("    (无 ffprobe)")
        return
    rc, out, err = _run([
        ffprobe, "-v", "error", "-show_format", "-show_streams",
        "-of", "json", path])
    if rc != 0:
        write(f"    ffprobe 失败 rc={rc}: {err.strip()}")
        return
    try:
        data = json.loads(out)
    except Exception:
        write(out)
        return
    fmt = data.get("format", {})
    write(f"    format: {fmt.get('format_name')}  duration={fmt.get('duration')}"
          f"  bit_rate={fmt.get('bit_rate')}")
    streams = data.get("streams", [])
    write(f"    流数量: {len(streams)}")
    for s in streams:
        keep = {k: s.get(k) for k in (
            "index", "codec_type", "codec_name", "codec_tag_string", "profile",
            "level", "pix_fmt", "width", "height", "r_frame_rate",
            "avg_frame_rate", "time_base", "start_time", "duration",
            "nb_frames", "sample_rate", "channels", "bit_rate", "color_space",
            "color_transfer", "field_order") if s.get(k) is not None}
        disp = {k: v for k, v in (s.get("disposition") or {}).items() if v}
        if disp:
            keep["disposition"] = disp
        write("    " + json.dumps(keep, ensure_ascii=False))


def log_decode_test(ffmpeg, path, seconds=5):
    """只解码视频流前几秒，看有没有解码错误（不依赖播放器）。"""
    if not _enabled:
        return
    if not ffmpeg or not os.path.exists(path):
        return
    rc, _, err = _run([
        ffmpeg, "-hide_banner", "-v", "error", "-t", str(seconds),
        "-i", path, "-map", "0:v:0?", "-an", "-f", "null", "-"], 120)
    write(f"--- 视频流解码测试(前{seconds}秒) rc={rc}")
    write("    " + (err.strip().replace("\n", "\n    ") if err.strip() else "无错误输出"))
    rc, _, err = _run([
        ffmpeg, "-hide_banner", "-v", "error", "-t", str(seconds),
        "-i", path, "-map", "0:a:0?", "-vn", "-f", "null", "-"], 120)
    write(f"--- 音频流解码测试(前{seconds}秒) rc={rc}")
    write("    " + (err.strip().replace("\n", "\n    ") if err.strip() else "无错误输出"))


def read_concat_list(cmd):
    """从 ffmpeg concat 命令里读出清单文件内容（返回文件路径列表）。"""
    try:
        if "concat" not in cmd:
            return []
        lst = cmd[cmd.index("-i") + 1]
        paths = []
        with open(lst, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith("file '") and line.endswith("'"):
                    paths.append(line[6:-1])
        return paths
    except Exception:
        return []
