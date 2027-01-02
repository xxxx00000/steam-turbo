"""Seam 1 tests for SteamEngine deep module (core/steam/)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from core import paths
from core.steam import SteamEngine
from tests.fakes import FakePlatformAdapter

SAMPLE_CONFIG_VDF = (
    '"InstallConfigStore"\n'
    '{\n'
    '\t"Software"\n'
    '\t{\n'
    '\t\t"Valve"\n'
    '\t\t{\n'
    '\t\t\t"Steam"\n'
    '\t\t\t{\n'
    '\t\t\t\t"AutoUpdateWindowEnabled"\t\t"0"\n'
    '\t\t\t\t"ipv6check_http_state"\t\t"good"\n'
    '\t\t\t\t"CellIDServerOverride"\t\t"41"\n'
    '\t\t\t\t"DownloadThrottleKbps"\t\t"10240"\n'
    '\t\t\t\t"Rate"\t\t"30000"\n'
    '\t\t\t\t"CurrentCellID"\t\t"41"\n'
    '\t\t\t}\n'
    '\t\t}\n'
    '\t}\n'
    '}\n'
)


def _make_fake_steam(root: Path) -> Path:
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
        "[2026-12-14 23:51:19] Got 3 download sources and 0 caching proxies via ContentServerDirectoryService::BYieldingGetServersForSteamPipe (CellID 41 / Launcher 0)\n"
        "[2026-12-14 23:51:20] HTTP (CDN,29) - st.dl.eccdnx.com ([240e:97d:2008:400::3]:80 / [240e:97d:2008:400::3]:80, host: st.dl.eccdnx.com): manifest request received 200 (OK)\n"
        "[2026-12-14 23:51:21] Created download interface of type 'SteamCache' (7) to host cache1-ams1.steamcontent.com (cache1-ams1.steamcontent.com)\n"
        "[2026-12-14 23:52:24] Current download rate: 494.214 Mbps\n"
        "[2026-12-14 23:52:26] Failed downloading chunk (Timeout)\n",
        encoding="utf-8",
    )
    return root


def _make_engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[SteamEngine, FakePlatformAdapter]:
    monkeypatch.setattr(paths, "backups_dir", lambda: tmp_path / "backups")
    monkeypatch.setattr(paths, "data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(paths, "ensure_runtime_dirs", lambda: (
        (tmp_path / "backups").mkdir(parents=True, exist_ok=True),
        (tmp_path / "data").mkdir(parents=True, exist_ok=True),
    ))
    fake = FakePlatformAdapter()
    fake.ps_outputs = {
        "Get-NetAdapter": json.dumps({
            "up": [{"Name": "Ethernet", "InterfaceDescription": "Realtek 2.5G", "LinkSpeed": "1 Gbps", "MediaType": "802.3"}],
            "v6": [{"InterfaceAlias": "Ethernet", "IPAddress": "fd25:90c3::1", "PrefixOrigin": "RouterAdvertisement"}],
            "dns": [{"InterfaceAlias": "Ethernet", "ServerAddresses": ["223.5.5.5"]}],
            "ie": {"ProxyEnable": 0, "ProxyServer": ""},
            "procs": [],
            "tcp": {"AutoTuningLevelLocal": "Normal", "CongestionProvider": "CUBIC"},
        }),
        "Win32_Processor": json.dumps({
            "cpu": "Ryzen 7",
            "defender_realtime": True,
            "vols": [{"drive": "D:", "fs": "NTFS", "free_gb": 200.0, "size_gb": 500.0, "free_pct": 40.0, "media": "NVMe SSD", "health": "Healthy"}],
        }),
        "Resolve-DnsName": json.dumps([
            {"server": "", "ips": ["1.1.1.1"]},
            {"server": "223.5.5.5", "ips": ["2.2.2.2"]},
        ]),
    }
    fake.cmd_outputs = {
        "netsh int tcp show global": "Receive-Side Scaling State : enabled",
        "netsh winhttp show proxy": "Direct access (no proxy server).",
        "tracert": "1 2 ms 192.168.5.1\n2 4 ms 192.168.1.1\n",
    }
    return SteamEngine(fake), fake


def test_inspect_scores_and_detects_overseas_throttle_nat66(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    engine, _fake = _make_engine(tmp_path, monkeypatch)
    steam_root = _make_fake_steam(tmp_path / "Steam")

    report = engine.inspect(steam_root, include_cdn_probe=True)
    assert len(report["findings"]) == 10
    assert report["score"] < 50
    by_id = {f["id"]: f for f in report["findings"]}
    assert by_id["region"]["level"] == "error"
    assert by_id["steam_throttle"]["level"] == "error"
    assert by_id["ipv6_dualstack"]["level"] == "error"
    assert report["recommend"]["disable_dual_stack"] is True
    assert report["recommend"]["clear_throttle"] is True
    assert len(report["cdn_probe"]) == 9


def test_preview_apply_and_lossless_restore(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    engine, _fake = _make_engine(tmp_path, monkeypatch)
    steam_root = _make_fake_steam(tmp_path / "Steam")

    preview = engine.preview_cfg({"use_dev_cfg": True, "disable_dual_stack": True, "disable_http2": True, "max_sockets_per_host": 24})
    assert "@bDisableDualStackDownloads 1" in preview
    assert "@nClientDownloadEnableHTTP2PlatformWindows 0" in preview
    assert "@cCSClientMaxNumSocketsPerHost 24" in preview

    res = engine.apply(
        steam_root,
        {
            "preset": "high_speed",
            "cell_id": 202,
            "use_dev_cfg": True,
            "clear_throttle": True,
            "disable_dual_stack": True,
            "disable_http2": True,
            "max_sockets_per_host": 24,
            "default_initial_sources": 10,
            "max_initial_sources": 15,
            "max_servers_to_request": 20,
            "rate_improvement": 1.0,
            "epoch_sec": 3,
        },
        auto_restart=False,
    )
    assert res["ok"] is True
    assert res["throttle_cleared"] is True
    assert (steam_root / "steam_dev.cfg").is_file()
    vdf_text = (steam_root / "config" / "config.vdf").read_text(encoding="utf-8")
    assert '"CellIDServerOverride"\t\t"202"' in vdf_text
    assert '"Rate"\t\t"30000"' in vdf_text
    assert '"DownloadThrottleKbps"\t\t"0"' in vdf_text

    backups = engine.list_backups()
    assert len(backups) == 1

    restored = engine.restore(steam_root, res["backup_id"], auto_restart=False)
    assert restored["ok"] is True
    assert not (steam_root / "steam_dev.cfg").exists()
    vdf_restored = (steam_root / "config" / "config.vdf").read_text(encoding="utf-8")
    assert '"CellIDServerOverride"\t\t"41"' in vdf_restored
    assert '"DownloadThrottleKbps"\t\t"10240"' in vdf_restored


def test_compare_dns_and_tool_actions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    engine, fake = _make_engine(tmp_path, monkeypatch)
    steam_root = _make_fake_steam(tmp_path / "Steam")

    dns = engine.compare_dns("dl.steam.clngaa.com")
    assert dns["host"] == "dl.steam.clngaa.com"
    assert len(dns["rows"]) == 2

    flushed = engine.run_tool("flush_dns", steam_root)
    assert flushed["ok"] is True
    assert fake.flushed_dns == 1

    opened = engine.run_tool("open_steam_settings", steam_root)
    assert opened["ok"] is True
    assert fake.opened == ["steam://open/settings/downloads"]
