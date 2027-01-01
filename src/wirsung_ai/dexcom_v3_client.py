import secrets
import threading
import time
import urllib.parse
import webbrowser
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests


ENV_HOSTS = {
    "eu": "https://api.dexcom.eu",
    "us": "https://api.dexcom.com",
    "sandbox": "https://sandbox-api.dexcom.com",
}

V3_TREND_TO_ARROW = {
    "doubleUp": "↑↑",
    "singleUp": "↑",
    "fortyFiveUp": "↗",
    "flat": "→",
    "fortyFiveDown": "↘",
    "singleDown": "↓",
    "doubleDown": "↓↓",
}

V3_TREND_TO_INT = {
    "doubleUp": 1,
    "singleUp": 2,
    "fortyFiveUp": 3,
    "flat": 4,
    "fortyFiveDown": 5,
    "singleDown": 6,
    "doubleDown": 7,
}

REQUEST_TIMEOUT: Tuple[int, int] = (10, 20)
MAX_RESPONSE_BYTES = 10 * 1024 * 1024


def validate_loopback_redirect_uri(redirect_uri: str) -> Tuple[str, int]:
    parsed = urllib.parse.urlparse(redirect_uri.strip())
    if parsed.scheme != "http":
        raise ValueError("Local OAuth redirect URI must use http scheme on loopback.")
    host = parsed.hostname
    if host not in ("127.0.0.1", "localhost"):
        raise ValueError("Redirect URI host must be loopback (127.0.0.1 or localhost).")
    port = parsed.port
    if port is None:
        port = 8765
    if port < 1024 or port > 65535:
        raise ValueError("Redirect URI port must be between 1024 and 65535.")
    return "127.0.0.1", int(port)


