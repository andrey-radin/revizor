import pytest
from sqlalchemy import select

from app.analysis.lexicon import Lexicon
from app.db import SessionLocal, engine, init_db
from app.models import Job, Page, Scan, Violation
from app.scraper import site_scan as crawl


ROOT = 'https://example.test'


@pytest.fixture
async def site(monkeypatch):
    await init_db()
    calls, sitemap, responses = [], [], {}

    async def discover(url):
        return sitemap

    async def fetch(url, *, mode):
        calls.append((url, mode))
        result = responses.get(url, {})
        if isinstance(result, Exception):
            raise result
        return crawl.FetchResult(**{
            'url': url, 'ok': True, 'status_code': 200, 'text': 'Проверка', **result,
        })

    monkeypatch.setattr(crawl, 'urls_from_sitemap', discover)
    monkeypatch.setattr(crawl, 'fetch_page_with_fallback', fetch)
    monkeypatch.setattr(crawl.settings, 'page_delay_s', 0)
    monkeypatch.setattr(crawl.settings, 'max_concurrency', 2)
    try:
        yield calls, sitemap, responses
    finally:
        await engine.dispose()


async def run(**options):
    async with SessionLocal() as db:
        db.add(Job(id='job', type='scan_site'))
        db.add(Scan(id='scan', job_id='job', url=ROOT, **options))
        await db.commit()
    result = await crawl.run_site_scan('scan', 'job', Lexicon())
    async with SessionLocal() as db:
        scan = await db.get(Scan, 'scan')
        assert scan.status == result
        assert (await db.get(Job, 'job')).progress == scan.stats
        pages = (await db.scalars(select(Page))).all()
        return scan, {p.url: p for p in pages}


async def test_start_first_with_limit_and_tracking_duplicates(site):
    calls, sitemap, responses = site
    sitemap.extend([ROOT + '/?utm_source=X', ROOT + '/z?id=1&UTM_medium=a',
                    ROOT + '/z?id=1#a', ROOT + '/a'])
    responses[ROOT] = dict(links=[ROOT + '/a/', ROOT + '/z?id=2', 'https://other.test'])
    scan, pages = await run(max_pages=2, render_mode='full')
    assert calls == [(ROOT, 'full'), (ROOT + '/z?id=1', 'full')]
    assert scan.status == 'completed'
    assert scan.stats['total_discovered'] == 4
    assert scan.stats['limit_reached'] is True
    assert scan.stats['pages_analyzed'] == len(pages) == 2


async def test_preserve_first_url_path_when_deduplicating(site):
    calls, sitemap, _ = site
    sitemap.extend([ROOT + '/catalog/?utm_source=x', ROOT + '/catalog'])
    scan, _ = await run(max_pages=3)
    assert [url for url, _ in calls] == [ROOT, ROOT + '/catalog/']
    assert scan.stats['total_discovered'] == 2


async def test_sitemap_budget_preserves_link_crawl(site, monkeypatch):
    import asyncio

    async def hanging_map(url):
        await asyncio.Event().wait()

    calls, _, responses = site
    monkeypatch.setattr(crawl, 'urls_from_sitemap', hanging_map)
    monkeypatch.setattr(crawl.settings, 'fetch_timeout_s', 0.02)
    responses[ROOT] = dict(links=[ROOT + '/news'])
    async with asyncio.timeout(2):
        scan, _ = await run(max_pages=2)
    assert scan.stats['sitemap_timeout']
    assert [url for url, _ in calls] == [ROOT, ROOT + '/news']


async def test_mixed_results_and_location(site):
    calls, _, responses = site
    links = [ROOT + '/' + x for x in ('blank', 'english', 'denied', 'timeout', 'missing')]
    responses[ROOT] = dict(text='Купить товары great', locations=[(0, 13, 'body'), (14, 19, 'footer')],
                           engine='stealth', links=links)
    responses.update(zip(links, [dict(text='  '), dict(text='hello'), dict(ok=False, status_code=403),
                                 TimeoutError(), dict(ok=False, status_code=404)]))
    scan, pages = await run(render_mode='fast')
    assert scan.status == 'partial' and scan.finished_at
    assert len(calls) == scan.stats['pages_processed'] == 6
    assert scan.stats['pages_loaded'] == 3
    assert scan.stats['pages_skipped'] == 2
    assert scan.stats['pages_failed'] == 3
    assert scan.stats['pages_analyzed'] == 1
    assert scan.stats['limit_reached'] is False
    assert [(pages[u].status, pages[u].skipped_reason) for u in links] == [
        ('skipped', 'empty_text'), ('skipped', 'non_russian'), ('blocked', 'http_403'),
        ('error', 'timeout'), ('error', 'http_404'),
    ]
    page = pages[ROOT]
    assert page.fetch_engine == 'stealth' and page.http_status == 200
    assert page.links_count == 5 and page.elapsed_ms >= 0
    async with SessionLocal() as db:
        assert await db.scalar(select(Violation.location).where(Violation.word == 'great')) == 'footer'
        assert await db.scalar(select(Violation.check_id).where(Violation.word == 'great')) == 'lang/state-language'


@pytest.mark.parametrize('response', [dict(text=''), dict(ok=False, status_code=503)])
async def test_zero_analyzed_fails(site, response):
    calls, sitemap, responses = site
    sitemap.append(ROOT + '/map')
    responses[ROOT] = dict(**response, links=[ROOT + '/child'])
    scan, _ = await run(max_depth=0)
    assert calls == [(ROOT, 'standard')]
    assert scan.status == 'failed' and scan.stats['pages_analyzed'] == 0


async def test_static_fallback_reports_incomplete_render(site):
    _, _, responses = site
    responses[ROOT] = dict(text='Текст страницы', reason='browser_unavailable')
    scan, pages = await run(max_depth=0)
    assert scan.status == 'partial' and scan.stats['render_warnings'] == 1
    assert scan.stats['chars_analyzed'] == len('Текст страницы')
    assert pages[ROOT].skipped_reason == 'browser_unavailable'


async def test_resume_recovers_unfinished_urls(site):
    calls, _, responses = site
    responses[ROOT] = dict(links=[ROOT + '/child', ROOT + '/next'])
    scan, _ = await run(max_pages=1)
    async with SessionLocal() as db:
        saved = await db.get(Scan, scan.id)
        saved.status = 'queued'
        saved.max_pages = 2
        saved.crawler_state = {'visited': [ROOT, ROOT + '/child'],
                               'queue': [[ROOT + '?utm_source=a', 1], [ROOT + '/next', 1]]}
        await db.commit()
    assert await crawl.run_site_scan('scan', 'job', Lexicon()) == 'completed'
    assert calls == [(ROOT, 'standard'), (ROOT + '/next', 'standard')]
    async with SessionLocal() as db:
        saved = await db.get(Scan, scan.id)
        assert saved.stats['pages_analyzed'] == 2
        assert saved.crawler_state['queue'] == [[ROOT + '/child', 1]]
