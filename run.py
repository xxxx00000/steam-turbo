"""Main entry point for Steam Turbo (Steam 极速下载助手)."""

from __future__ import annotations

import argparse
import io
import json
import sys
from pathlib import Path


def _ensure_stdio() -> None:
    """Protect --windowed PyInstaller builds where stdout/stderr may be None."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    stream = io.StringIO()
    if sys.stdout is None:
        sys.stdout = stream
    if sys.stderr is None:
        sys.stderr = stream


def main(argv: list[str] | None = None) -> int:
    _ensure_stdio()
    from core import diagnostics, paths, steam_env

    paths.ensure_runtime_dirs()
    parser = argparse.ArgumentParser(description="Steam 极速下载助手 (Steam Turbo)")
    parser.add_argument("--browser", action="store_true", help="在默认浏览器中打开而非桌面窗口")
    parser.add_argument("--port", type=int, default=0, help="指定本地服务端口（默认自动分配）")
    parser.add_argument("--check-scan", action="store_true", help="只读运行全维度下载体检并输出 JSON 后退出")
    parser.add_argument("--check-out", metavar="FILE", help="配合 --check-scan 将诊断结果写入指定 JSON 文件")
    args = parser.parse_args(argv)

    if args.check_scan:
        root = steam_env.detect_steam_root()
        report = diagnostics.run_full_diagnostics(root, include_cdn_probe=False)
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
