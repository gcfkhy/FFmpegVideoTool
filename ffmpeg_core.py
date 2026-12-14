import os
import re
import json
import math
import time
import shutil
import subprocess
import tempfile
import threading
from collections import Counter
from contextlib import nullcontext
from datetime import datetime

from PySide6.QtCore import QThread, Signal

import debug_log
from app_log import logger
from flv_hevc_fix import FlvFixError, convert_flv
from paths import same_file, staged_output

# Windows 下隐藏子进程的控制台窗口，避免黑框闪烁
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

# (ffmpeg 绝对路径, encoder) -> 本次进程内的运行时探测结果
_NVENC_RUNTIME_CACHE = {}
NVENC_FALLBACK_NOTE = "未检测到可用 NVENC，已改用软件编码（速度较慢）"
# (abspath, size, mtime_ns) -> ffprobe JSON。失败不缓存。
_PROBE_CACHE = {}
_PROBE_CACHE_MAX = 256
_PROBE_LOCK = threading.Lock()


def _probe_cache_key(filepath):
    try:
        st = os.stat(filepath)
    except OSError:
        return None
    mtime_ns = getattr(st, "st_mtime_ns", int(st.st_mtime * 1_000_000_000))
    return (os.path.abspath(filepath), st.st_size, mtime_ns)

# NVENC 预设：p1 最快，p7 最慢。软编映射到 x264/x265 对应档位。
SPEED_KEYS = ("fastest", "fast", "balanced", "quality")
SPEED_LABELS = ("最快 (p1)", "较快 (p3)", "均衡 (p4)", "画质 (p6)")
NVENC_PRESETS = {
    "fastest": "p1",
    "fast": "p3",
    "balanced": "p4",
    "quality": "p6",
}
SOFT_PRESETS = {
    "fastest": "ultrafast",
    "fast": "veryfast",
    "balanced": "fast",
    "quality": "medium",
}
COPYABLE_VCODECS = {"h264", "hevc"}
# NVDEC 常见可硬解编码；其它格式走软解，避免 -hwaccel cuda 直接失败
HW_DECODE_CODECS = {
    "h264", "hevc", "av1", "vp9", "vp8",
    "mpeg1video", "mpeg2video", "mpeg4", "vc1", "mjpeg",
}


def normalize_speed(speed):
    if speed in NVENC_PRESETS:
        return speed
    return "balanced"


def speed_index(speed):
    try:
        return SPEED_KEYS.index(normalize_speed(speed))
    except ValueError:
        return 2


def speed_key_at(index):
    if 0 <= index < len(SPEED_KEYS):
        return SPEED_KEYS[index]
    return "balanced"


# 界面只选编码格式；用硬件还是软件编码只看设置页的「使用 NVENC」
CODEC_FAMILIES = ("hevc", "h264")
CODEC_LABELS = ("HEVC (H.265)", "H.264")


def codec_family(codec):
    """把旧配置里的 hevc_nvenc / h264 / libx265 等统一成 hevc 或 h264。"""
    name = (codec or "hevc").lower()
    if any(key in name for key in ("hevc", "h265", "265")):
        return "hevc"
    if any(key in name for key in ("h264", "264", "avc")):
        return "h264"
    return "hevc"


def codec_family_index(codec):
    return CODEC_FAMILIES.index(codec_family(codec))


def codec_family_at(index):
    if 0 <= index < len(CODEC_FAMILIES):
        return CODEC_FAMILIES[index]
    return "hevc"


def encoder_label(encoder):
    """日志里显示实际用的编码器。"""
    names = {
        "hevc_nvenc": "HEVC NVENC 硬件编码",
        "h264_nvenc": "H.264 NVENC 硬件编码",
        "libx265": "HEVC 软件编码",
        "libx264": "H.264 软件编码",
    }
    return names.get(encoder, encoder)


def resolve_encoder(codec, use_nvenc):
    """把界面上的 codec 名称解析成 ffmpeg 编码器名。"""
    name = (codec or "hevc_nvenc").lower()
    hevc = any(key in name for key in ("hevc", "h265", "265"))
    if use_nvenc:
        return "hevc_nvenc" if hevc else "h264_nvenc"
    return "libx265" if hevc else "libx264"


def effective_use_nvenc(ff, requested, codec="hevc"):
    """用户打开 NVENC 时再看运行时是否真能用。不改已保存的配置。"""
    if not requested:
        return False
    return bool(ff.probe_nvenc_runtime(resolve_encoder(codec, True)))


def nvenc_status(ff):
    """设置页文案。(文本, objectName)"""
    if not ff.ffmpeg or not os.path.exists(ff.ffmpeg):
        return "✗ 未找到 FFmpeg", "error"
    if not ff.has_nvenc_encoder():
        return "✗ 此 FFmpeg 不含 NVENC", "error"
    if not ff.probe_nvenc_runtime():
        return "✗ 未检测到可用的 NVIDIA 显卡/驱动，将自动使用软件编码", "warning"
    return "✓ NVENC 硬件加速可用", "success"


def hwaccel_prefix(use_nvenc, keep_on_gpu=False, vcodec=None):
    """NVENC 时对 NVDEC 能解的编码开启 CUDA 硬解。无 CPU 滤镜时可把帧留在 GPU 上。"""
    if not use_nvenc:
        return []
    if vcodec is not None and (vcodec or "").lower() not in HW_DECODE_CODECS:
        return []
    args = ["-hwaccel", "cuda"]
    if keep_on_gpu:
        args += ["-hwaccel_output_format", "cuda"]
    return args


_HIGH_BIT_PIX_TOKENS = (
    "p010", "p012", "p016", "p210", "p212", "p216", "p410", "p412", "p416",
    "y210", "y212", "10le", "10be", "12le", "12be", "14le", "14be", "16le", "16be",
)
# 输出 H.264 时高位深的源先转成这个格式（h264_nvenc 只能编 8 bit）
H264_NVENC_PIX_FMT = "yuv420p"


def is_high_bit_depth(pix_fmt):
    """像素格式是否超过 8 bit，例如 yuv420p10le、p010le。"""
    name = (pix_fmt or "")
    if not isinstance(name, str):
        name = str(name)
    name = name.lower()
    return any(token in name for token in _HIGH_BIT_PIX_TOKENS)


def nvenc_needs_8bit(encoder, pix_fmt):
    """h264_nvenc 遇到 10 bit 等高位深输入会直接报 10 bit encode not supported。"""
    return encoder == "h264_nvenc" and is_high_bit_depth(pix_fmt)


def h264_output_needs_8bit(encoder, pix_fmt):
    """输出 H.264 时统一转成 8 bit。

    h264_nvenc 编不了 10 bit；libx264 虽然能编，但 10 bit H.264（High 10）
    很多播放器、手机和电视放不了。
    """
    return encoder in ("h264_nvenc", "libx264") and is_high_bit_depth(pix_fmt)


def video_encode_args(codec, use_nvenc, speed="balanced", bitrate_k=None):
    encoder = resolve_encoder(codec, use_nvenc)
    speed = normalize_speed(speed)
    args = ["-c:v", encoder]
    if use_nvenc:
        args += ["-preset", NVENC_PRESETS[speed], "-tune", "hq", "-rc", "vbr"]
    else:
        args += ["-preset", SOFT_PRESETS[speed]]
    if bitrate_k:
        args += ["-b:v", f"{int(bitrate_k)}k"]
    return args


def audio_encode_args(audio_info=None, audio_bitrate=128, force_reencode=False):
    """源已经是 AAC 时直接 copy，否则转 AAC。无音轨则不加音频参数。"""
    codec = ""
    if audio_info:
        codec = (audio_info.get("codec") or "").lower()
    if not codec:
        return []
    if not force_reencode and codec == "aac":
        return ["-c:a", "copy"]
    return ["-c:a", "aac", "-b:a", f"{int(audio_bitrate)}k"]


