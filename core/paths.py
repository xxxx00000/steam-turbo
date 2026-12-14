"""Runtime and bundled resource path resolution for Steam Turbo."""

from __future__ import annotations

import sys
from pathlib import Path


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def resource_dir() -> Path:
    """Return directory containing bundled read-only assets/web files."""
    if is_frozen():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass).resolve()
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def runtime_dir() -> Path:
    """Return writable directory next to the executable or project root."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def web_dir() -> Path:
    return resource_dir() / "web"


def assets_dir() -> Path:
    return resource_dir() / "assets"


def backups_dir() -> Path:
    return runtime_dir() / "backups"


def data_dir() -> Path:
    return runtime_dir() / "data"


def settings_file() -> Path:
    return data_dir() / "settings.json"


def ensure_runtime_dirs() -> None:
    backups_dir().mkdir(parents=True, exist_ok=True)
    data_dir().mkdir(parents=True, exist_ok=True)
