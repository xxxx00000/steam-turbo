"""Built-in game patch direct-link catalog (Naraka, HoYoPlay, Wuthering Waves, Manual)."""

from __future__ import annotations

import gzip
import json
import os
import re
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

SUPPORTED_GAMES: list[dict[str, Any]] = [
    {
        "id": "naraka_cn",
        "name": "永劫无间（网易官服）",
        "platform": "网易官服",
        "regions": ["cn"],
        "supports_local_detect": True,
        "cdn_domains": ["d90.gdl.netease.com", "d90-06.gdl.netease.com", "l22.gdl.netease.com"],
        "notes": "拉取官方 version.txt / patch_list 生成增量 .yjwjp 直链及 MD5；下载后删掉旧 .tmp 即可跳过下载直接校验安装。",
    },
    {
        "id": "genshin_cn",
        "name": "原神（HoYoPlay）",
        "platform": "米哈游",
        "regions": ["cn", "global"],
        "supports_local_detect": False,
        "cdn_domains": ["autopatchcn.yuanshen.com"],
        "notes": "对接米哈游官方 HoYoPlay getGamePackages API，列出最新整包分卷与增量补丁直链及 MD5。",
    },
    {
        "id": "hsr_cn",
        "name": "崩坏：星穹铁道（HoYoPlay）",
        "platform": "米哈游",
        "regions": ["cn", "global"],
        "supports_local_detect": False,
        "cdn_domains": ["autopatchcn.bhsr.com"],
        "notes": "对接米哈游官方 HoYoPlay getGamePackages API，列出整包分卷与增量补丁直链。",
    },
    {
        "id": "zzz_cn",
        "name": "绝区零（HoYoPlay）",
        "platform": "米哈游",
        "regions": ["cn", "global"],
        "supports_local_detect": False,
        "cdn_domains": ["autopatchcn.juequling.com"],
        "notes": "对接米哈游官方 HoYoPlay getGamePackages API，列出整包分卷与增量补丁直链。",
    },
    {
        "id": "wuwa_cn",
        "name": "鸣潮（库洛游戏）",
        "platform": "库洛游戏",
        "regions": ["cn", "global"],
        "supports_local_detect": False,
        "cdn_domains": [
            "pcdownload-aliyun.aki-game.com",
            "pcdownload-huoshan.aki-game.com",
            "pcdownload-qcloud.aki-game.com",
        ],
        "notes": "解析库洛官方 index.json，展示多 CDN 源与最新增量/整包索引清单（可展开具体下载文件）。",
    },
    {
        "id": "manual",
        "name": "通用手动直链",
        "platform": "任意游戏/文件",
        "regions": ["any"],
        "supports_local_detect": False,
        "cdn_domains": [],
        "notes": "粘贴任意 HTTP/HTTPS 补丁直链，自动探测大小、断点分块支持与建议文件名。",
    },
]

HOYO_GAME_MAP: dict[str, dict[str, str]] = {
    "genshin_cn": {"cn_id": "1Z8W5NHUQb", "global_id": "gopR6Cufr3", "name": "原神"},
    "hsr_cn": {"cn_id": "64kMb5iAWu", "global_id": "4ziysqXOQ8", "name": "崩坏：星穹铁道"},
    "zzz_cn": {"cn_id": "x6znKlJ0xK", "global_id": "U5hbdsT9W7", "name": "绝区零"},
}

KURO_INDEX_URLS: dict[str, str] = {
    "cn": "https://prod-cn-alicdn-gamestarter.kurogame.com/launcher/game/G152/10003_Y8xXrXk65DqFHEDgApn3cpK5lfczpFx5/index.json",
    "global": "https://prod-alicdn-gamestarter.kurogame.com/launcher/game/G153/50004_obOHXFrFanqsaIEOmuKroCcbZkQRBC7c/index.json",
}


def _http_get_bytes(url: str, timeout: float = 8.0) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "GameSteamTurbo/2.0",
            "Accept-Encoding": "gzip, identity",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        enc = (resp.headers.get("Content-Encoding") or "").lower()
        if enc == "gzip" or raw[:2] == b"\x1f\x8b":
            return gzip.decompress(raw)
        return raw


def _http_get_text(url: str, timeout: float = 8.0) -> str:
    return _http_get_bytes(url, timeout=timeout).decode("utf-8", errors="replace")


def _http_get_json(url: str, timeout: float = 8.0) -> Any:
    return json.loads(_http_get_text(url, timeout=timeout))


