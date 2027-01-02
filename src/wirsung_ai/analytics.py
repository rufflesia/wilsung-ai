from typing import Any, Dict, List, Optional, Tuple


DEXCOM_SHARE_MAX_MINUTES = 1440
DEXCOM_SHARE_MAX_COUNT = 288

UNIT_MGDL = "mg/dL"
UNIT_MMOL = "mmol/L"
VALID_UNITS = (UNIT_MGDL, UNIT_MMOL)
MGDL_PER_MMOL = 18.0182

AVERAGE_PERIOD_SPECS: Tuple[Dict[str, Any], ...] = (
    {"key": "3d", "days": 3, "min_span_hours": 36.0, "min_readings": 120},
    {"key": "7d", "days": 7, "min_span_hours": 96.0, "min_readings": 400},
    {"key": "30d", "days": 30, "min_span_hours": 336.0, "min_readings": 1500},
    {"key": "90d", "days": 90, "min_span_hours": 1080.0, "min_readings": 4500},
    {"key": "365d", "days": 365, "min_span_hours": 4320.0, "min_readings": 18000},
)


def normalize_glucose_unit(unit: Optional[str]) -> str:
    if unit is None:
        return UNIT_MGDL
    clean = str(unit).strip().lower()
    if clean in ("mmol", "mmol/l", "mmol_l"):
        return UNIT_MMOL
    return UNIT_MGDL


def mgdl_to_mmol(mgdl: float) -> float:
    return round(float(mgdl) / MGDL_PER_MMOL, 1)


def mmol_to_mgdl(mmol: float) -> int:
    return int(round(float(mmol) * MGDL_PER_MMOL))


def format_glucose_value(
    mgdl: Optional[float],
    unit: str = UNIT_MGDL,
    precision_mgdl: int = 0,
) -> str:
    if mgdl is None:
        return "---"
    resolved = normalize_glucose_unit(unit)
    if resolved == UNIT_MMOL:
        return f"{mgdl_to_mmol(float(mgdl)):.1f}"
    if precision_mgdl > 0:
        return f"{round(float(mgdl), precision_mgdl):.{precision_mgdl}f}"
    return str(int(round(float(mgdl))))


def format_glucose_delta(delta_mgdl: float, unit: str = UNIT_MGDL) -> str:
    resolved = normalize_glucose_unit(unit)
    if resolved == UNIT_MMOL:
        val = round(float(delta_mgdl) / MGDL_PER_MMOL, 1)
        if abs(val) < 0.05:
            return "0.0"
        sign = ""
        if val > 0.0:
            sign = "+"
        return f"{sign}{val:.1f}"
    val_i = int(round(float(delta_mgdl)))
    sign = ""
    if val_i > 0:
        sign = "+"
    return f"{sign}{val_i}"


def clamp_pan_offset_seconds(
    offset_sec: int,
    window_hours: int,
    now_epoch: int,
    oldest_epoch: Optional[int],
) -> int:
    off = int(offset_sec)
    if off >= 0:
        return 0
    if oldest_epoch is None:
        return 0
    min_end_epoch = int(oldest_epoch) + 900
    min_offset = min_end_epoch - int(now_epoch)
    if min_offset > 0:
        min_offset = 0
    max_lookback = -365 * 86400
    if min_offset < max_lookback:
        min_offset = max_lookback
    if off < min_offset:
        return int(min_offset)
    return off


