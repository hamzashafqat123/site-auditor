"""Async same-domain crawler plus link checker.

The crawler is a breadth-first worker pool over an ``asyncio.Queue``:

* every URL is deduplicated by its normalised form (see :mod:`site_auditor.urls`)
* ``max_pages`` caps how many internal URLs are fetched, ``max_depth`` how far from the start
* one semaphore bounds concurrent requests (crawl and link checks share it)
* robots.txt is read once and checked before every internal fetch

After the crawl, every link target that was not fetched as a page is checked
with a HEAD request (falling back to GET when HEAD is not supported).
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

import httpx

from . import USER_AGENT
from .models import CrawlResult, FetchResult
from .parser import parse_page
from .robots import RobotsPolicy, load_robots
from .urls import is_same_site, normalize_url, strip_fragment


@dataclass(slots=True)
class CrawlConfig:
    max_pages: int = 50
    max_depth: int = 3
    concurrency: int = 8
    timeout: float = 10.0
    user_agent: str = USER_AGENT
    respect_robots: bool = True
    check_external: bool = True
    max_link_checks: int = 500
    max_redirects: int = 10
    max_body_bytes: int = 5_000_000

    def __post_init__(self) -> None:
        if self.max_pages < 1:
            raise ValueError("max_pages must be >= 1")
        if self.max_depth < 0:
            raise ValueError("max_depth must be >= 0")
        if self.concurrency < 1:
            raise ValueError("concurrency must be >= 1")
        if self.timeout <= 0:
            raise ValueError("timeout must be > 0")


class Crawler:
    def __init__(
        self,
        config: CrawlConfig | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.config = config or CrawlConfig()
        self._transport = transport
        self._semaphore = asyncio.Semaphore(self.config.concurrency)

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=self._transport,
            headers={"User-Agent": self.config.user_agent, "Accept": "text/html,*/*;q=0.8"},
            timeout=httpx.Timeout(self.config.timeout),
            follow_redirects=True,
            max_redirects=self.config.max_redirects,
        )

    async def fetch(self, client: httpx.AsyncClient, url: str, method: str = "GET") -> FetchResult:
        started = time.perf_counter()
        async with self._semaphore:
            try:
                response = await client.request(method, url)
            except httpx.TimeoutException:
                return FetchResult(url, url, None, error="timeout", elapsed_ms=_ms(started))
            except httpx.TooManyRedirects:
                return FetchResult(
                    url, url, None, error="too many redirects", elapsed_ms=_ms(started)
                )
            except httpx.HTTPError as exc:
                return FetchResult(
                    url,
                    url,
                    None,
                    error=f"connection error: {type(exc).__name__}",
                    elapsed_ms=_ms(started),
                )
        return FetchResult(
            url=url,
            final_url=str(response.url),
            status=response.status_code,
            redirects=[str(r.url) for r in response.history],
            content_type=response.headers.get("content-type", ""),
            body=response.content[: self.config.max_body_bytes] if method == "GET" else b"",
            elapsed_ms=_ms(started),
        )

    async def check_link(self, client: httpx.AsyncClient, url: str) -> FetchResult:
        result = await self.fetch(client, url, method="HEAD")
        # Many servers reject or mishandle HEAD; confirm with GET before reporting.
        if result.error is not None or (result.status is not None and result.status >= 400):
            get_result = await self.fetch(client, url, method="GET")
            get_result.body = b""
            return get_result
        return result

    async def crawl(self, start_url: str) -> CrawlResult:
        started = time.perf_counter()
        async with self._client() as client:
            result = await self._crawl(client, strip_fragment(start_url))
        result.duration_s = round(time.perf_counter() - started, 3)
        return result

    async def _crawl(self, client: httpx.AsyncClient, start_url: str) -> CrawlResult:
        cfg = self.config
        root = start_url
        robots = (
            await load_robots(client, root, cfg.user_agent)
            if cfg.respect_robots
            else RobotsPolicy.allow_all(cfg.user_agent)
        )
        result = CrawlResult(root=root)
        seen: set[str] = {normalize_url(start_url)}  # queued or deliberately skipped
        parsed: set[str] = set()  # final URLs already parsed as pages
        queue: asyncio.Queue[tuple[str, int]] = asyncio.Queue()
        scheduled = 0

        if robots.can_fetch(start_url):
            queue.put_nowait((start_url, 0))
            scheduled = 1
        else:
            result.blocked_by_robots.append(start_url)

        async def worker() -> None:
            nonlocal scheduled, root
            while True:
                url, depth = await queue.get()
                try:
                    fetched = await self.fetch(client, url)
                    result.link_checks[normalize_url(url)] = fetched
                    if not fetched.ok:
                        continue
                    if not fetched.is_html:
                        result.skipped_non_html.append(url)
                        continue
                    if depth == 0 and fetched.redirects:
                        # e.g. http -> https or apex -> www: the landing host is the site.
                        root = result.root = fetched.final_url
                    if not is_same_site(fetched.final_url, root):
                        continue  # redirected off-site: record status, do not parse
                    final_key = normalize_url(fetched.final_url)
                    if final_key in parsed:
                        continue  # a redirect landed on a page we already have
                    parsed.add(final_key)
                    seen.add(final_key)
                    page = parse_page(fetched, depth)
                    page.url = fetched.final_url
                    result.pages.append(page)
                    for link in page.links:
                        key = normalize_url(link.url)
                        result.link_sources.setdefault(key, [])
                        if page.url not in result.link_sources[key]:
                            result.link_sources[key].append(page.url)
                        if key in seen or not is_same_site(link.url, root):
                            continue
                        if depth + 1 > cfg.max_depth or scheduled >= cfg.max_pages:
                            continue  # left for the link checker
                        seen.add(key)
                        if not robots.can_fetch(link.url):
                            result.blocked_by_robots.append(link.url)
                            continue
                        scheduled += 1
                        queue.put_nowait((link.url, depth + 1))
                finally:
                    queue.task_done()

        workers = [asyncio.create_task(worker()) for _ in range(cfg.concurrency)]
        try:
            await queue.join()
        finally:
            for task in workers:
                task.cancel()
            await asyncio.gather(*workers, return_exceptions=True)

        result.pages.sort(key=lambda p: (p.depth, p.url))
        await self._check_links(client, result, robots)
        return result

    async def _check_links(
        self, client: httpx.AsyncClient, result: CrawlResult, robots: RobotsPolicy
    ) -> None:
        targets: dict[str, str] = {}
        for page in result.pages:
            for link in page.links:
                key = normalize_url(link.url)
                if key in result.link_checks or key in targets:
                    continue
                internal = is_same_site(link.url, result.root)
                if internal and not robots.can_fetch(link.url):
                    continue
                if not internal and not self.config.check_external:
                    continue
                targets[key] = link.url
        limited = list(targets.items())[: self.config.max_link_checks]
        checks = await asyncio.gather(*(self.check_link(client, url) for _, url in limited))
        for (key, _), check in zip(limited, checks, strict=True):
            result.link_checks[key] = check


def _ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 1)
