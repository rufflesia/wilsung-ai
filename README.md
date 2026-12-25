<p align="center">
  <img src="assets/github_banner.png" alt="Wilsung AI — Your AI-Powered Glucose Assistant & Desktop Widget" width="100%" />
</p>

<h1 align="center">Wilsung AI</h1>

<p align="center">
  <strong>Your AI-Powered Glucose Assistant &amp; Desktop Widget</strong><br />
  Compatible with <strong>Dexcom G7 / ONE+ / G6</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-v0.0.1-FDBA12?style=for-the-badge&labelColor=0B172A" alt="Version v0.0.1" />
  <img src="https://img.shields.io/badge/license-GPL--3.0-38BDF8?style=for-the-badge&labelColor=0B172A" alt="License GPL-3.0" />
  <img src="https://img.shields.io/badge/platform-Windows%20%7C%20Linux-FDBA12?style=for-the-badge&labelColor=0B172A" alt="Platform Windows and Linux" />
  <img src="https://img.shields.io/badge/python-3.10%2B-B0C0D6?style=for-the-badge&labelColor=0B172A" alt="Python 3.10+" />
</p>

> **Notice:** Wilsung AI is an independent, unofficial open-source project and is **not affiliated with or endorsed by Dexcom, Inc.** It is **not a medical device** — never make insulin dosing or treatment decisions based solely on this software. See [THIRDPARTY.md](THIRDPARTY.md) for full trademark and medical notices.

---

## Overview

**Wilsung AI** is a minimalist, always-accessible desktop glucose widget built with **PyQt6** for **Windows** and **Linux**. Designed around a deep-navy and gold visual identity, it displays real-time glucose readings, trend arrows, delta changes, multi-style charts, event layers, and outer perimeter pulse waves while safely archiving up to 1 year of history locally.

---

## Key Features

- **Brand-Cohesive Desktop Widget:** Deep navy glass interface (`#0B172A`) with sun-gold accents (`#FDBA12`), smooth collapsible drawers, adjustable opacity (`Ctrl + Mouse Wheel`), always-on-top pinning, and single-instance protection on both Windows and Linux.
- **Outer Perimeter Vibration Waves:** Subtle, tight pulse ripples radiate just outside the widget edge whenever a new reading arrives — including in **Number-Only (Compact) Mode** — glowing **Yellow** when in range (`70–180 mg/dL`) and **Red** when out of range (`<70` or `>180 mg/dL`).
- **Live Taskbar & System Tray Icon:** Minimizes to a crisp, multi-resolution live badge displaying your current glucose value and trend arrow (or stale-signal `-- ?` warning after 15 minutes without updates).
- **Interactive Multi-Style Chart:**
  - Time windows: `1h`, `3h`, `6h`, `12h`, `24h` (with adaptive smaller dot scaling on `12h` and `24h`).
  - 4 visual modes: **Line + Dots**, **Smooth Area**, **Dots Only**, and **Step Bars**.
  - Toggleable event markers for **Carbs (`◆`)**, **Insulin (`▼`)**, **Exercise (`■`)**, **Health (`✚`)**, and **Fingerstick BGM (`○`)**, with independent source filtering (`API/CSV` vs `Manual`).
- **Built-In Event Input & Planner:** Log events right inside the widget (`Now`, `Past ≤24h`, or `Plan +3h confirmation` — planning is automatically disabled for fingerstick BGM). Import historical **Dexcom CLARITY CSV** reports or optionally connect **Dexcom API v3 (`/events`)**.
- **Zero-Friction Setup & 5 Languages:** Automatically detects your OS language (`TR`, `EN`, `DE`, `ES`, `FR`) and Dexcom Share region (`ous` / `us` / `jp`). Ask only for username and password on first launch.
- **Resilient Local Storage:** Atomic JSON writes with `.bak` auto-recovery, corruption quarantine, 365-day retention, and a synchronized SQLite database (`glucose_monitor.db`) ready for future AI/ML extensions.

---

## Visual Onboarding Guide

First-time users can also view this interactive walkthrough directly inside the app via **`? How do I connect?`**:

| Step 1 — Turn On Share | Step 2 — Add One Follower | Step 3 — Sign In |
| :---: | :---: | :---: |
| ![Step 1: Open Dexcom Share](assets/guides/step1_open_share.gif) | ![Step 2: Add Follower](assets/guides/step2_add_follower.gif) | ![Step 3: Sign In](assets/guides/step3_sign_in.gif) |
| Open the official Dexcom app on your phone and toggle **Share ON**. | Invite at least **1 follower** (your own secondary email works). | Sign in with your **primary** Dexcom credentials. Language & region auto-configure. |

