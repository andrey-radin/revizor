import { useEffect, useState } from "react";
import { toast } from "sonner";
import { listDictionaries, reloadDictionaries, type DictionariesResponse } from "@/api";
import { PageHeader } from "@/components/ui-bits";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { fmtNum } from "@/lib/format";

export default function DictionariesPage() {
  const [data, setData] = useState<DictionariesResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  function refresh() {
    return listDictionaries().then((response) => {
      setData(response);
      setFailed(false);
    }).catch(() => setFailed(true));
  }
  useEffect(() => { void refresh(); }, []);

  async function reload() {
    setBusy(true);
    try {
      const result = await reloadDictionaries();
      toast.success(`Словари загружены заново. Начальных форм — ${fmtNum(result.lexicon_total)}`);
      await refresh();
    } catch {
      toast.error("Не удалось заново загрузить словари");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="min-w-0 text-base">
      <PageHeader title="Нормативные словари" sub="При проверке сервис сверяет слова с этими словарями.">
        <Button variant="outline" onClick={reload} disabled={busy}>
          {busy ? "Загружаем словари…" : "Загрузить словари заново"}
        </Button>
      </PageHeader>
      {failed ? (
        <div role="alert" className="flex flex-wrap items-center gap-3">
          Не удалось получить список словарей.
          <Button variant="outline" onClick={refresh}>Повторить</Button>
        </div>
      ) : !data ? (
        <div role="status"><span className="sr-only">Загружаем список словарей…</span><Skeleton className="h-48" /></div>
      ) : (
        <>
          <dl className="flex flex-wrap gap-x-10 gap-y-3 border-y py-4">
            {[
              ["Словарей", data.dictionaries.length],
              ["Записей в словарях", data.dictionaries.reduce((sum, d) => sum + d.word_count, 0)],
              ["Начальных форм", data.lexicon_total],
            ].map(([label, value]) => (
              <div key={label}>
                <dt className="text-sm text-muted-foreground">{label}</dt>
                <dd className="text-xl font-semibold tabular-nums">{fmtNum(Number(value))}</dd>
              </div>
            ))}
          </dl>
          <ul className="divide-y border-b">
            {data.dictionaries.map((d) => (
              <li key={d.name} className="grid gap-2 py-4 [overflow-wrap:anywhere] sm:grid-cols-[1fr_auto] sm:gap-x-6">
                <h2 className="font-medium">{d.name}</h2>
                <p className="tabular-nums"><span className="text-sm text-muted-foreground">Записей </span>{fmtNum(d.word_count)}</p>
                <div className="flex flex-wrap gap-x-6 gap-y-1 text-sm text-muted-foreground sm:col-span-2">
                  <span>Версия {d.version || "не указана"}</span>
                  <span>Источник — {d.source || "не указан"}</span>
                </div>
              </li>
            ))}
          </ul>
          {!data.dictionaries.length && (
            <p className="py-6 [overflow-wrap:anywhere]">Словари пока не загружены. Нажмите «Загрузить словари заново».</p>
          )}
          <p className="mt-5 text-sm text-muted-foreground">Перечень словарей утверждён распоряжениями Правительства РФ № 1102-р, № 757-р и № 1406-р.</p>
        </>
      )}
    </div>
  );
}
