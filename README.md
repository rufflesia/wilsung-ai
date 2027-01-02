<p align="center">
  <img src="assets/github_banner.png" alt="Wirsung AI — Your AI-Powered Glucose Assistant & Desktop Widget" width="100%" />
</p>

<h1 align="center">Wirsung AI</h1>

<p align="center">
  <strong>Your AI-Powered Glucose Assistant &amp; Desktop Widget</strong><br />
  Compatible with <strong>Dexcom G7 / ONE+ / G6</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-v0.5.0%20Widget%2B-FDBA12?style=for-the-badge&labelColor=0B172A" alt="Version v0.5.0 Widget+" />
  <img src="https://img.shields.io/badge/license-GPL--3.0-182D4F?style=for-the-badge&labelColor=0B172A&logo=gnu&logoColor=FDBA12" alt="License GPL-3.0" />
  <img src="https://img.shields.io/badge/platform-Windows%20%7C%20Linux-182D4F?style=for-the-badge&labelColor=0B172A&logo=linux&logoColor=FDBA12" alt="Platform Windows and Linux" />
  <img src="https://img.shields.io/badge/encryption-AES--256--GCM-182D4F?style=for-the-badge&labelColor=0B172A" alt="Encryption AES-256-GCM" />
</p>

> **Notice:** Wirsung AI is an independent, unofficial open-source project and is **not affiliated with or endorsed by Dexcom, Inc.** It is **not a medical device** — never make insulin dosing or treatment decisions based solely on this software. See [THIRDPARTY.md](THIRDPARTY.md) for full trademark and medical notices.

---

## What's New in `v0.5.0` — *Widget+*

- **Instant Unit Switching (`mg/dL` ↔ `mmol/L`):** Switch units anytime from **Settings** or the **right-click / system tray menu**. Updates the hero readout, delta badge, vertical notch, live taskbar/tray icon, taskbar title, chart target axes (`180 / 70` ↔ `10.0 / 3.9`), tooltips, multi-period average drawer (`Σ`), and fingerstick BGM input automatically while keeping internal storage normalized.
- **Historical Chart Panning & Live Snap-Back:** Scroll the mouse wheel over the chart, drag horizontally across the plot, or click the new **`‹` / `›`** navigation controls to browse older hours and past days directly from indexed SQLite history. A gold **`● Live`** pill appears whenever viewing past data so you can jump straight back to live readings in one click.
- **Event Undo (`↺`) & Recent Logs (`24h`):** Added a **Recent Logs** list inside the event drawer with one-click delete (`×`) and an inline **`↺ Undo`** action that cleanly reverts both accidental new entries and accidental deletions across SQLite and encrypted JSON backups.
- **Clean Undock Release (Bounce Removed):** Removed the undock pop-bounce overlay completely to eliminate the transient rectangular background artifact when popping out of a docked notch.

---

## Smart Edge-Docked Notch & Auto-Dodge

Drag Compact (Number-Only) Mode to the **top**, **left**, or **right** screen edge to snap it seamlessly into a curved hardware-style notch. Side notches rotate only the glucose value by 90° while keeping trend arrows upright, radiate tight pulse waves strictly **inward**, auto-dodge to the opposite edge on hover, and stretch elastically with a tapered golden crescent rim before popping cleanly back into floating or full mode:

<p align="center">
  <img src="assets/guides/smart_notch_demo.gif" alt="Wirsung AI Smart Notch — 1. Edge-Docked Curved Notch, 2. Compact Inward Waves, 3. Hover Auto-Dodge, 4. Elastic Pull-to-Undock & Top-Right Morph" width="80%" />
</p>

---

## Key Features

