"""Ручной прогон аудита сайта: python -m app.audit URL --out DIR."""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from app.analysis.lexicon import Lexicon, load_lexicon
from app.audit.browser import BrowserConsentAuditor
from app.audit.checks import run_static_checks
from app.audit.crawl import CrawlLimits, crawl_site
from app.audit.site import legal_priorities, run_site_checks
from app.db import SessionLocal
from app.services import references


async def _load_language() -> tuple[Lexicon | None, set[str] | None, set[str] | None]:
    """Лексикон и справочники из локальной базы; без базы язык пропускаем."""
    try:
        async with SessionLocal() as session:
            lexicon = await load_lexicon(session)
            await references.load_references(session)
            return lexicon, references.get_exceptions(), references.get_trademarks()
    except Exception as exc:
        print(f"Языковые проверки пропущены: {exc}")
        return None, None, None


def _args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Аудит согласия и трекеров на сайте")
    parser.add_argument("url")
    parser.add_argument("--out", type=Path, default=Path("audit-out"))
    parser.add_argument("--headed", action="store_true", help="показывать браузер")
    parser.add_argument("--mobile", action="store_true", help="мобильный вьюпорт 390×844")
    parser.add_argument("--timeout", type=int, default=30_000, help="таймаут навигации, мс")
    return parser.parse_args()


async def _main(args: argparse.Namespace) -> int:
    result = await BrowserConsentAuditor(
        headless=not args.headed,
        timeout_ms=args.timeout,
        viewport="mobile" if args.mobile else "desktop",
    ).run(args.url)
    pre = result.observations.get("pre")
    if pre is not None and pre.snapshot.ok:
        priorities = legal_priorities(run_static_checks(pre.snapshot))
        pages = await crawl_site(
            pre.snapshot.final_url or pre.snapshot.url,
            seed=pre.snapshot,
            priorities=priorities,
            limits=CrawlLimits(),
        )
        lexicon, exceptions, trademarks = await _load_language()
        result.findings.extend(run_site_checks(
            pages, lexicon=lexicon, exceptions=exceptions, trademarks=trademarks,
        ).findings)

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "report.json").write_text(
        json.dumps(result.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8",
    )
    for state, observation in result.observations.items():
        if observation.snapshot.screenshot:
            (args.out / f"{state}.png").write_bytes(observation.snapshot.screenshot)

    for finding in result.findings:
        print(f"[{finding.verdict}] {finding.title}")
    print(f"\nОтчёт: {args.out / 'report.json'}")
    return 0


def main() -> None:
    raise SystemExit(asyncio.run(_main(_args())))


if __name__ == "__main__":
    main()
