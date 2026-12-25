import os
import sys
from pathlib import Path

from wilsung_ai.branding import APP_DIR_NAME


def _is_writable_dir(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".write_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def get_resource_dir() -> Path:
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            cand = Path(meipass)
            if (cand / "locales" / "dictionary.json").exists() or (cand / "assets").exists():
                return cand
        exe_dir = Path(sys.executable).resolve().parent
        internal = exe_dir / "_internal"
        if (internal / "locales" / "dictionary.json").exists():
            return internal
        return exe_dir

    pkg_dir = Path(__file__).resolve().parent
    repo_root = pkg_dir.parent.parent
    if (repo_root / "assets").exists() and (repo_root / "locales").exists():
        return repo_root
    return pkg_dir


def get_data_dir() -> Path:
    if sys.platform.startswith("linux"):
        if getattr(sys, "frozen", False):
            xdg = os.environ.get("XDG_DATA_HOME")
            if xdg:
                target = Path(xdg) / APP_DIR_NAME
            else:
                target = Path.home() / ".local" / "share" / APP_DIR_NAME
            target.mkdir(parents=True, exist_ok=True)
            return target
        repo_root = get_resource_dir()
        if _is_writable_dir(repo_root):
            return repo_root
        fallback = Path.home() / ".local" / "share" / APP_DIR_NAME
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback

    if sys.platform == "win32":
        if getattr(sys, "frozen", False):
            exe_dir = Path(sys.executable).resolve().parent
            if _is_writable_dir(exe_dir):
                return exe_dir
            local_app = os.environ.get("LOCALAPPDATA")
            if local_app:
                target = Path(local_app) / APP_DIR_NAME
            else:
                target = Path.home() / APP_DIR_NAME
            target.mkdir(parents=True, exist_ok=True)
            return target
        repo_root = get_resource_dir()
        if _is_writable_dir(repo_root):
            return repo_root
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            target = Path(local_app) / APP_DIR_NAME
        else:
            target = Path.home() / APP_DIR_NAME
        target.mkdir(parents=True, exist_ok=True)
        return target

    fallback_dir = Path.home() / f".{APP_DIR_NAME.lower()}"
    fallback_dir.mkdir(parents=True, exist_ok=True)
    return fallback_dir


def get_dictionary_path() -> Path:
    res = get_resource_dir()
    nested = res / "locales" / "dictionary.json"
    if nested.exists():
        return nested
    return res / "dictionary.json"


def get_assets_dir() -> Path:
    return get_resource_dir() / "assets"
