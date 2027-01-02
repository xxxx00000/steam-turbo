"""Deep NetworkLab module: active game process diagnosis, multi-DNS CDN probing, and safe hosts management."""

from __future__ import annotations

import concurrent.futures
import json
import os
import re
import socket
import time
import urllib.parse
from pathlib import Path
from typing import Any, Callable

from core.platform_io import (
    PUBLIC_DNS_SERVERS,
    PlatformPort,
    is_public_ip,
    isp_family,
    validate_hostname,
    validate_ipv4,
)

MANAGED_START = "# game-turbo-cdn start"
MANAGED_END = "# game-turbo-cdn end"
LEGACY_START = "# naraka-cdn-temp start"
LEGACY_END = "# naraka-cdn-temp end"

KNOWN_GAME_PROCESSES: dict[str, dict[str, Any]] = {
    "yjwj_patcher": {"platform": "网易官服", "name": "永劫无间更新器", "mode": "direct_link", "recommended_game_id": "naraka_cn", "cdn_domains": ["d90.gdl.netease.com", "d90-06.gdl.netease.com", "l22.gdl.netease.com"]},
    "loothoarder": {"platform": "网易官服", "name": "永劫无间启动器", "mode": "direct_link", "recommended_game_id": "naraka_cn", "cdn_domains": ["d90.gdl.netease.com", "d90-06.gdl.netease.com"]},
    "nsh_patcher": {"platform": "网易官服", "name": "逆水寒更新器", "mode": "direct_link", "recommended_game_id": "", "cdn_domains": ["nsh.gdl.netease.com"]},
    "yysls": {"platform": "网易官服", "name": "燕云十六声启动器", "mode": "direct_link", "recommended_game_id": "", "cdn_domains": []},
    "hyp": {"platform": "米哈游 HoYoPlay", "name": "米哈游启动器", "mode": "direct_link", "recommended_game_id": "genshin_cn", "cdn_domains": ["autopatchcn.yuanshen.com", "autopatchcn.bhsr.com", "autopatchcn.juequling.com"]},
    "hoyoplay": {"platform": "米哈游 HoYoPlay", "name": "HoYoPlay 启动器", "mode": "direct_link", "recommended_game_id": "genshin_cn", "cdn_domains": ["autopatchcn.yuanshen.com", "autopatchcn.bhsr.com", "autopatchcn.juequling.com"]},
    "yuanshen": {"platform": "米哈游", "name": "原神客户端", "mode": "direct_link", "recommended_game_id": "genshin_cn", "cdn_domains": ["autopatchcn.yuanshen.com"]},
    "starrail": {"platform": "米哈游", "name": "崩坏：星穹铁道", "mode": "direct_link", "recommended_game_id": "hsr_cn", "cdn_domains": ["autopatchcn.bhsr.com"]},
    "zenlesszonezero": {"platform": "米哈游", "name": "绝区零", "mode": "direct_link", "recommended_game_id": "zzz_cn", "cdn_domains": ["autopatchcn.juequling.com"]},
    "launcher_kuro": {"platform": "库洛游戏", "name": "鸣潮启动器", "mode": "direct_link", "recommended_game_id": "wuwa_cn", "cdn_domains": ["pcdownload-aliyun.aki-game.com", "pcdownload-huoshan.aki-game.com", "pcdownload-qcloud.aki-game.com"]},
    "kuro": {"platform": "库洛游戏", "name": "库洛启动器", "mode": "direct_link", "recommended_game_id": "wuwa_cn", "cdn_domains": ["pcdownload-aliyun.aki-game.com", "pcdownload-huoshan.aki-game.com", "pcdownload-qcloud.aki-game.com"]},
    "wuthering": {"platform": "库洛游戏", "name": "鸣潮客户端", "mode": "direct_link", "recommended_game_id": "wuwa_cn", "cdn_domains": ["pcdownload-aliyun.aki-game.com", "pcdownload-huoshan.aki-game.com", "pcdownload-qcloud.aki-game.com"]},
    "steam": {"platform": "Steam", "name": "Steam 客户端", "mode": "chunk_protocol", "recommended_game_id": "", "cdn_domains": ["dl.steam.clngaa.com", "st.dl.eccdnx.com", "xz.pphimalayanrt.com"]},
    "wegame": {"platform": "腾讯 WeGame", "name": "WeGame 客户端", "mode": "chunk_protocol", "recommended_game_id": "", "cdn_domains": []},
    "tgp_daemon": {"platform": "腾讯 WeGame", "name": "WeGame 下载服务", "mode": "chunk_protocol", "recommended_game_id": "", "cdn_domains": []},
    "rail": {"platform": "腾讯 WeGame", "name": "WeGame Rail 服务", "mode": "chunk_protocol", "recommended_game_id": "", "cdn_domains": []},
    "dl_service": {"platform": "腾讯 WeGame", "name": "腾讯游戏下载服务", "mode": "chunk_protocol", "recommended_game_id": "", "cdn_domains": []},
    "epicgameslauncher": {"platform": "Epic Games", "name": "Epic Games 启动器", "mode": "chunk_protocol", "recommended_game_id": "", "cdn_domains": ["epicgames-download1.akamaized.net"]},
    "epicwebhelper": {"platform": "Epic Games", "name": "Epic WebHelper", "mode": "chunk_protocol", "recommended_game_id": "", "cdn_domains": ["epicgames-download1.akamaized.net"]},
    "agent": {"platform": "暴雪战网", "name": "Battle.net Update Agent", "mode": "chunk_protocol", "recommended_game_id": "", "cdn_domains": ["blzddist1-a.akamaihd.net"]},
    "battle.net": {"platform": "暴雪战网", "name": "Battle.net 客户端", "mode": "chunk_protocol", "recommended_game_id": "", "cdn_domains": ["blzddist1-a.akamaihd.net"]},
    "eadownload": {"platform": "EA App", "name": "EA 下载器", "mode": "chunk_protocol", "recommended_game_id": "", "cdn_domains": []},
    "eadesktop": {"platform": "EA App", "name": "EA App 客户端", "mode": "chunk_protocol", "recommended_game_id": "", "cdn_domains": []},
    "eabackgroundservice": {"platform": "EA App", "name": "EA 后台下载服务", "mode": "chunk_protocol", "recommended_game_id": "", "cdn_domains": []},
    "riotclientservices": {"platform": "Riot Games", "name": "Riot 客户端服务", "mode": "chunk_protocol", "recommended_game_id": "", "cdn_domains": []},
    "riotclientux": {"platform": "Riot Games", "name": "Riot 客户端界面", "mode": "chunk_protocol", "recommended_game_id": "", "cdn_domains": []},
    "upc": {"platform": "Ubisoft Connect", "name": "Ubisoft Connect", "mode": "chunk_protocol", "recommended_game_id": "", "cdn_domains": []},
    "ubisoftconnect": {"platform": "Ubisoft Connect", "name": "Ubisoft Connect 客户端", "mode": "chunk_protocol", "recommended_game_id": "", "cdn_domains": []},
}

