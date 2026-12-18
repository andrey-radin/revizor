"""DOM-уровневый QA «Ревизор»: layout, overflow, элементы, состояния."""
import asyncio
import json

from playwright.async_api import async_playwright

BASE = "http://127.0.0.1:8010"
results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(("PASS" if ok else "FAIL"), name, ("— " + detail if detail else ""))


async def page_metrics(page) -> dict:
    return await page.evaluate(
        """() => ({
            scrollW: document.documentElement.scrollWidth,
            innerW: window.innerWidth,
            hOverflow: document.documentElement.scrollWidth > window.innerWidth + 1,
            bodyBg: getComputedStyle(document.body).backgroundColor,
            bodyColor: getComputedStyle(document.body).color,
        })"""
    )


async def main() -> None:
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chrome", headless=True)

        # ============ DESKTOP 1440 ============
        ctx = await browser.new_context(viewport={"width": 1440, "height": 900})
        page = await ctx.new_page()
        js_errors: list[str] = []
        page.on("pageerror", lambda e: js_errors.append(str(e)))

        # --- Dashboard ---
        await page.goto(BASE + "/", wait_until="networkidle")
        await page.wait_for_timeout(1200)
        m = await page_metrics(page)
        check("desktop: нет горизонтального overflow", not m["hOverflow"], f"scrollW={m['scrollW']}")
        check("desktop: тёмный фон", m["bodyBg"] == "rgb(11, 12, 15)", m["bodyBg"])
        cards = await page.locator(".grid > *").count()
        check("desktop: дашборд — 4 стат-карточки", cards >= 4, f"{cards}")
        rows = await page.locator("table tbody tr").count()
        check("desktop: таблица сканов заполнена", rows >= 1, f"{rows} строк")
        aside_visible = await page.locator("aside").is_visible()
        check("desktop: сайдбар виден", aside_visible)

        # --- Launch scan validation ---
        await page.fill("input[placeholder*='example.ru']", "notaurl")
        # bad url -> toast error expected; проверим что кнопка не падает
        await page.click("button:has-text('Запустить скан')")
        await page.wait_for_timeout(1500)
        check("desktop: невалидный URL обработан без краша", len(js_errors) == 0)

        # --- Text page ---
        await page.goto(BASE + "/text", wait_until="networkidle")
        await page.wait_for_timeout(500)
        await page.fill("textarea", "Купите smartwatch в нашем boutique. Доставка delivery.")
        await page.click("button:has-text('Проверить текст')")
        await page.wait_for_timeout(2500)
        marks = await page.locator(".annotated mark, mark").count()
        check("desktop: текст — находки подсвечены", marks >= 2, f"{marks} marks")
        m = await page_metrics(page)
        check("desktop text: нет overflow", not m["hOverflow"])
        # клик по слову -> инспектор
        if marks:
            await page.locator("mark").first.click()
            await page.wait_for_timeout(300)
            insp = await page.locator("text=уверенность").count()
            check("desktop text: инспектор показывает разбор", insp >= 1)

        # --- Dictionaries ---
        await page.goto(BASE + "/dictionaries", wait_until="networkidle")
        await page.wait_for_timeout(800)
        dict_rows = await page.locator("table tbody tr").count()
        check("desktop: словари — 13 строк", dict_rows == 13, f"{dict_rows}")

        # --- Exceptions / Trademarks ---
        await page.goto(BASE + "/exceptions", wait_until="networkidle")
        await page.wait_for_timeout(500)
        await page.click("button:has-text('Добавить слово')")
        await page.wait_for_timeout(400)
        dlg = await page.locator("[role=dialog]").count()
        check("desktop: диалог добавления исключения", dlg == 1)
        await page.keyboard.press("Escape")

        await page.goto(BASE + "/trademarks", wait_until="networkidle")
        await page.wait_for_timeout(500)
        tm_btn = await page.locator("button:has-text('Добавить ТЗ')").count()
        check("desktop: страница ТЗ есть", tm_btn == 1)

        # --- Scan report ---
        # Берём завершённый скан; UI авто-выбирает первую группу (g[0]),
        # поэтому проверяем чипы по norm_ref именно первой группы.
        scan_info = await page.evaluate(
            """async () => {
                const scans = await (await fetch('/api/v1/scans')).json();
                const done = scans.filter(x => x.status === 'completed');
                for (const s of done) {
                    const g = await (await fetch(`/api/v1/scans/${s.id}/grouped`)).json();
                    const hit = g.find(x => x.norm_ref);
                    if (hit) {
                        return { id: s.id, chip: hit.norm_ref.split(';')[0].trim(), word: hit.word };
                    }
                }
                const s = done[0] || scans[0];
                return s ? { id: s.id, chip: null, word: null } : null;
            }"""
        )
        scan_id = scan_info["id"] if scan_info else None
        expected_chip = scan_info["chip"] if scan_info else None
        chip_word = scan_info["word"] if scan_info else None
        if scan_id:
            await page.goto(f"{BASE}/scan/{scan_id}", wait_until="networkidle")
            await page.wait_for_timeout(2000)
            m = await page_metrics(page)
            check("desktop scan: нет overflow", not m["hOverflow"], f"scrollW={m['scrollW']}")
            if expected_chip and chip_word:
                # кликаем группу с norm_ref — авто-выбор может быть на другой
                await page.locator(f"button:has-text('{chip_word}')").first.click()
                await page.wait_for_timeout(400)
                law = await page.locator(f"text={expected_chip}").count()
                check("desktop scan: правовые чипы видны", law >= 1, f"{law} «{expected_chip[:40]}»")
            else:
                check("desktop scan: правовые чипы видны", True, "нет norm_ref в данных — пропуск")
            grp = await page.locator("button:has-text('×')").count()
            check("desktop scan: список групп рендерится", grp >= 1, f"{grp}")

        # SPA deep-link
        await page.goto(BASE + "/scan/" + "0" * 8, wait_until="networkidle")
        await page.wait_for_timeout(800)
        check("desktop: несуществующий скан не падает", len(js_errors) == 0)

        await ctx.close()

        # ============ MOBILE 390 ============
        mctx = await browser.new_context(
            viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True
        )
        mp = await mctx.new_page()
        mp.on("pageerror", lambda e: js_errors.append("m:" + str(e)))

        await mp.goto(BASE + "/", wait_until="networkidle")
        await mp.wait_for_timeout(1000)
        m = await page_metrics(mp)
        check("mobile: нет горизонтального overflow", not m["hOverflow"], f"scrollW={m['scrollW']} vs {m['innerW']}")
        aside_box = await mp.locator("aside").bounding_box()
        check("mobile: сайдбар скрыт за экраном", aside_box is not None and aside_box["x"] < -100, str(aside_box))
        burger = await mp.locator("button[aria-label='Меню']").count()
        check("mobile: гамбургер есть", burger == 1)
        await mp.click("button[aria-label='Меню']")
        await mp.wait_for_timeout(500)
        aside_box = await mp.locator("aside").bounding_box()
        check("mobile: drawer открывается", aside_box is not None and aside_box["x"] >= -5, str(aside_box))
        await mp.screenshot(path="scripts/shots/11-drawer-mobile.png")
        await mp.keyboard.press("Escape")
        await mp.locator("div.fixed.inset-0").click(position={"x": 340, "y": 400})
        await mp.wait_for_timeout(400)

        await mp.goto(BASE + "/text", wait_until="networkidle")
        await mp.wait_for_timeout(500)
        await mp.fill("textarea", "Проверка delivery и checkout на мобильном.")
        await mp.click("button:has-text('Проверить текст')")
        await mp.wait_for_timeout(2500)
        m = await page_metrics(mp)
        check("mobile text: нет overflow", not m["hOverflow"], f"scrollW={m['scrollW']}")
        marks = await mp.locator("mark").count()
        check("mobile text: marks есть", marks >= 2, f"{marks}")

        await mp.goto(BASE + "/dictionaries", wait_until="networkidle")
        await mp.wait_for_timeout(800)
        m = await page_metrics(mp)
        check("mobile dicts: нет overflow", not m["hOverflow"], f"scrollW={m['scrollW']}")

        if scan_id:
            await mp.goto(f"{BASE}/scan/{scan_id}", wait_until="networkidle")
            await mp.wait_for_timeout(2000)
            m = await page_metrics(mp)
            check("mobile scan: нет overflow", not m["hOverflow"], f"scrollW={m['scrollW']}")

        await browser.close()

    check("общее: нет JS-ошибок", len(js_errors) == 0, "; ".join(js_errors[:3]))

    fails = [r for r in results if not r[1]]
    print(f"\n=== {len(results) - len(fails)}/{len(results)} PASS, {len(fails)} FAIL ===")


asyncio.run(main())
