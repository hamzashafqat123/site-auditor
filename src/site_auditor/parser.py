"""Turn an HTML response into a :class:`Page` (parsed once, shared by every rule)."""

from __future__ import annotations

from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .models import FetchResult, Link, Page
from .urls import is_crawlable, strip_fragment


def _attr(tag: object, name: str) -> str | None:
    value = getattr(tag, "get", lambda _n: None)(name)
    if isinstance(value, list):
        return " ".join(value)
    return value if isinstance(value, str) else None


def parse_page(fetch: FetchResult, depth: int) -> Page:
    html = fetch.body.decode("utf-8", errors="replace")
    soup = BeautifulSoup(html, "html.parser")
    base = fetch.final_url
    base_tag = soup.find("base", href=True)
    if base_tag is not None and (href := _attr(base_tag, "href")):
        base = urljoin(base, href)

    page = Page(url=fetch.url, depth=depth, fetch=fetch, html_bytes=len(fetch.body))

    titles = soup.find_all("title")
    page.titles_count = len(titles)
    if titles:
        page.title = titles[0].get_text(strip=True)

    for meta in soup.find_all("meta"):
        name = (_attr(meta, "name") or "").lower()
        if name == "description" and page.meta_description is None:
            page.meta_description = (_attr(meta, "content") or "").strip()
        elif name in {"robots", "googlebot"}:
            page.robots_meta = (page.robots_meta + "," + (_attr(meta, "content") or "")).strip(",")

    page.h1s = [h.get_text(" ", strip=True) for h in soup.find_all("h1")]

    for link in soup.find_all("link"):
        rel = (_attr(link, "rel") or "").lower().split()
        href = _attr(link, "href")
        if not href:
            continue
        if "canonical" in rel and page.canonical is None:
            page.canonical = _join(base, href)
        if "stylesheet" in rel or "preload" in rel or "icon" in rel:
            page.resources.append(_join(base, href))

    for img in soup.find_all("img"):
        src = _attr(img, "src")
        page.images.append({"src": _join(base, src) if src else None, "alt": _attr(img, "alt")})
        if src:
            page.resources.append(_join(base, src))

    for tag_name in ("script", "iframe", "source", "video", "audio"):
        for tag in soup.find_all(tag_name, src=True):
            page.resources.append(_join(base, _attr(tag, "src") or ""))

    for a in soup.find_all("a", href=True):
        href = (_attr(a, "href") or "").strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:", "data:")):
            continue
        absolute = _join(base, href)
        if is_crawlable(absolute):
            page.links.append(Link(url=strip_fragment(absolute), text=a.get_text(" ", strip=True)))

    for script in soup.find_all("script"):
        if (_attr(script, "type") or "").lower().strip() == "application/ld+json":
            page.jsonld_blocks.append(script.string or script.get_text() or "")

    return page


def _join(base: str, href: str) -> str:
    return urljoin(base, href.strip())
