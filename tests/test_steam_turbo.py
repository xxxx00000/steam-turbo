"""Unit and API smoke tests for Steam Turbo (Steam 极速下载助手)."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from app.server import AppBackend, create_server
from core import diagnostics, optimizer, paths, steam_env


SAMPLE_CONFIG_VDF = """\"InstallConfigStore\"
{
\t\"Software\"
\t{
\t\t\"Valve\"
\t\t{
\t\t\t\"Steam\"
\t\t\t{
\t\t\t\t\"AutoUpdateWindowEnabled\"\t\t\"0\"
\t\t\t\t\"ipv6check_http_state\"\t\t\"good\"
\t\t\t\t\"CellIDServerOverride\"\t\t\"41\"
\t\t\t\t\"DownloadThrottleKbps\"\t\t\"10240\"
\t\t\t\t\"Rate\"\t\t\"30000\"
\t\t\t\t\"CurrentCellID\"\t\t\"41\"
\t\t\t}
\t\t}
\t}
}
"""


def _make_fake_steam(root: Path, *, with_dev_cfg: bool = False) -> Path:
    (root / "config").mkdir(parents=True, exist_ok=True)
    (root / "logs").mkdir(parents=True, exist_ok=True)
    (root / "steamapps").mkdir(parents=True, exist_ok=True)
    (root / "steam.exe").write_bytes(b"MZ")
    (root / "config" / "config.vdf").write_text(SAMPLE_CONFIG_VDF, encoding="utf-8")
    (root / "steamapps" / "libraryfolders.vdf").write_text(
        '"libraryfolders"\n{\n\t"0"\n\t{\n\t\t"path"\t\t"D:\\\\SteamLibrary"\n\t}\n}\n',
        encoding="utf-8",
    )
    (root / "logs" / "content_log.txt").write_text(
        "[2026-12-14 23:00:00] Client version: 1794536281\n"
        "[2026-12-14 23:51:19] Got 3 download sources and 0 caching proxies via ContentServerDirectoryService::BYieldingGetServersForSteamPipe (CellID 47 / Launcher 0)\n"
        "[2026-12-14 23:51:20] HTTP (CDN,29) - st.dl.eccdnx.com ([240e:97d:2008:400::3]:80 / [240e:97d:2008:400::3]:80, host: st.dl.eccdnx.com): manifest request received 200 (OK)\n"
        "[2026-12-14 23:51:21] Created download interface of type 'SteamCache' (7) to host cache1-ams1.steamcontent.com (cache1-ams1.steamcontent.com)\n"
        "[2026-12-14 23:52:24] Current download rate: 494.214 Mbps\n"
        "[2026-12-14 23:52:25] stats: (CDN, 30) dl.steam.clngaa.com: 104857600 Bytes, 5 sec (167.77 Mbps). 100 Hits / 0 Misses\n"
        "[2026-12-14 23:52:26] Failed downloading chunk (Timeout)\n",
        encoding="utf-8",
    )
    if with_dev_cfg:
        (root / "steam_dev.cfg").write_text("@bDisableDualStackDownloads 1\n", encoding="utf-8")
    return root


def test_parse_update_vdf_and_clear_throttle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(steam_env, "_read_reg_download_throttle", lambda: None)
    steam_root = _make_fake_steam(tmp_path / "Steam")
    vdf = steam_root / "config" / "config.vdf"

    parsed = steam_env.parse_config_vdf(vdf)
    assert parsed["exists"] is True
    assert parsed["cell_id_override"] == 41
    assert parsed["current_cell_id"] == 41
    assert parsed["download_throttle_kbps"] == 10240

    assert steam_env.clear_download_throttle(vdf) is True
    steam_env.update_config_vdf_cell_id(vdf, 47)
    updated = steam_env.parse_config_vdf(vdf)
    assert updated["cell_id_override"] == 47
    assert updated["current_cell_id"] == 47
    assert updated["download_throttle_kbps"] is None
    assert '"Rate"\t\t"30000"' in vdf.read_text(encoding="utf-8")

    steam_env.update_config_vdf_cell_id(vdf, 0)
    cleared = steam_env.parse_config_vdf(vdf)
    assert cleared["cell_id_override"] is None


def test_insert_cell_id_when_missing(tmp_path: Path) -> None:
    vdf = tmp_path / "config.vdf"
    vdf.write_text(
        '"InstallConfigStore"\n{\n\t"Software"\n\t{\n\t\t"Valve"\n\t\t{\n\t\t\t"Steam"\n\t\t\t{\n\t\t\t\t"Rate"\t\t"30000"\n\t\t\t}\n\t\t}\n\t}\n}\n',
        encoding="utf-8",
    )
    steam_env.update_config_vdf_cell_id(vdf, 48)
    parsed = steam_env.parse_config_vdf(vdf)
    assert parsed["cell_id_override"] == 48
    assert parsed["current_cell_id"] == 48


def test_all_presets_render_cleanly(tmp_path: Path) -> None:
    cfg = tmp_path / "steam_dev.cfg"
    rendered = steam_env.render_steam_dev_cfg(optimizer.PRESETS["high_speed"])
    cfg.write_text(rendered, encoding="utf-8")

    parsed = steam_env.parse_steam_dev_cfg(cfg)
    assert parsed["exists"] is True
    assert parsed["disable_dual_stack"] is True
    assert parsed["disable_http2"] is True
    assert parsed["max_sockets_per_host"] == 24
    assert parsed["default_initial_sources"] == 10
    assert parsed["max_initial_sources"] == 15
    assert parsed["max_servers_to_request"] == 20
    assert parsed["rate_improvement"] == 1.0
    assert parsed["epoch_sec"] == 3

    # fix_routing_only omits socket/source overrides
    minimal = steam_env.render_steam_dev_cfg(optimizer.PRESETS["fix_routing_only"])
    assert "@bDisableDualStackDownloads 1" in minimal
    assert "@cCSClientMaxNumSocketsPerHost" not in minimal

    # auto_clean renders empty
    assert steam_env.render_steam_dev_cfg(optimizer.PRESETS["auto_clean"]) == ""


def test_bandwidth_agnostic_nat66_and_link_speed(tmp_path: Path) -> None:
    steam_root = _make_fake_steam(tmp_path / "Steam")
    log = steam_env.parse_content_log(steam_root)
    assert log["last_cell_id"] == 47
    assert log["last_sources_count"] == 3
    assert log["peak_rate_mbps"] == 494.21
    assert log["used_ipv6_in_download"] is True
    assert log["overseas_caches"] == ["cache1-ams1.steamcontent.com"]
    assert log["chunk_failures"] == 1

    # 300M tier
    eval_300 = diagnostics.evaluate_nat66_risk(
        has_ula_ipv6=False, has_global_ipv6=True, used_ipv6_in_download=True, ipv4_mbps=295.0, ipv6_mbps=160.0
    )
    assert eval_300["benchmark_bottleneck"] is True

    # 2000M tier (no 620 Mbps cap!)
    eval_2000 = diagnostics.evaluate_nat66_risk(
        has_ula_ipv6=True, has_global_ipv6=False, used_ipv6_in_download=True, ipv4_mbps=1850.0, ipv6_mbps=950.0
    )
    assert eval_2000["nat66_topology"] is True
    assert eval_2000["benchmark_bottleneck"] is True

    assert diagnostics.parse_link_speed_mbps("100 Mbps") == 100.0
    assert diagnostics.parse_link_speed_mbps("2.4 Gbps") == 2400.0


def test_backup_apply_and_lossless_restore(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(paths, "runtime_dir", lambda: tmp_path / "runtime")
    monkeypatch.setattr(steam_env, "is_steam_running", lambda: False)
    monkeypatch.setattr(steam_env, "_read_reg_download_throttle", lambda: None)

    steam_root = _make_fake_steam(tmp_path / "Steam", with_dev_cfg=False)
    res = optimizer.apply_optimization(
        steam_root,
        optimizer.PRESETS["high_speed"],
        auto_restart=False,
    )
    assert res["ok"] is True
    assert res["throttle_cleared"] is True
    assert (steam_root / "steam_dev.cfg").is_file()
    assert steam_env.parse_config_vdf(steam_root / "config" / "config.vdf")["cell_id_override"] is None

    backups = optimizer.list_backups()
    assert len(backups) == 1
    assert backups[0]["has_steam_dev_cfg"] is False

    restored = optimizer.restore_backup(steam_root, backups[0]["id"], auto_restart=False)
    assert restored["ok"] is True
    assert steam_env.parse_config_vdf(steam_root / "config" / "config.vdf")["cell_id_override"] == 41
    assert not (steam_root / "steam_dev.cfg").exists()


def test_http_api_and_token_guard(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(paths, "runtime_dir", lambda: tmp_path / "runtime")
    monkeypatch.setattr(steam_env, "is_steam_running", lambda: False)
    steam_root = _make_fake_steam(tmp_path / "Steam", with_dev_cfg=True)

    backend = AppBackend(steam_root_override=str(steam_root))
    server, token = create_server(backend, host="127.0.0.1", port=0)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/bootstrap", timeout=5) as resp:
            boot = json.loads(resp.read().decode("utf-8"))
        assert boot["ok"] is True
        assert boot["dev_cfg"]["disable_dual_stack"] is True
        assert "admin_commands" in boot
        assert "high_speed" in boot["presets"]

        req_no_tok = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/preview-cfg",
            data=b"{}",
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(req_no_tok, timeout=5)
        assert exc_info.value.code == 403

        req_ok = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/preview-cfg",
            data=json.dumps(optimizer.PRESETS["high_speed"]).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json", "X-Session-Token": token},
        )
        with urllib.request.urlopen(req_ok, timeout=5) as resp2:
            preview = json.loads(resp2.read().decode("utf-8"))
        assert "@bDisableDualStackDownloads 1" in preview["content"]
    finally:
        server.shutdown()
