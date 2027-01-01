<p align="center">
  <img src="assets/github_banner.png" alt="Wilsung AI — Your AI-Powered Glucose Assistant & Desktop Widget" width="100%" />
</p>

<h1 align="center">Wilsung AI</h1>

<p align="center">
  <strong>Your AI-Powered Glucose Assistant &amp; Desktop Widget</strong><br />
  Compatible with <strong>Dexcom G7 / ONE+ / G6</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-v0.3.0%20Widget2-FDBA12?style=for-the-badge&labelColor=0B172A" alt="Version v0.3.0 Widget2" />
  <img src="https://img.shields.io/badge/license-GPL--3.0-38BDF8?style=for-the-badge&labelColor=0B172A" alt="License GPL-3.0" />
  <img src="https://img.shields.io/badge/platform-Windows%20%7C%20Linux-FDBA12?style=for-the-badge&labelColor=0B172A" alt="Platform Windows and Linux" />
  <img src="https://img.shields.io/badge/encryption-AES--256--GCM-30D158?style=for-the-badge&labelColor=0B172A" alt="Encryption AES-256-GCM" />
</p>

> **Notice:** Wilsung AI is an independent, unofficial open-source project and is **not affiliated with or endorsed by Dexcom, Inc.** It is **not a medical device** — never make insulin dosing or treatment decisions based solely on this software. See [THIRDPARTY.md](THIRDPARTY.md) for full trademark and medical notices.

---

## What's New in `v0.3.0` — *Widget2*

- **Top-Right In-Place Morph Transition:** Switching between Full and Compact (Number-Only) modes now shrinks and expands smoothly in-place anchored to the **top-right corner** with zero sliding from off-screen or edge jumps.
- **Tight, Smooth Clip-Free Drop Shadow:** Tuned the cached HiDPI Gaussian blur radius (`9 px` floating / `7.5 px` docked) and soft offset so the drop shadow fades cleanly to zero well inside the window margin with zero edge cutoff.
- **Collapsible Multi-Period Average Glucose Drawer (`Σ`) & Mini TIR Bars:** Wrapped the `3d · 1w · 1m · 3m · 1y` average glucose panel inside a smooth collapsible drawer toggled via the new **`Σ`** toolbar button (or right-click menu). Each period pill includes a **2 px bottom indicator bar** displaying Time-in-Range (`TIR%`) once unlocked or data-collection progress while gathering.
- **Minimal Hover-Reveal Compact Capsule:** Floating Number-Only mode now stays an ultra-clean pill at rest and smoothly reveals its mini expand (`⊞`) and minimize (`—`) buttons only while hovering.
- **Tactile Notch Pull-to-Undock Feedback:** Dragging a docked notch inward toward the center builds a progressive gold border glow and subtle elastic pull right up to the breakaway threshold before popping free.
- **Readability & Unified Control Polish:** Upgraded chart reference axis labels (`70` / `180`) to crisp `8 pt` higher-contrast typography, boosted footer metadata legibility, added a gold active-filter indicator dot on the `◈` filter icon whenever any event layer is hidden, and standardized `EventInputPanel` & `SettingsDialog` segmented buttons onto exclusive `QButtonGroup` (`:checked`) controls.

---

## Smart Edge-Docked Notch & Auto-Dodge

Drag Compact (Number-Only) Mode to the **top**, **left**, or **right** screen edge to dock it seamlessly as a curved hardware-style notch. Side notches rotate only the glucose reading by 90° while keeping trend arrows upright, radiate pulse waves strictly **inward**, dodge to the opposite edge on hover, and show elastic gold tension as you pull them back out:

<p align="center">
  <img src="assets/guides/smart_notch_demo.gif" alt="Wilsung AI Smart Notch — Drag to Edge, Inward Pulse Waves, and Hover Auto-Dodge" width="76%" />
</p>

---

## What's New in `v0.2.2` — *Analytics, Backfill & Smooth Morph*