- **Brand-Cohesive Desktop Widget:** Deep navy glass interface (`#0B172A`) with sun-gold accents (`#FDBA12`), smooth top-right in-place morphing, collapsible **`Σ`** multi-period average glucose drawer (`3d · 1w · 1m · 3m · 1y` with `2 px` TIR/progress bars), smart `2.0s` activity-aware hover click-through ghost mode, adjustable opacity (`Ctrl + Mouse Wheel`), always-on-top pinning, and single-instance protection on Windows and Linux.
- **Compact Perimeter Pulse Waves:** Subtle ripples radiate tightly outside the widget edge on new readings — including inward directional waves in **Notch Mode** — colored **Yellow** in target range (`70–180 mg/dL`) and **Red** out of range (`<70` or `>180 mg/dL`).
- **Live Taskbar & System Tray Icon:** Multi-resolution auto-fitted badge displaying current glucose value (`mg/dL` or `mmol/L`) and trend arrow (or stale `-- ?` warning after 15 minutes) with concise taskbar titles.
- **Interactive Multi-Style Chart & Event Logging:** `1h / 3h / 6h / 12h / 24h` windows with historical panning, 4 display styles (**Line + Dots**, **Smooth Area**, **Dots Only**, **Time-Bucketed Bars**), toggleable event markers (`Carbs`, `Insulin`, `Exercise`, `Health`, `BGM`) with active-filter indicator dot, built-in planner (`+3h` confirmation — disabled for fingerstick BGM), recent log management with **Undo**, **Dexcom CLARITY CSV** import, and optional **Dexcom API v3 (`/events`)**.
- **Security at Rest:** AES-256-GCM encryption for credentials, OAuth2 tokens, history archives, and SQLite notes, protected by Windows DPAPI on Windows and `0600` permissions on Linux.
- **5 Languages Auto-Detected:** Turkish (`TR`), English (`EN`), German (`DE`), Spanish (`ES`), and French (`FR`).

---

## Visual Onboarding Guide

First-time users can view this walkthrough inside the app via **`? How do I connect?`**:

| Step 1 — Turn On Share | Step 2 — Add One Follower | Step 3 — Sign In |
| :---: | :---: | :---: |
| ![Step 1: Open Dexcom Share](assets/guides/step1_open_share.gif) | ![Step 2: Add Follower](assets/guides/step2_add_follower.gif) | ![Step 3: Sign In](assets/guides/step3_sign_in.gif) |
| Open the official Dexcom app on your phone and toggle **Share ON**. | Invite at least **1 follower** (your own secondary email works). | Sign in with your **primary** Dexcom credentials. Language & region auto-configure. |

---

## Download & Installation

Pre-built **Windows** and **Linux** installers are built automatically by **GitHub Actions** after passing the test and security gate.

### Windows
Download from [**GitHub Releases**](../../releases):
- **`WirsungAI-v0.5.0-Windows-Installer.exe`** — Custom Wirsung AI GUI Installer & Uninstaller (`%LOCALAPPDATA%\WirsungAI`, no admin rights needed).
- **`WirsungAI-v0.5.0-Windows-Setup.exe`** — Native Windows Inno Setup wizard.
- **`WirsungAI-v0.5.0-Windows-Portable.zip`** — Standalone portable `.exe` bundle.

### Linux (Ubuntu / Debian & x86_64)
- **Debian / Ubuntu (`.deb`):**
  ```bash
  sudo apt install ./WirsungAI-v0.5.0-Linux-amd64.deb
  wirsung-ai
  ```
- **Universal Linux (`.tar.gz`):**
  ```bash
  tar -xzf WirsungAI-v0.5.0-Linux-x86_64.tar.gz
  cd wirsung-ai-v0.5.0-linux-x86_64
  ./install-linux.sh
  ```

### Running Tests Locally
```bash
python -m pip install -r requirements.txt -r requirements-dev.txt
pytest -v
```

---

## Third-Party Notices & License

- **License:** Distributed under the **GNU General Public License v3.0 or later (`GPL-3.0-or-later`)** for full compatibility with PyQt6. See [LICENSE](LICENSE).
- **Third-Party Software & Dexcom Notice:** Full trademark acknowledgments, medical disclaimers, and upstream dependency licenses are documented in [THIRDPARTY.md](THIRDPARTY.md).
