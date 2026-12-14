"""Optimization presets, backup/restore management, and toolbox actions."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

from core import paths, steam_env

CREATE_NO_WINDOW = 0x08000000

PRESETS: dict[str, dict[str, Any]] = {
    "gigabit_cn": {
        "id": "gigabit_cn",
        "name": "国内千兆 / 多千兆满速（推荐）",
        "desc": "切换纯国内广州节点（CellID 202）避开海外慢速节点，强制走 IPv4 绕过 NAT66 500M 墙，关闭 HTTP/2 并放宽单主机 Socket 并发至 24。",
        "cell_id": 202,
        "use_dev_cfg": True,
        "disable_dual_stack": True,
        "disable_http2": True,
        "max_sockets_per_host": 24,
        "default_initial_sources": 10,
        "max_initial_sources": 15,
        "max_servers_to_request": 20,
        "rate_improvement": 1.0,
        "epoch_sec": 3,
    },
    "safe_cn": {
        "id": "safe_cn",
        "name": "国内稳健兼容模式",
        "desc": "切回国内节点 + 强制 IPv4 + 关闭 HTTP/2，采用温和的 8 并发连接，适合性能较弱的老旧路由器。",
        "cell_id": 202,
        "use_dev_cfg": True,
        "disable_dual_stack": True,
        "disable_http2": True,
        "max_sockets_per_host": 8,
        "default_initial_sources": 6,
        "max_initial_sources": 10,
        "max_servers_to_request": 20,
        "rate_improvement": 1.1,
        "epoch_sec": 6,
    },
    "auto_clean": {
        "id": "auto_clean",
        "name": "还原 Steam 默认直连",
        "desc": "移除 CellID 地区覆盖与 steam_dev.cfg 自定义并发参数，恢复 Steam 原厂自动调度行为。",
        "cell_id": 0,
        "use_dev_cfg": False,
        "disable_dual_stack": False,
        "disable_http2": False,
        "max_sockets_per_host": 8,
        "default_initial_sources": 3,
        "max_initial_sources": 8,
        "max_servers_to_request": 12,
        "rate_improvement": 1.2,
        "epoch_sec": 12,
    },
}


def create_backup(steam_root: Path, label: str = "manual") -> dict[str, Any]:
    """Snapshot config.vdf and steam_dev.cfg into a timestamped folder under backups/."""
    paths.ensure_runtime_dirs()
    ts = time.strftime("%Y%m%d_%H%M%S")
    safe_label = "".join(c for c in label if c.isalnum() or c in ("-", "_")) or "snap"
    backup_id = f"{ts}_{safe_label}"
    target_dir = paths.backups_dir() / backup_id
    # Avoid collision within same second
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
    """Safely back up, stop Steam if running, apply CellID + steam_dev.cfg, and optionally relaunch."""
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
        progress_cb(3, 5, "正在写入 config.vdf 下载地区配置...")
    cell_id = options.get("cell_id")
    steam_env.update_config_vdf_cell_id(config_vdf, int(cell_id) if cell_id is not None else None)

    if progress_cb:
        progress_cb(4, 5, "正在写入 steam_dev.cfg 并发与双栈参数...")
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
        "cell_id": cell_id,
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
