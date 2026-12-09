import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { UiPreferencesProvider } from "../components/UiPreferencesContext";
import { RecurringPage } from "../features/recurring/RecurringPage";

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

describe("RecurringPage — Auditoria REC-001..REC-007", () => {
  const baseRule = {
    id: "11111111-1111-4111-8111-111111111111",
    revision: "2",
    type: "INCOME" as const,
    paymentMethod: "ACCOUNT" as const,
    description: "Salário",
    expectedAmountCents: "588178",
    categoryId: "cat-inc-1",
    detail: null,
    accountId: "acc-1",
    cardId: null,
    frequency: "MONTHLY" as const,
    intervalValue: 1,
    startDate: "2026-08-03",
    endDate: null,
    active: true,
    note: null,
    scheduleMode: "FIXED_DAY" as const,
    businessDayAdjustment: "NEXT_BUSINESS_DAY" as const,
    businessDayIndex: null,
    holidayCalendar: "BR_NATIONAL" as const,
  };

  const baseOccurrences = [
    {
      id: "occ-1",
      revision: "1",
      ruleId: baseRule.id,
      plannedDate: "2026-08-03",
      effectiveDate: "2026-08-03",
      plannedAmountCents: "588178",
      status: "REALIZED" as const,
      realizedSourceType: "TRANSACTION",
      realizedSourceId: "tx-1",
      overrideDescription: null,
      overrideNote: null,
    },
    {
      id: "occ-2",
      revision: "1",
      ruleId: baseRule.id,
      plannedDate: "2026-09-03",
      effectiveDate: "2026-09-03",
      plannedAmountCents: "588178",
      status: "SKIPPED" as const,
      realizedSourceType: null,
      realizedSourceId: null,
      overrideDescription: null,
      overrideNote: null,
    },
    {
      id: "occ-3",
      revision: "1",
      ruleId: baseRule.id,
      plannedDate: "2027-01-03",
      effectiveDate: "2027-01-04",
      plannedAmountCents: "588178",
      status: "PLANNED" as const,
      realizedSourceType: null,
      realizedSourceId: null,
      overrideDescription: null,
      overrideNote: null,
    },
  ];

  let sentCommands: Array<{ command: string; payload: Record<string, unknown>; expectedRevisions: unknown[] }>;

  beforeEach(() => {
    vi.restoreAllMocks();
    sentCommands = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = init?.method ?? "GET";

      if (url.includes("/api/v1/recurring-rules")) {
        return mockJson({
          asOfDate: "2026-12-09",
          horizonMonths: 12,
          horizonEndDate: "2027-12-31",
          generatedCount: 0,
          rules: [baseRule],
          occurrences: baseOccurrences,
        });
      }
      if (url.includes("/api/v1/accounts")) {
        return mockJson({
          asOfDate: "2026-12-09",
          totalBalanceCents: "588178",
          totalReservedCents: "0",
          totalFreeBalanceCents: "588178",
          items: [
            {
              id: "acc-1",
              revision: "1",
              name: "Conta Principal",
              type: "BANK",
              openingBalanceCents: "0",
              openingDate: "2026-01-01",
              colorHex: 0xff0d6e5b,
              iconName: "account_balance",
              archived: false,
              currentBalanceCents: "588178",
              reservedCents: "0",
              freeBalanceCents: "588178",
              hasNegativeFreeBalanceWarning: false,
            },
          ],
        });
      }
      if (url.includes("/api/v1/categories")) {
        return mockJson({
          items: [
            { id: "cat-inc-1", revision: "1", type: "INCOME", name: "Salário", colorHex: 0xff15803d, iconName: "payments", archived: false },
            { id: "cat-exp-1", revision: "1", type: "EXPENSE", name: "Moradia", colorHex: 0xff7c3aed, iconName: "home", archived: false },
          ],
        });
      }
      if (url.includes("/api/v1/credit-cards")) {
        return mockJson({ items: [] });
      }
      if (url.includes("/api/v1/commands") && method === "POST") {
        const parsed = JSON.parse(String(init?.body ?? "{}"));
        sentCommands.push({
          command: parsed.command,
          payload: parsed.payload,
          expectedRevisions: parsed.expectedRevisions,
        });
        return mockJson({
          operationId: parsed.operationId,
          status: "applied",
          duplicate: false,
          commitCursor: "42",
          changes: [],
          error: null,
          currentStates: [],
        });
      }
      return mockJson({}, 404);
    });
  });

  it("exibe horizonte automático, data ajustada de domingo para segunda (REC-007) e permite restaurar ignorada e reverter confirmada", async () => {
    const user = userEvent.setup();
    wrap(<RecurringPage />);

    await waitFor(() => expect(screen.getByText("04/01/2027")).toBeInTheDocument());
    expect(screen.getByText(/Horizonte móvel automático ativo/i)).toBeInTheDocument();
    expect(screen.getByText(/Base: 03\/01\/2027 \(Dom\)/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Gerar próximas 3/i })).not.toBeInTheDocument();

    // REC-004: Restore skipped occurrence (SKIPPED -> PLANNED)
    await user.click(screen.getByRole("button", { name: /Restaurar/i }));
    await waitFor(() => expect(sentCommands).toHaveLength(1));
    expect(sentCommands[0]?.command).toBe("recurringOccurrence.update");
    expect(sentCommands[0]?.payload).toMatchObject({ occurrenceId: "occ-2", status: "PLANNED" });

    // Revert confirmed occurrence (REALIZED -> PLANNED)
    await user.click(screen.getByRole("button", { name: /^Reverter$/i }));
    await user.click(screen.getByRole("button", { name: /Reverter confirmação/i }));
    await waitFor(() => expect(sentCommands).toHaveLength(2));
    expect(sentCommands[1]?.command).toBe("recurringOccurrence.revert");
    expect(sentCommands[1]?.payload).toMatchObject({ occurrenceId: "occ-1" });
  });

  it("permite editar regra existente (REC-006) e excluir nas duas modalidades com confirmação explícita (REC-003)", async () => {
    const user = userEvent.setup();
    wrap(<RecurringPage />);

    await waitFor(() => expect(screen.getByRole("tab", { name: /Regras/i })).toBeInTheDocument());
    await user.click(screen.getByRole("tab", { name: /Regras/i }));

    expect(screen.queryByRole("button", { name: /Gerar próximas 3/i })).not.toBeInTheDocument();
    expect(screen.getByText(/Dia fixo → próximo dia útil/i)).toBeInTheDocument();

    // REC-006: Edit rule
    await user.click(screen.getByRole("button", { name: /^Editar$/i }));
    const descInput = screen.getByLabelText("Descrição");
    await user.clear(descInput);
    await user.type(descInput, "Salário Mensal");
    await user.click(screen.getByRole("button", { name: /Salvar alterações/i }));

    await waitFor(() => expect(sentCommands).toHaveLength(1));
    expect(sentCommands[0]?.command).toBe("recurringRule.update");
    expect(sentCommands[0]?.payload).toMatchObject({
      id: baseRule.id,
      description: "Salário Mensal",
      applyToAllPending: true,
      autoGenerateOccurrences: true,
      horizonMonths: 12,
    });

    // REC-003: Delete rule with DELETE_ALL_HISTORY requires explicit confirmation checkbox
    await user.click(screen.getByRole("button", { name: /^Excluir$/i }));
    const fullDeleteRadio = screen.getByRole("radio", { name: /Excluir regra e todo o histórico financeiro/i });
    await user.click(fullDeleteRadio);
    const confirmDeleteBtn = screen.getByRole("button", { name: /Confirmar exclusão/i });
    expect(confirmDeleteBtn).toBeDisabled();

    await user.click(screen.getByRole("checkbox"));
    expect(confirmDeleteBtn).toBeEnabled();
    await user.click(confirmDeleteBtn);

    await waitFor(() => expect(sentCommands).toHaveLength(2));
    expect(sentCommands[1]?.command).toBe("recurringRule.delete");
    expect(sentCommands[1]?.payload).toMatchObject({
      id: baseRule.id,
      mode: "DELETE_ALL_HISTORY",
      confirmDeleteHistory: true,
    });
  });

  it("permite criar nova recorrência por N-ésimo dia útil com geração automática", async () => {
    const user = userEvent.setup();
    wrap(<RecurringPage />);

    await waitFor(() => expect(screen.getByRole("button", { name: /Nova recorrência/i })).toBeEnabled());
    await user.click(screen.getByRole("button", { name: /Nova recorrência/i }));

    await user.selectOptions(screen.getByLabelText("Tipo"), "INCOME");
    await user.type(screen.getByLabelText("Descrição"), "Salário 5º Dia Útil");
    await user.type(screen.getByLabelText("Valor previsto (R$)"), "5.881,78");
    await user.selectOptions(screen.getByLabelText("Modo de cálculo"), "NTH_BUSINESS_DAY");
    const bdInput = screen.getByLabelText("Nº do dia útil (1–23)");
    await user.clear(bdInput);
    await user.type(bdInput, "5");
    await user.click(screen.getByRole("button", { name: /Salvar recorrência/i }));

    await waitFor(() => expect(sentCommands).toHaveLength(1));
    expect(sentCommands[0]?.command).toBe("recurringRule.create");
    expect(sentCommands[0]?.payload).toMatchObject({
      type: "INCOME",
      description: "Salário 5º Dia Útil",
      expectedAmountCents: "588178",
      frequency: "MONTHLY",
      scheduleMode: "NTH_BUSINESS_DAY",
      businessDayIndex: 5,
      holidayCalendar: "BR_NATIONAL",
      autoGenerateOccurrences: true,
      horizonMonths: 12,
    });
  });
});
