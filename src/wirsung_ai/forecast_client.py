import json
import secrets
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import requests

from wirsung_ai.branding import APP_VERSION
from wirsung_ai.ml_interface import (
    FORECAST_PROTOCOL_VERSION,
    PredictionRecord,
    TimeWindowBatch,
    build_forecast_payload,
    parse_forecast_response,
)
from wirsung_ai.security import sanitize_secret_text


DEFAULT_DAEMON_URL = "http://127.0.0.1:18421"
DEFAULT_DAEMON_TIMEOUT_SEC = 3.0
MIN_DAEMON_PORT = 1024
MAX_DAEMON_PORT = 65535
MAX_DAEMON_RESPONSE_BYTES = 131072
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")


@dataclass(frozen=True)
class DaemonHealth:
    ok: bool
    status: str
    model_version: str
    engine_name: str
    protocol_version: str
    horizons_min: Tuple[int, ...]
    latency_ms: int
    error: str = ""


@dataclass(frozen=True)
class ForecastResult:
    ok: bool
    model_version: str
    records: Tuple[PredictionRecord, ...]
    latency_ms: int
    error: str = ""


def generate_daemon_token() -> str:
    return secrets.token_hex(24)


def validate_local_daemon_url(raw_url: str) -> str:
    candidate = str(raw_url or "").strip().rstrip("/")
    if not candidate:
        raise ValueError("Local daemon URL cannot be empty.")
    parsed = urlparse(candidate)
    if parsed.scheme != "http":
        raise ValueError("Local daemon URL must use http:// on loopback.")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Local daemon URL must not include embedded credentials.")
    host = (parsed.hostname or "").lower()
    if host not in LOOPBACK_HOSTS:
        raise ValueError("Local daemon URL must target localhost / 127.0.0.1 / ::1 only.")
    port = parsed.port
    if port is None or port < MIN_DAEMON_PORT or port > MAX_DAEMON_PORT:
        raise ValueError("Local daemon URL must include an unprivileged port (1024-65535).")
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise ValueError("Local daemon URL must not contain a path, query, or fragment.")
    if host == "::1":
        return f"http://[::1]:{port}"
    return f"http://{host}:{port}"


def is_valid_local_daemon_url(raw_url: str) -> bool:
    try:
        validate_local_daemon_url(raw_url)
        return True
    except ValueError:
        return False


