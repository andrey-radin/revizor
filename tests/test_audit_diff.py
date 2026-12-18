"""Сравнение прогонов аудита."""
from app.audit.diff import compare_audits
from app.audit.finding import AuditFinding, Verdict


def _finding(check_id: str, verdict: Verdict, title: str = "") -> AuditFinding:
    return AuditFinding(
        check_id=check_id, family="test", verdict=verdict, title=title or check_id,
    )


def test_new_and_fixed_checks():
    diff = compare_audits(
        current=[_finding("privacy/policy-link", Verdict.OK)],
        baseline=[_finding("privacy/form-consent", Verdict.VIOLATION)],
    )
    by_id = {item.check_id: item for item in diff.items}
    assert by_id["privacy/policy-link"].status == "new"
    assert by_id["privacy/form-consent"].status == "fixed"
    assert diff.counts()["new"] == diff.counts()["fixed"] == 1


def test_worsened_and_improved_by_verdict_counts():
    diff = compare_audits(
        current=[
            _finding("consent/trackers-before-consent", Verdict.VIOLATION),
            _finding("consent/trackers-before-consent", Verdict.VIOLATION),
            _finding("privacy/policy-link", Verdict.OK),
        ],
        baseline=[
            _finding("consent/trackers-before-consent", Verdict.VIOLATION),
            _finding("privacy/policy-link", Verdict.NEEDS_REVIEW),
        ],
    )
    by_id = {item.check_id: item for item in diff.items}
    assert by_id["consent/trackers-before-consent"].status == "worsened"
    assert by_id["consent/trackers-before-consent"].current == {"violation": 2}
    assert by_id["privacy/policy-link"].status == "improved"


def test_unchanged_check_is_common():
    findings = [_finding("consent/banner", Verdict.OK)]
    diff = compare_audits(findings, findings)
    assert diff.items[0].status == "common"
