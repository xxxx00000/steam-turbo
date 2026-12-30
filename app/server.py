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

from core import cdn_hosts, diagnostics, downloaders, game_catalog, game_monitor, optimizer, paths, steam_env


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
        self.dl_manager = downloaders.BuiltinDownloadManager()
        self._steam_override = steam_root_override or self._load_saved_steam_root()
        self._steam_root: Path | None = steam_env.detect_steam_root(self._steam_override)

    def load_settings(self) -> dict[str, Any]:
        sf = paths.settings_file()
        if sf.is_file():
            try:
                data = json.loads(sf.read_text(encoding="utf-8"))
                return data if isinstance(data, dict) else {}
            except Exception:
                return {}
        return {}

    def update_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            paths.ensure_runtime_dirs()
            data = self.load_settings()
            data.update(patch)
            paths.settings_file().write_text(
                json.dumps(data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            return data

    def _load_saved_steam_root(self) -> str | None:
        return self.load_settings().get("steam_root")

    def _save_steam_root(self, root_str: str) -> None:
        self.update_settings({"steam_root": root_str})

    def get_custom_downloader(self) -> dict[str, Any]:
        cfg = self.load_settings().get("custom_downloader")
        return cfg if isinstance(cfg, dict) else {}

    def set_custom_downloader(self, cfg: dict[str, Any]) -> dict[str, Any]:
        clean = {
            "name": str(cfg.get("name") or "自定义下载器").strip()[:60],
            "exe_path": str(cfg.get("exe_path") or "").strip(),
            "args_template": str(cfg.get("args_template") or '-x {threads} -d "{dir}" -o "{filename}" "{url}"').strip(),
        }
        self.update_settings({"custom_downloader": clean})
        return clean

    def games_catalog_payload(self) -> dict[str, Any]:
        custom_cfg = self.get_custom_downloader()
        return {
            "games": game_catalog.SUPPORTED_GAMES,
            "cdn_groups": cdn_hosts.PRESET_CDN_GROUPS,
            "downloaders": downloaders.detect_downloaders(custom_cfg),
            "custom_downloader": custom_cfg,
            "hosts_status": cdn_hosts.get_hosts_status(),
            "builtin_downloads": self.dl_manager.list_all(),
        }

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
            if path == "/api/games/catalog":
                self._send_json(HTTPStatus.OK, backend.games_catalog_payload())
                return
            if path == "/api/downloaders":
                self._send_json(
                    HTTPStatus.OK,
                    {"downloaders": downloaders.detect_downloaders(backend.get_custom_downloader())},
                )
                return
            if path == "/api/builtin-download/list":
                self._send_json(HTTPStatus.OK, {"downloads": backend.dl_manager.list_all()})
                return
            if path.startswith("/api/builtin-download/"):
                did = path[len("/api/builtin-download/") :]
                item = backend.dl_manager.get(did)
                if not item:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Download not found"})
                    return
                self._send_json(HTTPStatus.OK, item)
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

            if path == "/api/games/monitor":
                sample_sec = float(body.get("sample_sec") or 1.5)

                def _run(task: TaskState) -> Any:
                    task.progress_done = 1
                    task.progress_total = 2
                    task.append_log("正在采样运行中的游戏进程、写盘速率与公网连接...")
                    res = game_monitor.scan_active_game_downloads(sample_sec=sample_sec)
                    task.progress_done = 2
                    task.append_log("全游戏下载诊断完成。")
                    return res

                self._send_json(HTTPStatus.OK, backend.start_task("game_monitor", _run))
                return

            if path == "/api/games/resolve":
                game_id = str(body.get("game_id") or "").strip()
                region = str(body.get("region") or "cn").strip()
                install_dir = str(body.get("install_dir") or "").strip()
                manual_url = str(body.get("manual_url") or "").strip()
                manual_md5 = str(body.get("manual_md5") or "").strip()
                manual_sha256 = str(body.get("manual_sha256") or "").strip()

                def _run(task: TaskState) -> Any:
                    task.progress_done = 1
                    task.progress_total = 2
                    task.append_log("正在获取官方更新清单与直链...")
                    res = game_catalog.resolve_game_packages(
                        game_id,
                        region=region,
                        install_dir=install_dir,
                        manual_url=manual_url,
                        manual_md5=manual_md5,
                        manual_sha256=manual_sha256,
                    )
                    task.progress_done = 2
                    task.append_log(f"已解析 {len(res.get('packages') or [])} 个资源项。")
                    return res

                self._send_json(HTTPStatus.OK, backend.start_task("game_resolve", _run))
                return

            if path == "/api/cdn-hosts/probe":
                raw_domains = body.get("domains") or []
                if isinstance(raw_domains, str):
                    domains = [d.strip() for d in raw_domains.replace(",", "\n").splitlines() if d.strip()]
                else:
                    domains = [str(d).strip() for d in raw_domains if str(d).strip()]
                test_url = str(body.get("test_url") or "").strip()

                def _run(task: TaskState) -> Any:
                    def _cb(done: int, total: int, msg: str) -> None:
                        task.progress_done = done
                        task.progress_total = total
                        task.append_log(msg)

                    return cdn_hosts.probe_cdn_domain(domains, test_url=test_url, progress_cb=_cb)

                self._send_json(HTTPStatus.OK, backend.start_task("cdn_hosts_probe", _run))
                return

            if path == "/api/cdn-hosts/apply":
                raw_entries = body.get("entries") or []
                try:
                    pairs = [(str(e.get("ip", "")), str(e.get("host", ""))) for e in raw_entries if isinstance(e, dict)]
                    res = cdn_hosts.write_managed_hosts(pairs)
                    self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                return

            if path == "/api/cdn-hosts/clear":
                res = cdn_hosts.clear_managed_hosts()
                self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
                return

            if path == "/api/downloaders/custom":
                saved = backend.set_custom_downloader(body)
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "custom_downloader": saved,
                        "downloaders": downloaders.detect_downloaders(saved),
                    },
                )
                return

            if path == "/api/downloaders/dispatch":
                try:
                    res = downloaders.dispatch_to_external_downloader(
                        str(body.get("downloader_id") or ""),
                        url=str(body.get("url") or "").strip(),
                        save_dir=str(body.get("save_dir") or "").strip(),
                        filename=str(body.get("filename") or "").strip(),
                        threads=int(body.get("threads") or 16),
                        custom_config=backend.get_custom_downloader(),
                    )
                    self._send_json(HTTPStatus.OK, res)
                except Exception as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                return

            if path == "/api/builtin-download/start":
                try:
                    task_obj = backend.dl_manager.start(
                        url=str(body.get("url") or "").strip(),
                        save_dir=str(body.get("save_dir") or "").strip(),
                        filename=str(body.get("filename") or "").strip(),
                        threads=int(body.get("threads") or 16),
                        expected_md5=str(body.get("md5") or "").strip(),
                        expected_sha256=str(body.get("sha256") or "").strip(),
                        pinned_ip=str(body.get("pinned_ip") or "").strip(),
                    )
                    self._send_json(HTTPStatus.OK, {"ok": True, "download": task_obj.to_dict()})
                except Exception as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                return

            if path == "/api/builtin-download/cancel":
                did = str(body.get("id") or "").strip()
                ok = backend.dl_manager.cancel(did)
                self._send_json(HTTPStatus.OK, {"ok": ok})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Unknown POST endpoint"})

    server = ThreadingHTTPServer((host, port), RequestHandler)
    return server, token