PRESET_CDN_GROUPS: list[dict[str, Any]] = [
    {"id": "naraka_cn", "name": "网易《永劫无间》官服", "domains": ["d90.gdl.netease.com", "d90-06.gdl.netease.com", "l22.gdl.netease.com"], "notes": "多 CDN 轮询易被调度至跨省/跨网节点。"},
    {"id": "hoyo_cn", "name": "米哈游 HoYoPlay（国服）", "domains": ["autopatchcn.yuanshen.com", "autopatchcn.bhsr.com", "autopatchcn.juequling.com"], "notes": "覆盖原神、崩铁、绝区零国服官方更新源。"},
    {"id": "kuro_cn", "name": "库洛《鸣潮》（国服）", "domains": ["pcdownload-aliyun.aki-game.com", "pcdownload-huoshan.aki-game.com", "pcdownload-qcloud.aki-game.com"], "notes": "阿里云 / 火山 / 腾讯三大官方分流源。"},
    {"id": "steam_cn", "name": "Steam 国内 CDN", "domains": ["dl.steam.clngaa.com", "st.dl.eccdnx.com", "xz.pphimalayanrt.com"], "notes": "仅做延迟对比；Steam 建议优先使用「Steam 专项」。"},
    {"id": "global_launchers", "name": "Epic / 战网海外源", "domains": ["epicgames-download1.akamaized.net", "blzddist1-a.akamaihd.net"], "notes": "Akamai 节点，受运营商出海质量影响较大。"},
]

