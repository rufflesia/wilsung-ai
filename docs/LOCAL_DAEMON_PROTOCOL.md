# Wirsung AI — Local Forecast Daemon Protocol (`v1.0`)

Wirsung AI is a 100% open-source (`GPL-3.0-or-later`) desktop client. To support optional glucose forecasting while keeping a clean legal, security, and packaging boundary between the open client and any independent (closed-source or open-source) local inference engine, Wirsung AI communicates exclusively over **loopback HTTP + JSON (`127.0.0.1`)**.

Wirsung AI **never** embeds closed-source binaries, **never** imports proprietary libraries, and **never** spawns external `.exe` processes via `subprocess`. Your local daemon runs as its own independent background process/service, and Wirsung AI connects to it only when explicitly enabled by the user in **Settings → Local AI Daemon**.

---

## 1. Transport & Security Requirements

| Requirement | Client Behavior (`Wirsung AI`) | Required Daemon Behavior |
|---|---|---|
| **Bind Address** | Strictly enforces loopback-only URLs (`http://127.0.0.1:<port>`, `http://localhost:<port>`, `http://[::1]:<port>`), ports `1024–65535`. Rejects non-loopback hosts, embedded URL credentials, and redirects (`allow_redirects=False`). | Bind listening socket strictly to **`127.0.0.1`** (never `0.0.0.0`). |
| **Authentication** | Sends `Authorization: Bearer <token>` when configured (stored encrypted with AES-256-GCM + DPAPI/`0600` in `config.json`). | Validate token with **constant-time comparison** (`hmac.compare_digest` / `secrets.compare_digest`). Return `401 Unauthorized` on mismatch. |
| **Browser / CSRF Defense** | Never sends browser `Origin` headers; sends `X-Wirsung-Protocol: 1.0`. | **Reject any request containing an `Origin` header** (`403 Forbidden`) and validate `Host` is strictly `127.0.0.1:<port>` or `localhost:<port>` to block DNS rebinding attacks. |
| **Proxy Bypass** | Explicitly disables OS/HTTP proxies for loopback requests (`proxies={"http": None, "https": None}`). | N/A |
| **Timeouts & Limits** | Connect timeout `1.5s`, read timeout `3.0s` (configurable), response cap `128 KB`. | Reject oversized request bodies (`> 512 KB`), keep inference latency under `1000 ms` on CPU/GPU. |
| **Offline Resilience** | If the daemon is stopped or unreachable, Wirsung AI continues normal CGM monitoring with zero UI blocking and backs off retries automatically. | Cleanly handle `SIGTERM`/`SIGINT` and flush state on exit. |

---

## 2. Endpoints

### `GET /v1/health`

Used by **Settings → Test Connection** to verify daemon availability, authentication, and model metadata.

**Request Headers:**
```http
Accept: application/json
Authorization: Bearer <shared-token>
X-Wirsung-Protocol: 1.0
X-Wirsung-Client: WirsungAI/0.6.0
```

**Response (`200 OK`, `application/json`):**
```json
{
  "status": "ok",
  "protocol_version": "1.0",
  "engine_name": "Wirsung Local Forecast Engine",
  "model_version": "my-model-v1.0",
  "horizons_min": [15, 30, 60]
}
```

- `status`: `"ok"`, `"ready"`, or `"healthy"` indicates readiness.
- `model_version`: String stored alongside every forecast in SQLite `ml_predictions` for automated MAE backfilling.

---

### `POST /v1/forecast`

Invoked asynchronously by `DexcomService` after new CGM readings arrive (and at most once per new reading or every 4 minutes).

**Request Body (`application/json`):**
```json
{
  "protocol_version": "1.0",
  "window": {
    "start_epoch": 1767340800,
    "end_epoch": 1767362400
  },
  "horizons_min": [15, 30, 60],
  "readings": [
    { "epoch": 1767361800, "value": 114, "trend": 4 },
    { "epoch": 1767362100, "value": 116, "trend": 4 },
    { "epoch": 1767362400, "value": 118, "trend": 3 }
  ],
  "events": [
    {
      "event_epoch": 1767358800,
      "event_type": "carb",
      "subtype": "medium",
      "value": 40.0,
      "duration_min": 0.0,
      "intensity": "medium"
    }
  ],
  "daily_context": [
    {
      "date_key": "2027-01-02",
      "sleep_hours": 7.5,
      "sleep_quality": 4,
      "stress_level": 2
    }
  ]
}
```

**Privacy Guarantees on Request Payload:**
- All glucose values are normalized to **`mg/dL`** integers regardless of UI display unit (`mg/dL` or `mmol/L`).
- Only **`CONFIRMED`** events are sent; unconfirmed or canceled plans are excluded.
- Free-text user notes (`note`), account usernames, credentials, and internal event IDs are **never** included.

**Response (`200 OK`, `application/json`):**
```json
{
  "protocol_version": "1.0",
  "model_version": "my-model-v1.0",
  "predictions": [
    {
      "horizon_min": 15,
      "p10": 112.0,
      "p50": 121.0,
      "p90": 130.0,
      "hypo_prob": 0.01,
      "quality_score": 0.94
    },
    {
      "horizon_min": 30,
      "p10": 108.0,
      "p50": 125.0,
      "p90": 141.0,
      "hypo_prob": 0.02,
      "quality_score": 0.89
    },
    {
      "horizon_min": 60,
      "p10": 98.0,
      "p50": 122.0,
      "p90": 149.0,
      "hypo_prob": 0.05,
      "quality_score": 0.81
    }
  ]
}
```

**Validation Rules Enforced by Client (`parse_forecast_response`):**
- `model_version` must be a non-empty string.
- Each prediction entry must satisfy `5 <= horizon_min <= 240` and `20.0 <= p10 <= p50 <= p90 <= 600.0`.
- `hypo_prob` and `quality_score` are clamped to `[0.0, 1.0]`.
- Valid predictions are persisted to SQLite `ml_predictions`, automatically backfilled with `actual_value` as future CGM readings arrive, and rendered on the live chart as a dashed `p50` projection curve inside a translucent `p10–p90` confidence band.

---

## 3. Packaging & Licensing Checklist for Closed Local Daemons

1. **Separate Repository & Installer:** Distribute your closed-source local daemon independently from `WirsungAI-v*-Windows-Setup.exe`.
2. **Independent Process Lifecycle:** Start your daemon via its own user-level service/shortcut; Wirsung AI connects passively over `127.0.0.1` when running.
3. **Pairing Flow:** Generate a token in Wirsung AI (**Settings → Local AI Daemon → ↻**) or your daemon config, configure the same Bearer token on both sides, and click **Test Connection**.
