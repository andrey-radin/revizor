import { useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Loader2 } from "lucide-react";
import { toast } from "sonner";
import {
  addException, checkText, checkUrl, errDetail, exportTextCheck, uploadFile,
  type CheckTextResponse, type TextFinding,
} from "@/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { ConfidenceFilter, LawChips, SeverityBadge, TypeDot } from "@/components/ui-bits";
import { confidenceThreshold, isPossibleName } from "@/lib/checks";
import CheckModes from "@/components/CheckModes";
import { fmtNum } from "@/lib/format";
import { suggestionFor } from "@/lib/suggestions";
import { cn } from "@/lib/utils";

type Result = CheckTextResponse & { source: string; mode: string };

export default function TextPage() {
  const [params] = useSearchParams();
  const requested = params.get("mode");
  const mode = requested === "url" || requested === "file" ? requested : "text";
  const initialUrl = params.get("u") ?? "";
  const [draft, setDraft] = useState({ initialUrl, value: initialUrl });
  const url = draft.initialUrl === initialUrl ? draft.value : initialUrl;
  const [text, setText] = useState("");
  const [result, setResult] = useState<Result | null>(null);
  const [busy, setBusy] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const abortRef = useRef<AbortController | null>(null);

  async function run(file?: File) {
    const value = mode === "url" ? url.trim() : text.trim();
    if (busy || (mode === "file" ? !file : !value)) return;
    const controller = new AbortController();
    abortRef.current = controller;
    setBusy(true);
    setResult(null);
    try {
      const response = file
        ? await uploadFile(file, controller.signal)
        : mode === "url"
          ? await checkUrl(value.includes("://") ? value : `https://${value}`, controller.signal)
          : await checkText(value, controller.signal);
      const source = response.source_url || file?.name || (mode === "url" ? value : "Введённый текст");
      setResult({ ...response, source, mode });
    } catch (error) {
      if (!controller.signal.aborted) {
        toast.error(errDetail(error, "Не удалось выполнить проверку. Попробуйте ещё раз."));
      }
    } finally {
      if (abortRef.current === controller) abortRef.current = null;
      setBusy(false);
    }
  }

  return (
    <div className="min-w-0 text-base">
      <CheckModes mode={mode} url={url} title="Проверка текста" />
      {mode === "file" ? (
        <div className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-dashed p-5">
          <div>
            <p>Документ TXT, DOCX или PDF</p>
            <p id="file-hint" className="mt-1 text-sm text-muted-foreground">Проверка начнётся сразу после выбора файла.</p>
          </div>
          <input ref={fileRef} hidden type="file" accept=".txt,.docx,.pdf" aria-label="Документ для проверки"
            onChange={(e) => {
              const file = e.target.files?.[0];
              e.target.value = "";
              if (file) void run(file);
            }} />
          <div className="flex flex-wrap gap-2">
            <Button disabled={busy} aria-describedby="file-hint" onClick={() => fileRef.current?.click()}>Выбрать файл</Button>
            {busy && <Button type="button" variant="outline" onClick={() => abortRef.current?.abort()}>Отменить</Button>}
          </div>
        </div>
      ) : (
        <form className="grid gap-x-3 gap-y-2 sm:grid-cols-[minmax(0,1fr)_auto]" onSubmit={(event) => { event.preventDefault(); void run(); }}>
          {mode === "url" ? (
            <>
              <label htmlFor="page-url" className="col-span-full font-medium">Адрес страницы</label>
              <Input id="page-url" inputMode="url" required value={url} className="h-12 md:text-base"
                placeholder="https://example.ru/page" aria-describedby="url-hint"
                onChange={(e) => setDraft({ initialUrl, value: e.target.value })} />
              <p id="url-hint" className="order-last col-span-full text-sm text-muted-foreground">
                Проверим только эту страницу, без переходов по ссылкам.
              </p>
            </>
          ) : (
            <>
              <label htmlFor="check-text" className="col-span-full font-medium">Текст для проверки</label>
              <Textarea id="check-text" required value={text} disabled={busy}
                onChange={(e) => setText(e.target.value)}
                placeholder="Введите или вставьте текст" className="col-span-full min-h-48 resize-y p-4 leading-relaxed md:text-base" />
            </>
          )}
          <div className="flex flex-wrap gap-2 sm:justify-self-start">
            <Button type="submit" size="lg" disabled={busy || !(mode === "url" ? url : text).trim()}>
              {busy && <Loader2 className="animate-spin" aria-hidden="true" />}
              {busy ? "Проверяем…" : mode === "url" ? "Проверить страницу" : "Проверить текст"}
            </Button>
            {busy && <Button type="button" size="lg" variant="outline" onClick={() => abortRef.current?.abort()}>Отменить</Button>}
          </div>
        </form>
      )}
      <div role="status" className={busy ? "mt-4 text-muted-foreground" : "sr-only"}>
        {busy ? "Идёт проверка…" : result && (result.note || `Проверка завершена. Отмечено слов — ${result.findings.length}.`)}
      </div>
      {result?.mode === mode && <Results result={result} />}
    </div>
  );
}

