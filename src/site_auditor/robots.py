"""robots.txt handling following RFC 9309 (the rules Google documents).

The standard library's ``urllib.robotparser`` applies the *first* matching rule,
so ``Disallow: /private/`` beats a later ``Allow: /private/press-kit.html``.
RFC 9309 says the *longest* (most specific) match wins and ``Allow`` wins ties,
and it supports ``*`` and ``$`` wildcards. That is small enough to implement here.
"""

from __future__ import annotations

import contextlib
import re
from dataclasses import dataclass, field
from functools import lru_cache
from urllib.parse import urlsplit, urlunsplit

import httpx


@dataclass(slots=True)
class _Group:
    agents: list[str] = field(default_factory=list)
    rules: list[tuple[bool, str]] = field(default_factory=list)  # (allow, pattern)
    crawl_delay: float | None = None


def _parse(text: str) -> list[_Group]:
    groups: list[_Group] = []
    current: _Group | None = None
    collecting_agents = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        key, value = (part.strip() for part in line.split(":", 1))
        key = key.lower()
        if key == "user-agent":
            if current is None or not collecting_agents:
                current = _Group()
                groups.append(current)
            current.agents.append(value.lower())
            collecting_agents = True
            continue
        if current is None:
            continue  # rules before any user-agent line are ignored
        collecting_agents = False
        if key in {"allow", "disallow"} and value:
            current.rules.append((key == "allow", value))
        elif key == "crawl-delay":
            with contextlib.suppress(ValueError):
                current.crawl_delay = float(value)
    return groups


@lru_cache(maxsize=512)
def _pattern(rule: str) -> re.Pattern[str]:
    anchored = rule.endswith("$")
    body = re.escape(rule.rstrip("$")).replace(r"\*", ".*")
    return re.compile(body + ("$" if anchored else ""))


@dataclass(slots=True)
class RobotsPolicy:
    """Decides whether a URL may be fetched by ``user_agent`` (a product token).

    A missing robots.txt (4xx) or an unreachable host means "allow everything";
    a 5xx answer means "disallow everything", as RFC 9309 recommends.
    """

    user_agent: str
    rules: list[tuple[bool, str]] = field(default_factory=list)
    crawl_delay: float | None = None
    disallow_all: bool = False
    source: str = "none"

    def can_fetch(self, url: str) -> bool:
        if self.disallow_all:
            return False
        parts = urlsplit(url)
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        if path == "/robots.txt":
            return True
        best: tuple[int, bool] | None = None  # (pattern length, allow)
        for allow, rule in self.rules:
            if _pattern(rule).match(path):
                candidate = (len(rule), allow)
                if best is None or candidate > best:  # longer wins; Allow wins ties
                    best = candidate
        return True if best is None else best[1]

    @classmethod
    def from_text(cls, text: str, user_agent: str) -> RobotsPolicy:
        token = user_agent.lower()
        groups = _parse(text)
        mine = [g for g in groups if token in g.agents]
        chosen = mine or [g for g in groups if "*" in g.agents]
        rules = [rule for g in chosen for rule in g.rules]
        delays = [g.crawl_delay for g in chosen if g.crawl_delay is not None]
        return cls(
            user_agent=user_agent,
            rules=rules,
            crawl_delay=delays[0] if delays else None,
            source="robots.txt",
        )

    @classmethod
    def allow_all(cls, user_agent: str, source: str = "none") -> RobotsPolicy:
        return cls(user_agent=user_agent, source=source)


def robots_url(any_url: str) -> str:
    parts = urlsplit(any_url)
    return urlunsplit((parts.scheme, parts.netloc, "/robots.txt", "", ""))


def product_token(user_agent: str) -> str:
    """ "site-auditor/0.1.0 (+https://...)" -> "site-auditor"."""
    return user_agent.split("/")[0].split()[0] if user_agent.strip() else "*"


async def load_robots(client: httpx.AsyncClient, root: str, user_agent: str) -> RobotsPolicy:
    token = product_token(user_agent)
    try:
        response = await client.get(robots_url(root))
    except httpx.HTTPError:
        return RobotsPolicy.allow_all(token, source="unreachable")
    if response.status_code >= 500:
        return RobotsPolicy(user_agent=token, disallow_all=True, source="5xx")
    if response.status_code >= 400:
        return RobotsPolicy.allow_all(token, source="missing")
    return RobotsPolicy.from_text(response.text, token)
