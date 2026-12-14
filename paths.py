# -*- coding: utf-8 -*-
"""程序目录和可写目录。开发模式与打包模式共用。"""
import os
import sys
import tempfile
from contextlib import contextmanager


def exe_dir():
    """打包后取 exe 所在目录，开发模式取源码目录。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def writable_dirs():
    """可写目录，按优先级：exe 同目录、%APPDATA%\\MediaKit、系统临时目录。"""
    yield exe_dir()
    appdata = os.environ.get("APPDATA")
    if appdata:
        yield os.path.join(appdata, "MediaKit")
    yield tempfile.gettempdir()


def same_file(a, b):
    """同时识别相对路径、Windows 大小写、符号链接和硬链接。"""
    try:
        return os.path.samefile(a, b)
    except OSError:
        return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def _revision(path):
    try:
        stat = os.stat(path)
    except FileNotFoundError:
        return None
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


@contextmanager
def staged_output(destination):
    """在目标卷写入独立文件，成功后一次性替换，异常或取消不碰已有文件。"""
    directory = os.path.dirname(os.path.abspath(destination))
    os.makedirs(directory, exist_ok=True)
    original = _revision(destination)
    with tempfile.TemporaryDirectory(prefix=".mediakit_", dir=directory) as staging:
        temp = os.path.join(staging, "output" + os.path.splitext(destination)[1])
        yield temp
        if not os.path.isfile(temp) or not os.path.getsize(temp):
            raise OSError("未生成有效的输出文件")
        if original != _revision(destination):
            raise FileExistsError("处理期间目标文件已更改，请选择其他输出路径。")
        os.replace(temp, destination)
