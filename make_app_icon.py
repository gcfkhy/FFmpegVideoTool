"""从导航栏同一份 SVG 生成 Windows 多分辨率图标，保留旧版图标。"""
from pathlib import Path
from struct import pack

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

from ui.theme import _LOGO


def build_icon():
    renderer = QSvgRenderer(QByteArray(_LOGO.encode()))
    if not renderer.isValid():
        raise ValueError("无效的图标 SVG")
    sizes = (16, 20, 24, 32, 40, 48, 64, 128, 256)
    header = pack("<HHH", 0, 1, len(sizes))
    offset = len(header) + 16 * len(sizes)
    images = []
    for size in sizes:
        frame = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
        frame.fill(Qt.transparent)
        painter = QPainter(frame)
        renderer.render(painter)
        painter.end()
        output = QBuffer()
        output.open(QIODevice.WriteOnly)
        if not frame.save(output, "PNG"):
            raise OSError("图标生成失败")
        png = bytes(output.data())
        header += pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(png), offset)
        images.append(png)
        offset += len(png)
    return header + b"".join(images)


if __name__ == "__main__":
    (Path(__file__).resolve().parent / "assets" / "mediakit.ico").write_bytes(build_icon())