_EXCLUDED_NON_GAME = {
    "system", "system idle process", "registry", "memory compression",
    "antigravity", "code", "chrome", "msedge", "firefox", "explorer",
    "python", "powershell", "pwsh", "svchost", "flclash", "flclashcore", "ghost-downloader-3",
}


def default_hosts_path() -> Path:
    if os.name == "nt":
        return Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "drivers" / "etc" / "hosts"
    return Path("/etc/hosts")


def _strip_block(text: str, start_marker: str, end_marker: str) -> str:
    return re.sub(rf"(?ms)\r?\n?{re.escape(start_marker)}.*?{re.escape(end_marker)}\r?\n?", "\n", text)


def _extract_block(text: str, start_marker: str, end_marker: str, source: str) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for match in re.finditer(rf"(?ms){re.escape(start_marker)}\s*(.*?)\s*{re.escape(end_marker)}", text):
        for raw in match.group(1).splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            if len(parts) >= 2:
                out.append({"ip": parts[0], "host": parts[1], "source": source})
    return out


def parse_managed_hosts(text: str) -> list[dict[str, str]]:
    rows = _extract_block(text, MANAGED_START, MANAGED_END, "game-turbo-cdn")
    rows.extend(_extract_block(text, LEGACY_START, LEGACY_END, "naraka-cdn-temp"))
    return rows


def remove_managed_hosts_text(text: str) -> str:
    cleaned = _strip_block(text, MANAGED_START, MANAGED_END)
    cleaned = _strip_block(cleaned, LEGACY_START, LEGACY_END)
    cleaned = re.sub(r"(\r?\n){3,}", "\n\n", cleaned).rstrip()
    return (cleaned + "\r\n") if cleaned else ""


def apply_managed_hosts_text(text: str, entries: list[tuple[str, str]]) -> str:
    validated: list[tuple[str, str]] = []
    seen: set[str] = set()
    for ip, host in entries:
        v_ip = validate_ipv4(ip)
        v_host = validate_hostname(host)
        if v_host in seen:
            continue
        seen.add(v_host)
        validated.append((v_ip, v_host))
    base = remove_managed_hosts_text(text).rstrip()
    if not validated:
        return (base + "\r\n") if base else ""
    block = "\r\n".join([MANAGED_START] + [f"{ip} {h}" for ip, h in validated] + [MANAGED_END])
    return f"{base}\r\n\r\n{block}\r\n" if base else f"{block}\r\n"


def _match_profile(name: str) -> dict[str, Any] | None:
    stem = name.lower().removesuffix(".exe").strip()
    if stem in KNOWN_GAME_PROCESSES:
        return KNOWN_GAME_PROCESSES[stem]
    for key, profile in KNOWN_GAME_PROCESSES.items():
        if len(key) >= 4 and key in stem:
            return profile
    return None


