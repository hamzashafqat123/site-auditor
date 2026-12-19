"""The bundled demo site, served on a free loopback port (no internet needed)."""

from __future__ import annotations

from collections import Counter

import httpx

from site_auditor.auditor import audit
from site_auditor.crawler import CrawlConfig
from site_auditor.demo import demo_site_path, serve_directory


async def test_demo_site_shows_every_deliberate_problem() -> None:
    with demo_site_path() as site, serve_directory(site, port=0) as base:
        report = await audit(base, config=CrawlConfig(timeout=5, check_external=False))

    rules = Counter(i["rule_id"] for i in report["issues"])
    for expected in (
        "links.broken-internal",
        "links.redirect-chain",
        "seo.title-duplicate",
        "seo.description-missing",
        "seo.h1-multiple",
        "seo.h1-missing",
        "seo.img-alt-missing",
        "seo.title-length",
        "seo.canonical-missing",
        "seo.noindex",
        "schema.jsonld-invalid",
        "weight.image-count",
    ):
        assert rules[expected] >= 1, expected
    assert rules["links.broken-internal"] == 2  # 404 product + 500 form
    assert any(u.endswith("/private/staff.html") for u in report["summary"]["blocked_by_robots"])
    urls = [p["url"] for p in report["pages"]]
    assert len(urls) == len(set(urls)) == 7  # about.html#team and query variants deduped
    assert {"Organization", "WebSite", "Product"} <= set(report["structured_data"]["types"])


def test_demo_server_scripted_routes(tmp_path) -> None:  # type: ignore[no-untyped-def]
    report_html = tmp_path / "report.html"
    report_html.write_text("<!DOCTYPE html><p>report</p>", encoding="utf-8")
    with (
        demo_site_path() as site,
        serve_directory(site, port=0, report_html=report_html) as base,
        httpx.Client(base_url=base) as client,
    ):
        assert client.get("/old-page").status_code == 301
        assert client.get("/api/contact-form").status_code == 500
        assert client.get("/robots.txt").text.startswith("User-agent")
        assert "report" in client.get("/report.html").text
