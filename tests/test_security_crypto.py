import json
import os
import stat
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from wirsung_ai.config_manager import ConfigManager
from wirsung_ai.security import (
    ENVELOPE_PREFIX,
    LEGACY_ENVELOPE_PREFIX,
    FIELD_PREFIX,
    SecretBox,
    load_or_create_ipc_token,
    read_ipc_token,
    sanitize_secret_text,
    sanitize_user_note,
)
from wirsung_ai.storage import GlucoseStorage


class TestSecurityCrypto(unittest.TestCase):
    def test_aes_gcm_roundtrip_and_tamper_detection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            key_path = Path(td) / "wirsung_ai.key"
            box = SecretBox(key_path)
            self.assertTrue(key_path.exists())
            if sys.platform != "win32":
                mode = stat.S_IMODE(os.stat(key_path).st_mode)
                self.assertEqual(mode, 0o600)

            secret = b'{"glucose": 118, "note": "breakfast"}'
            enc = box.encrypt_bytes(secret, aad="store:glucose_history.json")
            self.assertTrue(enc.startswith(ENVELOPE_PREFIX.encode("ascii")))
            self.assertNotIn(b"118", enc)
            self.assertNotIn(b"breakfast", enc)

            dec = box.decrypt_bytes(enc, aad="store:glucose_history.json")
            self.assertEqual(dec, secret)

            with self.assertRaises(ValueError):
                box.decrypt_bytes(enc, aad="store:other.json")

            tampered = bytearray(enc)
            tampered[-3] = tampered[-3] ^ 0x0F
            with self.assertRaises(ValueError):
                box.decrypt_bytes(bytes(tampered), aad="store:glucose_history.json")

            box2 = SecretBox(key_path)
            self.assertEqual(box2.decrypt_bytes(enc, aad="store:glucose_history.json"), secret)

    def test_config_manager_encrypts_secrets_and_migrates_plaintext(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "config.json"
            legacy_plain = {
                "share": {
                    "enabled": True,
                    "username": "demo_user",
                    "password": "SuperSecretPassword123!",
                    "region": "ous",
                },
                "dexcom_v3": {
                    "enabled": True,
                    "environment": "eu",
                    "client_id": "cid_1",
                    "client_secret": "SecretClientKey999",
                    "redirect_uri": "http://127.0.0.1:8765/callback",
                    "access_token": "tok_access_xyz",
                    "refresh_token": "tok_refresh_abc",
                    "expires_at": 1999999999,
                },
            }
            cfg_path.write_text(json.dumps(legacy_plain), encoding="utf-8")

            cm = ConfigManager(cfg_path)
            self.assertEqual(cm.data["share"]["password"], "SuperSecretPassword123!")
            self.assertEqual(cm.data["dexcom_v3"]["client_secret"], "SecretClientKey999")
            self.assertEqual(cm.data["dexcom_v3"]["access_token"], "tok_access_xyz")

            on_disk = cfg_path.read_text(encoding="utf-8")
            self.assertNotIn("SuperSecretPassword123!", on_disk)
            self.assertNotIn("SecretClientKey999", on_disk)
            self.assertNotIn("tok_access_xyz", on_disk)
            self.assertNotIn("tok_refresh_abc", on_disk)

            disk_json = json.loads(on_disk)
            self.assertTrue(disk_json["share"]["password"].startswith(FIELD_PREFIX))
            self.assertTrue(disk_json["dexcom_v3"]["access_token"].startswith(FIELD_PREFIX))

            cm2 = ConfigManager(cfg_path)
            self.assertEqual(cm2.data["share"]["password"], "SuperSecretPassword123!")
            self.assertEqual(cm2.data["dexcom_v3"]["refresh_token"], "tok_refresh_abc")

    def test_storage_encrypts_history_json_and_sqlite_notes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            g_file = tdp / "glucose_history.json"
            e_file = tdp / "events_history.json"
            db_file = tdp / "glucose_monitor.db"

            st = GlucoseStorage(str(g_file), str(e_file), str(db_file))
            now_dt = datetime.now()
            st.upsert_readings(
                [
                    {
                        "date": now_dt.strftime("%Y-%m-%d"),
                        "timestamp": now_dt.isoformat(timespec="seconds"),
                        "epoch": int(now_dt.timestamp()),
                        "value": 134,
                        "mmol_l": 7.4,
                        "trend": 4,
                        "trend_description": "steady",
                        "trend_arrow": "→",
                        "source": "share",
                    }
                ]
            )
            st.add_manual_event("carb", 50.0, subtype="medium", unit="g", note="PrivateClinicMeal42")

            raw_g = g_file.read_bytes()
            raw_e = e_file.read_bytes()
            self.assertTrue(raw_g.startswith(ENVELOPE_PREFIX.encode("ascii")))
            self.assertTrue(raw_e.startswith(ENVELOPE_PREFIX.encode("ascii")))
            self.assertNotIn(b"134", raw_g)
            self.assertNotIn(b"PrivateClinicMeal42", raw_e)

            raw_db = db_file.read_bytes()
            self.assertNotIn(b"PrivateClinicMeal42", raw_db)

            st2 = GlucoseStorage(str(g_file), str(e_file), str(db_file))
            latest = st2.get_latest()
            self.assertIsNotNone(latest)
            self.assertEqual(latest["value"], 134)
            evs = st2.get_recent_events(hours=24)
            self.assertEqual(len(evs), 1)
            self.assertEqual(evs[0]["note"], "PrivateClinicMeal42")

    def test_secret_sanitization_and_ipc_token(self) -> None:
        raw = "HTTP 401 Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.abc.def password=MySecret99"
        redacted = sanitize_secret_text(raw)
        self.assertNotIn("eyJhbGciOiJIUzI1NiJ9", redacted)
        self.assertNotIn("MySecret99", redacted)
        self.assertIn("[REDACTED]", redacted)

        clean_note = sanitize_user_note("  hello\x00\x07world  " + "x" * 400, max_len=30)
        self.assertNotIn("\x00", clean_note)
        self.assertEqual(len(clean_note), 30)

        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            self.assertIsNone(read_ipc_token(tdp))
            tok1 = load_or_create_ipc_token(tdp)
            self.assertGreaterEqual(len(tok1), 32)
            self.assertEqual(read_ipc_token(tdp), tok1)
            self.assertEqual(load_or_create_ipc_token(tdp), tok1)



    def test_legacy_wilsung_key_and_envelope_migration(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            legacy_key = tdp / "wilsung_ai.key"
            old_box = SecretBox(legacy_key)
            new_enc = old_box.encrypt_bytes(b"legacy-data", aad="store:glucose_history.json")
            legacy_enc = new_enc.replace(
                ENVELOPE_PREFIX.encode("ascii"),
                LEGACY_ENVELOPE_PREFIX.encode("ascii"),
                1,
            )

            new_key = tdp / "wirsung_ai.key"
            migrated_box = SecretBox(new_key)
            self.assertTrue(new_key.exists())
            self.assertTrue(migrated_box.is_encrypted_blob(legacy_enc))
            self.assertEqual(
                migrated_box.decrypt_bytes(legacy_enc, aad="store:glucose_history.json"),
                b"legacy-data",
            )


if __name__ == "__main__":
    unittest.main()
