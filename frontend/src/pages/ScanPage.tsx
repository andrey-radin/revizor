import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuGroup, DropdownMenuItem, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger,
} from "@/components/ui/dialog";
import {
  Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue,
} from "@/components/ui/select";
import {
  addException, deleteScan, errDetail, exportScanUrl, getScan, getScanDiff, listScans,
  openScanStream, pauseScan, resumeScan, scanGrouped, scanViolations, stopScan,
  startScan, unscheduleScan, type PageInfo, type RenderMode, type Scan, type ScanDetail, type ScanDiff, type ScanGroupedItem,
  type Violation,
} from "@/api";
import {
  ConfidenceFilter, ConfidenceMeter, LawChips, PageStatus, RenderModeSelect, SeverityBadge, StatusBadge, TypeDot,
} from "@/components/ui-bits";
import { ACTIVE_STATUSES, confidenceThreshold, isPossibleName, renderModes, reportStatus } from "@/lib/checks";
import { suggestionFor } from "@/lib/suggestions";
import { cn } from "@/lib/utils";
import { fmtDate, fmtNum, hostOf } from "@/lib/format";

export default function ScanPage() {
  const { id } = useParams();
  return id ? <Report key={id} id={id} /> : <p role="alert">Не указан номер проверки.</p>;
}

function isLive(status: string) {
  return ACTIVE_STATUSES.includes(status) && status !== "paused";
}

