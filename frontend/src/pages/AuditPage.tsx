import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { listAudits, startAudit, type AuditRun, type AuditViewport } from "@/api";
import HistoryTable from "@/components/HistoryTable";
import UrlCheckForm from "@/components/UrlCheckForm";
import { EmptyState, PageHeader } from "@/components/ui-bits";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { ACTIVE_STATUSES } from "@/lib/checks";
import { fmtNum } from "@/lib/format";

function AuditForm() {
  const [viewport, setViewport] = useState<AuditViewport>("desktop");
  const navigate = useNavigate();

  return (
    <UrlCheckForm
      id="audit-site"
      actionLabel="Запустить аудит"
      hintId="audit-site-hint"
      hint={<>Откроем сайт в браузере три раза: до согласия, после «Принять» и после «Отклонить».
        Политику и формы проверим по HTML.</>}
      fallbackError="Не удалось запустить аудит. Убедитесь, что сервер и воркер запущены."
      onRun={async (url) => {
        const audit = await startAudit(url, viewport);
        navigate(`/audit/${audit.id}`);
      }}
    >
      <div className="mt-3 flex w-48 flex-col gap-1 text-sm">
        <label htmlFor="audit-viewport">Экран при проверке</label>
        <Select value={viewport} onValueChange={v => setViewport(v as AuditViewport)}>
          <SelectTrigger id="audit-viewport"><SelectValue /></SelectTrigger>
          <SelectContent><SelectGroup>
            <SelectItem value="desktop">Десктоп</SelectItem>
            <SelectItem value="mobile">Мобильный</SelectItem>
          </SelectGroup></SelectContent>
        </Select>
      </div>
    </UrlCheckForm>
  );
}

function History({ audits }: { audits: AuditRun[] }) {
  const [limit, setLimit] = useState(12);
  if (!audits.length) {
    return <EmptyState title="Пока нет аудитов"
      hint="Здесь появится отчёт после первого аудита сайта." />;
  }
  const rows = audits.slice(0, limit).map(a => {
    const count = a.stats.verdicts?.violation == null ? "—" : fmtNum(a.stats.verdicts.violation);
    return {
      id: a.id, href: `/audit/${a.id}`, url: a.url, createdAt: a.created_at, status: a.status,
      mobileNote: `Нарушений ${count}`,
      metrics: [{ label: "Нарушений", value: count }],
    };
  });
  return (
    <>
      <HistoryTable label="Последние аудиты сайта" rows={rows} />
      {limit < audits.length && (
        <Button variant="link" onClick={() => setLimit(limit + 12)}>Показать ещё</Button>
      )}
    </>
  );
}

export default function AuditPage() {
  const [audits, setAudits] = useState<AuditRun[] | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let active = true;
    let timer: number;
    async function refresh() {
      let delay = 10000;
      try {
        const data = await listAudits();
        if (!active) return;
        setAudits(data);
        setFailed(false);
        if (data.some(a => ACTIVE_STATUSES.includes(a.status))) delay = 3000;
      } catch {
        if (active) setFailed(true);
      }
      if (active) timer = window.setTimeout(refresh, delay);
    }
    refresh();
    return () => { active = false; clearTimeout(timer); };
  }, []);

  return (
    <div>
      <PageHeader title="Аудит сайта" sub="Проверяем, какие трекеры и cookie загружаются до согласия, что меняется после «Принять» и «Отклонить», а также политику обработки данных и формы." />
      <AuditForm />
      <h2 className="mt-10 mb-4 text-xl font-semibold tracking-tight">Последние аудиты</h2>
      {failed && <p role="alert" className="mb-3 text-destructive">Не удалось обновить историю. Через несколько секунд попробуем снова.</p>}
      {audits ? <History audits={audits} /> : !failed && <p role="status">Загружаем историю…</p>}
    </div>
  );
}
