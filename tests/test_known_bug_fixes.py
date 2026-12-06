# -*- coding: utf-8 -*-
"""水印 hvc1 标签、10 bit 源配 h264_nvenc、Word 转 PDF 的 COM 初始化。"""
import os
import sys
import types

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PySide6.QtWidgets import QApplication

_APP = QApplication.instance() or QApplication([])

from ffmpeg_core import (  # noqa: E402
    FFmpegWrapper, h264_output_needs_8bit, is_high_bit_depth, nvenc_needs_8bit,
    profile_key,
)
from pdf_tools import word_to_pdf  # noqa: E402
from video_watermark import build_command  # noqa: E402


def _flag(cmd, name):
    return cmd[cmd.index(name) + 1]


# ---------- 像素格式判断 ----------

def test_high_bit_depth_detection():
    for pix in ("yuv420p10le", "p010le", "yuv422p10le", "yuv444p12le", "yuv420p16le"):
        assert is_high_bit_depth(pix), pix
    for pix in ("yuv420p", "yuvj420p", "nv12", "yuv444p", "", None):
        assert not is_high_bit_depth(pix), pix
    assert nvenc_needs_8bit("h264_nvenc", "yuv420p10le")
    assert not nvenc_needs_8bit("hevc_nvenc", "yuv420p10le")
    assert not nvenc_needs_8bit("libx264", "yuv420p10le")
    assert not nvenc_needs_8bit("h264_nvenc", "yuv420p")
    assert h264_output_needs_8bit("h264_nvenc", "yuv420p10le")
    assert h264_output_needs_8bit("libx264", "yuv420p10le")
    assert not h264_output_needs_8bit("libx265", "yuv420p10le")
    assert not h264_output_needs_8bit("hevc_nvenc", "yuv420p10le")
    assert not h264_output_needs_8bit("libx264", "yuv420p")


# ---------- 压缩 ----------

def _compress(codec, use_nvenc, pix):
    ff = FFmpegWrapper("ffmpeg", "ffprobe")
    cmd, _ = ff.build_compress_command(
        "in.mp4", "out.mp4", 100, 60, codec=codec, use_nvenc=use_nvenc,
        audio_info={"codec": "aac", "bit_rate": 128000},
        video_info={"codec": "hevc", "pix_fmt": pix},
    )
    return cmd


def test_compress_10bit_h264_nvenc_converts_to_8bit():
    cmd = _compress("h264_nvenc", True, "yuv420p10le")
    assert _flag(cmd, "-c:v") == "h264_nvenc"
    assert _flag(cmd, "-pix_fmt") == "yuv420p"
    assert "-hwaccel" in cmd
    assert "-hwaccel_output_format" not in cmd


def test_compress_10bit_software_h264_outputs_8bit():
    # libx264 能编 10 bit，但 High 10 很多播放器放不了
    cmd = _compress("h264", False, "yuv420p10le")
    assert _flag(cmd, "-c:v") == "libx264"
    assert _flag(cmd, "-pix_fmt") == "yuv420p"
    assert "-hwaccel" not in cmd


def test_compress_10bit_software_hevc_keeps_10bit():
    cmd = _compress("hevc", False, "yuv420p10le")
    assert _flag(cmd, "-c:v") == "libx265"
    assert "-pix_fmt" not in cmd


def test_compress_10bit_hevc_nvenc_unchanged():
    cmd = _compress("hevc_nvenc", True, "yuv420p10le")
    assert _flag(cmd, "-hwaccel_output_format") == "cuda"
    assert "-pix_fmt" not in cmd


def test_compress_8bit_h264_nvenc_stays_on_gpu():
    cmd = _compress("h264_nvenc", True, "yuv420p")
    assert _flag(cmd, "-hwaccel_output_format") == "cuda"
    assert "-pix_fmt" not in cmd


# ---------- 合并 ----------

