import httpx
import respx

from site_auditor.robots import RobotsPolicy, load_robots, robots_url

UA = "site-auditor/0.1.0 (+https://github.com/hamzashafqat/site-auditor)"
ROBOTS = """
User-agent: *
Disallow: /private/
Allow: /private/press-kit.html

User-agent: site-auditor
Disallow: /drafts/
Crawl-delay: 2
"""


def test_policy_matches_specific_agent_group() -> None:
    policy = RobotsPolicy.from_text(ROBOTS, "site-auditor")
    assert not policy.can_fetch("https://example.com/drafts/a.html")
    # our own group applies, so the generic /private/ rule does not
    assert policy.can_fetch("https://example.com/private/x.html")
    assert policy.crawl_delay == 2.0


def test_policy_generic_group() -> None:
    policy = RobotsPolicy.from_text(ROBOTS, "otherbot")
    assert not policy.can_fetch("https://example.com/private/x.html")
    assert policy.can_fetch("https://example.com/private/press-kit.html")
    assert policy.can_fetch("https://example.com/drafts/a.html")


def test_wildcards_and_end_anchor() -> None:
    policy = RobotsPolicy.from_text(
        "User-agent: *\nDisallow: /*.pdf$\nDisallow: /search?*q=\nDisallow:\n", "bot"
    )
    assert not policy.can_fetch("https://example.com/docs/a.pdf")
    assert policy.can_fetch("https://example.com/docs/a.pdf?download=1")
    assert not policy.can_fetch("https://example.com/search?page=2&q=x")
    assert policy.can_fetch("https://example.com/search")
    assert policy.can_fetch("https://example.com/robots.txt")


def test_no_matching_group_allows_everything() -> None:
    policy = RobotsPolicy.from_text("User-agent: googlebot\nDisallow: /\n", "site-auditor")
    assert policy.can_fetch("https://example.com/anything")


def test_robots_url() -> None:
    assert robots_url("https://example.com:8443/a/b?c=1") == "https://example.com:8443/robots.txt"


@respx.mock
async def test_load_robots_ok_uses_product_token() -> None:
    respx.get("https://example.com/robots.txt").respond(200, text=ROBOTS)
    async with httpx.AsyncClient() as client:
        policy = await load_robots(client, "https://example.com/", UA)
    assert policy.user_agent == "site-auditor"
    assert not policy.can_fetch("https://example.com/drafts/x")


@respx.mock
async def test_missing_robots_allows_all() -> None:
    respx.get("https://example.com/robots.txt").respond(404)
    async with httpx.AsyncClient() as client:
        policy = await load_robots(client, "https://example.com/", UA)
    assert policy.source == "missing" and policy.can_fetch("https://example.com/anything")


@respx.mock
async def test_server_error_disallows_all() -> None:
    respx.get("https://example.com/robots.txt").respond(503)
    async with httpx.AsyncClient() as client:
        policy = await load_robots(client, "https://example.com/", UA)
    assert policy.disallow_all and not policy.can_fetch("https://example.com/")


@respx.mock
async def test_unreachable_robots_allows_all() -> None:
    respx.get("https://example.com/robots.txt").mock(side_effect=httpx.ConnectError("down"))
    async with httpx.AsyncClient() as client:
        policy = await load_robots(client, "https://example.com/", UA)
    assert policy.source == "unreachable" and policy.can_fetch("https://example.com/")
