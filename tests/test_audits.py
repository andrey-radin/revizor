"""API и воркер аудита согласий (без настоящего браузера)."""
import base64
import io

import pytest
from httpx import ASGITransport, AsyncClient
from openpyxl import load_workbook

from app.audit import runner
from app.audit.consent import (
    BannerInfo,
    ConsentAuditResult,
    ConsentObservation,
    build_consent_findings,
)
from app.audit.finding import AuditFinding as AuditFindingData
from app.audit.finding import Verdict
from app.audit.snapshot import PageSnapshot, RequestRecord
from app.db import SessionLocal, engine, init_db
from app.main import app
from app.models import AuditRun, Job
from app.services import references

PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


@pytest.fixture(autouse=True)
def no_robots_network(monkeypatch):
    async def fake_robots(url: str) -> str:
        return ""

    monkeypatch.setattr("app.audit.crawl._fetch_robots", fake_robots)


@pytest.fixture
async def client():
    await init_db()
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as c:
            yield c
    finally:
        references.invalidate()
        await engine.dispose()


def _snapshot(url: str = "https://example.test/", *, requests=None) -> PageSnapshot:
    return PageSnapshot(
        url=url, final_url=url, ok=True, status_code=200, requests=requests or [],
    )


def _result(*, bad_pre: bool = False) -> ConsentAuditResult:
    if bad_pre:
        pre = ConsentObservation(
            state="pre", snapshot=PageSnapshot(url="https://example.test/", ok=False),
            error="Timeout",
        )
    else:
        pre = ConsentObservation(
            state="pre",
            snapshot=_snapshot(requests=[RequestRecord("https://mc.yandex.ru/watch")]),
            banner=BannerInfo(found=True, text="Мы используем cookie", accept=True, reject=True),
        )
    observations = {"pre": pre}
    return ConsentAuditResult(
        url="https://example.test/", observations=observations,
        findings=build_consent_findings(observations),
    )


async def test_create_list_delete_consent_audit(client):
    response = await client.post("/api/v1/audits", json={"url": "example.test"})
    assert response.status_code == 201
    data = response.json()
    assert data["url"] == "https://example.test"
    assert data["status"] == "queued"

    async with SessionLocal() as session:
        run = await session.get(AuditRun, data["id"])
        job = await session.get(Job, run.job_id)
        assert job.type == "site_audit"
        assert job.payload == {"audit_id": data["id"]}

    listed = (await client.get("/api/v1/audits")).json()
    assert [audit["id"] for audit in listed] == [data["id"]]
    assert (await client.delete(f"/api/v1/audits/{data['id']}")).status_code == 204
    assert (await client.get(f"/api/v1/audits/{data['id']}")).status_code == 404


async def test_consent_audit_rejects_bad_url(client):
    assert (await client.post("/api/v1/audits", json={"url": "https://x"})).status_code == 400


async def test_runner_persists_findings(client, monkeypatch):
    created = (await client.post(
        "/api/v1/audits", json={"url": "https://example.test"},
    )).json()

    class FakeAuditor:
        def __init__(self, **_options):
            pass

        async def run(self, url: str, *, should_stop=None) -> ConsentAuditResult:
            assert url == "https://example.test"
            return _result()

    monkeypatch.setattr(runner, "BrowserConsentAuditor", FakeAuditor)
    assert await runner.run_site_audit(created["id"]) == "completed"

    detail = (await client.get(f"/api/v1/audits/{created['id']}")).json()
    assert detail["status"] == "completed" and detail["finished_at"]
    assert detail["stats"]["observations"]["pre"]["requests"] == 1
    checks = {finding["check_id"]: finding["verdict"] for finding in detail["findings"]}
    assert checks["consent/trackers-before-consent"] == "violation"
    assert checks["consent/banner"] == "ok"

    for fmt in ("xlsx", "pdf"):
        response = await client.get(f"/api/v1/audits/{created['id']}/export?format={fmt}")
        assert response.status_code == 200
        assert response.content
    assert (await client.get("/api/v1/audits/unknown/export")).status_code == 404


async def test_runner_saves_screenshot_and_serves_it(client, monkeypatch, tmp_path):
    created = (await client.post(
        "/api/v1/audits", json={"url": "https://example.test"},
    )).json()

    class FakeAuditor:
        def __init__(self, **_options):
            pass

        async def run(self, url: str, *, should_stop=None) -> ConsentAuditResult:
            result = _result()
            result.observations["pre"].snapshot.screenshot = PNG_1PX
            return result

    monkeypatch.setattr(runner, "BrowserConsentAuditor", FakeAuditor)
    monkeypatch.setattr(runner.settings, "audit_shots_dir", tmp_path)
    assert await runner.run_site_audit(created["id"]) == "completed"

    assert (tmp_path / created["id"] / "pre.png").is_file()
    detail = (await client.get(f"/api/v1/audits/{created['id']}")).json()
    assert detail["stats"]["observations"]["pre"]["screenshot"] is True

    shot = await client.get(f"/api/v1/audits/{created['id']}/screenshots/pre")
    assert shot.status_code == 200
    assert shot.headers["content-type"] == "image/png"
    assert (await client.get(
        f"/api/v1/audits/{created['id']}/screenshots/other"
    )).status_code == 404

    for fmt in ("xlsx", "pdf"):
        exported = await client.get(f"/api/v1/audits/{created['id']}/export?format={fmt}")
        assert exported.status_code == 200
        assert exported.content
    xlsx = await client.get(f"/api/v1/audits/{created['id']}/export?format=xlsx")
    workbook = load_workbook(io.BytesIO(xlsx.content))
    assert {"Аудит", "Наблюдения"} <= set(workbook.sheetnames)

    assert (await client.delete(f"/api/v1/audits/{created['id']}")).status_code == 204
    assert not (tmp_path / created["id"]).exists()


