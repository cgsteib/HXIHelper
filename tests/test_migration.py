"""Fish stored as Crafting 'recipes' by earlier builds move to the Fishing module."""

import asyncio
from pathlib import Path

from aiohttp.test_utils import TestClient, TestServer

from hxihelper.config import AppPaths, Settings
from hxihelper.modules.crafting.parser import merge_recipes, parse_page
from hxihelper.modules.crafting.store import CraftingStore
from hxihelper.web.app import build_context, create_app

FIX = Path(__file__).parent / "fixtures" / "crafting"


def test_fishing_moves_out_of_crafting(tmp_path):
    async def run():
        ctx = build_context(AppPaths(tmp_path), Settings(), min_delay=0)
        crafting: CraftingStore = ctx.modules["crafting"].store
        # Data as the earlier build stored it: synthesis recipes plus fish.
        old = parse_page((FIX / "fishing_sample.html").read_text(encoding="utf-8"), "Fishing") + \
            parse_page((FIX / "synth_sample.html").read_text(encoding="utf-8"), "Alchemy")
        crafting.replace_all(merge_recipes(old))
        fish_key = next(r.key for r in merge_recipes(old) if r.kind == "fishing")
        await ctx.user.save_note(f"recipe:{fish_key}", "Fish at night", "Ripped Cap", "/crafting/recipe/x")
        await ctx.user.save_note("craft-list:Fishing", "Skill-up plan")

        client = TestClient(TestServer(create_app(ctx, background=False), host="127.0.0.1"))
        await client.start_server()  # runs the one-time migration
        try:
            text = await (await client.get("/fishing/fish/ripped%20cap")).text()
            assert "Port Windurst" in text and "Little Worm" in text and "Fish at night" in text
            assert "Skill-up plan" in await (await client.get("/fishing")).text()
            assert await ctx.user.get_note(f"recipe:{fish_key}") is None
            text = await (await client.get("/crafting")).text()
            assert "Ripped Cap" not in text and "Distilled Water" in text
            assert crafting.legacy_fishing() == []
        finally:
            await client.close()

        # Starting again changes nothing.
        ctx2 = build_context(AppPaths(tmp_path), Settings(), min_delay=0)
        client = TestClient(TestServer(create_app(ctx2, background=False), host="127.0.0.1"))
        await client.start_server()
        try:
            assert (await ctx2.user.get_note("fish:ripped cap")).body == "Fish at night"
            assert ctx2.modules["fishing"].store.count() == 1
        finally:
            await client.close()

    asyncio.run(run())
