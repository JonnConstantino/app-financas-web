import { useEffect, useMemo, useState, type FormEvent } from "react";
import { ArrowRight, Lock } from "lucide-react";

import type {
  AccountItem,
  ExpectedRevision,
  LoanInstallmentItem,
  LoanSummaryItem,
} from "../../api/financeApi";
import { Badge, Modal, btnPrimary, btnSecondary, inputCls, labelCls } from "../../components/ui";
import {
  centsToInputValue,
  distributeProportionalCents,
  formatCentsBrl,
  formatDateBr,
  newClientUuid,
  parseBrlToCentsString,
  parseCentsBigInt,
  todayIsoLocal,
} from "../../lib/money";

export function LoanAnticipationModal({
  open,
  loan,
  activeAccounts,
  hideValues,
  isPending,
  onClose,
  onExecuteCommand,
}: {
  open: boolean;
  loan: LoanSummaryItem | null;
  activeAccounts: AccountItem[];
  hideValues: boolean;
  isPending: boolean;
  onClose: () => void;
  onExecuteCommand: (params: {
    command: string;
    payload: Record<string, unknown>;
    revs: ExpectedRevision[];
    operationId?: string;
    onSuccess?: () => void;
  }) => void;
}) {
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [countInput, setCountInput] = useState("3");
  const [accountId, setAccountId] = useState("");
  const [payDate, setPayDate] = useState(todayIsoLocal());
  const [actualPayInput, setActualPayInput] = useState("");
  const [payManuallyEdited, setPayManuallyEdited] = useState(false);
  const [note, setNote] = useState("");
  const [formError, setFormError] = useState<string | null>(null);
  const [submitOpId, setSubmitOpId] = useState<string>(() => newClientUuid());

  const orderedInstallments = useMemo(
    () => (loan ? [...loan.installments].sort((a, b) => a.sequence - b.sequence) : []),
    [loan],
  );

  const openInstallments = useMemo(
    () => orderedInstallments.filter((i) => parseCentsBigInt(i.remainingCents) > 0n),
    [orderedInstallments],
  );

  const futureOpenInstallments = useMemo(() => {
    const today = todayIsoLocal();
    const fut = openInstallments.filter((i) => i.dueDate >= today);
    return fut.length > 0 ? fut : openInstallments;
  }, [openInstallments]);

  useEffect(() => {
    if (!open || !loan) return;
    const defaultCount = Math.min(3, openInstallments.length);
    const initial = openInstallments.slice(-defaultCount);
    const initNominal = initial.reduce((sum, i) => sum + parseCentsBigInt(i.remainingCents), 0n);
    setSelectedIds(new Set(initial.map((i) => i.id)));
    setCountInput(String(Math.max(1, defaultCount)));
    setAccountId(loan.defaultPayerAccountId ?? activeAccounts[0]?.id ?? "");
    setPayDate(todayIsoLocal());
    setActualPayInput(initNominal > 0n ? centsToInputValue(initNominal.toString()) : "");
    setPayManuallyEdited(false);
    setNote("");
    setFormError(null);
    setSubmitOpId(newClientUuid());
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, loan?.id]);

  const selectedInstallments = useMemo(
    () => openInstallments.filter((i) => selectedIds.has(i.id)),
    [openInstallments, selectedIds],
  );

  const nominalTotalBig = useMemo(
    () => selectedInstallments.reduce((sum, i) => sum + parseCentsBigInt(i.remainingCents), 0n),
    [selectedInstallments],
  );

  const syncPayToNominal = (nextSelection: LoanInstallmentItem[]) => {
    const nextNom = nextSelection.reduce((sum, i) => sum + parseCentsBigInt(i.remainingCents), 0n);
    setActualPayInput(nextNom > 0n ? centsToInputValue(nextNom.toString()) : "");
    setPayManuallyEdited(false);
  };

  const applySelection = (items: LoanInstallmentItem[]) => {
    setFormError(null);
    setSelectedIds(new Set(items.map((i) => i.id)));
    if (!payManuallyEdited) {
      syncPayToNominal(items);
    } else {
      // Always clamp if nominal shrunk below current input or if empty
      const nextNom = items.reduce((sum, i) => sum + parseCentsBigInt(i.remainingCents), 0n);
      const curParsed = parseBrlToCentsString(actualPayInput, { allowNegative: false, allowZero: false });
      if (!curParsed || parseCentsBigInt(curParsed) > nextNom) {
        syncPayToNominal(items);
      }
    }
  };

  const selectLastN = () => {
    const n = Math.max(1, Math.min(openInstallments.length, Number.parseInt(countInput, 10) || 1));
    applySelection(openInstallments.slice(-n));
  };

  const selectFirstFutureN = () => {
    const n = Math.max(1, Math.min(futureOpenInstallments.length, Number.parseInt(countInput, 10) || 1));
    applySelection(futureOpenInstallments.slice(0, n));
  };

  const toggleInstallment = (inst: LoanInstallmentItem) => {
    const nextSet = new Set(selectedIds);
    if (nextSet.has(inst.id)) nextSet.delete(inst.id);
    else nextSet.add(inst.id);
    applySelection(openInstallments.filter((i) => nextSet.has(i.id)));
  };

  const parsedActualPayStr = parseBrlToCentsString(actualPayInput, { allowNegative: false, allowZero: false });
  const actualPayBig = parsedActualPayStr !== null ? parseCentsBigInt(parsedActualPayStr) : 0n;
  const actualPayValid = parsedActualPayStr !== null && actualPayBig > 0n && actualPayBig <= nominalTotalBig;
  const discountBig = actualPayValid ? nominalTotalBig - actualPayBig : 0n;

  const distribution = useMemo(() => {
    if (!actualPayValid || selectedInstallments.length === 0) return {};
    return distributeProportionalCents(
      discountBig.toString(),
      selectedInstallments.map((i) => ({
        id: i.id,
        sequence: i.sequence,
        weightCents: i.remainingCents,
      })),
    );
  }, [actualPayValid, discountBig, selectedInstallments]);

  const preview = useMemo(() => {
    if (!loan || selectedInstallments.length === 0) return null;
    const debtBefore = parseCentsBigInt(loan.remainingCents);
    const debtAfter = debtBefore > nominalTotalBig ? debtBefore - nominalTotalBig : 0n;
    const endBefore = openInstallments.length > 0 ? openInstallments[openInstallments.length - 1]!.dueDate : null;
    const remainingAfter = openInstallments.filter((i) => !selectedIds.has(i.id));
    const endAfter = remainingAfter.length > 0 ? remainingAfter[remainingAfter.length - 1]!.dueDate : null;
    return {
      debtBefore,
      debtAfter,
      remainingCountAfter: remainingAfter.length,
      endBefore,
      endAfter,
    };
  }, [loan, selectedInstallments, openInstallments, selectedIds, nominalTotalBig]);

  const canSubmit = Boolean(
    loan &&
      accountId &&
      selectedInstallments.length > 0 &&
      actualPayValid &&
      !isPending,
  );

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!loan || isPending) return;
    setFormError(null);
    if (selectedInstallments.length === 0) {
      setFormError("Selecione ao menos uma parcela em aberto.");
      return;
    }
    if (!actualPayValid || !parsedActualPayStr) {
      setFormError("Informe um valor efetivamente pago positivo e menor ou igual ao nominal selecionado.");
      return;
    }
    const acc = activeAccounts.find((a) => a.id === accountId);
    const revs: ExpectedRevision[] = [
      { type: "loan", id: loan.id, revision: loan.revision },
      ...(acc ? [{ type: "account", id: acc.id, revision: acc.revision }] : []),
      ...selectedInstallments.map((inst) => ({
        type: "loan_installment",
        id: inst.id,
        revision: inst.revision,
      })),
    ];

    onExecuteCommand({
      command: "loan.anticipateInstallments",
      operationId: submitOpId,
      payload: {
        id: newClientUuid(),
        loanId: loan.id,
        accountId,
        installmentIds: selectedInstallments.map((i) => i.id),
        actualPayCents: parsedActualPayStr,
        date: payDate,
        note: note.trim() || null,
      },
      revs,
      onSuccess: () => {
        setSubmitOpId(newClientUuid());
        onClose();
      },
    });
  };

  return (
    <Modal
      open={open && Boolean(loan)}
      title={`Antecipar parcelas — ${loan?.name ?? ""}`}
      onClose={onClose}
      wide
    >
      {loan && (
        <form onSubmit={handleSubmit} className="space-y-4">
          {formError && (
            <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-200">
              {formError}
            </div>
          )}

          {/* Selection shortcuts */}
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-slate-50 px-3 py-2.5 text-xs dark:bg-slate-800/60">
            <div className="flex flex-wrap items-center gap-2">
              <label htmlFor="ln-ant-count" className="font-medium text-slate-700 dark:text-slate-300">
                Qtd. parcelas:
              </label>
              <input
                id="ln-ant-count"
                type="number"
                min={1}
                max={Math.max(1, openInstallments.length)}
                value={countInput}
                onChange={(e) => setCountInput(e.target.value)}
                className="w-16 rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs dark:border-slate-700 dark:bg-slate-900"
              />
              <button type="button" onClick={selectLastN} className={btnSecondary}>
                Últimas {countInput || 1} parcelas
              </button>
              <button type="button" onClick={selectFirstFutureN} className={btnSecondary}>
                Primeiras {countInput || 1} futuras
              </button>
            </div>
            <button
              type="button"
              onClick={() => applySelection([])}
              className="text-slate-500 hover:underline"
            >
              Limpar seleção
            </button>
          </div>

          {/* Installments list */}
          <div className="max-h-52 overflow-y-auto rounded-xl border border-slate-200 dark:border-slate-800">
            <table className="w-full text-left text-xs">
              <thead className="sticky top-0 bg-slate-50 text-slate-500 dark:bg-slate-800/80">
                <tr>
                  <th className="px-3 py-2 w-8">Sel.</th>
                  <th className="px-3 py-2">Parcela</th>
                  <th className="px-3 py-2">Vencimento</th>
                  <th className="px-3 py-2 text-right">Saldo pendente</th>
                  <th className="px-3 py-2 text-right">Pago prev.</th>
                  <th className="px-3 py-2 text-right">Desconto prev.</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {orderedInstallments.map((inst) => {
                  const isOpen = parseCentsBigInt(inst.remainingCents) > 0n;
                  const checked = isOpen && selectedIds.has(inst.id);
                  const discStr = checked ? distribution[inst.id] ?? "0" : "0";
                  const discVal = parseCentsBigInt(discStr);
                  const payVal = checked ? parseCentsBigInt(inst.remainingCents) - discVal : 0n;
                  return (
                    <tr
                      key={inst.id}
                      className={checked ? "bg-brand-50/50 dark:bg-brand-950/20" : undefined}
                    >
                      <td className="px-3 py-2">
                        {isOpen ? (
                          <input
                            type="checkbox"
                            aria-label={`Selecionar parcela ${inst.sequence}/${loan.totalInstallmentCount}`}
                            checked={checked}
                            onChange={() => toggleInstallment(inst)}
                          />
                        ) : (
                          <Lock className="h-3.5 w-3.5 text-slate-400" aria-label="Parcela quitada" />
                        )}
                      </td>
                      <td className="px-3 py-2 font-medium tabular-nums">
                        {inst.sequence}/{loan.totalInstallmentCount}
                      </td>
                      <td className="px-3 py-2 tabular-nums">{formatDateBr(inst.dueDate)}</td>
                      <td className="px-3 py-2 text-right tabular-nums">
                        {isOpen ? (
                          formatCentsBrl(inst.remainingCents, hideValues)
                        ) : (
                          <Badge tone="success">Paga</Badge>
                        )}
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums font-semibold">
                        {checked ? formatCentsBrl(payVal, hideValues) : "—"}
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums text-emerald-600 dark:text-emerald-400">
                        {checked && discVal > 0n ? `-${formatCentsBrl(discVal, hideValues)}` : "—"}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          {/* Payment inputs */}
          <div className="grid gap-3 sm:grid-cols-3">
            <div>
              <label htmlFor="ln-ant-acc" className={labelCls}>
                Conta pagadora
              </label>
              <select
                id="ln-ant-acc"
                required
                value={accountId}
                onChange={(e) => setAccountId(e.target.value)}
                className={inputCls}
              >
                {activeAccounts.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="ln-ant-date" className={labelCls}>
                Data efetiva do pagamento
              </label>
              <input
                id="ln-ant-date"
                type="date"
                required
                value={payDate}
                onChange={(e) => setPayDate(e.target.value)}
                className={inputCls}
              />
            </div>
            <div>
              <div className="flex items-center justify-between">
                <label htmlFor="ln-ant-pay" className={labelCls}>
                  Valor efetivamente pago (R$)
                </label>
                {payManuallyEdited && nominalTotalBig > 0n && (
                  <button
                    type="button"
                    onClick={() => syncPayToNominal(selectedInstallments)}
                    className="mb-1 text-[10px] font-medium text-brand-700 hover:underline dark:text-brand-300"
                  >
                    Usar nominal
                  </button>
                )}
              </div>
              <input
                id="ln-ant-pay"
                required
                value={actualPayInput}
                onChange={(e) => {
                  setActualPayInput(e.target.value);
                  setPayManuallyEdited(true);
                  setFormError(null);
                }}
                className={inputCls}
                placeholder="0,00"
              />
              {!actualPayValid && selectedInstallments.length > 0 && (
                <p className="mt-1 text-[11px] text-rose-600">
                  Deve ser positivo e até {formatCentsBrl(nominalTotalBig, hideValues)}.
                </p>
              )}
            </div>
          </div>

          <div>
            <label htmlFor="ln-ant-note" className={labelCls}>
              Observação ou motivo (opcional)
            </label>
            <input
              id="ln-ant-note"
              value={note}
              onChange={(e) => setNote(e.target.value)}
              className={inputCls}
              placeholder="Ex.: Amortização antecipada das últimas parcelas com desconto de juros"
            />
          </div>

          {/* Complete Preview */}
          {preview && (
            <section
              aria-label="Prévia da antecipação do empréstimo"
              className="space-y-3 rounded-2xl border border-brand-200 bg-brand-50/40 p-4 text-xs dark:border-brand-900/60 dark:bg-brand-950/20"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h4 className="font-semibold text-brand-900 dark:text-brand-200">
                  Resumo da antecipação parcial
                </h4>
                <Badge tone="info">
                  {selectedInstallments.length} parcela(s) selecionada(s) · {preview.remainingCountAfter} restante(s)
                </Badge>
              </div>
              <div className="grid gap-2 sm:grid-cols-3">
                <div className="rounded-xl bg-white p-2.5 dark:bg-slate-900">
                  <p className="text-[11px] text-slate-500">Valor nominal antecipado</p>
                  <p className="font-bold tabular-nums">{formatCentsBrl(nominalTotalBig, hideValues)}</p>
                  <p className="text-[10px] text-slate-500">
                    Parcelas: {selectedInstallments.map((i) => `#${i.sequence}`).join(", ")}
                  </p>
                </div>
                <div className="rounded-xl bg-white p-2.5 dark:bg-slate-900">
                  <p className="text-[11px] text-slate-500">Saída efetiva da conta</p>
                  <p className="font-bold tabular-nums text-rose-600 dark:text-rose-400">
                    {actualPayValid ? formatCentsBrl(actualPayBig, hideValues) : "—"}
                  </p>
                  <p className="text-[10px] text-slate-500">
                    Desconto obtido:{" "}
                    <strong className="text-emerald-600 dark:text-emerald-400">
                      {formatCentsBrl(discountBig, hideValues)}
                    </strong>{" "}
                    (não é receita)
                  </p>
                </div>
                <div className="rounded-xl bg-white p-2.5 dark:bg-slate-900">
                  <p className="text-[11px] text-slate-500">Saldo devedor</p>
                  <p className="font-semibold tabular-nums">
                    {formatCentsBrl(preview.debtBefore, hideValues)}{" "}
                    <ArrowRight className="inline h-3 w-3 text-slate-400" />{" "}
                    <span className="text-brand-700 dark:text-brand-300">
                      {formatCentsBrl(preview.debtAfter, hideValues)}
                    </span>
                  </p>
                  <p className="text-[10px] text-slate-500">
                    Término:{" "}
                    {preview.endBefore ? formatDateBr(preview.endBefore) : "—"} →{" "}
                    <strong>{preview.endAfter ? formatDateBr(preview.endAfter) : "Quitado"}</strong>
                  </p>
                </div>
              </div>
              <p className="text-[11px] text-slate-600 dark:text-slate-400">
                O valor contratado original ({formatCentsBrl(loan.totalContractedCents, hideValues)}) e as parcelas não selecionadas permanecem inalterados.
              </p>
            </section>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={onClose} className={btnSecondary}>
              Cancelar
            </button>
            <button type="submit" disabled={!canSubmit} className={btnPrimary}>
              Confirmar antecipação
            </button>
          </div>
        </form>
      )}
    </Modal>
  );
}
