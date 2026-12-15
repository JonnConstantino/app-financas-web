import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { UiPreferencesProvider } from "../components/UiPreferencesContext";
import { CreditCardsPage } from "../features/cards/CreditCardsPage";
import { LoansPage } from "../features/loans/LoansPage";

function wrap(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <UiPreferencesProvider>
        <MemoryRouter>{ui}</MemoryRouter>
      </UiPreferencesProvider>
    </QueryClientProvider>,
  );
}

function mockJson(data: unknown, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("Antecipação de parcelas — Cartões e Empréstimos (UI)", () => {
  const baseAccount = {
    id: "acc-1",
    revision: "1",
    name: "Nubank",
    type: "BANK",
    openingBalanceCents: "500000",
    openingDate: "2026-01-01",
    colorHex: 0xff0d6e5b,
    iconName: "account_balance",
    archived: false,
    currentBalanceCents: "500000",
    reservedCents: "0",
    freeBalanceCents: "500000",
    hasNegativeFreeBalanceWarning: false,
  };
  const baseCategory = {
    id: "cat-1",
    revision: "1",
    type: "EXPENSE",
    name: "Eletrônicos",
    colorHex: 0xffea580c,
    iconName: "shopping_bag",
    archived: false,
  };
  const baseCard = {
    id: "card-1",
    revision: "1",
    accountId: "acc-1",
    name: "Cartão Ouro",
    limitCents: "300000",
    closingDay: 15,
    dueDay: 25,
    colorHex: 0xff7c3aed,
    archived: false,
    openDebtCents: "120000",
    estimatedAvailableLimitCents: "180000",
  };

  const cycles = ["2027-01", "2027-02", "2027-03", "2027-04", "2027-05", "2027-06"];
  const mandatoryPurchase = {
    id: "pur-1200",
    revision: "1",
    cardId: "card-1",
    categoryId: "cat-1",
    description: "TV 4K",
    detail: null,
    totalCents: "120000",
    date: "2026-12-01",
    time: null,
    installmentCount: 6,
    firstCycle: "2027-01",
    historicalPaidCount: 0,
    note: null,
    refundCents: "0",
    anticipationDiscountCents: "0",
    adjustmentCents: "0",
    netTotalCents: "120000",
    paidCents: "0",
    remainingCents: "120000",
    paidInstallmentCount: 0,
    hasCashPayments: false,
    hasCustomInstallments: false,
    hasActiveAnticipations: false,
    anticipations: [
      {
        id: "ant-hist-1",
        revision: "1",
        purchaseId: "pur-1200",
        cardId: "card-1",
        targetInvoiceId: "inv-1",
        targetCycle: "2027-01",
        date: "2026-12-10",
        nominalTotalCents: "40000",
        discountCents: "2000",
        netTotalCents: "38000",
        note: "Antecipação anterior",
        status: "ACTIVE" as const,
        reversedAt: null,
        reversalReason: null,
        createdAt: "2026-12-10T12:00:00Z",
        canReverse: true,
        reverseBlockedReason: null,
        items: [
          {
            id: "ait-1",
            installmentId: "inst-5",
            sequence: 5,
            fromInvoiceId: "inv-5",
            fromCycle: "2027-05",
            toInvoiceId: "inv-1",
            toCycle: "2027-01",
            nominalAmountCents: "20000",
            discountAllocatedCents: "1000",
            netAmountCents: "19000",
          },
        ],
      },
    ],
    installments: cycles.map((cycle, idx) => ({
      id: `inst-${idx + 1}`,
      revision: "1",
      sequence: idx + 1,
      invoiceId: `inv-${idx + 1}`,
      invoiceCycle: cycle,
      closingDate: `${cycle}-15`,
      dueDate: `${cycle}-25`,
      invoiceStatus: "OPEN" as const,
      isInvoiceClosed: false,
      amountCents: "20000",
      historicalPaidCents: "0",
      isHistoricalPaid: false,
      refundCents: "0",
      anticipationDiscountCents: "0",
      adjustedCents: "0",
      netAmountCents: "20000",
      allocatedPaidCents: "0",
      totalPaidCents: "0",
      remainingCents: "20000",
      hasCashPayments: false,
      hasAdjustments: false,
      invoiceHasCashPayments: false,
      isAnticipated: false,
      activeAnticipationId: null,
      originalInvoiceCycle: null,
      anticipatedToCycle: null,
      canAnticipate: true,
      anticipationIneligibleReason: null,
    })),
  };

  const mandatoryInvoices = cycles.map((cycle, idx) => ({
    id: `inv-${idx + 1}`,
    revision: "1",
    cardId: "card-1",
    cardName: "Cartão Ouro",
    cycle,
    closingDate: `${cycle}-15`,
    dueDate: `${cycle}-25`,
    grossCents: "20000",
    refundCents: "0",
    anticipationDiscountCents: "0",
    adjustmentCents: "0",
    netTotalCents: "20000",
    historicalPaidCents: "0",
    cashPaidCents: "0",
    totalPaidCents: "0",
    remainingCents: "20000",
    status: "OPEN" as const,
    hasPartialPayment: false,
    items: [],
    payments: [],
    adjustments: [],
  }));

  const mandatoryLoan = {
    id: "loan-3000",
    revision: "2",
    lender: "Banco Alpha",
    name: "Financiamento",
    principalCents: "300000",
    interestAndFeesCents: "0",
    date: "2026-12-01",
    receivedAccountId: "acc-1",
    defaultPayerAccountId: "acc-1",
    isPreexisting: true,
    note: null,
    totalContractedCents: "300000",
    totalDiscountedCents: "0",
    netObligationCents: "300000",
    totalPaidCents: "0",
    remainingCents: "300000",
    paidInstallmentCount: 0,
    totalInstallmentCount: 10,
    monetaryProgressPercent: 0,
    isPaidOff: false,
    hasOverdue: false,
    hasActiveAnticipations: true,
    anticipations: [
      {
        id: "lant-1",
        revision: "1",
        loanId: "loan-3000",
        accountId: "acc-1",
        date: "2026-12-10",
        time: null,
        nominalTotalCents: "90000",
        actualPayCents: "75000",
        discountCents: "15000",
        note: "Desconto banco",
        status: "ACTIVE" as const,
        reversedAt: null,
        reversalReason: null,
        createdAt: "2026-12-10T12:00:00Z",
        canReverse: true,
        reverseBlockedReason: null,
        items: [
          {
            id: "lait-1",
            installmentId: "linst-10",
            sequence: 10,
            dueDate: "2027-10-10",
            nominalRemainingCents: "30000",
            paidCents: "25000",
            discountCents: "5000",
            paymentId: "lpay-1",
            cashTransactionId: "ltx-1",
            adjustmentId: "ladj-1",
          },
        ],
      },
    ],
    installments: Array.from({ length: 10 }, (_, idx) => ({
      id: `linst-${idx + 1}`,
      revision: "1",
      sequence: idx + 1,
      dueDate: `2027-${String(idx + 1).padStart(2, "0")}-10`,
      amountCents: "30000",
      adjustedReductionCents: "0",
      netAmountCents: "30000",
      totalPaidCents: "0",
      remainingCents: "30000",
      state: "PENDING" as const,
      isAnticipated: false,
      activeAnticipationId: null,
      payments:
        idx === 0
          ? [
              {
                id: "lpay-grouped",
                revision: "1",
                accountId: "acc-1",
                amountCents: "25000",
                date: "2026-12-10",
                note: "Antecipação",
                anticipationId: "lant-1",
              },
            ]
          : [],
    })),
  };

  let capturedCommands: Array<{ command: string; payload: Record<string, unknown> }> = [];

  beforeEach(() => {
    capturedCommands = [];
    vi.restoreAllMocks();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      if (url.includes("/api/v1/accounts")) return mockJson({ items: [baseAccount] });
      if (url.includes("/api/v1/categories")) return mockJson({ items: [baseCategory] });
      if (url.includes("/api/v1/credit-cards")) return mockJson({ items: [baseCard] });
      if (url.includes("/api/v1/invoices")) return mockJson({ items: mandatoryInvoices });
      if (url.includes("/api/v1/credit-purchases")) return mockJson({ items: [mandatoryPurchase] });
      if (url.includes("/api/v1/loans")) return mockJson({ items: [mandatoryLoan] });
      if (url.includes("/api/v1/commands") && init?.method === "POST") {
        const body = JSON.parse(String(init.body)) as { command: string; payload: Record<string, unknown> };
        capturedCommands.push(body);
        return mockJson({
          operationId: "op-1",
          status: "applied",
          duplicate: false,
          commitCursor: "99",
          changes: [],
          error: null,
          currentStates: [],
        });
      }
      return mockJson({});
    });
  });

  it("exibe prévia completa da antecipação no cartão (R$ 1.200 6x -> 2 últimas p/ Jan com R$ 20 desc.) e envia comando", async () => {
    const user = userEvent.setup();
    wrap(<CreditCardsPage />);

    const anticipateBtn = await screen.findByRole("button", { name: /Antecipar parcelas de TV 4K/i });
    await user.click(anticipateBtn);

    // Default selects last 2 (#5 and #6) into Jan/2027 (earliest open invoice)
    const discountInput = await screen.findByLabelText(/Desconto concedido/i);
    await user.clear(discountInput);
    await user.type(discountInput, "20,00");

    // Verify full preview numbers: nominal R$ 400,00, discount R$ 20,00, net +R$ 380,00, Jan R$ 200 -> R$ 580, remaining R$ 1.180,00, term Abr/2027
    const previewRegion = await screen.findByRole("region", { name: /Prévia da antecipação/i });
    expect(previewRegion.textContent).toContain("R$ 400,00");
    expect(previewRegion.textContent).toContain("R$ 20,00");
    expect(previewRegion.textContent).toContain("R$ 380,00");
    expect(previewRegion.textContent).toContain("R$ 580,00");
    expect(previewRegion.textContent).toContain("R$ 1.180,00");
    expect(previewRegion.textContent).toContain("Abr/2027");

    await user.click(screen.getByRole("button", { name: /Confirmar antecipação/i }));

    await waitFor(() => {
      expect(capturedCommands).toHaveLength(1);
    });
    expect(capturedCommands[0]!.command).toBe("creditPurchase.anticipateInstallments");
    expect(capturedCommands[0]!.payload.purchaseId).toBe("pur-1200");
    expect(capturedCommands[0]!.payload.targetCycle).toBe("2027-01");
    expect(capturedCommands[0]!.payload.discountCents).toBe("2000");
    expect(capturedCommands[0]!.payload.installmentIds).toEqual(["inst-5", "inst-6"]);
  });

  it("permite visualizar histórico e desfazer antecipação no cartão", async () => {
    const user = userEvent.setup();
    wrap(<CreditCardsPage />);

    const histBtn = await screen.findByRole("button", { name: /Histórico de antecipações de TV 4K/i });
    await user.click(histBtn);

    await user.click(await screen.findByRole("button", { name: /Desfazer antecipação/i }));
    await user.click(await screen.findByRole("button", { name: /Confirmar reversão/i }));

    await waitFor(() => {
      expect(capturedCommands).toHaveLength(1);
    });
    expect(capturedCommands[0]!.command).toBe("creditPurchase.reverseAnticipation");
    expect(capturedCommands[0]!.payload.anticipationId).toBe("ant-hist-1");
  });

  it("permite antecipação parcial de empréstimo (3 últimas = R$ 900, pago R$ 750, desc. R$ 150 -> saldo R$ 2.100) e reversão agrupada", async () => {
    const user = userEvent.setup();
    wrap(<LoansPage />);

    // Grouped payment does NOT expose individual "Estornar pag."
    expect(await screen.findByText(/Via antecipação/i)).toBeInTheDocument();

    // Open "Antecipar parcelas"
    await user.click(screen.getByRole("button", { name: /Antecipar parcelas/i }));

    // Default selects last 3 installments (#8, #9, #10 = R$ 900,00)
    const payInput = await screen.findByLabelText(/Valor efetivamente pago/i);
    expect((payInput as HTMLInputElement).value).toBe("900,00");

    await user.clear(payInput);
    await user.type(payInput, "750,00");

    const previewRegion = await screen.findByRole("region", { name: /Prévia da antecipação do empréstimo/i });
    expect(previewRegion.textContent).toContain("R$ 900,00");
    expect(previewRegion.textContent).toContain("R$ 750,00");
    expect(previewRegion.textContent).toContain("R$ 150,00");
    expect(previewRegion.textContent).toContain("R$ 2.100,00");
    expect(previewRegion.textContent).toContain("7 restante(s)");

    await user.click(screen.getByRole("button", { name: /Confirmar antecipação/i }));

    await waitFor(() => {
      expect(capturedCommands).toHaveLength(1);
    });
    expect(capturedCommands[0]!.command).toBe("loan.anticipateInstallments");
    expect(capturedCommands[0]!.payload.loanId).toBe("loan-3000");
    expect(capturedCommands[0]!.payload.actualPayCents).toBe("75000");
    expect(capturedCommands[0]!.payload.installmentIds).toEqual(["linst-8", "linst-9", "linst-10"]);

    // Reverse grouped anticipation from history section
    await user.click(screen.getByRole("button", { name: /Desfazer antecipação/i }));
    await user.click(screen.getByRole("button", { name: /Confirmar reversão/i }));

    await waitFor(() => {
      expect(capturedCommands).toHaveLength(2);
    });
    expect(capturedCommands[1]!.command).toBe("loan.reverseAnticipation");
    expect(capturedCommands[1]!.payload.anticipationId).toBe("lant-1");
  });
});
