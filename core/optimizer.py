"""Universal optimization presets, backup/restore management, and toolbox actions."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

from core import diagnostics, paths, steam_env

CREATE_NO_WINDOW = 0x08000000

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


def build_admin_commands(steam_root: Path | None) -> dict[str, str]:
    """Generate copyable Windows Administrator PowerShell commands tailored to this PC's Steam libraries."""
    libs = steam_env.parse_library_folders(steam_root) if steam_root else []
    ex_paths: list[str] = []
    for lib in libs:
        lp = Path(lib["path"])
        ex_paths.append(str(lp / "steamapps" / "downloading"))
        ex_paths.append(str(lp / "steamapps" / "common"))
    if not ex_paths:
        ex_paths = [r"C:\Program Files (x86)\Steam\steamapps\downloading"]

    defender_cmds = "\n".join(f'Add-MpPreference -ExclusionPath "{p}"' for p in ex_paths)
    tcp_cmds = (
        "netsh int tcp set global autotuninglevel=normal\n"
        "netsh int tcp set global rss=enabled"
    )
    return {
        "defender": defender_cmds,
        "tcp": tcp_cmds,
    }


def create_backup(steam_root: Path, label: str = "manual") -> dict[str, Any]:
    """Snapshot config.vdf and steam_dev.cfg into a timestamped folder under backups/."""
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
    vdf_info = steam_env.parse_config_vdf(config_vdf)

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
    """Return available backup snapshots sorted newest first."""
    paths.ensure_runtime_dirs()
    items: list[dict[str, Any]] = []
    for child in paths.backups_dir().iterdir():
        if not child.is_dir():
            continue
        mf = child / "manifest.json"
        if mf.is_file():
            try:
                data = json.loads(mf.read_text(encoding="utf-8"))
                items.append(data)
            except Exception:
                continue
    items.sort(key=lambda x: str(x.get("id", "")), reverse=True)
    return items[:30]


