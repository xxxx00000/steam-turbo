"""Network, IPv6 NAT66, Steam CDN, proxy, and disk/CPU diagnostics for Steam Turbo."""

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
    {"host": "dl.steam.clngaa.com", "label": "国内 CDN（蓝汛/联通合作）", "group": "domestic", "port": 80, "tls": False},
    {"host": "st.dl.eccdnx.com", "label": "国内 CDN（网宿/Eccdnx）", "group": "domestic", "port": 80, "tls": False},
    {"host": "xz.pphimalayanrt.com", "label": "国内 CDN（阿里云/喜马拉雅）", "group": "domestic", "port": 80, "tls": False},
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


def _probe_single_endpoint(host: str, port: int, family: socket.AddressFamily, use_tls: bool, timeout: float = 2.5) -> dict[str, Any]:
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


def inspect_network_and_nat66(steam_root: Path | None) -> dict[str, Any]:
    """Inspect active NICs, Wi-Fi RSSI, TCP Global, proxy settings, and IPv6 NAT66 / double-NAT signs."""
    info: dict[str, Any] = {
        "adapters": [],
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
            info["adapters"] = data.get("up") or []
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


def inspect_disks_and_cpu(steam_root: Path | None) -> dict[str, Any]:
    """Check library drives (NVMe/SSD/HDD, free space) and logical CPU count."""
    info: dict[str, Any] = {
        "cpu_name": "",
        "logical_cpus": os.cpu_count() or 0,
        "libraries": [],
    }
    libs = steam_env.parse_library_folders(steam_root) if steam_root else []
    ps_disk = r"""
$ErrorActionPreference='SilentlyContinue'
$cpu = (Get-CimInstance Win32_Processor | Select-Object -First 1 -ExpandProperty Name)
$vols = Get-Volume | Where-Object { $_.DriveLetter } | ForEach-Object {
    $dl = $_.DriveLetter
    $disk = Get-Partition -DriveLetter $dl -ErrorAction SilentlyContinue | Get-Disk -ErrorAction SilentlyContinue | Select-Object -First 1
    $pd = if ($disk) { Get-PhysicalDisk | Where-Object { $_.DeviceId -eq $disk.Number } | Select-Object -First 1 } else { $null }
    [PSCustomObject]@{
        drive = "${dl}:"
        fs = $_.FileSystem
        free_gb = [math]::Round($_.SizeRemaining / 1GB, 1)
        size_gb = [math]::Round($_.Size / 1GB, 1)
        media = if ($pd) { "$($pd.BusType) $($pd.MediaType)" } else { "Unknown" }
        health = if ($pd) { "$($pd.HealthStatus)" } else { "Unknown" }
    }
}
@{ cpu=$cpu; vols=@($vols) } | ConvertTo-Json -Depth 4 -Compress
"""
    raw = _run_ps(ps_disk, timeout=8)
    vol_map: dict[str, dict[str, Any]] = {}
    if raw:
        try:
            data = json.loads(raw)
            info["cpu_name"] = str(data.get("cpu") or "").strip()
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
                "free_gb": v.get("free_gb", None),
                "size_gb": v.get("size_gb", None),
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
    """Pure evaluation helper for NAT66 / IPv6 bottleneck detection (unit-tested)."""
    nat66_topology = has_ula_ipv6 and not has_global_ipv6
    benchmark_bottleneck = False
    if ipv4_mbps and ipv6_mbps and ipv4_mbps > 0:
        if ipv4_mbps >= ipv6_mbps * 1.25 and ipv6_mbps <= 620.0:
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
    """Execute full read-only Steam download diagnostics and produce recommendations."""
    total_steps = 6 if include_cdn_probe else 5
    step = 0

    def _tick(msg: str) -> None:
        nonlocal step
        step += 1
        if progress_cb:
            progress_cb(step, total_steps, msg)

    _tick("读取 Steam 配置与下载日志...")
    vdf_info = steam_env.parse_config_vdf(steam_root / "config" / "config.vdf") if steam_root else {"exists": False}
    dev_cfg = steam_env.parse_steam_dev_cfg(steam_root / "steam_dev.cfg") if steam_root else {"exists": False}
    content_log = steam_env.parse_content_log(steam_root) if steam_root else {"exists": False}

    _tick("检测网卡、代理、IPv6 NAT66 与路由拓扑...")
    net_info = inspect_network_and_nat66(steam_root)

    _tick("检查游戏库磁盘类型与 CPU 性能...")
    hw_info = inspect_disks_and_cpu(steam_root)

    _tick("扫描系统 Hosts 与 DNS 解析...")
    hosts_info = inspect_hosts_file()

    cdn_probe: list[dict[str, Any]] = []
    if include_cdn_probe:
        _tick("实时探测国内与海外 Steam CDN 延迟及 TLS 握手...")
        cdn_probe = probe_all_cdns()

    _tick("生成诊断结论与优化方案...")

    findings: list[dict[str, Any]] = []
    score = 100
    recommend = {
        "preset": "gigabit_cn",
        "cell_id": 202,
        "disable_dual_stack": False,
        "disable_http2": True,
        "max_sockets_per_host": 24,
    }

    # 1. Region / CellID check
    override_cid = vdf_info.get("cell_id_override")
    effective_cid = override_cid if override_cid is not None else vdf_info.get("current_cell_id")
    region_name = steam_env.REGION_NAME_MAP.get(effective_cid or -1, f"CellID {effective_cid}" if effective_cid is not None else "未知")
    if effective_cid in (41, 33, 31, 58) or content_log.get("overseas_caches"):
        score -= 30
        findings.append(
            {
                "id": "region",
                "title": "Steam 下载区域 / 海外慢速节点",
                "level": "error",
                "summary": f"当前区域为「{region_name}」，检测到海外 SteamCache 节点（{len(content_log.get('overseas_caches', []))} 个），会挤占国内高速 CDN 槽位。",
                "detail": "国内联通/电信直连海外 SteamCache 在晚高峰 TLS 握手常超 450~1800ms，容易拖垮总速度或导致尾包卡死在 <1 MB/s。建议切换至纯国内节点（中国 - 广州 CellID 202）。",
            }
        )
    else:
        findings.append(
            {
                "id": "region",
                "title": "Steam 下载区域设置",
                "level": "ok",
                "summary": f"当前下载区域：{region_name}（未发现海外节点抢槽）",
                "detail": f"最近下载记录中的国内 CDN：{', '.join(content_log.get('domestic_cdns') or []) or '暂无近期下载记录'}",
            }
        )

    # 2. NAT66 / IPv6 bottleneck check
    nat66_eval = evaluate_nat66_risk(
        has_ula_ipv6=bool(net_info.get("has_ula_ipv6")),
        has_global_ipv6=bool(net_info.get("has_global_ipv6")),
        used_ipv6_in_download=bool(content_log.get("used_ipv6_in_download")),
    )
    if nat66_eval["nat66_topology"] and not dev_cfg.get("disable_dual_stack"):
        score -= 28
        recommend["disable_dual_stack"] = True
        findings.append(
            {
                "id": "nat66",
                "title": "检测到 IPv6 软件 NAT66 500M 瓶颈风险",
                "level": "error",
                "summary": "本机仅获取了内网 ULA IPv6（fd...）且处于双层路由，Steam 下载默认走双栈 IPv6，极易撞上路由器软件 NAT66 ~500 Mbps 硬顶。",
                "detail": "家用路由器通常仅对 IPv4 开启硬件 NAT 加速，而 NAT66 依赖路由器 CPU 软件转发。强烈建议开启「强制仅走 IPv4 下载 (@bDisableDualStackDownloads 1)」，或点下方「IPv4 vs IPv6 测速对比」实证。",
            }
        )
    elif dev_cfg.get("disable_dual_stack"):
        recommend["disable_dual_stack"] = True
        findings.append(
            {
                "id": "nat66",
                "title": "IPv6 双栈下载防护",
                "level": "ok",
                "summary": "已启用 @bDisableDualStackDownloads 1，Steam 下载强制走 IPv4 硬件加速路径。",
                "detail": "不影响系统其他软件使用 IPv6；如路由器日后改为 IPv6 穿透模式，可在优化页随时取消勾选。",
            }
        )
    else:
        findings.append(
            {
                "id": "nat66",
                "title": "IPv6 与路由拓扑",
                "level": "warn" if net_info.get("double_nat") else "ok",
                "summary": "未检测到 ULA NAT66 特征" + ("（但存在双层私网路由）" if net_info.get("double_nat") else ""),
                "detail": f"内网私网跳数：{', '.join(net_info.get('private_hops') or []) or '单层'}。若仍觉得跑不满千兆，可运行 IPv4 vs IPv6 并发对比测速。",
            }
        )

    # 3. steam_dev.cfg concurrency check
    if not dev_cfg.get("exists") or not dev_cfg.get("disable_http2") or (dev_cfg.get("max_sockets_per_host") or 0) < 12:
        score -= 18
        findings.append(
            {
                "id": "dev_cfg",
                "title": "Steam 并发连接与 HTTP/2 策略",
                "level": "warn",
                "summary": "尚未配置完整的千兆并发参数（steam_dev.cfg），跨网 CDN 易受单主机连接数上限约束。",
                "detail": "Steam 默认在 Windows 启用 HTTP/2 且单主机最大 Socket 较少，跨运营商 CDN 延迟 40~120ms 时单源容易被卡在 150~180 Mbps。",
            }
        )
    else:
        findings.append(
            {
                "id": "dev_cfg",
                "title": "Steam 并发连接与 HTTP/2 策略",
                "level": "ok",
                "summary": f"steam_dev.cfg 已生效（单主机 Socket 上限 {dev_cfg.get('max_sockets_per_host')}，HTTP/2 已关闭）。",
                "detail": "包含多源初始化、增速爬坡周期缩短等千兆调优参数。",
            }
        )

    # 4. Steam bandwidth limit & proxy check
    throttle = vdf_info.get("download_throttle_kbps")
    proxies = net_info.get("proxy_processes") or []
    if throttle and throttle > 0:
        score -= 20
        findings.append(
            {
                "id": "throttle",
                "title": "Steam 客户端限速与代理",
                "level": "error",
                "summary": f"检测到 Steam 配置了下载限速：{throttle} KB/s。",
                "detail": "请在 Steam 设置 -> 下载 中取消勾选「限制下载带宽」。",
            }
        )
    elif net_info.get("system_proxy_enabled") or proxies:
        score -= 8
        p_names = ", ".join(p["name"] for p in proxies[:5])
        findings.append(
            {
                "id": "throttle",
                "title": "代理 / 加速软件状态",
                "level": "warn",
                "summary": f"检测到运行中的代理/加速器进程（{p_names or '系统代理开启'}），若开启 TUN/全局模式可能拖慢下载或拉走海外节点。",
                "detail": f"系统代理：{'开启 ' + net_info.get('system_proxy_server', '') if net_info.get('system_proxy_enabled') else '关闭'}；建议直连下载大游戏或确认 Steam CDN 域名走直连规则。",
            }
        )
    else:
        findings.append(
            {
                "id": "throttle",
                "title": "Steam 限速与代理检测",
                "level": "ok",
                "summary": "无客户端限速，系统代理关闭且无冲突代理。",
                "detail": "WinHTTP 直连。",
            }
        )

    # 5. NIC / Wi-Fi / TCP stack check
    wlan = net_info.get("wlan") or {}
    tcp_auto = net_info.get("tcp_autotuning", "")
    nic_summary_parts = []
    for ad in net_info.get("adapters") or []:
        nic_summary_parts.append(f"{ad.get('Name')} ({ad.get('LinkSpeed')})")
    if tcp_auto and tcp_auto.lower() not in ("normal", "experimental"):
        score -= 15
        findings.append(
            {
                "id": "nic_tcp",
                "title": "网卡与 Windows TCP 协议栈",
                "level": "warn",
                "summary": f"Windows TCP 接收窗口自动调谐为 {tcp_auto}（非 Normal），可能限制高带宽单连接吞吐。",
                "detail": f"活跃网卡：{', '.join(nic_summary_parts) or '未知'}；建议以管理员运行 netsh int tcp set global autotuninglevel=normal。",
            }
        )
    else:
        wlan_note = f"；Wi-Fi 信号 {wlan.get('signal', '?')} (RSSI {wlan.get('rssi', '?')} dBm)" if wlan else ""
        findings.append(
            {
                "id": "nic_tcp",
                "title": "网卡与 Windows TCP 协议栈",
                "level": "ok",
                "summary": f"链路 {', '.join(nic_summary_parts) or '正常'}{wlan_note}，TCP Auto-Tuning: {tcp_auto or 'Normal'}。",
                "detail": f"拥塞控制算法：{net_info.get('congestion_provider') or 'default'}；DNS：{', '.join(net_info.get('dns_servers') or [])}",
            }
        )

    # 6. Disk & CPU check
    libs = hw_info.get("libraries") or []
    has_hdd = any("HDD" in str(lib.get("media", "")).upper() for lib in libs)
    low_space = any(lib.get("free_gb") is not None and float(lib["free_gb"]) < 30.0 for lib in libs)
    if has_hdd or low_space:
        score -= 12
        findings.append(
            {
                "id": "hardware",
                "title": "游戏库磁盘与 CPU 解压能力",
                "level": "warn",
                "summary": ("检测到游戏库位于机械硬盘 (HDD)，写入速度可能成为百兆以上瓶颈" if has_hdd else "部分游戏库磁盘剩余空间不足 30 GB") ,
                "detail": "Steam 边下边解压对磁盘随机写与 CPU 要求高，千兆下载强烈建议将游戏库放在 NVMe SSD 上。",
            }
        )
    else:
        lib_desc = " | ".join(f"{l['drive']} ({l['media']}, 剩余 {l['free_gb']} GB)" for l in libs)
        findings.append(
            {
                "id": "hardware",
                "title": "游戏库磁盘与 CPU 解压能力",
                "level": "ok",
                "summary": f"{hw_info.get('cpu_name') or 'CPU'} ({hw_info.get('logical_cpus')} 线程) + {lib_desc or 'SSD'}。",
                "detail": "本地硬件足以支撑千兆下载边下边解压。",
            }
        )

    # 7. Hosts check
    steam_hosts = hosts_info.get("steam_entries") or []
    if steam_hosts:
        score -= 10
        findings.append(
            {
                "id": "hosts",
                "title": "系统 Hosts 劫持检查",
                "level": "warn",
                "summary": f"发现 {len(steam_hosts)} 条 Steam 相关 Hosts 记录，可能将下载导向已失效或低速节点。",
                "detail": "；".join(steam_hosts[:5]),
            }
        )
    else:
        findings.append(
            {
                "id": "hosts",
                "title": "系统 Hosts 劫持检查",
                "level": "ok",
                "summary": "Hosts 文件纯净，无陈旧 Steam CDN 劫持条目。",
                "detail": "C:\\Windows\\System32\\drivers\\etc\\hosts 未发现干扰条目。",
            }
        )

    return {
        "score": max(0, min(100, score)),
        "steam_root": str(steam_root) if steam_root else "",
        "steam_running": steam_env.is_steam_running(),
        "vdf_info": vdf_info,
        "dev_cfg": dev_cfg,
        "content_log": content_log,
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
    """Compare real IPv4 vs IPv6 multi-stream download throughput to detect NAT66 caps."""
    target_url = BENCHMARK_URLS[0]
    # Quick probe to ensure primary mirror responds 200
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
    if v6_mbps <= 0.1 and v4_mbps > 50:
        verdict = "本机或镜像站 IPv6 不可达，Steam 开启双栈下载可能导致连接超时掉速，建议强制 IPv4。"
        bottleneck = True
    elif v4_mbps >= v6_mbps * 1.25 and v6_mbps <= 620.0:
        verdict = f"实测 IPv4 ({v4_mbps} Mbps) 显著快于 IPv6 ({v6_mbps} Mbps)，强烈符合路由器 NAT66 限速特征，建议强制走 IPv4！"
        bottleneck = True
    else:
        verdict = f"IPv4 ({v4_mbps} Mbps) 与 IPv6 ({v6_mbps} Mbps) 速率接近。"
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
