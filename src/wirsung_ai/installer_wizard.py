import sys as _sys
from pathlib import Path as _Path

if not getattr(_sys, "frozen", False):
    _src_root = str(_Path(__file__).resolve().parent.parent)
    if _src_root not in _sys.path:
        _sys.path.insert(0, _src_root)

import argparse
import base64
import os
import stat
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path
from typing import Optional, Tuple

from PyQt6.QtCore import QEasingCurve, QPropertyAnimation, Qt, pyqtSignal
from PyQt6.QtGui import QFont, QIcon, QPixmap
from PyQt6.QtNetwork import QLocalSocket
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from wirsung_ai.branding import (
    APP_COMPATIBILITY,
    APP_DIR_NAME,
    APP_EXE_NAME,
    APP_NAME,
    APP_PUBLISHER,
    APP_TAGLINE,
    APP_VERSION,
    AUTOSTART_APP_NAME,
    AUTOSTART_REG_PATH,
    INSTALLER_EXE_NAME,
    LEGACY_AUTOSTART_NAMES,
    SINGLE_INSTANCE_SERVER,
    UNINSTALL_REG_PATH,
    USER_DATA_FILES,
)
from wirsung_ai.i18n import I18nManager
from wirsung_ai.security import read_ipc_token
from wirsung_ai.ui.hidpi import build_crisp_window_icon, configure_hidpi_app, load_crisp_pixmap

if sys.platform == "win32":
    import winreg
else:
    winreg = None


APP_SOURCE_FILES = (
    "branding.py",
    "config_manager.py",
    "i18n.py",
    "dictionary.json",
    "storage.py",
    "dexcom_v3_client.py",
    "dexcom_service.py",
    "smooth_drawer.py",
    "chart_widget.py",
    "event_input_panel.py",
    "guide_dialog.py",
    "login_dialog.py",
    "settings_dialog.py",
    "widget_app.py",
    "installer_wizard.py",
    "requirements.txt",
    "config.example.json",
)


MAX_ZIP_FILES = 10_000
MAX_ZIP_UNCOMPRESSED_BYTES = 500 * 1024 * 1024


def encode_powershell_command(script: str) -> str:
    return base64.b64encode(script.encode("utf-16-le")).decode("ascii")


def safe_extract_zip(zip_path: Path, dst_dir: Path) -> int:
    dst_resolved = dst_dir.resolve()
    dst_resolved.mkdir(parents=True, exist_ok=True)
    extracted = 0
    total_bytes = 0

    with zipfile.ZipFile(zip_path, "r") as zf:
        infos = zf.infolist()
        if len(infos) > MAX_ZIP_FILES:
            raise ValueError("Archive exceeds maximum allowed file count.")

        for info in infos:
            member_name = info.filename
            if not member_name or member_name.startswith("/") or member_name.startswith("\\"):
                raise ValueError(f"Unsafe absolute path in archive: {member_name}")
            if ":" in member_name:
                raise ValueError(f"Unsafe drive specifier in archive: {member_name}")

            unix_mode = info.external_attr >> 16
            if stat.S_ISLNK(unix_mode):
                raise ValueError(f"Symlink entries are forbidden in archive: {member_name}")

            target_path = (dst_resolved / member_name).resolve()
            if target_path != dst_resolved and dst_resolved not in target_path.parents:
                raise ValueError(f"Zip Slip path traversal detected: {member_name}")

            if info.is_dir():
                target_path.mkdir(parents=True, exist_ok=True)
                continue

            total_bytes += int(info.file_size)
            if total_bytes > MAX_ZIP_UNCOMPRESSED_BYTES:
                raise ValueError("Archive exceeds maximum uncompressed size limit.")

            target_path.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src_stream, target_path.open("wb") as dst_stream:
                while True:
                    chunk = src_stream.read(65536)
                    if not chunk:
                        break
                    dst_stream.write(chunk)
            extracted += 1

    return extracted


def is_frozen_installer() -> bool:
    return bool(getattr(sys, "frozen", False))


def get_resource_dir() -> Path:
    if is_frozen_installer():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass)
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def get_source_dir() -> Path:
    if is_frozen_installer():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def get_embedded_payload_zip() -> Optional[Path]:
    cand = get_resource_dir() / "payload.zip"
    if cand.exists():
        return cand
    return None


