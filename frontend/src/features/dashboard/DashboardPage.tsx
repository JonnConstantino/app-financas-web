import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { AlertCircle, ArrowRight, Bell, CalendarClock, Plus } from "lucide-react";

import { financeApi, type FinancialMode, type PeriodPreset } from "../../api/financeApi";
import { CategoryBreakdownChart, IncomeVsExpenseChart } from "../../components/Charts";
import { Badge, ErrorBanner, KpiCard, PageHeader, btnPrimary, btnSecondary, inputCls } from "../../components/ui";
import { useUiPreferences } from "../../components/UiPreferencesContext";
import { formatCentsBrl, formatDateBr, parseCentsBigInt } from "../../lib/money";

const PRESETS: Array<{ value: PeriodPreset; label: string }> = [
  { value: "THIS_MONTH", label: "Este mês" },
  { value: "PREVIOUS_MONTH", label: "Mês passado" },
  { value: "THIS_WEEK", label: "Esta semana" },
  { value: "LAST_N_DAYS", label: "Últimos 30 dias" },
  { value: "THIS_YEAR", label: "Este ano" },
  { value: "TODAY", label: "Hoje" },
];

const MODES: Array<{ value: FinancialMode; label: string }> = [
  { value: "BUDGET", label: "Orçamento (competência)" },
  { value: "CASH", label: "Caixa (pagamentos)" },
  { value: "PURCHASES", label: "Compras (data compra)" },
];

