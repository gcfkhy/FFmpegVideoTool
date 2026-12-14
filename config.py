import json
import os
import shutil
import sys

import paths
from app_log import logger


def _bundled_ffmpeg(name):
    """定位随包分发的 ffmpeg 可执行文件。

    优先级：exe 同目录 ffmpeg_bin（便于用户替换升级）> 打包目录里的内置副本。
    """
    p = os.path.join(paths.exe_dir(), "ffmpeg_bin", name)
    if os.path.exists(p):
        return p
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        p = os.path.join(meipass, "ffmpeg_bin", name)
        if os.path.exists(p):
            return p
    return ""


class Config:
    """管理应用配置，支持便携模式和安装模式"""

    def __init__(self):
        self._appdata_dir = os.path.join(
            os.environ.get("APPDATA", ""), "MediaKit"
        )
        self._legacy_appdata_dir = os.path.join(
            os.environ.get("APPDATA", ""), "FFmpegVideoTool"
        )
        self.data = self._load()

    def _is_portable(self):
        return os.path.exists(os.path.join(paths.exe_dir(), "portable.flag"))

    def _config_path(self):
        if self._is_portable():
            return os.path.join(paths.exe_dir(), "config.json")
        # 兼容更名前的旧版：首次运行时迁移旧配置
        new_cfg = os.path.join(self._appdata_dir, "config.json")
        legacy_cfg = os.path.join(self._legacy_appdata_dir, "config.json")
        if not os.path.exists(new_cfg) and os.path.exists(legacy_cfg):
            os.makedirs(self._appdata_dir, exist_ok=True)
            try:
                shutil.copy(legacy_cfg, new_cfg)
            except Exception:
                logger.debug("迁移旧配置失败", exc_info=True)
        os.makedirs(self._appdata_dir, exist_ok=True)
        return os.path.join(self._appdata_dir, "config.json")

    def _load(self):
        path = self._config_path()
        loaded = {}
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if not isinstance(loaded, dict):
                    raise ValueError("配置不是对象")
            except Exception:
                logger.debug("配置文件无法解析，改用默认值", exc_info=True)
                try:
                    backup = path + ".bad"
                    n = 1
                    while os.path.exists(backup):
                        backup = f"{path}.bad.{n}"
                        n += 1
                    os.replace(path, backup)
                except Exception:
                    logger.debug("无法重命名损坏的配置文件", exc_info=True)
                loaded = {}
        return {**self._defaults(), **loaded}

    def save(self):
        path = self._config_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=2, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def _defaults(self):
        return {
            "default_codec": "hevc",
            "default_audio_bitrate": 128,
            "use_nvenc": True,
            "encode_speed": "balanced",
            "last_output_dir": "",
            "theme": "light",
            "merge_debug_log": True,
            "merge_decode_test": True,
        }

    def get(self, key, default=None):
        if key in ("ffmpeg_path", "ffprobe_path"):
            # 内置的 ffmpeg 优先，用户无需任何配置
            name = "ffmpeg.exe" if key == "ffmpeg_path" else "ffprobe.exe"
            bundled = _bundled_ffmpeg(name)
            if bundled:
                return bundled
            # 未打包内置时回退到已配置/检测到的路径
            return self.data.get(key, "")
        return self.data.get(key, default)

    def update(self, **values):
        previous = self.data
        self.data = {**previous, **values}
        try:
            self.save()
        except Exception:
            self.data = previous
            raise

    def set(self, key, value):
        self.update(**{key: value})
