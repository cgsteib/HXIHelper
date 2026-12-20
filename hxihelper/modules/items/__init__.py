"""Items: every item HXIHelper knows from recipes, mob drops and fishing, with where it comes from
(spec §5.8, v0.4.2)."""

from urllib.parse import quote


def item_key(name: str) -> str:
    return " ".join((name or "").split()).lower()


def item_url(name_or_key: str) -> str:
    return "/items/" + quote(item_key(name_or_key), safe="")
