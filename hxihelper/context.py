"""Shared application state handed to every module."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .config import AppPaths, Settings
from .db import Database
from .jobs import JobManager
from .userdata import UserData
from .wiki.client import WikiClient

if TYPE_CHECKING:
    from .modules.base import Module


@dataclass
class AppContext:
    paths: AppPaths
    settings: Settings
    wiki_db: Database
    user_db: Database
    user: UserData
    client: WikiClient
    jobs: JobManager
    modules: dict[str, "Module"] = field(default_factory=dict)
    latest_release: dict | None = None  # set by the update checker
    # v0.4.3: (GitHub API base, raw file base) for LandSandBoat drop rates; None turns them off (tests).
    lsb: tuple[str, str] | None = None

    def module(self, module_id: str) -> "Module | None":
        return self.modules.get(module_id)
