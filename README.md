# MediaKit

Windows 上的本地媒体工具。界面里可以：

- 合并多个视频，编码一致时无损拼接，不一致时重编码对齐
- 按目标大小压缩视频
- 处理 PDF：Word 转 PDF、PPT 转 PDF（含文件夹批量）、权限、文字水印、图片型 PDF
- 给视频加文字水印

程序调用同目录 `ffmpeg_bin` 里的 ffmpeg / ffprobe，不上传文件。

## 开发运行

需要 Python 3.10 或更高版本。

```bat
pip install -r requirements.txt
install_ffmpeg.bat
python main.py
```

`install_ffmpeg.bat` 把 ffmpeg 和 ffprobe 下载到 `ffmpeg_bin`。目录里已经有这两个文件时会直接跳过。

测试：

```bat
python -m pytest tests -q
```

没有 ffmpeg 时，依赖真实编码的测试会跳过，其余测试仍会运行。

## 打包

先准备 ffmpeg，再打开菜单：

```bat
install_ffmpeg.bat
build.bat
```

直接回车选择便携版（菜单里的 2）。

| 选项 | 结果 | 特点 |
| --- | --- | --- |
| 2（推荐） | `dist\MediaKit\MediaKit.exe` | 目录版，启动更快，杀毒软件误报更少 |
| 1 | `dist\MediaKit.exe` | 单个 exe，每次启动先解压到系统临时目录，便于只拷一个文件 |

便携版需要整个 `dist\MediaKit` 目录一起拷走。`ffmpeg_bin` 会打进该目录。

在 exe 旁边放一个空文件 `portable.flag` 时，配置写在 exe 同目录的 `config.json`，否则写在 `%APPDATA%\MediaKit\config.json`。

## 合并诊断日志

合并时默认写 `merge_debug_log.txt`，用来查看探测结果、实际命令、返回码和解码抽查。出问题先看这个文件。

位置按顺序选第一个能写的目录：

1. exe 所在目录（开发时是源码目录）
2. `%APPDATA%\MediaKit`
3. 系统临时目录

文件超过 5MB 时轮转为 `merge_debug_log.txt.1`，再旧的一份是 `.2`。`config.json` 里的 `merge_debug_log` 和 `merge_decode_test` 默认都是 `true`。前者关掉后不再写这份日志；后者关掉后，合并成功也不再做解码抽查。这两个键没有单独的设置页开关。

## 关闭 NVENC 探测

没有 NVIDIA 显卡，或显卡驱动在但编码会失败时，程序会在真正转码前试编一帧。试编失败就改用软件编码，并在日志里提示「未检测到可用 NVENC，已改用软件编码（速度较慢）」。已保存的「使用 NVENC」选项不会被改掉。

要强制走软件编码，在**同一个**命令行窗口里设置环境变量后再启动（资源管理器里双击不会带上这个变量）：

```bat
set MEDIAKIT_DISABLE_NVENC=1
python main.py
```

打包后的程序同样：

```bat
set MEDIAKIT_DISABLE_NVENC=1
dist\MediaKit\MediaKit.exe
```

设置页会显示未检测到可用的 NVIDIA 显卡或驱动。
