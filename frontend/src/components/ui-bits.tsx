import { Badge } from "@/components/ui/badge";
import {
  Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue,
} from "@/components/ui/select";
import { cn } from "@/lib/utils";
import type { PageInfo, RenderMode } from "@/api";
import { renderModes } from "@/lib/checks";

const pageStatuses: Record<PageInfo["status"], string> = {
  ok: "Загружена", blocked: "Нет доступа", error: "Ошибка", skipped: "Пропущена",
};

export function PageStatus({ status }: { status: PageInfo["status"] }) {
  return <span>{pageStatuses[status] ?? status}</span>;
}

export function RenderModeSelect({ value, onChange }: { value: RenderMode; onChange: (mode: RenderMode) => void }) {
  return (
    <div className="flex min-w-0 flex-col gap-1 text-sm">
      <label htmlFor="render-mode">Режим загрузки</label>
      <Select value={value} onValueChange={mode => onChange(mode as RenderMode)}>
        <SelectTrigger id="render-mode" aria-describedby="mode-hint" className="w-full bg-background"><SelectValue /></SelectTrigger>
        <SelectContent><SelectGroup>
          {Object.entries(renderModes).map(([mode, label]) => <SelectItem key={mode} value={mode}>{label}</SelectItem>)}
        </SelectGroup></SelectContent>
      </Select>
      <span id="mode-hint" className="text-muted-foreground">{value === "standard" ? "Для динамических страниц" : value === "fast" ? "Без выполнения JavaScript" : "Все страницы в браузере"}</span>
    </div>
  );
}

// --- Статусы сканов ----------------------------------------------------------
const SCAN_STATUS: Record<string, { label: string; cls: string; dot: string }> = {
  queued:          { label: "В очереди", cls: "text-muted-foreground", dot: "bg-muted-foreground" },
  running:         { label: "Идёт проверка", cls: "text-primary", dot: "bg-primary" },
  pause_requested: { label: "Переход на паузу", cls: "text-warn", dot: "bg-warn" },
  stop_requested:  { label: "Остановка…", cls: "text-warn", dot: "bg-warn" },
  paused:          { label: "На паузе", cls: "text-warn", dot: "bg-warn" },
  completed:       { label: "Завершена", cls: "text-ok", dot: "bg-ok" },
  partial:         { label: "Частично", cls: "text-warn", dot: "bg-warn" },
  stopped:         { label: "Остановлена", cls: "text-muted-foreground", dot: "bg-muted-foreground" },
  failed:          { label: "Ошибка", cls: "text-bad", dot: "bg-bad" },
};

export function StatusBadge({ status, className }: { status: string; className?: string }) {
  const s = SCAN_STATUS[status] ?? { label: status, cls: "", dot: "bg-muted-foreground" };
  return (
    <span className={cn("inline-flex items-center gap-2 text-sm font-medium", s.cls, className)}>
      <span className={cn("size-1.5 rounded-full", s.dot)} />
      {s.label}
    </span>
  );
}

// --- Вердикты аудита ---------------------------------------------------------
const AUDIT_VERDICT: Record<string, { label: string; cls: string; dot: string }> = {
  violation:    { label: "Нарушение", cls: "text-bad", dot: "bg-bad" },
  needs_review: { label: "Нужна проверка", cls: "text-warn", dot: "bg-warn" },
  ok:           { label: "В порядке", cls: "text-ok", dot: "bg-ok" },
  not_checked:  { label: "Не проверено", cls: "text-muted-foreground", dot: "bg-muted-foreground" },
};

export function VerdictBadge({ verdict, className }: { verdict: string; className?: string }) {
  const v = AUDIT_VERDICT[verdict] ?? { label: verdict, cls: "", dot: "bg-muted-foreground" };
  return (
    <span className={cn("inline-flex items-center gap-2 text-sm font-medium", v.cls, className)}>
      <span className={cn("size-1.5 rounded-full", v.dot)} />
      {v.label}
    </span>
  );
}

