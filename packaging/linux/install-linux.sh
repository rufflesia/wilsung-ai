#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="${HOME}/.local/opt/wirsung-ai"
BIN_DIR="${HOME}/.local/bin"
APPS_DIR="${HOME}/.local/share/applications"
ICONS_DIR="${HOME}/.local/share/icons/hicolor/256x256/apps"
AUTOSTART_DIR="${HOME}/.config/autostart"

if [[ "${1:-}" == "--uninstall" ]]; then
  pkill -f "WirsungAI" || true
  rm -rf "${APP_DIR}"
  rm -f "${BIN_DIR}/wirsung-ai"
  rm -f "${APPS_DIR}/wirsung-ai.desktop"
  rm -f "${AUTOSTART_DIR}/wirsung-ai.desktop"
  rm -f "${ICONS_DIR}/wirsung-ai.png"
  echo "[OK] Wirsung AI uninstalled. User history in ~/.local/share/WirsungAI was preserved."
  exit 0
fi

mkdir -p "${APP_DIR}" "${BIN_DIR}" "${APPS_DIR}" "${ICONS_DIR}" "${AUTOSTART_DIR}"
cp -rf "${SCRIPT_DIR}/WirsungAI/." "${APP_DIR}/"
chmod +x "${APP_DIR}/WirsungAI"
ln -sf "${APP_DIR}/WirsungAI" "${BIN_DIR}/wirsung-ai"

if [[ -f "${SCRIPT_DIR}/wirsung_ai_logo.png" ]]; then
  cp -f "${SCRIPT_DIR}/wirsung_ai_logo.png" "${ICONS_DIR}/wirsung-ai.png"
fi

cat > "${APPS_DIR}/wirsung-ai.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Wirsung AI
Comment=Your AI-Powered Glucose Assistant & Desktop Widget
Exec=${APP_DIR}/WirsungAI
Icon=${ICONS_DIR}/wirsung-ai.png
Terminal=false
Categories=Utility;MedicalSoftware;
EOF

cp -f "${APPS_DIR}/wirsung-ai.desktop" "${AUTOSTART_DIR}/wirsung-ai.desktop"
echo "X-GNOME-Autostart-enabled=true" >> "${AUTOSTART_DIR}/wirsung-ai.desktop"

echo "[OK] Wirsung AI installed to ${APP_DIR}"
echo "     Launch from your application menu or run: ${BIN_DIR}/wirsung-ai"
