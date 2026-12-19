"""URL helpers: normalisation (used as the dedupe key) and scope checks."""

from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

DEFAULT_PORTS = {"http": 80, "https": 443}
CRAWLABLE_SCHEMES = {"http", "https"}


def normalize_url(url: str, base: str | None = None) -> str:
    """Return a canonical form of ``url`` suitable as a dedupe key.

    - resolves relative URLs against ``base``
    - lower-cases scheme and host, drops default ports and userinfo
    - removes the fragment
    - sorts query parameters (keeping blank values)
    - strips a trailing slash from non-root paths, and an empty path becomes "/"
    """
    if base is not None:
        url = urljoin(base, url)
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    port = parts.port
    netloc = host
    if port is not None and DEFAULT_PORTS.get(scheme) != port:
        netloc = f"{host}:{port}"

    path = parts.path or "/"
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/") or "/"

    query = urlencode(sorted(parse_qsl(parts.query, keep_blank_values=True)))
    return urlunsplit((scheme, netloc, path, query, ""))


def strip_fragment(url: str) -> str:
    """Drop only the fragment; this is the URL that actually gets requested."""
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path or "/", parts.query, ""))


def is_crawlable(url: str) -> bool:
    return urlsplit(url).scheme.lower() in CRAWLABLE_SCHEMES


def site_key(url: str) -> str:
    """Host (+ non-default port) used to decide whether a link is internal."""
    return urlsplit(normalize_url(url)).netloc


def is_same_site(url: str, root: str) -> bool:
    return site_key(url) == site_key(root)
