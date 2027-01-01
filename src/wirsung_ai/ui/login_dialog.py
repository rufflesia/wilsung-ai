import threading
from pathlib import Path
from typing import Optional

from PyQt6.QtCore import QEasingCurve, QPropertyAnimation, Qt, pyqtSignal
from PyQt6.QtGui import QFont, QIcon, QPixmap
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from wirsung_ai.branding import APP_COMPATIBILITY, APP_NAME, APP_TAGLINE
from wirsung_ai.config_manager import ConfigManager
from wirsung_ai.dexcom_service import connect_share_with_auto_region
from wirsung_ai.ui.guide_dialog import GuideDialog
from wirsung_ai.ui.hidpi import build_crisp_window_icon, load_crisp_pixmap
from wirsung_ai.i18n import I18nManager
from wirsung_ai.security import sanitize_secret_text


class LoginDialog(QDialog):
    auth_finished = pyqtSignal(bool, str, str)

    def __init__(
        self,
        config_manager: ConfigManager,
        i18n: I18nManager,
        assets_dir: Path,
        allow_cancel: bool = False,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.config_manager = config_manager
        self.i18n = i18n
        self.assets_dir = Path(assets_dir)
        self.guides_dir = self.assets_dir / "guides"
        self.allow_cancel = allow_cancel
        self._password_visible = False
        self._closed_event = threading.Event()

        self.setModal(True)
        self.setFixedWidth(360)
        win_icon = build_crisp_window_icon(self.assets_dir)
        if not win_icon.isNull():
            self.setWindowIcon(win_icon)
        self.auth_finished.connect(self._on_auth_done)
        self._build_ui()
        self._prefill()

        self.setWindowOpacity(0.0)
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(190)
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade.start()

    def _build_ui(self) -> None:
        t = self.i18n.t
        self.setWindowTitle(APP_NAME)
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
            QLineEdit {
                background-color: #081222;
                color: #F8FAFC;
                border: 1px solid rgba(176, 192, 214, 48);
                border-radius: 12px;
                padding: 11px 14px;
                font-size: 12px;
            }
            QLineEdit:focus {
                border: 1px solid #FDBA12;
                background-color: #0D1C34;
            }
            QPushButton#primaryBtn {
                background-color: #FDBA12;
                color: #0B172A;
                border: none;
                border-radius: 12px;
                padding: 11px 16px;
                font-size: 13px;
                font-weight: 700;
            }
            QPushButton#primaryBtn:hover {
                background-color: #FFD23F;
            }
            QPushButton#primaryBtn:disabled {
                background-color: rgba(253, 186, 18, 100);
                color: rgba(11, 23, 42, 160);
            }
            QPushButton#eyeBtn {
                background-color: #081222;
                color: #B0C0D6;
                border: 1px solid rgba(176, 192, 214, 48);
                border-radius: 12px;
                min-width: 40px;
                max-width: 40px;
                min-height: 40px;
                max-height: 40px;
                font-size: 13px;
            }
            QPushButton#eyeBtn:hover {
                color: #FDBA12;
                border: 1px solid rgba(253, 186, 18, 140);
            }
            QPushButton#linkBtn {
                background: transparent;
                color: #B0C0D6;
                border: none;
                font-size: 11px;
                font-weight: 600;
                padding: 4px 8px;
            }
            QPushButton#linkBtn:hover {
                color: #FDBA12;
            }
            '''
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 24, 24, 20)
        root.setSpacing(10)

        logo_lbl = QLabel()
        logo_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo_file = self.assets_dir / "wirsung_ai_logo.png"
        pix = load_crisp_pixmap(logo_file, 68, 68, self)
        if pix is not None:
            logo_lbl.setPixmap(pix)
        else:
            logo_lbl.setText("WAI")
            logo_lbl.setFont(QFont("DM Sans", 22, QFont.Weight.Bold))
        root.addWidget(logo_lbl, 0, Qt.AlignmentFlag.AlignCenter)

        title = QLabel(APP_NAME)
        title.setFont(QFont("DM Sans", 17, QFont.Weight.Bold))
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(title)

        sub = QLabel(APP_TAGLINE)
        sub.setWordWrap(True)
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub.setStyleSheet("color: #B0C0D6; font-size: 10px;")
        root.addWidget(sub)

        compat = QLabel(APP_COMPATIBILITY)
        compat.setAlignment(Qt.AlignmentFlag.AlignCenter)
        compat.setStyleSheet(
            "color: #FDBA12; background-color: rgba(253, 186, 18, 22); "
            "border: 1px solid rgba(253, 186, 18, 55); border-radius: 9px; "
            "padding: 3px 10px; font-size: 10px; font-weight: 600;"
        )
        root.addWidget(compat, 0, Qt.AlignmentFlag.AlignCenter)

        root.addSpacing(6)

        self.user_input = QLineEdit()
        self.user_input.setPlaceholderText(t("login_user_placeholder"))
        self.user_input.returnPressed.connect(self._on_submit)
        root.addWidget(self.user_input)

        pass_row = QHBoxLayout()
        pass_row.setSpacing(8)
        self.pass_input = QLineEdit()
        self.pass_input.setPlaceholderText(t("login_pass_placeholder"))
        self.pass_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.pass_input.returnPressed.connect(self._on_submit)
        pass_row.addWidget(self.pass_input, 1)

        self.eye_btn = QPushButton("👁")
        self.eye_btn.setObjectName("eyeBtn")
        self.eye_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.eye_btn.clicked.connect(self._toggle_password_visibility)
        pass_row.addWidget(self.eye_btn)
        root.addLayout(pass_row)

        self.error_lbl = QLabel("")
        self.error_lbl.setWordWrap(True)
        self.error_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.error_lbl.setStyleSheet("color: #FF453A; font-size: 11px;")
        self.error_lbl.hide()
        root.addWidget(self.error_lbl)

        root.addSpacing(2)

        self.submit_btn = QPushButton(t("login_btn"))
        self.submit_btn.setObjectName("primaryBtn")
        self.submit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.submit_btn.clicked.connect(self._on_submit)
        root.addWidget(self.submit_btn)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 2, 0, 0)
        footer.addStretch()

        self.how_btn = QPushButton(f"?  {t('login_how_to')}")
        self.how_btn.setObjectName("linkBtn")
        self.how_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.how_btn.clicked.connect(self._open_guide)
        footer.addWidget(self.how_btn)

        footer.addStretch()
        root.addLayout(footer)

    def _prefill(self) -> None:
        share = self.config_manager.data.get("share", {})
        user = str(share.get("username", "")).strip()
        if user:
            self.user_input.setText(user)

    def _toggle_password_visibility(self) -> None:
        self._password_visible = not self._password_visible
        if self._password_visible:
            self.pass_input.setEchoMode(QLineEdit.EchoMode.Normal)
        else:
            self.pass_input.setEchoMode(QLineEdit.EchoMode.Password)

    def _open_guide(self) -> None:
        dlg = GuideDialog(self.i18n, self.guides_dir, parent=self)
        dlg.exec()

    def _on_submit(self) -> None:
        t = self.i18n.t
        user = self.user_input.text().strip()
        pwd = self.pass_input.text()
        if not user or not pwd:
            self.error_lbl.setText(t("login_empty_error"))
            self.error_lbl.show()
            return

        self.error_lbl.hide()
        self.submit_btn.setEnabled(False)
        self.submit_btn.setText(t("login_connecting"))

        def worker() -> None:
            try:
                _, detected_region = connect_share_with_auto_region(user, pwd, "auto")
                if not self._closed_event.is_set():
                    try:
                        self.auth_finished.emit(True, detected_region, "")
                    except RuntimeError:
                        return
            except Exception as exc:
                if not self._closed_event.is_set():
                    try:
                        self.auth_finished.emit(False, "", sanitize_secret_text(str(exc)))
                    except RuntimeError:
                        return

        threading.Thread(target=worker, daemon=True).start()

    def _on_auth_done(self, ok: bool, region: str, err: str) -> None:
        t = self.i18n.t
        self.submit_btn.setEnabled(True)
        self.submit_btn.setText(t("login_btn"))

        if ok:
            self.config_manager.data["share"] = {
                "enabled": True,
                "username": self.user_input.text().strip(),
                "password": self.pass_input.text(),
                "region": region,
            }
            self.config_manager.data["language"] = self.i18n.language
            self.config_manager.save()
            self.accept()
        else:
            self.error_lbl.setText(t("login_auth_failed"))
            self.error_lbl.setToolTip(err)
            self.error_lbl.show()

    def closeEvent(self, event) -> None:
        self._closed_event.set()
        super().closeEvent(event)
