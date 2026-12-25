#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="${HOME}/.local/opt/wilsung-ai"
BIN_DIR="${HOME}/.local/bin"
APPS_DIR="${HOME}/.local/share/applications"
ICONS_DIR="${HOME}/.local/share/icons/hicolor/256x256/apps"
AUTOSTART_DIR="${HOME}/.config/autostart"

if [[ "${1:-}" == "--uninstall" ]]; then
  pkill -f "WilsungAI" || true
  rm -rf "${APP_DIR}"
  rm -f "${BIN_DIR}/wilsung-ai"
  rm -f "${APPS_DIR}/wilsung-ai.desktop"
  rm -f "${AUTOSTART_DIR}/wilsung-ai.desktop"
  rm -f "${ICONS_DIR}/wilsung-ai.png"
  echo "[OK] Wilsung AI uninstalled. User history in ~/.local/share/WilsungAI was preserved."
  exit 0
fi

mkdir -p "${APP_DIR}" "${BIN_DIR}" "${APPS_DIR}" "${ICONS_DIR}" "${AUTOSTART_DIR}"
cp -rf "${SCRIPT_DIR}/WilsungAI/." "${APP_DIR}/"
chmod +x "${APP_DIR}/WilsungAI"
ln -sf "${APP_DIR}/WilsungAI" "${BIN_DIR}/wilsung-ai"

if [[ -f "${SCRIPT_DIR}/wilsung_ai_logo.png" ]]; then
  cp -f "${SCRIPT_DIR}/wilsung_ai_logo.png" "${ICONS_DIR}/wilsung-ai.png"
fi

cat > "${APPS_DIR}/wilsung-ai.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Wilsung AI
Comment=Your AI-Powered Glucose Assistant & Desktop Widget
Exec=${APP_DIR}/WilsungAI
Icon=${ICONS_DIR}/wilsung-ai.png
Terminal=false
Categories=Utility;MedicalSoftware;
EOF

cp -f "${APPS_DIR}/wilsung-ai.desktop" "${AUTOSTART_DIR}/wilsung-ai.desktop"
echo "X-GNOME-Autostart-enabled=true" >> "${AUTOSTART_DIR}/wilsung-ai.desktop"

echo "[OK] Wilsung AI installed to ${APP_DIR}"
echo "     Launch from your application menu or run: ${BIN_DIR}/wilsung-ai"
