"""Column sorting for list pages (spec §5.0 Sortable tables).

Lists are sorted in SQL before any row limit, so a sort always covers the
whole list. The chosen column and direction travel in the page address
(``?sort=level&dir=desc``) so Back, links and bookmarks keep them.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Sort:
    key: str
    desc: bool = False

    @property
    def dir(self) -> str:
        return "desc" if self.desc else "asc"


def parse_sort(query, allowed: dict[str, str], default: str = "level") -> Sort:
    key = query.get("sort", default)
    if key not in allowed:
        key = default
    return Sort(key, query.get("dir") == "desc")


def order_by(sort: Sort, allowed: dict[str, str], tiebreak: str) -> str:
    """ORDER BY clause: blanks/unknowns last in both directions, then a stable tiebreak."""
    expr = allowed[sort.key]
    direction = "DESC" if sort.desc else "ASC"
    return f"ORDER BY ({expr}) IS NULL, {expr} {direction}, {tiebreak}"


def header_link(link, sort: Sort, key: str) -> str:
    """Link for a column heading: the first click sorts ascending, the next reverses."""
    if sort.key == key:
        return link(sort=key, dir="asc" if sort.desc else "desc")
    return link(sort=key, dir="asc")
