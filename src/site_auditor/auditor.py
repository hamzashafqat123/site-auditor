"""Orchestration: crawl -> run rules -> score -> report dictionary.

The report dictionary is the single source of truth: the JSON file is a dump of it
and the HTML and console reporters render from it, so they can never disagree.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

import httpx

from . import __version__
from .crawler import CrawlConfig, Crawler
from .models import CrawlResult, Issue, Severity
from .rules import AuditContext, Rule, RuleSettings, load_rules
from .rules.structured import parse_jsonld

SCHEMA_VERSION = 1
PENALTY = {Severity.ERROR: 10, Severity.WARNING: 4, Severity.INFO: 1}


def page_score(issues: list[Issue]) -> int:
    return max(0, 100 - sum(PENALTY[i.severity] for i in issues))


def grade(score: int) -> str:
    for threshold, letter in ((90, "A"), (80, "B"), (70, "C"), (60, "D")):
        if score >= threshold:
            return letter
    return "F"


def run_rules(crawl: CrawlResult, rules: list[Rule], settings: RuleSettings) -> list[Issue]:
    ctx = AuditContext(crawl=crawl, settings=settings)
    issues: list[Issue] = []
    for rule in rules:
        for page in crawl.pages:
            issues.extend(rule.check_page(page, ctx))
        issues.extend(rule.check_site(ctx))
    issues.sort(key=lambda i: (i.severity.rank, i.url, i.rule_id, i.detail))
    return issues


def build_report(
    crawl: CrawlResult,
    issues: list[Issue],
    rules: list[Rule],
    config: CrawlConfig,
    settings: RuleSettings,
) -> dict[str, Any]:
    by_page: dict[str, list[Issue]] = {p.url: [] for p in crawl.pages}
    for issue in issues:
        by_page.setdefault(issue.url, []).append(issue)

    type_counts: Counter[str] = Counter()
    pages: list[dict[str, Any]] = []
    for page in crawl.pages:
        types, _errors = parse_jsonld(page)
        type_counts.update(types)
        page_issues = by_page.get(page.url, [])
        counts = Counter(i.severity.value for i in page_issues)
        pages.append(
            {
                "url": page.url,
                "final_url": page.fetch.final_url,
                "status": page.fetch.status,
                "depth": page.depth,
                "title": page.title,
                "meta_description": page.meta_description,
                "html_bytes": page.html_bytes,
                "image_count": len(page.images),
                "link_count": len(page.links),
                "response_ms": page.fetch.elapsed_ms,
                "redirects": page.fetch.redirects,
                "schema_types": types,
                "score": page_score(page_issues),
                "issue_counts": {s.value: counts.get(s.value, 0) for s in Severity},
            }
        )

    totals = Counter(i.severity.value for i in issues)
    score = round(sum(p["score"] for p in pages) / len(pages)) if pages else 0
    broken = sum(1 for c in crawl.link_checks.values() if not c.ok)
    config_dict = asdict(config)
    config_dict.pop("max_body_bytes", None)

    return {
        "schema_version": SCHEMA_VERSION,
        "tool": {"name": "site-auditor", "version": __version__},
        "generated_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "target": crawl.root,
        "score": score,
        "grade": grade(score),
        "config": {**config_dict, "rule_settings": asdict(settings)},
        "summary": {
            "pages_crawled": len(crawl.pages),
            "urls_checked": len(crawl.link_checks),
            "broken_urls": broken,
            "issues": {s.value: totals.get(s.value, 0) for s in Severity},
            "total_html_bytes": sum(p.html_bytes for p in crawl.pages),
            "total_images": sum(len(p.images) for p in crawl.pages),
            "duration_s": crawl.duration_s,
            "blocked_by_robots": sorted(crawl.blocked_by_robots),
            "skipped_non_html": sorted(crawl.skipped_non_html),
        },
        "structured_data": {"types": dict(type_counts.most_common())},
        "pages": pages,
        "issues": [i.to_dict() for i in issues],
        "rules": [
            {"id": r.id, "severity": r.severity.value, "message": r.message, "category": r.category}
            for r in rules
        ],
    }


async def audit(
    url: str,
    config: CrawlConfig | None = None,
    settings: RuleSettings | None = None,
    rules: list[Rule] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Crawl ``url`` and return the full report dictionary."""
    config = config or CrawlConfig()
    settings = settings or RuleSettings()
    rules = rules if rules is not None else load_rules()
    crawl = await Crawler(config, transport=transport).crawl(url)
    issues = run_rules(crawl, rules, settings)
    return build_report(crawl, issues, rules, config, settings)
