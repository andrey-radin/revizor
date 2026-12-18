import { Link } from "react-router-dom";
import { FileText, Globe, Link2, Type } from "lucide-react";

const modes = [
  { id: "site", label: "Сайт", to: "/", Icon: Globe },
  { id: "url", label: "Страница", to: "/text?mode=url", Icon: Link2 },
  { id: "text", label: "Текст", to: "/text", Icon: Type },
  { id: "file", label: "Файл", to: "/text?mode=file", Icon: FileText },
] as const;

export default function CheckModes({ mode, url = "", title = "Новая проверка" }: { mode: typeof modes[number]["id"]; url?: string; title?: string }) {
  return (
    <>
      <h1 id="new-check" className="text-2xl font-semibold tracking-tight">{title}</h1>
      <nav aria-label="Что проверить" className="mt-4 mb-6 flex gap-4 border-b text-sm font-medium sm:gap-8 sm:text-base">
        {modes.map(({ id, label, to, Icon }) => (
          <Link key={id} to={id === "url" && url.trim() ? `${to}&u=${encodeURIComponent(url.trim())}` : to}
            aria-current={mode === id ? "page" : undefined}
            className="-mb-px flex items-center gap-2 border-b-2 border-transparent py-3 text-muted-foreground hover:text-primary aria-[current=page]:border-primary aria-[current=page]:text-primary">
            <Icon className="hidden size-4 sm:block" aria-hidden="true" />{label}
          </Link>
        ))}
      </nav>
    </>
  );
}