def analyze_bottlenecks(
    processes: list[dict[str, Any]],
    net_info: dict[str, Any],
    my_ip: dict[str, Any] | None,
) -> list[dict[str, str]]:
    findings: list[dict[str, str]] = []
    rx_mbs = float(net_info.get("rx_mbs") or 0.0)
    wifi_mbps = float(net_info.get("wifi_rx_mbps") or 0.0)

    if wifi_mbps and wifi_mbps <= 1250:
        findings.append({
            "severity": "warn",
            "code": "wifi_80mhz",
            "title": f"Wi-Fi 协商速率 {int(wifi_mbps)} Mbps（80MHz 频宽上限）",
            "detail": "实际 TCP 吞吐天花板约 85–95 MB/s；如需跑满千兆，可将路由器 5GHz 切至 160MHz 或改用网线。",
        })

    my_region = (my_ip or {}).get("regionName", "")
    my_isp = isp_family((my_ip or {}).get("isp", ""))

    for proc in processes:
        write_mbs = float(proc.get("write_mbs") or 0.0)
        tcp_count = int(proc.get("public_tcp_count") or 0)
        udp_count = int(proc.get("udp_count") or 0)
        cpu_cores = float(proc.get("cpu_cores") or 0.0)
        mem_mb = float(proc.get("mem_mb") or 0.0)
        label = f"{proc.get('display_name') or proc.get('name')} (PID {proc.get('pid')})"
        eff_speed = max(write_mbs, rx_mbs if len(processes) == 1 else 0.0)

        if tcp_count == 1 and eff_speed < 45.0:
            findings.append({
                "severity": "error",
                "code": "single_conn",
                "title": f"{label} 仅建立 1 条公网 TCP 连接",
                "detail": f"当前写入约 {write_mbs:.1f} MB/s，属于典型的单连接限速。若支持直链建议使用「多线程补丁加速」；否则优先绑定本省最优节点。",
            })

        for rem in proc.get("remote_endpoints", [])[:5]:
            geo = rem.get("geo") or {}
            rem_region = geo.get("regionName", "")
            rem_isp = isp_family(geo.get("isp", ""))
            if my_region and rem_region and my_region != rem_region:
                findings.append({
                    "severity": "warn",
                    "code": "cross_region",
                    "title": f"{label} 被调度至跨省节点 {rem.get('ip')}（{rem_region}{geo.get('city', '')}）",
                    "detail": f"本机位于{my_region}，跨省调度会抬高延迟并压低单连接吞吐，建议测速后绑定本省节点。",
                })
            if my_isp != "other" and rem_isp != "other" and my_isp != rem_isp:
                findings.append({
                    "severity": "error",
                    "code": "cross_isp",
                    "title": f"{label} 出现跨网调度（{rem.get('ip')} / {geo.get('isp', '')}）",
                    "detail": "跨运营商传输易发生高峰丢包与限速，强烈建议测速后临时绑定同运营商节点。",
                })

        if udp_count >= 3 and (cpu_cores >= 0.5 or mem_mb >= 900):
            findings.append({
                "severity": "warn",
                "code": "p2p_overhead",
                "title": f"{label} 存在 P2P/UDP 高开销（CPU {cpu_cores:.2f} 核 / 内存 {mem_mb:.0f} MB）",
                "detail": f"开启了 {udp_count} 个 UDP 端点，可能受运营商 CGNAT 限制打洞与单核拼包影响。",
            })

    if not findings and processes:
        findings.append({
            "severity": "ok",
            "code": "healthy",
            "title": "未发现明显单连接或跨网异常",
            "detail": "当前活跃进程网络连接与本地链路状态正常。",
        })
    return findings