def get_python_executables() -> Tuple[Path, Path]:
    exe = Path(sys.executable).resolve()
    pyw = exe.with_name("pythonw.exe")
    py = exe.with_name("python.exe")
    if not pyw.exists():
        pyw = exe
    if not py.exists():
        py = exe
    return py, pyw


def get_default_install_dir() -> Path:
    if sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            return Path(local_app) / APP_DIR_NAME
    return Path.home() / APP_DIR_NAME


def get_registered_install_dir() -> Optional[Path]:
    if sys.platform != "win32" or winreg is None:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_REG_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, "InstallLocation")
            if val:
                p = Path(str(val))
                if p.exists():
                    return p
    except OSError:
        return None
    return None


def get_special_folder(name: str) -> Path:
    if sys.platform != "win32":
        return Path.home()
    out = subprocess.check_output(
        ["powershell", "-NoProfile", "-Command", f"[Environment]::GetFolderPath('{name}')"],
        text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).strip()
    return Path(out)


def stop_running_widget(target_dir: Optional[Path] = None) -> None:
    token: Optional[str] = None
    candidates = []
    if target_dir is not None:
        candidates.append(target_dir)
    reg_dir = get_registered_install_dir()
    if reg_dir is not None:
        candidates.append(reg_dir)
    candidates.append(get_default_install_dir())
    for cand in candidates:
        found = read_ipc_token(cand)
        if found is not None:
            token = found
            break

    if token is None:
        return
    payload = f"QUIT:{token}".encode("ascii")

    for _ in range(3):
        sock = QLocalSocket()
        sock.connectToServer(SINGLE_INSTANCE_SERVER)
        if sock.waitForConnected(200):
            sock.write(payload)
            sock.flush()
            sock.waitForBytesWritten(200)
            sock.disconnectFromServer()
            time.sleep(0.8)
            return
        time.sleep(0.1)


def copy_application_files(src_dir: Path, dst_dir: Path) -> bool:
    dst_resolved = dst_dir.resolve()
    dst_resolved.mkdir(parents=True, exist_ok=True)

    payload_zip = get_embedded_payload_zip()
    if payload_zip is not None:
        safe_extract_zip(payload_zip, dst_resolved)
        if is_frozen_installer():
            self_exe = Path(sys.executable).resolve()
            target_uninst = dst_resolved / INSTALLER_EXE_NAME
            if self_exe != target_uninst:
                shutil.copy2(self_exe, target_uninst)
        return True

    src_resolved = src_dir.resolve()
    if src_resolved == dst_resolved:
        return False

    for rel_file in APP_SOURCE_FILES:
        src_f = src_resolved / rel_file
        if src_f.exists():
            shutil.copy2(src_f, dst_resolved / rel_file)

    src_assets = src_resolved / "assets"
    dst_assets = dst_resolved / "assets"
    if src_assets.exists():
        shutil.copytree(src_assets, dst_assets, dirs_exist_ok=True)
    return False


def remove_application_files(target_dir: Path, wipe_user_data: bool) -> Tuple[bool, bool]:
    target_resolved = target_dir.resolve()
    if not target_resolved.exists():
        return True, False

    running_inside = False
    try:
        running_inside = get_source_dir().resolve() == target_resolved
    except Exception:
        running_inside = False

    user_data_set = set(USER_DATA_FILES)
    protected_self = "installer_wizard.py"
    if is_frozen_installer():
        protected_self = Path(sys.executable).name

    for entry in list(target_resolved.iterdir()):
        if not wipe_user_data:
            if entry.name in user_data_set or ".corrupted_" in entry.name:
                continue
        if running_inside and entry.name.lower() == protected_self.lower():
            continue
        try:
            if entry.is_dir():
                shutil.rmtree(entry, ignore_errors=True)
            else:
                entry.unlink(missing_ok=True)
        except OSError:
            pass

    needs_deferred_cleanup = False
    if wipe_user_data:
        if running_inside:
            needs_deferred_cleanup = True
        else:
            shutil.rmtree(target_resolved, ignore_errors=True)
    else:
        if running_inside:
            needs_deferred_cleanup = True
        else:
            remaining = list(target_resolved.iterdir())
            if not remaining:
                try:
                    target_resolved.rmdir()
                except OSError:
                    pass

    return True, needs_deferred_cleanup


