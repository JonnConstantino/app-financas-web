import { useMemo, useState } from "react";
import { AlertTriangle, Check, Lock, Pin, PinOff, RotateCcw, Sparkles } from "lucide-react";

import type { CreditPurchaseInstallmentItem } from "../../api/financeApi";
import { Badge, btnSecondary, inputCls, labelCls } from "../../components/ui";
import {
  centsToInputValue,
  formatCentsBrl,
  formatDateBr,
  formatYearMonthPt,
  parseBrlToCentsString,
  parseCentsBigInt,
  redistributeInstallmentsCents,
  shiftYearMonth,
  splitInstallmentsCents,
} from "../../lib/money";

export interface InstallmentRowMeta {
  sequence: number;
  cycle: string;
  dueDate?: string;
  closingDate?: string;
  isHistoricalPaid: boolean;
  isInvoiceClosed: boolean;
  hasCashPayments: boolean;
  invoiceHasCashPayments: boolean;
  adjustedCents: string;
  allocatedPaidCents: string;
  persistedAmountCents?: string;
  protectionReason: string | null;
}

export function buildInstallmentRowsMeta({
  count,
  firstCycle,
  historicalPaidCount,
  persistedInstallments,
  isStructuralChange,
}: {
  count: number;
  firstCycle: string;
  historicalPaidCount: number;
  persistedInstallments?: CreditPurchaseInstallmentItem[];
  isStructuralChange: boolean;
}): InstallmentRowMeta[] {
  const bySeq = new Map<number, CreditPurchaseInstallmentItem>();
  if (!isStructuralChange && persistedInstallments) {
    for (const item of persistedInstallments) {
      bySeq.set(item.sequence, item);
    }
  }
  return Array.from({ length: count }, (_, idx) => {
    const seq = idx + 1;
    const persisted = bySeq.get(seq);
    if (persisted) {
      let protectionReason: string | null = null;
      if (persisted.isAnticipated) {
        protectionReason = `Parcela antecipada (${persisted.originalInvoiceCycle ? formatYearMonthPt(persisted.originalInvoiceCycle) : "origem"} → ${formatYearMonthPt(persisted.invoiceCycle)}). Reverta a antecipação antes de alterar o valor.`;
      } else if (persisted.hasCashPayments) {
        protectionReason = `Possui pagamento de fatura alocado (${formatCentsBrl(persisted.allocatedPaidCents)}). Estorne o pagamento antes de alterar.`;
      } else if (persisted.invoiceHasCashPayments) {
        protectionReason = `A fatura ${formatYearMonthPt(persisted.invoiceCycle)} já possui pagamento registrado.`;
      }
      return {
        sequence: seq,
        cycle: persisted.invoiceCycle,
        dueDate: persisted.dueDate,
        closingDate: persisted.closingDate,
        isHistoricalPaid: persisted.isHistoricalPaid,
        isInvoiceClosed: persisted.isInvoiceClosed,
        hasCashPayments: persisted.hasCashPayments,
        invoiceHasCashPayments: persisted.invoiceHasCashPayments,
        adjustedCents: persisted.adjustedCents,
        allocatedPaidCents: persisted.allocatedPaidCents,
        persistedAmountCents: persisted.amountCents,
        protectionReason,
      };
    }
    return {
      sequence: seq,
      cycle: shiftYearMonth(firstCycle, idx),
      isHistoricalPaid: seq <= historicalPaidCount,
      isInvoiceClosed: false,
      hasCashPayments: false,
      invoiceHasCashPayments: false,
      adjustedCents: "0",
      allocatedPaidCents: "0",
      protectionReason: null,
    };
  });
}

