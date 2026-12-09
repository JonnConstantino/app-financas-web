import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ChevronLeft, ChevronRight, Minus, Plus, Target, Trash2 } from "lucide-react";

import {
  financeApi,
  invalidateAllFinancialQueries,
  type GoalSummaryItem,
} from "../../api/financeApi";
import { CashflowProjectionChart } from "../../components/Charts";
import {
  Badge,
  ColorPicker,
  EmptyState,
  ErrorBanner,
  KpiCard,
  Modal,
  PageHeader,
  SuccessBanner,
  btnDanger,
  btnPrimary,
  btnSecondary,
  inputCls,
  labelCls,
} from "../../components/ui";
import { useUiPreferences } from "../../components/UiPreferencesContext";
import {
  cssToColorHex,
  currentYearMonth,
  formatCentsBrl,
  formatDateBr,
  formatYearMonthPt,
  newClientUuid,
  parseBrlToCentsString,
  shiftYearMonth,
  todayIsoLocal,
} from "../../lib/money";

export function PlanningPage() {
  const { hideValues } = useUiPreferences();
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<"budgets" | "projection" | "goals">("budgets");
  const [error, setError] = useState<unknown>(null);
  const [success, setSuccess] = useState<string | null>(null);

  // Budgets state
  const [yearMonth, setYearMonth] = useState(currentYearMonth());
  const [budgetModalOpen, setBudgetModalOpen] = useState(false);
  const [bCatId, setBCatId] = useState("");
  const [bLimit, setBLimit] = useState("");
  const [bWarn, setBWarn] = useState("80");
  const [bExc, setBExc] = useState("100");
  const [bRepeat, setBRepeat] = useState(true);

  // Projection state
  const [horizon, setHorizon] = useState(6);
  const [projAccId, setProjAccId] = useState("");
  const [includeBudgetScenario, setIncludeBudgetScenario] = useState(false);

  // Goals state
  const [goalModalOpen, setGoalModalOpen] = useState(false);
  const [gName, setGName] = useState("");
  const [gTarget, setGTarget] = useState("");
  const [gDeadline, setGDeadline] = useState("");
  const [gColor, setGColor] = useState("#0891b2");

  const [reserveModal, setReserveModal] = useState<{ goal: GoalSummaryItem; mode: "reserve" | "release" } | null>(null);
  const [resAccId, setResAccId] = useState("");
  const [resAmt, setResAmt] = useState("");
  const [resDate, setResDate] = useState(todayIsoLocal());
  const [resNote, setResNote] = useState("");

  const accountsQuery = useQuery({ queryKey: ["accounts"], queryFn: () => financeApi.listAccounts(true) });
  const catsQuery = useQuery({ queryKey: ["categories"], queryFn: financeApi.listCategories });
  const budgetsQuery = useQuery({
    queryKey: ["planning-budgets", yearMonth],
    queryFn: () => financeApi.getPlanningBudgets(yearMonth),
  });
  const projectionQuery = useQuery({
    queryKey: ["planning-projection", horizon, projAccId, includeBudgetScenario],
    queryFn: () =>
      financeApi.getPlanningProjection({
        horizonMonths: horizon,
        accountId: projAccId || undefined,
        includeBudgetScenario,
      }),
  });
  const goalsQuery = useQuery({ queryKey: ["planning-goals"], queryFn: financeApi.getPlanningGoals });

  const commandMutation = useMutation({
    mutationFn: ({
      command,
      payload,
      revs,
    }: {
      command: string;
      payload: Record<string, unknown>;
      revs?: Array<{ type: string; id: string; revision: string }>;
    }) => financeApi.executeCommand(command, payload, revs ?? []),
    onSuccess: async (res) => {
      setError(null);
      await invalidateAllFinancialQueries(queryClient);
      setSuccess(`Planejamento atualizado (commit #${res.commitCursor ?? "—"}).`);
    },
    onError: (err) => {
      setSuccess(null);
      setError(err);
    },
  });

  const activeAccounts = (accountsQuery.data?.items ?? []).filter((a) => !a.archived);
  const expenseCats = (catsQuery.data?.items ?? []).filter((c) => !c.archived && c.type === "EXPENSE");
  const budgets = budgetsQuery.data?.items ?? [];
  const goals = goalsQuery.data?.items ?? [];

  const submitBudget = (e: FormEvent) => {
    e.preventDefault();
    const limitCents = parseBrlToCentsString(bLimit, { allowNegative: false, allowZero: false });
    if (!limitCents) {
      setError(new Error("Informe um limite positivo."));
      return;
    }
    commandMutation.mutate(
      {
        command: "budget.upsert",
        payload: {
          id: newClientUuid(),
          categoryId: bCatId,
          yearMonth,
          limitCents,
          warningThresholdPercent: Number.parseInt(bWarn, 10) || 80,
          exceededThresholdPercent: Number.parseInt(bExc, 10) || 100,
          repeatFollowingMonths: bRepeat,
        },
      },
      { onSuccess: () => setBudgetModalOpen(false) },
    );
  };

  const submitGoal = (e: FormEvent) => {
    e.preventDefault();
    const targetCents = parseBrlToCentsString(gTarget, { allowNegative: false, allowZero: false });
    if (!targetCents) {
      setError(new Error("Informe um objetivo positivo."));
      return;
    }
    commandMutation.mutate(
      {
        command: "goal.create",
        payload: {
          id: newClientUuid(),
          name: gName.trim(),
          targetCents,
          deadline: gDeadline || null,
          colorHex: cssToColorHex(gColor),
          iconName: "savings",
          state: "ACTIVE",
        },
      },
      { onSuccess: () => setGoalModalOpen(false) },
    );
  };

  const submitReserve = (e: FormEvent) => {
    e.preventDefault();
    if (!reserveModal) return;
    const cents = parseBrlToCentsString(resAmt, { allowNegative: false, allowZero: false });
    if (!cents) {
      setError(new Error("Informe um valor positivo."));
      return;
    }
    const acc = activeAccounts.find((a) => a.id === resAccId);
    commandMutation.mutate(
      {
        command: reserveModal.mode === "reserve" ? "goal.reserve" : "goal.release",
        payload: {
          eventId: newClientUuid(),
          goalId: reserveModal.goal.id,
          accountId: resAccId,
          amountCents: cents,
          date: resDate,
          note: resNote.trim() || null,
        },
        revs: [
          { type: "goal", id: reserveModal.goal.id, revision: reserveModal.goal.revision },
          ...(acc ? [{ type: "account", id: acc.id, revision: acc.revision }] : []),
        ],
      },
      { onSuccess: () => setReserveModal(null) },
    );
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Planejamento"
        subtitle="Orçamentos mensais com herança, projeção de fluxo de caixa e metas com reserva de saldo livre"
      />

      <ErrorBanner
        error={error ?? budgetsQuery.error ?? projectionQuery.error ?? goalsQuery.error}
        onDismiss={() => setError(null)}
        onReload={() => invalidateAllFinancialQueries(queryClient)}
      />
      <SuccessBanner message={success} onDismiss={() => setSuccess(null)} />

      <div className="flex gap-2 border-b border-slate-200 dark:border-slate-800" role="tablist">
        {(
          [
            ["budgets", "Orçamentos"],
            ["projection", "Projeção de Caixa"],
            ["goals", "Metas e Reservas"],
          ] as const
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            role="tab"
            aria-selected={tab === key}
            onClick={() => setTab(key)}
            className={`border-b-2 px-4 py-2 text-sm font-semibold ${
              tab === key
                ? "border-brand-600 text-brand-700 dark:text-brand-300"
                : "border-transparent text-slate-500 hover:text-slate-900 dark:text-slate-400"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {/* BUDGETS TAB */}
      {tab === "budgets" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="inline-flex items-center gap-1">
              <button type="button" onClick={() => setYearMonth(shiftYearMonth(yearMonth, -1))} className={btnSecondary} aria-label="Mês anterior">
                <ChevronLeft className="h-4 w-4" />
              </button>
              <span className="min-w-[92px] text-center text-sm font-semibold">{formatYearMonthPt(yearMonth)}</span>
              <button type="button" onClick={() => setYearMonth(shiftYearMonth(yearMonth, 1))} className={btnSecondary} aria-label="Próximo mês">
                <ChevronRight className="h-4 w-4" />
              </button>
            </div>
            <button
              type="button"
              onClick={() => {
                setBCatId(expenseCats[0]?.id ?? "");
                setBLimit("");
                setBWarn("80");
                setBExc("100");
                setBRepeat(true);
                setBudgetModalOpen(true);
              }}
              disabled={expenseCats.length === 0}
              className={btnPrimary}
            >
              <Plus className="h-4 w-4" /> Definir orçamento
            </button>
          </div>

          {budgets.length === 0 ? (
            <EmptyState
              title="Nenhum orçamento definido para este mês"
              description="Defina limites por categoria de despesa para acompanhar consumo realizado, comprometido e recorrente."
            />
          ) : (
            <div className="grid gap-4 md:grid-cols-2">
              {budgets.map((b) => {
                const pct = Math.min(100, Math.max(0, b.usagePercent));
                return (
                  <div key={`${b.budgetId}-${b.categoryId}`} className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="flex items-center gap-2">
                          <h3 className="font-semibold">{b.categoryName}</h3>
                          <Badge tone={b.alertLevel === "EXCEEDED" ? "danger" : b.alertLevel === "WARNING" ? "warning" : "success"}>
                            {b.usagePercent.toFixed(0)}%
                          </Badge>
                          {b.isInheritedFromPreviousMonth && <Badge tone="info">Herdado</Badge>}
                        </div>
                        <p className="mt-0.5 text-xs text-slate-500">
                          Consumido {formatCentsBrl(b.totalConsumedCents, hideValues)} de {formatCentsBrl(b.limitCents, hideValues)}
                        </p>
                      </div>
                      {!b.isInheritedFromPreviousMonth && (
                        <button
                          type="button"
                          onClick={() =>
                            commandMutation.mutate({
                              command: "budget.delete",
                              payload: { id: b.budgetId },
                              revs: [{ type: "budget", id: b.budgetId, revision: b.revision }],
                            })
                          }
                          className={btnDanger}
                          aria-label={`Excluir orçamento de ${b.categoryName}`}
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      )}
                    </div>
                    <div className="mt-3 h-2 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
                      <div
                        className={`h-full rounded-full ${
                          b.alertLevel === "EXCEEDED"
                            ? "bg-rose-600"
                            : b.alertLevel === "WARNING"
                              ? "bg-amber-500"
                              : "bg-emerald-600"
                        }`}
                        style={{ width: `${pct}%` }}
                      />
                    </div>
                    <div className="mt-2 flex flex-wrap justify-between text-xs text-slate-500">
                      <span>Realizado: {formatCentsBrl(b.realizedCents, hideValues)}</span>
                      <span>Pendente: {formatCentsBrl(b.committedPendingCents, hideValues)}</span>
                      <span>Restante: {formatCentsBrl(b.remainingCents, hideValues)}</span>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* PROJECTION TAB */}
      {tab === "projection" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-3 rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <select aria-label="Horizonte" value={horizon} onChange={(e) => setHorizon(Number(e.target.value))} className={`${inputCls} !w-auto`}>
              {[3, 6, 9, 12].map((h) => (
                <option key={h} value={h}>Horizonte: {h} meses</option>
              ))}
            </select>
            <select aria-label="Conta da projeção" value={projAccId} onChange={(e) => setProjAccId(e.target.value)} className={`${inputCls} !w-auto`}>
              <option value="">Todas as contas (consolidado)</option>
              {activeAccounts.map((a) => (
                <option key={a.id} value={a.id}>{a.name}</option>
              ))}
            </select>
            <label className="flex items-center gap-2 text-xs font-medium text-slate-700 dark:text-slate-300">
              <input
                type="checkbox"
                checked={includeBudgetScenario}
                onChange={(e) => setIncludeBudgetScenario(e.target.checked)}
              />
              Incluir cenário conservador de orçamentos não gastos
            </label>
          </div>

          {projectionQuery.data && (
            <>
              {projectionQuery.data.hasAnyNegativeBalance && (
                <div className="flex items-center gap-2 rounded-2xl border border-rose-300 bg-rose-50 px-4 py-3 text-sm text-rose-900 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-100">
                  <AlertTriangle className="h-4 w-4 shrink-0" />
                  Atenção: há risco de saldo negativo projetado dentro do horizonte selecionado.
                </div>
              )}

              <div className="grid gap-4 sm:grid-cols-3">
                <KpiCard
                  label="Saldo inicial real"
                  value={formatCentsBrl(projectionQuery.data.startingRealBalanceCents, hideValues)}
                  tone="brand"
                />
                <KpiCard
                  label="Itens vencidos incluídos"
                  value={String(projectionQuery.data.overdueIncludedCount)}
                  sublabel={`Impacto líquido: ${formatCentsBrl(projectionQuery.data.overdueNetCents, hideValues)}`}
                />
                <KpiCard
                  label="Saldo final projetado"
                  value={formatCentsBrl(
                    projectionQuery.data.months[projectionQuery.data.months.length - 1]?.closingBalanceCents ?? "0",
                    hideValues,
                  )}
                  tone={projectionQuery.data.hasAnyNegativeBalance ? "negative" : "positive"}
                />
              </div>

              <CashflowProjectionChart projection={projectionQuery.data} hideValues={hideValues} />

              <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-200 bg-slate-50 uppercase text-slate-500 dark:border-slate-800 dark:bg-slate-800/60">
                    <tr>
                      <th className="px-4 py-3">Mês</th>
                      <th className="px-4 py-3 text-right">Abertura</th>
                      <th className="px-4 py-3 text-right">Entradas</th>
                      <th className="px-4 py-3 text-right">Saídas</th>
                      <th className="px-4 py-3 text-right">Menor saldo</th>
                      <th className="px-4 py-3 text-right">Fechamento</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {projectionQuery.data.months.map((m) => (
                      <tr key={m.yearMonth}>
                        <td className="px-4 py-2.5 font-semibold">{formatYearMonthPt(m.yearMonth)}</td>
                        <td className="px-4 py-2.5 text-right tabular-nums">{formatCentsBrl(m.openingBalanceCents, hideValues)}</td>
                        <td className="px-4 py-2.5 text-right tabular-nums text-emerald-600 dark:text-emerald-400">
                          +{formatCentsBrl(m.expectedInflowsCents, hideValues)}
                        </td>
                        <td className="px-4 py-2.5 text-right tabular-nums text-rose-600 dark:text-rose-400">
                          -{formatCentsBrl(m.expectedOutflowsCents, hideValues)}
                        </td>
                        <td
                          className={`px-4 py-2.5 text-right font-semibold tabular-nums ${
                            m.hasIntraMonthNegativeBalance ? "text-rose-600 dark:text-rose-400" : ""
                          }`}
                        >
                          {formatCentsBrl(m.lowestProjectedBalanceCents, hideValues)}
                        </td>
                        <td className="px-4 py-2.5 text-right font-bold tabular-nums">
                          {formatCentsBrl(m.closingBalanceCents, hideValues)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      )}

      {/* GOALS TAB */}
      {tab === "goals" && (
        <div className="space-y-4">
          <div className="flex justify-end">
            <button
              type="button"
              onClick={() => {
                setGName("");
                setGTarget("");
                setGDeadline("");
                setGColor("#0891b2");
                setGoalModalOpen(true);
              }}
              className={btnPrimary}
            >
              <Target className="h-4 w-4" /> Nova meta
            </button>
          </div>

          {goals.length === 0 ? (
            <EmptyState
              title="Nenhuma meta cadastrada"
              description="Crie metas financeiras e reserve parte do saldo livre das suas contas sem movimentar caixa."
            />
          ) : (
            <div className="grid gap-4 md:grid-cols-2">
              {goals.map((g) => (
                <article key={g.id} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
                  <div className="flex items-start justify-between">
                    <div>
                      <h3 className="font-semibold text-slate-900 dark:text-slate-100">{g.name}</h3>
                      <p className="text-xs text-slate-500">
                        Objetivo: {formatCentsBrl(g.targetCents, hideValues)}
                        {g.deadline ? ` · Prazo ${formatDateBr(g.deadline)}` : ""}
                      </p>
                    </div>
                    <Badge tone="info">{g.progressPercent.toFixed(0)}%</Badge>
                  </div>
                  <div className="mt-3 h-2 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
                    <div
                      className="h-full rounded-full bg-brand-600"
                      style={{ width: `${Math.min(100, Math.max(0, g.progressPercent))}%` }}
                    />
                  </div>
                  <p className="mt-2 text-xs text-slate-600 dark:text-slate-300">
                    Reservado: <strong className="tabular-nums">{formatCentsBrl(g.totalReservedCents, hideValues)}</strong> · Faltam:{" "}
                    <strong className="tabular-nums">{formatCentsBrl(g.remainingToTargetCents, hideValues)}</strong>
                  </p>
                  {g.allocationsByAccount.length > 0 && (
                    <div className="mt-2 flex flex-wrap gap-1.5">
                      {g.allocationsByAccount.map((a) => (
                        <Badge key={a.accountId}>
                          {a.accountName}: {formatCentsBrl(a.reservedCents, hideValues)}
                        </Badge>
                      ))}
                    </div>
                  )}
                  <div className="mt-4 flex gap-2">
                    <button
                      type="button"
                      disabled={activeAccounts.length === 0}
                      onClick={() => {
                        setReserveModal({ goal: g, mode: "reserve" });
                        setResAccId(activeAccounts[0]?.id ?? "");
                        setResAmt("");
                        setResDate(todayIsoLocal());
                        setResNote("");
                      }}
                      className={btnPrimary}
                    >
                      <Plus className="h-3.5 w-3.5" /> Reservar
                    </button>
                    <button
                      type="button"
                      disabled={g.allocationsByAccount.length === 0}
                      onClick={() => {
                        setReserveModal({ goal: g, mode: "release" });
                        setResAccId(g.allocationsByAccount[0]?.accountId ?? "");
                        setResAmt("");
                        setResDate(todayIsoLocal());
                        setResNote("");
                      }}
                      className={btnSecondary}
                    >
                      <Minus className="h-3.5 w-3.5" /> Liberar
                    </button>
                  </div>
                </article>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Budget Modal */}
      <Modal open={budgetModalOpen} title={`Definir orçamento — ${formatYearMonthPt(yearMonth)}`} onClose={() => setBudgetModalOpen(false)}>
        <form onSubmit={submitBudget} className="space-y-4">
          <div>
            <label htmlFor="bg-cat" className={labelCls}>Categoria de despesa</label>
            <select id="bg-cat" required value={bCatId} onChange={(e) => setBCatId(e.target.value)} className={inputCls}>
              {expenseCats.map((c) => (
                <option key={c.id} value={c.id}>{c.name}</option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor="bg-lim" className={labelCls}>Limite mensal (R$)</label>
            <input id="bg-lim" required value={bLimit} onChange={(e) => setBLimit(e.target.value)} className={inputCls} placeholder="800,00" />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label htmlFor="bg-w" className={labelCls}>Alerta (%)</label>
              <input id="bg-w" type="number" min={1} max={100} value={bWarn} onChange={(e) => setBWarn(e.target.value)} className={inputCls} />
            </div>
            <div>
              <label htmlFor="bg-e" className={labelCls}>Excedido (%)</label>
              <input id="bg-e" type="number" min={1} max={200} value={bExc} onChange={(e) => setBExc(e.target.value)} className={inputCls} />
            </div>
          </div>
          <label className="flex items-center gap-2 text-xs">
            <input type="checkbox" checked={bRepeat} onChange={(e) => setBRepeat(e.target.checked)} />
            Herdar automaticamente nos meses seguintes
          </label>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setBudgetModalOpen(false)} className={btnSecondary}>Cancelar</button>
            <button type="submit" disabled={commandMutation.isPending} className={btnPrimary}>Salvar orçamento</button>
          </div>
        </form>
      </Modal>

      {/* Goal Modal */}
      <Modal open={goalModalOpen} title="Nova meta financeira" onClose={() => setGoalModalOpen(false)}>
        <form onSubmit={submitGoal} className="space-y-4">
          <div>
            <label htmlFor="gl-name" className={labelCls}>Nome da meta</label>
            <input id="gl-name" required value={gName} onChange={(e) => setGName(e.target.value)} className={inputCls} placeholder="Ex.: Reserva de emergência" />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label htmlFor="gl-target" className={labelCls}>Valor objetivo (R$)</label>
              <input id="gl-target" required value={gTarget} onChange={(e) => setGTarget(e.target.value)} className={inputCls} placeholder="10000,00" />
            </div>
            <div>
              <label htmlFor="gl-dead" className={labelCls}>Prazo (opcional)</label>
              <input id="gl-dead" type="date" value={gDeadline} onChange={(e) => setGDeadline(e.target.value)} className={inputCls} />
            </div>
          </div>
          <div>
            <span className={labelCls}>Cor</span>
            <ColorPicker value={gColor} onChange={setGColor} />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setGoalModalOpen(false)} className={btnSecondary}>Cancelar</button>
            <button type="submit" disabled={commandMutation.isPending} className={btnPrimary}>Criar meta</button>
          </div>
        </form>
      </Modal>

      {/* Reserve / Release Modal */}
      <Modal
        open={Boolean(reserveModal)}
        title={`${reserveModal?.mode === "reserve" ? "Reservar saldo livre" : "Liberar reserva"} — ${reserveModal?.goal.name ?? ""}`}
        onClose={() => setReserveModal(null)}
      >
        <form onSubmit={submitReserve} className="space-y-4">
          <div>
            <label htmlFor="rs-acc" className={labelCls}>Conta</label>
            <select id="rs-acc" required value={resAccId} onChange={(e) => setResAccId(e.target.value)} className={inputCls}>
              {activeAccounts.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name} (livre: {formatCentsBrl(a.freeBalanceCents, hideValues)})
                </option>
              ))}
            </select>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label htmlFor="rs-amt" className={labelCls}>Valor (R$)</label>
              <input id="rs-amt" required value={resAmt} onChange={(e) => setResAmt(e.target.value)} className={inputCls} placeholder="250,00" />
            </div>
            <div>
              <label htmlFor="rs-dt" className={labelCls}>Data</label>
              <input id="rs-dt" type="date" required value={resDate} onChange={(e) => setResDate(e.target.value)} className={inputCls} />
            </div>
          </div>
          <div>
            <label htmlFor="rs-note" className={labelCls}>Observação</label>
            <input id="rs-note" value={resNote} onChange={(e) => setResNote(e.target.value)} className={inputCls} />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setReserveModal(null)} className={btnSecondary}>Cancelar</button>
            <button type="submit" disabled={commandMutation.isPending} className={btnPrimary}>Confirmar</button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