def _info(vcodec="h264", w=1920, h=1080, pix="yuv420p", duration=10):
    return {
        "duration": duration,
        "video": {"codec": vcodec, "width": w, "height": h, "pix_fmt": pix},
        "audio": {"codec": "aac", "sample_rate": 48000, "channels": 2},
    }


def test_merge_align_to_10bit_h264_majority_uses_libx264():
    ff = FFmpegWrapper("ffmpeg", "ffprobe")
    majority = profile_key(_info(vcodec="h264", pix="yuv420p10le"))
    cmd = ff._transcode_to_profile_cmd(
        "in.mp4", "part.mp4", _info(vcodec="hevc", pix="yuv420p"),
        majority, True, "balanced", 128)
    assert _flag(cmd, "-c:v") == "libx264"
    assert _flag(cmd, "-pix_fmt") == "yuv420p10le"
    assert "-hwaccel" not in cmd


def test_merge_concat_filter_10bit_h264_nvenc_sets_pix_fmt():
    ff = FFmpegWrapper("ffmpeg", "ffprobe")
    infos = [
        ("a.mp4", _info(vcodec="hevc", w=1920, h=1080, pix="yuv420p10le")),
        ("b.mp4", _info(vcodec="h264", w=1280, h=720, pix="yuv420p")),
    ]
    plan = ff.build_merge_plan(
        [p for p, _ in infos], "out.mp4", infos, re_encode=True,
        codec="h264_nvenc", use_nvenc=True)
    cmd = plan["steps"][0]["cmd"]
    assert "-filter_complex" in cmd
    assert _flag(cmd, "-c:v") == "h264_nvenc"
    assert _flag(cmd, "-pix_fmt") == "yuv420p"


def test_merge_concat_filter_8bit_has_no_pix_fmt():
    ff = FFmpegWrapper("ffmpeg", "ffprobe")
    infos = [
        ("a.mp4", _info(vcodec="hevc", w=1920, h=1080)),
        ("b.mp4", _info(vcodec="h264", w=1280, h=720)),
    ]
    plan = ff.build_merge_plan(
        [p for p, _ in infos], "out.mp4", infos, re_encode=True,
        codec="h264_nvenc", use_nvenc=True)
    assert "-pix_fmt" not in plan["steps"][0]["cmd"]


# ---------- 水印 ----------

def _watermark(output, codec="hevc_nvenc", use_nvenc=True, pix="yuv420p"):
    probe = {
        "width": 1280, "height": 720, "duration": 6, "codec": "h264",
        "pix_fmt": pix, "audio": {"codec": "aac"},
    }
    cmd, _, extras = build_command(
        "ffmpeg", "in.mp4", output, os.path.join(ROOT, "msyh.ttc"), probe,
        codec=codec, use_nvenc=use_nvenc)
    for path in extras:
        if os.path.exists(path):
            os.remove(path)
    return cmd


def test_watermark_hevc_mp4_uses_hvc1():
    assert _flag(_watermark("out.mp4"), "-tag:v") == "hvc1"
    # 替换原文件时先写 *.watermarking.mp4
    assert _flag(_watermark("in.watermarking.mp4"), "-tag:v") == "hvc1"
    # 软编 HEVC 也一样
    assert _flag(_watermark("out.mov", codec="hevc", use_nvenc=False), "-tag:v") == "hvc1"


def test_watermark_no_tag_for_mkv_or_h264():
    assert "-tag:v" not in _watermark("out.mkv")
    assert "-tag:v" not in _watermark("out.mp4", codec="h264_nvenc")


def test_watermark_10bit_h264_nvenc_converts_to_8bit():
    cmd = _watermark("out.mp4", codec="h264_nvenc", pix="yuv420p10le")
    assert _flag(cmd, "-pix_fmt") == "yuv420p"
    assert "-pix_fmt" not in _watermark("out.mp4", codec="hevc_nvenc", pix="yuv420p10le")
    soft = _watermark("out.mp4", codec="h264", use_nvenc=False, pix="yuv420p10le")
    assert _flag(soft, "-c:v") == "libx264"
    assert _flag(soft, "-pix_fmt") == "yuv420p"


