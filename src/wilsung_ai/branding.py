APP_NAME = "Wilsung AI"
APP_TAGLINE = "Your AI-Powered Glucose Assistant & Desktop Widget"
APP_COMPATIBILITY = "Compatible with Dexcom G7 / ONE+"
APP_VERSION = "0.2.2"
APP_RELEASE_CODENAME = "Analytics, Backfill & Smooth Morph"
APP_PUBLISHER = "Wilsung AI"
APP_DIR_NAME = "WilsungAI"
APP_EXE_NAME = "WilsungAI.exe"
INSTALLER_EXE_NAME = "WilsungAI-Installer.exe"
LINUX_BIN_NAME = "WilsungAI"
LINUX_DESKTOP_ID = "wilsung-ai.desktop"

APP_USER_MODEL_ID = "WilsungAI.GlucoseAssistant.Widget.022"
SINGLE_INSTANCE_MUTEX = "Local\\WilsungAI_GlucoseWidget_Mutex_v022"
SINGLE_INSTANCE_SERVER = "WilsungAI_GlucoseWidget_Pipe_v022"

AUTOSTART_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_APP_NAME = "WilsungAI"
UNINSTALL_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\WilsungAI"

LEGACY_AUTOSTART_NAMES = ("DexcomGlucoseWidget",)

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
