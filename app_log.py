# -*- coding: utf-8 -*-
"""应用运行日志。只记录，不改变原来的控制流。"""
import logging
import os
from logging.handlers import RotatingFileHandler

import paths

logger = logging.getLogger("mediakit")


def _setup():
    if logger.handlers:
        return
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    for directory in paths.writable_dirs():
        try:
            os.makedirs(directory, exist_ok=True)
            path = os.path.join(directory, "mediakit.log")
            handler = RotatingFileHandler(
                path,
                maxBytes=2 * 1024 * 1024,
                backupCount=2,
                encoding="utf-8",
            )
            handler.setFormatter(logging.Formatter(
                "%(asctime)s %(levelname)s %(message)s"
            ))
            logger.addHandler(handler)
            return
        except Exception:
            continue


_setup()