def _guess_naraka_dir(override: str = "") -> Path | None:
    if override:
        p = Path(override)
        if p.is_dir():
            return p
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
    # Check launcher log or version file
    candidates = [
        naraka_dir / "tool" / "cache" / "l22" / "version",
        naraka_dir / "program" / "NarakaBladepoint_Data" / "StreamingAssets" / "version.txt",
    ]
    for c in candidates:
        if c.is_file():
            try:
                txt = c.read_text(encoding="utf-8", errors="replace")
                m = re.search(r"(20\d{2}-\d{2}-\d{2}-\d{2}-\d{2})", txt)
                if m:
                    return m.group(1)
            except OSError:
                continue
    return ""


# ---------- Pure parsers (unit-testable) ----------

def parse_naraka_patch_list(
    version_text: str,
    patch_list_text: str,
    *,
    local_version: str = "",
    install_dir: str = "",
    limit: int = 12,
) -> dict[str, Any]:
    """Parse Naraka official version.txt & patch_list into direct download items."""
    v_lines = [ln.strip() for ln in version_text.splitlines() if ln.strip()]
    latest_version = v_lines[0] if v_lines else ""
    patch_dir = str(Path(install_dir) / "patch") if install_dir else ""

    all_entries: list[dict[str, Any]] = []
    for raw in patch_list_text.splitlines():
        line = raw.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        filename, md5 = parts[0], parts[1].lower()
        m = re.match(r"^patch_(20\d{2}-\d{2}-\d{2}-\d{2}-\d{2})_(20\d{2}-\d{2}-\d{2}-\d{2}-\d{2})\.yjwjp$", filename)
        from_ver = m.group(1) if m else ""
        to_ver = m.group(2) if m else ""
        url = f"https://d90.gdl.netease.com/publish/{filename}"
        all_entries.append(
            {
                "name": f"{from_ver} → {to_ver}" if from_ver and to_ver else filename,
                "kind": "patch",
                "url": url,
                "md5": md5,
                "sha256": "",
                "size_bytes": None,
                "target_filename": filename,
                "save_dir": patch_dir,
                "from_version": from_ver,
                "to_version": to_ver,
                "recommended": bool(local_version and from_ver == local_version and to_ver == latest_version),
                "notes": "下载前先关闭启动器；完成后删除同目录下旧 .tmp 文件并重启启动器，会自动校验 MD5 并进入安装。",
            }
        )

    recent = list(reversed(all_entries[-max(1, limit):]))
    # Mark latest patch as recommended if local_version didn't explicitly match
    if recent and not any(p["recommended"] for p in recent):
        recent[0]["recommended"] = True

    return {
        "game_id": "naraka_cn",
        "game_name": "永劫无间（网易官服）",
        "platform": "网易官服",
        "region": "cn",
        "latest_version": latest_version,
        "local_version": local_version,
        "install_dir": install_dir,
        "patch_dir": patch_dir,
        "cdn_domains": ["d90.gdl.netease.com", "d90-06.gdl.netease.com", "l22.gdl.netease.com"],
        "packages": recent,
    }


def parse_hoyo_game_packages(
    payload: dict[str, Any],
    *,
    game_id: str,
    game_name: str,
    region: str = "cn",
    install_dir: str = "",
) -> dict[str, Any]:
    """Parse HoYoPlay getGamePackages JSON response into unified download entries."""
    data = payload.get("data") or {}
    pkg_list = data.get("game_packages") or []
    if not pkg_list:
        raise ValueError("米哈游 API 未返回有效的 game_packages 数据。")
    entry = pkg_list[0]
    main = entry.get("main") or {}
    major = main.get("major") or {}
    latest_version = str(major.get("version") or "")

    packages: list[dict[str, Any]] = []
    cdn_domains: set[str] = set()

    def _add_pkg(item: dict[str, Any], kind: str, label: str, from_ver: str = "", to_ver: str = "") -> None:
        url = str(item.get("url") or "").strip()
        if not url:
            return
        host = urllib.parse.urlparse(url).hostname or ""
        if host:
            cdn_domains.add(host)
        filename = Path(urllib.parse.urlparse(url).path).name
        try:
            sz = int(item.get("size")) if item.get("size") is not None else None
        except (ValueError, TypeError):
            sz = None
        packages.append(
            {
                "name": label,
                "kind": kind,
                "url": url,
                "md5": str(item.get("md5") or "").lower(),
                "sha256": "",
                "size_bytes": sz,
                "target_filename": filename,
                "save_dir": install_dir,
                "from_version": from_ver,
                "to_version": to_ver or latest_version,
                "recommended": kind == "patch",
                "notes": "放到对应游戏安装根目录后，打开 HoYoPlay 启动器点击更新/校验即可自动识别。",
            }
        )

    for idx, pkg in enumerate(major.get("game_pkgs") or [], start=1):
        _add_pkg(pkg, "full", f"整包 v{latest_version} 分卷 #{idx}", to_ver=latest_version)

    for patch in main.get("patches") or []:
        pver = str(patch.get("version") or "")
        for idx, pkg in enumerate(patch.get("game_pkgs") or [], start=1):
            label = f"增量补丁 {pver} → {latest_version}" + (f" (#{idx})" if idx > 1 else "")
            _add_pkg(pkg, "patch", label, from_ver=pver, to_ver=latest_version)

    pre = entry.get("pre_download") or {}
    pre_major = pre.get("major") or {}
    pre_ver = str(pre_major.get("version") or "")
    if pre_ver:
        for patch in pre.get("patches") or []:
            pver = str(patch.get("version") or "")
            for idx, pkg in enumerate(patch.get("game_pkgs") or [], start=1):
                _add_pkg(pkg, "patch", f"[预下载] 增量 {pver} → {pre_ver}", from_ver=pver, to_ver=pre_ver)

    return {
        "game_id": game_id,
        "game_name": f"{game_name}（{'国服' if region == 'cn' else '国际服'}）",
        "platform": "米哈游 HoYoPlay",
        "region": region,
        "latest_version": latest_version,
        "local_version": "",
        "install_dir": install_dir,
        "patch_dir": install_dir,
        "cdn_domains": sorted(cdn_domains),
        "packages": packages,
    }


