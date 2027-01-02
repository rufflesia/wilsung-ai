import copy
import json
import threading
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from wirsung_ai.security import FIELD_PREFIX, SecretBox, write_restricted_bytes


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
    "forecast_daemon": {
        "enabled": False,
        "base_url": "http://127.0.0.1:18421",
        "auth_token": "",
        "horizons_min": [15, 30, 60],
        "history_hours": 6,
        "timeout_seconds": 3.0,
        "show_on_chart": True,
    },
    "language": "auto",
    "glucose_unit": "mg/dL",
    "poll_interval_seconds": 60,
    "v3_poll_interval_seconds": 300,
    "backfill_minutes": 1440,
    "history_file": "glucose_history.json",
    "events_file": "events_history.json",
    "db_file": "glucose_monitor.db",
    "retention_days": 365,
}

SENSITIVE_FIELDS: Tuple[Tuple[str, str], ...] = (
    ("share", "password"),
    ("dexcom_v3", "client_secret"),
    ("dexcom_v3", "access_token"),
    ("dexcom_v3", "refresh_token"),
    ("forecast_daemon", "auth_token"),
)


def deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    merged = copy.deepcopy(base)
    for key, val in override.items():
        if isinstance(val, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], val)
        else:
            merged[key] = val
    return merged


class ConfigManager:
    def __init__(self, config_path: Path, secret_box: Optional[SecretBox] = None):
        self.config_path = Path(config_path)
        self._lock = threading.RLock()
        if secret_box is None:
            self.secret_box = SecretBox(self.config_path.parent / "wirsung_ai.key")
        else:
            self.secret_box = secret_box
        self.data: Dict[str, Any] = copy.deepcopy(DEFAULT_CONFIG)
        self.load()

    def _decrypt_sensitive_in_place(self, cfg: Dict[str, Any]) -> bool:
        had_plaintext_secret = False
        for section, field in SENSITIVE_FIELDS:
            sec_dict = cfg.get(section)
            if not isinstance(sec_dict, dict):
                continue
            raw_val = str(sec_dict.get(field, ""))
            if not raw_val:
                continue
            ctx = f"config:{section}.{field}"
            if raw_val.startswith(FIELD_PREFIX):
                try:
                    sec_dict[field] = self.secret_box.decrypt_field(raw_val, ctx)
                except Exception:
                    sec_dict[field] = ""
            else:
                had_plaintext_secret = True
        return had_plaintext_secret

    def _encrypt_copy_for_disk(self, cfg: Dict[str, Any]) -> Dict[str, Any]:
        out = copy.deepcopy(cfg)
        for section, field in SENSITIVE_FIELDS:
            sec_dict = out.get(section)
            if not isinstance(sec_dict, dict):
                continue
            plain_val = str(sec_dict.get(field, ""))
            if plain_val:
                ctx = f"config:{section}.{field}"
                sec_dict[field] = self.secret_box.encrypt_field(plain_val, ctx)
        return out

    def load(self) -> Dict[str, Any]:
        with self._lock:
            if not self.config_path.exists():
                self.data = copy.deepcopy(DEFAULT_CONFIG)
                return self.data
            try:
                raw_text = self.config_path.read_text(encoding="utf-8")
                raw = json.loads(raw_text)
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
                    needs_reencrypt = self._decrypt_sensitive_in_place(self.data)
                    if needs_reencrypt:
                        self.save()
                else:
                    self.data = copy.deepcopy(DEFAULT_CONFIG)
            except Exception:
                self.data = copy.deepcopy(DEFAULT_CONFIG)
            return self.data

    def save(self) -> None:
        with self._lock:
            encrypted_payload = self._encrypt_copy_for_disk(self.data)
            serialized = json.dumps(encrypted_payload, ensure_ascii=False, indent=2).encode("utf-8")
            write_restricted_bytes(self.config_path, serialized)

    def has_valid_connection(self) -> bool:
        with self._lock:
            share = self.data.get("share", {})
            share_ok = bool(
                share.get("enabled", True)
                and str(share.get("username", "")).strip()
                and str(share.get("password", "")).strip()
            )
            v3 = self.data.get("dexcom_v3", {})
            v3_ok = bool(v3.get("enabled", False) and str(v3.get("access_token", "")).strip())
            if share_ok:
                return True
            if v3_ok:
                return True
            return False
