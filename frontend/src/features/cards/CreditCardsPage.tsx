import { useMemo, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Archive, CreditCard, DollarSign, Edit2, FastForward, History, Plus, RotateCcw, ShoppingBag, Trash2 } from "lucide-react";

import {
  financeApi,
  invalidateAllFinancialQueries,
  type CreditCardItem,
  type CreditPurchaseItem,
  type InvoiceItemDetail,
  type InvoiceSummaryItem,
} from "../../api/financeApi";
import {
  Badge,
  ColorPicker,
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
import { useIdempotentCommandRegistry } from "../../lib/idempotentCommand";
import { canPurchaseAnticipate } from "./creditAnticipationEligibility";
import {
  centsToInputValue,
  colorHexToCss,
  cssToColorHex,
  currentYearMonth,
  formatCentsBrl,
  formatDateBr,
  formatYearMonthPt,
  newClientUuid,
  parseBrlToCentsString,
  parseCentsBigInt,
  shiftYearMonth,
  splitInstallmentsCents,
  todayIsoLocal,
} from "../../lib/money";
import {
  InstallmentCustomizationPanel,
  buildInstallmentRowsMeta,
} from "./InstallmentCustomizationPanel";
import { CreditAnticipationModal } from "./CreditAnticipationModal";

const STATUS_BADGE: Record<InvoiceSummaryItem["status"], { label: string; tone: "neutral" | "success" | "danger" | "warning" | "info" }> = {
  OPEN: { label: "Aberta", tone: "info" },
  CLOSED: { label: "Fechada", tone: "warning" },
  PARTIALLY_PAID: { label: "Parcialmente paga", tone: "warning" },
  PAID: { label: "Paga", tone: "success" },
  OVERDUE: { label: "Vencida", tone: "danger" },
};

export function CreditCardsPage() {
  const { hideValues } = useUiPreferences();
  const queryClient = useQueryClient();
  const [selectedCardId, setSelectedCardId] = useState<string>("");
  const [error, setError] = useState<unknown>(null);
  const [success, setSuccess] = useState<string | null>(null);

  // Card modal
  const [cardModalOpen, setCardModalOpen] = useState(false);
  const [editingCard, setEditingCard] = useState<CreditCardItem | null>(null);
  const [cardName, setCardName] = useState("");
  const [cardAccountId, setCardAccountId] = useState("");
  const [cardLimit, setCardLimit] = useState("");
  const [cardClosingDay, setCardClosingDay] = useState("5");
  const [cardDueDay, setCardDueDay] = useState("15");
  const [cardColor, setCardColor] = useState("#7c3aed");

  // Purchase modal (create + edit)
  const [purchaseModalOpen, setPurchaseModalOpen] = useState(false);
  const [editingPurchase, setEditingPurchase] = useState<CreditPurchaseItem | null>(null);
  const [pCardId, setPCardId] = useState("");
  const [pCatId, setPCatId] = useState("");
  const [pDesc, setPDesc] = useState("");
  const [pTotal, setPTotal] = useState("");
  const [pDate, setPDate] = useState(todayIsoLocal());
  const [pCount, setPCount] = useState("1");
  const [pFirstCycle, setPFirstCycle] = useState(currentYearMonth());
  const [pHistPaid, setPHistPaid] = useState("0");
  const [pNote, setPNote] = useState("");
  const [customizeInstallments, setCustomizeInstallments] = useState(false);
  const [installmentInputs, setInstallmentInputs] = useState<string[]>([]);
  const [pinnedIndexes, setPinnedIndexes] = useState<Set<number>>(new Set());
  const [confirmHistoricalPaid, setConfirmHistoricalPaid] = useState(false);
  const [confirmClosedInvoice, setConfirmClosedInvoice] = useState(false);
  const [purchaseFormError, setPurchaseFormError] = useState<string | null>(null);
  const [purchaseSubmitOpId, setPurchaseSubmitOpId] = useState<string>(() => newClientUuid());

  // Invoice payment modal
  const [payInvoice, setPayInvoice] = useState<InvoiceSummaryItem | null>(null);
  const [payAccountId, setPayAccountId] = useState("");
  const [payAmount, setPayAmount] = useState("");
  const [payDate, setPayDate] = useState(todayIsoLocal());
  const [payNote, setPayNote] = useState("");

  // Refund / credit adjustment modal
  const [refundTarget, setRefundTarget] = useState<{ invoice: InvoiceSummaryItem; item: InvoiceItemDetail } | null>(null);
  const [refundAmount, setRefundAmount] = useState("");
  const [refundDate, setRefundDate] = useState(todayIsoLocal());
  const [refundReason, setRefundReason] = useState("");

  // Anticipation modal (anticipate + history/reversal)
  const [anticipationModal, setAnticipationModal] = useState<{
    purchaseId: string;
    tab: "anticipate" | "history";
  } | null>(null);

  const accountsQuery = useQuery({ queryKey: ["accounts"], queryFn: () => financeApi.listAccounts(true) });
  const catsQuery = useQuery({ queryKey: ["categories"], queryFn: financeApi.listCategories });
  const cardsQuery = useQuery({ queryKey: ["credit-cards"], queryFn: financeApi.listCreditCards });
  const invoicesQuery = useQuery({
    queryKey: ["invoices", selectedCardId],
    queryFn: () => financeApi.listInvoices(selectedCardId || undefined),
  });
  const purchasesQuery = useQuery({
    queryKey: ["credit-purchases", selectedCardId],
    queryFn: () => financeApi.listCreditPurchases(selectedCardId || undefined),
  });

  const commandMutation = useMutation({
    mutationFn: ({
      command,
      payload,
      revs,
      operationId,
    }: {
      command: string;
      payload: Record<string, unknown>;
      revs?: Array<{ type: string; id: string; revision: string }>;
      operationId?: string;
    }) => financeApi.executeCommand(command, payload, revs ?? [], operationId),
    onSuccess: async (res) => {
      setError(null);
      await invalidateAllFinancialQueries(queryClient);
      setSuccess(`Operação de cartão registrada (commit #${res.commitCursor ?? "—"}).`);
    },
    onError: (err) => {
      setSuccess(null);
      setError(err);
      setPurchaseSubmitOpId(newClientUuid());
    },
  });

  const antCommandRegistry = useIdempotentCommandRegistry({
    onApplied: async (res) => {
      setError(null);
      await invalidateAllFinancialQueries(queryClient);
      setSuccess(`Operação de antecipação registrada (commit #${res.commitCursor ?? "—"}).`);
    },
    onConflict: async () => {
      setSuccess(null);
      await invalidateAllFinancialQueries(queryClient);
    },
  });

  const accounts = accountsQuery.data?.items ?? [];
  const bankAccounts = accounts.filter((a) => !a.archived && a.type === "BANK");
  const activeAccounts = accounts.filter((a) => !a.archived);
  const accMap = new Map(accounts.map((a) => [a.id, a]));
  const expenseCats = (catsQuery.data?.items ?? []).filter((c) => !c.archived && c.type === "EXPENSE");
  const catMap = new Map((catsQuery.data?.items ?? []).map((c) => [c.id, c]));
  const cards = cardsQuery.data?.items ?? [];
  const activeCards = cards.filter((c) => !c.archived);
  const cardMap = new Map(cards.map((c) => [c.id, c]));
  const invoices = invoicesQuery.data?.items ?? [];
  const purchases = purchasesQuery.data?.items ?? [];
  const purchaseMap = new Map(purchases.map((p) => [p.id, p]));

  const openNewCard = () => {
    setEditingCard(null);
    setCardName("");
    setCardAccountId(bankAccounts[0]?.id ?? "");
    setCardLimit("5000,00");
    setCardClosingDay("5");
    setCardDueDay("15");
    setCardColor("#7c3aed");
    setCardModalOpen(true);
  };

  const openEditCard = (card: CreditCardItem) => {
    setEditingCard(card);
    setCardName(card.name);
    setCardAccountId(card.accountId);
    setCardLimit(card.limitCents ? centsToInputValue(card.limitCents) : "");
    setCardClosingDay(String(card.closingDay));
    setCardDueDay(String(card.dueDay));
    setCardColor(colorHexToCss(card.colorHex));
    setCardModalOpen(true);
  };

  const submitCard = (e: FormEvent) => {
    e.preventDefault();
    if (commandMutation.isPending) return;
    const limitCents = cardLimit.trim()
      ? parseBrlToCentsString(cardLimit, { allowNegative: false, allowZero: false })
      : null;
    if (cardLimit.trim() && limitCents === null) {
      setError(new Error("Limite inválido."));
      return;
    }
    const acc = accMap.get(cardAccountId);
    commandMutation.mutate(
      {
        command: editingCard ? "creditCard.update" : "creditCard.create",
        payload: {
          id: editingCard ? editingCard.id : newClientUuid(),
          accountId: cardAccountId,
          name: cardName.trim(),
          limitCents,
          closingDay: Number.parseInt(cardClosingDay, 10),
          dueDay: Number.parseInt(cardDueDay, 10),
          colorHex: cssToColorHex(cardColor),
          ...(editingCard ? { updateFutureUnpaidInvoices: true } : {}),
        },
        revs: [
          ...(editingCard ? [{ type: "credit_card", id: editingCard.id, revision: editingCard.revision }] : []),
          ...(acc ? [{ type: "account", id: acc.id, revision: acc.revision }] : []),
        ],
      },
      { onSuccess: () => setCardModalOpen(false) },
    );
  };

  const openNewPurchase = () => {
    setEditingPurchase(null);
    setPCardId(selectedCardId || activeCards[0]?.id || "");
    setPCatId(expenseCats[0]?.id ?? "");
    setPDesc("");
    setPTotal("");
    setPDate(todayIsoLocal());
    setPCount("1");
    setPFirstCycle(currentYearMonth());
    setPHistPaid("0");
    setPNote("");
    setCustomizeInstallments(false);
    setInstallmentInputs([]);
    setPinnedIndexes(new Set());
    setConfirmHistoricalPaid(false);
    setConfirmClosedInvoice(false);
    setPurchaseFormError(null);
    setPurchaseSubmitOpId(newClientUuid());
    setPurchaseModalOpen(true);
  };

  const openEditPurchase = (purchase: CreditPurchaseItem) => {
    const persistedOrdered = [...purchase.installments].sort((a, b) => a.sequence - b.sequence);
    setEditingPurchase(purchase);
    setPCardId(purchase.cardId);
    setPCatId(purchase.categoryId);
    setPDesc(purchase.description);
    setPTotal(centsToInputValue(purchase.totalCents));
    setPDate(purchase.date);
    setPCount(String(purchase.installmentCount));
    setPFirstCycle(purchase.firstCycle);
    setPHistPaid(String(purchase.historicalPaidCount));
    setPNote(purchase.note ?? "");
    setInstallmentInputs(persistedOrdered.map((inst) => centsToInputValue(inst.amountCents)));
    setCustomizeInstallments(purchase.hasCustomInstallments);
    setPinnedIndexes(new Set());
    setConfirmHistoricalPaid(false);
    setConfirmClosedInvoice(false);
    setPurchaseFormError(null);
    setPurchaseSubmitOpId(newClientUuid());
    setPurchaseModalOpen(true);
  };

  const parsedPTotal = parseBrlToCentsString(pTotal, { allowNegative: false, allowZero: false });
  const parsedPCount = Math.max(1, Math.min(120, Number.parseInt(pCount, 10) || 1));
  const parsedPHistPaid = Math.max(0, Math.min(parsedPCount, Number.parseInt(pHistPaid, 10) || 0));
  const installmentPreview = parsedPTotal ? splitInstallmentsCents(parsedPTotal, parsedPCount) : [];

  const purchaseHasLockedInvoices = Boolean(
    editingPurchase &&
      (editingPurchase.hasCashPayments ||
        editingPurchase.hasActiveAnticipations ||
        editingPurchase.installments.some((inst) => inst.invoiceHasCashPayments)),
  );

  const isPurchaseEligibleToAnticipate = (p: CreditPurchaseItem): boolean => {
    const entry = antCommandRegistry.getEntry(`cc-anticipate:${p.id}`);
    if (entry.status === "unknown_outcome" || entry.status === "submitting") return true;
    const card = cardMap.get(p.cardId);
    const cardInvs = invoices.filter((inv) => inv.cardId === p.cardId);
    return canPurchaseAnticipate(p, card, cardInvs, todayIsoLocal());
  };

  const isStructuralEdit = Boolean(
    editingPurchase &&
      (pCardId !== editingPurchase.cardId ||
        parsedPCount !== editingPurchase.installmentCount ||
        pFirstCycle !== editingPurchase.firstCycle ||
        parsedPHistPaid !== editingPurchase.historicalPaidCount),
  );

  const installmentRowsMeta = useMemo(
    () =>
      buildInstallmentRowsMeta({
        count: parsedPCount,
        firstCycle: /^\d{4}-(0[1-9]|1[0-2])$/.test(pFirstCycle) ? pFirstCycle : currentYearMonth(),
        historicalPaidCount: parsedPHistPaid,
        persistedInstallments: editingPurchase?.installments,
        isStructuralChange: isStructuralEdit,
      }),
    [parsedPCount, pFirstCycle, parsedPHistPaid, editingPurchase, isStructuralEdit],
  );

  const parsedCustomAmounts = useMemo(
    () =>
      installmentInputs.map((raw) =>
        parseBrlToCentsString(raw, { allowNegative: false, allowZero: false }),
      ),
    [installmentInputs],
  );

  const customValidation = useMemo(() => {
    if (!parsedPTotal) {
      return {
        canSubmit: false,
        reason: "Informe um valor total positivo válido.",
        parsedStrings: [] as string[],
        needsHistoricalConfirm: false,
        needsClosedConfirm: false,
      };
    }

    if (!customizeInstallments) {
      const targetStrings =
        editingPurchase && !isStructuralEdit && parsedPTotal === editingPurchase.totalCents
          ? [...editingPurchase.installments].sort((a, b) => a.sequence - b.sequence).map((i) => i.amountCents)
          : splitInstallmentsCents(parsedPTotal, parsedPCount);

      const persistedOrdered = editingPurchase
        ? [...editingPurchase.installments].sort((a, b) => a.sequence - b.sequence)
        : [];
      const needsHistoricalConfirm = Boolean(
        editingPurchase &&
          (isStructuralEdit
            ? persistedOrdered.some((inst) => parseCentsBigInt(inst.historicalPaidCents) > 0n)
            : persistedOrdered.some(
                (inst, idx) =>
                  parseCentsBigInt(inst.historicalPaidCents) > 0n &&
                  targetStrings[idx] !== inst.amountCents,
              )),
      );
      if (needsHistoricalConfirm && !confirmHistoricalPaid) {
        return {
          canSubmit: false,
          reason: "Confirme a alteração das parcelas quitadas historicamente.",
          parsedStrings: targetStrings,
          needsHistoricalConfirm: true,
          needsClosedConfirm: false,
        };
      }
      const needsClosedConfirm = Boolean(
        editingPurchase &&
          (isStructuralEdit
            ? persistedOrdered.some((inst) => !inst.isHistoricalPaid && inst.isInvoiceClosed)
            : persistedOrdered.some(
                (inst, idx) =>
                  !inst.isHistoricalPaid &&
                  inst.isInvoiceClosed &&
                  !inst.hasCashPayments &&
                  !inst.invoiceHasCashPayments &&
                  targetStrings[idx] !== inst.amountCents,
              )),
      );
      if (needsClosedConfirm && !confirmClosedInvoice) {
        return {
          canSubmit: false,
          reason: "Confirme a alteração de parcela(s) em fatura já fechada.",
          parsedStrings: targetStrings,
          needsHistoricalConfirm,
          needsClosedConfirm: true,
        };
      }
      return {
        canSubmit: true,
        reason: null,
        parsedStrings: targetStrings,
        needsHistoricalConfirm,
        needsClosedConfirm,
      };
    }

    if (parsedCustomAmounts.length !== parsedPCount || parsedCustomAmounts.some((v) => v === null)) {
      return {
        canSubmit: false,
        reason: "Todas as parcelas devem possuir valor positivo válido em reais.",
        parsedStrings: [] as string[],
        needsHistoricalConfirm: false,
        needsClosedConfirm: false,
      };
    }
    const parsedStrings = parsedCustomAmounts as string[];
    const sum = parsedStrings.reduce((acc, v) => acc + parseCentsBigInt(v), 0n);
    if (sum !== parseCentsBigInt(parsedPTotal)) {
      return {
        canSubmit: false,
        reason: "A soma das parcelas diverge do valor total da compra. Ajuste os valores ou confirme o ajuste do total.",
        parsedStrings,
        needsHistoricalConfirm: false,
        needsClosedConfirm: false,
      };
    }
    const adjViolation = installmentRowsMeta.some(
      (meta, idx) =>
        parseCentsBigInt(meta.adjustedCents) > 0n &&
        parseCentsBigInt(parsedStrings[idx]!) < parseCentsBigInt(meta.adjustedCents),
    );
    if (adjViolation) {
      return {
        canSubmit: false,
        reason: "Há parcela com valor inferior ao estorno já registrado.",
        parsedStrings,
        needsHistoricalConfirm: false,
        needsClosedConfirm: false,
      };
    }
    const persistedOrdered = editingPurchase
      ? [...editingPurchase.installments].sort((a, b) => a.sequence - b.sequence)
      : [];
    const needsHistoricalConfirm = isStructuralEdit
      ? persistedOrdered.some((inst) => parseCentsBigInt(inst.historicalPaidCents) > 0n)
      : installmentRowsMeta.some(
          (meta, idx) =>
            meta.isHistoricalPaid &&
            meta.persistedAmountCents &&
            parsedStrings[idx] !== meta.persistedAmountCents,
        );
    if (needsHistoricalConfirm && !confirmHistoricalPaid) {
      return {
        canSubmit: false,
        reason: "Confirme a alteração das parcelas quitadas historicamente.",
        parsedStrings,
        needsHistoricalConfirm: true,
        needsClosedConfirm: false,
      };
    }
    const needsClosedConfirm = isStructuralEdit
      ? persistedOrdered.some((inst) => !inst.isHistoricalPaid && inst.isInvoiceClosed)
      : installmentRowsMeta.some(
          (meta, idx) =>
            !meta.isHistoricalPaid &&
            meta.isInvoiceClosed &&
            !meta.protectionReason &&
            meta.persistedAmountCents &&
            parsedStrings[idx] !== meta.persistedAmountCents,
        );
    if (needsClosedConfirm && !confirmClosedInvoice) {
      return {
        canSubmit: false,
        reason: "Confirme a alteração de parcela(s) em fatura já fechada.",
        parsedStrings,
        needsHistoricalConfirm,
        needsClosedConfirm: true,
      };
    }
    return {
      canSubmit: true,
      reason: null,
      parsedStrings,
      needsHistoricalConfirm,
      needsClosedConfirm,
    };
  }, [
    customizeInstallments,
    parsedPTotal,
    parsedCustomAmounts,
    parsedPCount,
    installmentRowsMeta,
    editingPurchase,
    isStructuralEdit,
    confirmHistoricalPaid,
    confirmClosedInvoice,
  ]);

  const handleToggleCustomize = (checked: boolean) => {
    setPurchaseFormError(null);
    if (checked) {
      if (editingPurchase && !isStructuralEdit && installmentInputs.length === parsedPCount) {
        setCustomizeInstallments(true);
        return;
      }
      if (parsedPTotal) {
        setInstallmentInputs(splitInstallmentsCents(parsedPTotal, parsedPCount).map(centsToInputValue));
      } else {
        setInstallmentInputs(Array.from({ length: parsedPCount }, () => ""));
      }
      setCustomizeInstallments(true);
    } else {
      if (editingPurchase?.hasCustomInstallments && !isStructuralEdit) {
        setPurchaseFormError(
          "Esta compra possui valores personalizados. Use 'Restaurar distribuição automática' para voltar ao rateio padrão.",
        );
        return;
      }
      setCustomizeInstallments(false);
    }
  };

  const handlePurchaseCountChange = (rawValue: string) => {
    setPCount(rawValue);
    const nextCount = Math.max(1, Math.min(120, Number.parseInt(rawValue, 10) || 1));
    if (customizeInstallments) {
      setInstallmentInputs((prev) => {
        if (prev.length === nextCount) return prev;
        if (prev.length > nextCount) return prev.slice(0, nextCount);
        const extra = Array.from({ length: nextCount - prev.length }, () => "0,01");
        return [...prev, ...extra];
      });
      setPinnedIndexes((prev) => new Set([...prev].filter((idx) => idx < nextCount)));
    }
  };

  const submitPurchase = (e: FormEvent) => {
    e.preventDefault();
    if (commandMutation.isPending) return;
    setPurchaseFormError(null);
    if (!parsedPTotal) {
      setPurchaseFormError("Informe um valor total positivo válido.");
      return;
    }
    if (!customValidation.canSubmit) {
      setPurchaseFormError(customValidation.reason ?? "Corrija os valores das parcelas antes de salvar.");
      return;
    }
    const card = cards.find((c) => c.id === pCardId);
    const cat = catMap.get(pCatId);

    if (!editingPurchase) {
      const installmentIds = Array.from({ length: parsedPCount }, () => newClientUuid());
      const invoiceCandidates = Array.from({ length: parsedPCount }, (_, idx) => ({
        cycle: shiftYearMonth(pFirstCycle, idx),
        id: newClientUuid(),
      }));
      commandMutation.mutate(
        {
          command: "creditPurchase.create",
          operationId: purchaseSubmitOpId,
          payload: {
            id: newClientUuid(),
            cardId: pCardId,
            categoryId: pCatId,
            description: pDesc.trim(),
            totalCents: parsedPTotal,
            date: pDate,
            installmentCount: parsedPCount,
            firstCycle: pFirstCycle,
            historicalPaidCount: parsedPHistPaid,
            promoteDetailToCategory: false,
            note: pNote.trim() || null,
            installmentIds,
            invoiceCandidates,
            ...(customizeInstallments ? { installmentAmountsCents: customValidation.parsedStrings } : {}),
          },
          revs: [
            ...(card ? [{ type: "credit_card", id: card.id, revision: card.revision }] : []),
            ...(cat ? [{ type: "category", id: cat.id, revision: cat.revision }] : []),
          ],
        },
        { onSuccess: () => setPurchaseModalOpen(false) },
      );
      return;
    }

    const persistedOrdered = [...editingPurchase.installments].sort((a, b) => a.sequence - b.sequence);
    const persistedAmounts = persistedOrdered.map((i) => i.amountCents);
    const totalChanged = parsedPTotal !== editingPurchase.totalCents;
    const amountsChanged =
      isStructuralEdit ||
      totalChanged ||
      (customizeInstallments &&
        customValidation.parsedStrings.some((amt, idx) => amt !== persistedAmounts[idx]));

    const shouldSendCustomAmounts =
      (customizeInstallments && amountsChanged) ||
      (editingPurchase.hasCustomInstallments && !customizeInstallments && (isStructuralEdit || totalChanged));

    const payload: Record<string, unknown> = {
      id: editingPurchase.id,
      cardId: pCardId,
      categoryId: pCatId,
      description: pDesc.trim(),
      totalCents: parsedPTotal,
      date: pDate,
      installmentCount: parsedPCount,
      firstCycle: pFirstCycle,
      historicalPaidCount: parsedPHistPaid,
      promoteDetailToCategory: false,
      note: pNote.trim() || null,
    };

    if (isStructuralEdit) {
      payload.installmentIds = Array.from({ length: parsedPCount }, () => newClientUuid());
      payload.invoiceCandidates = Array.from({ length: parsedPCount }, (_, idx) => ({
        cycle: shiftYearMonth(pFirstCycle, idx),
        id: newClientUuid(),
      }));
    }
    if (shouldSendCustomAmounts) {
      payload.installmentAmountsCents = customValidation.parsedStrings;
    }
    if (customValidation.needsHistoricalConfirm && confirmHistoricalPaid) {
      payload.confirmHistoricalPaidAdjustment = true;
    }
    if (customValidation.needsClosedConfirm && confirmClosedInvoice) {
      payload.confirmClosedInvoiceAdjustment = true;
    }

    const instRevs = isStructuralEdit
      ? persistedOrdered.map((inst) => ({
          type: "credit_installment",
          id: inst.id,
          revision: inst.revision,
        }))
      : amountsChanged
        ? persistedOrdered
            .filter((inst, idx) => customValidation.parsedStrings[idx] !== inst.amountCents)
            .map((inst) => ({
              type: "credit_installment",
              id: inst.id,
              revision: inst.revision,
            }))
        : [];

    commandMutation.mutate(
      {
        command: "creditPurchase.update",
        operationId: purchaseSubmitOpId,
        payload,
        revs: [
          { type: "credit_purchase", id: editingPurchase.id, revision: editingPurchase.revision },
          ...(card ? [{ type: "credit_card", id: card.id, revision: card.revision }] : []),
          ...(cat ? [{ type: "category", id: cat.id, revision: cat.revision }] : []),
          ...instRevs,
        ],
      },
      { onSuccess: () => setPurchaseModalOpen(false) },
    );
  };

  const submitPayInvoice = (e: FormEvent) => {
    e.preventDefault();
    if (commandMutation.isPending) return;
    if (!payInvoice) return;
    const cents = parseBrlToCentsString(payAmount, { allowNegative: false, allowZero: false });
    if (!cents) {
      setError(new Error("Valor de pagamento inválido."));
      return;
    }
    const acc = accMap.get(payAccountId);
    commandMutation.mutate(
      {
        command: "invoice.pay",
        payload: {
          paymentId: newClientUuid(),
          cashTransactionId: newClientUuid(),
          invoiceId: payInvoice.id,
          accountId: payAccountId,
          amountCents: cents,
          date: payDate,
          note: payNote.trim() || null,
        },
        revs: [
          { type: "invoice", id: payInvoice.id, revision: payInvoice.revision },
          ...(acc ? [{ type: "account", id: acc.id, revision: acc.revision }] : []),
        ],
      },
      { onSuccess: () => setPayInvoice(null) },
    );
  };

  const submitRefund = (e: FormEvent) => {
    e.preventDefault();
    if (commandMutation.isPending) return;
    if (!refundTarget) return;
    const cents = parseBrlToCentsString(refundAmount, { allowNegative: false, allowZero: false });
    if (!cents) {
      setError(new Error("Informe um valor positivo de estorno."));
      return;
    }
    commandMutation.mutate(
      {
        command: "creditAdjustment.create",
        payload: {
          id: newClientUuid(),
          purchaseId: refundTarget.item.purchaseId,
          invoiceId: refundTarget.invoice.id,
          amountCents: cents,
          date: refundDate,
          reason: refundReason.trim(),
        },
        revs: [
          { type: "invoice", id: refundTarget.invoice.id, revision: refundTarget.invoice.revision },
          { type: "credit_purchase", id: refundTarget.item.purchaseId, revision: refundTarget.item.purchaseRevision },
        ],
      },
      { onSuccess: () => setRefundTarget(null) },
    );
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Cartões de Crédito e Faturas"
        subtitle="Compras parceladas com divisão exata em centavos, pagamento parcial/total e estornos V1"
        actions={
          <>
            <button
              type="button"
              onClick={openNewPurchase}
              disabled={activeCards.length === 0 || expenseCats.length === 0}
              className={btnSecondary}
            >
              <ShoppingBag className="h-4 w-4" aria-hidden="true" />
              Nova compra no cartão
            </button>
            <button type="button" onClick={openNewCard} disabled={bankAccounts.length === 0} className={btnPrimary}>
              <Plus className="h-4 w-4" aria-hidden="true" />
              Novo cartão
            </button>
          </>
        }
      />

      {bankAccounts.length === 0 && (
        <p className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-900 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
          Cartões de crédito precisam estar vinculados a uma conta do tipo <strong>Conta bancária</strong> ativa.
        </p>
      )}

      <ErrorBanner
        error={error ?? cardsQuery.error ?? invoicesQuery.error}
        onDismiss={() => setError(null)}
        onReload={() => invalidateAllFinancialQueries(queryClient)}
      />
      <SuccessBanner message={success} onDismiss={() => setSuccess(null)} />

      {/* Cards list */}
      {cards.length === 0 ? (
        <EmptyState
          title="Nenhum cartão cadastrado"
          description="Cadastre seus cartões vinculados a uma conta bancária para controlar faturas e parcelas."
        />
      ) : (
        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
          {cards.map((card) => (
            <article
              key={card.id}
              className={`rounded-2xl border bg-white p-5 shadow-sm transition dark:bg-slate-900 ${
                selectedCardId === card.id
                  ? "border-brand-600 ring-2 ring-brand-500/20"
                  : "border-slate-200 dark:border-slate-800"
              }`}
            >
              <div className="flex items-start justify-between">
                <div className="flex items-center gap-2.5">
                  <div
                    className="flex h-9 w-9 items-center justify-center rounded-xl text-white"
                    style={{ backgroundColor: colorHexToCss(card.colorHex) }}
                  >
                    <CreditCard className="h-4 w-4" />
                  </div>
                  <div>
                    <h3 className="font-semibold text-slate-900 dark:text-slate-100">{card.name}</h3>
                    <p className="text-xs text-slate-500">
                      Fecha dia {card.closingDay} · Vence dia {card.dueDay}
                    </p>
                  </div>
                </div>
                {card.archived && <Badge>Arquivado</Badge>}
              </div>

              <div className="mt-4 grid grid-cols-2 gap-2 rounded-xl bg-slate-50 p-3 text-xs dark:bg-slate-800/60">
                <div>
                  <p className="text-slate-500">Dívida em aberto</p>
                  <p className="font-bold tabular-nums text-rose-600 dark:text-rose-400">
                    {formatCentsBrl(card.openDebtCents, hideValues)}
                  </p>
                </div>
                <div>
                  <p className="text-slate-500">Limite disponível</p>
                  <p className="font-bold tabular-nums">
                    {card.estimatedAvailableLimitCents
                      ? formatCentsBrl(card.estimatedAvailableLimitCents, hideValues)
                      : "Sem limite"}
                  </p>
                </div>
              </div>

              <div className="mt-4 flex flex-wrap gap-1.5">
                <button
                  type="button"
                  onClick={() => setSelectedCardId(selectedCardId === card.id ? "" : card.id)}
                  className={btnSecondary}
                >
                  {selectedCardId === card.id ? "Mostrar todos" : "Filtrar faturas"}
                </button>
                <button type="button" onClick={() => openEditCard(card)} className={btnSecondary} aria-label={`Editar ${card.name}`}>
                  <Edit2 className="h-3.5 w-3.5" />
                </button>
                <button
                  type="button"
                  onClick={() =>
                    commandMutation.mutate({
                      command: "creditCard.setArchived",
                      payload: { id: card.id, archived: !card.archived },
                      revs: [{ type: "credit_card", id: card.id, revision: card.revision }],
                    })
                  }
                  className={btnSecondary}
                  aria-label={card.archived ? `Reativar ${card.name}` : `Arquivar ${card.name}`}
                >
                  {card.archived ? <RotateCcw className="h-3.5 w-3.5" /> : <Archive className="h-3.5 w-3.5" />}
                </button>
              </div>
            </article>
          ))}
        </div>
      )}

      {/* Invoices section */}
      <section className="space-y-4">
        <h2 className="text-lg font-semibold text-slate-900 dark:text-slate-100">
          Faturas {selectedCardId ? `— ${cards.find((c) => c.id === selectedCardId)?.name ?? ""}` : "(todos os cartões)"}
        </h2>

        {invoices.length === 0 ? (
          <EmptyState
            title="Nenhuma fatura gerada"
            description="As faturas são criadas automaticamente ao lançar compras no cartão de crédito."
          />
        ) : (
          <div className="space-y-4">
            {invoices.map((inv) => {
              const badge = STATUS_BADGE[inv.status];
              const hasOpenBalance = parseCentsBigInt(inv.remainingCents) > 0n;
              return (
                <div
                  key={inv.id}
                  className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900"
                >
                  <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3 dark:border-slate-800">
                    <div>
                      <div className="flex items-center gap-2">
                        <h3 className="font-semibold text-slate-900 dark:text-slate-100">
                          {inv.cardName} · {formatYearMonthPt(inv.cycle)}
                        </h3>
                        <Badge tone={badge.tone}>{badge.label}</Badge>
                      </div>
                      <p className="text-xs text-slate-500">
                        Fechamento {formatDateBr(inv.closingDate)} · Vencimento {formatDateBr(inv.dueDate)}
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-3">
                      <div className="text-right text-xs">
                        <p className="text-slate-500">
                          Líquido: <strong className="tabular-nums">{formatCentsBrl(inv.netTotalCents, hideValues)}</strong> · Pago:{" "}
                          <strong className="tabular-nums">{formatCentsBrl(inv.totalPaidCents, hideValues)}</strong>
                        </p>
                        <p className="text-sm font-bold tabular-nums text-rose-600 dark:text-rose-400">
                          Em aberto: {formatCentsBrl(inv.remainingCents, hideValues)}
                        </p>
                      </div>
                      {hasOpenBalance && (
                        <button
                          type="button"
                          onClick={() => {
                            setPayInvoice(inv);
                            const linkedCard = cards.find((c) => c.id === inv.cardId);
                            setPayAccountId(linkedCard?.accountId ?? activeAccounts[0]?.id ?? "");
                            setPayAmount(centsToInputValue(inv.remainingCents));
                            setPayDate(todayIsoLocal());
                            setPayNote("");
                          }}
                          className={btnPrimary}
                        >
                          <DollarSign className="h-4 w-4" /> Pagar fatura
                        </button>
                      )}
                    </div>
                  </div>

                  {/* Items */}
                  {inv.items.length > 0 && (
                    <div className="mt-3 overflow-x-auto">
                      <table className="w-full text-left text-xs">
                        <thead className="text-slate-500">
                          <tr>
                            <th className="py-1.5">Compra</th>
                            <th className="py-1.5">Parcela</th>
                            <th className="py-1.5 text-right">Bruto</th>
                            <th className="py-1.5 text-right">Estorno</th>
                            <th className="py-1.5 text-right">Em aberto</th>
                            <th className="py-1.5 text-right">Ações</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                          {inv.items.map((it) => (
                            <tr key={it.installmentId}>
                              <td className="py-2 font-medium text-slate-900 dark:text-slate-100">
                                <div className="flex flex-wrap items-center gap-1.5">
                                  <span>{it.description}</span>
                                  <span className="text-slate-400">
                                    ({catMap.get(it.categoryId)?.name ?? "Cat."})
                                  </span>
                                  {it.isAnticipated && (
                                    <Badge tone="info">
                                      Antecipada
                                      {it.originalInvoiceCycle
                                        ? ` de ${formatYearMonthPt(it.originalInvoiceCycle)}`
                                        : ""}
                                    </Badge>
                                  )}
                                </div>
                              </td>
                              <td className="py-2">{it.sequence}/{it.installmentCount}</td>
                              <td className="py-2 text-right tabular-nums">{formatCentsBrl(it.amountCents, hideValues)}</td>
                              <td className="py-2 text-right tabular-nums text-sky-600 dark:text-sky-400">
                                {parseCentsBigInt(it.adjustedCents) > 0n ? (
                                  <div>
                                    <span>-{formatCentsBrl(it.adjustedCents, hideValues)}</span>
                                    {parseCentsBigInt(it.anticipationDiscountCents) > 0n && (
                                      <span className="block text-[10px] text-emerald-600 dark:text-emerald-400">
                                        Desc. antecipação
                                      </span>
                                    )}
                                  </div>
                                ) : (
                                  "—"
                                )}
                              </td>
                              <td className="py-2 text-right font-semibold tabular-nums">
                                {formatCentsBrl(it.remainingCents, hideValues)}
                              </td>
                              <td className="py-2 text-right">
                                <div className="inline-flex gap-1">
                                  {purchaseMap.get(it.purchaseId) && (
                                    <button
                                      type="button"
                                      onClick={() => openEditPurchase(purchaseMap.get(it.purchaseId)!)}
                                      className="rounded-lg border border-slate-200 px-2 py-1 text-[11px] font-medium hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
                                      aria-label={`Editar compra ${it.description}`}
                                    >
                                      Editar
                                    </button>
                                  )}
                                  {parseCentsBigInt(it.remainingCents) > 0n && parseCentsBigInt(inv.remainingCents) > 0n && (
                                    <button
                                      type="button"
                                      onClick={() => {
                                        setRefundTarget({ invoice: inv, item: it });
                                        setRefundAmount(centsToInputValue(it.remainingCents));
                                        setRefundDate(todayIsoLocal());
                                        setRefundReason("Estorno de compra");
                                      }}
                                      className="rounded-lg border border-slate-200 px-2 py-1 text-[11px] font-medium hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
                                    >
                                      Estornar
                                    </button>
                                  )}
                                  <button
                                    type="button"
                                    onClick={() =>
                                      commandMutation.mutate({
                                        command: "creditPurchase.delete",
                                        payload: { id: it.purchaseId },
                                        revs: [{ type: "credit_purchase", id: it.purchaseId, revision: it.purchaseRevision }],
                                      })
                                    }
                                    className="rounded-lg p-1 text-rose-600 hover:bg-rose-50 dark:hover:bg-rose-950/50"
                                    aria-label={`Excluir compra ${it.description}`}
                                  >
                                    <Trash2 className="h-3.5 w-3.5" />
                                  </button>
                                </div>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}

                  {/* Payments */}
                  {inv.payments.length > 0 && (
                    <div className="mt-3 border-t border-slate-100 pt-3 dark:border-slate-800">
                      <p className="mb-1.5 text-xs font-semibold text-slate-500">Pagamentos registrados</p>
                      <ul className="space-y-1 text-xs">
                        {inv.payments.map((p) => (
                          <li key={p.id} className="flex items-center justify-between rounded-lg bg-slate-50 px-3 py-1.5 dark:bg-slate-800/50">
                            <span>
                              {formatDateBr(p.date)} · {accMap.get(p.accountId)?.name ?? "Conta"}
                              {p.note ? ` · ${p.note}` : ""}
                            </span>
                            <div className="flex items-center gap-2">
                              <span className="font-semibold tabular-nums text-emerald-600 dark:text-emerald-400">
                                {formatCentsBrl(p.amountCents, hideValues)}
                              </span>
                              <button
                                type="button"
                                onClick={() =>
                                  commandMutation.mutate({
                                    command: "invoicePayment.delete",
                                    payload: { paymentId: p.id },
                                    revs: [{ type: "invoice_payment", id: p.id, revision: p.revision }],
                                  })
                                }
                                className="text-rose-600 hover:underline"
                                aria-label="Estornar pagamento da fatura"
                              >
                                Excluir
                              </button>
                            </div>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* Credit Purchases section */}
      {purchases.length > 0 && (
        <section className="space-y-3">
          <h2 className="text-lg font-semibold text-slate-900 dark:text-slate-100">
            Compras no cartão ({purchases.length})
          </h2>
          <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <table className="w-full min-w-[640px] text-left text-xs">
              <thead className="border-b border-slate-100 bg-slate-50 text-slate-500 dark:border-slate-800 dark:bg-slate-800/50">
                <tr>
                  <th className="px-4 py-2.5">Compra</th>
                  <th className="px-4 py-2.5">Cartão</th>
                  <th className="px-4 py-2.5">Data</th>
                  <th className="px-4 py-2.5">Parcelamento</th>
                  <th className="px-4 py-2.5 text-right">Total</th>
                  <th className="px-4 py-2.5 text-right">Em aberto</th>
                  <th className="px-4 py-2.5 text-right">Ações</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {purchases.map((p) => (
                  <tr key={p.id}>
                    <td className="px-4 py-2.5">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-semibold text-slate-900 dark:text-slate-100">{p.description}</span>
                        {p.hasCustomInstallments && <Badge tone="info">Parcelas personalizadas</Badge>}
                        {p.hasActiveAnticipations && <Badge tone="info">Parcelas antecipadas</Badge>}
                        {p.hasCashPayments && <Badge tone="success">Com pagamento</Badge>}
                      </div>
                      <span className="text-[11px] text-slate-500">
                        {catMap.get(p.categoryId)?.name ?? "Categoria"}
                        {parseCentsBigInt(p.anticipationDiscountCents) > 0n && (
                          <> · Desc. antecipação: {formatCentsBrl(p.anticipationDiscountCents, hideValues)}</>
                        )}
                      </span>
                    </td>
                    <td className="px-4 py-2.5">{cardMap.get(p.cardId)?.name ?? "Cartão"}</td>
                    <td className="px-4 py-2.5 tabular-nums">{formatDateBr(p.date)}</td>
                    <td className="px-4 py-2.5 tabular-nums">
                      {p.installmentCount}x · {formatYearMonthPt(p.firstCycle)}
                    </td>
                    <td className="px-4 py-2.5 text-right font-semibold tabular-nums">
                      {formatCentsBrl(p.totalCents, hideValues)}
                    </td>
                    <td className="px-4 py-2.5 text-right tabular-nums text-rose-600 dark:text-rose-400">
                      {formatCentsBrl(p.remainingCents, hideValues)}
                    </td>
                    <td className="px-4 py-2.5 text-right">
                      <div className="inline-flex flex-wrap items-center justify-end gap-1.5">
                        {isPurchaseEligibleToAnticipate(p) && (
                          <button
                            type="button"
                            onClick={() => setAnticipationModal({ purchaseId: p.id, tab: "anticipate" })}
                            className="rounded-lg border border-brand-200 bg-brand-50 px-2.5 py-1 font-medium text-brand-700 hover:bg-brand-100 dark:border-brand-800 dark:bg-brand-950/40 dark:text-brand-300 dark:hover:bg-brand-900/40"
                            aria-label={`Antecipar parcelas de ${p.description}`}
                          >
                            <FastForward className="inline h-3 w-3 mr-1" aria-hidden="true" />
                            Antecipar parcelas
                          </button>
                        )}
                        {(p.anticipations?.length ?? 0) > 0 && (
                          <button
                            type="button"
                            onClick={() => setAnticipationModal({ purchaseId: p.id, tab: "history" })}
                            className="rounded-lg border border-slate-200 px-2.5 py-1 font-medium hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
                            aria-label={`Histórico de antecipações de ${p.description}`}
                          >
                            <History className="inline h-3 w-3 mr-1" aria-hidden="true" />
                            Antecipações ({p.anticipations?.length ?? 0})
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => openEditPurchase(p)}
                          className="rounded-lg border border-slate-200 px-2.5 py-1 font-medium hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
                          aria-label={`Editar compra ${p.description}`}
                        >
                          <Edit2 className="inline h-3 w-3 mr-1" aria-hidden="true" />
                          Editar
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            commandMutation.mutate({
                              command: "creditPurchase.delete",
                              payload: { id: p.id },
                              revs: [{ type: "credit_purchase", id: p.id, revision: p.revision }],
                            })
                          }
                          className="rounded-lg p-1 text-rose-600 hover:bg-rose-50 dark:hover:bg-rose-950/50"
                          aria-label={`Excluir compra ${p.description}`}
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* Card Modal */}
      <Modal open={cardModalOpen} title={editingCard ? "Editar cartão" : "Novo cartão de crédito"} onClose={() => setCardModalOpen(false)}>
        <form onSubmit={submitCard} className="space-y-4">
          <div>
            <label htmlFor="cc-name" className={labelCls}>Nome do cartão</label>
            <input id="cc-name" required value={cardName} onChange={(e) => setCardName(e.target.value)} className={inputCls} placeholder="Ex.: Nubank Platinum" />
          </div>
          <div>
            <label htmlFor="cc-acc" className={labelCls}>Conta bancária vinculada</label>
            <select id="cc-acc" required value={cardAccountId} onChange={(e) => setCardAccountId(e.target.value)} className={inputCls}>
              {bankAccounts.map((a) => (
                <option key={a.id} value={a.id}>{a.name}</option>
              ))}
            </select>
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            <div>
              <label htmlFor="cc-limit" className={labelCls}>Limite (R$)</label>
              <input id="cc-limit" value={cardLimit} onChange={(e) => setCardLimit(e.target.value)} className={inputCls} placeholder="Opcional" />
            </div>
            <div>
              <label htmlFor="cc-close" className={labelCls}>Dia fechamento</label>
              <input id="cc-close" type="number" min={1} max={31} required value={cardClosingDay} onChange={(e) => setCardClosingDay(e.target.value)} className={inputCls} />
            </div>
            <div>
              <label htmlFor="cc-due" className={labelCls}>Dia vencimento</label>
              <input id="cc-due" type="number" min={1} max={31} required value={cardDueDay} onChange={(e) => setCardDueDay(e.target.value)} className={inputCls} />
            </div>
          </div>
          <div>
            <span className={labelCls}>Cor</span>
            <ColorPicker value={cardColor} onChange={setCardColor} />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setCardModalOpen(false)} className={btnSecondary}>Cancelar</button>
            <button type="submit" disabled={commandMutation.isPending} className={btnPrimary}>Salvar cartão</button>
          </div>
        </form>
      </Modal>

      {/* Purchase Modal */}
      <Modal
        open={purchaseModalOpen}
        title={editingPurchase ? "Editar compra no cartão de crédito" : "Nova compra no cartão de crédito"}
        onClose={() => setPurchaseModalOpen(false)}
        wide
      >
        <form onSubmit={submitPurchase} className="space-y-4">
          {purchaseHasLockedInvoices && (
            <p className="rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-200">
              {editingPurchase?.hasActiveAnticipations
                ? "Esta compra possui antecipação de parcelas ativa. Alterações estruturais e valores das parcelas antecipadas ficam bloqueados até a reversão da antecipação."
                : "Esta compra possui pagamentos de fatura vinculados em uma ou mais faturas. Cartão, quantidade de parcelas, 1ª fatura e parcelas históricas não podem ser alterados; apenas parcelas em faturas sem pagamento podem ser ajustadas."}
            </p>
          )}
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="cp-card" className={labelCls}>Cartão</label>
              <select
                id="cp-card"
                required
                disabled={purchaseHasLockedInvoices}
                value={pCardId}
                onChange={(e) => setPCardId(e.target.value)}
                className={inputCls}
              >
                {cards
                  .filter((c) => !c.archived || c.id === pCardId)
                  .map((c) => (
                    <option key={c.id} value={c.id}>{c.name}</option>
                  ))}
              </select>
            </div>
            <div>
              <label htmlFor="cp-cat" className={labelCls}>Categoria de despesa</label>
              <select id="cp-cat" required value={pCatId} onChange={(e) => setPCatId(e.target.value)} className={inputCls}>
                {expenseCats.map((c) => (
                  <option key={c.id} value={c.id}>{c.name}</option>
                ))}
              </select>
            </div>
          </div>
          <div>
            <label htmlFor="cp-desc" className={labelCls}>Descrição</label>
            <input id="cp-desc" required value={pDesc} onChange={(e) => setPDesc(e.target.value)} className={inputCls} placeholder="Ex.: Monitor 4K" />
          </div>
          <div className="grid gap-3 sm:grid-cols-4">
            <div>
              <label htmlFor="cp-total" className={labelCls}>Total (R$)</label>
              <input id="cp-total" required value={pTotal} onChange={(e) => setPTotal(e.target.value)} className={inputCls} placeholder="200,01" />
            </div>
            <div>
              <label htmlFor="cp-date" className={labelCls}>Data compra</label>
              <input id="cp-date" type="date" required value={pDate} onChange={(e) => setPDate(e.target.value)} className={inputCls} />
            </div>
            <div>
              <label htmlFor="cp-count" className={labelCls}>Parcelas</label>
              <input
                id="cp-count"
                type="number"
                min={1}
                max={120}
                required
                disabled={purchaseHasLockedInvoices}
                value={pCount}
                onChange={(e) => handlePurchaseCountChange(e.target.value)}
                className={inputCls}
              />
            </div>
            <div>
              <label htmlFor="cp-cycle" className={labelCls}>1ª fatura (YYYY-MM)</label>
              <input
                id="cp-cycle"
                required
                disabled={purchaseHasLockedInvoices}
                pattern="\d{4}-(0[1-9]|1[0-2])"
                value={pFirstCycle}
                onChange={(e) => setPFirstCycle(e.target.value)}
                className={inputCls}
              />
            </div>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="cp-hist" className={labelCls}>Parcelas já pagas historicamente</label>
              <input
                id="cp-hist"
                type="number"
                min={0}
                max={parsedPCount}
                disabled={purchaseHasLockedInvoices}
                value={pHistPaid}
                onChange={(e) => setPHistPaid(e.target.value)}
                className={inputCls}
              />
            </div>
            <div>
              <label htmlFor="cp-note" className={labelCls}>Observação</label>
              <input id="cp-note" value={pNote} onChange={(e) => setPNote(e.target.value)} className={inputCls} />
            </div>
          </div>

          <div className="flex items-center justify-between rounded-xl border border-slate-200 px-3 py-2 text-xs dark:border-slate-700">
            <label className="flex cursor-pointer items-center gap-2 font-semibold text-slate-800 dark:text-slate-100">
              <input
                type="checkbox"
                checked={customizeInstallments}
                onChange={(e) => handleToggleCustomize(e.target.checked)}
              />
              Personalizar valores das parcelas
            </label>
            <span className="text-slate-500">
              {customizeInstallments ? "Edição manual ativa" : "Rateio automático padrão"}
            </span>
          </div>

          {customizeInstallments ? (
            <InstallmentCustomizationPanel
              key={editingPurchase?.id ?? "new"}
              totalCents={parsedPTotal}
              count={parsedPCount}
              rowsMeta={installmentRowsMeta}
              installmentInputs={installmentInputs}
              onChangeInstallmentInputs={setInstallmentInputs}
              pinnedIndexes={pinnedIndexes}
              onChangePinnedIndexes={setPinnedIndexes}
              onAdjustTotalToSum={(newTotalCents) => setPTotal(centsToInputValue(newTotalCents))}
              confirmHistoricalPaid={confirmHistoricalPaid}
              onChangeConfirmHistoricalPaid={setConfirmHistoricalPaid}
              confirmClosedInvoice={confirmClosedInvoice}
              onChangeConfirmClosedInvoice={setConfirmClosedInvoice}
              hideValues={hideValues}
            />
          ) : (
            <div className="space-y-3">
              {(editingPurchase && !isStructuralEdit && parsedPTotal === editingPurchase.totalCents
                ? editingPurchase.installments.map((i) => ({
                    cycle: i.invoiceCycle,
                    amount: i.amountCents,
                    seq: i.sequence,
                  }))
                : installmentPreview.map((amt, idx) => ({
                    cycle: shiftYearMonth(pFirstCycle, idx),
                    amount: amt,
                    seq: idx + 1,
                  }))
              ).length > 0 && (
                <div className="rounded-xl bg-slate-50 p-3 text-xs dark:bg-slate-800/60">
                  <p className="mb-1.5 font-semibold">
                    {editingPurchase && !isStructuralEdit && parsedPTotal === editingPurchase.totalCents
                      ? "Parcelas persistidas:"
                      : "Prévia determinística de parcelas (centavos exatos):"}
                  </p>
                  <div className="flex flex-wrap gap-2">
                    {(editingPurchase && !isStructuralEdit && parsedPTotal === editingPurchase.totalCents
                      ? editingPurchase.installments.map((i) => ({
                          cycle: i.invoiceCycle,
                          amount: i.amountCents,
                          seq: i.sequence,
                        }))
                      : installmentPreview.map((amt, idx) => ({
                          cycle: shiftYearMonth(pFirstCycle, idx),
                          amount: amt,
                          seq: idx + 1,
                        }))
                    ).map((item) => (
                      <span key={item.seq} className="rounded-lg bg-white px-2 py-1 tabular-nums shadow-xs dark:bg-slate-900">
                        {item.seq}x ({item.cycle}): {formatCentsBrl(item.amount, hideValues)}
                      </span>
                    ))}
                  </div>
                </div>
              )}

              {customValidation.needsHistoricalConfirm && (
                <label className="flex items-center gap-2 rounded-xl border border-amber-300 bg-amber-50 p-3 text-xs font-medium text-amber-950 dark:border-amber-800 dark:bg-amber-950/50 dark:text-amber-100">
                  <input
                    type="checkbox"
                    checked={confirmHistoricalPaid}
                    onChange={(e) => setConfirmHistoricalPaid(e.target.checked)}
                  />
                  Confirmo a alteração de compra com parcelas historicamente pagas
                </label>
              )}

              {customValidation.needsClosedConfirm && (
                <label className="flex items-center gap-2 rounded-xl border border-amber-300 bg-amber-50 p-3 text-xs font-medium text-amber-950 dark:border-amber-800 dark:bg-amber-950/50 dark:text-amber-100">
                  <input
                    type="checkbox"
                    checked={confirmClosedInvoice}
                    onChange={(e) => setConfirmClosedInvoice(e.target.checked)}
                  />
                  Confirmo a alteração de parcela(s) em fatura já fechada
                </label>
              )}
            </div>
          )}

          {(purchaseFormError || (!customValidation.canSubmit && (customizeInstallments || Boolean(editingPurchase)) && customValidation.reason)) && (
            <p role="alert" className="rounded-xl border border-rose-300 bg-rose-50 px-3 py-2 text-xs text-rose-800 dark:border-rose-800 dark:bg-rose-950/40 dark:text-rose-200">
              {purchaseFormError ?? customValidation.reason}
            </p>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setPurchaseModalOpen(false)} className={btnSecondary}>Cancelar</button>
            <button
              type="submit"
              disabled={commandMutation.isPending || !customValidation.canSubmit}
              className={btnPrimary}
            >
              {editingPurchase ? "Salvar alterações" : "Registrar compra"}
            </button>
          </div>
        </form>
      </Modal>

      {/* Pay Invoice Modal */}
      <Modal
        open={Boolean(payInvoice)}
        title={`Pagar fatura — ${payInvoice ? `${payInvoice.cardName} (${formatYearMonthPt(payInvoice.cycle)})` : ""}`}
        onClose={() => setPayInvoice(null)}
      >
        <form onSubmit={submitPayInvoice} className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="pi-acc" className={labelCls}>Conta pagadora</label>
              <select id="pi-acc" required value={payAccountId} onChange={(e) => setPayAccountId(e.target.value)} className={inputCls}>
                {activeAccounts.map((a) => (
                  <option key={a.id} value={a.id}>{a.name}</option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="pi-val" className={labelCls}>Valor do pagamento (R$)</label>
              <input id="pi-val" required value={payAmount} onChange={(e) => setPayAmount(e.target.value)} className={inputCls} />
            </div>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="pi-date" className={labelCls}>Data</label>
              <input id="pi-date" type="date" required value={payDate} onChange={(e) => setPayDate(e.target.value)} className={inputCls} />
            </div>
            <div>
              <label htmlFor="pi-note" className={labelCls}>Observação</label>
              <input id="pi-note" value={payNote} onChange={(e) => setPayNote(e.target.value)} className={inputCls} />
            </div>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setPayInvoice(null)} className={btnSecondary}>Cancelar</button>
            <button type="submit" disabled={commandMutation.isPending} className={btnPrimary}>Confirmar pagamento</button>
          </div>
        </form>
      </Modal>

      {/* Refund Modal */}
      <Modal
        open={Boolean(refundTarget)}
        title={`Estorno na fatura — ${refundTarget?.item.description ?? ""}`}
        onClose={() => setRefundTarget(null)}
      >
        <form onSubmit={submitRefund} className="space-y-4">
          <p className="text-xs text-slate-600 dark:text-slate-400">
            Regra V1: o estorno é limitado ao saldo ainda em aberto nesta fatura/parcela (máximo atual:{" "}
            <strong>{formatCentsBrl(refundTarget?.item.remainingCents, hideValues)}</strong>).
          </p>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="rf-val" className={labelCls}>Valor do estorno (R$)</label>
              <input id="rf-val" required value={refundAmount} onChange={(e) => setRefundAmount(e.target.value)} className={inputCls} />
            </div>
            <div>
              <label htmlFor="rf-date" className={labelCls}>Data</label>
              <input id="rf-date" type="date" required value={refundDate} onChange={(e) => setRefundDate(e.target.value)} className={inputCls} />
            </div>
          </div>
          <div>
            <label htmlFor="rf-reason" className={labelCls}>Motivo do estorno</label>
            <input id="rf-reason" required value={refundReason} onChange={(e) => setRefundReason(e.target.value)} className={inputCls} />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setRefundTarget(null)} className={btnSecondary}>Cancelar</button>
            <button type="submit" disabled={commandMutation.isPending} className={btnPrimary}>Registrar estorno</button>
          </div>
        </form>
      </Modal>

      {/* Credit Installment Anticipation & History Modal */}
      {(() => {
        const antPurchase = anticipationModal ? purchaseMap.get(anticipationModal.purchaseId) ?? null : null;
        const antCard = antPurchase ? cardMap.get(antPurchase.cardId) ?? null : null;
        const antCardInvoices = antPurchase ? invoices.filter((inv) => inv.cardId === antPurchase.cardId) : [];
        return (
          <CreditAnticipationModal
            open={Boolean(anticipationModal && antPurchase)}
            purchase={antPurchase}
            card={antCard}
            cardInvoices={antCardInvoices}
            initialTab={anticipationModal?.tab ?? "anticipate"}
            hideValues={hideValues}
            isPending={commandMutation.isPending}
            getChannelEntry={antCommandRegistry.getEntry}
            onSubmitFrozen={antCommandRegistry.submitNew}
            onVerifyOrRetry={antCommandRegistry.verifyOrRetry}
            onDismissChannel={antCommandRegistry.dismissFeedback}
            onClose={() => setAnticipationModal(null)}
          />
        );
      })()}
    </div>
  );
}
