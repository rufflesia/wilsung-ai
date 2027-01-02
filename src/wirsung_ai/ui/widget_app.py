import ctypes
import json
import logging
import math
import os
import secrets
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PyQt6.QtCore import (
    QEasingCurve,
    QEvent,
    QObject,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QAction,
    QColor,
    QCursor,
    QFont,
    QFontMetrics,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QButtonGroup,
    QComboBox,
    QFrame,
    QGraphicsBlurEffect,
    QGraphicsOpacityEffect,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QMenu,
    QPushButton,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from wirsung_ai.analytics import (
    UNIT_MGDL,
    UNIT_MMOL,
    VALID_UNITS,
    clamp_pan_offset_seconds,
    format_glucose_delta,
    format_glucose_value,
    normalize_glucose_unit,
)
from wirsung_ai.branding import (
    APP_NAME,
    APP_TAGLINE,
    APP_USER_MODEL_ID,
    AUTOSTART_APP_NAME,
    AUTOSTART_REG_PATH,
    LEGACY_AUTOSTART_NAMES,
    LINUX_DESKTOP_ID,
    SINGLE_INSTANCE_MUTEX,
    SINGLE_INSTANCE_SERVER,
)
from wirsung_ai.config_manager import ConfigManager
from wirsung_ai.dexcom_service import DexcomService
from wirsung_ai.i18n import I18nManager
from wirsung_ai.paths import get_assets_dir, get_data_dir, get_dictionary_path
from wirsung_ai.security import load_or_create_ipc_token, write_restricted_bytes
from wirsung_ai.ui.chart_widget import (
    CHART_MODES,
    GlucoseChartWidget,
    get_glucose_color,
    get_wave_color,
    is_glucose_normal,
)
from wirsung_ai.ui.event_input_panel import EventInputPanel
from wirsung_ai.ui.guide_dialog import GuideDialog
from wirsung_ai.ui.hidpi import (
    build_crisp_window_icon,
    configure_hidpi_app,
    set_window_click_through,
)
from wirsung_ai.ui.login_dialog import LoginDialog
from wirsung_ai.ui.notch_logic import (
    COMPACT_CONTROLS_RESERVE_PX,
    compute_compact_controls_opacity,
    compute_compact_reveal_inset,
    GHOST_OPACITY,
    HOVER_GHOST_DELAY_MS,
    NOTCH_DODGE_DELAY_MS,
    NOTCH_FLARE_PX,
    SmartGhostGuard,
    clamp_int,
    compute_directional_wave_rect,
    compute_docked_position,
    compute_elastic_notch_rect,
    compute_notch_dodge_target,
    compute_notch_flare,
    compute_pull_tension,
    detect_snap_edge,
    format_taskbar_title,
    has_hidden_event_filters,
    should_undock_from_edge,
)
from wirsung_ai.ui.settings_dialog import SettingsDialog
from wirsung_ai.ui.smooth_drawer import SmoothDrawer

if sys.platform == "win32":
    import winreg
    fcntl = None
else:
    winreg = None
    import fcntl


BASE_DIR = get_data_dir()
DICTIONARY_FILE = get_dictionary_path()
ASSETS_DIR = get_assets_dir()
ASSETS_GUIDES_DIR = ASSETS_DIR / "guides"
APP_ICON_FILE = ASSETS_DIR / "wirsung_ai.ico"
APP_LOGO_PNG = ASSETS_DIR / "wirsung_ai_logo.png"

STATE_FILE = BASE_DIR / "widget_state.json"
CONFIG_FILE = BASE_DIR / "config.json"
LOCK_FILE = BASE_DIR / "wirsung_ai.lock"

STALE_MINUTES = 15
MAX_OUTER_WAVES = 6
MAX_IPC_PAYLOAD_BYTES = 128
ELASTIC_RESERVE_PX = 10
OPACITY_PRESETS = [1.0, 0.85, 0.70, 0.55, 0.40]
COMPACT_FONT_PRESETS = [14, 18, 22, 28, 34]
AVG_PERIOD_KEYS = ("3d", "7d", "30d", "90d", "365d")

DEFAULT_FILTERS = {
    "carb": True,
    "insulin": True,
    "exercise": True,
    "health": True,
    "bgm": True,
    "source_api": True,
    "source_ui": True,
}


def set_windows_app_id() -> None:
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
        except Exception:
            pass


def get_background_launch_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{Path(sys.executable).resolve()}"'
    exe = Path(sys.executable)
    if sys.platform == "win32":
        pythonw = exe.with_name("pythonw.exe")
        runner = exe
        if pythonw.exists():
            runner = pythonw
        entry = Path(__file__).resolve().parent.parent / "__main__.py"
        return f'"{runner}" "{entry}"'
    entry = Path(__file__).resolve().parent.parent / "__main__.py"
    return f'"{exe}" "{entry}"'


def _linux_autostart_file() -> Path:
    xdg_cfg = os.environ.get("XDG_CONFIG_HOME")
    if xdg_cfg:
        return Path(xdg_cfg) / "autostart" / LINUX_DESKTOP_ID
    return Path.home() / ".config" / "autostart" / LINUX_DESKTOP_ID


def is_autostart_enabled() -> bool:
    if sys.platform == "win32" and winreg is not None:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_REG_PATH, 0, winreg.KEY_READ) as key:
                winreg.QueryValueEx(key, AUTOSTART_APP_NAME)
                return True
        except OSError:
            return False
    if sys.platform.startswith("linux"):
        return _linux_autostart_file().exists()
    return False


def set_autostart(enabled: bool) -> bool:
    if sys.platform == "win32" and winreg is not None:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
                for legacy in LEGACY_AUTOSTART_NAMES:
                    try:
                        winreg.DeleteValue(key, legacy)
                    except FileNotFoundError:
                        pass
                if enabled:
                    winreg.SetValueEx(key, AUTOSTART_APP_NAME, 0, winreg.REG_SZ, get_background_launch_command())
                else:
                    try:
                        winreg.DeleteValue(key, AUTOSTART_APP_NAME)
                    except FileNotFoundError:
                        pass
            return True
        except OSError:
            return False
    if sys.platform.startswith("linux"):
        desktop_file = _linux_autostart_file()
        try:
            if enabled:
                desktop_file.parent.mkdir(parents=True, exist_ok=True)
                icon_val = str(APP_LOGO_PNG)
                if not APP_LOGO_PNG.exists():
                    icon_val = "wirsung-ai"
                content = (
                    "[Desktop Entry]\n"
                    "Type=Application\n"
                    f"Name={APP_NAME}\n"
                    f"Comment={APP_TAGLINE}\n"
                    f"Exec={get_background_launch_command()}\n"
                    f"Icon={icon_val}\n"
                    "Terminal=false\n"
                    "X-GNOME-Autostart-enabled=true\n"
                )
                desktop_file.write_text(content, encoding="utf-8")
            else:
                desktop_file.unlink(missing_ok=True)
            return True
        except OSError:
            return False
    return False


def build_notch_path(
    rect: QRectF,
    dock_edge: Optional[str],
    radius: float,
    flare: float = NOTCH_FLARE_PX,
) -> QPainterPath:
    x0 = rect.left()
    y0 = rect.top()
    x1 = rect.right()
    y1 = rect.bottom()
    w = max(1.0, rect.width())
    h = max(1.0, rect.height())

    if dock_edge == "top":
        f = compute_notch_flare(w, h, "top", flare)
        inner_w = max(2.0, w - 2.0 * f)
        r = min(radius, inner_w * 0.45, max(1.0, h - f) * 0.88)
        path = QPainterPath()
        path.moveTo(x0, y0)
        path.lineTo(x1, y0)
        path.cubicTo(
            QPointF(x1 - f * 0.56, y0),
            QPointF(x1 - f, y0 + f * 0.34),
            QPointF(x1 - f, y0 + f),
        )
        path.lineTo(x1 - f, y1 - r)
        if r > 0.0:
            path.arcTo(QRectF(x1 - f - 2.0 * r, y1 - 2.0 * r, 2.0 * r, 2.0 * r), 0.0, -90.0)
        path.lineTo(x0 + f + r, y1)
        if r > 0.0:
            path.arcTo(QRectF(x0 + f, y1 - 2.0 * r, 2.0 * r, 2.0 * r), 270.0, -90.0)
        path.lineTo(x0 + f, y0 + f)
        path.cubicTo(
            QPointF(x0 + f, y0 + f * 0.34),
            QPointF(x0 + f * 0.56, y0),
            QPointF(x0, y0),
        )
        path.closeSubpath()
        return path

    if dock_edge == "left":
        f = compute_notch_flare(w, h, "left", flare)
        inner_h = max(2.0, h - 2.0 * f)
        r = min(radius, inner_h * 0.45, max(1.0, w - f) * 0.88)
        path = QPainterPath()
        path.moveTo(x0, y0)
        path.cubicTo(
            QPointF(x0, y0 + f * 0.56),
            QPointF(x0 + f * 0.34, y0 + f),
            QPointF(x0 + f, y0 + f),
        )
        path.lineTo(x1 - r, y0 + f)
        if r > 0.0:
            path.arcTo(QRectF(x1 - 2.0 * r, y0 + f, 2.0 * r, 2.0 * r), 90.0, -90.0)
        path.lineTo(x1, y1 - f - r)
        if r > 0.0:
            path.arcTo(QRectF(x1 - 2.0 * r, y1 - f - 2.0 * r, 2.0 * r, 2.0 * r), 0.0, -90.0)
        path.lineTo(x0 + f, y1 - f)
        path.cubicTo(
            QPointF(x0 + f * 0.34, y1 - f),
            QPointF(x0, y1 - f * 0.56),
            QPointF(x0, y1),
        )
        path.closeSubpath()
        return path

    if dock_edge == "right":
        f = compute_notch_flare(w, h, "right", flare)
        inner_h = max(2.0, h - 2.0 * f)
        r = min(radius, inner_h * 0.45, max(1.0, w - f) * 0.88)
        path = QPainterPath()
        path.moveTo(x1, y0)
        path.lineTo(x1, y1)
        path.cubicTo(
            QPointF(x1, y1 - f * 0.56),
            QPointF(x1 - f * 0.34, y1 - f),
            QPointF(x1 - f, y1 - f),
        )
        path.lineTo(x0 + r, y1 - f)
        if r > 0.0:
            path.arcTo(QRectF(x0, y1 - f - 2.0 * r, 2.0 * r, 2.0 * r), 270.0, -90.0)
        path.lineTo(x0, y0 + f + r)
        if r > 0.0:
            path.arcTo(QRectF(x0, y0 + f, 2.0 * r, 2.0 * r), 180.0, -90.0)
        path.lineTo(x1 - f, y0 + f)
        path.cubicTo(
            QPointF(x1 - f * 0.34, y0 + f),
            QPointF(x1, y0 + f * 0.56),
            QPointF(x1, y0),
        )
        path.closeSubpath()
        return path

    max_r = min(radius, w / 2.0, h / 2.0)
    path = QPainterPath()
    path.addRoundedRect(rect, max_r, max_r)
    return path


def build_free_edge_crescent_path(
    rect: QRectF,
    dock_edge: Optional[str],
    radius: float,
    thickness: float,
    flare: float = NOTCH_FLARE_PX,
) -> QPainterPath:
    x0 = rect.left()
    y0 = rect.top()
    x1 = rect.right()
    y1 = rect.bottom()
    w = max(1.0, rect.width())
    h = max(1.0, rect.height())
    path = QPainterPath()

    if thickness <= 0.05:
        return path

    if dock_edge == "top":
        f = compute_notch_flare(w, h, "top", flare)
        inner_w = max(2.0, w - 2.0 * f)
        r = min(radius, inner_w * 0.45, max(1.0, h - f) * 0.88)
        if r <= 0.5:
            return path
        d = min(float(thickness), max(0.3, r * 0.52))
        ry_in = max(0.4, r - d)

        path.moveTo(x1 - f, y1 - r)
        path.arcTo(QRectF(x1 - f - 2.0 * r, y1 - 2.0 * r, 2.0 * r, 2.0 * r), 0.0, -90.0)
        path.lineTo(x0 + f + r, y1)
        path.arcTo(QRectF(x0 + f, y1 - 2.0 * r, 2.0 * r, 2.0 * r), 270.0, -90.0)

        path.arcTo(QRectF(x0 + f, y1 - r - ry_in, 2.0 * r, 2.0 * ry_in), 180.0, 90.0)
        path.lineTo(x1 - f - r, y1 - d)
        path.arcTo(QRectF(x1 - f - 2.0 * r, y1 - r - ry_in, 2.0 * r, 2.0 * ry_in), 270.0, 90.0)
        path.closeSubpath()
        return path

    if dock_edge == "left":
        f = compute_notch_flare(w, h, "left", flare)
        inner_h = max(2.0, h - 2.0 * f)
        r = min(radius, inner_h * 0.45, max(1.0, w - f) * 0.88)
        if r <= 0.5:
            return path
        d = min(float(thickness), max(0.3, r * 0.52))
        rx_in = max(0.4, r - d)

        path.moveTo(x1 - r, y0 + f)
        path.arcTo(QRectF(x1 - 2.0 * r, y0 + f, 2.0 * r, 2.0 * r), 90.0, -90.0)
        path.lineTo(x1, y1 - f - r)
        path.arcTo(QRectF(x1 - 2.0 * r, y1 - f - 2.0 * r, 2.0 * r, 2.0 * r), 0.0, -90.0)

        path.arcTo(QRectF(x1 - r - rx_in, y1 - f - 2.0 * r, 2.0 * rx_in, 2.0 * r), 270.0, 90.0)
        path.lineTo(x1 - d, y0 + f + r)
        path.arcTo(QRectF(x1 - r - rx_in, y0 + f, 2.0 * rx_in, 2.0 * r), 0.0, 90.0)
        path.closeSubpath()
        return path

    if dock_edge == "right":
        f = compute_notch_flare(w, h, "right", flare)
        inner_h = max(2.0, h - 2.0 * f)
        r = min(radius, inner_h * 0.45, max(1.0, w - f) * 0.88)
        if r <= 0.5:
            return path
        d = min(float(thickness), max(0.3, r * 0.52))
        rx_in = max(0.4, r - d)

        path.moveTo(x0 + r, y1 - f)
        path.arcTo(QRectF(x0, y1 - f - 2.0 * r, 2.0 * r, 2.0 * r), 270.0, -90.0)
        path.lineTo(x0, y0 + f + r)
        path.arcTo(QRectF(x0, y0 + f, 2.0 * r, 2.0 * r), 180.0, -90.0)

        path.arcTo(QRectF(x0 + r - rx_in, y0 + f, 2.0 * rx_in, 2.0 * r), 90.0, 90.0)
        path.lineTo(x0 + d, y1 - f - r)
        path.arcTo(QRectF(x0 + r - rx_in, y1 - f - 2.0 * r, 2.0 * rx_in, 2.0 * r), 180.0, 90.0)
        path.closeSubpath()
        return path

    return path


def render_smooth_shadow_pixmap(
    win_w: int,
    win_h: int,
    card_rect: QRectF,
    dock_edge: Optional[str],
    corner_radius: float,
    dpr: float,
) -> QPixmap:
    phys_w = max(1, int(round(win_w * dpr)))
    phys_h = max(1, int(round(win_h * dpr)))

    raw = QPixmap(phys_w, phys_h)
    raw.setDevicePixelRatio(dpr)
    raw.fill(Qt.GlobalColor.transparent)

    dx = 0.0
    dy = 2.0
    blur_r = 9.0
    alpha = 132
    if dock_edge == "top":
        dx, dy, blur_r, alpha = 0.0, 1.6, 7.5, 115
    elif dock_edge == "left":
        dx, dy, blur_r, alpha = 1.6, 0.0, 7.5, 115
    elif dock_edge == "right":
        dx, dy, blur_r, alpha = -1.6, 0.0, 7.5, 115

    sp = QPainter(raw)
    sp.setRenderHint(QPainter.RenderHint.Antialiasing)
    s_path = build_notch_path(card_rect.translated(dx, dy), dock_edge, corner_radius)
    sp.setPen(Qt.PenStyle.NoPen)
    sp.setBrush(QColor(3, 9, 20, alpha))
    sp.drawPath(s_path)
    sp.end()

    scene = QGraphicsScene()
    item = QGraphicsPixmapItem(raw)
    blur = QGraphicsBlurEffect()
    blur.setBlurRadius(blur_r * dpr)
    blur.setBlurHints(QGraphicsBlurEffect.BlurHint.QualityHint)
    item.setGraphicsEffect(blur)
    scene.addItem(item)

    out = QPixmap(phys_w, phys_h)
    out.setDevicePixelRatio(dpr)
    out.fill(Qt.GlobalColor.transparent)

    op = QPainter(out)
    op.setRenderHint(QPainter.RenderHint.Antialiasing)
    if dock_edge == "top":
        op.setClipRect(QRectF(0.0, card_rect.top(), float(win_w), float(win_h)))
    elif dock_edge == "left":
        op.setClipRect(QRectF(card_rect.left(), 0.0, float(win_w), float(win_h)))
    elif dock_edge == "right":
        op.setClipRect(QRectF(0.0, 0.0, card_rect.right(), float(win_h)))

    scene.render(
        op,
        QRectF(0.0, 0.0, float(win_w), float(win_h)),
        QRectF(0.0, 0.0, float(win_w), float(win_h)),
    )
    op.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
    cut_path = build_notch_path(card_rect, dock_edge, corner_radius)
    op.setPen(Qt.PenStyle.NoPen)
    op.setBrush(QColor(0, 0, 0, 255))
    op.drawPath(cut_path)
    op.end()
    return out