def parse_kuro_index_json(
    payload: dict[str, Any],
    *,
    region: str = "cn",
    install_dir: str = "",
) -> dict[str, Any]:
    """Parse Kuro Wuthering Waves index.json (CN G152 / Global G153)."""
    default = payload.get("default") or {}
    latest_version = str(default.get("version") or "")
    cdn_list = [str(c.get("url") or "").rstrip("/") + "/" for c in (default.get("cdnList") or []) if c.get("url")]
    primary_cdn = cdn_list[0] if cdn_list else ""
    cdn_domains = sorted({urllib.parse.urlparse(u).hostname for u in cdn_list if urllib.parse.urlparse(u).hostname})

    packages: list[dict[str, Any]] = []
    resources_path = str(default.get("resources") or "").lstrip("/")
    if primary_cdn and resources_path:
        packages.append(
            {
                "name": f"v{latest_version} 完整资源清单 (resource.json)",
                "kind": "manifest",
                "url": primary_cdn + resources_path,
                "md5": "",
                "sha256": "",
                "size_bytes": None,
                "target_filename": "resource.json",
                "save_dir": install_dir,
                "from_version": "",
                "to_version": latest_version,
                "recommended": True,
                "notes": "鸣潮官方清单文件；如需批量多线程下载，也可切换到其他 CDN 源域名测速优选。",
            }
        )

    patch_cfg = (default.get("config") or {}).get("patchConfig") or []
    # Show newest 12 incremental patch index configs
    for item in reversed(patch_cfg[-12:]):
        from_ver = str(item.get("version") or "")
        idx_file = str(item.get("indexFile") or "").lstrip("/")
        if not (primary_cdn and idx_file):
            continue
        try:
            sz = int(item.get("size")) if item.get("size") is not None else None
        except (ValueError, TypeError):
            sz = None
        packages.append(
            {
                "name": f"补丁索引 {from_ver} → {latest_version}",
                "kind": "patch",
                "url": primary_cdn + idx_file,
                "md5": str(item.get("indexFileMd5") or "").lower(),
                "sha256": "",
                "size_bytes": sz,
                "target_filename": f"wuwa_{from_ver}_{latest_version}_indexFile.json",
                "save_dir": install_dir,
                "from_version": from_ver,
                "to_version": latest_version,
                "recommended": False,
                "notes": f"基线路径: {item.get('baseUrl', '')}（可切换阿里/火山/腾讯 CDN 源并先在「CDN 优选」测速）",
            }
        )

    return {
        "game_id": "wuwa_cn",
        "game_name": f"鸣潮（{'国服' if region == 'cn' else '国际服'}）",
        "platform": "库洛游戏",
        "region": region,
        "latest_version": latest_version,
        "local_version": "",
        "install_dir": install_dir,
        "patch_dir": install_dir,
        "cdn_domains": cdn_domains,
        "cdn_bases": cdn_list,
        "packages": packages,
    }


