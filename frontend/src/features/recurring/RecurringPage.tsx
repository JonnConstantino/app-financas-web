import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarPlus, Check, Pause, Play, Plus, SkipForward } from "lucide-react";

import {
  financeApi,
  invalidateAllFinancialQueries,
  type RecurringOccurrenceItem,
  type RecurringRuleItem,
} from "../../api/financeApi";
import {
  Badge,
  EmptyState,
  ErrorBanner,
  Modal,
  PageHeader,
  SuccessBanner,
  btnPrimary,
  btnSecondary,
  inputCls,
  labelCls,
} from "../../components/ui";
import { useUiPreferences } from "../../components/UiPreferencesContext";
import {
  centsToInputValue,
  formatCentsBrl,
  formatDateBr,
  newClientUuid,
  parseBrlToCentsString,
  todayIsoLocal,
} from "../../lib/money";

function addMonthsClamp(startIso: string, months: number): string {
  const [y, m, d] = startIso.split("-").map((v) => Number.parseInt(v, 10));
  const total = (y ?? 2026) * 12 + ((m ?? 1) - 1) + months;
  const ny = Math.floor(total / 12);
  const nm = ((total % 12) + 12) % 12 + 1;
  const maxDay = new Date(ny, nm, 0).getDate();
  return `${String(ny).padStart(4, "0")}-${String(nm).padStart(2, "0")}-${String(Math.min(d ?? 1, maxDay)).padStart(2, "0")}`;
}

