import logging
import threading
import time
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from pydexcom import Dexcom

from wirsung_ai.analytics import compute_share_pull_params
from wirsung_ai.config_manager import ConfigManager
from wirsung_ai.dexcom_v3_client import DexcomV3Client
from wirsung_ai.forecast_client import DEFAULT_DAEMON_URL, LocalForecastClient
from wirsung_ai.i18n import detect_preferred_regions
from wirsung_ai.ml_interface import MLDataGateway
from wirsung_ai.security import sanitize_secret_text
from wirsung_ai.storage import GlucoseStorage

logger = logging.getLogger(__name__)

MAX_BACKOFF_SECONDS = 600
BOOT_RETRY_SECONDS = 10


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
            secret_box=config_manager.secret_box,
        )
        self.ml_gateway = MLDataGateway(self.storage)
        self.on_update = on_update
        self.on_error = on_error

        self._state_lock = threading.RLock()
        self._dexcom: Optional[Dexcom] = None
        self._v3_client: Optional[DexcomV3Client] = None
        self._forecast_client: Optional[LocalForecastClient] = None
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._initial_backfill_done = False
        self._last_v3_pull_ts = 0.0
        self._last_forecast_ts = 0.0
        self._last_forecast_reading_epoch = 0
        self._last_daemon_status: Dict[str, Any] = {
            "enabled": False,
            "online": False,
            "model_version": "",
            "error": "",
        }
        self._last_wall_ts = time.time()
        self._consecutive_failures = 0

    def reload_config(self) -> None:
        with self._state_lock:
            self.config = self.config_manager.load()
            self._dexcom = None
            self._v3_client = None
            self._forecast_client = None
            self._initial_backfill_done = False
            self._last_v3_pull_ts = 0.0
            self._last_forecast_ts = 0.0
            self._last_forecast_reading_epoch = 0
            self._consecutive_failures = 0
        self.refresh_now()

    def request_gap_backfill(self) -> None:
        with self._state_lock:
            self._initial_backfill_done = False
            self._dexcom = None
            self._consecutive_failures = 0
        self._wake_event.set()

    def _on_v3_tokens_updated(self, bundle: Dict[str, Any]) -> None:
        with self._state_lock:
            v3_cfg = self.config_manager.data.setdefault("dexcom_v3", {})
            v3_cfg["access_token"] = bundle["access_token"]
            v3_cfg["refresh_token"] = bundle["refresh_token"]
            v3_cfg["expires_at"] = bundle["expires_at"]
            self.config_manager.save()

    def _connect_share(self) -> Dexcom:
        with self._state_lock:
            share_cfg = self.config.get("share", {})
            username = str(share_cfg.get("username", "")).strip()
            password = str(share_cfg.get("password", ""))
            region = str(share_cfg.get("region", "auto"))

        client, resolved_region = connect_share_with_auto_region(username, password, region)
        with self._state_lock:
            self._dexcom = client
            if region == "auto" or region != resolved_region:
                self.config_manager.data.setdefault("share", {})["region"] = resolved_region
                self.config_manager.save()
        return client

    def _ensure_v3_client(self) -> Optional[DexcomV3Client]:
        with self._state_lock:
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

    def _ensure_forecast_client(self) -> Optional[LocalForecastClient]:
        with self._state_lock:
            d_cfg = self.config.get("forecast_daemon", {})
            if not isinstance(d_cfg, dict) or not bool(d_cfg.get("enabled", False)):
                self._forecast_client = None
                self._last_daemon_status = {
                    "enabled": False,
                    "online": False,
                    "model_version": "",
                    "error": "",
                }
                return None
            if self._forecast_client is None:
                base_url = str(d_cfg.get("base_url", DEFAULT_DAEMON_URL)).strip()
                auth_token = str(d_cfg.get("auth_token", "")).strip()
                timeout_sec = float(d_cfg.get("timeout_seconds", 3.0))
                try:
                    self._forecast_client = LocalForecastClient(
                        base_url=base_url,
                        auth_token=auth_token,
                        timeout_seconds=timeout_sec,
                    )
                except ValueError as exc:
                    self._last_daemon_status = {
                        "enabled": True,
                        "online": False,
                        "model_version": "",
                        "error": str(exc),
                    }
                    return None
            return self._forecast_client

    def _maybe_refresh_local_forecast(
        self,
        now_ts: float,
        now_ep: int,
        latest_reading: Optional[Dict[str, Any]],
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        client = self._ensure_forecast_client()
        if client is None:
            with self._state_lock:
                status_copy = dict(self._last_daemon_status)
            return [], status_copy

        if latest_reading is None:
            with self._state_lock:
                status_copy = dict(self._last_daemon_status)
            return [], status_copy

        latest_ep = int(latest_reading.get("epoch", 0))
        with self._state_lock:
            d_cfg = self.config.get("forecast_daemon", {})
            last_f_ts = self._last_forecast_ts
            last_f_ep = self._last_forecast_reading_epoch

        needs_pull = (latest_ep > last_f_ep) or ((now_ts - last_f_ts) >= 240.0)
        if not needs_pull:
            active_preds = self.ml_gateway.get_latest_active_predictions(now_epoch=now_ep)
            with self._state_lock:
                status_copy = dict(self._last_daemon_status)
            return active_preds, status_copy

        if (now_ts - last_f_ts) < 45.0 and latest_ep <= last_f_ep:
            active_preds = self.ml_gateway.get_latest_active_predictions(now_epoch=now_ep)
            with self._state_lock:
                status_copy = dict(self._last_daemon_status)
            return active_preds, status_copy

        history_hours = max(2, min(48, int(d_cfg.get("history_hours", 6))))
        raw_horizons = d_cfg.get("horizons_min", [15, 30, 60])
        horizons: List[int] = []
        if isinstance(raw_horizons, list):
            for h_item in raw_horizons:
                h_i = int(h_item)
                if 5 <= h_i <= 240:
                    horizons.append(h_i)
        if not horizons:
            horizons = [15, 30, 60]

        batch = self.ml_gateway.fetch_window(hours=history_hours, end_epoch=now_ep, confirmed_only=True)
        if not batch.readings:
            return [], {"enabled": True, "online": False, "model_version": "", "error": ""}

        res = client.request_forecast(
            batch=batch,
            horizons_min=tuple(horizons),
            created_epoch=latest_ep,
        )
        with self._state_lock:
            self._last_forecast_ts = now_ts
            if res.ok and res.records:
                self._last_forecast_reading_epoch = latest_ep
                self._last_daemon_status = {
                    "enabled": True,
                    "online": True,
                    "model_version": res.model_version,
                    "latency_ms": res.latency_ms,
                    "error": "",
                }
            else:
                self._last_daemon_status = {
                    "enabled": True,
                    "online": False,
                    "model_version": "",
                    "latency_ms": res.latency_ms,
                    "error": res.error,
                }
            status_copy = dict(self._last_daemon_status)

        if res.ok and res.records:
            self.ml_gateway.save_predictions(list(res.records))
        active_preds = self.ml_gateway.get_latest_active_predictions(now_epoch=now_ep)
        return active_preds, status_copy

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
        with self._state_lock:
            client = self._dexcom
        if client is None:
            client = self._connect_share()
        raw_readings = client.get_glucose_readings(minutes=minutes, max_count=max_count)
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
        share_succeeded = False
        v3_succeeded = False

        now_ts = time.time()
        now_ep = int(now_ts)

        with self._state_lock:
            cfg = self.config
            backfill_done = self._initial_backfill_done
            last_v3_ts = self._last_v3_pull_ts

        share_cfg = cfg.get("share", {})
        share_active = bool(
            share_cfg.get("enabled", True)
            and str(share_cfg.get("username", "")).strip()
            and str(share_cfg.get("password", "")).strip()
        )

        latest_before = self.storage.get_latest()
        latest_ep: Optional[int] = None
        if latest_before is not None and latest_before.get("epoch") is not None:
            latest_ep = int(latest_before["epoch"])

        if share_active:
            internal_gap = 0
            if backfill_done:
                internal_gap = self.storage.find_largest_recent_gap_minutes(hours=24, now_epoch=now_ep)
            minutes, max_count = compute_share_pull_params(
                latest_epoch=latest_ep,
                now_epoch=now_ep,
                backfill_done=backfill_done,
                max_backfill_minutes=int(cfg.get("backfill_minutes", 1440)),
                internal_gap_minutes=internal_gap,
            )

            try:
                parsed = self._pull_share_readings(minutes=minutes, max_count=max_count)
                if not parsed and not backfill_done:
                    self._connect_share()
                    parsed = self._pull_share_readings(minutes=minutes, max_count=max_count)
                added_readings += self.storage.upsert_readings(parsed)
                share_succeeded = True
            except Exception:
                try:
                    self._connect_share()
                    parsed = self._pull_share_readings(minutes=minutes, max_count=max_count)
                    added_readings += self.storage.upsert_readings(parsed)
                    share_succeeded = True
                except Exception as second_exc:
                    errors.append(f"Share: {sanitize_secret_text(str(second_exc))}")

        v3_client = self._ensure_v3_client()
        v3_interval = max(60, int(cfg.get("v3_poll_interval_seconds", 300)))
        if v3_client is not None and (not backfill_done or (now_ts - last_v3_ts) >= v3_interval):
            try:
                pull_hours = 48
                if backfill_done:
                    pull_hours = 6
                if latest_ep is not None and (now_ep - latest_ep) > 86400:
                    gap_hours = int((now_ep - latest_ep) // 3600) + 4
                    pull_hours = max(pull_hours, min(168, gap_hours))
                v3_events = v3_client.fetch_events(hours=pull_hours)
                added_events += self.storage.upsert_api_events(v3_events)
                if (not share_active) or (latest_ep is not None and (now_ep - latest_ep) > 86400):
                    v3_egvs = v3_client.fetch_egvs(hours=pull_hours)
                    added_readings += self.storage.upsert_readings(v3_egvs)
                v3_succeeded = True
                with self._state_lock:
                    self._last_v3_pull_ts = now_ts
            except Exception as v3_exc:
                errors.append(f"API v3: {sanitize_secret_text(str(v3_exc))}")

        if share_active and not share_succeeded and not v3_succeeded:
            raise RuntimeError(" | ".join(errors))
        if (not share_active) and errors and not v3_succeeded:
            raise RuntimeError(" | ".join(errors))

        with self._state_lock:
            if share_succeeded or (not share_active and v3_succeeded):
                self._initial_backfill_done = True
            self._consecutive_failures = 0

        self.storage.refresh_plan_statuses()
        if added_readings > 0:
            self.ml_gateway.backfill_actuals()

        latest_now = self.storage.get_latest()
        predictions, daemon_status = self._maybe_refresh_local_forecast(now_ts, now_ep, latest_now)

        return {
            "status": "ok",
            "latest": latest_now,
            "new_count": added_readings,
            "new_events_count": added_events,
            "last_sync": datetime.now().isoformat(timespec="seconds"),
            "recent_24h": self.storage.get_recent_readings(hours=24),
            "events_24h": self.storage.get_recent_events(hours=24, include_future_hours=12),
            "pending_plans": self.storage.get_pending_plans(),
            "averages": self.storage.get_average_glucose_stats(now_epoch=now_ep),
            "predictions": predictions,
            "daemon_status": daemon_status,
            "warnings": errors,
        }

    def get_cached_payload(self) -> Dict[str, Any]:
        d_cfg = self.config.get("forecast_daemon", {})
        daemon_enabled = bool(isinstance(d_cfg, dict) and d_cfg.get("enabled", False))
        cached_preds: List[Dict[str, Any]] = []
        if daemon_enabled:
            cached_preds = self.ml_gateway.get_latest_active_predictions()
        return {
            "status": "cached",
            "latest": self.storage.get_latest(),
            "new_count": 0,
            "new_events_count": 0,
            "last_sync": None,
            "recent_24h": self.storage.get_recent_readings(hours=24),
            "events_24h": self.storage.get_recent_events(hours=24, include_future_hours=12),
            "pending_plans": self.storage.get_pending_plans(),
            "averages": self.storage.get_average_glucose_stats(),
            "predictions": cached_preds,
            "daemon_status": {
                "enabled": daemon_enabled,
                "online": False,
                "model_version": "",
                "error": "",
            },
            "warnings": [],
        }

    def _compute_wait_interval(self) -> int:
        with self._state_lock:
            base = max(30, int(self.config.get("poll_interval_seconds", 60)))
            failures = self._consecutive_failures
            backfill_done = self._initial_backfill_done
        if failures <= 0:
            return base
        if not backfill_done and failures <= 3:
            return BOOT_RETRY_SECONDS
        factor = min(32, 1 << min(failures, 5))
        return min(MAX_BACKOFF_SECONDS, base * factor)

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            now_wall = time.time()
            with self._state_lock:
                wall_jump = now_wall - self._last_wall_ts
                self._last_wall_ts = now_wall
                if wall_jump > 180.0:
                    self._initial_backfill_done = False
                    self._dexcom = None

            if self.config_manager.has_valid_connection():
                try:
                    payload = self.fetch_once()
                    if self.on_update is not None and not self._stop_event.is_set():
                        self.on_update(payload)
                except Exception as exc:
                    with self._state_lock:
                        self._consecutive_failures += 1
                    safe_msg = sanitize_secret_text(str(exc))
                    if self.on_error is not None and not self._stop_event.is_set():
                        self.on_error(safe_msg)
            wait_sec = self._compute_wait_interval()
            self._wake_event.wait(timeout=wait_sec)
            self._wake_event.clear()

    def start(self) -> None:
        with self._state_lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._wake_event.clear()
            self._last_wall_ts = time.time()
            self._thread = threading.Thread(target=self._run_loop, name="DexcomPoller", daemon=True)
            self._thread.start()

    def refresh_now(self) -> None:
        with self._state_lock:
            self._consecutive_failures = 0
        self._wake_event.set()

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        with self._state_lock:
            t = self._thread
        if t is not None and t.is_alive():
            t.join(timeout=3)
