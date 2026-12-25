import csv
import json
import logging
import os
import shutil
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

RETROACTIVE_LIMIT_HOURS = 24
PLAN_TIMEOUT_HOURS = 3


class AtomicJsonStore:
    def __init__(self, file_path: Path, retention_days: int = 365):
        self.file_path = Path(file_path)
        self.backup_path = Path(f"{file_path}.bak")
        self.retention_days = retention_days
        self._lock = threading.RLock()
        self._data: Dict[str, List[Dict[str, Any]]] = {}
        self._load_initial()

    @staticmethod
    def _validate_structure(payload: Any) -> bool:
        if not isinstance(payload, dict):
            return False
        for date_key, entries in payload.items():
            if not isinstance(date_key, str) or not isinstance(entries, list):
                return False
        return True

    def _read_json_file(self, path: Path) -> Optional[Dict[str, List[Dict[str, Any]]]]:
        if not path.exists() or path.stat().st_size == 0:
            return None
        try:
            with path.open("r", encoding="utf-8") as f:
                loaded = json.load(f)
            if self._validate_structure(loaded):
                return loaded
            return None
        except (json.JSONDecodeError, OSError):
            return None

    def _quarantine_corrupted_file(self) -> None:
        if not self.file_path.exists():
            return
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        quarantine_name = f"{self.file_path.stem}.corrupted_{stamp}{self.file_path.suffix}"
        quarantine_path = self.file_path.with_name(quarantine_name)
        try:
            shutil.copy2(self.file_path, quarantine_path)
        except OSError:
            pass

    def _load_initial(self) -> None:
        with self._lock:
            if not self.file_path.exists():
                backup_data = self._read_json_file(self.backup_path)
                if backup_data is not None:
                    self._data = backup_data
                    self._prune_old_entries()
                    self._save_locked(create_backup=False)
                else:
                    self._data = {}
                return

            loaded = self._read_json_file(self.file_path)
            if loaded is not None:
                self._data = loaded
                if self._prune_old_entries():
                    self._save_locked()
                return

            self._quarantine_corrupted_file()
            backup_data = self._read_json_file(self.backup_path)
            if backup_data is not None:
                self._data = backup_data
                self._prune_old_entries()
                self._save_locked(create_backup=False)
            else:
                self._data = {}

    def _prune_old_entries(self) -> bool:
        cutoff_date = datetime.now().date() - timedelta(days=self.retention_days)
        removed_any = False
        for date_key in list(self._data.keys()):
            try:
                key_date = datetime.strptime(date_key, "%Y-%m-%d").date()
            except ValueError:
                continue
            if key_date < cutoff_date:
                del self._data[date_key]
                removed_any = True
        return removed_any

    @staticmethod
    def _atomic_replace(src: Path, dst: Path, retries: int = 3) -> None:
        for attempt in range(retries):
            try:
                os.replace(src, dst)
                return
            except PermissionError:
                if attempt == retries - 1:
                    raise
                time.sleep(0.1)

    def _save_locked(self, create_backup: bool = True) -> None:
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        sorted_data = dict(sorted(self._data.items()))
        serialized = json.dumps(sorted_data, ensure_ascii=False, indent=2)

        if create_backup and self.file_path.exists():
            bak_tmp = self.backup_path.with_suffix(".bak.tmp")
            try:
                shutil.copy2(self.file_path, bak_tmp)
                self._atomic_replace(bak_tmp, self.backup_path)
            except OSError:
                if bak_tmp.exists():
                    bak_tmp.unlink(missing_ok=True)

        tmp_path = self.file_path.with_suffix(".json.tmp")
        try:
            with tmp_path.open("w", encoding="utf-8") as f:
                f.write(serialized)
                f.flush()
                os.fsync(f.fileno())
            self._atomic_replace(tmp_path, self.file_path)
        except Exception:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            raise


