"""Application orchestration service wiring deep domain modules and async task runner."""

from __future__ import annotations

import secrets
import threading
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from core.network_lab import NetworkLab, PRESET_CDN_GROUPS
from core.patch_hub import PatchHub, SUPPORTED_GAMES
from core.platform_io import PlatformPort, SettingsStore, WindowsPlatformAdapter
from core.steam import SteamEngine


@dataclass
class TaskState:
    id: str
    kind: str
    status: str = "running"  # running | done | error
    progress_done: int = 0
    progress_total: int = 0
    message: str = ""
    logs: list[str] = field(default_factory=list)
    result: Any = None
    error: str = ""

    def append_log(self, msg: str) -> None:
        self.message = msg
        self.logs.append(f"[{time.strftime('%H:%M:%S')}] {msg}")
        if len(self.logs) > 200:
            self.logs = self.logs[-200:]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "status": self.status,
            "progress_done": self.progress_done,
            "progress_total": self.progress_total,
            "message": self.message,
            "logs": self.logs[-50:],
            "result": self.result,
            "error": self.error,
        }


class TurboService:
    """Thin application service coordinating SteamEngine, NetworkLab, PatchHub, and SettingsStore."""

    def __init__(
        self,
        *,
        platform: PlatformPort | None = None,
        settings: SettingsStore | None = None,
        steam_root_override: str | None = None,
        hosts_path: Path | None = None,
    ) -> None:
        self.platform: PlatformPort = platform or WindowsPlatformAdapter()
        self.settings: SettingsStore = settings or SettingsStore()
        self.steam = SteamEngine(self.platform, hosts_path=hosts_path)
        self.network = NetworkLab(self.platform, hosts_path=hosts_path)
        self.patch = PatchHub(self.platform)
        self._lock = threading.RLock()
        self._tasks: dict[str, TaskState] = {}
        self._steam_override = steam_root_override or self.settings.get("steam_root")
        self._steam_root: Path | None = self.steam.detect_root(self._steam_override)

    @property
    def steam_root(self) -> Path | None:
        return self._steam_root

    def set_steam_root(self, new_path: str) -> dict[str, Any]:
        with self._lock:
            resolved = self.steam.detect_root(new_path)
            if not resolved:
                raise ValueError("所选目录未包含 steam.exe 或 config/config.vdf，请检查路径。")
            self._steam_override = str(resolved)
            self._steam_root = resolved
            self.settings.update({"steam_root": str(resolved)})
            return self.bootstrap_payload()

    def bootstrap_payload(self) -> dict[str, Any]:
        with self._lock:
            if not self._steam_root:
                self._steam_root = self.steam.detect_root(self._steam_override)
            payload = self.steam.state_summary(self._steam_root)
            payload["hosts_status"] = self.network.hosts_status()
            return payload

    def get_custom_downloader(self) -> dict[str, Any]:
        cfg = self.settings.get("custom_downloader")
        return cfg if isinstance(cfg, dict) else {}

    def set_custom_downloader(self, cfg: dict[str, Any]) -> dict[str, Any]:
        clean = {
            "name": str(cfg.get("name") or "自定义下载器").strip()[:60],
            "exe_path": str(cfg.get("exe_path") or "").strip(),
            "args_template": str(cfg.get("args_template") or '-x {threads} -d "{dir}" -o "{filename}" "{url}"').strip(),
        }
        self.settings.update({"custom_downloader": clean})
        return clean

    def games_catalog_payload(self) -> dict[str, Any]:
        custom_cfg = self.get_custom_downloader()
        return {
            "games": SUPPORTED_GAMES,
            "cdn_groups": PRESET_CDN_GROUPS,
            "downloaders": self.patch.detect_downloaders(custom_cfg),
            "custom_downloader": custom_cfg,
            "hosts_status": self.network.hosts_status(),
            "builtin_downloads": self.patch.list_downloads(),
        }

    def start_task(self, kind: str, fn: Callable[[TaskState], Any]) -> dict[str, Any]:
        task_id = secrets.token_hex(8)
        task = TaskState(id=task_id, kind=kind, message="正在准备…")
        with self._lock:
            self._tasks[task_id] = task
            if len(self._tasks) > 30:
                for k in list(self._tasks.keys())[:-30]:
                    self._tasks.pop(k, None)

        def _runner() -> None:
            try:
                task.result = fn(task)
                task.status = "done"
                if not task.message:
                    task.message = "完成"
            except Exception as exc:
                task.status = "error"
                task.error = str(exc)
                task.append_log(f"错误：{exc}")
                traceback.print_exc()

        threading.Thread(target=_runner, name=f"task-{kind}", daemon=True).start()
        return {"task_id": task_id}

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        with self._lock:
            t = self._tasks.get(task_id)
            return t.to_dict() if t else None
