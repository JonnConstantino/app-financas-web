import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCheck, DollarSign, Plus, Trash2 } from "lucide-react";

import {
  financeApi,
  invalidateAllFinancialQueries,
  type LoanInstallmentItem,
  type LoanSummaryItem,
} from "../../api/financeApi";
import {
  Badge,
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
  centsToInputValue,
  formatCentsBrl,
  formatDateBr,
  newClientUuid,
  parseBrlToCentsString,
  parseCentsBigInt,
  splitInstallmentsCents,
  todayIsoLocal,
} from "../../lib/money";

function addMonthsIso(iso: string, months: number): string {
  const [y, m, d] = iso.split("-").map((v) => Number.parseInt(v, 10));
  const total = (y ?? 2026) * 12 + ((m ?? 1) - 1) + months;
  const ny = Math.floor(total / 12);
  const nm = ((total % 12) + 12) % 12 + 1;
  const maxDay = new Date(ny, nm, 0).getDate();
  const nd = Math.min(d ?? 1, maxDay);
  return `${String(ny).padStart(4, "0")}-${String(nm).padStart(2, "0")}-${String(nd).padStart(2, "0")}`;
}

export function LoansPage() {
  const { hideValues } = useUiPreferences();
  const queryClient = useQueryClient();
  const [error, setError] = useState<unknown>(null);
  const [success, setSuccess] = useState<string | null>(null);

  // Create loan modal
  const [createOpen, setCreateOpen] = useState(false);
  const [lender, setLender] = useState("");
  const [name, setName] = useState("");
  const [principal, setPrincipal] = useState("");
  const [totalContracted, setTotalContracted] = useState("");
  const [loanDate, setLoanDate] = useState(todayIsoLocal());
  const [firstDueDate, setFirstDueDate] = useState(addMonthsIso(todayIsoLocal(), 1));
  const [instCount, setInstCount] = useState("12");
  const [histPaidCount, setHistPaidCount] = useState("0");
  const [isPreexisting, setIsPreexisting] = useState(false);
  const [receivedAccId, setReceivedAccId] = useState("");

  // Pay installment modal
  const [payInst, setPayInst] = useState<{ loan: LoanSummaryItem; inst: LoanInstallmentItem } | null>(null);
  const [payAccId, setPayAccId] = useState("");
  const [payAmt, setPayAmt] = useState("");
  const [payDate, setPayDate] = useState(todayIsoLocal());

  // Settle early modal
  const [settleLoan, setSettleLoan] = useState<LoanSummaryItem | null>(null);
  const [settleAccId, setSettleAccId] = useState("");
  const [settleAmt, setSettleAmt] = useState("");
  const [settleDate, setSettleDate] = useState(todayIsoLocal());
  const [settleReason, setSettleReason] = useState("Quitação antecipada com desconto");

  const accountsQuery = useQuery({ queryKey: ["accounts"], queryFn: () => financeApi.listAccounts(true) });
  const loansQuery = useQuery({ queryKey: ["loans"], queryFn: financeApi.listLoans });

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
      setSuccess(`Empréstimo atualizado (commit #${res.commitCursor ?? "—"}).`);
    },
    onError: (err) => {
      setSuccess(null);
      setError(err);
    },
  });

  const accounts = accountsQuery.data?.items ?? [];
  const activeAccounts = accounts.filter((a) => !a.archived);
  const accMap = new Map(accounts.map((a) => [a.id, a]));
  const loans = loansQuery.data?.items ?? [];

  const totalDebt = loans.reduce((sum, l) => sum + parseCentsBigInt(l.remainingCents), 0n);
  const totalPaid = loans.reduce((sum, l) => sum + parseCentsBigInt(l.totalPaidCents), 0n);
  const totalDiscount = loans.reduce((sum, l) => sum + parseCentsBigInt(l.totalDiscountedCents), 0n);

  const openCreate = () => {
    setLender("");
    setName("");
    setPrincipal("");
    setTotalContracted("");
    setLoanDate(todayIsoLocal());
    setFirstDueDate(addMonthsIso(todayIsoLocal(), 1));
    setInstCount("12");
    setHistPaidCount("0");
    setIsPreexisting(false);
    setReceivedAccId(activeAccounts[0]?.id ?? "");
    setCreateOpen(true);
  };

  const submitCreate = (e: FormEvent) => {
    e.preventDefault();
    const totalCents = parseBrlToCentsString(totalContracted, { allowNegative: false, allowZero: false });
    const principalCents = principal.trim()
      ? parseBrlToCentsString(principal, { allowNegative: false, allowZero: false })
      : null;
    if (!totalCents) {
      setError(new Error("Informe o valor total contratado."));
      return;
    }
    const count = Math.max(1, Math.min(360, Number.parseInt(instCount, 10) || 1));
    const hist = Math.max(0, Math.min(count, Number.parseInt(histPaidCount, 10) || 0));
    const parts = splitInstallmentsCents(totalCents, count);
    const interest =
      principalCents !== null ? (parseCentsBigInt(totalCents) - parseCentsBigInt(principalCents)).toString() : null;

    const installments = parts.map((amt, idx) => ({
      id: newClientUuid(),
      sequence: idx + 1,
      dueDate: addMonthsIso(firstDueDate, idx),
      amountCents: amt,
      isHistoricalPaid: idx < hist,
    }));

    commandMutation.mutate(
      {
        command: "loan.create",
        payload: {
          id: newClientUuid(),
          lender: lender.trim(),
          name: name.trim(),
          principalCents,
          totalContractedCents: totalCents,
          interestAndFeesCents: interest,
          date: loanDate,
          receivedAccountId: receivedAccId || null,
          defaultPayerAccountId: receivedAccId || null,
          isPreexisting,
          disbursementTransactionId: !isPreexisting && receivedAccId && principalCents ? newClientUuid() : null,
          installments,
        },
      },
      { onSuccess: () => setCreateOpen(false) },
    );
  };

  const submitPayInst = (e: FormEvent) => {
    e.preventDefault();
    if (!payInst) return;
    const cents = parseBrlToCentsString(payAmt, { allowNegative: false, allowZero: false });
    if (!cents) {
      setError(new Error("Informe um valor positivo."));
      return;
    }
    const acc = accMap.get(payAccId);
    commandMutation.mutate(
      {
        command: "loanInstallment.pay",
        payload: {
          paymentId: newClientUuid(),
          cashTransactionId: newClientUuid(),
          installmentId: payInst.inst.id,
          accountId: payAccId,
          amountCents: cents,
          date: payDate,
        },
        revs: [
          { type: "loan_installment", id: payInst.inst.id, revision: payInst.inst.revision },
          ...(acc ? [{ type: "account", id: acc.id, revision: acc.revision }] : []),
        ],
      },
      { onSuccess: () => setPayInst(null) },
    );
  };

  const submitSettle = (e: FormEvent) => {
    e.preventDefault();
    if (!settleLoan) return;
    const cents = parseBrlToCentsString(settleAmt, { allowNegative: false, allowZero: false });
    if (!cents) {
      setError(new Error("Informe o valor efetivamente pago na quitação."));
      return;
    }
    commandMutation.mutate(
      {
        command: "loan.settleEarly",
        payload: {
          loanId: settleLoan.id,
          accountId: settleAccId,
          actualPayCents: cents,
          date: settleDate,
          reason: settleReason.trim(),
        },
        revs: [{ type: "loan", id: settleLoan.id, revision: settleLoan.revision }],
      },
      { onSuccess: () => setSettleLoan(null) },
    );
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Empréstimos"
        subtitle="Controle de parcelas, quitação antecipada com desconto (sem distorcer receitas) e dívida restante"
        actions={
          <button type="button" onClick={openCreate} className={btnPrimary}>
            <Plus className="h-4 w-4" aria-hidden="true" />
            Novo empréstimo
          </button>
        }
      />

      <ErrorBanner
        error={error ?? loansQuery.error}
        onDismiss={() => setError(null)}
        onReload={() => invalidateAllFinancialQueries(queryClient)}
      />
      <SuccessBanner message={success} onDismiss={() => setSuccess(null)} />

      <div className="grid gap-4 sm:grid-cols-3">
        <KpiCard label="Saldo devedor restante" value={formatCentsBrl(totalDebt, hideValues)} tone={totalDebt > 0n ? "warning" : "positive"} />
        <KpiCard label="Total pago" value={formatCentsBrl(totalPaid, hideValues)} />
        <KpiCard label="Descontos obtidos" value={formatCentsBrl(totalDiscount, hideValues)} tone="brand" />
      </div>

      {loans.length === 0 ? (
        <EmptyState
          title="Nenhum empréstimo cadastrado"
          description="Cadastre empréstimos novos (com entrada de caixa neutra em receita) ou pré-existentes com parcelas históricas."
        />
      ) : (
        <div className="space-y-4">
          {loans.map((loan) => (
            <article
              key={loan.id}
              className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900"
            >
              <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 pb-3 dark:border-slate-800">
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="text-base font-semibold">{loan.name}</h3>
                    <Badge>{loan.lender}</Badge>
                    {loan.isPaidOff ? (
                      <Badge tone="success">Quitado</Badge>
                    ) : loan.hasOverdue ? (
                      <Badge tone="danger">Parcela vencida</Badge>
                    ) : (
                      <Badge tone="info">Em andamento</Badge>
                    )}
                  </div>
                  <p className="mt-1 text-xs text-slate-500">
                    Contratado em {formatDateBr(loan.date)} · {loan.paidInstallmentCount}/{loan.totalInstallmentCount} parcelas pagas ({loan.monetaryProgressPercent.toFixed(0)}%)
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <div className="mr-2 text-right text-xs">
                    <p className="text-slate-500">Total contratado: {formatCentsBrl(loan.totalContractedCents, hideValues)}</p>
                    <p className="text-sm font-bold tabular-nums text-amber-700 dark:text-amber-400">
                      Restante: {formatCentsBrl(loan.remainingCents, hideValues)}
                    </p>
                  </div>
                  {!loan.isPaidOff && activeAccounts.length > 0 && (
                    <button
                      type="button"
                      onClick={() => {
                        setSettleLoan(loan);
                        setSettleAccId(loan.defaultPayerAccountId ?? activeAccounts[0]?.id ?? "");
                        setSettleAmt(centsToInputValue(loan.remainingCents));
                        setSettleDate(todayIsoLocal());
                        setSettleReason("Quitação antecipada com desconto");
                      }}
                      className={btnPrimary}
                    >
                      <CheckCheck className="h-4 w-4" /> Quitar antecipado
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() =>
                      commandMutation.mutate({
                        command: "loan.delete",
                        payload: { loanId: loan.id },
                        revs: [{ type: "loan", id: loan.id, revision: loan.revision }],
                      })
                    }
                    className={btnDanger}
                    aria-label={`Excluir empréstimo ${loan.name}`}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>

              <div className="mt-3 overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="text-slate-500">
                    <tr>
                      <th className="py-1.5">Parcela</th>
                      <th className="py-1.5">Vencimento</th>
                      <th className="py-1.5 text-right">Valor</th>
                      <th className="py-1.5 text-right">Desconto</th>
                      <th className="py-1.5 text-right">Pago</th>
                      <th className="py-1.5 text-right">Restante</th>
                      <th className="py-1.5">Status</th>
                      <th className="py-1.5 text-right">Ações</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {loan.installments.map((inst) => (
                      <tr key={inst.id}>
                        <td className="py-2 font-medium">{inst.sequence}/{loan.totalInstallmentCount}</td>
                        <td className="py-2 tabular-nums">{formatDateBr(inst.dueDate)}</td>
                        <td className="py-2 text-right tabular-nums">{formatCentsBrl(inst.amountCents, hideValues)}</td>
                        <td className="py-2 text-right tabular-nums text-sky-600">
                          {parseCentsBigInt(inst.adjustedReductionCents) > 0n
                            ? formatCentsBrl(inst.adjustedReductionCents, hideValues)
                            : "—"}
                        </td>
                        <td className="py-2 text-right tabular-nums">{formatCentsBrl(inst.totalPaidCents, hideValues)}</td>
                        <td className="py-2 text-right font-semibold tabular-nums">{formatCentsBrl(inst.remainingCents, hideValues)}</td>
                        <td className="py-2">
                          <Badge
                            tone={
                              inst.state === "PAID"
                                ? "success"
                                : inst.state === "OVERDUE"
                                  ? "danger"
                                  : inst.state === "PARTIALLY_PAID"
                                    ? "warning"
                                    : "neutral"
                            }
                          >
                            {inst.state === "PAID"
                              ? "Paga"
                              : inst.state === "OVERDUE"
                                ? "Vencida"
                                : inst.state === "PARTIALLY_PAID"
                                  ? "Parcial"
                                  : "Pendente"}
                          </Badge>
                        </td>
                        <td className="py-2 text-right">
                          <div className="inline-flex items-center gap-1.5">
                            {parseCentsBigInt(inst.remainingCents) > 0n && activeAccounts.length > 0 && (
                              <button
                                type="button"
                                onClick={() => {
                                  setPayInst({ loan, inst });
                                  setPayAccId(loan.defaultPayerAccountId ?? activeAccounts[0]?.id ?? "");
                                  setPayAmt(centsToInputValue(inst.remainingCents));
                                  setPayDate(todayIsoLocal());
                                }}
                                className="inline-flex items-center gap-1 rounded-lg bg-brand-600 px-2 py-1 text-[11px] font-semibold text-white hover:bg-brand-700"
                              >
                                <DollarSign className="h-3 w-3" /> Pagar
                              </button>
                            )}
                            {inst.payments.map((p) => (
                              <button
                                key={p.id}
                                type="button"
                                onClick={() =>
                                  commandMutation.mutate({
                                    command: "loanPayment.delete",
                                    payload: { paymentId: p.id },
                                    revs: [{ type: "loan_payment", id: p.id, revision: p.revision }],
                                  })
                                }
                                className="text-[11px] text-rose-600 hover:underline"
                              >
                                Estornar pag.
                              </button>
                            ))}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </article>
          ))}
        </div>
      )}

      {/* Create Loan Modal */}
      <Modal open={createOpen} title="Novo empréstimo" onClose={() => setCreateOpen(false)} wide>
        <form onSubmit={submitCreate} className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="ln-lender" className={labelCls}>Instituição / Credor</label>
              <input id="ln-lender" required value={lender} onChange={(e) => setLender(e.target.value)} className={inputCls} placeholder="Ex.: Banco X" />
            </div>
            <div>
              <label htmlFor="ln-name" className={labelCls}>Nome do contrato</label>
              <input id="ln-name" required value={name} onChange={(e) => setName(e.target.value)} className={inputCls} placeholder="Ex.: Financiamento carro" />
            </div>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="ln-princ" className={labelCls}>Valor liberado / Principal (R$)</label>
              <input id="ln-princ" value={principal} onChange={(e) => setPrincipal(e.target.value)} className={inputCls} placeholder="1000,00" />
            </div>
            <div>
              <label htmlFor="ln-total" className={labelCls}>Total contratado (soma das parcelas, R$)</label>
              <input id="ln-total" required value={totalContracted} onChange={(e) => setTotalContracted(e.target.value)} className={inputCls} placeholder="1200,00" />
            </div>
          </div>
          <div className="grid gap-3 sm:grid-cols-4">
            <div>
              <label htmlFor="ln-date" className={labelCls}>Data contrato</label>
              <input id="ln-date" type="date" required value={loanDate} onChange={(e) => setLoanDate(e.target.value)} className={inputCls} />
            </div>
            <div>
              <label htmlFor="ln-due1" className={labelCls}>1º vencimento</label>
              <input id="ln-due1" type="date" required value={firstDueDate} onChange={(e) => setFirstDueDate(e.target.value)} className={inputCls} />
            </div>
            <div>
              <label htmlFor="ln-count" className={labelCls}>Parcelas</label>
              <input id="ln-count" type="number" min={1} max={360} required value={instCount} onChange={(e) => setInstCount(e.target.value)} className={inputCls} />
            </div>
            <div>
              <label htmlFor="ln-hist" className={labelCls}>Já pagas antes</label>
              <input id="ln-hist" type="number" min={0} value={histPaidCount} onChange={(e) => setHistPaidCount(e.target.value)} className={inputCls} />
            </div>
          </div>
          <div>
            <label htmlFor="ln-acc" className={labelCls}>Conta vinculada (recebedora/pagadora padrão)</label>
            <select id="ln-acc" value={receivedAccId} onChange={(e) => setReceivedAccId(e.target.value)} className={inputCls}>
              <option value="">Sem conta vinculada</option>
              {activeAccounts.map((a) => (
                <option key={a.id} value={a.id}>{a.name}</option>
              ))}
            </select>
          </div>
          <label className="flex items-center gap-2 text-xs text-slate-700 dark:text-slate-300">
            <input type="checkbox" checked={isPreexisting} onChange={(e) => setIsPreexisting(e.target.checked)} />
            Empréstimo pré-existente (não creditar entrada de caixa na conta)
          </label>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setCreateOpen(false)} className={btnSecondary}>Cancelar</button>
            <button type="submit" disabled={commandMutation.isPending} className={btnPrimary}>Criar empréstimo</button>
          </div>
        </form>
      </Modal>

      {/* Pay Installment Modal */}
      <Modal
        open={Boolean(payInst)}
        title={`Pagar parcela ${payInst?.inst.sequence ?? ""} — ${payInst?.loan.name ?? ""}`}
        onClose={() => setPayInst(null)}
      >
        <form onSubmit={submitPayInst} className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="li-acc" className={labelCls}>Conta pagadora</label>
              <select id="li-acc" required value={payAccId} onChange={(e) => setPayAccId(e.target.value)} className={inputCls}>
                {activeAccounts.map((a) => (
                  <option key={a.id} value={a.id}>{a.name}</option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="li-amt" className={labelCls}>Valor pago (R$)</label>
              <input id="li-amt" required value={payAmt} onChange={(e) => setPayAmt(e.target.value)} className={inputCls} />
            </div>
          </div>
          <div>
            <label htmlFor="li-date" className={labelCls}>Data do pagamento</label>
            <input id="li-date" type="date" required value={payDate} onChange={(e) => setPayDate(e.target.value)} className={inputCls} />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setPayInst(null)} className={btnSecondary}>Cancelar</button>
            <button type="submit" disabled={commandMutation.isPending} className={btnPrimary}>Confirmar pagamento</button>
          </div>
        </form>
      </Modal>

      {/* Settle Early Modal */}
      <Modal
        open={Boolean(settleLoan)}
        title={`Quitação antecipada — ${settleLoan?.name ?? ""}`}
        onClose={() => setSettleLoan(null)}
      >
        <form onSubmit={submitSettle} className="space-y-4">
          <p className="text-xs text-slate-600 dark:text-slate-400">
            Saldo devedor atual: <strong>{formatCentsBrl(settleLoan?.remainingCents, hideValues)}</strong>. A diferença entre o saldo e o valor pago será registrada como desconto de quitação sem distorcer receitas.
          </p>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="st-acc" className={labelCls}>Conta pagadora</label>
              <select id="st-acc" required value={settleAccId} onChange={(e) => setSettleAccId(e.target.value)} className={inputCls}>
                {activeAccounts.map((a) => (
                  <option key={a.id} value={a.id}>{a.name}</option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="st-amt" className={labelCls}>Valor efetivamente pago (R$)</label>
              <input id="st-amt" required value={settleAmt} onChange={(e) => setSettleAmt(e.target.value)} className={inputCls} />
            </div>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="st-date" className={labelCls}>Data</label>
              <input id="st-date" type="date" required value={settleDate} onChange={(e) => setSettleDate(e.target.value)} className={inputCls} />
            </div>
            <div>
              <label htmlFor="st-reason" className={labelCls}>Motivo</label>
              <input id="st-reason" required value={settleReason} onChange={(e) => setSettleReason(e.target.value)} className={inputCls} />
            </div>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setSettleLoan(null)} className={btnSecondary}>Cancelar</button>
            <button type="submit" disabled={commandMutation.isPending} className={btnPrimary}>Quitar empréstimo</button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