class GlucoseStorage(AtomicJsonStore):
    def __init__(
        self,
        file_path: str = "glucose_history.json",
        events_file_path: str = "events_history.json",
        db_file_path: str = "glucose_monitor.db",
        retention_days: int = 365,
    ):
        super().__init__(Path(file_path), retention_days=retention_days)
        self.events_store = AtomicJsonStore(Path(events_file_path), retention_days=retention_days)
        self.db_path = Path(db_file_path)
        self._init_sqlite()
        self._hydrate_sqlite_from_json()

    def _connect_db(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_sqlite(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect_db() as conn:
            conn.executescript(
                '''
                CREATE TABLE IF NOT EXISTS readings (
                    epoch INTEGER PRIMARY KEY,
                    date_key TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    value INTEGER NOT NULL,
                    mmol_l REAL DEFAULT 0,
                    trend INTEGER DEFAULT 0,
                    trend_description TEXT DEFAULT '',
                    trend_arrow TEXT DEFAULT '',
                    source TEXT DEFAULT 'share'
                );

                CREATE TABLE IF NOT EXISTS events (
                    id TEXT PRIMARY KEY,
                    external_id TEXT DEFAULT '',
                    event_type TEXT NOT NULL,
                    subtype TEXT DEFAULT '',
                    value REAL NOT NULL,
                    unit TEXT DEFAULT '',
                    duration_min REAL DEFAULT 0,
                    intensity TEXT DEFAULT 'medium',
                    event_epoch INTEGER NOT NULL,
                    created_epoch INTEGER NOT NULL,
                    updated_epoch INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    confirm_deadline_epoch INTEGER,
                    source TEXT NOT NULL,
                    note TEXT DEFAULT ''
                );

                CREATE INDEX IF NOT EXISTS idx_events_epoch ON events(event_epoch);
                CREATE INDEX IF NOT EXISTS idx_events_external ON events(source, external_id);
                '''
            )

    def _hydrate_sqlite_from_json(self) -> None:
        with self._lock:
            rows: List[Tuple[Any, ...]] = []
            for date_key, entries in self._data.items():
                for entry in entries:
                    ep = entry.get("epoch")
                    val = entry.get("value")
                    if ep is None or val is None:
                        continue
                    rows.append(
                        (
                            int(ep),
                            date_key,
                            str(entry.get("timestamp", "")),
                            int(val),
                            float(entry.get("mmol_l", round(int(val) / 18.0182, 1))),
                            int(entry.get("trend", 0)),
                            str(entry.get("trend_description", "")),
                            str(entry.get("trend_arrow", "")),
                            str(entry.get("source", "share")),
                        )
                    )
            if rows:
                with self._connect_db() as conn:
                    conn.executemany(
                        '''
                        INSERT OR IGNORE INTO readings (
                            epoch, date_key, timestamp, value, mmol_l, trend,
                            trend_description, trend_arrow, source
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ''',
                        rows,
                    )

    def upsert_readings(self, readings: List[Dict[str, Any]]) -> int:
        if not readings:
            return 0

        with self._lock:
            added_count = 0
            cutoff_date = datetime.now().date() - timedelta(days=self.retention_days)
            touched_dates = set()
            sql_rows: List[Tuple[Any, ...]] = []

            for item in readings:
                date_key = item.get("date")
                epoch = item.get("epoch")
                if not date_key or epoch is None:
                    continue
                try:
                    item_date = datetime.strptime(date_key, "%Y-%m-%d").date()
                except ValueError:
                    continue
                if item_date < cutoff_date:
                    continue

                day_list = self._data.setdefault(date_key, [])
                existing_epochs = set()
                for entry in day_list:
                    existing_epochs.add(entry.get("epoch"))

                if epoch not in existing_epochs:
                    entry = {}
                    for k, v in item.items():
                        if k != "date":
                            entry[k] = v
                    day_list.append(entry)
                    touched_dates.add(date_key)
                    added_count += 1
                    sql_rows.append(
                        (
                            int(epoch),
                            date_key,
                            str(entry.get("timestamp", "")),
                            int(entry.get("value", 0)),
                            float(entry.get("mmol_l", 0.0)),
                            int(entry.get("trend", 0)),
                            str(entry.get("trend_description", "")),
                            str(entry.get("trend_arrow", "")),
                            str(entry.get("source", "share")),
                        )
                    )

            for date_key in touched_dates:
                self._data[date_key].sort(key=lambda x: x.get("epoch", 0))

            pruned = self._prune_old_entries()

            if added_count > 0 or pruned or not self.file_path.exists():
                self._save_locked()

            if sql_rows:
                with self._connect_db() as conn:
                    conn.executemany(
                        '''
                        INSERT OR IGNORE INTO readings (
                            epoch, date_key, timestamp, value, mmol_l, trend,
                            trend_description, trend_arrow, source
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ''',
                        sql_rows,
                    )

            return added_count

    def get_latest(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            for date_key in sorted(self._data.keys(), reverse=True):
                entries = self._data[date_key]
                if entries:
                    latest = dict(entries[-1])
                    latest["date"] = date_key
                    return latest
            return None

    def get_recent_readings(self, hours: int = 24) -> List[Dict[str, Any]]:
        with self._lock:
            cutoff_epoch = int((datetime.now() - timedelta(hours=hours)).timestamp())
            days_to_check = (hours // 24) + 2
            min_date_str = (datetime.now().date() - timedelta(days=days_to_check)).strftime("%Y-%m-%d")

            results: List[Dict[str, Any]] = []
            for date_key in sorted(self._data.keys()):
                if date_key < min_date_str:
                    continue
                for entry in self._data[date_key]:
                    if entry.get("epoch", 0) >= cutoff_epoch:
                        item = dict(entry)
                        item["date"] = date_key
                        results.append(item)

            results.sort(key=lambda x: x.get("epoch", 0))
            return results

    def _sync_events_json(self) -> None:
        with self.events_store._lock:
            with self._connect_db() as conn:
                rows = conn.execute("SELECT * FROM events ORDER BY event_epoch ASC").fetchall()
            grouped: Dict[str, List[Dict[str, Any]]] = {}
            for r in rows:
                item = dict(r)
                date_key = datetime.fromtimestamp(int(item["event_epoch"])).strftime("%Y-%m-%d")
                grouped.setdefault(date_key, []).append(item)
            self.events_store._data = grouped
            self.events_store._prune_old_entries()
            self.events_store._save_locked()

    def refresh_plan_statuses(self, now_epoch: Optional[int] = None) -> Dict[str, int]:
        if now_epoch is None:
            now_epoch = int(time.time())
        with self._lock:
            with self._connect_db() as conn:
                cur_await = conn.execute(
                    '''
                    UPDATE events
                    SET status = 'AWAITING_CONFIRMATION', updated_epoch = ?
                    WHERE status = 'PLANNED'
                      AND event_epoch <= ?
                      AND (confirm_deadline_epoch IS NULL OR confirm_deadline_epoch > ?)
                    ''',
                    (now_epoch, now_epoch, now_epoch),
                )
                cur_exp = conn.execute(
                    '''
                    UPDATE events
                    SET status = 'EXPIRED', updated_epoch = ?
                    WHERE status IN ('PLANNED', 'AWAITING_CONFIRMATION')
                      AND confirm_deadline_epoch IS NOT NULL
                      AND confirm_deadline_epoch <= ?
                    ''',
                    (now_epoch, now_epoch),
                )
                changed = int(cur_await.rowcount) + int(cur_exp.rowcount)
            if changed > 0:
                self._sync_events_json()
            return {"awaiting": int(cur_await.rowcount), "expired": int(cur_exp.rowcount)}

    def add_manual_event(
        self,
        event_type: str,
        value: float,
        subtype: str = "",
        unit: str = "",
        duration_min: float = 0.0,
        intensity: str = "medium",
        offset_hours: float = 0.0,
        timeout_hours: float = PLAN_TIMEOUT_HOURS,
        note: str = "",
    ) -> Dict[str, Any]:
        now_epoch = int(time.time())
        target_epoch = int(now_epoch + offset_hours * 3600)

        if offset_hours < -RETROACTIVE_LIMIT_HOURS:
            raise ValueError(f"Retroactive limit is {RETROACTIVE_LIMIT_HOURS}h.")

        if target_epoch > now_epoch + 60:
            status = "PLANNED"
            deadline: Optional[int] = int(target_epoch + timeout_hours * 3600)
        else:
            status = "CONFIRMED"
            deadline = None

        ev_id = uuid.uuid4().hex[:10]
        record = {
            "id": ev_id,
            "external_id": "",
            "event_type": event_type,
            "subtype": subtype,
            "value": float(value),
            "unit": unit,
            "duration_min": float(duration_min),
            "intensity": intensity,
            "event_epoch": target_epoch,
            "created_epoch": now_epoch,
            "updated_epoch": now_epoch,
            "status": status,
            "confirm_deadline_epoch": deadline,
            "source": "manual",
            "note": note,
        }

        with self._lock:
            with self._connect_db() as conn:
                conn.execute(
                    '''
                    INSERT INTO events (
                        id, external_id, event_type, subtype, value, unit,
                        duration_min, intensity, event_epoch, created_epoch,
                        updated_epoch, status, confirm_deadline_epoch, source, note
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ''',
                    (
                        record["id"],
                        record["external_id"],
                        record["event_type"],
                        record["subtype"],
                        record["value"],
                        record["unit"],
                        record["duration_min"],
                        record["intensity"],
                        record["event_epoch"],
                        record["created_epoch"],
                        record["updated_epoch"],
                        record["status"],
                        record["confirm_deadline_epoch"],
                        record["source"],
                        record["note"],
                    ),
                )
            self._sync_events_json()

        return record

    def upsert_api_events(self, api_events: List[Dict[str, Any]]) -> int:
        if not api_events:
            return 0
        now_epoch = int(time.time())
        added = 0

        with self._lock:
            with self._connect_db() as conn:
                for ev in api_events:
                    ext_id = str(ev.get("external_id", "")).strip()
                    source = str(ev.get("source", "dexcom_v3"))
                    ev_epoch = int(ev.get("event_epoch", 0))
                    if ev_epoch <= 0:
                        continue

                    if ext_id:
                        existing = conn.execute(
                            "SELECT id FROM events WHERE source = ? AND external_id = ?",
                            (source, ext_id),
                        ).fetchone()
                    else:
                        existing = conn.execute(
                            "SELECT id FROM events WHERE source = ? AND event_type = ? AND event_epoch = ? AND value = ?",
                            (source, str(ev.get("event_type", "")), ev_epoch, float(ev.get("value", 0.0))),
                        ).fetchone()

                    if existing is not None:
                        continue

                    ev_id = f"ext_{uuid.uuid4().hex[:8]}"
                    conn.execute(
                        '''
                        INSERT INTO events (
                            id, external_id, event_type, subtype, value, unit,
                            duration_min, intensity, event_epoch, created_epoch,
                            updated_epoch, status, confirm_deadline_epoch, source, note
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ''',
                        (
                            ev_id,
                            ext_id,
                            str(ev.get("event_type", "health")),
                            str(ev.get("subtype", "")),
                            float(ev.get("value", 0.0)),
                            str(ev.get("unit", "")),
                            float(ev.get("duration_min", 0.0)),
                            str(ev.get("intensity", "medium")),
                            ev_epoch,
                            now_epoch,
                            now_epoch,
                            str(ev.get("status", "CONFIRMED")),
                            None,
                            source,
                            str(ev.get("note", "")),
                        ),
                    )
                    added += 1

            if added > 0:
                self._sync_events_json()
        return added

    @staticmethod
    def _parse_clarity_ts(raw_ts: str) -> Optional[datetime]:
        text = raw_ts.strip()
        if not text:
            return None
        try:
            return datetime.fromisoformat(text)
        except ValueError:
            pass
        for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%d.%m.%Y %H:%M:%S", "%m/%d/%Y %H:%M:%S"):
            try:
                return datetime.strptime(text, fmt)
            except ValueError:
                continue
        return None

    def import_clarity_csv(self, csv_path: Path) -> Dict[str, int]:
        path = Path(csv_path)
        if not path.exists():
            raise FileNotFoundError(str(path))

        readings: List[Dict[str, Any]] = []
        events: List[Dict[str, Any]] = []

        with path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                norm: Dict[str, str] = {}
                for k, v in row.items():
                    if k is None:
                        continue
                    if v is not None:
                        norm[k.strip().lower()] = str(v).strip()
                    else:
                        norm[k.strip().lower()] = ""

                ts_raw = ""
                for key in norm:
                    if "timestamp" in key or "zaman" in key:
                        if norm[key]:
                            ts_raw = norm[key]
                            break
                dt = self._parse_clarity_ts(ts_raw)
                if dt is None:
                    continue
                ep = int(dt.timestamp())

                ev_type = ""
                for key in norm:
                    if "event type" in key or "olay türü" in key:
                        ev_type = norm[key].lower()
                        break

                subtype = ""
                for key in norm:
                    if "event subtype" in key or "alt tür" in key:
                        subtype = norm[key].lower()
                        break

                if "egv" in ev_type or "glikoz" in ev_type:
                    g_raw = ""
                    for key in norm:
                        if "glucose" in key or "glikoz değeri" in key:
                            g_raw = norm[key]
                            break
                    g_low = g_raw.lower()
                    g_val: Optional[int] = None
                    if g_low == "low" or g_low == "düşük":
                        g_val = 39
                    elif g_low == "high" or g_low == "yüksek":
                        g_val = 401
                    elif g_raw:
                        try:
                            g_val = int(round(float(g_raw.replace(",", "."))))
                        except ValueError:
                            g_val = None
                    if g_val is not None:
                        readings.append(
                            {
                                "date": dt.strftime("%Y-%m-%d"),
                                "timestamp": dt.isoformat(timespec="seconds"),
                                "epoch": ep,
                                "value": g_val,
                                "mmol_l": round(g_val / 18.0182, 1),
                                "trend": 0,
                                "trend_description": "",
                                "trend_arrow": "",
                                "source": "clarity_csv",
                            }
                        )
                elif "carb" in ev_type or "karbonhidrat" in ev_type:
                    c_raw = ""
                    for key in norm:
                        if ("carb" in key or "karbonhidrat" in key) and norm[key]:
                            c_raw = norm[key]
                            break
                    try:
                        grams = float(c_raw.replace(",", "."))
                    except ValueError:
                        grams = 0.0
                    if grams > 0:
                        events.append(
                            {
                                "external_id": f"clarity_carb_{ep}_{grams}",
                                "event_type": "carb",
                                "subtype": "medium",
                                "value": grams,
                                "unit": "g",
                                "duration_min": 0.0,
                                "intensity": "medium",
                                "event_epoch": ep,
                                "status": "CONFIRMED",
                                "source": "clarity_csv",
                                "note": "Clarity CSV",
                            }
                        )
                elif "insulin" in ev_type or "insülin" in ev_type:
                    i_raw = ""
                    for key in norm:
                        if ("insulin" in key or "insülin" in key) and norm[key]:
                            i_raw = norm[key]
                            break
                    try:
                        units = float(i_raw.replace(",", "."))
                    except ValueError:
                        units = 0.0
                    if units > 0:
                        kind = "bolus"
                        if "long" in subtype or "basal" in subtype or "uzun" in subtype:
                            kind = "basal"
                        events.append(
                            {
                                "external_id": f"clarity_ins_{kind}_{ep}_{units}",
                                "event_type": "insulin",
                                "subtype": kind,
                                "value": units,
                                "unit": "U",
                                "duration_min": 0.0,
                                "intensity": "medium",
                                "event_epoch": ep,
                                "status": "CONFIRMED",
                                "source": "clarity_csv",
                                "note": "Clarity CSV",
                            }
                        )
                elif "exercise" in ev_type or "egzersiz" in ev_type:
                    d_raw = ""
                    for key in norm:
                        if "duration" in key or "süre" in key:
                            d_raw = norm[key]
                            break
                    duration = 30.0
                    if d_raw:
                        parts = d_raw.split(":")
                        if len(parts) == 3:
                            try:
                                duration = int(parts[0]) * 60 + int(parts[1]) + int(parts[2]) / 60.0
                            except ValueError:
                                duration = 30.0
                    intensity = "medium"
                    if "light" in subtype or "hafif" in subtype:
                        intensity = "low"
                    elif "heavy" in subtype or "yoğun" in subtype:
                        intensity = "high"
                    events.append(
                        {
                            "external_id": f"clarity_ex_{ep}_{duration}",
                            "event_type": "exercise",
                            "subtype": "cardio",
                            "value": duration,
                            "unit": "min",
                            "duration_min": duration,
                            "intensity": intensity,
                            "event_epoch": ep,
                            "status": "CONFIRMED",
                            "source": "clarity_csv",
                            "note": "Clarity CSV",
                        }
                    )

        added_r = self.upsert_readings(readings)
        added_e = self.upsert_api_events(events)
        return {"readings_added": added_r, "events_added": added_e}

    def confirm_plan(self, plan_id: str) -> bool:
        now_epoch = int(time.time())
        self.refresh_plan_statuses(now_epoch)
        with self._lock:
            with self._connect_db() as conn:
                row = conn.execute("SELECT * FROM events WHERE id = ?", (plan_id,)).fetchone()
                if row is None:
                    return False
                if row["status"] not in ("PLANNED", "AWAITING_CONFIRMATION"):
                    return False
                deadline = row["confirm_deadline_epoch"]
                if deadline is not None and now_epoch > int(deadline):
                    conn.execute(
                        "UPDATE events SET status = 'EXPIRED', updated_epoch = ? WHERE id = ?",
                        (now_epoch, plan_id),
                    )
                    self._sync_events_json()
                    return False
                conn.execute(
                    "UPDATE events SET status = 'CONFIRMED', updated_epoch = ? WHERE id = ?",
                    (now_epoch, plan_id),
                )
            self._sync_events_json()
            return True

    def cancel_plan(self, plan_id: str) -> bool:
        now_epoch = int(time.time())
        with self._lock:
            with self._connect_db() as conn:
                cur = conn.execute(
                    "UPDATE events SET status = 'CANCELLED', updated_epoch = ? WHERE id = ?",
                    (now_epoch, plan_id),
                )
                ok = int(cur.rowcount) > 0
            if ok:
                self._sync_events_json()
            return ok

    def get_recent_events(self, hours: int = 24, include_future_hours: int = 12) -> List[Dict[str, Any]]:
        self.refresh_plan_statuses()
        now_epoch = int(time.time())
        min_epoch = now_epoch - int(hours * 3600)
        max_epoch = now_epoch + int(include_future_hours * 3600)
        with self._lock:
            with self._connect_db() as conn:
                rows = conn.execute(
                    '''
                    SELECT * FROM events
                    WHERE event_epoch >= ? AND event_epoch <= ?
                      AND status IN ('CONFIRMED', 'PLANNED', 'AWAITING_CONFIRMATION')
                    ORDER BY event_epoch ASC
                    ''',
                    (min_epoch, max_epoch),
                ).fetchall()
                return [dict(r) for r in rows]

    def get_pending_plans(self) -> List[Dict[str, Any]]:
        self.refresh_plan_statuses()
        with self._lock:
            with self._connect_db() as conn:
                rows = conn.execute(
                    '''
                    SELECT * FROM events
                    WHERE status IN ('PLANNED', 'AWAITING_CONFIRMATION')
                    ORDER BY event_epoch ASC
                    LIMIT 20
                    '''
                ).fetchall()
                return [dict(r) for r in rows]