- **In-Place Bottom-Left Morph Transition:** Switching between Full and Compact (Number-Only) modes now morphs smoothly in-place anchored at the **bottom-left** corner on a single union surface (`QVariantAnimation`, zero sliding from off-screen or far edges, zero Windows DWM flicker).
- **Single Smooth Cached Gaussian Drop Shadow:** Replaced multi-ring vector outlines with a one-shot cached HiDPI `QGraphicsBlurEffect` shadow pixmap (`DestinationOut` card cutout + docked-edge clipping) for a completely smooth, band-free shadow at near-zero CPU cost.
- **Clean Time-Bucketed Bar Chart (`12h` & `24h` Fix):** Upgraded `step_bars` mode with automatic time-bucket aggregation (`15m` for 6h, `30m` for 12h, `60m` for 24h), rounded-top vertical gradient bars, min–max range whiskers, and interactive bar hover tooltips.
- **Reliable PC Boot & Sleep/Wake History Backfill:** Fixed silent boot-time network failures falsely marking 24-hour backfill as complete; added rapid 10s boot retry, wall-clock sleep/wake jump detection, and dynamic gap-aware backfill (up to 24h via Dexcom Share and multi-day EGV backfill when API v3 is enabled).
- **Multi-Period Average Glucose Bar (`3d · 1w · 1m · 3m · 1y`):** Added indexed SQLite average glucose analytics (`analytics.py` + `storage.py`) that automatically unlocks each period once sufficient data span and reading count are reached, showing color-coded averages in Full Mode with Time-in-Range (`TIR%`) and clinical `GMI%` tooltips.

---

## What's New in `v0.2.1` — *Curved Notch & Performance*

- **Curved Flared Notch Silhouette (`build_notch_path`):** Docked top, left, and right notches now feature smooth $G^1$ concave shoulders flaring seamlessly into the screen edge (narrower tip, wider edge join), with matching curved inward pulse ripples.
- **Upright Trend Arrows on Side Notches:** Vertical left/right notches rotate only the glucose value by 90° while keeping trend arrows (`↑`, `↗`, `→`, `↘`, `↓`) upright so rising/falling directions are always crystal clear.
- **Continuous Pull-to-Undock Dragging:** Fixed mouse-grab drop when pulling out of side/top notches by using explicit drag mouse capture (`grabMouse`/`releaseMouse`), transparent-for-mouse display labels, synchronous `sizeHint()` resizing, and deferred tray menu updates.
- **Smart Activity-Aware Ghost Mode (`2.0s` Delay):** Increased hover-ghost stillness threshold to **2.0 seconds** and added `SmartGhostGuard` — active cursor movement resets the timer, hovering over buttons or opening drawers suppresses ghosting, and clicking/scrolling activates a **3.0s interaction cooldown**.
- **Rendering & Transition Optimizations:** Replaced CPU-heavy `QGraphicsDropShadowEffect` offscreen blurs with lightweight layered vector shadows, added HiDPI `QPixmap` static-layer caching in `GlucoseChartWidget` (zero re-rasterization on tooltip hover or wave ticks), deduplicated 15-second UI style/font repaints, and added smooth slide + opacity transitions across Full/Compact and Notch Dodge switches.

---

## What's New in `v0.2.0` — *Smart Notch & Ghost UX*

- **Edge-Docked Dynamic Notch (Number-Only Mode):** Drag the compact widget to the **top**, **left**, or **right** screen edge to snap it flush into a hardware-style notch. On the left and right edges, the notch automatically turns vertical with crisp **90°-rotated typography**.
- **Edge-Constrained Sliding & Pull-to-Undock:** Hold and slide a docked notch freely along its edge (left/right at the top, up/down on the sides). Pull inward toward the center of the screen to pop smoothly back into floating mode.
- **Inward Directional Pulse Waves:** When docked as a notch, incoming glucose waves radiate strictly **into the screen** (downward from the top, leftward from the right, rightward from the left) — **Yellow** in target range (`70–180 mg/dL`) and **Red** out of range.
- **Hover Click-Through Ghost Mode:** Rest your cursor over the floating widget without clicking (`1.0s`) and it gently fades to a faint ghost outline while letting clicks pass straight through to windows behind it (native `WS_EX_TRANSPARENT` on Windows, zero flicker). Move the cursor away to restore automatically.
- **Notch Auto-Dodge:** Hover over a docked notch without clicking (`0.85s`) and it moves out of your way — **right ↔ left exact opposite**, or **top → right-middle** — then returns automatically once your cursor leaves the original spot.
- **Range Selector & Taskbar Label Polish:** Switched the `1h / 3h / 6h / 12h / 24h` track to exclusive `QButtonGroup` (`:checked`) with `NoFocus` to eliminate yellow outline artifacts, auto-fitted the live taskbar badge, and tightened the taskbar label (`118 ↗ mg/dL`) so it fits cleanly without truncation.

