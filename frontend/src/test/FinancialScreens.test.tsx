import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../api/client";
import { ErrorBanner } from "../components/ui";
import { UiPreferencesProvider } from "../components/UiPreferencesContext";
import { DashboardPage } from "../features/dashboard/DashboardPage";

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

describe("Financial UI & conflict handling", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders ErrorBanner clearly for 409 revision conflicts with reload button", async () => {
    const user = userEvent.setup();
    const onReload = vi.fn();
    const conflictErr = new ApiError(409, {
      code: "REVISION_CONFLICT",
      message: "Entidade modificada em outro dispositivo.",
      details: null,
      requestId: "req_test_409",
    });

    wrap(<ErrorBanner error={conflictErr} onReload={onReload} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Conflito de revisão ou estado detectado");
    expect(screen.getByText("Entidade modificada em outro dispositivo.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Recarregar estado atual/i }));
    expect(onReload).toHaveBeenCalledTimes(1);
  });

  it("renders ErrorBanner for network errors without faking success", () => {
    const offlineErr = new ApiError(0, {
      code: "NETWORK_UNAVAILABLE",
      message: "Servidor local indisponível.",
      details: null,
      requestId: "client_network_error",
    });
    wrap(<ErrorBanner error={offlineErr} />);
    expect(screen.getByText("Sem conexão com o servidor local")).toBeInTheDocument();
  });

  it("renders DashboardPage from real API responses and shows charts & conflict link", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/api/v1/dashboard")) {
        return new Response(
          JSON.stringify({
            asOfDate: "2026-12-09",
            currentCursor: "7",
            period: { preset: "THIS_MONTH", mode: "BUDGET", startDate: "2026-12-01", endDate: "2026-12-31" },
            balances: {
              totalBalanceCents: "350000",
              totalReservedCents: "50000",
              totalFreeBalanceCents: "300000",
              accounts: [
                {
                  id: "acc-1",
                  name: "Nubank",
                  type: "BANK",
                  archived: false,
                  currentBalanceCents: "350000",
                  reservedCents: "50000",
                  freeBalanceCents: "300000",
                  hasNegativeFreeBalanceWarning: false,
                },
              ],
            },
            report: {
              mode: "BUDGET",
              startDate: "2026-12-01",
              endDate: "2026-12-31",
              incomeCents: "500000",
              grossExpenseCents: "150000",
              refundsCents: "10000",
              expenseCents: "140000",
              realizedExpenseCents: "140000",
              pendingExpenseCents: "0",
              loanDisbursementCents: "0",
              resultCents: "360000",
              totalCreditCardDebtCents: "0",
              totalLoanDebtCents: "0",
              totalDebtRemainingCents: "0",
              expenseBreakdown: [
                {
                  categoryId: "cat-1",
                  categoryName: "Mercado",
                  colorHex: 0xff16a34a,
                  archived: false,
                  grossCents: "150000",
                  refundCents: "10000",
                  totalCents: "140000",
                  percentage: 100,
                  itemCount: 2,
                },
              ],
              incomeBreakdown: [],
            },
            comparison: null,
            upcomingCommitmentsCount: 0,
            upcomingCommitments: [],
            budgetsSummaryCount: 1,
            goalsTotalReservedCents: "50000",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.includes("/api/v1/reminders/evaluate")) {
        return new Response(JSON.stringify({ asOfDate: "2026-12-09", items: [] }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url.includes("/api/v1/conflicts")) {
        return new Response(
          JSON.stringify({
            items: [
              {
                id: "c-1",
                deviceId: null,
                operationId: "op-1",
                entityType: "transaction",
                entityId: "tx-1",
                command: "directTransaction.update",
                expectedRevision: "1",
                serverRevision: "2",
                summary: "Conflito de teste",
                resolved: false,
                createdAt: "2026-12-09T10:00:00Z",
              },
            ],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response("{}", { status: 404 });
    });

    wrap(<DashboardPage />);
    await waitFor(() => expect(screen.getAllByText("R$ 3.500,00").length).toBeGreaterThanOrEqual(1));
    expect(screen.getAllByText("R$ 5.000,00").length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText("R$ 1.400,00").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/1 conflito\(s\) de sincronização/i)).toBeInTheDocument();
  });
});
