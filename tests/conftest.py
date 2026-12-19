"""Shared helpers: an in-memory fake website served through ``httpx.MockTransport``."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import httpx
import pytest

from site_auditor.models import FetchResult, Page
from site_auditor.parser import parse_page

Route = tuple[int, str] | tuple[int, str, dict[str, str]]


@dataclass
class FakeSite:
    """Maps full URLs to (status, body[, headers]); records every request."""

    routes: dict[str, Route]
    requests: list[httpx.Request] = field(default_factory=list)
    delay_for: set[str] = field(default_factory=set)

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = str(request.url)
        if url in self.delay_for:
            raise httpx.ReadTimeout("simulated timeout", request=request)
        route = self.routes.get(url)
        if route is None:
            return httpx.Response(404, text="not found", headers={"content-type": "text/html"})
        status, body, *rest = route
        headers = {"content-type": "text/html; charset=utf-8", **(rest[0] if rest else {})}
        return httpx.Response(status, text=body, headers=headers)

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)

    def fetched(self, method: str = "GET") -> list[str]:
        return [str(r.url) for r in self.requests if r.method == method]


@pytest.fixture
def fake_site() -> Callable[..., FakeSite]:
    return lambda routes, **kw: FakeSite(routes=routes, **kw)


def html(
    title: str = "A perfectly reasonable page title here", body: str = "", head: str = ""
) -> str:
    return (
        f"<html><head><title>{title}</title>{head}</head><body><h1>Heading</h1>{body}</body></html>"
    )


def make_page(markup: str, url: str = "https://example.com/", depth: int = 0) -> Page:
    fetch = FetchResult(
        url=url, final_url=url, status=200, content_type="text/html", body=markup.encode()
    )
    return parse_page(fetch, depth)
