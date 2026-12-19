"""Plain data types shared by the crawler, rules and reporters."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Severity(StrEnum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"

    @property
    def rank(self) -> int:
        return {"error": 0, "warning": 1, "info": 2}[self.value]


@dataclass(slots=True)
class Link:
    url: str  # absolute, fragment removed
    text: str = ""


@dataclass(slots=True)
class FetchResult:
    """Outcome of one HTTP request (page or link check)."""

    url: str
    final_url: str
    status: int | None
    redirects: list[str] = field(default_factory=list)  # each hop's URL, in order
    content_type: str = ""
    body: bytes = b""
    error: str | None = None  # "timeout", "connection error", ...
    elapsed_ms: float = 0.0

    @property
    def ok(self) -> bool:
        return self.error is None and self.status is not None and self.status < 400

    @property
    def is_html(self) -> bool:
        return "html" in self.content_type.lower()


@dataclass(slots=True)
class Page:
    """A crawled HTML page with everything the rules need, parsed once."""

    url: str
    depth: int
    fetch: FetchResult
    title: str | None = None
    titles_count: int = 0
    meta_description: str | None = None
    h1s: list[str] = field(default_factory=list)
    canonical: str | None = None
    robots_meta: str = ""
    images: list[dict[str, str | None]] = field(default_factory=list)  # src, alt
    links: list[Link] = field(default_factory=list)
    resources: list[str] = field(default_factory=list)  # script/css/img/iframe URLs
    jsonld_blocks: list[str] = field(default_factory=list)
    html_bytes: int = 0

    @property
    def is_https(self) -> bool:
        return self.fetch.final_url.lower().startswith("https://")


@dataclass(slots=True)
class Issue:
    rule_id: str
    severity: Severity
    message: str
    url: str
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "severity": self.severity.value,
            "message": self.message,
            "url": self.url,
            "detail": self.detail,
        }


@dataclass(slots=True)
class CrawlResult:
    root: str
    pages: list[Page] = field(default_factory=list)
    link_checks: dict[str, FetchResult] = field(default_factory=dict)  # normalised -> result
    link_sources: dict[str, list[str]] = field(default_factory=dict)  # normalised -> pages
    blocked_by_robots: list[str] = field(default_factory=list)
    skipped_non_html: list[str] = field(default_factory=list)
    duration_s: float = 0.0