export function RecurringPage() {
  const { hideValues } = useUiPreferences();
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<"occurrences" | "rules">("occurrences");
  const [error, setError] = useState<unknown>(null);
  const [success, setSuccess] = useState<string | null>(null);

  // Rule modal
  const [ruleOpen, setRuleOpen] = useState(false);
  const [rType, setRType] = useState<"EXPENSE" | "INCOME">("EXPENSE");
  const [rMethod, setRMethod] = useState<"ACCOUNT" | "CREDIT_CARD">("ACCOUNT");
  const [rDesc, setRDesc] = useState("");
  const [rAmt, setRAmt] = useState("");
  const [rCatId, setRCatId] = useState("");
  const [rAccId, setRAccId] = useState("");
  const [rCardId, setRCardId] = useState("");
  const [rFreq, setRFreq] = useState<RecurringRuleItem["frequency"]>("MONTHLY");
  const [rStart, setRStart] = useState(todayIsoLocal());

  // Confirm occurrence modal
  const [confirmOcc, setConfirmOcc] = useState<RecurringOccurrenceItem | null>(null);
  const [confAmt, setConfAmt] = useState("");
  const [confDate, setConfDate] = useState(todayIsoLocal());

  const recQuery = useQuery({ queryKey: ["recurring-rules"], queryFn: financeApi.listRecurringRules });
  const accQuery = useQuery({ queryKey: ["accounts"], queryFn: () => financeApi.listAccounts(true) });
  const catQuery = useQuery({ queryKey: ["categories"], queryFn: financeApi.listCategories });
  const cardQuery = useQuery({ queryKey: ["credit-cards"], queryFn: financeApi.listCreditCards });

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
      setSuccess(`Recorrência atualizada (commit #${res.commitCursor ?? "—"}).`);
    },
    onError: (err) => {
      setSuccess(null);
      setError(err);
    },
  });

  const rules = recQuery.data?.rules ?? [];
  const occurrences = recQuery.data?.occurrences ?? [];
  const ruleMap = new Map(rules.map((r) => [r.id, r]));
  const activeAccounts = (accQuery.data?.items ?? []).filter((a) => !a.archived);
  const activeCards = (cardQuery.data?.items ?? []).filter((c) => !c.archived);
  const categories = (catQuery.data?.items ?? []).filter((c) => !c.archived);
  const matchingCats = categories.filter((c) => c.type === rType);

  const openNewRule = () => {
    setRType("EXPENSE");
    setRMethod("ACCOUNT");
    setRDesc("");
    setRAmt("");
    setRCatId(categories.find((c) => c.type === "EXPENSE")?.id ?? "");
    setRAccId(activeAccounts[0]?.id ?? "");
    setRCardId(activeCards[0]?.id ?? "");
    setRFreq("MONTHLY");
    setRStart(todayIsoLocal());
    setRuleOpen(true);
  };

  const submitRule = (e: FormEvent) => {
    e.preventDefault();
    const cents = parseBrlToCentsString(rAmt, { allowNegative: false, allowZero: false });
    if (!cents) {
      setError(new Error("Informe um valor previsto positivo."));
      return;
    }
    const newRuleId = newClientUuid();
    commandMutation.mutate(
      {
        command: "recurringRule.create",
        payload: {
          id: newRuleId,
          type: rType,
          paymentMethod: rMethod,
          description: rDesc.trim(),
          expectedAmountCents: cents,
          categoryId: rCatId,
          accountId: rMethod === "ACCOUNT" ? rAccId : null,
          cardId: rMethod === "CREDIT_CARD" ? rCardId : null,
          frequency: rFreq,
          intervalValue: 1,
          startDate: rStart,
          active: true,
        },
      },
      { onSuccess: () => setRuleOpen(false) },
    );
  };

  const generateNext3Occurrences = (rule: RecurringRuleItem) => {
    const baseDates = [0, 1, 2].map((i) => addMonthsClamp(rule.startDate, i));
    commandMutation.mutate({
      command: "recurringOccurrence.generate",
      payload: {
        ruleId: rule.id,
        occurrences: baseDates.map((d) => ({
          id: newClientUuid(),
          plannedDate: d,
          effectiveDate: d,
          plannedAmountCents: rule.expectedAmountCents,
        })),
      },
      revs: [{ type: "recurring_rule", id: rule.id, revision: rule.revision }],
    });
  };

  const submitConfirm = (e: FormEvent) => {
    e.preventDefault();
    if (!confirmOcc) return;
    const rule = ruleMap.get(confirmOcc.ruleId);
    const cents = parseBrlToCentsString(confAmt, { allowNegative: false, allowZero: false });
    if (!cents) {
      setError(new Error("Valor inválido."));
      return;
    }
    commandMutation.mutate(
      {
        command: "recurringOccurrence.confirm",
        payload: {
          occurrenceId: confirmOcc.id,
          ruleId: confirmOcc.ruleId,
          actualAmountCents: cents,
          actualDate: confDate,
          createdTransactionId: rule?.paymentMethod === "ACCOUNT" ? newClientUuid() : undefined,
          createdPurchaseId: rule?.paymentMethod === "CREDIT_CARD" ? newClientUuid() : undefined,
          createdInstallmentId: rule?.paymentMethod === "CREDIT_CARD" ? newClientUuid() : undefined,
        },
        revs: [
          { type: "recurring_occurrence", id: confirmOcc.id, revision: confirmOcc.revision },
          ...(rule ? [{ type: "recurring_rule", id: rule.id, revision: rule.revision }] : []),
        ],
      },
      { onSuccess: () => setConfirmOcc(null) },
    );
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Recorrências e Compromissos"
        subtitle="Contas fixas, receitas recorrentes e confirmação atômica protegida contra duplicidade"
        actions={
          <button
            type="button"
            onClick={openNewRule}
            disabled={activeAccounts.length === 0 || categories.length === 0}
            className={btnPrimary}
          >
            <Plus className="h-4 w-4" aria-hidden="true" />
            Nova recorrência
          </button>
        }
      />

      <ErrorBanner
        error={error ?? recQuery.error}
        onDismiss={() => setError(null)}
        onReload={() => invalidateAllFinancialQueries(queryClient)}
      />
      <SuccessBanner message={success} onDismiss={() => setSuccess(null)} />

      <div className="flex gap-2 border-b border-slate-200 dark:border-slate-800" role="tablist">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "occurrences"}
          onClick={() => setTab("occurrences")}
          className={`border-b-2 px-4 py-2 text-sm font-semibold ${
            tab === "occurrences" ? "border-brand-600 text-brand-700 dark:text-brand-300" : "border-transparent text-slate-500"
          }`}
        >
          Ocorrências ({occurrences.length})
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "rules"}
          onClick={() => setTab("rules")}
          className={`border-b-2 px-4 py-2 text-sm font-semibold ${
            tab === "rules" ? "border-brand-600 text-brand-700 dark:text-brand-300" : "border-transparent text-slate-500"
          }`}
        >
          Regras ({rules.length})
        </button>
      </div>

      {tab === "occurrences" ? (
        occurrences.length === 0 ? (
          <EmptyState
            title="Nenhuma ocorrência gerada"
            description="Crie uma regra recorrente e clique em Gerar ocorrências na aba Regras."
          />
        ) : (
          <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200 bg-slate-50 text-xs uppercase text-slate-500 dark:border-slate-800 dark:bg-slate-800/60">
                <tr>
                  <th className="px-4 py-3">Data efetiva</th>
                  <th className="px-4 py-3">Descrição</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3 text-right">Valor previsto</th>
                  <th className="px-4 py-3 text-right">Ações</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {occurrences.map((occ) => {
                  const rule = ruleMap.get(occ.ruleId);
                  return (
                    <tr key={occ.id}>
                      <td className="px-4 py-3 tabular-nums">{formatDateBr(occ.effectiveDate)}</td>
                      <td className="px-4 py-3 font-medium">
                        {occ.overrideDescription ?? rule?.description ?? "Recorrência"}
                      </td>
                      <td className="px-4 py-3">
                        <Badge
                          tone={
                            occ.status === "REALIZED"
                              ? "success"
                              : occ.status === "PLANNED"
                                ? "warning"
                                : "neutral"
                          }
                        >
                          {occ.status === "REALIZED"
                            ? "Confirmada"
                            : occ.status === "PLANNED"
                              ? "Prevista"
                              : occ.status === "SKIPPED"
                                ? "Ignorada"
                                : "Cancelada"}
                        </Badge>
                      </td>
                      <td className="px-4 py-3 text-right font-semibold tabular-nums">
                        {formatCentsBrl(occ.plannedAmountCents, hideValues)}
                      </td>
                      <td className="px-4 py-3 text-right">
                        {occ.status === "PLANNED" && (
                          <div className="inline-flex gap-1.5">
                            <button
                              type="button"
                              onClick={() => {
                                setConfirmOcc(occ);
                                setConfAmt(centsToInputValue(occ.plannedAmountCents));
                                setConfDate(occ.effectiveDate <= todayIsoLocal() ? occ.effectiveDate : todayIsoLocal());
                              }}
                              className={btnPrimary}
                            >
                              <Check className="h-3.5 w-3.5" /> Confirmar
                            </button>
                            <button
                              type="button"
                              onClick={() =>
                                commandMutation.mutate({
                                  command: "recurringOccurrence.update",
                                  payload: {
                                    occurrenceId: occ.id,
                                    effectiveDate: occ.effectiveDate,
                                    plannedAmountCents: occ.plannedAmountCents,
                                    status: "SKIPPED",
                                  },
                                  revs: [{ type: "recurring_occurrence", id: occ.id, revision: occ.revision }],
                                })
                              }
                              className={btnSecondary}
                            >
                              <SkipForward className="h-3.5 w-3.5" /> Pular
                            </button>
                          </div>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )
      ) : rules.length === 0 ? (
        <EmptyState title="Nenhuma regra recorrente" description="Crie regras para contas fixas mensais, assinaturas ou salário." />
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {rules.map((r) => (
            <div key={r.id} className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <h3 className="font-semibold">{r.description}</h3>
                  <p className="text-xs text-slate-500">
                    {r.type === "INCOME" ? "Receita" : "Despesa"} · {r.paymentMethod === "CREDIT_CARD" ? "Cartão" : "Conta"} · Início {formatDateBr(r.startDate)}
                  </p>
                </div>
                <Badge tone={r.active ? "success" : "neutral"}>{r.active ? "Ativa" : "Pausada"}</Badge>
              </div>
              <p className="mt-2 text-lg font-bold tabular-nums">{formatCentsBrl(r.expectedAmountCents, hideValues)}</p>
              <div className="mt-3 flex flex-wrap gap-2">
                <button type="button" onClick={() => generateNext3Occurrences(r)} className={btnSecondary}>
                  <CalendarPlus className="h-3.5 w-3.5" /> Gerar próximas 3
                </button>
                <button
                  type="button"
                  onClick={() =>
                    commandMutation.mutate({
                      command: "recurringRule.setActive",
                      payload: { id: r.id, active: !r.active },
                      revs: [{ type: "recurring_rule", id: r.id, revision: r.revision }],
                    })
                  }
                  className={btnSecondary}
                >
                  {r.active ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
                  {r.active ? "Pausar" : "Ativar"}
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      <Modal open={ruleOpen} title="Nova regra recorrente" onClose={() => setRuleOpen(false)}>
        <form onSubmit={submitRule} className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="rr-type" className={labelCls}>Tipo</label>
              <select
                id="rr-type"
                value={rType}
                onChange={(e) => {
                  const v = e.target.value as "EXPENSE" | "INCOME";
                  setRType(v);
                  if (v === "INCOME") setRMethod("ACCOUNT");
                  setRCatId(categories.find((c) => c.type === v)?.id ?? "");
                }}
                className={inputCls}
              >
                <option value="EXPENSE">Despesa</option>
                <option value="INCOME">Receita</option>
              </select>
            </div>
            <div>
              <label htmlFor="rr-method" className={labelCls}>Meio</label>
              <select
                id="rr-method"
                value={rMethod}
                disabled={rType === "INCOME"}
                onChange={(e) => setRMethod(e.target.value as "ACCOUNT" | "CREDIT_CARD")}
                className={inputCls}
              >
                <option value="ACCOUNT">Conta</option>
                <option value="CREDIT_CARD">Cartão de crédito</option>
              </select>
            </div>
          </div>
          <div>
            <label htmlFor="rr-desc" className={labelCls}>Descrição</label>
            <input id="rr-desc" required value={rDesc} onChange={(e) => setRDesc(e.target.value)} className={inputCls} placeholder="Ex.: Internet Fibra" />
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            <div>
              <label htmlFor="rr-amt" className={labelCls}>Valor previsto (R$)</label>
              <input id="rr-amt" required value={rAmt} onChange={(e) => setRAmt(e.target.value)} className={inputCls} placeholder="99,90" />
            </div>
            <div>
              <label htmlFor="rr-freq" className={labelCls}>Frequência</label>
              <select id="rr-freq" value={rFreq} onChange={(e) => setRFreq(e.target.value as RecurringRuleItem["frequency"])} className={inputCls}>
                <option value="MONTHLY">Mensal</option>
                <option value="WEEKLY">Semanal</option>
                <option value="BIWEEKLY">Quinzenal</option>
                <option value="YEARLY">Anual</option>
              </select>
            </div>
            <div>
              <label htmlFor="rr-start" className={labelCls}>Data inicial</label>
              <input id="rr-start" type="date" required value={rStart} onChange={(e) => setRStart(e.target.value)} className={inputCls} />
            </div>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="rr-cat" className={labelCls}>Categoria</label>
              <select id="rr-cat" required value={rCatId} onChange={(e) => setRCatId(e.target.value)} className={inputCls}>
                {matchingCats.map((c) => (
                  <option key={c.id} value={c.id}>{c.name}</option>
                ))}
              </select>
            </div>
            {rMethod === "ACCOUNT" ? (
              <div>
                <label htmlFor="rr-acc" className={labelCls}>Conta</label>
                <select id="rr-acc" required value={rAccId} onChange={(e) => setRAccId(e.target.value)} className={inputCls}>
                  {activeAccounts.map((a) => (
                    <option key={a.id} value={a.id}>{a.name}</option>
                  ))}
                </select>
              </div>
            ) : (
              <div>
                <label htmlFor="rr-card" className={labelCls}>Cartão</label>
                <select id="rr-card" required value={rCardId} onChange={(e) => setRCardId(e.target.value)} className={inputCls}>
                  {activeCards.map((c) => (
                    <option key={c.id} value={c.id}>{c.name}</option>
                  ))}
                </select>
              </div>
            )}
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setRuleOpen(false)} className={btnSecondary}>Cancelar</button>
            <button type="submit" disabled={commandMutation.isPending} className={btnPrimary}>Salvar recorrência</button>
          </div>
        </form>
      </Modal>

      <Modal open={Boolean(confirmOcc)} title="Confirmar ocorrência recorrente" onClose={() => setConfirmOcc(null)}>
        <form onSubmit={submitConfirm} className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="co-amt" className={labelCls}>Valor efetivo (R$)</label>
              <input id="co-amt" required value={confAmt} onChange={(e) => setConfAmt(e.target.value)} className={inputCls} />
            </div>
            <div>
              <label htmlFor="co-date" className={labelCls}>Data efetiva</label>
              <input id="co-date" type="date" required value={confDate} onChange={(e) => setConfDate(e.target.value)} className={inputCls} />
            </div>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setConfirmOcc(null)} className={btnSecondary}>Cancelar</button>
            <button type="submit" disabled={commandMutation.isPending} className={btnPrimary}>Confirmar e lançar</button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