class NetworkLab:
    """Deep module uniting live game-process diagnosis, multi-DNS CDN probing, and managed hosts."""

    def __init__(self, platform: PlatformPort, hosts_path: Path | None = None) -> None:
        self._platform = platform
        self._hosts_path = hosts_path

    @property
    def hosts_path(self) -> Path:
        return self._hosts_path if self._hosts_path is not None else default_hosts_path()

    def hosts_status(self) -> dict[str, Any]:
        target = self.hosts_path
        bak = target.with_name(target.name + ".bak")
        if not target.is_file():
            return {"exists": False, "path": str(target), "has_backup": bak.is_file(), "entries": []}
        try:
            raw = target.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            return {"exists": True, "path": str(target), "error": str(exc), "entries": []}
        return {"exists": True, "path": str(target), "has_backup": bak.is_file(), "entries": parse_managed_hosts(raw)}

    def bind_hosts(self, entries: list[tuple[str, str]]) -> dict[str, Any]:
        validated = [(validate_ipv4(ip), validate_hostname(host)) for ip, host in entries]
        if not validated:
            raise ValueError("未提供有效的 IP / 域名绑定条目。")
        target = self.hosts_path
        bak = target.with_name(target.name + ".bak")
        original = target.read_text(encoding="utf-8", errors="replace") if target.is_file() else ""
        new_content = apply_managed_hosts_text(original, validated)

        if self._platform.is_admin():
            if target.is_file() and not bak.is_file():
                bak.write_bytes(target.read_bytes())
            target.write_text(new_content, encoding="utf-8", newline="")
            self._platform.flush_dns()
            return {"ok": True, "entries": [{"ip": ip, "host": h} for ip, h in validated], "status": self.hosts_status()}

        lines_ps = "\n".join(f"{ip} {h}" for ip, h in validated)
        script = f"""$ErrorActionPreference = 'Stop'
$hostsPath = '{str(target)}'
$bakPath = '{str(bak)}'
if ((Test-Path $hostsPath) -and -not (Test-Path $bakPath)) {{ Copy-Item -Path $hostsPath -Destination $bakPath -Force }}
$raw = if (Test-Path $hostsPath) {{ [System.IO.File]::ReadAllText($hostsPath, [System.Text.Encoding]::UTF8) }} else {{ '' }}
$raw = [System.Text.RegularExpressions.Regex]::Replace($raw, '(?ms)\\r?\\n?{re.escape(MANAGED_START)}.*?{re.escape(MANAGED_END)}\\r?\\n?', "`n")
$raw = [System.Text.RegularExpressions.Regex]::Replace($raw, '(?ms)\\r?\\n?{re.escape(LEGACY_START)}.*?{re.escape(LEGACY_END)}\\r?\\n?', "`n")
$raw = $raw.TrimEnd()
$block = "{MANAGED_START}`r`n" + (@"
{lines_ps}
"@ -replace "\\r?\\n", "`r`n") + "`r`n{MANAGED_END}"
$out = if ($raw) {{ $raw + "`r`n`r`n" + $block + "`r`n" }} else {{ $block + "`r`n" }}
[System.IO.File]::WriteAllText($hostsPath, $out, (New-Object System.Text.UTF8Encoding($false)))
ipconfig /flushdns | Out-Null
"""
        ok, exit_code, err = self._platform.run_elevated_ps(script)
        manual_block = "\n".join([MANAGED_START] + [f"{ip} {h}" for ip, h in validated] + [MANAGED_END])
        if not ok:
            return {
                "ok": False,
                "error": f"未能提权写入 hosts（{err or f'exit={exit_code}'}）。请以管理员身份运行，或手动追加下列区块至 {target}。",
                "manual_block": manual_block,
                "status": self.hosts_status(),
            }
        verified: dict[str, list[str]] = {}
        for _ip, host in validated:
            try:
                verified[host] = sorted({info[4][0] for info in socket.getaddrinfo(host, None, socket.AF_INET)})
            except OSError:
                verified[host] = []
        return {"ok": True, "entries": [{"ip": ip, "host": h} for ip, h in validated], "verified_dns": verified, "status": self.hosts_status()}

    def clear_hosts(self) -> dict[str, Any]:
        target = self.hosts_path
        original = target.read_text(encoding="utf-8", errors="replace") if target.is_file() else ""
        new_content = remove_managed_hosts_text(original)
        if self._platform.is_admin():
            target.write_text(new_content, encoding="utf-8", newline="")
            self._platform.flush_dns()
            return {"ok": True, "status": self.hosts_status()}

        script = f"""$ErrorActionPreference = 'Stop'
$hostsPath = '{str(target)}'
if (Test-Path $hostsPath) {{
    $raw = [System.IO.File]::ReadAllText($hostsPath, [System.Text.Encoding]::UTF8)
    $raw = [System.Text.RegularExpressions.Regex]::Replace($raw, '(?ms)\\r?\\n?{re.escape(MANAGED_START)}.*?{re.escape(MANAGED_END)}\\r?\\n?', "`n")
    $raw = [System.Text.RegularExpressions.Regex]::Replace($raw, '(?ms)\\r?\\n?{re.escape(LEGACY_START)}.*?{re.escape(LEGACY_END)}\\r?\\n?', "`n")
    [System.IO.File]::WriteAllText($hostsPath, ($raw.TrimEnd() + "`r`n"), (New-Object System.Text.UTF8Encoding($false)))
}}
ipconfig /flushdns | Out-Null
"""
        ok, exit_code, err = self._platform.run_elevated_ps(script)
        if not ok:
            return {"ok": False, "error": f"未能提权清理 hosts（{err or f'exit={exit_code}'}）", "status": self.hosts_status()}
        return {"ok": True, "status": self.hosts_status()}

    def _measure_speed_mbs(self, url: str, ip: str, duration_sec: float = 2.5) -> float | None:
        conn = None
        try:
            conn, path, host = self._platform.open_pinned_http(url, pinned_ip=ip, timeout=3.0)
            conn.request("GET", path, headers={"Host": host, "User-Agent": "GameSteamTurbo/2.1", "Range": "bytes=0-134217727"})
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
            return round((total / elapsed) / (1024 * 1024), 2) if total >= 32768 else None
        except Exception:
            return None
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    def probe_cdn(
        self,
        domains: list[str],
        test_url: str = "",
        progress_cb: Callable[[int, int, str], None] | None = None,
    ) -> dict[str, Any]:
        clean_domains = [validate_hostname(d) for d in domains if d and d.strip()]
        if not clean_domains:
            raise ValueError("请至少输入一个有效的 CDN 域名。")
        if progress_cb:
            progress_cb(1, 5, f"正在解析 {len(clean_domains)} 个 CDN 域名的候选节点…")

        ip_domains: dict[str, set[str]] = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(clean_domains))) as ex:
            futs = {ex.submit(self._platform.resolve_ipv4_multi_dns, d, PUBLIC_DNS_SERVERS): d for d in clean_domains}
            for fut in concurrent.futures.as_completed(futs):
                dom = futs[fut]
                for ip in fut.result():
                    ip_domains.setdefault(ip, set()).add(dom)

        all_ips = sorted(ip_domains.keys())
        if not all_ips:
            return {"domains": clean_domains, "my_ip": None, "nodes": [], "recommended_ip": None, "error": "未能解析到任何 IPv4 候选节点。"}

        if progress_cb:
            progress_cb(2, 5, f"共发现 {len(all_ips)} 个唯一 IP，正在查询归属地与运营商…")
        my_ip, geo_map = self._platform.lookup_geo(all_ips)

        if progress_cb:
            progress_cb(3, 5, f"正在并发测试 {len(all_ips)} 个节点的 TCP 443 握手延迟…")
        rtt_map: dict[str, float | None] = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(16, len(all_ips))) as ex:
            futs = {ex.submit(self._platform.tcp_rtt_ms, ip, 443, 2.2): ip for ip in all_ips}
            for fut in concurrent.futures.as_completed(futs):
                rtt_map[futs[fut]] = fut.result()

        my_region = (my_ip or {}).get("regionName", "")
        my_isp = isp_family((my_ip or {}).get("isp", ""))
        nodes: list[dict[str, Any]] = []
        for ip in all_ips:
            geo = geo_map.get(ip, {})
            region = geo.get("regionName", "")
            isp = geo.get("isp", "")
            nodes.append({
                "ip": ip,
                "domains": sorted(ip_domains[ip]),
                "rtt_ms": rtt_map.get(ip),
                "region": region,
                "city": geo.get("city", ""),
                "isp": isp,
                "same_region": bool(my_region and region and my_region == region),
                "same_isp": bool(my_isp != "other" and isp_family(isp) == my_isp),
                "speed_mbs": None,
            })

        nodes.sort(key=lambda n: (n["rtt_ms"] is None, not (n["same_region"] and n["same_isp"]), not n["same_isp"], n["rtt_ms"] if n["rtt_ms"] is not None else 9999.0))

        clean_url = (test_url or "").strip()
        if clean_url.startswith(("http://", "https://")):
            top = [n for n in nodes if n["rtt_ms"] is not None][:5]
            if progress_cb:
                progress_cb(4, 5, f"正在对前 {len(top)} 个低延迟节点实测单连接吞吐…")
            for idx, node in enumerate(top, start=1):
                node["speed_mbs"] = self._measure_speed_mbs(clean_url, node["ip"], duration_sec=2.5)
                if progress_cb:
                    progress_cb(4, 5, f"吞吐测速 ({idx}/{len(top)}) {node['ip']}: {node['speed_mbs'] or '不可用'}")
            nodes.sort(key=lambda n: (n["speed_mbs"] is None and n["rtt_ms"] is None, -(n["speed_mbs"] or 0.0), not (n["same_region"] and n["same_isp"]), n["rtt_ms"] if n["rtt_ms"] is not None else 9999.0))

        recommended = nodes[0]["ip"] if nodes and (nodes[0]["rtt_ms"] is not None or nodes[0]["speed_mbs"]) else None
        if progress_cb:
            progress_cb(5, 5, f"测速完成，推荐节点：{recommended or '无可用节点'}")
        return {"domains": clean_domains, "my_ip": my_ip, "nodes": nodes, "recommended_ip": recommended, "hosts_status": self.hosts_status()}

    def diagnose_active_games(self, sample_sec: float = 1.5) -> dict[str, Any]:
        wait_ms = max(600, min(3000, int(sample_sec * 1000)))
        known_regex = "|".join(k.replace(".", r"\.") for k in KNOWN_GAME_PROCESSES)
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
  foreach ($line in (netsh wlan show interfaces 2>$null)) {{
    if ($line -match '^\\s*SSID\\s*:\\s*(.+)$') {{ $wifiInfo.ssid = $Matches[1].Trim() }}
    elseif ($line -match '^\\s*(?:Channel|信道)\\s*:\\s*(\\d+)') {{ $wifiInfo.channel = $Matches[1].Trim() }}
    elseif ($line -match '^\\s*(?:Receive rate|接收速率)[^:]*:\\s*([\\d.]+)') {{ $wifiInfo.rx_mbps = [double]$Matches[1] }}
    elseif ($line -match '^\\s*(?:Radio type|无线电类型)\\s*:\\s*(.+)$') {{ $wifiInfo.radio = $Matches[1].Trim() }}
  }}
}}
$map1 = @{{}}; foreach ($x in $p1) {{ $map1[$x.ProcessId] = $x }}
$tcpByPid = @{{}}
foreach ($c in (Get-NetTCPConnection -State Established -ErrorAction SilentlyContinue)) {{
  if (-not $tcpByPid.ContainsKey($c.OwningProcess)) {{ $tcpByPid[$c.OwningProcess] = @() }}
  $tcpByPid[$c.OwningProcess] += $c
}}
$udpByPid = @{{}}
foreach ($u in (Get-NetUDPEndpoint -ErrorAction SilentlyContinue)) {{
  if (-not $udpByPid.ContainsKey($u.OwningProcess)) {{ $udpByPid[$u.OwningProcess] = 0 }}
  $udpByPid[$u.OwningProcess] += 1
}}
$rows = @()
foreach ($x in $p2) {{
  $old = $map1[$x.ProcessId]; if (-not $old) {{ continue }}
  $w = [math]::Round((($x.WriteTransferCount - $old.WriteTransferCount) / $sec) / 1MB, 2)
  $r = [math]::Round((($x.ReadTransferCount - $old.ReadTransferCount) / $sec) / 1MB, 2)
  $cpu = [math]::Round(((($x.KernelModeTime - $old.KernelModeTime) + ($x.UserModeTime - $old.UserModeTime)) / ($sec * 1e7)), 2)
  $memMB = [math]::Round($x.WorkingSetSize / 1MB, 1)
  $stem = ($x.Name -replace '\\.exe$','').ToLower()
  $isKnown = ($stem -match $knownRe)
  if (-not $isKnown -and $w -lt 1.0) {{ continue }}
  $conns = @()
  if ($tcpByPid.ContainsKey($x.ProcessId)) {{
    foreach ($tc in $tcpByPid[$x.ProcessId]) {{
      if ($tc.RemoteAddress -notmatch '^(127\\.|::1|0\\.0\\.0\\.0|10\\.|192\\.168\\.|172\\.(1[6-9]|2\\d|3[01])\\.)') {{
        $conns += @{{ ip=$tc.RemoteAddress; port=$tc.RemotePort }}
      }}
    }}
  }}
  $rows += @{{ pid=[int]$x.ProcessId; name=[string]$x.Name; is_known=[bool]$isKnown; write_mbs=[double]$w; read_mbs=[double]$r; cpu_cores=[double]$cpu; mem_mb=[double]$memMB; udp_count=[int]($udpByPid[$x.ProcessId] | ForEach-Object {{ $_ }}); remote_conns=$conns }}
}}
@{{ nic_name=$nicName; link_speed=if($nic){{[string]$nic.LinkSpeed}}else{{''}}; rx_mbs=$rxMBs; tx_mbs=$txMBs; wifi=$wifiInfo; processes=$rows }} | ConvertTo-Json -Depth 5 -Compress
"""
        raw = self._platform.run_powershell(ps_script, timeout=14)
        if not raw:
            return {"ok": False, "error": "无法采集本机进程与网络状态（非 Windows 或 PowerShell 超时）", "net": {}, "my_ip": None, "processes": [], "bottlenecks": []}
        try:
            payload = json.loads(raw)
        except Exception:
            return {"ok": False, "error": "解析系统采样数据失败", "net": {}, "my_ip": None, "processes": [], "bottlenecks": []}

        raw_procs = payload.get("processes") or []
        if isinstance(raw_procs, dict):
            raw_procs = [raw_procs]
        filtered: list[dict[str, Any]] = []
        remote_ips: list[str] = []
        for item in raw_procs:
            pname = str(item.get("name", ""))
            if pname.lower().removesuffix(".exe") in _EXCLUDED_NON_GAME and not item.get("is_known"):
                continue
            profile = _match_profile(pname)
            conns = item.get("remote_conns") or []
            if isinstance(conns, dict):
                conns = [conns]
            ip_counts: dict[str, dict[str, Any]] = {}
            for c in conns:
                ip = str(c.get("ip", "")).strip()
                if not is_public_ip(ip):
                    continue
                remote_ips.append(ip)
                entry = ip_counts.setdefault(ip, {"ip": ip, "port": c.get("port", 0), "count": 0})
                entry["count"] += 1
            if not item.get("write_mbs") and not ip_counts and not item.get("is_known"):
                continue
            filtered.append({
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
                "remote_endpoints": sorted(ip_counts.values(), key=lambda e: e["count"], reverse=True),
            })

        my_ip, geo_map = self._platform.lookup_geo(remote_ips)
        for proc in filtered:
            for rem in proc["remote_endpoints"]:
                rem["geo"] = geo_map.get(rem["ip"], {})
        filtered.sort(key=lambda p: (p["write_mbs"] >= 0.5, p["public_tcp_count"] > 0, p["write_mbs"], p["is_known"], p["public_tcp_count"]), reverse=True)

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
        return {"ok": True, "net": net_info, "my_ip": my_ip, "processes": filtered[:15], "bottlenecks": analyze_bottlenecks(filtered[:10], net_info, my_ip)}
