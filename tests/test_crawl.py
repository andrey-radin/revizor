"""Ограниченный обход сайта для аудита."""
from app.audit.crawl import CrawlLimits, crawl_site
from app.audit.snapshot import PageSnapshot
from app.scraper.site_scan import FetchResult

ROOT = "https://client.ru/"


def _fetcher(responses: dict, calls: list):
    async def fetch(url: str, mode: str = "fast") -> FetchResult:
        calls.append((url, mode))
        return responses.get(
            url, FetchResult(url=url, ok=False, status_code=404, reason="http_404"),
        )
    return fetch


async def test_crawl_follows_links_with_limits(monkeypatch):
    monkeypatch.setattr("app.config.settings.page_delay_s", 0)
    responses = {
        ROOT: FetchResult(url=ROOT, ok=True, text="Главная", links=[
            ROOT + "about", ROOT + "contacts", "https://other.test/x", ROOT + "about#team",
        ]),
        ROOT + "about": FetchResult(url=ROOT + "about", ok=True, text="О нас",
                                   links=[ROOT + "contacts"]),
        ROOT + "contacts": FetchResult(url=ROOT + "contacts", ok=True, text="Контакты"),
    }
    calls: list = []

    pages = await crawl_site(
        ROOT, limits=CrawlLimits(max_pages=3, max_depth=2), robots="",
        fetch=_fetcher(responses, calls),
    )

    assert [page.url for page in pages] == [ROOT, ROOT + "about", ROOT + "contacts"]
    assert all("other.test" not in url for url, _ in calls)


async def test_crawl_uses_seed_without_refetching(monkeypatch):
    monkeypatch.setattr("app.config.settings.page_delay_s", 0)
    seed = PageSnapshot(url=ROOT, final_url=ROOT, ok=True, links=[ROOT + "a"])
    calls: list = []
    responses = {ROOT + "a": FetchResult(url=ROOT + "a", ok=True, text="A")}

    pages = await crawl_site(
        ROOT, seed=seed, limits=CrawlLimits(max_pages=2), robots="",
        fetch=_fetcher(responses, calls),
    )

    assert calls == [(ROOT + "a", "standard")]
    assert [page.url for page in pages] == [ROOT, ROOT + "a"]


async def test_crawl_stops_between_batches(monkeypatch):
    monkeypatch.setattr("app.config.settings.page_delay_s", 0)
    seed = PageSnapshot(url=ROOT, final_url=ROOT, ok=True, links=[ROOT + "a", ROOT + "b"])
    calls: list = []

    async def stop() -> bool:
        return True

    pages = await crawl_site(
        ROOT, seed=seed, robots="", should_stop=stop,
        fetch=_fetcher({}, calls),
    )

    assert pages == [seed]
    assert calls == []


async def test_crawl_respects_robots(monkeypatch):
    monkeypatch.setattr("app.config.settings.page_delay_s", 0)
    robots = "User-agent: *\nDisallow: /private\nAllow: /private/public\n"
    seed = PageSnapshot(url=ROOT, final_url=ROOT, ok=True, links=[
        ROOT + "private/x", ROOT + "private/public/y", ROOT + "open",
    ])
    calls: list = []
    responses = {
        ROOT + "private/public/y": FetchResult(url=ROOT + "private/public/y", ok=True),
        ROOT + "open": FetchResult(url=ROOT + "open", ok=True),
    }

    await crawl_site(
        ROOT, seed=seed, limits=CrawlLimits(max_pages=5), robots=robots,
        fetch=_fetcher(responses, calls),
    )

    assert [url for url, _ in calls] == [ROOT + "private/public/y", ROOT + "open"]


async def test_priorities_go_first_and_can_leave_domain(monkeypatch):
    monkeypatch.setattr("app.config.settings.page_delay_s", 0)
    policy = "https://account.client.ru/privacy"
    seed = PageSnapshot(url=ROOT, final_url=ROOT, ok=True, links=[ROOT + "b"])
    calls: list = []
    responses = {
        policy: FetchResult(url=policy, ok=True, text="Политика"),
        ROOT + "b": FetchResult(url=ROOT + "b", ok=True, text="B"),
    }

    pages = await crawl_site(
        ROOT, seed=seed, priorities=[policy], robots="",
        limits=CrawlLimits(max_pages=3), fetch=_fetcher(responses, calls),
    )

    assert calls[0][0] == policy
    assert [page.url for page in pages] == [ROOT, policy, ROOT + "b"]
