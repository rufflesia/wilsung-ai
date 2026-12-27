<p align="center">
  <img src="assets/github_banner.png" alt="Wilsung AI — Your AI-Powered Glucose Assistant & Desktop Widget" width="100%" />
</p>

<h1 align="center">Wilsung AI</h1>

<p align="center">
  <strong>Your AI-Powered Glucose Assistant &amp; Desktop Widget</strong><br />
  Compatible with <strong>Dexcom G7 / ONE+ / G6</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-v0.2.1%20Curved%20Notch-FDBA12?style=for-the-badge&labelColor=0B172A" alt="Version v0.2.1 Curved Notch & Performance" />
  <img src="https://img.shields.io/badge/license-GPL--3.0-38BDF8?style=for-the-badge&labelColor=0B172A" alt="License GPL-3.0" />
  <img src="https://img.shields.io/badge/platform-Windows%20%7C%20Linux-FDBA12?style=for-the-badge&labelColor=0B172A" alt="Platform Windows and Linux" />
  <img src="https://img.shields.io/badge/encryption-AES--256--GCM-30D158?style=for-the-badge&labelColor=0B172A" alt="Encryption AES-256-GCM" />
</p>

> **Notice:** Wilsung AI is an independent, unofficial open-source project and is **not affiliated with or endorsed by Dexcom, Inc.** It is **not a medical device** — never make insulin dosing or treatment decisions based solely on this software. See [THIRDPARTY.md](THIRDPARTY.md) for full trademark and medical notices.

---

## What's New in `v0.2.1` — *Curved Notch & Performance*

- **Curved Flared Notch Silhouette (`build_notch_path`):** Docked top, left, and right notches now feature smooth $G^1$ concave shoulders flaring seamlessly into the screen edge (narrower tip, wider edge join), with matching curved inward pulse ripples.
- **Upright Trend Arrows on Side Notches:** Vertical left/right notches rotate only the glucose value by 90° while keeping trend arrows (`↑`, `↗`, `→`, `↘`, `↓`) upright so rising/falling directions are always crystal clear.
- **Continuous Pull-to-Undock Dragging:** Fixed mouse-grab drop when pulling out of side/top notches by using explicit drag mouse capture (`grabMouse`/`releaseMouse`), transparent-for-mouse display labels, synchronous `sizeHint()` resizing, and deferred tray menu updates.
- **Smart Activity-Aware Ghost Mode (`2.0s` Delay):** Increased hover-ghost stillness threshold to **2.0 seconds** and added `SmartGhostGuard` — active cursor movement resets the timer, hovering over buttons or opening drawers suppresses ghosting, and clicking/scrolling activates a **3.0s interaction cooldown**.
- **Rendering & Transition Optimizations:** Replaced CPU-heavy `QGraphicsDropShadowEffect` offscreen blurs with lightweight layered vector shadows, added HiDPI `QPixmap` static-layer caching in `GlucoseChartWidget` (zero re-rasterization on tooltip hover or wave ticks), deduplicated 15-second UI style/font repaints, and added smooth slide + opacity transitions across Full/Compact and Notch Dodge switches.

---

## Key Features

- **Brand-Cohesive Desktop Widget:** Deep navy glass interface (`#0B172A`) with sun-gold accents (`#FDBA12`), smooth collapsible drawers, adjustable opacity (`Ctrl + Mouse Wheel`), always-on-top pinning, and single-instance protection on Windows and Linux.
- **Outer Perimeter Vibration Waves:** Compact pulse ripples radiate just outside the widget edge on new readings — including in **Number-Only (Compact) Mode** — colored **Yellow** in target range (`70–180 mg/dL`) and **Red** out of range (`<70` or `>180 mg/dL`).
- **Live Taskbar & System Tray Icon:** Multi-resolution live badge displaying current glucose value and trend arrow (or stale `-- ?` warning after 15 minutes).
- **Interactive Multi-Style Chart & Event Logging:** `1h / 3h / 6h / 12h / 24h` windows, 4 display styles (**Line + Dots**, **Smooth Area**, **Dots Only**, **Step Bars**), toggleable event markers (`Carbs`, `Insulin`, `Exercise`, `Health`, `BGM`), built-in planner (`+3h` confirmation — disabled for fingerstick BGM), **Dexcom CLARITY CSV** import, and optional **Dexcom API v3 (`/events`)**.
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
- **`WilsungAI-v0.2.1-Windows-Installer.exe`** — Custom Wilsung AI GUI Installer & Uninstaller (`%LOCALAPPDATA%\WilsungAI`, no admin rights needed).
- **`WilsungAI-v0.2.1-Windows-Setup.exe`** — Native Windows Inno Setup wizard.
- **`WilsungAI-v0.2.1-Windows-Portable.zip`** — Standalone portable `.exe` bundle.

### Linux (Ubuntu / Debian & x86_64)
- **Debian / Ubuntu (`.deb`):**
  ```bash
  sudo apt install ./WilsungAI-v0.2.1-Linux-amd64.deb
  wilsung-ai
  ```
- **Universal Linux (`.tar.gz`):**
  ```bash
  tar -xzf WilsungAI-v0.2.1-Linux-x86_64.tar.gz
  cd wilsung-ai-v0.2.1-linux-x86_64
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
