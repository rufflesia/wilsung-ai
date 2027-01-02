# Privacy Policy

Wirsung AI is a free, open-source, local-first desktop client (`GPL-3.0-or-later`). Your glucose data belongs solely to you.

---

## 1. Zero Telemetry & Zero Tracking

- Wirsung AI does **not** collect analytics, usage telemetry, crash dumps, device fingerprints, or advertising identifiers.
- Wirsung AI does **not** contact any developer-controlled server by default.
- All source code compiled into official releases is publicly auditable in this repository.

---

## 2. Network Communications

Wirsung AI initiates outbound HTTPS connections **only** to services that you explicitly configure:

- **Dexcom Share (`pydexcom`):** Used only after you enter your own Dexcom account credentials to fetch your personal CGM readings.
- **Dexcom API v3 (Optional):** Disabled by default. Used only if you provide your own developer OAuth2 credentials and authorize access via loopback callback (`127.0.0.1`).

---

## 3. Local Data Storage & Encryption

- Credentials, OAuth2 tokens, glucose history (`glucose_history.json`), event archives (`events_history.json`), and free-text notes inside `glucose_monitor.db` are stored **locally on your computer** and encrypted at rest using **AES-256-GCM**.
- On Windows, the local encryption key is protected with **Windows DPAPI** (bound to your Windows user profile). On Linux, key and data files are restricted with `0600` owner-only permissions.
- You can remove the application cleanly via Windows **Apps & Features** (`unins000.exe`) or delete your local data folder at any time.

---

## 4. Open-Client Boundary for Optional External Forecasting Services

Wirsung AI is strictly an **open-source desktop client**. It does not bundle proprietary or closed-source machine learning binaries inside its installer or executable.

If a future release introduces optional integration with an external glucose forecasting API (including self-hosted or remote inference services):

- The integration will be **disabled by default** and require explicit user opt-in.
- Only the minimal time-series window needed for a forecast will be transmitted over TLS (`HTTPS`), strictly to the endpoint configured by the user.
- Users will be able to inspect, change, or completely disable the remote endpoint at any time in **Settings** without losing core local monitoring functionality.