def parse_rate(text):
    """把 ffprobe 的分数帧率转成浮点。无效或离谱的值返回 0。"""
    if text is None or text == "":
        return 0.0
    if isinstance(text, (int, float)):
        value = float(text)
        return value if 0 < value <= 1000 else 0.0
    raw = str(text).strip()
    if not raw or raw == "0/0":
        return 0.0
    try:
        if "/" in raw:
            num, den = raw.split("/", 1)
            den_v = float(den)
            if den_v == 0:
                return 0.0
            value = float(num) / den_v
        else:
            value = float(raw)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(value) or value <= 0 or value > 1000:
        return 0.0
    return value


def _timestamp(value):
    """部分容器及带预卷的音轨使用负起点。"""
    try:
        start = float(value)
        return start if math.isfinite(start) else 0
    except (TypeError, ValueError, OverflowError):
        return 0


def _number(value, cast=float):
    """ffprobe 对未知的时长、码率等字段可能返回 N/A。"""
    try:
        number = cast(value)
        return number if math.isfinite(number) and number > 0 else 0
    except (TypeError, ValueError, OverflowError):
        return 0


# 平均码率可以很低，但 NVENC 的 VBV 比一帧还小时会一直堵在编码器里。
NVENC_MIN_BUFSIZE_K = 2000
MIN_VIDEO_BPS = 32_000
MIN_AUDIO_BPS = 24_000
_TARGET_SIZE_SLACK = 0.97


def plan_compress_budget(target_size_mb, duration, audio_info=None, audio_bitrate=128,
                         video_info=None, use_nvenc=True):
    """按目标体积分配音视频码率。

    平均帧率远低于容器标称帧率时，ffmpeg 会按标称帧率补帧。
    100 kbps 再配上只有两倍码率的 VBV，一帧都装不下，NVENC 进度会停住。
    音频原样复制放不进目标时改为重编码，避免视频被抬到 100 kbps 后和音频叠在一起。
    """
    duration = float(duration or 0)
    target_size_mb = float(target_size_mb or 0)
    target_bytes = int(target_size_mb * 1024 * 1024)
    total_bps = int(target_bytes * 8 / duration * _TARGET_SIZE_SLACK) if duration > 0 else 0

    info = audio_info or {}
    codec = (info.get("codec") or "").lower()
    probed = int(info.get("bit_rate") or 0)
    requested = max(int(audio_bitrate or 0), 0) * 1000
    video = video_info or {}
    if "avg_fps" in video and video.get("avg_fps") not in (None, ""):
        avg_fps = parse_rate(video.get("avg_fps"))
    else:
        avg_fps = parse_rate(video.get("avg_frame_rate"))
    nominal_fps = parse_rate(video.get("fps"))
    sparse = avg_fps > 0 and nominal_fps >= 10 and nominal_fps > avg_fps * 1.8

    audio_copy = False
    fits_target = True
    if not codec:
        audio_bps = 0
        video_bps = max(total_bps, MIN_VIDEO_BPS)
        fits_target = video_bps <= max(total_bps, 1)
    else:
        source_bps = probed if probed > 0 else requested
        if codec == "aac" and source_bps + MIN_VIDEO_BPS <= total_bps:
            audio_copy = True
            audio_bps = source_bps
            video_bps = max(total_bps - audio_bps, MIN_VIDEO_BPS)
        else:
            ceiling = source_bps if source_bps > 0 else requested
            if requested > 0 and ceiling > 0:
                ceiling = min(ceiling, requested)
            elif requested > 0:
                ceiling = requested
            room = total_bps - MIN_VIDEO_BPS
            floor_audio = min(ceiling, MIN_AUDIO_BPS) if ceiling > 0 else 0
            if room > 0 and ceiling > 0 and room >= floor_audio:
                audio_bps = min(ceiling, room)
                video_bps = total_bps - audio_bps
            else:
                audio_bps = min(ceiling, MIN_AUDIO_BPS) if ceiling > 0 else MIN_AUDIO_BPS
                video_bps = MIN_VIDEO_BPS
                fits_target = False

    video_k = max(int(video_bps) // 1000, 1)
    audio_k = int(audio_bps) // 1000 if audio_bps else 0
    if codec and not audio_copy and audio_k < 1:
        audio_k = 1
    video_cmd = video_k * 1000
    audio_cmd = audio_k * 1000
    planned = video_cmd + (audio_cmd if codec else 0)
    if planned > int(total_bps * 1.08) + 2000:
        fits_target = False

    maxrate_k = max(int(video_k * 1.2), video_k)
    bufsize_k = video_k * 2
    if use_nvenc:
        bufsize_k = max(bufsize_k, NVENC_MIN_BUFSIZE_K)

    source_bps = probed if probed > 0 else requested
    source_k = int(source_bps / 1000) if codec and source_bps else 0
    reduced_audio = (
        bool(codec) and codec == "aac" and not audio_copy
        and source_k > 0 and audio_k < source_k * 0.9
    )

    note_parts = []
    if reduced_audio and duration > 0:
        src_bytes = int(source_bps * duration / 8)
        note_parts.append(
            f"原音频约 {source_k} kbps，全程约 {FFmpegWrapper.format_size(src_bytes)}，"
            f"放不进目标 {target_size_mb:g} MB，改为音频 {audio_k} kbps、视频 {video_k} kbps"
        )
        note_parts.append("若要保留原音频，把目标改到大于音频体积后再压")
    if not fits_target and duration > 0:
        est = int(planned * duration / 8)
        note_parts.append(
            f"目标小于能稳定编码的大小，预计约 {FFmpegWrapper.format_size(est)}。"
            f"仍会压缩，但不会把码率压到让编码器卡住"
        )
    if sparse:
        note_parts.append(
            f"源画面平均 {avg_fps:.2f} fps，容器标称 {nominal_fps:.0f} fps。"
            f"按原始时间戳编码，避免补成 {nominal_fps:.0f} fps 后卡住"
        )
    note = ("。".join(note_parts) + "。") if note_parts else ""
    return {
        "video_bitrate": video_k,
        "audio_bitrate": audio_k,
        "total_bitrate": video_k + audio_k,
        "audio_copy": audio_copy,
        "maxrate_k": maxrate_k,
        "bufsize_k": bufsize_k,
        "note": note,
        "needs_confirm": bool(reduced_audio or not fits_target),
        "fits_target": fits_target,
    }


def hevc_mp4_tag_args(vcodec, output):
    """HEVC 写入 mp4/mov/m4v 时强制 hvc1 标签。

    ffmpeg 默认写 hev1，Windows 电影和电视、QuickTime、Safari、手机相册等
    不认 hev1，表现为「只有声音、没有画面」。mkv/ts 等容器不需要。
    """
    name = (vcodec or "").lower()
    ext = os.path.splitext(output or "")[1].lower()
    if ext in (".mp4", ".mov", ".m4v") and any(k in name for k in ("hevc", "h265", "265")):
        return ["-tag:v", "hvc1"]
    return []


def mux_args(vcodec, output):
    args = hevc_mp4_tag_args(vcodec, output)
    if os.path.splitext(output)[1].lower() in (".mp4", ".mov", ".m4v"):
        args += ["-movflags", "+faststart"]
    return args


def escape_filter_path(path):
    """转义后可放进 ffmpeg 滤镜图的路径（Windows 盘符冒号、反斜杠）。"""
    p = os.path.abspath(path).replace("\\", "/")
    p = p.replace(":", "\\:").replace("'", r"\'")
    return f"'{p}'"


def escape_concat_path(path):
    """转义 concat 清单里的路径。单引号写成 '\\''，反斜杠改为正斜杠。"""
    safe = path.replace("\\", "/")
    return safe.replace("'", "'\\''")


def command_for_popen(cmd):
    """复制命令再交给 Popen。ffmpeg 缺少 -nostdin 时插到可执行文件后面。"""
    run_cmd = list(cmd or [])
    if not run_cmd:
        return run_cmd
    base = os.path.basename(run_cmd[0]).lower()
    if base.startswith("ffmpeg") and "-nostdin" not in run_cmd:
        run_cmd.insert(1, "-nostdin")
    return run_cmd


def is_progress_line(line):
    """ffmpeg 的进度行，只用来推进度条，不进界面日志。"""
    return ("frame=" in line) or ("time=" in line and "speed=" in line)


def parse_progress_time(line):
    """从进度行取出已处理的秒数，取不到返回 None。"""
    m = re.search(r"time=(\d+):(\d+):(\d+\.?\d*)", line or "")
    if not m:
        return None
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))


