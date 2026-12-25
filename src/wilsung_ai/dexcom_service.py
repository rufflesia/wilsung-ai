import logging
import threading
import time
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from pydexcom import Dexcom

from wilsung_ai.config_manager import ConfigManager
from wilsung_ai.dexcom_v3_client import DexcomV3Client
from wilsung_ai.i18n import detect_preferred_regions
from wilsung_ai.storage import GlucoseStorage

logger = logging.getLogger(__name__)


def connect_share_with_auto_region(username: str, password: str, configured_region: str = "auto") -> Tuple[Dexcom, str]:
    candidates: List[str] = []
    if configured_region in ("ous", "us", "jp"):
        candidates.append(configured_region)
    for reg in detect_preferred_regions():
        if reg not in candidates:
            candidates.append(reg)

    last_err: Optional[Exception] = None
    for reg in candidates:
        try:
            try:
                client = Dexcom(username=username, password=password, region=reg)
            except TypeError:
                client = Dexcom(username=username, password=password, ous=(reg != "us"))
            return client, reg
        except Exception as exc:
            last_err = exc
            continue

    if last_err is not None:
        raise last_err
    raise RuntimeError("Failed to authenticate with Dexcom Share.")


class DexcomService:
    def __init__(
        self,
        config_manager: ConfigManager,
        on_update: Optional[Callable[[Dict[str, Any]], None]] = None,
        on_error: Optional[Callable[[str], None]] = None,
    ):
        self.config_manager = config_manager
        self.config = config_manager.data
        base_dir = config_manager.config_path.parent
        self.storage = GlucoseStorage(
            file_path=str(base_dir / self.config.get("history_file", "glucose_history.json")),
            events_file_path=str(base_dir / self.config.get("events_file", "events_history.json")),
            db_file_path=str(base_dir / self.config.get("db_file", "glucose_monitor.db")),
            retention_days=int(self.config.get("retention_days", 365)),
        )
        self.on_update = on_update
        self.on_error = on_error

        self._dexcom: Optional[Dexcom] = None
        self._v3_client: Optional[DexcomV3Client] = None
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._initial_backfill_done = False
        self._last_v3_pull_ts = 0.0

    def reload_config(self) -> None:
        self.config = self.config_manager.load()
        self._dexcom = None
        self._v3_client = None
        self._initial_backfill_done = False
        self._last_v3_pull_ts = 0.0
        self.refresh_now()

    def _on_v3_tokens_updated(self, bundle: Dict[str, Any]) -> None:
        v3_cfg = self.config_manager.data.setdefault("dexcom_v3", {})
        v3_cfg["access_token"] = bundle["access_token"]
        v3_cfg["refresh_token"] = bundle["refresh_token"]
        v3_cfg["expires_at"] = bundle["expires_at"]
        self.config_manager.save()

    def _connect_share(self) -> None:
        share_cfg = self.config.get("share", {})
        username = str(share_cfg.get("username", "")).strip()
        password = str(share_cfg.get("password", ""))
        region = str(share_cfg.get("region", "auto"))

        client, resolved_region = connect_share_with_auto_region(username, password, region)
        self._dexcom = client
        if region == "auto" or region != resolved_region:
            self.config_manager.data.setdefault("share", {})["region"] = resolved_region
            self.config_manager.save()

    def _ensure_v3_client(self) -> Optional[DexcomV3Client]:
        v3_cfg = self.config.get("dexcom_v3", {})
        if not v3_cfg.get("enabled", False):
            return None
        if not str(v3_cfg.get("access_token", "")).strip():
            return None
        if self._v3_client is None:
            self._v3_client = DexcomV3Client(
                environment=str(v3_cfg.get("environment", "eu")),
                client_id=str(v3_cfg.get("client_id", "")),
                client_secret=str(v3_cfg.get("client_secret", "")),
                redirect_uri=str(v3_cfg.get("redirect_uri", "http://127.0.0.1:8765/callback")),
                access_token=str(v3_cfg.get("access_token", "")),
                refresh_token=str(v3_cfg.get("refresh_token", "")),
                expires_at=int(v3_cfg.get("expires_at", 0)),
                on_tokens_updated=self._on_v3_tokens_updated,
            )
        return self._v3_client

    @staticmethod
    def _serialize_share_reading(reading: Any) -> Dict[str, Any]:
        dt = reading.datetime
        epoch = int(dt.timestamp())
        value = int(reading.value)
        mmol = getattr(reading, "mmol_l", round(value / 18.0182, 1))
        return {
            "date": dt.strftime("%Y-%m-%d"),
            "timestamp": dt.isoformat(timespec="seconds"),
            "epoch": epoch,
            "value": value,
            "mmol_l": round(float(mmol), 1),
            "trend": int(getattr(reading, "trend", 0)),
            "trend_description": str(getattr(reading, "trend_description", "")),
            "trend_arrow": str(getattr(reading, "trend_arrow", "")),
            "source": "share",
        }

    def _pull_share_readings(self, minutes: int, max_count: int) -> List[Dict[str, Any]]:
        if self._dexcom is None:
            self._connect_share()
        raw_readings = self._dexcom.get_glucose_readings(minutes=minutes, max_count=max_count)
        if not raw_readings:
            return []
        result: List[Dict[str, Any]] = []
        for r in raw_readings:
            result.append(self._serialize_share_reading(r))
        return result

    def fetch_once(self) -> Dict[str, Any]:
        added_readings = 0
        added_events = 0
        errors: List[str] = []

        share_cfg = self.config.get("share", {})
        share_active = bool(
            share_cfg.get("enabled", True)
            and str(share_cfg.get("username", "")).strip()
            and str(share_cfg.get("password", "")).strip()
        )

        if share_active:
            if not self._initial_backfill_done:
                minutes = int(self.config.get("backfill_minutes", 1440))
                max_count = max(1, minutes // 5)
            else:
                minutes = 30
                max_count = 6

            try:
                parsed = self._pull_share_readings(minutes=minutes, max_count=max_count)
                added_readings += self.storage.upsert_readings(parsed)
            except Exception:
                try:
                    self._connect_share()
                    parsed = self._pull_share_readings(minutes=minutes, max_count=max_count)
                    added_readings += self.storage.upsert_readings(parsed)
                except Exception as second_exc:
                    errors.append(f"Share: {second_exc}")

        v3_client = self._ensure_v3_client()
        v3_interval = max(60, int(self.config.get("v3_poll_interval_seconds", 300)))
        now_ts = time.time()
        if v3_client is not None and (not self._initial_backfill_done or (now_ts - self._last_v3_pull_ts) >= v3_interval):
            try:
                pull_hours = 48
                if self._initial_backfill_done:
                    pull_hours = 6
                v3_events = v3_client.fetch_events(hours=pull_hours)
                added_events += self.storage.upsert_api_events(v3_events)
                if not share_active:
                    v3_egvs = v3_client.fetch_egvs(hours=pull_hours)
                    added_readings += self.storage.upsert_readings(v3_egvs)
                self._last_v3_pull_ts = now_ts
            except Exception as v3_exc:
                errors.append(f"API v3: {v3_exc}")

        if errors and not added_readings and not added_events and not self.storage.get_latest():
            raise RuntimeError(" | ".join(errors))

        self._initial_backfill_done = True
        self.storage.refresh_plan_statuses()

        return {
            "status": "ok",
            "latest": self.storage.get_latest(),
            "new_count": added_readings,
            "new_events_count": added_events,
            "last_sync": datetime.now().isoformat(timespec="seconds"),
            "recent_24h": self.storage.get_recent_readings(hours=24),
            "events_24h": self.storage.get_recent_events(hours=24, include_future_hours=12),
            "pending_plans": self.storage.get_pending_plans(),
            "warnings": errors,
        }

    def get_cached_payload(self) -> Dict[str, Any]:
        return {
            "status": "cached",
            "latest": self.storage.get_latest(),
            "new_count": 0,
            "new_events_count": 0,
            "last_sync": None,
            "recent_24h": self.storage.get_recent_readings(hours=24),
            "events_24h": self.storage.get_recent_events(hours=24, include_future_hours=12),
            "pending_plans": self.storage.get_pending_plans(),
            "warnings": [],
        }

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            interval = max(30, int(self.config.get("poll_interval_seconds", 60)))
            if self.config_manager.has_valid_connection():
                try:
                    payload = self.fetch_once()
                    if self.on_update is not None:
                        self.on_update(payload)
                except Exception as exc:
                    if self.on_error is not None:
                        self.on_error(str(exc))
            self._wake_event.wait(timeout=interval)
            self._wake_event.clear()

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._wake_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="DexcomPoller", daemon=True)
        self._thread.start()

    def refresh_now(self) -> None:
        self._wake_event.set()

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=3)
