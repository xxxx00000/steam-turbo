"""Universal Steam download bottleneck diagnostics (10-point inspection, CDN probe, dual-stack benchmark)."""

from __future__ import annotations

import concurrent.futures
import json
import os
import re
import socket
import ssl
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

from core import steam_env

CREATE_NO_WINDOW = 0x08000000

CDN_PROBE_TARGETS: list[dict[str, Any]] = [
    {"host": "dl.steam.clngaa.com", "label": "国内 Steam CDN (clngaa)", "group": "domestic", "port": 80, "tls": False},
    {"host": "st.dl.eccdnx.com", "label": "国内 Steam CDN (eccdnx)", "group": "domestic", "port": 80, "tls": False},
    {"host": "xz.pphimalayanrt.com", "label": "国内 Steam CDN (pphimalayanrt)", "group": "domestic", "port": 80, "tls": False},
    {"host": "cdn-ali.content.steamchina.com", "label": "蒸汽平台阿里云 CDN", "group": "steamchina", "port": 443, "tls": True},
    {"host": "cdn-qc.content.steamchina.com", "label": "蒸汽平台腾讯云 CDN", "group": "steamchina", "port": 443, "tls": True},
    {"host": "cdn-ws.content.steamchina.com", "label": "蒸汽平台网宿 CDN", "group": "steamchina", "port": 443, "tls": True},
    {"host": "cache1-hkg1.steamcontent.com", "label": "香港 SteamCache (hkg1)", "group": "overseas", "port": 443, "tls": True},
    {"host": "cache1-tyo3.steamcontent.com", "label": "日本东京 SteamCache (tyo3)", "group": "overseas", "port": 443, "tls": True},
    {"host": "cache1-sgp1.steamcontent.com", "label": "新加坡 SteamCache (sgp1)", "group": "overseas", "port": 443, "tls": True},
]

BENCHMARK_URLS: list[str] = [
    "https://mirrors.bfsu.edu.cn/archlinux/iso/latest/archlinux-x86_64.iso",
    "https://mirrors.tuna.tsinghua.edu.cn/archlinux/iso/latest/archlinux-x86_64.iso",
]

PROXY_PROC_PATTERN = re.compile(
    r"clash|mihomo|v2ray|xray|sing-box|nekoray|flclash|verge|uu|leigod|xunyou|biubiu|watt|wireguard|tailscale|openvpn|zerotier",
    re.IGNORECASE,
)
TUN_ADAPTER_PATTERN = re.compile(
    r"wintun|clash|mihomo|wireguard|tailscale|tap|tun|uu|leigod|vpn",
    re.IGNORECASE,
)


def _run_ps(command: str, timeout: int = 8) -> str:
    if os.name != "nt":
        return ""
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", command],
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


def _run_cmd(args: list[str], timeout: int = 8) -> str:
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


def parse_link_speed_mbps(link_speed: str) -> float | None:
    """Parse Windows Get-NetAdapter LinkSpeed string (e.g. '100 Mbps', '2.4 Gbps') into Mbps."""
    if not link_speed:
        return None
    m = re.search(r"([\d.]+)\s*(Gbps|Mbps|Kbps|bps)", link_speed, re.IGNORECASE)
    if not m:
        return None
    val = float(m.group(1))
    unit = m.group(2).lower()
    if unit == "gbps":
        return round(val * 1000.0, 1)
    if unit == "mbps":
        return round(val, 1)
    if unit == "kbps":
        return round(val / 1000.0, 3)
    return round(val / 1_000_000.0, 6)