function Report({ id }: { id: string }) {
  const nav = useNavigate();
  const [scan, setScan] = useState<ScanDetail | null>(null);
  const [results, setResults] = useState<{ grouped: ScanGroupedItem[]; examples: Violation[] } | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [revision, setRevision] = useState(0);

  function reload() {
    setError("");
    setResults(null);
    setRevision(n => n + 1);
  }

  useEffect(() => {
    let disposed = false;
    let stream: EventSource | undefined;
    async function load() {
      try {
        const detail = await getScan(id);
        if (disposed) return;
        setScan(detail);
        if (!isLive(detail.status)) {
          const [grouped, examples] = await Promise.all([scanGrouped(id), scanViolations(id)]);
          if (!disposed) setResults({ grouped, examples });
          return;
        }
        stream = openScanStream(id, event => {
          if (disposed) return;
          if (!isLive(event.status)) {
            stream?.close();
            void load();
            return;
          }
          setScan(prev => prev && ({
            ...prev, status: event.status,
            stats: {
              ...prev.stats, pages_processed: event.pages_crawled,
              total_violations: event.violations_count, last_url: event.current_url,
            },
          }));
        });
        stream.onerror = () => {
          stream?.close();
          if (!disposed) setError("Связь прервалась. Данные о ходе проверки могут устареть.");
        };
      } catch (e) {
        if (!disposed) setError(errDetail(e, "Не удалось загрузить отчёт."));
      }
    }
    void load();
    return () => {
      disposed = true;
      stream?.close();
    };
  }, [id, revision]);

  async function act(fn: () => Promise<unknown>, remove = false) {
    setBusy(true);
    try {
      await fn();
      if (remove) nav("/");
      else reload();
    } catch (e) {
      toast.error(errDetail(e, "Не удалось выполнить действие. Попробуйте ещё раз."));
    } finally {
      setBusy(false);
    }
  }

  const retry = error && (
    <Card className="items-start gap-3 p-5">
      <p role="alert">{error}</p>
      <Button onClick={reload}>Загрузить снова</Button>
    </Card>
  );
  if (!scan) return retry || (
    <div role="status" className="space-y-4">
      <span>Загружаем отчёт…</span>
      <Skeleton className="h-24 w-full" />
      <Skeleton className="h-64 w-full" />
    </div>
  );

  const { stats, pages } = scan;
  const status = reportStatus(scan);
  const live = isLive(status);
  const done = stats?.pages_processed ?? pages.length;
  const total = stats?.total_violations;
  const chars = stats?.chars_analyzed;

  return (
    <div className="min-w-0 space-y-6 text-base [overflow-wrap:anywhere]">
      <header className="space-y-4">
        <div>
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="text-2xl font-semibold tracking-tight">{hostOf(scan.url)}</h1>
            <span role="status"><StatusBadge status={status} className="text-sm" /></span>
          </div>
          <p className="mt-1 text-sm text-muted-foreground">{scan.url}</p>
          <p className="mt-1 text-sm text-muted-foreground">
            Проверка от {fmtDate(scan.created_at)} · Глубина переходов: {scan.max_depth} · Лимит страниц: {fmtNum(scan.max_pages)}
            {scan.render_mode && ` · Режим: ${renderModes[scan.render_mode]}`}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {status === "running" && <Button disabled={busy} onClick={() => act(() => pauseScan(id))}>Приостановить</Button>}
          {status === "paused" && <Button disabled={busy} onClick={() => act(() => resumeScan(id))}>Продолжить проверку</Button>}
          {ACTIVE_STATUSES.includes(status) && (
            <Button variant="outline" disabled={busy || !live || status.endsWith("_requested")} onClick={() => act(() => stopScan(id))}>Остановить</Button>
          )}
          {!ACTIVE_STATUSES.includes(status) && <RepeatScan scan={scan} />}
          {status !== "failed" && !ACTIVE_STATUSES.includes(status) && <Comparison scan={scan} />}
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="outline" disabled={busy}>Ещё</Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuGroup>
                {!!results?.grouped.length && (
                  <>
                    <DropdownMenuItem asChild>
                      <a href={exportScanUrl(id, "xlsx")}>Скачать XLSX</a>
                    </DropdownMenuItem>
                    <DropdownMenuItem asChild>
                      <a href={exportScanUrl(id, "pdf")}>Скачать PDF</a>
                    </DropdownMenuItem>
                  </>
                )}
                <DropdownMenuItem className="text-bad" onSelect={() => {
                  if (confirm(`Удалить проверку ${scan.url} и все её результаты? Восстановить их не получится.`)) {
                    void act(() => deleteScan(id), true);
                  }
                }}>Удалить проверку</DropdownMenuItem>
              </DropdownMenuGroup>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </header>

      <Card className="gap-4 p-4 sm:p-5">
        <h2 className="text-xl font-semibold">Охват проверки</h2>
        <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
          {[
            ...live ? [] : [["Найдено страниц", countOf(stats?.total_discovered)]],
            ["Обработано", fmtNum(done)],
            ...live ? [] : [
              ["Загружено", countOf(stats?.pages_loaded)],
              ["Проанализировано", countOf(stats?.pages_analyzed)],
              ["С ошибками", countOf(stats?.pages_failed)],
              ["Пропущено", countOf(stats?.pages_skipped)],
              ["Примерно слов", chars ? fmtNum(Math.round(chars / 6)) : "—"],
            ],
            ["Замечаний", status === "failed" && !total ? "—" : countOf(total)],
          ].map(([label, value]) => (
            <div key={label}>
              <dt className="text-sm text-muted-foreground">{label}</dt>
              <dd className="mt-1 text-2xl font-semibold tabular-nums">{value}</dd>
            </div>
          ))}
        </dl>
        {status === "partial" && <p className="text-warn">Сайт проверен частично. Результаты относятся только к проанализированным страницам.</p>}
        {stats?.limit_reached && <p className="text-warn">Достигнут лимит страниц ({fmtNum(scan.max_pages)}). Остальные адреса могли не попасть в отчёт.</p>}
        {stats?.sitemap_timeout && <p className="text-warn">Карта сайта не ответила вовремя. Для обхода использованы ссылки со страниц.</p>}
        {!live && stats?.pages_analyzed == null && <p className="text-sm text-muted-foreground">Число проанализированных страниц не сохранено. Прочерк означает, что данных нет.</p>}
        {!live && <SkipReasons pages={pages} />}
        {(live || status === "paused") && (
          <div className="space-y-2 text-sm text-muted-foreground">
            <Progress aria-label="Доля обработанных страниц от лимита" value={Math.min(100, done / Math.max(scan.max_pages, 1) * 100)} />
            {stats?.last_url && <p>Последняя страница: {stats.last_url}</p>}
            {live && <p>Список слов появится после завершения или приостановки проверки.</p>}
            {status === "paused" && <p>Чтобы остановить проверку, сначала возобновите её.</p>}
          </div>
        )}
        {!!stats?.rescan_hours && (
          <div className="flex flex-wrap items-center gap-2 border-t pt-3 text-sm">
            Повторная проверка каждые {stats.rescan_hours} ч
            <Button variant="outline" disabled={busy} onClick={() => act(async () => {
              await unscheduleScan(id);
              toast.success("Автопроверка отключена");
            })}>Отключить автопроверку</Button>
          </div>
        )}
      </Card>
      {(stats?.error || status === "failed") && (
        <p role="alert" className="rounded-lg border p-4">{stats?.pages_analyzed === 0 ? "Не удалось проанализировать ни одной страницы." : "Проверку не удалось завершить."} {stats?.error}</p>
      )}
      {retry || (!live && (
        !results ? <p role="status">Загружаем слова и примеры…</p> : results.grouped.length ? (
          <Words {...results} />
        ) : status !== "failed" && (
          <Card role="status" className="p-6">
            {(total ?? 0) > 0 ? "Список слов недоступен. Обновите страницу, чтобы повторить запрос."
              : !stats?.pages_analyzed ? "В отчёте нет замечаний. Подтвердить, что текст был проверен, нельзя."
              : status === "completed" ? "В проверенном тексте не найдено слов, которые стоит уточнить."
              : "В доступной части отчёта пока нет совпадений."}
          </Card>
        )
      ))}
      {!!pages.length && <Pages pages={pages} />}
    </div>
  );
}

