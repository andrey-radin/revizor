import { useEffect, useState } from "react";
import { toast } from "sonner";
import { addTrademark, deleteTrademark, errDetail, listTrademarks, type Trademark } from "@/api";
import { PageHeader } from "@/components/ui-bits";
import { Button } from "@/components/ui/button";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";

export default function TrademarksPage() {
  const [items, setItems] = useState<Trademark[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [word, setWord] = useState("");
  const [note, setNote] = useState("");
  const [opened, setOpened] = useState(false);
  const [busy, setBusy] = useState(false);
  const [query, setQuery] = useState("");
  const [limit, setLimit] = useState(50);

  function refresh() {
    return listTrademarks().then((response) => {
      setItems(response);
      setFailed(false);
    }).catch(() => setFailed(true));
  }
  useEffect(() => { void refresh(); }, []);

  async function add() {
    if (busy || !word.trim()) return;
    setBusy(true);
    try {
      await addTrademark(word.trim(), note.trim() || undefined);
      setWord("");
      setNote("");
      setOpened(false);
      toast.success("Товарный знак добавлен в список");
      await refresh();
    } catch (error) {
      toast.error(errDetail(error, "Не удалось добавить товарный знак"));
    } finally {
      setBusy(false);
    }
  }

  async function remove(item: Trademark) {
    setBusy(true);
    try {
      await deleteTrademark(item.id);
      setItems((prev) => prev?.filter((t) => t.id !== item.id) ?? null);
      toast.success(`«${item.word}» удалено из списка`, {
        action: {
          label: "Вернуть",
          onClick: async () => {
            try {
              await addTrademark(item.word, item.note ?? undefined);
              await refresh();
              toast.success("Товарный знак возвращён");
            } catch (error) {
              toast.error(errDetail(error, "Не удалось вернуть товарный знак"));
            }
          },
        },
      });
    } catch (error) {
      toast.error(errDetail(error, "Не удалось удалить товарный знак"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="min-w-0 text-base">
      <PageHeader title="Товарные знаки" sub="При следующих проверках сервис пропустит слова, которые совпадают с обозначениями из списка.">
        <Dialog open={opened} onOpenChange={setOpened}>
          <DialogTrigger asChild><Button>Добавить товарный знак</Button></DialogTrigger>
          <DialogContent className="max-h-[90dvh] overflow-y-auto">
            <DialogHeader>
              <DialogTitle>Новый товарный знак</DialogTitle>
              <DialogDescription>Укажите обозначение так, как оно встречается в тексте.</DialogDescription>
            </DialogHeader>
            <form className="grid gap-4 text-base" onSubmit={(event) => { event.preventDefault(); void add(); }}>
              <div className="grid gap-2">
                <label htmlFor="mark">Обозначение</label>
                <Input id="mark" required className="md:text-base" value={word} onChange={(e) => setWord(e.target.value)} />
              </div>
              <div className="grid gap-2">
                <label htmlFor="note">Примечание <span className="text-sm text-muted-foreground">(необязательно)</span></label>
                <Input id="note" className="md:text-base" value={note} onChange={(e) => setNote(e.target.value)} />
              </div>
              <DialogFooter>
                <Button type="button" variant="outline" onClick={() => setOpened(false)}>Отмена</Button>
                <Button type="submit" disabled={busy || !word.trim()}>Добавить</Button>
              </DialogFooter>
            </form>
          </DialogContent>
        </Dialog>
      </PageHeader>
      {failed ? (
        <div role="alert" className="flex flex-wrap items-center gap-3">
          Не удалось загрузить товарные знаки.
          <Button variant="outline" onClick={refresh}>Повторить</Button>
        </div>
      ) : !items ? (
        <div role="status"><span className="sr-only">Загружаем товарные знаки…</span><Skeleton className="h-24" /></div>
      ) : !items.length ? (
        <p className="border-y py-8 text-center text-muted-foreground">В списке пока нет товарных знаков.</p>
      ) : (
        (() => {
          const filtered = items.filter(item =>
            `${item.word} ${item.normal_form} ${item.note ?? ""}`.toLowerCase().includes(query.trim().toLowerCase()));
          return (
            <>
              <div className="mb-3 flex flex-wrap items-end gap-3">
                <div className="grid min-w-0 flex-1 gap-1 text-sm">
                  <label htmlFor="trademark-search">Поиск по списку</label>
                  <Input id="trademark-search" type="search" placeholder="Обозначение или примечание"
                    value={query} onChange={e => { setQuery(e.target.value); setLimit(50); }} />
                </div>
                <span className="text-sm text-muted-foreground">{filtered.length} из {items.length}</span>
              </div>
              {!filtered.length ? (
                <p className="border-y py-8 text-center text-muted-foreground">Ничего не найдено.</p>
              ) : (
                <ul className="divide-y border-y">
                  {filtered.slice(0, limit).map((item) => (
                    <li key={item.id} className="grid grid-cols-[minmax(0,1fr)_auto] items-start gap-3 py-3">
                      <div className="grid gap-1 [overflow-wrap:anywhere] md:grid-cols-2 md:gap-5">
                        <div>
                          <h2 className="font-medium">{item.word}</h2>
                          <p className="text-sm text-muted-foreground">Начальная форма — {item.normal_form}</p>
                        </div>
                        {item.note && <p className="text-muted-foreground">{item.note}</p>}
                      </div>
                      <Button variant="ghost" className="text-bad hover:text-bad" disabled={busy}
                        aria-label={`Удалить «${item.word}» из списка`} onClick={() => remove(item)}>Удалить</Button>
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
