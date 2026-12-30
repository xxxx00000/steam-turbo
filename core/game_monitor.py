"""Active game download process monitor and network bottleneck analyzer."""

from __future__ import annotations

import ipaddress
import json
import os
import subprocess
import urllib.request
from typing import Any

# Known game launcher/patcher process profiles (lowercase stem without .exe)
KNOWN_GAME_PROCESSES: dict[str, dict[str, Any]] = {
    "yjwj_patcher": {
        "platform": "网易官服",
        "name": "永劫无间更新器",
        "mode": "direct_link",
        "recommended_game_id": "naraka_cn",
        "cdn_domains": ["d90.gdl.netease.com", "d90-06.gdl.netease.com", "l22.gdl.netease.com"],
    },
    "loothoarder": {
        "platform": "网易官服",
        "name": "永劫无间启动器",
        "mode": "direct_link",
        "recommended_game_id": "naraka_cn",
        "cdn_domains": ["d90.gdl.netease.com", "d90-06.gdl.netease.com"],
    },
    "nsh_patcher": {
        "platform": "网易官服",
        "name": "逆水寒更新器",
        "mode": "direct_link",
        "recommended_game_id": "",
        "cdn_domains": ["nsh.gdl.netease.com"],
    },
    "yysls": {
        "platform": "网易官服",
        "name": "燕云十六声启动器",
        "mode": "direct_link",
        "recommended_game_id": "",
        "cdn_domains": [],
    },
    "hyp": {
        "platform": "米哈游 HoYoPlay",
        "name": "米哈游启动器",
        "mode": "direct_link",
        "recommended_game_id": "genshin_cn",
        "cdn_domains": [
            "autopatchcn.yuanshen.com",
            "autopatchcn.bhsr.com",
            "autopatchcn.juequling.com",
        ],
    },
    "hoyoplay": {
        "platform": "米哈游 HoYoPlay",
        "name": "HoYoPlay 启动器",
        "mode": "direct_link",
        "recommended_game_id": "genshin_cn",
        "cdn_domains": [
            "autopatchcn.yuanshen.com",
            "autopatchcn.bhsr.com",
            "autopatchcn.juequling.com",
        ],
    },
    "yuanshen": {
        "platform": "米哈游",
        "name": "原神客户端",
        "mode": "direct_link",
        "recommended_game_id": "genshin_cn",
        "cdn_domains": ["autopatchcn.yuanshen.com"],
    },
    "starrail": {
        "platform": "米哈游",
        "name": "崩坏：星穹铁道",
        "mode": "direct_link",
        "recommended_game_id": "hsr_cn",
        "cdn_domains": ["autopatchcn.bhsr.com"],
    },
    "zenlesszonezero": {
        "platform": "米哈游",
        "name": "绝区零",
        "mode": "direct_link",
        "recommended_game_id": "zzz_cn",
        "cdn_domains": ["autopatchcn.juequling.com"],
    },
    "launcher_kuro": {
        "platform": "库洛游戏",
        "name": "鸣潮启动器",
        "mode": "direct_link",
        "recommended_game_id": "wuwa_cn",
        "cdn_domains": [
            "pcdownload-aliyun.aki-game.com",
            "pcdownload-huoshan.aki-game.com",
            "pcdownload-qcloud.aki-game.com",
        ],
    },
    "kuro": {
        "platform": "库洛游戏",
        "name": "库洛启动器",
        "mode": "direct_link",
        "recommended_game_id": "wuwa_cn",
        "cdn_domains": [
            "pcdownload-aliyun.aki-game.com",
            "pcdownload-huoshan.aki-game.com",
            "pcdownload-qcloud.aki-game.com",
        ],
    },
    "wuthering": {
        "platform": "库洛游戏",
        "name": "鸣潮客户端",
        "mode": "direct_link",
        "recommended_game_id": "wuwa_cn",
        "cdn_domains": [
            "pcdownload-aliyun.aki-game.com",
            "pcdownload-huoshan.aki-game.com",
            "pcdownload-qcloud.aki-game.com",
        ],
    },
    "steam": {
        "platform": "Steam",
        "name": "Steam 客户端",
        "mode": "chunk_protocol",
        "recommended_game_id": "",
        "cdn_domains": ["dl.steam.clngaa.com", "st.dl.eccdnx.com", "xz.pphimalayanrt.com"],
    },
    "wegame": {
        "platform": "腾讯 WeGame",
        "name": "WeGame 客户端",
        "mode": "chunk_protocol",
        "recommended_game_id": "",
        "cdn_domains": [],
    },
    "tgp_daemon": {
        "platform": "腾讯 WeGame",
        "name": "WeGame 下载服务",
        "mode": "chunk_protocol",
        "recommended_game_id": "",
        "cdn_domains": [],
    },
    "rail": {
        "platform": "腾讯 WeGame",
        "name": "WeGame Rail 服务",
        "mode": "chunk_protocol",
        "recommended_game_id": "",
        "cdn_domains": [],
    },
    "dl_service": {
        "platform": "腾讯 WeGame",
        "name": "腾讯游戏下载服务",
        "mode": "chunk_protocol",
        "recommended_game_id": "",
        "cdn_domains": [],
    },
    "epicgameslauncher": {
        "platform": "Epic Games",
        "name": "Epic Games 启动器",
        "mode": "chunk_protocol",
        "recommended_game_id": "",
        "cdn_domains": ["epicgames-download1.akamaized.net"],
    },
    "epicwebhelper": {
        "platform": "Epic Games",
        "name": "Epic WebHelper",
        "mode": "chunk_protocol",
        "recommended_game_id": "",
        "cdn_domains": ["epicgames-download1.akamaized.net"],
    },
    "agent": {
        "platform": "暴雪战网",
        "name": "Battle.net Update Agent",
        "mode": "chunk_protocol",
        "recommended_game_id": "",
        "cdn_domains": ["blzddist1-a.akamaihd.net"],
    },
    "battle.net": {
        "platform": "暴雪战网",
        "name": "Battle.net 客户端",
        "mode": "chunk_protocol",
        "recommended_game_id": "",
        "cdn_domains": ["blzddist1-a.akamaihd.net"],
    },
    "eadownload": {
        "platform": "EA App",
        "name": "EA 下载器",
        "mode": "chunk_protocol",
        "recommended_game_id": "",
        "cdn_domains": [],
    },
    "eadesktop": {
        "platform": "EA App",
        "name": "EA App 客户端",
        "mode": "chunk_protocol",
        "recommended_game_id": "",
        "cdn_domains": [],
    },
    "eabackgroundservice": {
        "platform": "EA App",
        "name": "EA 后台下载服务",
        "mode": "chunk_protocol",
        "recommended_game_id": "",
        "cdn_domains": [],
    },
    "riotclientservices": {
        "platform": "Riot Games",
        "name": "Riot 客户端服务",
        "mode": "chunk_protocol",
        "recommended_game_id": "",
        "cdn_domains": [],
    },
    "riotclientux": {
        "platform": "Riot Games",
        "name": "Riot 客户端界面",
        "mode": "chunk_protocol",
        "recommended_game_id": "",
        "cdn_domains": [],
    },
    "upc": {
        "platform": "Ubisoft Connect",
        "name": "Ubisoft Connect",
        "mode": "chunk_protocol",
        "recommended_game_id": "",
        "cdn_domains": [],
    },
    "ubisoftconnect": {
        "platform": "Ubisoft Connect",
        "name": "Ubisoft Connect 客户端",
        "mode": "chunk_protocol",
        "recommended_game_id": "",
        "cdn_domains": [],
    },
}

