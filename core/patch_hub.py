"""Deep PatchHub module: game direct-link rules, external downloader adapters, and built-in Range engine."""

from __future__ import annotations

import concurrent.futures
import gzip
import hashlib
import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.platform_io import PlatformPort, validate_ipv4

SUPPORTED_GAMES: list[dict[str, Any]] = [
    {"id": "naraka_cn", "name": "永劫无间（网易官服）", "platform": "网易官服", "regions": ["cn"], "supports_local_detect": True, "cdn_domains": ["d90.gdl.netease.com", "d90-06.gdl.netease.com", "l22.gdl.netease.com"], "notes": "拉取官方 version.txt / patch_list 生成增量 .yjwjp 直链及 MD5；下载后删掉旧 .tmp 重启启动器即可直接校验安装。"},
    {"id": "genshin_cn", "name": "原神（HoYoPlay）", "platform": "米哈游", "regions": ["cn", "global"], "supports_local_detect": False, "cdn_domains": ["autopatchcn.yuanshen.com"], "notes": "对接米哈游官方 HoYoPlay getGamePackages API，列出整包分卷与增量补丁直链及 MD5。"},
    {"id": "hsr_cn", "name": "崩坏：星穹铁道（HoYoPlay）", "platform": "米哈游", "regions": ["cn", "global"], "supports_local_detect": False, "cdn_domains": ["autopatchcn.bhsr.com"], "notes": "对接米哈游官方 HoYoPlay getGamePackages API，列出整包分卷与增量补丁直链。"},
    {"id": "zzz_cn", "name": "绝区零（HoYoPlay）", "platform": "米哈游", "regions": ["cn", "global"], "supports_local_detect": False, "cdn_domains": ["autopatchcn.juequling.com"], "notes": "对接米哈游官方 HoYoPlay getGamePackages API，列出整包分卷与增量补丁直链。"},
    {"id": "wuwa_cn", "name": "鸣潮（库洛游戏）", "platform": "库洛游戏", "regions": ["cn", "global"], "supports_local_detect": False, "cdn_domains": ["pcdownload-aliyun.aki-game.com", "pcdownload-huoshan.aki-game.com", "pcdownload-qcloud.aki-game.com"], "notes": "解析库洛官方 index.json，展示多 CDN 源与最新增量/整包索引清单。"},
    {"id": "manual", "name": "通用手动直链", "platform": "任意游戏/文件", "regions": ["any"], "supports_local_detect": False, "cdn_domains": [], "notes": "粘贴任意 HTTP/HTTPS 补丁直链，自动探测大小、断点分块支持与建议文件名。"},
]

HOYO_GAME_MAP = {
    "genshin_cn": {"cn_id": "1Z8W5NHUQb", "global_id": "gopR6Cufr3", "name": "原神"},
    "hsr_cn": {"cn_id": "64kMb5iAWu", "global_id": "4ziysqXOQ8", "name": "崩坏：星穹铁道"},
    "zzz_cn": {"cn_id": "x6znKlJ0xK", "global_id": "U5hbdsT9W7", "name": "绝区零"},
}

KURO_INDEX_URLS = {
    "cn": "https://prod-cn-alicdn-gamestarter.kurogame.com/launcher/game/G152/10003_Y8xXrXk65DqFHEDgApn3cpK5lfczpFx5/index.json",
    "global": "https://prod-alicdn-gamestarter.kurogame.com/launcher/game/G153/50004_obOHXFrFanqsaIEOmuKroCcbZkQRBC7c/index.json",
}


def _decode_bytes(raw: bytes) -> str:
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return raw.decode("utf-8", errors="replace")


def _guess_naraka_dir(override: str = "") -> Path | None:
    if override and Path(override).is_dir():
        return Path(override)
    if os.name == "nt":
        for drive in ("E:", "D:", "C:", "F:", "G:"):
            for sub in ("Naraka", "Games\\Naraka", "yjwj", "永劫无间"):
                cand = Path(f"{drive}\\{sub}")
                if (cand / "patch").is_dir() or (cand / "program" / "bin" / "Release64" / "yjwj_patcher.exe").is_file():
                    return cand
    return None


def _detect_naraka_local_version(naraka_dir: Path | None) -> str:
    if not naraka_dir:
        return ""
    for c in (
        naraka_dir / "tool" / "cache" / "l22" / "version",
        naraka_dir / "program" / "NarakaBladepoint_Data" / "StreamingAssets" / "version.txt",
    ):
        if c.is_file():
            try:
                m = re.search(r"(20\d{2}-\d{2}-\d{2}-\d{2}-\d{2})", c.read_text(encoding="utf-8", errors="replace"))
                if m:
                    return m.group(1)
            except OSError:
                continue
    return ""