class LocalForecastClient:
    def __init__(
        self,
        base_url: str = DEFAULT_DAEMON_URL,
        auth_token: str = "",
        timeout_seconds: float = DEFAULT_DAEMON_TIMEOUT_SEC,
    ):
        self.base_url = validate_local_daemon_url(base_url)
        self.auth_token = str(auth_token or "").strip()
        self.timeout_seconds = max(0.5, min(15.0, float(timeout_seconds)))
        self._no_proxies: Dict[str, Optional[str]] = {"http": None, "https": None}

    def _headers(self) -> Dict[str, str]:
        hdrs = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "X-Wirsung-Protocol": FORECAST_PROTOCOL_VERSION,
            "X-Wirsung-Client": f"WirsungAI/{APP_VERSION}",
        }
        if self.auth_token:
            hdrs["Authorization"] = f"Bearer {self.auth_token}"
        return hdrs

    def _read_json_response(self, resp: requests.Response) -> Dict[str, Any]:
        raw = resp.content
        if len(raw) > MAX_DAEMON_RESPONSE_BYTES:
            raise ValueError("Local daemon response exceeded size limit.")
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Local daemon response must be a JSON object.")
        return data

    def check_health(self) -> DaemonHealth:
        started = time.monotonic()
        url = f"{self.base_url}/v1/health"
        try:
            resp = requests.get(
                url,
                headers=self._headers(),
                timeout=(min(1.5, self.timeout_seconds), self.timeout_seconds),
                allow_redirects=False,
                proxies=self._no_proxies,
            )
            elapsed_ms = int(round((time.monotonic() - started) * 1000.0))
            if resp.status_code == 401 or resp.status_code == 403:
                return DaemonHealth(
                    ok=False,
                    status="unauthorized",
                    model_version="",
                    engine_name="",
                    protocol_version="",
                    horizons_min=(),
                    latency_ms=elapsed_ms,
                    error="Unauthorized (check shared Bearer token)",
                )
            if resp.status_code != 200:
                return DaemonHealth(
                    ok=False,
                    status=f"http_{resp.status_code}",
                    model_version="",
                    engine_name="",
                    protocol_version="",
                    horizons_min=(),
                    latency_ms=elapsed_ms,
                    error=f"Daemon HTTP {resp.status_code}",
                )

            data = self._read_json_response(resp)
            status_val = str(data.get("status", "ok")).strip().lower()
            model_ver = str(data.get("model_version", "unknown")).strip()
            engine_name = str(data.get("engine_name", "Local Daemon")).strip()
            proto_ver = str(data.get("protocol_version", FORECAST_PROTOCOL_VERSION)).strip()
            raw_h = data.get("horizons_min", [15, 30, 60])
            horizons: List[int] = []
            if isinstance(raw_h, list):
                for item in raw_h:
                    h_i = int(item)
                    if 5 <= h_i <= 240:
                        horizons.append(h_i)
            is_ok = status_val in ("ok", "ready", "healthy")
            err_msg = ""
            if not is_ok:
                err_msg = f"Daemon status: {status_val}"
            return DaemonHealth(
                ok=is_ok,
                status=status_val,
                model_version=model_ver,
                engine_name=engine_name,
                protocol_version=proto_ver,
                horizons_min=tuple(horizons),
                latency_ms=elapsed_ms,
                error=err_msg,
            )
        except Exception as exc:
            elapsed_ms = int(round((time.monotonic() - started) * 1000.0))
            return DaemonHealth(
                ok=False,
                status="offline",
                model_version="",
                engine_name="",
                protocol_version="",
                horizons_min=(),
                latency_ms=elapsed_ms,
                error=sanitize_secret_text(str(exc)),
            )

    def request_forecast(
        self,
        batch: TimeWindowBatch,
        horizons_min: Tuple[int, ...] = (15, 30, 60),
        created_epoch: Optional[int] = None,
    ) -> ForecastResult:
        started = time.monotonic()
        url = f"{self.base_url}/v1/forecast"
        payload = build_forecast_payload(batch, horizons_min=horizons_min)
        try:
            resp = requests.post(
                url,
                headers=self._headers(),
                json=payload,
                timeout=(min(1.5, self.timeout_seconds), self.timeout_seconds),
                allow_redirects=False,
                proxies=self._no_proxies,
            )
            elapsed_ms = int(round((time.monotonic() - started) * 1000.0))
            if resp.status_code == 401 or resp.status_code == 403:
                return ForecastResult(
                    ok=False,
                    model_version="",
                    records=(),
                    latency_ms=elapsed_ms,
                    error="Unauthorized (check shared Bearer token)",
                )
            if resp.status_code != 200:
                return ForecastResult(
                    ok=False,
                    model_version="",
                    records=(),
                    latency_ms=elapsed_ms,
                    error=f"Daemon HTTP {resp.status_code}",
                )

            data = self._read_json_response(resp)
            records = parse_forecast_response(data, created_epoch=created_epoch)
            model_ver = str(data.get("model_version", "")).strip()
            return ForecastResult(
                ok=bool(records),
                model_version=model_ver,
                records=tuple(records),
                latency_ms=elapsed_ms,
                error="",
            )
        except Exception as exc:
            elapsed_ms = int(round((time.monotonic() - started) * 1000.0))
            return ForecastResult(
                ok=False,
                model_version="",
                records=(),
                latency_ms=elapsed_ms,
                error=sanitize_secret_text(str(exc)),
            )