def schedule_deferred_cleanup(target_dir: Path, wipe_user_data: bool) -> None:
    if sys.platform != "win32":
        return
    escaped = str(target_dir.resolve()).replace("'", "''")
    self_name = "installer_wizard.py"
    if is_frozen_installer():
        self_name = Path(sys.executable).name

    if wipe_user_data:
        cmd = f"Start-Sleep -Seconds 2; Remove-Item -LiteralPath '{escaped}' -Recurse -Force -ErrorAction SilentlyContinue"
    else:
        self_path = str((target_dir / self_name).resolve()).replace("'", "''")
        cmd = (
            f"Start-Sleep -Seconds 2; "
            f"Remove-Item -LiteralPath '{self_path}' -Force -ErrorAction SilentlyContinue; "
            f"if ((Get-ChildItem -LiteralPath '{escaped}' -Force -ErrorAction SilentlyContinue | Measure-Object).Count -eq 0) "
            f"{{ Remove-Item -LiteralPath '{escaped}' -Force -ErrorAction SilentlyContinue }}"
        )
    encoded_cmd = encode_powershell_command(cmd)
    subprocess.Popen(
        ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-EncodedCommand", encoded_cmd],
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        close_fds=True,
    )


def create_windows_shortcut(link_path: Path, target: Path, arguments: str, workdir: Path, icon: Path, description: str) -> None:
    if sys.platform != "win32":
        return
    link_path.parent.mkdir(parents=True, exist_ok=True)

    def esc(s: str) -> str:
        return s.replace("'", "''")

    ps_script = (
        "$WshShell = New-Object -ComObject WScript.Shell; "
        f"$Shortcut = $WshShell.CreateShortcut('{esc(str(link_path))}'); "
        f"$Shortcut.TargetPath = '{esc(str(target))}'; "
        f"$Shortcut.Arguments = '{esc(arguments)}'; "
        f"$Shortcut.WorkingDirectory = '{esc(str(workdir))}'; "
        f"$Shortcut.IconLocation = '{esc(str(icon))},0'; "
        f"$Shortcut.Description = '{esc(description)}'; "
        "$Shortcut.Save()"
    )
    encoded_ps = encode_powershell_command(ps_script)
    subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded_ps],
        check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def register_windows_installation(
    install_dir: Path,
    pythonw: Path,
    enable_autostart: bool,
    desktop_shortcut: bool,
    startmenu_shortcut: bool,
    exe_mode: bool = False,
) -> None:
    if sys.platform != "win32" or winreg is None:
        return

    icon_path = install_dir / "assets" / "wirsung_ai.ico"
    if not icon_path.exists():
        alt_ico = install_dir / "_internal" / "assets" / "wirsung_ai.ico"
        if alt_ico.exists():
            icon_path = alt_ico

    if exe_mode and (install_dir / APP_EXE_NAME).exists():
        app_target = install_dir / APP_EXE_NAME
        app_args = ""
        autostart_cmd = f'"{app_target}"'
        uninst_target = install_dir / INSTALLER_EXE_NAME
        uninst_args = "--uninstall"
        uninst_cmd = f'"{uninst_target}" --uninstall'
    else:
        widget_script = install_dir / "widget_app.py"
        wizard_script = install_dir / "installer_wizard.py"
        app_target = pythonw
        app_args = f'"{widget_script}"'
        autostart_cmd = f'"{pythonw}" "{widget_script}"'
        uninst_target = pythonw
        uninst_args = f'"{wizard_script}" --uninstall'
        uninst_cmd = f'"{pythonw}" "{wizard_script}" --uninstall'

    if desktop_shortcut:
        desktop_lnk = get_special_folder("Desktop") / f"{APP_NAME}.lnk"
        create_windows_shortcut(
            desktop_lnk,
            app_target,
            app_args,
            install_dir,
            icon_path,
            f"{APP_NAME} - {APP_TAGLINE}",
        )

    if startmenu_shortcut:
        programs_dir = get_special_folder("Programs") / APP_NAME
        create_windows_shortcut(
            programs_dir / f"{APP_NAME}.lnk",
            app_target,
            app_args,
            install_dir,
            icon_path,
            f"{APP_NAME} - {APP_TAGLINE}",
        )
        create_windows_shortcut(
            programs_dir / f"Uninstall {APP_NAME}.lnk",
            uninst_target,
            uninst_args,
            install_dir,
            icon_path,
            f"Uninstall {APP_NAME}",
        )

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
        for legacy in LEGACY_AUTOSTART_NAMES:
            try:
                winreg.DeleteValue(key, legacy)
            except FileNotFoundError:
                pass
        if enable_autostart:
            winreg.SetValueEx(key, AUTOSTART_APP_NAME, 0, winreg.REG_SZ, autostart_cmd)
        else:
            try:
                winreg.DeleteValue(key, AUTOSTART_APP_NAME)
            except FileNotFoundError:
                pass

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, UNINSTALL_REG_PATH) as ukey:
        winreg.SetValueEx(ukey, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
        winreg.SetValueEx(ukey, "DisplayVersion", 0, winreg.REG_SZ, APP_VERSION)
        winreg.SetValueEx(ukey, "Publisher", 0, winreg.REG_SZ, APP_PUBLISHER)
        winreg.SetValueEx(ukey, "DisplayIcon", 0, winreg.REG_SZ, str(icon_path))
        winreg.SetValueEx(ukey, "InstallLocation", 0, winreg.REG_SZ, str(install_dir))
        winreg.SetValueEx(ukey, "UninstallString", 0, winreg.REG_SZ, uninst_cmd)
        winreg.SetValueEx(ukey, "QuietUninstallString", 0, winreg.REG_SZ, uninst_cmd)
        winreg.SetValueEx(ukey, "NoModify", 0, winreg.REG_DWORD, 0)
        winreg.SetValueEx(ukey, "NoRepair", 0, winreg.REG_DWORD, 0)


def unregister_windows_installation() -> None:
    if sys.platform != "win32" or winreg is None:
        return

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
            for name in (AUTOSTART_APP_NAME,) + LEGACY_AUTOSTART_NAMES:
                try:
                    winreg.DeleteValue(key, name)
                except FileNotFoundError:
                    pass
    except OSError:
        pass

    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, UNINSTALL_REG_PATH)
    except OSError:
        pass

    try:
        desktop = get_special_folder("Desktop")
        for lnk_name in (f"{APP_NAME}.lnk", "Dexcom Widget.lnk"):
            lnk = desktop / lnk_name
            if lnk.exists():
                lnk.unlink(missing_ok=True)
    except Exception:
        pass

    try:
        programs = get_special_folder("Programs")
        app_folder = programs / APP_NAME
        if app_folder.exists():
            shutil.rmtree(app_folder, ignore_errors=True)
        for legacy_lnk in (programs / "Dexcom Widget.lnk", programs / f"{APP_NAME}.lnk"):
            if legacy_lnk.exists():
                legacy_lnk.unlink(missing_ok=True)
    except Exception:
        pass


