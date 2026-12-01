# -*- coding: utf-8 -*-
"""程序目录和可写目录。开发模式与打包模式共用。"""
import os
import sys
import tempfile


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
