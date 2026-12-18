"""QA-скриншоты «Ревизор» через системный Edge (без скачивания браузеров)."""
import asyncio
from pathlib import Path

from playwright.async_api import async_playwright

BASE = "http://127.0.0.1:8010"
OUT = Path(__file__).parent / "shots"
OUT.mkdir(exist_ok=True)


async def main() -> None:
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chrome", headless=True)

        # --- Десктоп 1440px ---
        ctx = await browser.new_context(viewport={"width": 1440, "height": 900})
        page = await ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)

        await page.goto(BASE + "/", wait_until="networkidle")
        await page.wait_for_timeout(1200)
        await page.screenshot(path=str(OUT / "01-dashboard-desktop.png"), full_page=True)

        await page.goto(BASE + "/text", wait_until="networkidle")
        await page.wait_for_timeout(600)
        await page.fill("textarea", "Купите smartwatch в нашем boutique магазине. Доставка delivery по России.")
        await page.click("button:has-text('Проверить текст')")
        await page.wait_for_timeout(2500)
        await page.screenshot(path=str(OUT / "02-text-desktop.png"), full_page=True)

        # клик по подсвеченному слову -> инспектор
        mark = page.locator("mark").first
        if await mark.count():
            await mark.click()
            await page.wait_for_timeout(400)
            await page.screenshot(path=str(OUT / "03-text-inspector.png"), full_page=True)

        await page.goto(BASE + "/dictionaries", wait_until="networkidle")
        await page.wait_for_timeout(800)
        await page.screenshot(path=str(OUT / "04-dicts-desktop.png"), full_page=True)

        await page.goto(BASE + "/exceptions", wait_until="networkidle")
        await page.wait_for_timeout(600)
        await page.screenshot(path=str(OUT / "05-exceptions-desktop.png"), full_page=True)

        # скан: открыть существующий завершённый
        scans = await page.evaluate(
            "fetch('/api/v1/scans').then(r=>r.json()).then(a=>a.find(s=>s.status==='completed')?.id||a[0]?.id||null)"
        )
        if scans:
            await page.goto(f"{BASE}/scan/{scans}", wait_until="networkidle")
            await page.wait_for_timeout(1500)
            await page.screenshot(path=str(OUT / "06-scan-desktop.png"), full_page=True)

        # --- Мобильный 390px ---
        mctx = await browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True)
        mp = await mctx.new_page()
        mp.on("pageerror", lambda e: errors.append("mobile: " + str(e)))
        await mp.goto(BASE + "/", wait_until="networkidle")
        await mp.wait_for_timeout(1000)
        await mp.screenshot(path=str(OUT / "10-dashboard-mobile.png"), full_page=True)

        # drawer
        await mp.click("button[aria-label='Меню']")
        await mp.wait_for_timeout(500)
        await mp.screenshot(path=str(OUT / "11-drawer-mobile.png"))

        await mp.goto(BASE + "/text", wait_until="networkidle")
        await mp.wait_for_timeout(600)
        await mp.fill("textarea", "Проверка delivery и checkout.")
        await mp.click("button:has-text('Проверить текст')")
        await mp.wait_for_timeout(2000)
        await mp.screenshot(path=str(OUT / "12-text-mobile.png"), full_page=True)

        await browser.close()

    print("ERRORS:" if errors else "NO JS ERRORS")
    for e in errors[:20]:
        print(" -", e[:200])
    print("shots:", sorted(p.name for p in OUT.glob("*.png")))


asyncio.run(main())