class DexcomV3Client:
    def __init__(
        self,
        environment: str = "eu",
        client_id: str = "",
        client_secret: str = "",
        redirect_uri: str = "http://127.0.0.1:8765/callback",
        access_token: str = "",
        refresh_token: str = "",
        expires_at: int = 0,
        on_tokens_updated: Optional[Callable[[Dict[str, Any]], None]] = None,
    ):
        if environment not in ENV_HOSTS:
            environment = "eu"
        self.environment = environment
        self.client_id = client_id
        self.client_secret = client_secret
        validate_loopback_redirect_uri(redirect_uri)
        self.redirect_uri = redirect_uri.strip()
        self.access_token = access_token
        self.refresh_token = refresh_token
        self.expires_at = int(expires_at)
        self.on_tokens_updated = on_tokens_updated
        self._token_lock = threading.RLock()

    def base_url(self) -> str:
        url = ENV_HOSTS.get(self.environment, ENV_HOSTS["eu"])
        if not url.startswith("https://"):
            raise ValueError("Dexcom API v3 requires HTTPS.")
        return url

    def build_authorization_url(self, state: Optional[str] = None) -> Tuple[str, str]:
        if state is None or len(state) < 16:
            resolved_state = secrets.token_urlsafe(32)
        else:
            resolved_state = state
        params = {
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "response_type": "code",
            "scope": "offline_access",
            "state": resolved_state,
        }
        return f"{self.base_url()}/v2/oauth2/login?{urllib.parse.urlencode(params)}", resolved_state

    def run_interactive_oauth(self, timeout_seconds: int = 180) -> Dict[str, Any]:
        if not self.client_id or not self.client_secret:
            raise ValueError("Client ID and Client Secret are required for Dexcom API v3.")

        bind_host, bind_port = validate_loopback_redirect_uri(self.redirect_uri)
        auth_url, expected_state = self.build_authorization_url()

        result_box: Dict[str, Optional[str]] = {"code": None, "error": None}
        done_event = threading.Event()

        class OAuthCallbackHandler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                parsed_req = urllib.parse.urlparse(self.path)
                query = urllib.parse.parse_qs(parsed_req.query)
                returned_state = ""
                if "state" in query and query["state"]:
                    returned_state = str(query["state"][0])

                if not secrets.compare_digest(returned_state, expected_state):
                    result_box["error"] = "csrf_state_mismatch"
                    body = b"<html><body style='font-family:sans-serif;background:#0B172A;color:#ff453a;padding:40px;'><h2>Security Check Failed</h2><p>Invalid OAuth state token. Please close this tab and retry.</p></body></html>"
                    self.send_response(403)
                elif "code" in query and query["code"]:
                    result_box["code"] = str(query["code"][0])
                    body = b"<html><body style='font-family:sans-serif;background:#0B172A;color:#F8FAFC;padding:40px;'><h2>Wirsung AI Connected</h2><p>You can close this tab and return to the widget.</p></body></html>"
                    self.send_response(200)
                else:
                    err_list = query.get("error", ["authorization_denied"])
                    result_box["error"] = str(err_list[0])
                    body = b"<html><body style='font-family:sans-serif;background:#0B172A;color:#ff453a;padding:40px;'><h2>Authorization Failed</h2><p>Please close this tab and retry.</p></body></html>"
                    self.send_response(400)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                done_event.set()

            def log_message(self, format: str, *args: Any) -> None:
                return

        server = HTTPServer((bind_host, bind_port), OAuthCallbackHandler)
        server.timeout = 1.0

        def serve_until_done() -> None:
            deadline = time.time() + timeout_seconds
            while not done_event.is_set() and time.time() < deadline:
                server.handle_request()
            server.server_close()

        worker = threading.Thread(target=serve_until_done, daemon=True)
        worker.start()

        webbrowser.open(auth_url)
        done_event.wait(timeout=timeout_seconds)

        if result_box["error"] is not None:
            raise RuntimeError(f"OAuth error: {result_box['error']}")
        if not result_box["code"]:
            raise TimeoutError("Authorization timed out.")

        return self.exchange_code_for_tokens(str(result_box["code"]))

    @staticmethod
    def _parse_bounded_json(resp: requests.Response) -> Dict[str, Any]:
        content_len = resp.headers.get("Content-Length")
        if content_len:
            try:
                if int(content_len) > MAX_RESPONSE_BYTES:
                    raise ValueError("API response exceeds safety size cap.")
            except ValueError as exc:
                if "safety size cap" in str(exc):
                    raise
        raw = resp.content
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ValueError("API response exceeds safety size cap.")
        parsed = resp.json()
        if not isinstance(parsed, dict):
            raise ValueError("Unexpected API response structure.")
        return parsed

    def exchange_code_for_tokens(self, code: str) -> Dict[str, Any]:
        payload = {
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "code": code,
            "grant_type": "authorization_code",
            "redirect_uri": self.redirect_uri,
        }
        resp = requests.post(
            f"{self.base_url()}/v2/oauth2/token",
            data=payload,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=REQUEST_TIMEOUT,
            verify=True,
            allow_redirects=False,
        )
        resp.raise_for_status()
        data = self._parse_bounded_json(resp)
        return self._store_tokens(data)

    def refresh_access_token(self) -> Dict[str, Any]:
        with self._token_lock:
            if not self.refresh_token:
                raise RuntimeError("No refresh_token available for Dexcom API v3.")
            payload = {
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "refresh_token": self.refresh_token,
                "grant_type": "refresh_token",
                "redirect_uri": self.redirect_uri,
            }
            resp = requests.post(
                f"{self.base_url()}/v2/oauth2/token",
                data=payload,
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                timeout=REQUEST_TIMEOUT,
                verify=True,
                allow_redirects=False,
            )
            resp.raise_for_status()
            data = self._parse_bounded_json(resp)
            return self._store_tokens(data)

    def _store_tokens(self, token_json: Dict[str, Any]) -> Dict[str, Any]:
        with self._token_lock:
            self.access_token = str(token_json.get("access_token", ""))
            new_refresh = token_json.get("refresh_token")
            if new_refresh:
                self.refresh_token = str(new_refresh)
            expires_in = int(token_json.get("expires_in", 7200))
            self.expires_at = int(time.time()) + max(60, expires_in - 60)

            bundle = {
                "access_token": self.access_token,
                "refresh_token": self.refresh_token,
                "expires_at": self.expires_at,
            }
            if self.on_tokens_updated is not None:
                self.on_tokens_updated(bundle)
            return bundle

    def _ensure_valid_token(self) -> str:
        with self._token_lock:
            if not self.access_token:
                raise RuntimeError("Dexcom API v3 access_token is empty.")
            if int(time.time()) >= self.expires_at and self.refresh_token:
                self.refresh_access_token()
            return self.access_token

    def _authorized_get(self, path: str, params: Dict[str, str]) -> Dict[str, Any]:
        token = self._ensure_valid_token()
        headers = {"Authorization": f"Bearer {token}"}
        url = f"{self.base_url()}{path}"
        resp = requests.get(
            url,
            params=params,
            headers=headers,
            timeout=REQUEST_TIMEOUT,
            verify=True,
            allow_redirects=False,
        )
        if resp.status_code == 401 and self.refresh_token:
            self.refresh_access_token()
            token = self._ensure_valid_token()
            headers = {"Authorization": f"Bearer {token}"}
            resp = requests.get(
                url,
                params=params,
                headers=headers,
                timeout=REQUEST_TIMEOUT,
                verify=True,
                allow_redirects=False,
            )
        resp.raise_for_status()
        return self._parse_bounded_json(resp)

    @staticmethod
    def _format_v3_utc(dt: datetime) -> str:
        utc_dt = dt.astimezone(timezone.utc)
        return utc_dt.strftime("%Y-%m-%dT%H:%M:%S")

    @staticmethod
    def _parse_iso_to_local(raw_ts: str) -> Optional[datetime]:
        text = str(raw_ts).strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(text)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone()
        except ValueError:
            return None

    def fetch_events(self, hours: int = 24) -> List[Dict[str, Any]]:
        now_utc = datetime.now(timezone.utc)
        start_utc = now_utc - timedelta(hours=max(1, min(2160, int(hours))))
        params = {
            "startDate": self._format_v3_utc(start_utc),
            "endDate": self._format_v3_utc(now_utc),
        }
        payload = self._authorized_get("/v3/users/self/events", params)
        records = payload.get("records", [])
        if not isinstance(records, list):
            return []
        return self.parse_v3_event_records(records)

    def fetch_egvs(self, hours: int = 24) -> List[Dict[str, Any]]:
        now_utc = datetime.now(timezone.utc)
        start_utc = now_utc - timedelta(hours=max(1, min(2160, int(hours))))
        params = {
            "startDate": self._format_v3_utc(start_utc),
            "endDate": self._format_v3_utc(now_utc),
        }
        payload = self._authorized_get("/v3/users/self/egvs", params)
        records = payload.get("records", [])
        if not isinstance(records, list):
            return []
        return self.parse_v3_egv_records(records)

    @classmethod
    def parse_v3_event_records(cls, records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        parsed: List[Dict[str, Any]] = []
        for rec in records:
            if not isinstance(rec, dict):
                continue
            ev_status = str(rec.get("eventStatus", "created")).lower()
            if ev_status == "deleted":
                continue

            ts_raw = rec.get("systemTime")
            if not ts_raw:
                ts_raw = rec.get("displayTime", "")
            dt_local = cls._parse_iso_to_local(str(ts_raw))
            if dt_local is None:
                continue

            raw_type = str(rec.get("eventType", "")).strip().lower()
            raw_sub = str(rec.get("eventSubType", "")).strip().lower()
            unit = str(rec.get("unit", "")).strip()
            val_raw = rec.get("value")

            try:
                numeric_val = float(val_raw)
            except (TypeError, ValueError):
                numeric_val = 0.0

            mapped_type = "health"
            mapped_sub = raw_sub
            duration_min = 0.0
            intensity = "medium"

            if raw_type == "carbs":
                mapped_type = "carb"
                if not mapped_sub:
                    mapped_sub = "medium"
            elif raw_type == "insulin":
                mapped_type = "insulin"
                if "long" in raw_sub or "basal" in raw_sub:
                    mapped_sub = "basal"
                else:
                    mapped_sub = "bolus"
            elif raw_type == "exercise":
                mapped_type = "exercise"
                duration_min = numeric_val
                if "light" in raw_sub:
                    intensity = "low"
                elif "heavy" in raw_sub:
                    intensity = "high"
                else:
                    intensity = "medium"
                mapped_sub = "cardio"
            elif raw_type == "bloodglucose":
                mapped_type = "bgm"
                mapped_sub = "fingerstick"
            elif raw_type == "health":
                mapped_type = "health"
                if not mapped_sub:
                    mapped_sub = "illness"
            else:
                mapped_type = "health"

            parsed.append(
                {
                    "external_id": str(rec.get("recordId", "")),
                    "event_type": mapped_type,
                    "subtype": mapped_sub,
                    "value": numeric_val,
                    "unit": unit,
                    "duration_min": duration_min,
                    "intensity": intensity,
                    "event_epoch": int(dt_local.timestamp()),
                    "status": "CONFIRMED",
                    "source": "dexcom_v3",
                    "note": f"Dexcom v3 ({raw_type})",
                }
            )
        return parsed

    @classmethod
    def parse_v3_egv_records(cls, records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        parsed: List[Dict[str, Any]] = []
        for rec in records:
            if not isinstance(rec, dict):
                continue
            val_raw = rec.get("value")
            if val_raw is None:
                continue
            try:
                value = int(round(float(val_raw)))
            except (TypeError, ValueError):
                continue
            if value < 20 or value > 600:
                continue

            ts_raw = rec.get("systemTime")
            if not ts_raw:
                ts_raw = rec.get("displayTime", "")
            dt_local = cls._parse_iso_to_local(str(ts_raw))
            if dt_local is None:
                continue

            trend_str = str(rec.get("trend", ""))
            arrow = V3_TREND_TO_ARROW.get(trend_str, "")
            trend_int = V3_TREND_TO_INT.get(trend_str, 0)

            parsed.append(
                {
                    "date": dt_local.strftime("%Y-%m-%d"),
                    "timestamp": dt_local.isoformat(timespec="seconds"),
                    "epoch": int(dt_local.timestamp()),
                    "value": value,
                    "mmol_l": round(value / 18.0182, 1),
                    "trend": trend_int,
                    "trend_description": trend_str,
                    "trend_arrow": arrow,
                    "source": "dexcom_v3",
                }
            )
        return parsed
