"""Start HXIHelper: the local web server, the tray icon, and the browser.

    HXIHelper.exe            (or: python -m hxihelper)
    --no-browser             don't open the browser
    --no-tray                no system-tray icon (e.g. running from a console)
    --port N                 use another port (also settable in config.json)
    --data-dir PATH          keep data somewhere else (testing)

If HXIHelper is already running, starting it again just opens the browser.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import signal
import sys
import urllib.request
import webbrowser
from pathlib import Path

from aiohttp import web

from . import APP_NAME, __version__
from .config import AppPaths, load_settings, setup_logging

log = logging.getLogger("hxihelper")
MUTEX_NAME = "HXIHelperRunningMutex"  # the installer checks this before upgrading


def message_box(text: str) -> None:
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, APP_NAME, 0x40)
    else:
        print(text, file=sys.stderr)


def create_windows_mutex():
    if sys.platform != "win32":
        return None
    import ctypes
    return ctypes.windll.kernel32.CreateMutexW(None, False, MUTEX_NAME)


def probe(port: int) -> str:
    """'ours' if HXIHelper answers on the port, 'other' if something else does, 'free' otherwise."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=2) as r:
            data = json.loads(r.read().decode("utf-8"))
            return "ours" if data.get("app") == APP_NAME else "other"
    except (OSError, ValueError):
        pass
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1)
        return "other" if s.connect_ex(("127.0.0.1", port)) == 0 else "free"


def icon_path() -> Path:
    from .web.render import resource_dir
    return resource_dir() / "static" / "icon.png"


async def serve(ctx, port: int, open_browser: bool, use_tray: bool) -> None:
    from .web.app import create_app

    url = f"http://127.0.0.1:{port}/"
    app = create_app(ctx)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    # 127.0.0.1 only: never reachable from other devices (spec §4).
    site = web.TCPSite(runner, "127.0.0.1", port)
    await site.start()
    log.info("HXIHelper %s running at %s (data in %s)", __version__, url, ctx.paths.data_dir)

    loop = asyncio.get_running_loop()
    stop = asyncio.Event()
    tray = None
    if use_tray:
        from .tray import Tray
        tray = Tray(icon_path(), on_open=lambda: webbrowser.open(url),
                    on_quit=lambda: loop.call_soon_threadsafe(stop.set))
        if not tray.start():
            tray = None
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except (NotImplementedError, RuntimeError):
            pass  # Windows: Ctrl+C still raises KeyboardInterrupt
    if open_browser:
        webbrowser.open(url)
    try:
        await stop.wait()
    finally:
        log.info("Shutting down")
        if tray:
            tray.stop()
        await runner.cleanup()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog=APP_NAME)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--no-tray", action="store_true")
    parser.add_argument("--port", type=int)
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("-v", "--verbose", action="store_true")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    args = parser.parse_args(argv)

    paths = AppPaths(args.data_dir)
    setup_logging(paths, args.verbose)
    settings = load_settings(paths)
    port = args.port or settings.port
    url = f"http://127.0.0.1:{port}/"

    state = probe(port)
    if state == "ours":
        log.info("Already running; opening the browser")
        webbrowser.open(url)
        return 0
    if state == "other":
        message_box(f"Another program is using port {port}, so HXIHelper can't start.\n\n"
                    f"Edit \"port\" in {paths.config_file} to choose a different one.")
        return 1

    _mutex = create_windows_mutex()  # noqa: F841 - held for the life of the process
    from .modules.mobs.lsb import API_BASE, RAW_BASE
    from .web.app import build_context
    ctx = build_context(paths, settings, lsb=(API_BASE, RAW_BASE))
    try:
        asyncio.run(serve(ctx, port, open_browser=settings.open_browser_on_start and not args.no_browser,
                          use_tray=not args.no_tray))
    except KeyboardInterrupt:
        pass
    except Exception as exc:  # noqa: BLE001
        log.exception("HXIHelper stopped with an error")
        message_box(f"HXIHelper stopped with an error:\n\n{exc}\n\nDetails are in {paths.log_dir}.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