def probe_manual_url(url: str, *, md5: str = "", sha256: str = "", save_dir: str = "") -> dict[str, Any]:
    """Probe an arbitrary HTTP/HTTPS direct URL for size, Range support, and filename."""
    clean_url = (url or "").strip()
    parsed = urllib.parse.urlparse(clean_url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("请输入合法的 http:// 或 https:// 直链地址。")

    size_bytes: int | None = None
    accept_ranges = False
    filename = Path(urllib.parse.unquote(parsed.path)).name or "download.bin"

    try:
        req = urllib.request.Request(clean_url, method="HEAD", headers={"User-Agent": "GameSteamTurbo/2.0"})
        with urllib.request.urlopen(req, timeout=6.0) as resp:
            cl = resp.headers.get("Content-Length")
            if cl and cl.isdigit():
                size_bytes = int(cl)
            accept_ranges = "bytes" in (resp.headers.get("Accept-Ranges") or "").lower()
            cd = resp.headers.get("Content-Disposition") or ""
            m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)"?', cd, re.IGNORECASE)
            if m:
                filename = urllib.parse.unquote(m.group(1).strip())
    except Exception:
        # Fallback: try Range: bytes=0-0 GET
        try:
            req = urllib.request.Request(
                clean_url,
                headers={"User-Agent": "GameSteamTurbo/2.0", "Range": "bytes=0-0"},
            )
            with urllib.request.urlopen(req, timeout=6.0) as resp:
                if resp.status == 206:
                    accept_ranges = True
                    cr = resp.headers.get("Content-Range") or ""
                    m = re.search(r"/(\d+)$", cr)
                    if m:
                        size_bytes = int(m.group(1))
        except Exception:
            pass

    return {
        "game_id": "manual",
        "game_name": "通用手动直链",
        "platform": "手动输入",
        "region": "any",
        "latest_version": "",
        "local_version": "",
        "install_dir": save_dir,
        "patch_dir": save_dir,
        "cdn_domains": [parsed.hostname],
        "packages": [
            {
                "name": filename,
                "kind": "manual",
                "url": clean_url,
                "md5": (md5 or "").strip().lower(),
                "sha256": (sha256 or "").strip().lower(),
                "size_bytes": size_bytes,
                "accept_ranges": accept_ranges,
                "target_filename": filename,
                "save_dir": save_dir,
                "from_version": "",
                "to_version": "",
                "recommended": True,
                "notes": "支持多线程分块续传" if accept_ranges else "服务端未声明 Accept-Ranges，下载引擎将自动回退单流或试探分块。",
            }
        ],
    }


def resolve_game_packages(
    game_id: str,
    *,
    region: str = "cn",
    install_dir: str = "",
    manual_url: str = "",
    manual_md5: str = "",
    manual_sha256: str = "",
) -> dict[str, Any]:
    """Fetch and parse live official patch/full package links for a game."""
    gid = (game_id or "").strip().lower()
    reg = "global" if region == "global" else "cn"

    if gid == "manual":
        return probe_manual_url(manual_url, md5=manual_md5, sha256=manual_sha256, save_dir=install_dir)

    if gid == "naraka_cn":
        naraka_dir = _guess_naraka_dir(install_dir)
        local_ver = _detect_naraka_local_version(naraka_dir)
        ver_txt = _http_get_text("https://update.yjwujian.cn/publish/version.txt")
        patch_txt = _http_get_text("https://update.yjwujian.cn/publish/patch_list")
        return parse_naraka_patch_list(
            ver_txt,
            patch_txt,
            local_version=local_ver,
            install_dir=str(naraka_dir) if naraka_dir else install_dir,
        )

    if gid in HOYO_GAME_MAP:
        meta = HOYO_GAME_MAP[gid]
        if reg == "global":
            api_url = (
                f"https://sg-hyp-api.hoyoverse.com/hyp/hyp-connect/api/getGamePackages"
                f"?game_ids[]={meta['global_id']}&launcher_id=VYTpXlbWo8"
            )
        else:
            api_url = (
                f"https://hyp-api.mihoyo.com/hyp/hyp-connect/api/getGamePackages"
                f"?game_ids[]={meta['cn_id']}&launcher_id=jGHBHlcOq1"
            )
        payload = _http_get_json(api_url)
        return parse_hoyo_game_packages(
            payload, game_id=gid, game_name=meta["name"], region=reg, install_dir=install_dir
        )

    if gid == "wuwa_cn":
        payload = _http_get_json(KURO_INDEX_URLS[reg])
        return parse_kuro_index_json(payload, region=reg, install_dir=install_dir)

    raise ValueError(f"不支持的游戏规则 ID: {game_id}")