export function InstallmentCustomizationPanel({
  totalCents,
  count,
  rowsMeta,
  installmentInputs,
  onChangeInstallmentInputs,
  pinnedIndexes,
  onChangePinnedIndexes,
  onAdjustTotalToSum,
  confirmHistoricalPaid,
  onChangeConfirmHistoricalPaid,
  confirmClosedInvoice,
  onChangeConfirmClosedInvoice,
  hideValues,
}: {
  totalCents: string | null;
  count: number;
  rowsMeta: InstallmentRowMeta[];
  installmentInputs: string[];
  onChangeInstallmentInputs: (next: string[]) => void;
  pinnedIndexes: Set<number>;
  onChangePinnedIndexes: (next: Set<number>) => void;
  onAdjustTotalToSum: (newTotalCents: string) => void;
  confirmHistoricalPaid: boolean;
  onChangeConfirmHistoricalPaid: (val: boolean) => void;
  confirmClosedInvoice: boolean;
  onChangeConfirmClosedInvoice: (val: boolean) => void;
  hideValues: boolean;
}) {
  const [selectedIndexes, setSelectedIndexes] = useState<Set<number>>(new Set());
  const [batchValue, setBatchValue] = useState("");
  const [firstInstValue, setFirstInstValue] = useState("");
  const [remainingInstValue, setRemainingInstValue] = useState("");
  const [toolError, setToolError] = useState<string | null>(null);
  const [toolInfo, setToolInfo] = useState<string | null>(null);
  const [confirmingAdjustTotal, setConfirmingAdjustTotal] = useState(false);

  const validSelectedIndexes = useMemo(
    () =>
      new Set(
        [...selectedIndexes].filter((idx) => idx >= 0 && idx < count && !rowsMeta[idx]?.protectionReason),
      ),
    [selectedIndexes, count, rowsMeta],
  );

  const parsedAmounts = useMemo(
    () =>
      installmentInputs.map((raw) =>
        parseBrlToCentsString(raw, { allowNegative: false, allowZero: false }),
      ),
    [installmentInputs],
  );

  const allValid = parsedAmounts.length === count && parsedAmounts.every((v) => v !== null);
  const sumCents = useMemo(() => {
    let acc = 0n;
    for (const v of parsedAmounts) {
      if (v !== null) acc += parseCentsBigInt(v);
    }
    return acc;
  }, [parsedAmounts]);

  const totalBig = totalCents ? parseCentsBigInt(totalCents) : 0n;
  const diffCents = sumCents - totalBig;
  const hasTotalMismatch = !totalCents || !allValid || diffCents !== 0n;

  const historicalChangedRows = useMemo(
    () =>
      rowsMeta.filter((meta, idx) => {
        if (!meta.isHistoricalPaid || !meta.persistedAmountCents) return false;
        const parsed = parsedAmounts[idx];
        return parsed !== null && parsed !== meta.persistedAmountCents;
      }),
    [rowsMeta, parsedAmounts],
  );

  const closedUnpaidChangedRows = useMemo(
    () =>
      rowsMeta.filter((meta, idx) => {
        if (meta.isHistoricalPaid || !meta.isInvoiceClosed || meta.protectionReason || !meta.persistedAmountCents) {
          return false;
        }
        const parsed = parsedAmounts[idx];
        return parsed !== null && parsed !== meta.persistedAmountCents;
      }),
    [rowsMeta, parsedAmounts],
  );

  const adjustmentViolations = useMemo(
    () =>
      rowsMeta.filter((meta, idx) => {
        const adj = parseCentsBigInt(meta.adjustedCents);
        const parsed = parsedAmounts[idx];
        return adj > 0n && parsed !== null && parseCentsBigInt(parsed) < adj;
      }),
    [rowsMeta, parsedAmounts],
  );

  const toggleSelect = (idx: number) => {
    const next = new Set(selectedIndexes);
    if (next.has(idx)) next.delete(idx);
    else next.add(idx);
    setSelectedIndexes(next);
  };

  const togglePin = (idx: number) => {
    const next = new Set(pinnedIndexes);
    if (next.has(idx)) next.delete(idx);
    else next.add(idx);
    onChangePinnedIndexes(next);
  };

  const applyFirstAndRest = () => {
    setToolError(null);
    setToolInfo(null);
    if (count < 1) return;
    const firstCents = parseBrlToCentsString(firstInstValue, { allowNegative: false, allowZero: false });
    if (!firstCents) {
      setToolError("Informe um valor positivo válido para a 1ª parcela.");
      return;
    }
    let skippedProtected = 0;
    if (count > 1) {
      const restCents = parseBrlToCentsString(remainingInstValue, { allowNegative: false, allowZero: false });
      if (!restCents) {
        setToolError("Informe um valor positivo válido para as demais parcelas.");
        return;
      }
      const next = [...installmentInputs];
      if (!rowsMeta[0]?.protectionReason) {
        next[0] = centsToInputValue(firstCents);
      } else {
        skippedProtected += 1;
      }
      for (let i = 1; i < count; i += 1) {
        if (!rowsMeta[i]?.protectionReason) {
          next[i] = centsToInputValue(restCents);
        } else {
          skippedProtected += 1;
        }
      }
      onChangeInstallmentInputs(next);
      if (skippedProtected > 0) {
        setToolInfo(`${skippedProtected} parcela(s) protegida(s) foram mantidas inalteradas.`);
      }
      return;
    }
    if (!rowsMeta[0]?.protectionReason) {
      onChangeInstallmentInputs([centsToInputValue(firstCents)]);
    } else {
      setToolInfo("A parcela 1 está protegida e não pode ser alterada.");
    }
  };

  const applyToSelected = () => {
    setToolError(null);
    setToolInfo(null);
    if (validSelectedIndexes.size === 0) {
      setToolError("Selecione ao menos uma parcela editável na tabela.");
      return;
    }
    const cents = parseBrlToCentsString(batchValue, { allowNegative: false, allowZero: false });
    if (!cents) {
      setToolError("Informe um valor positivo válido para aplicar às selecionadas.");
      return;
    }
    const formatted = centsToInputValue(cents);
    const next = installmentInputs.map((cur, idx) =>
      validSelectedIndexes.has(idx) && !rowsMeta[idx]?.protectionReason ? formatted : cur,
    );
    onChangeInstallmentInputs(next);
  };

  const redistributeRemaining = () => {
    setToolError(null);
    setToolInfo(null);
    if (!totalCents) {
      setToolError("Informe um valor total positivo válido antes de redistribuir.");
      return;
    }
    const fixedByIndex: Record<number, string> = {};
    for (let i = 0; i < count; i += 1) {
      const meta = rowsMeta[i];
      const isProtected = Boolean(meta?.protectionReason);
      if (isProtected || pinnedIndexes.has(i)) {
        const parsed = parsedAmounts[i];
        if (!parsed) {
          setToolError(`A parcela ${i + 1} fixada/protegida possui valor inválido.`);
          return;
        }
        fixedByIndex[i] = parsed;
      }
    }
    const redistributed = redistributeInstallmentsCents(totalCents, count, fixedByIndex);
    if (!redistributed) {
      setToolError(
        "Não foi possível redistribuir: o valor das parcelas fixadas/protegidas excede o total ou deixa menos de R$ 0,01 por parcela livre.",
      );
      return;
    }
    onChangeInstallmentInputs(redistributed.map((c) => centsToInputValue(c)));
  };

  const restoreAutomatic = () => {
    setToolError(null);
    setToolInfo(null);
    if (!totalCents) {
      setToolError("Informe um valor total positivo válido para calcular a divisão automática.");
      return;
    }
    const hasProtected = rowsMeta.some((m) => Boolean(m.protectionReason));
    if (hasProtected) {
      const fixedByIndex: Record<number, string> = {};
      for (let i = 0; i < count; i += 1) {
        if (rowsMeta[i]?.protectionReason) {
          const parsed = parsedAmounts[i];
          if (!parsed) return;
          fixedByIndex[i] = parsed;
        }
      }
      const next = redistributeInstallmentsCents(totalCents, count, fixedByIndex);
      if (!next) {
        setToolError("Não é possível restaurar automaticamente respeitando as parcelas protegidas.");
        return;
      }
      onChangePinnedIndexes(new Set());
      onChangeInstallmentInputs(next.map((c) => centsToInputValue(c)));
      return;
    }
    onChangePinnedIndexes(new Set());
    onChangeInstallmentInputs(splitInstallmentsCents(totalCents, count).map((c) => centsToInputValue(c)));
  };

  return (
    <div className="space-y-3 rounded-2xl border border-slate-200 bg-slate-50/80 p-3.5 text-xs dark:border-slate-700 dark:bg-slate-800/50">
      {/* Real-time reconciliation summary */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white p-3 dark:border-slate-700 dark:bg-slate-900">
        <div className="flex flex-wrap items-center gap-4">
          <div>
            <span className="block text-[11px] text-slate-500">Total da compra</span>
            <strong className="text-sm tabular-nums text-slate-900 dark:text-slate-100">
              {totalCents ? formatCentsBrl(totalCents, hideValues) : "Inválido"}
            </strong>
          </div>
          <div>
            <span className="block text-[11px] text-slate-500">Soma das parcelas ({count}x)</span>
            <strong className="text-sm tabular-nums text-slate-900 dark:text-slate-100">
              {formatCentsBrl(sumCents.toString(), hideValues)}
            </strong>
          </div>
          <div>
            <span className="block text-[11px] text-slate-500">Diferença</span>
            <strong
              className={`text-sm tabular-nums ${
                !hasTotalMismatch
                  ? "text-emerald-600 dark:text-emerald-400"
                  : "text-rose-600 dark:text-rose-400"
              }`}
            >
              {allValid && totalCents
                ? diffCents === 0n
                  ? "R$ 0,00 (OK)"
                  : `${diffCents > 0n ? "+" : ""}${formatCentsBrl(diffCents.toString(), hideValues)}`
                : "Corrija os valores"}
            </strong>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {allValid && sumCents > 0n && diffCents !== 0n && !confirmingAdjustTotal && (
            <button
              type="button"
              onClick={() => setConfirmingAdjustTotal(true)}
              className="rounded-lg border border-amber-300 bg-amber-50 px-2.5 py-1.5 font-semibold text-amber-900 hover:bg-amber-100 dark:border-amber-700 dark:bg-amber-950/60 dark:text-amber-200"
            >
              Ajustar total da compra para a soma
            </button>
          )}
          <button type="button" onClick={restoreAutomatic} className={btnSecondary}>
            <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
            Restaurar distribuição automática
          </button>
        </div>
      </div>

      {confirmingAdjustTotal && allValid && sumCents > 0n && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-300 bg-amber-50 p-2.5 text-amber-950 dark:border-amber-800 dark:bg-amber-950/50 dark:text-amber-100">
          <span>
            Confirmar ajuste do total da compra de{" "}
            <strong>{totalCents ? formatCentsBrl(totalCents, hideValues) : "—"}</strong> para{" "}
            <strong>{formatCentsBrl(sumCents.toString(), hideValues)}</strong>?
          </span>
          <div className="flex gap-1.5">
            <button
              type="button"
              onClick={() => {
                onAdjustTotalToSum(sumCents.toString());
                setConfirmingAdjustTotal(false);
              }}
              className="inline-flex items-center gap-1 rounded-lg bg-amber-600 px-2.5 py-1 font-semibold text-white hover:bg-amber-700"
            >
              <Check className="h-3.5 w-3.5" aria-hidden="true" />
              Confirmar ajuste do total
            </button>
            <button
              type="button"
              onClick={() => setConfirmingAdjustTotal(false)}
              className="rounded-lg border border-amber-300 px-2.5 py-1 hover:bg-amber-100 dark:border-amber-700"
            >
              Cancelar
            </button>
          </div>
        </div>
      )}

      {/* Quick distribution tools */}
      <div className="grid gap-3 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-200 bg-white p-2.5 dark:border-slate-700 dark:bg-slate-900">
          <p className="mb-1.5 font-semibold text-slate-700 dark:text-slate-200">
            1ª parcela + valor comum às demais
          </p>
          <div className="flex flex-wrap items-end gap-2">
            <div className="min-w-[110px] flex-1">
              <label htmlFor="inst-first-val" className={labelCls}>1ª parcela (R$)</label>
              <input
                id="inst-first-val"
                value={firstInstValue}
                onChange={(e) => setFirstInstValue(e.target.value)}
                className={inputCls}
                placeholder="196,30"
              />
            </div>
            {count > 1 && (
              <div className="min-w-[110px] flex-1">
                <label htmlFor="inst-rest-val" className={labelCls}>Demais (R$)</label>
                <input
                  id="inst-rest-val"
                  value={remainingInstValue}
                  onChange={(e) => setRemainingInstValue(e.target.value)}
                  className={inputCls}
                  placeholder="196,13"
                />
              </div>
            )}
            <button type="button" onClick={applyFirstAndRest} className={btnSecondary}>
              Aplicar padrão
            </button>
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-2.5 dark:border-slate-700 dark:bg-slate-900">
          <p className="mb-1.5 font-semibold text-slate-700 dark:text-slate-200">
            Lote e redistribuição de saldo
          </p>
          <div className="flex flex-wrap items-end gap-2">
            <div className="min-w-[110px] flex-1">
              <label htmlFor="inst-batch-val" className={labelCls}>
                Valor p/ selecionadas ({validSelectedIndexes.size})
              </label>
              <input
                id="inst-batch-val"
                value={batchValue}
                onChange={(e) => setBatchValue(e.target.value)}
                className={inputCls}
                placeholder="196,13"
              />
            </div>
            <button type="button" onClick={applyToSelected} className={btnSecondary}>
              Aplicar selecionadas
            </button>
            <button type="button" onClick={redistributeRemaining} className={btnSecondary}>
              <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
              Redistribuir saldo
            </button>
          </div>
        </div>
      </div>

      {toolError && (
        <p role="alert" className="rounded-lg border border-rose-300 bg-rose-50 px-3 py-2 text-rose-800 dark:border-rose-800 dark:bg-rose-950/50 dark:text-rose-200">
          {toolError}
        </p>
      )}

      {toolInfo && (
        <p className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-amber-900 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-200">
          {toolInfo}
        </p>
      )}

      {adjustmentViolations.length > 0 && (
        <p role="alert" className="rounded-lg border border-rose-300 bg-rose-50 px-3 py-2 text-rose-800 dark:border-rose-800 dark:bg-rose-950/50 dark:text-rose-200">
          Há parcela(s) com valor inferior ao estorno já registrado ({adjustmentViolations.map((r) => `${r.sequence}/${count}`).join(", ")}).
        </p>
      )}

      {/* Selection shortcuts */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => {
              const editable = new Set<number>();
              rowsMeta.forEach((m, idx) => {
                if (!m.protectionReason) editable.add(idx);
              });
              setSelectedIndexes(editable);
            }}
            className="text-brand-700 hover:underline dark:text-brand-300"
          >
            Selecionar editáveis
          </button>
          <span className="text-slate-400">·</span>
          <button
            type="button"
            onClick={() => setSelectedIndexes(new Set())}
            className="text-slate-600 hover:underline dark:text-slate-300"
          >
            Limpar seleção
          </button>
        </div>
        <span className="text-slate-500">
          Fixadas: {pinnedIndexes.size} · Exibindo todas as {count} parcelas
        </span>
      </div>

      {/* Full responsive installment table */}
      <div className="max-h-72 overflow-auto rounded-xl border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-900">
        <table className="w-full min-w-[540px] text-left text-xs">
          <thead className="sticky top-0 bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300">
            <tr>
              <th className="px-2.5 py-2 w-8">Sel.</th>
              <th className="px-2.5 py-2">Parcela</th>
              <th className="px-2.5 py-2">Fatura</th>
              <th className="px-2.5 py-2">Estado</th>
              <th className="px-2.5 py-2 text-right">Valor (R$)</th>
              <th className="px-2.5 py-2 text-center">Fixar</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
            {rowsMeta.map((meta, idx) => {
              const isProtected = Boolean(meta.protectionReason);
              const isPinned = pinnedIndexes.has(idx);
              const rawVal = installmentInputs[idx] ?? "";
              const isInvalid = parsedAmounts[idx] === null;
              return (
                <tr key={meta.sequence} className={isProtected ? "bg-slate-50/70 dark:bg-slate-800/30" : undefined}>
                  <td className="px-2.5 py-1.5">
                    <input
                      type="checkbox"
                      aria-label={`Selecionar parcela ${meta.sequence}`}
                      checked={validSelectedIndexes.has(idx)}
                      disabled={isProtected}
                      onChange={() => toggleSelect(idx)}
                    />
                  </td>
                  <td className="px-2.5 py-1.5 font-medium tabular-nums">
                    {meta.sequence}/{count}
                  </td>
                  <td className="px-2.5 py-1.5">
                    <div className="font-medium text-slate-800 dark:text-slate-100">
                      {formatYearMonthPt(meta.cycle)}
                    </div>
                    {meta.dueDate && (
                      <div className="text-[11px] text-slate-500">Venc. {formatDateBr(meta.dueDate)}</div>
                    )}
                  </td>
                  <td className="px-2.5 py-1.5">
                    <div className="flex flex-wrap items-center gap-1">
                      {meta.isHistoricalPaid && <Badge tone="info">Quitada historicamente</Badge>}
                      {meta.hasCashPayments && <Badge tone="success">Paga na fatura</Badge>}
                      {!meta.hasCashPayments && meta.invoiceHasCashPayments && (
                        <Badge tone="warning">Fatura com pagamento</Badge>
                      )}
                      {meta.isInvoiceClosed && !meta.isHistoricalPaid && !meta.protectionReason && (
                        <Badge tone="warning">Fatura fechada</Badge>
                      )}
                      {parseCentsBigInt(meta.adjustedCents) > 0n && (
                        <Badge tone="neutral">Estorno {formatCentsBrl(meta.adjustedCents, hideValues)}</Badge>
                      )}
                      {!meta.isHistoricalPaid &&
                        !meta.protectionReason &&
                        !meta.isInvoiceClosed &&
                        parseCentsBigInt(meta.adjustedCents) === 0n && <Badge tone="neutral">Em aberto</Badge>}
                    </div>
                    {meta.protectionReason && (
                      <p className="mt-0.5 flex items-center gap-1 text-[11px] text-slate-500">
                        <Lock className="h-3 w-3 shrink-0" aria-hidden="true" />
                        {meta.protectionReason}
                      </p>
                    )}
                  </td>
                  <td className="px-2.5 py-1.5 text-right">
                    <input
                      type="text"
                      aria-label={`Valor da parcela ${meta.sequence}`}
                      disabled={isProtected}
                      value={rawVal}
                      onChange={(e) => {
                        const next = [...installmentInputs];
                        next[idx] = e.target.value;
                        onChangeInstallmentInputs(next);
                      }}
                      className={`w-28 rounded-lg border px-2 py-1 text-right tabular-nums text-xs ${
                        isInvalid
                          ? "border-rose-400 bg-rose-50 dark:border-rose-700 dark:bg-rose-950/30"
                          : "border-slate-300 bg-white dark:border-slate-700 dark:bg-slate-950"
                      } disabled:opacity-60`}
                    />
                  </td>
                  <td className="px-2.5 py-1.5 text-center">
                    <button
                      type="button"
                      disabled={isProtected}
                      onClick={() => togglePin(idx)}
                      aria-label={isPinned ? `Desafixar parcela ${meta.sequence}` : `Fixar parcela ${meta.sequence}`}
                      title={isProtected ? "Protegida automaticamente" : isPinned ? "Desafixar" : "Fixar valor"}
                      className={`inline-flex items-center justify-center rounded-lg border p-1 ${
                        isPinned || isProtected
                          ? "border-brand-500 bg-brand-50 text-brand-700 dark:border-brand-600 dark:bg-brand-950/50 dark:text-brand-300"
                          : "border-slate-200 text-slate-500 hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
                      } disabled:opacity-60`}
                    >
                      {isPinned || isProtected ? <Pin className="h-3.5 w-3.5" /> : <PinOff className="h-3.5 w-3.5" />}
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {/* Explicit confirmations for historical paid and closed invoices */}
      {historicalChangedRows.length > 0 && (
        <div className="space-y-2 rounded-xl border border-amber-300 bg-amber-50 p-3 text-amber-950 dark:border-amber-800 dark:bg-amber-950/50 dark:text-amber-100">
          <div className="flex items-start gap-2">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <div>
              <p className="font-semibold">
                Parcelas quitadas historicamente alteradas ({historicalChangedRows.map((r) => `${r.sequence}/${count}`).join(", ")})
              </p>
              <p>
                Essas parcelas permanecerão quitadas historicamente com o novo valor, sem gerar transações retroativas no caixa.
              </p>
            </div>
          </div>
          <label className="flex items-center gap-2 font-medium">
            <input
              type="checkbox"
              checked={confirmHistoricalPaid}
              onChange={(e) => onChangeConfirmHistoricalPaid(e.target.checked)}
            />
            Confirmo a correção das parcelas historicamente pagas
          </label>
        </div>
      )}

      {closedUnpaidChangedRows.length > 0 && (
        <div className="space-y-2 rounded-xl border border-amber-300 bg-amber-50 p-3 text-amber-950 dark:border-amber-800 dark:bg-amber-950/50 dark:text-amber-100">
          <div className="flex items-start gap-2">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <div>
              <p className="font-semibold">
                Atenção: fatura(s) já fechada(s) ({closedUnpaidChangedRows.map((r) => formatYearMonthPt(r.cycle)).join(", ")})
              </p>
              <p>
                A data de fechamento dessas faturas já passou. Confirme que deseja ajustar o valor cobrado nessas parcelas.
              </p>
            </div>
          </div>
          <label className="flex items-center gap-2 font-medium">
            <input
              type="checkbox"
              checked={confirmClosedInvoice}
              onChange={(e) => onChangeConfirmClosedInvoice(e.target.checked)}
            />
            Confirmo a alteração de parcela(s) em fatura já fechada
          </label>
        </div>
      )}
    </div>
  );
}
