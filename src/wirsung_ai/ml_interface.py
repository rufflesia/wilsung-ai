import time
import uuid
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from wirsung_ai.storage import GlucoseStorage


@dataclass(frozen=True)
class GlucoseSample:
    epoch: int
    value: int
    mmol_l: float
    trend: int
    source: str


@dataclass(frozen=True)
class EventSample:
    id: str
    event_epoch: int
    event_type: str
    subtype: str
    value: float
    duration_min: float
    intensity: str
    status: str
    source: str


@dataclass(frozen=True)
class DailyContextSample:
    date_key: str
    sleep_hours: float
    sleep_quality: int
    stress_level: int


@dataclass(frozen=True)
class TimeWindowBatch:
    start_epoch: int
    end_epoch: int
    readings: Tuple[GlucoseSample, ...]
    events: Tuple[EventSample, ...]
    daily_context: Dict[str, DailyContextSample]


@dataclass(frozen=True)
class PredictionRecord:
    id: str
    created_epoch: int
    target_epoch: int
    horizon_min: int
    model_version: str
    p10: float
    p50: float
    p90: float
    hypo_prob: float
    quality_score: float
    actual_value: Optional[int] = None


@dataclass(frozen=True)
class DataQualitySummary:
    window_hours: int
    reading_count: int
    expected_readings: int
    completeness_ratio: float
    gap_count: int
    max_gap_minutes: float
    confirmed_events_count: int


