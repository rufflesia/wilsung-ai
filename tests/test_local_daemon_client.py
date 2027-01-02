import hmac
import json
import tempfile
import threading
import time
import unittest
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Dict, List

from wirsung_ai.config_manager import ConfigManager
from wirsung_ai.dexcom_service import DexcomService
from wirsung_ai.forecast_client import (
    LocalForecastClient,
    generate_daemon_token,
    is_valid_local_daemon_url,
    validate_local_daemon_url,
)
from wirsung_ai.ml_interface import MLDataGateway
from wirsung_ai.security import FIELD_PREFIX, sanitize_secret_text
from wirsung_ai.storage import GlucoseStorage


class _MockLocalDaemonState:
    def __init__(self, expected_token: str):
        self.expected_token = expected_token
        self.received_payloads: List[Dict[str, Any]] = []


def _start_mock_daemon(expected_token: str):
    state = _MockLocalDaemonState(expected_token)

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def _check_auth(self) -> bool:
            if not state.expected_token:
                return True
            auth = str(self.headers.get("Authorization", ""))
            expected = f"Bearer {state.expected_token}"
            return hmac.compare_digest(auth, expected)

        def do_GET(self):
            if self.path != "/v1/health":
                self.send_response(404)
                self.end_headers()
                return
            if not self._check_auth():
                self.send_response(401)
                self.end_headers()
                return
            body = json.dumps(
                {
                    "status": "ok",
                    "protocol_version": "1.0",
                    "engine_name": "ClosedTestEngine",
                    "model_version": "closed_v1.2",
                    "horizons_min": [15, 30, 60],
                }
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            if self.path != "/v1/forecast":
                self.send_response(404)
                self.end_headers()
                return
            if not self._check_auth():
                self.send_response(401)
                self.end_headers()
                return
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            payload = json.loads(raw.decode("utf-8"))
            state.received_payloads.append(payload)

            preds = []
            for h in payload.get("horizons_min", [30]):
                preds.append(
                    {
                        "horizon_min": int(h),
                        "p10": 106.0,
                        "p50": 120.0,
                        "p90": 134.0,
                        "hypo_prob": 0.03,
                        "quality_score": 0.92,
                    }
                )
            body = json.dumps(
                {
                    "protocol_version": "1.0",
                    "model_version": "closed_v1.2",
                    "predictions": preds,
                }
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = HTTPServer(("127.0.0.1", 0), _Handler)
    port = int(server.server_address[1])
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port, state


class TestLocalDaemonClient(unittest.TestCase):
    def test_loopback_url_validation_blocks_remote_and_unsafe_urls(self) -> None:
        self.assertEqual(validate_local_daemon_url("http://127.0.0.1:18421/"), "http://127.0.0.1:18421")
        self.assertEqual(validate_local_daemon_url("http://localhost:18421"), "http://localhost:18421")
        self.assertEqual(validate_local_daemon_url("http://[::1]:18421"), "http://[::1]:18421")
        self.assertTrue(is_valid_local_daemon_url("http://127.0.0.1:9000"))

        bad_urls = [
            "",
            "https://127.0.0.1:18421",
            "http://192.168.1.10:18421",
            "http://example.com:18421",
            "http://127.0.0.1:80",
            "http://127.0.0.1",
            "http://user:pass@127.0.0.1:18421",
            "http://127.0.0.1:18421/v1/forecast",
            "http://127.0.0.1:18421?x=1",
        ]
        for bad in bad_urls:
            self.assertFalse(is_valid_local_daemon_url(bad), f"Should reject URL: {bad}")

    def test_daemon_token_encryption_and_redaction(self) -> None:
        tok = generate_daemon_token()
        self.assertGreaterEqual(len(tok), 48)
        redacted = sanitize_secret_text(f"auth_token={tok} Bearer {tok}")
        self.assertNotIn(tok, redacted)

        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "config.json"
            cm = ConfigManager(cfg_path)
            cm.data["forecast_daemon"]["enabled"] = True
            cm.data["forecast_daemon"]["auth_token"] = tok
            cm.save()

            raw_disk = json.loads(cfg_path.read_text(encoding="utf-8"))
            stored_tok = raw_disk["forecast_daemon"]["auth_token"]
            self.assertTrue(stored_tok.startswith(FIELD_PREFIX))
            self.assertNotIn(tok, cfg_path.read_text(encoding="utf-8"))

            cm2 = ConfigManager(cfg_path)
            self.assertEqual(cm2.data["forecast_daemon"]["auth_token"], tok)

    def test_live_loopback_health_and_forecast_roundtrip(self) -> None:
        token = generate_daemon_token()
        server, port, state = _start_mock_daemon(token)
        try:
            url = f"http://127.0.0.1:{port}"
            bad_client = LocalForecastClient(base_url=url, auth_token="wrong-token", timeout_seconds=2.0)
            bad_health = bad_client.check_health()
            self.assertFalse(bad_health.ok)
            self.assertEqual(bad_health.status, "unauthorized")

            client = LocalForecastClient(base_url=url, auth_token=token, timeout_seconds=2.0)
            health = client.check_health()
            self.assertTrue(health.ok)
            self.assertEqual(health.model_version, "closed_v1.2")
            self.assertEqual(health.horizons_min, (15, 30, 60))

            with tempfile.TemporaryDirectory() as td:
                tdp = Path(td)
                st = GlucoseStorage(str(tdp / "g.json"), str(tdp / "e.json"), str(tdp / "d.db"))
                gw = MLDataGateway(st)
                now_ep = int(time.time())
                dt = datetime.fromtimestamp(now_ep)
                st.upsert_readings(
                    [
                        {
                            "date": dt.strftime("%Y-%m-%d"),
                            "timestamp": dt.isoformat(timespec="seconds"),
                            "epoch": now_ep - 300,
                            "value": 115,
                            "mmol_l": 6.4,
                            "trend": 4,
                            "trend_description": "steady",
                            "trend_arrow": "→",
                            "source": "share",
                        },
                        {
                            "date": dt.strftime("%Y-%m-%d"),
                            "timestamp": dt.isoformat(timespec="seconds"),
                            "epoch": now_ep,
                            "value": 118,
                            "mmol_l": 6.5,
                            "trend": 4,
                            "trend_description": "steady",
                            "trend_arrow": "→",
                            "source": "share",
                        },
                    ]
                )
                st.add_manual_event("carb", 35.0, subtype="medium", unit="g", note="sensitive_note_stay_local")
                st.add_manual_event("exercise", 25.0, subtype="cardio", unit="min", offset_hours=1.5)

                batch = gw.fetch_window(hours=6, end_epoch=now_ep, confirmed_only=True)
                res = client.request_forecast(batch, horizons_min=(15, 30, 60), created_epoch=now_ep)
                self.assertTrue(res.ok)
                self.assertEqual(res.model_version, "closed_v1.2")
                self.assertEqual(len(res.records), 3)
                self.assertEqual(len(state.received_payloads), 1)
                sent_ev = state.received_payloads[0]["events"]
                self.assertEqual(len(sent_ev), 1)
                self.assertNotIn("note", sent_ev[0])

                saved = gw.save_predictions(list(res.records))
                self.assertEqual(saved, 3)
                active = gw.get_latest_active_predictions(now_epoch=now_ep)
                self.assertEqual(len(active), 3)
                self.assertEqual([a["horizon_min"] for a in active], [15, 30, 60])
        finally:
            server.shutdown()
            server.server_close()

    def test_dexcom_service_integrates_daemon_and_survives_offline_daemon(self) -> None:
        token = generate_daemon_token()
        server, port, _state = _start_mock_daemon(token)
        try:
            with tempfile.TemporaryDirectory() as td:
                cfg_path = Path(td) / "config.json"
                cm = ConfigManager(cfg_path)
                cm.data["share"]["enabled"] = True
                cm.data["share"]["username"] = "demo"
                cm.data["share"]["password"] = "demo"
                cm.data["forecast_daemon"]["enabled"] = True
                cm.data["forecast_daemon"]["base_url"] = f"http://127.0.0.1:{port}"
                cm.data["forecast_daemon"]["auth_token"] = token
                cm.save()

                svc = DexcomService(cm)
                now_ep = int(time.time())
                dt = datetime.fromtimestamp(now_ep)
                svc._pull_share_readings = lambda minutes, max_count: [
                    {
                        "date": dt.strftime("%Y-%m-%d"),
                        "timestamp": dt.isoformat(timespec="seconds"),
                        "epoch": now_ep,
                        "value": 122,
                        "mmol_l": 6.8,
                        "trend": 4,
                        "trend_description": "steady",
                        "trend_arrow": "→",
                        "source": "share",
                    }
                ]
                payload = svc.fetch_once()
                self.assertEqual(payload["status"], "ok")
                self.assertTrue(payload["daemon_status"]["online"])
                self.assertEqual(payload["daemon_status"]["model_version"], "closed_v1.2")
                self.assertEqual(len(payload["predictions"]), 3)

                server.shutdown()
                server.server_close()

                next_ep = now_ep + 300
                dt2 = datetime.fromtimestamp(next_ep)
                svc._pull_share_readings = lambda minutes, max_count: [
                    {
                        "date": dt2.strftime("%Y-%m-%d"),
                        "timestamp": dt2.isoformat(timespec="seconds"),
                        "epoch": next_ep,
                        "value": 124,
                        "mmol_l": 6.9,
                        "trend": 4,
                        "trend_description": "steady",
                        "trend_arrow": "→",
                        "source": "share",
                    }
                ]
                payload_offline = svc.fetch_once()
                self.assertEqual(payload_offline["status"], "ok")
                self.assertFalse(payload_offline["daemon_status"]["online"])
        finally:
            try:
                server.shutdown()
                server.server_close()
            except Exception:
                pass


if __name__ == "__main__":
    unittest.main()
