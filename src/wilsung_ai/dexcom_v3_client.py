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
        self.environment = environment
        self.client_id = client_id
        self.client_secret = client_secret
        self.redirect_uri = redirect_uri
        self.access_token = access_token
        self.refresh_token = refresh_token
        self.expires_at = int(expires_at)
        self.on_tokens_updated = on_tokens_updated

    def base_url(self) -> str:
        return ENV_HOSTS.get(self.environment, ENV_HOSTS["eu"])

    def build_authorization_url(self, state: str = "dexcom_widget_auth") -> str:
        params = {
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "response_type": "code",
            "scope": "offline_access",
            "state": state,
        }
        return f"{self.base_url()}/v2/oauth2/login?{urllib.parse.urlencode(params)}"

    def run_interactive_oauth(self, timeout_seconds: int = 180) -> Dict[str, Any]:
        if not self.client_id or not self.client_secret:
            raise ValueError("Client ID and Client Secret are required for Dexcom API v3.")

        parsed = urllib.parse.urlparse(self.redirect_uri)
        host = parsed.hostname
        if not host:
            host = "127.0.0.1"
        port = parsed.port
        if not port:
            port = 8765

        result_box: Dict[str, Optional[str]] = {"code": None, "error": None}
        done_event = threading.Event()

        class OAuthCallbackHandler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                if "code" in query:
                    result_box["code"] = query["code"][0]
                    body = b"<html><body style='font-family:sans-serif;background:#141418;color:#f5f5f7;padding:40px;'><h2>Dexcom API v3 Connected</h2><p>You can close this tab and return to the widget.</p></body></html>"
                    self.send_response(200)
                else:
                    err_list = query.get("error", ["authorization_denied"])
                    result_box["error"] = err_list[0]
                    body = b"<html><body style='font-family:sans-serif;background:#141418;color:#ff453a;padding:40px;'><h2>Authorization Failed</h2><p>Please close this tab and retry.</p></body></html>"
                    self.send_response(400)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                done_event.set()

            def log_message(self, format: str, *args: Any) -> None:
                return

        server = HTTPServer((host, port), OAuthCallbackHandler)
        server.timeout = 1.0

        def serve_until_done() -> None:
            deadline = time.time() + timeout_seconds
            while not done_event.is_set() and time.time() < deadline:
                server.handle_request()
            server.server_close()

        worker = threading.Thread(target=serve_until_done, daemon=True)
        worker.start()

        webbrowser.open(self.build_authorization_url())
        done_event.wait(timeout=timeout_seconds)

        if result_box["error"] is not None:
            raise RuntimeError(f"OAuth error: {result_box['error']}")
        if not result_box["code"]:
            raise TimeoutError("Authorization timed out.")

        return self.exchange_code_for_tokens(str(result_box["code"]))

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
            timeout=20,
        )
        resp.raise_for_status()
        data = resp.json()
        return self._store_tokens(data)

    def refresh_access_token(self) -> Dict[str, Any]:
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
            timeout=20,
        )
        resp.raise_for_status()
        data = resp.json()
        return self._store_tokens(data)

    def _store_tokens(self, token_json: Dict[str, Any]) -> Dict[str, Any]:
        self.access_token = str(token_json.get("access_token", ""))
        new_refresh = token_json.get("refresh_token")
        if new_refresh:
            self.refresh_token = str(new_refresh)
        expires_in = int(token_json.get("expires_in", 7200))
        self.expires_at = int(time.time()) + expires_in - 60

        bundle = {
            "access_token": self.access_token,
            "refresh_token": self.refresh_token,
            "expires_at": self.expires_at,
        }
        if self.on_tokens_updated is not None:
            self.on_tokens_updated(bundle)
        return bundle

    def _ensure_valid_token(self) -> None:
        if not self.access_token:
            raise RuntimeError("Dexcom API v3 access_token is empty.")
        if int(time.time()) >= self.expires_at and self.refresh_token:
            self.refresh_access_token()

    def _authorized_get(self, path: str, params: Dict[str, str]) -> Dict[str, Any]:
        self._ensure_valid_token()
        headers = {"Authorization": f"Bearer {self.access_token}"}
        url = f"{self.base_url()}{path}"
        resp = requests.get(url, params=params, headers=headers, timeout=20)
        if resp.status_code == 401 and self.refresh_token:
            self.refresh_access_token()
            headers = {"Authorization": f"Bearer {self.access_token}"}
            resp = requests.get(url, params=params, headers=headers, timeout=20)
        resp.raise_for_status()
        return resp.json()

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
        start_utc = now_utc - timedelta(hours=hours)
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
        start_utc = now_utc - timedelta(hours=hours)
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
            val_raw = rec.get("value")
            if val_raw is None:
                continue
            try:
                value = int(round(float(val_raw)))
            except (TypeError, ValueError):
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
