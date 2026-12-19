"""Page weight and transport security."""

from __future__ import annotations

from collections.abc import Iterable

from ..models import Issue, Page, Severity
from .base import AuditContext, Rule, register


@register
class HtmlSize(Rule):
    id = "weight.html-size"
    severity = Severity.WARNING
    message = "HTML document is heavy"
    category = "performance"

    def check_page(self, page: Page, ctx: AuditContext) -> Iterable[Issue]:
        kb = page.html_bytes / 1024
        if kb > ctx.settings.max_html_kb:
            yield self.issue(page.url, f"{kb:.1f} KB (limit {ctx.settings.max_html_kb} KB)")


@register
class ImageCount(Rule):
    id = "weight.image-count"
    severity = Severity.WARNING
    message = "Page loads many images"
    category = "performance"

    def check_page(self, page: Page, ctx: AuditContext) -> Iterable[Issue]:
        count = len(page.images)
        if count > ctx.settings.max_images:
            yield self.issue(page.url, f"{count} images (limit {ctx.settings.max_images})")


@register
class MixedContent(Rule):
    id = "security.mixed-content"
    severity = Severity.ERROR
    message = "HTTPS page loads resources over plain HTTP"
    category = "security"

    def check_page(self, page: Page, ctx: AuditContext) -> Iterable[Issue]:
        if not page.is_https:
            return
        insecure = sorted({r for r in page.resources if r.lower().startswith("http://")})
        if insecure:
            yield self.issue(page.url, f"{len(insecure)} resource(s): " + ", ".join(insecure[:5]))