---

## Download & Installation

Pre-built binaries for **Windows** and **Linux** are compiled automatically by **GitHub Actions** — no local compiling required.

### Windows
Download from the [**GitHub Releases**](../../releases) page:
- **`WilsungAI-v0.0.1-Windows-Installer.exe`** — Single-file Wilsung AI GUI Installer & Uninstaller (no admin rights required; installs to `%LOCALAPPDATA%\WilsungAI`, adds Desktop/Start Menu shortcuts, configures silent background autostart, and registers in Windows Installed Apps).
- **`WilsungAI-v0.0.1-Windows-Setup.exe`** — Classic native Windows Inno Setup wizard.
- **`WilsungAI-v0.0.1-Windows-Portable.zip`** — Standalone portable `.exe` bundle.

### Linux (Ubuntu / Debian & x86_64)
Download from the [**GitHub Releases**](../../releases) page:
- **Debian / Ubuntu (`.deb`):**
  ```bash
  sudo apt install ./WilsungAI-v0.0.1-Linux-amd64.deb
  wilsung-ai
  ```
- **Universal Linux (`.tar.gz`):**
  ```bash
  tar -xzf WilsungAI-v0.0.1-Linux-x86_64.tar.gz
  cd wilsung-ai-v0.0.1-linux-x86_64
  ./install-linux.sh
  ```
  *(To uninstall later, run `./install-linux.sh --uninstall`; your history in `~/.local/share/WilsungAI` is preserved.)*

### Run from Source (Developers)
```bash
git clone https://github.com/<your-username>/wilsung-ai.git
cd wilsung-ai
python -m pip install -r requirements.txt
python -m pip install -e .
wilsung-ai
```
*(Or run directly without editable install via `PYTHONPATH=src python -m wilsung_ai`.)*

---

## Automated GitHub Actions Builds

All Windows and Linux binaries are built in the cloud via [`.github/workflows/release.yml`](.github/workflows/release.yml):

1. **Tag Release (Automatic):** Push a version tag to automatically compile both Windows and Linux packages and publish them to GitHub Releases:
   ```bash
   git tag v0.0.1
   git push origin v0.0.1
   ```
2. **Manual Build:** Open the **Actions** tab on GitHub → **Build & Release (Windows + Linux)** → **Run workflow** to generate and download build artifacts at any time.

---

## Project Structure

```text
wilsung-ai/
├── .github/workflows/release.yml     # Automated Windows & Linux CI/CD build pipeline
├── assets/
│   ├── github_banner.png             # Repository banner
│   ├── wilsung_ai.ico                # Multi-resolution Windows icon
│   ├── wilsung_ai_logo.png           # Application icon (PNG)
│   └── guides/                       # Animated GIF onboarding guides
├── locales/
│   └── dictionary.json               # 5-language live i18n dictionary
├── packaging/
│   ├── windows/wilsung_installer.iss # Inno Setup definition (used by GitHub Actions)
│   └── linux/                        # Linux .desktop entry & tar.gz installer script
├── src/wilsung_ai/
│   ├── __main__.py                   # Package entry point
│   ├── branding.py                   # App identity, version, and palette constants
│   ├── paths.py                      # Cross-platform resource & writable data paths
│   ├── config_manager.py             # Atomic config management
│   ├── i18n.py                       # Auto OS language/region detection & i18n
│   ├── storage.py                    # Atomic JSON + SQLite WAL + Clarity CSV importer
│   ├── dexcom_service.py             # Background Share + API v3 polling service
│   ├── dexcom_v3_client.py           # Optional Dexcom API v3 OAuth2 (/events & /egvs)
│   ├── installer_wizard.py           # GUI Installer/Uninstaller compiled by Actions
│   └── ui/                           # PyQt6 widget, chart, drawers, login & settings
├── config.example.json
├── pyproject.toml
├── requirements.txt
├── LICENSE
├── THIRDPARTY.md
└── README.md
```

---

## Third-Party Notices & License

- **License:** Distributed under the **GNU General Public License v3.0 or later (`GPL-3.0-or-later`)** for full compatibility with PyQt6. See [LICENSE](LICENSE).
- **Third-Party Software & Dexcom Notice:** Full trademark acknowledgments, medical disclaimers, and upstream dependency licenses are documented in [THIRDPARTY.md](THIRDPARTY.md).