def install_python_dependencies(python_exe: Path, req_file: Path) -> None:
    if not req_file.exists():
        return
    subprocess.run(
        [str(python_exe), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-r", str(req_file)],
        check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def launch_widget_background(install_dir: Path, pythonw: Path, exe_mode: bool = False) -> None:
    if exe_mode and (install_dir / APP_EXE_NAME).exists():
        subprocess.Popen(
            [str(install_dir / APP_EXE_NAME)],
            cwd=str(install_dir),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            close_fds=True,
        )
        return
    widget_script = install_dir / "widget_app.py"
    if not widget_script.exists():
        return
    subprocess.Popen(
        [str(pythonw), str(widget_script)],
        cwd=str(install_dir),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        close_fds=True,
    )


class InstallerWizard(QDialog):
    progress_changed = pyqtSignal(int, str)
    operation_finished = pyqtSignal(bool, str, bool, str, bool)

    def __init__(self, start_uninstall: bool = False):
        super().__init__()
        self.src_dir = get_source_dir()
        self.res_dir = get_resource_dir()
        self.assets_dir = self.res_dir / "assets"
        dict_cand = self.res_dir / "locales" / "dictionary.json"
        if not dict_cand.exists():
            dict_cand = self.res_dir / "dictionary.json"
        self.i18n = I18nManager(str(dict_cand), configured_lang="auto")
        self._has_exe_payload = get_embedded_payload_zip() is not None

        self.installed_dir = get_registered_install_dir()
        if self.installed_dir is None:
            default_dir = get_default_install_dir()
            if (default_dir / "widget_app.py").exists() or (default_dir / APP_EXE_NAME).exists():
                self.installed_dir = default_dir

        self._start_uninstall = start_uninstall
        self._deferred_cleanup_info: Optional[Tuple[Path, bool]] = None
        self._closed_event = threading.Event()

        self.setFixedWidth(452)
        win_icon = build_crisp_window_icon(self.assets_dir)
        if not win_icon.isNull():
            self.setWindowIcon(win_icon)

        self.progress_changed.connect(self._on_progress)
        self.operation_finished.connect(self._on_finished)

        self._build_ui()
        if self._start_uninstall:
            self.setWindowTitle(self.i18n.t("wiz_uninstall_title"))
            self.stack.setCurrentWidget(self.page_uninstall)
        else:
            self.setWindowTitle(self.i18n.t("wiz_window_title"))
            self.stack.setCurrentWidget(self.page_install)

        self.setWindowOpacity(0.0)
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(190)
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
            QFrame.card {
                background-color: #11223D;
                border: 1px solid rgba(253, 186, 18, 28);
                border-radius: 14px;
            }
            QLineEdit {
                background-color: #081222;
                color: #F8FAFC;
                border: 1px solid rgba(176, 192, 214, 42);
                border-radius: 10px;
                padding: 8px 10px;
                font-size: 11px;
            }
            QLineEdit:focus {
                border: 1px solid #FDBA12;
            }
            QCheckBox {
                color: #E2E8F0;
                spacing: 8px;
                font-size: 12px;
            }
            QPushButton {
                background-color: #182D4F;
                color: #F8FAFC;
                border: 1px solid rgba(255, 255, 255, 16);
                border-radius: 11px;
                padding: 9px 16px;
                font-size: 12px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #213C67;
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
                font-weight: 700;
            }
            QPushButton.dangerBtn:hover {
                background-color: #FF453A;
                color: #FFFFFF;
            }
            QProgressBar {
                background-color: #081222;
                border: 1px solid rgba(253, 186, 18, 35);
                border-radius: 8px;
                height: 12px;
                text-align: center;
                color: transparent;
            }
            QProgressBar::chunk {
                background-color: #FDBA12;
                border-radius: 7px;
            }
            '''
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 22, 22, 20)
        root.setSpacing(14)

        hero = QHBoxLayout()
        hero.setSpacing(14)

        logo_lbl = QLabel()
        logo_file = self.assets_dir / "wirsung_ai_logo.png"
        pix = load_crisp_pixmap(logo_file, 58, 58, self)
        if pix is not None:
            logo_lbl.setPixmap(pix)
        hero.addWidget(logo_lbl)

        hero_text = QVBoxLayout()
        hero_text.setSpacing(2)
        name_lbl = QLabel(f"{APP_NAME}  v{APP_VERSION}")
        name_lbl.setFont(QFont("DM Sans", 15, QFont.Weight.Bold))
        hero_text.addWidget(name_lbl)

        tag_lbl = QLabel(APP_TAGLINE)
        tag_lbl.setWordWrap(True)
        tag_lbl.setStyleSheet("color: #B0C0D6; font-size: 10px;")
        hero_text.addWidget(tag_lbl)

        compat_lbl = QLabel(APP_COMPATIBILITY)
        compat_lbl.setStyleSheet("color: #FDBA12; font-size: 10px; font-weight: 600;")
        hero_text.addWidget(compat_lbl)

        hero.addLayout(hero_text, 1)
        root.addLayout(hero)

        self.stack = QStackedWidget()
        root.addWidget(self.stack)

        self._build_install_page()
        self._build_uninstall_page()
        self._build_progress_page()
        self._build_done_page()

    def _build_install_page(self) -> None:
        t = self.i18n.t
        self.page_install = QWidget()
        lay = QVBoxLayout(self.page_install)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        badge = QLabel()
        if self.installed_dir is not None:
            badge.setText(t("wiz_installed_badge", path=str(self.installed_dir)))
            badge.setStyleSheet(
                "background-color: rgba(253, 186, 18, 22); color: #FDBA12; "
                "border: 1px solid rgba(253, 186, 18, 65); border-radius: 10px; padding: 7px 10px; font-size: 11px;"
            )
        else:
            badge.setText(t("wiz_not_installed_badge"))
            badge.setStyleSheet(
                "background-color: rgba(253, 186, 18, 16); color: #FDBA12; "
                "border: 1px solid rgba(253, 186, 18, 45); border-radius: 10px; padding: 7px 10px; font-size: 11px;"
            )
        badge.setWordWrap(True)
        lay.addWidget(badge)

        dir_card = QFrame()
        dir_card.setProperty("class", "card")
        dl = QVBoxLayout(dir_card)
        dl.setContentsMargins(14, 12, 14, 12)
        dl.setSpacing(6)

        dir_lbl = QLabel(t("wiz_install_dir"))
        dir_lbl.setStyleSheet("color: #B0C0D6; font-size: 11px; font-weight: 600;")
        dl.addWidget(dir_lbl)

        dir_row = QHBoxLayout()
        dir_row.setSpacing(6)
        self.dir_input = QLineEdit()
        if self.installed_dir is not None:
            self.dir_input.setText(str(self.installed_dir))
        else:
            self.dir_input.setText(str(get_default_install_dir()))
        dir_row.addWidget(self.dir_input, 1)

        browse_btn = QPushButton(t("wiz_browse"))
        browse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        browse_btn.clicked.connect(self._browse_dir)
        dir_row.addWidget(browse_btn)
        dl.addLayout(dir_row)
        lay.addWidget(dir_card)

        opts_card = QFrame()
        opts_card.setProperty("class", "card")
        ol = QVBoxLayout(opts_card)
        ol.setContentsMargins(14, 12, 14, 12)
        ol.setSpacing(8)

        self.chk_desktop = QCheckBox(t("wiz_opt_desktop"))
        self.chk_desktop.setChecked(True)
        ol.addWidget(self.chk_desktop)

        self.chk_startmenu = QCheckBox(t("wiz_opt_startmenu"))
        self.chk_startmenu.setChecked(True)
        ol.addWidget(self.chk_startmenu)

        self.chk_autostart = QCheckBox(t("wiz_opt_autostart"))
        self.chk_autostart.setChecked(True)
        ol.addWidget(self.chk_autostart)

        self.chk_deps = QCheckBox(t("wiz_opt_deps"))
        self.chk_deps.setChecked(not self._has_exe_payload)
        if self._has_exe_payload:
            self.chk_deps.hide()
        ol.addWidget(self.chk_deps)

        self.chk_launch = QCheckBox(t("wiz_opt_launch"))
        self.chk_launch.setChecked(True)
        ol.addWidget(self.chk_launch)

        lay.addWidget(opts_card)

        btns = QHBoxLayout()
        btns.setSpacing(8)

        if self.installed_dir is not None:
            go_uninst = QPushButton(t("wiz_btn_uninstall"))
            go_uninst.setProperty("class", "dangerBtn")
            go_uninst.setCursor(Qt.CursorShape.PointingHandCursor)
            go_uninst.clicked.connect(lambda: self.stack.setCurrentWidget(self.page_uninstall))
            btns.addWidget(go_uninst)

        btns.addStretch()

        close_btn = QPushButton(t("wiz_btn_close"))
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.reject)
        btns.addWidget(close_btn)

        action_label = t("wiz_btn_install")
        if self.installed_dir is not None:
            action_label = t("wiz_btn_repair")
        install_btn = QPushButton(action_label)
        install_btn.setProperty("class", "primaryBtn")
        install_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        install_btn.clicked.connect(self._start_install)
        btns.addWidget(install_btn)

        lay.addLayout(btns)
        self.stack.addWidget(self.page_install)

    def _build_uninstall_page(self) -> None:
        t = self.i18n.t
        self.page_uninstall = QWidget()
        lay = QVBoxLayout(self.page_uninstall)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        card = QFrame()
        card.setProperty("class", "card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 16, 16, 16)
        cl.setSpacing(10)

        prompt = QLabel(t("wiz_uninstall_prompt"))
        prompt.setWordWrap(True)
        prompt.setStyleSheet("font-size: 12px; font-weight: 600;")
        cl.addWidget(prompt)

        target_path = self.installed_dir
        if target_path is None:
            target_path = get_default_install_dir()
        path_lbl = QLabel(str(target_path))
        path_lbl.setWordWrap(True)
        path_lbl.setStyleSheet("color: #B0C0D6; font-size: 11px;")
        cl.addWidget(path_lbl)

        self.chk_wipe_data = QCheckBox(t("wiz_opt_wipe_data"))
        self.chk_wipe_data.setChecked(False)
        cl.addWidget(self.chk_wipe_data)

        note = QLabel(t("wiz_keep_data_note"))
        note.setWordWrap(True)
        note.setStyleSheet("color: #7D91AD; font-size: 10px;")
        cl.addWidget(note)

        lay.addWidget(card)
        lay.addStretch()

        btns = QHBoxLayout()
        btns.setSpacing(8)

        if not self._start_uninstall:
            back_btn = QPushButton(t("wiz_btn_back"))
            back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            back_btn.clicked.connect(lambda: self.stack.setCurrentWidget(self.page_install))
            btns.addWidget(back_btn)

        btns.addStretch()

        cancel_btn = QPushButton(t("wiz_btn_close"))
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self.reject)
        btns.addWidget(cancel_btn)

        confirm_btn = QPushButton(t("wiz_confirm_uninstall"))
        confirm_btn.setProperty("class", "dangerBtn")
        confirm_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        confirm_btn.clicked.connect(self._start_uninstall_worker)
        btns.addWidget(confirm_btn)

        lay.addLayout(btns)
        self.stack.addWidget(self.page_uninstall)

    def _build_progress_page(self) -> None:
        self.page_progress = QWidget()
        lay = QVBoxLayout(self.page_progress)
        lay.setContentsMargins(0, 12, 0, 12)
        lay.setSpacing(14)

        card = QFrame()
        card.setProperty("class", "card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 22, 16, 22)
        cl.setSpacing(12)

        self.progress_lbl = QLabel("...")
        self.progress_lbl.setWordWrap(True)
        self.progress_lbl.setStyleSheet("font-size: 12px; font-weight: 600;")
        cl.addWidget(self.progress_lbl)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        cl.addWidget(self.progress_bar)

        lay.addWidget(card)
        lay.addStretch()
        self.stack.addWidget(self.page_progress)

    def _build_done_page(self) -> None:
        t = self.i18n.t
        self.page_done = QWidget()
        lay = QVBoxLayout(self.page_done)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)

        card = QFrame()
        card.setProperty("class", "card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 20, 16, 20)
        cl.setSpacing(8)

        self.done_icon_lbl = QLabel("✓")
        self.done_icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.done_icon_lbl.setFont(QFont("DM Sans", 28, QFont.Weight.Bold))
        self.done_icon_lbl.setStyleSheet("color: #FDBA12;")
        cl.addWidget(self.done_icon_lbl)

        self.done_msg_lbl = QLabel("")
        self.done_msg_lbl.setWordWrap(True)
        self.done_msg_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.done_msg_lbl.setStyleSheet("font-size: 12px; color: #E2E8F0;")
        cl.addWidget(self.done_msg_lbl)

        lay.addWidget(card)
        lay.addStretch()

        btns = QHBoxLayout()
        btns.addStretch()
        finish_btn = QPushButton(t("wiz_btn_finish"))
        finish_btn.setProperty("class", "primaryBtn")
        finish_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        finish_btn.clicked.connect(self._on_finish_clicked)
        btns.addWidget(finish_btn)
        lay.addLayout(btns)

        self.stack.addWidget(self.page_done)

    def _browse_dir(self) -> None:
        selected = QFileDialog.getExistingDirectory(self, self.i18n.t("wiz_install_dir"), self.dir_input.text())
        if selected:
            chosen = Path(selected)
            if chosen.name.lower() != APP_DIR_NAME.lower():
                chosen = chosen / APP_DIR_NAME
            self.dir_input.setText(str(chosen))

    def _start_install(self) -> None:
        t = self.i18n.t
        install_dir = Path(self.dir_input.text().strip())
        desktop = self.chk_desktop.isChecked()
        startmenu = self.chk_startmenu.isChecked()
        autostart = self.chk_autostart.isChecked()
        install_deps = self.chk_deps.isChecked() and (not self._has_exe_payload)
        launch_after = self.chk_launch.isChecked()

        self.stack.setCurrentWidget(self.page_progress)

        def worker() -> None:
            try:
                py_exe, pyw_exe = get_python_executables()
                self._emit_progress(15, t("wiz_step_stopping"))
                stop_running_widget(install_dir)

                self._emit_progress(35, t("wiz_step_copying"))
                exe_mode = copy_application_files(self.src_dir, install_dir)

                if install_deps:
                    self._emit_progress(55, t("wiz_step_deps"))
                    install_python_dependencies(py_exe, install_dir / "requirements.txt")

                self._emit_progress(80, t("wiz_step_shortcuts"))
                register_windows_installation(
                    install_dir=install_dir,
                    pythonw=pyw_exe,
                    enable_autostart=autostart,
                    desktop_shortcut=desktop,
                    startmenu_shortcut=startmenu,
                    exe_mode=exe_mode,
                )

                self._emit_progress(95, t("wiz_step_register"))
                if launch_after:
                    launch_widget_background(install_dir, pyw_exe, exe_mode=exe_mode)

                self._emit_progress(100, t("wiz_step_done_install"))
                self._emit_finished(True, t("wiz_step_done_install"), False, str(install_dir), False)
            except Exception as exc:
                self._emit_finished(False, t("wiz_error", err=str(exc)), False, "", False)

        threading.Thread(target=worker, daemon=True).start()

    def _start_uninstall_worker(self) -> None:
        t = self.i18n.t
        target_dir = self.installed_dir
        if target_dir is None:
            target_dir = get_default_install_dir()
        wipe_data = self.chk_wipe_data.isChecked()

        self.stack.setCurrentWidget(self.page_progress)

        def worker() -> None:
            try:
                self._emit_progress(20, t("wiz_step_stopping"))
                stop_running_widget(target_dir)

                self._emit_progress(50, t("wiz_step_removing_reg"))
                unregister_windows_installation()

                self._emit_progress(80, t("wiz_step_removing_files"))
                _, needs_deferred = remove_application_files(target_dir, wipe_user_data=wipe_data)

                self._emit_progress(100, t("wiz_step_done_uninstall"))
                if wipe_data:
                    msg = t("wiz_step_done_uninstall")
                else:
                    msg = t("wiz_step_done_uninstall_kept", path=str(target_dir))
                self._emit_finished(True, msg, needs_deferred, str(target_dir), wipe_data)
            except Exception as exc:
                self._emit_finished(False, t("wiz_error", err=str(exc)), False, "", False)

        threading.Thread(target=worker, daemon=True).start()

    def _emit_progress(self, value: int, message: str) -> None:
        if not self._closed_event.is_set():
            try:
                self.progress_changed.emit(value, message)
            except RuntimeError:
                return

    def _emit_finished(self, ok: bool, message: str, needs_deferred: bool, target_path: str, wipe_data: bool) -> None:
        if not self._closed_event.is_set():
            try:
                self.operation_finished.emit(ok, message, needs_deferred, target_path, wipe_data)
            except RuntimeError:
                return

    def _on_progress(self, value: int, message: str) -> None:
        self.progress_bar.setValue(value)
        self.progress_lbl.setText(message)

    def _on_finished(self, ok: bool, message: str, needs_deferred: bool, target_path: str, wipe_data: bool) -> None:
        if ok:
            self.done_icon_lbl.setText("✓")
            self.done_icon_lbl.setStyleSheet("color: #FDBA12;")
        else:
            self.done_icon_lbl.setText("!")
            self.done_icon_lbl.setStyleSheet("color: #FF453A;")

        self.done_msg_lbl.setText(message)
        if needs_deferred and target_path:
            self._deferred_cleanup_info = (Path(target_path), wipe_data)
        self.stack.setCurrentWidget(self.page_done)

    def closeEvent(self, event) -> None:
        self._closed_event.set()
        super().closeEvent(event)

    def _on_finish_clicked(self) -> None:
        if self._deferred_cleanup_info is not None:
            path, wipe = self._deferred_cleanup_info
            schedule_deferred_cleanup(path, wipe)
        self.accept()


def main() -> None:
    parser = argparse.ArgumentParser(description=f"{APP_NAME} Setup Wizard")
    parser.add_argument("--uninstall", action="store_true")
    args = parser.parse_args()

    configure_hidpi_app()
    app = QApplication(sys.argv)
    wiz = InstallerWizard(start_uninstall=args.uninstall)
    wiz.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
