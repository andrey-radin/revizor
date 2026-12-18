# Ревизор

Локальный аудитор сайтов на соответствие требованиям РФ: государственный язык,
согласия и трекеры, политика обработки данных, формы, реквизиты продавца и базовая
доступность. Работает на вашей машине — FastAPI + SQLite, без облака и без отправки
данных наружу.

[![Лицензия: MIT](https://img.shields.io/badge/license-MIT-059669)](LICENSE)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-047857)
![Node 20+](https://img.shields.io/badge/node-20%2B-047857)

## Что умеет

- **Аудит сайта** — один прогон проверяет стартовую страницу в браузере в трёх
  состояниях (до согласия, после «Принять», после «Отклонить»), обходит до 10 страниц
  и собирает находки по семействам: согласия и трекеры, политика и формы,
  реквизиты продавца, доступность, государственный язык.
- **Проверка языка** — обход сайта до 500 страниц по нормативным словарям
  (ФЗ-168, ст. 10.1 ЗоЗПП, ст. 5 ч. 5 ФЗ «О рекламе», ФЗ №53-ФЗ).
- **Проверка текста и файлов** — вставка текста, TXT/DOCX/PDF или одна веб-страница
  без обхода.
- **Отчёты** — группировка замечаний, доказательства, сравнение двух прогонов,
  экспорт XLSX/PDF, скриншоты состояний в PDF.
- **Локальность** — SQLite, никаких внешних платных API, значения cookie и storage
  не сохраняются.

## Скриншоты

| Главная | Аудит |
| --- | --- |
| ![Главная страница](docs/screenshots/dashboard.png) | ![Список аудитов](docs/screenshots/audit.png) |

| Отчёт аудита | Проверка текста |
| --- | --- |
| ![Отчёт аудита](docs/screenshots/audit-report.png) | ![Проверка текста](docs/screenshots/text-check.png) |

![Отчёт о проверке сайта](docs/screenshots/scan-report.png)

*Отчёт о проверке сайта: замечания, страницы, нормы права и уверенность.*

## Быстрый старт

Нужны Python 3.12+ и Node.js 20+. Docker не требуется.

```bat
:: 1. Зависимости Python
python -m venv .venv
.venv\Scripts\pip install -e ".[dev]"
.venv\Scripts\python -m playwright install chromium

:: 2. Фронтенд
cd frontend
npm install
npm run build
cd ..

:: 3. API + воркер в двух окнах
start.bat
```

Откройте http://127.0.0.1:8010. Для разработки интерфейса:
`cd frontend && npm run dev` (Vite на :5173, проксирует `/api` на :8010).

Без `start.bat`:

```bat
.venv\Scripts\python run.py          :: API на :8010
.venv\Scripts\python -m app.worker   :: очередь задач
```

## Как это работает

```mermaid
flowchart LR
    UI["React SPA"] --> API["FastAPI: REST + SSE"]
    API --> DB[("SQLite WAL")]
    API --> JOBS["Очередь jobs"]
    JOBS --> WORKER["Воркер"]
    WORKER --> HTTP["Scrapling: HTTP"]
    WORKER --> CHROME["Chromium / Playwright"]
    HTTP --> DB
    CHROME --> DB
```

Два входа с общим хранилищем:

- **Проверка сайта** (`app/scraper/`): BFS-обход с лимитами, извлечение текста и
  структуры, языковой движок (`app/analysis/`), строки замечаний в
  `violations`.
- **Аудит сайта** (`app/audit/`): браузерные прогоны согласия, ограниченный
  обход, реестр проверок и находки в `audit_findings`.

Подробные схемы, модель данных и правила добавления новой проверки —
в [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Семейства проверок аудита

| Семейство | Что проверяет | Норма |
| --- | --- | --- |
| `consent` | Баннер, трекеры и cookie до согласия, поведение «Принять»/«Отклонить» | 152-ФЗ |
| `privacy` | Ссылка на политику, её страница и разделы, согласие в формах, оферта | 152-ФЗ |
| `requisites` | Наименование, ИНН, ОГРН, адрес, контакты продавца | ст. 10.1 ЗоЗПП |
| `a11y` | `lang`, alt, подписи полей, имена кнопок, tabindex, h1 | WCAG 2.2 AA |
| `lang` | Иностранные слова, выражения и заимствования | ФЗ-168, 38-ФЗ, 53-ФЗ |

У каждой находки есть вердикт: `violation` (нарушение с доказательством),
`needs_review` (автоматически доказать нельзя), `not_checked` (проверить не удалось)
или `ok`. Инструмент — помощник, а не юридическое заключение.

## CLI аудита

```bat
.venv\Scripts\python -m app.audit https://example.ru --out audit-out
.venv\Scripts\python -m app.audit https://example.ru --out audit-out --mobile --headed
```

Отчёт `report.json` и PNG состояний сохраняются в указанный каталог.

## Конфигурация

Все переменные опциональны (см. [.env.example](.env.example)):
`PORT`, `DATABASE_URL`, `MAX_DEPTH_LIMIT`, `MAX_PAGES_LIMIT`, `MAX_FILE_SIZE_MB`,
`FETCH_TIMEOUT_S`, `PAGE_DELAY_S`, `MAX_CONCURRENCY`, `STEALTH_FALLBACK`,
`AUDIT_MAX_PAGES`, `AUDIT_RENDER_MODE`.

## Данные и приватность

- Приложение **не имеет аутентификации** и слушает только `127.0.0.1`. Не
  пробрасывайте порт наружу и не деплойте как сетевой сервис.
- База и вложения лежат локально в `data/` (SQLite WAL). Для резервной копии
  остановите приложение и скопируйте весь каталог `data/`.
- В отчётах намеренно нет значений cookie и localStorage/sessionStorage, а из
  сетевых запросов вырезаны query-параметры и фрагменты. Скриншоты состояний
  хранятся отдельными PNG в `data/audit-shots/` и удаляются вместе с аудитом.

## Структура проекта

```
app/
  api/          REST-эндпоинты (scans, audits, texts, references, dictionaries)
  analysis/     токенизатор, лексикон, правила языка
  audit/        снимок страницы, находки, реестр проверок, семейства аудита
  scraper/      BFS-краулер и извлечение текста из HTML
  services/     экспорт, кэши словарей, нормализация URL
  worker/       очередь задач SQLite
frontend/       React + TypeScript + Tailwind v4 + shadcn/ui
tests/          pytest: API, краулер, аудит, экспорт
```

## Тесты

```bat
.venv\Scripts\python -m pytest tests -x -q
cd frontend && npm run lint && npm run build
```

Браузерные тесты аудита требуют установленного Chromium и пропускаются без него.

## Вклад и лицензия

Issues и pull requests приветствуются — см. [CONTRIBUTING.md](CONTRIBUTING.md).
Код под [MIT](LICENSE) © Andrey Radin.