def test_merge_concat_filter_10bit_software_h264_sets_pix_fmt():
    ff = FFmpegWrapper("ffmpeg", "ffprobe")
    infos = [
        ("a.mp4", _info(vcodec="hevc", w=1920, h=1080, pix="yuv420p10le")),
        ("b.mp4", _info(vcodec="h264", w=1280, h=720, pix="yuv420p")),
    ]
    plan = ff.build_merge_plan(
        [p for p, _ in infos], "out.mp4", infos, re_encode=True,
        codec="h264", use_nvenc=False)
    cmd = plan["steps"][0]["cmd"]
    assert _flag(cmd, "-c:v") == "libx264"
    assert _flag(cmd, "-pix_fmt") == "yuv420p"


# ---------- Word 转 PDF ----------

class _Doc:
    def __init__(self, app):
        self.app = app
        self.Comments = types.SimpleNamespace(Count=0)

    def AcceptAllRevisions(self):
        pass

    def ExportAsFixedFormat(self, OutputFileName, **_kwargs):
        os.makedirs(os.path.dirname(OutputFileName), exist_ok=True)
        with open(OutputFileName, "wb") as f:
            f.write(b"%PDF-1.4 fake")

    def Close(self, SaveChanges=False):
        self.app.closed += 1


class _WordApp:
    def __init__(self):
        self.closed = 0
        self.quit = False
        self.Documents = types.SimpleNamespace(Open=lambda *a, **k: _Doc(self))

    def Quit(self):
        self.quit = True


class _WordCom:
    def __init__(self):
        self.inited = 0
        self.uninited = 0
        self.apps = []

    def DispatchEx(self, progid):
        assert progid == "Word.Application"
        # 和真实 COM 一样：没初始化就创建对象会失败
        if self.inited <= self.uninited:
            raise OSError("尚未调用 CoInitialize")
        app = _WordApp()
        self.apps.append(app)
        return app

    def CoInitialize(self):
        self.inited += 1

    def CoUninitialize(self):
        self.uninited += 1


def _install_word_com(monkeypatch, com):
    try:
        import win32com.client as client
        import pythoncom
    except ImportError:
        client = types.ModuleType("win32com.client")
        win32 = types.ModuleType("win32com")
        pythoncom = types.ModuleType("pythoncom")
        win32.client = client
        monkeypatch.setitem(sys.modules, "win32com", win32)
        monkeypatch.setitem(sys.modules, "win32com.client", client)
        monkeypatch.setitem(sys.modules, "pythoncom", pythoncom)
    monkeypatch.setattr(client, "DispatchEx", com.DispatchEx, raising=False)
    monkeypatch.setattr(pythoncom, "CoInitialize", com.CoInitialize, raising=False)
    monkeypatch.setattr(pythoncom, "CoUninitialize", com.CoUninitialize, raising=False)


def test_word_to_pdf_initializes_com_every_run(tmp_path, monkeypatch):
    com = _WordCom()
    _install_word_com(monkeypatch, com)
    src = tmp_path / "docs" / "报告.docx"
    src.parent.mkdir()
    src.write_bytes(b"doc")
    # 连续两次，模拟同一会话里第二次点「开始」
    assert word_to_pdf([str(src)]) == 1
    assert word_to_pdf([str(src)]) == 1
    assert com.inited == 2 and com.uninited == 2
    assert all(app.quit for app in com.apps)
    assert (tmp_path / "docs_PDF" / "报告.pdf").read_bytes().startswith(b"%PDF")
    assert src.read_bytes() == b"doc"


def test_word_to_pdf_empty_does_not_touch_com(monkeypatch):
    com = _WordCom()
    _install_word_com(monkeypatch, com)
    assert word_to_pdf([]) == 0
    assert com.inited == 0
