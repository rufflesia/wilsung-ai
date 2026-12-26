import ctypes
import json
import logging
import math
import os
import secrets
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PyQt6.QtCore import (
    QEasingCurve,
    QObject,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRectF,
    Qt,
    QTimer,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QAction,
    QColor,
    QFont,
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
    QApplication,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QLayout,
    QMenu,
    QPushButton,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from wilsung_ai.branding import (
    APP_TAGLINE,
    LINUX_DESKTOP_ID,
    APP_NAME,
    APP_USER_MODEL_ID,
    AUTOSTART_APP_NAME,
    AUTOSTART_REG_PATH,
    LEGACY_AUTOSTART_NAMES,
    SINGLE_INSTANCE_MUTEX,
    SINGLE_INSTANCE_SERVER,
)
from wilsung_ai.ui.chart_widget import (
    CHART_MODES,
    GlucoseChartWidget,
    get_glucose_color,
    get_wave_color,
    is_glucose_normal,
)
from wilsung_ai.config_manager import ConfigManager
from wilsung_ai.dexcom_service import DexcomService
from wilsung_ai.ui.event_input_panel import EventInputPanel
from wilsung_ai.ui.guide_dialog import GuideDialog
from wilsung_ai.ui.hidpi import build_crisp_window_icon, configure_hidpi_app
from wilsung_ai.i18n import I18nManager
from wilsung_ai.ui.login_dialog import LoginDialog
from wilsung_ai.ui.settings_dialog import SettingsDialog
from wilsung_ai.ui.smooth_drawer import SmoothDrawer

from wilsung_ai.paths import get_assets_dir, get_data_dir, get_dictionary_path
from wilsung_ai.security import load_or_create_ipc_token, write_restricted_bytes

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
APP_ICON_FILE = ASSETS_DIR / "wilsung_ai.ico"
APP_LOGO_PNG = ASSETS_DIR / "wilsung_ai_logo.png"

STATE_FILE = BASE_DIR / "widget_state.json"
CONFIG_FILE = BASE_DIR / "config.json"
LOCK_FILE = BASE_DIR / "wilsung_ai.lock"

STALE_MINUTES = 15
MAX_OUTER_WAVES = 6
MAX_IPC_PAYLOAD_BYTES = 128
OPACITY_PRESETS = [1.0, 0.85, 0.70, 0.55, 0.40]
COMPACT_FONT_PRESETS = [14, 18, 22, 28, 34]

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
                    icon_val = "wilsung-ai"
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


class ServiceBridge(QObject):
    updated = pyqtSignal(dict)
    errored = pyqtSignal(str)


class BrandCardFrame(QFrame):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._ambient_color = QColor("#FDBA12")
        self._corner_radius = 22.0

    def set_ambient_color(self, color: QColor) -> None:
        if color != self._ambient_color:
            self._ambient_color = QColor(color)
            self.update()

    def set_corner_radius(self, radius: float) -> None:
        if radius != self._corner_radius:
            self._corner_radius = float(radius)
            self.update()

    @property
    def corner_radius(self) -> float:
        return self._corner_radius

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        clip_path = QPainterPath()
        clip_path.addRoundedRect(rect, self._corner_radius, self._corner_radius)

        bg_grad = QLinearGradient(0, rect.top(), 0, rect.bottom())
        bg_grad.setColorAt(0.0, QColor(17, 34, 61, 246))
        bg_grad.setColorAt(1.0, QColor(11, 23, 42, 248))
        painter.fillPath(clip_path, bg_grad)

        painter.save()
        painter.setClipPath(clip_path)

        origin = QPointF(72.0, 68.0)
        if self.height() < 120:
            origin = QPointF(self.width() * 0.35, self.height() * 0.5)

        bloom = QRadialGradient(origin, 130.0)
        c_in = QColor(self._ambient_color)
        c_in.setAlpha(28)
        c_out = QColor(self._ambient_color)
        c_out.setAlpha(0)
        bloom.setColorAt(0.0, c_in)
        bloom.setColorAt(1.0, c_out)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bloom)
        painter.drawRect(rect)

        painter.restore()

        border_grad = QLinearGradient(0, rect.top(), 0, rect.bottom())
        top_border = QColor(self._ambient_color)
        top_border.setAlpha(72)
        border_grad.setColorAt(0.0, top_border)
        border_grad.setColorAt(1.0, QColor(176, 192, 214, 24))
        painter.setPen(QPen(border_grad, 1.1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(clip_path)


class GlucoseWidget(QWidget):
    def __init__(self, config_manager: ConfigManager, i18n: I18nManager):
        super().__init__()
        self.config_manager = config_manager
        self.i18n = i18n
        self._state = self._load_state()

        self._always_on_top: bool = bool(self._state.get("always_on_top", True))
        self._compact_mode: bool = bool(self._state.get("compact_mode", False))
        self._range_hours: int = int(self._state.get("range_hours", 3))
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

        self._drag_offset: Optional[QPoint] = None
        self._latest_payload: Dict[str, Any] = {}
        self._has_error: bool = False
        self._error_text: str = ""
        self._is_stale: bool = False
        self._last_icon_signature: Optional[Tuple[Any, ...]] = None
        self._last_seen_reading_epoch: Optional[int] = None
        self._tray_menu: Optional[QMenu] = None

        self._outer_waves: List[Dict[str, Any]] = []
        self._outer_wave_timer = QTimer(self)
        self._outer_wave_timer.setInterval(33)
        self._outer_wave_timer.timeout.connect(self._tick_outer_waves)

        self._setup_window()
        self._setup_service_before_ui()
        self._build_ui()
        self._apply_mode_layout()
        self._setup_tray()
        self._start_service()
        self._setup_timers()
        self._restore_position()
        self.retranslate_ui()
        self.i18n.subscribe(self._on_language_updated)

        self.setWindowOpacity(0.0)
        self._fade_anim = QPropertyAnimation(self, b"windowOpacity")
        self._fade_anim.setDuration(240)
        self._fade_anim.setStartValue(0.0)
        self._fade_anim.setEndValue(self._opacity)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade_anim.start()

    def _load_state(self) -> Dict[str, Any]:
        if STATE_FILE.exists():
            try:
                return json.loads(STATE_FILE.read_text(encoding="utf-8"))
            except Exception:
                return {}
        return {}

    def _save_state(self) -> None:
        payload = {
            "x": self.x(),
            "y": self.y(),
            "always_on_top": self._always_on_top,
            "compact_mode": self._compact_mode,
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
            }
            QPushButton.rangeBtn:hover {
                color: #F8FAFC;
            }
            QPushButton.rangeBtn[active="true"] {
                background-color: #FDBA12;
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
            }
            QPushButton.chipBtn[active="true"] {
                background-color: rgba(253, 186, 18, 30);
                color: #FDBA12;
                border: 1px solid rgba(253, 186, 18, 95);
            }
            '''
        )

        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(24)
        shadow.setOffset(0, 8)
        shadow.setColor(QColor(4, 10, 22, 165))
        self.card.setGraphicsEffect(shadow)
        self.outer_layout.addWidget(self.card)

        self.root_layout = QVBoxLayout(self.card)
        self.root_layout.setContentsMargins(16, 14, 16, 14)
        self.root_layout.setSpacing(10)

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
        self.add_event_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_event_btn.clicked.connect(self._toggle_input_drawer)
        top_row.addWidget(self.add_event_btn)

        self.compact_btn = QPushButton("⊟")
        self.compact_btn.setProperty("class", "iconBtn")
        self.compact_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.compact_btn.clicked.connect(self._toggle_compact_mode)
        top_row.addWidget(self.compact_btn)

        self.settings_btn = QPushButton("⚙")
        self.settings_btn.setProperty("class", "iconBtn")
        self.settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.settings_btn.clicked.connect(self._open_settings_dialog)
        top_row.addWidget(self.settings_btn)

        self.min_btn = QPushButton("—")
        self.min_btn.setProperty("class", "iconBtn")
        self.min_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.min_btn.clicked.connect(self._minimize_to_taskbar)
        top_row.addWidget(self.min_btn)

        self.close_btn = QPushButton("×")
        self.close_btn.setProperty("class", "iconBtn")
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.clicked.connect(self._quit_app)
        top_row.addWidget(self.close_btn)

        self.root_layout.addWidget(self.header_widget)

        self.hero_row = QHBoxLayout()
        self.hero_row.setSpacing(8)

        self.compact_dot = QLabel("●")
        self.compact_dot.setStyleSheet("color: #7D91AD; font-size: 9px;")
        self.hero_row.addWidget(self.compact_dot)

        self.value_label = QLabel("---")
        self.hero_row.addWidget(self.value_label)

        self.meta_widget = QWidget()
        self.meta_layout = QVBoxLayout(self.meta_widget)
        self.meta_layout.setSpacing(2)
        self.meta_layout.setContentsMargins(0, 6, 0, 4)

        arrow_unit_row = QHBoxLayout()
        arrow_unit_row.setSpacing(6)

        self.arrow_label = QLabel("")
        arrow_unit_row.addWidget(self.arrow_label)

        self.delta_badge = QLabel("")
        self.delta_badge.setFont(QFont("DM Sans", 9, QFont.Weight.DemiBold))
        self.delta_badge.setStyleSheet(
            "background-color: rgba(253, 186, 18, 22); "
            "color: #F8FAFC; "
            "border: 1px solid rgba(253, 186, 18, 45); "
            "border-radius: 8px; padding: 2px 7px;"
        )
        self.delta_badge.hide()
        arrow_unit_row.addWidget(self.delta_badge)
        arrow_unit_row.addStretch()

        self.meta_layout.addLayout(arrow_unit_row)

        self.sub_label = QLabel()
        self.sub_label.setFont(QFont("DM Sans", 9))
        self.sub_label.setStyleSheet("color: #B0C0D6;")
        self.meta_layout.addWidget(self.sub_label)

        self.hero_row.addWidget(self.meta_widget)
        self.hero_row.addStretch()

        self.compact_controls = QWidget()
        c_col = QVBoxLayout(self.compact_controls)
        c_col.setContentsMargins(4, 0, 0, 0)
        c_col.setSpacing(4)

        self.expand_btn = QPushButton("⊞")
        self.expand_btn.setProperty("class", "miniBtn")
        self.expand_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.expand_btn.clicked.connect(self._toggle_compact_mode)
        c_col.addWidget(self.expand_btn)

        self.compact_min_btn = QPushButton("—")
        self.compact_min_btn.setProperty("class", "miniBtn")
        self.compact_min_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.compact_min_btn.clicked.connect(self._minimize_to_taskbar)
        c_col.addWidget(self.compact_min_btn)

        self.hero_row.addWidget(self.compact_controls)
        self.root_layout.addLayout(self.hero_row)

        self.chart = GlucoseChartWidget(self.i18n)
        self.chart.set_chart_mode(self._chart_mode)
        self.chart.set_filters(self._event_filters)
        self.root_layout.addWidget(self.chart)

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
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda checked=False, fk=key: self._toggle_event_filter(fk))
            self._filter_buttons[key] = btn
            row2.addWidget(btn)
        row2.addStretch()
        self.mode_badge_lbl = QLabel("")
        self.mode_badge_lbl.setStyleSheet("font-size: 9px; color: #7D91AD;")
        row2.addWidget(self.mode_badge_lbl)
        fbar_lay.addLayout(row2)

        self.filter_drawer = SmoothDrawer(self.filter_bar_widget, duration_ms=190)
        self.filter_drawer.height_changed.connect(self._on_drawer_height_changed)
        self.root_layout.addWidget(self.filter_drawer)

        self.input_panel = EventInputPanel(self.service.storage, self.i18n)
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
        controls_row.setSpacing(6)

        range_track = QFrame()
        range_track.setObjectName("rangeTrack")
        rt_lay = QHBoxLayout(range_track)
        rt_lay.setContentsMargins(3, 3, 3, 3)
        rt_lay.setSpacing(2)

        self._range_buttons: Dict[int, QPushButton] = {}
        for h in (1, 3, 6, 12, 24):
            btn = QPushButton(f"{h}h")
            btn.setProperty("class", "rangeBtn")
            btn.setProperty("active", h == self._range_hours)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda checked=False, hrs=h: self._set_range_hours(hrs))
            self._range_buttons[h] = btn
            rt_lay.addWidget(btn)
        controls_row.addWidget(range_track)

        controls_row.addStretch()

        self.chart_mode_btn = QPushButton("∿")
        self.chart_mode_btn.setProperty("class", "toolBtn")
        self.chart_mode_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.chart_mode_btn.clicked.connect(self._cycle_chart_mode)
        controls_row.addWidget(self.chart_mode_btn)

        self.filter_btn = QPushButton("◈")
        self.filter_btn.setProperty("class", "toolBtn")
        self.filter_btn.setProperty("active", self._show_filters)
        self.filter_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.filter_btn.clicked.connect(self._toggle_filter_bar)
        controls_row.addWidget(self.filter_btn)

        self.refresh_btn = QPushButton("↻")
        self.refresh_btn.setProperty("class", "toolBtn")
        self.refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh_btn.clicked.connect(self._on_manual_refresh)
        controls_row.addWidget(self.refresh_btn)

        footer_col.addLayout(controls_row)

        meta_strip = QHBoxLayout()
        meta_strip.setContentsMargins(2, 0, 2, 0)
        self.chart_style_hint = QLabel("")
        self.chart_style_hint.setStyleSheet("font-size: 8px; color: #7D91AD;")
        meta_strip.addWidget(self.chart_style_hint)
        meta_strip.addStretch()
        self.sync_label = QLabel("")
        self.sync_label.setStyleSheet("font-size: 8px; color: #7D91AD;")
        meta_strip.addWidget(self.sync_label)
        footer_col.addLayout(meta_strip)

        self.root_layout.addWidget(self.footer_widget)

    def _trigger_outer_waves(self, glucose_value: Optional[int]) -> None:
        color = get_wave_color(glucose_value)
        now = time.monotonic()
        for idx in range(3):
            self._outer_waves.append(
                {
                    "start": now + idx * 0.19,
                    "duration": 0.92,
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

    def paintEvent(self, event) -> None:
        if not self._outer_waves:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        card_rect = QRectF(self.card.geometry())
        base_radius = self.card.corner_radius

        if self._compact_mode:
            max_spread = 9.0
            stroke_w = 1.6
        else:
            max_spread = 12.5
            stroke_w = 1.9

        now = time.monotonic()
        for w in self._outer_waves:
            elapsed = now - w["start"]
            if 0.0 <= elapsed <= w["duration"]:
                prog = elapsed / w["duration"]
                eased = 1.0 - math.pow(1.0 - prog, 2.3)
                vibration = math.sin(prog * math.pi * 6.0 + w["phase"]) * (1.0 - prog) * 0.9
                offset = max(0.8, 1.0 + eased * max_spread + vibration)

                alpha = int(max(0.0, (1.0 - prog) * 205.0))
                glow_alpha = int(max(0.0, (1.0 - prog) * 62.0))

                wave_rect = card_rect.adjusted(-offset, -offset, offset, offset)
                wave_radius = base_radius + offset * 0.65

                glow_col = QColor(w["color"])
                glow_col.setAlpha(glow_alpha)
                painter.setPen(QPen(glow_col, stroke_w + 2.4))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(wave_rect, wave_radius, wave_radius)

                line_col = QColor(w["color"])
                line_col.setAlpha(alpha)
                painter.setPen(QPen(line_col, stroke_w))
                painter.drawRoundedRect(wave_rect, wave_radius, wave_radius)

    def _on_drawer_height_changed(self) -> None:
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
        self._clock_timer.timeout.connect(self._refresh_visual_state)
        self._clock_timer.start(15_000)

    def _apply_value_fonts(self) -> None:
        if self._compact_mode:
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
        if self._compact_mode:
            self.header_widget.hide()
            self.chart.hide()
            self.filter_drawer.set_expanded(False, animated=False)
            self.input_drawer.set_expanded(False, animated=False)
            self.footer_widget.hide()
            self.sub_label.hide()
            self.delta_badge.hide()

            self.compact_dot.show()
            self.compact_controls.show()

            self.outer_layout.setContentsMargins(15, 15, 15, 15)
            self.card.set_corner_radius(18.0)
            self.card.setMinimumWidth(0)
            self.card.setMaximumWidth(16777215)
            pad_x = 12
            pad_y = 8
            spacing = 8
            if self._compact_font_size <= 18:
                pad_x = 10
                pad_y = 6
                spacing = 6
            self.root_layout.setContentsMargins(pad_x, pad_y, 8, pad_y)
            self.root_layout.setSpacing(0)
            self.hero_row.setSpacing(spacing)
            self.meta_layout.setContentsMargins(0, 0, 0, 0)
        else:
            self.header_widget.show()
            self.chart.show()
            self.filter_drawer.set_expanded(self._show_filters, animated=False)
            self.input_drawer.set_expanded(self._show_input_drawer, animated=False)
            self.footer_widget.show()
            self.sub_label.show()

            self.compact_dot.hide()
            self.compact_controls.hide()

            self.outer_layout.setContentsMargins(18, 18, 18, 18)
            self.card.set_corner_radius(22.0)
            self.card.setFixedWidth(348)
            self.root_layout.setContentsMargins(16, 14, 16, 14)
            self.root_layout.setSpacing(10)
            self.hero_row.setSpacing(8)
            self.meta_layout.setContentsMargins(0, 6, 0, 4)

            if self.delta_badge.text() and not self._is_stale:
                self.delta_badge.show()

        self._apply_value_fonts()
        self.adjustSize()

    def _create_dynamic_icon(
        self,
        value: Optional[int],
        arrow: str = "",
        stale: bool = False,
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
            p.setFont(QFont("Segoe UI", 46, QFont.Weight.ExtraBold))
            p.drawText(QRectF(0, 6, base, 64), Qt.AlignmentFlag.AlignCenter, "--")
            p.setFont(QFont("Segoe UI", 36, QFont.Weight.Bold))
            p.drawText(QRectF(0, 66, base, 52), Qt.AlignmentFlag.AlignCenter, "?")
        else:
            val_text = "--"
            if value is not None:
                val_text = str(value)
            clean_arrow = arrow.strip()
            if clean_arrow:
                val_font_size = 39
                if len(val_text) <= 2:
                    val_font_size = 48
                p.setFont(QFont("Segoe UI", val_font_size, QFont.Weight.ExtraBold))
                p.drawText(QRectF(0, 4, base, 70), Qt.AlignmentFlag.AlignCenter, val_text)

                arrow_font_size = 36
                if len(clean_arrow) > 1:
                    arrow_font_size = 30
                p.setFont(QFont("Segoe UI Symbol", arrow_font_size, QFont.Weight.Bold))
                p.drawText(QRectF(0, 68, base, 52), Qt.AlignmentFlag.AlignCenter, clean_arrow)
            else:
                val_font_size = 40
                if len(val_text) <= 2:
                    val_font_size = 50
                p.setFont(QFont("Segoe UI", val_font_size, QFont.Weight.ExtraBold))
                p.drawText(QRectF(0, 0, base, base), Qt.AlignmentFlag.AlignCenter, val_text)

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
        signature = (value, arrow, stale)
        if signature == self._last_icon_signature:
            return
        self._last_icon_signature = signature

        if value is None and not stale:
            live_icon = build_crisp_window_icon(ASSETS_DIR)
            if live_icon.isNull():
                live_icon = self._create_dynamic_icon(None, "", stale=False)
        else:
            live_icon = self._create_dynamic_icon(value, arrow, stale=stale)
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

    def _restore_position(self) -> None:
        if "x" in self._state and "y" in self._state:
            self.move(int(self._state["x"]), int(self._state["y"]))
        else:
            screen = QApplication.primaryScreen()
            if screen is not None:
                geo = screen.availableGeometry()
                self.move(geo.right() - self.width() - 24, geo.top() + 24)

    def _switch_language(self, lang_code: str) -> None:
        self.config_manager.data["language"] = lang_code
        self.config_manager.save()
        self.i18n.set_language(lang_code)

    def _on_language_updated(self, lang_code: str) -> None:
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        t = self.i18n.t
        self.add_event_btn.setToolTip(t("tip_add_event"))
        self.filter_btn.setToolTip(t("tip_filters"))
        self.chart_mode_btn.setToolTip(t("tip_chart_mode"))
        self.compact_btn.setToolTip(t("tip_compact"))
        self.expand_btn.setToolTip(t("tip_expand"))
        self.refresh_btn.setToolTip(t("tip_refresh"))
        self.settings_btn.setToolTip(t("tip_settings"))
        self.min_btn.setToolTip(t("tip_minimize"))
        self.compact_min_btn.setToolTip(t("tip_minimize"))
        self.close_btn.setToolTip(t("tip_close"))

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
        self._refresh_visual_state()
        self._refresh_tray_menu()
        self.chart.update()

    def _apply_payload(self, payload: Dict[str, Any]) -> None:
        self._latest_payload = payload
        self._has_error = False
        self._error_text = ""

        latest = payload.get("latest")
        recent_24h = payload.get("recent_24h", [])
        events_24h = payload.get("events_24h", [])

        should_pulse = False
        if latest is not None:
            latest_ep = int(latest["epoch"])
            if payload.get("status") == "ok":
                if self._last_seen_reading_epoch is None or latest_ep > self._last_seen_reading_epoch:
                    should_pulse = True
                    self._last_seen_reading_epoch = latest_ep
                elif int(payload.get("new_count", 0)) > 0:
                    should_pulse = True

        self.chart.set_data(recent_24h, events_24h, self._range_hours)
        self.input_panel.refresh_pending_plans()

        last_sync = payload.get("last_sync")
        if last_sync:
            self.sync_label.setText(self.i18n.t("synced_at", time=last_sync[11:16]))
        elif payload.get("status") == "cached":
            self.sync_label.setText(self.i18n.t("cached"))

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

    def _set_dot_color(self, hex_color: str) -> None:
        self.status_dot.setStyleSheet(f"color: {hex_color}; font-size: 9px;")
        self.compact_dot.setStyleSheet(f"color: {hex_color}; font-size: 9px;")

    def _refresh_visual_state(self) -> None:
        t = self.i18n.t
        latest = self._latest_payload.get("latest")
        recent_24h = self._latest_payload.get("recent_24h", [])

        if not latest:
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
            self._apply_live_icons(None, "", stale=False)
            self.setWindowTitle(APP_NAME)
            return

        val = int(latest["value"])
        arrow = str(latest.get("trend_arrow", ""))
        trend_tr = self.i18n.translate_trend(str(latest.get("trend_description", "")))
        age_min = max(0, int(time.time()) - int(latest["epoch"])) // 60

        if age_min == 0:
            age_text = t("just_now")
        elif age_min < 60:
            age_text = t("min_ago", m=age_min)
        else:
            age_text = t("hour_min_ago", h=age_min // 60, m=age_min % 60)

        self._is_stale = age_min >= STALE_MINUTES
        self._apply_value_fonts()

        color = get_glucose_color(val, stale=self._is_stale)
        hex_c = color.name()
        self.card.set_ambient_color(color)

        self.value_label.setText(str(val))
        self.value_label.setStyleSheet(f"color: {hex_c};")
        if self._is_stale:
            self.arrow_label.setText("")
        else:
            self.arrow_label.setText(arrow)
        self.arrow_label.setStyleSheet(f"color: {hex_c};")

        delta_text = ""
        if not self._is_stale and len(recent_24h) >= 2:
            prev = recent_24h[-2]
            gap_sec = int(latest["epoch"]) - int(prev["epoch"])
            if 0 < gap_sec <= 1200:
                diff = val - int(prev["value"])
                sign = ""
                if diff > 0:
                    sign = "+"
                delta_text = f"{sign}{diff}"

        self.delta_badge.setText(delta_text)
        if delta_text and not self._compact_mode and not self._is_stale:
            self.delta_badge.show()
        else:
            self.delta_badge.hide()

        if self._is_stale:
            self.age_label.setText(t("stale_banner", age=age_text))
            self.sub_label.setText(t("stale_sub"))
            self.sub_label.setStyleSheet("color: #FF6961;")
            if self._has_error:
                self._set_dot_color("#FF453A")
            else:
                self._set_dot_color("#7D91AD")
            self._apply_live_icons(val, arrow, stale=True)
            self.setWindowTitle(f"-- ? · {APP_NAME}")
            stale_tip = f"{t('stale_banner', age=age_text)} — {val} mg/dL"
            self.tray.setToolTip(stale_tip)
            self.card.setToolTip(stale_tip)
        else:
            self.age_label.setText(age_text)
            if trend_tr:
                self.sub_label.setText(f"{t('unit_mgdl')} · {trend_tr}")
            else:
                self.sub_label.setText(t("unit_mgdl"))
            self.sub_label.setStyleSheet("color: #B0C0D6;")

            if self._has_error:
                self._set_dot_color("#FF453A")
            elif age_min > 10:
                self._set_dot_color("#FF9F0A")
            elif is_glucose_normal(val):
                self._set_dot_color("#FDBA12")
            else:
                self._set_dot_color("#FF453A")

            self._apply_live_icons(val, arrow, stale=False)
            title_core = f"{val} {arrow}".strip()
            self.setWindowTitle(f"{title_core} {t('unit_mgdl')} · {APP_NAME}")
            fresh_tip = f"{APP_NAME}: {val} mg/dL {arrow} ({trend_tr}) · {age_text}"
            self.tray.setToolTip(fresh_tip)
            self.card.setToolTip(fresh_tip)

        if self._compact_mode:
            self.adjustSize()

    def _on_local_events_changed(self) -> None:
        events_24h = self.service.storage.get_recent_events(hours=24, include_future_hours=12)
        self._latest_payload["events_24h"] = events_24h
        self.chart.set_data(self._latest_payload.get("recent_24h", []), events_24h, self._range_hours)
        self.input_drawer.refresh_expanded_height()

    def _toggle_input_drawer(self) -> None:
        self._show_input_drawer = not self._show_input_drawer
        if self._show_input_drawer and self._compact_mode:
            self._compact_mode = False
            self._apply_mode_layout()
        self.add_event_btn.setProperty("active", self._show_input_drawer)
        self.add_event_btn.style().unpolish(self.add_event_btn)
        self.add_event_btn.style().polish(self.add_event_btn)
        if self._show_input_drawer:
            self.input_panel.refresh_pending_plans()
        self.input_drawer.set_expanded(self._show_input_drawer, animated=True)

    def _open_input_drawer(self) -> None:
        self._restore_from_anywhere()
        if not self._show_input_drawer:
            self._toggle_input_drawer()

    def _toggle_filter_bar(self) -> None:
        self._show_filters = not self._show_filters
        self.filter_btn.setProperty("active", self._show_filters)
        self.filter_btn.style().unpolish(self.filter_btn)
        self.filter_btn.style().polish(self.filter_btn)
        if not self._compact_mode:
            self.filter_drawer.set_expanded(self._show_filters, animated=True)
        self._save_state()

    def _toggle_event_filter(self, key: str) -> None:
        current = bool(self._event_filters.get(key, True))
        self._event_filters[key] = not current
        btn = self._filter_buttons[key]
        btn.setProperty("active", self._event_filters[key])
        btn.style().unpolish(btn)
        btn.style().polish(btn)
        self.chart.set_filters(self._event_filters)
        self._save_state()

    def _cycle_chart_mode(self) -> None:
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
        dlg = GuideDialog(self.i18n, ASSETS_GUIDES_DIR, parent=self)
        dlg.exec()

    def _open_settings_dialog(self) -> None:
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
            self.service.reload_config()
            self.retranslate_ui()
        elif dlg.events_imported or dlg.account_changed:
            self.service.reload_config()
            self._on_local_events_changed()

    def _set_opacity(self, value: float) -> None:
        self._opacity = max(0.30, min(1.0, round(value, 2)))
        self.setWindowOpacity(self._opacity)
        self._refresh_tray_menu()
        self._save_state()

    def _set_compact_font_size(self, size: int) -> None:
        self._compact_font_size = max(12, min(40, int(size)))
        if not self._compact_mode:
            self._compact_mode = True
        self._apply_mode_layout()
        self._refresh_tray_menu()
        self._save_state()

    def _set_range_hours(self, hours: int) -> None:
        self._range_hours = hours
        for h, btn in self._range_buttons.items():
            btn.setProperty("active", h == hours)
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self.chart.set_data(
            self._latest_payload.get("recent_24h", []),
            self._latest_payload.get("events_24h", []),
            hours,
        )
        self._save_state()

    def _on_manual_refresh(self) -> None:
        self.sync_label.setText(self.i18n.t("refreshing"))
        self.service.refresh_now()

    def _toggle_compact_mode(self) -> None:
        self._compact_mode = not self._compact_mode
        self._apply_mode_layout()
        self._refresh_tray_menu()
        self._save_state()

    def _toggle_always_on_top(self) -> None:
        self._always_on_top = not self._always_on_top
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self._always_on_top)
        self.show()
        self.setWindowOpacity(self._opacity)
        self._refresh_tray_menu()
        self._save_state()

    def _minimize_to_taskbar(self) -> None:
        self.showMinimized()

    def _restore_from_anywhere(self) -> None:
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
        self._save_state()
        self.service.stop()
        self.tray.hide()
        QApplication.quit()

    def contextMenuEvent(self, event) -> None:
        menu = self._build_context_menu()
        menu.exec(event.globalPos())

    def wheelEvent(self, event) -> None:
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
            self._toggle_compact_mode()
            event.accept()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if self._drag_offset is not None:
            self._drag_offset = None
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
