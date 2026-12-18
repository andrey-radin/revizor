"""Проверки аудита по семействам и их сборка для прогона."""
from app.audit.checks.privacy import OfferCheck, PrivacyCheck
from app.audit.checks.requisites import RequisitesCheck
from app.audit.finding import AuditFinding
from app.audit.registry import Capability, CheckRegistry
from app.audit.snapshot import PageSnapshot


def run_static_checks(snapshot: PageSnapshot) -> list[AuditFinding]:
    """Проверки, которым достаточно HTML/текста снимка."""
    registry = CheckRegistry()
    registry.register(PrivacyCheck())
    registry.register(OfferCheck())
    registry.register(RequisitesCheck())
    return registry.run(snapshot, {Capability.STATIC})
