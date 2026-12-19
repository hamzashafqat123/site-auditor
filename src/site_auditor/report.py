"""Reporters: JSON file, standalone HTML file and a rich console summary."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from jinja2 import Environment, PackageLoader, select_autoescape
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table

SEVERITIES = ("error", "warning", "info")
REQUIRED_KEYS = ("schema_version", "target", "score", "summary", "pages", "issues")


class ReportError(ValueError):
    """Raised when a JSON file is not a site-auditor report."""


def write_json(report: dict[str, Any], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def load_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ReportError(f"cannot read report {path}: {exc}") from exc
    if not isinstance(data, dict) or any(k not in data for k in REQUIRED_KEYS):
        raise ReportError(f"{path} is not a site-auditor report (missing keys)")
    return data


def short_url(url: str, target: str) -> str:
    """Show same-site URLs as paths ("/about.html") for display; external URLs stay whole.

    Works on free text too (issue details), replacing every occurrence of the origin.
    """
    origin = urlunsplit((*urlsplit(target)[:2], "", "", ""))
    return url.replace(origin, "") or "/"


def _env() -> Environment:
    env = Environment(
        loader=PackageLoader("site_auditor", "templates"),
        autoescape=select_autoescape(["html", "j2"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["kb"] = lambda n: f"{(n or 0) / 1024:.1f}"
    return env


def render_html(report: dict[str, Any]) -> str:
    by_severity: dict[str, list[dict[str, Any]]] = {s: [] for s in SEVERITIES}
    by_page: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for issue in report["issues"]:
        by_severity.setdefault(issue["severity"], []).append(issue)
        by_page[issue["url"]].append(issue)
    pages = sorted(report["pages"], key=lambda p: (p["score"], p["url"]))
    max_bytes = max((p["html_bytes"] for p in pages), default=1) or 1
    env = _env()
    env.filters["rel"] = lambda u: short_url(u, report["target"])
    template = env.get_template("report.html.j2")
    return template.render(
        r=report,
        by_severity=by_severity,
        by_page=by_page,
        pages=pages,
        max_bytes=max_bytes,
        severities=SEVERITIES,
    )


def write_html(report: dict[str, Any], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_html(report), encoding="utf-8")
    return path


_STYLE = {"error": "bold red", "warning": "yellow", "info": "cyan"}


def print_console(report: dict[str, Any], console: Console | None = None, limit: int = 25) -> None:
    console = console or Console()

    def rel(text: str) -> str:
        return escape(short_url(text, report["target"]))

    s = report["summary"]
    counts = s["issues"]
    console.print(
        Panel.fit(
            f"[bold]{report['target']}[/bold]\n"
            f"Score [bold]{report['score']}[/bold]/100 (grade {report['grade']})  ·  "
            f"{s['pages_crawled']} pages  ·  {s['urls_checked']} URLs checked  ·  "
            f"{s['duration_s']}s\n"
            f"[red]{counts['error']} errors[/red]  [yellow]{counts['warning']} warnings[/yellow]  "
            f"[cyan]{counts['info']} info[/cyan]",
            title="site-auditor",
            border_style="dark_cyan",
        )
    )

    pages = Table(title="Pages", show_lines=False, header_style="bold")
    for col in ("Score", "Status", "URL", "KB", "Imgs", "E/W/I"):
        pages.add_column(col, justify="right" if col in {"Score", "KB", "Imgs"} else "left")
    for p in sorted(report["pages"], key=lambda p: p["score"]):
        c = p["issue_counts"]
        pages.add_row(
            str(p["score"]),
            str(p["status"]),
            rel(p["url"]),
            f"{p['html_bytes'] / 1024:.1f}",
            str(p["image_count"]),
            f"{c['error']}/{c['warning']}/{c['info']}",
        )
    console.print(pages)

    issues = Table(title=f"Issues (first {limit})", header_style="bold")
    issues.add_column("Severity")
    issues.add_column("Rule")
    issues.add_column("Page", overflow="fold")
    issues.add_column("Detail", overflow="fold")
    for i in report["issues"][:limit]:
        issues.add_row(
            f"[{_STYLE[i['severity']]}]{i['severity']}[/]",
            i["rule_id"],
            rel(i["url"]),
            rel(i["detail"] or i["message"]),
        )
    if report["issues"]:
        console.print(issues)
    if len(report["issues"]) > limit:
        console.print(f"... and {len(report['issues']) - limit} more in the JSON/HTML report.")
