# site-auditor

A fast async website auditor: broken links, SEO tags, structured data and page weight in one report.

[![CI](https://github.com/hamzashafqat123/site-auditor/actions/workflows/ci.yml/badge.svg)](https://github.com/hamzashafqat123/site-auditor/actions/workflows/ci.yml)

![site-auditor demo page](docs/screenshot.png)
[![License: MIT](https://img.shields.io/badge/license-MIT-0e4f4a.svg)](LICENSE)

Author: Hamza Shafqat · https://hamza-shafqat.pages.dev

## What it does

- Crawls one website (same host only) with asyncio and httpx, within limits you set: max pages, max depth, concurrency and a per-request timeout.
- Checks every link it finds, internal and external, and reports 4xx/5xx answers, timeouts and redirect chains.
- Runs 19 on-page rules: missing or duplicate titles and meta descriptions, length limits, missing or repeated H1, images without alt text, missing canonical, noindex pages, broken JSON-LD, page weight and mixed content.
- Lists the schema.org types each page declares in JSON-LD.
- Writes three outputs from the same data: a console summary, a JSON report for tooling, and a single-file HTML report with a score, issues grouped by severity and by page.

A finished example is in [`examples/report.html`](examples/report.html) and [`examples/report.json`](examples/report.json). Both were made with `site-auditor demo`, which audits a small bundled site with deliberate problems, so it works with no internet connection.

## Why it's interesting

- **A polite crawler.** It reads robots.txt using RFC 9309 rules (the longest match wins, Allow wins ties, `*` and `$` wildcards). The standard library's `urllib.robotparser` uses the first match, so it gets `Allow` exceptions wrong. The crawler also sends an honest User-Agent and puts every request, crawl and link check alike, through one semaphore.
- **Dedupe that matches real URLs.** It normalises URLs before comparing them: lower-case host, no default port, no fragment, sorted query parameters, no trailing slash. It still requests the URL exactly as the page wrote it, because many servers redirect `/blog` to `/blog/`. A redirect that lands on a page already crawled is not parsed a second time.
- **Pluggable rules.** Each rule is a small class with an `id`, `severity` and `message`. It can check one page (`check_page`), the whole crawl (`check_site`, used for duplicates and broken links), or both. Rules register with a decorator. Third-party packages can add rules through the `site_auditor.rules` entry point, and `--select` and `--ignore` pick rules by id or prefix.
- **One source of truth for reports.** The auditor builds a single report dictionary. The JSON report is that dictionary written to a file, and the HTML and console views render from it, so they cannot disagree. `site-auditor render report.json` rebuilds the HTML later.
- **Tests that never touch the internet.** Crawler tests run against an in-memory site through `httpx.MockTransport`, and robots.txt tests use `respx`. The demo test starts the fixture site on a free loopback port.

## Architecture

```mermaid
flowchart LR
    CLI["cli.py<br/>Typer commands"] --> A["auditor.py<br/>audit()"]
    A --> C["crawler.py<br/>async worker pool<br/>+ link checker"]
    C --> RB["robots.py<br/>RFC 9309 policy"]
    C --> U["urls.py<br/>normalise / scope"]
    C --> P["parser.py<br/>HTML -> Page"]
    C -->|CrawlResult| A
    A --> R["rules/*<br/>links · seo · structured · performance"]
    R -->|Issues| A
    A -->|report dict| O["report.py"]
    O --> J["report.json"]
    O --> H["report.html<br/>(Jinja2, single file)"]
    O --> K["rich console summary"]
    D["demo.py<br/>fixture site on :8104"] -.-> CLI
```

The crawler fetches robots.txt once. It then runs N workers over an `asyncio.Queue`. Each worker fetches a URL, parses HTML into a `Page` (BeautifulSoup runs once per page), and queues new same-site links until the page or depth limit is reached. After the crawl, every link target that was not crawled gets a HEAD request, with a GET fallback for servers that reject HEAD. Rules then run over the `CrawlResult`. Their issues are sorted, scored and handed to the reporters.

**Scoring:** each page starts at 100 and loses 10 per error, 4 per warning and 1 per notice, with a floor of 0. The site score is the average of the page scores. Grades: A is 90 or more, B 80, C 70, D 60, and anything lower is F.

## Tech stack

Python 3.11+ · asyncio · httpx · BeautifulSoup · Jinja2 · Typer · Rich · pytest, pytest-asyncio, respx · ruff · mypy (strict) · hatchling · Docker · GitHub Actions

## CLI overview

This is a command-line tool, so there is no HTTP API or OpenAPI document. The commands below are its whole interface. Run `site-auditor <command> --help` for every option.

| Command | Purpose |
|---|---|
| `site-auditor audit URL [--max-pages 50 --max-depth 3 --concurrency 8 --timeout 10] [--json r.json] [--html r.html]` | Crawl a site and report problems |
| `site-auditor audit URL --no-external --no-robots --select seo. --ignore schema.none` | Skip external links or robots.txt, and pick rules by id or prefix |
| `site-auditor audit URL --fail-on error` | Exit with code 1 if any errors are found (for CI pipelines) |
| `site-auditor demo [--out examples] [--port 8104] [--serve]` | Serve the bundled demo site, audit it and write both reports |
| `site-auditor serve-report report.json [--port 8104]` | Render a JSON report and serve it at `/report.html` |
| `site-auditor render report.json [-o report.html]` | Turn a JSON report into the HTML report |
| `site-auditor rules` | List every rule with its id, severity and category |

`audit` also reads `SITE_AUDITOR_MAX_PAGES`, `SITE_AUDITOR_MAX_DEPTH`, `SITE_AUDITOR_CONCURRENCY`, `SITE_AUDITOR_TIMEOUT` and `SITE_AUDITOR_USER_AGENT` from the environment (see `.env.example`). Command-line flags override them.

### Rules

| Id | Severity | Checks |
|---|---|---|
| `links.broken-internal` | error | Internal link returns 4xx/5xx, times out or cannot connect |
| `links.broken-external` | warning | The same, for links to other hosts |
| `links.redirect-chain` | warning / info | Two or more redirect hops; a single redirect on an internal link is a notice |
| `seo.title-missing` | error | No `<title>` or an empty one (more than one title is a warning) |
| `seo.title-length` | warning | Title outside 30-60 characters |
| `seo.title-duplicate` | warning | Same title on several pages |
| `seo.description-missing` | warning | No meta description |
| `seo.description-length` | info | Description outside 70-160 characters |
| `seo.description-duplicate` | warning | Same description on several pages |
| `seo.h1-missing` / `seo.h1-multiple` | warning | No H1, or more than one |
| `seo.img-alt-missing` | warning | `<img>` without an `alt` attribute (`alt=""` counts as decorative and passes) |
| `seo.canonical-missing` | warning | No `rel=canonical` |
| `seo.noindex` | info | `meta robots` contains `noindex` |
| `schema.jsonld-invalid` | error | A JSON-LD block that does not parse (the line and column are reported) |
| `schema.none` | info | Page has no JSON-LD |
| `weight.html-size` | warning | HTML document over 100 KB |
| `weight.image-count` | warning | More than 30 images |
| `security.mixed-content` | error | HTTPS page loads scripts, styles, images or frames over `http://` |

## Run locally

Windows PowerShell, with Python 3.11 or newer installed:

```powershell
cd site-auditor
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"

# Offline demo: serves the fixture site on http://127.0.0.1:8104/, audits it,
# writes examples\report.json and examples\report.html
.\.venv\Scripts\site-auditor.exe demo

# Same, but keep the server running so you can open the report in a browser:
.\.venv\Scripts\site-auditor.exe demo --serve
#   -> http://127.0.0.1:8104/report.html   (Ctrl+C to stop)

# Audit a real site (be polite: only audit sites you own or may crawl)
.\.venv\Scripts\site-auditor.exe audit https://example.com/ --max-pages 30 --json report.json --html report.html
```

If the console shows broken box characters, run `$env:PYTHONIOENCODING="utf-8"` first.

## Run tests

```powershell
.\.venv\Scripts\python.exe -m pytest                 # 78 tests, about 15 s, no internet needed
.\.venv\Scripts\python.exe -m pytest --cov=site_auditor
.\.venv\Scripts\ruff.exe check . ; .\.venv\Scripts\ruff.exe format --check .
.\.venv\Scripts\mypy.exe
```

## Run with Docker

The image holds the CLI only. There is no database or other service, so there is no `docker-compose.yml`.

```bash
docker build -t site-auditor .
docker run --rm -v "$PWD/reports:/reports" site-auditor audit https://example.com/ --json report.json --html report.html
docker run --rm -p 8104:8104 site-auditor demo --serve --host 0.0.0.0 --out /reports
#   -> http://localhost:8104/report.html
```

## Project structure

```
site-auditor/
├─ src/site_auditor/
│  ├─ cli.py            Typer commands: audit, demo, serve-report, render, rules
│  ├─ auditor.py        crawl -> rules -> score -> report dict
│  ├─ crawler.py        async worker pool, limits, dedupe, link checker
│  ├─ robots.py         RFC 9309 robots.txt policy
│  ├─ urls.py           URL normalisation and same-site checks
│  ├─ parser.py         HTML -> Page (title, meta, headings, links, images, JSON-LD)
│  ├─ models.py         dataclasses: FetchResult, Page, Issue, CrawlResult, Severity
│  ├─ report.py         JSON, HTML (Jinja2) and rich console output
│  ├─ demo.py           local fixture server (scripted redirects, 500s, report route)
│  ├─ rules/            base.py (Rule + registry), links, seo, structured, performance
│  ├─ templates/        report.html.j2
│  └─ demo_site/        static fixture site with deliberate problems
├─ tests/               78 tests: urls, rules, crawler, robots, report, cli, demo
├─ examples/            report.json + report.html produced by `site-auditor demo`
├─ .github/workflows/ci.yml
├─ Dockerfile, pyproject.toml, .env.example, LICENSE
```

## What I'd add next

- Honour `Crawl-delay` and add a per-host rate limit, not just a global concurrency cap.
- Read `sitemap.xml` to seed the crawl, and report pages that are in the sitemap but not linked, or linked but missing from the sitemap.
- Check images, scripts and stylesheets for broken URLs and record their real byte sizes, so page weight covers more than the HTML.
- Validate JSON-LD against required schema.org properties for rich results (Product needs `offers`, and so on), not only whether it parses.
- An optional headless-browser mode for sites that render content with JavaScript.

## License

MIT, see [LICENSE](LICENSE). © 2026 Hamza Shafqat
