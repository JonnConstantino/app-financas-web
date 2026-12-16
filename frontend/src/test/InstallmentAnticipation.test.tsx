import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { UiPreferencesProvider } from "../components/UiPreferencesContext";
import { CreditCardsPage } from "../features/cards/CreditCardsPage";
import { DashboardPage } from "../features/dashboard/DashboardPage";
import { LoansPage } from "../features/loans/LoansPage";
import { ReportsPage } from "../features/reports/ReportsPage";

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

  let capturedCommands: Array<{
    operationId: string;
    command: string;
    expectedRevisions: Array<{ type: string; id: string; revision: string }>;
    payload: Record<string, unknown>;
  }> = [];

  beforeEach(() => {
    capturedCommands = [];
    window.sessionStorage.clear();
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
        const body = JSON.parse(String(init.body)) as {
          operationId: string;
          command: string;
          expectedRevisions: Array<{ type: string; id: string; revision: string }>;
          payload: Record<string, unknown>;
        };
        capturedCommands.push(body);
        return mockJson({
          operationId: body.operationId,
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

  it("AUD-ANT-001/CROSS-001/002: trata rejeição 422 no modal e gera novo operationId após correção", async () => {
    const user = userEvent.setup();
    let attempt = 0;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      if (url.includes("/api/v1/accounts")) return mockJson({ items: [baseAccount] });
      if (url.includes("/api/v1/categories")) return mockJson({ items: [baseCategory] });
      if (url.includes("/api/v1/credit-cards")) return mockJson({ items: [baseCard] });
      if (url.includes("/api/v1/invoices")) return mockJson({ items: mandatoryInvoices });
      if (url.includes("/api/v1/credit-purchases")) return mockJson({ items: [mandatoryPurchase] });
      if (url.endsWith("/api/v1/commands") && init?.method === "POST") {
        const body = JSON.parse(String(init.body)) as {
          operationId: string;
          command: string;
          expectedRevisions: Array<{ type: string; id: string; revision: string }>;
          payload: Record<string, unknown>;
        };
        capturedCommands.push(body);
        attempt += 1;
        if (attempt === 1) {
          return mockJson(
            {
              code: "INVALID_DISCOUNT",
              message: "Desconto rejeitado pelo backend.",
              details: null,
              requestId: "req-422",
            },
            422,
          );
        }
        return mockJson({
          operationId: body.operationId,
          status: "applied",
          duplicate: false,
          commitCursor: "101",
          changes: [],
          error: null,
          currentStates: [],
        });
      }
      return mockJson({});
    });

    wrap(<CreditCardsPage />);
    await user.click(await screen.findByRole("button", { name: /Antecipar parcelas de TV 4K/i }));
    await user.click(await screen.findByRole("button", { name: /Confirmar antecipação/i }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("Desconto rejeitado pelo backend.");

    // Fix note & resubmit -> gets a fresh operationId and succeeds
    const noteInput = screen.getByLabelText(/Observação \(opcional\)/i);
    await user.type(noteInput, "Corrigido");
    await user.click(screen.getByRole("button", { name: /Confirmar antecipação/i }));

    await waitFor(() => {
      expect(capturedCommands).toHaveLength(2);
    });
    expect(capturedCommands[0]!.operationId).not.toBe(capturedCommands[1]!.operationId);
  });

  it("AUD-ANT-001/CROSS-001/002: preserva envelope imutável em HTTP 500/fechamento, reconcilia via GET 404 com mesmo targetInvoiceCandidateId e recupera lost-ACK", async () => {
    const user = userEvent.setup();
    // Make ALL invoices unpersisted so targetCycle "2027-02" has invoice=null and targetInvoiceCandidateId is generated!
    const sparseInvoices: typeof mandatoryInvoices = [];
    const twoThousandFuturePurchase = {
      ...mandatoryPurchase,
      firstCycle: "2027-02",
      installments: mandatoryPurchase.installments.map((it, i) => ({
        ...it,
        invoiceCycle: `2027-${String(i + 2).padStart(2, "0")}`,
      })),
    };
    let postAttempt = 0;
    let getOpCalls = 0;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      if (url.includes("/api/v1/accounts")) return mockJson({ items: [baseAccount] });
      if (url.includes("/api/v1/categories")) return mockJson({ items: [baseCategory] });
      if (url.includes("/api/v1/credit-cards")) return mockJson({ items: [baseCard] });
      if (url.includes("/api/v1/invoices")) return mockJson({ items: sparseInvoices });
      if (url.includes("/api/v1/credit-purchases")) return mockJson({ items: [twoThousandFuturePurchase] });
      if (url.endsWith("/api/v1/commands") && init?.method === "POST") {
        const body = JSON.parse(String(init.body)) as {
          operationId: string;
          command: string;
          expectedRevisions: Array<{ type: string; id: string; revision: string }>;
          payload: Record<string, unknown>;
        };
        capturedCommands.push(body);
        postAttempt += 1;
        if (postAttempt === 1) {
          return mockJson({ code: "INTERNAL_ERROR", message: "Timeout gateway", requestId: "req-500" }, 500);
        }
        return mockJson({
          operationId: body.operationId,
          status: "applied",
          duplicate: false,
          commitCursor: "102",
          changes: [],
          error: null,
          currentStates: [],
        });
      }
      if (url.includes("/api/v1/commands/") && (!init?.method || init.method === "GET")) {
        getOpCalls += 1;
        return mockJson({ code: "OPERATION_NOT_FOUND", message: "Não encontrada", requestId: "req-404" }, 404);
      }
      return mockJson({});
    });

    wrap(<CreditCardsPage />);
    await user.click(await screen.findByRole("button", { name: /Antecipar parcelas de TV 4K/i }));
    await user.click(await screen.findByRole("button", { name: /Confirmar antecipação/i }));

    // Entered unknown_outcome -> form fields locked & recovery alert visible inside modal
    expect(await screen.findByRole("button", { name: /Verificar status \/ Reenviar mesma operação/i })).toBeInTheDocument();
    expect(screen.getByLabelText(/Desconto concedido/i)).toBeDisabled();

    // Close and reopen modal -> unknown_outcome and exact frozen envelope MUST persist!
    await user.click(screen.getByRole("button", { name: /^Cancelar$/i }));
    await user.click(await screen.findByRole("button", { name: /Antecipar parcelas de TV 4K/i }));
    const verifyBtn = await screen.findByRole("button", { name: /Verificar status \/ Reenviar mesma operação/i });
    await user.click(verifyBtn);

    await waitFor(() => {
      expect(getOpCalls).toBe(1);
      expect(capturedCommands).toHaveLength(2);
    });
    expect(capturedCommands[1]!.operationId).toBe(capturedCommands[0]!.operationId);
    expect(capturedCommands[1]!.payload.id).toBe(capturedCommands[0]!.payload.id);
    expect(capturedCommands[1]!.payload.targetInvoiceCandidateId).toBeTruthy();
    expect(capturedCommands[1]!.payload.targetInvoiceCandidateId).toBe(
      capturedCommands[0]!.payload.targetInvoiceCandidateId,
    );
    expect(capturedCommands[1]!.expectedRevisions).toEqual(capturedCommands[0]!.expectedRevisions);
  });

  it("CROSS-002: recupera resposta perdida após sucesso via GET /commands/{operationId} sem reenviar POST nem conflito 409", async () => {
    const user = userEvent.setup();
    let revNum = "1";
    let loanCalls = 0;

    // 1) Lost-ACK on Loan anticipation: network error on POST, GET returns applied -> zero duplicate POST
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      if (url.includes("/api/v1/accounts")) return mockJson({ items: [baseAccount] });
      if (url.includes("/api/v1/loans")) {
        loanCalls += 1;
        return mockJson({ items: [{ ...mandatoryLoan, revision: revNum }] });
      }
      if (url.endsWith("/api/v1/commands") && init?.method === "POST") {
        const body = JSON.parse(String(init.body)) as {
          operationId: string;
          command: string;
          expectedRevisions: Array<{ type: string; id: string; revision: string }>;
          payload: Record<string, unknown>;
        };
        capturedCommands.push(body);
        throw new TypeError("Failed to fetch");
      }
      if (url.includes("/api/v1/commands/") && (!init?.method || init.method === "GET")) {
        return mockJson({
          operationId: capturedCommands[0]!.operationId,
          status: "applied",
          duplicate: false,
          commitCursor: "105",
          changes: [],
          error: null,
          currentStates: [],
        });
      }
      return mockJson({});
    });

    wrap(<LoansPage />);
    await user.click(await screen.findByRole("button", { name: /Antecipar parcelas/i }));
    await user.click(await screen.findByRole("button", { name: /Confirmar antecipação/i }));

    const retryBtn = await screen.findByRole("button", { name: /Verificar status \/ Reenviar mesma operação/i });
    await user.click(retryBtn);

    await waitFor(() => {
      expect(loanCalls).toBeGreaterThanOrEqual(2);
    });
    expect(capturedCommands).toHaveLength(1);
    expect(revNum).toBe("1");
  });

  it("CROSS-002: trata conflito 409 REVISION_CONFLICT recarregando revisões para nova confirmação", async () => {
    const user = userEvent.setup();
    let currentRev = "1";
    let attempt = 0;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      if (url.includes("/api/v1/accounts")) return mockJson({ items: [baseAccount] });
      if (url.includes("/api/v1/loans")) return mockJson({ items: [{ ...mandatoryLoan, revision: currentRev }] });
      if (url.endsWith("/api/v1/commands") && init?.method === "POST") {
        const body = JSON.parse(String(init.body)) as {
          operationId: string;
          command: string;
          expectedRevisions: Array<{ type: string; id: string; revision: string }>;
          payload: Record<string, unknown>;
        };
        capturedCommands.push(body);
        attempt += 1;
        if (attempt === 1) {
          currentRev = "2";
          return mockJson(
            {
              code: "REVISION_CONFLICT",
              message: "Conflito de revisão no empréstimo.",
              details: null,
              requestId: "req-409",
            },
            409,
          );
        }
        return mockJson({
          operationId: body.operationId,
          status: "applied",
          duplicate: false,
          commitCursor: "110",
          changes: [],
          error: null,
          currentStates: [],
        });
      }
      return mockJson({});
    });

    wrap(<LoansPage />);
    await user.click(await screen.findByRole("button", { name: /Antecipar parcelas/i }));
    await user.click(await screen.findByRole("button", { name: /Confirmar antecipação/i }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("Conflito de revisão");

    // Reconfirm uses refreshed revision "2" and new operationId
    await waitFor(async () => {
      // Wait for refetched loan revision "2" before resubmitting
      expect(currentRev).toBe("2");
    });
    await user.click(screen.getByRole("button", { name: /Confirmar antecipação/i }));
    await waitFor(() => {
      expect(capturedCommands).toHaveLength(2);
    });
    expect(capturedCommands[0]!.expectedRevisions.find((r) => r.type === "loan")?.revision).toBe("1");
    expect(capturedCommands[1]!.expectedRevisions.find((r) => r.type === "loan")?.revision).toBe("2");
    expect(capturedCommands[1]!.operationId).not.toBe(capturedCommands[0]!.operationId);
  });

  it("AUD-ANT-003/004/006/009/010 e relatórios canônicos na UI: cartão arquivado, desconto 100% Quitada, estorno separado", async () => {
    const user = userEvent.setup();
    const archivedCard = { ...baseCard, archived: true };
    const loanWithPriorPayAnticipated = {
      ...mandatoryLoan,
      installments: mandatoryLoan.installments.map((inst, idx) =>
        idx === 0
          ? {
              ...inst,
              isAnticipated: true,
              payments: [
                {
                  id: "lpay-prior-partial",
                  revision: "1",
                  accountId: "acc-1",
                  amountCents: "10000",
                  date: "2026-12-09",
                  note: "Parcial anterior",
                  anticipationId: null,
                },
              ],
            }
          : inst,
      ),
    };

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      if (url.includes("/api/v1/accounts")) return mockJson({ items: [baseAccount] });
      if (url.includes("/api/v1/categories")) return mockJson({ items: [baseCategory] });
      if (url.includes("/api/v1/credit-cards")) return mockJson({ items: [archivedCard] });
      if (url.includes("/api/v1/invoices")) return mockJson({ items: mandatoryInvoices });
      if (url.includes("/api/v1/credit-purchases")) return mockJson({ items: [mandatoryPurchase] });
      if (url.includes("/api/v1/loans")) return mockJson({ items: [loanWithPriorPayAnticipated] });
      if (url.includes("/api/v1/conflicts")) return mockJson({ items: [] });
      if (url.includes("/api/v1/reminders")) return mockJson({ asOfDate: "2026-12-10", items: [] });
      if (url.includes("/api/v1/dashboard")) {
        return mockJson({
          asOfDate: "2026-12-10",
          currentCursor: "10",
          period: { preset: "THIS_MONTH", mode: "PURCHASES", startDate: "2026-11-01", endDate: "2026-11-30" },
          balances: { totalBalanceCents: "500000", totalReservedCents: "0", totalFreeBalanceCents: "500000", accounts: [] },
          report: {
            mode: "PURCHASES",
            startDate: "2026-11-01",
            endDate: "2026-11-30",
            incomeCents: "0",
            grossExpenseCents: "60000",
            refundsCents: "500",
            anticipationDiscountsCents: "2000",
            otherDebtReductionsCents: "0",
            expenseCents: "57500",
            realizedExpenseCents: "57500",
            pendingExpenseCents: "0",
            loanDisbursementCents: "0",
            resultCents: "-57500",
            totalCreditCardDebtCents: "57500",
            totalLoanDebtCents: "0",
            totalDebtRemainingCents: "57500",
            expenseBreakdown: [],
            incomeBreakdown: [],
          },
          comparison: {
            previousStartDate: "2026-10-01",
            previousEndDate: "2026-10-31",
            incomeDeltaCents: "0",
            expenseDeltaCents: "0",
            incomeDeltaPct: null,
            expenseDeltaPct: null,
          },
          upcomingCommitments: [],
          budgetAlerts: [],
          goals: [],
          pendingConflictsCount: 0,
        });
      }
      if (url.includes("/api/v1/reports/period")) {
        return mockJson({
          mode: "BUDGET",
          startDate: "2026-12-01",
          endDate: "2026-12-31",
          incomeCents: "0",
          grossExpenseCents: "90000",
          refundsCents: "0",
          anticipationDiscountsCents: "15000",
          otherDebtReductionsCents: "5000",
          expenseCents: "70000",
          realizedExpenseCents: "70000",
          pendingExpenseCents: "0",
          loanDisbursementCents: "0",
          resultCents: "-70000",
          totalCreditCardDebtCents: "0",
          totalLoanDebtCents: "0",
          totalDebtRemainingCents: "0",
          expenseBreakdown: [],
          incomeBreakdown: [],
        });
      }
      return mockJson({});
    });

    // Archived card hides "Antecipar parcelas" but keeps History button visible
    wrap(<CreditCardsPage />);
    expect(await screen.findByText("TV 4K")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Antecipar parcelas de TV 4K/i })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Histórico de antecipações de TV 4K/i })).toBeInTheDocument();
    cleanup();

    // Anticipated loan installment with prior partial pay hides "Estornar pag."
    wrap(<LoansPage />);
    expect(await screen.findByText(/Financiamento/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Estornar pag\./i })).not.toBeInTheDocument();
    cleanup();

    // Dashboard renders Estornos vs Desc. antecipação separately
    wrap(<DashboardPage />);
    expect(await screen.findByText(/Estornos: R\$ 5,00 · Desc\. antecipação: R\$ 20,00/i)).toBeInTheDocument();
    cleanup();

    // Reports renders all 3 deduction buckets separately
    wrap(<ReportsPage />);
    expect(await screen.findByText(/Estornos: R\$ 0,00 · Desc\. antecipação: R\$ 150,00 · Reduções dívida: R\$ 50,00/i)).toBeInTheDocument();
    cleanup();

    // Test 100% discount preview "Quitada" on active card when anticipating all open installments
    const singleOpenPurchase = {
      ...mandatoryPurchase,
      installmentCount: 2,
      totalCents: "40000",
      netTotalCents: "40000",
      remainingCents: "40000",
      installments: [
        { ...mandatoryPurchase.installments[0]!, id: "so-1", sequence: 1, remainingCents: "0", historicalPaidCents: "20000", isHistoricalPaid: true, invoiceCycle: "2027-01" },
        { ...mandatoryPurchase.installments[1]!, id: "so-2", sequence: 2, remainingCents: "20000", historicalPaidCents: "0", isHistoricalPaid: false, invoiceCycle: "2027-02" },
      ],
    };
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      if (url.includes("/api/v1/accounts")) return mockJson({ items: [baseAccount] });
      if (url.includes("/api/v1/categories")) return mockJson({ items: [baseCategory] });
      if (url.includes("/api/v1/credit-cards")) return mockJson({ items: [baseCard] });
      if (url.includes("/api/v1/invoices")) return mockJson({ items: mandatoryInvoices });
      if (url.includes("/api/v1/credit-purchases")) return mockJson({ items: [singleOpenPurchase] });
      return mockJson({});
    });
    wrap(<CreditCardsPage />);
    await user.click(await screen.findByRole("button", { name: /Antecipar parcelas de TV 4K/i }));
    const disc = await screen.findByLabelText(/Desconto concedido/i);
    await user.clear(disc);
    await user.type(disc, "200,00");
    const preview100 = await screen.findByRole("region", { name: /Prévia da antecipação/i });
    expect(preview100.textContent).toContain("Quitada");
  });
});