function analyzeFindings(text: string, findings: TextFinding[]) {
  const groups = new Map<string, { finding: TextFinding; count: number }>();
  const segments: { text: string; finding?: TextFinding }[] = [];
  // Смещения в ответе сервера заданы в символах Unicode.
  const chars = Array.from(text);
  let pos = 0;
  for (const finding of [...findings].sort((a, b) => a.start - b.start)) {
    const key = `${finding.normal_form}|${finding.violation_type}`;
    const group = groups.get(key);
    if (group) group.count++;
    else groups.set(key, { finding, count: 1 });
    const { start, end } = finding;
    if (start < pos || end <= start || end > chars.length) continue;
    if (start > pos) segments.push({ text: chars.slice(pos, start).join("") });
    segments.push({ text: chars.slice(start, end).join(""), finding });
    pos = end;
  }
  if (pos < chars.length) segments.push({ text: chars.slice(pos).join("") });
  return { segments, groups: [...groups.values()].sort((a, b) => b.count - a.count) };
}

function Results({ result }: { result: Result }) {
  const [minConf, setMinConf] = useState("all");
  const [selection, setSelection] = useState<TextFinding | null>(null);
  const [exportBusy, setExportBusy] = useState(false);
  const details = useRef<HTMLElement>(null);
  const { findings, segments, groups } = useMemo(() => {
    const threshold = confidenceThreshold(minConf);
    const findings = result.findings.filter((f) => f.confidence * 100 >= threshold);
    return { findings, ...analyzeFindings(result.text, findings) };
  }, [minConf, result]);
  const selected = selection ?? findings[0];
  const foreign = findings.filter(f => ["foreign_word", "foreign_phrase", "cyrillic_loanspelling"].includes(f.violation_type)).length;
  const names = findings.filter(f => isPossibleName(f.violation_type)).length;

  function select(finding: TextFinding) {
    setSelection(finding);
    details.current?.focus();
  }

  async function download(format: "xlsx" | "pdf") {
    setExportBusy(true);
    try {
      await exportTextCheck({ source: result.source, findings, total_tokens: result.total_tokens, format });
      toast.success(`Скачивание отчёта ${format.toUpperCase()} началось`);
    } catch (error) {
      toast.error(errDetail(error, "Не удалось скачать отчёт"));
    } finally {
      setExportBusy(false);
    }
  }

  return (
    <section className="mt-7 space-y-4 border-t pt-5 [overflow-wrap:anywhere]">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-xl font-semibold">Результат проверки</h2>
        <div className="flex flex-wrap items-center gap-2">
          <ConfidenceFilter value={minConf} onChange={(value) => { setMinConf(value); setSelection(null); }} />
          {(["pdf", "xlsx"] as const).map((format) => (
            <Button key={format} variant="outline" size="sm" disabled={exportBusy} onClick={() => download(format)}
              aria-label={`Скачать отчёт в формате ${format.toUpperCase()}`}>{format.toUpperCase()}</Button>
          ))}
        </div>
      </div>
      {result.mode !== "text" && <p className="text-sm text-muted-foreground">Источник — {result.source}</p>}
      {result.note && <p>{result.note}</p>}
      {!findings.length ? (
        !result.note && <p role="status">{result.findings.length
          ? "При выбранном уровне уверенности нет совпадений. Измените фильтр, чтобы увидеть остальные слова."
          : "Сервис не нашёл слов, которые стоит проверить дополнительно."}</p>
      ) : (
        <>
          <div role="status" className="flex flex-wrap gap-x-5 gap-y-1 text-sm text-muted-foreground">
            <span>Показано совпадений — {fmtNum(findings.length)} из {fmtNum(result.findings.length)}</span>
            <span>Разных слов — {fmtNum(new Set(findings.map((f) => f.normal_form)).size)}</span>
            {foreign > 0 && <span>Иностранных слов, выражений и заимствований — {fmtNum(foreign)}</span>}
            {names > 0 && <span>Возможных имён, названий и товарных знаков — {fmtNum(names)}</span>}
          </div>
          <div className="grid items-start gap-6 md:grid-cols-[minmax(0,1fr)_minmax(17rem,35%)]">
            <div className="min-w-0">
              <p className="mb-2 text-sm text-muted-foreground">Выберите подчёркнутое слово, чтобы посмотреть разбор.</p>
              <div className="max-h-[60dvh] overflow-y-auto p-1 leading-8 whitespace-pre-wrap">
                {segments.map(({ text, finding }, i) => finding ? (
                  <button key={i} type="button" aria-pressed={selected === finding} onClick={() => select(finding)}
                    className={cn("max-w-full cursor-pointer rounded-sm border-b-2 leading-6 hover:bg-muted focus-visible:outline-2",
                      isPossibleName(finding.violation_type) || finding.violation_type === "unrecognized_word" ? "border-tm" : "border-bad",
                      selected === finding && "bg-primary/10 outline outline-primary")}>
                    {text}
                  </button>
                ) : <span key={i}>{text}</span>)}
              </div>
            </div>
            <aside ref={details} tabIndex={-1} aria-labelledby="selected-word"
              className="min-w-0 scroll-mt-24 border-t pt-4 md:border-t-0 md:border-l md:pt-0 md:pl-5">
              <WordDetails finding={selected} />
              {groups.length > 1 && (
                <div className="mt-5 max-h-64 divide-y overflow-y-auto border-t">
                  {groups.map(({ finding, count }) => (
                    <button key={`${finding.normal_form}|${finding.violation_type}`} onClick={() => select(finding)}
                      aria-pressed={selected.normal_form === finding.normal_form && selected.violation_type === finding.violation_type}
                      className="flex w-full items-center gap-2 px-1 py-2 text-left hover:bg-muted focus-visible:-outline-offset-2 aria-pressed:font-semibold">
                      <TypeDot type={finding.violation_type} />{finding.word}
                      <span className="ml-auto text-sm text-muted-foreground">×{fmtNum(count)}</span>
                    </button>
                  ))}
                </div>
              )}
            </aside>
          </div>
        </>
      )}
    </section>
  );
}

