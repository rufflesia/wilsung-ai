import sys
import threading
from pathlib import Path
from typing import Any, Dict, Optional

from PyQt6.QtCore import QEasingCurve, QPropertyAnimation, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QFont, QIcon
from PyQt6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from wirsung_ai.analytics import UNIT_MGDL, UNIT_MMOL, VALID_UNITS, normalize_glucose_unit
from wirsung_ai.config_manager import ConfigManager
from wirsung_ai.dexcom_v3_client import DexcomV3Client
from wirsung_ai.forecast_client import (
    DEFAULT_DAEMON_URL,
    LocalForecastClient,
    generate_daemon_token,
    validate_local_daemon_url,
)
from wirsung_ai.i18n import I18nManager
from wirsung_ai.ui.hidpi import build_crisp_window_icon
from wirsung_ai.ui.login_dialog import LoginDialog
from wirsung_ai.ui.smooth_drawer import SmoothDrawer
from wirsung_ai.security import sanitize_secret_text
from wirsung_ai.storage import GlucoseStorage


REFRESH_OPTIONS = [
    (30, "settings_refresh_30"),
    (60, "settings_refresh_60"),
    (120, "settings_refresh_120"),
    (300, "settings_refresh_300"),
]


class SettingsDialog(QDialog):
    v3_auth_finished = pyqtSignal(bool, str, dict)
    daemon_test_finished = pyqtSignal(bool, str, int, str)

    def __init__(
        self,
        config_manager: ConfigManager,
        storage: GlucoseStorage,
        i18n: I18nManager,
        assets_dir: Path,
        autostart_getter,
        autostart_setter,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.config_manager = config_manager
        self.storage = storage
        self.i18n = i18n
        self.assets_dir = Path(assets_dir)
        self._autostart_getter = autostart_getter
        self._autostart_setter = autostart_setter

        self._selected_poll = int(config_manager.data.get("poll_interval_seconds", 60))
        if self._selected_poll not in (30, 60, 120, 300):
            self._selected_poll = 60
        self._selected_unit = normalize_glucose_unit(config_manager.data.get("glucose_unit", UNIT_MGDL))
        self._poll_buttons: Dict[int, QPushButton] = {}
        self._unit_buttons: Dict[str, QPushButton] = {}
        self.events_imported = False
        self.account_changed = False
        self._closed_event = threading.Event()

        v3_cfg = config_manager.data.get("dexcom_v3", {})
        self._v3_tokens: Dict[str, Any] = {
            "access_token": str(v3_cfg.get("access_token", "")),
            "refresh_token": str(v3_cfg.get("refresh_token", "")),
            "expires_at": int(v3_cfg.get("expires_at", 0)),
        }

        self.setModal(True)
        self.setFixedWidth(404)
        win_icon = build_crisp_window_icon(self.assets_dir)
        if not win_icon.isNull():
            self.setWindowIcon(win_icon)
        self.v3_auth_finished.connect(self._on_v3_auth_done)
        self.daemon_test_finished.connect(self._on_daemon_test_done)
        self._build_ui()
        self._load_values()
        self.retranslate_ui()

        self.setWindowOpacity(0.0)
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(180)
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade.start()

    def _build_ui(self) -> None:
        self.setStyleSheet(
            '''
            QDialog {
                background-color: #0B172A;
                color: #F8FAFC;
                font-family: "DM Sans", "Segoe UI";
            }
            QLabel {
                color: #F8FAFC;
                background: transparent;
            }
            QFrame.sectionCard {
                background-color: #11223D;
                border: 1px solid rgba(253, 186, 18, 28);
                border-radius: 14px;
            }
            QComboBox, QLineEdit {
                background-color: #081222;
                color: #F8FAFC;
                border: 1px solid rgba(176, 192, 214, 42);
                border-radius: 10px;
                padding: 7px 10px;
                font-size: 12px;
                min-height: 20px;
            }
            QComboBox:focus, QLineEdit:focus {
                border: 1px solid #FDBA12;
            }
            QComboBox QAbstractItemView {
                background-color: #0F2039;
                color: #F8FAFC;
                selection-background-color: #FDBA12;
                selection-color: #0B172A;
                border: 1px solid rgba(253, 186, 18, 55);
            }
            QPushButton:focus { outline: none; }
            QPushButton {
                outline: none;
                background-color: #182D4F;
                color: #F8FAFC;
                border: 1px solid rgba(255, 255, 255, 16);
                border-radius: 10px;
                padding: 8px 12px;
                font-size: 11px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #213C67;
            }
            QPushButton.segBtn {
                background-color: #081222;
                color: #B0C0D6;
                border: 1px solid rgba(176, 192, 214, 30);
                border-radius: 9px;
                padding: 6px 8px;
                font-size: 11px;
                font-weight: 600;
            }
            QPushButton.segBtn:checked {
                background-color: #FDBA12;
                color: #0B172A;
                border: 1px solid #FDBA12;
            }
            QPushButton.primaryBtn {
                background-color: #FDBA12;
                color: #0B172A;
                border: none;
                font-weight: 700;
            }
            QPushButton.primaryBtn:hover {
                background-color: #FFD23F;
            }
            QPushButton.dangerBtn {
                background-color: rgba(255, 69, 58, 28);
                color: #FF6961;
                border: 1px solid rgba(255, 69, 58, 70);
            }
            QPushButton.dangerBtn:hover {
                background-color: #FF453A;
                color: #FFFFFF;
            }
            QPushButton.disclosureBtn {
                background: transparent;
                color: #B0C0D6;
                border: none;
                text-align: left;
                padding: 4px 2px;
                font-size: 11px;
                font-weight: 600;
            }
            QPushButton.disclosureBtn:hover {
                color: #FDBA12;
            }
            QCheckBox {
                color: #F8FAFC;
                spacing: 8px;
                font-size: 12px;
            }
            '''
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 18)
        root.setSpacing(12)
        root.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)

        self.title_lbl = QLabel()
        self.title_lbl.setFont(QFont("DM Sans", 15, QFont.Weight.Bold))
        self.title_lbl.setStyleSheet("color: #FDBA12;")
        root.addWidget(self.title_lbl)

        gen_card = QFrame()
        gen_card.setProperty("class", "sectionCard")
        gen_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        gen_lay = QVBoxLayout(gen_card)
        gen_lay.setContentsMargins(14, 12, 14, 12)
        gen_lay.setSpacing(10)

        lang_row = QHBoxLayout()
        self.lbl_lang = QLabel()
        self.lbl_lang.setStyleSheet("color: #B0C0D6; font-size: 12px;")
        lang_row.addWidget(self.lbl_lang)
        lang_row.addStretch()
        self.lang_combo = QComboBox()
        self.lang_combo.setMinimumWidth(154)
        for item in self.i18n.available_languages():
            self.lang_combo.addItem(item["name"], item["code"])
        self.lang_combo.currentIndexChanged.connect(self._on_lang_changed)
        lang_row.addWidget(self.lang_combo)
        gen_lay.addLayout(lang_row)

        unit_row = QHBoxLayout()
        unit_row.setSpacing(6)
        self.lbl_unit = QLabel()
        self.lbl_unit.setStyleSheet("color: #B0C0D6; font-size: 12px;")
        unit_row.addWidget(self.lbl_unit)
        unit_row.addStretch()
        self._unit_group = QButtonGroup(self)
        self._unit_group.setExclusive(True)
        for u_code in VALID_UNITS:
            ubtn = QPushButton(u_code)
            ubtn.setProperty("class", "segBtn")
            ubtn.setCheckable(True)
            ubtn.setAutoDefault(False)
            ubtn.setDefault(False)
            ubtn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            ubtn.setCursor(Qt.CursorShape.PointingHandCursor)
            ubtn.clicked.connect(lambda checked=False, uc=u_code: self._select_unit(uc))
            self._unit_group.addButton(ubtn)
            self._unit_buttons[u_code] = ubtn
            unit_row.addWidget(ubtn)
        gen_lay.addLayout(unit_row)

        self.lbl_refresh = QLabel()
        self.lbl_refresh.setStyleSheet("color: #B0C0D6; font-size: 12px;")
        gen_lay.addWidget(self.lbl_refresh)

        poll_row = QHBoxLayout()
        poll_row.setSpacing(6)
        self._poll_group = QButtonGroup(self)
        self._poll_group.setExclusive(True)
        for sec, _ in REFRESH_OPTIONS:
            btn = QPushButton()
            btn.setProperty("class", "segBtn")
            btn.setCheckable(True)
            btn.setAutoDefault(False)
            btn.setDefault(False)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._poll_group.addButton(btn, sec)
            self._poll_buttons[sec] = btn
            poll_row.addWidget(btn)
        self._poll_group.idClicked.connect(self._select_poll)
        gen_lay.addLayout(poll_row)

        if sys.platform == "win32" or sys.platform.startswith("linux"):
            self.autostart_chk = QCheckBox()
            gen_lay.addWidget(self.autostart_chk)
        else:
            self.autostart_chk = None

        root.addWidget(gen_card)

        acc_card = QFrame()
        acc_card.setProperty("class", "sectionCard")
        acc_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        acc_lay = QHBoxLayout(acc_card)
        acc_lay.setContentsMargins(14, 12, 14, 12)
        acc_lay.setSpacing(8)

        acc_info = QVBoxLayout()
        acc_info.setSpacing(2)
        self.lbl_acc_title = QLabel()
        self.lbl_acc_title.setStyleSheet("color: #7D91AD; font-size: 10px; font-weight: 600;")
        acc_info.addWidget(self.lbl_acc_title)
        self.acc_user_lbl = QLabel("")
        self.acc_user_lbl.setStyleSheet("color: #F8FAFC; font-size: 12px; font-weight: 600;")
        acc_info.addWidget(self.acc_user_lbl)
        acc_lay.addLayout(acc_info, 1)

        self.switch_acc_btn = QPushButton()
        self.switch_acc_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.switch_acc_btn.clicked.connect(self._switch_account)
        acc_lay.addWidget(self.switch_acc_btn)
        root.addWidget(acc_card)

        ev_card = QFrame()
        ev_card.setProperty("class", "sectionCard")
        ev_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        ev_lay = QVBoxLayout(ev_card)
        ev_lay.setContentsMargins(14, 12, 14, 12)
        ev_lay.setSpacing(8)

        clarity_row = QHBoxLayout()
        self.lbl_events = QLabel()
        self.lbl_events.setStyleSheet("color: #B0C0D6; font-size: 12px;")
        clarity_row.addWidget(self.lbl_events)
        clarity_row.addStretch()
        self.import_csv_btn = QPushButton()
        self.import_csv_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.import_csv_btn.clicked.connect(self._import_clarity_csv)
        clarity_row.addWidget(self.import_csv_btn)
        ev_lay.addLayout(clarity_row)

        self.csv_feedback_lbl = QLabel("")
        self.csv_feedback_lbl.setStyleSheet("color: #FDBA12; font-size: 10px;")
        self.csv_feedback_lbl.setWordWrap(True)
        self.csv_feedback_lbl.hide()
        ev_lay.addWidget(self.csv_feedback_lbl)

        self.v3_toggle_btn = QPushButton()
        self.v3_toggle_btn.setProperty("class", "disclosureBtn")
        self.v3_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.v3_toggle_btn.clicked.connect(self._toggle_v3_drawer)
        ev_lay.addWidget(self.v3_toggle_btn)

        self.v3_content = QWidget()
        v3_lay = QVBoxLayout(self.v3_content)
        v3_lay.setContentsMargins(0, 6, 0, 2)
        v3_lay.setSpacing(8)

        self.v3_enable_chk = QCheckBox()
        v3_lay.addWidget(self.v3_enable_chk)

        self.v3_env_combo = QComboBox()
        self.v3_env_combo.addItem("EU / OUS (api.dexcom.eu)", "eu")
        self.v3_env_combo.addItem("US (api.dexcom.com)", "us")
        self.v3_env_combo.addItem("Sandbox", "sandbox")
        v3_lay.addWidget(self.v3_env_combo)

        self.v3_cid_input = QLineEdit()
        self.v3_cid_input.setPlaceholderText("Client ID")
        v3_lay.addWidget(self.v3_cid_input)

        self.v3_csec_input = QLineEdit()
        self.v3_csec_input.setPlaceholderText("Client Secret")
        self.v3_csec_input.setEchoMode(QLineEdit.EchoMode.Password)
        v3_lay.addWidget(self.v3_csec_input)

        v3_act = QHBoxLayout()
        v3_act.setSpacing(8)
        self.v3_auth_btn = QPushButton()
        self.v3_auth_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.v3_auth_btn.clicked.connect(self._run_v3_oauth)
        v3_act.addWidget(self.v3_auth_btn)
        self.v3_status_lbl = QLabel("")
        self.v3_status_lbl.setStyleSheet("font-size: 10px; color: #7D91AD;")
        v3_act.addWidget(self.v3_status_lbl, 1)
        v3_lay.addLayout(v3_act)

        self.v3_drawer = SmoothDrawer(self.v3_content, duration_ms=220)
        self.v3_drawer.height_changed.connect(self._sync_dialog_height)
        ev_lay.addWidget(self.v3_drawer)
        root.addWidget(ev_card)

        daemon_card = QFrame()
        daemon_card.setProperty("class", "sectionCard")
        daemon_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        dm_lay = QVBoxLayout(daemon_card)
        dm_lay.setContentsMargins(14, 10, 14, 10)
        dm_lay.setSpacing(6)

        self.daemon_toggle_btn = QPushButton()
        self.daemon_toggle_btn.setProperty("class", "disclosureBtn")
        self.daemon_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.daemon_toggle_btn.clicked.connect(self._toggle_daemon_drawer)
        dm_lay.addWidget(self.daemon_toggle_btn)

        self.daemon_content = QWidget()
        dc_lay = QVBoxLayout(self.daemon_content)
        dc_lay.setContentsMargins(0, 6, 0, 2)
        dc_lay.setSpacing(8)

        self.daemon_enable_chk = QCheckBox()
        dc_lay.addWidget(self.daemon_enable_chk)

        self.daemon_chart_chk = QCheckBox()
        dc_lay.addWidget(self.daemon_chart_chk)

        self.daemon_url_input = QLineEdit()
        dc_lay.addWidget(self.daemon_url_input)

        tok_row = QHBoxLayout()
        tok_row.setSpacing(6)
        self.daemon_token_input = QLineEdit()
        self.daemon_token_input.setEchoMode(QLineEdit.EchoMode.Password)
        tok_row.addWidget(self.daemon_token_input, 1)

        self.daemon_gen_btn = QPushButton("↻")
        self.daemon_gen_btn.setFixedWidth(34)
        self.daemon_gen_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.daemon_gen_btn.clicked.connect(self._generate_new_daemon_token)
        tok_row.addWidget(self.daemon_gen_btn)
        dc_lay.addLayout(tok_row)

        dm_act = QHBoxLayout()
        dm_act.setSpacing(8)
        self.daemon_test_btn = QPushButton()
        self.daemon_test_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.daemon_test_btn.clicked.connect(self._run_daemon_health_check)
        dm_act.addWidget(self.daemon_test_btn)

        self.daemon_status_lbl = QLabel("")
        self.daemon_status_lbl.setStyleSheet("font-size: 10px; color: #7D91AD;")
        self.daemon_status_lbl.setWordWrap(True)
        dm_act.addWidget(self.daemon_status_lbl, 1)
        dc_lay.addLayout(dm_act)

        self.daemon_drawer = SmoothDrawer(self.daemon_content, duration_ms=220)
        self.daemon_drawer.height_changed.connect(self._sync_dialog_height)
        dm_lay.addWidget(self.daemon_drawer)
        root.addWidget(daemon_card)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        self.uninstall_btn = QPushButton()
        self.uninstall_btn.setProperty("class", "dangerBtn")
        self.uninstall_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.uninstall_btn.clicked.connect(self._launch_uninstaller)
        if not self._find_uninstaller_target():
            self.uninstall_btn.hide()
        btn_row.addWidget(self.uninstall_btn)

        btn_row.addStretch()

        self.cancel_btn = QPushButton()
        self.cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.cancel_btn)

        self.save_btn = QPushButton()
        self.save_btn.setProperty("class", "primaryBtn")
        self.save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_btn.clicked.connect(self._save_and_accept)
        btn_row.addWidget(self.save_btn)

        root.addLayout(btn_row)

    def _sync_dialog_height(self) -> None:
        self.layout().activate()
        self.adjustSize()

    @staticmethod
    def _find_uninstaller_target() -> Optional[Path]:
        if getattr(sys, "frozen", False):
            base = Path(sys.executable).resolve().parent
            cand = base / "unins000.exe"
            if cand.exists():
                return cand
        return None

    def _load_values(self) -> None:
        cfg = self.config_manager.data
        idx_lang = self.lang_combo.findData(self.i18n.language)
        if idx_lang >= 0:
            self.lang_combo.blockSignals(True)
            self.lang_combo.setCurrentIndex(idx_lang)
            self.lang_combo.blockSignals(False)

        self._select_poll(self._selected_poll)
        self._select_unit(self._selected_unit)

        if self.autostart_chk is not None:
            self.autostart_chk.setChecked(bool(self._autostart_getter()))

        share = cfg.get("share", {})
        user = str(share.get("username", "")).strip()
        reg = str(share.get("region", "auto")).upper()
        if user:
            self.acc_user_lbl.setText(f"{user}  ·  {reg}")
        else:
            self.acc_user_lbl.setText("—")

        v3 = cfg.get("dexcom_v3", {})
        self.v3_enable_chk.setChecked(bool(v3.get("enabled", False)))
        idx_env = self.v3_env_combo.findData(str(v3.get("environment", "eu")))
        if idx_env >= 0:
            self.v3_env_combo.setCurrentIndex(idx_env)
        self.v3_cid_input.setText(str(v3.get("client_id", "")))
        self.v3_csec_input.setText(str(v3.get("client_secret", "")))

        d_cfg = cfg.get("forecast_daemon", {})
        if not isinstance(d_cfg, dict):
            d_cfg = {}
        self.daemon_enable_chk.setChecked(bool(d_cfg.get("enabled", False)))
        self.daemon_chart_chk.setChecked(bool(d_cfg.get("show_on_chart", True)))
        self.daemon_url_input.setText(str(d_cfg.get("base_url", DEFAULT_DAEMON_URL)))
        self.daemon_token_input.setText(str(d_cfg.get("auth_token", "")))

    def _select_poll(self, seconds: int) -> None:
        self._selected_poll = seconds
        if seconds in self._poll_buttons and not self._poll_buttons[seconds].isChecked():
            self._poll_buttons[seconds].setChecked(True)

    def _select_unit(self, unit_code: str) -> None:
        resolved = normalize_glucose_unit(unit_code)
        self._selected_unit = resolved
        if resolved in self._unit_buttons and not self._unit_buttons[resolved].isChecked():
            self._unit_buttons[resolved].setChecked(True)

    def _on_lang_changed(self) -> None:
        code = self.lang_combo.currentData()
        if code:
            self.i18n.set_language(str(code))
            self.retranslate_ui()

    def _toggle_v3_drawer(self) -> None:
        next_state = not self.v3_drawer.is_expanded
        self.v3_drawer.set_expanded(next_state, animated=True)
        self._update_v3_toggle_label()

    def _update_v3_toggle_label(self) -> None:
        arrow = "▸"
        if self.v3_drawer.is_expanded:
            arrow = "▾"
        self.v3_toggle_btn.setText(f"{arrow}  {self.i18n.t('settings_advanced_v3')}")

    def _toggle_daemon_drawer(self) -> None:
        next_state = not self.daemon_drawer.is_expanded
        self.daemon_drawer.set_expanded(next_state, animated=True)
        self._update_daemon_toggle_label()

    def _update_daemon_toggle_label(self) -> None:
        arrow = "▸"
        if self.daemon_drawer.is_expanded:
            arrow = "▾"
        self.daemon_toggle_btn.setText(f"{arrow}  {self.i18n.t('settings_daemon_section')}")

    def _generate_new_daemon_token(self) -> None:
        self.daemon_token_input.setText(generate_daemon_token())
        self.daemon_token_input.setEchoMode(QLineEdit.EchoMode.Normal)

    def retranslate_ui(self) -> None:
        t = self.i18n.t
        self.setWindowTitle(t("settings_title"))
        self.title_lbl.setText(t("settings_title"))
        self.lbl_lang.setText(t("settings_language"))
        self.lbl_unit.setText(t("settings_unit"))
        self.lbl_refresh.setText(t("settings_refresh"))
        for sec, key in REFRESH_OPTIONS:
            self._poll_buttons[sec].setText(t(key))
        if self.autostart_chk is not None:
            self.autostart_chk.setText(t("settings_autostart"))
        self.lbl_acc_title.setText(t("settings_account"))
        self.switch_acc_btn.setText(t("settings_switch_account"))
        self.lbl_events.setText(t("settings_events_section"))
        self.import_csv_btn.setText(t("settings_import_clarity"))
        self._update_v3_toggle_label()
        self.v3_enable_chk.setText(t("settings_v3_enable"))
        self.v3_auth_btn.setText(t("settings_v3_auth"))
        if self._v3_tokens.get("access_token"):
            self.v3_status_lbl.setText(t("settings_v3_connected"))
            self.v3_status_lbl.setStyleSheet("font-size: 10px; color: #FDBA12;")
        else:
            self.v3_status_lbl.setText(t("settings_v3_disconnected"))
            self.v3_status_lbl.setStyleSheet("font-size: 10px; color: #7D91AD;")
        self._update_daemon_toggle_label()
        self.daemon_enable_chk.setText(t("settings_daemon_enable"))
        self.daemon_chart_chk.setText(t("settings_daemon_show_chart"))
        self.daemon_url_input.setPlaceholderText(t("settings_daemon_url_placeholder"))
        self.daemon_token_input.setPlaceholderText(t("settings_daemon_token_placeholder"))
        self.daemon_gen_btn.setToolTip(t("settings_daemon_gen_tip"))
        self.daemon_test_btn.setText(t("settings_daemon_test_btn"))
        if not self.daemon_status_lbl.text():
            self.daemon_status_lbl.setText(t("settings_daemon_idle"))
        self.uninstall_btn.setText(t("settings_uninstall_btn"))
        self.cancel_btn.setText(t("settings_cancel"))
        self.save_btn.setText(t("settings_save"))

    def _switch_account(self) -> None:
        dlg = LoginDialog(self.config_manager, self.i18n, self.assets_dir, allow_cancel=True, parent=self)
        if dlg.exec():
            self.account_changed = True
            self._load_values()

    def _launch_uninstaller(self) -> None:
        target = self._find_uninstaller_target()
        if target is None:
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))
        self.reject()

    def _import_clarity_csv(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            self.i18n.t("settings_import_clarity"),
            "",
            "CSV Files (*.csv)",
        )
        if not file_path:
            return
        try:
            stats = self.storage.import_clarity_csv(Path(file_path))
            self.events_imported = True
            self.csv_feedback_lbl.setText(
                self.i18n.t("settings_clarity_ok", r=stats["readings_added"], e=stats["events_added"])
            )
            self.csv_feedback_lbl.setStyleSheet("color: #FDBA12; font-size: 10px;")
            self.csv_feedback_lbl.show()
        except Exception as exc:
            self.csv_feedback_lbl.setText(self.i18n.t("settings_clarity_fail", err=str(exc)))
            self.csv_feedback_lbl.setStyleSheet("color: #FF453A; font-size: 10px;")
            self.csv_feedback_lbl.show()
        self._sync_dialog_height()

    def _run_v3_oauth(self) -> None:
        cid = self.v3_cid_input.text().strip()
        csec = self.v3_csec_input.text().strip()
        env = str(self.v3_env_combo.currentData())
        self.v3_auth_btn.setEnabled(False)
        self.v3_status_lbl.setText("...")

        def worker() -> None:
            try:
                client = DexcomV3Client(environment=env, client_id=cid, client_secret=csec)
                tokens = client.run_interactive_oauth()
                if not self._closed_event.is_set():
                    try:
                        self.v3_auth_finished.emit(True, "", tokens)
                    except RuntimeError:
                        return
            except Exception as exc:
                if not self._closed_event.is_set():
                    try:
                        self.v3_auth_finished.emit(False, sanitize_secret_text(str(exc)), {})
                    except RuntimeError:
                        return

        threading.Thread(target=worker, daemon=True).start()

    def _on_v3_auth_done(self, ok: bool, err: str, tokens: Dict[str, Any]) -> None:
        self.v3_auth_btn.setEnabled(True)
        if ok:
            self._v3_tokens = tokens
            self.v3_enable_chk.setChecked(True)
            self.v3_status_lbl.setText(self.i18n.t("settings_v3_connected"))
            self.v3_status_lbl.setStyleSheet("font-size: 10px; color: #FDBA12;")
        else:
            self.v3_status_lbl.setText(err[:42])
            self.v3_status_lbl.setStyleSheet("font-size: 10px; color: #FF453A;")

    def _run_daemon_health_check(self) -> None:
        raw_url = self.daemon_url_input.text().strip()
        if not raw_url:
            raw_url = DEFAULT_DAEMON_URL
        try:
            clean_url = validate_local_daemon_url(raw_url)
        except ValueError:
            self.daemon_status_lbl.setText(self.i18n.t("settings_daemon_invalid_url"))
            self.daemon_status_lbl.setStyleSheet("font-size: 10px; color: #FF453A;")
            return

        token = self.daemon_token_input.text().strip()
        self.daemon_test_btn.setEnabled(False)
        self.daemon_status_lbl.setText("...")
        self.daemon_status_lbl.setStyleSheet("font-size: 10px; color: #B0C0D6;")

        def worker() -> None:
            client = LocalForecastClient(base_url=clean_url, auth_token=token, timeout_seconds=2.5)
            health = client.check_health()
            if not self._closed_event.is_set():
                try:
                    self.daemon_test_finished.emit(health.ok, health.model_version, health.latency_ms, health.error)
                except RuntimeError:
                    return

        threading.Thread(target=worker, daemon=True).start()

    def _on_daemon_test_done(self, ok: bool, model_version: str, latency_ms: int, err: str) -> None:
        self.daemon_test_btn.setEnabled(True)
        if ok:
            self.daemon_status_lbl.setText(
                self.i18n.t("settings_daemon_connected", model=model_version, ms=latency_ms)
            )
            self.daemon_status_lbl.setStyleSheet("font-size: 10px; color: #FDBA12;")
        else:
            msg = self.i18n.t("settings_daemon_offline")
            if err and "Unauthorized" in err:
                msg = err[:44]
            self.daemon_status_lbl.setText(msg)
            self.daemon_status_lbl.setStyleSheet("font-size: 10px; color: #FF453A;")

    def _save_and_accept(self) -> None:
        cfg = self.config_manager.data
        cfg["language"] = self.i18n.language
        cfg["poll_interval_seconds"] = int(self._selected_poll)
        cfg["glucose_unit"] = self._selected_unit
        cfg["dexcom_v3"] = {
            "enabled": self.v3_enable_chk.isChecked(),
            "environment": str(self.v3_env_combo.currentData()),
            "client_id": self.v3_cid_input.text().strip(),
            "client_secret": self.v3_csec_input.text().strip(),
            "redirect_uri": str(cfg.get("dexcom_v3", {}).get("redirect_uri", "http://127.0.0.1:8765/callback")),
            "access_token": str(self._v3_tokens.get("access_token", "")),
            "refresh_token": str(self._v3_tokens.get("refresh_token", "")),
            "expires_at": int(self._v3_tokens.get("expires_at", 0)),
        }
        raw_d_url = self.daemon_url_input.text().strip()
        if not raw_d_url:
            raw_d_url = DEFAULT_DAEMON_URL
        daemon_enabled = self.daemon_enable_chk.isChecked()
        try:
            validated_url = validate_local_daemon_url(raw_d_url)
        except ValueError:
            if daemon_enabled:
                self.daemon_status_lbl.setText(self.i18n.t("settings_daemon_invalid_url"))
                self.daemon_status_lbl.setStyleSheet("font-size: 10px; color: #FF453A;")
                if not self.daemon_drawer.is_expanded:
                    self._toggle_daemon_drawer()
                return
            validated_url = DEFAULT_DAEMON_URL

        existing_d = cfg.get("forecast_daemon", {})
        if not isinstance(existing_d, dict):
            existing_d = {}
        cfg["forecast_daemon"] = {
            "enabled": daemon_enabled,
            "base_url": validated_url,
            "auth_token": self.daemon_token_input.text().strip(),
            "horizons_min": list(existing_d.get("horizons_min", [15, 30, 60])),
            "history_hours": int(existing_d.get("history_hours", 6)),
            "timeout_seconds": float(existing_d.get("timeout_seconds", 3.0)),
            "show_on_chart": self.daemon_chart_chk.isChecked(),
        }

        self.config_manager.save()
        if self.autostart_chk is not None:
            self._autostart_setter(self.autostart_chk.isChecked())
        self.accept()

    def closeEvent(self, event) -> None:
        self._closed_event.set()
        super().closeEvent(event)
