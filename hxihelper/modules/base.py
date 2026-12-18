"""The module contract (spec §4).

A module provides its own database tables, routes/pages, an optional
"update data" step that runs as part of a refresh, and lookups that other
modules may call. Modules never query each other's tables directly.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from aiohttp import web

if TYPE_CHECKING:
    from ..context import AppContext
    from ..jobs import Job


class Module:
    id: str = ""
    title: str = ""
    nav_path: str = "/"
    schema: str = ""

    def __init__(self, ctx: "AppContext"):
        self.ctx = ctx

    def routes(self) -> list[web.RouteDef]:
        return []

    async def refresh_lists(self, job: "Job", sitemap: dict[str, str]) -> str:
        """Re-download this module's list pages. Must leave existing data
        unchanged if it fails or is cancelled. Returns a summary line."""
        return ""

    async def after_refresh(self) -> None:
        """Called after every module's lists are refreshed (e.g. to queue
        background downloads)."""

    async def migrate(self) -> None:
        """One-time data moves between versions; runs every start, before
        anything else, and must be quick when there's nothing to do."""

    async def on_startup(self) -> None:
        """Background work to resume when the app starts (e.g. downloads)."""

    async def after_import(self) -> None:
        """Wiki data was just replaced from an export file (spec §4): resume
        background downloads for anything the export didn't have."""
        await self.on_startup()

    async def status(self) -> dict:
        """Counts for the home page, e.g. {"items": 123}."""
        return {}

    def list_page_titles(self) -> list[str]:
        return []
