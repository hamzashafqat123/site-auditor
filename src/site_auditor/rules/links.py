"""Link health: broken internal/external links and redirect chains."""

from __future__ import annotations

from collections.abc import Iterable

from ..models import FetchResult, Issue, Severity
from ..urls import is_same_site, normalize_url
from .base import AuditContext, Rule, register


def _describe(check: FetchResult) -> str:
    if check.error:
        return check.error
    return f"HTTP {check.status}"


def _is_broken(check: FetchResult) -> bool:
    return check.error is not None or (check.status is not None and check.status >= 400)


class _BrokenLinkRule(Rule):
    category = "links"
    internal: bool = True

    def check_site(self, ctx: AuditContext) -> Iterable[Issue]:
        for page in ctx.crawl.pages:
            reported: set[str] = set()
            for link in page.links:
                key = normalize_url(link.url)
                if key in reported or is_same_site(link.url, ctx.crawl.root) != self.internal:
                    continue
                check = ctx.crawl.link_checks.get(key)
                if check is None or not _is_broken(check):
                    continue
                reported.add(key)
                yield self.issue(page.url, f"{link.url} -> {_describe(check)}")


@register
class BrokenInternalLink(_BrokenLinkRule):
    id = "links.broken-internal"
    severity = Severity.ERROR
    message = "Broken internal link"
    internal = True


@register
class BrokenExternalLink(_BrokenLinkRule):
    id = "links.broken-external"
    severity = Severity.WARNING
    message = "Broken external link"
    internal = False


@register
class RedirectChain(Rule):
    """Two or more hops is a chain (warning); a single internal redirect is info."""

    id = "links.redirect-chain"
    severity = Severity.WARNING
    message = "Link goes through a redirect chain"
    category = "links"

    def check_site(self, ctx: AuditContext) -> Iterable[Issue]:
        for page in ctx.crawl.pages:
            reported: set[str] = set()
            for link in page.links:
                key = normalize_url(link.url)
                check = ctx.crawl.link_checks.get(key)
                if check is None or key in reported or not check.redirects:
                    continue
                hops = len(check.redirects)
                internal = is_same_site(link.url, ctx.crawl.root)
                chain = " -> ".join([*check.redirects, check.final_url])
                if hops >= 2:
                    reported.add(key)
                    yield self.issue(page.url, f"{hops} hops: {chain}")
                elif internal and normalize_url(check.final_url) != key:
                    reported.add(key)
                    yield self.issue(
                        page.url,
                        f"1 hop: {chain}",
                        message="Internal link points at a redirect",
                        severity=Severity.INFO,
                    )
