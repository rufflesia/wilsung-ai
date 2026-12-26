from pathlib import Path
from typing import Optional

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QIcon, QMovie, QPixmap
from PyQt6.QtWidgets import QApplication, QLabel, QWidget


def configure_hidpi_app() -> None:
    try:
        QApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )
    except Exception:
        pass


def effective_dpr(widget: Optional[QWidget] = None) -> float:
    dpr = 1.0
    if widget is not None:
        try:
            dpr = float(widget.devicePixelRatioF())
        except Exception:
            dpr = 1.0
    if dpr < 1.0:
        dpr = 1.0
    return dpr


def load_crisp_pixmap(
    image_path: Path,
    logical_w: int,
    logical_h: int,
    widget: Optional[QWidget] = None,
) -> Optional[QPixmap]:
    if not image_path.exists():
        return None
    raw = QPixmap(str(image_path))
    if raw.isNull():
        return None
    dpr = effective_dpr(widget)
    phys_w = max(1, int(round(logical_w * dpr)))
    phys_h = max(1, int(round(logical_h * dpr)))
    scaled = raw.scaled(
        phys_w,
        phys_h,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    scaled.setDevicePixelRatio(dpr)
    return scaled


def render_movie_frame_crisp(
    movie: QMovie,
    target_label: QLabel,
    logical_w: int,
    logical_h: int,
) -> None:
    frame_pix = movie.currentPixmap()
    if frame_pix.isNull():
        return
    dpr = effective_dpr(target_label)
    phys_w = max(1, int(round(logical_w * dpr)))
    phys_h = max(1, int(round(logical_h * dpr)))
    if frame_pix.width() == phys_w and frame_pix.height() == phys_h:
        scaled = frame_pix
    else:
        scaled = frame_pix.scaled(
            phys_w,
            phys_h,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    scaled.setDevicePixelRatio(dpr)
    target_label.setPixmap(scaled)


def build_crisp_window_icon(assets_dir: Path) -> QIcon:
    png_file = assets_dir / "wilsung_ai_logo.png"
    ico_file = assets_dir / "wilsung_ai.ico"
    if png_file.exists():
        src = QPixmap(str(png_file))
        if not src.isNull():
            icon = QIcon()
            for sz in (16, 24, 32, 48, 64, 128, 256):
                icon.addPixmap(
                    src.scaled(
                        sz,
                        sz,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )
            return icon
    if ico_file.exists():
        return QIcon(str(ico_file))
    return QIcon()
