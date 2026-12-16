"""System-tray icon with Open and Quit (spec §4 Launching)."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

log = logging.getLogger(__name__)


class Tray:
    def __init__(self, icon_path, on_open: Callable[[], None], on_quit: Callable[[], None]):
        self.icon_path = icon_path
        self.on_open = on_open
        self.on_quit = on_quit
        self._icon = None

    def start(self) -> bool:
        try:
            import pystray
            from PIL import Image
        except Exception as exc:  # noqa: BLE001
            log.warning("No tray icon (%s)", exc)
            return False
        menu = pystray.Menu(
            pystray.MenuItem("Open HXIHelper", lambda: self.on_open(), default=True),
            pystray.MenuItem("Quit", lambda: self._quit()),
        )
        self._icon = pystray.Icon("HXIHelper", Image.open(self.icon_path), "HXIHelper", menu)
        threading.Thread(target=self._run, name="tray", daemon=True).start()
        return True

    def _run(self):
        try:
            self._icon.run()
        except Exception:  # noqa: BLE001 - e.g. no desktop session
            log.exception("Tray icon stopped")

    def _quit(self):
        self.on_quit()
        self.stop()

    def stop(self):
        if self._icon is not None:
            try:
                self._icon.stop()
            except Exception:  # noqa: BLE001
                pass
