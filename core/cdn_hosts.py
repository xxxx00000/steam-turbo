"""Universal game CDN multi-IP probing and safe temporary hosts management."""

from __future__ import annotations

import concurrent.futures
import ctypes
import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

from core import paths

MANAGED_START = "# game-turbo-cdn start"
MANAGED_END = "# game-turbo-cdn end"
LEGACY_START = "# naraka-cdn-temp start"
LEGACY_END = "# naraka-cdn-temp end"

_HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)(?!-)[A-Za-z0-9-]{1,63}(?<!-)(\.(?!-)[A-Za-z0-9-]{1,63}(?<!-))*$"
)

PRESET_CDN_GROUPS: list[dict[str, Any]] = [
    {
        "id": "naraka_cn",
        "name": "网易《永劫无间》官服",
        "domains": ["d90.gdl.netease.com", "d90-06.gdl.netease.com", "l22.gdl.netease.com"],
        "notes": "网易官服补丁走火山引擎/网宿/移动多 CDN 轮询，易被调度到跨省/跨网节点。",
    },
    {
        "id": "hoyo_cn",
        "name": "米哈游 HoYoPlay（国服）",
        "domains": [
            "autopatchcn.yuanshen.com",
            "autopatchcn.bhsr.com",
            "autopatchcn.juequling.com",
        ],
        "notes": "覆盖原神、崩坏：星穹铁道、绝区零国服官方更新源。",
    },
    {
        "id": "kuro_cn",
        "name": "库洛《鸣潮》（国服）",
        "domains": [
            "pcdownload-aliyun.aki-game.com",
            "pcdownload-huoshan.aki-game.com",
            "pcdownload-qcloud.aki-game.com",
        ],
        "notes": "鸣潮阿里云 / 火山引擎 / 腾讯云三大官方分流源。",
    },
    {
        "id": "steam_cn",
        "name": "Steam 国内 CDN",
        "domains": ["dl.steam.clngaa.com", "st.dl.eccdnx.com", "xz.pphimalayanrt.com"],
        "notes": "仅做延迟对比诊断；Steam 建议优先使用「Steam 专项」协议调优。",
    },
    {
        "id": "global_launchers",
        "name": "Epic / 战网海外源",
        "domains": ["epicgames-download1.akamaized.net", "blzddist1-a.akamaihd.net"],
        "notes": "Akamai 分发节点，受运营商出海及节点分配影响较大。",
    },
]

PUBLIC_DNS_SERVERS = ["223.5.5.5", "119.29.29.29"]


def default_hosts_path() -> Path:
    if os.name == "nt":
        sys_root = os.environ.get("SystemRoot", r"C:\Windows")
        return Path(sys_root) / "System32" / "drivers" / "etc" / "hosts"
    return Path("/etc/hosts")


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


def _strip_block(text: str, start_marker: str, end_marker: str) -> str:
    pattern = re.compile(
        rf"(?ms)\r?\n?{re.escape(start_marker)}.*?{re.escape(end_marker)}\r?\n?"
    )
    return pattern.sub("\n", text)


def _extract_block_entries(text: str, start_marker: str, end_marker: str, source: str) -> list[dict[str, str]]:
    pattern = re.compile(
        rf"(?ms){re.escape(start_marker)}\s*(.*?)\s*{re.escape(end_marker)}"
    )
    entries: list[dict[str, str]] = []
    for match in pattern.finditer(text):
        for raw_line in match.group(1).splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            if len(parts) >= 2:
                entries.append({"ip": parts[0], "host": parts[1], "source": source})
    return entries


def parse_managed_hosts(text: str) -> list[dict[str, str]]:
    """Parse active entries inside managed game-turbo and legacy naraka-cdn-temp blocks."""
    result = _extract_block_entries(text, MANAGED_START, MANAGED_END, "game-turbo-cdn")
    result.extend(_extract_block_entries(text, LEGACY_START, LEGACY_END, "naraka-cdn-temp"))
    return result


