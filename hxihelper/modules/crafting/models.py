"""Plain data classes shared by the parser, the database and the UI."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field


@dataclass
class CraftReq:
    craft: str
    level: int | None = None
    level_text: str = ""

    def label(self) -> str:
        text = self.level_text or (str(self.level) if self.level is not None else "?")
        return f"{self.craft} {text}"


@dataclass
class Ingredient:
    name: str
    qty: int = 1
    role: str = "ingredient"  # ingredient | bait | rod
    url: str | None = None

    def label(self) -> str:
        return f"{self.name} x{self.qty}" if self.qty > 1 else self.name


@dataclass
class HQResult:
    tier: str  # HQ, HQ1, HQ2, HQ3
    name: str
    qty: int = 1


@dataclass
class Recipe:
    kind: str  # "synthesis" | "fishing"
    result: str
    result_qty: int = 1
    result_url: str | None = None
    crystal: str | None = None
    crafts: list[CraftReq] = field(default_factory=list)
    ingredients: list[Ingredient] = field(default_factory=list)
    hq: list[HQResult] = field(default_factory=list)
    key_items: list[str] = field(default_factory=list)
    locations: list[str] = field(default_factory=list)
    expansion: str | None = None
    band: str | None = None
    needs_verification: bool = False
    source_url: str | None = None
    # Parsing bookkeeping: which craft page the row came from and whether that
    # craft is only a sub-craft for this recipe there (row class "*-alt").
    page_craft: str | None = None
    page_is_sub: bool = False
    main_craft: str | None = None
    main_level: int | None = None
    id: int | None = None
    stored_key: str | None = None

    def signature(self) -> str:
        ings = sorted(f"{i.role}:{i.name.lower()}:{i.qty}" for i in self.ingredients)
        if self.kind == "fishing":
            ings = []  # one row per fish
        return "|".join(
            [self.kind, self.result.lower(), str(self.result_qty), (self.crystal or "").lower(), *ings]
        )

    @property
    def key(self) -> str:
        """Stable id for URLs and notes; survives refreshes (spec §5.0)."""
        return hashlib.sha1(self.signature().encode("utf-8")).hexdigest()[:16]

    def craft_level(self, craft: str) -> int | None:
        for c in self.crafts:
            if c.craft == craft:
                return c.level
        return None
