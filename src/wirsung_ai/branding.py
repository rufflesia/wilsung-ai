APP_NAME = "Wirsung AI"
APP_TAGLINE = "Your AI-Powered Glucose Assistant & Desktop Widget"
APP_COMPATIBILITY = "Compatible with Dexcom G7 / ONE+"
APP_VERSION = "0.4.1"
APP_RELEASE_CODENAME = "Widget+"
APP_PUBLISHER = "Wirsung AI"
APP_DIR_NAME = "WirsungAI"
APP_EXE_NAME = "WirsungAI.exe"
INSTALLER_EXE_NAME = "WirsungAI-Installer.exe"
LINUX_BIN_NAME = "WirsungAI"
LINUX_DESKTOP_ID = "wirsung-ai.desktop"

APP_USER_MODEL_ID = "WirsungAI.GlucoseAssistant.Widget.041"
SINGLE_INSTANCE_MUTEX = "Local\\WirsungAI_GlucoseWidget_Mutex_v041"
SINGLE_INSTANCE_SERVER = "WirsungAI_GlucoseWidget_Pipe_v041"

AUTOSTART_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_APP_NAME = "WirsungAI"
UNINSTALL_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\WirsungAI"

LEGACY_AUTOSTART_NAMES = ("DexcomGlucoseWidget", "WilsungAI")

BRAND_NAVY_DEEP = "#0B172A"
BRAND_NAVY_SURFACE = "#11223D"
BRAND_NAVY_ELEVATED = "#182D4F"
BRAND_NAVY_INPUT = "#081222"
BRAND_GOLD = "#FDBA12"
BRAND_GOLD_BRIGHT = "#FFD23F"
BRAND_RED = "#FF453A"
BRAND_TEXT_PRIMARY = "#F8FAFC"
BRAND_TEXT_SECONDARY = "#B0C0D6"
BRAND_TEXT_MUTED = "#7D91AD"

USER_DATA_FILES = (
    "config.json",
    "widget_state.json",
    "wirsung_ai.key",
    "wilsung_ai.key",
    ".ipc_token",
    "glucose_history.json",
    "glucose_history.json.bak",
    "events_history.json",
    "events_history.json.bak",
    "glucose_monitor.db",
    "glucose_monitor.db-shm",
    "glucose_monitor.db-wal",
)
