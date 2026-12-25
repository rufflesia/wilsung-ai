import ctypes
import json
import locale
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List


SUPPORTED_LANGS = ("tr", "en", "de", "es", "fr")


def detect_system_language() -> str:
    if sys.platform == "win32":
        try:
            lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            win_loc = locale.windows_locale.get(lang_id, "")
            if win_loc:
                prefix = win_loc.split("_")[0].lower()
                if prefix in SUPPORTED_LANGS:
                    return prefix
        except Exception:
            pass

    try:
        loc_info = locale.getlocale()
        if loc_info and loc_info[0]:
            prefix = loc_info[0].split("_")[0].lower()
            if prefix in SUPPORTED_LANGS:
                return prefix
    except Exception:
        pass

    return "en"


def detect_preferred_regions() -> List[str]:
    loc_str = ""
    if sys.platform == "win32":
        try:
            lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            loc_str = str(locale.windows_locale.get(lang_id, ""))
        except Exception:
            loc_str = ""
    if not loc_str:
        try:
            loc_info = locale.getlocale()
            if loc_info and loc_info[0]:
                loc_str = str(loc_info[0])
        except Exception:
            loc_str = ""

    upper_loc = loc_str.upper()
    if "_US" in upper_loc:
        return ["us", "ous", "jp"]
    if "_JP" in upper_loc or upper_loc.startswith("JA"):
        return ["jp", "ous", "us"]
    return ["ous", "us", "jp"]


class I18nManager:
    def __init__(self, dictionary_path: str = "dictionary.json", configured_lang: str = "auto"):
        self.dictionary_path = Path(dictionary_path)
        self._translations: Dict[str, Dict[str, str]] = {}
        self._listeners: List[Callable[[str], None]] = []

        if configured_lang == "auto" or not configured_lang:
            self._lang = detect_system_language()
        else:
            self._lang = configured_lang

        self._load()

    def _load(self) -> None:
        if not self.dictionary_path.exists():
            self._translations = {"en": {}, "tr": {}}
            return
        with self.dictionary_path.open("r", encoding="utf-8") as f:
            self._translations = json.load(f)
        if self._lang not in self._translations:
            if "en" in self._translations:
                self._lang = "en"
            elif self._translations:
                self._lang = next(iter(self._translations.keys()))

    @property
    def language(self) -> str:
        return self._lang

    def available_languages(self) -> List[Dict[str, str]]:
        items: List[Dict[str, str]] = []
        for code, table in self._translations.items():
            name = table.get("lang_name", code.upper())
            items.append({"code": code, "name": name})
        return items

    def set_language(self, lang_code: str) -> None:
        if lang_code not in self._translations:
            return
        if lang_code == self._lang:
            return
        self._lang = lang_code
        for callback in list(self._listeners):
            callback(self._lang)

    def subscribe(self, callback: Callable[[str], None]) -> None:
        if callback not in self._listeners:
            self._listeners.append(callback)

    def unsubscribe(self, callback: Callable[[str], None]) -> None:
        if callback in self._listeners:
            self._listeners.remove(callback)

    def t(self, key: str, **kwargs: Any) -> str:
        lang_table = self._translations.get(self._lang, {})
        value = lang_table.get(key)
        if value is None:
            fallback_table = self._translations.get("en", {})
            value = fallback_table.get(key, key)
        if kwargs:
            try:
                return value.format(**kwargs)
            except Exception:
                return value
        return value

    def translate_trend(self, raw_desc: str) -> str:
        clean = raw_desc.strip().lower()
        mapping = {
            "rising quickly": "trend_rising_quickly",
            "doubleup": "trend_rising_quickly",
            "rising": "trend_rising",
            "singleup": "trend_rising",
            "rising slightly": "trend_rising_slightly",
            "fortyfiveup": "trend_rising_slightly",
            "steady": "trend_steady",
            "flat": "trend_steady",
            "falling slightly": "trend_falling_slightly",
            "fortyfivedown": "trend_falling_slightly",
            "falling": "trend_falling",
            "singledown": "trend_falling",
            "falling quickly": "trend_falling_quickly",
            "doubledown": "trend_falling_quickly",
        }
        key = mapping.get(clean)
        if key is not None:
            return self.t(key)
        if not clean:
            return ""
        return self.t("trend_unknown")
