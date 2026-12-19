import pytest

from site_auditor.urls import is_crawlable, is_same_site, normalize_url, strip_fragment


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://Example.COM/About/", "https://example.com/About"),
        ("https://example.com", "https://example.com/"),
        ("https://example.com/", "https://example.com/"),
        ("https://example.com/page#section", "https://example.com/page"),
        ("https://example.com/p?b=2&a=1", "https://example.com/p?a=1&b=2"),
        ("https://example.com/p?a=1&b=2#x", "https://example.com/p?a=1&b=2"),
        ("https://example.com/p?flag=&a=1", "https://example.com/p?a=1&flag="),
        ("http://example.com:80/x", "http://example.com/x"),
        ("https://example.com:443/x", "https://example.com/x"),
        ("https://example.com:8443/x", "https://example.com:8443/x"),
        ("HTTPS://user:pw@example.com/x", "https://example.com/x"),
        ("https://example.com/a//", "https://example.com/a"),
    ],
)
def test_normalize_url(raw: str, expected: str) -> None:
    assert normalize_url(raw) == expected


def test_normalize_resolves_relative_against_base() -> None:
    assert normalize_url("../b/?z=1&y=2#top", "https://example.com/a/c/") == (
        "https://example.com/a/b?y=2&z=1"
    )


def test_variants_dedupe_to_one_key() -> None:
    variants = [
        "https://example.com/shop/?b=2&a=1",
        "https://example.com/shop?a=1&b=2#top",
        "https://EXAMPLE.com:443/shop/?a=1&b=2",
    ]
    assert len({normalize_url(v) for v in variants}) == 1


def test_strip_fragment_keeps_trailing_slash_and_query() -> None:
    assert strip_fragment("https://example.com/blog/?q=1#c") == "https://example.com/blog/?q=1"


def test_same_site_and_scheme_checks() -> None:
    assert is_same_site("https://example.com/a", "https://EXAMPLE.com/")
    assert not is_same_site("https://cdn.example.com/a", "https://example.com/")
    assert not is_same_site("http://localhost:8104/", "http://127.0.0.1:8104/")
    assert is_crawlable("https://x.test/") and not is_crawlable("mailto:a@b.c")