def parse_naraka_patch_list(version_text: str, patch_list_text: str, *, local_version: str = "", install_dir: str = "", limit: int = 12) -> dict[str, Any]:
    v_lines = [ln.strip() for ln in version_text.splitlines() if ln.strip()]
    latest = v_lines[0] if v_lines else ""
    patch_dir = str(Path(install_dir) / "patch") if install_dir else ""
    all_entries: list[dict[str, Any]] = []
    for raw in patch_list_text.splitlines():
        parts = raw.strip().split()
        if len(parts) < 2:
            continue
        filename, md5 = parts[0], parts[1].lower()
        m = re.match(r"^patch_(20\d{2}-\d{2}-\d{2}-\d{2}-\d{2})_(20\d{2}-\d{2}-\d{2}-\d{2}-\d{2})\.yjwjp$", filename)
        fv, tv = (m.group(1), m.group(2)) if m else ("", "")
        all_entries.append({
            "name": f"{fv} → {tv}" if fv and tv else filename,
            "kind": "patch",
            "url": f"https://d90.gdl.netease.com/publish/{filename}",
            "md5": md5, "sha256": "", "size_bytes": None,
            "target_filename": filename, "save_dir": patch_dir,
            "from_version": fv, "to_version": tv,
            "recommended": bool(local_version and fv == local_version and tv == latest),
            "notes": "下载前先关闭启动器；完成后删除同目录旧 .tmp 文件并重启启动器，将自动校验 MD5。",
        })
    recent = list(reversed(all_entries[-max(1, limit):]))
    if recent and not any(p["recommended"] for p in recent):
        recent[0]["recommended"] = True
    return {
        "game_id": "naraka_cn", "game_name": "永劫无间（网易官服）", "platform": "网易官服",
        "region": "cn", "latest_version": latest, "local_version": local_version,
        "install_dir": install_dir, "patch_dir": patch_dir,
        "cdn_domains": ["d90.gdl.netease.com", "d90-06.gdl.netease.com", "l22.gdl.netease.com"],
        "packages": recent,
    }


def parse_hoyo_game_packages(payload: dict[str, Any], *, game_id: str, game_name: str, region: str = "cn", install_dir: str = "") -> dict[str, Any]:
    pkg_list = (payload.get("data") or {}).get("game_packages") or []
    if not pkg_list:
        raise ValueError("米哈游 API 未返回有效的 game_packages 数据。")
    entry = pkg_list[0]
    main = entry.get("main") or {}
    major = main.get("major") or {}
    latest = str(major.get("version") or "")
    packages: list[dict[str, Any]] = []
    cdn_domains: set[str] = set()

    def _add(item: dict[str, Any], kind: str, label: str, fv: str = "", tv: str = "") -> None:
        url = str(item.get("url") or "").strip()
        if not url:
            return
        host = urllib.parse.urlparse(url).hostname or ""
        if host:
            cdn_domains.add(host)
        try:
            sz = int(item.get("size")) if item.get("size") is not None else None
        except (ValueError, TypeError):
            sz = None
        packages.append({
            "name": label, "kind": kind, "url": url,
            "md5": str(item.get("md5") or "").lower(), "sha256": "", "size_bytes": sz,
            "target_filename": Path(urllib.parse.urlparse(url).path).name, "save_dir": install_dir,
            "from_version": fv, "to_version": tv or latest, "recommended": kind == "patch",
            "notes": "放入游戏安装根目录后打开 HoYoPlay 启动器校验即可识别。",
        })

    for idx, pkg in enumerate(major.get("game_pkgs") or [], start=1):
        _add(pkg, "full", f"整包 v{latest} 分卷 #{idx}", tv=latest)
    for patch in main.get("patches") or []:
        pv = str(patch.get("version") or "")
        for idx, pkg in enumerate(patch.get("game_pkgs") or [], start=1):
            _add(pkg, "patch", f"增量补丁 {pv} → {latest}" + (f" (#{idx})" if idx > 1 else ""), fv=pv, tv=latest)
    pre = entry.get("pre_download") or {}
    pre_ver = str((pre.get("major") or {}).get("version") or "")
    if pre_ver:
        for patch in pre.get("patches") or []:
            pv = str(patch.get("version") or "")
            for pkg in patch.get("game_pkgs") or []:
                _add(pkg, "patch", f"[预下载] 增量 {pv} → {pre_ver}", fv=pv, tv=pre_ver)

    return {
        "game_id": game_id, "game_name": f"{game_name}（{'国服' if region == 'cn' else '国际服'}）",
        "platform": "米哈游 HoYoPlay", "region": region, "latest_version": latest,
        "local_version": "", "install_dir": install_dir, "patch_dir": install_dir,
        "cdn_domains": sorted(cdn_domains), "packages": packages,
    }


