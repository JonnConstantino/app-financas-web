import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight } from "lucide-react";

import { financeApi, type FinancialMode } from "../../api/financeApi";
import { Badge, ErrorBanner, KpiCard, PageHeader, btnSecondary, inputCls } from "../../components/ui";
import { useUiPreferences } from "../../components/UiPreferencesContext";
import {
  currentYearMonth,
  formatCentsBrl,
  formatDateBr,
  formatYearMonthPt,
  parseCentsBigInt,
  shiftYearMonth,
} from "../../lib/money";

const WEEKDAYS = ["Dom", "Seg", "Ter", "Qua", "Qui", "Sex", "Sáb"];

export function CalendarPage() {
  const { hideValues } = useUiPreferences();
  const [yearMonth, setYearMonth] = useState(currentYearMonth());
  const [mode, setMode] = useState<FinancialMode>("BUDGET");
  const [showIncomeHeatmap, setShowIncomeHeatmap] = useState(false);
  const [selectedDate, setSelectedDate] = useState<string | null>(null);

  const calQuery = useQuery({
    queryKey: ["calendar", yearMonth, mode, showIncomeHeatmap],
    queryFn: () => financeApi.getCalendar({ yearMonth, mode, showIncomeHeatmap }),
  });

  const data = calQuery.data;
  const days = data?.days ?? [];
  const firstDayOfWeek = days[0] ? new Date(`${days[0].date}T12:00:00`).getDay() : 0;
  const selectedDay = days.find((d) => d.date === selectedDate) ?? days.find((d) => d.itemCount > 0) ?? days[0] ?? null;

  const heatClass = (level: number) => {
    if (level === 0) return "bg-white dark:bg-slate-900";
    if (showIncomeHeatmap) {
      return [
        "",
        "bg-emerald-50 dark:bg-emerald-950/30",
        "bg-emerald-100 dark:bg-emerald-950/50",
        "bg-emerald-200 dark:bg-emerald-900/60",
        "bg-emerald-300/80 dark:bg-emerald-800/70",
      ][level];
    }
    return [
      "",
      "bg-rose-50 dark:bg-rose-950/30",
      "bg-rose-100 dark:bg-rose-950/50",
      "bg-rose-200 dark:bg-rose-900/60",
      "bg-rose-300/80 dark:bg-rose-800/70",
    ][level];
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Calendário Financeiro"
        subtitle="Mapa mensal de despesas, receitas, faturas, empréstimos e compromissos"
        actions={
          <>
            <div className="inline-flex items-center gap-1">
              <button
                type="button"
                onClick={() => setYearMonth(shiftYearMonth(yearMonth, -1))}
                className={btnSecondary}
                aria-label="Mês anterior"
              >
                <ChevronLeft className="h-4 w-4" />
              </button>
              <span className="min-w-[92px] text-center text-sm font-semibold">{formatYearMonthPt(yearMonth)}</span>
              <button
                type="button"
                onClick={() => setYearMonth(shiftYearMonth(yearMonth, 1))}
                className={btnSecondary}
                aria-label="Próximo mês"
              >
                <ChevronRight className="h-4 w-4" />
              </button>
            </div>
            <select aria-label="Modo financeiro" value={mode} onChange={(e) => setMode(e.target.value as FinancialMode)} className={`${inputCls} !w-auto`}>
              <option value="BUDGET">Orçamento</option>
              <option value="CASH">Caixa</option>
              <option value="PURCHASES">Compras</option>
            </select>
            <button
              type="button"
              onClick={() => setShowIncomeHeatmap((v) => !v)}
              className={btnSecondary}
              aria-pressed={showIncomeHeatmap}
            >
              Mapa: {showIncomeHeatmap ? "Receitas" : "Despesas"}
            </button>
          </>
        }
      />

      {calQuery.error && <ErrorBanner error={calQuery.error} onReload={() => calQuery.refetch()} />}

      {data && (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <KpiCard label="Despesas realizadas" value={formatCentsBrl(data.totalRealizedExpenseCents, hideValues)} tone="negative" />
            <KpiCard label="Despesas pendentes" value={formatCentsBrl(data.totalPendingExpenseCents, hideValues)} tone="warning" />
            <KpiCard label="Receitas realizadas" value={formatCentsBrl(data.totalRealizedIncomeCents, hideValues)} tone="positive" />
            <KpiCard label="Transferências no mês" value={formatCentsBrl(data.totalTransferCents, hideValues)} />
          </div>

          <div className="grid gap-6 lg:grid-cols-[2fr_1fr]">
            <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900">
              <div className="grid grid-cols-7 gap-1.5 text-center text-xs font-semibold text-slate-500">
                {WEEKDAYS.map((w) => (
                  <div key={w} className="py-1">{w}</div>
                ))}
              </div>
              <div className="mt-1 grid grid-cols-7 gap-1.5">
                {Array.from({ length: firstDayOfWeek }).map((_, i) => (
                  <div key={`pad-${i}`} className="h-20 rounded-xl bg-slate-50/60 dark:bg-slate-950/40" />
                ))}
                {days.map((d) => {
                  const dayNum = Number.parseInt(d.date.slice(8, 10), 10);
                  const isSel = selectedDay?.date === d.date;
                  const expTotal = parseCentsBigInt(d.realizedExpenseCents) + parseCentsBigInt(d.pendingExpenseCents);
                  const incTotal = parseCentsBigInt(d.realizedIncomeCents) + parseCentsBigInt(d.pendingIncomeCents);
                  return (
                    <button
                      key={d.date}
                      type="button"
                      onClick={() => setSelectedDate(d.date)}
                      className={`flex h-20 flex-col justify-between rounded-xl border p-2 text-left transition ${heatClass(d.intensityLevel)} ${
                        isSel
                          ? "border-brand-600 ring-2 ring-brand-500/30"
                          : "border-slate-200 hover:border-slate-400 dark:border-slate-800"
                      }`}
                    >
                      <div className="flex items-center justify-between text-xs font-semibold">
                        <span>{dayNum}</span>
                        {d.hasOverdueCommitment && <span className="h-2 w-2 rounded-full bg-rose-600" title="Vencido" />}
                        {!d.hasOverdueCommitment && d.hasFutureCommitment && (
                          <span className="h-2 w-2 rounded-full bg-amber-500" title="Compromisso futuro" />
                        )}
                      </div>
                      <div className="space-y-0.5 text-[10px] tabular-nums">
                        {expTotal !== 0n && (
                          <p className="truncate font-semibold text-rose-700 dark:text-rose-300">
                            -{formatCentsBrl(expTotal, hideValues)}
                          </p>
                        )}
                        {incTotal > 0n && (
                          <p className="truncate font-semibold text-emerald-700 dark:text-emerald-300">
                            +{formatCentsBrl(incTotal, hideValues)}
                          </p>
                        )}
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>

            <aside className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
              <h2 className="text-sm font-semibold">
                Detalhes de {selectedDay ? formatDateBr(selectedDay.date) : "—"}
              </h2>
              {!selectedDay || selectedDay.events.length === 0 ? (
                <p className="mt-3 text-sm text-slate-500 dark:text-slate-400">Nenhum evento financeiro neste dia.</p>
              ) : (
                <ul className="mt-3 space-y-2">
                  {selectedDay.events.map((ev) => (
                    <li
                      key={`${ev.kind}-${ev.id}`}
                      className="flex items-center justify-between rounded-xl bg-slate-50 px-3 py-2 text-xs dark:bg-slate-800/60"
                    >
                      <div>
                        <p className="font-semibold text-slate-900 dark:text-slate-100">{ev.title}</p>
                        <div className="mt-0.5 flex gap-1.5">
                          <Badge tone={ev.isPending ? "warning" : "neutral"}>{ev.isPending ? "Pendente" : "Realizado"}</Badge>
                        </div>
                      </div>
                      <span
                        className={`font-bold tabular-nums ${
                          ev.isIncome ? "text-emerald-600 dark:text-emerald-400" : "text-slate-900 dark:text-slate-100"
                        }`}
                      >
                        {ev.isIncome ? "+" : ""}
                        {formatCentsBrl(ev.amountCents, hideValues)}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </aside>
          </div>
        </>
      )}
    </div>
  );
}