---

## What's New in `v0.1.0` — *More Security*

- **AES-256-GCM Encryption at Rest (`security.py`):** Dexcom passwords, OAuth2 tokens, `glucose_history.json`, `events_history.json` (plus `.bak` backups), and SQLite free-text event notes are encrypted with authenticated AES-256-GCM. The master key is protected via **Windows DPAPI** on Windows and strict `0600` owner-only permissions on Linux (with automatic migration from `v0.0.1` plaintext files).
- **Hardened OAuth2 & API Client (`dexcom_v3_client.py`):** Cryptographically random 256-bit OAuth `state` verification (blocks localhost CSRF), loopback-only `redirect_uri` enforcement, strict HTTPS + TLS certificate verification, disabled token redirects, bounded response sizes, and automatic secret redaction in logs/errors.
- **Hardened Installer & Local IPC:** Zip Slip / symlink / zip-bomb protection during extraction, UTF-16LE Base64 PowerShell `-EncodedCommand` execution (eliminates shell/quote injection), and per-user token-authenticated `QUIT` IPC commands.
- **Concurrency, Memory & Render Optimizations:** Deterministic SQLite connection closing (`_db_session`), `O(N)` bulk reading upserts, `RLock`-synchronized polling with exponential backoff, closed-dialog worker thread guards, Qt tray `QMenu` leak fix, 30 FPS capped outer vibration waves, dense-chart dot culling, and event marker anti-overlap staggering.
- **ML Integration Surface (`ml_interface.py`):** Thread-safe, immutable `MLDataGateway` with indexed SQLite v2 schema (`readings`, `events`, `daily_context`, `ml_predictions`, `sensor_sessions`), strict exclusion of unconfirmed/expired plans from training data, and automated prediction-vs-actual MAE tracking.
- **HiDPI / Retina Logo & Redesigned Brand GIFs (`hidpi.py`):** Enabled `PassThrough` HiDPI scaling and device-pixel-ratio-aware `QPixmap` rendering for logos, icons, and animations (eliminates Windows 125%–200% scaling blur and `QMovie` bilinear artifacts). All 3 onboarding GIFs were redesigned in the Wilsung AI Navy & Gold brand palette at 2× Retina resolution (`720×440`, 256-color clean quantization).
- **Automated Test & Security CI (`.github/workflows/ci.yml`):** Cross-platform `pytest` suite (crypto, API security, multi-threaded stress, storage/ML, Zip Slip, PII leak guard) + **Bandit** static security analysis gating every release.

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
- **`WilsungAI-v0.3.0-Windows-Installer.exe`** — Custom Wilsung AI GUI Installer & Uninstaller (`%LOCALAPPDATA%\WilsungAI`, no admin rights needed).
- **`WilsungAI-v0.3.0-Windows-Setup.exe`** — Native Windows Inno Setup wizard.
- **`WilsungAI-v0.3.0-Windows-Portable.zip`** — Standalone portable `.exe` bundle.

### Linux (Ubuntu / Debian & x86_64)
- **Debian / Ubuntu (`.deb`):**
  ```bash
  sudo apt install ./WilsungAI-v0.3.0-Linux-amd64.deb
  wilsung-ai
  ```
- **Universal Linux (`.tar.gz`):**
  ```bash
  tar -xzf WilsungAI-v0.3.0-Linux-x86_64.tar.gz
  cd wilsung-ai-v0.3.0-linux-x86_64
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
