"""Unit and integration tests for Game & Steam Turbo v2.0 universal modules."""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from app.server import AppBackend, create_server
from core import cdn_hosts, downloaders, game_catalog, game_monitor, paths


# ---------- 1. cdn_hosts validation & idempotent hosts editing ----------

def test_validate_hostname_and_ipv4() -> None:
    assert cdn_hosts.validate_hostname("D90.GDL.NETEASE.COM.") == "d90.gdl.netease.com"
    assert cdn_hosts.validate_ipv4("112.95.12.97") == "112.95.12.97"

    for bad_host in ("", "bad host", "a;rm -rf", "http://example.com", "-bad.com"):
        with pytest.raises(ValueError):
            cdn_hosts.validate_hostname(bad_host)

    for bad_ip in ("", "999.1.1.1", "0.0.0.0", "224.0.0.1", "1.2.3.4;echo", "::1"):
        with pytest.raises(ValueError):
            cdn_hosts.validate_ipv4(bad_ip)


def test_managed_hosts_idempotent_and_legacy_cleanup() -> None:
    orig = (
        "# comment\r\n"
        "127.0.0.1 localhost\r\n"
        "\r\n"
        "# naraka-cdn-temp start\r\n"
        "112.95.12.97 d90.gdl.netease.com\r\n"
        "# naraka-cdn-temp end\r\n"
    )
    assert len(cdn_hosts.parse_managed_hosts(orig)) == 1

    updated = cdn_hosts.apply_managed_hosts_text(
        orig,
        [("112.90.90.228", "d90.gdl.netease.com"), ("112.90.90.228", "d90-06.gdl.netease.com")],
    )
    assert "127.0.0.1 localhost" in updated
    assert "naraka-cdn-temp" not in updated
    parsed = cdn_hosts.parse_managed_hosts(updated)
    assert parsed == [
        {"ip": "112.90.90.228", "host": "d90.gdl.netease.com", "source": "game-turbo-cdn"},
        {"ip": "112.90.90.228", "host": "d90-06.gdl.netease.com", "source": "game-turbo-cdn"},
    ]

    # Applying twice is idempotent
    updated2 = cdn_hosts.apply_managed_hosts_text(updated, [("112.95.12.97", "d90.gdl.netease.com")])
    assert updated2.count(cdn_hosts.MANAGED_START) == 1
    assert len(cdn_hosts.parse_managed_hosts(updated2)) == 1

    # Clearing removes managed entries cleanly while preserving user entries
    cleared = cdn_hosts.remove_managed_hosts_text(updated2)
    assert "127.0.0.1 localhost" in cleared
    assert cdn_hosts.parse_managed_hosts(cleared) == []


def test_write_and_clear_managed_hosts_file(tmp_path: Path) -> None:
    fake_hosts = tmp_path / "hosts"
    fake_hosts.write_text("127.0.0.1 custom.local\n", encoding="utf-8")

    res = cdn_hosts.write_managed_hosts([("112.95.12.97", "d90.gdl.netease.com")], hosts_path=fake_hosts)
    assert res["ok"] is True
    assert (tmp_path / "hosts.bak").is_file()
    assert len(res["status"]["entries"]) == 1

    clr = cdn_hosts.clear_managed_hosts(hosts_path=fake_hosts)
    assert clr["ok"] is True
    assert clr["status"]["entries"] == []
    assert "127.0.0.1 custom.local" in fake_hosts.read_text(encoding="utf-8")


# ---------- 2. game_catalog pure parsers ----------

def test_parse_naraka_patch_list() -> None:
    ver_txt = "2026-12-28-23-00\n78106337\n"
    patch_txt = (
        "patch_2026-12-01-21-00_2026-12-17-21-00.yjwjp fe37f4b1f310dc16f6d484b89a6d5e1c\n"
        "patch_2026-12-17-21-00_2026-12-28-23-00.yjwjp eb7a33bd3ea5e5f83f315b68669b8bd8\n"
    )
    res = game_catalog.parse_naraka_patch_list(
        ver_txt, patch_txt, local_version="2026-12-17-21-00", install_dir=r"E:\Naraka"
    )
    assert res["latest_version"] == "2026-12-28-23-00"
    assert len(res["packages"]) == 2
    first = res["packages"][0]
    assert first["recommended"] is True
    assert first["md5"] == "eb7a33bd3ea5e5f83f315b68669b8bd8"
    assert first["url"] == "https://d90.gdl.netease.com/publish/patch_2026-12-17-21-00_2026-12-28-23-00.yjwjp"


