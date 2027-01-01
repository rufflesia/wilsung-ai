import sys
import types

if "pydexcom" not in sys.modules:
    try:
        import pydexcom
    except ImportError:
        _fake_pydexcom = types.ModuleType("pydexcom")

        class _DummyDexcom:
            def __init__(self, *args, **kwargs):
                pass

            def get_glucose_readings(self, *args, **kwargs):
                return []

        _fake_pydexcom.Dexcom = _DummyDexcom
        sys.modules["pydexcom"] = _fake_pydexcom

import tempfile
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path
from typing import List
from unittest.mock import patch

from wilsung_ai.config_manager import ConfigManager
from wilsung_ai.dexcom_service import DexcomService
from wilsung_ai.ml_interface import MLDataGateway
from wilsung_ai.security import SecretBox
from wilsung_ai.storage import GlucoseStorage


class TestConcurrencyStress(unittest.TestCase):
    def test_multithreaded_storage_and_ml_reads_writes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            st = GlucoseStorage(
                str(tdp / "glucose_history.json"),
                str(tdp / "events_history.json"),
                str(tdp / "glucose_monitor.db"),
            )
            gw = MLDataGateway(st)
            errors: List[Exception] = []
            base_epoch = int(time.time()) - 7200

            def writer_readings(worker_id: int) -> None:
                try:
                    batch = []
                    for i in range(40):
                        ep = base_epoch + worker_id * 1000 + i * 10
                        dt = datetime.fromtimestamp(ep)
                        batch.append(
                            {
                                "date": dt.strftime("%Y-%m-%d"),
                                "timestamp": dt.isoformat(timespec="seconds"),
                                "epoch": ep,
                                "value": 100 + ((worker_id * 7 + i) % 80),
                                "mmol_l": 6.1,
                                "trend": 4,
                                "trend_description": "steady",
                                "trend_arrow": "→",
                                "source": "share",
                            }
                        )
                    st.upsert_readings(batch)
                except Exception as exc:
                    errors.append(exc)

            def writer_events(worker_id: int) -> None:
                try:
                    for i in range(10):
                        st.add_manual_event("carb", 20.0 + i, subtype="medium", unit="g", note=f"w{worker_id}_{i}")
                except Exception as exc:
                    errors.append(exc)

            def reader_ml() -> None:
                try:
                    for _ in range(15):
                        win = gw.fetch_window(hours=24)
                        self.assertGreaterEqual(len(win.readings), 0)
                        st.get_recent_readings(hours=24)
                        time.sleep(0.005)
                except Exception as exc:
                    errors.append(exc)

            threads = []
            for wid in range(4):
                threads.append(threading.Thread(target=writer_readings, args=(wid,)))
            for wid in range(3):
                threads.append(threading.Thread(target=writer_events, args=(wid,)))
            for _ in range(4):
                threads.append(threading.Thread(target=reader_ml))

            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=15)

            self.assertEqual(errors, [])
            final_window = gw.fetch_window(hours=48)
            self.assertEqual(len(final_window.readings), 160)
            self.assertEqual(len(final_window.events), 30)

    def test_secret_box_thread_safety_and_unique_nonces(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            box = SecretBox(Path(td) / "k.key")
            outputs: List[bytes] = []
            lock = threading.Lock()
            errors: List[Exception] = []

            def worker() -> None:
                try:
                    for _ in range(30):
                        ct = box.encrypt_bytes(b"same-payload", aad="ctx")
                        pt = box.decrypt_bytes(ct, aad="ctx")
                        if pt != b"same-payload":
                            raise AssertionError("Decryption mismatch")
                        with lock:
                            outputs.append(ct)
                except Exception as exc:
                    errors.append(exc)

            threads = [threading.Thread(target=worker) for _ in range(6)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=10)

            self.assertEqual(errors, [])
            self.assertEqual(len(outputs), 180)
            self.assertEqual(len(set(outputs)), 180)

    def test_dexcom_service_reload_backoff_and_clean_stop(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            cm = ConfigManager(tdp / "config.json")
            cm.data["share"]["username"] = "user"
            cm.data["share"]["password"] = "pass"
            cm.data["poll_interval_seconds"] = 30
            cm.save()

            received_errors: List[str] = []
            svc = DexcomService(cm, on_error=received_errors.append)

            with patch.object(svc, "fetch_once", side_effect=RuntimeError("Bearer secret_tok_999 failed")):
                svc.start()
                time.sleep(0.25)
                svc.reload_config()
                time.sleep(0.2)
                svc.stop()

            self.assertIsNotNone(svc._thread)
            self.assertFalse(svc._thread.is_alive())
            self.assertGreaterEqual(len(received_errors), 1)
            for msg in received_errors:
                self.assertNotIn("secret_tok_999", msg)

            svc._initial_backfill_done = False
            svc._consecutive_failures = 2
            self.assertEqual(svc._compute_wait_interval(), 10)
            svc._initial_backfill_done = True
            svc._consecutive_failures = 0
            self.assertEqual(svc._compute_wait_interval(), 30)
            svc._consecutive_failures = 2
            self.assertEqual(svc._compute_wait_interval(), 120)
            svc._consecutive_failures = 4
            self.assertEqual(svc._compute_wait_interval(), 480)
            svc._consecutive_failures = 10
            self.assertEqual(svc._compute_wait_interval(), 600)


if __name__ == "__main__":
    unittest.main()
