# -*- coding: utf-8 -*-
"""把「旧式 HEVC FLV（视频 CodecID=12）」无损改写成 ffmpeg 能读的标准增强版 FLV。

只改写视频 tag 的包头，视频/音频数据原样保留，不重新编码、画质无损。
用法:  python flv_hevc_fix.py 输入.flv 输出.flv
"""
import os
import sys

from paths import same_file

LEGACY_HEVC_ID = 12
FOURCC_HEVC = b"hvc1"
_COPY_CHUNK = 1 << 20


class FlvFixError(Exception):
    pass


def _read_exact(f, n):
    b = f.read(n)
    return b if len(b) == n else None


def detect_legacy_hevc_flv(path, max_tags=400):
    """前若干个 tag 中是否存在 CodecID=12 的视频 tag。"""
    try:
        with open(path, "rb") as f:
            head = _read_exact(f, 13)
            if not head or head[:3] != b"FLV":
                return False
            for _ in range(max_tags):
                th = _read_exact(f, 11)
                if not th:
                    return False
                size = int.from_bytes(th[1:4], "big")
                if th[0] == 9:
                    b0 = f.read(1)
                    if b0 and not (b0[0] & 0x80) and (b0[0] & 0x0F) == LEGACY_HEVC_ID:
                        return True
                    f.seek(size - len(b0) + 4, 1)
                else:
                    f.seek(size + 4, 1)
    except OSError:
        pass
    return False


def convert_flv(src, dst, progress_cb=None, cancel_cb=None):
    """返回 (改写的视频tag数, 丢弃的tag数)。cancel_cb() 为真时抛 FlvFixError。"""
    if same_file(src, dst):
        raise FlvFixError("修复输出不能与源文件相同")
    total = os.path.getsize(src)
    converted = dropped = 0
    with open(src, "rb") as fi, open(dst, "wb", buffering=_COPY_CHUNK) as fo:
        head = _read_exact(fi, 9)
        if not head or head[:3] != b"FLV":
            raise FlvFixError("不是 FLV 文件")
        data_offset = int.from_bytes(head[5:9], "big")
        if data_offset > 9:
            head += fi.read(data_offset - 9)
        fo.write(head)
        fo.write(b"\x00\x00\x00\x00")
        fi.read(4)  # 第一个 PreviousTagSize
        last_report = 0
        while True:
            th = _read_exact(fi, 11)
            if not th:
                break
            ttype = th[0]
            size = int.from_bytes(th[1:4], "big")
            data = _read_exact(fi, size)
            if data is None:
                break  # 文件被截断，丢弃最后半个 tag
            fi.read(4)
            if ttype == 18:  # script(onMetaData)：里面写着 videocodecid=12，丢弃
                dropped += 1
                continue
            if ttype == 9 and size >= 5 and not (data[0] & 0x80) \
                    and (data[0] & 0x0F) == LEGACY_HEVC_ID:
                ftype = data[0] >> 4
                if ftype == 5:  # video info / command frame
                    dropped += 1
                    continue
                pkt = data[1]
                if pkt == 0:     # sequence header (hvcC)
                    data = bytes([0x80 | (ftype << 4) | 0]) + FOURCC_HEVC + data[5:]
                elif pkt == 1:   # coded frames（保留 3 字节 CTS）
                    data = bytes([0x80 | (ftype << 4) | 1]) + FOURCC_HEVC + data[2:]
                elif pkt == 2:   # end of sequence
                    data = bytes([0x80 | (ftype << 4) | 2]) + FOURCC_HEVC
                else:
                    dropped += 1
                    continue
                converted += 1
            n = len(data)
            fo.write(bytes([ttype]) + n.to_bytes(3, "big") + th[4:11])
            fo.write(data)
            fo.write((n + 11).to_bytes(4, "big"))
            if progress_cb or cancel_cb:
                pos = fi.tell()
                if pos - last_report > (8 << 20):
                    last_report = pos
                    if cancel_cb and cancel_cb():
                        raise FlvFixError("已取消")
                    if progress_cb and total:
                        progress_cb(min(100, int(pos * 100 / total)))
    if progress_cb:
        progress_cb(100)
    return converted, dropped


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("用法: python flv_hevc_fix.py 输入.flv 输出.flv")
        sys.exit(2)
    if not detect_legacy_hevc_flv(sys.argv[1]):
        print("提示：未在开头检测到 CodecID=12 的视频 tag，仍尝试转换……")
    c, d = convert_flv(sys.argv[1], sys.argv[2],
                       progress_cb=lambda p: print(f"\r进度 {p}%", end="", flush=True))
    print(f"\n完成：改写视频包 {c} 个，丢弃 {d} 个")