def parse_kuro_index_json(payload: dict[str, Any], *, region: str = "cn", install_dir: str = "") -> dict[str, Any]:
    default = payload.get("default") or {}
    latest = str(default.get("version") or "")
    cdn_list = [str(c.get("url") or "").rstrip("/") + "/" for c in (default.get("cdnList") or []) if c.get("url")]
    primary = cdn_list[0] if cdn_list else ""
    cdn_domains = sorted({urllib.parse.urlparse(u).hostname for u in cdn_list if urllib.parse.urlparse(u).hostname})
    packages: list[dict[str, Any]] = []
    res_path = str(default.get("resources") or "").lstrip("/")
    if primary and res_path:
        packages.append({
            "name": f"v{latest} 完整资源清单 (resource.json)", "kind": "manifest",
            "url": primary + res_path, "md5": "", "sha256": "", "size_bytes": None,
            "target_filename": "resource.json", "save_dir": install_dir,
            "from_version": "", "to_version": latest, "recommended": True,
            "notes": "鸣潮官方清单文件，可搭配 CDN 优选切换最优分流源。",
        })
    for item in reversed(((default.get("config") or {}).get("patchConfig") or [])[-12:]):
        fv = str(item.get("version") or "")
        idx_file = str(item.get("indexFile") or "").lstrip("/")
        if not (primary and idx_file):
            continue
        try:
            sz = int(item.get("size")) if item.get("size") is not None else None
        except (ValueError, TypeError):
            sz = None
        packages.append({
            "name": f"补丁索引 {fv} → {latest}", "kind": "patch",
            "url": primary + idx_file, "md5": str(item.get("indexFileMd5") or "").lower(), "sha256": "",
            "size_bytes": sz, "target_filename": f"wuwa_{fv}_{latest}_indexFile.json", "save_dir": install_dir,
            "from_version": fv, "to_version": latest, "recommended": False,
            "notes": f"基线路径：{item.get('baseUrl', '')}",
        })
    return {
        "game_id": "wuwa_cn", "game_name": f"鸣潮（{'国服' if region == 'cn' else '国际服'}）",
        "platform": "库洛游戏", "region": region, "latest_version": latest,
        "local_version": "", "install_dir": install_dir, "patch_dir": install_dir,
        "cdn_domains": cdn_domains, "cdn_bases": cdn_list, "packages": packages,
    }


def _find_exe_candidates(names: list[str], extra_paths: list[Path]) -> str | None:
    for n in names:
        if hit := shutil.which(n):
            return hit
    for p in extra_paths:
        if p.is_file():
            return str(p)
    return None