def test_parse_hoyo_game_packages() -> None:
    sample = {
        "retcode": 0,
        "data": {
            "game_packages": [
                {
                    "game": {"id": "1Z8W5NHUQb", "biz": "hk4e_cn"},
                    "main": {
                        "major": {
                            "version": "5.5.0",
                            "game_pkgs": [
                                {"url": "https://autopatchcn.yuanshen.com/pkg.zip.001", "md5": "ABC123", "size": "1024"}
                            ],
                        },
                        "patches": [
                            {
                                "version": "5.4.0",
                                "game_pkgs": [
                                    {"url": "https://autopatchcn.yuanshen.com/patch_5.4_5.5.zip", "md5": "DEF456", "size": "512"}
                                ],
                            }
                        ],
                    },
                }
            ]
        },
    }
    res = game_catalog.parse_hoyo_game_packages(sample, game_id="genshin_cn", game_name="原神", region="cn")
    assert res["latest_version"] == "5.5.0"
    assert res["cdn_domains"] == ["autopatchcn.yuanshen.com"]
    assert len(res["packages"]) == 2
    assert res["packages"][0]["size_bytes"] == 1024
    assert res["packages"][1]["kind"] == "patch"
    assert res["packages"][1]["md5"] == "def456"


def test_parse_kuro_index_json() -> None:
    sample = {
        "default": {
            "version": "3.7.1",
            "cdnList": [
                {"url": "https://pcdownload-aliyun.aki-game.com/"},
                {"url": "https://pcdownload-huoshan.aki-game.com/"},
            ],
            "resources": "launcher/game/G152/resource.json",
            "config": {
                "patchConfig": [
                    {
                        "version": "3.7.0",
                        "indexFile": "launcher/game/G152/indexFile.json",
                        "indexFileMd5": "f395911d824771b9d44345d31d7351a2",
                        "size": 99999,
                        "baseUrl": "launcher/zip/",
                    }
                ]
            },
        }
    }
    res = game_catalog.parse_kuro_index_json(sample, region="cn")
    assert res["latest_version"] == "3.7.1"
    assert "pcdownload-aliyun.aki-game.com" in res["cdn_domains"]
    assert len(res["packages"]) == 2
    assert res["packages"][1]["from_version"] == "3.7.0"


# ---------- 3. game_monitor bottleneck rules ----------

def test_analyze_bottlenecks() -> None:
    procs = [
        {
            "pid": 100,
            "name": "yjwj_patcher.exe",
            "display_name": "永劫无间更新器",
            "write_mbs": 12.0,
            "public_tcp_count": 1,
            "udp_count": 5,
            "cpu_cores": 0.75,
            "mem_mb": 2100.0,
            "remote_endpoints": [
                {"ip": "112.123.37.228", "geo": {"regionName": "安徽", "city": "合肥", "isp": "China Unicom"}}
            ],
        }
    ]
    net = {"rx_mbs": 12.0, "wifi_rx_mbps": 1201}
    my_ip = {"regionName": "广东", "isp": "China Unicom Guangdong"}
    codes = {f["code"] for f in game_monitor.analyze_bottlenecks(procs, net, my_ip)}
    assert {"wifi_80mhz", "single_conn", "cross_region", "p2p_overhead"}.issubset(codes)


# ---------- 4. external downloader command building ----------

def test_build_downloader_command_safety() -> None:
    aria = downloaders.build_downloader_command(
        "aria2c",
        "aria2c.exe",
        url="https://example.com/patch.bin",
        save_dir=r"E:\Games\patch",
        filename="patch.bin",
        threads=16,
    )
    assert aria[0] == "aria2c.exe"
    assert "-d" in aria and r"E:\Games\patch" in aria
    assert aria[-1] == "https://example.com/patch.bin"

    idm = downloaders.build_downloader_command(
        "idm",
        "IDMan.exe",
        url="https://example.com/a.zip",
        save_dir=r"D:\DL",
        filename="../escape/a.zip",
    )
    assert idm == ["IDMan.exe", "/d", "https://example.com/a.zip", "/p", r"D:\DL", "/f", "a.zip", "/n"]

    custom = downloaders.build_downloader_command(
        "custom",
        "myget.exe",
        url="https://example.com/p.bin",
        save_dir=r"E:\My Dir",
        filename="p.bin",
        threads=8,
        args_template='-t {threads} -d "{dir}" -o "{filename}" "{url}"',
    )
    assert custom == ["myget.exe", "-t", "8", "-d", r"E:\My Dir", "-o", "p.bin", "https://example.com/p.bin"]

    with pytest.raises(ValueError):
        downloaders.build_downloader_command("idm", "IDMan.exe", url="file:///etc/passwd", save_dir=".", filename="x")


