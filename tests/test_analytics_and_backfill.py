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
    UNIT_MGDL,
    UNIT_MMOL,
    clamp_pan_offset_seconds,
    format_glucose_delta,
    format_glucose_value,
    mgdl_to_mmol,
    mmol_to_mgdl,
    normalize_glucose_unit,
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
        for phase_sec in (0, 900, 1560, 1740):
            now_ep = 1_750_000_200 + phase_sec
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
            self.assertGreater(b_12h[1]["count"], 1)
            self.assertEqual(sum(b["count"] for b in b_12h), 144)

            b_24h = aggregate_bar_buckets(readings_24h, float(now_ep - 86400), float(now_ep), 24)
            self.assertLessEqual(len(b_24h), 26)
            self.assertGreaterEqual(len(b_24h), 22)
            self.assertGreater(b_24h[1]["count"], 1)
            self.assertEqual(sum(b["count"] for b in b_24h), 288)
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



    def test_glucose_unit_conversion_and_formatting(self) -> None:
        self.assertEqual(normalize_glucose_unit("mmol/L"), UNIT_MMOL)
        self.assertEqual(normalize_glucose_unit("MMOL"), UNIT_MMOL)
        self.assertEqual(normalize_glucose_unit("mg/dL"), UNIT_MGDL)
        self.assertEqual(normalize_glucose_unit(None), UNIT_MGDL)

        self.assertAlmostEqual(mgdl_to_mmol(180.0), 10.0, places=1)
        self.assertAlmostEqual(mgdl_to_mmol(70.0), 3.9, places=1)
        self.assertEqual(mmol_to_mgdl(10.0), 180)
        self.assertEqual(mmol_to_mgdl(6.5), 117)

        self.assertEqual(format_glucose_value(118, UNIT_MGDL), "118")
        self.assertEqual(format_glucose_value(118, UNIT_MMOL), "6.5")
        self.assertEqual(format_glucose_value(None, UNIT_MMOL), "---")

        self.assertEqual(format_glucose_delta(9, UNIT_MGDL), "+9")
        self.assertEqual(format_glucose_delta(-9, UNIT_MGDL), "-9")
        self.assertEqual(format_glucose_delta(9, UNIT_MMOL), "+0.5")
        self.assertEqual(format_glucose_delta(-9, UNIT_MMOL), "-0.5")
        self.assertEqual(format_glucose_delta(0, UNIT_MMOL), "0.0")

    def test_event_delete_restore_undo_and_recent_manual_logs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            st = GlucoseStorage(str(tdp / "g.json"), str(tdp / "e.json"), str(tdp / "d.db"))
            ev = st.add_manual_event("carb", 45.0, subtype="medium", unit="g", note="Lunch undo test")
            eid = str(ev["id"])

            recent_before = st.get_recent_manual_events(hours=24, limit=6)
            self.assertEqual(len(recent_before), 1)
            self.assertEqual(recent_before[0]["id"], eid)

            deleted = st.delete_event(eid)
            self.assertIsNotNone(deleted)
            self.assertEqual(deleted["note"], "Lunch undo test")
            self.assertEqual(len(st.get_recent_manual_events(hours=24, limit=6)), 0)

            restored_ok = st.restore_event(deleted)
            self.assertTrue(restored_ok)
            recent_after = st.get_recent_manual_events(hours=24, limit=6)
            self.assertEqual(len(recent_after), 1)
            self.assertEqual(recent_after[0]["id"], eid)
            self.assertEqual(recent_after[0]["note"], "Lunch undo test")

    def test_historical_chart_range_queries_and_pan_clamping(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            st = GlucoseStorage(str(tdp / "g.json"), str(tdp / "e.json"), str(tdp / "d.db"))
            now_ep = int(time.time())
            rows = []
            for h_ago in range(72, 0, -1):
                ep = now_ep - h_ago * 3600
                dt = datetime.fromtimestamp(ep)
                rows.append(
                    {
                        "date": dt.strftime("%Y-%m-%d"),
                        "timestamp": dt.isoformat(timespec="seconds"),
                        "epoch": ep,
                        "value": 100 + (h_ago % 40),
                        "mmol_l": 6.1,
                        "trend": 4,
                        "trend_description": "steady",
                        "trend_arrow": "→",
                        "source": "share",
                    }
                )
            st.upsert_readings(rows)

            oldest = st.get_oldest_reading_epoch()
            self.assertEqual(oldest, now_ep - 72 * 3600)

            self.assertEqual(clamp_pan_offset_seconds(1200, 3, now_ep, oldest), 0)
            self.assertEqual(clamp_pan_offset_seconds(-3600, 3, now_ep, oldest), -3600)
            far_clamped = clamp_pan_offset_seconds(-1000 * 3600, 3, now_ep, oldest)
            self.assertGreaterEqual(far_clamped, -72 * 3600)
            self.assertLess(far_clamped, -70 * 3600)

            window_end = now_ep - 48 * 3600
            window_start = window_end - 6 * 3600
            sliced = st.get_readings_range(window_start, window_end)
            self.assertGreaterEqual(len(sliced), 6)
            for item in sliced:
                self.assertGreaterEqual(int(item["epoch"]), window_start)
                self.assertLessEqual(int(item["epoch"]), window_end)


if __name__ == "__main__":
    unittest.main()
