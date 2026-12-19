"""Crawler behaviour against an in-memory site (httpx.MockTransport, no network)."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from conftest import html
from site_auditor import USER_AGENT
from site_auditor.crawler import CrawlConfig, Crawler

R = "https://example.com/"
ROBOTS_NONE: dict[str, tuple[int, str]] = {R + "robots.txt": (404, "")}


def links(*hrefs: str) -> str:
    return html(body="".join(f'<a href="{h}">{h}</a>' for h in hrefs))


async def crawl(site, **cfg):  # type: ignore[no-untyped-def]
    return await Crawler(CrawlConfig(**cfg), transport=site.transport).crawl(R)


async def test_dedupes_url_variants(fake_site) -> None:  # type: ignore[no-untyped-def]
    site = fake_site(
        {
            **ROBOTS_NONE,
            R: (200, links("/a", "/a/", "/a#x", "a?y=2&x=1", "/a?x=1&y=2", "/A")),
            R + "a": (200, links("/")),
            R + "a?y=2&x=1": (200, links()),
            R + "A": (200, links()),
        }
    )
    result = await crawl(site)
    assert sorted(p.url for p in result.pages) == [R, R + "A", R + "a", R + "a?y=2&x=1"]
    gets = site.fetched("GET")
    assert gets.count(R + "a") == 1 and gets.count(R) == 1


async def test_respects_max_pages(fake_site) -> None:  # type: ignore[no-untyped-def]
    routes = {R + f"p{i}": (200, links()) for i in range(10)}
    site = fake_site({**ROBOTS_NONE, R: (200, links(*[f"/p{i}" for i in range(10)])), **routes})
    result = await crawl(site, max_pages=4, check_external=False)
    assert len(result.pages) == 4
    # the seven internal links beyond the cap are still link-checked (HEAD), not crawled
    assert len(site.fetched("HEAD")) == 7
    assert len(site.fetched("GET")) == 4 + 1  # pages + robots.txt
    assert len(result.link_checks) == 11


async def test_respects_max_depth(fake_site) -> None:  # type: ignore[no-untyped-def]
    site = fake_site(
        {
            **ROBOTS_NONE,
            R: (200, links("/d1")),
            R + "d1": (200, links("/d2")),
            R + "d2": (200, links("/d3")),
            R + "d3": (200, links()),
        }
    )
    result = await crawl(site, max_depth=1)
    assert [(p.url, p.depth) for p in result.pages] == [(R, 0), (R + "d1", 1)]
    assert R + "d2" in result.link_checks  # checked as a link, not parsed as a page


async def test_concurrency_limit_is_respected() -> None:
    in_flight = peak = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal in_flight, peak
        in_flight += 1
        peak = max(peak, in_flight)
        await asyncio.sleep(0.01)
        in_flight -= 1
        if request.url.path == "/":
            return httpx.Response(200, html=links(*[f"/p{i}" for i in range(20)]))
        return httpx.Response(200, html=links())

    transport = httpx.MockTransport(handler)
    result = await Crawler(CrawlConfig(concurrency=3), transport=transport).crawl(R)
    assert len(result.pages) == 21
    assert peak <= 3


async def test_robots_txt_blocks_paths_and_sends_user_agent(fake_site) -> None:  # type: ignore[no-untyped-def]
    site = fake_site(
        {
            R + "robots.txt": (
                200,
                "User-agent: *\nDisallow: /private/\n",
                {"content-type": "text/plain"},
            ),
            R: (200, links("/public", "/private/secret")),
            R + "public": (200, links()),
            R + "private/secret": (200, links()),
        }
    )
    result = await crawl(site)
    assert result.blocked_by_robots == [R + "private/secret"]
    assert R + "private/secret" not in site.fetched("GET") + site.fetched("HEAD")
    assert all(r.headers["user-agent"] == USER_AGENT for r in site.requests)


async def test_robots_can_be_ignored(fake_site) -> None:  # type: ignore[no-untyped-def]
    site = fake_site(
        {
            R + "robots.txt": (200, "User-agent: *\nDisallow: /\n"),
            R: (200, links("/x")),
            R + "x": (200, links()),
        }
    )
    assert (await crawl(site)).pages == []
    result = await Crawler(CrawlConfig(respect_robots=False), transport=site.transport).crawl(R)
    assert len(result.pages) == 2


async def test_redirects_are_recorded_and_not_parsed_twice(fake_site) -> None:  # type: ignore[no-untyped-def]
    site = fake_site(
        {
            **ROBOTS_NONE,
            R: (200, links("/old", "/new")),
            R + "old": (301, "", {"location": "/older"}),
            R + "older": (302, "", {"location": "/new"}),
            R + "new": (200, links()),
        }
    )
    result = await crawl(site)
    assert sorted(p.url for p in result.pages) == [R, R + "new"]
    old = result.link_checks[R + "old"]
    assert old.redirects == [R + "old", R + "older"] and old.final_url == R + "new"


async def test_start_url_redirect_moves_root(fake_site) -> None:  # type: ignore[no-untyped-def]
    www = "https://www.example.com/"
    site = fake_site(
        {
            **ROBOTS_NONE,
            R: (301, "", {"location": www}),
            www: (200, links("/about")),
            www + "about": (200, links()),
        }
    )
    result = await crawl(site)
    assert result.root == www
    assert [p.url for p in result.pages] == [www, www + "about"]


async def test_external_links_checked_with_head_and_get_fallback(fake_site) -> None:  # type: ignore[no-untyped-def]
    site = fake_site(
        {
            **ROBOTS_NONE,
            R: (
                200,
                links(
                    "https://ext.example/ok",
                    "https://ext.example/nohead",
                    "https://ext.example/dead",
                    "https://ext.example/slow",
                ),
            ),
            "https://ext.example/ok": (200, "ok"),
            "https://ext.example/dead": (410, "gone"),
        },
        delay_for={"https://ext.example/slow"},
    )
    original = site.handler

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("/nohead"):
            site.requests.append(request)
            return httpx.Response(405 if request.method == "HEAD" else 200)
        return original(request)

    transport = httpx.MockTransport(handler)
    result = await Crawler(CrawlConfig(), transport=transport).crawl(R)
    checks = result.link_checks
    assert checks["https://ext.example/ok"].status == 200
    assert checks["https://ext.example/nohead"].status == 200  # GET after 405
    assert checks["https://ext.example/dead"].status == 410
    assert checks["https://ext.example/slow"].error == "timeout"
    assert "https://ext.example/ok" not in site.fetched("GET")  # HEAD was enough


async def test_external_links_can_be_skipped(fake_site) -> None:  # type: ignore[no-untyped-def]
    site = fake_site({**ROBOTS_NONE, R: (200, links("https://ext.example/x"))})
    result = await crawl(site, check_external=False)
    assert "https://ext.example/x" not in result.link_checks
    assert not any("ext.example" in u for u in site.fetched("GET") + site.fetched("HEAD"))


async def test_non_html_and_errors(fake_site) -> None:  # type: ignore[no-untyped-def]
    site = fake_site(
        {
            **ROBOTS_NONE,
            R: (200, links("/file.pdf", "/boom")),
            R + "file.pdf": (200, "%PDF", {"content-type": "application/pdf"}),
            R + "boom": (500, "error"),
        }
    )
    result = await crawl(site)
    assert [p.url for p in result.pages] == [R]
    assert result.skipped_non_html == [R + "file.pdf"]
    assert result.link_checks[R + "boom"].status == 500


async def test_timeout_on_page_is_recorded(fake_site) -> None:  # type: ignore[no-untyped-def]
    site = fake_site({**ROBOTS_NONE, R: (200, links("/slow"))}, delay_for={R + "slow"})
    result = await crawl(site)
    assert result.link_checks[R + "slow"].error == "timeout"


def test_config_validation() -> None:
    for bad in ({"max_pages": 0}, {"max_depth": -1}, {"concurrency": 0}, {"timeout": 0}):
        with pytest.raises(ValueError):
            CrawlConfig(**bad)  # type: ignore[arg-type]
