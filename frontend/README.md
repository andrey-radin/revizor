# Ревизор — frontend

React 19 + TypeScript + Vite 8 + Tailwind CSS v4 + shadcn/ui (new-york style).

## Команды

```bash
npm install        # зависимости
npm run dev        # dev-сервер :5173, проксирует /api -> http://127.0.0.1:8010
npm run build      # production-сборка в ../app/static (отдаётся FastAPI)
npm run lint       # oxlint
```

## Структура

- `src/App.tsx` — роуты внутри AppShell (sidebar + topbar)
- `src/components/AppShell.tsx` — layout: навигация, drawer на мобильных, футер лексикона
- `src/components/ui-bits.tsx` — доменные компоненты: StatusBadge, SeverityBadge, LawChips, ConfidenceMeter, ConfidenceFilter
- `src/components/ui/` — shadcn/ui примитивы (не редактировать без причины, обновляются через `npx shadcn add`)
- `src/pages/` — Dashboard, Scan (master-detail отчёт), Text (аннотированный текст), Dictionaries, Exceptions, Trademarks
- `src/lib/suggestions.ts` — карта русских замен для частых англицизмов (показывается в инспекторе)
- `src/api.ts` — axios-клиент `/api/v1`, SSE-стрим сканов
- `src/index.css` — Tailwind v4 `@theme` токены (тёмная тема, единственная)

## Конвенции

- Тёмная тема захардкожена (`forcedTheme="dark"` в main.tsx) — светлую не делаем.
- Цвета только через токены: `bg-card`, `text-muted-foreground`, `border-ok/40` и т.д. Не хардкодить hex в компонентах.
- Статусы/типы нарушений — только через мапы в `ui-bits.tsx` (не дублировать строки).
- Тексты интерфейса — на русском.
