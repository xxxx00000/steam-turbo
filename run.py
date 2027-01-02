"""Main entry point for Game & Steam Turbo (通用游戏极速下载助手)."""

from __future__ import annotations

import argparse
import io
import json
import sys
from pathlib import Path


def _ensure_stdio() -> None:
    if sys.stdout is not None and sys.stderr is not None:
        return
    stream = io.StringIO()
    if sys.stdout is None:
        sys.stdout = stream
    if sys.stderr is None:
        sys.stderr = stream


def main(argv: list[str] | None = None) -> int:
    _ensure_stdio()
    from core import paths
    from core.platform_io import WindowsPlatformAdapter
    from core.steam import SteamEngine

    paths.ensure_runtime_dirs()
    parser = argparse.ArgumentParser(description="通用游戏极速下载助手 (Game & Steam Turbo)")
    parser.add_argument("--browser", action="store_true", help="在默认浏览器中打开而非桌面窗口")
    parser.add_argument("--port", type=int, default=0, help="指定本地服务端口（默认自动分配）")
    parser.add_argument("--check-scan", action="store_true", help="只读运行全维度 Steam 下载体检并输出 JSON 后退出")
    parser.add_argument("--check-out", metavar="FILE", help="配合 --check-scan 将诊断结果写入指定 JSON 文件")
    args = parser.parse_args(argv)

    if args.check_scan:
        engine = SteamEngine(WindowsPlatformAdapter())
        root = engine.detect_root()
        report = engine.inspect(root, include_cdn_probe=False)
        text = json.dumps(report, ensure_ascii=False, indent=2)
        if args.check_out:
            out_path = Path(args.check_out)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(text, encoding="utf-8")
        else:
            print(text)
        return 0

    from app.desktop import launch

    return launch(browser_only=args.browser, port=args.port)


if __name__ == "__main__":
    raise SystemExit(main())
