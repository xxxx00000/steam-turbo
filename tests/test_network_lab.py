"""Seam 2 tests for NetworkLab deep module (core/network_lab.py)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.network_lab import (
    NetworkLab,
    analyze_bottlenecks,
    apply_managed_hosts_text,
    parse_managed_hosts,
    remove_managed_hosts_text,
)
from core.platform_io import validate_hostname, validate_ipv4
from tests.fakes import FakePlatformAdapter


def test_validate_inputs_reject_injection() -> None:
    assert validate_hostname("D90.GDL.NETEASE.COM.") == "d90.gdl.netease.com"
    assert validate_ipv4("112.95.12.97") == "112.95.12.97"
    for bad in ("", "bad host", "a;rm -rf", "http://x.com", "-bad.com"):
        with pytest.raises(ValueError):
            validate_hostname(bad)
    for bad_ip in ("", "999.1.1.1", "0.0.0.0", "224.0.0.1", "::1"):
        with pytest.raises(ValueError):
            validate_ipv4(bad_ip)


def test_hosts_idempotent_and_legacy_naraka_cleanup(tmp_path: Path) -> None:
    orig = (
        "127.0.0.1 localhost\r\n"
        "# naraka-cdn-temp start\r\n"
        "112.95.12.97 d90.gdl.netease.com\r\n"
        "# naraka-cdn-temp end\r\n"
    )
    assert len(parse_managed_hosts(orig)) == 1
    updated = apply_managed_hosts_text(orig, [("112.90.90.228", "d90.gdl.netease.com"), ("112.90.90.228", "l22.gdl.netease.com")])
    assert "naraka-cdn-temp" not in updated
    assert "127.0.0.1 localhost" in updated
    assert len(parse_managed_hosts(updated)) == 2
    assert "127.0.0.1 localhost" in remove_managed_hosts_text(updated)
    assert parse_managed_hosts(remove_managed_hosts_text(updated)) == []

    fake = FakePlatformAdapter()
    hosts_file = tmp_path / "hosts"
    hosts_file.write_text("127.0.0.1 keep.local\n", encoding="utf-8")
    lab = NetworkLab(fake, hosts_path=hosts_file)

    res = lab.bind_hosts([("112.95.12.97", "d90.gdl.netease.com")])
    assert res["ok"] is True
    assert (tmp_path / "hosts.bak").is_file()
    assert fake.flushed_dns == 1
    assert len(lab.hosts_status()["entries"]) == 1

    clr = lab.clear_hosts()
    assert clr["ok"] is True
    assert lab.hosts_status()["entries"] == []
    assert "127.0.0.1 keep.local" in hosts_file.read_text(encoding="utf-8")


def test_bind_hosts_non_admin_fallback_on_uac_cancel(tmp_path: Path) -> None:
    fake = FakePlatformAdapter()
    fake.admin = False
    fake.elevated_result = (False, None, "user cancelled")
    hosts_file = tmp_path / "hosts"
    hosts_file.write_text("127.0.0.1 localhost\n", encoding="utf-8")
    lab = NetworkLab(fake, hosts_path=hosts_file)

    res = lab.bind_hosts([("112.95.12.97", "d90.gdl.netease.com")])
    assert res["ok"] is False
    assert "112.95.12.97 d90.gdl.netease.com" in res["manual_block"]


def test_diagnose_active_games_and_probe_cdn() -> None:
    fake = FakePlatformAdapter()
    fake.my_ip = {"query": "27.38.1.1", "regionName": "广东", "city": "深圳", "isp": "China Unicom Guangdong"}
    fake.geo_map = {
        "112.123.37.228": {"query": "112.123.37.228", "regionName": "安徽", "city": "合肥", "isp": "China Unicom Anhui"},
        "112.95.12.97": {"query": "112.95.12.97", "regionName": "广东", "city": "广州", "isp": "China Unicom"},
    }
    fake.dns_map = {"d90.gdl.netease.com": ["112.123.37.228", "112.95.12.97"]}
    fake.rtt_map = {"112.123.37.228": 32.0, "112.95.12.97": 9.5}
    fake.ps_outputs = {
        "Get-NetAdapter": json.dumps({
            "nic_name": "WLAN",
            "link_speed": "1.2 Gbps",
            "rx_mbs": 12.0,
            "tx_mbs": 0.2,
            "wifi": {"ssid": "HOME-5G", "channel": "153", "rx_mbps": 1201, "radio": "802.11ax"},
            "processes": [
                {
                    "pid": 23956, "name": "yjwj_patcher.exe", "is_known": True,
                    "write_mbs": 12.0, "read_mbs": 0.0, "cpu_cores": 0.75, "mem_mb": 2000.0,
                    "udp_count": 4, "remote_conns": [{"ip": "112.123.37.228", "port": 443}],
                }
            ],
        })
    }

    lab = NetworkLab(fake)
    diag = lab.diagnose_active_games(sample_sec=0.6)
    assert diag["ok"] is True
    codes = {b["code"] for b in diag["bottlenecks"]}
    assert {"wifi_80mhz", "single_conn", "cross_region", "p2p_overhead"}.issubset(codes)

    probe = lab.probe_cdn(["d90.gdl.netease.com"])
    assert probe["recommended_ip"] == "112.95.12.97"
    assert probe["nodes"][0]["same_region"] is True
    assert probe["nodes"][0]["same_isp"] is True

    # Pure helper check for cross-ISP
    bns = analyze_bottlenecks(
        [{"pid": 1, "name": "x.exe", "write_mbs": 5.0, "public_tcp_count": 2, "udp_count": 0, "cpu_cores": 0.1, "mem_mb": 50,
          "remote_endpoints": [{"ip": "1.1.1.1", "geo": {"regionName": "广东", "isp": "China Mobile"}}]}],
        {"rx_mbs": 5.0, "wifi_rx_mbps": 0},
        fake.my_ip,
    )
    assert any(b["code"] == "cross_isp" for b in bns)
