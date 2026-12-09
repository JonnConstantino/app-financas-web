import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { api } from "./api/endpoints";
import { AppShell } from "./components/AppShell";
import { UiPreferencesProvider } from "./components/UiPreferencesContext";
import { AccountsPage } from "./features/accounts/AccountsPage";
import { LoginPage } from "./features/auth/LoginPage";
import { BackupAndConflictsPage } from "./features/backup/BackupAndConflictsPage";
import { CalendarPage } from "./features/calendar/CalendarPage";
import { CreditCardsPage } from "./features/cards/CreditCardsPage";
import { CategoriesPage } from "./features/categories/CategoriesPage";
import { DashboardPage } from "./features/dashboard/DashboardPage";
import { DevicesPage } from "./features/devices/DevicesPage";
import { OverviewPage } from "./features/foundation/OverviewPage";
import { LoansPage } from "./features/loans/LoansPage";
import { PlanningPage } from "./features/planning/PlanningPage";
import { RecurringPage } from "./features/recurring/RecurringPage";
import { ReportsPage } from "./features/reports/ReportsPage";
import { SettingsPage } from "./features/settings/SettingsPage";
import { TransactionsPage } from "./features/transactions/TransactionsPage";

export function AuthenticatedRouter() {
  const sessionQuery = useQuery({
    queryKey: ["session"],
    queryFn: api.getSession,
    retry: false,
    refetchOnWindowFocus: true,
  });

  if (sessionQuery.isLoading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-50 text-sm text-slate-600 dark:bg-slate-950 dark:text-slate-300">
        Verificando sessão no servidor local...
      </div>
    );
  }

  if (sessionQuery.isError || !sessionQuery.data) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-50 p-6 dark:bg-slate-950">
        <div className="max-w-md space-y-3 rounded-2xl border border-rose-200 bg-white p-6 text-center dark:border-rose-900/60 dark:bg-slate-900">
          <h1 className="text-lg font-bold text-rose-700 dark:text-rose-300">Servidor local indisponível</h1>
          <p className="text-sm text-slate-600 dark:text-slate-300">
            Não foi possível conectar à API local. Confirme que o serviço está ativo na sua rede doméstica.
          </p>
          <button
            type="button"
            onClick={() => sessionQuery.refetch()}
            className="rounded-xl bg-brand-600 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-700"
          >
            Tentar novamente
          </button>
        </div>
      </div>
    );
  }

  const session = sessionQuery.data;
  if (!session.authenticated) {
    return <LoginPage ownerInitialized={session.ownerInitialized} />;
  }

  return (
    <AppShell session={session}>
      <Routes>
        <Route path="/" element={<DashboardPage />} />
        <Route path="/lancamentos" element={<TransactionsPage />} />
        <Route path="/contas" element={<AccountsPage />} />
        <Route path="/categorias" element={<CategoriesPage />} />
        <Route path="/cartoes" element={<CreditCardsPage />} />
        <Route path="/emprestimos" element={<LoansPage />} />
        <Route path="/recorrencias" element={<RecurringPage />} />
        <Route path="/calendario" element={<CalendarPage />} />
        <Route path="/planejamento" element={<PlanningPage />} />
        <Route path="/relatorios" element={<ReportsPage />} />
        <Route path="/backup" element={<BackupAndConflictsPage />} />
        <Route path="/dispositivos" element={<DevicesPage />} />
        <Route path="/servidor" element={<OverviewPage session={session} />} />
        <Route path="/configuracoes" element={<SettingsPage session={session} />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </AppShell>
  );
}

export function App() {
  return (
    <UiPreferencesProvider>
      <BrowserRouter>
        <AuthenticatedRouter />
      </BrowserRouter>
    </UiPreferencesProvider>
  );
}