def remove_managed_hosts_text(text: str) -> str:
    """Idempotently remove managed game-turbo-cdn and legacy naraka-cdn-temp blocks."""
    cleaned = _strip_block(text, MANAGED_START, MANAGED_END)
    cleaned = _strip_block(cleaned, LEGACY_START, LEGACY_END)
    cleaned = re.sub(r"(\r?\n){3,}", "\n\n", cleaned).rstrip()
    return (cleaned + "\r\n") if cleaned else ""


def apply_managed_hosts_text(text: str, entries: list[tuple[str, str]]) -> str:
    """Idempotently replace managed hosts block while preserving all other entries."""
    validated: list[tuple[str, str]] = []
    seen_hosts: set[str] = set()
    for ip, host in entries:
        v_ip = validate_ipv4(ip)
        v_host = validate_hostname(host)
        if v_host in seen_hosts:
            continue
        seen_hosts.add(v_host)
        validated.append((v_ip, v_host))

    base = remove_managed_hosts_text(text).rstrip()
    if not validated:
        return (base + "\r\n") if base else ""

    lines = [MANAGED_START] + [f"{ip} {host}" for ip, host in validated] + [MANAGED_END]
    block = "\r\n".join(lines)
    return f"{base}\r\n\r\n{block}\r\n" if base else f"{block}\r\n"


def get_hosts_status(hosts_path: Path | None = None) -> dict[str, Any]:
    target = hosts_path or default_hosts_path()
    bak_path = target.with_name(target.name + ".bak")
    if not target.is_file():
        return {"exists": False, "path": str(target), "has_backup": bak_path.is_file(), "entries": []}
    try:
        raw = target.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return {"exists": True, "path": str(target), "error": str(exc), "entries": []}
    entries = parse_managed_hosts(raw)
    return {
        "exists": True,
        "path": str(target),
        "has_backup": bak_path.is_file(),
        "entries": entries,
    }


