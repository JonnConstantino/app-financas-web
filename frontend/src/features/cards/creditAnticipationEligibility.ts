import type {
  CreditCardItem,
  CreditPurchaseInstallmentItem,
  CreditPurchaseItem,
  InvoiceSummaryItem,
} from "../../api/financeApi";
import {
  compareYearMonths,
  computeCycleWindowIso,
  parseCentsBigInt,
  shiftYearMonth,
} from "../../lib/money";

export interface TargetCycleOption {
  cycle: string;
  invoice: InvoiceSummaryItem | null;
  effectiveClosingDate: string;
  effectiveDueDate: string;
  isClosed: boolean;
  isDisabled: boolean;
  disabledReason: string | null;
  currentNetCents: bigint;
}

export function isInstallmentEligibleForAnticipation(
  inst: CreditPurchaseInstallmentItem,
  targetCycle?: string,
): boolean {
  if (inst.canAnticipate === false) return false;
  if (inst.isAnticipated) return false;
  if (parseCentsBigInt(inst.remainingCents) <= 0n) return false;
  if (parseCentsBigInt(inst.historicalPaidCents) > 0n || parseCentsBigInt(inst.allocatedPaidCents) > 0n) {
    return false;
  }
  if (parseCentsBigInt(inst.adjustedCents) > 0n) return false;
  if (inst.invoiceHasCashPayments) return false;
  if (targetCycle !== undefined) {
    if (!targetCycle) return false;
    return compareYearMonths(inst.invoiceCycle, targetCycle) > 0;
  }
  return true;
}

export function buildTargetCycleOptions(
  purchase: CreditPurchaseItem | null,
  card: CreditCardItem | null,
  cardInvoices: InvoiceSummaryItem[],
  asOfDate: string,
): TargetCycleOption[] {
  if (!purchase || purchase.installments.length === 0) return [];

  const invoiceByCycle = new Map<string, InvoiceSummaryItem>();
  for (const inv of cardInvoices) {
    invoiceByCycle.set(inv.cycle, inv);
  }

  const ordered = [...purchase.installments].sort((a, b) => a.sequence - b.sequence);
  const maxInstCycle = ordered.reduce(
    (max, it) => (compareYearMonths(it.invoiceCycle, max) > 0 ? it.invoiceCycle : max),
    ordered[0]!.invoiceCycle,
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

  const closingDay = card?.closingDay ?? 1;
  const dueDay = card?.dueDay ?? 10;

  return cycles.map((cycle) => {
    const inv = invoiceByCycle.get(cycle) ?? null;
    const computedWindow = computeCycleWindowIso(cycle, closingDay, dueDay);
    const effectiveClosingDate = inv ? inv.closingDate : computedWindow.closingDate;
    const effectiveDueDate = inv ? inv.dueDate : computedWindow.dueDate;
    const isClosed = effectiveClosingDate <= asOfDate;

    const isPaid = inv?.status === "PAID";
    const hasCashPayments = inv ? parseCentsBigInt(inv.cashPaidCents) > 0n : false;
    const beforePurchase = effectiveClosingDate < purchase.date;

    let isDisabled = false;
    let disabledReason: string | null = null;
    if (card?.archived) {
      isDisabled = true;
      disabledReason = "Cartão arquivado";
    } else if (beforePurchase) {
      isDisabled = true;
      disabledReason = "Ciclo fechou antes da compra";
    } else if (isPaid) {
      isDisabled = true;
      disabledReason = "Fatura quitada";
    } else if (hasCashPayments) {
      isDisabled = true;
      disabledReason = "Fatura com pagamento registrado";
    }

    return {
      cycle,
      invoice: inv,
      effectiveClosingDate,
      effectiveDueDate,
      isClosed,
      isDisabled,
      disabledReason,
      currentNetCents: inv ? parseCentsBigInt(inv.netTotalCents) : 0n,
    };
  });
}

export function canPurchaseAnticipate(
  purchase: CreditPurchaseItem,
  card: CreditCardItem | null | undefined,
  cardInvoices: InvoiceSummaryItem[],
  asOfDate: string,
): boolean {
  if (!card || card.archived) return false;
  if (purchase.installmentCount <= 1) return false;

  const eligibleInstallments = purchase.installments.filter((it) =>
    isInstallmentEligibleForAnticipation(it),
  );
  if (eligibleInstallments.length === 0) return false;

  const targetOptions = buildTargetCycleOptions(purchase, card, cardInvoices, asOfDate);
  const allowedTargets = targetOptions.filter((opt) => !opt.isDisabled);
  if (allowedTargets.length === 0) return false;

  const earliestAllowedTarget = allowedTargets[0]!.cycle;
  return eligibleInstallments.some(
    (inst) => compareYearMonths(inst.invoiceCycle, earliestAllowedTarget) > 0,
  );
}
