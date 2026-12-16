"""Local loopback REST API & static file server for Steam Turbo."""

from __future__ import annotations

import json
import mimetypes
import secrets
import threading
import time
import traceback
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from core import diagnostics, optimizer, paths, steam_env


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


class AppBackend:
    """Thread-safe backend orchestrating diagnostics, optimization, and live monitoring."""

    def __init__(self, steam_root_override: str | None = None) -> None:
        paths.ensure_runtime_dirs()
        self._lock = threading.RLock()
        self._tasks: dict[str, TaskState] = {}
        self._steam_override = steam_root_override or self._load_saved_steam_root()
        self._steam_root: Path | None = steam_env.detect_steam_root(self._steam_override)

    def _load_saved_steam_root(self) -> str | None:
        sf = paths.settings_file()
        if sf.is_file():
            try:
                data = json.loads(sf.read_text(encoding="utf-8"))
                return data.get("steam_root")
            except Exception:
                return None
        return None

    def _save_steam_root(self, root_str: str) -> None:
        paths.ensure_runtime_dirs()
        paths.settings_file().write_text(
            json.dumps({"steam_root": root_str}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    @property
    def steam_root(self) -> Path | None:
        return self._steam_root

    def set_steam_root(self, new_path: str) -> dict[str, Any]:
        with self._lock:
            resolved = steam_env.detect_steam_root(new_path)
            if not resolved:
                raise ValueError("所选目录未包含 steam.exe 或 config/config.vdf，请检查路径。")
            self._steam_override = str(resolved)
            self._steam_root = resolved
            self._save_steam_root(str(resolved))
            return self.bootstrap_payload()

    def bootstrap_payload(self) -> dict[str, Any]:
        with self._lock:
            if not self._steam_root:
                self._steam_root = steam_env.detect_steam_root(self._steam_override)
            root = self._steam_root
            vdf = steam_env.parse_config_vdf(root / "config" / "config.vdf") if root else {"exists": False}
            dev_cfg = steam_env.parse_steam_dev_cfg(root / "steam_dev.cfg") if root else {"exists": False}
            return {
                "ok": root is not None,
                "steam_root": str(root) if root else "",
                "steam_running": steam_env.is_steam_running() if root else False,
                "vdf_info": vdf,
                "dev_cfg": dev_cfg,
                "regions": steam_env.DOWNLOAD_REGIONS,
                "presets": optimizer.PRESETS,
                "convars_meta": steam_env.DEV_CFG_KEYS,
                "backups": optimizer.list_backups(),
                "admin_commands": optimizer.build_admin_commands(root),
            }

    def start_task(self, kind: str, fn: Callable[[TaskState], Any]) -> dict[str, Any]:
        task_id = secrets.token_hex(8)
        task = TaskState(id=task_id, kind=kind, message="正在准备...")
        with self._lock:
            self._tasks[task_id] = task
            # Prune old tasks
            if len(self._tasks) > 30:
                oldest = list(self._tasks.keys())[:-30]
                for k in oldest:
                    self._tasks.pop(k, None)

        def _runner() -> None:
            try:
                res = fn(task)
                task.result = res
                task.status = "done"
                if not task.message:
                    task.message = "完成"
            except Exception as exc:
                task.status = "error"
                task.error = str(exc)
                task.append_log(f"错误: {exc}")
                traceback.print_exc()

        threading.Thread(target=_runner, name=f"task-{kind}", daemon=True).start()
        return {"task_id": task_id}

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        with self._lock:
            t = self._tasks.get(task_id)
            return t.to_dict() if t else None


def create_server(
    backend: AppBackend,
    *,
    host: str = "127.0.0.1",
    port: int = 0,
) -> tuple[ThreadingHTTPServer, str]:
    """Create local loopback HTTP server with per-session CSRF/POST token."""
    token = secrets.token_hex(16)
    web_root = paths.web_dir().resolve()
    assets_root = paths.assets_dir().resolve()

    class RequestHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, status: int, payload: Any) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_bytes(self, status: int, content_type: str, data: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or "0")
            if length <= 0:
                return {}
            raw = self.rfile.read(min(length, 2 * 1024 * 1024))
            return json.loads(raw.decode("utf-8"))

        def _check_token(self) -> bool:
            return self.headers.get("X-Session-Token") == token

        def _serve_static(self, base_dir: Path, rel_path: str) -> None:
            target = (base_dir / rel_path.lstrip("/")).resolve()
            if not str(target).startswith(str(base_dir)) or not target.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
                return
            ctype, _ = mimetypes.guess_type(str(target))
            if target.suffix == ".js":
                ctype = "application/javascript; charset=utf-8"
            elif target.suffix == ".css":
                ctype = "text/css; charset=utf-8"
            elif target.suffix == ".html":
                ctype = "text/html; charset=utf-8"
            data = target.read_bytes()
            if target.name == "index.html":
                html = data.decode("utf-8").replace("__SESSION_TOKEN__", token)
                data = html.encode("utf-8")
            self._send_bytes(HTTPStatus.OK, ctype or "application/octet-stream", data)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            if path == "/" or path == "/index.html":
                self._serve_static(web_root, "index.html")
                return
            if path.startswith("/web/"):
                self._serve_static(web_root, path[len("/web/") :])
                return
            if path.startswith("/assets/"):
                self._serve_static(assets_root, path[len("/assets/") :])
                return
            if path == "/api/bootstrap":
                self._send_json(HTTPStatus.OK, backend.bootstrap_payload())
                return
            if path == "/api/monitor":
                self._send_json(HTTPStatus.OK, diagnostics.get_live_monitor(backend.steam_root))
                return
            if path.startswith("/api/task/"):
                tid = path[len("/api/task/") :]
                task = backend.get_task(tid)
                if not task:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Task not found"})
                    return
                self._send_json(HTTPStatus.OK, task)
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Unknown endpoint"})

        def do_POST(self) -> None:
            if not self._check_token():
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "Invalid session token"})
                return
            parsed = urlparse(self.path)
            path = parsed.path
            try:
                body = self._read_json()
            except Exception:
                body = {}

            if path == "/api/scan":
                include_probe = bool(body.get("include_cdn_probe", True))

                def _run(task: TaskState) -> Any:
                    def _cb(done: int, total: int, msg: str) -> None:
                        task.progress_done = done
                        task.progress_total = total
                        task.append_log(msg)

                    return diagnostics.run_full_diagnostics(
                        backend.steam_root,
                        include_cdn_probe=include_probe,
                        progress_cb=_cb,
                    )

                self._send_json(HTTPStatus.OK, backend.start_task("scan", _run))
                return

            if path == "/api/benchmark":
                streams = int(body.get("streams", 6))
                duration = int(body.get("duration_sec", 4))

                def _run(task: TaskState) -> Any:
                    def _cb(done: int, total: int, msg: str) -> None:
                        task.progress_done = done
                        task.progress_total = total
                        task.append_log(msg)

                    return diagnostics.run_dualstack_benchmark(
                        streams=max(2, min(12, streams)),
                        duration_sec=max(2, min(8, duration)),
                        progress_cb=_cb,
                    )

                self._send_json(HTTPStatus.OK, backend.start_task("benchmark", _run))
                return

            if path == "/api/cdn-probe":

                def _run(task: TaskState) -> Any:
                    def _cb(done: int, total: int, msg: str) -> None:
                        task.progress_done = done
                        task.progress_total = total
                        task.append_log(msg)

                    return diagnostics.probe_all_cdns(progress_cb=_cb)

                self._send_json(HTTPStatus.OK, backend.start_task("cdn_probe", _run))
                return

            if path == "/api/apply":
                if not backend.steam_root:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "未找到 Steam 安装目录"})
                    return
                auto_restart = bool(body.get("auto_restart", True))

                def _run(task: TaskState) -> Any:
                    def _cb(done: int, total: int, msg: str) -> None:
                        task.progress_done = done
                        task.progress_total = total
                        task.append_log(msg)

                    return optimizer.apply_optimization(
                        backend.steam_root,  # type: ignore[arg-type]
                        body,
                        auto_restart=auto_restart,
                        progress_cb=_cb,
                    )

                self._send_json(HTTPStatus.OK, backend.start_task("apply", _run))
                return

            if path == "/api/restore":
                if not backend.steam_root:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "未找到 Steam 安装目录"})
                    return
                backup_id = str(body.get("backup_id", ""))
                auto_restart = bool(body.get("auto_restart", True))

                def _run(task: TaskState) -> Any:
                    def _cb(done: int, total: int, msg: str) -> None:
                        task.progress_done = done
                        task.progress_total = total
                        task.append_log(msg)

                    return optimizer.restore_backup(
                        backend.steam_root,  # type: ignore[arg-type]
                        backup_id,
                        auto_restart=auto_restart,
                        progress_cb=_cb,
                    )

                self._send_json(HTTPStatus.OK, backend.start_task("restore", _run))
                return

            if path == "/api/preview-cfg":
                rendered = steam_env.render_steam_dev_cfg(body) if body.get("use_dev_cfg", True) else ""
                self._send_json(HTTPStatus.OK, {"content": rendered})
                return

            if path == "/api/steam-path":
                try:
                    data = backend.set_steam_root(str(body.get("path", "")))
                    self._send_json(HTTPStatus.OK, data)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            if path == "/api/dns-compare":
                host_arg = str(body.get("host") or "dl.steam.clngaa.com").strip() or "dl.steam.clngaa.com"
                self._send_json(HTTPStatus.OK, diagnostics.compare_dns_resolvers(host_arg))
                return

            if path == "/api/tool":
                action = str(body.get("action", ""))
                res = optimizer.run_tool_action(action, backend.steam_root)
                self._send_json(HTTPStatus.OK, res)
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Unknown POST endpoint"})

    server = ThreadingHTTPServer((host, port), RequestHandler)
    return server, token
