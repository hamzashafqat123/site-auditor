"""Each rule against small HTML fixtures."""

from __future__ import annotations

from conftest import html, make_page
from site_auditor.auditor import run_rules
from site_auditor.models import CrawlResult, FetchResult, Issue, Page, Severity
from site_auditor.rules import AuditContext, RuleSettings, load_rules, registered_rules
from site_auditor.rules.links import BrokenExternalLink, BrokenInternalLink, RedirectChain
from site_auditor.rules.performance import HtmlSize, ImageCount, MixedContent
from site_auditor.rules.seo import (
    CanonicalMissing,
    DescriptionDuplicate,
    DescriptionLength,
    DescriptionMissing,
    H1Missing,
    H1Multiple,
    ImageAltMissing,
    NoIndex,
    TitleDuplicate,
    TitleLength,
    TitleMissing,
)
from site_auditor.rules.structured import JsonLdInvalid, JsonLdMissing, parse_jsonld

ROOT = "https://example.com/"
SETTINGS = RuleSettings()
GOOD_DESC = '<meta name="description" content="' + "A sensible description. " * 4 + '">'


def ctx(*pages: Page, checks: dict[str, FetchResult] | None = None) -> AuditContext:
    crawl = CrawlResult(root=ROOT, pages=list(pages), link_checks=checks or {})
    return AuditContext(crawl=crawl, settings=SETTINGS)


def page_issues(rule: object, markup: str, url: str = ROOT) -> list[Issue]:
    page = make_page(markup, url)
    return list(rule.check_page(page, ctx(page)))  # type: ignore[attr-defined]


# ---- titles and descriptions -------------------------------------------------


def test_title_missing_empty_and_multiple() -> None:
    assert page_issues(TitleMissing(), "<html><head></head><body></body></html>")
    assert page_issues(TitleMissing(), html(title=""))
    multi = page_issues(TitleMissing(), html(head="<title>Second</title>"))
    assert multi[0].severity is Severity.WARNING and "2 <title>" in multi[0].detail
    assert page_issues(TitleMissing(), html()) == []


def test_title_length_bounds() -> None:
    assert page_issues(TitleLength(), html(title="Too short"))[0].detail.startswith("9 characters")
    assert page_issues(TitleLength(), html(title="x" * 61))
    assert page_issues(TitleLength(), html(title="x" * 60)) == []
    assert page_issues(TitleLength(), html(title="")) == []  # covered by title-missing


def test_description_missing_and_length() -> None:
    assert page_issues(DescriptionMissing(), html())
    assert page_issues(DescriptionMissing(), html(head='<meta name="description" content=" ">'))
    assert page_issues(DescriptionMissing(), html(head=GOOD_DESC)) == []
    short = page_issues(DescriptionLength(), html(head='<meta name="description" content="Hi">'))
    assert short and short[0].severity is Severity.INFO
    assert page_issues(DescriptionLength(), html(head=GOOD_DESC)) == []


def test_duplicate_titles_and_descriptions_are_site_level() -> None:
    a = make_page(html(title="Same Title", head=GOOD_DESC), ROOT + "a")
    b = make_page(html(title="same title ", head=GOOD_DESC), ROOT + "b")
    c = make_page(html(title="Unique"), ROOT + "c")
    titles = list(TitleDuplicate().check_site(ctx(a, b, c)))
    assert {i.url for i in titles} == {ROOT + "a", ROOT + "b"}
    assert ROOT + "b" in next(i for i in titles if i.url == ROOT + "a").detail
    descs = list(DescriptionDuplicate().check_site(ctx(a, b, c)))
    assert len(descs) == 2


# ---- headings, images, canonical, robots -------------------------------------


def test_h1_missing_and_multiple() -> None:
    no_h1 = "<html><head><title>t</title></head><body><h2>x</h2></body></html>"
    assert page_issues(H1Missing(), no_h1)
    assert page_issues(H1Missing(), "<html><body><h1> </h1></body></html>")
    assert page_issues(H1Missing(), html()) == []
    two = page_issues(H1Multiple(), html(body="<h1>Second</h1>"))
    assert two and "2 h1s" in two[0].detail
    assert page_issues(H1Multiple(), html()) == []


def test_images_without_alt_but_empty_alt_is_fine() -> None:
    body = '<img src="/a.png"><img src="/b.png" alt=""><img src="/c.png" alt="C">' + (
        '<img src="/x.png">' * 6
    )
    issues = page_issues(ImageAltMissing(), html(body=body))
    assert len(issues) == 1
    assert issues[0].detail.startswith("7 image(s): https://example.com/a.png")
    assert "(+2 more)" in issues[0].detail
    assert page_issues(ImageAltMissing(), html(body='<img src="/b.png" alt="">')) == []


def test_canonical_missing_and_resolved() -> None:
    assert page_issues(CanonicalMissing(), html())
    page = make_page(html(head='<link rel="canonical" href="/about">'), ROOT + "about?x=1")
    assert page.canonical == "https://example.com/about"
    assert list(CanonicalMissing().check_page(page, ctx(page))) == []


def test_noindex_meta() -> None:
    issues = page_issues(NoIndex(), html(head='<meta name="robots" content="NOINDEX, follow">'))
    assert issues and issues[0].severity is Severity.INFO
    assert page_issues(NoIndex(), html(head='<meta name="robots" content="index">')) == []


# ---- structured data ------------------------------------------------------------


def test_jsonld_types_including_graph_and_nested() -> None:
    block = """{"@context":"https://schema.org","@graph":[
        {"@type":"Organization","name":"X"},
        {"@type":["WebSite","CreativeWork"],"publisher":{"@type":"Organization"}},
        {"@type":"Product","offers":{"@type":"Offer"}}]}"""
    page = make_page(html(head=f'<script type="application/ld+json">{block}</script>'))
    types, errors = parse_jsonld(page)
    assert types == ["Organization", "WebSite", "CreativeWork", "Product", "Offer"]
    assert errors == []