_EXCLUDED_NON_GAME = {
    "system",
    "system idle process",
    "registry",
    "memory compression",
    "antigravity",
    "code",
    "chrome",
    "msedge",
    "firefox",
    "explorer",
    "python",
    "powershell",
    "pwsh",
    "svchost",
    "flclash",
    "flclashcore",
    "ghost-downloader-3",
}


def _run_ps(command: str, timeout: int = 12) -> str:
    if os.name != "nt":
        return ""
    wrapped = (
        "[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false); "
        "$ProgressPreference = 'SilentlyContinue'; "
        + command
    )
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", wrapped],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=creationflags,
        )
        return proc.stdout.strip()
    except Exception:
        return ""


def _is_public_ip(ip_str: str) -> bool:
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


def _match_process_profile(name: str) -> dict[str, Any] | None:
    stem = name.lower().removesuffix(".exe").strip()
    if stem in KNOWN_GAME_PROCESSES:
        return KNOWN_GAME_PROCESSES[stem]
    # Substring fallback for launcher variants like "launcher_epic" or "yjwj_updater"
    for key, profile in KNOWN_GAME_PROCESSES.items():
        if len(key) >= 4 and key in stem:
            return profile
    return None


def _batch_geo_lookup(ips: list[str], timeout: float = 4.0) -> tuple[dict[str, Any] | None, dict[str, dict[str, Any]]]:
    """Query public IP and remote IPs geolocation via ip-api.com (graceful fallback)."""
    my_ip: dict[str, Any] | None = None
    geo_map: dict[str, dict[str, Any]] = {}
    unique_ips = [ip for ip in dict.fromkeys(ips) if _is_public_ip(ip)][:30]
    try:
        req = urllib.request.Request(
            "http://ip-api.com/json/?fields=status,query,regionName,city,isp,as&lang=zh-CN",
            headers={"User-Agent": "GameSteamTurbo/2.0"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
            if data.get("status") == "success":
                my_ip = data
    except Exception:
        my_ip = None

    if unique_ips:
        try:
            body = json.dumps(
                [{"query": ip, "lang": "zh-CN"} for ip in unique_ips]
            ).encode("utf-8")
            req = urllib.request.Request(
                "http://ip-api.com/batch?fields=status,query,regionName,city,isp,as",
                data=body,
                headers={"Content-Type": "application/json", "User-Agent": "GameSteamTurbo/2.0"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                rows = json.loads(resp.read().decode("utf-8", errors="replace"))
                if isinstance(rows, list):
                    for row in rows:
                        if row.get("status") == "success" and row.get("query"):
                            geo_map[row["query"]] = row
        except Exception:
            pass
    return my_ip, geo_map


def _isp_family(isp: str) -> str:
    low = (isp or "").lower()
    if any(k in low for k in ("unicom", "china169", "联通")):
        return "unicom"
    if any(k in low for k in ("telecom", "chinanet", "电信")):
        return "telecom"
    if any(k in low for k in ("mobile", "cmcc", "移动")):
        return "mobile"
    return "other"


def analyze_bottlenecks(
    processes: list[dict[str, Any]],
    net_info: dict[str, Any],
    my_ip: dict[str, Any] | None,
) -> list[dict[str, str]]:
    """Pure function turning sampled process/network data into actionable bottleneck verdicts."""
    findings: list[dict[str, str]] = []
    rx_mbs = float(net_info.get("rx_mbs") or 0.0)
    wifi_mbps = float(net_info.get("wifi_rx_mbps") or 0.0)

    if wifi_mbps and wifi_mbps <= 1250:
        findings.append(
            {
                "severity": "warn",
                "code": "wifi_80mhz",
                "title": f"Wi-Fi 协商速率 {int(wifi_mbps)} Mbps（80MHz 频宽上限）",
                "detail": "实际 TCP 吞吐天花板约 85–95 MB/s；如需跑满千兆，可将路由器 5GHz 切至 160MHz 或改用网线。",
            }
        )

    my_region = (my_ip or {}).get("regionName", "")
    my_isp = _isp_family((my_ip or {}).get("isp", ""))

    for proc in processes:
        write_mbs = float(proc.get("write_mbs") or 0.0)
        tcp_count = int(proc.get("public_tcp_count") or 0)
        udp_count = int(proc.get("udp_count") or 0)
        cpu_cores = float(proc.get("cpu_cores") or 0.0)
        mem_mb = float(proc.get("mem_mb") or 0.0)
        label = f"{proc.get('display_name') or proc.get('name')} (PID {proc.get('pid')})"
        eff_speed = max(write_mbs, rx_mbs if len(processes) == 1 else 0.0)

        # Single-connection bottleneck
        if tcp_count == 1 and eff_speed < 45.0:
            findings.append(
                {
                    "severity": "error",
                    "code": "single_conn",
                    "title": f"{label} 仅建立 1 条公网 TCP 连接",
                    "detail": (
                        f"当前写入约 {write_mbs:.1f} MB/s，属于典型的单连接限速/单线程 CDN 拉流。"
                        "若支持直链，建议使用「多线程补丁加速」接管；否则优先绑定本省最优节点。"
                    ),
                }
            )

        # Cross-province / cross-ISP remote IP check
        for rem in proc.get("remote_endpoints", [])[:5]:
            geo = rem.get("geo") or {}
            rem_region = geo.get("regionName", "")
            rem_isp = _isp_family(geo.get("isp", ""))
            if my_region and rem_region and my_region != rem_region:
                findings.append(
                    {
                        "severity": "warn",
                        "code": "cross_region",
                        "title": f"{label} 被调度至跨省节点 {rem.get('ip')}（{rem_region}{geo.get('city', '')}）",
                        "detail": f"本机公网位于{my_region}，跨省调度会抬高 RTT 并压低单连接吞吐，建议到 CDN 优选测试并绑定本省节点。",
                    }
                )
            if my_isp != "other" and rem_isp != "other" and my_isp != rem_isp:
                findings.append(
                    {
                        "severity": "error",
                        "code": "cross_isp",
                        "title": f"{label} 出现跨网调度（{rem.get('ip')} / {geo.get('isp', '')}）",
                        "detail": "跨运营商传输易发生高峰期丢包与严重限速，强烈建议测速后临时绑定同运营商节点到 Hosts。",
                    }
                )

        # P2P / UDP high overhead
        if udp_count >= 3 and (cpu_cores >= 0.5 or mem_mb >= 900):
            findings.append(
                {
                    "severity": "warn",
                    "code": "p2p_overhead",
                    "title": f"{label} 存在 P2P/UDP 高开销（CPU {cpu_cores:.2f} 核 / 内存 {mem_mb:.0f} MB）",
                    "detail": f"开启了 {udp_count} 个 UDP 端点，可能受运营商 CGNAT 限制打洞与单核拼包瓶颈影响。",
                }
            )

    if not findings and processes:
        findings.append(
            {
                "severity": "ok",
                "code": "healthy",
                "title": "未发现明显单连接或跨网异常",
                "detail": "当前活跃进程网络连接与本地链路状态正常。",
            }
        )
    return findings


def scan_active_game_downloads(sample_sec: float = 1.5) -> dict[str, Any]:
    """Sample live network, Wi-Fi link, game processes, and remote endpoints."""
    wait_ms = max(600, min(3000, int(sample_sec * 1000)))
    known_names = list(KNOWN_GAME_PROCESSES.keys())
    known_regex = "|".join(k.replace(".", r"\.") for k in known_names)

    ps_script = f"""
$knownRe = '{known_regex}'
$nic = Get-NetAdapter | Where-Object {{ $_.Status -eq 'Up' -and $_.Virtual -eq $false }} | Sort-Object LinkSpeed -Descending | Select-Object -First 1
$nicName = if ($nic) {{ $nic.Name }} else {{ '' }}
$s1 = if ($nicName) {{ Get-NetAdapterStatistics -Name $nicName -ErrorAction SilentlyContinue }} else {{ $null }}
$p1 = Get-CimInstance Win32_Process | Select-Object ProcessId, Name, WriteTransferCount, ReadTransferCount, KernelModeTime, UserModeTime, WorkingSetSize
Start-Sleep -Milliseconds {wait_ms}
$s2 = if ($nicName) {{ Get-NetAdapterStatistics -Name $nicName -ErrorAction SilentlyContinue }} else {{ $null }}
$p2 = Get-CimInstance Win32_Process | Select-Object ProcessId, Name, WriteTransferCount, ReadTransferCount, KernelModeTime, UserModeTime, WorkingSetSize

$sec = {wait_ms} / 1000.0
$rxMBs = 0.0; $txMBs = 0.0
if ($s1 -and $s2) {{
  $rxMBs = [math]::Round((($s2.ReceivedBytes - $s1.ReceivedBytes) / $sec) / 1MB, 2)
  $txMBs = [math]::Round((($s2.SentBytes - $s1.SentBytes) / $sec) / 1MB, 2)
}}

$wifiInfo = @{{ ssid=''; channel=''; rx_mbps=0; radio='' }}
if ($nicName -match 'Wi-Fi|WLAN') {{
  $wlanOut = netsh wlan show interfaces 2>$null
  foreach ($line in $wlanOut) {{
    if ($line -match '^\\s*SSID\\s*:\\s*(.+)$') {{ $wifiInfo.ssid = $Matches[1].Trim() }}
    elseif ($line -match '^\\s*(?:Channel|信道)\\s*:\\s*(\\d+)') {{ $wifiInfo.channel = $Matches[1].Trim() }}
    elseif ($line -match '^\\s*(?:Receive rate|接收速率)[^:]*:\\s*([\\d.]+)') {{ $wifiInfo.rx_mbps = [double]$Matches[1] }}
    elseif ($line -match '^\\s*(?:Radio type|无线电类型)\\s*:\\s*(.+)$') {{ $wifiInfo.radio = $Matches[1].Trim() }}
  }}
}}

$map1 = @{{}}; foreach ($x in $p1) {{ $map1[$x.ProcessId] = $x }}
$tcpAll = Get-NetTCPConnection -State Established -ErrorAction SilentlyContinue
$udpAll = Get-NetUDPEndpoint -ErrorAction SilentlyContinue

$tcpByPid = @{{}}
foreach ($c in $tcpAll) {{
  if (-not $tcpByPid.ContainsKey($c.OwningProcess)) {{ $tcpByPid[$c.OwningProcess] = @() }}
  $tcpByPid[$c.OwningProcess] += $c
}}
$udpByPid = @{{}}
foreach ($u in $udpAll) {{
  if (-not $udpByPid.ContainsKey($u.OwningProcess)) {{ $udpByPid[$u.OwningProcess] = 0 }}
  $udpByPid[$u.OwningProcess] += 1
}}

$rows = @()
foreach ($x in $p2) {{
  $old = $map1[$x.ProcessId]
  if (-not $old) {{ continue }}
  $w = [math]::Round((($x.WriteTransferCount - $old.WriteTransferCount) / $sec) / 1MB, 2)
  $r = [math]::Round((($x.ReadTransferCount - $old.ReadTransferCount) / $sec) / 1MB, 2)
  $cpu = [math]::Round(((($x.KernelModeTime - $old.KernelModeTime) + ($x.UserModeTime - $old.UserModeTime)) / ($sec * 1e7)), 2)
  $memMB = [math]::Round($x.WorkingSetSize / 1MB, 1)
  $stem = ($x.Name -replace '\\.exe$','').ToLower()
  $isKnown = ($stem -match $knownRe)
  $hasActiveWrite = ($w -ge 1.0)
  if (-not $isKnown -and -not $hasActiveWrite) {{ continue }}
  $conns = @()
  if ($tcpByPid.ContainsKey($x.ProcessId)) {{
    foreach ($tc in $tcpByPid[$x.ProcessId]) {{
      if ($tc.RemoteAddress -notmatch '^(127\\.|::1|0\\.0\\.0\\.0|10\\.|192\\.168\\.|172\\.(1[6-9]|2\\d|3[01])\\.)') {{
        $conns += @{{ ip=$tc.RemoteAddress; port=$tc.RemotePort }}
      }}
    }}
  }}
  $rows += @{{
    pid = [int]$x.ProcessId
    name = [string]$x.Name
    is_known = [bool]$isKnown
    write_mbs = [double]$w
    read_mbs = [double]$r
    cpu_cores = [double]$cpu
    mem_mb = [double]$memMB
    udp_count = [int]($udpByPid[$x.ProcessId] | ForEach-Object {{ $_ }})
    remote_conns = $conns
  }}
}}

@{{
  nic_name = $nicName
  link_speed = if ($nic) {{ [string]$nic.LinkSpeed }} else {{ '' }}
  rx_mbs = $rxMBs
  tx_mbs = $txMBs
  wifi = $wifiInfo
  processes = $rows
}} | ConvertTo-Json -Depth 5 -Compress
"""
    raw = _run_ps(ps_script, timeout=14)
    if not raw:
        return {
            "ok": False,
            "error": "无法采集本机进程与网络状态（非 Windows 或 PowerShell 超时）",
            "net": {},
            "my_ip": None,
            "processes": [],
            "bottlenecks": [],
        }
    try:
        payload = json.loads(raw)
    except Exception:
        return {
            "ok": False,
            "error": "解析系统采样数据失败",
            "net": {},
            "my_ip": None,
            "processes": [],
            "bottlenecks": [],
        }

    raw_procs = payload.get("processes") or []
    if isinstance(raw_procs, dict):
        raw_procs = [raw_procs]

    filtered: list[dict[str, Any]] = []
    remote_ips: list[str] = []
    for item in raw_procs:
        pname = str(item.get("name", ""))
        stem = pname.lower().removesuffix(".exe")
        if stem in _EXCLUDED_NON_GAME and not item.get("is_known"):
            continue
        profile = _match_process_profile(pname)
        conns = item.get("remote_conns") or []
        if isinstance(conns, dict):
            conns = [conns]
        # Group remote connections by IP
        ip_counts: dict[str, dict[str, Any]] = {}
        for c in conns:
            ip = str(c.get("ip", "")).strip()
            if not _is_public_ip(ip):
                continue
            remote_ips.append(ip)
            entry = ip_counts.setdefault(ip, {"ip": ip, "port": c.get("port", 0), "count": 0})
            entry["count"] += 1

        # Hide completely idle known launchers unless they have active IO or public TCP
        if not item.get("write_mbs") and not ip_counts and not item.get("is_known"):
            continue

        filtered.append(
            {
                "pid": item.get("pid"),
                "name": pname,
                "platform": profile["platform"] if profile else "其他/未知进程",
                "display_name": profile["name"] if profile else pname,
                "mode": profile["mode"] if profile else "unknown",
                "recommended_game_id": profile["recommended_game_id"] if profile else "",
                "cdn_domains": profile["cdn_domains"] if profile else [],
                "is_known": bool(profile),
                "write_mbs": float(item.get("write_mbs") or 0.0),
                "read_mbs": float(item.get("read_mbs") or 0.0),
                "cpu_cores": float(item.get("cpu_cores") or 0.0),
                "mem_mb": float(item.get("mem_mb") or 0.0),
                "public_tcp_count": len(conns),
                "udp_count": int(item.get("udp_count") or 0),
                "remote_endpoints": sorted(
                    ip_counts.values(), key=lambda e: e["count"], reverse=True
                ),
            }
        )

    my_ip, geo_map = _batch_geo_lookup(remote_ips)
    for proc in filtered:
        for rem in proc["remote_endpoints"]:
            rem["geo"] = geo_map.get(rem["ip"], {})

    # Sort: active write / known downloading first
    filtered.sort(
        key=lambda p: (
            p["write_mbs"] >= 0.5,
            p["public_tcp_count"] > 0,
            p["write_mbs"],
            p["is_known"],
            p["public_tcp_count"],
        ),
        reverse=True,
    )

    wifi = payload.get("wifi") or {}
    net_info = {
        "nic_name": payload.get("nic_name", ""),
        "link_speed": payload.get("link_speed", ""),
        "rx_mbs": float(payload.get("rx_mbs") or 0.0),
        "rx_mbps": round(float(payload.get("rx_mbs") or 0.0) * 8.0, 1),
        "tx_mbs": float(payload.get("tx_mbs") or 0.0),
        "wifi_ssid": wifi.get("ssid", ""),
        "wifi_channel": wifi.get("channel", ""),
        "wifi_rx_mbps": float(wifi.get("rx_mbps") or 0.0),
        "wifi_radio": wifi.get("radio", ""),
    }

    bottlenecks = analyze_bottlenecks(filtered[:10], net_info, my_ip)

    return {
        "ok": True,
        "net": net_info,
        "my_ip": my_ip,
        "processes": filtered[:15],
        "bottlenecks": bottlenecks,
    }
