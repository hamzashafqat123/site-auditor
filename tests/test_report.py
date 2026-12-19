"""End-to-end audit on a mocked site, then the JSON and HTML reporters."""

from __future__ import annotations

import json
from io import StringIO
from pathlib import Path
from typing import Any

import pytest
from rich.console import Console

from conftest import html
from site_auditor.auditor import audit, grade, page_score
from site_auditor.models import Issue, Severity
from site_auditor.report import (
    ReportError,
    load_json,
    print_console,
    render_html,
    short_url,
    write_html,
    write_json,
)

R = "https://shop.example/"
LD = '<script type="application/ld+json">{"@type":"Organization","name":"Shop"}</script>'


@pytest.fixture
async def report(fake_site) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    site = fake_site(
        {
            R + "robots.txt": (404, ""),
            R: (
                200,
                html(head=LD, body='<a href="/a">a</a><a href="/missing">m</a><img src="/x.png">'),
            ),
            R + "a": (200, html(head='<script type="application/ld+json">{bad</script>')),
        }
    )
    return await audit(R, transport=site.transport)


def test_json_report_shape(report: dict[str, Any], tmp_path: Path) -> None:
    path = write_json(report, tmp_path / "out" / "report.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert {
        "schema_version",
        "tool",
        "generated_at",
        "target",
        "score",
        "grade",
        "config",
        "summary",
        "structured_data",
        "pages",
        "issues",
        "rules",
    } <= data.keys()
    assert data["target"] == R and 0 <= data["score"] <= 100
    assert set(data["summary"]["issues"]) == {"error", "warning", "info"}
    page = data["pages"][0]
    assert {
        "url",
        "status",
        "depth",
        "title",
        "html_bytes",
        "image_count",
        "schema_types",
        "score",
        "issue_counts",
    } <= page.keys()
    issue = data["issues"][0]
    assert set(issue) == {"rule_id", "severity", "message", "url", "detail"}
    assert data["structured_data"]["types"] == {"Organization": 1}
    rule_ids = {i["rule_id"] for i in data["issues"]}
    assert {"links.broken-internal", "schema.jsonld-invalid", "seo.img-alt-missing"} <= rule_ids
    assert load_json(path)["score"] == data["score"]


def test_summary_counts_match_issues(report: dict[str, Any]) -> None:
    counts = report["summary"]["issues"]
    assert sum(counts.values()) == len(report["issues"])
    assert report["summary"]["pages_crawled"] == 2
    assert report["summary"]["broken_urls"] == 1


def test_html_report_contains_key_sections(report: dict[str, Any], tmp_path: Path) -> None:
    path = write_html(report, tmp_path / "report.html")
    page = path.read_text(encoding="utf-8")
    assert page.startswith("<!DOCTYPE html>")
    for marker in (
        'id="by-severity"',
        'id="by-page"',
        'id="structured-data"',
        'id="page-weight"',
        "Instrument Serif",
        "Inter Tight",
        "#f1eee8",
        "links.broken-internal",
        "Organization",
        f"Score {report['score']} out of 100",
    ):
        assert marker in page, marker


def test_html_escapes_page_content() -> None:
    data = {
        "target": R,
        "score": 50,
        "grade": "F",
        "generated_at": "now",
        "schema_version": 1,
        "tool": {"version": "x"},
        "rules": [],
        "structured_data": {"types": {}},
        "config": {
            "max_pages": 1,
            "max_depth": 1,
            "concurrency": 1,
            "check_external": True,
            "user_agent": "ua",
        },
        "summary": {
            "pages_crawled": 0,
            "urls_checked": 0,
            "broken_urls": 0,
            "duration_s": 0,
            "issues": {"error": 1, "warning": 0, "info": 0},
            "total_html_bytes": 0,
            "total_images": 0,
            "blocked_by_robots": [],
        },
        "pages": [],
        "issues": [
            {
                "rule_id": "x",
                "severity": "error",
                "message": "m",
                "url": R,
                "detail": "<script>alert(1)</script>",
            }
        ],
    }
    out = render_html(data)
    assert "<script>alert(1)</script>" not in out and "&lt;script&gt;" in out


def test_console_summary(report: dict[str, Any]) -> None:
    buffer = StringIO()
    print_console(report, Console(file=buffer, width=140, color_system=None))
    text = buffer.getvalue()
    assert "site-auditor" in text and f"Score {report['score']}/100" in text
    assert "links.broken-internal" in text


def test_load_json_rejects_other_files(tmp_path: Path) -> None:
    bad = tmp_path / "x.json"
    bad.write_text('{"hello": 1}', encoding="utf-8")
    with pytest.raises(ReportError):
        load_json(bad)
    with pytest.raises(ReportError):
        load_json(tmp_path / "missing.json")


def test_score_and_grade() -> None:
    issues = [
        Issue("r", Severity.ERROR, "m", "u"),
        Issue("r", Severity.WARNING, "m", "u"),
        Issue("r", Severity.INFO, "m", "u"),
    ]
    assert page_score(issues) == 85
    assert page_score(issues * 20) == 0
    assert [grade(s) for s in (95, 85, 75, 65, 10)] == ["A", "B", "C", "D", "F"]


def test_short_url() -> None:
    assert short_url("https://shop.example/a?b=1", R) == "/a?b=1"
    assert short_url("https://shop.example", R) == "/"
    assert short_url("https://other.example/x", R) == "https://other.example/x"