class ServiceBridge(QObject):
    updated = pyqtSignal(dict)
    errored = pyqtSignal(str)


class FilterToolButton(QPushButton):
    def __init__(self, text: str, parent: Optional[QWidget] = None):
        super().__init__(text, parent)
        self._has_hidden_filters: bool = False

    def set_has_hidden_filters(self, active: bool) -> None:
        flag = bool(active)
        if flag != self._has_hidden_filters:
            self._has_hidden_filters = flag
            self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not self._has_hidden_filters:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        is_checked = bool(self.property("active"))
        dot_color = QColor("#FDBA12")
        ring_color = QColor("#0B172A")
        if is_checked:
            dot_color = QColor("#0B172A")
            ring_color = QColor("#FDBA12")
        cx = float(self.width()) - 4.5
        cy = 4.5
        painter.setPen(QPen(ring_color, 1.2))
        painter.setBrush(dot_color)
        painter.drawEllipse(QPointF(cx, cy), 2.6, 2.6)


class AvgPillWidget(QFrame):
    def __init__(self, period_key: str, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setProperty("class", "avgPill")
        self._bar_ratio: float = 0.0
        self._bar_color: QColor = QColor("#475569")

        p_lay = QVBoxLayout(self)
        p_lay.setContentsMargins(3, 3, 3, 6)
        p_lay.setSpacing(1)

        self.lbl_period = QLabel(period_key)
        self.lbl_period.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_period.setStyleSheet("color: #94A8C4; font-size: 8px; font-weight: 600;")
        p_lay.addWidget(self.lbl_period)

        self.lbl_value = QLabel("—")
        self.lbl_value.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_value.setFont(QFont("DM Sans", 10, QFont.Weight.Bold))
        self.lbl_value.setStyleSheet("color: #526580;")
        p_lay.addWidget(self.lbl_value)

    def set_bar(self, ratio: float, color: QColor) -> None:
        clamped = max(0.0, min(1.0, float(ratio)))
        if abs(clamped - self._bar_ratio) > 0.005 or color != self._bar_color:
            self._bar_ratio = clamped
            self._bar_color = QColor(color)
            self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pad_x = 5.0
        bar_h = 2.0
        bar_y = float(self.height()) - bar_h - 2.5
        bar_w = max(2.0, float(self.width()) - 2.0 * pad_x)
        track_rect = QRectF(pad_x, bar_y, bar_w, bar_h)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 20))
        painter.drawRoundedRect(track_rect, 1.0, 1.0)
        if self._bar_ratio > 0.01:
            fill_w = max(2.0, bar_w * self._bar_ratio)
            fill_rect = QRectF(pad_x, bar_y, fill_w, bar_h)
            painter.setBrush(self._bar_color)
            painter.drawRoundedRect(fill_rect, 1.0, 1.0)


class VerticalNotchWidget(QWidget):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._value_text: str = "---"
        self._arrow_text: str = ""
        self._value_color: QColor = QColor("#FDBA12")
        self._dot_color: QColor = QColor("#FDBA12")
        self._font_size: int = 20
        self._strikeout: bool = False
        self._dock_edge: str = "right"

    def set_content(
        self,
        value_text: str,
        arrow_text: str,
        value_color: QColor,
        dot_color: QColor,
        font_size: int,
        strikeout: bool,
        dock_edge: str,
    ) -> None:
        sig_new = (
            value_text,
            arrow_text,
            value_color.name(),
            dot_color.name(),
            max(12, min(32, int(font_size))),
            bool(strikeout),
            dock_edge,
        )
        sig_old = (
            self._value_text,
            self._arrow_text,
            self._value_color.name(),
            self._dot_color.name(),
            self._font_size,
            self._strikeout,
            self._dock_edge,
        )
        if sig_new == sig_old:
            return
        self._value_text = value_text
        self._arrow_text = arrow_text
        self._value_color = QColor(value_color)
        self._dot_color = QColor(dot_color)
        self._font_size = max(12, min(32, int(font_size)))
        self._strikeout = bool(strikeout)
        self._dock_edge = dock_edge
        self.updateGeometry()
        self.update()

    def _fonts(self) -> Tuple[QFont, QFont]:
        val_pt = max(12, min(24, int(round(self._font_size * 0.84))))
        arr_pt = max(11, min(18, int(round(val_pt * 0.72))))
        val_font = QFont("DM Sans", val_pt, QFont.Weight.Bold)
        val_font.setStrikeOut(self._strikeout)
        arr_font = QFont("Segoe UI Symbol", arr_pt, QFont.Weight.Bold)
        return val_font, arr_font

    def sizeHint(self) -> QSize:
        val_font, arr_font = self._fonts()
        fm_v = QFontMetrics(val_font)
        fm_a = QFontMetrics(arr_font)
        dot_h = 8
        gap = 6
        val_len = fm_v.horizontalAdvance(self._value_text) + 4
        arr_h = 0
        arr_w = 0
        if self._arrow_text:
            arr_h = fm_a.height() + gap
            arr_w = fm_a.horizontalAdvance(self._arrow_text) + 6
        strip_len = dot_h + gap + val_len + arr_h + 12
        strip_thick = max(fm_v.height() + 6, arr_w + 6, 30)
        return QSize(int(strip_thick), max(82, int(strip_len)))

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        val_font, arr_font = self._fonts()
        fm_v = QFontMetrics(val_font)
        fm_a = QFontMetrics(arr_font)

        dot_d = 7.5
        gap = 6.0
        val_len = float(fm_v.horizontalAdvance(self._value_text)) + 2.0
        arr_h = 0.0
        if self._arrow_text:
            arr_h = float(fm_a.height())

        total_h = dot_d + gap + val_len
        if arr_h > 0.0:
            total_h += gap + arr_h

        w = float(self.width())
        h = float(self.height())
        cx = w / 2.0
        y = (h - total_h) / 2.0

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._dot_color)
        painter.drawEllipse(QPointF(cx, y + dot_d / 2.0), dot_d / 2.0, dot_d / 2.0)
        y += dot_d + gap

        val_cy = y + val_len / 2.0
        painter.save()
        painter.translate(cx, val_cy)
        painter.rotate(90.0)
        painter.setFont(val_font)
        painter.setPen(self._value_color)
        val_rect = QRectF(-val_len / 2.0, -w / 2.0, val_len, w)
        painter.drawText(val_rect, Qt.AlignmentFlag.AlignCenter, self._value_text)
        painter.restore()
        y += val_len

        if self._arrow_text:
            y += gap
            painter.setFont(arr_font)
            painter.setPen(self._value_color)
            arr_rect = QRectF(0.0, y, w, arr_h)
            painter.drawText(arr_rect, Qt.AlignmentFlag.AlignCenter, self._arrow_text)


class BrandCardFrame(QFrame):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._ambient_color = QColor("#FDBA12")
        self._corner_radius = 22.0
        self._dock_edge: Optional[str] = None
        self._pull_tension: float = 0.0
        self._compact_controls_reserve: float = 0.0
        self._compact_reveal: float = 0.0

    def set_ambient_color(self, color: QColor) -> None:
        if color != self._ambient_color:
            self._ambient_color = QColor(color)
            self.update()

    def set_corner_radius(self, radius: float) -> None:
        if radius != self._corner_radius:
            self._corner_radius = float(radius)
            self.update()

    def set_dock_edge(self, edge: Optional[str]) -> None:
        if edge != self._dock_edge:
            self._dock_edge = edge
            if edge is None:
                self._pull_tension = 0.0
            self.update()

    def set_pull_tension(self, tension: float) -> None:
        clamped = max(0.0, min(1.0, float(tension)))
        if abs(clamped - self._pull_tension) > 0.008:
            self._pull_tension = clamped
            self.update()

    @property
    def corner_radius(self) -> float:
        return self._corner_radius

    def set_compact_hover_geometry(self, reserve_px: float, reveal: float) -> None:
        new_res = max(0.0, float(reserve_px))
        new_rev = max(0.0, min(1.0, float(reveal)))
        if abs(new_res - self._compact_controls_reserve) > 0.01 or abs(new_rev - self._compact_reveal) > 0.002:
            self._compact_controls_reserve = new_res
            self._compact_reveal = new_rev
            self.update()

    def set_compact_reveal(self, reveal: float) -> None:
        new_rev = max(0.0, min(1.0, float(reveal)))
        if abs(new_rev - self._compact_reveal) > 0.002:
            self._compact_reveal = new_rev
            self.update()

    def base_visual_rect_for_reveal(self, reveal: float) -> QRectF:
        l_adj = 0.5
        t_adj = 0.5
        r_adj = -0.5
        b_adj = -0.5
        res = float(ELASTIC_RESERVE_PX)
        if self._dock_edge == "top":
            t_adj = 0.0
            b_adj = -res
        elif self._dock_edge == "left":
            l_adj = 0.0
            r_adj = -res
        elif self._dock_edge == "right":
            l_adj = res
            r_adj = 0.0
        elif self._compact_controls_reserve > 0.0:
            r_adj = -0.5 - compute_compact_reveal_inset(self._compact_controls_reserve, reveal)
        return QRectF(self.rect()).adjusted(l_adj, t_adj, r_adj, b_adj)

    def base_visual_rect(self) -> QRectF:
        return self.base_visual_rect_for_reveal(self._compact_reveal)

    def visual_rect(self) -> QRectF:
        base = self.base_visual_rect()
        if self._dock_edge is None or self._pull_tension <= 0.001:
            return base
        el, et, er, eb = compute_elastic_notch_rect(
            base.left(),
            base.top(),
            base.right(),
            base.bottom(),
            self._dock_edge,
            self._pull_tension,
        )
        return QRectF(el, et, max(4.0, er - el), max(4.0, eb - et))

    def visual_rect_in_parent(self) -> QRectF:
        vr = self.visual_rect()
        off = self.pos()
        return vr.translated(float(off.x()), float(off.y()))

    def visual_rect_in_parent_for_reveal(self, reveal: float) -> QRectF:
        vr = self.base_visual_rect_for_reveal(reveal)
        off = self.pos()
        return vr.translated(float(off.x()), float(off.y()))

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = self.visual_rect()
        clip_path = build_notch_path(rect, self._dock_edge, self._corner_radius)

        bg_grad = QLinearGradient(0, rect.top(), 0, rect.bottom())
        bg_grad.setColorAt(0.0, QColor(17, 34, 61, 246))
        bg_grad.setColorAt(1.0, QColor(11, 23, 42, 248))
        painter.fillPath(clip_path, bg_grad)

        painter.save()
        painter.setClipPath(clip_path)

        origin = QPointF(72.0, 68.0)
        if self.height() < 120 or self._dock_edge is not None:
            origin = QPointF(rect.center().x(), rect.center().y())

        bloom = QRadialGradient(origin, 125.0)
        c_in = QColor(self._ambient_color)
        bloom_alpha = int(round(28.0 + self._pull_tension * 34.0))
        c_in.setAlpha(bloom_alpha)
        c_out = QColor(self._ambient_color)
        c_out.setAlpha(0)
        bloom.setColorAt(0.0, c_in)
        bloom.setColorAt(1.0, c_out)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bloom)
        painter.drawRect(rect)

        painter.restore()

        painter.save()
        if self._dock_edge == "top":
            painter.setClipRect(QRectF(0.0, 1.0, float(self.width()), float(self.height())))
        elif self._dock_edge == "left":
            painter.setClipRect(QRectF(1.0, 0.0, float(self.width()), float(self.height())))
        elif self._dock_edge == "right":
            painter.setClipRect(QRectF(0.0, 0.0, max(0.0, float(self.width()) - 1.0), float(self.height())))

        border_grad = QLinearGradient(0, rect.top(), 0, rect.bottom())
        top_border = QColor(self._ambient_color)
        top_border.setAlpha(80)
        border_grad.setColorAt(0.0, top_border)
        border_grad.setColorAt(1.0, QColor(176, 192, 214, 30))
        painter.setPen(QPen(border_grad, 1.15))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(clip_path)

        if self._dock_edge is not None and self._pull_tension > 0.03:
            t_glow = self._pull_tension
            painter.save()
            painter.setClipPath(clip_path)
            painter.setPen(Qt.PenStyle.NoPen)

            soft_thick = 2.0 + t_glow * 4.0
            soft_path = build_free_edge_crescent_path(rect, self._dock_edge, self._corner_radius, soft_thick)
            soft_col = QColor("#FDBA12")
            soft_col.setAlpha(int(round(36.0 + t_glow * 78.0)))
            painter.fillPath(soft_path, soft_col)

            core_thick = 1.0 + t_glow * 2.2
            core_path = build_free_edge_crescent_path(rect, self._dock_edge, self._corner_radius, core_thick)
            if self._dock_edge == "top":
                rim_grad = QLinearGradient(rect.left(), rect.bottom(), rect.right(), rect.bottom())
            else:
                rim_grad = QLinearGradient(rect.left(), rect.top(), rect.left(), rect.bottom())
            tip_col = QColor("#FDBA12")
            tip_col.setAlpha(int(round(65.0 + t_glow * 110.0)))
            mid_col = QColor("#FFD23F")
            mid_col.setAlpha(int(round(135.0 + t_glow * 120.0)))
            rim_grad.setColorAt(0.0, tip_col)
            rim_grad.setColorAt(0.5, mid_col)
            rim_grad.setColorAt(1.0, tip_col)
            painter.fillPath(core_path, rim_grad)
            painter.restore()

        painter.restore()