# ---------- 5. built-in multi-thread Range download engine E2E ----------

def _start_range_server(payload: bytes) -> tuple[ThreadingHTTPServer, str]:
    class RangeHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def do_GET(self) -> None:
            range_hdr = self.headers.get("Range")
            if range_hdr:
                m = re.match(r"bytes=(\d+)-(\d*)", range_hdr)
                if m:
                    start = int(m.group(1))
                    end = int(m.group(2)) if m.group(2) else len(payload) - 1
                    end = min(end, len(payload) - 1)
                    chunk = payload[start : end + 1]
                    self.send_response(206)
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Content-Range", f"bytes {start}-{end}/{len(payload)}")
                    self.send_header("Content-Length", str(len(chunk)))
                    self.end_headers()
                    self.wfile.write(chunk)
                    return
            self.send_response(200)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), RangeHandler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    port = srv.server_address[1]
    return srv, f"http://127.0.0.1:{port}/patch.bin"


def _wait_download(mgr: downloaders.BuiltinDownloadManager, tid: str, timeout: float = 10.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        item = mgr.get(tid)
        assert item is not None
        if item["status"] in ("done", "error", "cancelled"):
            return item
        time.sleep(0.05)
    raise AssertionError("Download timed out")


def test_builtin_multithread_engine_range_and_md5(tmp_path: Path) -> None:
    # 3 MB deterministic payload -> forces multiple chunks at 256 KB min chunk
    payload = os.urandom(3 * 1024 * 1024)
    good_md5 = hashlib.md5(payload).hexdigest()
    srv, url = _start_range_server(payload)
    try:
        mgr = downloaders.BuiltinDownloadManager()

        # Success with MD5 verification
        task = mgr.start(url=url, save_dir=str(tmp_path), filename="ok.bin", threads=8, expected_md5=good_md5)
        done = _wait_download(mgr, task.id)
        assert done["status"] == "done"
        assert done["supports_range"] is True
        assert (tmp_path / "ok.bin").read_bytes() == payload
        assert not (tmp_path / "ok.bin.gtpart").exists()
        assert "通过" in done["verify_result"]

        # MD5 mismatch must fail and NOT commit final file
        bad = mgr.start(url=url, save_dir=str(tmp_path), filename="bad.bin", threads=4, expected_md5="0" * 32)
        bad_res = _wait_download(mgr, bad.id)
        assert bad_res["status"] == "error"
        assert not (tmp_path / "bad.bin").exists()
    finally:
        srv.shutdown()


# ---------- 6. server API smoke tests ----------

def test_new_server_endpoints_and_settings_merge(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_settings = tmp_path / "settings.json"
    monkeypatch.setattr(paths, "settings_file", lambda: fake_settings)
    monkeypatch.setattr(paths, "ensure_runtime_dirs", lambda: tmp_path.mkdir(parents=True, exist_ok=True))

    backend = AppBackend(steam_root_override=str(tmp_path))
    backend.update_settings({"steam_root": r"E:\Steam"})
    server, token = create_server(backend, host="127.0.0.1", port=0)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        # GET catalog
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/games/catalog") as resp:
            cat = json.loads(resp.read().decode("utf-8"))
        assert len(cat["games"]) >= 5
        assert len(cat["downloaders"]) >= 1

        # POST without token rejected
        req_no_tok = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/downloaders/custom",
            data=json.dumps({"exe_path": "aria2c.exe"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(req_no_tok)
        assert exc.value.code == 403

        # POST custom downloader preserves existing steam_root
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/downloaders/custom",
            data=json.dumps({"name": "MyDL", "exe_path": "C:\\my.exe", "args_template": "{url}"}).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Session-Token": token},
            method="POST",
        )
        with urllib.request.urlopen(req) as resp:
            saved = json.loads(resp.read().decode("utf-8"))
        assert saved["ok"] is True
        settings_disk = json.loads(fake_settings.read_text(encoding="utf-8"))
        assert settings_disk["steam_root"] == r"E:\Steam"
        assert settings_disk["custom_downloader"]["name"] == "MyDL"

        # GET builtin download list
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/builtin-download/list") as resp:
            dl_list = json.loads(resp.read().decode("utf-8"))
        assert dl_list["downloads"] == []
    finally:
        server.shutdown()