def compute_share_pull_params(
    latest_epoch: Optional[int],
    now_epoch: int,
    backfill_done: bool,
    max_backfill_minutes: int = DEXCOM_SHARE_MAX_MINUTES,
    internal_gap_minutes: int = 0,
) -> Tuple[int, int]:
    cap_min = max(30, min(DEXCOM_SHARE_MAX_MINUTES, int(max_backfill_minutes)))
    if not backfill_done or latest_epoch is None:
        minutes = cap_min
        max_count = min(DEXCOM_SHARE_MAX_COUNT, max(12, minutes // 5))
        return minutes, max_count

    gap_min = max(0, int((int(now_epoch) - int(latest_epoch)) // 60))
    effective_gap = max(gap_min, int(internal_gap_minutes))
    if effective_gap > 20:
        minutes = min(cap_min, effective_gap + 20)
        max_count = min(DEXCOM_SHARE_MAX_COUNT, max(6, (minutes + 4) // 5 + 2))
        return minutes, max_count

    return 30, 6


def evaluate_period_stats(
    spec: Dict[str, Any],
    count: int,
    avg_val: Optional[float],
    min_epoch: Optional[int],
    max_epoch: Optional[int],
    in_range_count: int,
) -> Dict[str, Any]:
    min_span_h = float(spec["min_span_hours"])
    min_readings = int(spec["min_readings"])
    days = int(spec["days"])

    span_hours = 0.0
    if count >= 2 and min_epoch is not None and max_epoch is not None and max_epoch >= min_epoch:
        span_hours = float(max_epoch - min_epoch) / 3600.0

    sufficient = bool(
        count >= min_readings
        and span_hours >= min_span_h
        and avg_val is not None
    )

    if sufficient and avg_val is not None:
        avg_f = round(float(avg_val), 1)
        avg_i = int(round(float(avg_val)))
        tir = round((float(in_range_count) / float(count)) * 100.0, 1)
        gmi: Optional[float] = None
        if days >= 14:
            gmi = round(3.31 + 0.02392 * float(avg_val), 1)
        progress = 100
    else:
        avg_f = None
        avg_i = None
        tir = None
        gmi = None
        r_ratio = min(1.0, float(count) / float(max(1, min_readings)))
        s_ratio = min(1.0, span_hours / max(1.0, min_span_h))
        progress = min(99, int(round(min(r_ratio, s_ratio) * 100.0)))

    return {
        "key": str(spec["key"]),
        "days": days,
        "sufficient": sufficient,
        "avg_mgdl": avg_f,
        "avg_int": avg_i,
        "tir_pct": tir,
        "gmi_pct": gmi,
        "count": int(count),
        "span_hours": round(span_hours, 1),
        "min_span_days": round(min_span_h / 24.0, 1),
        "have_days": round(span_hours / 24.0, 1),
        "progress_pct": progress,
    }


def bar_bucket_seconds_for_hours(hours: int) -> int:
    if hours <= 3:
        return 300
    if hours <= 6:
        return 900
    if hours <= 12:
        return 1800
    return 3600


def aggregate_bar_buckets(
    readings: List[Dict[str, Any]],
    start_ts: float,
    end_ts: float,
    hours: int,
) -> List[Dict[str, Any]]:
    if not readings:
        return []
    bucket_sec = bar_bucket_seconds_for_hours(hours)
    if bucket_sec <= 300:
        out_single: List[Dict[str, Any]] = []
        for r in readings:
            ep = int(r["epoch"])
            val = float(r["value"])
            out_single.append(
                {
                    "center_epoch": float(ep),
                    "start_epoch": ep,
                    "end_epoch": ep,
                    "avg_value": val,
                    "min_value": val,
                    "max_value": val,
                    "count": 1,
                }
            )
        return out_single

    buckets: Dict[int, List[Tuple[int, float]]] = {}
    for r in readings:
        ep = int(r["epoch"])
        if ep < int(start_ts) - bucket_sec or ep > int(end_ts) + bucket_sec:
            continue
        idx = ep // bucket_sec
        buckets.setdefault(idx, []).append((ep, float(r["value"])))

    result: List[Dict[str, Any]] = []
    for idx in sorted(buckets.keys()):
        items = buckets[idx]
        vals = [v for _, v in items]
        b_start = idx * bucket_sec
        b_end = b_start + bucket_sec
        center = float(b_start) + float(bucket_sec) / 2.0
        center = max(start_ts, min(end_ts, center))
        result.append(
            {
                "center_epoch": center,
                "start_epoch": b_start,
                "end_epoch": b_end,
                "avg_value": round(sum(vals) / float(len(vals)), 1),
                "min_value": min(vals),
                "max_value": max(vals),
                "count": len(vals),
            }
        )
    return result
