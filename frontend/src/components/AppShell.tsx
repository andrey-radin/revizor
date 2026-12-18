import { useEffect, useState } from "react";
import { Link, Outlet, useLocation } from "react-router-dom";
import {
  Ban, BookOpen, CircleHelp, FileText, Menu, ScanSearch, ShieldCheck, Stamp, X,
  type LucideIcon,
} from "lucide-react";
import { Dialog as DialogPrimitive } from "radix-ui";
import { Button } from "@/components/ui/button";
import {
  Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger,
} from "@/components/ui/dialog";
import { cn } from "@/lib/utils";

interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
  end?: boolean;
}

const groups: { title: string; items: NavItem[] }[] = [
  {
    title: "Обзор",
    items: [
      { to: "/", label: "Проверка сайта", icon: ScanSearch },
      { to: "/text", label: "Проверка текста", icon: FileText, end: true },
      { to: "/audit", label: "Аудит", icon: ShieldCheck },
    ],
  },
  {
    title: "Справочники",
    items: [
      { to: "/dictionaries", label: "Словари", icon: BookOpen, end: true },
      { to: "/exceptions", label: "Исключения", icon: Ban, end: true },
      { to: "/trademarks", label: "Товарные знаки", icon: Stamp, end: true },
    ],
  },
];

function isActive(pathname: string, item: NavItem): boolean {
  if (item.to === "/") return pathname === "/" || pathname.startsWith("/scan");
  return item.end
    ? pathname === item.to
    : pathname === item.to || pathname.startsWith(`${item.to}/`);
}

function Sidebar({ onNavigate }: { onNavigate?: () => void }) {
  const { pathname } = useLocation();
  return (
    <>
      <Link to="/" onClick={onNavigate}
        className="flex items-center gap-2 px-4 py-4 text-lg font-semibold tracking-tight">
        <img width="28" height="28" src="/favicon.svg" alt="" />
        Ревизор
      </Link>
      <nav className="flex flex-1 flex-col gap-6 overflow-y-auto px-3 py-2" aria-label="Основное меню">
        {groups.map((group) => (
          <div key={group.title}>
            <div className="px-2.5 pb-1.5 text-xs font-medium text-muted-foreground">
              {group.title}
            </div>
            <div className="flex flex-col gap-0.5">
              {group.items.map((item) => {
                const Icon = item.icon;
                const active = isActive(pathname, item);
                return (
                  <Link
                    key={item.to}
                    to={item.to}
                    onClick={onNavigate}
                    aria-current={active ? "page" : undefined}
                    className={cn(
                      "flex items-center gap-2.5 rounded-md px-2.5 py-2 text-sm",
                      active
                        ? "bg-muted font-medium text-foreground"
                        : "text-muted-foreground hover:bg-muted hover:text-foreground",
                    )}
                  >
                    <Icon className="size-4 shrink-0" aria-hidden="true" />
                    <span className="min-w-0 truncate">{item.label}</span>
                  </Link>
                );
              })}
            </div>
          </div>
        ))}
      </nav>
      <p className="px-4 py-3 text-xs text-muted-foreground">
        Локальный инструмент · данные не уходят наружу
      </p>
    </>
  );
}

function Help() {
  return (
    <Dialog>
      <DialogTrigger asChild>
        <Button variant="ghost" size="sm" aria-label="Как это работает?">
          <CircleHelp aria-hidden="true" />
          <span className="hidden lg:inline">Как это работает?</span>
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Как это работает</DialogTitle>
          <DialogDescription>
            Ревизор проверяет тексты сайта на соответствие требованиям к государственному языку,
            а аудит дополнительно смотрит согласия, трекеры, политику и реквизиты.
          </DialogDescription>
        </DialogHeader>
        <div className="border-l-2 border-primary bg-muted p-4">
          <p><mark>Sale</mark> до воскресенья</p>
          <p className="mt-2"><strong>Распродажа</strong> до воскресенья</p>
        </div>
        <ol className="flex list-decimal flex-col gap-2 pl-5">
          <li>Укажите адрес сайта или отдельной страницы. Можно также вставить текст или выбрать файл.</li>
          <li>Откройте замечание и прочитайте фразу целиком. Проверьте, есть ли перевод и подходит ли предложенная замена.</li>
          <li>Исправьте текст в источнике и запустите проверку ещё раз.</li>
        </ol>
        <p className="text-sm text-muted-foreground">Само по себе замечание не означает, что вы нарушили закон.</p>
      </DialogContent>
    </Dialog>
  );
}

export default function AppShell() {
  const { pathname } = useLocation();
  const [menuOpen, setMenuOpen] = useState(false);
  const title = pathname === "/" ? "Проверка сайта"
    : pathname.startsWith("/scan") ? "Отчёт о проверке"
    : pathname.startsWith("/audit") ? "Аудит"
    : pathname.startsWith("/text") ? "Проверка текста"
    : pathname.startsWith("/dictionaries") ? "Словари"
    : pathname.startsWith("/exceptions") ? "Исключения"
    : pathname.startsWith("/trademarks") ? "Товарные знаки"
    : "Ревизор";

  useEffect(() => {
    document.title = `${title} — Ревизор`;
    window.scrollTo(0, 0);
    document.getElementById("content")?.focus({ preventScroll: true });
  }, [title, pathname]);

  return (
    <>
      <a className="sr-only focus:not-sr-only" href="#content">К содержанию</a>
      <DialogPrimitive.Root open={menuOpen} onOpenChange={setMenuOpen}>
        <div className="flex min-h-screen bg-background">
          <aside className="hidden w-60 shrink-0 flex-col border-r bg-sidebar lg:flex">
            <Sidebar />
          </aside>

          <div className="flex min-w-0 flex-1 flex-col">
            <header className="border-b bg-card">
              <div className="mx-auto flex h-14 w-full max-w-6xl items-center gap-3 px-4 sm:px-8">
                <DialogPrimitive.Trigger asChild>
                  <Button variant="ghost" size="icon" className="lg:hidden"
                    aria-label="Открыть меню" aria-controls="mobile-menu">
                    <Menu />
                  </Button>
                </DialogPrimitive.Trigger>
                <span className="min-w-0 truncate text-sm font-medium">{title}</span>
                <div className="ml-auto"><Help /></div>
              </div>
            </header>
            <main id="content" tabIndex={-1}
              className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 outline-none sm:px-8">
              <Outlet />
            </main>
          </div>
        </div>

        <DialogPrimitive.Portal>
          <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-black/40 lg:hidden" />
          <DialogPrimitive.Content
            id="mobile-menu"
            className="fixed inset-y-0 left-0 z-50 flex w-64 flex-col border-r bg-sidebar shadow-lg lg:hidden"
          >
            <DialogPrimitive.Title className="sr-only">Меню</DialogPrimitive.Title>
            <DialogPrimitive.Description className="sr-only">
              Разделы приложения
            </DialogPrimitive.Description>
            <DialogPrimitive.Close
              className="absolute top-3 right-3 rounded-md p-1.5 text-muted-foreground hover:bg-muted hover:text-foreground"
              aria-label="Закрыть меню"
            >
              <X className="size-4" />
            </DialogPrimitive.Close>
            <Sidebar onNavigate={() => setMenuOpen(false)} />
          </DialogPrimitive.Content>
        </DialogPrimitive.Portal>
      </DialogPrimitive.Root>
    </>
  );
}
