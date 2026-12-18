import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import {
  addException, addExceptionsBulk, deleteException, errDetail, listExceptions, type ExceptionEntry,
} from "@/api";
import { PageHeader } from "@/components/ui-bits";
import { Button } from "@/components/ui/button";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";

function AddExceptionDialog({ bulk = false, refresh }: { bulk?: boolean; refresh: () => Promise<void> }) {
  const [opened, setOpened] = useState(false);
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const id = bulk ? "exception-list" : "exception-word";
  const title = bulk ? "Добавить список" : "Добавить слово";

  async function add() {
    if (!value.trim() || busy) return;
    setBusy(true);
    try {
      if (bulk) {
        const words = value.split(/[\s,;]+/).filter(Boolean);
        if (!words.length) {
          toast.error("Введите хотя бы одно слово");
          return;
        }
        const { added, skipped } = await addExceptionsBulk(words);
        toast.success(`Добавлено слов — ${added}. Уже в списке — ${skipped}.`);
      } else {
        await addException(value.trim());
        toast.success("Слово добавлено в исключения");
      }
      setOpened(false);
      setValue("");
      await refresh();
    } catch (error) {
      toast.error(errDetail(error, "Не удалось сохранить исключения"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={opened} onOpenChange={setOpened}>
      <DialogTrigger asChild><Button variant={bulk ? "outline" : "default"}>{title}</Button></DialogTrigger>
      <DialogContent className="max-h-[90dvh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{title} в исключения</DialogTitle>
          <DialogDescription>
            {bulk && "Разделяйте слова пробелами, запятыми, точками с запятой или переносами строк. Повторы пропустим. "}
            Русские слова сохраняются в начальной форме. Например, «магазинов» станет «магазин».
          </DialogDescription>
        </DialogHeader>
        <form className="grid gap-4 text-base" onSubmit={(event) => { event.preventDefault(); void add(); }}>
          <div className="grid gap-2">
            <label htmlFor={id}>{bulk ? "Список слов" : "Слово"}</label>
            {bulk ? (
              <Textarea id={id} required value={value} className="min-h-40 md:text-base"
                onChange={(e) => setValue(e.target.value)} />
            ) : (
              <Input id={id} required value={value} className="md:text-base" onChange={(e) => setValue(e.target.value)} />
            )}
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => setOpened(false)}>Отмена</Button>
            <Button type="submit" disabled={busy || !value.trim()}>{busy ? "Добавляем…" : "Добавить"}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export default function ExceptionsPage() {
  const [items, setItems] = useState<ExceptionEntry[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [removing, setRemoving] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [limit, setLimit] = useState(50);

  function refresh() {
    return listExceptions().then((response) => {
      setItems(response);
      setFailed(false);
    }).catch(() => setFailed(true));
  }
  useEffect(() => { void refresh(); }, []);

  async function remove(item: ExceptionEntry) {
    setRemoving(item.id);
    try {
      await deleteException(item.id);
      setItems((prev) => prev?.filter((e) => e.id !== item.id) ?? null);
      toast.success(`«${item.word}» удалено из исключений`, {
        action: {
          label: "Вернуть",
          onClick: async () => {
            try {
              await addException(item.word);
              await refresh();
              toast.success("Исключение возвращено");
            } catch (error) {
              toast.error(errDetail(error, "Не удалось вернуть исключение"));
            }
          },
        },
      });
    } catch (error) {
      toast.error(errDetail(error, "Не удалось удалить исключение"));
    } finally {
      setRemoving(null);
    }
  }

  return (
    <div className="min-w-0 text-base">
      <PageHeader title="Исключения" sub="При следующих проверках сервис пропустит слова из этого списка.">
        <div className="flex flex-wrap gap-2 max-sm:flex-col">
          <AddExceptionDialog bulk refresh={refresh} />
          <AddExceptionDialog refresh={refresh} />
        </div>
      </PageHeader>
      <p className="mb-4 text-sm text-muted-foreground">
        Для фирменных наименований есть отдельный раздел{" "}
        <Link className="text-primary underline underline-offset-4" to="/trademarks">«Товарные знаки»</Link>.
      </p>
      {failed ? (
        <div role="alert" className="flex flex-wrap items-center gap-3">
          Не удалось загрузить исключения.
          <Button variant="outline" onClick={refresh}>Повторить</Button>
        </div>
      ) : !items ? (
        <div role="status"><span className="sr-only">Загружаем исключения…</span><Skeleton className="h-24" /></div>
      ) : !items.length ? (
        <p className="border-y py-8 text-center text-muted-foreground">В списке пока нет исключений.</p>
      ) : (
        (() => {
          const filtered = items.filter(item => item.word.toLowerCase().includes(query.trim().toLowerCase()));
          return (
            <>
              <div className="mb-3 flex flex-wrap items-end gap-3">
                <div className="grid min-w-0 flex-1 gap-1 text-sm">
                  <label htmlFor="exception-search">Поиск по списку</label>
                  <Input id="exception-search" type="search" placeholder="Слово или часть слова"
                    value={query} onChange={e => { setQuery(e.target.value); setLimit(50); }} />
                </div>
                <span className="text-sm text-muted-foreground">{filtered.length} из {items.length}</span>
              </div>
              {!filtered.length ? (
                <p className="border-y py-8 text-center text-muted-foreground">Ничего не найдено.</p>
              ) : (
                <ul className="divide-y border-y">
                  {filtered.slice(0, limit).map((item) => (
                    <li key={item.id} className="flex items-center justify-between gap-3 py-2">
                      <span className="font-medium [overflow-wrap:anywhere]">{item.word}</span>
                      <Button variant="ghost" className="text-bad hover:text-bad" disabled={removing !== null}
                        aria-label={`Удалить «${item.word}» из исключений`} onClick={() => remove(item)}>Удалить</Button>
                    </li>
                  ))}
                </ul>
              )}
              {filtered.length > limit && (
                <Button variant="link" className="mt-2" onClick={() => setLimit(limit + 50)}>Показать ещё</Button>
              )}
            </>
          );
        })()
      )}
    </div>
  );
}
