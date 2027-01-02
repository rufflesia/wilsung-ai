<p align="center">
  <img src="assets/github_banner.png" alt="Wirsung AI — Open-Source Glucose Desktop Client & Widget" width="100%" />
</p>

<h1 align="center">Wirsung AI</h1>

<p align="center">
  <strong>Open-Source Glucose Desktop Client &amp; Widget</strong><br />
  Compatible with <strong>Dexcom G7 / ONE+ / G6</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-v0.5.2%20Widget%2B-FDBA12?style=for-the-badge&labelColor=0B172A" alt="Version v0.5.2 Widget+" />
  <img src="https://img.shields.io/badge/license-GPL--3.0-182D4F?style=for-the-badge&labelColor=0B172A&logo=gnu&logoColor=FDBA12" alt="License GPL-3.0" />
  <img src="https://img.shields.io/badge/platform-Windows%20%7C%20Linux-182D4F?style=for-the-badge&labelColor=0B172A&logo=linux&logoColor=FDBA12" alt="Platform Windows and Linux" />
  <img src="https://img.shields.io/badge/encryption-AES--256--GCM-182D4F?style=for-the-badge&labelColor=0B172A" alt="Encryption AES-256-GCM" />
</p>

> **Notice:** Wirsung AI is an independent, unofficial open-source desktop client and is **not affiliated with or endorsed by Dexcom, Inc.** It is **not a medical device** — never make insulin dosing or treatment decisions based solely on this software. See [THIRDPARTY.md](THIRDPARTY.md) for full trademark and medical notices.

---

## What's New in `v0.5.2` — *Widget+*

- **Canonical GPL-3.0 Open-Source Client Architecture:** Replaced the short license notice with the full canonical **GNU General Public License v3.0** (`LICENSE`), embedded `LicenseFile` into Windows Inno Setup, added dedicated [PRIVACY.md](PRIVACY.md) and [SECURITY.md](SECURITY.md) policies, and added a pure-JSON remote forecasting protocol contract (`build_forecast_payload` / `parse_forecast_response` in `ml_interface.py`) so Wirsung AI stays a 100% auditable open-source client decoupled from any optional external forecasting services.
- **SignPath Foundation CI Code Signing Integration:** Upgraded `.github/workflows/release.yml` to integrate the official `signpath/github-action-submit-signing-request@v2` workflow (signing both `WirsungAI.exe` before packaging and `WirsungAI-v*-Windows-Setup.exe` after Inno Setup) with automatic PE version synchronization and `SHA256SUMS.txt` verification.

---

## Smart Edge-Docked Notch & Auto-Dodge

Drag Compact (Number-Only) Mode to the **top**, **left**, or **right** screen edge to snap it seamlessly into a curved hardware-style notch. Side notches rotate only the glucose value by 90° while keeping trend arrows upright, radiate tight pulse waves strictly **inward**, auto-dodge to the opposite edge on hover, and stretch elastically with a tapered golden crescent rim before popping cleanly back into floating or full mode:

<p align="center">
  <img src="assets/guides/smart_notch_demo.gif" alt="Wirsung AI Smart Notch — 1. Edge-Docked Curved Notch, 2. Compact Inward Waves, 3. Hover Auto-Dodge, 4. Elastic Pull-to-Undock & Top-Right Morph" width="80%" />
</p>

---

## Key Features

- **Brand-Cohesive Open-Source Desktop Client:** Deep navy glass interface (`#0B172A`) with sun-gold accents (`#FDBA12`), smooth top-right in-place morphing, collapsible **`Σ`** multi-period average glucose drawer (`3d · 1w · 1m · 3m · 1y` with `2 px` TIR/progress bars), smart `2.0s` activity-aware hover click-through ghost mode, adjustable opacity (`Ctrl + Mouse Wheel`), always-on-top pinning, and single-instance protection on Windows and Linux.
- **Compact Perimeter Pulse Waves:** Subtle ripples radiate tightly outside the widget edge on new readings — including inward directional waves in **Notch Mode** — colored **Yellow** in target range (`70–180 mg/dL`) and **Red** out of range (`<70` or `>180 mg/dL`).
- **Live Taskbar & System Tray Icon:** Multi-resolution auto-fitted badge displaying current glucose value (`mg/dL` or `mmol/L`) and trend arrow (or stale `-- ?` warning after 15 minutes) with concise taskbar titles.
- **Interactive Multi-Style Chart & Event Logging:** `1h / 3h / 6h / 12h / 24h` windows with historical panning and **`● Live`** snap-back, 4 display styles (**Line + Dots**, **Smooth Area**, **Dots Only**, **Time-Bucketed Bars**), toggleable event markers (`Carbs`, `Insulin`, `Exercise`, `Health`, `BGM`) with active-filter indicator dot, built-in planner (`+3h` confirmation — disabled for fingerstick BGM), recent log management with **`↺ Undo`**, **Dexcom CLARITY CSV** import, and optional **Dexcom API v3 (`/events`)**.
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
- **`WirsungAI-v0.5.2-Windows-Setup.exe`** — Native Windows Inno Setup installer (`%LOCALAPPDATA%\WirsungAI`, no admin rights needed, clean uninstall via Windows Apps & Features).
- **`SHA256SUMS.txt`** — SHA-256 verification checksums for all release artifacts.

### Linux (Ubuntu / Debian & x86_64)
- **Debian / Ubuntu (`.deb`):**
  ```bash
  sudo apt install ./WirsungAI-v0.5.2-Linux-amd64.deb
  wirsung-ai
  ```
- **Universal Linux (`.tar.gz`):**
  ```bash
  tar -xzf WirsungAI-v0.5.2-Linux-x86_64.tar.gz
  cd wirsung-ai-v0.5.2-linux-x86_64
  ./install-linux.sh
  ```

### Running Tests Locally
```bash
python -m pip install -r requirements.txt -r requirements-dev.txt
pytest -v
```

---

## Code Signing Policy

Free code signing provided by [SignPath.io](https://signpath.io), certificate by [SignPath Foundation](https://signpath.org).

### Team Roles

| Role | GitHub Account |
|---|---|
| **Authors / Committers** | [@rufflesia](https://github.com/rufflesia) |
| **Reviewers** | [@rufflesia](https://github.com/rufflesia) |
| **Approvers** | [@rufflesia](https://github.com/rufflesia) |

### Signing & Privacy Commitments

- **Verified Open-Source Builds Only:** Official Windows binaries (`WirsungAI.exe` and `WirsungAI-v*-Windows-Setup.exe`) are compiled exclusively from this public repository on GitHub-hosted runners and are never bundled with proprietary or closed-source binaries. Third-party runtime libraries are not re-signed.
- **Privacy & Open-Client Boundary:** This program will not transfer any information to other networked systems unless specifically requested by the user. See [PRIVACY.md](PRIVACY.md) and [SECURITY.md](SECURITY.md) for full details.

---

## Third-Party Notices & License

- **License:** Distributed under the **GNU General Public License v3.0 or later (`GPL-3.0-or-later`)** for full compatibility with PyQt6. See [LICENSE](LICENSE).
- **Third-Party Software & Dexcom Notice:** Full trademark acknowledgments, open-client boundary details, medical disclaimers, and upstream dependency licenses are documented in [THIRDPARTY.md](THIRDPARTY.md).
