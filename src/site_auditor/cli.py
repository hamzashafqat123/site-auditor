"""Command-line interface (Typer)."""

from __future__ import annotations

import asyncio
import time
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any

import typer
from rich.console import Console
from rich.table import Table

from . import USER_AGENT, __version__
from .auditor import audit
from .crawler import CrawlConfig
from .demo import DEMO_PORT, demo_site_path, serve_directory
from .report import ReportError, load_json, print_console, write_html, write_json
from .rules import RuleSettings, load_rules
from .urls import is_crawlable

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="A fast async website auditor: broken links, SEO tags, structured data and page weight.",
)
console = Console()


class FailOn(StrEnum):
    error = "error"
    warning = "warning"
    never = "never"


def _version(value: bool) -> None:
    if value:
        console.print(f"site-auditor {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool, typer.Option("--version", callback=_version, is_eager=True, help="Show version.")
    ] = False,
) -> None:
    """site-auditor command line."""


def _split(values: list[str] | None) -> set[str] | None:
    if not values:
        return None
    return {v.strip() for item in values for v in item.split(",") if v.strip()}


def _write_outputs(report: dict[str, Any], json_out: Path | None, html_out: Path | None) -> None:
    if json_out:
        write_json(report, json_out)
        console.print(f"JSON report: [bold]{json_out}[/bold]")
    if html_out:
        write_html(report, html_out)
        console.print(f"HTML report: [bold]{html_out}[/bold]")


def _exit_code(report: dict[str, Any], fail_on: FailOn) -> int:
    counts = report["summary"]["issues"]
    if fail_on is FailOn.error and counts["error"]:
        return 1
    if fail_on is FailOn.warning and (counts["error"] or counts["warning"]):
        return 1
    return 0


@app.command("audit")
def audit_cmd(
    url: Annotated[str, typer.Argument(help="Start URL, e.g. https://example.com/")],
    max_pages: Annotated[
        int, typer.Option(min=1, max=10_000, envvar="SITE_AUDITOR_MAX_PAGES", help="Max pages.")
    ] = 50,
    max_depth: Annotated[
        int, typer.Option(min=0, max=50, envvar="SITE_AUDITOR_MAX_DEPTH", help="Max link depth.")
    ] = 3,
    concurrency: Annotated[
        int,
        typer.Option(min=1, max=64, envvar="SITE_AUDITOR_CONCURRENCY", help="Parallel requests."),
    ] = 8,
    timeout: Annotated[
        float,
        typer.Option(min=0.5, max=120, envvar="SITE_AUDITOR_TIMEOUT", help="Seconds per request."),
    ] = 10.0,
    external: Annotated[bool, typer.Option(help="Check external links.")] = True,
    robots: Annotated[bool, typer.Option(help="Respect robots.txt.")] = True,
    user_agent: Annotated[
        str, typer.Option(envvar="SITE_AUDITOR_USER_AGENT", help="User-Agent header.")
    ] = USER_AGENT,
    select: Annotated[
        list[str] | None, typer.Option(help="Only these rule ids/prefixes (comma list).")
    ] = None,
    ignore: Annotated[
        list[str] | None, typer.Option(help="Skip these rule ids/prefixes (comma list).")
    ] = None,
    json_out: Annotated[Path | None, typer.Option("--json", help="Write JSON report.")] = None,
    html_out: Annotated[Path | None, typer.Option("--html", help="Write HTML report.")] = None,
    fail_on: Annotated[FailOn, typer.Option(help="Exit 1 if issues at this level.")] = FailOn.never,
    quiet: Annotated[bool, typer.Option("--quiet", "-q", help="No console summary.")] = False,
) -> None:
    """Crawl URL and report problems."""
    if not is_crawlable(url):
        raise typer.BadParameter("URL must start with http:// or https://", param_hint="URL")
    config = CrawlConfig(
        max_pages=max_pages,
        max_depth=max_depth,
        concurrency=concurrency,
        timeout=timeout,
        check_external=external,
        respect_robots=robots,
        user_agent=user_agent,
    )
    rules = load_rules(select=_split(select), ignore=_split(ignore))
    with console.status(f"Auditing {url} ..."):
        report = asyncio.run(audit(url, config=config, rules=rules))
    if not quiet:
        print_console(report, console)
    _write_outputs(report, json_out, html_out)
    raise typer.Exit(_exit_code(report, fail_on))


@app.command("demo")
def demo_cmd(
    out: Annotated[Path, typer.Option(help="Folder for report.json and report.html.")] = Path(
        "examples"
    ),
    port: Annotated[
        int, typer.Option(min=1, max=65535, help="Port for the demo site.")
    ] = DEMO_PORT,
    serve: Annotated[
        bool, typer.Option(help="Keep serving afterwards; the report is at /report.html.")
    ] = False,
    host: Annotated[str, typer.Option(help="Bind address (0.0.0.0 inside Docker).")] = "127.0.0.1",
) -> None:
    """Serve the bundled demo site on localhost, audit it and write the reports (offline)."""
    json_path, html_path = out / "report.json", (out / "report.html").resolve()
    with (
        demo_site_path() as site,
        serve_directory(site, port, host=host, report_html=html_path) as base,
    ):
        console.print(f"Demo site running at [bold]{base}[/bold]")
        config = CrawlConfig(max_pages=50, max_depth=4, concurrency=8, timeout=5.0)
        report = asyncio.run(audit(base, config=config, settings=RuleSettings()))
        print_console(report, console)
        _write_outputs(report, json_path, out / "report.html")
        if serve:
            _wait_forever(f"Serving the report at [bold]{base}report.html[/bold] (Ctrl+C to stop)")


def _wait_forever(message: str) -> None:
    console.print(message)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        console.print("Stopped.")


@app.command("serve-report")
def serve_report_cmd(
    report: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="report.json")],
    port: Annotated[int, typer.Option(min=1, max=65535)] = DEMO_PORT,
    host: Annotated[str, typer.Option()] = "127.0.0.1",
) -> None:
    """Render a JSON report to HTML and serve it at http://HOST:PORT/report.html."""
    try:
        data = load_json(report)
    except ReportError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(2) from exc
    html_path = report.with_suffix(".html").resolve()
    write_html(data, html_path)
    with serve_directory(html_path.parent, port, host=host, report_html=html_path) as base:
        _wait_forever(f"Report at [bold]{base}report.html[/bold] (Ctrl+C to stop)")


@app.command("render")
def render_cmd(
    report: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="report.json")],
    out: Annotated[Path | None, typer.Option("--out", "-o", help="HTML file to write.")] = None,
) -> None:
    """Turn a JSON report into the standalone HTML report."""
    try:
        data = load_json(report)
    except ReportError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(2) from exc
    target = out or report.with_suffix(".html")
    write_html(data, target)
    console.print(f"HTML report: [bold]{target}[/bold]")


@app.command("rules")
def rules_cmd() -> None:
    """List the available rules."""
    table = Table(header_style="bold")
    for col in ("Rule id", "Severity", "Category", "Message"):
        table.add_column(col)
    for rule in load_rules():
        table.add_row(rule.id, rule.severity.value, rule.category, rule.message)
    console.print(table)
