"""Desktop launcher powered by pywebview (Edge WebView2) with browser fallback."""

from __future__ import annotations

import ctypes
import os
import threading
import webbrowser

from app.server import AppBackend, create_server
from core import paths

APP_TITLE = "通用游戏极速下载助手 · Game & Steam Turbo"
APP_USER_MODEL_ID = "GameSteamTurbo.Desktop.App"


def _set_windows_app_id() -> None:
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:
        pass


def _is_windows_light_theme() -> bool:
    """Detect Windows AppsUseLightTheme preference to avoid WebView2 startup flash."""
    if os.name != "nt":
        return True
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return bool(val)
    except OSError:
        return True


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

            bg_color = "#f7f7f8" if _is_windows_light_theme() else "#0d0d0f"
            webview.create_window(
                APP_TITLE,
                url=url,
                width=1280,
                height=840,
                min_size=(960, 640),
                background_color=bg_color,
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