function countOf(value?: number) {
  return value == null ? "—" : fmtNum(value);
}

function RepeatScan({ scan }: { scan: Scan }) {
  const navigate = useNavigate();
  const [mode, setMode] = useState<RenderMode>(scan.render_mode ?? "standard");
  const [busy, setBusy] = useState(false);
  async function repeat() {
    setBusy(true);
    try {
      const next = await startScan(scan.url, scan.max_pages, scan.max_depth, undefined, mode);
      navigate(`/scan/${next.id}`);
    } catch (e) {
      toast.error(errDetail(e, "Не удалось повторить проверку."));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Dialog>
      <DialogTrigger asChild><Button variant="outline" disabled={busy}>Повторить проверку</Button></DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Повторить проверку</DialogTitle>
          <DialogDescription className="wrap-anywhere">Разовая проверка {scan.url} · до {fmtNum(scan.max_pages)} стр. · глубина {scan.max_depth}</DialogDescription>
        </DialogHeader>
        <RenderModeSelect value={mode} onChange={setMode} />
        <Button onClick={repeat} disabled={busy}>{busy ? "Запускаем…" : "Запустить проверку"}</Button>
      </DialogContent>
    </Dialog>
  );
}

const locations: Record<string, string> = {
  header: "Шапка", footer: "Подвал", nav: "Навигация", form: "Форма", main: "Основной текст", other: "Другой блок",
};

function groupKey(item: ScanGroupedItem) {
  return `${item.normal_form}|${item.violation_type}`;
}

function Words({ grouped, examples }: { grouped: ScanGroupedItem[]; examples: Violation[] }) {
  const [minConf, setMinConf] = useState("all");
  const [key, setKey] = useState("");
  const threshold = confidenceThreshold(minConf);
  const visible = grouped.filter(g => g.confidence * 100 >= threshold);
  const selected = visible.find(g => groupKey(g) === key) ?? visible[0];
  return (
    <section className="space-y-3" aria-labelledby="words-title">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 id="words-title" className="text-xl font-semibold">Слова и выражения для проверки</h2>
          <p role="status" className="text-sm text-muted-foreground">Показано групп: {fmtNum(visible.length)} из {fmtNum(grouped.length)}</p>
        </div>
        <ConfidenceFilter value={minConf} onChange={setMinConf} />
      </div>
      {!selected ? (
        <Card className="items-start gap-3 p-5">
          Для выбранного уровня уверенности нет совпадений.
          <Button variant="outline" onClick={() => setMinConf("all")}>Показать все слова</Button>
        </Card>
      ) : (
        <div className="grid min-w-0 grid-cols-1 items-start gap-4 lg:grid-cols-[minmax(14rem,32%)_minmax(0,1fr)]">
          <Card className="gap-0 overflow-hidden p-0">
            <div className="flex justify-between border-b bg-muted/40 px-4 py-3 text-sm text-muted-foreground">
              <span>Слово</span><span>Совпадений</span>
            </div>
            <div className="max-h-[32dvh] divide-y overflow-y-auto md:max-h-[65dvh]" role="radiogroup" aria-label="Выбор слова">
              {visible.map(g => (
                <label key={groupKey(g)} className={cn(
                  "relative",
                  "flex min-h-12 cursor-pointer items-center gap-3 px-4 py-3 hover:bg-muted/60 has-focus-visible:inset-ring-2 has-focus-visible:inset-ring-primary",
                  g === selected && "bg-primary/10 text-primary inset-shadow-[3px_0_0_var(--primary)] hover:bg-primary/10",
                )}>
                  <input className="sr-only" type="radio" name="report-word" checked={g === selected}
                    onChange={e => {
                      setKey(groupKey(g));
                      e.currentTarget.parentElement?.scrollIntoView({ block: "nearest" });
                    }} />
                  <TypeDot type={g.violation_type} />
                  <span className="min-w-0 flex-1 font-medium">
                    {g.word}
                    {g.page_count > 1 && <span className="block text-sm font-normal text-muted-foreground">На {fmtNum(g.page_count)} стр. {g.locations?.map(l => locations[l] ?? l).join(", ")}</span>}
                    {g.normal_form !== g.word.toLowerCase() && <span className="block text-sm font-normal text-muted-foreground">{g.normal_form}</span>}
                  </span>
                  <span className="text-sm tabular-nums"><span className="sr-only">Совпадений: </span>{fmtNum(g.count)}</span>
                </label>
              ))}
            </div>
          </Card>
          <WordDetails key={groupKey(selected)} item={selected} examples={examples} />
        </div>
      )}
    </section>
  );
}

function WordDetails({ item, examples }: { item: ScanGroupedItem; examples: Violation[] }) {
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [limit, setLimit] = useState(10);
  const suggestion = suggestionFor(item.normal_form);
  const matches = examples.filter(v => v.normal_form === item.normal_form && v.violation_type === item.violation_type);
  const fragments = matches.length || !item.example_context ? matches : [{
    id: "example", page_url: item.example_url, context: item.example_context, word: item.word, location: null,
  }];

  async function exclude() {
    setSaving(true);
    try {
      await addException(item.normal_form);
      setSaved(true);
      toast.success(`«${item.normal_form}» добавлено в исключения`);
    } catch (e) {
      toast.error(errDetail(e, "Не удалось добавить исключение"));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Card className="min-w-0 gap-4 p-4 sm:p-5">
      <div className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-lg font-semibold">{item.word}</h3>
          <SeverityBadge type={item.violation_type} className="text-sm" />
        </div>
        {item.normal_form !== item.word.toLowerCase() && <p className="text-sm text-muted-foreground">Начальная форма: {item.normal_form}</p>}
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-muted-foreground">
          <span>Страниц: {fmtNum(item.page_count)}</span>
          <span>Совпадений: {fmtNum(item.count)}</span>
          <span className="inline-flex items-center gap-2">Уверенность <ConfidenceMeter value={item.confidence} className="text-sm" /></span>
        </div>
      </div>
      {!!item.locations?.length && <div className="rounded-lg bg-muted px-4 py-3 text-sm">
        <p>{item.page_count > 1 ? `Повторяется на ${fmtNum(item.page_count)} стр.` : "Расположение"} · {item.locations.map(l => locations[l] ?? l).join(", ")}</p>
        {!!item.repeated_pages && <p className="mt-1 text-muted-foreground">
          На {fmtNum(item.repeated_pages)} стр. совпадают текст и структура блока. Проверьте общий шаблон сайта.
        </p>}
      </div>}
      {suggestion && <div className="rounded-lg bg-primary/5 px-4 py-3">
        <p className="text-sm text-muted-foreground">{isPossibleName(item.violation_type) ? "Вариант замены, если это не имя или название" : "Возможная замена"}</p>
        <p className="font-semibold text-primary">{suggestion}</p>
      </div>}
      <div>
        <h4 className="font-semibold">Примеры на сайте</h4>
        <p className="text-sm text-muted-foreground">Показано: {fmtNum(Math.min(limit, fragments.length))} из {fmtNum(item.count)}</p>
        <ul className="divide-y">
          {fragments.slice(0, limit).map(v => (
            <li key={v.id} className="space-y-1 py-3">
              <p className="text-base leading-7"><ContextWithMark context={v.context} word={v.word} /></p>
              {v.location && <p className="text-sm text-muted-foreground">{locations[v.location] ?? v.location}</p>}
              {v.page_url && <Source url={v.page_url} />}
            </li>
          ))}
        </ul>
        {limit < fragments.length ? (
          <Button variant="outline" onClick={() => setLimit(n => n + 10)}>Показать ещё примеры</Button>
        ) : fragments.length < item.count && <p className="text-sm text-muted-foreground">Других примеров в загруженных данных нет.</p>}
      </div>
      {item.norm_ref && <div className="space-y-2 border-t pt-4">
        <h4 className="text-sm text-muted-foreground">Связанные нормы закона</h4>
        <LawChips normRef={item.norm_ref} />
      </div>}
      <div className="space-y-2 border-t pt-4">
        <Button variant="outline" disabled={saving || saved} onClick={exclude} aria-describedby="exception-note">
          {saved ? "Добавлено в исключения" : saving ? "Добавляем…" : "Добавить в исключения"}
        </Button>
        <p id="exception-note" className="text-sm text-muted-foreground">В следующих проверках всех сайтов сервис будет пропускать «{item.normal_form}».</p>
      </div>
    </Card>
  );
}

function ContextWithMark({ context, word }: { context: string; word: string }) {
  if (!context) return "Фрагмент текста недоступен.";
  const idx = context.toLowerCase().indexOf(word.toLowerCase());
  if (idx < 0) return context;
  return <>
    {context.slice(0, idx)}
    <mark className="rounded bg-primary/10 px-0.5 font-semibold text-primary">{context.slice(idx, idx + word.length)}</mark>
    {context.slice(idx + word.length)}
  </>;
}

function Source({ url }: { url: string }) {
  return /^https?:\/\//i.test(url) ? (
    <a className="text-sm text-primary underline underline-offset-4" href={url} target="_blank" rel="noreferrer">
      {url}<span className="sr-only"> (в новой вкладке)</span>
    </a>
  ) : <span className="text-sm">{url}</span>;
}

const reasons: Record<string, string> = {
  empty_text: "Нет доступного текста",
  non_russian: "Текст не на русском языке",
  timeout: "Истекло время ожидания",
  http_403: "Сервер запретил доступ (HTTP 403)",
  http_404: "Страница не найдена (HTTP 404)",
  http_429: "Слишком много запросов (HTTP 429)",
  non_html: "Документ не в формате HTML",
  fetch_error: "Не удалось загрузить страницу",
  render_error: "Не удалось открыть страницу в браузере",
  browser_unavailable: "Браузер Chromium недоступен",
  analysis_error: "Не удалось проанализировать текст",
  blocked: "Доступ заблокирован",
};

function reasonFor(page: PageInfo) {
  const reason = page.skipped_reason;
  if (!reason) return page.http_status != null && page.http_status >= 400 ? `HTTP ${page.http_status}` : "Причина не сохранена";
  const label = reasons[reason] ?? reason.replace(/^http_(\d+)$/, "HTTP $1");
  if (page.status === "ok" && page.fetch_engine === "browser") {
    return `Проверен доступный текст страницы. Загрузка могла завершиться не полностью. ${label}`;
  }
  return page.status === "ok" ? `Проверен только исходный HTML. ${label}` : label;
}

function SkipReasons({ pages }: { pages: PageInfo[] }) {
  const counts = new Map<string, number>();
  for (const page of pages) {
    if (page.status === "ok" && !page.skipped_reason) continue;
    const reason = reasonFor(page);
    counts.set(reason, (counts.get(reason) ?? 0) + 1);
  }
  if (!counts.size) return null;
  return (
    <details className="border-t pt-3 text-sm">
      <summary className="w-fit font-medium text-primary">Причины пропусков и ошибок</summary>
      <ul className="mt-2 space-y-1">
        {Array.from(counts, ([reason, count]) => <li key={reason}>{reason} — {fmtNum(count)} стр.</li>)}
      </ul>
      <a href="#pages-title" className="mt-2 inline-block text-primary underline underline-offset-4">К списку страниц</a>
    </details>
  );
}

function PageDiagnostics({ page }: { page: PageInfo }) {
  const details = [
    page.fetch_engine && `Загрузка через ${page.fetch_engine}`,
    page.http_status != null && `HTTP ${page.http_status}`,
    page.elapsed_ms != null && `${fmtNum(page.elapsed_ms)} мс`,
    page.links_count != null && `Ссылок: ${fmtNum(page.links_count)}`,
  ].filter(Boolean);
  if (!details.length && !page.skipped_reason) return null;
  return (
    <details className="text-sm lg:col-span-2">
      <summary className="w-fit text-primary">{page.skipped_reason ? reasonFor(page) : "Диагностика загрузки"}</summary>
      <p className="mt-1 text-muted-foreground">{details.length ? details.join(" · ") : "Подробности загрузки не сохранены."}</p>
    </details>
  );
}

function Pages({ pages }: { pages: ScanDetail["pages"] }) {
  return (
    <section aria-labelledby="pages-title">
      <h2 id="pages-title" className="mb-3 text-xl font-semibold">Обработанные страницы ({fmtNum(pages.length)})</h2>
      <Card className="max-h-[28rem] overflow-y-auto p-0">
        <ul className="divide-y">
          {pages.map(p => (
            <li key={p.id} className="grid items-center gap-2 px-4 py-3 lg:grid-cols-[minmax(0,1fr)_auto]">
              <Source url={p.url} />
              <div className="flex flex-wrap gap-x-4 gap-y-1 text-sm text-muted-foreground tabular-nums">
                <PageStatus status={p.status} />
                <span>Глубина: {p.depth}</span>
                {p.status === "ok" && !p.skipped_reason && <span>Совпадений: {fmtNum(p.violations_count)}</span>}
              </div>
              <PageDiagnostics page={p} />
            </li>
          ))}
        </ul>
      </Card>
    </section>
  );
}

function Comparison({ scan }: { scan: Scan }) {
  return (
    <Dialog>
      <DialogTrigger asChild><Button variant="outline">Сравнить проверки</Button></DialogTrigger>
      <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Сравнение проверок</DialogTitle>
          <DialogDescription>Выберите отчёт для сравнения с текущим. Сначала показаны проверки того же адреса.</DialogDescription>
        </DialogHeader>
        <ComparisonForm scan={scan} />
      </DialogContent>
    </Dialog>
  );
}

function ComparisonForm({ scan }: { scan: Scan }) {
  const [candidates, setCandidates] = useState<Scan[] | null>(null);
  const [baseline, setBaseline] = useState("");
  const [diff, setDiff] = useState<ScanDiff | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let disposed = false;
    listScans().then(all => {
      if (disposed) return;
      const others = all.filter(s => s.id !== scan.id && ["completed", "partial"].includes(reportStatus(s)))
        .sort((a, b) => Number(b.url === scan.url) - Number(a.url === scan.url) || b.created_at.localeCompare(a.created_at));
      setCandidates(others);
      setBaseline(others[0]?.id ?? "");
    }).catch(e => {
      if (!disposed) setError(errDetail(e, "Не удалось загрузить список проверок."));
    });
    return () => { disposed = true; };
  }, [scan.id, scan.url, attempt]);

  async function compare() {
    setBusy(true);
    setError("");
    setDiff(null);
    try {
      setDiff(await getScanDiff(scan.id, baseline));
    } catch (e) {
      setError(errDetail(e, "Не удалось сравнить отчёты. Попробуйте ещё раз."));
    } finally {
      setBusy(false);
    }
  }

  if (!candidates) return error ? (
    <><p role="alert">{error}</p><Button onClick={() => { setError(""); setAttempt(n => n + 1); }}>Повторить</Button></>
  ) : <p role="status">Загружаем проверки…</p>;
  if (!candidates.length) return <p role="status">Для сравнения нужна ещё одна завершённая проверка.</p>;
  return (
    <div className="min-w-0 space-y-4 text-base [overflow-wrap:anywhere]">
      <div className="flex flex-col gap-2 sm:flex-row">
        <Select disabled={busy} value={baseline} onValueChange={value => {
          setBaseline(value);
          setDiff(null);
          setError("");
        }}>
          <SelectTrigger aria-label="Отчёт для сравнения" className="w-full min-w-0 sm:flex-1"><SelectValue /></SelectTrigger>
          <SelectContent><SelectGroup>
            {candidates.map(s => (
              <SelectItem key={s.id} value={s.id}>{hostOf(s.url)} · {fmtDate(s.created_at)}{s.status === "partial" && " · частично"} · Совпадений: {countOf(s.stats?.total_violations)}</SelectItem>
            ))}
          </SelectGroup></SelectContent>
        </Select>
        <Button disabled={busy || !baseline} onClick={compare}>{busy ? "Сравниваем…" : "Сравнить"}</Button>
      </div>
      {error && <p role="alert">{error}</p>}
      {diff && <>
        <p role="status" className="text-sm">Только в текущем: {diff.new_count} · Только в выбранном: {diff.fixed_count} · В обоих: {diff.common_count}</p>
        {!diff.items.length && <p>В обоих отчётах нет слов для сравнения.</p>}
        <ul className="divide-y">
          {diff.items.map(it => (
            <li key={`${it.normal_form}|${it.violation_type}`} className="flex flex-wrap items-center justify-between gap-2 py-3">
              <div>
                <p className="font-medium">{it.word} {it.word !== it.normal_form && `(${it.normal_form})`}</p>
                <SeverityBadge type={it.violation_type} className="text-sm" />
              </div>
              <div className="text-sm tabular-nums">
                <p>{it.status === "new" ? "Только в текущем" : it.status === "fixed" ? "Только в выбранном" : "В обоих отчётах"}</p>
                <p className="text-muted-foreground">Выбранный: {it.count_baseline} · Текущий: {it.count_current}</p>
              </div>
            </li>
          ))}
        </ul>
      </>}
    </div>
  );
}