// --- Типы нарушений ----------------------------------------------------------
const VIOLATION_TYPE: Record<string, { label: string; cls: string; dot: string }> = {
  foreign_word:          { label: "Иностранное слово", cls: "text-warn", dot: "bg-warn" },
  cyrillic_loanspelling: { label: "Заимствование кириллицей", cls: "text-warn", dot: "bg-warn" },
  unrecognized_word:     { label: "Слово не распознано", cls: "text-muted-foreground", dot: "bg-muted-foreground" },
  possible_trademark:    { label: "Возможный товарный знак", cls: "text-tm", dot: "bg-tm" },
  possible_name:         { label: "Возможное имя или название", cls: "text-tm", dot: "bg-tm" },
  foreign_phrase:        { label: "Иностранное выражение", cls: "text-warn", dot: "bg-warn" },
};

export function SeverityBadge({ type, className }: { type: string; className?: string }) {
  const t = VIOLATION_TYPE[type] ?? { label: type, cls: "", dot: "bg-muted-foreground" };
  return (
    <Badge variant="outline" className={cn("max-w-full shrink gap-1.5 rounded-md text-sm whitespace-normal", t.cls, className)}>
      <span className={cn("size-1.5 rounded-full", t.dot)} />
      {t.label}
    </Badge>
  );
}

export function TypeDot({ type, className }: { type: string; className?: string }) {
  const t = VIOLATION_TYPE[type];
  return <span className={cn("size-2 shrink-0 rounded-full", t?.dot ?? "bg-muted-foreground", className)} />;
}

// --- Правовые основания -------------------------------------------------------
export function LawChips({ normRef }: { normRef?: string | null }) {
  if (!normRef) return null;
  const parts = normRef.split(";").map((s) => s.trim()).filter(Boolean);
  return (
    <div className="flex flex-wrap gap-1.5">
      {parts.map((p) => (
        <span key={p} className="rounded-md bg-muted px-2 py-1 text-sm text-muted-foreground">
          {p}
        </span>
      ))}
    </div>
  );
}

// --- Уверенность --------------------------------------------------------------
export function ConfidenceMeter({ value, className }: { value: number; className?: string }) {
  const pct = Math.round(value * 100);
  const color = pct >= 60 ? "bg-ok" : pct >= 40 ? "bg-warn" : "bg-muted-foreground";
  return (
    <span className={cn("inline-flex items-center gap-2 text-sm text-muted-foreground tabular-nums", className)}>
      <span className="sr-only">Уверенность</span>
      <span className="h-1 w-14 overflow-hidden rounded-full bg-muted">
        <span className={cn("block h-full rounded-full", color)} style={{ width: `${pct}%` }} />
      </span>
      {pct}%
    </span>
  );
}

// --- Фильтр по уверенности ---------------------------------------------------
export function ConfidenceFilter({
  value, onChange,
}: { value: string; onChange: (v: string) => void }) {
  return (
    <Select value={value} onValueChange={onChange}>
      <SelectTrigger aria-label="Фильтр по уверенности программы" className="max-w-full">
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectGroup>
          <SelectItem value="all">Все замечания</SelectItem>
          <SelectItem value="40">Уверенность от 40%</SelectItem>
          <SelectItem value="60">Уверенность от 60%</SelectItem>
        </SelectGroup>
      </SelectContent>
    </Select>
  );
}

// --- Страница -----------------------------------------------------------------
export function PageHeader({ title, sub, children }: { title: string; sub?: string; children?: React.ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-start justify-between gap-4">
      <div className="min-w-0 flex-auto sm:flex-1">
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        {sub && <p className="mt-1.5 max-w-prose text-sm text-muted-foreground wrap-anywhere">{sub}</p>}
      </div>
      {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
    </div>
  );
}

// --- Пустое состояние ---------------------------------------------------------
export function EmptyState({ icon, title, hint }: { icon?: React.ReactNode; title: string; hint?: string }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 py-12 text-center">
      {icon}
      <div className="text-base font-medium">{title}</div>
      {hint && <div className="max-w-prose text-sm text-wrap text-muted-foreground">{hint}</div>}
    </div>
  );
}