async def test_diff_against_previous_run(client, monkeypatch):
    ids = [
        (await client.post(
            "/api/v1/audits", json={"url": "https://example.test"},
        )).json()["id"]
        for _ in range(2)
    ]

    calls = {"n": 0}

    class FakeAuditor:
        def __init__(self, **_options):
            pass

        async def run(self, url: str, *, should_stop=None) -> ConsentAuditResult:
            calls["n"] += 1
            result = _result()
            if calls["n"] == 2:
                result.findings.append(AuditFindingData(
                    check_id="privacy/policy-link", family="privacy",
                    verdict=Verdict.VIOLATION, title="Политика пропала",
                ))
            return result

    monkeypatch.setattr(runner, "BrowserConsentAuditor", FakeAuditor)
    assert await runner.run_site_audit(ids[0]) == "completed"
    assert await runner.run_site_audit(ids[1]) == "completed"

    diff = (await client.get(f"/api/v1/audits/{ids[1]}/diff")).json()
    assert diff["current_id"] == ids[1]
    assert diff["baseline_id"] == ids[0]
    new = [item for item in diff["items"] if item["check_id"] == "privacy/policy-link"]
    assert new and new[0]["status"] == "new"
    assert diff["new_count"] >= 1

    explicit = (await client.get(
        f"/api/v1/audits/{ids[1]}/diff", params={"against": ids[0]},
    )).json()
    assert explicit["baseline_id"] == ids[0]


async def test_stop_audit_transitions(client):
    created = (await client.post(
        "/api/v1/audits", json={"url": "https://example.test"},
    )).json()
    stopped = await client.post(f"/api/v1/audits/{created['id']}/stop")
    assert stopped.json()["status"] == "stopped"
    assert (await client.get(f"/api/v1/audits/{created['id']}")).json()["status"] == "stopped"
    assert (await client.post(
        f"/api/v1/audits/{created['id']}/stop"
    )).json()["status"] == "ignored"

    running = (await client.post(
        "/api/v1/audits", json={"url": "https://example.test"},
    )).json()
    async with SessionLocal() as session:
        run = await session.get(AuditRun, running["id"])
        run.status = "running"
        await session.commit()
    assert (await client.post(
        f"/api/v1/audits/{running['id']}/stop"
    )).json()["status"] == "stopping"
    assert (await client.get(
        f"/api/v1/audits/{running['id']}"
    )).json()["status"] == "stop_requested"


async def test_static_check_failure_is_isolated(client, monkeypatch):
    created = (await client.post(
        "/api/v1/audits", json={"url": "https://example.test"},
    )).json()

    class FakeAuditor:
        def __init__(self, **_options):
            pass

        async def run(self, url: str, *, should_stop=None) -> ConsentAuditResult:
            return _result()

    async def boom(*args, **kwargs):
        raise RuntimeError("crawl down")

    monkeypatch.setattr(runner, "BrowserConsentAuditor", FakeAuditor)
    monkeypatch.setattr(runner, "crawl_site", boom)

    assert await runner.run_site_audit(created["id"]) == "completed"
    detail = (await client.get(f"/api/v1/audits/{created['id']}")).json()
    assert any(
        f["check_id"] == "audit/static-checks" and f["verdict"] == "not_checked"
        for f in detail["findings"]
    )
    assert detail["stats"]["static_error"].startswith("RuntimeError")


async def test_diff_without_previous_is_empty(client):
    created = (await client.post(
        "/api/v1/audits", json={"url": "https://example.test"},
    )).json()

    response = await client.get(f"/api/v1/audits/{created['id']}/diff")

    assert response.status_code == 200
    assert response.json()["baseline_id"] is None
    assert response.json()["items"] == []


async def test_runner_marks_failed_capture(client, monkeypatch):
    created = (await client.post(
        "/api/v1/audits", json={"url": "https://example.test"},
    )).json()

    class FakeAuditor:
        def __init__(self, **_options):
            pass

        async def run(self, url: str, *, should_stop=None) -> ConsentAuditResult:
            return _result(bad_pre=True)

    monkeypatch.setattr(runner, "BrowserConsentAuditor", FakeAuditor)
    assert await runner.run_site_audit(created["id"]) == "failed"

    detail = (await client.get(f"/api/v1/audits/{created['id']}")).json()
    assert detail["status"] == "failed"
    assert detail["error"] == "Timeout"
    assert detail["findings"][0]["verdict"] == "not_checked"