class LogCollapser:
    """连续相同的日志行折叠成一条重复计数，避免刷屏。"""

    def __init__(self, emit):
        self._emit = emit
        self._last = None
        self._repeat = 0

    def push(self, text):
        if self._last is not None and text == self._last:
            self._repeat += 1
            return
        self.flush()
        self._emit(text)
        self._last = text

    def flush(self):
        if self._repeat > 0:
            self._emit(f"（上一行重复 {self._repeat} 次）")
            self._repeat = 0


def profile_key(info):
    v = info.get("video") or {}
    a = info.get("audio") or {}
    pix = v.get("pix_fmt") or ""
    if not isinstance(pix, str):
        pix = str(pix)
    return (
        (v.get("codec") or "").lower(),
        int(v.get("width") or 0),
        int(v.get("height") or 0),
        (a.get("codec") or "").lower(),
        int(a.get("sample_rate") or 0),
        int(a.get("channels") or 0),
        pix.lower(),
    )


def pick_majority(infos):
    """选出可智能对齐的多数派编码参数。对不齐则返回 None。"""
    if len(infos) < 2:
        return None, 0
    keys = [profile_key(info) for _, info in infos]
    audio_present = [bool(key[3]) for key in keys]
    if len(set(audio_present)) > 1:
        return None, 0
    key, count = Counter(keys).most_common(1)[0]
    # 对齐时只实现了 AAC 重编码，不能把它拼进 MP3 等其他音轨。
    if count >= 2 and key[0] in COPYABLE_VCODECS and key[3] in ("", "aac"):
        return key, count
    return None, 0


class FileSorter:
    """按文件名中的时间戳排序，回退到文件创建时间"""

    TIMESTAMP_PATTERNS = [
        r"(\d{4})(\d{2})(\d{2})[-_]?(\d{2})(\d{2})(\d{2})",
        r"(\d{4})[-_](\d{2})[-_](\d{2})[-_]?(\d{2})[-_](\d{2})[-_](\d{2})",
        r"(\d{4})(\d{2})(\d{2})",
        r"(\d{4})[-_](\d{2})[-_](\d{2})",
    ]

    @classmethod
    def extract_timestamp(cls, filepath):
        name = os.path.basename(filepath)
        for pattern in cls.TIMESTAMP_PATTERNS:
            # 录制-房间号-日期-时间：八位房间号可能吃掉下一段日期的前六位。
            # 零宽匹配允许从下一个数字段继续尝试。
            for match in re.finditer(r"(?<!\d)(?=" + pattern + ")", name):
                try:
                    return datetime(*map(int, match.groups()))
                except ValueError:
                    continue
        try:
            ts = os.path.getctime(filepath)
            return datetime.fromtimestamp(ts)
        except Exception:
            return datetime.min

    @classmethod
    def sort_files(cls, filepaths):
        return sorted(filepaths, key=cls.extract_timestamp)