def restore_backup(
    steam_root: Path,
    backup_id: str,
    *,
    auto_restart: bool = True,
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> dict[str, Any]:
    """Restore Steam config.vdf and steam_dev.cfg losslessly from a backup snapshot."""
    safe_id = Path(backup_id).name
    src_dir = paths.backups_dir() / safe_id
    mf_path = src_dir / "manifest.json"
    if not mf_path.is_file():
        raise FileNotFoundError(f"未找到备份快照：{safe_id}")
    manifest = json.loads(mf_path.read_text(encoding="utf-8"))

    if progress_cb:
        progress_cb(1, 4, "正在创建当前状态保护备份...")
    create_backup(steam_root, label="before_restore")

    was_running = steam_env.is_steam_running()
    if was_running:
        if progress_cb:
            progress_cb(2, 4, "正在安全关闭 Steam，避免配置被客户端覆写...")
        if not steam_env.shutdown_steam(steam_root, timeout=15):
            raise RuntimeError("无法关闭正在运行的 Steam，请先手动退出 Steam 后再试。")

    if progress_cb:
        progress_cb(3, 4, "正在恢复 config.vdf 与 steam_dev.cfg...")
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
            progress_cb(4, 4, "正在重新启动 Steam...")
        ok, _ = steam_env.launch_steam(steam_root)
        restarted = ok

    return {
        "ok": True,
        "restored_id": safe_id,
        "restarted": restarted,
    }


def apply_optimization(
    steam_root: Path,
    options: dict[str, Any],
    *,
    auto_restart: bool = True,
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> dict[str, Any]:
    """Safely back up, stop Steam if running, apply CellID + throttle clear + steam_dev.cfg, and optionally relaunch."""
    config_vdf = steam_root / "config" / "config.vdf"
    if not config_vdf.is_file():
        raise FileNotFoundError(f"未找到 Steam 配置文件：{config_vdf}")

    if progress_cb:
        progress_cb(1, 5, "正在备份现有配置...")
    backup = create_backup(steam_root, label=str(options.get("preset") or "custom"))

    was_running = steam_env.is_steam_running()
    if was_running:
        if progress_cb:
            progress_cb(2, 5, "正在优雅关闭 Steam 客户端...")
        if not steam_env.shutdown_steam(steam_root, timeout=15):
            raise RuntimeError("未能自动退出 Steam，请手动彻底退出 Steam 后再点击应用。")

    if progress_cb:
        progress_cb(3, 5, "正在写入 config.vdf 下载地区与限速设置...")
    if not options.get("keep_current_region"):
        cell_id = options.get("cell_id")
        steam_env.update_config_vdf_cell_id(config_vdf, int(cell_id) if cell_id is not None else None)

    throttle_cleared = False
    if options.get("clear_throttle"):
        throttle_cleared = steam_env.clear_download_throttle(config_vdf)

    if progress_cb:
        progress_cb(4, 5, "正在写入 steam_dev.cfg 优化参数...")
    dev_cfg_path = steam_root / "steam_dev.cfg"
    use_dev_cfg = bool(options.get("use_dev_cfg", True))
    rendered = steam_env.render_steam_dev_cfg(options) if use_dev_cfg else ""
    if rendered:
        dev_cfg_path.write_text(rendered, encoding="utf-8")
    elif dev_cfg_path.is_file():
        dev_cfg_path.unlink()

    restarted = False
    launch_msg = ""
    if auto_restart:
        if progress_cb:
            progress_cb(5, 5, "正在重新启动 Steam 客户端...")
        restarted, launch_msg = steam_env.launch_steam(steam_root)
    else:
        if progress_cb:
            progress_cb(5, 5, "写入完成")

    return {
        "ok": True,
        "backup_id": backup["id"],
        "was_running": was_running,
        "restarted": restarted,
        "launch_msg": launch_msg,
        "cell_id": options.get("cell_id"),
        "throttle_cleared": throttle_cleared,
        "steam_dev_cfg_written": bool(rendered),
    }


def run_tool_action(action: str, steam_root: Path | None) -> dict[str, Any]:
    """Execute whitelisted maintenance / shortcut actions."""
    if action == "flush_dns":
        proc = subprocess.run(
            ["ipconfig", "/flushdns"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=8,
            creationflags=CREATE_NO_WINDOW,
        )
        return {"ok": proc.returncode == 0, "message": proc.stdout.strip() or "已刷新 DNS 缓存"}

    if action == "clear_http_cache":
        if not steam_root:
            return {"ok": False, "message": "未检测到 Steam 目录"}
        if steam_env.is_steam_running():
            return {"ok": False, "message": "请先点击「安全关闭 Steam」后再清理 HTTP 缓存"}
        cache_dir = steam_root / "appcache" / "httpcache"
        if not cache_dir.is_dir():
            return {"ok": True, "message": "HTTP 缓存目录本就为空"}
        removed = 0
        for child in cache_dir.iterdir():
            try:
                if child.is_dir():
                    shutil.rmtree(child, ignore_errors=True)
                else:
                    child.unlink(missing_ok=True)
                removed += 1
            except OSError:
                continue
        return {"ok": True, "message": f"已清理 {removed} 项 Steam HTTP 缓存"}

    if action == "compare_dns":
        return {"ok": True, "data": diagnostics.compare_dns_resolvers()}

    if action == "launch_steam":
        if not steam_root:
            return {"ok": False, "message": "未检测到 Steam 目录"}
        ok, msg = steam_env.launch_steam(steam_root)
        return {"ok": ok, "message": msg}

    if action == "shutdown_steam":
        if not steam_root:
            return {"ok": False, "message": "未检测到 Steam 目录"}
        ok = steam_env.shutdown_steam(steam_root, timeout=15)
        return {"ok": ok, "message": "已关闭 Steam" if ok else "关闭超时"}

    uri_map = {
        "open_steam_settings": "steam://open/settings/downloads",
        "open_steam_console": "steam://open/console",
    }
    if action in uri_map:
        uri = uri_map[action]
        if os.name == "nt" and hasattr(os, "startfile"):
            os.startfile(uri)
        return {"ok": True, "message": f"已调用 {uri}"}

    folder_map: dict[str, Path | None] = {
        "open_backups_dir": paths.backups_dir(),
        "open_logs_dir": (steam_root / "logs") if steam_root else None,
        "open_steam_dir": steam_root,
    }
    if action in folder_map:
        target = folder_map[action]
        if not target or not target.exists():
            return {"ok": False, "message": "目录不存在"}
        if os.name == "nt" and hasattr(os, "startfile"):
            os.startfile(str(target))
        return {"ok": True, "message": f"已打开 {target}"}

    return {"ok": False, "message": f"未知操作：{action}"}
