"""Seam 4 tests for the thin HTTP server and TurboService settings merging."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from app.server import create_server
from app.service import TurboService
from core.platform_io import SettingsStore
from tests.fakes import FakePlatformAdapter


def test_http_api_routes_token_guard_and_settings_merge(tmp_path: Path) -> None:
    fake = FakePlatformAdapter()
    store = SettingsStore(tmp_path / "settings.json")
    store.update({"steam_root": str(tmp_path)})
    (tmp_path / "steam.exe").write_bytes(b"MZ")
    (tmp_path / "hosts").write_text("127.0.0.1 localhost\n", encoding="utf-8")

    service = TurboService(
        platform=fake,
        settings=store,
        steam_root_override=str(tmp_path),
        hosts_path=tmp_path / "hosts",
    )
    server, token = create_server(service, host="127.0.0.1", port=0)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        # GET bootstrap & catalog & downloads
        for route in ("/api/bootstrap", "/api/games/catalog", "/api/downloaders", "/api/builtin-download/list"):
            with urllib.request.urlopen(f"http://127.0.0.1:{port}{route}") as resp:
                assert resp.status == 200
                data = json.loads(resp.read().decode("utf-8"))
                assert isinstance(data, dict)

        # POST without token -> 403
        bad_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/downloaders/custom",
            data=json.dumps({"name": "X"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(bad_req)
        assert exc.value.code == 403

        # POST custom downloader preserves steam_root
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/downloaders/custom",
            data=json.dumps({"name": "MyDL", "exe_path": "C:\\my.exe", "args_template": "{url}"}).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Session-Token": token},
            method="POST",
        )
        with urllib.request.urlopen(req) as resp:
            assert json.loads(resp.read().decode("utf-8"))["ok"] is True
        disk = store.load()
        assert disk["steam_root"] == str(tmp_path)
        assert disk["custom_downloader"]["name"] == "MyDL"

        # POST cdn-hosts apply & clear through HTTP seam
        apply_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/cdn-hosts/apply",
            data=json.dumps({"entries": [{"ip": "112.95.12.97", "host": "d90.gdl.netease.com"}]}).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Session-Token": token},
            method="POST",
        )
        with urllib.request.urlopen(apply_req) as resp:
            res = json.loads(resp.read().decode("utf-8"))
            assert res["ok"] is True
            assert len(res["status"]["entries"]) == 1

        clr_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/cdn-hosts/clear",
            data=b"{}",
            headers={"Content-Type": "application/json", "X-Session-Token": token},
            method="POST",
        )
        with urllib.request.urlopen(clr_req) as resp:
            res = json.loads(resp.read().decode("utf-8"))
            assert res["ok"] is True
            assert res["status"]["entries"] == []

        # Path traversal guard
        with pytest.raises(urllib.error.HTTPError) as exc2:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/web/../run.py")
        assert exc2.value.code == 404
    finally:
        server.shutdown()
        server.server_close()
