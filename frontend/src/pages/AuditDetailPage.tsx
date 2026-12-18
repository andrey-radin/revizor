import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import {
  auditScreenshotUrl, exportAuditUrl, getAudit, getAuditDiff, startAudit, stopAudit,
  type AuditDetail, type AuditDiff, type AuditFinding,
} from "@/api";
import { LawChips, PageHeader, StatusBadge, VerdictBadge } from "@/components/ui-bits";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuGroup, DropdownMenuItem, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Skeleton } from "@/components/ui/skeleton";
import { ACTIVE_STATUSES } from "@/lib/checks";
import { fmtDate, hostOf } from "@/lib/format";
import { cn } from "@/lib/utils";

const OBSERVATION_LABELS: Record<string, string> = {
  pre: "До согласия",
  accept: "После «Принять»",
  reject: "После «Отклонить»",
};

const SEVERITY_LABELS: Record<string, string> = {
  high: "высокая", medium: "средняя", low: "низкая", info: "информационная",
};

const FAMILY_LABELS: Record<string, string> = {
  consent: "Согласия и трекеры",
  privacy: "Политика и формы",
  requisites: "Реквизиты продавца",
  lang: "Государственный язык",
  a11y: "Доступность",
  audit: "Служебные",
};

const VERDICT_LABELS: Record<string, string> = {
  violation: "нарушений", needs_review: "на проверку", ok: "в порядке", not_checked: "не проверено",
};

const DIFF_LABELS: Record<string, { label: string; cls: string }> = {
  worsened: { label: "Ухудшилось", cls: "text-bad" },
  new: { label: "Появилось", cls: "text-warn" },
  improved: { label: "Улучшилось", cls: "text-ok" },
  fixed: { label: "Исправлено", cls: "text-ok" },
  common: { label: "Без изменений", cls: "text-muted-foreground" },
};

function Evidence({ finding }: { finding: AuditFinding }) {
  if (!finding.evidence || !Object.keys(finding.evidence).length) return null;
  return (
    <details className="mt-2 text-sm">
      <summary className="inline-flex min-h-6 w-fit cursor-pointer items-center text-primary">
        Доказательство
      </summary>
      <pre className="mt-2 overflow-auto rounded bg-muted p-3 text-xs">{JSON.stringify(finding.evidence, null, 2)}</pre>
    </details>
  );
}

function Observations({ data }: { data: AuditDetail }) {
  const observations = Object.entries(data.stats.observations ?? {});
  if (!observations.length) return null;
  return (
    <dl className="mt-6 grid gap-3 sm:grid-cols-3">
      {observations.map(([state, obs]) => (
        <div key={state} className="rounded-lg border p-3">
          <dt className="font-medium">{OBSERVATION_LABELS[state] ?? state}</dt>
          <dd className="mt-1 text-sm text-muted-foreground">
            <span className="block">Баннер: {obs.banner.found ? "найден" : "не найден"}</span>
            {obs.banner.found && (
              <span className="block">
                Кнопки: {[obs.banner.accept && "принять", obs.banner.reject && "отклонить"].filter(Boolean).join(", ") || "не распознаны"}
              </span>
            )}
            {obs.clicked && <span className="block">Нажато: {obs.clicked}</span>}
            <span className="block">Запросов: {obs.requests} · Cookie: {obs.cookies}</span>
            {obs.error && <span className="block text-destructive">{obs.error}</span>}
            {obs.screenshot && (
              <a href={auditScreenshotUrl(data.id, state)} target="_blank" rel="noreferrer"
                className="mt-2 block w-fit">
                <img src={auditScreenshotUrl(data.id, state)} loading="lazy"
                  alt={`Скриншот: ${OBSERVATION_LABELS[state] ?? state}`}
                  className="max-h-40 rounded border" />
              </a>
            )}
          </dd>
        </div>
      ))}
    </dl>
  );
}

function fmtVerdicts(counts: Record<string, number>) {
  return Object.entries(counts)
    .map(([verdict, count]) => `${VERDICT_LABELS[verdict] ?? verdict}: ${count}`)
    .join(", ") || "—";
}