function WordDetails({ finding }: { finding: TextFinding }) {
  const [busy, setBusy] = useState(false);
  const replacement = suggestionFor(finding.normal_form);

  async function exclude() {
    setBusy(true);
    try {
      await addException(finding.normal_form);
      toast.success(`«${finding.normal_form}» добавлено в исключения для следующих проверок`);
    } catch (error) {
      toast.error(errDetail(error, "Не удалось добавить исключение"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <h3 id="selected-word" aria-live="polite" className="text-lg font-semibold">{finding.word}</h3>
        <SeverityBadge type={finding.violation_type} />
      </div>
      {finding.normal_form !== finding.word.toLowerCase() && <p className="text-sm text-muted-foreground">Начальная форма — {finding.normal_form}</p>}
      {replacement && <p>{isPossibleName(finding.violation_type) ? "Если это не имя или название, возможна замена" : "Возможная замена"} — <strong>{replacement}</strong></p>}
      <blockquote className="border-l-2 pl-3">«{finding.context}»</blockquote>
      <p className="text-sm text-muted-foreground">Уверенность — {Math.round(finding.confidence * 100)}%</p>
      {finding.norm_ref && <div>
        <p className="mb-1 text-sm text-muted-foreground">Связанные нормы закона</p>
        <LawChips normRef={finding.norm_ref} />
      </div>}
      <Button variant="outline" disabled={busy} onClick={exclude}>{busy ? "Добавляем…" : "Добавить в исключения"}</Button>
    </div>
  );
}