def _check_motrix_rpc(endpoint: str = "http://127.0.0.1:16800/jsonrpc", timeout: float = 0.8) -> bool:
    payload = json.dumps({"jsonrpc": "2.0", "id": "gt", "method": "aria2.getVersion"}).encode("utf-8")
    req = urllib.request.Request(endpoint, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def _read_reg_idm_path() -> list[Path]:
    out: list[Path] = []
    if os.name == "nt":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\DownloadManager") as key:
                val, _ = winreg.QueryValueEx(key, "ExePath")
                if val:
                    out.append(Path(str(val)))
        except OSError:
            pass
    return out


def build_downloader_command(
    downloader_id: str,
    exe_path: str,
    *,
    url: str,
    save_dir: str,
    filename: str,
    threads: int = 16,
    args_template: str = "",
) -> list[str]:
    did = (downloader_id or "").strip().lower()
    if not url.startswith(("http://", "https://")):
        raise ValueError("仅支持 http:// 或 https:// 直链。")
    safe_threads = max(1, min(64, int(threads)))
    safe_name = Path(filename).name if filename else "download.bin"

    if did == "aria2c":
        return [exe_path, "-x", str(min(16, safe_threads)), "-s", str(safe_threads), "-k", "4M", "-c", "-d", save_dir, "-o", safe_name, url]
    if did == "idm":
        return [exe_path, "/d", url, "/p", save_dir, "/f", safe_name, "/n"]
    if did == "fdm":
        return [exe_path, url]
    if did == "custom":
        tpl = (args_template or '"{url}"').strip()
        args: list[str] = []
        for tok in shlex.split(tpl, posix=False):
            unq = tok[1:-1] if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in ('"', "'") else tok
            args.append(unq.replace("{url}", url).replace("{dir}", save_dir).replace("{filename}", safe_name).replace("{threads}", str(safe_threads)))
        return [exe_path] + args
    return [exe_path]


@dataclass
class _DownloadTask:
    id: str
    url: str
    save_dir: str
    filename: str
    threads: int = 16
    expected_md5: str = ""
    expected_sha256: str = ""
    pinned_ip: str = ""
    status: str = "probing"
    total_bytes: int = 0
    downloaded_bytes: int = 0
    speed_mbs: float = 0.0
    eta_sec: float | None = None
    supports_range: bool = False
    verify_result: str = ""
    error: str = ""
    final_path: str = ""
    created_at: float = field(default_factory=time.time)
    _cancel: threading.Event = field(default_factory=threading.Event, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _samples: deque[tuple[float, int]] = field(default_factory=deque, repr=False)

    def add_progress(self, n: int) -> None:
        now = time.monotonic()
        with self._lock:
            self.downloaded_bytes += n
            self._samples.append((now, n))
            cutoff = now - 1.5
            while self._samples and self._samples[0][0] < cutoff:
                self._samples.popleft()
            if len(self._samples) >= 2:
                dt = max(0.05, now - self._samples[0][0])
                self.speed_mbs = round((sum(s[1] for s in self._samples) / dt) / (1024 * 1024), 2)
                if self.total_bytes > self.downloaded_bytes and self.speed_mbs > 0.01:
                    self.eta_sec = round(((self.total_bytes - self.downloaded_bytes) / (1024 * 1024)) / self.speed_mbs, 1)
                else:
                    self.eta_sec = 0.0 if self.total_bytes and self.downloaded_bytes >= self.total_bytes else None

    def cancel(self) -> None:
        self._cancel.set()
        if self.status in ("probing", "downloading"):
            self.status = "cancelled"

    def to_dict(self) -> dict[str, Any]:
        pct = round(min(100.0, (self.downloaded_bytes / self.total_bytes) * 100.0), 1) if self.total_bytes > 0 else 0.0
        return {
            "id": self.id, "url": self.url, "save_dir": self.save_dir, "filename": self.filename,
            "threads": self.threads, "pinned_ip": self.pinned_ip,
            "expected_md5": self.expected_md5, "expected_sha256": self.expected_sha256,
            "status": self.status, "total_bytes": self.total_bytes, "downloaded_bytes": self.downloaded_bytes,
            "percent": pct, "speed_mbs": self.speed_mbs, "speed_mbps": round(self.speed_mbs * 8.0, 1),
            "eta_sec": self.eta_sec, "supports_range": self.supports_range,
            "verify_result": self.verify_result, "error": self.error, "final_path": self.final_path,
        }


def _compute_chunks(total_bytes: int, threads: int, min_chunk: int = 262144) -> list[tuple[int, int]]:
    if total_bytes <= 0:
        return []
    n = max(1, min(threads, max(1, total_bytes // min_chunk)))
    base = total_bytes // n
    pos = 0
    out: list[tuple[int, int]] = []
    for i in range(n):
        end = total_bytes - 1 if i == n - 1 else pos + base - 1
        out.append((pos, end))
        pos = end + 1
    return out


def _verify_hashes(path: Path, expected_md5: str, expected_sha256: str) -> tuple[bool, str]:
    want_md5, want_sha = expected_md5.strip().lower(), expected_sha256.strip().lower()
    if not want_md5 and not want_sha:
        return True, "未提供校验值，跳过校验"
    h_md5 = hashlib.md5() if want_md5 else None
    h_sha = hashlib.sha256() if want_sha else None
    with path.open("rb") as fh:
        while buf := fh.read(1024 * 1024):
            if h_md5:
                h_md5.update(buf)
            if h_sha:
                h_sha.update(buf)
    if h_md5 and h_md5.hexdigest().lower() != want_md5:
        return False, f"MD5 校验失败（期望 {want_md5}，实际 {h_md5.hexdigest()}）"
    if h_sha and h_sha.hexdigest().lower() != want_sha:
        return False, f"SHA256 校验失败（期望 {want_sha}，实际 {h_sha.hexdigest()}）"
    return True, "MD5 & SHA256 校验通过" if (h_md5 and h_sha) else ("MD5 校验通过" if h_md5 else "SHA256 校验通过")


class PatchHub:
    """Deep module uniting game direct-link resolution, external downloader adapters, and built-in Range engine."""

    def __init__(self, platform: PlatformPort) -> None:
        self._platform = platform
        self._lock = threading.RLock()
        self._tasks: dict[str, _DownloadTask] = {}

    def resolve(
        self,
        game_id: str,
        *,
        region: str = "cn",
        install_dir: str = "",
        manual_url: str = "",
        manual_md5: str = "",
        manual_sha256: str = "",
    ) -> dict[str, Any]:
        gid = (game_id or "").strip().lower()
        reg = "global" if region == "global" else "cn"
        if gid == "manual":
            return self._probe_manual_url(manual_url, md5=manual_md5, sha256=manual_sha256, save_dir=install_dir)
        if gid == "naraka_cn":
            ndir = _guess_naraka_dir(install_dir)
            local_ver = _detect_naraka_local_version(ndir)
            ver_txt = _decode_bytes(self._platform.http_get_bytes("https://update.yjwujian.cn/publish/version.txt"))
            patch_txt = _decode_bytes(self._platform.http_get_bytes("https://update.yjwujian.cn/publish/patch_list"))
            return parse_naraka_patch_list(ver_txt, patch_txt, local_version=local_ver, install_dir=str(ndir) if ndir else install_dir)
        if gid in HOYO_GAME_MAP:
            meta = HOYO_GAME_MAP[gid]
            api = (
                f"https://sg-hyp-api.hoyoverse.com/hyp/hyp-connect/api/getGamePackages?game_ids[]={meta['global_id']}&launcher_id=VYTpXlbWo8"
                if reg == "global"
                else f"https://hyp-api.mihoyo.com/hyp/hyp-connect/api/getGamePackages?game_ids[]={meta['cn_id']}&launcher_id=jGHBHlcOq1"
            )
            payload = json.loads(_decode_bytes(self._platform.http_get_bytes(api)))
            return parse_hoyo_game_packages(payload, game_id=gid, game_name=meta["name"], region=reg, install_dir=install_dir)
        if gid == "wuwa_cn":
            payload = json.loads(_decode_bytes(self._platform.http_get_bytes(KURO_INDEX_URLS[reg])))
            return parse_kuro_index_json(payload, region=reg, install_dir=install_dir)
        raise ValueError(f"不支持的游戏规则 ID：{game_id}")

    def _probe_manual_url(self, url: str, *, md5: str = "", sha256: str = "", save_dir: str = "") -> dict[str, Any]:
        clean = (url or "").strip()
        parsed = urllib.parse.urlparse(clean)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("请输入合法的 http:// 或 https:// 直链地址。")
        size_bytes: int | None = None
        accept_ranges = False
        filename = Path(urllib.parse.unquote(parsed.path)).name or "download.bin"
        try:
            req = urllib.request.Request(clean, method="HEAD", headers={"User-Agent": "GameSteamTurbo/2.1"})
            with urllib.request.urlopen(req, timeout=6.0) as resp:
                cl = resp.headers.get("Content-Length")
                if cl and cl.isdigit():
                    size_bytes = int(cl)
                accept_ranges = "bytes" in (resp.headers.get("Accept-Ranges") or "").lower()
                m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)"?', resp.headers.get("Content-Disposition") or "", re.IGNORECASE)
                if m:
                    filename = urllib.parse.unquote(m.group(1).strip())
        except Exception:
            try:
                req = urllib.request.Request(clean, headers={"User-Agent": "GameSteamTurbo/2.1", "Range": "bytes=0-0"})
                with urllib.request.urlopen(req, timeout=6.0) as resp:
                    if resp.status == 206:
                        accept_ranges = True
                        m = re.search(r"/(\d+)$", resp.headers.get("Content-Range") or "")
                        if m:
                            size_bytes = int(m.group(1))
            except Exception:
                pass
        return {
            "game_id": "manual", "game_name": "通用手动直链", "platform": "手动输入", "region": "any",
            "latest_version": "", "local_version": "", "install_dir": save_dir, "patch_dir": save_dir,
            "cdn_domains": [parsed.hostname],
            "packages": [{
                "name": filename, "kind": "manual", "url": clean,
                "md5": md5.strip().lower(), "sha256": sha256.strip().lower(),
                "size_bytes": size_bytes, "accept_ranges": accept_ranges,
                "target_filename": filename, "save_dir": save_dir, "from_version": "", "to_version": "", "recommended": True,
                "notes": "支持多线程分块续传" if accept_ranges else "服务端未声明 Accept-Ranges，将自动回退单流。",
            }],
        }

    def detect_downloaders(self, custom_config: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        pf = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        pfx86 = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        lp = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs"
        aria2 = _find_exe_candidates(["aria2c.exe", "aria2c"], [pf / "aria2" / "aria2c.exe", lp / "aria2" / "aria2c.exe"])
        idm = _find_exe_candidates(["IDMan.exe"], _read_reg_idm_path() + [pfx86 / "Internet Download Manager" / "IDMan.exe", pf / "Internet Download Manager" / "IDMan.exe"])
        motrix_up = _check_motrix_rpc()
        ghost = _find_exe_candidates(["Ghost-Downloader-3.exe"], [lp / "Ghost Downloader" / "Ghost-Downloader-3.exe", pf / "Ghost Downloader" / "Ghost-Downloader-3.exe"])
        fdm = _find_exe_candidates(["fdm.exe"], [pf / "Softdeluxe" / "Free Download Manager" / "fdm.exe", lp / "Free Download Manager" / "fdm.exe"])
        ndm = _find_exe_candidates(["NeatDM.exe"], [pfx86 / "Neat Download Manager" / "NeatDM.exe", pf / "Neat Download Manager" / "NeatDM.exe"])
        abdm = _find_exe_candidates(["ABDownloadManager.exe"], [lp / "ABDownloadManager" / "ABDownloadManager.exe", pf / "ABDownloadManager" / "ABDownloadManager.exe"])
        cexe = str((custom_config or {}).get("exe_path") or "").strip()
        ctpl = str((custom_config or {}).get("args_template") or "").strip() or '-x {threads} -d "{dir}" -o "{filename}" "{url}"'
        return [
            {"id": "builtin", "name": "内置极速多线程引擎", "available": True, "kind": "builtin", "exe_path": "", "recommended": True, "supports_auto_verify": True, "notes": "零依赖原生 HTTP Range 分块（1–32 线程），支持直连指定 CDN IP 与自动 MD5/SHA256 校验。"},
            {"id": "aria2c", "name": "aria2c", "available": bool(aria2), "kind": "cli", "exe_path": aria2 or "", "notes": "经典开源多线程命令行下载器，支持完整参数自动派发。"},
            {"id": "idm", "name": "Internet Download Manager (IDM)", "available": bool(idm), "kind": "cli", "exe_path": idm or "", "notes": "自动传入直链、目录与文件名加入下载队列。"},
            {"id": "motrix_rpc", "name": "Motrix (JSON-RPC 16800)", "available": motrix_up, "kind": "rpc", "exe_path": "http://127.0.0.1:16800/jsonrpc" if motrix_up else "", "notes": "需先启动 Motrix；通过本机 aria2 JSON-RPC 静默提交任务。"},
            {"id": "ghost", "name": "Ghost-Downloader-3", "available": bool(ghost), "kind": "gui_clipboard", "exe_path": ghost or "", "notes": "GUI 客户端：自动唤起软件、复制直链到剪贴板并打开目标保存目录。"},
            {"id": "fdm", "name": "Free Download Manager (FDM)", "available": bool(fdm), "kind": "cli", "exe_path": fdm or "", "notes": "唤起 FDM 并传递下载 URL。"},
            {"id": "ndm", "name": "Neat Download Manager (NDM)", "available": bool(ndm), "kind": "gui_clipboard", "exe_path": ndm or "", "notes": "自动唤起 NDM、复制直链并打开保存目录。"},
            {"id": "abdm", "name": "AB Download Manager", "available": bool(abdm), "kind": "gui_clipboard", "exe_path": abdm or "", "notes": "自动唤起 ABDM、复制直链并打开保存目录。"},
            {"id": "custom", "name": str((custom_config or {}).get("name") or "自定义下载器模板"), "available": bool(cexe and Path(cexe).is_file()), "kind": "custom", "exe_path": cexe, "args_template": ctpl, "notes": "支持占位符：{url} {dir} {filename} {threads}（安全参数列表调用，无 shell 注入）。"},
        ]

    def dispatch(
        self,
        downloader_id: str,
        *,
        url: str,
        save_dir: str,
        filename: str = "",
        threads: int = 16,
        custom_config: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        did = (downloader_id or "").strip().lower()
        if not url.startswith(("http://", "https://")):
            raise ValueError("请输入有效的 http:// 或 https:// 直链。")
        safe_name = Path(filename).name if filename else (Path(urllib.parse.urlparse(url).path).name or "download.bin")
        target_dir = save_dir or str(Path.home() / "Downloads")
        if did == "copy":
            ok = self._platform.copy_clipboard(url)
            return {"ok": ok, "message": "直链已复制到剪贴板。" if ok else "复制失败，请手动复制。"}
        if did == "open_dir":
            Path(target_dir).mkdir(parents=True, exist_ok=True)
            ok = self._platform.open_path(target_dir)
            return {"ok": ok, "message": f"已打开目录：{target_dir}" if ok else "无法打开目录。"}

        meta = {d["id"]: d for d in self.detect_downloaders(custom_config)}.get(did)
        if not meta or not meta["available"]:
            raise ValueError(f"未检测到下载器 {did}，请确认已安装或先启动对应软件。")
        Path(target_dir).mkdir(parents=True, exist_ok=True)

        if did == "motrix_rpc":
            rpc_body = json.dumps({
                "jsonrpc": "2.0", "id": secrets.token_hex(4), "method": "aria2.addUri",
                "params": [[url], {"dir": target_dir, "out": safe_name, "split": str(max(1, min(64, threads))), "max-connection-per-server": str(max(1, min(16, threads)))}],
            }).encode("utf-8")
            req = urllib.request.Request("http://127.0.0.1:16800/jsonrpc", data=rpc_body, headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                res = json.loads(resp.read().decode("utf-8", errors="replace"))
            return {"ok": True, "message": f"已提交到 Motrix 队列（GID: {res.get('result', '')}）。"}

        cmd = build_downloader_command(did, meta["exe_path"], url=url, save_dir=target_dir, filename=safe_name, threads=threads, args_template=meta.get("args_template", ""))
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        if meta["kind"] == "gui_clipboard":
            self._platform.copy_clipboard(url)
            subprocess.Popen(cmd, shell=False, creationflags=flags)
            self._platform.open_path(target_dir)
            return {"ok": True, "message": f"已唤起 {meta['name']}，直链已复制到剪贴板并打开目标目录。"}
        subprocess.Popen(cmd, shell=False, creationflags=flags)
        return {"ok": True, "message": f"已调用 {meta['name']} 开始下载：{safe_name}"}

    def start_download(
        self,
        *,
        url: str,
        save_dir: str,
        filename: str = "",
        threads: int = 16,
        md5: str = "",
        sha256: str = "",
        pinned_ip: str = "",
    ) -> dict[str, Any]:
        if not url.startswith(("http://", "https://")):
            raise ValueError("仅支持 http:// 或 https:// 直链。")
        if pinned_ip:
            pinned_ip = validate_ipv4(pinned_ip)
        safe_threads = max(1, min(32, int(threads)))
        target_dir = Path(save_dir or (Path.home() / "Downloads"))
        safe_name = Path(filename).name if filename else (Path(urllib.parse.urlparse(url).path).name or "download.bin")
        tid = secrets.token_hex(6)
        task = _DownloadTask(
            id=tid, url=url, save_dir=str(target_dir), filename=safe_name,
            threads=safe_threads, expected_md5=md5.strip().lower(), expected_sha256=sha256.strip().lower(), pinned_ip=pinned_ip,
        )
        with self._lock:
            self._tasks[tid] = task
            if len(self._tasks) > 30:
                for k in list(self._tasks.keys())[:-30]:
                    self._tasks.pop(k, None)
        threading.Thread(target=self._run_download, args=(task,), name=f"gt-dl-{tid}", daemon=True).start()
        return task.to_dict()

    def get_download(self, task_id: str) -> dict[str, Any] | None:
        with self._lock:
            t = self._tasks.get(task_id)
            return t.to_dict() if t else None

    def list_downloads(self) -> list[dict[str, Any]]:
        with self._lock:
            return [t.to_dict() for t in sorted(self._tasks.values(), key=lambda x: x.created_at, reverse=True)]

    def cancel_download(self, task_id: str) -> bool:
        with self._lock:
            t = self._tasks.get(task_id)
        if not t:
            return False
        t.cancel()
        return True

    def _probe_target(self, url: str, pinned_ip: str = "") -> tuple[str, int, bool]:
        cur = url
        pin = pinned_ip
        for _ in range(5):
            conn, path, host = self._platform.open_pinned_http(cur, pinned_ip=pin, timeout=10.0)
            try:
                conn.request("GET", path, headers={"Host": host, "Range": "bytes=0-0", "User-Agent": "GameSteamTurbo/2.1"})
                resp = conn.getresponse()
                if resp.status in (301, 302, 303, 307, 308) and resp.getheader("Location"):
                    cur = urllib.parse.urljoin(cur, resp.getheader("Location") or "")
                    pin = ""
                    continue
                if resp.status == 206:
                    cr = resp.getheader("Content-Range") or ""
                    if "/" in cr and cr.rsplit("/", 1)[-1].strip().isdigit():
                        return cur, int(cr.rsplit("/", 1)[-1].strip()), True
                cl = resp.getheader("Content-Length")
                total = int(cl) if cl and cl.isdigit() else 0
                return cur, total, ("bytes" in (resp.headers.get("Accept-Ranges") or "").lower()) and total > 0
            finally:
                try:
                    conn.close()
                except Exception:
                    pass
        return cur, 0, False

    def _run_download(self, task: _DownloadTask) -> None:
        target_dir = Path(task.save_dir)
        target_dir.mkdir(parents=True, exist_ok=True)
        final_path = target_dir / task.filename
        part_path = target_dir / f"{task.filename}.gtpart"
        meta_path = target_dir / f"{task.filename}.gtmeta.json"
        task.final_path = str(final_path)
        try:
            eff_url, total_bytes, supports_range = self._probe_target(task.url, pinned_ip=task.pinned_ip)
            task.total_bytes = total_bytes
            task.supports_range = supports_range
            if task._cancel.is_set():
                task.status = "cancelled"
                return
            eff_pin = "" if urllib.parse.urlparse(eff_url).hostname != urllib.parse.urlparse(task.url).hostname else task.pinned_ip
            task.status = "downloading"

            if supports_range and total_bytes > 0:
                chunks = _compute_chunks(total_bytes, task.threads)
                with part_path.open("wb") as fh:
                    fh.truncate(total_bytes)
                meta_path.write_text(json.dumps({"url": eff_url, "total_bytes": total_bytes, "chunks": chunks}), encoding="utf-8")

                def _worker(br: tuple[int, int]) -> None:
                    pos, end = br
                    retries = 3
                    while pos <= end:
                        if task._cancel.is_set():
                            return
                        conn = None
                        try:
                            conn, rpath, rhost = self._platform.open_pinned_http(eff_url, pinned_ip=eff_pin, timeout=15.0)
                            conn.request("GET", rpath, headers={"Host": rhost, "Range": f"bytes={pos}-{end}", "User-Agent": "GameSteamTurbo/2.1"})
                            resp = conn.getresponse()
                            if resp.status not in (200, 206):
                                raise IOError(f"HTTP {resp.status}")
                            with part_path.open("r+b") as out_fh:
                                out_fh.seek(pos)
                                while pos <= end:
                                    if task._cancel.is_set():
                                        return
                                    data = resp.read(min(131072, end - pos + 1))
                                    if not data:
                                        break
                                    out_fh.write(data)
                                    pos += len(data)
                                    task.add_progress(len(data))
                            if pos <= end:
                                raise IOError(f"分块提前断开 ({pos}/{end})")
                        except Exception:
                            retries -= 1
                            if retries <= 0 or task._cancel.is_set():
                                raise
                            time.sleep(0.5)
                        finally:
                            if conn is not None:
                                try:
                                    conn.close()
                                except Exception:
                                    pass

                with concurrent.futures.ThreadPoolExecutor(max_workers=len(chunks)) as ex:
                    for fut in concurrent.futures.as_completed([ex.submit(_worker, r) for r in chunks]):
                        fut.result()
            else:
                conn, rpath, rhost = self._platform.open_pinned_http(eff_url, pinned_ip=eff_pin, timeout=20.0)
                try:
                    conn.request("GET", rpath, headers={"Host": rhost, "User-Agent": "GameSteamTurbo/2.1"})
                    resp = conn.getresponse()
                    if resp.status != 200:
                        raise IOError(f"HTTP {resp.status}")
                    cl = resp.getheader("Content-Length")
                    if cl and cl.isdigit():
                        task.total_bytes = int(cl)
                    with part_path.open("wb") as out_fh:
                        while not task._cancel.is_set():
                            data = resp.read(131072)
                            if not data:
                                break
                            out_fh.write(data)
                            task.add_progress(len(data))
                finally:
                    try:
                        conn.close()
                    except Exception:
                        pass

            if task._cancel.is_set():
                part_path.unlink(missing_ok=True)
                meta_path.unlink(missing_ok=True)
                task.status = "cancelled"
                return
            task.status = "verifying"
            ok, msg = _verify_hashes(part_path, task.expected_md5, task.expected_sha256)
            task.verify_result = msg
            if not ok:
                task.status = "error"
                task.error = msg
                return
            os.replace(part_path, final_path)
            meta_path.unlink(missing_ok=True)
            task.speed_mbs = 0.0
            task.eta_sec = 0.0
            task.status = "done"
        except Exception as exc:
            if task._cancel.is_set():
                part_path.unlink(missing_ok=True)
                meta_path.unlink(missing_ok=True)
                task.status = "cancelled"
            else:
                task.status = "error"
                task.error = str(exc)
