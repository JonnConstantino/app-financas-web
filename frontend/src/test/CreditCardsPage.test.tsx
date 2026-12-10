import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { UiPreferencesProvider } from "../components/UiPreferencesContext";
import { CreditCardsPage } from "../features/cards/CreditCardsPage";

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

describe("CreditCardsPage — Personalização de parcelas", () => {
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
    name: "Ultravioleta",
    limitCents: "1000000",
    closingDay: 5,
    dueDay: 15,
    colorHex: 0xff7c3aed,
    archived: false,
    openDebtCents: "411890",
    estimatedAvailableLimitCents: "588110",
  };

  const custom21Purchase = {
    id: "pur-1",
    revision: "2",
    cardId: "card-1",
    categoryId: "cat-1",
    description: "Notebook Banco",
    detail: null,
    totalCents: "411890",
    date: "2026-12-08",
    time: null,
    installmentCount: 21,
    firstCycle: "2027-01",
    historicalPaidCount: 1,
    note: null,
    adjustmentCents: "0",
    netTotalCents: "411890",
    paidCents: "19630",
    remainingCents: "392260",
    paidInstallmentCount: 1,
    hasCashPayments: true,
    hasCustomInstallments: true,
    installments: [
      {
        id: "inst-1",
        revision: "1",
        sequence: 1,
        invoiceId: "inv-1",
        invoiceCycle: "2027-01",
        closingDate: "2027-01-05",
        dueDate: "2027-01-15",
        invoiceStatus: "PAID",
        isInvoiceClosed: false,
        amountCents: "19630",
        historicalPaidCents: "19630",
        isHistoricalPaid: true,
        adjustedCents: "0",
        netAmountCents: "19630",
        allocatedPaidCents: "0",
        totalPaidCents: "19630",
        remainingCents: "0",
        hasCashPayments: false,
        hasAdjustments: false,
        invoiceHasCashPayments: false,
      },
      {
        id: "inst-2",
        revision: "1",
        sequence: 2,
        invoiceId: "inv-2",
        invoiceCycle: "2027-02",
        closingDate: "2027-02-05",
        dueDate: "2027-02-15",
        invoiceStatus: "PAID",
        isInvoiceClosed: false,
        amountCents: "19613",
        historicalPaidCents: "0",
        isHistoricalPaid: false,
        adjustedCents: "0",
        netAmountCents: "19613",
        allocatedPaidCents: "19613",
        totalPaidCents: "19613",
        remainingCents: "0",
        hasCashPayments: true,
        hasAdjustments: false,
        invoiceHasCashPayments: true,
      },
      ...Array.from({ length: 19 }, (_, idx) => ({
        id: `inst-${idx + 3}`,
        revision: "1",
        sequence: idx + 3,
        invoiceId: `inv-${idx + 3}`,
        invoiceCycle: `2027-${String(idx + 3).padStart(2, "0")}`,
        closingDate: "2027-03-05",
        dueDate: "2027-03-15",
        invoiceStatus: "OPEN" as const,
        isInvoiceClosed: idx === 0, // 3rd installment on closed invoice
        amountCents: "19613",
        historicalPaidCents: "0",
        isHistoricalPaid: false,
        adjustedCents: "0",
        netAmountCents: "19613",
        allocatedPaidCents: "0",
        totalPaidCents: "0",
        remainingCents: "19613",
        hasCashPayments: false,
        hasAdjustments: false,
        invoiceHasCashPayments: false,
      })),
    ],
  };

  let capturedCommands: Array<{ command: string; payload: Record<string, unknown> }> = [];

  beforeEach(() => {
    capturedCommands = [];
    vi.restoreAllMocks();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/api/v1/accounts")) {
        return mockJson({
          asOfDate: "2026-12-09",
          totalBalanceCents: "500000",
          totalReservedCents: "0",
          totalFreeBalanceCents: "500000",
          items: [baseAccount],
        });
      }
      if (url.includes("/api/v1/categories")) {
        return mockJson({ items: [baseCategory] });
      }
      if (url.includes("/api/v1/credit-cards")) {
        return mockJson({ items: [baseCard] });
      }
      if (url.includes("/api/v1/invoices")) {
        return mockJson({ items: [] });
      }
      if (url.includes("/api/v1/credit-purchases")) {
        return mockJson({ items: [custom21Purchase] });
      }
      if (url.includes("/api/v1/commands") && init?.method === "POST") {
        const body = JSON.parse(String(init.body));
        capturedCommands.push({ command: body.command, payload: body.payload });
        return mockJson({
          operationId: body.operationId,
          status: "applied",
          duplicate: false,
          commitCursor: "12",
          changes: [],
          error: null,
          currentStates: [],
        });
      }
      return mockJson({}, 404);
    });
  });

  it("permite criar compra 21x de R$ 4.118,90 com 1ª parcela e demais, bloqueia divergência e ajusta total", async () => {
    const user = userEvent.setup();
    wrap(<CreditCardsPage />);

    await waitFor(() => expect(screen.getByText("Notebook Banco")).toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: /Nova compra no cartão/i }));

    await user.type(screen.getByLabelText("Descrição"), "Geladeira Banco");
    await user.type(screen.getByLabelText("Total (R$)"), "4119,00");
    await user.clear(screen.getByLabelText("Parcelas"));
    await user.type(screen.getByLabelText("Parcelas"), "21");

    // Simple mode is default: automatic preview shown
    expect(screen.getByText(/Prévia determinística de parcelas/i)).toBeInTheDocument();

    // Enable customization
    await user.click(screen.getByLabelText(/Personalizar valores das parcelas/i));

    // Apply 1st = 196,30 and rest = 196,13 (sum = 4.118,90 vs total = 4.119,00)
    await user.type(screen.getByLabelText("1ª parcela (R$)"), "196,30");
    await user.type(screen.getByLabelText("Demais (R$)"), "196,13");
    await user.click(screen.getByRole("button", { name: /Aplicar padrão/i }));

    // Divergence blocks saving
    const submitBtn = screen.getByRole("button", { name: /Registrar compra/i });
    expect(submitBtn).toBeDisabled();
    expect(screen.getAllByText(/A soma das parcelas diverge do valor total/i).length).toBeGreaterThanOrEqual(1);

    // Explicitly confirm adjusting purchase total to sum (4118,90)
    await user.click(screen.getByRole("button", { name: /Ajustar total da compra para a soma/i }));
    await user.click(screen.getByRole("button", { name: /Confirmar ajuste do total/i }));

    expect(submitBtn).not.toBeDisabled();
    await user.click(submitBtn);

    await waitFor(() => expect(capturedCommands.length).toBe(1));
    expect(capturedCommands[0]!.command).toBe("creditPurchase.create");
    expect(capturedCommands[0]!.payload.totalCents).toBe("411890");
    expect(capturedCommands[0]!.payload.installmentAmountsCents).toEqual([
      "19630",
      ...Array.from({ length: 20 }, () => "19613"),
    ]);
  });

  it("carrega valores persistidos na edição, protege parcelas pagas, exige confirmação em fatura fechada e cancela sem salvar", async () => {
    const user = userEvent.setup();
    wrap(<CreditCardsPage />);

    await waitFor(() => expect(screen.getByText("Notebook Banco")).toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: /Editar compra Notebook Banco/i }));

    // Loads persisted values (not recalculated: 196,30 and 196,13)
    expect((screen.getByLabelText("Valor da parcela 1") as HTMLInputElement).value).toBe("196,30");
    expect((screen.getByLabelText("Valor da parcela 2") as HTMLInputElement).value).toBe("196,13");

    // 2nd installment has cash payment -> input is disabled with clear reason
    expect(screen.getByLabelText("Valor da parcela 2")).toBeDisabled();
    expect(screen.getByText(/Possui pagamento de fatura alocado/i)).toBeInTheDocument();

    // Cancel without persisting
    await user.click(screen.getByRole("button", { name: /^Cancelar$/i }));
    expect(capturedCommands.length).toBe(0);

    // Re-open, edit ONLY description -> installmentAmountsCents must be omitted
    await user.click(screen.getByRole("button", { name: /Editar compra Notebook Banco/i }));
    const descInput = screen.getByLabelText("Descrição");
    await user.clear(descInput);
    await user.type(descInput, "Notebook Banco Atualizado");
    await user.click(screen.getByRole("button", { name: /Salvar alterações/i }));

    await waitFor(() => expect(capturedCommands.length).toBe(1));
    expect(capturedCommands[0]!.command).toBe("creditPurchase.update");
    expect(capturedCommands[0]!.payload.description).toBe("Notebook Banco Atualizado");
    expect("installmentAmountsCents" in capturedCommands[0]!.payload).toBe(false);
  });

  it("permite fixar parcelas e redistribuir saldo, aplicar em selecionadas e restaurar distribuição automática", async () => {
    const user = userEvent.setup();
    wrap(<CreditCardsPage />);

    await waitFor(() => expect(screen.getByText("Notebook Banco")).toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: /Nova compra no cartão/i }));

    await user.type(screen.getByLabelText("Descrição"), "Teste Ferramentas");
    await user.type(screen.getByLabelText("Total (R$)"), "300,02");
    await user.clear(screen.getByLabelText("Parcelas"));
    await user.type(screen.getByLabelText("Parcelas"), "5");

    await user.click(screen.getByLabelText(/Personalizar valores das parcelas/i));

    // Select 1 and 3 and apply 50,00
    await user.click(screen.getByLabelText("Selecionar parcela 1"));
    await user.click(screen.getByLabelText("Selecionar parcela 3"));
    await user.type(screen.getByLabelText(/Valor p\/ selecionadas/i), "50,00");
    await user.click(screen.getByRole("button", { name: /Aplicar selecionadas/i }));

    expect((screen.getByLabelText("Valor da parcela 1") as HTMLInputElement).value).toBe("50,00");
    expect((screen.getByLabelText("Valor da parcela 3") as HTMLInputElement).value).toBe("50,00");

    // Pin 1 and 3 and redistribute remaining 200,02 across 2, 4, 5 -> 66,68; 66,67; 66,67
    await user.click(screen.getByLabelText("Fixar parcela 1"));
    await user.click(screen.getByLabelText("Fixar parcela 3"));
    await user.click(screen.getByRole("button", { name: /Redistribuir saldo/i }));

    expect((screen.getByLabelText("Valor da parcela 2") as HTMLInputElement).value).toBe("66,68");
    expect((screen.getByLabelText("Valor da parcela 4") as HTMLInputElement).value).toBe("66,67");
    expect((screen.getByLabelText("Valor da parcela 5") as HTMLInputElement).value).toBe("66,67");

    // Restore automatic -> 300,02 / 5 = 60,01; 60,01; 60,00; 60,00; 60,00
    await user.click(screen.getByRole("button", { name: /Restaurar distribuição automática/i }));
    expect((screen.getByLabelText("Valor da parcela 1") as HTMLInputElement).value).toBe("60,01");
    expect((screen.getByLabelText("Valor da parcela 3") as HTMLInputElement).value).toBe("60,00");
  });

  it("exige confirmações explícitas para parcela histórica e fatura fechada e atualiza prévia no modo simples", async () => {
    const user = userEvent.setup();
    wrap(<CreditCardsPage />);

    await waitFor(() => expect(screen.getByText("Notebook Banco")).toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: /Editar compra Notebook Banco/i }));

    // Alter installment 1 (historically paid) and installment 3 (closed invoice)
    const inst1Input = screen.getByLabelText("Valor da parcela 1");
    await user.clear(inst1Input);
    await user.type(inst1Input, "200,00");

    const inst3Input = screen.getByLabelText("Valor da parcela 3");
    await user.clear(inst3Input);
    await user.type(inst3Input, "192,43");

    // Adjust total to match sum (196,30 + 3,70 - 3,70 = same total 4.118,90)
    const submitBtn = screen.getByRole("button", { name: /Salvar alterações/i });
    expect(submitBtn).toBeDisabled();

    await user.click(screen.getByLabelText(/Confirmo a correção das parcelas historicamente pagas/i));
    expect(submitBtn).toBeDisabled();

    await user.click(screen.getByLabelText(/Confirmo a alteração de parcela\(s\) em fatura já fechada/i));
    expect(submitBtn).not.toBeDisabled();

    await user.click(submitBtn);
    await waitFor(() => expect(capturedCommands.length).toBe(1));
    expect(capturedCommands[0]!.payload.confirmHistoricalPaidAdjustment).toBe(true);
    expect(capturedCommands[0]!.payload.confirmClosedInvoiceAdjustment).toBe(true);
  });

  it("atualiza prévia no modo simples ao editar total e previne submissão duplicada em voo", async () => {
    const user = userEvent.setup();
    let resolveCommand!: (res: Response) => void;
    const pendingPromise = new Promise<Response>((resolve) => {
      resolveCommand = resolve;
    });

    const autoPurchase = {
      ...custom21Purchase,
      id: "pur-auto",
      description: "Compra Auto 2x",
      totalCents: "20001",
      installmentCount: 2,
      historicalPaidCount: 0,
      hasCashPayments: false,
      hasCustomInstallments: false,
      installments: [
        { ...custom21Purchase.installments[0]!, id: "ai-1", sequence: 1, amountCents: "10001", historicalPaidCents: "0", isHistoricalPaid: false, isInvoiceClosed: false },
        { ...custom21Purchase.installments[2]!, id: "ai-2", sequence: 2, amountCents: "10000", historicalPaidCents: "0", isHistoricalPaid: false, isInvoiceClosed: false },
      ],
    };

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/api/v1/accounts")) {
        return mockJson({ asOfDate: "2026-12-09", totalBalanceCents: "500000", totalReservedCents: "0", totalFreeBalanceCents: "500000", items: [baseAccount] });
      }
      if (url.includes("/api/v1/categories")) return mockJson({ items: [baseCategory] });
      if (url.includes("/api/v1/credit-cards")) return mockJson({ items: [baseCard] });
      if (url.includes("/api/v1/invoices")) return mockJson({ items: [] });
      if (url.includes("/api/v1/credit-purchases")) return mockJson({ items: [autoPurchase] });
      if (url.includes("/api/v1/commands") && init?.method === "POST") {
        const body = JSON.parse(String(init.body));
        capturedCommands.push({ command: body.command, payload: body.payload });
        return pendingPromise;
      }
      return mockJson({}, 404);
    });

    wrap(<CreditCardsPage />);
    await waitFor(() => expect(screen.getByText("Compra Auto 2x")).toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: /Editar compra Compra Auto 2x/i }));

    const totalInput = screen.getByLabelText("Total (R$)");
    await user.clear(totalInput);
    await user.type(totalInput, "300,01");

    // Simple mode preview recalculates immediately to 150,01 and 150,00
    expect(screen.getByText(/1x \(2027-01\): R\$ 150,01/)).toBeInTheDocument();
    expect(screen.getByText(/2x \(2027-02\): R\$ 150,00/)).toBeInTheDocument();

    const saveBtn = screen.getByRole("button", { name: /Salvar alterações/i });
    await user.click(saveBtn);
    expect(saveBtn).toBeDisabled();
    await user.click(saveBtn);
    expect(capturedCommands.length).toBe(1);

    resolveCommand(
      mockJson({
        operationId: "op-done",
        status: "applied",
        duplicate: false,
        commitCursor: "99",
        changes: [],
        error: null,
        currentStates: [],
      }),
    );
  });
});
