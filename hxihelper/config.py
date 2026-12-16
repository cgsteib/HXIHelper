"""Locations and user-editable settings.

Data lives in a per-user folder that is separate from the install folder
(``%LOCALAPPDATA%\\HXIHelper`` on Windows), so reinstalls and upgrades keep it.
"""

from __future__ import annotations

import json
import logging
import logging.handlers
import os
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

from . import APP_NAME

DEFAULT_PORT = 8642
log = logging.getLogger(__name__)


def default_data_dir() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / APP_NAME
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / APP_NAME


@dataclass
class Settings:
    """Stored in ``config.json`` in the data folder. Edit it by hand if needed."""

    port: int = DEFAULT_PORT
    open_browser_on_start: bool = True
    # Never below the wiki's robots.txt Crawl-delay; this is only a floor used
    # when robots.txt can't be read.
    min_crawl_delay_seconds: float = 10.0


class AppPaths:
    def __init__(self, data_dir: Path | None = None):
        self.data_dir = Path(data_dir) if data_dir else default_data_dir()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.wiki_db = self.data_dir / "wiki.db"
        self.user_db = self.data_dir / "user.db"
        self.config_file = self.data_dir / "config.json"
        self.log_dir = self.data_dir / "logs"
        self.log_dir.mkdir(exist_ok=True)


def load_settings(paths: AppPaths) -> Settings:
    settings = Settings()
    if paths.config_file.exists():
        try:
            data = json.loads(paths.config_file.read_text(encoding="utf-8"))
            for key, value in data.items():
                if hasattr(settings, key):
                    setattr(settings, key, value)
        except (OSError, ValueError) as exc:
            log.warning("Ignoring unreadable config.json: %s", exc)
    else:
        paths.config_file.write_text(json.dumps(asdict(settings), indent=2), encoding="utf-8")
    return settings


def setup_logging(paths: AppPaths, verbose: bool = False) -> None:
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    fh = logging.handlers.RotatingFileHandler(
        paths.log_dir / "hxihelper.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8"
    )
    fh.setFormatter(fmt)
    root.addHandler(fh)
    if sys.stderr is not None:  # the windowed build has no console
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        root.addHandler(sh)
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)