function DiffSection({ id }: { id: string }) {
  const [diff, setDiff] = useState<AuditDiff | null>(null);
  useEffect(() => {
    let active = true;
    getAuditDiff(id)
      .then(data => { if (active) setDiff(data); })
      .catch(() => { /* нет предыдущего аудита — секцию не показываем */ });
    return () => { active = false; };
  }, [id]);
  if (!diff || !diff.baseline_id || !diff.items.length) return null;
  return (
    <section className="mt-8" aria-labelledby="diff-heading">
      <h2 id="diff-heading" className="mb-3 text-xl font-semibold tracking-tight">
        Сравнение с предыдущим аудитом
      </h2>
      <p className="text-sm text-muted-foreground">
        Ухудшилось: {diff.worsened_count} · Появилось: {diff.new_count} ·
        Улучшилось: {diff.improved_count} · Исправлено: {diff.fixed_count}
      </p>
      <ul className="mt-3 divide-y rounded-lg border">
        {diff.items.map(item => {
          const status = DIFF_LABELS[item.status] ?? { label: item.status, cls: "" };
          return (
            <li key={item.check_id} className="flex flex-wrap items-baseline gap-x-4 gap-y-1 p-3">
              <span className={cn("text-sm font-medium", status.cls)}>{status.label}</span>
              <span className="font-medium">{item.title}</span>
              <span className="text-sm text-muted-foreground">{item.check_id}</span>
              <span className="ml-auto text-sm text-muted-foreground tabular-nums">
                было: {fmtVerdicts(item.baseline)} → стало: {fmtVerdicts(item.current)}
              </span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function Findings({ findings }: { findings: AuditFinding[] }) {
  const [family, setFamily] = useState("all");
  const [verdict, setVerdict] = useState("all");
  const families = [...new Set(findings.map(f => f.family))];
  const verdicts = [...new Set(findings.map(f => f.verdict))];
  const shown = findings.filter(f =>
    (family === "all" || f.family === family) && (verdict === "all" || f.verdict === verdict));
  const chip = (active: boolean) => cn(
    "rounded-md border px-2.5 py-1 text-sm",
    active ? "border-primary bg-accent font-medium text-accent-foreground" : "text-muted-foreground hover:bg-muted",
  );
  return (
    <>
      {findings.length > 1 && (
        <div className="mt-3 flex flex-wrap items-center gap-2" role="group" aria-label="Фильтр находок">
          <button type="button" aria-pressed={family === "all"} className={chip(family === "all")}
            onClick={() => setFamily("all")}>Все семейства</button>
          {families.map(f => (
            <button key={f} type="button" aria-pressed={family === f} className={chip(family === f)}
              onClick={() => setFamily(f)}>
              {FAMILY_LABELS[f] ?? f} · {findings.filter(x => x.family === f).length}
            </button>
          ))}
          <span aria-hidden="true" className="mx-1 h-5 w-px bg-border" />
          <button type="button" aria-pressed={verdict === "all"} className={chip(verdict === "all")}
            onClick={() => setVerdict("all")}>Все вердикты</button>
          {verdicts.map(v => (
            <button key={v} type="button" aria-pressed={verdict === v} className={chip(verdict === v)}
              onClick={() => setVerdict(v)}>
              {VERDICT_LABELS[v] ?? v} · {findings.filter(x => x.verdict === v).length}
            </button>
          ))}
        </div>
      )}
      {!shown.length ? (
        <p className="mt-4 text-muted-foreground">Нет находок для выбранного фильтра.</p>
      ) : (
        <ol className="mt-4 flex flex-col gap-4">
          {shown.map(f => (
            <li key={f.id} className="min-w-0 rounded-lg border p-4">
              <div className="flex flex-wrap items-center gap-3">
                <VerdictBadge verdict={f.verdict} />
                <h3 className="text-lg font-semibold wrap-anywhere">{f.title}</h3>
              </div>
              {f.detail && <p className="mt-1 text-muted-foreground wrap-anywhere">{f.detail}</p>}
              {f.subject && <p className="mt-1 text-sm wrap-anywhere">Затронуто: {f.subject}</p>}
              {f.norm_ref && <div className="mt-2"><LawChips normRef={f.norm_ref} /></div>}
              <div className="mt-2 flex flex-wrap gap-x-4 text-sm text-muted-foreground">
                <span className="wrap-anywhere">{f.check_id}</span>
                <span>Важность: {SEVERITY_LABELS[f.severity] ?? f.severity}</span>
              </div>
              <Evidence finding={f} />
            </li>
          ))}
        </ol>
      )}
    </>
  );
}

function Families({ data }: { data: AuditDetail }) {
  const families = Object.entries(data.stats.families ?? {});
  if (!families.length) return null;
  return (
    <dl className="mt-3 flex flex-wrap gap-x-8 gap-y-3">
      {families.map(([family, verdicts]) => (
        <div key={family}>
          <dt className="text-sm text-muted-foreground">{FAMILY_LABELS[family] ?? family}</dt>
          <dd className="font-medium">
            {Object.entries(verdicts)
              .map(([verdict, count]) => `${VERDICT_LABELS[verdict] ?? verdict}: ${count}`)
              .join(" · ")}
          </dd>
        </div>
      ))}
    </dl>
  );
}

export default function AuditDetailPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const [data, setData] = useState<AuditDetail | null>(null);
  const [failed, setFailed] = useState(false);
  const [rerunning, setRerunning] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [tick, setTick] = useState(0);

  async function stop() {
    if (!data || stopping) return;
    setStopping(true);
    try {
      await stopAudit(data.id);
    } catch {
      toast.error("Не удалось остановить аудит");
    } finally {
      setStopping(false);
    }
  }

  async function rerun() {
    if (!data || rerunning) return;
    setRerunning(true);
    try {
      const run = await startAudit(data.url, data.stats.viewport ?? "desktop");
      navigate(`/audit/${run.id}`);
    } catch {
      toast.error("Не удалось запустить перепроверку");
      setRerunning(false);
    }
  }

  useEffect(() => {
    let active = true;
    let timer: number;
    async function refresh() {
      let delay = 10000;
      try {
        const audit = await getAudit(id!);
        if (!active) return;
        setData(audit);
        setFailed(false);
        if (ACTIVE_STATUSES.includes(audit.status)) delay = 2000;
      } catch {
        if (active) setFailed(true);
      }
      if (active) timer = window.setTimeout(refresh, delay);
    }
    refresh();
    return () => { active = false; clearTimeout(timer); };
  }, [id, tick]);

  if (failed) {
    return (
      <div role="alert" className="flex flex-wrap items-center gap-3">
        Не удалось загрузить аудит.
        <Button variant="outline" onClick={() => setTick(t => t + 1)}>Повторить</Button>
        <Link to="/audit" className="text-primary underline">Вернуться к списку</Link>
      </div>
    );
  }
  if (!data) {
    return (
      <div role="status" className="flex flex-col gap-3">
        <span className="sr-only">Загружаем аудит…</span>
        <Skeleton className="h-8 w-72" />
        <Skeleton className="h-4 w-96 max-w-full" />
        <Skeleton className="mt-4 h-24" />
        <Skeleton className="h-24" />
      </div>
    );
  }

  return (
    <div>
      <PageHeader title={hostOf(data.url)} sub={data.url}>
        <StatusBadge status={data.status} />
        {["queued", "running"].includes(data.status) ? (
          <Button variant="outline" onClick={stop} disabled={stopping}>
            {stopping ? "Останавливаем…" : "Остановить"}
          </Button>
        ) : (
          <Button onClick={rerun} disabled={rerunning}>
            {rerunning ? "Запускаем…" : "Перепроверить"}
          </Button>
        )}
        {!ACTIVE_STATUSES.includes(data.status) && (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="outline">Скачать</Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuGroup>
                <DropdownMenuItem asChild>
                  <a href={exportAuditUrl(data.id, "xlsx")}>Отчёт XLSX</a>
                </DropdownMenuItem>
                <DropdownMenuItem asChild>
                  <a href={exportAuditUrl(data.id, "pdf")}>Отчёт PDF</a>
                </DropdownMenuItem>
              </DropdownMenuGroup>
            </DropdownMenuContent>
          </DropdownMenu>
        )}
        <Button variant="outline" asChild><Link to="/audit">К списку</Link></Button>
      </PageHeader>
      <p className="text-sm text-muted-foreground">
        Запущен {fmtDate(data.created_at)}
        {data.finished_at && <> · Завершён {fmtDate(data.finished_at)}</>}
        {data.stats.viewport && <> · Экран: {data.stats.viewport === "mobile" ? "мобильный" : "десктоп"}</>}
        {data.stats.pages_checked != null && <> · Страниц проверено: {data.stats.pages_checked}</>}
      </p>
      {data.error && <p role="alert" className="mt-3 text-destructive">{data.error}</p>}
      <Observations data={data} />
      <Families data={data} />
      {!ACTIVE_STATUSES.includes(data.status) && <DiffSection id={data.id} />}
      <h2 className="mt-8 mb-3 text-xl font-semibold tracking-tight">Находки</h2>
      {!data.findings.length ? (
        <p className="text-muted-foreground">
          {ACTIVE_STATUSES.includes(data.status) ? "Проверка идёт…" : "Находок нет."}
        </p>
      ) : (
        <Findings findings={data.findings} />
      )}
    </div>
  );
}