def _is_admin() -> bool:
    if os.name != "nt":
        return os.geteuid() == 0 if hasattr(os, "geteuid") else False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _flush_dns() -> None:
    if os.name != "nt":
        return
    try:
        subprocess.run(
            ["ipconfig", "/flushdns"],
            capture_output=True,
            timeout=6,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception:
        pass


def _run_elevated_ps_script(script_content: str) -> tuple[bool, int | None, str]:
    paths.ensure_runtime_dirs()
    script_path = paths.data_dir() / "_hosts_update_tmp.ps1"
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
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out = proc.stdout.strip()
        code = int(out.splitlines()[-1]) if out and out.splitlines()[-1].strip().lstrip("-").isdigit() else None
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


def write_managed_hosts(entries: list[tuple[str, str]], hosts_path: Path | None = None) -> dict[str, Any]:
    """Validate and safely apply temporary CDN hosts mappings (with UAC elevation on Windows)."""
    validated = [(validate_ipv4(ip), validate_hostname(host)) for ip, host in entries]
    if not validated:
        raise ValueError("未提供有效的 IP / 域名绑定条目。")
    target = hosts_path or default_hosts_path()
    bak_path = target.with_name(target.name + ".bak")

    original = target.read_text(encoding="utf-8", errors="replace") if target.is_file() else ""
    new_content = apply_managed_hosts_text(original, validated)

    if _is_admin() or hosts_path is not None:
        if target.is_file() and not bak_path.is_file():
            bak_path.write_bytes(target.read_bytes())
        target.write_text(new_content, encoding="utf-8", newline="")
        if hosts_path is None:
            _flush_dns()
        return {"ok": True, "entries": [{"ip": ip, "host": h} for ip, h in validated], "status": get_hosts_status(target)}

    # Non-admin Windows: generate safe UAC script
    lines_ps = "\n".join(f"{ip} {h}" for ip, h in validated)
    script = f"""$ErrorActionPreference = 'Stop'
$hostsPath = '{str(target)}'
$bakPath = '{str(bak_path)}'
if ((Test-Path $hostsPath) -and -not (Test-Path $bakPath)) {{
    Copy-Item -Path $hostsPath -Destination $bakPath -Force
}}
$raw = if (Test-Path $hostsPath) {{ [System.IO.File]::ReadAllText($hostsPath, [System.Text.Encoding]::UTF8) }} else {{ '' }}
$raw = [System.Text.RegularExpressions.Regex]::Replace($raw, '(?ms)\\r?\\n?{re.escape(MANAGED_START)}.*?{re.escape(MANAGED_END)}\\r?\\n?', "`n")
$raw = [System.Text.RegularExpressions.Regex]::Replace($raw, '(?ms)\\r?\\n?{re.escape(LEGACY_START)}.*?{re.escape(LEGACY_END)}\\r?\\n?', "`n")
$raw = $raw.TrimEnd()
$block = "{MANAGED_START}`r`n" + (@"
{lines_ps}
"@ -replace "\\r?\\n", "`r`n") + "`r`n{MANAGED_END}"
$out = if ($raw) {{ $raw + "`r`n`r`n" + $block + "`r`n" }} else {{ $block + "`r`n" }}
$enc = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($hostsPath, $out, $enc)
ipconfig /flushdns | Out-Null
"""
    ok, exit_code, err = _run_elevated_ps_script(script)
    admin_hint = "\n".join(f"{ip} {h}" for ip, h in validated)
    if not ok:
        return {
            "ok": False,
            "error": f"未能提权写入 hosts（{err or f'exit={exit_code}'}）。请以管理员身份运行软件，或手动将下方内容加入 {target}。",
            "manual_block": f"{MANAGED_START}\n{admin_hint}\n{MANAGED_END}",
            "status": get_hosts_status(target),
        }

    verified: dict[str, list[str]] = {}
    for _ip, host in validated:
        try:
            verified[host] = sorted({info[4][0] for info in socket.getaddrinfo(host, None, socket.AF_INET)})
        except OSError:
            verified[host] = []
    return {
        "ok": True,
        "entries": [{"ip": ip, "host": h} for ip, h in validated],
        "verified_dns": verified,
        "status": get_hosts_status(target),
    }


def clear_managed_hosts(hosts_path: Path | None = None) -> dict[str, Any]:
    """Remove all managed temporary CDN entries from hosts and flush DNS."""
    target = hosts_path or default_hosts_path()
    original = target.read_text(encoding="utf-8", errors="replace") if target.is_file() else ""
    new_content = remove_managed_hosts_text(original)

    if _is_admin() or hosts_path is not None:
        target.write_text(new_content, encoding="utf-8", newline="")
        if hosts_path is None:
            _flush_dns()
        return {"ok": True, "status": get_hosts_status(target)}

    script = f"""$ErrorActionPreference = 'Stop'
$hostsPath = '{str(target)}'
if (Test-Path $hostsPath) {{
    $raw = [System.IO.File]::ReadAllText($hostsPath, [System.Text.Encoding]::UTF8)
    $raw = [System.Text.RegularExpressions.Regex]::Replace($raw, '(?ms)\\r?\\n?{re.escape(MANAGED_START)}.*?{re.escape(MANAGED_END)}\\r?\\n?', "`n")
    $raw = [System.Text.RegularExpressions.Regex]::Replace($raw, '(?ms)\\r?\\n?{re.escape(LEGACY_START)}.*?{re.escape(LEGACY_END)}\\r?\\n?', "`n")
    $out = $raw.TrimEnd() + "`r`n"
    $enc = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($hostsPath, $out, $enc)
}}
ipconfig /flushdns | Out-Null
"""
    ok, exit_code, err = _run_elevated_ps_script(script)
    if not ok:
        return {
            "ok": False,
            "error": f"未能提权清理 hosts（{err or f'exit={exit_code}'}）",
            "status": get_hosts_status(target),
        }
    return {"ok": True, "status": get_hosts_status(target)}


def _resolve_ips_via_dns(domain: str) -> list[str]:
    found: set[str] = set()
    try:
        for info in socket.getaddrinfo(domain, None, socket.AF_INET):
            found.add(info[4][0])
    except OSError:
        pass

    if os.name == "nt":
        for ns in PUBLIC_DNS_SERVERS:
            try:
                proc = subprocess.run(
                    [
                        "powershell.exe",
                        "-NoProfile",
                        "-NonInteractive",
                        "-Command",
                        f"Resolve-DnsName -Name '{domain}' -Server '{ns}' -Type A -ErrorAction SilentlyContinue | Where-Object {{ $_.QueryType -eq 'A' }} | Select-Object -ExpandProperty IPAddress",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                for line in proc.stdout.splitlines():
                    ip = line.strip()
                    try:
                        validate_ipv4(ip)
                        found.add(ip)
                    except ValueError:
                        continue
            except Exception:
                continue
    return sorted(found)


def _tcp_rtt_ms(ip: str, port: int = 443, timeout: float = 2.5) -> float | None:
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


def _measure_http_speed_mbs(url: str, ip: str, duration_sec: float = 2.5) -> float | None:
    """Measure single-stream HTTP(S) download throughput directly against a pinned IP."""
    parsed = urllib.parse.urlparse(url)
    host = parsed.hostname
    if not host:
        return None
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"

    conn: http.client.HTTPConnection | None = None
    raw_sock: socket.socket | None = None
    try:
        raw_sock = socket.create_connection((ip, port), timeout=3.0)
        raw_sock.settimeout(3.0)
        if parsed.scheme == "https":
            ctx = ssl.create_default_context()
            tls_sock = ctx.wrap_socket(raw_sock, server_hostname=host)
            conn = http.client.HTTPSConnection(host, port, timeout=3.0, context=ctx)
            conn.sock = tls_sock
        else:
            conn = http.client.HTTPConnection(host, port, timeout=3.0)
            conn.sock = raw_sock

        conn.request("GET", path, headers={"Host": host, "User-Agent": "GameSteamTurbo/2.0", "Range": "bytes=0-134217727"})
        resp = conn.getresponse()
        if resp.status not in (200, 206):
            return None

        t0 = time.perf_counter()
        total = 0
        while True:
            chunk = resp.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if time.perf_counter() - t0 >= duration_sec:
                break
        elapsed = max(0.05, time.perf_counter() - t0)
        if total < 32768:
            return None
        return round((total / elapsed) / (1024 * 1024), 2)
    except Exception:
        return None
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        elif raw_sock is not None:
            try:
                raw_sock.close()
            except Exception:
                pass


def _isp_family(isp: str) -> str:
    low = (isp or "").lower()
    if any(k in low for k in ("unicom", "china169", "联通")):
        return "unicom"
    if any(k in low for k in ("telecom", "chinanet", "电信")):
        return "telecom"
    if any(k in low for k in ("mobile", "cmcc", "移动")):
        return "mobile"
    return "other"


def _fetch_geo_for_ips(ips: list[str]) -> tuple[dict[str, Any] | None, dict[str, dict[str, Any]]]:
    my_ip: dict[str, Any] | None = None
    geo_map: dict[str, dict[str, Any]] = {}
    try:
        req = urllib.request.Request(
            "http://ip-api.com/json/?fields=status,query,regionName,city,isp,as&lang=zh-CN",
            headers={"User-Agent": "GameSteamTurbo/2.0"},
        )
        with urllib.request.urlopen(req, timeout=3.5) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
            if data.get("status") == "success":
                my_ip = data
    except Exception:
        my_ip = None

    if ips:
        try:
            body = json.dumps([{"query": ip, "lang": "zh-CN"} for ip in ips[:40]]).encode("utf-8")
            req = urllib.request.Request(
                "http://ip-api.com/batch?fields=status,query,regionName,city,isp,as",
                data=body,
                headers={"Content-Type": "application/json", "User-Agent": "GameSteamTurbo/2.0"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=4.0) as resp:
                rows = json.loads(resp.read().decode("utf-8", errors="replace"))
                if isinstance(rows, list):
                    for row in rows:
                        if row.get("status") == "success" and row.get("query"):
                            geo_map[row["query"]] = row
        except Exception:
            pass
    return my_ip, geo_map


def probe_cdn_domain(
    domains: list[str],
    test_url: str = "",
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> dict[str, Any]:
    """Resolve candidate IPs across DNS servers, measure TCP RTT, geo, and optional throughput."""
    clean_domains: list[str] = []
    for d in domains:
        d_str = d.strip()
        if not d_str:
            continue
        clean_domains.append(validate_hostname(d_str))
    if not clean_domains:
        raise ValueError("请至少输入一个有效的 CDN 域名。")

    if progress_cb:
        progress_cb(1, 5, f"正在解析 {len(clean_domains)} 个 CDN 域名的候选节点...")

    ip_domains: dict[str, set[str]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(clean_domains))) as ex:
        fut_map = {ex.submit(_resolve_ips_via_dns, d): d for d in clean_domains}
        for fut in concurrent.futures.as_completed(fut_map):
            dom = fut_map[fut]
            for ip in fut.result():
                ip_domains.setdefault(ip, set()).add(dom)

    all_ips = sorted(ip_domains.keys())
    if not all_ips:
        return {
            "domains": clean_domains,
            "my_ip": None,
            "nodes": [],
            "recommended_ip": None,
            "error": "未能解析到任何 IPv4 候选节点。",
        }

    if progress_cb:
        progress_cb(2, 5, f"共发现 {len(all_ips)} 个唯一 IP，正在查询归属地与运营商...")
    my_ip, geo_map = _fetch_geo_for_ips(all_ips)

    if progress_cb:
        progress_cb(3, 5, f"正在并发测试 {len(all_ips)} 个节点的 TCP 443 握手延迟...")
    rtt_map: dict[str, float | None] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(16, len(all_ips))) as ex:
        fut_map = {ex.submit(_tcp_rtt_ms, ip, 443, 2.2): ip for ip in all_ips}
        for fut in concurrent.futures.as_completed(fut_map):
            rtt_map[fut_map[fut]] = fut.result()

    my_region = (my_ip or {}).get("regionName", "")
    my_isp = _isp_family((my_ip or {}).get("isp", ""))

    nodes: list[dict[str, Any]] = []
    for ip in all_ips:
        geo = geo_map.get(ip, {})
        region = geo.get("regionName", "")
        city = geo.get("city", "")
        isp = geo.get("isp", "")
        same_region = bool(my_region and region and my_region == region)
        same_isp = bool(my_isp != "other" and _isp_family(isp) == my_isp)
        nodes.append(
            {
                "ip": ip,
                "domains": sorted(ip_domains[ip]),
                "rtt_ms": rtt_map.get(ip),
                "region": region,
                "city": city,
                "isp": isp,
                "same_region": same_region,
                "same_isp": same_isp,
                "speed_mbs": None,
            }
        )

    nodes.sort(
        key=lambda n: (
            n["rtt_ms"] is None,
            not (n["same_region"] and n["same_isp"]),
            not n["same_isp"],
            n["rtt_ms"] if n["rtt_ms"] is not None else 9999.0,
        )
    )

    clean_test_url = (test_url or "").strip()
    if clean_test_url and clean_test_url.startswith(("http://", "https://")):
        top_candidates = [n for n in nodes if n["rtt_ms"] is not None][:5]
        if progress_cb:
            progress_cb(4, 5, f"正在对前 {len(top_candidates)} 个低延迟节点实测单连接吞吐...")
        for idx, node in enumerate(top_candidates, start=1):
            node["speed_mbs"] = _measure_http_speed_mbs(clean_test_url, node["ip"], duration_sec=2.5)
            if progress_cb:
                spd_txt = f"{node['speed_mbs']:.1f} MB/s" if node["speed_mbs"] else "不可用"
                progress_cb(4, 5, f"吞吐测速 ({idx}/{len(top_candidates)}) {node['ip']}: {spd_txt}")

        nodes.sort(
            key=lambda n: (
                n["speed_mbs"] is None and n["rtt_ms"] is None,
                -(n["speed_mbs"] or 0.0),
                not (n["same_region"] and n["same_isp"]),
                n["rtt_ms"] if n["rtt_ms"] is not None else 9999.0,
            )
        )

    recommended = nodes[0]["ip"] if nodes and (nodes[0]["rtt_ms"] is not None or nodes[0]["speed_mbs"]) else None
    if progress_cb:
        progress_cb(5, 5, f"测速完成，推荐节点: {recommended or '无可用节点'}")

    return {
        "domains": clean_domains,
        "my_ip": my_ip,
        "nodes": nodes,
        "recommended_ip": recommended,
        "hosts_status": get_hosts_status(),
    }
