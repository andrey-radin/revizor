# AGENTS.md — Ревизор

Инструкции для AI-агентов и новых разработчиков. Читай первым.

## Что это

Локальный (zero-Docker) инструмент проверки сайтов, текстов и файлов на
соответствие требованиям к государственному языку РФ: ст. 10.1 ЗоЗПП
(с 01.03.2026), ст. 5 ч. 5 38-ФЗ «О рекламе», ФЗ №53-ФЗ. Детектор
иностранных слов и англицизмов без кириллического сопровождения.

## Стек

- **Backend**: Python 3.12+, FastAPI, SQLAlchemy 2 (async), SQLite (WAL),
  Scrapling (curl_cffi + StealthyFetcher fallback), pymorphy3.
- **Frontend**: React 19, TypeScript, Vite 8, Tailwind CSS v4, shadcn/ui
  (new-york), sonner, lucide-react.
- **Без Docker, Redis, Postgres** — очередь задач это таблица `jobs` в SQLite,
  воркер — отдельный процесс `python -m app.worker`.

## Команды

```bash
# Backend
.venv\Scripts\python run.py            # API на :8010 (порт — app/config.py)
.venv\Scripts\python -m app.worker     # воркер сканирований (обязателен для сканов)
.venv\Scripts\python -m pytest tests -x -q

# Frontend
cd frontend
npm run dev        # :5173, прокси /api -> :8010
npm run build      # сборка в ../app/static (отдаётся FastAPI)
npm run lint       # oxlint
```

Полный запуск: `start.bat` (Windows) — два окна: API + worker.

## Карта кода

```
app/
  main.py            # FastAPI app, SPA-fallback (serve ../app/static), CORS
  config.py          # pydantic-settings, все env-переменные здесь
  models.py          # SQLAlchemy: Job, Scan, Page, Violation, LexiconEntry,
                     # DictionaryMeta, Trademark, GlobalException,
                     # AuditRun, AuditFinding
  db.py              # engine, SessionLocal, init_db (create_all + seed словарей)
  jobs.py            # SQLite-очередь: enqueue/claim_next/finish_job
  api/
    scans.py         # CRUD сканов, /grouped (SQL-агрегация), /violations,
                     # /stream (SSE), pause/resume/stop, export xlsx|pdf
    audits.py        # /audits: запуск, список, детали, diff, экспорт, скриншоты
    texts.py         # POST /check_text, /check_text/upload (txt/docx/pdf)
    references.py    # /references/trademarks, /references/exceptions (CRUD)
    dictionaries.py  # GET /dictionaries, POST /dictionaries/reload
    health.py        # /health, /stats (дашборд-агрегаты)
  analysis/
    tokenizer.py     # tokenize -> [{raw_text, normal_form, language_hint,
                     #               start, end, is_known}]
    lexicon.py       # Lexicon: normal_form -> {sources, is_foreign}
    engine.py        # analyze_text -> Finding[]; нормы права в константах
    text.py          # is_russian_text (общий для сканера и аудита)
  audit/              # фундамент аудита и семейства проверок
    snapshot.py      # PageSnapshot: текст, структура, сеть, cookie, storage,
                     # service workers, скриншот
    finding.py       # AuditFinding: verdict (violation/ok/needs_review/not_checked)
    registry.py      # Check-протокол + CheckRegistry по capabilities
    trackers.py      # каталог известных трекеров, сторонние домены
    consent.py       # наблюдения pre/accept/reject, дифф трекеров, находки
    crawl.py         # ограниченный BFS по сайту; standard рендерит динамику,
                     # robots.txt учитывается для обычных ссылок
    checks/          # lang, privacy (политика, формы, оферта), requisites,
                     # accessibility (WCAG-эвристики)
    site.py          # проверки по страницам, дедупликация и сводка семейств
    diff.py          # сравнение двух прогонов по check_id и вердиктам
    browser.py       # Playwright: три чистых контекста, поиск баннера и клики
    runner.py        # прогон в воркере: находки, статистика, скриншоты на диск
  scraper/site_scan.py  # BFS-краулер: sitemap-first, fetch fallback,
                        # crawler_state в БД (resume), Semaphore-лимиты
  services/
    lexicon_cache.py # процессный кэш лексикона (API-процесс)
    references.py    # кэш ТЗ/исключений
    text_check.py    # check_text, extract_text_from_file
    export.py        # XLSX (openpyxl) / PDF (reportlab, кириллица) отчёты;
                     # аудит: наблюдения в оба формата, скриншоты в PDF
  worker/__main__.py # цикл: claim job -> scan_site | site_audit -> finish
frontend/src/
  App.tsx / components/AppShell.tsx  # layout, роуты
  components/ui-bits.tsx             # StatusBadge, SeverityBadge, VerdictBadge,
                                     # LawChips, ConfidenceMeter — ЕДИНСТВЕННОЕ
                                     # место маппинга статусов/типов в UI
  pages/                             # Dashboard, ScanPage (master-detail),
                                     # AuditPage, AuditDetailPage,
                                     # TextPage (AnnotatedText), Dictionaries,
                                     # Exceptions, Trademarks
  api.ts                             # axios + EventSource, все типы
  lib/format.ts                      # fmtNum/fmtDate/hostOf
  lib/suggestions.ts                 # карта русских замен для англицизмов
  lib/utils.ts                       # cn()
scripts/
  download_dicts.py / pdl.py         # PDF словарей с ruslang.ru
  pdf_to_md.py / convert_tolkovy.py  # PDF -> Markdown
  build_lexicon.py                   # md -> LexiconEntry в SQLite
  import_lexicon.py                  # ручной импорт CSV/TSV/JSON
  qa_*.py                            # playwright QA-прогоны (dev-инструменты)
tests/                               # pytest: engine + API (9 тестов)
data/dicts/                          # PDF + .md словарей (gitignored, ~200 МБ)
```

## Ключевые инварианты

- **Finding** всегда: `word, normal_form, violation_type, confidence,
  norm_ref, context, position` (+`start/end` в API). `norm_ref` — ссылка на
  норму закона, показывается в UI чипами.
- **violation_type**: `foreign_word`, `cyrillic_loanspelling`,
  `unrecognized_word`, `possible_trademark`.
- Лексикон грузится в память при старте worker'а; после
  `scripts/build_lexicon.py` нужен **рестарт worker'а** (в API — кнопка
  «Перезагрузить лексикон»).
- Исключения и ТЗ меняются через API — кэши инвалидируются автоматически
  (`references.invalidate()`), лексикон — нет.
- Скан-состояние — в `scans.stats` + `scans.crawler_state`, джобы — в `jobs`.
  Не хранить состояние скана в памяти процесса.
- Фронт общается только через `/api/v1`; SPA-fallback в `main.py` защищён
  от path traversal — не убирать `resolve()/relative_to()`.

## Безопасность

- **Нет аутентификации by design** — приложение биндится на 127.0.0.1.
  Не пробрасывать порт наружу и не деплоить как сервис.
- Секретов в проекте нет и быть не должно: `.env`, `data/`, `app/static/`,
  `node_modules/` в .gitignore.

## Лицензия

MIT. Авторы — Andrey Radin и контрибьюторы.
