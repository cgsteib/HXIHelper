"""A small robots.txt parser with the wildcard rules the wiki relies on.

Python's ``urllib.robotparser`` treats ``*`` and ``$`` in paths literally, so
rules such as ``Disallow: /*?action=`` would never match. This follows
RFC 9309: the group for our user agent (or ``*``), longest matching rule
wins, ``Allow`` wins ties.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit


@dataclass
class Rule:
    allow: bool
    path: str
    regex: re.Pattern

    @classmethod
    def make(cls, allow: bool, path: str) -> "Rule":
        anchored = path.endswith("$")
        body = path[:-1] if anchored else path
        pattern = "".join(".*" if ch == "*" else re.escape(ch) for ch in body)
        return cls(allow, path, re.compile(pattern + ("$" if anchored else "")))


@dataclass
class Robots:
    rules: list[Rule] = field(default_factory=list)
    crawl_delay: float | None = None
    sitemaps: list[str] = field(default_factory=list)

    def allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        target = parts.path or "/"
        if parts.query:
            target += "?" + parts.query
        best: Rule | None = None
        for rule in self.rules:
            if not rule.path:
                continue  # an empty Disallow allows everything
            if rule.regex.match(target):
                if best is None or len(rule.path) > len(best.path) or (
                    len(rule.path) == len(best.path) and rule.allow
                ):
                    best = rule
        return best is None or best.allow


def parse_robots(text: str, user_agent: str) -> Robots:
    agent_token = user_agent.split("/")[0].strip().lower()
    groups: list[tuple[list[str], list[tuple[str, str]]]] = []
    sitemaps: list[str] = []
    agents: list[str] = []
    lines: list[tuple[str, str]] = []
    last_was_agent = False

    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        key, value = (p.strip() for p in line.split(":", 1))
        key = key.lower()
        if key == "sitemap":
            sitemaps.append(value)
            continue
        if key == "user-agent":
            if not last_was_agent and agents:
                groups.append((agents, lines))
                agents, lines = [], []
            agents.append(value.lower())
            last_was_agent = True
        else:
            if agents:
                lines.append((key, value))
            last_was_agent = False
    if agents:
        groups.append((agents, lines))

    chosen = [lines for ags, lines in groups if agent_token in ags]
    if not chosen:
        chosen = [lines for ags, lines in groups if "*" in ags]

    robots = Robots(sitemaps=sitemaps)
    for lines in chosen:
        for key, value in lines:
            if key in ("allow", "disallow"):
                robots.rules.append(Rule.make(key == "allow", value))
            elif key == "crawl-delay":
                try:
                    delay = float(value)
                except ValueError:
                    continue
                robots.crawl_delay = max(robots.crawl_delay or 0, delay)
    return robots
