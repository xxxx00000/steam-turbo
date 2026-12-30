"""Universal multi-thread downloader adapters and built-in zero-dependency Range engine."""

from __future__ import annotations

import concurrent.futures
import hashlib
import http.client
import json
import os
import secrets
import shlex
import shutil
import socket
import ssl
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core import cdn_hosts


def _find_exe_candidates(names: list[str], extra_paths: list[Path]) -> str | None:
    for n in names:
        hit = shutil.which(n)
        if hit:
            return hit
    for p in extra_paths:
        if p.is_file():
            return str(p)
    return None


def _check_motrix_rpc(endpoint: str = "http://127.0.0.1:16800/jsonrpc", timeout: float = 0.8) -> bool:
    payload = json.dumps({"jsonrpc": "2.0", "id": "gt", "method": "aria2.getVersion"}).encode("utf-8")
    req = urllib.request.Request(endpoint, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def _read_reg_idm_path() -> list[Path]:
    out: list[Path] = []
    if os.name != "nt":
        return out
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\DownloadManager") as key:
            val, _ = winreg.QueryValueEx(key, "ExePath")
            if val:
                out.append(Path(str(val)))
    except OSError:
        pass
    return out


def detect_downloaders(custom_config: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Auto-detect built-in engine and installed external multi-thread downloaders."""
    pf = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
    pfx86 = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
    local_prog = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs"

    items: list[dict[str, Any]] = [
        {
            "id": "builtin",
            "name": "内置极速多线程引擎",
            "available": True,
            "kind": "builtin",
            "exe_path": "",
            "recommended": True,
            "supports_auto_verify": True,
            "notes": "零依赖原生 HTTP Range 分块（4–32 线程），支持指定 CDN IP 直连与自动 MD5/SHA256 校验。",
        }
    ]

    aria2_exe = _find_exe_candidates(
        ["aria2c.exe", "aria2c"],
        [pf / "aria2" / "aria2c.exe", local_prog / "aria2" / "aria2c.exe"],
    )
    items.append(
        {
            "id": "aria2c",
            "name": "aria2c",
            "available": bool(aria2_exe),
            "kind": "cli",
            "exe_path": aria2_exe or "",
            "notes": "经典开源多线程命令行下载器，支持完整参数自动派发。",
        }
    )

    idm_exe = _find_exe_candidates(
        ["IDMan.exe"],
        _read_reg_idm_path() + [pfx86 / "Internet Download Manager" / "IDMan.exe", pf / "Internet Download Manager" / "IDMan.exe"],
    )
    items.append(
        {
            "id": "idm",
            "name": "Internet Download Manager (IDM)",
            "available": bool(idm_exe),
            "kind": "cli",
            "exe_path": idm_exe or "",
            "notes": "自动传入直链、目录与文件名加入下载队列。",
        }
    )

    motrix_up = _check_motrix_rpc()
    items.append(
        {
            "id": "motrix_rpc",
            "name": "Motrix (JSON-RPC 16800)",
            "available": motrix_up,
            "kind": "rpc",
            "exe_path": "http://127.0.0.1:16800/jsonrpc" if motrix_up else "",
            "notes": "需先启动 Motrix；通过本机 aria2 JSON-RPC 接口静默添加多线程任务。",
        }
    )

    ghost_exe = _find_exe_candidates(
        ["Ghost-Downloader-3.exe"],
        [
            local_prog / "Ghost Downloader" / "Ghost-Downloader-3.exe",
            pf / "Ghost Downloader" / "Ghost-Downloader-3.exe",
        ],
    )
    items.append(
        {
            "id": "ghost",
            "name": "Ghost-Downloader-3",
            "available": bool(ghost_exe),
            "kind": "gui_clipboard",
            "exe_path": ghost_exe or "",
            "notes": "GUI 客户端：自动唤起软件、复制直链到剪贴板并打开目标保存目录。",
        }
    )

    fdm_exe = _find_exe_candidates(
        ["fdm.exe"],
        [pf / "Softdeluxe" / "Free Download Manager" / "fdm.exe", local_prog / "Free Download Manager" / "fdm.exe"],
    )
    items.append(
        {
            "id": "fdm",
            "name": "Free Download Manager (FDM)",
            "available": bool(fdm_exe),
            "kind": "cli",
            "exe_path": fdm_exe or "",
            "notes": "唤起 FDM 并直接传递下载 URL。",
        }
    )

    ndm_exe = _find_exe_candidates(
        ["NeatDM.exe"],
        [pfx86 / "Neat Download Manager" / "NeatDM.exe", pf / "Neat Download Manager" / "NeatDM.exe"],
    )
    items.append(
        {
            "id": "ndm",
            "name": "Neat Download Manager (NDM)",
            "available": bool(ndm_exe),
            "kind": "gui_clipboard",
            "exe_path": ndm_exe or "",
            "notes": "自动唤起 NDM、复制直链并打开保存目录。",
        }
    )

    abdm_exe = _find_exe_candidates(
        ["ABDownloadManager.exe"],
        [local_prog / "ABDownloadManager" / "ABDownloadManager.exe", pf / "ABDownloadManager" / "ABDownloadManager.exe"],
    )
    items.append(
        {
            "id": "abdm",
            "name": "AB Download Manager",
            "available": bool(abdm_exe),
            "kind": "gui_clipboard",
            "exe_path": abdm_exe or "",
            "notes": "自动唤起 ABDM、复制直链并打开保存目录。",
        }
    )

    custom_exe = str((custom_config or {}).get("exe_path") or "").strip()
    custom_args = str((custom_config or {}).get("args_template") or "").strip()
    items.append(
        {
            "id": "custom",
            "name": str((custom_config or {}).get("name") or "自定义下载器模板"),
            "available": bool(custom_exe and Path(custom_exe).is_file()),
            "kind": "custom",
            "exe_path": custom_exe,
            "args_template": custom_args or '-x {threads} -d "{dir}" -o "{filename}" "{url}"',
            "notes": "支持占位符: {url} {dir} {filename} {threads}（安全参数列表调用，无 shell 注入）。",
        }
    )
    return items


def build_downloader_command(
    downloader_id: str,
    exe_path: str,
    *,
    url: str,
    save_dir: str,
    filename: str,
    threads: int = 16,
    args_template: str = "",
) -> list[str]:
    """Pure function building safe argv list (shell=False) for external downloaders."""
    did = (downloader_id or "").strip().lower()
    if not url.startswith(("http://", "https://")):
        raise ValueError("仅支持 http:// 或 https:// 直链。")
    safe_threads = max(1, min(64, int(threads)))
    safe_name = Path(filename).name if filename else "download.bin"

    if did == "aria2c":
        return [
            exe_path,
            "-x", str(min(16, safe_threads)),
            "-s", str(safe_threads),
            "-k", "4M",
            "-c",
            "-d", save_dir,
            "-o", safe_name,
            url,
        ]
    if did == "idm":
        return [exe_path, "/d", url, "/p", save_dir, "/f", safe_name, "/n"]
    if did == "fdm":
        return [exe_path, url]
    if did == "custom":
        tpl = (args_template or '"{url}"').strip()
        raw_tokens = shlex.split(tpl, posix=False)
        args: list[str] = []
        for tok in raw_tokens:
            # Strip matching surrounding quotes after placeholder substitution
            unq = tok[1:-1] if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in ('"', "'") else tok
            replaced = (
                unq.replace("{url}", url)
                .replace("{dir}", save_dir)
                .replace("{filename}", safe_name)
                .replace("{threads}", str(safe_threads))
            )
            args.append(replaced)
        return [exe_path] + args
    return [exe_path]


def copy_to_clipboard(text: str) -> bool:
    if os.name == "nt":
        try:
            subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", "Set-Clipboard -Value ([Console]::In.ReadToEnd())"],
                input=text,
                text=True,
                encoding="utf-8",
                timeout=4,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return True
        except Exception:
            return False
    return False


def open_folder(path_str: str) -> bool:
    p = Path(path_str)
    if not p.exists():
        return False
    if os.name == "nt":
        try:
            os.startfile(str(p))  # type: ignore[attr-defined]
            return True
        except OSError:
            return False
    return False


def dispatch_to_external_downloader(
    downloader_id: str,
    *,
    url: str,
    save_dir: str,
    filename: str = "",
    threads: int = 16,
    custom_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Dispatch a download task to a detected external downloader or copy URL."""
    did = (downloader_id or "").strip().lower()
    if not url.startswith(("http://", "https://")):
        raise ValueError("请输入有效的 http:// 或 https:// 直链。")
    safe_name = Path(filename).name if filename else (Path(urllib.parse.urlparse(url).path).name or "download.bin")
    target_dir = save_dir or str(Path.home() / "Downloads")

    if did == "copy":
        copied = copy_to_clipboard(url)
        return {"ok": copied, "message": "直链已复制到剪贴板。" if copied else "复制失败，请手动复制。"}

    if did == "open_dir":
        Path(target_dir).mkdir(parents=True, exist_ok=True)
        opened = open_folder(target_dir)
        return {"ok": opened, "message": f"已打开目录: {target_dir}" if opened else "无法打开目录。"}

    detected = {d["id"]: d for d in detect_downloaders(custom_config)}
    meta = detected.get(did)
    if not meta or not meta["available"]:
        raise ValueError(f"未检测到下载器 {did}，请确认已安装或先启动对应软件。")

    Path(target_dir).mkdir(parents=True, exist_ok=True)

    if did == "motrix_rpc":
        rpc_body = json.dumps(
            {
                "jsonrpc": "2.0",
                "id": secrets.token_hex(4),
                "method": "aria2.addUri",
                "params": [
                    [url],
                    {
                        "dir": target_dir,
                        "out": safe_name,
                        "split": str(max(1, min(64, threads))),
                        "max-connection-per-server": str(max(1, min(16, threads))),
                    },
                ],
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            "http://127.0.0.1:16800/jsonrpc",
            data=rpc_body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            res = json.loads(resp.read().decode("utf-8", errors="replace"))
        return {"ok": True, "message": f"已提交到 Motrix 队列（GID: {res.get('result', '')}）。"}

    cmd = build_downloader_command(
        did,
        meta["exe_path"],
        url=url,
        save_dir=target_dir,
        filename=safe_name,
        threads=threads,
        args_template=meta.get("args_template", ""),
    )
    creationflags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    if meta["kind"] == "gui_clipboard":
        copy_to_clipboard(url)
        subprocess.Popen(cmd, shell=False, creationflags=creationflags)
        open_folder(target_dir)
        return {
            "ok": True,
            "message": f"已唤起 {meta['name']}，直链已自动复制到剪贴板并打开目标目录（粘贴新建任务即可）。",
        }

    subprocess.Popen(cmd, shell=False, creationflags=creationflags)
    return {
        "ok": True,
        "message": f"已调用 {meta['name']} 开始下载：{safe_name}",
    }


# ---------- Built-in zero-dependency multi-thread Range download engine ----------

def _open_connection(url: str, pinned_ip: str = "", timeout: float = 12.0) -> tuple[http.client.HTTPConnection, str]:
    parsed = urllib.parse.urlparse(url)
    host = parsed.hostname
    if not host:
        raise ValueError(f"无效 URL: {url}")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    connect_target = cdn_hosts.validate_ipv4(pinned_ip) if pinned_ip else host

    raw_sock = socket.create_connection((connect_target, port), timeout=timeout)
    raw_sock.settimeout(timeout)
    if parsed.scheme == "https":
        ctx = ssl.create_default_context()
        tls_sock = ctx.wrap_socket(raw_sock, server_hostname=host)
        conn: http.client.HTTPConnection = http.client.HTTPSConnection(host, port, timeout=timeout, context=ctx)
        conn.sock = tls_sock
    else:
        conn = http.client.HTTPConnection(host, port, timeout=timeout)
        conn.sock = raw_sock
    return conn, path


@dataclass
class BuiltinDownloadTask:
    id: str
    url: str
    save_dir: str
    filename: str
    threads: int = 16
    expected_md5: str = ""
    expected_sha256: str = ""
    pinned_ip: str = ""
    status: str = "probing"  # probing | downloading | verifying | done | cancelled | error
    total_bytes: int = 0
    downloaded_bytes: int = 0
    speed_mbs: float = 0.0
    eta_sec: float | None = None
    supports_range: bool = False
    verify_result: str = ""
    error: str = ""
    final_path: str = ""
    created_at: float = field(default_factory=time.time)
    _cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _samples: deque[tuple[float, int]] = field(default_factory=deque, repr=False)

    def add_progress(self, n: int) -> None:
        now = time.monotonic()
        with self._lock:
            self.downloaded_bytes += n
            self._samples.append((now, n))
            cutoff = now - 1.5
            while self._samples and self._samples[0][0] < cutoff:
                self._samples.popleft()
            if len(self._samples) >= 2:
                dt = max(0.05, now - self._samples[0][0])
                window_bytes = sum(s[1] for s in self._samples)
                self.speed_mbs = round((window_bytes / dt) / (1024 * 1024), 2)
                if self.total_bytes > self.downloaded_bytes and self.speed_mbs > 0.01:
                    self.eta_sec = round(((self.total_bytes - self.downloaded_bytes) / (1024 * 1024)) / self.speed_mbs, 1)
                else:
                    self.eta_sec = 0.0 if self.total_bytes and self.downloaded_bytes >= self.total_bytes else None

    def cancel(self) -> None:
        self._cancel_event.set()
        if self.status in ("probing", "downloading"):
            self.status = "cancelled"

    def to_dict(self) -> dict[str, Any]:
        pct = 0.0
        if self.total_bytes > 0:
            pct = round(min(100.0, (self.downloaded_bytes / self.total_bytes) * 100.0), 1)
        return {
            "id": self.id,
            "url": self.url,
            "save_dir": self.save_dir,
            "filename": self.filename,
            "threads": self.threads,
            "pinned_ip": self.pinned_ip,
            "expected_md5": self.expected_md5,
            "expected_sha256": self.expected_sha256,
            "status": self.status,
            "total_bytes": self.total_bytes,
            "downloaded_bytes": self.downloaded_bytes,
            "percent": pct,
            "speed_mbs": self.speed_mbs,
            "speed_mbps": round(self.speed_mbs * 8.0, 1),
            "eta_sec": self.eta_sec,
            "supports_range": self.supports_range,
            "verify_result": self.verify_result,
            "error": self.error,
            "final_path": self.final_path,
        }


def _probe_download_target(url: str, pinned_ip: str = "") -> tuple[str, int, bool]:
    """Follow redirects (up to 5) and detect total content length + Range support."""
    cur_url = url
    for _ in range(5):
        parsed = urllib.parse.urlparse(cur_url)
        host = parsed.hostname or ""
        conn, path = _open_connection(cur_url, pinned_ip=pinned_ip, timeout=10.0)
        try:
            conn.request("GET", path, headers={"Host": host, "Range": "bytes=0-0", "User-Agent": "GameSteamTurbo/2.0"})
            resp = conn.getresponse()
            if resp.status in (301, 302, 303, 307, 308) and resp.getheader("Location"):
                cur_url = urllib.parse.urljoin(cur_url, resp.getheader("Location") or "")
                pinned_ip = ""  # redirected host may differ
                continue
            if resp.status == 206:
                cr = resp.getheader("Content-Range") or ""
                if "/" in cr:
                    tail = cr.rsplit("/", 1)[-1].strip()
                    if tail.isdigit():
                        return cur_url, int(tail), True
            cl = resp.getheader("Content-Length")
            total = int(cl) if cl and cl.isdigit() else 0
            supports = "bytes" in (resp.headers.get("Accept-Ranges") or "").lower()
            return cur_url, total, supports and total > 0
        finally:
            try:
                conn.close()
            except Exception:
                pass
    return cur_url, 0, False


def _verify_file_hashes(path: Path, expected_md5: str, expected_sha256: str) -> tuple[bool, str]:
    want_md5 = (expected_md5 or "").strip().lower()
    want_sha = (expected_sha256 or "").strip().lower()
    if not want_md5 and not want_sha:
        return True, "未提供校验值，跳过校验"

    h_md5 = hashlib.md5() if want_md5 else None
    h_sha = hashlib.sha256() if want_sha else None
    with path.open("rb") as fh:
        while True:
            buf = fh.read(1024 * 1024)
            if not buf:
                break
            if h_md5:
                h_md5.update(buf)
            if h_sha:
                h_sha.update(buf)

    if h_md5 and h_md5.hexdigest().lower() != want_md5:
        return False, f"MD5 校验失败（期望 {want_md5}，实际 {h_md5.hexdigest()}）"
    if h_sha and h_sha.hexdigest().lower() != want_sha:
        return False, f"SHA256 校验失败（期望 {want_sha}，实际 {h_sha.hexdigest()}）"
    if h_md5 and h_sha:
        return True, "MD5 & SHA256 校验通过"
    return True, "MD5 校验通过" if h_md5 else "SHA256 校验通过"


def _compute_chunks(total_bytes: int, threads: int, min_chunk: int = 262144) -> list[tuple[int, int]]:
    """Split [0, total_bytes - 1] into non-overlapping inclusive byte ranges."""
    if total_bytes <= 0:
        return []
    n = max(1, min(threads, max(1, total_bytes // min_chunk)))
    base_size = total_bytes // n
    ranges: list[tuple[int, int]] = []
    pos = 0
    for i in range(n):
        end = total_bytes - 1 if i == n - 1 else pos + base_size - 1
        ranges.append((pos, end))
        pos = end + 1
    return ranges


class BuiltinDownloadManager:
    """Thread-safe manager for built-in multi-thread Range downloads."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._tasks: dict[str, BuiltinDownloadTask] = {}

    def start(
        self,
        *,
        url: str,
        save_dir: str,
        filename: str = "",
        threads: int = 16,
        expected_md5: str = "",
        expected_sha256: str = "",
        pinned_ip: str = "",
    ) -> BuiltinDownloadTask:
        if not url.startswith(("http://", "https://")):
            raise ValueError("仅支持 http:// 或 https:// 直链。")
        if pinned_ip:
            pinned_ip = cdn_hosts.validate_ipv4(pinned_ip)

        safe_threads = max(1, min(32, int(threads)))
        target_dir = Path(save_dir or (Path.home() / "Downloads"))
        safe_name = Path(filename).name if filename else (Path(urllib.parse.urlparse(url).path).name or "download.bin")

        tid = secrets.token_hex(6)
        task = BuiltinDownloadTask(
            id=tid,
            url=url,
            save_dir=str(target_dir),
            filename=safe_name,
            threads=safe_threads,
            expected_md5=expected_md5.strip().lower(),
            expected_sha256=expected_sha256.strip().lower(),
            pinned_ip=pinned_ip,
        )
        with self._lock:
            self._tasks[tid] = task
            if len(self._tasks) > 30:
                oldest = list(self._tasks.keys())[:-30]
                for k in oldest:
                    self._tasks.pop(k, None)

        threading.Thread(target=self._run_task, args=(task,), name=f"gt-dl-{tid}", daemon=True).start()
        return task

    def get(self, task_id: str) -> dict[str, Any] | None:
        with self._lock:
            t = self._tasks.get(task_id)
            return t.to_dict() if t else None

    def list_all(self) -> list[dict[str, Any]]:
        with self._lock:
            return [t.to_dict() for t in sorted(self._tasks.values(), key=lambda x: x.created_at, reverse=True)]

    def cancel(self, task_id: str) -> bool:
        with self._lock:
            t = self._tasks.get(task_id)
        if not t:
            return False
        t.cancel()
        return True

    def _run_task(self, task: BuiltinDownloadTask) -> None:
        target_dir = Path(task.save_dir)
        target_dir.mkdir(parents=True, exist_ok=True)
        final_path = target_dir / task.filename
        part_path = target_dir / f"{task.filename}.gtpart"
        meta_path = target_dir / f"{task.filename}.gtmeta.json"
        task.final_path = str(final_path)

        try:
            effective_url, total_bytes, supports_range = _probe_download_target(task.url, pinned_ip=task.pinned_ip)
            task.total_bytes = total_bytes
            task.supports_range = supports_range
            if task._cancel_event.is_set():
                task.status = "cancelled"
                return

            # If URL redirected to a different hostname, drop pinned_ip to match SNI/host
            if urllib.parse.urlparse(effective_url).hostname != urllib.parse.urlparse(task.url).hostname:
                effective_pinned = ""
            else:
                effective_pinned = task.pinned_ip

            task.status = "downloading"
            effective_host = urllib.parse.urlparse(effective_url).hostname or ""

            if supports_range and total_bytes > 0:
                chunks = _compute_chunks(total_bytes, task.threads)
                # Pre-allocate file before concurrent workers open independent handles
                with part_path.open("wb") as fh:
                    fh.truncate(total_bytes)
                meta_path.write_text(
                    json.dumps(
                        {
                            "url": effective_url,
                            "total_bytes": total_bytes,
                            "chunks": chunks,
                        }
                    ),
                    encoding="utf-8",
                )

                def _worker(byte_range: tuple[int, int]) -> None:
                    start, end = byte_range
                    retries = 3
                    pos = start
                    while pos <= end:
                        if task._cancel_event.is_set():
                            return
                        conn: http.client.HTTPConnection | None = None
                        try:
                            conn, req_path = _open_connection(effective_url, pinned_ip=effective_pinned, timeout=15.0)
                            conn.request(
                                "GET",
                                req_path,
                                headers={
                                    "Host": effective_host,
                                    "Range": f"bytes={pos}-{end}",
                                    "User-Agent": "GameSteamTurbo/2.0",
                                },
                            )
                            resp = conn.getresponse()
                            if resp.status not in (200, 206):
                                raise IOError(f"HTTP {resp.status}")
                            # Each worker opens its own handle to avoid seek races on Windows
                            with part_path.open("r+b") as out_fh:
                                out_fh.seek(pos)
                                while pos <= end:
                                    if task._cancel_event.is_set():
                                        return
                                    to_read = min(131072, end - pos + 1)
                                    data = resp.read(to_read)
                                    if not data:
                                        break
                                    out_fh.write(data)
                                    pos += len(data)
                                    task.add_progress(len(data))
                            if pos <= end:
                                raise IOError(f"分块提前断开 ({pos}/{end})")
                        except Exception:
                            retries -= 1
                            if retries <= 0 or task._cancel_event.is_set():
                                raise
                            time.sleep(0.5)
                        finally:
                            if conn is not None:
                                try:
                                    conn.close()
                                except Exception:
                                    pass

                with concurrent.futures.ThreadPoolExecutor(max_workers=len(chunks)) as ex:
                    futs = [ex.submit(_worker, r) for r in chunks]
                    for fut in concurrent.futures.as_completed(futs):
                        fut.result()
            else:
                # Single-stream fallback
                conn, req_path = _open_connection(effective_url, pinned_ip=effective_pinned, timeout=20.0)
                try:
                    conn.request("GET", req_path, headers={"Host": effective_host, "User-Agent": "GameSteamTurbo/2.0"})
                    resp = conn.getresponse()
                    if resp.status != 200:
                        raise IOError(f"HTTP {resp.status}")
                    cl = resp.getheader("Content-Length")
                    if cl and cl.isdigit():
                        task.total_bytes = int(cl)
                    with part_path.open("wb") as out_fh:
                        while True:
                            if task._cancel_event.is_set():
                                return
                            data = resp.read(131072)
                            if not data:
                                break
                            out_fh.write(data)
                            task.add_progress(len(data))
                finally:
                    try:
                        conn.close()
                    except Exception:
                        pass

            if task._cancel_event.is_set():
                task.status = "cancelled"
                return

            task.status = "verifying"
            ok, msg = _verify_file_hashes(part_path, task.expected_md5, task.expected_sha256)
            task.verify_result = msg
            if not ok:
                task.status = "error"
                task.error = msg
                return

            os.replace(part_path, final_path)
            meta_path.unlink(missing_ok=True)
            task.speed_mbs = 0.0
            task.eta_sec = 0.0
            task.status = "done"
        except Exception as exc:
            if task._cancel_event.is_set():
                task.status = "cancelled"
            else:
                task.status = "error"
                task.error = str(exc)
