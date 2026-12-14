# -*- coding: utf-8 -*-
"""旧式 HEVC FLV 改写的结构测试，不调用 ffmpeg。"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from flv_hevc_fix import FlvFixError, convert_flv, detect_legacy_hevc_flv


def test_same_path_cannot_truncate_input():
    import pytest
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "source.flv")
        with open(path, "wb") as handle:
            handle.write(b"keep")
        with pytest.raises(FlvFixError):
            convert_flv(path, path)
        with open(path, "rb") as handle:
            assert handle.read() == b"keep"


def _tag(ttype, data, ts=0):
    size = len(data)
    header = bytes([
        ttype,
        (size >> 16) & 0xFF, (size >> 8) & 0xFF, size & 0xFF,
        (ts >> 16) & 0xFF, (ts >> 8) & 0xFF, ts & 0xFF,
        (ts >> 24) & 0xFF,
        0, 0, 0,
    ])
    return header + data + (11 + size).to_bytes(4, "big")


def _flv(tag_blobs):
    return b"FLV" + bytes([1, 5]) + (9).to_bytes(4, "big") + b"\x00\x00\x00\x00" + b"".join(tag_blobs)


def _parse_tags(blob):
    assert blob[:3] == b"FLV"
    off = int.from_bytes(blob[5:9], "big") + 4
    tags = []
    while off < len(blob):
        assert off + 15 <= len(blob)
        ttype = blob[off]
        size = int.from_bytes(blob[off + 1:off + 4], "big")
        body = blob[off + 11:off + 11 + size]
        assert len(body) == size
        prev_at = off + 11 + size
        prev = int.from_bytes(blob[prev_at:prev_at + 4], "big")
        assert prev == 11 + size
        tags.append((ttype, body))
        off = prev_at + 4
    assert off == len(blob)
    return tags


def _write(data):
    fd, path = tempfile.mkstemp(suffix=".flv")
    os.close(fd)
    with open(path, "wb") as f:
        f.write(data)
    return path


def test_detect_legacy_hevc_flv():
    cts = b"\x00\x00\x00"
    legacy = _flv([
        _tag(18, b"onMetaData\x00\x00"),
        _tag(9, bytes([0x1C, 0x00]) + cts + b"HVCC"),
        _tag(8, bytes([0xAF, 0x01, 0x11])),
    ])
    normal = _flv([
        _tag(9, bytes([0x17, 0x00, 0x00, 0x00, 0x00]) + b"avcC"),
        _tag(8, bytes([0xAF, 0x01])),
    ])
    enhanced = _flv([
        _tag(9, bytes([0x90]) + b"hvc1" + b"HVCC"),
    ])
    legacy_path = _write(legacy)
    normal_path = _write(normal)
    enhanced_path = _write(enhanced)
    junk_path = _write(b"this is not a flv")
    try:
        assert detect_legacy_hevc_flv(legacy_path) is True
        assert detect_legacy_hevc_flv(normal_path) is False
        assert detect_legacy_hevc_flv(enhanced_path) is False
        assert detect_legacy_hevc_flv(junk_path) is False
    finally:
        for path in (legacy_path, normal_path, enhanced_path, junk_path):
            os.remove(path)


def test_convert_flv_rewrites_legacy_hevc_tags():
    seq_payload = b"HVCC-cfg"
    frame_cts = b"\x00\x00\x28"
    frame_payload = b"\x00\x00\x00\x01FRAME"
    audio = bytes([0xAF, 0x01, 0x11, 0x22, 0x33])
    script = b"onMetaData" + b"\x00" * 6
    src_bytes = _flv([
        _tag(18, script, ts=0),
        _tag(9, bytes([0x1C, 0x00, 0x00, 0x00, 0x00]) + seq_payload, ts=0),
        _tag(9, bytes([0x1C, 0x01]) + frame_cts + frame_payload, ts=40),
        _tag(9, bytes([0x1C, 0x02, 0x00, 0x00, 0x00]), ts=80),
        _tag(8, audio, ts=0),
    ])
    src = _write(src_bytes)
    dst = src + ".out.flv"
    try:
        converted, dropped = convert_flv(src, dst)
        assert converted == 3
        assert dropped == 1
        with open(dst, "rb") as f:
            out = f.read()
        tags = _parse_tags(out)
        assert all(ttype != 18 for ttype, _ in tags)
        videos = [body for ttype, body in tags if ttype == 9]
        audios = [body for ttype, body in tags if ttype == 8]
        assert len(videos) == 3
        assert len(audios) == 1
        assert audios[0] == audio
        for body in videos:
            assert body[0] & 0x80
            assert body[1:5] == b"hvc1"
        seq, frame, end = videos
        assert seq[0] & 0x0F == 0
        assert seq[5:] == seq_payload
        assert frame[0] & 0x0F == 1
        assert frame[5:8] == frame_cts
        assert frame[8:] == frame_payload
        assert end[0] & 0x0F == 2
        assert end[5:] == b""
        assert detect_legacy_hevc_flv(dst) is False
    finally:
        for path in (src, dst):
            if os.path.exists(path):
                os.remove(path)


if __name__ == "__main__":
    tests = [v for k, v in list(globals().items()) if k.startswith("test_")]
    failed = 0
    for fn in tests:
        try:
            fn()
            print(f"ok  {fn.__name__}")
        except Exception as e:
            failed += 1
            print(f"FAIL {fn.__name__}: {e}")
    if failed:
        sys.exit(1)
    print(f"\n{len(tests)} passed")
