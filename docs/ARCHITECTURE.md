# Архитектура «Ревизор»

Локальное приложение: один процесс API, один процесс воркера и SQLite. Никаких
внешних сервисов, кроме самих проверяемых сайтов.

## Компоненты

```mermaid
flowchart LR
    UI["React SPA<br/>Vite + Tailwind + shadcn/ui"] --> API["FastAPI<br/>REST + SSE"]
    API --> DB[("SQLite WAL")]
    API --> JOBS["Таблица jobs"]
    JOBS --> WORKER["Воркер"]
    WORKER --> HTTP["Scrapling<br/>HTTP-загрузка"]
    WORKER --> CHROME["Chromium<br/>Playwright"]
    HTTP --> DB
    CHROME --> DB
```

- `app/api/` — REST-эндпоинты и SSE-прогресс.
- `app/worker/` — поллинг очереди `jobs` и исполнение задач.
- `app/scraper/` — BFS-краулер сайта и извлечение текста из HTML.
- `app/audit/` — аудит: снимки страниц, проверки, находки.
- `app/analysis/` — языковой движок и лексикон.
- `frontend/` — SPA, собирается в `app/static/`.

## Проверка сайта

```mermaid
flowchart TD
    URL["URL + лимиты"] --> QUEUE["sitemap + BFS-очередь"]
    QUEUE --> FETCH["Загрузка страницы"]
    FETCH -->|HTTP| HTML["HTML"]
    FETCH -->|динамика| RENDER["Chromium: выполнить JS"]
    RENDER --> HTML
    HTML --> EXTRACT["extract_html: текст, ссылки, блоки, code ranges"]
    EXTRACT --> RU{"Русский текст?"}
    RU -->|нет| SKIP["skipped: non_russian"]
    RU -->|да| ENGINE["analyze_text + нормативный лексикон"]
    ENGINE --> VIOL["Violation: слово, тип, уверенность, норма"]
    VIOL --> DB[("scans / pages / violations")]
    SKIP --> DB
    DB --> REPORT["Группировка, diff, XLSX/PDF"]
```

Состояние обхода хранится в `scans.crawler_state`, поэтому проверку можно
приостановить и продолжить после рестарта процесса.

## Аудит сайта

```mermaid
flowchart TD
    URL["Стартовый URL"] --> BR["Браузер: 3 чистых контекста<br/>pre / accept / reject"]
    BR --> SNAP["PageSnapshot<br/>HTML, текст, сеть, cookie, storage, скриншот"]
    SNAP --> CONSENT["Проверки согласия:<br/>баннер, трекеры, отказ"]
    SNAP --> PRIO["Приоритетные ссылки:<br/>политика, контакты"]
    PRIO --> CRAWL["Ограниченный обход<br/>до 10 страниц, robots.txt"]
    CRAWL --> PAGES["Снимки страниц"]
    PAGES --> STATIC["Статические проверки:<br/>политика, формы, оферта,<br/>реквизиты, доступность"]
    PAGES --> LANG["Языковая проверка<br/>ФЗ-168"]
    PAGES --> POLICY["Проверка страницы политики"]
    CONSENT --> FINDING["AuditFinding<br/>вердикт + доказательство"]
    STATIC --> FINDING
    LANG --> FINDING
    POLICY --> FINDING
    FINDING --> REPORT["Отчёт, diff с прошлым прогоном,<br/>XLSX/PDF со скриншотами"]
```

Ключевые решения:

- **Три чистых контекста.** Трекеры, запущенные после клика, не смешиваются с
  запущенными до него. Для каждого состояния свой профиль браузера.
- **Один снимок на страницу.** `PageSnapshot` несёт всё, что нужно проверкам:
  текст, структуру, HTML, сетевые запросы, cookie (только имена), storage
  (только ключи), service workers и скриншот.
- **Проверки не ходят в сеть сами.** Они получают снимок и возвращают находки.
- **Возможности проверки.** `Capability.STATIC` (HTML/текст), `BROWSER`
  (исполненный DOM и сеть), `CONSENT` (интерактивные прогоны). Реестр запускает
  только те проверки, для которых в прогоне есть возможности.

## Модель находки

```mermaid
flowchart LR
    SNAP["PageSnapshot"] --> REG["CheckRegistry"]
    REG --> CHECK["Check<br/>id, family, capabilities"]
    CHECK --> F["AuditFinding<br/>check_id, family, verdict"]
    F --> DB[("audit_findings")]
    DB --> UI["Сводка по семействам,<br/>фильтры, экспорт"]
```

| Вердикт | Смысл |
| --- | --- |
| `violation` | Нарушение подтверждено доказательством |
| `needs_review` | Автоматически доказать нельзя, нужен человек |
| `not_checked` | Проверить не удалось (доступ, таймаут, нет HTML) |
| `ok` | Проверено, проблемы не найдены |

Каждая находка содержит `check_id`, `family`, `severity`, `title`, `subject`,
`detail`, `norm_ref` и `evidence` (JSON с доменами, селекторами, счётчиками).

## Модель данных

```mermaid
erDiagram
    JOBS ||--o| SCANS : "запускает"
    JOBS ||--o| AUDIT_RUNS : "запускает"
    SCANS ||--o{ PAGES : "содержит"
    SCANS ||--o{ VIOLATIONS : "содержит"
    PAGES ||--o{ VIOLATIONS : "откуда"
    AUDIT_RUNS ||--o{ AUDIT_FINDINGS : "содержит"
```

- `scans` / `pages` / `violations` — языковая проверка сайта.
- `audit_runs` / `audit_findings` — аудит; наблюдения и сводки хранятся в
  `audit_runs.stats`, скриншоты — отдельными PNG на диске.
- `jobs` — SQLite-очередь вместо Redis/Celery.
- `lexicon`, `dictionaries`, `trademarks`, `exceptions` — справочники.

## Приватность

- Значения cookie и storage не сохраняются: только имена и ключи.
- Из сетевых запросов вырезаются query-параметры и фрагменты адресов.
- Скриншоты и база лежат локально; аутентификации нет by design, поэтому
  приложение слушает только `127.0.0.1`.

## Добавление новой проверки

1. Создайте класс в `app/audit/checks/` с `id`, `family`, `capabilities` и
   методом `run(snapshot) -> list[AuditFinding]`.
2. Зарегистрируйте его в `run_static_checks` (`app/audit/checks/__init__.py`)
   или в соответствующем прогоне, если нужны `BROWSER`/`CONSENT`.
3. Добавьте тесты: успешный случай, спорный (`needs_review`) и отсутствие данных
   (`not_checked`).
4. Обновите таблицу семейств в README, если появилось новое семейство.

## API

Основные маршруты (`/api/v1`):

- `POST /scans`, `GET /scans/{id}`, `/grouped`, `/violations`, `/diff`, `/export`,
  `/stop`, `/pause`, `/resume` — проверка сайта.
- `POST /audits`, `GET /audits`, `/audits/{id}`, `/diff`, `/export`,
  `/screenshots/{state}`, `/stop` — аудит.
- `POST /check_text`, `/check_text/upload`, `/check_url` — текст и файлы.
- `GET /references/trademarks`, `/exceptions`, `GET /dictionaries` — справочники.
- `GET /health`, `/stats` — состояние и сводка.
