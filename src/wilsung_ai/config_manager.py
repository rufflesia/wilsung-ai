import copy
import json
import os
from pathlib import Path
from typing import Any, Dict


DEFAULT_CONFIG: Dict[str, Any] = {
    "share": {
        "enabled": True,
        "username": "",
        "password": "",
        "region": "auto",
    },
    "dexcom_v3": {
        "enabled": False,
        "environment": "eu",
        "client_id": "",
        "client_secret": "",
        "redirect_uri": "http://127.0.0.1:8765/callback",
        "access_token": "",
        "refresh_token": "",
        "expires_at": 0,
    },
    "language": "auto",
    "poll_interval_seconds": 60,
    "v3_poll_interval_seconds": 300,
    "backfill_minutes": 1440,
    "history_file": "glucose_history.json",
    "events_file": "events_history.json",
    "db_file": "glucose_monitor.db",
    "retention_days": 365,
}


def deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    merged = copy.deepcopy(base)
    for key, val in override.items():
        if isinstance(val, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], val)
        else:
            merged[key] = val
    return merged


class ConfigManager:
    def __init__(self, config_path: Path):
        self.config_path = Path(config_path)
        self.data: Dict[str, Any] = copy.deepcopy(DEFAULT_CONFIG)
        self.load()

    def load(self) -> Dict[str, Any]:
        if not self.config_path.exists():
            self.data = copy.deepcopy(DEFAULT_CONFIG)
            return self.data
        try:
            with self.config_path.open("r", encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                if "username" in raw and "share" not in raw:
                    migrated = copy.deepcopy(DEFAULT_CONFIG)
                    migrated["share"]["username"] = str(raw.get("username", ""))
                    migrated["share"]["password"] = str(raw.get("password", ""))
                    migrated["share"]["region"] = str(raw.get("region", "auto"))
                    for k in ("poll_interval_seconds", "backfill_minutes", "history_file", "retention_days"):
                        if k in raw:
                            migrated[k] = raw[k]
                    self.data = migrated
                else:
                    self.data = deep_merge(DEFAULT_CONFIG, raw)
        except Exception:
            self.data = copy.deepcopy(DEFAULT_CONFIG)
        return self.data

    def save(self) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        serialized = json.dumps(self.data, ensure_ascii=False, indent=2)
        tmp_path = self.config_path.with_suffix(".json.tmp")
        with tmp_path.open("w", encoding="utf-8") as f:
            f.write(serialized)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, self.config_path)

    def has_valid_connection(self) -> bool:
        share = self.data.get("share", {})
        share_ok = bool(share.get("enabled", True) and str(share.get("username", "")).strip() and str(share.get("password", "")).strip())
        v3 = self.data.get("dexcom_v3", {})
        v3_ok = bool(v3.get("enabled", False) and str(v3.get("access_token", "")).strip())
        if share_ok:
            return True
        if v3_ok:
            return True
        return False
