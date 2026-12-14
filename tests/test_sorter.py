# -*- coding: utf-8 -*-
"""文件名时间戳排序：紧凑日期时间和带横线的日期。"""
import os
import sys
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from ffmpeg_core import FileSorter


def test_sorter_compact_and_dashed_dates():
    compact = r"D:\clips\cam_20261130-233524.mp4"
    dashed = r"D:\clips\cam_2026-11-30.mp4"
    assert FileSorter.extract_timestamp(compact) == datetime(2026, 11, 30, 23, 35, 24)
    assert FileSorter.extract_timestamp(dashed) == datetime(2026, 11, 30)
    assert FileSorter.sort_files([compact, dashed]) == [dashed, compact]


def test_room_number_does_not_hide_timestamp():
    early = "录制-12345678-20261210-233406-152-片段.flv"
    late = "录制-12345678-20261210-235122-681-片段.flv"
    assert FileSorter.extract_timestamp(early) == datetime(2026, 12, 10, 23, 34, 6)
    assert FileSorter.sort_files([late, early]) == [early, late]
