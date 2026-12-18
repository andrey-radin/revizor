import { useState, type ReactNode } from "react";
import { errDetail } from "@/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

interface UrlCheckFormProps {
  id: string;
  label?: string;
  placeholder?: string;
  actionLabel: string;
  busyLabel?: string;
  hint?: ReactNode;
  hintId?: string;
  fallbackError: string;
  onRun: (url: string) => Promise<void>;
  children?: ReactNode;
}

/** Общая форма запуска по URL: нормализация, проверка адреса и ошибки. */
export default function UrlCheckForm({
  id, label = "Адрес сайта", placeholder = "example.ru", actionLabel,
  busyLabel = "Запускаем…", hint, hintId, fallbackError, onRun, children,
}: UrlCheckFormProps) {
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const errorId = `${id}-error`;

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const address = /^https?:\/\//i.test(url.trim()) ? url.trim() : `https://${url.trim()}`;
    try {
      const parsed = new URL(address);
      if (!parsed.hostname.includes(".") || address.length > 2048 || /\s/.test(address)) {
        throw new Error();
      }
    } catch {
      setError("Проверьте адрес сайта. Например, example.ru или https://example.ru/catalog.");
      return;
    }
    setError("");
    setBusy(true);
    try {
      await onRun(address);
    } catch (e) {
      setError(errDetail(e, fallbackError));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit}>
      <label htmlFor={id} className="font-medium">{label}</label>
      <div className="mt-2 flex flex-col gap-3 sm:flex-row">
        <Input id={id} required inputMode="url" autoComplete="url" placeholder={placeholder} value={url}
          onChange={e => { setUrl(e.target.value); setError(""); }} className="h-12 md:text-base"
          aria-describedby={error ? errorId : hintId} />
        <Button size="lg" disabled={busy}>{busy ? busyLabel : actionLabel}</Button>
      </div>
      {children}
      {hint && <p id={hintId} className="mt-2 text-sm text-muted-foreground">{hint}</p>}
      {error && <p id={errorId} role="alert" className="mt-2 text-sm text-destructive">{error}</p>}
    </form>
  );
}
