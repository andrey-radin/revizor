"""Логика согласий и трекеров без браузера."""
from app.audit.consent import (
    BannerInfo,
    ConsentObservation,
    build_consent_findings,
    trackers_in,
)
from app.audit.finding import Verdict
from app.audit.snapshot import CookieRecord, PageSnapshot, RequestRecord
from app.audit.trackers import is_third_party, tracker_name


def _snap(
    url: str = "https://client.ru/",
    *,
    requests: list[RequestRecord] | None = None,
    cookies: list[CookieRecord] | None = None,
    storage: dict[str, dict[str, str]] | None = None,
) -> PageSnapshot:
    return PageSnapshot(
        url=url, final_url=url, ok=True, status_code=200,
        requests=requests or [], cookies=cookies or [], storage=storage or {},
    )


def test_tracker_catalog_matches_subdomains():
    assert tracker_name("mc.yandex.ru") == "Яндекс.Метрика"
    assert tracker_name("region1.google-analytics.com") == "Google Analytics"
    assert tracker_name("client.ru") is None


def test_first_party_detection():
    assert not is_third_party("https://api.client.ru/x", "https://www.client.ru/")
    assert is_third_party("https://mc.yandex.ru/watch", "https://client.ru/")
    assert is_third_party("http://localhost:1/x", "http://127.0.0.1:2/")


def test_trackers_in_aggregates_requests_cookies_storage():
    snapshot = _snap(
        requests=[
            RequestRecord("https://mc.yandex.ru/watch/1"),
            RequestRecord("https://mc.yandex.ru/watch/2"),
            RequestRecord("https://client.ru/app.js"),
        ],
        cookies=[CookieRecord("_ga", ".client.ru"), CookieRecord("session", "client.ru")],
        storage={"local": {"_ym_uid": "", "theme": ""}},
    )

    hits = trackers_in(snapshot)

    assert hits["Яндекс.Метрика"].requests == 2
    assert hits["Яндекс.Метрика"].storage_keys == ("local:_ym_uid",)
    assert hits["Google Analytics"].cookies == ("_ga",)


def test_consent_findings_flag_trackers_before_consent():
    pre = ConsentObservation(
        state="pre",
        snapshot=_snap(requests=[RequestRecord("https://mc.yandex.ru/watch")]),
        banner=BannerInfo(found=True, text="Мы используем cookie", accept=True, reject=True),
    )

    findings = {f.check_id: f for f in build_consent_findings({"pre": pre})}

    assert findings["consent/banner"].verdict is Verdict.OK
    assert findings["consent/trackers-before-consent"].verdict is Verdict.VIOLATION
    assert findings["consent/trackers-before-consent"].norm_ref


def test_consent_findings_flag_missing_reject():
    pre = ConsentObservation(
        state="pre", snapshot=_snap(),
        banner=BannerInfo(found=True, accept=True, reject=False),
    )

    findings = {f.check_id: f for f in build_consent_findings({"pre": pre})}

    assert findings["consent/reject-available"].verdict is Verdict.VIOLATION


def test_consent_findings_flag_trackers_after_reject():
    pre = ConsentObservation(
        state="pre", snapshot=_snap(),
        banner=BannerInfo(found=True, accept=True, reject=True),
    )
    reject = ConsentObservation(
        state="reject",
        snapshot=_snap(requests=[RequestRecord("https://mc.yandex.ru/watch")]),
    )

    findings = {f.check_id: f for f in build_consent_findings({"pre": pre, "reject": reject})}

    assert findings["consent/trackers-after-reject"].verdict is Verdict.VIOLATION


def test_consent_findings_not_checked_when_capture_fails():
    pre = ConsentObservation(
        state="pre", snapshot=PageSnapshot(url="https://client.ru", ok=False), error="Timeout",
    )

    findings = build_consent_findings({"pre": pre})

    assert len(findings) == 1
    assert findings[0].verdict is Verdict.NOT_CHECKED
