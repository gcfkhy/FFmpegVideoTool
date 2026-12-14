# MediaKit

Windows 本地媒体工具。使用 Python 和 PySide6，在本机完成视频和文档处理。

- 合并多个视频，编码一致时无损拼接，必要时先统一封装、流顺序和时间基。编码不一致时优先只转码需要对齐的片段
- 按目标大小压缩视频
- 处理 PDF：Word 转 PDF、PPT 转 PDF（含文件夹批量）、权限、文字水印、图片型 PDF
- 给视频加文字水印

程序调用同目录 `ffmpeg_bin` 里的 ffmpeg / ffprobe，不上传文件。PDF 权限设置需要输入自己的权限密码，打开文件仍无需密码。PDF 和视频水印选择覆盖模式时，处理成功后才会替换源文件。

## 更新记录

[2026-12-14 · 修复混合视频合并、重构界面和完善成片校验](docs/releases/2026-12-14/README.md)

[合并页面](docs/releases/2026-12-14/merge-light.png) · [深色任务进度](docs/releases/2026-12-14/progress-dark.png) · [历史回归数据](docs/releases/2026-12-14/history.csv) · [性能对比](docs/releases/2026-12-14/performance.csv)

双击便携目录内的 MediaKit.exe 启动。保留同目录的 _internal。Word、PPT 转 PDF 需要 Windows 安装并注册相应的桌面版 Office 应用。其他 PDF 功能可独立使用。

## 开发运行

需要 Python 3.10 或更高版本。

```bat
python -m pip install -r requirements.txt pytest
install_ffmpeg.bat
python main.py
```

`install_ffmpeg.bat` 把 ffmpeg 和 ffprobe 下载到 `ffmpeg_bin`。目录里已经有这两个文件时会直接跳过。

在源代码目录运行测试。

```bat
python -m pytest tests -q
```

没有 ffmpeg 时，依赖真实编码的测试会跳过，其余测试仍会运行。

## 打包

先准备 FFmpeg，再打开打包菜单。

```bat
install_ffmpeg.bat
build.bat
```

直接回车选择便携版（菜单里的 2）。

| 选项 | 结果 | 特点 |
| --- | --- | --- |
| 2（推荐） | `dist\MediaKit\MediaKit.exe` | 目录版，启动更快，杀毒软件误报更少 |
| 1 | `dist\MediaKit.exe` | 单个 exe，每次启动先解压到系统临时目录，便于只拷一个文件 |

打包程序支持 `MediaKit.exe --self-test`。自检会切换浅色和深色、加载五个主页面和五项 PDF 子功能、执行 FFmpeg 与 FFprobe 版本检测，成功时以代码 0 退出。自检不保存主题偏好。

便携版需要整个 `dist\MediaKit` 目录一起拷走。`ffmpeg_bin` 会打进该目录。若已存在同名发行包，脚本会改用 `dist\release-…` 子目录，具体位置见最后的 Output 行。未提供项目根目录的 msyh.ttc 时，水印功能会尝试读取 Windows 字体目录里的微软雅黑。

## 合并注意事项

- “编码不一致时重编码合并”默认勾选。兼容素材仍走快速复制，取消勾选后会阻止需要转码的任务。合并、压缩和水印提供最快 p1、较快 p3、均衡 p4、画质 p6。优先硬件编码时，遇到确认的硬件错误自动切换到软件编码。软件预设与 NVENC 档位近似对应。
- 处理期间，底部显示阶段、当前步骤速度、已用时间、预计剩余时间和总进度。速度按媒体时长与处理时间计算，切换到无损复制时会明显升高。底部“处理日志”可展开。重试和解码抽查期间进度可能短暂保持，目标成功写入后才显示 100%。
- 同一时间基和流布局的兼容文件可直接拼接。不同时间基、封装或流顺序会先无损重封装。需要局部转码时，也会重封装其余片段。请在输出盘为中间片段和成片同时预留空间。
- 部分片段没有音轨时，重编码合并会为这些片段补静音。合并使用首路视频和首路音频，其他音轨、字幕和附件不在输出范围内。
- 输出与输入不可同名。程序先在输出目录写临时文件，检查流和可用的时长信息后才替换目标。取消或出错时保留原目标。
- 若旧版曾在 80% 附近大量打印 Non-monotonic DTS，即使报告成功也要核对成片时长。建议用原始片段重新合并，并在确认结果前保留源文件。

在 exe 旁边放一个空文件 `portable.flag` 时，配置写在 exe 同目录的 `config.json`，否则写在 `%APPDATA%\MediaKit\config.json`。

## 合并诊断日志

合并时默认写 `merge_debug_log.txt`，用来查看探测结果、实际命令、返回码和解码抽查。出问题先看这个文件。

程序按以下顺序选择可写的日志目录。

1. exe 所在目录（开发时是源码目录）
2. `%APPDATA%\MediaKit`
3. 系统临时目录

文件超过 5MB 时轮转为 `merge_debug_log.txt.1`，再旧的一份是 `.2`。`config.json` 里的 `merge_debug_log` 和 `merge_decode_test` 默认都是 `true`。前者控制日志写入。后者控制图形界面合并发布前的音视频抽查，默认检查片头、片尾和最多八处接缝附近，每处约 3 秒。关闭日志仍会进行抽查。关闭抽查仍会检查媒体流和时长。这两个键没有单独的设置页开关。

## 关闭 NVENC 探测

没有 NVIDIA 显卡，或显卡驱动在但编码会失败时，程序会在真正转码前试编一帧。试编失败就改用软件编码，并在日志里提示「未检测到可用 NVENC，已改用软件编码（速度较慢）」。已保存的「使用 NVENC」选项不会被改掉。

要强制走软件编码，在**同一个**命令行窗口里设置环境变量后再启动（资源管理器里双击不会带上这个变量）：

```bat
set MEDIAKIT_DISABLE_NVENC=1
python main.py
```

打包后的程序也支持此环境变量。

```bat
set MEDIAKIT_DISABLE_NVENC=1
dist\MediaKit\MediaKit.exe
```

设置页会显示未检测到可用的 NVIDIA 显卡或驱动。
