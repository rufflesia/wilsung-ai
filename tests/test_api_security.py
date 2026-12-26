import threading
import time
import unittest
import urllib.parse
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import requests

from wilsung_ai.dexcom_v3_client import DexcomV3Client, validate_loopback_redirect_uri


class TestApiSecurity(unittest.TestCase):
    def test_redirect_uri_loopback_enforcement(self) -> None:
        host, port = validate_loopback_redirect_uri("http://127.0.0.1:8765/callback")
        self.assertEqual(host, "127.0.0.1")
        self.assertEqual(port, 8765)

        host2, port2 = validate_loopback_redirect_uri("http://localhost:9123/cb")
        self.assertEqual(host2, "127.0.0.1")
        self.assertEqual(port2, 9123)

        for bad_uri in (
            "http://0.0.0.0:8765/callback",
            "http://192.168.1.5:8765/callback",
            "http://evil.example.com:8765/callback",
            "https://127.0.0.1:8765/callback",
            "http://127.0.0.1:80/callback",
            "javascript://127.0.0.1:8765/callback",
        ):
            with self.assertRaises(ValueError):
                validate_loopback_redirect_uri(bad_uri)

    def test_oauth_state_is_random_and_url_is_https(self) -> None:
        client = DexcomV3Client(environment="eu", client_id="cid", client_secret="sec")
        url1, state1 = client.build_authorization_url()
        url2, state2 = client.build_authorization_url()
        self.assertNotEqual(state1, state2)
        self.assertGreaterEqual(len(state1), 32)
        self.assertTrue(url1.startswith("https://api.dexcom.eu/v2/oauth2/login?"))
        parsed_q = urllib.parse.parse_qs(urllib.parse.urlparse(url1).query)
        self.assertEqual(parsed_q["state"][0], state1)

    def test_oauth_callback_rejects_csrf_state_mismatch(self) -> None:
        client = DexcomV3Client(
            environment="sandbox",
            client_id="cid",
            client_secret="sec",
            redirect_uri="http://127.0.0.1:18765/callback",
        )
        captured = {"status": None, "thread": None}

        def fake_browser_open(url: str) -> bool:
            def send_forged() -> None:
                time.sleep(0.15)
                resp = requests.get(
                    "http://127.0.0.1:18765/callback?code=forged_code&state=attacker_forged_state",
                    timeout=5,
                )
                captured["status"] = resp.status_code

            t = threading.Thread(target=send_forged, daemon=True)
            captured["thread"] = t
            t.start()
            return True

        with patch("wilsung_ai.dexcom_v3_client.webbrowser.open", side_effect=fake_browser_open):
            with self.assertRaises(RuntimeError) as ctx:
                client.run_interactive_oauth(timeout_seconds=5)
            self.assertIn("csrf_state_mismatch", str(ctx.exception))
            if captured["thread"] is not None:
                captured["thread"].join(timeout=3)
            self.assertEqual(captured.get("status"), 403)

    def test_parse_v3_records_filters_malformed_and_deleted(self) -> None:
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        raw_events = [
            "not_a_dict",
            {"recordId": "del1", "systemTime": now_iso, "eventType": "carbs", "value": "30", "eventStatus": "deleted"},
            {"recordId": "ok1", "systemTime": now_iso, "eventType": "carbs", "value": "42", "unit": "grams", "eventStatus": "created"},
            {"recordId": "ok2", "systemTime": now_iso, "eventType": "insulin", "eventSubType": "longActing", "value": "14", "eventStatus": "created"},
            {"recordId": "badts", "systemTime": "invalid-time", "eventType": "carbs", "value": "10", "eventStatus": "created"},
        ]
        parsed_ev = DexcomV3Client.parse_v3_event_records(raw_events)
        self.assertEqual(len(parsed_ev), 2)
        self.assertEqual(parsed_ev[0]["event_type"], "carb")
        self.assertEqual(parsed_ev[1]["subtype"], "basal")

        raw_egvs = [
            {"systemTime": now_iso, "value": 9999, "trend": "flat"},
            {"systemTime": now_iso, "value": 5, "trend": "flat"},
            {"systemTime": now_iso, "value": 122, "trend": "fortyFiveUp"},
        ]
        parsed_egv = DexcomV3Client.parse_v3_egv_records(raw_egvs)
        self.assertEqual(len(parsed_egv), 1)
        self.assertEqual(parsed_egv[0]["value"], 122)
        self.assertEqual(parsed_egv[0]["trend_arrow"], "↗")

    def test_authorized_get_enforces_tls_and_no_redirects(self) -> None:
        client = DexcomV3Client(
            environment="eu",
            client_id="cid",
            client_secret="sec",
            access_token="tok_valid",
            expires_at=int(time.time()) + 3600,
        )
        fake_resp = MagicMock()
        fake_resp.status_code = 200
        fake_resp.headers = {"Content-Length": "16"}
        fake_resp.content = b'{"records": []}'
        fake_resp.json.return_value = {"records": []}
        fake_resp.raise_for_status.return_value = None

        with patch("wilsung_ai.dexcom_v3_client.requests.get", return_value=fake_resp) as mock_get:
            res = client.fetch_events(hours=6)
            self.assertEqual(res, [])
            _, kwargs = mock_get.call_args
            self.assertTrue(kwargs["verify"])
            self.assertFalse(kwargs["allow_redirects"])
            self.assertEqual(kwargs["timeout"], (10, 20))


if __name__ == "__main__":
    unittest.main()
