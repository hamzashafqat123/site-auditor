"""Rule plug-in contract.

A rule is a small class with an ``id``, a default ``severity`` and a ``message``.
It can look at one page at a time (``check_page``) and/or at the whole crawl
(``check_site``, for things like duplicate titles or broken links).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import ClassVar, TypeVar

from ..models import CrawlResult, Issue, Page, Severity


@dataclass(slots=True, frozen=True)
class RuleSettings:
    title_min: int = 30
    title_max: int = 60
    description_min: int = 70
    description_max: int = 160
    max_html_kb: int = 100
    max_images: int = 30


@dataclass(slots=True)
class AuditContext:
    crawl: CrawlResult
    settings: RuleSettings


class Rule:
    id: ClassVar[str]
    severity: ClassVar[Severity]
    message: ClassVar[str]
    category: ClassVar[str] = "general"

    def check_page(self, page: Page, ctx: AuditContext) -> Iterable[Issue]:
        return ()

    def check_site(self, ctx: AuditContext) -> Iterable[Issue]:
        return ()

    def issue(
        self,
        url: str,
        detail: str = "",
        *,
        message: str | None = None,
        severity: Severity | None = None,
    ) -> Issue:
        return Issue(
            rule_id=self.id,
            severity=severity or self.severity,
            message=message or self.message,
            url=url,
            detail=detail,
        )


_REGISTRY: dict[str, type[Rule]] = {}


R = TypeVar("R", bound=type[Rule])


def register(cls: R) -> R:
    """Class decorator that adds a rule to the built-in registry."""
    if cls.id in _REGISTRY:
        raise ValueError(f"duplicate rule id {cls.id!r}")
    _REGISTRY[cls.id] = cls
    return cls


def registered_rules() -> dict[str, type[Rule]]:
    return dict(_REGISTRY)
