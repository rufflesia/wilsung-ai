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
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from wirsung_ai.analytics import (
    DEXCOM_SHARE_MAX_COUNT,
    DEXCOM_SHARE_MAX_MINUTES,
    aggregate_bar_buckets,
    compute_share_pull_params,
)
from wirsung_ai.config_manager import ConfigManager
from wirsung_ai.dexcom_service import DexcomService
from wirsung_ai.storage import GlucoseStorage


class TestAnalyticsAndBackfill(unittest.TestCase):
    def test_bar_bucketing_keeps_12h_and_24h_clean_and_non_overlapping(self) -> None:
        now_ep = int(time.time())
        readings_24h = []
        for i in range(288):
            ep = now_ep - (287 - i) * 300
            readings_24h.append({"epoch": ep, "value": 95 + (i % 65)})

        b_1h = aggregate_bar_buckets(readings_24h[-12:], float(now_ep - 3600), float(now_ep), 1)
        self.assertEqual(len(b_1h), 12)
        self.assertEqual(b_1h[0]["count"], 1)

        b_12h = aggregate_bar_buckets(readings_24h[-144:], float(now_ep - 43200), float(now_ep), 12)
        self.assertLessEqual(len(b_12h), 26)
        self.assertGreaterEqual(len(b_12h), 20)
        self.assertGreater(b_12h[0]["count"], 1)

        b_24h = aggregate_bar_buckets(readings_24h, float(now_ep - 86400), float(now_ep), 24)
        self.assertLessEqual(len(b_24h), 26)
        self.assertGreaterEqual(len(b_24h), 22)
        for b in b_24h:
            self.assertLessEqual(b["min_value"], b["avg_value"])
            self.assertGreaterEqual(b["max_value"], b["avg_value"])

    def test_share_pull_params_recovers_pc_off_and_sleep_gaps(self) -> None:
        now_ep = 1_750_000_000

        m_boot, c_boot = compute_share_pull_params(now_ep - 3600, now_ep, backfill_done=False)
        self.assertEqual(m_boot, DEXCOM_SHARE_MAX_MINUTES)
        self.assertEqual(c_boot, DEXCOM_SHARE_MAX_COUNT)

        m_live, c_live = compute_share_pull_params(now_ep - 300, now_ep, backfill_done=True)
        self.assertEqual((m_live, c_live), (30, 6))

        m_sleep, c_sleep = compute_share_pull_params(now_ep - 8 * 3600, now_ep, backfill_done=True)
        self.assertGreaterEqual(m_sleep, 8 * 60)
        self.assertLessEqual(m_sleep, DEXCOM_SHARE_MAX_MINUTES)
        self.assertGreaterEqual(c_sleep, 96)
        self.assertLessEqual(c_sleep, DEXCOM_SHARE_MAX_COUNT)

        m_gap, c_gap = compute_share_pull_params(
            now_ep - 300,
            now_ep,
            backfill_done=True,
            internal_gap_minutes=360,
        )
        self.assertGreaterEqual(m_gap, 360)
        self.assertGreaterEqual(c_gap, 72)

    def test_boot_network_failure_does_not_skip_24h_backfill(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            cm = ConfigManager(tdp / "config.json")
            cm.data["share"]["username"] = "demo"
            cm.data["share"]["password"] = "secret"
            cm.save()

            svc = DexcomService(cm)
            old_ep = int(time.time()) - 10 * 3600
            old_dt = datetime.fromtimestamp(old_ep)
            svc.storage.upsert_readings(
                [
                    {
                        "date": old_dt.strftime("%Y-%m-%d"),
                        "timestamp": old_dt.isoformat(timespec="seconds"),
                        "epoch": old_ep,
                        "value": 115,
                        "mmol_l": 6.4,
                        "trend": 4,
                        "trend_description": "steady",
                        "trend_arrow": "→",
                        "source": "share",
                    }
                ]
            )

            with patch.object(svc, "_pull_share_readings", side_effect=OSError("WiFi not ready")):
                with patch.object(svc, "_connect_share", side_effect=OSError("WiFi not ready")):
                    with self.assertRaises(RuntimeError):
                        svc.fetch_once()
            self.assertFalse(svc._initial_backfill_done)

            captured_args = []

            def ok_pull(minutes: int, max_count: int):
                captured_args.append((minutes, max_count))
                now_dt = datetime.now()
                return [
                    {
                        "date": now_dt.strftime("%Y-%m-%d"),
                        "timestamp": now_dt.isoformat(timespec="seconds"),
                        "epoch": int(now_dt.timestamp()),
                        "value": 124,
                        "mmol_l": 6.9,
                        "trend": 4,
                        "trend_description": "steady",
                        "trend_arrow": "→",
                        "source": "share",
                    }
                ]

            with patch.object(svc, "_pull_share_readings", side_effect=ok_pull):
                payload = svc.fetch_once()
            self.assertTrue(svc._initial_backfill_done)
            self.assertEqual(captured_args[0], (1440, 288))
            self.assertIn("averages", payload)
            self.assertEqual(len(payload["averages"]), 5)

    def test_average_glucose_multi_period_thresholds_and_values(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            st = GlucoseStorage(str(tdp / "g.json"), str(tdp / "e.json"), str(tdp / "d.db"))
            now_ep = int(time.time())

            short_rows = []
            for i in range(60):
                ep = now_ep - i * 300
                dt = datetime.fromtimestamp(ep)
                short_rows.append(
                    {
                        "date": dt.strftime("%Y-%m-%d"),
                        "timestamp": dt.isoformat(timespec="seconds"),
                        "epoch": ep,
                        "value": 120,
                        "mmol_l": 6.7,
                        "trend": 4,
                        "trend_description": "steady",
                        "trend_arrow": "→",
                        "source": "share",
                    }
                )
            st.upsert_readings(short_rows)
            stats_short = st.get_average_glucose_stats(now_epoch=now_ep)
            self.assertEqual(len(stats_short), 5)
            for item in stats_short:
                self.assertFalse(item["sufficient"])
                self.assertIsNone(item["avg_mgdl"])

            ten_day_rows = []
            for i in range(10 * 96):
                ep = now_ep - i * 900
                dt = datetime.fromtimestamp(ep)
                val = 110
                if i % 4 == 0:
                    val = 150
                ten_day_rows.append(
                    {
                        "date": dt.strftime("%Y-%m-%d"),
                        "timestamp": dt.isoformat(timespec="seconds"),
                        "epoch": ep,
                        "value": val,
                        "mmol_l": round(val / 18.0182, 1),
                        "trend": 4,
                        "trend_description": "steady",
                        "trend_arrow": "→",
                        "source": "share",
                    }
                )
            st.upsert_readings(ten_day_rows)
            stats_10d = {item["key"]: item for item in st.get_average_glucose_stats(now_epoch=now_ep)}

            self.assertTrue(stats_10d["3d"]["sufficient"])
            self.assertAlmostEqual(stats_10d["3d"]["avg_mgdl"], 120.0, delta=1.5)
            self.assertEqual(stats_10d["3d"]["tir_pct"], 100.0)
            self.assertIsNone(stats_10d["3d"]["gmi_pct"])

            self.assertTrue(stats_10d["7d"]["sufficient"])
            self.assertAlmostEqual(stats_10d["7d"]["avg_mgdl"], 120.0, delta=1.5)

            self.assertFalse(stats_10d["30d"]["sufficient"])
            self.assertFalse(stats_10d["90d"]["sufficient"])
            self.assertFalse(stats_10d["365d"]["sufficient"])


if __name__ == "__main__":
    unittest.main()
