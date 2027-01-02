"""Test fakes and loopback HTTP Range server for deep-module seam tests."""

from __future__ import annotations

import http.client
import re
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from core.platform_io import open_pinned_http


class FakePlatformAdapter:
    """In-memory PlatformPort adapter for deterministic, zero-network unit tests."""

    def __init__(self) -> None:
        self.ps_outputs: list[str] | dict[str, str] = {}
        self.cmd_outputs: dict[str, str] = {}
        self.dns_map: dict[str, list[str]] = {}
        self.rtt_map: dict[str, float | None] = {}
        self.tls_map: dict[tuple[str, str], dict[str, Any]] = {}
        self.my_ip: dict[str, Any] | None = None
        self.geo_map: dict[str, dict[str, Any]] = {}
        self.http_map: dict[str, bytes] = {}
        self.admin: bool = True
        self.clipboard: list[str] = []
        self.opened: list[str] = []
        self.flushed_dns: int = 0
        self.elevated_scripts: list[str] = []
        self.elevated_result: tuple[bool, int | None, str] = (True, 0, "")

    def run_powershell(self, script: str, timeout: int = 12) -> str:
        if isinstance(self.ps_outputs, list):
            return self.ps_outputs.pop(0) if self.ps_outputs else ""
        for key, val in self.ps_outputs.items():
            if key in script:
                return val
        return ""

    def run_cmd(self, args: list[str], timeout: int = 8) -> str:
        joined = " ".join(args)
        for key, val in self.cmd_outputs.items():
            if key in joined:
                return val
        return ""

    def resolve_ipv4_multi_dns(self, domain: str, dns_servers: tuple[str, ...] = ()) -> list[str]:
        return list(self.dns_map.get(domain, []))

    def tcp_rtt_ms(self, ip: str, port: int = 443, timeout: float = 2.5) -> float | None:
        return self.rtt_map.get(ip)

    def probe_tcp_tls(
        self,
        host: str,
        port: int,
        family: socket.AddressFamily,
        use_tls: bool,
        timeout: float = 2.5,
    ) -> dict[str, Any]:
        proto = "IPv6" if family == socket.AF_INET6 else "IPv4"
        return dict(
            self.tls_map.get(
                (host, proto),
                {"proto": proto, "ip": "1.2.3.4", "tcp_ms": 15.0, "tls_ms": 30.0 if use_tls else None, "status": "ok", "error": ""},
            )
        )

    def lookup_geo(self, ips: list[str], timeout: float = 4.0) -> tuple[dict[str, Any] | None, dict[str, dict[str, Any]]]:
        return self.my_ip, {ip: self.geo_map[ip] for ip in ips if ip in self.geo_map}

    def http_get_bytes(self, url: str, timeout: float = 8.0) -> bytes:
        if url not in self.http_map:
            raise FileNotFoundError(f"Fake HTTP missing: {url}")
        return self.http_map[url]

    def open_pinned_http(
        self,
        url: str,
        pinned_ip: str = "",
        timeout: float = 12.0,
    ) -> tuple[http.client.HTTPConnection, str, str]:
        return open_pinned_http(url, pinned_ip=pinned_ip, timeout=timeout)

    def is_admin(self) -> bool:
        return self.admin

    def flush_dns(self) -> tuple[bool, str]:
        self.flushed_dns += 1
        return True, "flushed"

    def run_elevated_ps(self, script_content: str) -> tuple[bool, int | None, str]:
        self.elevated_scripts.append(script_content)
        return self.elevated_result

    def copy_clipboard(self, text: str) -> bool:
        self.clipboard.append(text)
        return True

    def open_path(self, path_or_uri: str) -> bool:
        self.opened.append(path_or_uri)
        return True


class RangeTestServer:
    """Loopback HTTP server supporting RFC 7233 byte Range requests."""

    def __init__(self, payload: bytes, delay_per_chunk: float = 0.0) -> None:
        self.payload = payload
        self.delay_per_chunk = delay_per_chunk
        self._server: ThreadingHTTPServer | None = None
        self.url: str = ""

    def __enter__(self) -> "RangeTestServer":
        payload = self.payload
        delay = self.delay_per_chunk

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                return

            def do_HEAD(self) -> None:
                self.send_response(200)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()

            def do_GET(self) -> None:
                range_hdr = self.headers.get("Range")
                if range_hdr:
                    m = re.match(r"bytes=(\d+)-(\d*)", range_hdr)
                    if m:
                        start = int(m.group(1))
                        end = int(m.group(2)) if m.group(2) else len(payload) - 1
                        end = min(end, len(payload) - 1)
                        chunk = payload[start : end + 1]
                        self.send_response(206)
                        self.send_header("Accept-Ranges", "bytes")
                        self.send_header("Content-Range", f"bytes {start}-{end}/{len(payload)}")
                        self.send_header("Content-Length", str(len(chunk)))
                        self.end_headers()
                        if delay > 0:
                            step = 65536
                            for i in range(0, len(chunk), step):
                                self.wfile.write(chunk[i : i + step])
                                import time
                                time.sleep(delay)
                        else:
                            self.wfile.write(chunk)
                        return
                self.send_response(200)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = self._server.server_address[1]
        self.url = f"http://127.0.0.1:{port}/patch.bin"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *args: object) -> None:
        if self._server:
            self._server.shutdown()
            self._server.server_close()
