"""Internal Steam config, log, backup/restore, and process management."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from core import paths
from core.platform_io import PlatformPort

CREATE_NO_WINDOW = 0x08000000

DOWNLOAD_REGIONS: list[dict[str, Any]] = [
    {"cell_id": 0, "name": "自动检测（按当前 IP 就近分配）", "group": "auto", "note": "推荐默认项，由 Steam 按运营商与地域自动分配"},
    {"cell_id": 47, "name": "中国 - 上海", "group": "domestic", "note": "纯国内华东 CDN 节点"},
    {"cell_id": 48, "name": "中国 - 北京", "group": "domestic", "note": "纯国内华北 CDN 节点"},
    {"cell_id": 49, "name": "中国 - 成都", "group": "domestic", "note": "纯国内西南 CDN 节点"},
    {"cell_id": 202, "name": "中国 - 广州", "group": "domestic", "note": "纯国内华南高带宽 CDN 节点"},
    {"cell_id": 177, "name": "中国 - 深圳 / 华南", "group": "domestic", "note": "纯国内华南 CDN 节点"},
    {"cell_id": 58, "name": "中国 - 香港（参考）", "group": "overseas", "note": "含香港官方 SteamCache，晚高峰易 TLS 拥塞"},
    {"cell_id": 33, "name": "日本 - 东京", "group": "overseas", "note": "含东京 SteamCache，适合拥有高质量国际出口环境"},
    {"cell_id": 31, "name": "新加坡", "group": "overseas", "note": "东南亚 SteamCache"},
    {"cell_id": 41, "name": "荷兰 - 阿姆斯特丹", "group": "overseas", "note": "欧洲节点，适合欧洲地区用户，国内直连延迟高"},
]

REGION_NAME_MAP: dict[int, str] = {int(r["cell_id"]): str(r["name"]) for r in DOWNLOAD_REGIONS}

DEV_CFG_KEYS: list[dict[str, Any]] = [
    {
        "key": "disable_dual_stack",
        "convar": "@bDisableDualStackDownloads",
        "type": "bool",
        "default": True,
        "label": "强制仅走 IPv4 下载（规避 IPv6 异常 / NAT66 瓶颈）",
        "desc": "关闭 Steam 内置双栈客户端的 IPv6 下载倾向；当本地路由器的软件 NAT66 转发能力不足或运营商 IPv6 跨网路由不佳时，可显著提升下载吞吐。",
    },
    {
        "key": "disable_http2",
        "convar": "@nClientDownloadEnableHTTP2PlatformWindows",
        "type": "inv_bool",
        "default": True,
        "label": "关闭 Windows 下载 HTTP/2（改走多路 HTTP/1.1）",
        "desc": "防止部分 CDN 在高并发下被 HTTP/2 单连接流控窗口限速。",
    },
    {
        "key": "max_sockets_per_host",
        "convar": "@cCSClientMaxNumSocketsPerHost",
        "type": "int",
        "default": 24,
        "min": 0,
        "max": 48,
        "label": "单 CDN 主机最大并发 Socket 数（0=不写入）",
        "desc": "突破默认 4~8 条连接限制，高延迟或跨运营商 CDN 下提升总吞吐（高速宽带推荐 16~24）。",
    },
    {
        "key": "default_initial_sources",
        "convar": "@cDefaultInitialDownloadSources",
        "type": "int",
        "default": 10,
        "min": 0,
        "max": 20,
        "label": "初始并发下载源数量（0=不写入）",
        "desc": "开始下载时同时启用的内容服务器数量，避免只先连少数慢源。",
    },
    {
        "key": "max_initial_sources",
        "convar": "@cMaxInitialDownloadSources",
        "type": "int",
        "default": 15,
        "min": 0,
        "max": 30,
        "label": "最大初始下载源数量（0=不写入）",
        "desc": "允许客户端初始并发调度更多内容节点。",
    },
    {
        "key": "max_servers_to_request",
        "convar": "@cMaxContentServersToRequest",
        "type": "int",
        "default": 20,
        "min": 0,
        "max": 40,
        "label": "向目录请求的最大服务器数量（0=不写入）",
        "desc": "从 Steam 目录一次拉取的候选服务器上限。",
    },
    {
        "key": "rate_improvement",
        "convar": "@fDownloadRateImprovementToAddAnotherConnection",
        "type": "float",
        "default": 1.0,
        "min": 0.0,
        "max": 2.0,
        "step": 0.1,
        "label": "追加新连接的增速判定阈值（0=不写入）",
        "desc": "默认 1.2 较保守；降到 1.0 可更积极地自动增加并发连接。",
    },
    {
        "key": "epoch_sec",
        "convar": "@csecUpdateTargetNumConnectionsEpoch",
        "type": "int",
        "default": 3,
        "min": 0,
        "max": 20,
        "label": "并发连接数爬坡评估周期（秒，0=不写入）",
        "desc": "每隔多少秒评估一次是否继续增加连接数，缩短到 3 秒可更快跑满带宽。",
    },
]

PRESETS: dict[str, dict[str, Any]] = {
    "high_speed": {
        "id": "high_speed",
        "name": "高速宽带满速（推荐，500M~2500M+）",
        "desc": "强制仅走 IPv4 绕过路由器 NAT66/IPv6 异常、关闭 Windows HTTP/2、放宽单主机 Socket 至 24 并加速并发连接爬坡，同时清除隐藏限速。",
        "cell_id": 0,
        "use_dev_cfg": True,
        "disable_dual_stack": True,
        "disable_http2": True,
        "max_sockets_per_host": 24,
        "default_initial_sources": 10,
        "max_initial_sources": 15,
        "max_servers_to_request": 20,
        "rate_improvement": 1.0,
        "epoch_sec": 3,
        "clear_throttle": True,
    },
    "balanced": {
        "id": "balanced",
        "name": "标准宽带稳健（100M~500M / 常规路由）",
        "desc": "关闭 Windows HTTP/2 并适度放宽并发连接（单主机 12 Socket），默认保留双栈支持，兼容老旧光猫与普通家用路由器。",
        "cell_id": 0,
        "use_dev_cfg": True,
        "disable_dual_stack": False,
        "disable_http2": True,
        "max_sockets_per_host": 12,
        "default_initial_sources": 6,
        "max_initial_sources": 10,
        "max_servers_to_request": 20,
        "rate_improvement": 1.1,
        "epoch_sec": 5,
        "clear_throttle": True,
    },
    "fix_routing_only": {
        "id": "fix_routing_only",
        "name": "仅修复地区与双栈（最小改动）",
        "desc": "不调整并发连接数，仅将下载地区恢复自动或指定节点，并强制走 IPv4（@bDisableDualStackDownloads 1）与清除限速。",
        "cell_id": 0,
        "use_dev_cfg": True,
        "disable_dual_stack": True,
        "disable_http2": False,
        "max_sockets_per_host": 0,
        "default_initial_sources": 0,
        "max_initial_sources": 0,
        "max_servers_to_request": 0,
        "rate_improvement": 0.0,
        "epoch_sec": 0,
        "clear_throttle": True,
    },
    "auto_clean": {
        "id": "auto_clean",
        "name": "还原 Steam 原厂默认",
        "desc": "移除 CellID 地区覆盖与 steam_dev.cfg 自定义并发参数，完全恢复 Steam 原厂自动调度行为。",
        "cell_id": 0,
        "use_dev_cfg": False,
        "disable_dual_stack": False,
        "disable_http2": False,
        "max_sockets_per_host": 0,
        "default_initial_sources": 0,
        "max_initial_sources": 0,
        "max_servers_to_request": 0,
        "rate_improvement": 0.0,
        "epoch_sec": 0,
        "clear_throttle": False,
    },
}


def detect_steam_root(override: str | None = None) -> Path | None:
    if override:
        p = Path(override).expanduser()
        if (p / "steam.exe").is_file() or (p / "config" / "config.vdf").is_file():
            return p.resolve()

    if os.name == "nt":
        try:
            import winreg

            candidates = [
                (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
                (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamExe"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
            ]
            for hive, subkey, value_name in candidates:
                try:
                    with winreg.OpenKey(hive, subkey) as key:
                        raw, _ = winreg.QueryValueEx(key, value_name)
                        if not raw:
                            continue
                        p = Path(str(raw))
                        if value_name == "SteamExe":
                            p = p.parent
                        if (p / "config" / "config.vdf").is_file() or (p / "steam.exe").is_file():
                            return p.resolve()
                except OSError:
                    continue
        except ImportError:
            pass

    for drive in ("C:", "D:", "E:", "F:", "G:"):
        for suffix in (r"Program Files (x86)\Steam", r"Program Files\Steam", "Steam", r"Games\Steam"):
            p = Path(f"{drive}\\{suffix}")
            if (p / "config" / "config.vdf").is_file() or (p / "steam.exe").is_file():
                return p.resolve()
    return None


def _read_reg_download_throttle() -> int | None:
    if os.name != "nt":
        return None
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            val, _ = winreg.QueryValueEx(key, "DownloadThrottleKbps")
            return int(val)
    except (OSError, ValueError, TypeError):
        return None


def parse_userdata_download_settings(steam_root: Path) -> dict[str, Any]:
    info: dict[str, Any] = {"display_rates_as_bits": False, "local_throttle_kbps": None}
    udata = steam_root / "userdata"
    if not udata.is_dir():
        return info

    latest_file: Path | None = None
    latest_mtime = -1.0
    for child in udata.iterdir():
        if not child.is_dir():
            continue
        lc = child / "config" / "localconfig.vdf"
        if lc.is_file():
            mtime = lc.stat().st_mtime
            if mtime > latest_mtime:
                latest_mtime = mtime
                latest_file = lc
    if not latest_file:
        return info

    text = latest_file.read_text(encoding="utf-8", errors="replace")
    m_bits = re.search(r'"displayratesasbits"\s+"(-?\d+)"', text, re.IGNORECASE)
    if m_bits:
        info["display_rates_as_bits"] = int(m_bits.group(1)) == 1
    m_throt = re.search(r'"DownloadThrottleKbps"\s+"(-?\d+)"', text, re.IGNORECASE)
    if m_throt:
        info["local_throttle_kbps"] = int(m_throt.group(1))
    return info


def parse_config_vdf(config_path: Path) -> dict[str, Any]:
    info: dict[str, Any] = {
        "exists": config_path.is_file(),
        "cell_id_override": None,
        "current_cell_id": None,
        "rate": None,
        "recent_download_rate": None,
        "download_throttle_kbps": None,
        "auto_update_window_enabled": False,
        "display_rates_as_bits": False,
        "ipv6check_http_state": "",
        "ipv6check_udp_state": "",
    }
    if not config_path.is_file():
        return info

    text = config_path.read_text(encoding="utf-8", errors="replace")

    def _find_int(key: str) -> int | None:
        m = re.search(rf'"{re.escape(key)}"\s+"(-?\d+)"', text)
        return int(m.group(1)) if m else None

    def _find_str(key: str) -> str:
        m = re.search(rf'"{re.escape(key)}"\s+"([^"]*)"', text)
        return m.group(1) if m else ""

    info["cell_id_override"] = _find_int("CellIDServerOverride")
    info["current_cell_id"] = _find_int("CurrentCellID")
    info["rate"] = _find_int("Rate")
    info["recent_download_rate"] = _find_int("RecentDownloadRate")
    info["auto_update_window_enabled"] = (_find_int("AutoUpdateWindowEnabled") or 0) == 1
    info["ipv6check_http_state"] = _find_str("ipv6check_http_state")
    info["ipv6check_udp_state"] = _find_str("ipv6check_udp_state")

    vdf_throttle = _find_int("DownloadThrottleKbps")
    ud_info = parse_userdata_download_settings(config_path.parent.parent)
    reg_throttle = _read_reg_download_throttle()
    throttle_candidates = [
        t for t in (vdf_throttle, ud_info.get("local_throttle_kbps"), reg_throttle) if t is not None and t > 0
    ]
    info["download_throttle_kbps"] = max(throttle_candidates) if throttle_candidates else None
    info["display_rates_as_bits"] = bool(ud_info.get("display_rates_as_bits"))
    return info


def clear_download_throttle(config_path: Path) -> bool:
    changed = False
    if config_path.is_file():
        text = config_path.read_text(encoding="utf-8", errors="replace")
        pat = re.compile(r'^([ \t]*)"DownloadThrottleKbps"[ \t]+"[1-9]\d*"[ \t]*$', re.MULTILINE)
        if pat.search(text):
            config_path.write_text(pat.sub(r'\1"DownloadThrottleKbps"\t\t"0"', text), encoding="utf-8")
            changed = True

    if os.name == "nt":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", 0, winreg.KEY_SET_VALUE) as key:
                try:
                    val, _ = winreg.QueryValueEx(key, "DownloadThrottleKbps")
                    if int(val) > 0:
                        winreg.SetValueEx(key, "DownloadThrottleKbps", 0, winreg.REG_DWORD, 0)
                        changed = True
                except OSError:
                    pass
        except OSError:
            pass
    return changed


def update_config_vdf_cell_id(config_path: Path, cell_id: int | None) -> None:
    text = config_path.read_text(encoding="utf-8", errors="replace")
    newline = "\r\n" if "\r\n" in text else "\n"

    def _set_or_remove_key(content: str, key: str, value: str | None, anchor_after: str | None = None) -> str:
        pattern = re.compile(rf'^([ \t]*)"{re.escape(key)}"[ \t]+"[^"]*"[ \t]*$', re.MULTILINE)
        if value is None:
            return re.sub(rf'^[ \t]*"{re.escape(key)}"[ \t]+"[^"]*"[ \t]*\r?\n?', "", content, flags=re.MULTILINE)
        if pattern.search(content):
            return pattern.sub(rf'\1"{key}"\t\t"{value}"', content, count=1)
        if anchor_after:
            anchor_pat = re.compile(rf'^([ \t]*)"{re.escape(anchor_after)}"[ \t]+"[^"]*"[ \t]*$', re.MULTILINE)
            m = anchor_pat.search(content)
            if m:
                indent = m.group(1)
                return content[: m.start()] + f'{m.group(0)}{newline}{indent}"{key}"\t\t"{value}"' + content[m.end() :]
        steam_pat = re.compile(r'^([ \t]*)"Steam"\r?\n\1\{', re.MULTILINE)
        m = steam_pat.search(content)
        if m:
            indent = m.group(1) + "\t"
            return content[: m.end()] + f'{newline}{indent}"{key}"\t\t"{value}"' + content[m.end() :]
        return content

    if cell_id is None or int(cell_id) <= 0:
        text = _set_or_remove_key(text, "CellIDServerOverride", None)
    else:
        cid_str = str(int(cell_id))
        text = _set_or_remove_key(text, "CellIDServerOverride", cid_str, anchor_after="CurrentCellID")
        text = _set_or_remove_key(text, "CurrentCellID", cid_str, anchor_after="CellIDServerOverride")

    config_path.write_text(text, encoding="utf-8")


def _safe_int(val: str | None) -> int | None:
    if val is None:
        return None
    try:
        return int(float(val))
    except ValueError:
        return None


def _safe_float(val: str | None) -> float | None:
    if val is None:
        return None
    try:
        return float(val)
    except ValueError:
        return None


def parse_steam_dev_cfg(cfg_path: Path) -> dict[str, Any]:
    raw = ""
    values: dict[str, str] = {}
    if cfg_path.is_file():
        raw = cfg_path.read_text(encoding="utf-8", errors="replace")
        for line in raw.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith(("//", "#")):
                continue
            parts = stripped.split(None, 1)
            if len(parts) == 2:
                values[parts[0]] = parts[1].strip()

    return {
        "exists": cfg_path.is_file(),
        "raw": raw,
        "convars": values,
        "disable_dual_stack": values.get("@bDisableDualStackDownloads") == "1",
        "disable_http2": values.get("@nClientDownloadEnableHTTP2PlatformWindows") == "0",
        "max_sockets_per_host": _safe_int(values.get("@cCSClientMaxNumSocketsPerHost")),
        "default_initial_sources": _safe_int(values.get("@cDefaultInitialDownloadSources")),
        "max_initial_sources": _safe_int(values.get("@cMaxInitialDownloadSources")),
        "max_servers_to_request": _safe_int(values.get("@cMaxContentServersToRequest")),
        "rate_improvement": _safe_float(values.get("@fDownloadRateImprovementToAddAnotherConnection")),
        "epoch_sec": _safe_int(values.get("@csecUpdateTargetNumConnectionsEpoch")),
    }


def render_steam_dev_cfg(options: dict[str, Any]) -> str:
    lines: list[str] = []
    if options.get("disable_dual_stack"):
        lines.append("@bDisableDualStackDownloads 1")
    if options.get("disable_http2"):
        lines.append("@nClientDownloadEnableHTTP2PlatformWindows 0")
    if (options.get("max_sockets_per_host") or 0) > 0:
        lines.append(f"@cCSClientMaxNumSocketsPerHost {int(options['max_sockets_per_host'])}")
    if (options.get("default_initial_sources") or 0) > 0:
        lines.append(f"@cDefaultInitialDownloadSources {int(options['default_initial_sources'])}")
    if (options.get("max_initial_sources") or 0) > 0:
        lines.append(f"@cMaxInitialDownloadSources {int(options['max_initial_sources'])}")
    if (options.get("max_servers_to_request") or 0) > 0:
        lines.append(f"@cMaxContentServersToRequest {int(options['max_servers_to_request'])}")
    if options.get("rate_improvement") is not None and float(options["rate_improvement"]) > 0:
        lines.append(f"@fDownloadRateImprovementToAddAnotherConnection {float(options['rate_improvement']):.1f}")
    if (options.get("epoch_sec") or 0) > 0:
        lines.append(f"@csecUpdateTargetNumConnectionsEpoch {int(options['epoch_sec'])}")
    return ("\n".join(lines) + "\n") if lines else ""


def parse_library_folders(steam_root: Path) -> list[dict[str, Any]]:
    vdf_path = steam_root / "steamapps" / "libraryfolders.vdf"
    libraries: list[dict[str, Any]] = []
    if not vdf_path.is_file():
        return [{"path": str(steam_root), "drive": steam_root.drive.rstrip("\\")}]
    text = vdf_path.read_text(encoding="utf-8", errors="replace")
    for m in re.finditer(r'"path"\s+"([^"]+)"', text):
        p = Path(m.group(1).replace("\\\\", "\\"))
        libraries.append({"path": str(p), "drive": p.drive.rstrip("\\")})
    if not libraries:
        libraries.append({"path": str(steam_root), "drive": steam_root.drive.rstrip("\\")})
    return libraries


def inspect_downloading_folder(steam_root: Path) -> dict[str, Any]:
    dirs = 0
    total_bytes = 0
    for lib in parse_library_folders(steam_root):
        dl_dir = Path(lib["path"]) / "steamapps" / "downloading"
        if not dl_dir.is_dir():
            continue
        try:
            for item in dl_dir.iterdir():
                if item.is_dir():
                    dirs += 1
                    for sub in item.iterdir():
                        if sub.is_file():
                            total_bytes += sub.stat().st_size
        except OSError:
            continue
    return {"pending_dirs": dirs, "approx_mb": round(total_bytes / (1024 * 1024), 1)}


def _tail_lines(path: Path, max_lines: int) -> list[str]:
    try:
        with path.open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - min(size, max_lines * 240)))
            return fh.read().decode("utf-8", errors="replace").splitlines()[-max_lines:]
    except OSError:
        return []


def parse_content_log(steam_root: Path, max_lines: int = 800) -> dict[str, Any]:
    log_path = steam_root / "logs" / "content_log.txt"
    result: dict[str, Any] = {
        "exists": log_path.is_file(),
        "last_cell_id": None,
        "last_sources_count": None,
        "peak_rate_mbps": 0.0,
        "latest_rate_mbps": None,
        "used_ipv6_in_download": False,
        "used_ipv4_in_download": False,
        "overseas_caches": [],
        "domestic_cdns": [],
        "chunk_failures": 0,
        "server_stats": [],
        "recent_events": [],
    }
    if not log_path.is_file():
        return result

    lines = _tail_lines(log_path, max_lines)
    session_start = 0
    for idx, line in enumerate(lines):
        if "Client version:" in line:
            session_start = idx
    session_lines = lines[session_start:]

    overseas_set: set[str] = set()
    domestic_set: set[str] = set()
    stats_list: list[dict[str, Any]] = []
    rates: list[float] = []

    cell_pat = re.compile(r"Got (\d+) download sources .*?\(CellID (\d+)")
    rate_pat = re.compile(r"Current download rate:\s*([\d.]+)\s*Mbps")
    iface_pat = re.compile(r"Created download interface of type '([^']+)' \(\d+\) to host ([^\s(]+)")
    http_ip_pat = re.compile(r"HTTP(?:/2)? \(([^,]+),\d+\) - ([^\s]+) \((\[?[0-9a-fA-F:.]+\]?):\d+")
    stats_pat = re.compile(
        r"stats:\s*\(([^,]+),\s*\d+\)\s*([^\s:]*):\s*(\d+)\s*Bytes,\s*(\d+)\s*sec\s*\(([\d.]+)\s*Mbps\)"
    )
    fail_pat = re.compile(r"Failed downloading|chunk download failures|Timeout", re.IGNORECASE)

    for line in session_lines:
        if m := cell_pat.search(line):
            result["last_sources_count"] = int(m.group(1))
            result["last_cell_id"] = int(m.group(2))
        if m := rate_pat.search(line):
            val = float(m.group(1))
            rates.append(val)
            result["latest_rate_mbps"] = val
        if m := iface_pat.search(line):
            stype, host = m.group(1), m.group(2)
            if stype == "SteamCache" or "steamcontent.com" in host:
                overseas_set.add(host)
            else:
                domestic_set.add(host)
        if m := http_ip_pat.search(line):
            ip_str = m.group(3)
            if ":" in ip_str and ip_str != "0.0.0.0":
                result["used_ipv6_in_download"] = True
            elif "." in ip_str and ip_str != "0.0.0.0":
                result["used_ipv4_in_download"] = True
        if m := stats_pat.search(line):
            stype, host, nbytes, secs, mbps = m.groups()
            if stype != "Invalid" and host:
                stats_list.append(
                    {"type": stype, "host": host, "bytes": int(nbytes), "seconds": int(secs), "mbps": float(mbps)}
                )
        if fail_pat.search(line):
            result["chunk_failures"] += 1

    if rates:
        result["peak_rate_mbps"] = round(max(rates), 2)
    result["overseas_caches"] = sorted(overseas_set)
    result["domestic_cdns"] = sorted(domestic_set)
    result["server_stats"] = stats_list[-15:]
    result["recent_events"] = [ln for ln in session_lines[-30:] if ln.strip()]
    return result


def parse_connection_log_ipv6(steam_root: Path) -> str:
    log_path = steam_root / "logs" / "connection_log.txt"
    if not log_path.is_file():
        return ""
    pat = re.compile(r"external address = '([^']+)'")
    for line in reversed(_tail_lines(log_path, 200)):
        if m := pat.search(line):
            return m.group(1)
    return ""


def get_steam_processes(platform: PlatformPort) -> list[dict[str, Any]]:
    if os.name != "nt":
        return []
    out = platform.run_powershell(
        "Get-Process steam* -ErrorAction SilentlyContinue | Select-Object Name, Id | ConvertTo-Json -Compress",
        timeout=6,
    )
    if not out:
        return []
    try:
        data = json.loads(out)
        return [data] if isinstance(data, dict) else list(data)
    except Exception:
        return []


def is_steam_running(platform: PlatformPort) -> bool:
    return any(str(p.get("Name", "")).lower() == "steam" for p in get_steam_processes(platform))


def shutdown_steam(steam_root: Path, platform: PlatformPort, timeout: int = 15) -> bool:
    if not is_steam_running(platform):
        return True
    steam_exe = steam_root / "steam.exe"
    if steam_exe.is_file():
        try:
            subprocess.Popen([str(steam_exe), "-shutdown"], creationflags=CREATE_NO_WINDOW)
        except OSError:
            pass

    deadline = time.time() + timeout
    while time.time() < deadline:
        if not get_steam_processes(platform):
            return True
        time.sleep(1.0)

    for proc_name in ("steam.exe", "steamwebhelper.exe"):
        platform.run_cmd(["taskkill", "/F", "/IM", proc_name], timeout=5)
    time.sleep(1.0)
    return not is_steam_running(platform)


def create_backup(steam_root: Path, label: str = "manual") -> dict[str, Any]:
    paths.ensure_runtime_dirs()
    ts = time.strftime("%Y%m%d_%H%M%S")
    safe_label = "".join(c for c in label if c.isalnum() or c in ("-", "_")) or "snap"
    backup_id = f"{ts}_{safe_label}"
    target_dir = paths.backups_dir() / backup_id
    suffix = 1
    while target_dir.exists():
        backup_id = f"{ts}_{safe_label}_{suffix}"
        target_dir = paths.backups_dir() / backup_id
        suffix += 1
    target_dir.mkdir(parents=True, exist_ok=True)

    config_vdf = steam_root / "config" / "config.vdf"
    dev_cfg = steam_root / "steam_dev.cfg"
    vdf_info = parse_config_vdf(config_vdf)

    has_config_vdf = config_vdf.is_file()
    has_dev_cfg = dev_cfg.is_file()
    if has_config_vdf:
        shutil.copy2(config_vdf, target_dir / "config.vdf")
    if has_dev_cfg:
        shutil.copy2(dev_cfg, target_dir / "steam_dev.cfg")

    manifest = {
        "id": backup_id,
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "label": label,
        "steam_root": str(steam_root),
        "has_config_vdf": has_config_vdf,
        "has_steam_dev_cfg": has_dev_cfg,
        "cell_id_override": vdf_info.get("cell_id_override"),
        "current_cell_id": vdf_info.get("current_cell_id"),
    }
    (target_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def list_backups() -> list[dict[str, Any]]:
    paths.ensure_runtime_dirs()
    items: list[dict[str, Any]] = []
    for child in paths.backups_dir().iterdir():
        if not child.is_dir():
            continue
        mf = child / "manifest.json"
        if mf.is_file():
            try:
                items.append(json.loads(mf.read_text(encoding="utf-8")))
            except Exception:
                continue
    items.sort(key=lambda x: str(x.get("id", "")), reverse=True)
    return items[:30]
