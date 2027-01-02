"""Seam 3 tests for PatchHub deep module (core/patch_hub.py)."""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import time
from pathlib import Path

import pytest

from core.patch_hub import PatchHub, build_downloader_command
from tests.fakes import FakePlatformAdapter, RangeTestServer


def test_resolve_naraka_hoyo_and_kuro_gzip() -> None:
    fake = FakePlatformAdapter()
    fake.http_map = {
        "https://update.yjwujian.cn/publish/version.txt": b"2026-12-28-23-00\n78106337\n",
        "https://update.yjwujian.cn/publish/patch_list": (
            b"patch_2026-12-01-21-00_2026-12-17-21-00.yjwjp fe37f4b1f310dc16f6d484b89a6d5e1c\n"
            b"patch_2026-12-17-21-00_2026-12-28-23-00.yjwjp eb7a33bd3ea5e5f83f315b68669b8bd8\n"
        ),
        "https://hyp-api.mihoyo.com/hyp/hyp-connect/api/getGamePackages?game_ids[]=1Z8W5NHUQb&launcher_id=jGHBHlcOq1": json.dumps({
            "retcode": 0,
            "data": {"game_packages": [{"game": {"id": "1Z8W5NHUQb"}, "main": {
                "major": {"version": "5.5.0", "game_pkgs": [{"url": "https://autopatchcn.yuanshen.com/p.zip.001", "md5": "AAA", "size": "1024"}]},
                "patches": [{"version": "5.4.0", "game_pkgs": [{"url": "https://autopatchcn.yuanshen.com/d.zip", "md5": "BBB", "size": "512"}]}],
            }}]},
        }).encode("utf-8"),
        "https://prod-cn-alicdn-gamestarter.kurogame.com/launcher/game/G152/10003_Y8xXrXk65DqFHEDgApn3cpK5lfczpFx5/index.json": gzip.compress(json.dumps({
            "default": {
                "version": "3.7.1",
                "cdnList": [{"url": "https://pcdownload-aliyun.aki-game.com/"}],
                "resources": "launcher/game/G152/resource.json",
                "config": {"patchConfig": [{"version": "3.7.0", "indexFile": "idx.json", "indexFileMd5": "ccc", "size": 2048, "baseUrl": "zip/"}]},
            }
        }).encode("utf-8")),
    }
    hub = PatchHub(fake)

    naraka = hub.resolve("naraka_cn")
    assert naraka["latest_version"] == "2026-12-28-23-00"
    assert naraka["packages"][0]["md5"] == "eb7a33bd3ea5e5f83f315b68669b8bd8"

    genshin = hub.resolve("genshin_cn", region="cn")
    assert genshin["latest_version"] == "5.5.0"
    assert len(genshin["packages"]) == 2
    assert genshin["packages"][1]["md5"] == "bbb"

    wuwa = hub.resolve("wuwa_cn", region="cn")
    assert wuwa["latest_version"] == "3.7.1"
    assert len(wuwa["packages"]) == 2
    assert wuwa["packages"][1]["from_version"] == "3.7.0"


def test_build_downloader_command_injection_guard() -> None:
    aria = build_downloader_command("aria2c", "aria2c.exe", url="https://e.com/p.bin", save_dir=r"E:\G", filename="p.bin", threads=16)
    assert aria[-1] == "https://e.com/p.bin" and "-x" in aria

    idm = build_downloader_command("idm", "IDMan.exe", url="https://e.com/a.zip", save_dir=r"D:\DL", filename="../../evil/a.zip")
    assert idm == ["IDMan.exe", "/d", "https://e.com/a.zip", "/p", r"D:\DL", "/f", "a.zip", "/n"]

    custom = build_downloader_command(
        "custom", "dl.exe", url="https://e.com/x.bin", save_dir=r"E:\My Dir", filename="x.bin", threads=8,
        args_template='-t {threads} -d "{dir}" -o "{filename}" "{url}"',
    )
    assert custom == ["dl.exe", "-t", "8", "-d", r"E:\My Dir", "-o", "x.bin", "https://e.com/x.bin"]

    with pytest.raises(ValueError):
        build_downloader_command("idm", "IDMan.exe", url="file:///etc/passwd", save_dir=".", filename="x")


def _wait_dl(hub: PatchHub, tid: str, timeout: float = 10.0) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        st = hub.get_download(tid)
        assert st is not None
        if st["status"] in ("done", "error", "cancelled"):
            return st
        time.sleep(0.05)
    raise AssertionError("download timeout")


def test_builtin_multithread_range_md5_and_cancel(tmp_path: Path) -> None:
    payload = os.urandom(3 * 1024 * 1024)
    good_md5 = hashlib.md5(payload).hexdigest()
    hub = PatchHub(FakePlatformAdapter())

    with RangeTestServer(payload) as srv:
        ok_task = hub.start_download(url=srv.url, save_dir=str(tmp_path), filename="ok.bin", threads=8, md5=good_md5)
        done = _wait_dl(hub, ok_task["id"])
        assert done["status"] == "done"
        assert done["supports_range"] is True
        assert (tmp_path / "ok.bin").read_bytes() == payload
        assert not (tmp_path / "ok.bin.gtpart").exists()

        bad_task = hub.start_download(url=srv.url, save_dir=str(tmp_path), filename="bad.bin", threads=4, md5="0" * 32)
        bad = _wait_dl(hub, bad_task["id"])
        assert bad["status"] == "error"
        assert not (tmp_path / "bad.bin").exists()

    with RangeTestServer(os.urandom(2 * 1024 * 1024), delay_per_chunk=0.05) as slow:
        c_task = hub.start_download(url=slow.url, save_dir=str(tmp_path), filename="slow.bin", threads=2)
        time.sleep(0.05)
        assert hub.cancel_download(c_task["id"]) is True
        cancelled = _wait_dl(hub, c_task["id"])
        assert cancelled["status"] == "cancelled"
        assert not (tmp_path / "slow.bin").exists()
