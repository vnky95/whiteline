"""Render the desktop mark into the Windows executables' multi-size icon."""
from pathlib import Path
from struct import pack
import sys

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer


def render_icon(logo, size):
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#202020"))
    painter.drawRoundedRect(QRectF(0, 0, size, size), size / 5, size / 5)
    inset = size / 6
    logo.render(painter, QRectF(inset, inset, size - 2 * inset, size - 2 * inset))
    painter.end()

    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "PNG"):
        raise RuntimeError("Could not encode the Windows icon")
    return bytes(data)


def main(source, destination):
    logo = QSvgRenderer(str(source))
    if not logo.isValid():
        raise ValueError(f"Could not read {source}")

    sizes = (16, 24, 32, 48, 64, 128, 256)
    offset = 6 + 16 * len(sizes)
    directory = bytearray(pack("<HHH", 0, 1, len(sizes)))
    images = bytearray()
    for size in sizes:
        image = render_icon(logo, size)
        dimension = size % 256  # An ICO directory byte of zero represents 256.
        directory.extend(pack("<BBBBHHII", dimension, dimension, 0, 0, 1, 32, len(image), offset))
        images.extend(image)
        offset += len(image)
    destination.write_bytes(directory + images)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
