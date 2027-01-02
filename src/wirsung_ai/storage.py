import contextlib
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
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple

from wirsung_ai.analytics import AVERAGE_PERIOD_SPECS, evaluate_period_stats
from wirsung_ai.security import (
    SecretBox,
    sanitize_user_note,
    set_owner_only_permissions,
    write_restricted_bytes,
)

logger = logging.getLogger(__name__)

RETROACTIVE_LIMIT_HOURS = 24
PLAN_TIMEOUT_HOURS = 3
SCHEMA_VERSION = 2
MAX_CSV_BYTES = 25 * 1024 * 1024
MAX_CSV_ROWS = 250_000
MAX_QUERY_READINGS = 50_000
MAX_QUERY_EVENTS = 10_000


class AtomicJsonStore:
    def __init__(
        self,
        file_path: Path,
        retention_days: int = 365,
        secret_box: Optional[SecretBox] = None,
    ):
        self.file_path = Path(file_path)
        self.backup_path = Path(f"{file_path}.bak")
        self.retention_days = retention_days
        if secret_box is None:
            self.secret_box = SecretBox(self.file_path.parent / "wirsung_ai.key")
        else:
            self.secret_box = secret_box
        self._aad = f"store:{self.file_path.name}"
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

    def _read_json_file(self, path: Path) -> Tuple[Optional[Dict[str, List[Dict[str, Any]]]], bool]:
        if not path.exists() or path.stat().st_size == 0:
            return None, False
        try:
            raw_bytes = path.read_bytes()
            was_plaintext = False
            if self.secret_box.is_encrypted_blob(raw_bytes):
                plain_bytes = self.secret_box.decrypt_bytes(raw_bytes, aad=self._aad)
                loaded = json.loads(plain_bytes.decode("utf-8"))
            else:
                loaded = json.loads(raw_bytes.decode("utf-8"))
                was_plaintext = True
            if self._validate_structure(loaded):
                return loaded, was_plaintext
            return None, False
        except (json.JSONDecodeError, OSError, ValueError):
            return None, False

    def _quarantine_corrupted_file(self) -> None:
        if not self.file_path.exists():
            return
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        quarantine_name = f"{self.file_path.stem}.corrupted_{stamp}{self.file_path.suffix}"
        quarantine_path = self.file_path.with_name(quarantine_name)
        try:
            shutil.copy2(self.file_path, quarantine_path)
            set_owner_only_permissions(quarantine_path)
        except OSError:
            pass

    def _load_initial(self) -> None:
        with self._lock:
            if not self.file_path.exists():
                backup_data, _ = self._read_json_file(self.backup_path)
                if backup_data is not None:
                    self._data = backup_data
                    self._prune_old_entries()
                    self._save_locked(create_backup=False)
                else:
                    self._data = {}
                return

            loaded, was_plaintext = self._read_json_file(self.file_path)
            if loaded is not None:
                self._data = loaded
                pruned = self._prune_old_entries()
                if pruned or was_plaintext:
                    self._save_locked(create_backup=not was_plaintext)
                return

            self._quarantine_corrupted_file()
            backup_data, _ = self._read_json_file(self.backup_path)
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
                set_owner_only_permissions(dst)
                return
            except PermissionError:
                if attempt == retries - 1:
                    raise
                time.sleep(0.1)

    def _save_locked(self, create_backup: bool = True) -> None:
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        sorted_data = dict(sorted(self._data.items()))
        plain_bytes = json.dumps(sorted_data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        encrypted_bytes = self.secret_box.encrypt_bytes(plain_bytes, aad=self._aad)

        if create_backup and self.file_path.exists():
            bak_tmp = self.backup_path.with_suffix(".bak.tmp")
            try:
                shutil.copy2(self.file_path, bak_tmp)
                self._atomic_replace(bak_tmp, self.backup_path)
            except OSError:
                if bak_tmp.exists():
                    bak_tmp.unlink(missing_ok=True)

        write_restricted_bytes(self.file_path, encrypted_bytes)


class GlucoseStorage(AtomicJsonStore):
    def __init__(
        self,
        file_path: str = "glucose_history.json",
        events_file_path: str = "events_history.json",
        db_file_path: str = "glucose_monitor.db",
        retention_days: int = 365,
        secret_box: Optional[SecretBox] = None,
    ):
        base_dir = Path(file_path).resolve().parent
        if secret_box is None:
            resolved_box = SecretBox(base_dir / "wirsung_ai.key")
        else:
            resolved_box = secret_box

        super().__init__(Path(file_path), retention_days=retention_days, secret_box=resolved_box)
        self.events_store = AtomicJsonStore(
            Path(events_file_path),
            retention_days=retention_days,
            secret_box=resolved_box,
        )
        self.db_path = Path(db_file_path)
        self._init_sqlite()
        self._hydrate_sqlite_from_json()

    @contextlib.contextmanager
    def _db_session(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA busy_timeout=5000;")
            conn.execute("PRAGMA foreign_keys=ON;")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_sqlite(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._db_session() as conn:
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

                CREATE TABLE IF NOT EXISTS daily_context (
                    date_key TEXT PRIMARY KEY,
                    sleep_hours REAL DEFAULT 7.5,
                    sleep_quality INTEGER DEFAULT 3,
                    stress_level INTEGER DEFAULT 1,
                    updated_epoch INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS ml_predictions (
                    id TEXT PRIMARY KEY,
                    created_epoch INTEGER NOT NULL,
                    target_epoch INTEGER NOT NULL,
                    horizon_min INTEGER NOT NULL,
                    model_version TEXT NOT NULL,
                    p10 REAL NOT NULL,
                    p50 REAL NOT NULL,
                    p90 REAL NOT NULL,
                    hypo_prob REAL NOT NULL,
                    quality_score REAL DEFAULT 1.0,
                    actual_value INTEGER
                );

                CREATE TABLE IF NOT EXISTS sensor_sessions (
                    session_id TEXT PRIMARY KEY,
                    started_epoch INTEGER NOT NULL,
                    ended_epoch INTEGER,
                    mean_quality REAL DEFAULT 1.0,
                    note TEXT DEFAULT ''
                );

                CREATE INDEX IF NOT EXISTS idx_readings_date ON readings(date_key);
                CREATE INDEX IF NOT EXISTS idx_events_epoch ON events(event_epoch);
                CREATE INDEX IF NOT EXISTS idx_events_status_epoch ON events(status, event_epoch);
                CREATE INDEX IF NOT EXISTS idx_events_external ON events(source, external_id);
                CREATE INDEX IF NOT EXISTS idx_ml_pred_target ON ml_predictions(target_epoch);
                '''
            )
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION};")
        set_owner_only_permissions(self.db_path)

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
                with self._db_session() as conn:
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

    def _encrypt_note(self, note: str) -> str:
        clean = sanitize_user_note(note)
        if not clean:
            return ""
        return self.secret_box.encrypt_field(clean, "sqlite:events.note")

    def _decrypt_note(self, stored: str) -> str:
        if not stored:
            return ""
        try:
            return self.secret_box.decrypt_field(stored, "sqlite:events.note")
        except Exception:
            return ""

    def _hydrate_event_row(self, row: sqlite3.Row) -> Dict[str, Any]:
        item = dict(row)
        item["note"] = self._decrypt_note(str(item.get("note", "")))
        return item

    def upsert_readings(self, readings: List[Dict[str, Any]]) -> int:
        if not readings:
            return 0

        with self._lock:
            added_count = 0
            cutoff_date = datetime.now().date() - timedelta(days=self.retention_days)
            touched_dates: Set[str] = set()
            day_epoch_cache: Dict[str, Set[int]] = {}
            sql_rows: List[Tuple[Any, ...]] = []

            for item in readings:
                date_key = item.get("date")
                epoch = item.get("epoch")
                raw_val = item.get("value")
                if not date_key or epoch is None or raw_val is None:
                    continue
                try:
                    item_date = datetime.strptime(str(date_key), "%Y-%m-%d").date()
                    ep_int = int(epoch)
                    val_int = int(raw_val)
                except (ValueError, TypeError):
                    continue
                if item_date < cutoff_date:
                    continue
                if val_int < 20 or val_int > 600:
                    continue

                if date_key not in day_epoch_cache:
                    existing_list = self._data.setdefault(date_key, [])
                    ep_set: Set[int] = set()
                    for existing_entry in existing_list:
                        existing_ep = existing_entry.get("epoch")
                        if existing_ep is not None:
                            ep_set.add(int(existing_ep))
                    day_epoch_cache[date_key] = ep_set

                if ep_int not in day_epoch_cache[date_key]:
                    entry: Dict[str, Any] = {}
                    for k, v in item.items():
                        if k != "date":
                            entry[k] = v
                    entry["epoch"] = ep_int
                    entry["value"] = val_int
                    self._data[date_key].append(entry)
                    day_epoch_cache[date_key].add(ep_int)
                    touched_dates.add(date_key)
                    added_count += 1
                    sql_rows.append(
                        (
                            ep_int,
                            date_key,
                            str(entry.get("timestamp", "")),
                            val_int,
                            float(entry.get("mmol_l", round(val_int / 18.0182, 1))),
                            int(entry.get("trend", 0)),
                            str(entry.get("trend_description", "")),
                            str(entry.get("trend_arrow", "")),
                            str(entry.get("source", "share")),
                        )
                    )

            for date_key in touched_dates:
                self._data[date_key].sort(key=lambda x: int(x.get("epoch", 0)))

            pruned = self._prune_old_entries()

            if added_count > 0 or pruned or not self.file_path.exists():
                self._save_locked()

            if sql_rows:
                with self._db_session() as conn:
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

    def get_recent_readings(self, hours: int = 24, max_points: int = MAX_QUERY_READINGS) -> List[Dict[str, Any]]:
        with self._lock:
            cutoff_epoch = int((datetime.now() - timedelta(hours=hours)).timestamp())
            days_to_check = (hours // 24) + 2
            min_date_str = (datetime.now().date() - timedelta(days=days_to_check)).strftime("%Y-%m-%d")

            results: List[Dict[str, Any]] = []
            for date_key in sorted(self._data.keys()):
                if date_key < min_date_str:
                    continue
                for entry in self._data[date_key]:
                    if int(entry.get("epoch", 0)) >= cutoff_epoch:
                        item = dict(entry)
                        item["date"] = date_key
                        results.append(item)

            results.sort(key=lambda x: int(x.get("epoch", 0)))
            if len(results) > max_points:
                return results[-max_points:]
            return results

    def _sync_events_json(self) -> None:
        with self.events_store._lock:
            with self._db_session() as conn:
                rows = conn.execute("SELECT * FROM events ORDER BY event_epoch ASC").fetchall()
            grouped: Dict[str, List[Dict[str, Any]]] = {}
            for r in rows:
                item = self._hydrate_event_row(r)
                date_key = datetime.fromtimestamp(int(item["event_epoch"])).strftime("%Y-%m-%d")
                grouped.setdefault(date_key, []).append(item)
            self.events_store._data = grouped
            self.events_store._prune_old_entries()
            self.events_store._save_locked()

    def refresh_plan_statuses(self, now_epoch: Optional[int] = None) -> Dict[str, int]:
        if now_epoch is None:
            now_epoch = int(time.time())
        with self._lock:
            with self._db_session() as conn:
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

    @staticmethod
    def _validate_event_bounds(event_type: str, value: float) -> float:
        kind = event_type.strip().lower()
        val = float(value)
        if val <= 0.0:
            raise ValueError("Event value must be positive.")
        if kind == "carb" and val > 500.0:
            raise ValueError("Carb value exceeds physiological limit (500 g).")
        if kind == "insulin" and val > 200.0:
            raise ValueError("Insulin dose exceeds safety limit (200 U).")
        if kind == "exercise" and val > 1440.0:
            raise ValueError("Exercise duration exceeds 24h limit.")
        if kind == "bgm" and (val < 20.0 or val > 600.0):
            raise ValueError("Blood glucose value must be between 20 and 600 mg/dL.")
        if kind == "health" and val > 24.0:
            raise ValueError("Health/sleep duration exceeds 24h limit.")
        return val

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
        kind = event_type.strip().lower()
        validated_val = self._validate_event_bounds(kind, value)
        now_epoch = int(time.time())
        target_epoch = int(now_epoch + offset_hours * 3600)

        if offset_hours < -RETROACTIVE_LIMIT_HOURS:
            raise ValueError(f"Retroactive limit is {RETROACTIVE_LIMIT_HOURS}h.")

        if target_epoch > now_epoch + 60:
            if kind == "bgm":
                raise ValueError("Fingerstick BGM readings cannot be scheduled in the future.")
            status = "PLANNED"
            deadline: Optional[int] = int(target_epoch + timeout_hours * 3600)
        else:
            status = "CONFIRMED"
            deadline = None

        clean_note = sanitize_user_note(note)
        enc_note = self._encrypt_note(clean_note)
        ev_id = uuid.uuid4().hex[:10]
        record = {
            "id": ev_id,
            "external_id": "",
            "event_type": kind,
            "subtype": subtype.strip().lower(),
            "value": validated_val,
            "unit": unit,
            "duration_min": max(0.0, float(duration_min)),
            "intensity": intensity.strip().lower(),
            "event_epoch": target_epoch,
            "created_epoch": now_epoch,
            "updated_epoch": now_epoch,
            "status": status,
            "confirm_deadline_epoch": deadline,
            "source": "manual",
            "note": clean_note,
        }

        with self._lock:
            with self._db_session() as conn:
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
                        enc_note,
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
            with self._db_session() as conn:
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
                    enc_note = self._encrypt_note(str(ev.get("note", "")))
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
                            enc_note,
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
        file_size = path.stat().st_size
        if file_size > MAX_CSV_BYTES:
            raise ValueError(f"CSV file exceeds {MAX_CSV_BYTES // (1024 * 1024)} MB safety limit.")

        readings: List[Dict[str, Any]] = []
        events: List[Dict[str, Any]] = []
        row_count = 0

        with path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                row_count += 1
                if row_count > MAX_CSV_ROWS:
                    raise ValueError(f"CSV row count exceeds {MAX_CSV_ROWS} safety limit.")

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
                    if g_val is not None and 20 <= g_val <= 600:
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
                    if 0.0 < grams <= 500.0:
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
                    if 0.0 < units <= 200.0:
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
                    if 0.0 < duration <= 1440.0:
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
            with self._db_session() as conn:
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
            with self._db_session() as conn:
                cur = conn.execute(
                    "UPDATE events SET status = 'CANCELLED', updated_epoch = ? WHERE id = ?",
                    (now_epoch, plan_id),
                )
                ok = int(cur.rowcount) > 0
            if ok:
                self._sync_events_json()
            return ok

    def get_recent_events(
        self,
        hours: int = 24,
        include_future_hours: int = 12,
        max_events: int = MAX_QUERY_EVENTS,
    ) -> List[Dict[str, Any]]:
        self.refresh_plan_statuses()
        now_epoch = int(time.time())
        min_epoch = now_epoch - int(hours * 3600)
        max_epoch = now_epoch + int(include_future_hours * 3600)
        with self._lock:
            with self._db_session() as conn:
                rows = conn.execute(
                    '''
                    SELECT * FROM events
                    WHERE event_epoch >= ? AND event_epoch <= ?
                      AND status IN ('CONFIRMED', 'PLANNED', 'AWAITING_CONFIRMATION')
                    ORDER BY event_epoch ASC
                    LIMIT ?
                    ''',
                    (min_epoch, max_epoch, int(max_events)),
                ).fetchall()
                return [self._hydrate_event_row(r) for r in rows]

    def get_pending_plans(self) -> List[Dict[str, Any]]:
        self.refresh_plan_statuses()
        with self._lock:
            with self._db_session() as conn:
                rows = conn.execute(
                    '''
                    SELECT * FROM events
                    WHERE status IN ('PLANNED', 'AWAITING_CONFIRMATION')
                    ORDER BY event_epoch ASC
                    LIMIT 20
                    '''
                ).fetchall()
                return [self._hydrate_event_row(r) for r in rows]

    def set_daily_context(
        self,
        sleep_hours: float,
        sleep_quality: int = 3,
        stress_level: int = 1,
        date_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        if date_key is None:
            date_key = datetime.now().strftime("%Y-%m-%d")
        now_epoch = int(time.time())
        sh = max(0.0, min(24.0, float(sleep_hours)))
        sq = max(1, min(5, int(sleep_quality)))
        sl = max(1, min(5, int(stress_level)))
        with self._lock:
            with self._db_session() as conn:
                conn.execute(
                    '''
                    INSERT INTO daily_context (date_key, sleep_hours, sleep_quality, stress_level, updated_epoch)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(date_key) DO UPDATE SET
                        sleep_hours = excluded.sleep_hours,
                        sleep_quality = excluded.sleep_quality,
                        stress_level = excluded.stress_level,
                        updated_epoch = excluded.updated_epoch
                    ''',
                    (date_key, sh, sq, sl, now_epoch),
                )
        return {
            "date_key": date_key,
            "sleep_hours": sh,
            "sleep_quality": sq,
            "stress_level": sl,
            "updated_epoch": now_epoch,
        }

    def get_average_glucose_stats(self, now_epoch: Optional[int] = None) -> List[Dict[str, Any]]:
        if now_epoch is None:
            resolved_now = int(time.time())
        else:
            resolved_now = int(now_epoch)

        results: List[Dict[str, Any]] = []
        with self._lock:
            with self._db_session() as conn:
                for spec in AVERAGE_PERIOD_SPECS:
                    start_ep = resolved_now - int(spec["days"]) * 86400
                    row = conn.execute(
                        '''
                        SELECT
                            COUNT(*) AS cnt,
                            AVG(value) AS avg_val,
                            MIN(epoch) AS min_ep,
                            MAX(epoch) AS max_ep,
                            SUM(CASE WHEN value >= 70 AND value <= 180 THEN 1 ELSE 0 END) AS in_range_cnt
                        FROM readings
                        WHERE epoch >= ? AND epoch <= ? AND value >= 20 AND value <= 600
                        ''',
                        (start_ep, resolved_now),
                    ).fetchone()
                    cnt = 0
                    avg_val: Optional[float] = None
                    min_ep: Optional[int] = None
                    max_ep: Optional[int] = None
                    in_range = 0
                    if row is not None:
                        cnt = int(row["cnt"] or 0)
                        if row["avg_val"] is not None:
                            avg_val = float(row["avg_val"])
                        if row["min_ep"] is not None:
                            min_ep = int(row["min_ep"])
                        if row["max_ep"] is not None:
                            max_ep = int(row["max_ep"])
                        in_range = int(row["in_range_cnt"] or 0)
                    results.append(
                        evaluate_period_stats(
                            spec=spec,
                            count=cnt,
                            avg_val=avg_val,
                            min_epoch=min_ep,
                            max_epoch=max_ep,
                            in_range_count=in_range,
                        )
                    )
        return results

    def find_largest_recent_gap_minutes(self, hours: int = 24, now_epoch: Optional[int] = None) -> int:
        if now_epoch is None:
            resolved_now = int(time.time())
        else:
            resolved_now = int(now_epoch)
        cutoff = resolved_now - int(max(1, hours)) * 3600
        with self._lock:
            with self._db_session() as conn:
                rows = conn.execute(
                    '''
                    SELECT epoch FROM readings
                    WHERE epoch >= ? AND epoch <= ?
                    ORDER BY epoch ASC
                    ''',
                    (cutoff, resolved_now),
                ).fetchall()
        if not rows:
            return int(hours) * 60

        max_gap_sec = 0
        prev_ep: Optional[int] = None
        for r in rows:
            ep = int(r["epoch"])
            if prev_ep is not None:
                diff = ep - prev_ep
                if diff > max_gap_sec:
                    max_gap_sec = diff
            prev_ep = ep
        if prev_ep is not None:
            tail_diff = resolved_now - prev_ep
            if tail_diff > max_gap_sec:
                max_gap_sec = tail_diff
        return max(0, int(max_gap_sec // 60))

    def delete_event(self, event_id: str) -> Optional[Dict[str, Any]]:
        if not event_id:
            return None
        with self._lock:
            with self._db_session() as conn:
                row = conn.execute("SELECT * FROM events WHERE id = ?", (str(event_id),)).fetchone()
                if row is None:
                    return None
                deleted = self._hydrate_event_row(row)
                conn.execute("DELETE FROM events WHERE id = ?", (str(event_id),))
            self._sync_events_json()
            return deleted

    def restore_event(self, record: Dict[str, Any]) -> bool:
        if not record or not record.get("id"):
            return False
        now_epoch = int(time.time())
        enc_note = self._encrypt_note(str(record.get("note", "")))
        with self._lock:
            with self._db_session() as conn:
                conn.execute(
                    '''
                    INSERT OR REPLACE INTO events (
                        id, external_id, event_type, subtype, value, unit,
                        duration_min, intensity, event_epoch, created_epoch,
                        updated_epoch, status, confirm_deadline_epoch, source, note
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ''',
                    (
                        str(record["id"]),
                        str(record.get("external_id", "")),
                        str(record.get("event_type", "health")),
                        str(record.get("subtype", "")),
                        float(record.get("value", 0.0)),
                        str(record.get("unit", "")),
                        float(record.get("duration_min", 0.0)),
                        str(record.get("intensity", "medium")),
                        int(record.get("event_epoch", now_epoch)),
                        int(record.get("created_epoch", now_epoch)),
                        now_epoch,
                        str(record.get("status", "CONFIRMED")),
                        record.get("confirm_deadline_epoch"),
                        str(record.get("source", "manual")),
                        enc_note,
                    ),
                )
            self._sync_events_json()
            return True

    def get_recent_manual_events(self, hours: int = 24, limit: int = 6) -> List[Dict[str, Any]]:
        self.refresh_plan_statuses()
        cutoff = int(time.time()) - int(max(1, hours)) * 3600
        with self._lock:
            with self._db_session() as conn:
                rows = conn.execute(
                    '''
                    SELECT * FROM events
                    WHERE source = 'manual'
                      AND status IN ('CONFIRMED', 'PLANNED', 'AWAITING_CONFIRMATION')
                      AND created_epoch >= ?
                    ORDER BY created_epoch DESC
                    LIMIT ?
                    ''',
                    (cutoff, int(max(1, limit))),
                ).fetchall()
                return [self._hydrate_event_row(r) for r in rows]

    def get_readings_range(
        self,
        start_epoch: int,
        end_epoch: int,
        max_points: int = MAX_QUERY_READINGS,
    ) -> List[Dict[str, Any]]:
        with self._lock:
            with self._db_session() as conn:
                rows = conn.execute(
                    '''
                    SELECT epoch, date_key, timestamp, value, mmol_l, trend,
                           trend_description, trend_arrow, source
                    FROM readings
                    WHERE epoch >= ? AND epoch <= ?
                    ORDER BY epoch ASC
                    LIMIT ?
                    ''',
                    (int(start_epoch), int(end_epoch), int(max_points)),
                ).fetchall()
        results: List[Dict[str, Any]] = []
        for r in rows:
            results.append(
                {
                    "epoch": int(r["epoch"]),
                    "date": str(r["date_key"]),
                    "timestamp": str(r["timestamp"]),
                    "value": int(r["value"]),
                    "mmol_l": float(r["mmol_l"]),
                    "trend": int(r["trend"]),
                    "trend_description": str(r["trend_description"]),
                    "trend_arrow": str(r["trend_arrow"]),
                    "source": str(r["source"]),
                }
            )
        return results

    def get_events_range(
        self,
        start_epoch: int,
        end_epoch: int,
        max_events: int = MAX_QUERY_EVENTS,
    ) -> List[Dict[str, Any]]:
        self.refresh_plan_statuses()
        with self._lock:
            with self._db_session() as conn:
                rows = conn.execute(
                    '''
                    SELECT * FROM events
                    WHERE event_epoch >= ? AND event_epoch <= ?
                      AND status IN ('CONFIRMED', 'PLANNED', 'AWAITING_CONFIRMATION')
                    ORDER BY event_epoch ASC
                    LIMIT ?
                    ''',
                    (int(start_epoch), int(end_epoch), int(max_events)),
                ).fetchall()
                return [self._hydrate_event_row(r) for r in rows]

    def get_oldest_reading_epoch(self) -> Optional[int]:
        with self._lock:
            with self._db_session() as conn:
                row = conn.execute("SELECT MIN(epoch) AS min_ep FROM readings").fetchone()
        if row is not None and row["min_ep"] is not None:
            return int(row["min_ep"])
        return None
