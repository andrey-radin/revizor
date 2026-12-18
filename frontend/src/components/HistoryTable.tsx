import { Link } from "react-router-dom";
import { Progress } from "@/components/ui/progress";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { StatusBadge } from "@/components/ui-bits";
import { fmtDateShort, hostOf } from "@/lib/format";

export interface HistoryMetric {
  label: string;
  value: string;
}

export interface HistoryRow {
  id: string;
  href: string;
  url: string;
  createdAt: string;
  status: string;
  progress?: number;
  mobileNote?: string;
  metrics: HistoryMetric[];
}

/** Общая таблица истории прогонов (проверки и аудиты). */
export default function HistoryTable({ label, rows }: { label: string; rows: HistoryRow[] }) {
  const metrics = rows[0]?.metrics ?? [];
  return (
    <Table aria-label={label} className="table-fixed">
      <TableHeader className="bg-muted text-muted-foreground">
        <TableRow>
          <TableHead>Сайт</TableHead>
          <TableHead className="hidden w-40 md:table-cell">Начало</TableHead>
          <TableHead className="w-32 sm:w-44">Статус</TableHead>
          {metrics.map(metric => (
            <TableHead key={metric.label} className="hidden w-28 text-right sm:table-cell">
              {metric.label}
            </TableHead>
          ))}
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map(row => (
          <TableRow key={row.id} className="relative focus-within:bg-accent">
            <TableCell className="py-3 whitespace-normal">
              <Link to={row.href} title={row.url}
                className="block truncate text-base font-medium text-primary after:absolute after:inset-0 hover:underline">
                {hostOf(row.url)}
                <span className="sr-only">, {fmtDateShort(row.createdAt)}</span>
              </Link>
              <span className="text-muted-foreground md:hidden">{fmtDateShort(row.createdAt)}</span>
            </TableCell>
            <TableCell className="hidden text-muted-foreground md:table-cell">
              {fmtDateShort(row.createdAt)}
            </TableCell>
            <TableCell className="whitespace-normal">
              <StatusBadge status={row.status} />
              {row.progress != null && (
                <Progress aria-label="Прогресс проверки" value={Math.min(100, row.progress)}
                  className="mt-1 h-1" />
              )}
              {row.mobileNote && (
                <span className="block text-muted-foreground sm:hidden">{row.mobileNote}</span>
              )}
            </TableCell>
            {row.metrics.map(metric => (
              <TableCell key={metric.label} className="hidden text-right sm:table-cell">
                {metric.value}
              </TableCell>
            ))}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}
