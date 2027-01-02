"""Shared platform I/O deep module, Port seam, TTL-cached Geo lookup, and SettingsStore."""

from __future__ import annotations

import ctypes
import gzip
import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Protocol

from core import paths

CREATE_NO_WINDOW = 0x08000000
PUBLIC_DNS_SERVERS = ("223.5.5.5", "119.29.29.29")

_HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)(?!-)[A-Za-z0-9-]{1,63}(?<!-)(\.(?!-)[A-Za-z0-9-]{1,63}(?<!-))*$"
)


def validate_hostname(host: str) -> str:
    cleaned = (host or "").strip().lower().rstrip(".")
    if not cleaned or not _HOSTNAME_RE.match(cleaned):
        raise ValueError(f"非法域名: {host!r}")
    return cleaned


def validate_ipv4(ip: str) -> str:
    cleaned = (ip or "").strip()
    try:
        addr = ipaddress.IPv4Address(cleaned)
    except ipaddress.AddressValueError as exc:
        raise ValueError(f"非法 IPv4 地址: {ip!r}") from exc
    if addr.is_unspecified or addr.is_multicast:
        raise ValueError(f"不可用于 hosts 的 IPv4 地址: {cleaned}")
    return str(addr)


def is_public_ip(ip_str: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return not (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
    )


def isp_family(isp: str) -> str:
    low = (isp or "").lower()
    if any(k in low for k in ("unicom", "china169", "联通")):
        return "unicom"
    if any(k in low for k in ("telecom", "chinanet", "电信")):
        return "telecom"
    if any(k in low for k in ("mobile", "cmcc", "移动")):
        return "mobile"
    return "other"


def open_pinned_http(
    url: str,
    pinned_ip: str = "",
    timeout: float = 12.0,
) -> tuple[http.client.HTTPConnection, str, str]:
    """Open an HTTP/HTTPS connection optionally pinned to a specific IPv4 with TLS SNI.

    Returns (connection, request_path, host_header).
    """
    parsed = urllib.parse.urlparse(url)
    host = parsed.hostname
    if not host:
        raise ValueError(f"无效 URL: {url}")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    connect_target = validate_ipv4(pinned_ip) if pinned_ip else host

    raw_sock = socket.create_connection((connect_target, port), timeout=timeout)
    raw_sock.settimeout(timeout)
    if parsed.scheme == "https":
        ctx = ssl.create_default_context()
        tls_sock = ctx.wrap_socket(raw_sock, server_hostname=host)
        conn: http.client.HTTPConnection = http.client.HTTPSConnection(
            host, port, timeout=timeout, context=ctx
        )
        conn.sock = tls_sock
    else:
        conn = http.client.HTTPConnection(host, port, timeout=timeout)
        conn.sock = raw_sock
    return conn, path, host


class SettingsStore:
    """Thread-safe merged JSON settings store rooted at paths.settings_file()."""

    def __init__(self, settings_path: Path | None = None) -> None:
        self._explicit_path = settings_path
        self._lock = threading.RLock()

    @property
    def path(self) -> Path:
        return self._explicit_path if self._explicit_path is not None else paths.settings_file()

    def load(self) -> dict[str, Any]:
        with self._lock:
            p = self.path
            if p.is_file():
                try:
                    data = json.loads(p.read_text(encoding="utf-8"))
                    return data if isinstance(data, dict) else {}
                except Exception:
                    return {}
            return {}

    def get(self, key: str, default: Any = None) -> Any:
        return self.load().get(key, default)

    def update(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            if self._explicit_path is None:
                paths.ensure_runtime_dirs()
            else:
                self._explicit_path.parent.mkdir(parents=True, exist_ok=True)
            data = self.load()
            data.update(patch)
            self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            return data


class PlatformPort(Protocol):
    """Seam abstracting OS, network, DNS, Geo, HTTP, and desktop side effects."""

    def run_powershell(self, script: str, timeout: int = 12) -> str: ...
    def run_cmd(self, args: list[str], timeout: int = 8) -> str: ...
    def resolve_ipv4_multi_dns(self, domain: str, dns_servers: tuple[str, ...] = PUBLIC_DNS_SERVERS) -> list[str]: ...
    def tcp_rtt_ms(self, ip: str, port: int = 443, timeout: float = 2.5) -> float | None: ...
    def probe_tcp_tls(self, host: str, port: int, family: socket.AddressFamily, use_tls: bool, timeout: float = 2.5) -> dict[str, Any]: ...
    def lookup_geo(self, ips: list[str], timeout: float = 4.0) -> tuple[dict[str, Any] | None, dict[str, dict[str, Any]]]: ...
    def http_get_bytes(self, url: str, timeout: float = 8.0) -> bytes: ...
    def open_pinned_http(self, url: str, pinned_ip: str = "", timeout: float = 12.0) -> tuple[http.client.HTTPConnection, str, str]: ...
    def is_admin(self) -> bool: ...
    def flush_dns(self) -> tuple[bool, str]: ...
    def run_elevated_ps(self, script_content: str) -> tuple[bool, int | None, str]: ...
    def copy_clipboard(self, text: str) -> bool: ...
    def open_path(self, path_or_uri: str) -> bool: ...


class WindowsPlatformAdapter:
    """Production adapter with TTL-cached Geo lookups and safe no-window subprocess calls."""

    def __init__(self, geo_ttl_sec: float = 300.0) -> None:
        self._geo_ttl = geo_ttl_sec
        self._geo_lock = threading.Lock()
        self._my_ip_cache: tuple[float, dict[str, Any]] | None = None
        self._geo_cache: dict[str, tuple[float, dict[str, Any]]] = {}

    def run_powershell(self, script: str, timeout: int = 12) -> str:
        if os.name != "nt":
            return ""
        wrapped = (
            "[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false); "
            "$ProgressPreference = 'SilentlyContinue'; "
            + script
        )
        try:
            proc = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", wrapped],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                creationflags=CREATE_NO_WINDOW,
            )
            return proc.stdout.strip()
        except Exception:
            return ""

    def run_cmd(self, args: list[str], timeout: int = 8) -> str:
        try:
            proc = subprocess.run(
                args,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                creationflags=CREATE_NO_WINDOW,
            )
            return proc.stdout.strip()
        except Exception:
            return ""

    def resolve_ipv4_multi_dns(
        self,
        domain: str,
        dns_servers: tuple[str, ...] = PUBLIC_DNS_SERVERS,
    ) -> list[str]:
        found: set[str] = set()
        try:
            for info in socket.getaddrinfo(domain, None, socket.AF_INET):
                found.add(info[4][0])
        except OSError:
            pass

        if os.name == "nt":
            for ns in dns_servers:
                out = self.run_powershell(
                    f"Resolve-DnsName -Name '{domain}' -Server '{ns}' -Type A -ErrorAction SilentlyContinue "
                    "| Where-Object { $_.QueryType -eq 'A' } | Select-Object -ExpandProperty IPAddress",
                    timeout=5,
                )
                for line in out.splitlines():
                    ip = line.strip()
                    try:
                        validate_ipv4(ip)
                        found.add(ip)
                    except ValueError:
                        continue
        return sorted(found)

    def tcp_rtt_ms(self, ip: str, port: int = 443, timeout: float = 2.5) -> float | None:
        best: float | None = None
        for _ in range(2):
            t0 = time.perf_counter()
            try:
                with socket.create_connection((ip, port), timeout=timeout):
                    ms = (time.perf_counter() - t0) * 1000.0
                    if best is None or ms < best:
                        best = ms
            except OSError:
                continue
        return round(best, 1) if best is not None else None

    def probe_tcp_tls(
        self,
        host: str,
        port: int,
        family: socket.AddressFamily,
        use_tls: bool,
        timeout: float = 2.5,
    ) -> dict[str, Any]:
        proto = "IPv6" if family == socket.AF_INET6 else "IPv4"
        res: dict[str, Any] = {
            "proto": proto,
            "ip": "",
            "tcp_ms": None,
            "tls_ms": None,
            "status": "unreachable",
            "error": "",
        }
        try:
            infos = socket.getaddrinfo(host, port, family, socket.SOCK_STREAM)
        except OSError as exc:
            res["error"] = str(exc)
            return res
        if not infos:
            return res

        af, socktype, sproto, _, sockaddr = infos[0]
        res["ip"] = sockaddr[0]
        sock = socket.socket(af, socktype, sproto)
        sock.settimeout(timeout)
        try:
            t0 = time.perf_counter()
            sock.connect(sockaddr)
            tcp_ms = (time.perf_counter() - t0) * 1000.0
            res["tcp_ms"] = round(tcp_ms, 1)
            if use_tls:
                ctx = ssl.create_default_context()
                t1 = time.perf_counter()
                with ctx.wrap_socket(sock, server_hostname=host) as ssock:
                    _ = ssock.version()
                tls_ms = (time.perf_counter() - t1) * 1000.0
                res["tls_ms"] = round(tls_ms, 1)
                res["status"] = "congested" if tls_ms > 350.0 else "ok"
            else:
                res["status"] = "ok" if tcp_ms <= 120.0 else "slow"
        except OSError as exc:
            res["status"] = "timeout"
            res["error"] = str(exc)
        finally:
            try:
                sock.close()
            except OSError:
                pass
        return res

    def lookup_geo(
        self,
        ips: list[str],
        timeout: float = 4.0,
    ) -> tuple[dict[str, Any] | None, dict[str, dict[str, Any]]]:
        now = time.monotonic()
        my_ip: dict[str, Any] | None = None
        geo_map: dict[str, dict[str, Any]] = {}
        missing: list[str] = []

        with self._geo_lock:
            if self._my_ip_cache and now - self._my_ip_cache[0] < self._geo_ttl:
                my_ip = self._my_ip_cache[1]
            for ip in dict.fromkeys(ips):
                if not is_public_ip(ip):
                    continue
                cached = self._geo_cache.get(ip)
                if cached and now - cached[0] < self._geo_ttl:
                    geo_map[ip] = cached[1]
                else:
                    missing.append(ip)

        if my_ip is None:
            try:
                req = urllib.request.Request(
                    "http://ip-api.com/json/?fields=status,query,regionName,city,isp,as&lang=zh-CN",
                    headers={"User-Agent": "GameSteamTurbo/2.1"},
                )
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    data = json.loads(resp.read().decode("utf-8", errors="replace"))
                    if data.get("status") == "success":
                        my_ip = data
                        with self._geo_lock:
                            self._my_ip_cache = (time.monotonic(), data)
            except Exception:
                my_ip = None

        batch_ips = missing[:40]
        if batch_ips:
            try:
                body = json.dumps([{"query": ip, "lang": "zh-CN"} for ip in batch_ips]).encode("utf-8")
                req = urllib.request.Request(
                    "http://ip-api.com/batch?fields=status,query,regionName,city,isp,as",
                    data=body,
                    headers={"Content-Type": "application/json", "User-Agent": "GameSteamTurbo/2.1"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    rows = json.loads(resp.read().decode("utf-8", errors="replace"))
                    if isinstance(rows, list):
                        ts = time.monotonic()
                        with self._geo_lock:
                            for row in rows:
                                if row.get("status") == "success" and row.get("query"):
                                    geo_map[row["query"]] = row
                                    self._geo_cache[row["query"]] = (ts, row)
            except Exception:
                pass
        return my_ip, geo_map

    def http_get_bytes(self, url: str, timeout: float = 8.0) -> bytes:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "GameSteamTurbo/2.1",
                "Accept-Encoding": "gzip, identity",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            enc = (resp.headers.get("Content-Encoding") or "").lower()
            if enc == "gzip" or raw[:2] == b"\x1f\x8b":
                return gzip.decompress(raw)
            return raw

    def open_pinned_http(
        self,
        url: str,
        pinned_ip: str = "",
        timeout: float = 12.0,
    ) -> tuple[http.client.HTTPConnection, str, str]:
        return open_pinned_http(url, pinned_ip=pinned_ip, timeout=timeout)

    def is_admin(self) -> bool:
        if os.name != "nt":
            return os.geteuid() == 0 if hasattr(os, "geteuid") else False
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False

    def flush_dns(self) -> tuple[bool, str]:
        if os.name != "nt":
            return True, "非 Windows 环境跳过 DNS 刷新"
        proc = subprocess.run(
            ["ipconfig", "/flushdns"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=8,
            creationflags=CREATE_NO_WINDOW,
        )
        return proc.returncode == 0, proc.stdout.strip() or "已刷新系统 DNS 缓存"

    def run_elevated_ps(self, script_content: str) -> tuple[bool, int | None, str]:
        paths.ensure_runtime_dirs()
        script_path = paths.data_dir() / "_elevated_tmp.ps1"
        script_path.write_text(script_content, encoding="utf-8")
        ps_cmd = (
            f"$p = Start-Process powershell.exe -Verb RunAs -Wait -PassThru "
            f"-ArgumentList '-NoProfile -ExecutionPolicy Bypass -File \"{script_path}\"'; "
            f"Write-Output $p.ExitCode"
        )
        try:
            proc = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
                creationflags=CREATE_NO_WINDOW,
            )
            out = proc.stdout.strip()
            last = out.splitlines()[-1].strip() if out else ""
            code = int(last) if last.lstrip("-").isdigit() else None
            if proc.returncode == 0 and code == 0:
                return True, 0, ""
            return False, code, (proc.stderr or out or "UAC 提权被取消或失败").strip()
        except Exception as exc:
            return False, None, str(exc)
        finally:
            try:
                script_path.unlink(missing_ok=True)
            except OSError:
                pass

    def copy_clipboard(self, text: str) -> bool:
        if os.name != "nt":
            return False
        try:
            subprocess.run(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    "Set-Clipboard -Value ([Console]::In.ReadToEnd())",
                ],
                input=text,
                text=True,
                encoding="utf-8",
                timeout=4,
                creationflags=CREATE_NO_WINDOW,
            )
            return True
        except Exception:
            return False

    def open_path(self, path_or_uri: str) -> bool:
        if os.name != "nt" or not hasattr(os, "startfile"):
            return False
        try:
            os.startfile(path_or_uri)  # type: ignore[attr-defined]
            return True
        except OSError:
            return False
