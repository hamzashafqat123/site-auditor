"""On-page SEO tags: title, meta description, headings, alt text, canonical, robots."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable

from ..models import Issue, Page, Severity
from .base import AuditContext, Rule, register


@register
class TitleMissing(Rule):
    id = "seo.title-missing"
    severity = Severity.ERROR
    message = "Missing or empty <title>"
    category = "seo"

    def check_page(self, page: Page, ctx: AuditContext) -> Iterable[Issue]:
        if not page.title:
            yield self.issue(page.url)
        elif page.titles_count > 1:
            yield self.issue(
                page.url,
                f"{page.titles_count} <title> elements",
                message="More than one <title> element",
                severity=Severity.WARNING,
            )


@register
class TitleLength(Rule):
    id = "seo.title-length"
    severity = Severity.WARNING
    message = "Title length outside the recommended range"
    category = "seo"

    def check_page(self, page: Page, ctx: AuditContext) -> Iterable[Issue]:
        if not page.title:
            return
        n, s = len(page.title), ctx.settings
        if n < s.title_min or n > s.title_max:
            yield self.issue(page.url, f"{n} characters (recommended {s.title_min}-{s.title_max})")


@register
class DescriptionMissing(Rule):
    id = "seo.description-missing"
    severity = Severity.WARNING
    message = "Missing or empty meta description"
    category = "seo"

    def check_page(self, page: Page, ctx: AuditContext) -> Iterable[Issue]:
        if not page.meta_description:
            yield self.issue(page.url)


@register
class DescriptionLength(Rule):
    id = "seo.description-length"
    severity = Severity.INFO
    message = "Meta description length outside the recommended range"
    category = "seo"

    def check_page(self, page: Page, ctx: AuditContext) -> Iterable[Issue]:
        if not page.meta_description:
            return
        n, s = len(page.meta_description), ctx.settings
        if n < s.description_min or n > s.description_max:
            yield self.issue(
                page.url, f"{n} characters (recommended {s.description_min}-{s.description_max})"
            )


def _duplicates(pages: Iterable[Page], key: Callable[[Page], str | None]) -> dict[str, list[str]]:
    groups: dict[str, list[str]] = defaultdict(list)
    for page in pages:
        value = key(page)
        if value:
            groups[value.strip().lower()].append(page.url)
    return {value: urls for value, urls in groups.items() if len(urls) > 1}


@register
class TitleDuplicate(Rule):
    id = "seo.title-duplicate"
    severity = Severity.WARNING
    message = "Title is shared with other pages"
    category = "seo"

    def check_site(self, ctx: AuditContext) -> Iterable[Issue]:
        for title, urls in _duplicates(ctx.crawl.pages, lambda p: p.title).items():
            for url in urls:
                others = ", ".join(u for u in urls if u != url)
                yield self.issue(url, f'"{title}" also on {others}')


@register
class DescriptionDuplicate(Rule):
    id = "seo.description-duplicate"
    severity = Severity.WARNING
    message = "Meta description is shared with other pages"
    category = "seo"

    def check_site(self, ctx: AuditContext) -> Iterable[Issue]:
        for _desc, urls in _duplicates(ctx.crawl.pages, lambda p: p.meta_description).items():
            for url in urls:
                yield self.issue(url, "also on " + ", ".join(u for u in urls if u != url))


@register
class H1Missing(Rule):
    id = "seo.h1-missing"
    severity = Severity.WARNING
    message = "Page has no <h1>"
    category = "seo"

    def check_page(self, page: Page, ctx: AuditContext) -> Iterable[Issue]:
        if not any(h.strip() for h in page.h1s):
            yield self.issue(page.url)


@register
class H1Multiple(Rule):
    id = "seo.h1-multiple"
    severity = Severity.WARNING
    message = "Page has more than one <h1>"
    category = "seo"

    def check_page(self, page: Page, ctx: AuditContext) -> Iterable[Issue]:
        if len(page.h1s) > 1:
            yield self.issue(page.url, f"{len(page.h1s)} h1s: " + " | ".join(page.h1s))


@register
class ImageAltMissing(Rule):
    id = "seo.img-alt-missing"
    severity = Severity.WARNING
    message = "Images without alt attribute"
    category = "accessibility"

    def check_page(self, page: Page, ctx: AuditContext) -> Iterable[Issue]:
        # alt="" is valid for decorative images, so only a missing attribute counts.
        missing = [img.get("src") or "(no src)" for img in page.images if img.get("alt") is None]
        if missing:
            shown = ", ".join(str(m) for m in missing[:5])
            more = f" (+{len(missing) - 5} more)" if len(missing) > 5 else ""
            yield self.issue(page.url, f"{len(missing)} image(s): {shown}{more}")


@register
class CanonicalMissing(Rule):
    id = "seo.canonical-missing"
    severity = Severity.WARNING
    message = "Missing rel=canonical"
    category = "seo"

    def check_page(self, page: Page, ctx: AuditContext) -> Iterable[Issue]:
        if not page.canonical:
            yield self.issue(page.url)


@register
class NoIndex(Rule):
    id = "seo.noindex"
    severity = Severity.INFO
    message = "Page is excluded from search (noindex)"
    category = "seo"

    def check_page(self, page: Page, ctx: AuditContext) -> Iterable[Issue]:
        if "noindex" in page.robots_meta.lower():
            yield self.issue(page.url, f'meta robots="{page.robots_meta}"')
