import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

from wirsung_ai.ml_interface import (
    FORECAST_PROTOCOL_VERSION,
    MLDataGateway,
    build_forecast_payload,
    parse_forecast_response,
)
from wirsung_ai.storage import GlucoseStorage


class TestStorageAndML(unittest.TestCase):
    def test_bulk_upsert_linear_performance(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            st = GlucoseStorage(str(tdp / "g.json"), str(tdp / "e.json"), str(tdp / "d.db"))
            now_ep = int(time.time())
            readings = []
            for i in range(2500):
                ep = now_ep - (2500 - i) * 300
                dt = datetime.fromtimestamp(ep)
                readings.append(
                    {
                        "date": dt.strftime("%Y-%m-%d"),
                        "timestamp": dt.isoformat(timespec="seconds"),
                        "epoch": ep,
                        "value": 95 + (i % 70),
                        "mmol_l": 6.2,
                        "trend": 4,
                        "trend_description": "steady",
                        "trend_arrow": "→",
                        "source": "share",
                    }
                )

            t0 = time.monotonic()
            added = st.upsert_readings(readings)
            elapsed = time.monotonic() - t0
            self.assertEqual(added, 2500)
            self.assertLess(elapsed, 2.5)

            added_dup = st.upsert_readings(readings)
            self.assertEqual(added_dup, 0)

    def test_bgm_cannot_be_planned_and_retroactive_limit(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            st = GlucoseStorage(str(tdp / "g.json"), str(tdp / "e.json"), str(tdp / "d.db"))

            with self.assertRaises(ValueError):
                st.add_manual_event("bgm", 115.0, subtype="fingerstick", unit="mg/dL", offset_hours=2.0)

            with self.assertRaises(ValueError):
                st.add_manual_event("carb", 40.0, offset_hours=-25.0)

            with self.assertRaises(ValueError):
                st.add_manual_event("insulin", 500.0, offset_hours=0.0)

            ok_bgm = st.add_manual_event("bgm", 115.0, subtype="fingerstick", unit="mg/dL", offset_hours=-1.0)
            self.assertEqual(ok_bgm["status"], "CONFIRMED")

    def test_ml_gateway_excludes_unconfirmed_plans_and_backfills_predictions(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            st = GlucoseStorage(str(tdp / "g.json"), str(tdp / "e.json"), str(tdp / "d.db"))
            gw = MLDataGateway(st)

            now_ep = int(time.time())
            readings = []
            for i in range(12):
                ep = now_ep - (11 - i) * 300
                dt = datetime.fromtimestamp(ep)
                readings.append(
                    {
                        "date": dt.strftime("%Y-%m-%d"),
                        "timestamp": dt.isoformat(timespec="seconds"),
                        "epoch": ep,
                        "value": 110 + i * 2,
                        "mmol_l": round((110 + i * 2) / 18.0182, 1),
                        "trend": 4,
                        "trend_description": "steady",
                        "trend_arrow": "→",
                        "source": "share",
                    }
                )
            st.upsert_readings(readings)

            st.add_manual_event("carb", 45.0, subtype="medium", unit="g", offset_hours=-0.5)
            planned = st.add_manual_event("exercise", 30.0, subtype="cardio", unit="min", offset_hours=1.5)
            self.assertEqual(planned["status"], "PLANNED")
            st.set_daily_context(sleep_hours=7.0, sleep_quality=4, stress_level=2)

            train_batch = gw.fetch_confirmed_training_dataset(days=7)
            self.assertEqual(len(train_batch.readings), 12)
            self.assertEqual(len(train_batch.events), 1)
            self.assertEqual(train_batch.events[0].event_type, "carb")
            self.assertGreaterEqual(len(train_batch.daily_context), 1)

            pred = gw.record_prediction(
                horizon_min=30,
                model_version="m1_test_v1",
                p10=118.0,
                p50=128.0,
                p90=140.0,
                hypo_prob=0.05,
                quality_score=0.95,
                created_epoch=now_ep - 1800,
            )
            self.assertEqual(pred.horizon_min, 30)

            filled = gw.backfill_actuals(tolerance_seconds=300)
            self.assertEqual(filled, 1)
            mae = gw.get_prediction_mae(model_version="m1_test_v1")
            self.assertIsNotNone(mae)
            self.assertAlmostEqual(mae, 4.0, places=1)

            summary = gw.get_data_quality_summary(hours=2)
            self.assertEqual(summary.reading_count, 12)
            self.assertEqual(summary.gap_count, 0)
            self.assertEqual(summary.confirmed_events_count, 1)

    def test_clarity_csv_bounds_and_deduplication(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            st = GlucoseStorage(str(tdp / "g.json"), str(tdp / "e.json"), str(tdp / "d.db"))
            csv_file = tdp / "clarity.csv"
            now_str = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
            csv_lines = [
                "Index,Timestamp (YYYY-MM-DDThh:mm:ss),Event Type,Event Subtype,Glucose Value (mg/dL),Insulin Value (u),Carb Value (grams),Duration (hh:mm:ss)",
                f"1,{now_str},EGV,,124,,,",
                f"2,{now_str},EGV,,9999,,,",
                f"3,{now_str},Carbs,,,,55,",
                f"4,{now_str},Carbs,,,,9999,",
                f"5,{now_str},Insulin,Fast-Acting,,5.0,,",
            ]
            csv_file.write_text("\n".join(csv_lines) + "\n", encoding="utf-8")
            stats = st.import_clarity_csv(csv_file)
            self.assertEqual(stats["readings_added"], 1)
            self.assertEqual(stats["events_added"], 2)

            stats_dup = st.import_clarity_csv(csv_file)
            self.assertEqual(stats_dup["readings_added"], 0)
            self.assertEqual(stats_dup["events_added"], 0)



    def test_open_client_remote_forecast_protocol_roundtrip(self) -> None:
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
                        "epoch": now_ep,
                        "value": 118,
                        "mmol_l": 6.5,
                        "trend": 4,
                        "trend_description": "steady",
                        "trend_arrow": "→",
                        "source": "share",
                    }
                ]
            )
            st.add_manual_event("carb", 35.0, subtype="medium", unit="g", note="private_note_must_not_leave")
            st.add_manual_event("exercise", 30.0, subtype="cardio", unit="min", offset_hours=1.5)

            batch = gw.fetch_window(hours=6, confirmed_only=False)
            payload = build_forecast_payload(batch, horizons_min=(15, 30, 60))
            self.assertEqual(payload["protocol_version"], FORECAST_PROTOCOL_VERSION)
            self.assertEqual(payload["horizons_min"], [15, 30, 60])
            self.assertEqual(len(payload["readings"]), 1)
            self.assertEqual(len(payload["events"]), 1)
            self.assertNotIn("note", payload["events"][0])

            parsed = parse_forecast_response(
                {
                    "model_version": "remote_v1",
                    "predictions": [
                        {"horizon_min": 30, "p10": 105.0, "p50": 118.0, "p90": 132.0, "hypo_prob": 0.04},
                        {"horizon_min": 30, "p10": 150.0, "p50": 110.0, "p90": 130.0},
                        {"horizon_min": 999, "p10": 100.0, "p50": 110.0, "p90": 120.0},
                    ],
                },
                created_epoch=now_ep,
            )
            self.assertEqual(len(parsed), 1)
            self.assertEqual(parsed[0].model_version, "remote_v1")
            self.assertEqual(parsed[0].p50, 118.0)
            self.assertEqual(parsed[0].target_epoch, now_ep + 1800)


if __name__ == "__main__":
    unittest.main()
