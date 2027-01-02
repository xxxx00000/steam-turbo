"""Deep SteamEngine module exposing a compact, testable interface over Steam config, diagnostics, and optimization."""

from __future__ import annotations

import concurrent.futures
import json
import os
import re
import shutil
import socket
from pathlib import Path
from typing import Any, Callable

from core import paths
from core.platform_io import PlatformPort
from core.steam import analyzer, config_store

DOWNLOAD_REGIONS = config_store.DOWNLOAD_REGIONS
DEV_CFG_KEYS = config_store.DEV_CFG_KEYS
PRESETS = config_store.PRESETS


class SteamEngine:
    """Deep module encapsulating Steam discovery, 10-point inspection, benchmarking, optimization, and backup/restore."""

    def __init__(self, platform: PlatformPort, hosts_path: Path | None = None) -> None:
        self._platform = platform
        self._hosts_path = hosts_path or Path(r"C:\Windows\System32\drivers\etc\hosts")

    def detect_root(self, override: str | None = None) -> Path | None:
        return config_store.detect_steam_root(override)

    def state_summary(self, steam_root: Path | None) -> dict[str, Any]:
        vdf = config_store.parse_config_vdf(steam_root / "config" / "config.vdf") if steam_root else {"exists": False}
        dev_cfg = config_store.parse_steam_dev_cfg(steam_root / "steam_dev.cfg") if steam_root else {"exists": False}
        return {
            "ok": steam_root is not None,
            "steam_root": str(steam_root) if steam_root else "",
            "steam_running": config_store.is_steam_running(self._platform) if steam_root else False,
            "vdf_info": vdf,
            "dev_cfg": dev_cfg,
            "regions": DOWNLOAD_REGIONS,
            "presets": PRESETS,
            "convars_meta": DEV_CFG_KEYS,
            "backups": config_store.list_backups(),
            "admin_commands": analyzer.build_admin_commands(steam_root),
        }

    def preview_cfg(self, options: dict[str, Any]) -> str:
        return config_store.render_steam_dev_cfg(options) if options.get("use_dev_cfg", True) else ""

    def list_backups(self) -> list[dict[str, Any]]:
        return config_store.list_backups()

    def probe_cdns(self, progress_cb: Callable[[int, int, str], None] | None = None) -> list[dict[str, Any]]:
        targets = analyzer.CDN_PROBE_TARGETS
        tasks = [(idx, t, fam) for idx, t in enumerate(targets) for fam in (socket.AF_INET, socket.AF_INET6)]
        results: dict[int, dict[str, Any]] = {
            idx: {"host": t["host"], "label": t["label"], "group": t["group"], "port": t["port"], "tls": t["tls"], "ipv4": None, "ipv6": None}
            for idx, t in enumerate(targets)
        }
        done = 0
        total = len(tasks)
        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
            futs = {
                pool.submit(self._platform.probe_tcp_tls, t["host"], int(t["port"]), fam, bool(t["tls"])): (idx, t["host"], fam)
                for idx, t, fam in tasks
            }
            for fut in concurrent.futures.as_completed(futs):
                idx, host, fam = futs[fut]
                probe_res = fut.result()
                results[idx]["ipv6" if fam == socket.AF_INET6 else "ipv4"] = probe_res
                done += 1
                if progress_cb:
                    progress_cb(done, total, f"探测节点 {host} ({probe_res['proto']})")
        return [results[i] for i in range(len(targets))]

    def compare_dns(self, host: str = "dl.steam.clngaa.com") -> dict[str, Any]:
        resolvers = [
            {"name": "系统默认 DNS", "server": ""},
            {"name": "阿里 AliDNS (223.5.5.5)", "server": "223.5.5.5"},
            {"name": "腾讯 DNSPod (119.29.29.29)", "server": "119.29.29.29"},
            {"name": "114DNS (114.114.114.114)", "server": "114.114.114.114"},
        ]
        name_by_server = {r["server"]: r["name"] for r in resolvers}
        servers_ps = ",".join(f"'{r['server']}'" for r in resolvers)
        raw = self._platform.run_powershell(
            "$ErrorActionPreference='SilentlyContinue'; "
            f"$servers = @({servers_ps}); "
            "$out = foreach ($s in $servers) { "
            f"  $r = if ($s) {{ Resolve-DnsName -Name '{host}' -Type A -Server $s -DnsOnly -ErrorAction SilentlyContinue }} "
            f"       else {{ Resolve-DnsName -Name '{host}' -Type A -ErrorAction SilentlyContinue }}; "
            "  $ips = @($r | Where-Object { $_.Type -eq 'A' } | Select-Object -ExpandProperty IPAddress); "
            "  [PSCustomObject]@{ server=$s; ips=$ips } "
            "}; $out | ConvertTo-Json -Depth 3 -Compress",
            timeout=8,
        )
        rows: list[dict[str, Any]] = []
        if raw:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    parsed = [parsed]
                for item in parsed:
                    srv = str(item.get("server") or "")
                    rows.append({"name": name_by_server.get(srv, srv or "系统默认 DNS"), "server": srv, "ips": item.get("ips") or []})
            except Exception:
                pass
        return {"host": host, "rows": rows}

    def _inspect_network_stack(self, steam_root: Path | None) -> dict[str, Any]:
        info: dict[str, Any] = {
            "adapters": [], "tun_adapters": [], "primary_link_mbps": None, "wlan": {},
            "ipv6_addresses": [], "has_ula_ipv6": False, "has_global_ipv6": False,
            "steam_external_ipv6": "", "private_hops": [], "double_nat": False, "nat66_suspected": False,
            "tcp_autotuning": "", "congestion_provider": "", "rss_enabled": None,
            "system_proxy_enabled": False, "system_proxy_server": "", "winhttp_proxy": "",
            "proxy_processes": [], "dns_servers": [],
        }
        raw = self._platform.run_powershell(
            r"""
$ErrorActionPreference='SilentlyContinue'
$up = Get-NetAdapter | Where-Object { $_.Status -eq 'Up' } | Select-Object Name, InterfaceDescription, LinkSpeed, MediaType
$v6 = Get-NetIPAddress -AddressFamily IPv6 | Where-Object { $_.IPAddress -notmatch '^fe80|^::1' } | Select-Object InterfaceAlias, IPAddress, PrefixOrigin
$dns = Get-DnsClientServerAddress -AddressFamily IPv4 | Where-Object { $_.ServerAddresses.Count -gt 0 } | Select-Object InterfaceAlias, ServerAddresses
$ie = Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings' | Select-Object ProxyEnable, ProxyServer
$procs = Get-Process | Select-Object Name, Id
$tcpObj = Get-NetTCPSetting -SettingName Internet
$tcp = if ($tcpObj) { [PSCustomObject]@{ AutoTuningLevelLocal = "$($tcpObj.AutoTuningLevelLocal)"; CongestionProvider = "$($tcpObj.CongestionProvider)" } } else { $null }
@{ up=@($up); v6=@($v6); dns=@($dns); ie=$ie; procs=@($procs); tcp=$tcp } | ConvertTo-Json -Depth 4 -Compress
""",
            timeout=10,
        )
        if raw:
            try:
                data = json.loads(raw)
                adapters = data.get("up") or []
                physical: list[dict[str, Any]] = []
                for ad in adapters:
                    mbps = analyzer.parse_link_speed_mbps(str(ad.get("LinkSpeed") or ""))
                    ad["link_mbps"] = mbps
                    if analyzer.TUN_ADAPTER_PATTERN.search(f"{ad.get('Name', '')} {ad.get('InterfaceDescription', '')}"):
                        info["tun_adapters"].append(ad)
                    else:
                        physical.append(ad)
                info["adapters"] = physical or adapters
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
                    if analyzer.PROXY_PROC_PATTERN.search(name):
                        info["proxy_processes"].append({"name": name, "pid": p.get("Id")})
            except Exception:
                pass

        if steam_root:
            info["steam_external_ipv6"] = config_store.parse_connection_log_ipv6(steam_root)

        tcp_global = self._platform.run_cmd(["netsh", "int", "tcp", "show", "global"], timeout=5)
        if tcp_global:
            m_rss = re.search(r"Receive-Side Scaling State\s*:\s*(\S+)", tcp_global, re.IGNORECASE)
            if m_rss:
                info["rss_enabled"] = m_rss.group(1).lower() == "enabled"

        wlan_out = self._platform.run_cmd(["netsh", "wlan", "show", "interfaces"], timeout=5)
        if wlan_out:
            for pat, key in [
                (r"SSID\s*:\s*(.+)", "ssid"), (r"Signal\s*:\s*(\d+%)", "signal"), (r"信号\s*:\s*(\d+%)", "signal"),
                (r"Rssi\s*:\s*(-?\d+)", "rssi"), (r"Receive rate \(Mbps\)\s*:\s*(\d+)", "rx_mbps"),
                (r"接收速率\(Mbps\)\s*:\s*(\d+)", "rx_mbps"), (r"Channel\s*:\s*(\d+)", "channel"),
                (r"信道\s*:\s*(\d+)", "channel"), (r"Band\s*:\s*(.+)", "band"), (r"频带\s*:\s*(.+)", "band"),
                (r"Radio type\s*:\s*(.+)", "radio"), (r"无线电类型\s*:\s*(.+)", "radio"),
            ]:
                m = re.search(pat, wlan_out)
                if m and key not in info["wlan"]:
                    info["wlan"][key] = m.group(1).strip()

        winhttp = self._platform.run_cmd(["netsh", "winhttp", "show", "proxy"], timeout=5)
        if winhttp and "Direct access" not in winhttp and "直接访问" not in winhttp:
            info["winhttp_proxy"] = winhttp.splitlines()[-1].strip()

        tr_out = self._platform.run_cmd(["tracert", "-d", "-h", "3", "-w", "300", "223.5.5.5"], timeout=6)
        private_hops: list[str] = []
        for m in re.finditer(r"\b((?:192\.168|10)\.\d+\.\d+\.\d+|172\.(?:1[6-9]|2\d|3[01])\.\d+\.\d+)\b", tr_out):
            if m.group(1) not in private_hops:
                private_hops.append(m.group(1))
        info["private_hops"] = private_hops
        info["double_nat"] = len(private_hops) >= 2
        info["nat66_suspected"] = bool(info["has_ula_ipv6"] and not info["has_global_ipv6"])
        return info

    def _inspect_hardware(self, steam_root: Path | None) -> dict[str, Any]:
        info: dict[str, Any] = {"cpu_name": "", "logical_cpus": os.cpu_count() or 0, "defender_realtime": None, "libraries": []}
        libs = config_store.parse_library_folders(steam_root) if steam_root else []
        raw = self._platform.run_powershell(
            r"""
$ErrorActionPreference='SilentlyContinue'
$cpu = (Get-CimInstance Win32_Processor | Select-Object -First 1 -ExpandProperty Name)
$mp = Get-MpPreference
$defRt = if ($mp) { -not [bool]$mp.DisableRealtimeMonitoring } else { $null }
$vols = Get-Volume | Where-Object { $_.DriveLetter } | ForEach-Object {
    $dl = $_.DriveLetter
    $disk = Get-Partition -DriveLetter $dl -ErrorAction SilentlyContinue | Get-Disk -ErrorAction SilentlyContinue | Select-Object -First 1
    $pd = if ($disk) { Get-PhysicalDisk | Where-Object { $_.DeviceId -eq $disk.Number } | Select-Object -First 1 } else { $null }
    $sz = [double]$_.Size; $rem = [double]$_.SizeRemaining
    [PSCustomObject]@{
        drive = "${dl}:"; fs = $_.FileSystem
        free_gb = [math]::Round($rem / 1GB, 1); size_gb = [math]::Round($sz / 1GB, 1)
        free_pct = if ($sz -gt 0) { [math]::Round(($rem / $sz) * 100, 1) } else { $null }
        media = if ($pd) { "$($pd.BusType) $($pd.MediaType)" } else { "Unknown" }
        health = if ($pd) { "$($pd.HealthStatus)" } else { "Unknown" }
    }
}
@{ cpu=$cpu; defender_realtime=$defRt; vols=@($vols) } | ConvertTo-Json -Depth 4 -Compress
""",
            timeout=8,
        )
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
            info["libraries"].append({
                "path": lib["path"], "drive": drv, "media": v.get("media", "Unknown"),
                "free_gb": v.get("free_gb"), "size_gb": v.get("size_gb"),
                "free_pct": v.get("free_pct"), "health": v.get("health", "Unknown"),
            })
        return info

    def _inspect_hosts_file(self) -> dict[str, Any]:
        entries: list[str] = []
        if self._hosts_path.is_file():
            for line in self._hosts_path.read_text(encoding="utf-8", errors="replace").splitlines():
                clean = line.strip()
                if clean and not clean.startswith("#") and re.search(r"steam|eccdnx|clngaa|pphimalayanrt|akamai|valve", clean, re.IGNORECASE):
                    entries.append(clean)
        return {"steam_entries": entries}

    def inspect(
        self,
        steam_root: Path | None,
        *,
        include_cdn_probe: bool = True,
        progress_cb: Callable[[int, int, str], None] | None = None,
    ) -> dict[str, Any]:
        total = 6 if include_cdn_probe else 5
        step = 0

        def _tick(msg: str) -> None:
            nonlocal step
            step += 1
            if progress_cb:
                progress_cb(step, total, msg)

        _tick("读取 Steam 配置、限速设置与下载日志…")
        vdf_info = config_store.parse_config_vdf(steam_root / "config" / "config.vdf") if steam_root else {"exists": False}
        dev_cfg = config_store.parse_steam_dev_cfg(steam_root / "steam_dev.cfg") if steam_root else {"exists": False}
        content_log = config_store.parse_content_log(steam_root) if steam_root else {"exists": False}
        dl_cache = config_store.inspect_downloading_folder(steam_root) if steam_root else {"pending_dirs": 0, "approx_mb": 0.0}

        _tick("检测网卡链路、Wi-Fi、代理、TCP 协议栈与 IPv6 拓扑…")
        net_info = self._inspect_network_stack(steam_root)

        _tick("检查游戏库磁盘介质、可用容量、CPU 与安全软件…")
        hw_info = self._inspect_hardware(steam_root)

        _tick("扫描系统 Hosts 与 DNS 解析配置…")
        hosts_info = self._inspect_hosts_file()

        cdn_probe: list[dict[str, Any]] = []
        if include_cdn_probe:
            _tick("实时探测国内与周边 Steam CDN 延迟及 TLS 握手…")
            cdn_probe = self.probe_cdns()

        _tick("综合评估 10 项瓶颈指标并生成推荐方案…")
        score, findings, recommend = analyzer.score_findings(
            vdf_info=vdf_info, dev_cfg=dev_cfg, content_log=content_log,
            dl_cache=dl_cache, net_info=net_info, hw_info=hw_info, hosts_info=hosts_info,
        )
        return {
            "score": score,
            "steam_root": str(steam_root) if steam_root else "",
            "steam_running": config_store.is_steam_running(self._platform),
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

    def _curl_stream(self, url: str, proto_flag: str, max_sec: int) -> dict[str, Any]:
        out = self._platform.run_cmd(
            ["curl.exe", proto_flag, "-L", "-s", "-o", "NUL", "--max-time", str(max_sec), "-w", "%{http_code}:%{speed_download}:%{size_download}", url],
            timeout=max_sec + 4,
        )
        parts = out.split(":")
        if len(parts) >= 3:
            try:
                return {"http_code": int(parts[0]), "bps": float(parts[1]), "bytes": int(float(parts[2]))}
            except ValueError:
                pass
        return {"http_code": 0, "bps": 0.0, "bytes": 0}

    def benchmark(
        self,
        streams: int = 6,
        duration_sec: int = 4,
        progress_cb: Callable[[int, int, str], None] | None = None,
    ) -> dict[str, Any]:
        target_url = analyzer.BENCHMARK_URLS[0]
        if self._curl_stream(target_url, "-4", 2)["http_code"] != 200:
            target_url = analyzer.BENCHMARK_URLS[1]
        results: dict[str, Any] = {"url": target_url, "streams": streams, "duration_sec": duration_sec}
        for idx, (label, flag) in enumerate((("ipv4", "-4"), ("ipv6", "-6")), start=1):
            if progress_cb:
                progress_cb(idx - 1, 2, f"正在运行 {streams} 线程 {label.upper()} 并发测速（{duration_sec} 秒）…")
            with concurrent.futures.ThreadPoolExecutor(max_workers=streams) as pool:
                stream_res = [f.result() for f in [pool.submit(self._curl_stream, target_url, flag, duration_sec) for _ in range(streams)]]
            total_bps = sum(r["bps"] for r in stream_res)
            results[label] = {
                "mb_s": round(total_bps / (1024 * 1024), 2),
                "mbps": round(total_bps * 8.0 / 1_000_000.0, 1),
                "per_stream_mb_s": [round(r["bps"] / (1024 * 1024), 2) for r in stream_res],
                "ok_streams": sum(1 for r in stream_res if r["http_code"] == 200),
            }
        if progress_cb:
            progress_cb(2, 2, "IPv4 / IPv6 对比测速完成")

        v4 = results["ipv4"]["mbps"]
        v6 = results["ipv6"]["mbps"]
        if v6 <= 0.1 and v4 > 30:
            verdict, bottleneck = "本机或镜像站 IPv6 不可达，Steam 开启双栈下载可能出现建连超时，建议启用「强制仅走 IPv4 下载」。", True
        elif v4 >= 50.0 and v4 >= v6 * 1.25:
            verdict, bottleneck = f"实测 IPv4 ({v4} Mbps) 显著快于 IPv6 ({v6} Mbps)，存在明显 IPv6 转发或 NAT66 瓶颈，建议开启「强制仅走 IPv4 下载」。", True
        elif v6 >= 50.0 and v6 >= v4 * 1.25:
            verdict, bottleneck = f"实测 IPv6 ({v6} Mbps) 优于 IPv4 ({v4} Mbps)，可保持双栈下载不勾选强制 IPv4。", False
        else:
            verdict, bottleneck = f"IPv4 ({v4} Mbps) 与 IPv6 ({v6} Mbps) 速率表现相近。", False
        results["verdict"] = verdict
        results["ipv6_bottleneck"] = bottleneck
        return results

    def monitor(self, steam_root: Path | None) -> dict[str, Any]:
        running = config_store.is_steam_running(self._platform)
        sockets: list[dict[str, Any]] = []
        if running and os.name == "nt":
            raw = self._platform.run_powershell(
                r"""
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
""",
                timeout=5,
            )
            if raw:
                try:
                    parsed = json.loads(raw)
                    for item in ([parsed] if isinstance(parsed, dict) else parsed):
                        ip = str(item.get("ip", ""))
                        sockets.append({"ip": ip, "port": item.get("port"), "count": item.get("count", 1), "proto": "IPv6" if ":" in ip else "IPv4"})
                except Exception:
                    pass
        content = config_store.parse_content_log(steam_root, max_lines=200) if steam_root else {}
        return {
            "steam_running": running,
            "sockets": sockets,
            "latest_rate_mbps": content.get("latest_rate_mbps"),
            "peak_rate_mbps": content.get("peak_rate_mbps"),
            "last_cell_id": content.get("last_cell_id"),
            "used_ipv6": content.get("used_ipv6_in_download", False),
            "used_ipv4": content.get("used_ipv4_in_download", False),
            "server_stats": content.get("server_stats", [])[-8:],
            "recent_events": content.get("recent_events", [])[-12:],
        }

    def apply(
        self,
        steam_root: Path,
        options: dict[str, Any],
        *,
        auto_restart: bool = True,
        progress_cb: Callable[[int, int, str], None] | None = None,
    ) -> dict[str, Any]:
        config_vdf = steam_root / "config" / "config.vdf"
        if not config_vdf.is_file():
            raise FileNotFoundError(f"未找到 Steam 配置文件：{config_vdf}")
        if progress_cb:
            progress_cb(1, 5, "正在备份现有配置…")
        backup = config_store.create_backup(steam_root, label=str(options.get("preset") or "custom"))
        was_running = config_store.is_steam_running(self._platform)
        if was_running:
            if progress_cb:
                progress_cb(2, 5, "正在优雅关闭 Steam 客户端…")
            if not config_store.shutdown_steam(steam_root, self._platform, timeout=15):
                raise RuntimeError("未能自动退出 Steam，请手动彻底退出后再试。")
        if progress_cb:
            progress_cb(3, 5, "正在写入 config.vdf 下载地区与限速设置…")
        if not options.get("keep_current_region"):
            cid = options.get("cell_id")
            config_store.update_config_vdf_cell_id(config_vdf, int(cid) if cid is not None else None)
        throttle_cleared = config_store.clear_download_throttle(config_vdf) if options.get("clear_throttle") else False
        if progress_cb:
            progress_cb(4, 5, "正在写入 steam_dev.cfg 优化参数…")
        dev_cfg_path = steam_root / "steam_dev.cfg"
        rendered = self.preview_cfg(options)
        if rendered:
            dev_cfg_path.write_text(rendered, encoding="utf-8")
        elif dev_cfg_path.is_file():
            dev_cfg_path.unlink()
        restarted = False
        if auto_restart:
            if progress_cb:
                progress_cb(5, 5, "正在重新启动 Steam 客户端…")
            restarted = self._platform.open_path(str(steam_root / "steam.exe"))
        elif progress_cb:
            progress_cb(5, 5, "写入完成")
        return {
            "ok": True,
            "backup_id": backup["id"],
            "was_running": was_running,
            "restarted": restarted,
            "cell_id": options.get("cell_id"),
            "throttle_cleared": throttle_cleared,
            "steam_dev_cfg_written": bool(rendered),
        }

    def restore(
        self,
        steam_root: Path,
        backup_id: str,
        *,
        auto_restart: bool = True,
        progress_cb: Callable[[int, int, str], None] | None = None,
    ) -> dict[str, Any]:
        safe_id = Path(backup_id).name
        src_dir = paths.backups_dir() / safe_id
        mf_path = src_dir / "manifest.json"
        if not mf_path.is_file():
            raise FileNotFoundError(f"未找到备份快照：{safe_id}")
        manifest = json.loads(mf_path.read_text(encoding="utf-8"))
        if progress_cb:
            progress_cb(1, 4, "正在创建当前状态保护备份…")
        config_store.create_backup(steam_root, label="before_restore")
        was_running = config_store.is_steam_running(self._platform)
        if was_running:
            if progress_cb:
                progress_cb(2, 4, "正在安全关闭 Steam…")
            if not config_store.shutdown_steam(steam_root, self._platform, timeout=15):
                raise RuntimeError("无法关闭正在运行的 Steam，请先手动退出后再试。")
        if progress_cb:
            progress_cb(3, 4, "正在恢复 config.vdf 与 steam_dev.cfg…")
        if manifest.get("has_config_vdf") and (src_dir / "config.vdf").is_file():
            shutil.copy2(src_dir / "config.vdf", steam_root / "config" / "config.vdf")
        target_dev = steam_root / "steam_dev.cfg"
        if manifest.get("has_steam_dev_cfg") and (src_dir / "steam_dev.cfg").is_file():
            shutil.copy2(src_dir / "steam_dev.cfg", target_dev)
        elif target_dev.is_file():
            target_dev.unlink()
        restarted = False
        if auto_restart and was_running:
            if progress_cb:
                progress_cb(4, 4, "正在重新启动 Steam…")
            restarted = self._platform.open_path(str(steam_root / "steam.exe"))
        return {"ok": True, "restored_id": safe_id, "restarted": restarted}

    def run_tool(self, action: str, steam_root: Path | None) -> dict[str, Any]:
        if action == "flush_dns":
            ok, msg = self._platform.flush_dns()
            return {"ok": ok, "message": msg}
        if action == "clear_http_cache":
            if not steam_root:
                return {"ok": False, "message": "未检测到 Steam 目录"}
            if config_store.is_steam_running(self._platform):
                return {"ok": False, "message": "请先点击「安全关闭 Steam」后再清理 HTTP 缓存"}
            cache_dir = steam_root / "appcache" / "httpcache"
            if not cache_dir.is_dir():
                return {"ok": True, "message": "HTTP 缓存目录本就为空"}
            removed = 0
            for child in cache_dir.iterdir():
                try:
                    shutil.rmtree(child, ignore_errors=True) if child.is_dir() else child.unlink(missing_ok=True)
                    removed += 1
                except OSError:
                    continue
            return {"ok": True, "message": f"已清理 {removed} 项 Steam HTTP 缓存"}
        if action == "compare_dns":
            return {"ok": True, "data": self.compare_dns()}
        if action == "launch_steam":
            if not steam_root:
                return {"ok": False, "message": "未检测到 Steam 目录"}
            ok = self._platform.open_path(str(steam_root / "steam.exe"))
            return {"ok": ok, "message": "已发送启动指令" if ok else "启动 Steam 失败"}
        if action == "shutdown_steam":
            if not steam_root:
                return {"ok": False, "message": "未检测到 Steam 目录"}
            ok = config_store.shutdown_steam(steam_root, self._platform, timeout=15)
            return {"ok": ok, "message": "已关闭 Steam" if ok else "关闭超时"}
        uri_map = {
            "open_steam_settings": "steam://open/settings/downloads",
            "open_steam_console": "steam://open/console",
        }
        if action in uri_map:
            ok = self._platform.open_path(uri_map[action])
            return {"ok": ok, "message": f"已调用 {uri_map[action]}" if ok else "调用失败"}
        folder_map: dict[str, Path | None] = {
            "open_backups_dir": paths.backups_dir(),
            "open_logs_dir": (steam_root / "logs") if steam_root else None,
            "open_steam_dir": steam_root,
        }
        if action in folder_map:
            target = folder_map[action]
            if not target or not target.exists():
                return {"ok": False, "message": "目录不存在"}
            ok = self._platform.open_path(str(target))
            return {"ok": ok, "message": f"已打开 {target}" if ok else "打开目录失败"}
        return {"ok": False, "message": f"未知操作：{action}"}
