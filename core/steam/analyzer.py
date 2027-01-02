"""Pure Steam diagnostic rules, scoring, NAT66 evaluation, and admin command builder."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from core.steam import config_store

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


def parse_link_speed_mbps(link_speed: str) -> float | None:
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


def evaluate_nat66_risk(
    *,
    has_ula_ipv6: bool,
    has_global_ipv6: bool,
    used_ipv6_in_download: bool,
    ipv4_mbps: float | None = None,
    ipv6_mbps: float | None = None,
) -> dict[str, Any]:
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


def build_admin_commands(steam_root: Path | None) -> dict[str, str]:
    libs = config_store.parse_library_folders(steam_root) if steam_root else []
    ex_paths: list[str] = []
    for lib in libs:
        lp = Path(lib["path"])
        ex_paths.append(str(lp / "steamapps" / "downloading"))
        ex_paths.append(str(lp / "steamapps" / "common"))
    if not ex_paths:
        ex_paths = [r"C:\Program Files (x86)\Steam\steamapps\downloading"]
    return {
        "defender": "\n".join(f'Add-MpPreference -ExclusionPath "{p}"' for p in ex_paths),
        "tcp": "netsh int tcp set global autotuninglevel=normal\nnetsh int tcp set global rss=enabled",
    }


def score_findings(
    *,
    vdf_info: dict[str, Any],
    dev_cfg: dict[str, Any],
    content_log: dict[str, Any],
    dl_cache: dict[str, Any],
    net_info: dict[str, Any],
    hw_info: dict[str, Any],
    hosts_info: dict[str, Any],
) -> tuple[int, list[dict[str, Any]], dict[str, Any]]:
    """Pure 10-point Steam bottleneck evaluation returning (score, findings, recommend)."""
    findings: list[dict[str, Any]] = []
    score = 100
    primary_link = net_info.get("primary_link_mbps")
    is_high_speed = primary_link is None or primary_link >= 500.0

    recommend: dict[str, Any] = {
        "preset": "high_speed" if is_high_speed else "balanced",
        "cell_id": vdf_info.get("cell_id_override") or 0,
        "disable_dual_stack": False,
        "disable_http2": True,
        "max_sockets_per_host": 24 if is_high_speed else 12,
        "clear_throttle": False,
    }

    # 1. Download region & overseas nodes
    override_cid = vdf_info.get("cell_id_override")
    effective_cid = override_cid if override_cid is not None else vdf_info.get("current_cell_id")
    region_name = config_store.REGION_NAME_MAP.get(
        effective_cid if effective_cid is not None else -1,
        f"CellID {effective_cid}" if effective_cid is not None else "自动",
    )
    overseas_caches = content_log.get("overseas_caches") or []
    if effective_cid in (41, 33, 31, 58) or overseas_caches:
        score -= 22
        recommend["cell_id"] = 202
        findings.append({
            "id": "region",
            "title": "Steam 下载地区与节点调度",
            "level": "error" if (effective_cid == 41 or overseas_caches) else "warn",
            "summary": f"当前区域为「{region_name}」"
            + (f"，近期下载命中了 {len(overseas_caches)} 个海外 SteamCache 节点，跨国延迟与 TLS 握手可能严重拉低并发吞吐。" if overseas_caches else "，若非拥有高质量国际出口，建议改回自动检测或本地就近节点。"),
            "detail": f"涉及节点：{', '.join(overseas_caches[:6]) or region_name}。国内用户推荐设为「自动检测 (0)」或北京/上海/广州等纯国内节点。",
        })
    else:
        findings.append({
            "id": "region",
            "title": "Steam 下载地区与节点调度",
            "level": "ok",
            "summary": f"当前下载区域：{region_name}（近期日志未见海外慢速节点抢槽）",
            "detail": f"近期命中的 CDN：{', '.join(content_log.get('domestic_cdns') or []) or '暂无近期下载记录'}",
        })

    # 2. Throttle & units
    throttle = vdf_info.get("download_throttle_kbps")
    bits_mode = bool(vdf_info.get("display_rates_as_bits"))
    unit_tip = "当前界面单位为 Mbps（bps）" if bits_mode else "当前界面单位为 MB/s（100M≈12.5 MB/s，300M≈37.5 MB/s，1000M≈125 MB/s）"
    if throttle and throttle > 0:
        score -= 22
        recommend["clear_throttle"] = True
        findings.append({
            "id": "steam_throttle",
            "title": "Steam 客户端限速与显示单位",
            "level": "error",
            "summary": f"检测到 Steam 启用了隐藏/手动下载限速：{throttle} KB/s（约 {round(throttle / 1024, 1)} MB/s）。",
            "detail": f"{unit_tip}。优化器可一键为您清除此限速。",
        })
    else:
        findings.append({
            "id": "steam_throttle",
            "title": "Steam 客户端限速与显示单位",
            "level": "ok",
            "summary": f"未设置 Steam 客户端下载限速；{unit_tip}。",
            "detail": "请注意区分运营商带宽单位 Mbps 与 Steam 默认显示单位 MB/s（8 Mbps = 1 MB/s）。",
        })

    # 3. IPv6 / NAT66
    nat66_eval = evaluate_nat66_risk(
        has_ula_ipv6=bool(net_info.get("has_ula_ipv6")),
        has_global_ipv6=bool(net_info.get("has_global_ipv6")),
        used_ipv6_in_download=bool(content_log.get("used_ipv6_in_download")),
    )
    if nat66_eval["nat66_topology"] and not dev_cfg.get("disable_dual_stack"):
        score -= 22
        recommend["disable_dual_stack"] = True
        findings.append({
            "id": "ipv6_dualstack",
            "title": "IPv6 双栈与路由器 NAT66 瓶颈",
            "level": "error",
            "summary": "本机仅获取了内网 ULA IPv6（fd...）且处于多级路由，Steam 默认优先走双栈 IPv6，极易触发路由器软件 NAT66 转发性能瓶颈。",
            "detail": "多数家用路由器仅对 IPv4 开启硬件 NAT 加速，而 NAT66 依靠路由器 CPU 转发。建议开启「强制仅走 IPv4 下载」或运行「IPv4 vs IPv6 对比测速」验证。",
        })
    elif dev_cfg.get("disable_dual_stack"):
        recommend["disable_dual_stack"] = True
        findings.append({
            "id": "ipv6_dualstack",
            "title": "IPv6 双栈与路由器 NAT66 瓶颈",
            "level": "ok",
            "summary": "已启用 @bDisableDualStackDownloads 1，Steam 下载强制走 IPv4 硬件转发路径。",
            "detail": "不影响系统其他软件的 IPv6 访问；若您的路由器和运营商 IPv6 直连性能优异，也可随时取消勾选。",
        })
    else:
        findings.append({
            "id": "ipv6_dualstack",
            "title": "IPv6 双栈与路由器 NAT66 瓶颈",
            "level": "warn" if net_info.get("double_nat") else "ok",
            "summary": "未检测到 ULA NAT66 特征" + ("（但检测到多层内网路由）" if net_info.get("double_nat") else ""),
            "detail": f"内网私网跳点：{', '.join(net_info.get('private_hops') or []) or '单层路由'}。建议运行「IPv4 vs IPv6 对比测速」确认哪条链路更快。",
        })

    # 4. steam_dev.cfg concurrency & HTTP/2
    if not dev_cfg.get("exists") or not dev_cfg.get("disable_http2") or (dev_cfg.get("max_sockets_per_host") or 0) < 12:
        score -= 15
        findings.append({
            "id": "dev_cfg",
            "title": "Steam 并发连接数与 HTTP/2 策略",
            "level": "warn",
            "summary": "尚未应用完整的并发优化参数（steam_dev.cfg），跨省或跨网 CDN 下单源吞吐易受 HTTP/2 窗口与默认 Socket 上限约束。",
            "detail": "通过关闭 Windows HTTP/2 并放宽单主机最大并发 Socket 数（12~24），可让高速宽带充分跑满。",
        })
    else:
        findings.append({
            "id": "dev_cfg",
            "title": "Steam 并发连接数与 HTTP/2 策略",
            "level": "ok",
            "summary": f"steam_dev.cfg 已生效（单主机 Socket 上限 {dev_cfg.get('max_sockets_per_host')}，HTTP/2 已关闭）。",
            "detail": "已配置多源初始化与更快连接爬坡周期。",
        })

    # 5. Physical link speed & Wi-Fi
    wlan = net_info.get("wlan") or {}
    nic_parts = [f"{a.get('Name')} ({a.get('LinkSpeed')})" for a in (net_info.get("adapters") or [])]
    rssi_val = int(wlan["rssi"]) if wlan.get("rssi") and str(wlan["rssi"]).lstrip("-").isdigit() else None
    if primary_link is not None and primary_link <= 100.0:
        score -= 22
        findings.append({
            "id": "link_speed",
            "title": "物理网卡协商速率与无线信号",
            "level": "error",
            "summary": f"检测到当前主网卡协商速率仅 {primary_link} Mbps（百兆上限），百兆以上宽带绝无可能跑满！",
            "detail": f"活跃网卡：{', '.join(nic_parts)}。若为有线连接，请检查网线是否损坏/非超五类(Cat5e+)、路由器网口是否为百兆口或网卡双工设置；若为 Wi-Fi，请切到 5GHz/6GHz。",
        })
    elif wlan and ((rssi_val is not None and rssi_val < -70) or (primary_link is not None and primary_link < 400)):
        score -= 12
        findings.append({
            "id": "link_speed",
            "title": "物理网卡协商速率与无线信号",
            "level": "warn",
            "summary": f"当前使用无线连接（{wlan.get('ssid', 'Wi-Fi')}，信号 {wlan.get('signal', '?')} / RSSI {wlan.get('rssi', '?')} dBm），速率 {primary_link or wlan.get('rx_mbps', '?')} Mbps。",
            "detail": "Wi-Fi 穿墙、2.4GHz 频段或信道干扰会直接导致真实吞吐腰斩，建议靠近路由器 5GHz 频段或改用千兆/2.5G 有线网线。",
        })
    else:
        wlan_note = f"；Wi-Fi {wlan.get('signal', '?')} (RSSI {wlan.get('rssi', '?')} dBm)" if wlan else ""
        findings.append({
            "id": "link_speed",
            "title": "物理网卡协商速率与无线信号",
            "level": "ok",
            "summary": f"物理链路正常：{', '.join(nic_parts) or '正常'}{wlan_note}。",
            "detail": "本地物理接入层速率充裕，非网线或信号瓶颈。",
        })

    # 6. Windows TCP stack
    tcp_auto = net_info.get("tcp_autotuning", "")
    rss_ok = net_info.get("rss_enabled")
    if (tcp_auto and tcp_auto.lower() not in ("normal", "experimental")) or rss_ok is False:
        score -= 14
        findings.append({
            "id": "tcp_stack",
            "title": "Windows TCP 协议栈调优",
            "level": "warn",
            "summary": f"TCP 自动调谐={tcp_auto or '未知'}，RSS={'开启' if rss_ok else '关闭' if rss_ok is False else '未知'}，可能限制高带宽吞吐。",
            "detail": "请在「实时监控」页复制管理员命令恢复 autotuninglevel=normal 与 rss=enabled。",
        })
    else:
        findings.append({
            "id": "tcp_stack",
            "title": "Windows TCP 协议栈调优",
            "level": "ok",
            "summary": f"Auto-Tuning: {tcp_auto or 'Normal'}，拥塞控制: {net_info.get('congestion_provider') or 'default'}，RSS 正常。",
            "detail": "Windows 系统网络协议栈窗口与多核分发正常。",
        })

    # 7. Proxy / Accelerator / TUN
    proxies = net_info.get("proxy_processes") or []
    tuns = net_info.get("tun_adapters") or []
    if net_info.get("system_proxy_enabled") or tuns or proxies:
        score -= 8
        names = ", ".join(p["name"] for p in proxies[:5])
        tun_names = ", ".join(t.get("Name", "") for t in tuns[:3])
        findings.append({
            "id": "proxy",
            "title": "代理软件与虚拟 TUN 网卡",
            "level": "warn",
            "summary": f"检测到代理/加速器进程（{names or '无'}）" + (f" 及虚拟网卡（{tun_names}）" if tun_names else "") + "。",
            "detail": "如果开启了全局代理或 TUN 模式接管 Steam 流量，下载速度会受限于代理节点带宽且可能拉取海外节点。",
        })
    else:
        findings.append({
            "id": "proxy",
            "title": "代理软件与虚拟 TUN 网卡",
            "level": "ok",
            "summary": "未检测到开启中的系统代理、WinHTTP 代理或冲突 TUN 网卡。",
            "detail": "Steam 流量处于直连状态。",
        })

    # 8. Download cache & chunk errors
    chunk_fails = int(content_log.get("chunk_failures") or 0)
    pending_dirs = int(dl_cache.get("pending_dirs") or 0)
    if chunk_fails >= 5:
        score -= 10
        findings.append({
            "id": "download_cache",
            "title": "Steam 下载缓存与分块错误",
            "level": "warn",
            "summary": f"最近日志出现 {chunk_fails} 次分块下载超时/失败，downloading 缓存目录存在 {pending_dirs} 个未完成任务（约 {dl_cache.get('approx_mb', 0)} MB）。",
            "detail": "可在「工具箱」清理 Steam HTTP 缓存，或在 Steam 设置中清除下载缓存并切换更稳定的下载地区。",
        })
    else:
        findings.append({
            "id": "download_cache",
            "title": "Steam 下载缓存与分块错误",
            "level": "ok",
            "summary": f"近期下载日志无异常分块重传（downloading 未完成目录 {pending_dirs} 个）。",
            "detail": "下载分块校验与本地缓存状态健康。",
        })

    # 9. Disk / CPU / Defender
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
        findings.append({
            "id": "disk_defender",
            "title": "游戏库磁盘、CPU 与杀毒扫描",
            "level": "warn",
            "summary": ("游戏库位于机械硬盘 (HDD)，边下边解压写入易达到盘体极限" if has_hdd else "部分游戏库磁盘剩余空间不足 30 GB 或低于 10%，SSD 缓存空间不足易掉速") + "。",
            "detail": "高速下载建议安装到剩余空间充裕的 NVMe SSD；若开启 Defender 实时扫描，可将 steamapps\\downloading 加入排除项。",
        })
    else:
        lib_desc = " | ".join(f"{l['drive']} ({l['media']}, 剩余 {l['free_gb']} GB)" for l in libs)
        def_note = "Windows Defender 实时扫描开启（大游戏解压时如 CPU 吃紧可加目录排除）" if def_rt else "安全扫描正常"
        findings.append({
            "id": "disk_defender",
            "title": "游戏库磁盘、CPU 与杀毒扫描",
            "level": "ok",
            "summary": f"{hw_info.get('cpu_name') or 'CPU'} ({hw_info.get('logical_cpus')} 线程) + {lib_desc or 'SSD'}。",
            "detail": def_note,
        })

    # 10. Hosts & DNS
    steam_hosts = hosts_info.get("steam_entries") or []
    if steam_hosts:
        score -= 10
        findings.append({
            "id": "dns_hosts",
            "title": "系统 Hosts 与 DNS 解析",
            "level": "warn",
            "summary": f"发现 {len(steam_hosts)} 条 Steam 相关 Hosts 记录，可能覆盖默认 CDN 调度导致连到失效或慢速节点。",
            "detail": "；".join(steam_hosts[:5]),
        })
    else:
        findings.append({
            "id": "dns_hosts",
            "title": "系统 Hosts 与 DNS 解析",
            "level": "ok",
            "summary": f"Hosts 文件纯净，当前系统 DNS：{', '.join(net_info.get('dns_servers') or []) or '默认'}。",
            "detail": "可在「节点与 DNS」页对比系统 DNS 与公共 DNS（223.5.5.5 / 119.29.29.29）的解析结果。",
        })

    return max(0, min(100, score)), findings, recommend