def test_jsonld_invalid_reports_parse_error_per_block() -> None:
    head = (
        '<script type="application/ld+json">{"@type": "Thing"}</script>'
        '<script type="application/ld+json">{"@type": "Thing",}</script>'
    )
    issues = page_issues(JsonLdInvalid(), html(head=head))
    assert len(issues) == 1 and issues[0].detail.startswith("block 2:")
    assert issues[0].severity is Severity.ERROR


def test_jsonld_missing_is_info() -> None:
    assert page_issues(JsonLdMissing(), html())[0].severity is Severity.INFO
    with_ld = html(head='<script type="application/ld+json">{}</script>')
    assert page_issues(JsonLdMissing(), with_ld) == []


# ---- weight and security -------------------------------------------------------


def test_html_size_and_image_count() -> None:
    big = html(body="<p>" + "x" * 110 * 1024 + "</p>")
    assert page_issues(HtmlSize(), big)[0].detail.endswith("(limit 100 KB)")
    assert page_issues(HtmlSize(), html()) == []
    many = html(body='<img src="/i.png" alt="i">' * 31)
    assert page_issues(ImageCount(), many)[0].detail == "31 images (limit 30)"
    assert page_issues(ImageCount(), html(body='<img src="/i.png" alt="i">' * 30)) == []


def test_mixed_content_only_on_https() -> None:
    body = (
        '<img src="http://cdn.example.com/a.png" alt="a">'
        '<script src="http://cdn.example.com/app.js"></script>'
        '<a href="http://other.example/">plain links are fine</a>'
    )
    head = '<link rel="stylesheet" href="http://cdn.example.com/s.css">'
    issues = page_issues(MixedContent(), html(head=head, body=body))
    assert len(issues) == 1 and issues[0].detail.startswith("3 resource(s)")
    assert page_issues(MixedContent(), html(head=head, body=body), url="http://example.com/") == []


# ---- links ------------------------------------------------------------------------


def _link_page() -> Page:
    body = (
        '<a href="/ok">ok</a><a href="/gone">gone</a><a href="/gone#again">dup</a>'
        '<a href="https://ext.example/dead">ext</a><a href="https://ext.example/slow">slow</a>'
        '<a href="/chain">chain</a><a href="/moved">moved</a><a href="mailto:a@b.c">mail</a>'
    )
    return make_page(html(body=body))


def _checks() -> dict[str, FetchResult]:
    def r(url: str, status: int | None, error: str | None = None, **kw: object) -> FetchResult:
        return FetchResult(
            url=url,
            final_url=str(kw.get("final", url)),
            status=status,
            error=error,
            redirects=list(kw.get("redirects", [])),
        )  # type: ignore[arg-type]

    return {
        ROOT + "ok": r(ROOT + "ok", 200),
        ROOT + "gone": r(ROOT + "gone", 404),
        "https://ext.example/dead": r("https://ext.example/dead", 503),
        "https://ext.example/slow": r("https://ext.example/slow", None, "timeout"),
        ROOT + "chain": r(
            ROOT + "chain", 200, final=ROOT + "c", redirects=[ROOT + "chain", ROOT + "b"]
        ),
        ROOT + "moved": r(ROOT + "moved", 200, final=ROOT + "new", redirects=[ROOT + "moved"]),
    }


def test_broken_internal_links_deduped_per_page() -> None:
    page = _link_page()
    issues = list(BrokenInternalLink().check_site(ctx(page, checks=_checks())))
    assert [i.detail for i in issues] == ["https://example.com/gone -> HTTP 404"]


def test_broken_external_links_include_timeouts() -> None:
    page = _link_page()
    details = [i.detail for i in BrokenExternalLink().check_site(ctx(page, checks=_checks()))]
    assert details == [
        "https://ext.example/dead -> HTTP 503",
        "https://ext.example/slow -> timeout",
    ]


def test_redirect_chain_and_single_internal_redirect() -> None:
    page = _link_page()
    issues = list(RedirectChain().check_site(ctx(page, checks=_checks())))
    chain = next(i for i in issues if i.severity is Severity.WARNING)
    assert chain.detail.startswith("2 hops:") and chain.detail.endswith(ROOT + "c")
    single = next(i for i in issues if i.severity is Severity.INFO)
    assert single.message == "Internal link points at a redirect"


# ---- registry -----------------------------------------------------------------------


def test_every_rule_has_id_severity_message_and_unique_id() -> None:
    rules = registered_rules()
    assert len(rules) >= 17
    for rule_id, cls in rules.items():
        assert cls.id == rule_id and "." in rule_id
        assert isinstance(cls.severity, Severity) and cls.message


def test_load_rules_select_and_ignore_by_prefix() -> None:
    seo_only = load_rules(select={"seo."}, include_plugins=False)
    assert seo_only and all(r.id.startswith("seo.") for r in seo_only)
    no_links = load_rules(ignore={"links.", "schema.none"}, include_plugins=False)
    assert all(not r.id.startswith("links.") and r.id != "schema.none" for r in no_links)


def test_run_rules_sorts_errors_first() -> None:
    page = make_page("<html><body><img src='/a.png'></body></html>")
    crawl = CrawlResult(root=ROOT, pages=[page])
    issues = run_rules(crawl, load_rules(include_plugins=False), SETTINGS)
    ranks = [i.severity.rank for i in issues]
    assert ranks == sorted(ranks) and issues[0].rule_id == "seo.title-missing"