def _probe_single_endpoint(
    host: str, port: int, family: socket.AddressFamily, use_tls: bool, timeout: float = 2.5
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


def probe_all_cdns(progress_cb: Callable[[int, int, str], None] | None = None) -> list[dict[str, Any]]:
    """Concurrently probe domestic, SteamChina, and overseas Steam CDN IPv4 & IPv6 TCP/TLS latency."""
    tasks: list[tuple[int, dict[str, Any], socket.AddressFamily]] = []
    for idx, target in enumerate(CDN_PROBE_TARGETS):
        tasks.append((idx, target, socket.AF_INET))
        tasks.append((idx, target, socket.AF_INET6))

    results: dict[int, dict[str, Any]] = {
        idx: {
            "host": t["host"],
            "label": t["label"],
            "group": t["group"],
            "port": t["port"],
            "tls": t["tls"],
            "ipv4": None,
            "ipv6": None,
        }
        for idx, t in enumerate(CDN_PROBE_TARGETS)
    }

    total = len(tasks)
    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        future_map = {
            pool.submit(_probe_single_endpoint, t["host"], int(t["port"]), fam, bool(t["tls"])): (idx, t["host"], fam)
            for idx, t, fam in tasks
        }
        for fut in concurrent.futures.as_completed(future_map):
            idx, host, fam = future_map[fut]
            probe_res = fut.result()
            key = "ipv6" if fam == socket.AF_INET6 else "ipv4"
            results[idx][key] = probe_res
            done += 1
            if progress_cb:
                progress_cb(done, total, f"探测节点 {host} ({probe_res['proto']})")

    return [results[i] for i in range(len(CDN_PROBE_TARGETS))]


def compare_dns_resolvers(host: str = "dl.steam.clngaa.com") -> dict[str, Any]:
    """Compare Steam CDN DNS resolution across local DNS, AliDNS, DNSPod, and 114DNS."""
    resolvers = [
        {"name": "系统默认 DNS", "server": ""},
        {"name": "阿里 AliDNS (223.5.5.5)", "server": "223.5.5.5"},
        {"name": "腾讯 DNSPod (119.29.29.29)", "server": "119.29.29.29"},
        {"name": "114DNS (114.114.114.114)", "server": "114.114.114.114"},
    ]
    name_by_server = {r["server"]: r["name"] for r in resolvers}
    servers_ps = ",".join(f"'{r['server']}'" for r in resolvers)
    ps_cmd = (
        "$ErrorActionPreference='SilentlyContinue'; "
        f"$servers = @({servers_ps}); "
        "$out = foreach ($s in $servers) { "
        f"  $r = if ($s) {{ Resolve-DnsName -Name '{host}' -Type A -Server $s -DnsOnly -ErrorAction SilentlyContinue }} "
        f"       else {{ Resolve-DnsName -Name '{host}' -Type A -ErrorAction SilentlyContinue }}; "
        "  $ips = @($r | Where-Object { $_.Type -eq 'A' } | Select-Object -ExpandProperty IPAddress); "
        "  [PSCustomObject]@{ server=$s; ips=$ips } "
        "}; $out | ConvertTo-Json -Depth 3 -Compress"
    )
    raw = _run_ps(ps_cmd, timeout=8)
    rows: list[dict[str, Any]] = []
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                parsed = [parsed]
            for item in parsed:
                srv = str(item.get("server") or "")
                rows.append(
                    {
                        "name": name_by_server.get(srv, srv or "系统默认 DNS"),
                        "server": srv,
                        "ips": item.get("ips") or [],
                    }
                )
        except Exception:
            pass
    return {"host": host, "rows": rows}


def inspect_network_stack(steam_root: Path | None) -> dict[str, Any]:
    """Inspect active NICs, TUN adapters, Wi-Fi RSSI, TCP Global, proxy settings, and IPv6 NAT66 / double-NAT signs."""
    info: dict[str, Any] = {
        "adapters": [],
        "tun_adapters": [],
        "primary_link_mbps": None,
        "wlan": {},
        "ipv6_addresses": [],
        "has_ula_ipv6": False,
        "has_global_ipv6": False,
        "steam_external_ipv6": "",
        "private_hops": [],
        "double_nat": False,
        "nat66_suspected": False,
        "tcp_autotuning": "",
        "congestion_provider": "",
        "rss_enabled": None,
        "system_proxy_enabled": False,
        "system_proxy_server": "",
        "winhttp_proxy": "",
        "proxy_processes": [],
        "dns_servers": [],
    }

    ps_net = r"""
$ErrorActionPreference='SilentlyContinue'
$up = Get-NetAdapter | Where-Object { $_.Status -eq 'Up' } | Select-Object Name, InterfaceDescription, LinkSpeed, MediaType
$v6 = Get-NetIPAddress -AddressFamily IPv6 | Where-Object { $_.IPAddress -notmatch '^fe80|^::1' } | Select-Object InterfaceAlias, IPAddress, PrefixOrigin
$dns = Get-DnsClientServerAddress -AddressFamily IPv4 | Where-Object { $_.ServerAddresses.Count -gt 0 } | Select-Object InterfaceAlias, ServerAddresses
$ie = Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings' | Select-Object ProxyEnable, ProxyServer
$procs = Get-Process | Select-Object Name, Id
$tcpObj = Get-NetTCPSetting -SettingName Internet
$tcp = if ($tcpObj) { [PSCustomObject]@{ AutoTuningLevelLocal = "$($tcpObj.AutoTuningLevelLocal)"; CongestionProvider = "$($tcpObj.CongestionProvider)" } } else { $null }
@{ up=@($up); v6=@($v6); dns=@($dns); ie=$ie; procs=@($procs); tcp=$tcp } | ConvertTo-Json -Depth 4 -Compress
"""
    raw = _run_ps(ps_net, timeout=10)
    if raw:
        try:
            data = json.loads(raw)
            adapters = data.get("up") or []
            physical_adapters: list[dict[str, Any]] = []
            for ad in adapters:
                name = str(ad.get("Name") or "")
                desc = str(ad.get("InterfaceDescription") or "")
                mbps = parse_link_speed_mbps(str(ad.get("LinkSpeed") or ""))
                ad["link_mbps"] = mbps
                if TUN_ADAPTER_PATTERN.search(f"{name} {desc}"):
                    info["tun_adapters"].append(ad)
                else:
                    physical_adapters.append(ad)
            info["adapters"] = physical_adapters or adapters
            speeds = [a["link_mbps"] for a in info["adapters"] if a.get("link_mbps") is not None]
            if speeds:
                info["primary_link_mbps"] = max(speeds)

            v6_list = data.get("v6") or []
            info["ipv6_addresses"] = v6_list
            for item in v6_list:
                ip = str(item.get("IPAddress", "")).lower()
                if ip.startswith(("fd", "fc")):
                    info["has_ula_ipv6"] = True
                elif ip.startswith(("2", "3")):
                    info["has_global_ipv6"] = True

            for d in data.get("dns") or []:
                for s in d.get("ServerAddresses") or []:
                    if s not in info["dns_servers"]:
                        info["dns_servers"].append(s)

            ie = data.get("ie") or {}
            info["system_proxy_enabled"] = bool(ie.get("ProxyEnable"))
            info["system_proxy_server"] = str(ie.get("ProxyServer") or "")

            tcp = data.get("tcp") or {}
            info["tcp_autotuning"] = str(tcp.get("AutoTuningLevelLocal") or "")
            info["congestion_provider"] = str(tcp.get("CongestionProvider") or "")

            for p in data.get("procs") or []:
                name = str(p.get("Name") or "")
                if PROXY_PROC_PATTERN.search(name):
                    info["proxy_processes"].append({"name": name, "pid": p.get("Id")})
        except Exception:
            pass

    if steam_root:
        info["steam_external_ipv6"] = steam_env.parse_connection_log_ipv6(steam_root)

    # Check TCP RSS via netsh
    tcp_global = _run_cmd(["netsh", "int", "tcp", "show", "global"], timeout=5)
    if tcp_global:
        m_rss = re.search(r"Receive-Side Scaling State\s*:\s*(\S+)", tcp_global, re.IGNORECASE)
        if m_rss:
            info["rss_enabled"] = m_rss.group(1).lower() == "enabled"

    # Check WLAN details
    wlan_out = _run_cmd(["netsh", "wlan", "show", "interfaces"], timeout=5)
    if wlan_out:
        for pat, key in [
            (r"SSID\s*:\s*(.+)", "ssid"),
            (r"Signal\s*:\s*(\d+%)", "signal"),
            (r"信号\s*:\s*(\d+%)", "signal"),
            (r"Rssi\s*:\s*(-?\d+)", "rssi"),
            (r"Receive rate \(Mbps\)\s*:\s*(\d+)", "rx_mbps"),
            (r"接收速率\(Mbps\)\s*:\s*(\d+)", "rx_mbps"),
            (r"Channel\s*:\s*(\d+)", "channel"),
            (r"信道\s*:\s*(\d+)", "channel"),
            (r"Band\s*:\s*(.+)", "band"),
            (r"频带\s*:\s*(.+)", "band"),
            (r"Radio type\s*:\s*(.+)", "radio"),
            (r"无线电类型\s*:\s*(.+)", "radio"),
        ]:
            m = re.search(pat, wlan_out)
            if m and key not in info["wlan"]:
                info["wlan"][key] = m.group(1).strip()

    # WinHTTP proxy
    winhttp = _run_cmd(["netsh", "winhttp", "show", "proxy"], timeout=5)
    if winhttp and "Direct access" not in winhttp and "直接访问" not in winhttp:
        info["winhttp_proxy"] = winhttp.splitlines()[-1].strip()

    # Check 3-hop tracert for double NAT (two RFC1918 hops)
    tr_out = _run_cmd(["tracert", "-d", "-h", "3", "-w", "300", "223.5.5.5"], timeout=6)
    private_hops: list[str] = []
    for m in re.finditer(r"\b((?:192\.168|10)\.\d+\.\d+\.\d+|172\.(?:1[6-9]|2\d|3[01])\.\d+\.\d+)\b", tr_out):
        ip = m.group(1)
        if ip not in private_hops:
            private_hops.append(ip)
    info["private_hops"] = private_hops
    info["double_nat"] = len(private_hops) >= 2
    info["nat66_suspected"] = bool(info["has_ula_ipv6"] and not info["has_global_ipv6"])
    return info


def inspect_hardware_and_av(steam_root: Path | None) -> dict[str, Any]:
    """Check library drives (NVMe/SSD/HDD, free space % & GB), CPU cores, and Defender real-time scan."""
    info: dict[str, Any] = {
        "cpu_name": "",
        "logical_cpus": os.cpu_count() or 0,
        "defender_realtime": None,
        "libraries": [],
    }
    libs = steam_env.parse_library_folders(steam_root) if steam_root else []
    ps_disk = r"""
$ErrorActionPreference='SilentlyContinue'
$cpu = (Get-CimInstance Win32_Processor | Select-Object -First 1 -ExpandProperty Name)
$mp = Get-MpPreference
$defRt = if ($mp) { -not [bool]$mp.DisableRealtimeMonitoring } else { $null }
$vols = Get-Volume | Where-Object { $_.DriveLetter } | ForEach-Object {
    $dl = $_.DriveLetter
    $disk = Get-Partition -DriveLetter $dl -ErrorAction SilentlyContinue | Get-Disk -ErrorAction SilentlyContinue | Select-Object -First 1
    $pd = if ($disk) { Get-PhysicalDisk | Where-Object { $_.DeviceId -eq $disk.Number } | Select-Object -First 1 } else { $null }
    $sz = [double]$_.Size
    $rem = [double]$_.SizeRemaining
    [PSCustomObject]@{
        drive = "${dl}:"
        fs = $_.FileSystem
        free_gb = [math]::Round($rem / 1GB, 1)
        size_gb = [math]::Round($sz / 1GB, 1)
        free_pct = if ($sz -gt 0) { [math]::Round(($rem / $sz) * 100, 1) } else { $null }
        media = if ($pd) { "$($pd.BusType) $($pd.MediaType)" } else { "Unknown" }
        health = if ($pd) { "$($pd.HealthStatus)" } else { "Unknown" }
    }
}
@{ cpu=$cpu; defender_realtime=$defRt; vols=@($vols) } | ConvertTo-Json -Depth 4 -Compress
"""
    raw = _run_ps(ps_disk, timeout=8)
    vol_map: dict[str, dict[str, Any]] = {}
    if raw:
        try:
            data = json.loads(raw)
            info["cpu_name"] = str(data.get("cpu") or "").strip()
            info["defender_realtime"] = data.get("defender_realtime")
            for v in data.get("vols") or []:
                vol_map[str(v.get("drive", "")).upper()] = v
        except Exception:
            pass

    for lib in libs:
        drv = str(lib.get("drive") or "").upper()
        v = vol_map.get(drv, {})
        info["libraries"].append(
            {
                "path": lib["path"],
                "drive": drv,
                "media": v.get("media", "Unknown"),
                "free_gb": v.get("free_gb"),
                "size_gb": v.get("size_gb"),
                "free_pct": v.get("free_pct"),
                "health": v.get("health", "Unknown"),
            }
        )
    return info


def inspect_hosts_file() -> dict[str, Any]:
    """Scan Windows hosts file for active Steam-related overrides."""
    hosts_path = Path(r"C:\Windows\System32\drivers\etc\hosts")
    entries: list[str] = []
    if hosts_path.is_file():
        for line in hosts_path.read_text(encoding="utf-8", errors="replace").splitlines():
            clean = line.strip()
            if not clean or clean.startswith("#"):
                continue
            if re.search(r"steam|eccdnx|clngaa|pphimalayanrt|akamai|valve", clean, re.IGNORECASE):
                entries.append(clean)
    return {"steam_entries": entries}


def evaluate_nat66_risk(
    *,
    has_ula_ipv6: bool,
    has_global_ipv6: bool,
    used_ipv6_in_download: bool,
    ipv4_mbps: float | None = None,
    ipv6_mbps: float | None = None,
) -> dict[str, Any]:
    """Bandwidth-agnostic evaluation helper for NAT66 / IPv6 throughput bottlenecks."""
    nat66_topology = has_ula_ipv6 and not has_global_ipv6
    benchmark_bottleneck = False
    if ipv4_mbps is not None and ipv6_mbps is not None and ipv4_mbps >= 50.0:
        if ipv6_mbps <= 0.1 or ipv4_mbps >= ipv6_mbps * 1.25:
            benchmark_bottleneck = True
    return {
        "nat66_topology": nat66_topology,
        "benchmark_bottleneck": benchmark_bottleneck,
        "recommend_disable_dual_stack": nat66_topology or benchmark_bottleneck or used_ipv6_in_download,
    }


def run_full_diagnostics(
    steam_root: Path | None,
    *,
    include_cdn_probe: bool = True,
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> dict[str, Any]:
    """Execute 10-point read-only Steam download diagnostics and build tailored recommendations."""
    total_steps = 6 if include_cdn_probe else 5
    step = 0

    def _tick(msg: str) -> None:
        nonlocal step
        step += 1
        if progress_cb:
            progress_cb(step, total_steps, msg)

    _tick("读取 Steam 配置、限速设置与下载日志...")
    vdf_info = steam_env.parse_config_vdf(steam_root / "config" / "config.vdf") if steam_root else {"exists": False}
    dev_cfg = steam_env.parse_steam_dev_cfg(steam_root / "steam_dev.cfg") if steam_root else {"exists": False}
    content_log = steam_env.parse_content_log(steam_root) if steam_root else {"exists": False}
    dl_cache = steam_env.inspect_downloading_folder(steam_root) if steam_root else {"pending_dirs": 0, "approx_mb": 0.0}

    _tick("检测网卡链路、Wi-Fi、代理、TCP 协议栈与 IPv6 拓扑...")
    net_info = inspect_network_stack(steam_root)

    _tick("检查游戏库磁盘介质、可用容量、CPU 与安全软件...")
    hw_info = inspect_hardware_and_av(steam_root)

    _tick("扫描系统 Hosts 与 DNS 解析配置...")
    hosts_info = inspect_hosts_file()

    cdn_probe: list[dict[str, Any]] = []
    if include_cdn_probe:
        _tick("实时探测国内与周边 Steam CDN 延迟及 TLS 握手...")
        cdn_probe = probe_all_cdns()

    _tick("综合评估 10 项瓶颈指标并生成推荐方案...")

    findings: list[dict[str, Any]] = []
    score = 100
    primary_link = net_info.get("primary_link_mbps")
    is_high_speed_link = primary_link is None or primary_link >= 500.0

    recommend: dict[str, Any] = {
        "preset": "high_speed" if is_high_speed_link else "balanced",
        "cell_id": vdf_info.get("cell_id_override") or 0,
        "disable_dual_stack": False,
        "disable_http2": True,
        "max_sockets_per_host": 24 if is_high_speed_link else 12,
        "clear_throttle": False,
    }

    # 1. Download region & overseas nodes
    override_cid = vdf_info.get("cell_id_override")
    effective_cid = override_cid if override_cid is not None else vdf_info.get("current_cell_id")
    region_name = steam_env.REGION_NAME_MAP.get(
        effective_cid if effective_cid is not None else -1,
        f"CellID {effective_cid}" if effective_cid is not None else "自动",
    )
    overseas_caches = content_log.get("overseas_caches") or []
    if effective_cid in (41, 33, 31, 58) or overseas_caches:
        score -= 22
        recommend["cell_id"] = 202
        findings.append(
            {
                "id": "region",
                "title": "Steam 下载地区与节点调度",
                "level": "error" if (effective_cid == 41 or overseas_caches) else "warn",
                "summary": f"当前区域为「{region_name}」"
                + (f"，近期下载命中了 {len(overseas_caches)} 个海外 SteamCache 节点，跨国延迟与 TLS 握手可能严重拉低并发吞吐。" if overseas_caches else "，若非拥有高质量国际出口，建议改回自动检测或本地就近节点。"),
                "detail": f"涉及节点：{', '.join(overseas_caches[:6]) or region_name}。国内用户推荐设为「自动检测 (0)」或北京/上海/广州等纯国内节点。",
            }
        )
    else:
        findings.append(
            {
                "id": "region",
                "title": "Steam 下载地区与节点调度",
                "level": "ok",
                "summary": f"当前下载区域：{region_name}（近期日志未见海外慢速节点抢槽）",
                "detail": f"近期命中的 CDN：{', '.join(content_log.get('domestic_cdns') or []) or '暂无近期下载记录'}",
            }
        )

    # 2. Steam client bandwidth throttle & units
    throttle = vdf_info.get("download_throttle_kbps")
    bits_mode = bool(vdf_info.get("display_rates_as_bits"))
    unit_tip = "当前界面单位为 Mbps（bps）" if bits_mode else "当前界面单位为 MB/s（100M≈12.5 MB/s，300M≈37.5 MB/s，1000M≈125 MB/s）"
    if throttle and throttle > 0:
        score -= 22
        recommend["clear_throttle"] = True
        findings.append(
            {
                "id": "steam_throttle",
                "title": "Steam 客户端限速与显示单位",
                "level": "error",
                "summary": f"检测到 Steam 启用了隐藏/手动下载限速：{throttle} KB/s（约 {round(throttle / 1024, 1)} MB/s）。",
                "detail": f"{unit_tip}。优化器可一键为您清除此限速。",
            }
        )
    else:
        findings.append(
            {
                "id": "steam_throttle",
                "title": "Steam 客户端限速与显示单位",
                "level": "ok",
                "summary": f"未设置 Steam 客户端下载限速；{unit_tip}。",
                "detail": "请注意区分运营商带宽单位 Mbps 与 Steam 默认显示单位 MB/s（8 Mbps = 1 MB/s）。",
            }
        )

    # 3. IPv6 / NAT66 bottleneck
    nat66_eval = evaluate_nat66_risk(
        has_ula_ipv6=bool(net_info.get("has_ula_ipv6")),
        has_global_ipv6=bool(net_info.get("has_global_ipv6")),
        used_ipv6_in_download=bool(content_log.get("used_ipv6_in_download")),
    )
    if nat66_eval["nat66_topology"] and not dev_cfg.get("disable_dual_stack"):
        score -= 22
        recommend["disable_dual_stack"] = True
        findings.append(
            {
                "id": "ipv6_dualstack",
                "title": "IPv6 双栈与路由器 NAT66 瓶颈",
                "level": "error",
                "summary": "本机仅获取了内网 ULA IPv6（fd...）且处于多级路由，Steam 默认优先走双栈 IPv6，极易触发路由器软件 NAT66 转发性能瓶颈。",
                "detail": "多数家用路由器仅对 IPv4 开启硬件 NAT 加速，而 NAT66 依靠路由器 CPU 转发。建议开启「强制仅走 IPv4 下载」或运行上方「IPv4 vs IPv6 对比测速」验证。",
            }
        )
    elif dev_cfg.get("disable_dual_stack"):
        recommend["disable_dual_stack"] = True
        findings.append(
            {
                "id": "ipv6_dualstack",
                "title": "IPv6 双栈与路由器 NAT66 瓶颈",
                "level": "ok",
                "summary": "已启用 @bDisableDualStackDownloads 1，Steam 下载强制走 IPv4 硬件转发路径。",
                "detail": "不影响系统其他软件的 IPv6 访问；若您的路由器和运营商 IPv6 直连性能优异，也可随时取消勾选。",
            }
        )
    else:
        findings.append(
            {
                "id": "ipv6_dualstack",
                "title": "IPv6 双栈与路由器 NAT66 瓶颈",
                "level": "warn" if net_info.get("double_nat") else "ok",
                "summary": "未检测到 ULA NAT66 特征" + ("（但检测到多层内网路由）" if net_info.get("double_nat") else ""),
                "detail": f"内网私网跳点：{', '.join(net_info.get('private_hops') or []) or '单层路由'}。建议运行「IPv4 vs IPv6 对比测速」确认哪条链路更快。",
            }
        )

    # 4. steam_dev.cfg concurrency & HTTP/2
    if not dev_cfg.get("exists") or not dev_cfg.get("disable_http2") or (dev_cfg.get("max_sockets_per_host") or 0) < 12:
        score -= 15
        findings.append(
            {
                "id": "dev_cfg",
                "title": "Steam 并发连接数与 HTTP/2 策略",
                "level": "warn",
                "summary": "尚未应用完整的并发优化参数（steam_dev.cfg），跨省或跨网 CDN 下单源吞吐易受 HTTP/2 窗口与默认 Socket 上限约束。",
                "detail": "通过关闭 Windows HTTP/2 并放宽单主机最大并发 Socket 数（12~24），可让高速宽带充分跑满。",
            }
        )
    else:
        findings.append(
            {
                "id": "dev_cfg",
                "title": "Steam 并发连接数与 HTTP/2 策略",
                "level": "ok",
                "summary": f"steam_dev.cfg 已生效（单主机 Socket 上限 {dev_cfg.get('max_sockets_per_host')}，HTTP/2 已关闭）。",
                "detail": "已配置多源初始化与更快连接爬坡周期。",
            }
        )

    # 5. Physical link speed & Wi-Fi quality
    wlan = net_info.get("wlan") or {}
    nic_parts = [f"{a.get('Name')} ({a.get('LinkSpeed')})" for a in (net_info.get("adapters") or [])]
    rssi_val = int(wlan["rssi"]) if wlan.get("rssi") and str(wlan["rssi"]).lstrip("-").isdigit() else None
    if primary_link is not None and primary_link <= 100.0:
        score -= 22
        findings.append(
            {
                "id": "link_speed",
                "title": "物理网卡协商速率与无线信号",
                "level": "error",
                "summary": f"检测到当前主网卡协商速率仅 {primary_link} Mbps（百兆上限），百兆以上宽带绝无可能跑满！",
                "detail": f"活跃网卡：{', '.join(nic_parts)}。若为有线连接，请检查网线是否损坏/非超五类(Cat5e+)、路由器网口是否为百兆口或网卡双工设置；若为 Wi-Fi，请切到 5GHz/6GHz。",
            }
        )
    elif wlan and ((rssi_val is not None and rssi_val < -70) or (primary_link is not None and primary_link < 400)):
        score -= 12
        findings.append(
            {
                "id": "link_speed",
                "title": "物理网卡协商速率与无线信号",
                "level": "warn",
                "summary": f"当前使用无线连接（{wlan.get('ssid', 'Wi-Fi')}，信号 {wlan.get('signal', '?')} / RSSI {wlan.get('rssi', '?')} dBm），速率 {primary_link or wlan.get('rx_mbps', '?')} Mbps。",
                "detail": "Wi-Fi 穿墙、2.4GHz 频段或信道干扰会直接导致真实吞吐腰斩，建议靠近路由器 5GHz 频段或改用千兆/2.5G 有线网线。",
            }
        )
    else:
        wlan_note = f"；Wi-Fi {wlan.get('signal', '?')} (RSSI {wlan.get('rssi', '?')} dBm)" if wlan else ""
        findings.append(
            {
                "id": "link_speed",
                "title": "物理网卡协商速率与无线信号",
                "level": "ok",
                "summary": f"物理链路正常：{', '.join(nic_parts) or '正常'}{wlan_note}。",
                "detail": "本地物理接入层速率充裕，非网线或信号瓶颈。",
            }
        )

    # 6. Windows TCP stack
    tcp_auto = net_info.get("tcp_autotuning", "")
    rss_ok = net_info.get("rss_enabled")
    if (tcp_auto and tcp_auto.lower() not in ("normal", "experimental")) or rss_ok is False:
        score -= 14
        findings.append(
            {
                "id": "tcp_stack",
                "title": "Windows TCP 协议栈调优",
                "level": "warn",
                "summary": f"TCP 自动调谐={tcp_auto or '未知'}，RSS={( '开启' if rss_ok else '关闭' if rss_ok is False else '未知' )}，可能限制高带宽吞吐。",
                "detail": "请在「实时监控 & 工具」页复制管理员命令恢复 autotuninglevel=normal 与 rss=enabled。",
            }
        )
    else:
        findings.append(
            {
                "id": "tcp_stack",
                "title": "Windows TCP 协议栈调优",
                "level": "ok",
                "summary": f"Auto-Tuning: {tcp_auto or 'Normal'}，拥塞控制: {net_info.get('congestion_provider') or 'default'}，RSS 正常。",
                "detail": "Windows 系统网络协议栈窗口与多核分发正常。",
            }
        )

    # 7. Proxy / Accelerator / TUN
    proxies = net_info.get("proxy_processes") or []
    tuns = net_info.get("tun_adapters") or []
    if net_info.get("system_proxy_enabled") or tuns or proxies:
        score -= 8
        names = ", ".join(p["name"] for p in proxies[:5])
        tun_names = ", ".join(t.get("Name", "") for t in tuns[:3])
        findings.append(
            {
                "id": "proxy",
                "title": "代理软件与虚拟 TUN 网卡",
                "level": "warn",
                "summary": f"检测到代理/加速器进程（{names or '无'}）" + (f" 及虚拟网卡（{tun_names}）" if tun_names else "") + "。",
                "detail": "如果开启了全局代理或 TUN 模式接管 Steam 流量，下载速度会受限于代理节点带宽且可能拉取海外节点。下载大游戏建议直连或确认 Steam CDN 走直连规则。",
            }
        )
    else:
        findings.append(
            {
                "id": "proxy",
                "title": "代理软件与虚拟 TUN 网卡",
                "level": "ok",
                "summary": "未检测到开启中的系统代理、WinHTTP 代理或冲突 TUN 网卡。",
                "detail": "Steam 流量处于直连状态。",
            }
        )

    # 8. Download cache & chunk errors
    chunk_fails = int(content_log.get("chunk_failures") or 0)
    pending_dirs = int(dl_cache.get("pending_dirs") or 0)
    if chunk_fails >= 5:
        score -= 10
        findings.append(
            {
                "id": "download_cache",
                "title": "Steam 下载缓存与分块错误",
                "level": "warn",
                "summary": f"最近日志出现 {chunk_fails} 次分块下载超时/失败，downloading 缓存目录存在 {pending_dirs} 个未完成任务（约 {dl_cache.get('approx_mb', 0)} MB）。",
                "detail": "可在「工具箱」清理 Steam HTTP 缓存，或在 Steam 设置 -> 下载 中清除下载缓存并切换更稳定的下载地区。",
            }
        )
    else:
        findings.append(
            {
                "id": "download_cache",
                "title": "Steam 下载缓存与分块错误",
                "level": "ok",
                "summary": f"近期下载日志无异常分块重传（downloading 未完成目录 {pending_dirs} 个）。",
                "detail": "下载分块校验与本地缓存状态健康。",
            }
        )

    # 9. Disk media, free space %, CPU & Defender
    libs = hw_info.get("libraries") or []
    has_hdd = any("HDD" in str(lib.get("media", "")).upper() for lib in libs)
    tight_disk = any(
        (lib.get("free_gb") is not None and float(lib["free_gb"]) < 30.0)
        or (lib.get("free_pct") is not None and float(lib["free_pct"]) < 10.0)
        for lib in libs
    )
    def_rt = hw_info.get("defender_realtime")
    if has_hdd or tight_disk:
        score -= 14
        findings.append(
            {
                "id": "disk_defender",
                "title": "游戏库磁盘、CPU 与杀毒扫描",
                "level": "warn",
                "summary": ("游戏库位于机械硬盘 (HDD)，边下边解压写入易达到盘体极限" if has_hdd else "部分游戏库磁盘剩余空间不足 30 GB 或低于 10%，SSD 缓存空间不足易掉速") + "。",
                "detail": "高速下载建议安装到剩余空间充裕的 NVMe SSD；若开启了 Windows Defender 实时扫描，可在工具页复制命令将 steamapps\\downloading 加入排除项。",
            }
        )
    else:
        lib_desc = " | ".join(f"{l['drive']} ({l['media']}, 剩余 {l['free_gb']} GB)" for l in libs)
        def_note = "Windows Defender 实时扫描开启（大游戏解压时如 CPU 吃紧可加目录排除）" if def_rt else "安全扫描正常"
        findings.append(
            {
                "id": "disk_defender",
                "title": "游戏库磁盘、CPU 与杀毒扫描",
                "level": "ok",
                "summary": f"{hw_info.get('cpu_name') or 'CPU'} ({hw_info.get('logical_cpus')} 线程) + {lib_desc or 'SSD'}。",
                "detail": def_note,
            }
        )

    # 10. Hosts & DNS
    steam_hosts = hosts_info.get("steam_entries") or []
    if steam_hosts:
        score -= 10
        findings.append(
            {
                "id": "dns_hosts",
                "title": "系统 Hosts 与 DNS 解析",
                "level": "warn",
                "summary": f"发现 {len(steam_hosts)} 条 Steam 相关 Hosts 记录，可能覆盖默认 CDN 调度导致连到失效或慢速节点。",
                "detail": "；".join(steam_hosts[:5]),
            }
        )
    else:
        findings.append(
            {
                "id": "dns_hosts",
                "title": "系统 Hosts 与 DNS 解析",
                "level": "ok",
                "summary": f"Hosts 文件纯净，当前系统 DNS：{', '.join(net_info.get('dns_servers') or []) or '默认'}。",
                "detail": "可在「节点测速」页对比系统 DNS 与公共 DNS（223.5.5.5 / 119.29.29.29）的解析结果。",
            }
        )

    return {
        "score": max(0, min(100, score)),
        "steam_root": str(steam_root) if steam_root else "",
        "steam_running": steam_env.is_steam_running(),
        "vdf_info": vdf_info,
        "dev_cfg": dev_cfg,
        "content_log": content_log,
        "download_cache": dl_cache,
        "network": net_info,
        "hardware": hw_info,
        "hosts": hosts_info,
        "cdn_probe": cdn_probe,
        "findings": findings,
        "recommend": recommend,
    }


def _curl_single_stream(url: str, proto_flag: str, max_sec: int = 4) -> dict[str, Any]:
    cmd = [
        "curl.exe",
        proto_flag,
        "-L",
        "-s",
        "-o",
        "NUL",
        "--max-time",
        str(max_sec),
        "-w",
        "%{http_code}:%{speed_download}:%{size_download}",
        url,
    ]
    out = _run_cmd(cmd, timeout=max_sec + 4)
    parts = out.split(":")
    if len(parts) >= 3:
        try:
            return {
                "http_code": int(parts[0]),
                "bps": float(parts[1]),
                "bytes": int(float(parts[2])),
            }
        except ValueError:
            pass
    return {"http_code": 0, "bps": 0.0, "bytes": 0}


def run_dualstack_benchmark(
    streams: int = 6,
    duration_sec: int = 4,
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> dict[str, Any]:
    """Compare real IPv4 vs IPv6 multi-stream download throughput across broadband tiers."""
    target_url = BENCHMARK_URLS[0]
    probe = _curl_single_stream(target_url, "-4", max_sec=2)
    if probe["http_code"] != 200:
        target_url = BENCHMARK_URLS[1]

    results: dict[str, Any] = {"url": target_url, "streams": streams, "duration_sec": duration_sec}
    for idx, (label, flag) in enumerate((("ipv4", "-4"), ("ipv6", "-6")), start=1):
        if progress_cb:
            progress_cb(idx - 1, 2, f"正在运行 {streams} 线程 {label.upper()} 并发测速（{duration_sec} 秒）...")
        with concurrent.futures.ThreadPoolExecutor(max_workers=streams) as pool:
            futs = [pool.submit(_curl_single_stream, target_url, flag, duration_sec) for _ in range(streams)]
            stream_res = [f.result() for f in futs]
        total_bps = sum(r["bps"] for r in stream_res)
        mb_s = round(total_bps / (1024 * 1024), 2)
        mbps = round(total_bps * 8.0 / 1_000_000.0, 1)
        results[label] = {
            "mb_s": mb_s,
            "mbps": mbps,
            "per_stream_mb_s": [round(r["bps"] / (1024 * 1024), 2) for r in stream_res],
            "ok_streams": sum(1 for r in stream_res if r["http_code"] == 200),
        }

    if progress_cb:
        progress_cb(2, 2, "IPv4 / IPv6 对比测速完成")

    v4_mbps = results["ipv4"]["mbps"]
    v6_mbps = results["ipv6"]["mbps"]
    if v6_mbps <= 0.1 and v4_mbps > 30:
        verdict = "本机或镜像站 IPv6 不可达，Steam 开启双栈下载可能出现建连超时，建议启用「强制仅走 IPv4 下载」。"
        bottleneck = True
    elif v4_mbps >= 50.0 and v4_mbps >= v6_mbps * 1.25:
        verdict = f"实测 IPv4 ({v4_mbps} Mbps) 显著快于 IPv6 ({v6_mbps} Mbps)，存在明显的 IPv6 转发或 NAT66 瓶颈，建议开启「强制仅走 IPv4 下载」！"
        bottleneck = True
    elif v6_mbps >= 50.0 and v6_mbps >= v4_mbps * 1.25:
        verdict = f"实测 IPv6 ({v6_mbps} Mbps) 优于 IPv4 ({v4_mbps} Mbps)，可保持双栈下载不勾选强制 IPv4。"
        bottleneck = False
    else:
        verdict = f"IPv4 ({v4_mbps} Mbps) 与 IPv6 ({v6_mbps} Mbps) 速率表现相近。"
        bottleneck = False

    results["verdict"] = verdict
    results["ipv6_bottleneck"] = bottleneck
    return results


def get_live_monitor(steam_root: Path | None) -> dict[str, Any]:
    """Read active Steam TCP sockets and latest content_log.txt stats."""
    steam_running = steam_env.is_steam_running()
    sockets: list[dict[str, Any]] = []
    if steam_running and os.name == "nt":
        ps_sock = r"""
$ErrorActionPreference='SilentlyContinue'
$spid = (Get-Process steam -ErrorAction SilentlyContinue | Select-Object -First 1).Id
if ($spid) {
    Get-NetTCPConnection -OwningProcess $spid |
        Where-Object { $_.State -eq 'Established' -and $_.RemoteAddress -notmatch '^(127\.|::1)' } |
        Group-Object RemoteAddress, RemotePort |
        ForEach-Object {
            $parts = $_.Name -split ',\s*'
            [PSCustomObject]@{ ip=$parts[0]; port=[int]$parts[1]; count=$_.Count }
        } | ConvertTo-Json -Compress
}
"""
        raw = _run_ps(ps_sock, timeout=5)
        if raw:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    parsed = [parsed]
                for item in parsed:
                    ip = str(item.get("ip", ""))
                    sockets.append(
                        {
                            "ip": ip,
                            "port": item.get("port"),
                            "count": item.get("count", 1),
                            "proto": "IPv6" if ":" in ip else "IPv4",
                        }
                    )
            except Exception:
                pass

    content = steam_env.parse_content_log(steam_root, max_lines=200) if steam_root else {}
    return {
        "steam_running": steam_running,
        "sockets": sockets,
        "latest_rate_mbps": content.get("latest_rate_mbps"),
        "peak_rate_mbps": content.get("peak_rate_mbps"),
        "last_cell_id": content.get("last_cell_id"),
        "used_ipv6": content.get("used_ipv6_in_download", False),
        "used_ipv4": content.get("used_ipv4_in_download", False),
        "server_stats": content.get("server_stats", [])[-8:],
        "recent_events": content.get("recent_events", [])[-12:],
    }