class MLDataGateway:
    def __init__(self, storage: GlucoseStorage):
        self.storage = storage

    def fetch_window(
        self,
        hours: int = 24,
        end_epoch: Optional[int] = None,
        confirmed_only: bool = True,
        max_readings: int = 10_000,
        max_events: int = 5_000,
    ) -> TimeWindowBatch:
        if end_epoch is None:
            resolved_end = int(time.time())
        else:
            resolved_end = int(end_epoch)
        start_epoch = resolved_end - int(max(1, hours) * 3600)

        with self.storage._db_session() as conn:
            r_rows = conn.execute(
                '''
                SELECT epoch, value, mmol_l, trend, source
                FROM readings
                WHERE epoch >= ? AND epoch <= ?
                ORDER BY epoch ASC
                LIMIT ?
                ''',
                (start_epoch, resolved_end, int(max_readings)),
            ).fetchall()

            if confirmed_only:
                e_rows = conn.execute(
                    '''
                    SELECT id, event_epoch, event_type, subtype, value, duration_min, intensity, status, source
                    FROM events
                    WHERE status = 'CONFIRMED' AND event_epoch >= ? AND event_epoch <= ?
                    ORDER BY event_epoch ASC
                    LIMIT ?
                    ''',
                    (start_epoch, resolved_end, int(max_events)),
                ).fetchall()
            else:
                e_rows = conn.execute(
                    '''
                    SELECT id, event_epoch, event_type, subtype, value, duration_min, intensity, status, source
                    FROM events
                    WHERE status IN ('CONFIRMED', 'PLANNED', 'AWAITING_CONFIRMATION')
                      AND event_epoch >= ? AND event_epoch <= ?
                    ORDER BY event_epoch ASC
                    LIMIT ?
                    ''',
                    (start_epoch, resolved_end, int(max_events)),
                ).fetchall()

            c_rows = conn.execute(
                "SELECT date_key, sleep_hours, sleep_quality, stress_level FROM daily_context"
            ).fetchall()

        readings = tuple(
            GlucoseSample(
                epoch=int(r["epoch"]),
                value=int(r["value"]),
                mmol_l=float(r["mmol_l"]),
                trend=int(r["trend"]),
                source=str(r["source"]),
            )
            for r in r_rows
        )

        events = tuple(
            EventSample(
                id=str(e["id"]),
                event_epoch=int(e["event_epoch"]),
                event_type=str(e["event_type"]),
                subtype=str(e["subtype"]),
                value=float(e["value"]),
                duration_min=float(e["duration_min"]),
                intensity=str(e["intensity"]),
                status=str(e["status"]),
                source=str(e["source"]),
            )
            for e in e_rows
        )

        ctx_map: Dict[str, DailyContextSample] = {}
        for c in c_rows:
            dk = str(c["date_key"])
            ctx_map[dk] = DailyContextSample(
                date_key=dk,
                sleep_hours=float(c["sleep_hours"]),
                sleep_quality=int(c["sleep_quality"]),
                stress_level=int(c["stress_level"]),
            )

        return TimeWindowBatch(
            start_epoch=start_epoch,
            end_epoch=resolved_end,
            readings=readings,
            events=events,
            daily_context=ctx_map,
        )

    def fetch_confirmed_training_dataset(self, days: int = 90) -> TimeWindowBatch:
        hours = max(24, int(days) * 24)
        return self.fetch_window(
            hours=hours,
            confirmed_only=True,
            max_readings=120_000,
            max_events=25_000,
        )

    def record_prediction(
        self,
        horizon_min: int,
        model_version: str,
        p10: float,
        p50: float,
        p90: float,
        hypo_prob: float,
        quality_score: float = 1.0,
        created_epoch: Optional[int] = None,
    ) -> PredictionRecord:
        if created_epoch is None:
            now_ep = int(time.time())
        else:
            now_ep = int(created_epoch)
        target_ep = now_ep + int(horizon_min) * 60
        pred_id = uuid.uuid4().hex[:12]

        record = PredictionRecord(
            id=pred_id,
            created_epoch=now_ep,
            target_epoch=target_ep,
            horizon_min=int(horizon_min),
            model_version=str(model_version),
            p10=float(p10),
            p50=float(p50),
            p90=float(p90),
            hypo_prob=max(0.0, min(1.0, float(hypo_prob))),
            quality_score=max(0.0, min(1.0, float(quality_score))),
            actual_value=None,
        )

        with self.storage._db_session() as conn:
            conn.execute(
                '''
                INSERT INTO ml_predictions (
                    id, created_epoch, target_epoch, horizon_min, model_version,
                    p10, p50, p90, hypo_prob, quality_score, actual_value
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ''',
                (
                    record.id,
                    record.created_epoch,
                    record.target_epoch,
                    record.horizon_min,
                    record.model_version,
                    record.p10,
                    record.p50,
                    record.p90,
                    record.hypo_prob,
                    record.quality_score,
                    record.actual_value,
                ),
            )
        return record

    def backfill_actuals(self, tolerance_seconds: int = 300) -> int:
        updated = 0
        with self.storage._db_session() as conn:
            pending = conn.execute(
                "SELECT id, target_epoch FROM ml_predictions WHERE actual_value IS NULL LIMIT 500"
            ).fetchall()
            for row in pending:
                t_ep = int(row["target_epoch"])
                match = conn.execute(
                    '''
                    SELECT value FROM readings
                    WHERE epoch >= ? AND epoch <= ?
                    ORDER BY ABS(epoch - ?) ASC
                    LIMIT 1
                    ''',
                    (t_ep - tolerance_seconds, t_ep + tolerance_seconds, t_ep),
                ).fetchone()
                if match is not None:
                    conn.execute(
                        "UPDATE ml_predictions SET actual_value = ? WHERE id = ?",
                        (int(match["value"]), str(row["id"])),
                    )
                    updated += 1
        return updated

    def get_prediction_mae(self, model_version: Optional[str] = None, limit: int = 500) -> Optional[float]:
        with self.storage._db_session() as conn:
            if model_version is not None:
                rows = conn.execute(
                    '''
                    SELECT p50, actual_value FROM ml_predictions
                    WHERE actual_value IS NOT NULL AND model_version = ?
                    ORDER BY target_epoch DESC
                    LIMIT ?
                    ''',
                    (model_version, int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    '''
                    SELECT p50, actual_value FROM ml_predictions
                    WHERE actual_value IS NOT NULL
                    ORDER BY target_epoch DESC
                    LIMIT ?
                    ''',
                    (int(limit),),
                ).fetchall()
        if not rows:
            return None
        total_err = 0.0
        for r in rows:
            total_err += abs(float(r["actual_value"]) - float(r["p50"]))
        return round(total_err / len(rows), 2)

    def get_data_quality_summary(self, hours: int = 24) -> DataQualitySummary:
        batch = self.fetch_window(hours=hours, confirmed_only=True)
        expected = max(1, int(hours * 12))
        count = len(batch.readings)
        gap_count = 0
        max_gap = 0.0
        for idx in range(1, count):
            dt_min = (batch.readings[idx].epoch - batch.readings[idx - 1].epoch) / 60.0
            if dt_min > 12.0:
                gap_count += 1
            if dt_min > max_gap:
                max_gap = dt_min
        ratio = min(1.0, round(count / float(expected), 3))
        return DataQualitySummary(
            window_hours=int(hours),
            reading_count=count,
            expected_readings=expected,
            completeness_ratio=ratio,
            gap_count=gap_count,
            max_gap_minutes=round(max_gap, 1),
            confirmed_events_count=len(batch.events),
        )
