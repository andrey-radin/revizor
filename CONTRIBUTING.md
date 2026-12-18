# Contributing в «Ревизор»

Спасибо за интерес! Проект — локальный инструмент, issues и pull requests
приветствуются.

## Окружение

- Python 3.12+, Node.js 20+
- Установка и запуск — см. [README.md](README.md)

```bat
python -m venv .venv
.venv\Scripts\pip install -e ".[dev]"
.venv\Scripts\python -m playwright install chromium
cd frontend && npm install && cd ..
```

## Проверки перед PR

```bash
# Backend
.venv\Scripts\python -m pytest tests -x -q

# Frontend
cd frontend
npm run lint
npm run build
```

Браузерные тесты аудита требуют Chromium; без него они пропускаются.

## Конвенции

- **Язык**: код и комментарии — как в соседних файлах; тексты интерфейса — по-русски.
- **Бэкенд**: FastAPI + SQLAlchemy 2 async + SQLite. Эндпоинты в `app/api/`,
  бизнес-логика в `app/services/`, аудит в `app/audit/`, правила анализа в
  `app/analysis/`. Схемы — `app/schemas.py`.
- **Фронтенд**: React + Tailwind v4 + shadcn/ui. Токены в `frontend/src/index.css`
  (`@theme`), доменные компоненты в `src/components/ui-bits.tsx`, страницы в
  `src/pages/`.
- **Находка аудита** обязана иметь `check_id`, `family`, `verdict`, `evidence`.
  Для языкового замечания дополнительно `violation_type`, `confidence` и
  `norm_ref`, если применимо.
- **Новая проверка** должна иметь тесты на успешный случай, `needs_review` и
  `not_checked` (нет данных).
- **Безопасность**: не коммитить секреты, `.env`, `data/`, `app/static/`.
  Никаких внешних платных API — проект полностью локальный.

## Лицензия

Код под MIT — публикуя вклад, вы соглашаетесь с условиями [LICENSE](LICENSE).
