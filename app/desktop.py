"""Desktop launcher powered by pywebview (Edge WebView2) with browser fallback."""

from __future__ import annotations

import ctypes
import threading
import webbrowser

from app.server import AppBackend, create_server
from core import paths

APP_TITLE = "Steam 极速下载助手 · Steam Turbo"
APP_USER_MODEL_ID = "SteamTurbo.Desktop.App"


def _set_windows_app_id() -> None:
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:
        pass


def _resolve_icon_path() -> str | None:
    icon_path = paths.assets_dir() / "icon.ico"
    if icon_path.is_file():
        return str(icon_path)
    return None


def launch(*, browser_only: bool = False, port: int = 0) -> int:
    _set_windows_app_id()
    backend = AppBackend()
    server, _token = create_server(backend, host="127.0.0.1", port=port)
    actual_port = server.server_address[1]
    url = f"http://127.0.0.1:{actual_port}/"

    thread = threading.Thread(target=server.serve_forever, name="turbo-http", daemon=True)
    thread.start()

    if not browser_only:
        try:
            import webview

            webview.create_window(
                APP_TITLE,
                url=url,
                width=1280,
                height=840,
                min_size=(1024, 680),
                background_color="#0b121b",
            )
            webview.start(
                gui="edgechromium",
                debug=False,
                icon=_resolve_icon_path(),
            )
            server.shutdown()
            return 0
        except Exception as exc:
            print(f"[Steam Turbo] pywebview 启动失败，自动切换为浏览器打开: {exc}")

    print(f"[Steam Turbo] 服务已启动: {url}")
    print("按 Ctrl+C 停止服务。")
    webbrowser.open(url)
    try:
        thread.join()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
    return 0