class GlucoseWidget(QWidget):
    def __init__(self, config_manager: ConfigManager, i18n: I18nManager):
        super().__init__()
        self.config_manager = config_manager
        self.i18n = i18n
        self._state = self._load_state()

        self._always_on_top: bool = bool(self._state.get("always_on_top", True))
        self._compact_mode: bool = bool(self._state.get("compact_mode", False))
        saved_dock = self._state.get("dock_edge", None)
        if saved_dock in ("top", "left", "right") and self._compact_mode:
            self._dock_edge: Optional[str] = str(saved_dock)
        else:
            self._dock_edge = None
        self._hover_ghost_enabled: bool = bool(self._state.get("hover_ghost_enabled", True))
        self._unit: str = normalize_glucose_unit(self.config_manager.data.get("glucose_unit", UNIT_MGDL))
        self._chart_pan_offset_sec: int = 0
        self._show_averages: bool = bool(self._state.get("show_averages", False))
        self._range_hours: int = int(self._state.get("range_hours", 3))
        if self._range_hours not in (1, 3, 6, 12, 24):
            self._range_hours = 3
        self._chart_mode: str = str(self._state.get("chart_mode", "line_dots"))
        if self._chart_mode not in CHART_MODES:
            self._chart_mode = "line_dots"
        self._opacity: float = max(0.30, min(1.0, float(self._state.get("opacity", 1.0))))
        self._compact_font_size: int = max(12, min(40, int(self._state.get("compact_font_size", 24))))
        self._show_filters: bool = bool(self._state.get("show_filters", False))
        self._show_input_drawer: bool = False

        saved_filters = self._state.get("event_filters", {})
        self._event_filters: Dict[str, bool] = dict(DEFAULT_FILTERS)
        if isinstance(saved_filters, dict):
            for k in DEFAULT_FILTERS:
                if k in saved_filters:
                    self._event_filters[k] = bool(saved_filters[k])

        self._dragging: bool = False
        self._drag_offset: Optional[QPoint] = None
        self._just_undocked_edge: Optional[str] = None
        self._pending_menu_refresh: bool = False
        self._menu_open: bool = False
        self._latest_payload: Dict[str, Any] = {}
        self._has_error: bool = False
        self._error_text: str = ""
        self._is_stale: bool = False
        self._last_icon_signature: Optional[Tuple[Any, ...]] = None
        self._last_visual_signature: Optional[Tuple[Any, ...]] = None
        self._last_seen_reading_epoch: Optional[int] = None
        self._tray_menu: Optional[QMenu] = None
        self._current_dot_hex: str = "#7D91AD"
        self._last_clock_wall_ts: float = time.time()

        self._shadow_cache_map: Dict[Tuple[Any, ...], QPixmap] = {}

        self._morph_state: Optional[Dict[str, Any]] = None
        self._morph_anim = QVariantAnimation(self)
        self._morph_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._morph_anim.valueChanged.connect(self._on_morph_tick)
        self._morph_anim.finished.connect(self._on_morph_finished)

        self._compact_controls_revealed: bool = False

        self._ghost_guard = SmartGhostGuard()
        self._ghost_active: bool = False
        self._ghost_zone: Optional[QRect] = None
        self._dodge_active: bool = False
        self._dodge_home_edge: Optional[str] = None
        self._dodge_home_pos: Optional[QPoint] = None
        self._dodge_trigger_zone: Optional[QRect] = None
        self._outside_ticks: int = 0
        self._transition_busy: bool = False

        self._hover_dwell_timer = QTimer(self)
        self._hover_dwell_timer.setSingleShot(True)
        self._hover_dwell_timer.timeout.connect(self._on_hover_dwell_timeout)

        self._cursor_watch_timer = QTimer(self)
        self._cursor_watch_timer.setInterval(80)
        self._cursor_watch_timer.timeout.connect(self._poll_cursor_restore)

        self._opacity_anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._opacity_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._outer_waves: List[Dict[str, Any]] = []
        self._outer_wave_timer = QTimer(self)
        self._outer_wave_timer.setInterval(33)
        self._outer_wave_timer.timeout.connect(self._tick_outer_waves)

        self._setup_window()
        self._setup_service_before_ui()
        self._build_ui()
        self._install_activity_filters()
        self._apply_mode_layout()
        self._setup_tray()
        self._start_service()
        self._setup_timers()
        self._restore_position()
        self.retranslate_ui()
        self.i18n.subscribe(self._on_language_updated)

        self.setWindowOpacity(0.0)
        self._animate_opacity(self._opacity, duration_ms=220)

    def _animate_opacity(self, target: float, duration_ms: int = 170) -> None:
        self._opacity_anim.stop()
        self._opacity_anim.setDuration(duration_ms)
        self._opacity_anim.setStartValue(float(self.windowOpacity()))
        self._opacity_anim.setEndValue(float(target))
        self._opacity_anim.start()

    def _install_activity_filters(self) -> None:
        self.setMouseTracking(True)
        self.installEventFilter(self)
        for child in self.findChildren(QWidget):
            child.installEventFilter(self)

    def _is_hovering_interactive_control(self, global_pt: QPoint) -> bool:
        local_pt = self.mapFromGlobal(global_pt)
        child = self.childAt(local_pt)
        while child is not None and child is not self:
            if isinstance(child, (QPushButton, QLineEdit, QComboBox, QAbstractSpinBox)):
                return True
            child = child.parentWidget()
        return False

    def _has_input_widget_focus(self) -> bool:
        fw = QApplication.focusWidget()
        if fw is None:
            return False
        if not self.isAncestorOf(fw):
            return False
        return isinstance(fw, (QLineEdit, QComboBox, QAbstractSpinBox))

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        etype = event.type()
        if etype in (
            QEvent.Type.MouseButtonPress,
            QEvent.Type.MouseButtonDblClick,
            QEvent.Type.Wheel,
            QEvent.Type.KeyPress,
        ):
            self._ghost_guard.record_interaction(time.monotonic())
            self._hover_dwell_timer.stop()
        elif etype in (QEvent.Type.MouseMove, QEvent.Type.HoverMove):
            if not self._dragging and not self._ghost_active and not self._dodge_active and not self._menu_open:
                cur = QCursor.pos()
                if self._ghost_guard.record_pointer_move(cur.x(), cur.y(), time.monotonic()):
                    self._schedule_hover_timer()
        return super().eventFilter(watched, event)

    def _schedule_hover_timer(self) -> None:
        if self._dragging or self._menu_open or self._ghost_active or self._dodge_active or self._transition_busy:
            self._hover_dwell_timer.stop()
            return
        if QApplication.mouseButtons() != Qt.MouseButton.NoButton:
            self._hover_dwell_timer.stop()
            return
        if self._compact_mode and self._dock_edge is not None:
            self._hover_dwell_timer.start(NOTCH_DODGE_DELAY_MS)
        elif self._dock_edge is None and self._hover_ghost_enabled and not self._show_input_drawer:
            delay = max(HOVER_GHOST_DELAY_MS, self._ghost_guard.remaining_delay_ms(time.monotonic()))
            self._hover_dwell_timer.start(delay)
        else:
            self._hover_dwell_timer.stop()

    def _apply_compact_reveal_progress(self, progress: float) -> None:
        p = max(0.0, min(1.0, float(progress)))
        self.card.set_compact_reveal(p)
        btn_alpha = compute_compact_controls_opacity(p)
        self._compact_controls_opacity.setOpacity(btn_alpha)
        if btn_alpha > 0.01:
            if not self.compact_controls.isVisible():
                self.compact_controls.show()
            self.compact_controls.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, btn_alpha < 0.45)
        else:
            if self.compact_controls.isVisible():
                self.compact_controls.hide()
            self.compact_controls.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.update()

    def _set_compact_controls_revealed(self, revealed: bool, animated: bool = True) -> None:
        if not self._compact_mode or self._dock_edge is not None:
            self._compact_controls_anim.stop()
            self._compact_controls_revealed = False
            self.card.set_compact_hover_geometry(0.0, 0.0)
            self._compact_controls_opacity.setOpacity(0.0)
            self.compact_controls.hide()
            return
        target_flag = bool(revealed)
        if target_flag == self._compact_controls_revealed and animated:
            return
        self._compact_controls_revealed = target_flag
        self._compact_controls_anim.stop()
        target_p = 0.0
        if target_flag:
            target_p = 1.0
        if not animated:
            self._apply_compact_reveal_progress(target_p)
            return
        dur_ms = 155
        curve = QEasingCurve.Type.InOutCubic
        if target_flag:
            dur_ms = 185
            curve = QEasingCurve.Type.OutCubic
        self._compact_controls_anim.setDuration(dur_ms)
        self._compact_controls_anim.setEasingCurve(curve)
        self._compact_controls_anim.setStartValue(float(self.card._compact_reveal))
        self._compact_controls_anim.setEndValue(target_p)
        self._compact_controls_anim.start()

    def _on_compact_controls_anim_tick(self, val: Any) -> None:
        self._apply_compact_reveal_progress(float(val))

    def _on_compact_controls_anim_done(self) -> None:
        target_p = 0.0
        if self._compact_controls_revealed:
            target_p = 1.0
        self._apply_compact_reveal_progress(target_p)

    def _current_screen(self, ref_point: Optional[QPoint] = None):
        if ref_point is not None:
            scr = QApplication.screenAt(ref_point)
            if scr is not None:
                return scr
        center_pt = self.frameGeometry().center()
        scr = QApplication.screenAt(center_pt)
        if scr is not None:
            return scr
        return QApplication.primaryScreen()

    def _load_state(self) -> Dict[str, Any]:
        if STATE_FILE.exists():
            try:
                return json.loads(STATE_FILE.read_text(encoding="utf-8"))
            except Exception:
                return {}
        return {}

    def _save_state(self) -> None:
        save_x = self.x()
        save_y = self.y()
        save_edge = self._dock_edge
        if self._dodge_active and self._dodge_home_pos is not None:
            save_x = self._dodge_home_pos.x()
            save_y = self._dodge_home_pos.y()
            save_edge = self._dodge_home_edge

        payload = {
            "x": save_x,
            "y": save_y,
            "always_on_top": self._always_on_top,
            "compact_mode": self._compact_mode,
            "dock_edge": save_edge,
            "hover_ghost_enabled": self._hover_ghost_enabled,
            "show_averages": self._show_averages,
            "range_hours": self._range_hours,
            "chart_mode": self._chart_mode,
            "opacity": round(self._opacity, 2),
            "compact_font_size": self._compact_font_size,
            "show_filters": self._show_filters,
            "event_filters": self._event_filters,
        }
        try:
            write_restricted_bytes(STATE_FILE, json.dumps(payload, indent=2).encode("utf-8"))
        except OSError:
            pass

    def _setup_window(self) -> None:
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowMinimizeButtonHint
        if self._always_on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle(APP_NAME)

        init_icon = build_crisp_window_icon(ASSETS_DIR)
        if init_icon.isNull():
            init_icon = self._create_dynamic_icon(None, "", stale=False)
        self.setWindowIcon(init_icon)
        app = QApplication.instance()
        if app is not None:
            app.setWindowIcon(init_icon)

    def _setup_service_before_ui(self) -> None:
        self.bridge = ServiceBridge()
        self.bridge.updated.connect(self._apply_payload)
        self.bridge.errored.connect(self._apply_error)
        self.service = DexcomService(
            config_manager=self.config_manager,
            on_update=self.bridge.updated.emit,
            on_error=self.bridge.errored.emit,
        )

    def _build_ui(self) -> None:
        self.outer_layout = QVBoxLayout(self)
        self.outer_layout.setContentsMargins(18, 18, 18, 18)
        self.outer_layout.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)

        self.card = BrandCardFrame()
        self.card.setObjectName("card")
        self.card.setStyleSheet(
            '''
            QLabel {
                color: #F8FAFC;
                background: transparent;
                font-family: "DM Sans", "Segoe UI";
            }
            QPushButton {
                outline: none;
            }
            QPushButton:focus {
                outline: none;
            }
            QPushButton.iconBtn {
                background-color: rgba(255, 255, 255, 11);
                color: #CBD5E1;
                border: none;
                border-radius: 13px;
                font-size: 12px;
                font-weight: 600;
                min-width: 26px;
                max-width: 26px;
                min-height: 26px;
                max-height: 26px;
            }
            QPushButton.iconBtn:hover {
                background-color: rgba(253, 186, 18, 36);
                color: #FDBA12;
            }
            QPushButton.iconBtn[active="true"] {
                background-color: #FDBA12;
                color: #0B172A;
            }
            QPushButton.toolBtn {
                background-color: rgba(255, 255, 255, 9);
                color: #B0C0D6;
                border: none;
                border-radius: 11px;
                font-size: 11px;
                font-weight: 600;
                min-width: 22px;
                max-width: 22px;
                min-height: 22px;
                max-height: 22px;
            }
            QPushButton.toolBtn:hover {
                background-color: rgba(253, 186, 18, 32);
                color: #FDBA12;
            }
            QPushButton.toolBtn[active="true"] {
                background-color: #FDBA12;
                color: #0B172A;
            }
            QPushButton.miniBtn {
                background-color: rgba(255, 255, 255, 11);
                color: #CBD5E1;
                border: none;
                border-radius: 9px;
                font-size: 10px;
                font-weight: 600;
                min-width: 18px;
                max-width: 18px;
                min-height: 18px;
                max-height: 18px;
            }
            QPushButton.miniBtn:hover {
                background-color: rgba(253, 186, 18, 42);
                color: #FDBA12;
            }
            QPushButton.navBtn {
                background-color: rgba(255, 255, 255, 10);
                color: #CBD5E1;
                border: none;
                border-radius: 9px;
                font-size: 11px;
                font-weight: 700;
                min-width: 20px;
                max-width: 20px;
                min-height: 18px;
                max-height: 18px;
            }
            QPushButton.navBtn:hover {
                background-color: rgba(253, 186, 18, 36);
                color: #FDBA12;
            }
            QPushButton.navBtn:disabled {
                color: rgba(125, 145, 173, 80);
                background-color: rgba(255, 255, 255, 4);
            }
            QPushButton.livePillBtn {
                background-color: rgba(253, 186, 18, 28);
                color: #FDBA12;
                border: 1px solid rgba(253, 186, 18, 105);
                border-radius: 9px;
                padding: 1px 8px;
                font-size: 9px;
                font-weight: 700;
            }
            QPushButton.livePillBtn:hover {
                background-color: #FDBA12;
                color: #0B172A;
            }
            QFrame#avgStatsBar {
                background-color: rgba(8, 18, 34, 185);
                border: 1px solid rgba(253, 186, 18, 28);
                border-radius: 11px;
            }
            QFrame.avgPill {
                background-color: rgba(17, 34, 61, 145);
                border: 1px solid rgba(255, 255, 255, 10);
                border-radius: 8px;
            }
            QFrame#rangeTrack {
                background-color: rgba(8, 18, 34, 175);
                border: 1px solid rgba(255, 255, 255, 12);
                border-radius: 10px;
            }
            QPushButton.rangeBtn {
                background-color: transparent;
                color: #94A3B8;
                border: none;
                border-radius: 8px;
                padding: 3px 7px;
                font-size: 10px;
                font-weight: 600;
                outline: none;
            }
            QPushButton.rangeBtn:hover {
                color: #F8FAFC;
                background-color: rgba(255, 255, 255, 12);
            }
            QPushButton.rangeBtn:checked {
                background-color: #FDBA12;
                color: #0B172A;
                border: none;
            }
            QPushButton.rangeBtn:checked:hover {
                background-color: #FFD23F;
                color: #0B172A;
            }
            QPushButton.chipBtn {
                background-color: rgba(8, 18, 34, 165);
                color: #7D91AD;
                border: 1px solid rgba(255, 255, 255, 12);
                border-radius: 8px;
                padding: 2px 6px;
                font-size: 9px;
                font-weight: 600;
                outline: none;
            }
            QPushButton.chipBtn[active="true"] {
                background-color: rgba(253, 186, 18, 30);
                color: #FDBA12;
                border: 1px solid rgba(253, 186, 18, 95);
            }
            '''
        )
        self.outer_layout.addWidget(self.card)

        self.root_layout = QVBoxLayout(self.card)
        self.root_layout.setContentsMargins(16, 14, 16, 14)
        self.root_layout.setSpacing(10)

        self.vertical_notch = VerticalNotchWidget(self.card)
        self.vertical_notch.hide()
        self.root_layout.addWidget(self.vertical_notch, 0, Qt.AlignmentFlag.AlignCenter)

        self.header_widget = QWidget()
        top_row = QHBoxLayout(self.header_widget)
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(6)

        self.status_dot = QLabel("●")
        self.status_dot.setStyleSheet("color: #7D91AD; font-size: 9px;")
        top_row.addWidget(self.status_dot)

        self.age_label = QLabel()
        self.age_label.setFont(QFont("DM Sans", 9))
        self.age_label.setStyleSheet("color: #B0C0D6;")
        top_row.addWidget(self.age_label)

        top_row.addStretch()

        self.add_event_btn = QPushButton("+")
        self.add_event_btn.setProperty("class", "iconBtn")
        self.add_event_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.add_event_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_event_btn.clicked.connect(self._toggle_input_drawer)
        top_row.addWidget(self.add_event_btn)

        self.compact_btn = QPushButton("⊟")
        self.compact_btn.setProperty("class", "iconBtn")
        self.compact_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.compact_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.compact_btn.clicked.connect(self._toggle_compact_mode)
        top_row.addWidget(self.compact_btn)

        self.settings_btn = QPushButton("⚙")
        self.settings_btn.setProperty("class", "iconBtn")
        self.settings_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.settings_btn.clicked.connect(self._open_settings_dialog)
        top_row.addWidget(self.settings_btn)

        self.min_btn = QPushButton("—")
        self.min_btn.setProperty("class", "iconBtn")
        self.min_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.min_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.min_btn.clicked.connect(self._minimize_to_taskbar)
        top_row.addWidget(self.min_btn)

        self.close_btn = QPushButton("×")
        self.close_btn.setProperty("class", "iconBtn")
        self.close_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.clicked.connect(self._quit_app)
        top_row.addWidget(self.close_btn)

        self.root_layout.addWidget(self.header_widget)

        self.hero_container = QWidget()
        self.hero_row = QHBoxLayout(self.hero_container)
        self.hero_row.setContentsMargins(0, 0, 0, 0)
        self.hero_row.setSpacing(8)

        self.compact_dot = QLabel("●")
        self.compact_dot.setStyleSheet("color: #7D91AD; font-size: 9px;")
        self.compact_dot.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        self.compact_dot.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.hero_row.addWidget(self.compact_dot, 0, Qt.AlignmentFlag.AlignVCenter)

        self.value_label = QLabel("---")
        self.value_label.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        self.value_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.hero_row.addWidget(self.value_label, 0, Qt.AlignmentFlag.AlignVCenter)

        self.meta_widget = QWidget()
        self.meta_widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.meta_layout = QVBoxLayout(self.meta_widget)
        self.meta_layout.setSpacing(2)
        self.meta_layout.setContentsMargins(0, 6, 0, 4)

        self.arrow_unit_row = QHBoxLayout()
        self.arrow_unit_row.setContentsMargins(0, 0, 0, 0)
        self.arrow_unit_row.setSpacing(6)

        self.arrow_label = QLabel("")
        self.arrow_label.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        self.arrow_unit_row.addWidget(self.arrow_label, 0, Qt.AlignmentFlag.AlignVCenter)

        self.delta_badge = QLabel("")
        self.delta_badge.setFont(QFont("DM Sans", 9, QFont.Weight.DemiBold))
        self.delta_badge.setStyleSheet(
            "background-color: rgba(253, 186, 18, 22); "
            "color: #F8FAFC; "
            "border: 1px solid rgba(253, 186, 18, 45); "
            "border-radius: 8px; padding: 2px 7px;"
        )
        self.delta_badge.hide()
        self.arrow_unit_row.addWidget(self.delta_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        self.arrow_unit_row.addStretch()

        self.meta_layout.addLayout(self.arrow_unit_row)

        self.sub_label = QLabel()
        self.sub_label.setFont(QFont("DM Sans", 9))
        self.sub_label.setStyleSheet("color: #B0C0D6;")
        self.meta_layout.addWidget(self.sub_label)

        self.hero_row.addWidget(self.meta_widget, 0, Qt.AlignmentFlag.AlignVCenter)
        self.hero_row.addStretch()

        self.compact_controls = QWidget()
        self.compact_controls.setFixedWidth(COMPACT_CONTROLS_RESERVE_PX)
        cc_policy = self.compact_controls.sizePolicy()
        cc_policy.setRetainSizeWhenHidden(True)
        self.compact_controls.setSizePolicy(cc_policy)
        c_col = QVBoxLayout(self.compact_controls)
        c_col.setContentsMargins(6, 0, 0, 0)
        c_col.setSpacing(4)

        self.expand_btn = QPushButton("⊞")
        self.expand_btn.setProperty("class", "miniBtn")
        self.expand_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.expand_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.expand_btn.clicked.connect(self._toggle_compact_mode)
        c_col.addWidget(self.expand_btn)

        self.compact_min_btn = QPushButton("—")
        self.compact_min_btn.setProperty("class", "miniBtn")
        self.compact_min_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.compact_min_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.compact_min_btn.clicked.connect(self._minimize_to_taskbar)
        c_col.addWidget(self.compact_min_btn)

        self._compact_controls_opacity = QGraphicsOpacityEffect(self.compact_controls)
        self._compact_controls_opacity.setOpacity(0.0)
        self.compact_controls.setGraphicsEffect(self._compact_controls_opacity)
        self.compact_controls.hide()

        self._compact_controls_anim = QVariantAnimation(self)
        self._compact_controls_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._compact_controls_anim.valueChanged.connect(self._on_compact_controls_anim_tick)
        self._compact_controls_anim.finished.connect(self._on_compact_controls_anim_done)

        self.hero_row.addWidget(self.compact_controls, 0, Qt.AlignmentFlag.AlignVCenter)
        self.root_layout.addWidget(self.hero_container)

        self.chart = GlucoseChartWidget(self.i18n)
        self.chart.set_unit(self._unit)
        self.chart.set_chart_mode(self._chart_mode)
        self.chart.set_filters(self._event_filters)
        self.chart.pan_requested.connect(self._pan_chart_by)
        self.root_layout.addWidget(self.chart)

        self.chart_nav_widget = QWidget()
        nav_row = QHBoxLayout(self.chart_nav_widget)
        nav_row.setContentsMargins(2, 0, 2, 0)
        nav_row.setSpacing(6)

        self.pan_prev_btn = QPushButton("‹")
        self.pan_prev_btn.setProperty("class", "navBtn")
        self.pan_prev_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.pan_prev_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pan_prev_btn.clicked.connect(self._on_pan_prev_clicked)
        nav_row.addWidget(self.pan_prev_btn)

        self.pan_range_lbl = QLabel("")
        self.pan_range_lbl.setStyleSheet("font-size: 9px; font-weight: 600; color: #94A8C4;")
        nav_row.addWidget(self.pan_range_lbl)

        self.pan_next_btn = QPushButton("›")
        self.pan_next_btn.setProperty("class", "navBtn")
        self.pan_next_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.pan_next_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pan_next_btn.setEnabled(False)
        self.pan_next_btn.clicked.connect(self._on_pan_next_clicked)
        nav_row.addWidget(self.pan_next_btn)

        nav_row.addStretch()

        self.pan_live_btn = QPushButton()
        self.pan_live_btn.setProperty("class", "livePillBtn")
        self.pan_live_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.pan_live_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pan_live_btn.clicked.connect(self._reset_chart_to_live)
        self.pan_live_btn.hide()
        nav_row.addWidget(self.pan_live_btn)

        self.root_layout.addWidget(self.chart_nav_widget)

        self.avg_stats_frame = QFrame()
        self.avg_stats_frame.setObjectName("avgStatsBar")
        avg_outer = QVBoxLayout(self.avg_stats_frame)
        avg_outer.setContentsMargins(6, 5, 6, 5)
        avg_outer.setSpacing(4)

        self.avg_header_lbl = QLabel()
        self.avg_header_lbl.setStyleSheet("color: #94A8C4; font-size: 8px; font-weight: 700; letter-spacing: 0.6px;")
        avg_outer.addWidget(self.avg_header_lbl)

        avg_row = QHBoxLayout()
        avg_row.setContentsMargins(0, 0, 0, 0)
        avg_row.setSpacing(4)
        self._avg_pills: Dict[str, AvgPillWidget] = {}
        for pkey in AVG_PERIOD_KEYS:
            pill = AvgPillWidget(pkey)
            self._avg_pills[pkey] = pill
            avg_row.addWidget(pill, 1)
        avg_outer.addLayout(avg_row)

        self.avg_drawer = SmoothDrawer(self.avg_stats_frame, duration_ms=190)
        self.avg_drawer.height_changed.connect(self._on_drawer_height_changed)
        self.root_layout.addWidget(self.avg_drawer)

        self.filter_bar_widget = QWidget()
        fbar_lay = QVBoxLayout(self.filter_bar_widget)
        fbar_lay.setContentsMargins(0, 2, 0, 2)
        fbar_lay.setSpacing(4)

        row1 = QHBoxLayout()
        row1.setSpacing(4)
        self._filter_buttons: Dict[str, QPushButton] = {}
        for key in ("carb", "insulin", "exercise", "health", "bgm"):
            btn = QPushButton()
            btn.setProperty("class", "chipBtn")
            btn.setProperty("active", self._event_filters.get(key, True))
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda checked=False, fk=key: self._toggle_event_filter(fk))
            self._filter_buttons[key] = btn
            row1.addWidget(btn)
        fbar_lay.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(4)
        for key in ("source_api", "source_ui"):
            btn = QPushButton()
            btn.setProperty("class", "chipBtn")
            btn.setProperty("active", self._event_filters.get(key, True))
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda checked=False, fk=key: self._toggle_event_filter(fk))
            self._filter_buttons[key] = btn
            row2.addWidget(btn)
        row2.addStretch()
        self.mode_badge_lbl = QLabel("")
        self.mode_badge_lbl.setStyleSheet("font-size: 9px; color: #94A8C4;")
        row2.addWidget(self.mode_badge_lbl)
        fbar_lay.addLayout(row2)

        self.filter_drawer = SmoothDrawer(self.filter_bar_widget, duration_ms=190)
        self.filter_drawer.height_changed.connect(self._on_drawer_height_changed)
        self.root_layout.addWidget(self.filter_drawer)

        self.input_panel = EventInputPanel(self.service.storage, self.i18n)
        self.input_panel.set_unit(self._unit)
        self.input_panel.events_changed.connect(self._on_local_events_changed)
        self.input_panel.layout_resized.connect(self._on_input_panel_resized)
        self.input_drawer = SmoothDrawer(self.input_panel, duration_ms=220)
        self.input_drawer.height_changed.connect(self._on_drawer_height_changed)
        self.root_layout.addWidget(self.input_drawer)

        self.footer_widget = QWidget()
        footer_col = QVBoxLayout(self.footer_widget)
        footer_col.setContentsMargins(0, 0, 0, 0)
        footer_col.setSpacing(6)

        controls_row = QHBoxLayout()
        controls_row.setSpacing(5)

        self.range_track = QFrame()
        self.range_track.setObjectName("rangeTrack")
        rt_lay = QHBoxLayout(self.range_track)
        rt_lay.setContentsMargins(3, 3, 3, 3)
        rt_lay.setSpacing(2)

        self._range_group = QButtonGroup(self)
        self._range_group.setExclusive(True)
        self._range_buttons: Dict[int, QPushButton] = {}
        for h in (1, 3, 6, 12, 24):
            btn = QPushButton(f"{h}h")
            btn.setProperty("class", "rangeBtn")
            btn.setCheckable(True)
            btn.setChecked(h == self._range_hours)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setAutoDefault(False)
            btn.setDefault(False)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._range_group.addButton(btn, h)
            self._range_buttons[h] = btn
            rt_lay.addWidget(btn)
        self._range_group.idClicked.connect(self._set_range_hours)
        controls_row.addWidget(self.range_track)

        controls_row.addStretch()

        self.avg_btn = QPushButton("Σ")
        self.avg_btn.setProperty("class", "toolBtn")
        self.avg_btn.setProperty("active", self._show_averages)
        self.avg_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.avg_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.avg_btn.clicked.connect(self._toggle_show_averages)
        controls_row.addWidget(self.avg_btn)

        self.chart_mode_btn = QPushButton("∿")
        self.chart_mode_btn.setProperty("class", "toolBtn")
        self.chart_mode_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.chart_mode_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.chart_mode_btn.clicked.connect(self._cycle_chart_mode)
        controls_row.addWidget(self.chart_mode_btn)

        self.filter_btn = FilterToolButton("◈")
        self.filter_btn.setProperty("class", "toolBtn")
        self.filter_btn.setProperty("active", self._show_filters)
        self.filter_btn.set_has_hidden_filters(has_hidden_event_filters(self._event_filters))
        self.filter_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.filter_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.filter_btn.clicked.connect(self._toggle_filter_bar)
        controls_row.addWidget(self.filter_btn)

        self.refresh_btn = QPushButton("↻")
        self.refresh_btn.setProperty("class", "toolBtn")
        self.refresh_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh_btn.clicked.connect(self._on_manual_refresh)
        controls_row.addWidget(self.refresh_btn)

        footer_col.addLayout(controls_row)

        meta_strip = QHBoxLayout()
        meta_strip.setContentsMargins(2, 0, 2, 0)
        self.chart_style_hint = QLabel("")
        self.chart_style_hint.setStyleSheet("font-size: 9px; color: #94A8C4;")
        meta_strip.addWidget(self.chart_style_hint)
        meta_strip.addStretch()
        self.sync_label = QLabel("")
        self.sync_label.setStyleSheet("font-size: 9px; color: #94A8C4;")
        meta_strip.addWidget(self.sync_label)
        footer_col.addLayout(meta_strip)

        self.root_layout.addWidget(self.footer_widget)

    def _update_average_stats_ui(self, averages: List[Dict[str, Any]]) -> None:
        t = self.i18n.t
        stats_map: Dict[str, Dict[str, Any]] = {}
        for item in averages:
            stats_map[str(item.get("key", ""))] = item

        for pkey in AVG_PERIOD_KEYS:
            pill = self._avg_pills[pkey]
            pill.lbl_period.setText(t(f"avg_p_{pkey}"))
            item = stats_map.get(pkey)
            period_name = t(f"avg_name_{pkey}")
            if item is not None and item.get("sufficient") and item.get("avg_int") is not None:
                avg_int = int(item["avg_int"])
                avg_mgdl = float(item["avg_mgdl"])
                tir = float(item.get("tir_pct", 0.0))
                cnt = int(item.get("count", 0))
                gmi = item.get("gmi_pct")
                val_color = get_glucose_color(avg_int, stale=False)
                pill_text = format_glucose_value(avg_mgdl, self._unit, precision_mgdl=0)
                tip_avg = format_glucose_value(avg_mgdl, self._unit, precision_mgdl=1)
                pill.lbl_value.setText(pill_text)
                pill.lbl_value.setStyleSheet(f"color: {val_color.name()}; font-weight: 700;")
                bar_col = QColor("#FDBA12")
                if tir < 50.0:
                    bar_col = QColor("#FF453A")
                elif tir < 70.0:
                    bar_col = QColor("#FF9F0A")
                pill.set_bar(tir / 100.0, bar_col)
                if gmi is not None:
                    tip = t("avg_tip_ready_gmi", period=period_name, avg=tip_avg, unit=self._unit, gmi=gmi, tir=tir, n=cnt)
                else:
                    tip = t("avg_tip_ready", period=period_name, avg=tip_avg, unit=self._unit, tir=tir, n=cnt)
                pill.setToolTip(tip)
            else:
                pill.lbl_value.setText("—")
                pill.lbl_value.setStyleSheet("color: #526580;")
                if item is not None:
                    pct = int(item.get("progress_pct", 0))
                    pill.set_bar(float(pct) / 100.0, QColor("#64748B"))
                    tip = t(
                        "avg_tip_pending",
                        period=period_name,
                        pct=pct,
                        have=item.get("have_days", 0.0),
                        need=item.get("min_span_days", 1.5),
                    )
                    pill.setToolTip(tip)
                else:
                    pill.set_bar(0.0, QColor("#475569"))
                    pill.setToolTip(period_name)

    def _invalidate_shadow_cache(self) -> None:
        self._shadow_cache_map.clear()

    def _ensure_shadow_cache(self, card_rect: QRectF, edge: Optional[str], radius: float) -> Optional[QPixmap]:
        w = self.width()
        h = self.height()
        if w < 8 or h < 8 or card_rect.width() < 4.0 or card_rect.height() < 4.0:
            return None
        dpr = max(1.0, float(self.devicePixelRatioF()))
        key = (
            w,
            h,
            round(dpr, 2),
            int(round(card_rect.left())),
            int(round(card_rect.top())),
            int(round(card_rect.width())),
            int(round(card_rect.height())),
            edge,
            round(radius, 1),
        )
        cached = self._shadow_cache_map.get(key)
        if cached is not None:
            return cached
        if len(self._shadow_cache_map) >= 4:
            self._shadow_cache_map.clear()
        rendered = render_smooth_shadow_pixmap(w, h, card_rect, edge, radius, dpr)
        self._shadow_cache_map[key] = rendered
        return rendered

    def _trigger_outer_waves(self, glucose_value: Optional[int]) -> None:
        color = get_wave_color(glucose_value)
        now = time.monotonic()
        for idx in range(3):
            self._outer_waves.append(
                {
                    "start": now + idx * 0.19,
                    "duration": 0.86,
                    "color": color,
                    "phase": idx * 2.1,
                }
            )
        if len(self._outer_waves) > MAX_OUTER_WAVES:
            self._outer_waves = self._outer_waves[-MAX_OUTER_WAVES:]
        if not self._outer_wave_timer.isActive():
            self._outer_wave_timer.start()
        self.update()

    def _tick_outer_waves(self) -> None:
        now = time.monotonic()
        alive: List[Dict[str, Any]] = []
        for w in self._outer_waves:
            if now < w["start"] + w["duration"]:
                alive.append(w)
        self._outer_waves = alive
        if not self._outer_waves:
            self._outer_wave_timer.stop()
        self.update()

    def _paint_morph_frame(self, painter: QPainter, state: Dict[str, Any]) -> None:
        t = float(state["progress"])
        sr: QRectF = state["start_rect"]
        er: QRectF = state["end_rect"]
        cur_x = sr.left() + (er.left() - sr.left()) * t
        cur_y = sr.top() + (er.top() - sr.top()) * t
        cur_w = max(8.0, sr.width() + (er.width() - sr.width()) * t)
        cur_h = max(8.0, sr.height() + (er.height() - sr.height()) * t)
        cur_rect = QRectF(cur_x, cur_y, cur_w, cur_h)
        cur_r = float(state["start_radius"]) + (float(state["end_radius"]) - float(state["start_radius"])) * t

        card_path = build_notch_path(cur_rect, None, cur_r)
        bg_grad = QLinearGradient(0, cur_rect.top(), 0, cur_rect.bottom())
        bg_grad.setColorAt(0.0, QColor(17, 34, 61, 246))
        bg_grad.setColorAt(1.0, QColor(11, 23, 42, 248))
        painter.fillPath(card_path, bg_grad)

        painter.save()
        painter.setClipPath(card_path)
        start_pix: QPixmap = state["start_pix"]
        end_pix: QPixmap = state["end_pix"]

        a_out = max(0.0, 1.0 - t * 1.45)
        if a_out > 0.01 and not start_pix.isNull():
            painter.setOpacity(a_out)
            painter.drawPixmap(QPointF(cur_rect.right() - sr.width(), cur_rect.top()), start_pix)

        a_in = max(0.0, min(1.0, (t - 0.25) / 0.75))
        if a_in > 0.01 and not end_pix.isNull():
            painter.setOpacity(a_in)
            painter.drawPixmap(QPointF(cur_rect.right() - er.width(), cur_rect.top()), end_pix)

        painter.restore()

        ambient = QColor(state["ambient_color"])
        border_grad = QLinearGradient(0, cur_rect.top(), 0, cur_rect.bottom())
        top_b = QColor(ambient)
        top_b.setAlpha(80)
        border_grad.setColorAt(0.0, top_b)
        border_grad.setColorAt(1.0, QColor(176, 192, 214, 30))
        painter.setPen(QPen(border_grad, 1.15))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(card_path)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        if self._morph_state is not None:
            self._paint_morph_frame(painter, self._morph_state)
            return

        card_rect = self.card.visual_rect_in_parent()
        base_radius = self.card.corner_radius
        edge = self._dock_edge

        if not self._ghost_active and self.card._pull_tension <= 0.01:
            rev = self.card._compact_reveal
            if self._compact_mode and edge is None and self.card._compact_controls_reserve > 0.0 and 0.005 < rev < 0.995:
                s0 = self._ensure_shadow_cache(self.card.visual_rect_in_parent_for_reveal(0.0), None, base_radius)
                s1 = self._ensure_shadow_cache(self.card.visual_rect_in_parent_for_reveal(1.0), None, base_radius)
                painter.save()
                if s0 is not None:
                    painter.setOpacity(1.0 - rev)
                    painter.drawPixmap(0, 0, s0)
                if s1 is not None:
                    painter.setOpacity(rev)
                    painter.drawPixmap(0, 0, s1)
                painter.restore()
            else:
                shadow_pix = self._ensure_shadow_cache(card_rect, edge, base_radius)
                if shadow_pix is not None:
                    painter.drawPixmap(0, 0, shadow_pix)

        if not self._outer_waves:
            return

        if self._compact_mode:
            max_spread = 5.2
            stroke_w = 1.5
        else:
            max_spread = 6.8
            stroke_w = 1.75

        painter.save()
        if edge == "top":
            painter.setClipRect(QRectF(0.0, card_rect.top() + 1.5, float(self.width()), float(self.height())))
        elif edge == "left":
            painter.setClipRect(QRectF(card_rect.left() + 1.5, 0.0, float(self.width()), float(self.height())))
        elif edge == "right":
            painter.setClipRect(QRectF(0.0, 0.0, max(0.0, card_rect.right() - 1.5), float(self.height())))

        now = time.monotonic()
        for w in self._outer_waves:
            elapsed = now - w["start"]
            if 0.0 <= elapsed <= w["duration"]:
                prog = elapsed / w["duration"]
                eased = 1.0 - math.pow(1.0 - prog, 2.3)
                vibration = math.sin(prog * math.pi * 6.0 + w["phase"]) * (1.0 - prog) * 0.55
                offset = max(0.6, 0.8 + eased * max_spread + vibration)

                alpha = int(max(0.0, (1.0 - prog) * 195.0))
                glow_alpha = int(max(0.0, (1.0 - prog) * 56.0))

                wl, wt, wr, wb = compute_directional_wave_rect(
                    card_rect.left(),
                    card_rect.top(),
                    card_rect.right(),
                    card_rect.bottom(),
                    offset,
                    edge,
                )
                wave_rect = QRectF(wl, wt, max(1.0, wr - wl), max(1.0, wb - wt))
                wave_radius = base_radius + offset * 0.45
                wave_path = build_notch_path(wave_rect, edge, wave_radius)

                glow_col = QColor(w["color"])
                glow_col.setAlpha(glow_alpha)
                painter.setPen(QPen(glow_col, stroke_w + 2.0))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(wave_path)

                line_col = QColor(w["color"])
                line_col.setAlpha(alpha)
                painter.setPen(QPen(line_col, stroke_w))
                painter.drawPath(wave_path)

        painter.restore()

    def _on_drawer_height_changed(self) -> None:
        self._invalidate_shadow_cache()
        self.root_layout.activate()
        self.outer_layout.activate()
        self.adjustSize()

    def _on_input_panel_resized(self) -> None:
        self.input_drawer.refresh_expanded_height()

    def _start_service(self) -> None:
        cached = self.service.get_cached_payload()
        if cached.get("latest") is not None:
            self._last_seen_reading_epoch = int(cached["latest"]["epoch"])
        self._apply_payload(cached)
        self.service.start()

    def _setup_timers(self) -> None:
        self._clock_timer = QTimer(self)
        self._clock_timer.timeout.connect(self._on_clock_tick)
        self._clock_timer.start(15_000)

    def _on_clock_tick(self) -> None:
        now_wall = time.time()
        elapsed = now_wall - self._last_clock_wall_ts
        self._last_clock_wall_ts = now_wall
        if elapsed > 120.0:
            self.service.request_gap_backfill()
        self._refresh_visual_state()

    def _apply_value_fonts(self) -> None:
        if self._compact_mode:
            if self._dock_edge == "top":
                val_size = max(13, min(26, int(round(self._compact_font_size * 0.84))))
            else:
                val_size = self._compact_font_size
            arrow_size = max(11, int(val_size * 0.68))
        else:
            val_size = 38
            arrow_size = 20

        val_font = QFont("DM Sans", val_size, QFont.Weight.Bold)
        val_font.setStrikeOut(self._is_stale)
        self.value_label.setFont(val_font)

        arrow_font = QFont("Segoe UI Symbol", arrow_size, QFont.Weight.Bold)
        self.arrow_label.setFont(arrow_font)

    def _apply_mode_layout(self) -> None:
        if not self._compact_mode:
            self._dock_edge = None

        self.card.set_dock_edge(self._dock_edge)
        self.card.set_pull_tension(0.0)

        res = ELASTIC_RESERVE_PX
        outer_free = max(6, 16 - res)

        if self._compact_mode:
            self.header_widget.hide()
            self.chart.hide()
            self.chart_nav_widget.hide()
            self.avg_drawer.set_expanded(False, animated=False)
            self.filter_drawer.set_expanded(False, animated=False)
            self.input_drawer.set_expanded(False, animated=False)
            self.footer_widget.hide()
            self.sub_label.hide()
            self.delta_badge.hide()

            self.card.setMinimumWidth(0)
            self.card.setMaximumWidth(16777215)

            self._apply_value_fonts()
            if self._dock_edge in ("left", "right"):
                self.hero_container.hide()
                self.vertical_notch.show()
                self.compact_controls.setFixedWidth(0)
                self._set_compact_controls_revealed(False, animated=False)
                self.card.set_corner_radius(15.0)
                if self._dock_edge == "left":
                    self.outer_layout.setContentsMargins(0, 16, outer_free, 16)
                    self.root_layout.setContentsMargins(6, 18, 8 + res, 18)
                else:
                    self.outer_layout.setContentsMargins(outer_free, 16, 0, 16)
                    self.root_layout.setContentsMargins(8 + res, 18, 6, 18)
                self.root_layout.setSpacing(0)
            elif self._dock_edge == "top":
                self.vertical_notch.hide()
                self.hero_container.show()
                self.compact_dot.show()
                self.compact_controls.setFixedWidth(0)
                self._set_compact_controls_revealed(False, animated=False)
                self.card.set_corner_radius(15.0)
                self.outer_layout.setContentsMargins(16, 0, 16, outer_free)
                self.root_layout.setContentsMargins(24, 5, 24, 7 + res)
                self.root_layout.setSpacing(0)
                self.hero_row.setSpacing(7)
                self.meta_layout.setContentsMargins(0, 0, 0, 0)
            else:
                self.vertical_notch.hide()
                self.hero_container.show()
                self.compact_dot.show()
                self._compact_controls_anim.stop()
                self._compact_controls_revealed = False
                self.compact_controls.setFixedWidth(COMPACT_CONTROLS_RESERVE_PX)
                self._compact_controls_opacity.setOpacity(0.0)
                self.compact_controls.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                self.compact_controls.hide()
                self.card.set_compact_hover_geometry(float(COMPACT_CONTROLS_RESERVE_PX), 0.0)
                self.card.set_corner_radius(18.0)
                self.outer_layout.setContentsMargins(15, 15, 15, 15)
                pad_x = 13
                pad_y = 8
                spacing = 8
                if self._compact_font_size <= 18:
                    pad_x = 11
                    pad_y = 6
                    spacing = 6
                self.root_layout.setContentsMargins(pad_x, pad_y, 8, pad_y)
                self.root_layout.setSpacing(0)
                self.hero_row.setSpacing(spacing)
                self.meta_layout.setContentsMargins(0, 0, 0, 0)
        else:
            self._apply_value_fonts()
            self.vertical_notch.hide()
            self.hero_container.show()
            self.header_widget.show()
            self.chart.show()
            self.chart_nav_widget.show()
            self.avg_drawer.set_expanded(self._show_averages, animated=False)
            self.filter_drawer.set_expanded(self._show_filters, animated=False)
            self.input_drawer.set_expanded(self._show_input_drawer, animated=False)
            self.footer_widget.show()
            self.sub_label.show()

            self.compact_dot.hide()
            self._compact_controls_anim.stop()
            self._compact_controls_revealed = False
            self.compact_controls.setFixedWidth(0)
            self._compact_controls_opacity.setOpacity(0.0)
            self.compact_controls.hide()
            self.card.set_compact_hover_geometry(0.0, 0.0)

            self.outer_layout.setContentsMargins(18, 18, 18, 18)
            self.card.set_corner_radius(22.0)
            self.card.setFixedWidth(348)
            self.root_layout.setContentsMargins(16, 14, 16, 14)
            self.root_layout.setSpacing(10)
            self.hero_row.setSpacing(8)
            self.meta_layout.setContentsMargins(0, 6, 0, 4)

            if self.delta_badge.text() and not self._is_stale:
                self.delta_badge.show()

        self._invalidate_shadow_cache()
        self.card.ensurePolished()
        self.arrow_unit_row.activate()
        self.meta_layout.activate()
        self.hero_row.activate()
        self.root_layout.activate()
        self.outer_layout.activate()
        self.adjustSize()
        hint = self.sizeHint()
        if hint.isValid():
            self.resize(hint)
        self.update()

    def _fit_font_size(self, text: str, family: str, weight: QFont.Weight, start_pt: int, max_w: int, max_h: int) -> QFont:
        pt = start_pt
        while pt > 10:
            f = QFont(family, pt, weight)
            fm = QFontMetrics(f)
            if fm.horizontalAdvance(text) <= max_w and fm.height() <= max_h:
                return f
            pt -= 2
        return QFont(family, 10, weight)

    def _create_dynamic_icon(
        self,
        value: Optional[int],
        arrow: str = "",
        stale: bool = False,
        unit: str = UNIT_MGDL,
    ) -> QIcon:
        base = 128
        pix = QPixmap(base, base)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        if stale or value is None:
            bg_color = QColor("#64748B")
        elif is_glucose_normal(value):
            bg_color = QColor("#FDBA12")
        else:
            bg_color = QColor("#D92D20")
        path = QPainterPath()
        path.addRoundedRect(QRectF(4, 4, base - 8, base - 8), 28, 28)
        p.fillPath(path, bg_color)

        p.setPen(QPen(QColor(255, 255, 255, 65), 3))
        p.drawPath(path)

        normal_yellow = (not stale) and (value is not None) and is_glucose_normal(value)
        if normal_yellow:
            p.setPen(QColor("#0B172A"))
        else:
            p.setPen(QColor("#FFFFFF"))

        if stale:
            f1 = self._fit_font_size("--", "Segoe UI", QFont.Weight.ExtraBold, 44, 104, 58)
            p.setFont(f1)
            p.drawText(QRectF(8, 10, base - 16, 56), Qt.AlignmentFlag.AlignCenter, "--")
            f2 = self._fit_font_size("?", "Segoe UI", QFont.Weight.Bold, 34, 104, 48)
            p.setFont(f2)
            p.drawText(QRectF(8, 66, base - 16, 48), Qt.AlignmentFlag.AlignCenter, "?")
        else:
            val_text = "--"
            if value is not None:
                val_text = format_glucose_value(float(value), unit)
            clean_arrow = arrow.strip()
            if clean_arrow:
                val_f = self._fit_font_size(val_text, "Segoe UI", QFont.Weight.ExtraBold, 46, 104, 62)
                p.setFont(val_f)
                p.drawText(QRectF(8, 10, base - 16, 60), Qt.AlignmentFlag.AlignCenter, val_text)

                arr_f = self._fit_font_size(clean_arrow, "Segoe UI Symbol", QFont.Weight.Bold, 34, 104, 46)
                p.setFont(arr_f)
                p.drawText(QRectF(8, 70, base - 16, 46), Qt.AlignmentFlag.AlignCenter, clean_arrow)
            else:
                val_f = self._fit_font_size(val_text, "Segoe UI", QFont.Weight.ExtraBold, 50, 104, 96)
                p.setFont(val_f)
                p.drawText(QRectF(8, 8, base - 16, base - 16), Qt.AlignmentFlag.AlignCenter, val_text)

        p.end()

        icon = QIcon()
        for s in (16, 24, 32, 48, 64, 128):
            icon.addPixmap(
                pix.scaled(
                    s,
                    s,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        return icon

    def _apply_live_icons(self, value: Optional[int], arrow: str, stale: bool) -> None:
        signature = (value, arrow, stale, self._unit)
        if signature == self._last_icon_signature:
            return
        self._last_icon_signature = signature

        if value is None and not stale:
            live_icon = build_crisp_window_icon(ASSETS_DIR)
            if live_icon.isNull():
                live_icon = self._create_dynamic_icon(None, "", stale=False, unit=self._unit)
        else:
            live_icon = self._create_dynamic_icon(value, arrow, stale=stale, unit=self._unit)
        self.setWindowIcon(live_icon)
        app = QApplication.instance()
        if app is not None:
            app.setWindowIcon(live_icon)
        if hasattr(self, "tray"):
            self.tray.setIcon(live_icon)

    def _build_context_menu(self) -> QMenu:
        t = self.i18n.t
        menu = QMenu(self)
        menu.setStyleSheet(
            '''
            QMenu {
                background-color: #0F2039;
                color: #F8FAFC;
                border: 1px solid rgba(253, 186, 18, 65);
                border-radius: 10px;
                padding: 5px;
            }
            QMenu::item {
                padding: 6px 20px 6px 14px;
                border-radius: 6px;
            }
            QMenu::item:selected {
                background-color: #FDBA12;
                color: #0B172A;
            }
            QMenu::separator {
                height: 1px;
                background: rgba(176, 192, 214, 35);
                margin: 4px 8px;
            }
            '''
        )

        act_show = QAction(t("menu_show"), self)
        act_show.triggered.connect(self._restore_from_anywhere)
        menu.addAction(act_show)

        act_min = QAction(t("menu_minimize"), self)
        act_min.triggered.connect(self._minimize_to_taskbar)
        menu.addAction(act_min)

        act_hide = QAction(t("menu_hide_tray"), self)
        act_hide.triggered.connect(self.hide)
        menu.addAction(act_hide)

        menu.addSeparator()

        act_add = QAction(t("menu_add_event"), self)
        act_add.triggered.connect(self._open_input_drawer)
        menu.addAction(act_add)

        act_settings = QAction(t("menu_settings"), self)
        act_settings.triggered.connect(self._open_settings_dialog)
        menu.addAction(act_settings)

        act_guide = QAction(t("menu_how_to"), self)
        act_guide.triggered.connect(self._open_guide_dialog)
        menu.addAction(act_guide)

        menu.addSeparator()

        act_compact = QAction(t("menu_compact"), self)
        act_compact.setCheckable(True)
        act_compact.setChecked(self._compact_mode)
        act_compact.triggered.connect(self._toggle_compact_mode)
        menu.addAction(act_compact)

        if self._dock_edge is not None:
            act_undock = QAction(t("menu_undock_notch"), self)
            act_undock.triggered.connect(self._undock_to_floating)
            menu.addAction(act_undock)

        act_avg = QAction(t("menu_show_averages"), self)
        act_avg.setCheckable(True)
        act_avg.setChecked(self._show_averages)
        act_avg.triggered.connect(self._toggle_show_averages)
        menu.addAction(act_avg)

        d_cfg_menu = self.config_manager.data.get("forecast_daemon", {})
        if isinstance(d_cfg_menu, dict) and bool(d_cfg_menu.get("enabled", False)):
            act_fc = QAction(t("menu_show_forecast"), self)
            act_fc.setCheckable(True)
            act_fc.setChecked(bool(d_cfg_menu.get("show_on_chart", True)))
            act_fc.triggered.connect(self._toggle_show_forecast)
            menu.addAction(act_fc)

        act_ghost = QAction(t("menu_hover_ghost"), self)
        act_ghost.setCheckable(True)
        act_ghost.setChecked(self._hover_ghost_enabled)
        act_ghost.triggered.connect(self._toggle_hover_ghost)
        menu.addAction(act_ghost)

        font_menu = menu.addMenu(t("menu_font_size", pt=self._compact_font_size))
        act_dec = QAction(t("menu_font_smaller"), self)
        act_dec.triggered.connect(lambda: self._set_compact_font_size(self._compact_font_size - 2))
        font_menu.addAction(act_dec)
        act_inc = QAction(t("menu_font_larger"), self)
        act_inc.triggered.connect(lambda: self._set_compact_font_size(self._compact_font_size + 2))
        font_menu.addAction(act_inc)
        font_menu.addSeparator()
        for pt in COMPACT_FONT_PRESETS:
            act_pt = QAction(f"{pt} pt", self)
            act_pt.setCheckable(True)
            act_pt.setChecked(self._compact_font_size == pt)
            act_pt.triggered.connect(lambda checked=False, size=pt: self._set_compact_font_size(size))
            font_menu.addAction(act_pt)

        style_menu = menu.addMenu(t("menu_chart_style"))
        for mode in CHART_MODES:
            act_m = QAction(t(f"chart_mode_{mode}"), self)
            act_m.setCheckable(True)
            act_m.setChecked(self._chart_mode == mode)
            act_m.triggered.connect(lambda checked=False, cm=mode: self._set_chart_mode(cm))
            style_menu.addAction(act_m)

        pct = int(round(self._opacity * 100))
        op_menu = menu.addMenu(t("menu_opacity", pct=pct))
        for op in OPACITY_PRESETS:
            op_pct = int(round(op * 100))
            if op_pct == 100:
                lbl = t("menu_opacity_full", pct=op_pct)
            else:
                lbl = f"{op_pct}%"
            act_op = QAction(lbl, self)
            act_op.setCheckable(True)
            act_op.setChecked(abs(self._opacity - op) < 0.03)
            act_op.triggered.connect(lambda checked=False, val=op: self._set_opacity(val))
            op_menu.addAction(act_op)

        unit_menu = menu.addMenu(t("menu_unit", unit=self._unit))
        for u_code in VALID_UNITS:
            act_u = QAction(u_code, self)
            act_u.setCheckable(True)
            act_u.setChecked(self._unit == u_code)
            act_u.triggered.connect(lambda checked=False, uc=u_code: self._set_glucose_unit(uc))
            unit_menu.addAction(act_u)

        lang_menu = menu.addMenu(t("menu_language"))
        for lang_item in self.i18n.available_languages():
            code = lang_item["code"]
            act_l = QAction(lang_item["name"], self)
            act_l.setCheckable(True)
            act_l.setChecked(self.i18n.language == code)
            act_l.triggered.connect(lambda checked=False, lc=code: self._switch_language(lc))
            lang_menu.addAction(act_l)

        menu.addSeparator()

        act_pin = QAction(t("menu_pin"), self)
        act_pin.setCheckable(True)
        act_pin.setChecked(self._always_on_top)
        act_pin.triggered.connect(self._toggle_always_on_top)
        menu.addAction(act_pin)

        if sys.platform == "win32" or sys.platform.startswith("linux"):
            act_auto = QAction(t("menu_autostart"), self)
            act_auto.setCheckable(True)
            act_auto.setChecked(is_autostart_enabled())
            act_auto.triggered.connect(lambda checked: set_autostart(checked))
            menu.addAction(act_auto)

        menu.addSeparator()

        act_ref = QAction(t("menu_refresh"), self)
        act_ref.triggered.connect(self._on_manual_refresh)
        menu.addAction(act_ref)

        act_quit = QAction(t("menu_quit"), self)
        act_quit.triggered.connect(self._quit_app)
        menu.addAction(act_quit)

        return menu

    def _setup_tray(self) -> None:
        tray_ico = build_crisp_window_icon(ASSETS_DIR)
        if tray_ico.isNull():
            tray_ico = self._create_dynamic_icon(None, "", stale=False)
        self.tray = QSystemTrayIcon(tray_ico, self)
        self.tray.setToolTip(APP_NAME)
        self._tray_menu = self._build_context_menu()
        self.tray.setContextMenu(self._tray_menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _refresh_tray_menu(self) -> None:
        if hasattr(self, "tray"):
            old_menu = self._tray_menu
            self._tray_menu = self._build_context_menu()
            self.tray.setContextMenu(self._tray_menu)
            if old_menu is not None:
                old_menu.deleteLater()

    def _clamped_target_pos(self, desired_x: int, desired_y: int) -> QPoint:
        screen = self._current_screen(QPoint(desired_x, desired_y))
        if screen is None:
            return QPoint(desired_x, desired_y)
        geo = screen.availableGeometry()
        s_left = geo.left()
        s_top = geo.top()
        s_right = geo.left() + geo.width()
        s_bottom = geo.top() + geo.height()

        if self._dock_edge is not None:
            nx, ny = compute_docked_position(
                self._dock_edge,
                self.width(),
                self.height(),
                s_left,
                s_top,
                s_right,
                s_bottom,
                desired_x,
                desired_y,
            )
            return QPoint(nx, ny)
        nx = clamp_int(desired_x, s_left, s_right - self.width())
        ny = clamp_int(desired_y, s_top, s_bottom - self.height())
        return QPoint(nx, ny)

    def _clamp_window_to_screen(self, desired_x: int, desired_y: int) -> None:
        target = self._clamped_target_pos(desired_x, desired_y)
        self.move(target)

    def _restore_position(self) -> None:
        if "x" in self._state and "y" in self._state:
            self._clamp_window_to_screen(int(self._state["x"]), int(self._state["y"]))
        else:
            screen = QApplication.primaryScreen()
            if screen is not None:
                geo = screen.availableGeometry()
                self.move(geo.right() - self.width() - 24, geo.top() + 24)

    def _switch_language(self, lang_code: str) -> None:
        self.config_manager.data["language"] = lang_code
        self.config_manager.save()
        self.i18n.set_language(lang_code)

    def _set_glucose_unit(self, unit_code: str) -> None:
        resolved = normalize_glucose_unit(unit_code)
        if resolved == self._unit:
            return
        self._unit = resolved
        self.config_manager.data["glucose_unit"] = resolved
        self.config_manager.save()
        self.chart.set_unit(resolved)
        self.input_panel.set_unit(resolved)
        self._update_average_stats_ui(self._latest_payload.get("averages", []))
        self._last_visual_signature = None
        self._last_icon_signature = None
        self._refresh_visual_state()
        self._refresh_tray_menu()

    def _on_pan_prev_clicked(self) -> None:
        step = max(1800, (self._range_hours * 3600) // 2)
        self._pan_chart_by(-step)

    def _on_pan_next_clicked(self) -> None:
        step = max(1800, (self._range_hours * 3600) // 2)
        self._pan_chart_by(step)

    def _reset_chart_to_live(self) -> None:
        self._ghost_guard.record_interaction(time.monotonic())
        if self._chart_pan_offset_sec != 0:
            self._chart_pan_offset_sec = 0
            self._refresh_chart_window()

    def _pan_chart_by(self, delta_seconds: int) -> None:
        self._ghost_guard.record_interaction(time.monotonic())
        now_ep = int(time.time())
        oldest_ep = self.service.storage.get_oldest_reading_epoch()
        candidate = self._chart_pan_offset_sec + int(delta_seconds)
        clamped = clamp_pan_offset_seconds(candidate, self._range_hours, now_ep, oldest_ep)
        if clamped != self._chart_pan_offset_sec:
            self._chart_pan_offset_sec = clamped
            self._refresh_chart_window()

    def _refresh_chart_window(self) -> None:
        t = self.i18n.t
        if self._chart_pan_offset_sec >= 0:
            self._chart_pan_offset_sec = 0
            recent_24h = self._latest_payload.get("recent_24h", [])
            events_24h = self._latest_payload.get("events_24h", [])
            preds = self._latest_payload.get("predictions", [])
            d_cfg = self.config_manager.data.get("forecast_daemon", {})
            show_fc = bool(
                isinstance(d_cfg, dict)
                and d_cfg.get("enabled", False)
                and d_cfg.get("show_on_chart", True)
            )
            self.chart.set_predictions(preds, show_forecast=show_fc)
            self.chart.set_data(recent_24h, events_24h, self._range_hours, end_epoch=None)
            self.pan_next_btn.setEnabled(False)
            self.pan_live_btn.hide()
            self.pan_range_lbl.setText(f"● {t('chart_live_status')}")
            self.pan_range_lbl.setStyleSheet("font-size: 9px; font-weight: 600; color: #94A8C4;")
            return

        now_ep = int(time.time())
        end_ep = now_ep + self._chart_pan_offset_sec
        start_ep = end_ep - self._range_hours * 3600
        hist_readings = self.service.storage.get_readings_range(start_ep, end_ep)
        hist_events = self.service.storage.get_events_range(start_ep, end_ep)
        self.chart.set_data(hist_readings, hist_events, self._range_hours, end_epoch=end_ep)
        self.pan_next_btn.setEnabled(True)
        self.pan_live_btn.show()

        dt_s = datetime.fromtimestamp(start_ep)
        dt_e = datetime.fromtimestamp(end_ep)
        if dt_s.date() == dt_e.date():
            span_txt = f"{dt_e.strftime('%d.%m')} · {dt_s.strftime('%H:%M')}–{dt_e.strftime('%H:%M')}"
        else:
            span_txt = f"{dt_s.strftime('%d.%m %H:%M')} – {dt_e.strftime('%d.%m %H:%M')}"
        self.pan_range_lbl.setText(span_txt)
        self.pan_range_lbl.setStyleSheet("font-size: 9px; font-weight: 700; color: #38BDF8;")

    def _on_language_updated(self, lang_code: str) -> None:
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        t = self.i18n.t
        self.add_event_btn.setToolTip(t("tip_add_event"))
        self.avg_btn.setToolTip(t("tip_averages"))
        self.filter_btn.setToolTip(t("tip_filters"))
        self.chart_mode_btn.setToolTip(t("tip_chart_mode"))
        self.compact_btn.setToolTip(t("tip_compact"))
        self.expand_btn.setToolTip(t("tip_expand"))
        self.refresh_btn.setToolTip(t("tip_refresh"))
        self.settings_btn.setToolTip(t("tip_settings"))
        self.min_btn.setToolTip(t("tip_minimize"))
        self.compact_min_btn.setToolTip(t("tip_minimize"))
        self.close_btn.setToolTip(t("tip_close"))
        self.avg_header_lbl.setText(t("avg_header"))
        self.pan_prev_btn.setToolTip(t("tip_pan_prev"))
        self.pan_next_btn.setToolTip(t("tip_pan_next"))
        self.pan_live_btn.setToolTip(t("tip_pan_live"))
        self.pan_live_btn.setText(f"● {t('chart_live_btn')}")

        self._filter_buttons["carb"].setText(f"◆ {t('filter_carbs')}")
        self._filter_buttons["insulin"].setText(f"▼ {t('filter_insulin')}")
        self._filter_buttons["exercise"].setText(f"■ {t('filter_exercise')}")
        self._filter_buttons["health"].setText(f"✚ {t('filter_health')}")
        self._filter_buttons["bgm"].setText(f"○ {t('filter_bgm')}")
        self._filter_buttons["source_api"].setText(t("filter_source_api"))
        self._filter_buttons["source_ui"].setText(t("filter_source_ui"))

        mode_label = t(f"chart_mode_{self._chart_mode}")
        self.mode_badge_lbl.setText(mode_label)
        self.chart_style_hint.setText(mode_label)

        unit_suffix = "h"
        if self.i18n.language == "tr":
            unit_suffix = "s"
        for h, btn in self._range_buttons.items():
            btn.setText(f"{h}{unit_suffix}")

        self.input_panel.retranslate_ui()
        self._update_average_stats_ui(self._latest_payload.get("averages", []))
        self._last_visual_signature = None
        self._refresh_visual_state()
        self._refresh_chart_window()
        self._refresh_tray_menu()
        self.chart.invalidate_language_cache()

    def _apply_payload(self, payload: Dict[str, Any]) -> None:
        self._latest_payload = payload
        self._has_error = False
        self._error_text = ""

        latest = payload.get("latest")
        recent_24h = payload.get("recent_24h", [])
        events_24h = payload.get("events_24h", [])
        averages = payload.get("averages", [])

        should_pulse = False
        if latest is not None:
            latest_ep = int(latest["epoch"])
            if payload.get("status") == "ok":
                if self._last_seen_reading_epoch is None or latest_ep > self._last_seen_reading_epoch:
                    should_pulse = True
                    self._last_seen_reading_epoch = latest_ep
                elif int(payload.get("new_count", 0)) > 0:
                    should_pulse = True

        self._refresh_chart_window()
        self._update_average_stats_ui(averages)
        self.input_panel.refresh_pending_plans()
        self.input_panel.refresh_recent_logs()

        last_sync = payload.get("last_sync")
        if last_sync:
            self.sync_label.setText(self.i18n.t("synced_at", time=last_sync[11:16]))
        elif payload.get("status") == "cached":
            self.sync_label.setText(self.i18n.t("cached"))

        self._last_visual_signature = None
        self._refresh_visual_state()

        if should_pulse and latest is not None and not self._is_stale:
            val = int(latest["value"])
            self._trigger_outer_waves(val)
            self.chart.trigger_wave(val)

    def _apply_error(self, message: str) -> None:
        self._has_error = True
        self._error_text = message
        self._set_dot_color("#FF453A")
        self.sync_label.setText(self.i18n.t("connection_error"))
        self.sync_label.setToolTip(message)
        self._last_visual_signature = None

    def _set_dot_color(self, hex_color: str) -> None:
        if hex_color == self._current_dot_hex:
            return
        self._current_dot_hex = hex_color
        style = f"color: {hex_color}; font-size: 9px;"
        self.status_dot.setStyleSheet(style)
        self.compact_dot.setStyleSheet(style)

    def _refresh_visual_state(self) -> None:
        t = self.i18n.t
        latest = self._latest_payload.get("latest")
        recent_24h = self._latest_payload.get("recent_24h", [])

        if not latest:
            vis_sig = ("empty", self.i18n.language, self._compact_mode, self._dock_edge, self._compact_font_size)
            if vis_sig == self._last_visual_signature:
                return
            self._last_visual_signature = vis_sig
            self._is_stale = False
            self._apply_value_fonts()
            self.value_label.setText("---")
            self.value_label.setStyleSheet("color: #7D91AD;")
            self.arrow_label.setText("")
            self.sub_label.setText(t("waiting_reading"))
            self.delta_badge.setText("")
            self.delta_badge.hide()
            self.age_label.setText(t("waiting_data"))
            self._set_dot_color("#FDBA12")
            self.card.set_ambient_color(QColor("#FDBA12"))
            self.vertical_notch.set_content(
                "---",
                "",
                QColor("#7D91AD"),
                QColor("#FDBA12"),
                self._compact_font_size,
                False,
                self._dock_edge or "right",
            )
            self._apply_live_icons(None, "", stale=False)
            self.setWindowTitle(format_taskbar_title(None, "", False, t("unit_mgdl"), APP_NAME))
            return

        val = int(latest["value"])
        arrow = str(latest.get("trend_arrow", ""))
        trend_desc = str(latest.get("trend_description", ""))
        age_min = max(0, int(time.time()) - int(latest["epoch"])) // 60
        is_stale = age_min >= STALE_MINUTES

        unit_lbl = self._unit
        val_display = format_glucose_value(float(val), self._unit)
        delta_text = ""
        if not is_stale and len(recent_24h) >= 2:
            prev = recent_24h[-2]
            gap_sec = int(latest["epoch"]) - int(prev["epoch"])
            if 0 < gap_sec <= 1200:
                diff = val - int(prev["value"])
                delta_text = format_glucose_delta(float(diff), self._unit)

        vis_sig = (
            val,
            arrow,
            trend_desc,
            age_min,
            is_stale,
            delta_text,
            self._has_error,
            self.i18n.language,
            self._unit,
            self._compact_mode,
            self._dock_edge,
            self._compact_font_size,
        )
        if vis_sig == self._last_visual_signature:
            return
        self._last_visual_signature = vis_sig

        trend_tr = self.i18n.translate_trend(trend_desc)
        if age_min == 0:
            age_text = t("just_now")
        elif age_min < 60:
            age_text = t("min_ago", m=age_min)
        else:
            age_text = t("hour_min_ago", h=age_min // 60, m=age_min % 60)

        stale_changed = is_stale != self._is_stale
        self._is_stale = is_stale
        if stale_changed:
            self._apply_value_fonts()

        color = get_glucose_color(val, stale=self._is_stale)
        hex_c = color.name()
        self.card.set_ambient_color(color)

        self.value_label.setText(val_display)
        self.value_label.setStyleSheet(f"color: {hex_c};")
        shown_arrow = ""
        if not self._is_stale:
            shown_arrow = arrow
        self.arrow_label.setText(shown_arrow)
        self.arrow_label.setStyleSheet(f"color: {hex_c};")

        self.delta_badge.setText(delta_text)
        if delta_text and not self._compact_mode and not self._is_stale:
            self.delta_badge.show()
        else:
            self.delta_badge.hide()

        dot_hex = "#FDBA12"
        if self._is_stale:
            self.age_label.setText(t("stale_banner", age=age_text))
            self.sub_label.setText(t("stale_sub"))
            self.sub_label.setStyleSheet("color: #FF6961;")
            if self._has_error:
                dot_hex = "#FF453A"
            else:
                dot_hex = "#7D91AD"
            self._set_dot_color(dot_hex)
            self._apply_live_icons(val, arrow, stale=True)
            self.setWindowTitle(format_taskbar_title(val_display, arrow, True, unit_lbl, APP_NAME))
            stale_tip = f"{t('stale_banner', age=age_text)} — {val_display} {unit_lbl}"
            self.tray.setToolTip(stale_tip)
            self.card.setToolTip(stale_tip)
        else:
            self.age_label.setText(age_text)
            if trend_tr:
                self.sub_label.setText(f"{unit_lbl} · {trend_tr}")
            else:
                self.sub_label.setText(unit_lbl)
            self.sub_label.setStyleSheet("color: #B0C0D6;")

            if self._has_error:
                dot_hex = "#FF453A"
            elif age_min > 10:
                dot_hex = "#FF9F0A"
            elif is_glucose_normal(val):
                dot_hex = "#FDBA12"
            else:
                dot_hex = "#FF453A"
            self._set_dot_color(dot_hex)

            self._apply_live_icons(val, arrow, stale=False)
            self.setWindowTitle(format_taskbar_title(val_display, arrow, False, unit_lbl, APP_NAME))
            fresh_tip = f"{APP_NAME}: {val_display} {unit_lbl} {arrow} ({trend_tr}) · {age_text}"
            self.tray.setToolTip(fresh_tip)
            self.card.setToolTip(fresh_tip)

        self.vertical_notch.set_content(
            val_display,
            shown_arrow,
            color,
            QColor(dot_hex),
            self._compact_font_size,
            self._is_stale,
            self._dock_edge or "right",
        )

        if self._compact_mode and not self._dragging and self._morph_state is None:
            self.adjustSize()
            if self._dock_edge is not None:
                self._clamp_window_to_screen(self.x(), self.y())

    def _on_local_events_changed(self) -> None:
        events_24h = self.service.storage.get_recent_events(hours=24, include_future_hours=12)
        averages = self.service.storage.get_average_glucose_stats()
        self._latest_payload["events_24h"] = events_24h
        self._latest_payload["averages"] = averages
        self._refresh_chart_window()
        self._update_average_stats_ui(averages)
        self.input_drawer.refresh_expanded_height()

    def _toggle_input_drawer(self) -> None:
        self._cancel_transient_hover_states()
        self._ghost_guard.record_interaction(time.monotonic())
        self._show_input_drawer = not self._show_input_drawer
        if self._show_input_drawer and self._compact_mode:
            self._compact_mode = False
            self._dock_edge = None
            self._apply_mode_layout()
            self._clamp_window_to_screen(self.x(), self.y())
        self.add_event_btn.setProperty("active", self._show_input_drawer)
        self.add_event_btn.style().unpolish(self.add_event_btn)
        self.add_event_btn.style().polish(self.add_event_btn)
        if self._show_input_drawer:
            self.input_panel.refresh_pending_plans()
            self.input_panel.refresh_recent_logs()
        self.input_drawer.set_expanded(self._show_input_drawer, animated=True)

    def _open_input_drawer(self) -> None:
        self._restore_from_anywhere()
        if not self._show_input_drawer:
            self._toggle_input_drawer()

    def _toggle_filter_bar(self) -> None:
        self._ghost_guard.record_interaction(time.monotonic())
        self._show_filters = not self._show_filters
        self.filter_btn.setProperty("active", self._show_filters)
        self.filter_btn.style().unpolish(self.filter_btn)
        self.filter_btn.style().polish(self.filter_btn)
        if not self._compact_mode:
            self.filter_drawer.set_expanded(self._show_filters, animated=True)
        self._save_state()

    def _toggle_event_filter(self, key: str) -> None:
        self._ghost_guard.record_interaction(time.monotonic())
        current = bool(self._event_filters.get(key, True))
        self._event_filters[key] = not current
        btn = self._filter_buttons[key]
        btn.setProperty("active", self._event_filters[key])
        btn.style().unpolish(btn)
        btn.style().polish(btn)
        self.filter_btn.set_has_hidden_filters(has_hidden_event_filters(self._event_filters))
        self.chart.set_filters(self._event_filters)
        self._save_state()

    def _cycle_chart_mode(self) -> None:
        self._ghost_guard.record_interaction(time.monotonic())
        idx = CHART_MODES.index(self._chart_mode)
        next_mode = CHART_MODES[(idx + 1) % len(CHART_MODES)]
        self._set_chart_mode(next_mode)

    def _set_chart_mode(self, mode: str) -> None:
        if mode not in CHART_MODES:
            return
        self._chart_mode = mode
        self.chart.set_chart_mode(mode)
        label = self.i18n.t(f"chart_mode_{mode}")
        self.mode_badge_lbl.setText(label)
        self.chart_style_hint.setText(label)
        self._refresh_tray_menu()
        self._save_state()

    def _open_guide_dialog(self) -> None:
        self._cancel_transient_hover_states()
        self._ghost_guard.record_interaction(time.monotonic())
        dlg = GuideDialog(self.i18n, ASSETS_GUIDES_DIR, parent=self)
        dlg.exec()

    def _open_settings_dialog(self) -> None:
        self._cancel_transient_hover_states()
        self._ghost_guard.record_interaction(time.monotonic())
        dlg = SettingsDialog(
            config_manager=self.config_manager,
            storage=self.service.storage,
            i18n=self.i18n,
            assets_dir=ASSETS_DIR,
            autostart_getter=is_autostart_enabled,
            autostart_setter=set_autostart,
            parent=self,
        )
        if dlg.exec():
            new_unit = normalize_glucose_unit(self.config_manager.data.get("glucose_unit", UNIT_MGDL))
            self._unit = new_unit
            self.chart.set_unit(new_unit)
            self.input_panel.set_unit(new_unit)
            self._last_icon_signature = None
            self.service.reload_config()
            self.retranslate_ui()
        elif dlg.events_imported or dlg.account_changed:
            self.service.reload_config()
            self._on_local_events_changed()

    def _set_opacity(self, value: float) -> None:
        self._opacity = max(0.30, min(1.0, round(value, 2)))
        if not self._ghost_active:
            self.setWindowOpacity(self._opacity)
        self._refresh_tray_menu()
        self._save_state()

    def _set_compact_font_size(self, size: int) -> None:
        self._compact_font_size = max(12, min(40, int(size)))
        if not self._compact_mode:
            self._compact_mode = True
        self._apply_mode_layout()
        self._last_visual_signature = None
        self._refresh_visual_state()
        self._clamp_window_to_screen(self.x(), self.y())
        self._refresh_tray_menu()
        self._save_state()

    def _set_range_hours(self, hours: int) -> None:
        if hours not in self._range_buttons:
            return
        self._ghost_guard.record_interaction(time.monotonic())
        self._range_hours = hours
        target_btn = self._range_buttons[hours]
        if not target_btn.isChecked():
            target_btn.setChecked(True)
        self.range_track.update()
        if self._chart_pan_offset_sec < 0:
            oldest_ep = self.service.storage.get_oldest_reading_epoch()
            self._chart_pan_offset_sec = clamp_pan_offset_seconds(
                self._chart_pan_offset_sec,
                hours,
                int(time.time()),
                oldest_ep,
            )
        self._refresh_chart_window()
        self._save_state()

    def _on_manual_refresh(self) -> None:
        self._ghost_guard.record_interaction(time.monotonic())
        self.sync_label.setText(self.i18n.t("refreshing"))
        self.service.request_gap_backfill()

    def _toggle_show_forecast(self) -> None:
        self._ghost_guard.record_interaction(time.monotonic())
        d_cfg = self.config_manager.data.setdefault("forecast_daemon", {})
        if isinstance(d_cfg, dict):
            d_cfg["show_on_chart"] = not bool(d_cfg.get("show_on_chart", True))
            self.config_manager.save()
        self._refresh_chart_window()
        self._refresh_tray_menu()

    def _toggle_show_averages(self) -> None:
        self._ghost_guard.record_interaction(time.monotonic())
        self._show_averages = not self._show_averages
        self.avg_btn.setProperty("active", self._show_averages)
        self.avg_btn.style().unpolish(self.avg_btn)
        self.avg_btn.style().polish(self.avg_btn)
        if not self._compact_mode:
            if self._show_averages:
                self._update_average_stats_ui(self.service.storage.get_average_glucose_stats())
            self.avg_drawer.set_expanded(self._show_averages, animated=True)
        self._refresh_tray_menu()
        self._save_state()

    def _toggle_hover_ghost(self) -> None:
        self._hover_ghost_enabled = not self._hover_ghost_enabled
        if not self._hover_ghost_enabled and self._ghost_active:
            self._deactivate_ghost_mode()
        self._refresh_tray_menu()
        self._save_state()

    def _undock_to_floating(self) -> None:
        self._cancel_transient_hover_states()
        if self._dock_edge is None:
            return
        screen = self._current_screen()
        start_pt = self.pos()
        self._dock_edge = None
        self._apply_mode_layout()
        if screen is not None:
            geo = screen.availableGeometry()
            cx = clamp_int(start_pt.x(), geo.left() + 34, geo.left() + geo.width() - self.width() - 34)
            cy = clamp_int(start_pt.y(), geo.top() + 34, geo.top() + geo.height() - self.height() - 34)
            self.move(cx, cy)
        self._refresh_tray_menu()
        self._save_state()

    def _on_morph_tick(self, value: Any) -> None:
        if self._morph_state is not None:
            self._morph_state["progress"] = float(value)
            self.update()

    def _on_morph_finished(self) -> None:
        state = self._morph_state
        self._morph_state = None
        if state is None:
            self._transition_busy = False
            return
        end_win_rect: QRect = state["end_win_rect"]
        self.setUpdatesEnabled(False)
        self.card.show()
        self.outer_layout.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
        self.root_layout.activate()
        self.outer_layout.activate()
        self.adjustSize()
        self.move(end_win_rect.topLeft())
        self._invalidate_shadow_cache()
        self.setUpdatesEnabled(True)
        self._last_visual_signature = None
        self._refresh_visual_state()
        self._refresh_tray_menu()
        self._save_state()
        self._transition_busy = False
        self.update()

    def _toggle_compact_mode(self) -> None:
        self._cancel_transient_hover_states()
        self._end_drag_if_active()
        self._ghost_guard.record_interaction(time.monotonic())
        if self._transition_busy or self._morph_state is not None:
            return
        self._transition_busy = True

        if self._compact_mode and self._dock_edge is None:
            self._set_compact_controls_revealed(False, animated=False)

        start_win_rect = QRect(self.geometry())
        start_vr = self.card.visual_rect().toRect()
        start_vr_parent = self.card.visual_rect_in_parent().toRect()
        start_card_global = start_vr_parent.translated(start_win_rect.topLeft())
        start_pix = self.card.grab(start_vr)
        start_radius = self.card.corner_radius
        ambient_color = QColor(self.card._ambient_color)

        screen = self._current_screen(start_win_rect.center())
        self.setUpdatesEnabled(False)

        self._compact_mode = not self._compact_mode
        if not self._compact_mode:
            self._dock_edge = None
        self._apply_mode_layout()

        new_w = self.width()
        new_h = self.height()
        end_vr = self.card.visual_rect().toRect()
        end_vr_parent = self.card.visual_rect_in_parent().toRect()
        desired_tx = start_card_global.right() - end_vr_parent.right()
        desired_ty = start_card_global.top() - end_vr_parent.top()
        if screen is not None:
            geo = screen.availableGeometry()
            tx = clamp_int(desired_tx, geo.left(), geo.left() + geo.width() - new_w)
            ty = clamp_int(desired_ty, geo.top(), geo.top() + geo.height() - new_h)
        else:
            tx = desired_tx
            ty = desired_ty

        end_win_rect = QRect(tx, ty, new_w, new_h)
        end_card_global = end_vr_parent.translated(end_win_rect.topLeft())
        end_pix = self.card.grab(end_vr)
        end_radius = self.card.corner_radius

        union_rect = start_win_rect.united(end_win_rect)
        start_local = QRectF(start_card_global.translated(-union_rect.topLeft()))
        end_local = QRectF(end_card_global.translated(-union_rect.topLeft()))

        self._morph_state = {
            "start_rect": start_local,
            "end_rect": end_local,
            "start_radius": start_radius,
            "end_radius": end_radius,
            "start_pix": start_pix,
            "end_pix": end_pix,
            "end_win_rect": end_win_rect,
            "ambient_color": ambient_color,
            "progress": 0.0,
        }

        self.outer_layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self.setMinimumSize(0, 0)
        self.setMaximumSize(16777215, 16777215)
        self.card.hide()
        self.setGeometry(union_rect)
        self.setUpdatesEnabled(True)

        self._morph_anim.stop()
        self._morph_anim.setDuration(200)
        self._morph_anim.setStartValue(0.0)
        self._morph_anim.setEndValue(1.0)
        self._morph_anim.start()

    def _toggle_always_on_top(self) -> None:
        self._cancel_transient_hover_states()
        self._always_on_top = not self._always_on_top
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self._always_on_top)
        self.show()
        self.setWindowOpacity(self._opacity)
        self._refresh_tray_menu()
        self._save_state()

    def _minimize_to_taskbar(self) -> None:
        self._cancel_transient_hover_states()
        self._end_drag_if_active()
        self.showMinimized()

    def _restore_from_anywhere(self) -> None:
        self._cancel_transient_hover_states()
        if self.isMinimized():
            self.showNormal()
        elif not self.isVisible():
            self.show()
        self.setWindowOpacity(self._opacity)
        self.setWindowState(
            (self.windowState() & ~Qt.WindowState.WindowMinimized)
            | Qt.WindowState.WindowActive
        )
        self.raise_()
        self.activateWindow()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            if self.isVisible() and not self.isMinimized():
                self.showMinimized()
            else:
                self._restore_from_anywhere()

    def _quit_app(self) -> None:
        self._cancel_transient_hover_states()
        self._end_drag_if_active()
        self._save_state()
        self.service.stop()
        self.tray.hide()
        QApplication.quit()

    def _end_drag_if_active(self) -> None:
        if self._dragging:
            self._dragging = False
            try:
                self.releaseMouse()
            except Exception:
                pass
        self._drag_offset = None
        self._just_undocked_edge = None
        self.card.set_pull_tension(0.0)
        self.update()

    def _cancel_transient_hover_states(self) -> None:
        self._hover_dwell_timer.stop()
        if self._ghost_active:
            self._deactivate_ghost_mode(animated=False)
        if self._dodge_active:
            self._deactivate_notch_dodge(animated=False)

    def _activate_ghost_mode(self) -> None:
        if self._ghost_active or self._dock_edge is not None:
            return
        self._ghost_active = True
        self._ghost_zone = self.frameGeometry().adjusted(-10, -10, 10, 10)
        self._outside_ticks = 0
        set_window_click_through(self, True)
        self._animate_opacity(min(self._opacity, GHOST_OPACITY), duration_ms=190)
        self.update()
        if not self._cursor_watch_timer.isActive():
            self._cursor_watch_timer.start()

    def _deactivate_ghost_mode(self, animated: bool = True) -> None:
        if not self._ghost_active:
            return
        self._ghost_active = False
        self._ghost_zone = None
        self._outside_ticks = 0
        set_window_click_through(self, False)
        if animated:
            self._animate_opacity(self._opacity, duration_ms=190)
        else:
            self._opacity_anim.stop()
            self.setWindowOpacity(self._opacity)
        self.update()
        if not self._dodge_active:
            self._cursor_watch_timer.stop()

    def _activate_notch_dodge(self) -> None:
        if self._dodge_active or not self._compact_mode or self._dock_edge is None or self._transition_busy:
            return
        screen = self._current_screen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        home_edge = self._dock_edge
        home_pos = self.pos()
        trigger_zone = self.frameGeometry().adjusted(-12, -12, 12, 12)

        self._transition_busy = True
        self._dodge_active = True
        self._dodge_home_edge = home_edge
        self._dodge_home_pos = home_pos
        self._dodge_trigger_zone = trigger_zone
        self._outside_ticks = 0

        self._animate_opacity(0.08, duration_ms=90)

        def _finish_dodge() -> None:
            if not self._dodge_active:
                self._transition_busy = False
                return
            if home_edge == "right":
                preview_edge = "left"
            else:
                preview_edge = "right"
            self._dock_edge = preview_edge
            self._apply_mode_layout()
            target_edge, tx, ty = compute_notch_dodge_target(
                home_edge,
                home_pos.x(),
                home_pos.y(),
                self.width(),
                self.height(),
                geo.left(),
                geo.top(),
                geo.left() + geo.width(),
                geo.top() + geo.height(),
            )
            if target_edge != self._dock_edge:
                self._dock_edge = target_edge
                self._apply_mode_layout()
            self.move(tx, ty)
            self._animate_opacity(self._opacity, duration_ms=170)
            self._transition_busy = False
            if not self._cursor_watch_timer.isActive():
                self._cursor_watch_timer.start()

        QTimer.singleShot(95, _finish_dodge)

    def _deactivate_notch_dodge(self, animated: bool = True) -> None:
        if not self._dodge_active:
            return
        home_edge = self._dodge_home_edge
        home_pos = self._dodge_home_pos
        self._dodge_active = False
        self._dodge_home_edge = None
        self._dodge_home_pos = None
        self._dodge_trigger_zone = None
        self._outside_ticks = 0
        if not self._ghost_active:
            self._cursor_watch_timer.stop()

        if home_edge is None or not self._compact_mode:
            self._transition_busy = False
            return

        if not animated:
            self._opacity_anim.stop()
            self._dock_edge = home_edge
            self._apply_mode_layout()
            if home_pos is not None:
                self._clamp_window_to_screen(home_pos.x(), home_pos.y())
            self.setWindowOpacity(self._opacity)
            self._transition_busy = False
            return

        self._transition_busy = True
        self._animate_opacity(0.08, duration_ms=90)

        def _finish_restore() -> None:
            if self._dodge_active or not self._compact_mode:
                self._transition_busy = False
                return
            self._dock_edge = home_edge
            self._apply_mode_layout()
            if home_pos is not None:
                self._clamp_window_to_screen(home_pos.x(), home_pos.y())
            self._animate_opacity(self._opacity, duration_ms=170)
            self._transition_busy = False

        QTimer.singleShot(95, _finish_restore)

    def _on_hover_dwell_timeout(self) -> None:
        if self._dragging or self._menu_open or self._transition_busy:
            return
        if QApplication.mouseButtons() != Qt.MouseButton.NoButton:
            return
        cur = QCursor.pos()
        if not self.frameGeometry().contains(cur):
            return
        if self._compact_mode and self._dock_edge is not None:
            self._activate_notch_dodge()
            return

        now = time.monotonic()
        hovering_ctrl = self._is_hovering_interactive_control(cur)
        has_focus = self._has_input_widget_focus()
        if self._ghost_guard.can_activate_ghost(
            now=now,
            hover_ghost_enabled=self._hover_ghost_enabled,
            dock_edge=self._dock_edge,
            is_compact=self._compact_mode,
            hovering_control=hovering_ctrl,
            drawer_open=self._show_input_drawer,
            menu_open=self._menu_open,
            dragging=self._dragging,
            has_input_focus=has_focus,
        ):
            self._activate_ghost_mode()
        elif self._hover_ghost_enabled and self._dock_edge is None and not self._show_input_drawer:
            rem = self._ghost_guard.remaining_delay_ms(now)
            if rem > 0:
                self._hover_dwell_timer.start(max(120, rem))

    def _poll_cursor_restore(self) -> None:
        cur = QCursor.pos()
        if self._ghost_active:
            if self._ghost_zone is not None and self._ghost_zone.contains(cur):
                self._outside_ticks = 0
            else:
                self._outside_ticks += 1
                if self._outside_ticks >= 3:
                    self._deactivate_ghost_mode(animated=True)
            return

        if self._dodge_active:
            if self._dodge_trigger_zone is not None and self._dodge_trigger_zone.contains(cur):
                self._outside_ticks = 0
            else:
                self._outside_ticks += 1
                if self._outside_ticks >= 3:
                    self._deactivate_notch_dodge(animated=True)
            return

        self._cursor_watch_timer.stop()

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        cur = QCursor.pos()
        self._ghost_guard.reset_hover_anchor(cur.x(), cur.y(), time.monotonic())
        if (
            self._compact_mode
            and self._dock_edge is None
            and not self._dragging
            and self._morph_state is None
        ):
            self._set_compact_controls_revealed(True, animated=True)
        self._schedule_hover_timer()

    def leaveEvent(self, event) -> None:
        self._hover_dwell_timer.stop()
        self._ghost_guard.clear_hover()
        if self._compact_mode and self._dock_edge is None and not self._dragging and not self._menu_open:
            self._set_compact_controls_revealed(False, animated=True)
        super().leaveEvent(event)

    def hideEvent(self, event) -> None:
        self._end_drag_if_active()
        super().hideEvent(event)

    def contextMenuEvent(self, event) -> None:
        self._hover_dwell_timer.stop()
        self._ghost_guard.record_interaction(time.monotonic())
        self._menu_open = True
        try:
            menu = self._build_context_menu()
            menu.exec(event.globalPos())
        finally:
            self._menu_open = False
            self._ghost_guard.record_interaction(time.monotonic())

    def wheelEvent(self, event) -> None:
        self._ghost_guard.record_interaction(time.monotonic())
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            step = -0.05
            if delta > 0:
                step = 0.05
            self._set_opacity(self._opacity + step)
            event.accept()
            return
        super().wheelEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._hover_dwell_timer.stop()
            self._end_drag_if_active()
            self._toggle_compact_mode()
            event.accept()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            if self._morph_state is not None:
                return
            self._hover_dwell_timer.stop()
            self._ghost_guard.record_interaction(time.monotonic())
            if self._dodge_active:
                self._deactivate_notch_dodge(animated=False)
            self._just_undocked_edge = None
            self._pending_menu_refresh = False
            if self._compact_mode and self._dock_edge is None and self._compact_controls_revealed:
                self._set_compact_controls_revealed(False, animated=True)
            self._dragging = True
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self.grabMouse()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if not self._dragging or self._drag_offset is None:
            return
        if not (event.buttons() & Qt.MouseButton.LeftButton):
            self._end_drag_if_active()
            return
        global_pt = event.globalPosition().toPoint()
        screen = self._current_screen(global_pt)
        if screen is None:
            self.move(global_pt - self._drag_offset)
            event.accept()
            return

        geo = screen.availableGeometry()
        s_left = geo.left()
        s_top = geo.top()
        s_right = geo.left() + geo.width()
        s_bottom = geo.top() + geo.height()

        if self._compact_mode and self._dock_edge is not None:
            if should_undock_from_edge(
                self._dock_edge,
                global_pt.x(),
                global_pt.y(),
                s_left,
                s_top,
                s_right,
                s_bottom,
            ):
                prev_edge = self._dock_edge
                self.setUpdatesEnabled(False)
                self._dock_edge = None
                self._just_undocked_edge = prev_edge
                self._apply_mode_layout()
                vr = self.card.visual_rect_in_parent()
                self._drag_offset = QPoint(int(round(vr.center().x())), int(round(vr.center().y())))
                self.move(global_pt - self._drag_offset)
                self._pending_menu_refresh = True
                self.setUpdatesEnabled(True)
                self.repaint()
            else:
                tension = compute_pull_tension(
                    self._dock_edge,
                    global_pt.x(),
                    global_pt.y(),
                    s_left,
                    s_top,
                    s_right,
                    s_bottom,
                )
                self.card.set_pull_tension(tension)
                self.update()
                raw_pos = global_pt - self._drag_offset
                nx, ny = compute_docked_position(
                    self._dock_edge,
                    self.width(),
                    self.height(),
                    s_left,
                    s_top,
                    s_right,
                    s_bottom,
                    raw_pos.x(),
                    raw_pos.y(),
                )
                self.move(nx, ny)
            event.accept()
            return

        new_pos = global_pt - self._drag_offset
        if self._compact_mode:
            cg = self.card.visual_rect_in_parent()
            c_left = int(round(new_pos.x() + cg.left()))
            c_top = int(round(new_pos.y() + cg.top()))
            c_right = int(round(c_left + cg.width()))
            c_bottom = int(round(c_top + cg.height()))
            snap_edge = detect_snap_edge(
                c_left,
                c_top,
                c_right,
                c_bottom,
                s_left,
                s_top,
                s_right,
                s_bottom,
            )
            if self._just_undocked_edge is not None and snap_edge != self._just_undocked_edge:
                self._just_undocked_edge = None

            if snap_edge is not None and snap_edge != self._just_undocked_edge:
                self.setUpdatesEnabled(False)
                self._dock_edge = snap_edge
                self._apply_mode_layout()
                nx, ny = compute_docked_position(
                    snap_edge,
                    self.width(),
                    self.height(),
                    s_left,
                    s_top,
                    s_right,
                    s_bottom,
                    global_pt.x() - self.width() // 2,
                    global_pt.y() - self.height() // 2,
                )
                self.move(nx, ny)
                self._drag_offset = global_pt - self.frameGeometry().topLeft()
                self._pending_menu_refresh = True
                self.setUpdatesEnabled(True)
                self.repaint()
                event.accept()
                return

        self.move(new_pos)
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if self._dragging or self._drag_offset is not None:
            self._end_drag_if_active()
            if self._compact_mode and self._dock_edge is not None:
                self._clamp_window_to_screen(self.x(), self.y())
            self._ghost_guard.record_interaction(time.monotonic())
            if self._pending_menu_refresh:
                self._pending_menu_refresh = False
                self._refresh_tray_menu()
            self._save_state()
            event.accept()


def acquire_single_instance_mutex() -> Optional[Any]:
    if sys.platform == "win32":
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.CreateMutexW(None, False, SINGLE_INSTANCE_MUTEX)
        if not handle:
            return None
        if ctypes.get_last_error() == 183:
            kernel32.CloseHandle(handle)
            return None
        return handle
    if fcntl is not None:
        LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
        fp = LOCK_FILE.open("w", encoding="utf-8")
        try:
            fcntl.flock(fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            fp.write(str(os.getpid()))
            fp.flush()
            return fp
        except OSError:
            fp.close()
            return None
    return 1


def release_single_instance_mutex(handle: Optional[Any]) -> None:
    if sys.platform == "win32" and handle:
        ctypes.WinDLL("kernel32", use_last_error=True).CloseHandle(handle)
    elif handle is not None and hasattr(handle, "close"):
        try:
            if fcntl is not None:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            handle.close()
        except OSError:
            pass


def send_ipc_command(command: bytes = b"SHOW") -> bool:
    for _ in range(5):
        sock = QLocalSocket()
        sock.connectToServer(SINGLE_INSTANCE_SERVER)
        if sock.waitForConnected(150):
            sock.write(command)
            sock.flush()
            sock.waitForBytesWritten(150)
            sock.disconnectFromServer()
            return True
        time.sleep(0.1)
    return False


def start_single_instance_server(
    app: QApplication,
    on_activate,
    on_quit,
    ipc_token: str,
) -> QLocalServer:
    QLocalServer.removeServer(SINGLE_INSTANCE_SERVER)
    server = QLocalServer(app)
    expected_quit = f"QUIT:{ipc_token}".encode("ascii")

    def _on_new_connection() -> None:
        while server.hasPendingConnections():
            client = server.nextPendingConnection()
            cmd = b""
            if client is not None:
                client.waitForReadyRead(100)
                cmd = bytes(client.read(MAX_IPC_PAYLOAD_BYTES)).strip()
                client.disconnectFromServer()
                client.deleteLater()
            if cmd and secrets.compare_digest(cmd, expected_quit):
                on_quit()
            elif cmd == b"SHOW" or not cmd:
                on_activate()

    server.newConnection.connect(_on_new_connection)
    server.listen(SINGLE_INSTANCE_SERVER)
    app.aboutToQuit.connect(server.close)
    return server


def main() -> None:
    set_windows_app_id()
    configure_hidpi_app()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )
    app = QApplication(sys.argv)

    mutex_handle = acquire_single_instance_mutex()
    if mutex_handle is None:
        send_ipc_command(b"SHOW")
        sys.exit(0)

    app.setQuitOnLastWindowClosed(False)

    config_manager = ConfigManager(CONFIG_FILE)
    i18n = I18nManager(str(DICTIONARY_FILE), configured_lang=str(config_manager.data.get("language", "auto")))

    if not config_manager.has_valid_connection():
        login = LoginDialog(config_manager, i18n, ASSETS_DIR, allow_cancel=False)
        if not login.exec():
            release_single_instance_mutex(mutex_handle)
            sys.exit(0)

    widget = GlucoseWidget(config_manager, i18n)
    ipc_token = load_or_create_ipc_token(BASE_DIR)
    _ipc_server = start_single_instance_server(app, widget._restore_from_anywhere, widget._quit_app, ipc_token)
    app.aboutToQuit.connect(lambda: release_single_instance_mutex(mutex_handle))

    widget.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
