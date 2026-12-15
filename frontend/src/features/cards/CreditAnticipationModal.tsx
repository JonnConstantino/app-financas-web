import { useEffect, useMemo, useState, type FormEvent } from "react";
import { AlertTriangle, ArrowRight, FastForward, History, Lock, RotateCcw } from "lucide-react";

import type {
  CreditAnticipationRecordItem,
  CreditCardItem,
  CreditPurchaseInstallmentItem,
  CreditPurchaseItem,
  ExpectedRevision,
  InvoiceSummaryItem,
} from "../../api/financeApi";
import { Badge, Modal, btnDanger, btnPrimary, btnSecondary, inputCls, labelCls } from "../../components/ui";
import {
  compareYearMonths,
  distributeProportionalCents,
  formatCentsBrl,
  formatDateBr,
  formatYearMonthPt,
  newClientUuid,
  parseBrlToCentsString,
  parseCentsBigInt,
  shiftYearMonth,
  todayIsoLocal,
} from "../../lib/money";

interface TargetCycleOption {
  cycle: string;
  invoice: InvoiceSummaryItem | null;
  isClosed: boolean;
  isDisabled: boolean;
  disabledReason: string | null;
  currentNetCents: bigint;
}

export function CreditAnticipationModal({
  open,
  purchase,
  card,
  cardInvoices,
  initialTab = "anticipate",
  hideValues,
  isPending,
  onClose,
  onExecuteCommand,
}: {
  open: boolean;
  purchase: CreditPurchaseItem | null;
  card: CreditCardItem | null;
  cardInvoices: InvoiceSummaryItem[];
  initialTab?: "anticipate" | "history";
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
  const [activeTab, setActiveTab] = useState<"anticipate" | "history">(initialTab);
  const [targetCycle, setTargetCycle] = useState("");
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [lastNInput, setLastNInput] = useState("2");
  const [discountInput, setDiscountInput] = useState("0,00");
  const [antDate, setAntDate] = useState(todayIsoLocal());
  const [note, setNote] = useState("");
  const [confirmClosed, setConfirmClosed] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [submitOpId, setSubmitOpId] = useState<string>(() => newClientUuid());

  // Reversal confirmation state
  const [reversingAnt, setReversingAnt] = useState<CreditAnticipationRecordItem | null>(null);
  const [reverseReason, setReverseReason] = useState("");
  const [reverseConfirmClosed, setReverseConfirmClosed] = useState(false);

  const orderedInstallments = useMemo(
    () => (purchase ? [...purchase.installments].sort((a, b) => a.sequence - b.sequence) : []),
    [purchase],
  );

  const invoiceByCycle = useMemo(() => {
    const map = new Map<string, InvoiceSummaryItem>();
    for (const inv of cardInvoices) {
      map.set(inv.cycle, inv);
    }
    return map;
  }, [cardInvoices]);

  const todayIso = todayIsoLocal();

  // Compute candidate target cycles: from earliest purchase cycle (or earliest open card invoice >= purchase date) up to max installment cycle - 1
  const targetOptions = useMemo<TargetCycleOption[]>(() => {
    if (!purchase || orderedInstallments.length === 0) return [];
    const maxInstCycle = orderedInstallments.reduce(
      (max, it) => (compareYearMonths(it.invoiceCycle, max) > 0 ? it.invoiceCycle : max),
      orderedInstallments[0]!.invoiceCycle,
    );
    const earliestPurchaseCycle = purchase.firstCycle;
    const minCandidate =
      cardInvoices
        .filter((inv) => inv.closingDate >= purchase.date && compareYearMonths(inv.cycle, maxInstCycle) < 0)
        .map((inv) => inv.cycle)
        .sort(compareYearMonths)[0] ?? earliestPurchaseCycle;

    const startCycle =
      compareYearMonths(minCandidate, earliestPurchaseCycle) < 0 ? minCandidate : earliestPurchaseCycle;

    const cycles: string[] = [];
    let cur = startCycle;
    let safety = 0;
    while (compareYearMonths(cur, maxInstCycle) < 0 && safety < 130) {
      cycles.push(cur);
      cur = shiftYearMonth(cur, 1);
      safety += 1;
    }

    return cycles.map((cycle) => {
      const inv = invoiceByCycle.get(cycle) ?? null;
      const isPaid = inv?.status === "PAID";
      const hasCashPayments = inv ? parseCentsBigInt(inv.cashPaidCents) > 0n : false;
      const isClosed = inv ? inv.closingDate <= todayIso : false;
      let isDisabled = false;
      let disabledReason: string | null = null;
      if (isPaid) {
        isDisabled = true;
        disabledReason = "Fatura quitada";
      } else if (hasCashPayments) {
        isDisabled = true;
        disabledReason = "Fatura com pagamento registrado";
      }
      return {
        cycle,
        invoice: inv,
        isClosed,
        isDisabled,
        disabledReason,
        currentNetCents: inv ? parseCentsBigInt(inv.netTotalCents) : 0n,
      };
    });
  }, [purchase, orderedInstallments, cardInvoices, invoiceByCycle, todayIso]);

  const defaultTargetCycle = useMemo(() => {
    // Prefer earliest open (unpaid, not closed) cycle; fallback to earliest non-disabled cycle
    const firstOpen = targetOptions.find((o) => !o.isDisabled && !o.isClosed);
    if (firstOpen) return firstOpen.cycle;
    const firstAllowed = targetOptions.find((o) => !o.isDisabled);
    return firstAllowed?.cycle ?? "";
  }, [targetOptions]);

  const isEligibleForTarget = (inst: CreditPurchaseInstallmentItem, cycle: string): boolean => {
    if (!cycle) return false;
    if (inst.canAnticipate === false) return false;
    if (inst.isAnticipated) return false;
    if (parseCentsBigInt(inst.remainingCents) <= 0n) return false;
    if (parseCentsBigInt(inst.historicalPaidCents) > 0n || parseCentsBigInt(inst.allocatedPaidCents) > 0n) return false;
    if (parseCentsBigInt(inst.adjustedCents) > 0n) return false;
    if (inst.invoiceHasCashPayments) return false;
    return compareYearMonths(inst.invoiceCycle, cycle) > 0;
  };

  useEffect(() => {
    if (!open || !purchase) return;
    setActiveTab(initialTab);
    setTargetCycle(defaultTargetCycle);
    const eligible = orderedInstallments.filter((it) => isEligibleForTarget(it, defaultTargetCycle));
    const initialSelection = new Set(eligible.slice(-Math.min(2, eligible.length)).map((it) => it.id));
    setSelectedIds(initialSelection);
    setLastNInput(String(Math.min(2, Math.max(1, eligible.length))));
    setDiscountInput("0,00");
    setAntDate(todayIsoLocal());
    setNote("");
    setConfirmClosed(false);
    setFormError(null);
    setReversingAnt(null);
    setReverseReason("");
    setReverseConfirmClosed(false);
    setSubmitOpId(newClientUuid());
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, purchase?.id, initialTab]);

  const eligibleForCurrentTarget = useMemo(
    () => orderedInstallments.filter((it) => isEligibleForTarget(it, targetCycle)),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [orderedInstallments, targetCycle],
  );

  const selectedInstallments = useMemo(
    () =>
      orderedInstallments.filter(
        (it) => selectedIds.has(it.id) && isEligibleForTarget(it, targetCycle),
      ),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [orderedInstallments, selectedIds, targetCycle],
  );

  const handleTargetCycleChange = (nextCycle: string) => {
    setTargetCycle(nextCycle);
    setConfirmClosed(false);
    setFormError(null);
    setSelectedIds((prev) => {
      const next = new Set<string>();
      for (const it of orderedInstallments) {
        if (prev.has(it.id) && isEligibleForTarget(it, nextCycle)) {
          next.add(it.id);
        }
      }
      return next;
    });
  };

  const selectAllEligible = () => {
    setFormError(null);
    setSelectedIds(new Set(eligibleForCurrentTarget.map((it) => it.id)));
  };

  const selectLastN = (rawCount: string) => {
    setLastNInput(rawCount);
    setFormError(null);
    const n = Math.max(1, Math.min(eligibleForCurrentTarget.length, Number.parseInt(rawCount, 10) || 1));
    setSelectedIds(new Set(eligibleForCurrentTarget.slice(-n).map((it) => it.id)));
  };

  const toggleInstallment = (id: string) => {
    setFormError(null);
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const selectedTargetOption = targetOptions.find((o) => o.cycle === targetCycle) ?? null;

  const nominalTotalBig = useMemo(
    () => selectedInstallments.reduce((sum, it) => sum + parseCentsBigInt(it.amountCents), 0n),
    [selectedInstallments],
  );

  const parsedDiscountStr = useMemo(() => {
    const trimmed = discountInput.trim();
    if (!trimmed) return "0";
    return parseBrlToCentsString(trimmed, { allowNegative: false, allowZero: true });
  }, [discountInput]);

  const discountBig = parsedDiscountStr !== null ? parseCentsBigInt(parsedDiscountStr) : -1n;
  const discountValid = parsedDiscountStr !== null && discountBig >= 0n && discountBig <= nominalTotalBig;
  const effectiveDiscountBig = discountValid ? discountBig : 0n;
  const netAnticipatedBig = nominalTotalBig - effectiveDiscountBig;

  const discountDistribution = useMemo(() => {
    if (!discountValid || selectedInstallments.length === 0) return {};
    return distributeProportionalCents(
      effectiveDiscountBig.toString(),
      selectedInstallments.map((it) => ({
        id: it.id,
        sequence: it.sequence,
        weightCents: it.amountCents,
      })),
    );
  }, [discountValid, effectiveDiscountBig, selectedInstallments]);

  const preview = useMemo(() => {
    if (!purchase || !targetCycle || selectedInstallments.length === 0) return null;

    const targetBeforeCents = selectedTargetOption?.currentNetCents ?? 0n;
    const targetAfterCents = targetBeforeCents + netAnticipatedBig;

    // Impact per origin cycle
    const originDeltaByCycle = new Map<string, bigint>();
    for (const it of selectedInstallments) {
      originDeltaByCycle.set(
        it.invoiceCycle,
        (originDeltaByCycle.get(it.invoiceCycle) ?? 0n) + parseCentsBigInt(it.amountCents),
      );
    }
    const originImpacts = [...originDeltaByCycle.entries()]
      .sort(([a], [b]) => compareYearMonths(a, b))
      .map(([cycle, delta]) => {
        const inv = invoiceByCycle.get(cycle);
        const before = inv ? parseCentsBigInt(inv.netTotalCents) : delta;
        const after = before > delta ? before - delta : 0n;
        return { cycle, before, after, delta };
      });

    const purchaseRemainingBefore = parseCentsBigInt(purchase.remainingCents);
    const purchaseRemainingAfter =
      purchaseRemainingBefore > effectiveDiscountBig ? purchaseRemainingBefore - effectiveDiscountBig : 0n;

    // Compute end cycle before and after (last cycle with any open installment of this purchase)
    const openBefore = orderedInstallments.filter((it) => parseCentsBigInt(it.remainingCents) > 0n);
    const endCycleBefore =
      openBefore.length > 0
        ? openBefore.reduce(
            (max, it) => (compareYearMonths(it.invoiceCycle, max) > 0 ? it.invoiceCycle : max),
            openBefore[0]!.invoiceCycle,
          )
        : null;

    const selectedSet = new Set(selectedInstallments.map((it) => it.id));
    const afterCycles = openBefore.map((it) => (selectedSet.has(it.id) ? targetCycle : it.invoiceCycle));
    const endCycleAfter =
      afterCycles.length > 0
        ? afterCycles.reduce((max, c) => (compareYearMonths(c, max) > 0 ? c : max), afterCycles[0]!)
        : null;

    return {
      targetBeforeCents,
      targetAfterCents,
      originImpacts,
      purchaseRemainingBefore,
      purchaseRemainingAfter,
      endCycleBefore,
      endCycleAfter,
    };
  }, [
    purchase,
    targetCycle,
    selectedInstallments,
    selectedTargetOption,
    netAnticipatedBig,
    effectiveDiscountBig,
    invoiceByCycle,
    orderedInstallments,
  ]);

  const canSubmit = Boolean(
    purchase &&
      targetCycle &&
      selectedTargetOption &&
      !selectedTargetOption.isDisabled &&
      selectedInstallments.length > 0 &&
      discountValid &&
      (!selectedTargetOption.isClosed || confirmClosed) &&
      !isPending,
  );

  const handleSubmitAnticipation = (e: FormEvent) => {
    e.preventDefault();
    if (!purchase || isPending) return;
    setFormError(null);
    if (selectedInstallments.length === 0) {
      setFormError("Selecione ao menos uma parcela futura elegível.");
      return;
    }
    if (!targetCycle || !selectedTargetOption || selectedTargetOption.isDisabled) {
      setFormError("Selecione uma fatura de destino válida.");
      return;
    }
    if (!discountValid) {
      setFormError("O desconto deve estar entre R$ 0,00 e o valor nominal total antecipado.");
      return;
    }
    if (selectedTargetOption.isClosed && !confirmClosed) {
      setFormError("Confirme a antecipação para fatura já fechada antes de prosseguir.");
      return;
    }

    const revs: ExpectedRevision[] = [
      { type: "credit_purchase", id: purchase.id, revision: purchase.revision },
      ...(card ? [{ type: "credit_card", id: card.id, revision: card.revision }] : []),
      ...(selectedTargetOption.invoice
        ? [{ type: "invoice", id: selectedTargetOption.invoice.id, revision: selectedTargetOption.invoice.revision }]
        : []),
      ...selectedInstallments.map((it) => ({
        type: "credit_installment",
        id: it.id,
        revision: it.revision,
      })),
    ];

    onExecuteCommand({
      command: "creditPurchase.anticipateInstallments",
      operationId: submitOpId,
      payload: {
        id: newClientUuid(),
        purchaseId: purchase.id,
        installmentIds: selectedInstallments.map((it) => it.id),
        targetCycle,
        targetInvoiceCandidateId: selectedTargetOption.invoice ? undefined : newClientUuid(),
        discountCents: effectiveDiscountBig.toString(),
        date: antDate,
        note: note.trim() || null,
        confirmClosedInvoiceAdjustment: selectedTargetOption.isClosed ? confirmClosed : false,
      },
      revs,
      onSuccess: () => {
        setSubmitOpId(newClientUuid());
        onClose();
      },
    });
  };

  const handleConfirmReverse = (e: FormEvent) => {
    e.preventDefault();
    if (!purchase || !reversingAnt || isPending) return;
    const affectedInsts = orderedInstallments.filter((inst) =>
      reversingAnt.items.some((item) => item.installmentId === inst.id),
    );
    const revs: ExpectedRevision[] = [
      { type: "credit_installment_anticipation", id: reversingAnt.id, revision: reversingAnt.revision },
      { type: "credit_purchase", id: purchase.id, revision: purchase.revision },
      ...affectedInsts.map((inst) => ({
        type: "credit_installment",
        id: inst.id,
        revision: inst.revision,
      })),
    ];
    onExecuteCommand({
      command: "creditPurchase.reverseAnticipation",
      payload: {
        anticipationId: reversingAnt.id,
        purchaseId: purchase.id,
        reason: reverseReason.trim() || null,
        confirmClosedInvoiceAdjustment: reverseConfirmClosed,
      },
      revs,
      onSuccess: () => {
        setReversingAnt(null);
        setReverseReason("");
        setReverseConfirmClosed(false);
      },
    });
  };

  const anticipations = purchase?.anticipations ?? [];
  const reversingInvolvesClosed = useMemo(() => {
    if (!reversingAnt) return false;
    const cycles = new Set([reversingAnt.targetCycle, ...reversingAnt.items.map((it) => it.fromCycle)]);
    return [...cycles].some((c) => {
      const inv = invoiceByCycle.get(c);
      return inv ? inv.closingDate <= todayIso : false;
    });
  }, [reversingAnt, invoiceByCycle, todayIso]);

  return (
    <Modal
      open={open && Boolean(purchase)}
      title={`Antecipar parcelas — ${purchase?.description ?? ""}`}
      onClose={onClose}
      wide
    >
      {purchase && (
        <div className="space-y-4">
          {/* Tabs */}
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-3 dark:border-slate-800">
            <div className="inline-flex rounded-xl bg-slate-100 p-1 text-xs dark:bg-slate-800">
              <button
                type="button"
                onClick={() => setActiveTab("anticipate")}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-semibold transition ${
                  activeTab === "anticipate"
                    ? "bg-white text-brand-700 shadow-sm dark:bg-slate-900 dark:text-brand-300"
                    : "text-slate-600 hover:text-slate-900 dark:text-slate-400"
                }`}
              >
                <FastForward className="h-3.5 w-3.5" aria-hidden="true" />
                Antecipar parcelas
              </button>
              <button
                type="button"
                onClick={() => setActiveTab("history")}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-semibold transition ${
                  activeTab === "history"
                    ? "bg-white text-brand-700 shadow-sm dark:bg-slate-900 dark:text-brand-300"
                    : "text-slate-600 hover:text-slate-900 dark:text-slate-400"
                }`}
              >
                <History className="h-3.5 w-3.5" aria-hidden="true" />
                Histórico ({anticipations.length})
              </button>
            </div>
            <div className="text-right text-xs text-slate-500">
              <span>
                Valor original: <strong className="text-slate-800 dark:text-slate-200">{formatCentsBrl(purchase.totalCents, hideValues)}</strong>
              </span>
              {" · "}
              <span>
                Em aberto: <strong className="text-rose-600 dark:text-rose-400">{formatCentsBrl(purchase.remainingCents, hideValues)}</strong>
              </span>
            </div>
          </div>

          {activeTab === "anticipate" ? (
            <form onSubmit={handleSubmitAnticipation} className="space-y-4">
              {formError && (
                <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-200">
                  {formError}
                </div>
              )}

              {/* Target invoice + discount + date */}
              <div className="grid gap-3 sm:grid-cols-3">
                <div>
                  <label htmlFor="cc-ant-target" className={labelCls}>
                    Fatura de destino
                  </label>
                  <select
                    id="cc-ant-target"
                    value={targetCycle}
                    onChange={(e) => handleTargetCycleChange(e.target.value)}
                    className={inputCls}
                    required
                  >
                    {targetOptions.length === 0 && <option value="">Sem fatura anterior disponível</option>}
                    {targetOptions.map((opt) => (
                      <option key={opt.cycle} value={opt.cycle} disabled={opt.isDisabled}>
                        {formatYearMonthPt(opt.cycle)}
                        {opt.invoice
                          ? ` — atual ${formatCentsBrl(opt.invoice.netTotalCents, hideValues)}`
                          : " — nova fatura (R$ 0,00)"}
                        {opt.isClosed && !opt.isDisabled ? " (Fechada)" : ""}
                        {opt.disabledReason ? ` (${opt.disabledReason})` : ""}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label htmlFor="cc-ant-discount" className={labelCls}>
                    Desconto concedido (R$)
                  </label>
                  <input
                    id="cc-ant-discount"
                    value={discountInput}
                    onChange={(e) => {
                      setDiscountInput(e.target.value);
                      setFormError(null);
                    }}
                    className={inputCls}
                    placeholder="0,00"
                  />
                  {!discountValid && (
                    <p className="mt-1 text-[11px] text-rose-600">
                      Informe um valor entre R$ 0,00 e {formatCentsBrl(nominalTotalBig, hideValues)}.
                    </p>
                  )}
                </div>

                <div>
                  <label htmlFor="cc-ant-date" className={labelCls}>
                    Data da antecipação
                  </label>
                  <input
                    id="cc-ant-date"
                    type="date"
                    required
                    value={antDate}
                    onChange={(e) => setAntDate(e.target.value)}
                    className={inputCls}
                  />
                </div>
              </div>

              {selectedTargetOption?.isClosed && !selectedTargetOption.isDisabled && (
                <label className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-200">
                  <input
                    type="checkbox"
                    checked={confirmClosed}
                    onChange={(e) => setConfirmClosed(e.target.checked)}
                    className="mt-0.5"
                  />
                  <span>
                    <strong>Fatura fechada ({formatYearMonthPt(selectedTargetOption.cycle)}):</strong> confirmo explicitamente a inclusão das parcelas antecipadas nesta fatura fechada.
                  </span>
                </label>
              )}

              {/* Quick selection toolbar */}
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-slate-50 px-3 py-2 text-xs dark:bg-slate-800/60">
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={selectAllEligible}
                    disabled={eligibleForCurrentTarget.length === 0}
                    className={btnSecondary}
                  >
                    Antecipar todas ({eligibleForCurrentTarget.length})
                  </button>
                  <div className="inline-flex items-center gap-1.5">
                    <label htmlFor="cc-ant-last-n" className="text-slate-600 dark:text-slate-300">
                      Últimas
                    </label>
                    <input
                      id="cc-ant-last-n"
                      type="number"
                      min={1}
                      max={Math.max(1, eligibleForCurrentTarget.length)}
                      value={lastNInput}
                      onChange={(e) => selectLastN(e.target.value)}
                      className="w-16 rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs dark:border-slate-700 dark:bg-slate-900"
                    />
                    <button
                      type="button"
                      onClick={() => selectLastN(lastNInput)}
                      disabled={eligibleForCurrentTarget.length === 0}
                      className={btnSecondary}
                    >
                      Aplicar últimas
                    </button>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => setSelectedIds(new Set())}
                  className="text-slate-500 hover:underline"
                >
                  Limpar seleção
                </button>
              </div>

              {/* Installments checklist */}
              <div className="max-h-52 overflow-y-auto rounded-xl border border-slate-200 dark:border-slate-800">
                <table className="w-full text-left text-xs">
                  <thead className="sticky top-0 bg-slate-50 text-slate-500 dark:bg-slate-800/80">
                    <tr>
                      <th className="px-3 py-2 w-8">Sel.</th>
                      <th className="px-3 py-2">Parcela</th>
                      <th className="px-3 py-2">Fatura atual</th>
                      <th className="px-3 py-2 text-right">Valor</th>
                      <th className="px-3 py-2 text-right">Desconto prev.</th>
                      <th className="px-3 py-2">Situação</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {orderedInstallments.map((inst) => {
                      const eligible = isEligibleForTarget(inst, targetCycle);
                      const checked = eligible && selectedIds.has(inst.id);
                      const discAlloc = checked ? discountDistribution[inst.id] ?? "0" : "0";
                      const reason =
                        inst.anticipationIneligibleReason ??
                        (targetCycle && compareYearMonths(inst.invoiceCycle, targetCycle) <= 0
                          ? `Fatura ${formatYearMonthPt(inst.invoiceCycle)} não é posterior ao destino`
                          : null);
                      return (
                        <tr
                          key={inst.id}
                          className={checked ? "bg-brand-50/50 dark:bg-brand-950/20" : undefined}
                        >
                          <td className="px-3 py-2">
                            <input
                              type="checkbox"
                              aria-label={`Selecionar parcela ${inst.sequence}/${purchase.installmentCount}`}
                              checked={checked}
                              disabled={!eligible}
                              onChange={() => toggleInstallment(inst.id)}
                            />
                          </td>
                          <td className="px-3 py-2 font-medium tabular-nums">
                            {inst.sequence}/{purchase.installmentCount}
                          </td>
                          <td className="px-3 py-2">
                            <span>{formatYearMonthPt(inst.invoiceCycle)}</span>
                            {inst.isAnticipated && inst.originalInvoiceCycle && (
                              <span className="ml-1.5 text-[11px] text-sky-600 dark:text-sky-400">
                                (orig. {formatYearMonthPt(inst.originalInvoiceCycle)})
                              </span>
                            )}
                          </td>
                          <td className="px-3 py-2 text-right tabular-nums">
                            {formatCentsBrl(inst.amountCents, hideValues)}
                          </td>
                          <td className="px-3 py-2 text-right tabular-nums text-emerald-600 dark:text-emerald-400">
                            {parseCentsBigInt(discAlloc) > 0n
                              ? `-${formatCentsBrl(discAlloc, hideValues)}`
                              : "—"}
                          </td>
                          <td className="px-3 py-2">
                            {eligible ? (
                              <Badge tone={checked ? "info" : "neutral"}>
                                {checked ? "Selecionada" : "Elegível"}
                              </Badge>
                            ) : (
                              <span className="inline-flex items-center gap-1 text-[11px] text-slate-500">
                                <Lock className="h-3 w-3" aria-hidden="true" />
                                {reason ?? "Inelegível"}
                              </span>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              <div>
                <label htmlFor="cc-ant-note" className={labelCls}>
                  Observação (opcional)
                </label>
                <input
                  id="cc-ant-note"
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                  className={inputCls}
                  placeholder="Ex.: Antecipação solicitada no app do banco com desconto"
                />
              </div>

              {/* Complete Preview */}
              {preview && (
                <section
                  aria-label="Prévia da antecipação"
                  className="space-y-3 rounded-2xl border border-brand-200 bg-brand-50/40 p-4 text-xs dark:border-brand-900/60 dark:bg-brand-950/20"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h4 className="font-semibold text-brand-900 dark:text-brand-200">
                      Prévia completa da antecipação
                    </h4>
                    <Badge tone="info">Sem débito bancário até o pagamento da fatura</Badge>
                  </div>

                  <div className="grid gap-2 sm:grid-cols-3">
                    <div className="rounded-xl bg-white p-2.5 dark:bg-slate-900">
                      <p className="text-[11px] text-slate-500">Valor nominal antecipado</p>
                      <p className="font-bold tabular-nums text-slate-900 dark:text-slate-100">
                        {formatCentsBrl(nominalTotalBig, hideValues)}
                      </p>
                      <p className="text-[10px] text-slate-500">
                        Parcelas: {selectedInstallments.map((i) => `#${i.sequence}/${purchase.installmentCount}`).join(", ")}
                      </p>
                    </div>
                    <div className="rounded-xl bg-white p-2.5 dark:bg-slate-900">
                      <p className="text-[11px] text-slate-500">Desconto concedido</p>
                      <p className="font-bold tabular-nums text-emerald-600 dark:text-emerald-400">
                        {formatCentsBrl(effectiveDiscountBig, hideValues)}
                      </p>
                      <p className="text-[10px] text-slate-500">Reduz obrigação (não é receita nem estorno)</p>
                    </div>
                    <div className="rounded-xl bg-white p-2.5 dark:bg-slate-900">
                      <p className="text-[11px] text-slate-500">Valor líquido adicional no destino</p>
                      <p className="font-bold tabular-nums text-brand-700 dark:text-brand-300">
                        +{formatCentsBrl(netAnticipatedBig, hideValues)}
                      </p>
                      <p className="text-[10px] text-slate-500">
                        Destino: {formatYearMonthPt(targetCycle)}
                      </p>
                    </div>
                  </div>

                  <div className="grid gap-2 sm:grid-cols-3">
                    <div className="rounded-xl bg-white p-2.5 dark:bg-slate-900">
                      <p className="text-[11px] text-slate-500">Fatura de destino ({formatYearMonthPt(targetCycle)})</p>
                      <p className="font-semibold tabular-nums">
                        {formatCentsBrl(preview.targetBeforeCents, hideValues)}{" "}
                        <ArrowRight className="inline h-3 w-3 text-slate-400" />{" "}
                        <span className="text-brand-700 dark:text-brand-300">
                          {formatCentsBrl(preview.targetAfterCents, hideValues)}
                        </span>
                      </p>
                    </div>
                    <div className="rounded-xl bg-white p-2.5 dark:bg-slate-900">
                      <p className="text-[11px] text-slate-500">Saldo devedor da compra</p>
                      <p className="font-semibold tabular-nums">
                        {formatCentsBrl(preview.purchaseRemainingBefore, hideValues)}{" "}
                        <ArrowRight className="inline h-3 w-3 text-slate-400" />{" "}
                        <span>{formatCentsBrl(preview.purchaseRemainingAfter, hideValues)}</span>
                      </p>
                    </div>
                    <div className="rounded-xl bg-white p-2.5 dark:bg-slate-900">
                      <p className="text-[11px] text-slate-500">Previsão de término</p>
                      <p className="font-semibold tabular-nums">
                        {preview.endCycleBefore ? formatYearMonthPt(preview.endCycleBefore) : "—"}{" "}
                        <ArrowRight className="inline h-3 w-3 text-slate-400" />{" "}
                        <span className="text-emerald-700 dark:text-emerald-400">
                          {preview.endCycleAfter ? formatYearMonthPt(preview.endCycleAfter) : "—"}
                        </span>
                      </p>
                    </div>
                  </div>

                  <div className="rounded-xl bg-white p-2.5 dark:bg-slate-900">
                    <p className="mb-1 text-[11px] font-semibold text-slate-600 dark:text-slate-300">
                      Impacto nas faturas de origem:
                    </p>
                    <ul className="flex flex-wrap gap-2">
                      {preview.originImpacts.map((imp) => (
                        <li
                          key={imp.cycle}
                          className="rounded-lg bg-slate-50 px-2.5 py-1 tabular-nums dark:bg-slate-800"
                        >
                          <strong>{formatYearMonthPt(imp.cycle)}:</strong>{" "}
                          {formatCentsBrl(imp.before, hideValues)} → {formatCentsBrl(imp.after, hideValues)}{" "}
                          <span className="text-emerald-600 dark:text-emerald-400">
                            (-{formatCentsBrl(imp.delta, hideValues)})
                          </span>
                        </li>
                      ))}
                    </ul>
                  </div>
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
          ) : (
            /* History & Reversal tab */
            <div className="space-y-3">
              {anticipations.length === 0 ? (
                <p className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-center text-xs text-slate-500 dark:border-slate-800 dark:bg-slate-800/50">
                  Nenhuma antecipação registrada para esta compra.
                </p>
              ) : (
                <div className="space-y-3">
                  {anticipations.map((ant) => (
                    <div
                      key={ant.id}
                      className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 text-xs dark:border-slate-800 dark:bg-slate-800/40"
                    >
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div>
                          <div className="flex items-center gap-2">
                            <span className="font-semibold text-slate-900 dark:text-slate-100">
                              Destino: {formatYearMonthPt(ant.targetCycle)}
                            </span>
                            <Badge tone={ant.status === "ACTIVE" ? "info" : "neutral"}>
                              {ant.status === "ACTIVE" ? "Ativa" : "Revertida"}
                            </Badge>
                            <span className="text-slate-500">{formatDateBr(ant.date)}</span>
                          </div>
                          <p className="mt-1 text-slate-600 dark:text-slate-300 tabular-nums">
                            Nominal: <strong>{formatCentsBrl(ant.nominalTotalCents, hideValues)}</strong> · Desconto:{" "}
                            <strong className="text-emerald-600 dark:text-emerald-400">
                              {formatCentsBrl(ant.discountCents, hideValues)}
                            </strong>{" "}
                            · Líquido: <strong>{formatCentsBrl(ant.netTotalCents, hideValues)}</strong>
                          </p>
                          {ant.note && <p className="mt-0.5 text-slate-500">Obs.: {ant.note}</p>}
                          {ant.status === "REVERSED" && (
                            <p className="mt-0.5 text-amber-700 dark:text-amber-400">
                              Revertida em {formatDateBr(ant.reversedAt)}
                              {ant.reversalReason ? ` · Motivo: ${ant.reversalReason}` : ""}
                            </p>
                          )}
                        </div>
                        {ant.status === "ACTIVE" && (
                          <div className="text-right">
                            {ant.canReverse ? (
                              <button
                                type="button"
                                onClick={() => {
                                  setReversingAnt(ant);
                                  setReverseReason("");
                                  setReverseConfirmClosed(false);
                                }}
                                className={btnDanger}
                              >
                                <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                                Desfazer antecipação
                              </button>
                            ) : (
                              <div className="max-w-xs rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-left text-[11px] text-amber-900 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-200">
                                <AlertTriangle className="mr-1 inline h-3 w-3" aria-hidden="true" />
                                {ant.reverseBlockedReason ?? "Reversão bloqueada."}
                              </div>
                            )}
                          </div>
                        )}
                      </div>

                      <div className="mt-2 flex flex-wrap gap-1.5">
                        {ant.items.map((item) => (
                          <span
                            key={item.id}
                            className="rounded-lg border border-slate-200 bg-white px-2 py-0.5 text-[11px] tabular-nums dark:border-slate-700 dark:bg-slate-900"
                          >
                            #{item.sequence}/{purchase.installmentCount}: {formatYearMonthPt(item.fromCycle)} →{" "}
                            {formatYearMonthPt(item.toCycle)} ({formatCentsBrl(item.nominalAmountCents, hideValues)}
                            {parseCentsBigInt(item.discountAllocatedCents) > 0n
                              ? `, desc. ${formatCentsBrl(item.discountAllocatedCents, hideValues)}`
                              : ""}
                            )
                          </span>
                        ))}
                      </div>

                      {reversingAnt?.id === ant.id && (
                        <form
                          onSubmit={handleConfirmReverse}
                          className="mt-3 space-y-2 rounded-xl border border-rose-200 bg-white p-3 dark:border-rose-900 dark:bg-slate-900"
                        >
                          <p className="font-semibold text-rose-700 dark:text-rose-300">
                            Confirmar reversão da antecipação
                          </p>
                          <p className="text-[11px] text-slate-600 dark:text-slate-400">
                            As parcelas retornarão às suas faturas originais e os descontos desta antecipação serão removidos, preservando o registro no histórico.
                          </p>
                          <div>
                            <label htmlFor="cc-rev-reason" className={labelCls}>
                              Motivo da reversão (opcional)
                            </label>
                            <input
                              id="cc-rev-reason"
                              value={reverseReason}
                              onChange={(e) => setReverseReason(e.target.value)}
                              className={inputCls}
                              placeholder="Ex.: Desistência da antecipação"
                            />
                          </div>
                          {reversingInvolvesClosed && (
                            <label className="flex items-center gap-2 text-[11px] text-amber-800 dark:text-amber-200">
                              <input
                                type="checkbox"
                                checked={reverseConfirmClosed}
                                onChange={(e) => setReverseConfirmClosed(e.target.checked)}
                              />
                              Confirmo a reversão envolvendo fatura já fechada.
                            </label>
                          )}
                          <div className="flex justify-end gap-2">
                            <button
                              type="button"
                              onClick={() => setReversingAnt(null)}
                              className={btnSecondary}
                            >
                              Cancelar
                            </button>
                            <button
                              type="submit"
                              disabled={isPending || (reversingInvolvesClosed && !reverseConfirmClosed)}
                              className={btnDanger}
                            >
                              Confirmar reversão
                            </button>
                          </div>
                        </form>
                      )}
                    </div>
                  ))}
                </div>
              )}
              <div className="flex justify-end pt-2">
                <button type="button" onClick={onClose} className={btnSecondary}>
                  Fechar
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </Modal>
  );
}
