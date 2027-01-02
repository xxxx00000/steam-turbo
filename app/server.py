"""Thin local loopback HTTP transport shell for Game & Steam Turbo."""

from __future__ import annotations

import json
import mimetypes
import secrets
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from app.service import TaskState, TurboService
from core import paths

_MIME_OVERRIDES = {
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".svg": "image/svg+xml",
}


def create_server(
    service: TurboService,
    *,
    host: str = "127.0.0.1",
    port: int = 0,
) -> tuple[ThreadingHTTPServer, str]:
    """Create loopback HTTP server with per-session token guard on all POST endpoints."""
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
            return json.loads(self.rfile.read(min(length, 2 * 1024 * 1024)).decode("utf-8"))

        def _serve_static(self, base_dir: Path, rel_path: str) -> None:
            target = (base_dir / rel_path.lstrip("/")).resolve()
            if not str(target).startswith(str(base_dir)) or not target.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
                return
            ctype = _MIME_OVERRIDES.get(target.suffix.lower()) or mimetypes.guess_type(str(target))[0]
            data = target.read_bytes()
            if target.name == "index.html":
                data = data.decode("utf-8").replace("__SESSION_TOKEN__", token).encode("utf-8")
            self._send_bytes(HTTPStatus.OK, ctype or "application/octet-stream", data)

        def do_GET(self) -> None:
            path = urlparse(self.path).path
            if path in ("/", "/index.html"):
                self._serve_static(web_root, "index.html")
                return
            if path.startswith("/web/"):
                self._serve_static(web_root, path[len("/web/"):])
                return
            if path.startswith("/assets/"):
                self._serve_static(assets_root, path[len("/assets/"):])
                return
            if path == "/api/bootstrap":
                self._send_json(HTTPStatus.OK, service.bootstrap_payload())
                return
            if path == "/api/monitor":
                self._send_json(HTTPStatus.OK, service.steam.monitor(service.steam_root))
                return
            if path == "/api/games/catalog":
                self._send_json(HTTPStatus.OK, service.games_catalog_payload())
                return
            if path == "/api/downloaders":
                self._send_json(HTTPStatus.OK, {"downloaders": service.patch.detect_downloaders(service.get_custom_downloader())})
                return
            if path == "/api/builtin-download/list":
                self._send_json(HTTPStatus.OK, {"downloads": service.patch.list_downloads()})
                return
            if path.startswith("/api/builtin-download/"):
                item = service.patch.get_download(path[len("/api/builtin-download/"):])
                self._send_json(HTTPStatus.OK if item else HTTPStatus.NOT_FOUND, item or {"error": "Download not found"})
                return
            if path.startswith("/api/task/"):
                task = service.get_task(path[len("/api/task/"):])
                self._send_json(HTTPStatus.OK if task else HTTPStatus.NOT_FOUND, task or {"error": "Task not found"})
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Unknown endpoint"})

        def do_POST(self) -> None:
            if self.headers.get("X-Session-Token") != token:
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "Invalid session token"})
                return
            path = urlparse(self.path).path
            try:
                body = self._read_json()
            except Exception:
                body = {}

            def _cb_for(task: TaskState):
                def _cb(done: int, total: int, msg: str) -> None:
                    task.progress_done = done
                    task.progress_total = total
                    task.append_log(msg)
                return _cb

            if path == "/api/scan":
                inc = bool(body.get("include_cdn_probe", True))
                self._send_json(HTTPStatus.OK, service.start_task("scan", lambda t: service.steam.inspect(service.steam_root, include_cdn_probe=inc, progress_cb=_cb_for(t))))
                return
            if path == "/api/benchmark":
                s = max(2, min(12, int(body.get("streams", 6))))
                d = max(2, min(8, int(body.get("duration_sec", 4))))
                self._send_json(HTTPStatus.OK, service.start_task("benchmark", lambda t: service.steam.benchmark(streams=s, duration_sec=d, progress_cb=_cb_for(t))))
                return
            if path == "/api/cdn-probe":
                self._send_json(HTTPStatus.OK, service.start_task("cdn_probe", lambda t: service.steam.probe_cdns(progress_cb=_cb_for(t))))
                return
            if path == "/api/apply":
                if not service.steam_root:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "未找到 Steam 安装目录"})
                    return
                auto = bool(body.get("auto_restart", True))
                self._send_json(HTTPStatus.OK, service.start_task("apply", lambda t: service.steam.apply(service.steam_root, body, auto_restart=auto, progress_cb=_cb_for(t))))  # type: ignore[arg-type]
                return
            if path == "/api/restore":
                if not service.steam_root:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "未找到 Steam 安装目录"})
                    return
                bid = str(body.get("backup_id", ""))
                auto = bool(body.get("auto_restart", True))
                self._send_json(HTTPStatus.OK, service.start_task("restore", lambda t: service.steam.restore(service.steam_root, bid, auto_restart=auto, progress_cb=_cb_for(t))))  # type: ignore[arg-type]
                return
            if path == "/api/preview-cfg":
                self._send_json(HTTPStatus.OK, {"content": service.steam.preview_cfg(body)})
                return
            if path == "/api/steam-path":
                try:
                    self._send_json(HTTPStatus.OK, service.set_steam_root(str(body.get("path", ""))))
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            if path == "/api/dns-compare":
                host_arg = str(body.get("host") or "dl.steam.clngaa.com").strip() or "dl.steam.clngaa.com"
                self._send_json(HTTPStatus.OK, service.steam.compare_dns(host_arg))
                return
            if path == "/api/tool":
                self._send_json(HTTPStatus.OK, service.steam.run_tool(str(body.get("action", "")), service.steam_root))
                return
            if path == "/api/games/monitor":
                sec = float(body.get("sample_sec") or 1.5)
                def _run_mon(t: TaskState) -> Any:
                    t.progress_done, t.progress_total = 1, 2
                    t.append_log("正在采样运行中的游戏进程、写盘速率与公网连接…")
                    res = service.network.diagnose_active_games(sample_sec=sec)
                    t.progress_done = 2
                    t.append_log("全游戏下载诊断完成。")
                    return res
                self._send_json(HTTPStatus.OK, service.start_task("game_monitor", _run_mon))
                return
            if path == "/api/games/resolve":
                def _run_res(t: TaskState) -> Any:
                    t.progress_done, t.progress_total = 1, 2
                    t.append_log("正在获取官方更新清单与直链…")
                    res = service.patch.resolve(
                        str(body.get("game_id") or "").strip(),
                        region=str(body.get("region") or "cn").strip(),
                        install_dir=str(body.get("install_dir") or "").strip(),
                        manual_url=str(body.get("manual_url") or "").strip(),
                        manual_md5=str(body.get("manual_md5") or "").strip(),
                        manual_sha256=str(body.get("manual_sha256") or "").strip(),
                    )
                    t.progress_done = 2
                    t.append_log(f"已解析 {len(res.get('packages') or [])} 个资源项。")
                    return res
                self._send_json(HTTPStatus.OK, service.start_task("game_resolve", _run_res))
                return
            if path == "/api/cdn-hosts/probe":
                raw_dom = body.get("domains") or []
                domains = [d.strip() for d in raw_dom.replace(",", "\n").splitlines() if d.strip()] if isinstance(raw_dom, str) else [str(d).strip() for d in raw_dom if str(d).strip()]
                test_url = str(body.get("test_url") or "").strip()
                self._send_json(HTTPStatus.OK, service.start_task("cdn_hosts_probe", lambda t: service.network.probe_cdn(domains, test_url=test_url, progress_cb=_cb_for(t))))
                return
            if path == "/api/cdn-hosts/apply":
                try:
                    pairs = [(str(e.get("ip", "")), str(e.get("host", ""))) for e in (body.get("entries") or []) if isinstance(e, dict)]
                    res = service.network.bind_hosts(pairs)
                    self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                return
            if path == "/api/cdn-hosts/clear":
                res = service.network.clear_hosts()
                self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
                return
            if path == "/api/downloaders/custom":
                saved = service.set_custom_downloader(body)
                self._send_json(HTTPStatus.OK, {"ok": True, "custom_downloader": saved, "downloaders": service.patch.detect_downloaders(saved)})
                return
            if path == "/api/downloaders/dispatch":
                try:
                    res = service.patch.dispatch(
                        str(body.get("downloader_id") or ""),
                        url=str(body.get("url") or "").strip(),
                        save_dir=str(body.get("save_dir") or "").strip(),
                        filename=str(body.get("filename") or "").strip(),
                        threads=int(body.get("threads") or 16),
                        custom_config=service.get_custom_downloader(),
                    )
                    self._send_json(HTTPStatus.OK, res)
                except Exception as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                return
            if path == "/api/builtin-download/start":
                try:
                    item = service.patch.start_download(
                        url=str(body.get("url") or "").strip(),
                        save_dir=str(body.get("save_dir") or "").strip(),
                        filename=str(body.get("filename") or "").strip(),
                        threads=int(body.get("threads") or 16),
                        md5=str(body.get("md5") or "").strip(),
                        sha256=str(body.get("sha256") or "").strip(),
                        pinned_ip=str(body.get("pinned_ip") or "").strip(),
                    )
                    self._send_json(HTTPStatus.OK, {"ok": True, "download": item})
                except Exception as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                return
            if path == "/api/builtin-download/cancel":
                self._send_json(HTTPStatus.OK, {"ok": service.patch.cancel_download(str(body.get("id") or "").strip())})
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Unknown POST endpoint"})

    return ThreadingHTTPServer((host, port), RequestHandler), token
