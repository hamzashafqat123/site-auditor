"""CLI via Typer's test runner. Network is replaced by a mock transport."""

from __future__ import annotations

import json
import socket
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from conftest import html
from site_auditor import __version__, cli
from site_auditor import auditor as auditor_module

runner = CliRunner()
R = "https://cli.example/"


@pytest.fixture
def mocked_audit(monkeypatch: pytest.MonkeyPatch, fake_site) -> None:  # type: ignore[no-untyped-def]
    site = fake_site(
        {
            R + "robots.txt": (404, ""),
            R: (200, html(body='<a href="/gone">gone</a>')),
        }
    )
    real = auditor_module.audit

    async def fake_audit(url: str, **kwargs: Any) -> dict[str, Any]:
        return await real(url, transport=site.transport, **kwargs)

    monkeypatch.setattr(cli, "audit", fake_audit)


def test_version() -> None:
    result = runner.invoke(cli.app, ["--version"])
    assert result.exit_code == 0 and __version__ in result.output


def test_rules_lists_every_rule() -> None:
    result = runner.invoke(cli.app, ["rules"], env={"COLUMNS": "200"})
    assert result.exit_code == 0
    for rule_id in ("links.broken-internal", "seo.title-missing", "security.mixed-content"):
        assert rule_id in result.output


def test_audit_writes_reports(mocked_audit: None, tmp_path: Path) -> None:
    json_out, html_out = tmp_path / "r.json", tmp_path / "r.html"
    result = runner.invoke(
        cli.app,
        ["audit", R, "--json", str(json_out), "--html", str(html_out), "--max-pages", "5"],
        env={"COLUMNS": "200"},
    )
    assert result.exit_code == 0, result.output
    data = json.loads(json_out.read_text(encoding="utf-8"))
    assert data["config"]["max_pages"] == 5
    assert any(i["rule_id"] == "links.broken-internal" for i in data["issues"])
    assert 'id="by-severity"' in html_out.read_text(encoding="utf-8")


def test_fail_on_error_sets_exit_code(mocked_audit: None) -> None:
    result = runner.invoke(cli.app, ["audit", R, "--fail-on", "error", "-q"])
    assert result.exit_code == 1


def test_select_limits_rules(mocked_audit: None, tmp_path: Path) -> None:
    out = tmp_path / "r.json"
    result = runner.invoke(cli.app, ["audit", R, "--select", "seo.title", "-q", "--json", str(out)])
    assert result.exit_code == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert {r["id"] for r in data["rules"]} == {
        "seo.title-duplicate",
        "seo.title-length",
        "seo.title-missing",
    }


def test_env_var_defaults(mocked_audit: None, tmp_path: Path) -> None:
    out = tmp_path / "r.json"
    result = runner.invoke(
        cli.app, ["audit", R, "-q", "--json", str(out)], env={"SITE_AUDITOR_MAX_PAGES": "7"}
    )
    assert result.exit_code == 0
    assert json.loads(out.read_text(encoding="utf-8"))["config"]["max_pages"] == 7


def test_rejects_non_http_url() -> None:
    result = runner.invoke(cli.app, ["audit", "ftp://example.com"])
    assert result.exit_code == 2


def test_invalid_option_values_are_rejected() -> None:
    result = runner.invoke(cli.app, ["audit", R, "--max-pages", "0"])
    assert result.exit_code == 2


def test_render_command(tmp_path: Path, mocked_audit: None) -> None:
    json_out = tmp_path / "r.json"
    runner.invoke(cli.app, ["audit", R, "-q", "--json", str(json_out)])
    result = runner.invoke(cli.app, ["render", str(json_out), "-o", str(tmp_path / "x.html")])
    assert result.exit_code == 0
    assert (tmp_path / "x.html").read_text(encoding="utf-8").startswith("<!DOCTYPE html>")


def test_demo_command_writes_both_reports(tmp_path: Path) -> None:
    with socket.socket() as s:  # pick a free loopback port
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    result = runner.invoke(
        cli.app, ["demo", "--out", str(tmp_path), "--port", str(port)], env={"COLUMNS": "200"}
    )
    assert result.exit_code == 0, result.output
    data = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    assert data["summary"]["pages_crawled"] == 7
    assert (tmp_path / "report.html").read_text(encoding="utf-8").startswith("<!DOCTYPE html>")


def test_render_rejects_non_report(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("[]", encoding="utf-8")
    result = runner.invoke(cli.app, ["render", str(bad)])
    assert result.exit_code == 2