export function DashboardPage() {
  const { hideValues } = useUiPreferences();
  const [preset, setPreset] = useState<PeriodPreset>("THIS_MONTH");
  const [mode, setMode] = useState<FinancialMode>("BUDGET");

  const dashQuery = useQuery({
    queryKey: ["dashboard", preset, mode],
    queryFn: () =>
      financeApi.getDashboard({
        preset,
        mode,
        lastNDays: preset === "LAST_N_DAYS" ? 30 : 7,
      }),
  });

  const remindersQuery = useQuery({
    queryKey: ["reminders"],
    queryFn: financeApi.evaluateReminders,
  });

  const conflictsQuery = useQuery({
    queryKey: ["conflicts", false],
    queryFn: () => financeApi.listConflicts(false),
  });

  const data = dashQuery.data;
  const unresolvedConflicts = conflictsQuery.data?.items.length ?? 0;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Resumo Financeiro"
        subtitle={
          data
            ? `Período ${formatDateBr(data.period.startDate)} a ${formatDateBr(data.period.endDate)} · Cursor #${data.currentCursor}`
            : "Visão consolidada em tempo real diretamente do servidor local"
        }
        actions={
          <>
            <select
              aria-label="Período do resumo"
              value={preset}
              onChange={(e) => setPreset(e.target.value as PeriodPreset)}
              className={`${inputCls} !w-auto`}
            >
              {PRESETS.map((p) => (
                <option key={p.value} value={p.value}>
                  {p.label}
                </option>
              ))}
            </select>
            <select
              aria-label="Modo financeiro"
              value={mode}
              onChange={(e) => setMode(e.target.value as FinancialMode)}
              className={`${inputCls} !w-auto`}
            >
              {MODES.map((m) => (
                <option key={m.value} value={m.value}>
                  {m.label}
                </option>
              ))}
            </select>
            <Link to="/lancamentos" className={btnPrimary}>
              <Plus className="h-4 w-4" aria-hidden="true" />
              Novo lançamento
            </Link>
          </>
        }
      />

      {dashQuery.error && <ErrorBanner error={dashQuery.error} onReload={() => dashQuery.refetch()} />}

      {unresolvedConflicts > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-950 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-100">
          <span className="flex items-center gap-2 font-medium">
            <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
            Existem {unresolvedConflicts} conflito(s) de sincronização reportado(s) pendentes de revisão.
          </span>
          <Link to="/backup" className="font-semibold underline">
            Ver conflitos
          </Link>
        </div>
      )}

      {dashQuery.isLoading && (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
          {Array.from({ length: 5 }).map((_, i) => (
            <div key={i} className="h-24 animate-pulse rounded-2xl bg-slate-200 dark:bg-slate-800" />
          ))}
        </div>
      )}

      {data && (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
            <KpiCard
              label="Saldo consolidado"
              value={formatCentsBrl(data.balances.totalBalanceCents, hideValues)}
              sublabel={`Livre: ${formatCentsBrl(data.balances.totalFreeBalanceCents, hideValues)} · Metas: ${formatCentsBrl(data.balances.totalReservedCents, hideValues)}`}
              tone="brand"
            />
            <KpiCard
              label="Receitas"
              value={formatCentsBrl(data.report.incomeCents, hideValues)}
              sublabel={
                data.comparison?.incomeHasBaseline && data.comparison.incomeDeltaPercent !== null
                  ? `${data.comparison.incomeDeltaPercent >= 0 ? "+" : ""}${data.comparison.incomeDeltaPercent.toFixed(1)}% vs período anterior`
                  : "Recebimentos realizados"
              }
              tone="positive"
            />
            <KpiCard
              label="Despesas líquidas"
              value={formatCentsBrl(data.report.expenseCents, hideValues)}
              sublabel={[
                `Bruto: ${formatCentsBrl(data.report.grossExpenseCents, hideValues)}`,
                `Estornos: ${formatCentsBrl(data.report.refundsCents, hideValues)}`,
                ...(parseCentsBigInt(data.report.anticipationDiscountsCents ?? "0") > 0n
                  ? [`Desc. antecipação: ${formatCentsBrl(data.report.anticipationDiscountsCents ?? "0", hideValues)}`]
                  : []),
                ...(parseCentsBigInt(data.report.otherDebtReductionsCents ?? "0") > 0n
                  ? [`Reduções dívida: ${formatCentsBrl(data.report.otherDebtReductionsCents ?? "0", hideValues)}`]
                  : []),
              ].join(" · ")}
              tone="negative"
            />
            <KpiCard
              label="Resultado do período"
              value={formatCentsBrl(data.report.resultCents, hideValues)}
              sublabel={`Pendente: ${formatCentsBrl(data.report.pendingExpenseCents, hideValues)}`}
              tone={parseCentsBigInt(data.report.resultCents) >= 0n ? "positive" : "negative"}
            />
            <KpiCard
              label="Dívida total aberta"
              value={formatCentsBrl(data.report.totalDebtRemainingCents, hideValues)}
              sublabel={`Cartões: ${formatCentsBrl(data.report.totalCreditCardDebtCents, hideValues)} · Empréstimos: ${formatCentsBrl(data.report.totalLoanDebtCents, hideValues)}`}
              tone={parseCentsBigInt(data.report.totalDebtRemainingCents) > 0n ? "warning" : "default"}
            />
          </div>

          <div className="grid gap-6 lg:grid-cols-2">
            <IncomeVsExpenseChart
              incomeCents={data.report.incomeCents}
              expenseCents={data.report.expenseCents}
              refundsCents={data.report.refundsCents}
              anticipationDiscountsCents={data.report.anticipationDiscountsCents}
              otherDebtReductionsCents={data.report.otherDebtReductionsCents}
              resultCents={data.report.resultCents}
              hideValues={hideValues}
            />
            <CategoryBreakdownChart
              title="Despesas por categoria"
              items={data.report.expenseBreakdown}
              hideValues={hideValues}
            />
          </div>

          <div className="grid gap-6 lg:grid-cols-2">
            {/* Accounts panel */}
            <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
              <div className="mb-3 flex items-center justify-between">
                <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-100">Saldos por conta</h2>
                <Link to="/contas" className="inline-flex items-center gap-1 text-xs font-semibold text-brand-600 hover:underline">
                  Gerenciar contas <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              </div>
              {data.balances.accounts.filter((a) => !a.archived).length === 0 ? (
                <p className="text-sm text-slate-500 dark:text-slate-400">
                  Nenhuma conta cadastrada ainda. Crie sua primeira conta em Contas.
                </p>
              ) : (
                <ul className="divide-y divide-slate-100 dark:divide-slate-800">
                  {data.balances.accounts
                    .filter((a) => !a.archived)
                    .map((acc) => (
                      <li key={acc.id} className="flex items-center justify-between py-2.5 text-sm">
                        <div>
                          <p className="font-medium text-slate-900 dark:text-slate-100">{acc.name}</p>
                          <p className="text-xs text-slate-500 dark:text-slate-400">
                            Livre: {formatCentsBrl(acc.freeBalanceCents, hideValues)}
                            {parseCentsBigInt(acc.reservedCents) > 0n &&
                              ` · Reservado: ${formatCentsBrl(acc.reservedCents, hideValues)}`}
                          </p>
                        </div>
                        <div className="text-right">
                          <p className="font-semibold tabular-nums">{formatCentsBrl(acc.currentBalanceCents, hideValues)}</p>
                          {acc.hasNegativeFreeBalanceWarning && <Badge tone="warning">Saldo livre negativo</Badge>}
                        </div>
                      </li>
                    ))}
                </ul>
              )}
            </section>

            {/* Upcoming commitments + Reminders */}
            <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
              <div className="mb-3 flex items-center justify-between">
                <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-900 dark:text-slate-100">
                  <CalendarClock className="h-4 w-4 text-brand-600" aria-hidden="true" />
                  Próximos compromissos ({data.upcomingCommitmentsCount})
                </h2>
                <Link to="/recorrencias" className="inline-flex items-center gap-1 text-xs font-semibold text-brand-600 hover:underline">
                  Ver todos <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              </div>
              {data.upcomingCommitments.length === 0 ? (
                <p className="text-sm text-slate-500 dark:text-slate-400">Sem compromissos pendentes no momento.</p>
              ) : (
                <ul className="divide-y divide-slate-100 dark:divide-slate-800">
                  {data.upcomingCommitments.map((c) => (
                    <li key={c.id} className="flex items-center justify-between py-2.5 text-sm">
                      <div>
                        <p className="font-medium text-slate-900 dark:text-slate-100">{c.title}</p>
                        <p className="text-xs text-slate-500 dark:text-slate-400">
                          {c.subtitle} · Vencimento {formatDateBr(c.dueDate)}
                        </p>
                      </div>
                      <div className="flex items-center gap-2">
                        {c.isOverdue && <Badge tone="danger">Vencido</Badge>}
                        <span
                          className={`font-semibold tabular-nums ${
                            c.isIncome ? "text-emerald-600 dark:text-emerald-400" : "text-slate-900 dark:text-slate-100"
                          }`}
                        >
                          {c.isIncome ? "+" : ""}
                          {formatCentsBrl(c.amountCents, hideValues)}
                        </span>
                      </div>
                    </li>
                  ))}
                </ul>
              )}

              {remindersQuery.data && remindersQuery.data.items.length > 0 && (
                <div className="mt-4 border-t border-slate-200 pt-3 dark:border-slate-800">
                  <p className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500">
                    <Bell className="h-3.5 w-3.5" /> Lembretes ativos ({remindersQuery.data.items.length})
                  </p>
                  <ul className="space-y-1.5 text-xs">
                    {remindersQuery.data.items.slice(0, 4).map((rem) => (
                      <li key={rem.dedupKey} className="rounded-lg bg-slate-50 px-3 py-2 dark:bg-slate-800/60">
                        <p className="font-semibold">{rem.title}</p>
                        <p className="text-slate-600 dark:text-slate-300">
                          {hideValues ? rem.publicBody : rem.sensitiveBody}
                        </p>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </section>
          </div>

          <div className="flex flex-wrap gap-2">
            <Link to="/planejamento" className={btnSecondary}>
              Orçamentos ({data.budgetsSummaryCount}) e Projeção
            </Link>
            <Link to="/cartoes" className={btnSecondary}>
              Cartões e Faturas
            </Link>
            <Link to="/relatorios" className={btnSecondary}>
              Relatórios e Exportação XLSX/CSV
            </Link>
          </div>
        </>
      )}
    </div>
  );
}