class FFmpegWrapper:
    """封装 FFmpeg/FFprobe 调用"""

    def __init__(self, ffmpeg_path, ffprobe_path):
        self.ffmpeg = ffmpeg_path
        self.ffprobe = ffprobe_path

    def probe_is_cached(self, filepath):
        key = _probe_cache_key(filepath)
        if key is None:
            return False
        with _PROBE_LOCK:
            return key in _PROBE_CACHE

    def probe(self, filepath):
        if not self.ffprobe or not os.path.exists(self.ffprobe):
            return None
        key = _probe_cache_key(filepath)
        if key is not None:
            with _PROBE_LOCK:
                cached = _PROBE_CACHE.get(key)
            if cached is not None:
                return cached
        cmd = [
            self.ffprobe, "-v", "error",
            "-show_entries",
            "format=format_name,duration,bit_rate:"
            "stream=codec_name,codec_type,profile,level,pix_fmt,time_base,start_time,duration,extradata_hash,"
            "width,height,r_frame_rate,avg_frame_rate,sample_rate,channels,bit_rate",
            "-show_data_hash", "sha256",
            "-of", "json", filepath,
        ]
        try:
            result = subprocess.run(
                cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
                creationflags=NO_WINDOW,
            )
            if result.returncode == 0:
                data = json.loads(result.stdout)
                if key is not None:
                    with _PROBE_LOCK:
                        _PROBE_CACHE[key] = data
                        while len(_PROBE_CACHE) > _PROBE_CACHE_MAX:
                            _PROBE_CACHE.pop(next(iter(_PROBE_CACHE)))
                return data
        except Exception:
            logger.debug("ffprobe 失败: %s", filepath, exc_info=True)
        return None

    @staticmethod
    def parse_probe(info):
        if not info:
            return None
        fmt = info.get("format", {})
        streams = info.get("streams", [])
        v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
        a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
        duration = _number(fmt.get("duration"))
        present = v_stream is not None
        codec = (v_stream.get("codec_name") or "") if v_stream else ""
        if not isinstance(codec, str):
            codec = str(codec)
        width = _number((v_stream or {}).get("width"), int)
        height = _number((v_stream or {}).get("height"), int)
        # codec id 12 这类非标准 FLV：流在，但编码名为空、宽高为 0，ffmpeg 拷贝时会丢掉画面
        unreadable = present and (not codec.strip() or width == 0 or height == 0)
        return {
            "duration": duration,
            "bit_rate": _number(fmt.get("bit_rate"), int),
            "format": fmt.get("format_name", ""),
            "layout": tuple((s.get("codec_type"), s.get("time_base")) for s in streams),
            "video": {
                "duration": _number((v_stream or {}).get("duration")),
                "start": _timestamp((v_stream or {}).get("start_time")),
                "extradata_hash": (v_stream or {}).get("extradata_hash"),
                "present": present,
                "unreadable": unreadable,
                "codec": codec,
                "profile": v_stream.get("profile", "") if v_stream else "",
                "width": width,
                "height": height,
                "fps": v_stream.get("r_frame_rate", "") if v_stream else "",
                "avg_fps": parse_rate(v_stream.get("avg_frame_rate")) if v_stream else 0.0,
                "pix_fmt": v_stream.get("pix_fmt", "") if v_stream else "",
            },
            "audio": {
                "duration": _number((a_stream or {}).get("duration")),
                "start": _timestamp((a_stream or {}).get("start_time")),
                "codec": a_stream.get("codec_name", "") if a_stream else "",
                "sample_rate": _number((a_stream or {}).get("sample_rate"), int),
                "channels": _number((a_stream or {}).get("channels"), int),
                "bit_rate": _number((a_stream or {}).get("bit_rate"), int),
            },
        }

    def check_compatibility(self, filepaths):
        infos = []
        for f in filepaths:
            if QThread.currentThread().isInterruptionRequested():
                return False, "已取消", []
            info = self.parse_probe(self.probe(f))
            if info:
                infos.append((f, info))
            else:
                return False, f"无法探测文件: {os.path.basename(f)}", []
        if len(infos) < 2:
            return True, "", infos
        for filepath, info in infos:
            if not info["video"]["present"]:
                return False, f"未找到视频流: {os.path.basename(filepath)}", []
            if info["video"]["unreadable"]:
                return False, "有无法识别的视频流，开始时将检查封装", infos
        first_key = profile_key(infos[0][1])
        for filepath, info in infos[1:]:
            if profile_key(info) != first_key:
                return False, "文件编码参数不一致，需要重编码合并", infos
        if first_key[0] == "hevc" and len({info["video"]["extradata_hash"] for _, info in infos}) > 1:
            return False, "HEVC 解码参数不同，需要重编码合并", infos
        if self._needs_remux(infos):
            return True, "时间基或封装不同，将先无损对齐再合并", infos
        return True, "所有文件编码一致，可无损合并", infos

    @staticmethod
    def _needs_remux(infos):
        # concat demuxer 按流序号读取，直接沿用第一段的 time_base。
        return len({(info.get("format"), info.get("layout")) for _, info in infos}) > 1

    def find_unreadable_video(self, infos):
        """视频流存在但 ffmpeg 读不出编码或分辨率的文件。"""
        bad = []
        for item in infos or []:
            try:
                path, info = item
            except (TypeError, ValueError):
                continue
            video = (info or {}).get("video") or {}
            if video.get("unreadable"):
                bad.append(path)
        return bad

    def _write_concat_list(self, filepaths):
        list_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".txt", delete=False, encoding="utf-8"
        )
        try:
            with list_file:
                for f in filepaths:
                    safe = escape_concat_path(os.path.abspath(f))
                    list_file.write(f"file '{safe}'\n")
        except Exception:
            os.unlink(list_file.name)
            raise
        return list_file.name

    def _concat_copy_cmd(self, filepaths, output, vcodec=None):
        list_file = self._write_concat_list(filepaths)
        cmd = [
            self.ffmpeg, "-y", "-f", "concat", "-safe", "0",
            "-i", list_file, "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy",
        ]
        cmd.extend(mux_args(vcodec, output))
        cmd.append(output)
        return cmd, list_file

    def _transcode_to_profile_cmd(self, input_path, output_path, info, majority,
                                  use_nvenc, speed, audio_bitrate):
        maj_codec, maj_w, maj_h, maj_acodec, maj_ar, maj_ch, maj_pix = majority
        v = info["video"]
        a = info["audio"]
        file_pix = v.get("pix_fmt") or ""
        if not isinstance(file_pix, str):
            file_pix = str(file_pix)
        file_pix = file_pix.lower()
        need_v = (
            (v.get("codec") or "").lower() != maj_codec
            or int(v.get("width") or 0) != maj_w
            or int(v.get("height") or 0) != maj_h
            or file_pix != maj_pix
        )
        need_a = (
            (a.get("codec") or "").lower() != maj_acodec
            or int(a.get("sample_rate") or 0) != maj_ar
            or int(a.get("channels") or 0) != maj_ch
        )
        same_size = (
            int(v.get("width") or 0) == maj_w
            and int(v.get("height") or 0) == maj_h
        )
        # 多数派是 10 bit H.264 时 h264_nvenc 编不出来，这一段改用 libx264
        step_nvenc = use_nvenc and not nvenc_needs_8bit(
            resolve_encoder(maj_codec, use_nvenc), maj_pix)
        # cuda 帧不能再套 -pix_fmt；像素格式不同时必须回到系统内存
        keep_on_gpu = step_nvenc and need_v and same_size and file_pix == maj_pix
        cmd = [self.ffmpeg, "-y"]
        if need_v:
            cmd.extend(hwaccel_prefix(
                step_nvenc, keep_on_gpu=keep_on_gpu, vcodec=v.get("codec")))
        cmd.extend(["-i", input_path, "-map", "0:v:0"])
        if maj_acodec:
            cmd.extend(["-map", "0:a:0"])
        if need_v and (int(v.get("width") or 0) != maj_w or int(v.get("height") or 0) != maj_h):
            cmd.extend([
                "-vf",
                f"scale={maj_w}:{maj_h}:force_original_aspect_ratio=decrease,"
                f"pad={maj_w}:{maj_h}:(ow-iw)/2:(oh-ih)/2,setsar=1",
            ])
        if need_v:
            cmd.extend(["-fps_mode", "vfr"])
            cmd.extend(video_encode_args(maj_codec, step_nvenc, speed))
            if file_pix != maj_pix and maj_pix:
                cmd.extend(["-pix_fmt", maj_pix])
        else:
            cmd.extend(["-c:v", "copy"])
        cmd.extend(hevc_mp4_tag_args(maj_codec, output_path))
        if output_path.lower().endswith(".mp4"):
            cmd.extend(["-video_track_timescale", "90000"])
        if maj_acodec:
            if need_a:
                cmd.extend(["-c:a", "aac", "-b:a", f"{int(audio_bitrate)}k"])
                if maj_ar:
                    cmd.extend(["-ar", str(maj_ar)])
                if maj_ch:
                    cmd.extend(["-ac", str(maj_ch)])
            else:
                cmd.extend(["-c:a", "copy"])
        cmd.append(output_path)
        return cmd

    def _concat_filter_cmd(self, filepaths, infos, output, codec, use_nvenc,
                           speed, audio_bitrate):
        """编码不一致时用 concat 滤镜重编码（concat demuxer 要求源流编码相同）。"""
        cmd = [self.ffmpeg, "-y"]
        for f, (_, info) in zip(filepaths, infos):
            cmd.extend(hwaccel_prefix(
                use_nvenc, keep_on_gpu=False, vcodec=info["video"].get("codec")))
            cmd.extend(["-i", f])
        n = len(filepaths)
        tw = max(info["video"]["width"] for _, info in infos) or 1920
        th = max(info["video"]["height"] for _, info in infos) or 1080
        tw += tw % 2
        th += th % 2
        has_audio = any(info["audio"].get("codec") for _, info in infos)
        parts = []
        maps = []
        for i, (_, info) in enumerate(infos):
            # 使用同一时间原点。音频先到时保持原声，用首帧填补视频起点；
            # 视频先到时在音频开头补相应数量的静音样本。
            audio = info["audio"]
            offset = (audio.get("start", 0) - info["video"].get("start", 0)
                      if audio.get("codec") else 0)
            if abs(offset) > max(10, info.get("duration", 0)):
                raise ValueError(f"第 {i+1} 段音视频起点异常，请检查时间戳")
            pad = f"tpad=start_duration={-offset:.6f}:start_mode=clone," if offset < 0 else ""
            parts.append(
                f"[{i}:v:0]setpts=PTS-STARTPTS,{pad}scale={tw}:{th}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
                f"pad={tw}:{th}:(ow-iw)/2:(oh-ih)/2,setsar=1[v{i}]"
            )
            maps.append(f"[v{i}]")
            if has_audio:
                if info["audio"].get("codec"):
                    delay = f",adelay={round(offset * 1000)}:all=1" if offset > 0 else ""
                    parts.append(f"[{i}:a:0]asetpts=PTS-STARTPTS,"
                                 f"aresample=48000:async=1:first_pts=0{delay}[a{i}]")
                else:
                    if not info["duration"]:
                        raise ValueError("缺少音轨的片段时长未知，无法补静音")
                    parts.append(f"anullsrc=r=48000:cl=stereo:d={info['duration']}[a{i}]")
                maps.append(f"[a{i}]")
        out_labels = "[v][a]" if has_audio else "[v]"
        parts.append("".join(maps) + f"concat=n={n}:v=1:a={int(has_audio)}{out_labels}")
        cmd.extend(["-filter_complex", ";".join(parts), "-map", "[v]", "-fps_mode", "vfr"])
        if has_audio:
            cmd.extend(["-map", "[a]"])
        cmd.extend(video_encode_args(codec, use_nvenc, speed))
        encoder = resolve_encoder(codec, use_nvenc)
        if any(h264_output_needs_8bit(encoder, info["video"].get("pix_fmt")) for _, info in infos):
            cmd.extend(["-pix_fmt", H264_NVENC_PIX_FMT])
        if has_audio:
            cmd.extend(["-c:a", "aac", "-b:a", f"{int(audio_bitrate)}k"])
        cmd.extend(mux_args(codec, output))
        cmd.append(output)
        return cmd

    def build_merge_plan(self, filepaths, output, infos, re_encode=False,
                         codec="hevc_nvenc", use_nvenc=True, audio_bitrate=128,
                         speed="balanced", allow_fallback=False):
        """先统一流布局和时间基，再将可复制的片段无损拼接。"""
        if len(filepaths) < 2 or list(filepaths) != [p for p, _ in infos]:
            raise ValueError("文件列表与探测结果不匹配")
        if any(same_file(path, output) for path in filepaths):
            raise ValueError("输出文件不能与任一源文件相同")
        keys = {profile_key(info) for _, info in infos}
        if any(not k[0] or not k[1] or not k[2] for k in keys):
            raise ValueError("输入缺少可读视频流")
        first = profile_key(infos[0][1])
        hevc_changes = first[0] == "hevc" and len({
            info["video"].get("extradata_hash") for _, info in infos
        }) > 1
        if not re_encode and (len(keys) > 1 or hevc_changes):
            raise ValueError("编码参数不一致，请启用重编码合并")

        total = sum(info["duration"] for _, info in infos)
        majority, _ = pick_majority(infos) if re_encode else (first, len(infos))
        # 只有音频不同且都有音轨时保留视频码流，统一到 AAC。
        if (not majority and first[0] == "h264" and all(k[3] for k in keys)
                and len({(k[:3], k[6]) for k in keys}) == 1):
            majority = next((key for _, meta in infos if (key := profile_key(meta))[3] == "aac"), None)
            if not majority:
                majority = (*first[:3], "aac", 48000, max(k[5] for k in keys), first[6])
        # HEVC 的不同参数集不能依赖 MP4 concat 自动插入。
        if re_encode and majority and majority[0] == "hevc" and (hevc_changes or len(keys) > 1):
            majority = None
        steps = []
        cleanup = []
        if not majority:
            cmd = self._concat_filter_cmd(
                filepaths, infos, output, codec, use_nvenc, speed, audio_bitrate)
            steps.append(dict(cmd=cmd, duration=total, label="重编码合并", weight=max(total, 0.1)))
        else:
            align = len(keys) > 1 or self._needs_remux(infos)
            concat_inputs = list(filepaths)
            work_dir = None
            try:
                if align:
                    # 即使只转码一段，也要让其余片段使用相同的封装、流序与时间基。
                    # MP4 视频固定 90 kHz，AAC 跟随采样率。其他编码使用 MKV。
                    ext = (".mp4" if majority[0] in COPYABLE_VCODECS and
                           majority[3] in ("", "aac") else ".mkv")
                    out_dir = os.path.dirname(os.path.abspath(output))
                    os.makedirs(out_dir, exist_ok=True)
                    work_dir = tempfile.mkdtemp(prefix=".mediakit_merge_", dir=out_dir)
                    cleanup.append(work_dir)
                    for i, (path, info) in enumerate(infos):
                        part = os.path.join(work_dir, f"part_{i:03d}{ext}")
                        copy = profile_key(info) == majority
                        cmd = self._transcode_to_profile_cmd(
                            path, part, info, majority, use_nvenc, speed, audio_bitrate)
                        label = "无损对齐" if copy else "转码对齐"
                        steps.append(dict(cmd=cmd, duration=info["duration"],
                                          label=f"{label} {os.path.basename(path)}",
                                          weight=max(info["duration"] * (0.01 if copy else 1), 0.1)))
                        concat_inputs[i] = part
                cmd, list_file = self._concat_copy_cmd(concat_inputs, output, majority[0])
            except Exception:
                if work_dir:
                    shutil.rmtree(work_dir, ignore_errors=True)
                raise
            cleanup.append(list_file)
            steps.append(dict(cmd=cmd, duration=total, label="无损拼接",
                              weight=max(1.0, total * 0.02)))
        steps[-1]["validation"] = {
            "ffprobe": self.ffprobe,
            "expected": total if all(info["duration"] for _, info in infos) else 0,
            "has_audio": any(key[3] for key in keys),
            "segments": len(infos),
        }
        # 核对片头、片尾和接缝附近，超长列表均匀抽取八处接缝。
        ends = []
        elapsed = 0.0
        for _, info in infos[:-1]:
            elapsed += info["duration"]
            ends.append(elapsed)
        if len(ends) > 8:
            ends = [ends[round(i * (len(ends) - 1) / 7)] for i in range(8)]
        steps[-1]["decode_points"] = sorted({0.0, max(0, total - 3),
                                             *(max(0, t - 1.5) for t in ends)})
        if (majority and len(steps) > 1 and majority[3] == "aac"
                and all(path.lower().endswith(".mp4") for path in concat_inputs)):
            steps[-1]["edges"] = list(zip(concat_inputs, (x["duration"] for _, x in infos)))
        if majority and (re_encode or allow_fallback):
            # 只在用户允许、且快速路径因媒体兼容性失败时，执行一次独立滤镜合并。
            steps[-1]["filter_retry"] = lambda: self._concat_filter_cmd(
                filepaths, infos, output, codec, use_nvenc, speed, audio_bitrate)
        return {"steps": steps, "cleanup": cleanup, "total_duration": total}

    def build_compress_command(self, input_path, output, target_size_mb, duration,
                                codec="hevc_nvenc", use_nvenc=True, audio_bitrate=128,
                                output_format="mp4", audio_info=None, speed="balanced",
                                video_info=None):
        plan = plan_compress_budget(
            target_size_mb, duration, audio_info, audio_bitrate, video_info, use_nvenc,
        )
        vcodec = (video_info or {}).get("codec")
        # 10 bit 源输出 H.264：转成 8 bit。NVENC 时帧先回到系统内存再转换
        to_8bit = h264_output_needs_8bit(
            resolve_encoder(codec, use_nvenc), (video_info or {}).get("pix_fmt"))
        cmd = [self.ffmpeg, "-y"]
        prefix = hwaccel_prefix(use_nvenc, keep_on_gpu=not to_8bit, vcodec=vcodec)
        cmd.extend(prefix)
        # 编码端一堵住，默认的 CUDA 帧池会耗尽，整条流水线停在某个百分比。
        if prefix:
            cmd.extend(["-extra_hw_frames", "16"])
        cmd.extend(["-i", input_path, "-fps_mode", "passthrough"])
        cmd.extend(video_encode_args(codec, use_nvenc, speed))
        cmd.extend([
            "-b:v", f"{plan['video_bitrate']}k",
            "-maxrate", f"{plan['maxrate_k']}k",
            "-bufsize", f"{plan['bufsize_k']}k",
        ])
        if to_8bit:
            cmd.extend(["-pix_fmt", H264_NVENC_PIX_FMT])
        audio_codec = ((audio_info or {}).get("codec") or "").lower()
        cmd.extend(audio_encode_args(
            audio_info,
            plan["audio_bitrate"] or audio_bitrate,
            force_reencode=bool(audio_codec) and not plan["audio_copy"],
        ))
        cmd.extend(mux_args(codec, output))
        cmd.append(output)
        return cmd, {
            "video_bitrate": plan["video_bitrate"],
            "audio_bitrate": plan["audio_bitrate"],
            "total_bitrate": plan["total_bitrate"],
            "estimated_size_mb": target_size_mb,
            "audio_copy": plan["audio_copy"],
            "note": plan["note"],
            "needs_confirm": plan["needs_confirm"],
        }

    def has_nvenc_encoder(self):
        """构建是否带了 hevc_nvenc。不代表这台电脑真能用。"""
        if not self.ffmpeg or not os.path.exists(self.ffmpeg):
            return False
        try:
            result = subprocess.run(
                [self.ffmpeg, "-encoders"],
                capture_output=True, text=True, timeout=10,
                creationflags=NO_WINDOW,
            )
            return "hevc_nvenc" in result.stdout
        except Exception:
            return False

    def check_nvenc(self):
        return self.has_nvenc_encoder()

    def probe_nvenc_runtime(self, encoder="hevc_nvenc"):
        """试编一帧。MEDIAKIT_DISABLE_NVENC=1 时直接视为不可用，且不写入缓存。"""
        if os.environ.get("MEDIAKIT_DISABLE_NVENC") == "1":
            return False
        ffmpeg_key = os.path.abspath(self.ffmpeg) if self.ffmpeg else ""
        key = (ffmpeg_key, encoder)
        if key in _NVENC_RUNTIME_CACHE:
            return _NVENC_RUNTIME_CACHE[key]
        ok = False
        if self.ffmpeg and os.path.exists(self.ffmpeg):
            cmd = [
                self.ffmpeg, "-nostdin", "-hide_banner", "-v", "error",
                "-f", "lavfi", "-i", "color=c=black:s=320x240:r=1:d=1",
                "-frames:v", "1", "-c:v", encoder, "-f", "null", "-",
            ]
            try:
                result = subprocess.run(
                    cmd, capture_output=True, text=True, timeout=15,
                    creationflags=NO_WINDOW,
                )
                ok = result.returncode == 0
            except Exception:
                ok = False
        _NVENC_RUNTIME_CACHE[key] = ok
        return ok

    @staticmethod
    def format_duration(seconds):
        h = int(seconds // 3600)
        m = int((seconds % 3600) // 60)
        s = int(seconds % 60)
        if h > 0:
            return f"{h}:{m:02d}:{s:02d}"
        return f"{m}:{s:02d}"

    @staticmethod
    def format_size(size_bytes):
        if size_bytes >= 1024 ** 3:
            return f"{size_bytes / 1024**3:.2f} GB"
        return f"{size_bytes / 1024**2:.1f} MB"


class CompatCheckWorker(QThread):
    """后台检查合并文件是否同一套编码。过期结果由序号丢弃。"""

    result_ready = Signal(int, bool, str, object)

    def __init__(self, wrapper, filepaths, seq):
        super().__init__()
        self.wrapper = wrapper
        self.filepaths = list(filepaths)
        self.seq = int(seq)

    def cancel(self):
        self.requestInterruption()

    def run(self):
        try:
            ok, msg, infos = self.wrapper.check_compatibility(self.filepaths)
        except Exception as exc:
            ok, msg, infos = False, f"检测失败，{exc}", []
        if self.isInterruptionRequested():
            ok, msg, infos = False, "已取消", []
        self.result_ready.emit(self.seq, bool(ok), msg or "", infos)


class NvencProbeWorker(QThread):
    """后台探测 NVENC，避免设置页卡住界面。"""

    result_ready = Signal(str, str)

    def __init__(self, ffmpeg_path, ffprobe_path):
        super().__init__()
        self.ffmpeg_path = ffmpeg_path
        self.ffprobe_path = ffprobe_path

    def run(self):
        text, name = nvenc_status(FFmpegWrapper(self.ffmpeg_path, self.ffprobe_path))
        self.result_ready.emit(text, name)


def validate_media_output(path, ffprobe, expected, has_audio, segments):
    """发布前独立校验，关闭诊断日志也不能绕过。"""
    ff = FFmpegWrapper("", ffprobe)
    info = ff.parse_probe(ff.probe(path))
    if not info or not info["video"]["present"] or info["video"]["unreadable"]:
        raise ValueError("输出缺少可读视频流")
    if has_audio and not info["audio"]["codec"]:
        raise ValueError("输出缺少音轨")
    if expected:
        # 允许封装舍入、AAC 延迟和片段接缝的少量偏差。
        tolerance = max(0.75, 0.15 * segments, min(5, expected * 0.002))
        for name, duration in (("文件", info["duration"]), ("视频", info["video"]["duration"]),
                               ("音频", info["audio"]["duration"])):
            if duration and abs(duration - expected) > tolerance:
                raise ValueError(f"输出{name}时长异常，预计 {expected:.2f} 秒，"
                                 f"实际 {duration:.2f} 秒。请检查源文件时间戳。")
        if not info["duration"] and not info["video"]["duration"]:
            raise ValueError("无法确认输出时长")
    return info["duration"]


_DTS_WARNING = re.compile(r"non[- ]?monoton(?:ic|ous).*?dts", re.I)


def _edge_times(probe, path, duration):
    """只读中间 MP4 首尾包，单位为秒。片段起点以 concat 采用的容器起点为准。"""
    entries = "format=start_time,duration:packet=stream_index,pts_time,dts_time,duration_time"
    cmd = [probe, "-v", "error", "-read_intervals",
           f"%+#128,{max(0, duration - 3):.6f}%+#2048",
           "-show_entries", entries, "-of", "json", path]
    proc = subprocess.run(cmd, capture_output=True, creationflags=NO_WINDOW, timeout=10, check=True)
    data = json.loads(proc.stdout)
    start = float(data["format"]["start_time"])
    length = float(data["format"]["duration"])
    video = [pkt for pkt in data["packets"] if pkt["stream_index"] == 0]
    audio = [pkt for pkt in data["packets"] if pkt["stream_index"] == 1]
    pts = [float(pkt["pts_time"]) - start for pkt in video]
    dts = [float(pkt["dts_time"]) - start for pkt in video]
    samples = [float(pkt["dts_time"]) - start for pkt in audio]
    end = max(samples) + float(audio[-1]["duration_time"])
    # 超长 GOP 或异常时间线可能没读到结尾，此时使用 FFmpeg 默认时长。
    if not all(math.isfinite(v) and abs(v - length) < .5 for v in (end, max(pts), max(dts))):
        raise ValueError("无法确定完整的片段边界")
    return min(samples), end, min(pts), max(pts), min(dts), max(dts), length


def _align_joins(step, cancelled):
    """消除容器尾部填充音频间隙，同时给 B 帧重排保留必要空间。"""
    edges = []
    for path, duration in step["edges"]:
        if cancelled():
            raise RuntimeError("已取消")
        try:
            edges.append(_edge_times(step["validation"]["ffprobe"], path, duration))
        except (OSError, ValueError, KeyError, IndexError, TypeError, subprocess.SubprocessError):
            return []
    changes = []
    rows = []
    for i, (path, _) in enumerate(step["edges"]):
        rows.append(f"file '{escape_concat_path(os.path.abspath(path))}'\n")
        if i+1 == len(edges):
            break
        prev, nxt = edges[i], edges[i+1]
        # 严格递增，至少保留一毫秒视频间隔，音轨绝不重叠。
        span = max(prev[1] - nxt[0], prev[3] - nxt[2] + .001, prev[5] - nxt[4] + .001)
        if 0 < span <= prev[6] and .001 < prev[6] - span < .5:
            rows.append(f"duration {span:.6f}\n")
            changes.append((i+1, prev[6] - span))
    if changes:
        cmd = step["cmd"]
        with open(cmd[cmd.index("-i")+1], "w", encoding="utf-8", newline="\n") as handle:
            handle.writelines(rows)
    return changes


class MediaMismatch(RuntimeError):
    """允许用独立解码的滤镜路径重试的时间线或封装问题。"""


_HW_ERROR = re.compile(
    r"cannot (?:load (?:nv|cu)|init (?:cuda|encoder))|no (?:nvenc|capable|cuda)|"
    r"(?:nvenc|cuda|cuvid|nvencapi).*?(?:error|failed|unsupported|not supported|unavailable)|"
    r"openencodesessionex failed|driver does not support|device setup failed|"
    r"failed setup for format cuda|unknown encoder .(?:hevc|h264)_nvenc|"
    r"no device available for decoder|initializeencoder failed", re.I)
_MEDIA_ERROR = re.compile(
    r"时间戳持续倒退|invalid dts|non[- ]monoton|invalid nal unit|"
    r"codec .* not currently supported in container|could not find tag for codec|"
    r"dimensions not set|error parsing aac|invalid data found when processing input", re.I)
_IO_ERROR = re.compile(r"no space left|permission denied|access is denied|disk full|"
                       r"input/output error|no such file|read-only file system", re.I)
_PROGRESS_KEYS = re.compile(
    r"^(?:frame|fps|stream_\d+_\d+_q|bitrate|total_size|out_time(?:_us|_ms)?|"
    r"dup_frames|drop_frames|speed|progress)=(.*)$")


def software_command(cmd):
    """保留滤镜、流选择、码率与容器参数，移除所有输入的 CUDA 选项。"""
    if not any(v in cmd for v in ("h264_nvenc", "hevc_nvenc")):
        return None
    presets = {value: SOFT_PRESETS[key] for key, value in NVENC_PRESETS.items()}
    result = []
    it = iter(cmd)
    for arg in it:
        if arg in ("-hwaccel", "-hwaccel_output_format", "-extra_hw_frames", "-tune", "-rc"):
            next(it)
        elif arg == "-preset":
            preset = next(it)
            result.extend([arg, presets.get(preset, preset)])
        elif arg == "-c:v":
            result.extend([arg, resolve_encoder(next(it), False)])
        else:
            result.append(arg)
    return result


class FFmpegWorker(QThread):
    """在后台线程运行 FFmpeg，支持单命令或多步骤任务。"""

    progress = Signal(int)
    # 当前步骤、实时倍速、预计剩余秒数，负值表示估算中。
    metrics = Signal(str, float, float)
    log = Signal(str)
    finished_signal = Signal(bool, str)

    def __init__(self, cmd=None, duration=0, temp_file=None, steps=None,
                 cleanup=None, outputs=None):
        super().__init__()
        if steps:
            self.steps = steps
        else:
            self.steps = [{
                "cmd": cmd or [],
                "duration": duration,
                "label": "",
                "weight": max(duration or 0, 0.1),
            }]
        self.cleanup = list(cleanup or [])
        if temp_file:
            self.cleanup.append(temp_file)
        self.outputs = [p for p in (outputs or []) if p]
        self._last_pct = -1
        self._base_pct = 0
        self._cancelled = False
        self._process = None
        # 诊断日志：由调用方（合并页签）开启，None 表示不记录
        self.debug_ffmpeg = None
        self.debug_ffprobe = None
        self.debug_output = None
        self.debug_decode_test = True
        self.output_duration = 0

    def _debug_post_check(self, staged):
        """全部步骤成功后：记录中间文件与输出文件的流信息，并做解码测试。"""
        if not self.debug_ffmpeg:
            return
        debug_log.section("合并完成后检查")
        for step in self.steps:
            for p in debug_log.read_concat_list(step.get("cmd") or []):
                if os.path.basename(p).startswith("part_"):
                    debug_log.log_probe(self.debug_ffprobe, p, "中间转码文件")
        if self.debug_output:
            debug_log.log_probe(self.debug_ffprobe, staged or self.debug_output, "最终输出")

    def _check_samples(self, step, path):
        """正式发布前抽查，独立于诊断日志开关，支持立即取消。"""
        points = step["decode_points"]
        for i, start in enumerate(points, 1):
            if self._cancelled:
                raise RuntimeError("已取消")
            self.metrics.emit(f"音画解码抽查  {i}/{len(points)}", 0, -1)
            cmd = [step["cmd"][0], "-nostdin", "-v", "error", "-xerror", "-ss",
                   f"{start:.6f}", "-i", path, "-t", "3", "-map", "0:v:0", "-map",
                   "0:a:0?", "-fps_mode", "passthrough", "-f", "null", "-"]
            with subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.PIPE, creationflags=NO_WINDOW) as proc:
                self._process = proc
                try:
                    if self._cancelled:
                        proc.kill()
                    _, err = proc.communicate(timeout=60)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.communicate()
                    raise RuntimeError(f"{start:.1f} 秒处的解码抽查超时")
                finally:
                    self._process = None
            if self._cancelled:
                raise RuntimeError("已取消")
            self.log.emit(f"解码抽查 {start:.3f}s，返回码 {proc.returncode}")
            if self.debug_ffmpeg:
                debug_log.write(f"解码抽查 {start:.3f}s，返回码 {proc.returncode}")
            if proc.returncode:
                detail = err.decode("utf-8", "replace")[-400:].strip()
                error = f"成片在 {start:.1f} 秒附近解码失败。{detail}"
                if _IO_ERROR.search(detail):
                    raise RuntimeError(error)
                raise MediaMismatch(error)

    def cancel(self):
        self._cancelled = True
        if self._process is not None:
            try:
                self._process.kill()
            except Exception:
                logger.debug("结束 ffmpeg 进程失败", exc_info=True)

    def _report_progress(self, fraction):
        # 失败重试只使用剩余进度区间，避免回退；验证之前保留最后几个百分点。
        limit = 94 if self.steps[-1].get("filter_retry") else 99
        scale = 94 if limit == 94 else 100
        pct = min(self._base_pct + int(fraction * (scale - self._base_pct)), limit)
        if pct > self._last_pct:
            self._last_pct = pct
            self.progress.emit(pct)

    def run(self):
        success, msg = self.execute()
        self.finished_signal.emit(success, msg)

    def execute(self):
        """由本线程或批量水印线程同步调用，结果信号在文件清理后发送。"""
        success = False
        try:
            output = self.outputs[0] if self.outputs else None
            last = self.steps[-1]
            if output and (len(self.outputs) != 1 or last["cmd"][-1] != output):
                raise ValueError("任务的最终输出路径不匹配")
            with staged_output(output) if output else nullcontext() as staged:
                if self.debug_ffmpeg:
                    debug_log.log_environment(self.debug_ffmpeg, self.debug_ffprobe)
                try:
                    self._execute(staged)
                except MediaMismatch as exc:
                    retry = last.get("filter_retry")
                    if self._cancelled or not retry:
                        raise
                    self.log.emit(f"快速合并未通过检查，改用完整重编码。{exc}")
                    self._base_pct = max(0, self._last_pct)
                    self.steps = [dict(last, cmd=retry(), label="完整重编码", weight=1, edges=None,
                                       filter_retry=None)]
                    self._execute(staged)
                if self._cancelled:
                    raise RuntimeError("已取消")
            success, msg = True, "完成"
        except Exception as exc:
            msg = "已取消" if self._cancelled else str(exc)
            if self.debug_ffmpeg:
                debug_log.write(f"任务中止: {msg}")
        finally:
            self._cleanup()
        if success:
            self.progress.emit(100)
        return success, msg

    def _execute(self, staged):
        total_weight = sum(max(step.get("weight") or 0, 0.1) for step in self.steps)
        done_weight = 0.0
        n = len(self.steps)
        for i, step in enumerate(self.steps):
            if self._cancelled:
                raise RuntimeError("已取消")
            if i == n - 1 and staged:
                step = dict(step, cmd=[*step["cmd"][:-1], staged])
            label = step.get("label")
            self._stage = (f"{i + 1}/{n}  " if n > 1 else "") + (label or "正在处理视频")
            self.metrics.emit(self._stage, 0, -1)
            if label:
                self.log.emit(f"[{i + 1}/{n}] {label}")
            if step.get("edges"):
                self.metrics.emit("检查片段接缝", 0, -1)
                for idx, delta in _align_joins(step, lambda: self._cancelled):
                    self.log.emit(f"第 {idx} 处接缝减少 {delta * 1000:.1f} 毫秒封装空隙")
                self.metrics.emit(self._stage, 0, -1)
            if step.get("copy_source"):
                self._copy_file(step["copy_source"], staged)
            else:
                cmd = step["cmd"]
                if "-c:v" in cmd and cmd[cmd.index("-c:v")+1] in ("h264_nvenc", "hevc_nvenc"):
                    encoder = cmd[cmd.index("-c:v")+1]
                    if not FFmpegWrapper(cmd[0], "").probe_nvenc_runtime(encoder):
                        self.log.emit(NVENC_FALLBACK_NOTE)
                        step = dict(step, cmd=software_command(cmd))
                if self._cancelled:
                    raise RuntimeError("已取消")
                ok, msg = self._run_one(step, done_weight, total_weight)
                if not ok and not self._cancelled and _HW_ERROR.search(msg) and not _IO_ERROR.search(msg):
                    soft = software_command(step["cmd"])
                    if soft:
                        self._stage = "硬件不可用，切换软件编码"
                        self.log.emit(self._stage + "，将重试当前步骤一次")
                        self.metrics.emit(self._stage, 0, -1)
                        ok, msg = self._run_one(dict(step, cmd=soft), done_weight, total_weight)
                if self._cancelled:
                    raise RuntimeError("已取消")
                if not ok:
                    if _MEDIA_ERROR.search(msg) and not _IO_ERROR.search(msg):
                        raise MediaMismatch(msg)
                    raise RuntimeError(msg)
            done_weight += max(step.get("weight") or 0, 0.1)
            if step.get("validation"):
                self.log.emit("正在校验输出的音视频流和时长…")
                self.metrics.emit("正在验证音视频流与时长", 0, -1)
                try:
                    duration = validate_media_output(step["cmd"][-1], **step["validation"])
                except ValueError as exc:
                    raise MediaMismatch(str(exc)) from exc
                if self.debug_decode_test and self.debug_output and step.get("decode_points"):
                    self._check_samples(step, step["cmd"][-1])
                self.output_duration = duration
                self.log.emit(f"校验通过，输出时长 {duration:.3f} 秒")
            self._report_progress(done_weight / total_weight)
        if self.debug_ffmpeg and not self._cancelled:
            if self._last_pct < 99:
                self._last_pct = 99
                self.progress.emit(99)
            self.metrics.emit("整理诊断信息", 0, -1)
            try:
                self._debug_post_check(staged)
            except Exception as exc:
                debug_log.write(f"后检查异常: {exc}")

    def _copy_file(self, source, target):
        size = max(os.path.getsize(source), 1)
        with open(source, "rb") as src, open(target, "wb") as dst:
            while chunk := src.read(4 << 20):
                if self._cancelled:
                    raise RuntimeError("已取消")
                dst.write(chunk)
                self._report_progress(dst.tell() / size)
        shutil.copystat(source, target)

    def _run_one(self, step, done_weight, total_weight):
        cmd = step.get("cmd") or []
        run_cmd = command_for_popen(cmd)
        if run_cmd and os.path.basename(run_cmd[0]).lower().startswith("ffmpeg"):
            run_cmd[2:2] = ["-nostats", "-progress", "pipe:2", "-stats_period", "0.5"]
        duration = float(step.get("duration") or 0)
        weight = max(step.get("weight") or 0, 0.1)
        self.log.emit("命令: " + " ".join(f'"{c}"' if " " in c else c for c in cmd))
        if self.debug_ffmpeg:
            debug_log.write("--- 执行命令: " + " ".join(f'"{c}"' if " " in c else c for c in cmd))
        last_progress = ""
        dts_count = 0
        dts_limit = max(64, 4 * step.get("validation", {}).get("segments", 1))
        ui_log = LogCollapser(self.log.emit)
        errors = []
        speed, t = 0.0, 0.0
        started = time.monotonic()
        last_message = started
        last_position = 0.0

        process = subprocess.Popen(
            run_cmd,
            stderr=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=NO_WINDOW,
        )
        self._process = process
        try:
            if self._cancelled:
                process.kill()
            for line in process.stderr:
                if self._cancelled:
                    process.kill()
                    return False, "已取消"
                line = line.strip()
                if not line:
                    continue
                # DTS 日志中的数字逐包变化，普通的逐行去重无法拦住刷屏。
                if _PROGRESS_KEYS.fullmatch(line) and not ("time=" in line and "speed=" in line):
                    key, _, value = line.partition("=")
                    if key == "out_time_us":
                        t = max(0.0, _number(value) / 1_000_000)
                    elif key == "speed":
                        speed = max(0.0, _number(value.rstrip("x")))
                    elif key == "progress":
                        now = time.monotonic()
                        if t > last_position:
                            last_position, last_message = t, now
                        fraction = min(1.0, t / duration) if duration > 0 else 0
                        overall = (done_weight + fraction * weight) / total_weight
                        self._report_progress(overall)
                        eta = -1.0
                        if speed and fraction and now - started >= 1 and now - last_message < 3:
                            eta = (duration - t) / speed + (total_weight - done_weight - weight) * (
                                now - started) / (weight * fraction)
                        self.metrics.emit(self._stage, speed, max(-1.0, eta))
                        last_progress = f"time={t:.3f}s speed={speed:.2f}x"
                    continue
                if _DTS_WARNING.search(line):
                    dts_count += 1
                    if dts_count >= dts_limit:
                        process.kill()
                        return False, "时间戳持续倒退，已中止以避免输出损坏。请检查源文件。"
                    if dts_count > 1:
                        continue
                # 进度行只推动进度条。诊断日志仍只保留最后一条。
                is_progress = is_progress_line(line)
                if not is_progress:
                    ui_log.push(line)
                    errors.append(line[:400])
                    del errors[:-14]
                if self.debug_ffmpeg:
                    if line.startswith("frame=") or ("time=" in line and "speed=" in line):
                        last_progress = line
                    else:
                        debug_log.write("  ffmpeg> " + line)
                if "time=" in line:
                    t = parse_progress_time(line)
                    if t is not None and duration > 0 and total_weight > 0:
                        frac = min(t / duration, 1.0)
                        self._report_progress((done_weight + frac * weight) / total_weight)
            process.wait()
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()
            process.stderr.close()
            self._process = None
            if dts_count:
                summary = f"检测到 {dts_count} 条时间戳倒退警告，已合并显示"
                self.log.emit(summary)
                if self.debug_ffmpeg:
                    debug_log.write(summary)
            ui_log.flush()
            if self.debug_ffmpeg:
                debug_log.flush()
        if self.debug_ffmpeg:
            if last_progress:
                debug_log.write("  ffmpeg> (最后进度) " + last_progress)
            debug_log.write(f"--- 返回码: {process.returncode}")
        if process.returncode == 0:
            return True, "完成"
        reason = "\n".join(errors)
        return False, f"FFmpeg 返回码: {process.returncode}\n{reason}"

    def _cleanup(self):
        for path in self.cleanup:
            try:
                if not path:
                    continue
                if os.path.isdir(path):
                    shutil.rmtree(path, ignore_errors=True)
                elif os.path.exists(path):
                    os.unlink(path)
            except Exception:
                logger.debug("清理临时文件失败", exc_info=True)


class FlvFixWorker(QThread):
    """把旧式 HEVC FLV 改写成标准增强版 FLV，不重新编码。"""

    progress = Signal(int)
    log = Signal(str)
    finished_signal = Signal(bool, str, list)

    def __init__(self, filepaths, temp_dir):
        super().__init__()
        self.filepaths = list(filepaths)
        self.temp_dir = temp_dir
        self._cancelled = False
        self._made = []

    def cancel(self):
        self._cancelled = True

    def _discard_made(self):
        for path in self._made:
            try:
                if path and os.path.isfile(path):
                    os.remove(path)
            except OSError:
                pass
        self._made = []

    def run(self):
        outputs = []
        try:
            sizes = [os.path.getsize(p) for p in self.filepaths]
            total = sum(sizes) or 1
            done = 0
            for index, src in enumerate(self.filepaths):
                if self._cancelled:
                    self._discard_made()
                    self.finished_signal.emit(False, "已取消", [])
                    return
                dst = os.path.join(self.temp_dir, f"{index:03d}_{os.path.basename(src)}")
                self._made.append(dst)
                file_size = sizes[index]

                def progress_cb(pct, base=done, nbytes=file_size):
                    overall = int((base + nbytes * (pct / 100.0)) * 100 / total)
                    self.progress.emit(min(99, max(0, overall)))

                def cancel_cb():
                    return self._cancelled

                self.log.emit(f"修复封装: {os.path.basename(src)}")
                converted, dropped = convert_flv(
                    src, dst, progress_cb=progress_cb, cancel_cb=cancel_cb)
                if self._cancelled:
                    self._discard_made()
                    self.finished_signal.emit(False, "已取消", [])
                    return
                self.log.emit(
                    f"完成 {os.path.basename(src)}：改写视频包 {converted} 个，丢弃 {dropped} 个")
                outputs.append(dst)
                done += file_size
                self.progress.emit(min(99, int(done * 100 / total)))
            self.progress.emit(100)
            self.finished_signal.emit(True, "完成", outputs)
        except FlvFixError as e:
            self._discard_made()
            self.finished_signal.emit(False, str(e), [])
        except Exception as e:
            self._discard_made()
            self.finished_signal.emit(False, str(e), [])
