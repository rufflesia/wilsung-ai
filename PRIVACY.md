# Privacy Policy

Wirsung AI is a free, open-source, local-first desktop client (`GPL-3.0-or-later`). Your glucose data belongs solely to you.

---

## 1. Zero Telemetry & Zero Tracking

- Wirsung AI does **not** collect analytics, usage telemetry, crash dumps, device fingerprints, or advertising identifiers.
- Wirsung AI does **not** contact any developer-controlled server by default.
- All source code compiled into official releases is publicly auditable in this repository.

---

## 2. Network Communications

Wirsung AI initiates outbound connections **only** to services that you explicitly configure:

- **Dexcom Share (`pydexcom`):** Used over HTTPS only after you enter your own Dexcom account credentials to fetch your personal CGM readings.
- **Dexcom API v3 (Optional):** Disabled by default. Used over HTTPS only if you provide your own developer OAuth2 credentials and authorize access via loopback callback (`127.0.0.1`).
- **Local AI Forecast Daemon (Optional, Loopback-Only):** Disabled by default. When explicitly enabled by the user in **Settings → Local AI Daemon**, Wirsung AI sends only minimal, note-free time-series JSON payloads strictly to **`http://127.0.0.1:<port>`** (your own machine — data never leaves your computer) using an optional AES-256-GCM-encrypted Bearer token. See [docs/LOCAL_DAEMON_PROTOCOL.md](docs/LOCAL_DAEMON_PROTOCOL.md).

---

## 3. Local Data Storage & Encryption

- Credentials, OAuth2 tokens, local daemon Bearer tokens, glucose history (`glucose_history.json`), event archives (`events_history.json`), and free-text notes inside `glucose_monitor.db` are stored **locally on your computer** and encrypted at rest using **AES-256-GCM**.
- On Windows, the local encryption key is protected with **Windows DPAPI** (bound to your Windows user profile). On Linux, key and data files are restricted with `0600` owner-only permissions.
- You can remove the application cleanly via Windows **Apps & Features** (`unins000.exe`) or delete your local data folder at any time.

---

## 4. Open-Client Boundary for External Forecasting Engines

Wirsung AI is strictly an **open-source desktop client**. It does not bundle proprietary or closed-source machine learning binaries inside its installer or executable, and it never spawns external forecasting processes. Any local daemon integration is **disabled by default**, communicates strictly over documented loopback HTTP/JSON (`v1.0`), omits user free-text notes and account identifiers, and can be disabled at any time in **Settings** without affecting core CGM monitoring.
