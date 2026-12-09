import { useState, type ReactNode } from "react";
import { NavLink } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeftRight,
  BarChart3,
  Calendar,
  CreditCard,
  Eye,
  EyeOff,
  FolderKanban,
  HardDriveDownload,
  Landmark,
  LayoutDashboard,
  LogOut,
  Menu,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Repeat,
  Server,
  Settings,
  ShieldCheck,
  Smartphone,
  Sun,
  Tag,
  Wallet,
  Wifi,
  WifiOff,
  X,
} from "lucide-react";

import { api, type SessionStatusResponse } from "../api/endpoints";
import { useUiPreferences } from "./UiPreferencesContext";

interface AppShellProps {
  session: SessionStatusResponse;
  children: ReactNode;
}

const NAV_GROUPS = [
  {
    title: "Visão Geral",
    items: [
      { to: "/", label: "Resumo", icon: LayoutDashboard, end: true },
      { to: "/lancamentos", label: "Lançamentos", icon: ArrowLeftRight, end: false },
      { to: "/calendario", label: "Calendário", icon: Calendar, end: false },
      { to: "/relatorios", label: "Relatórios e Exportação", icon: BarChart3, end: false },
    ],
  },
  {
    title: "Patrimônio e Dívidas",
    items: [
      { to: "/contas", label: "Contas e Transferências", icon: Wallet, end: false },
      { to: "/cartoes", label: "Cartões e Faturas", icon: CreditCard, end: false },
      { to: "/emprestimos", label: "Empréstimos", icon: Landmark, end: false },
      { to: "/categorias", label: "Categorias", icon: Tag, end: false },
    ],
  },
  {
    title: "Planejamento",
    items: [
      { to: "/recorrencias", label: "Recorrências", icon: Repeat, end: false },
      { to: "/planejamento", label: "Orçamentos, Metas e Projeção", icon: FolderKanban, end: false },
    ],
  },
  {
    title: "Sistema e Sync",
    items: [
      { to: "/backup", label: "Backup e Conflitos", icon: HardDriveDownload, end: false },
      { to: "/dispositivos", label: "Dispositivos e Pareamento", icon: Smartphone, end: false },
      { to: "/servidor", label: "Status do Servidor", icon: Server, end: false },
      { to: "/configuracoes", label: "Configurações", icon: Settings, end: false },
    ],
  },
];

export function AppShell({ session, children }: AppShellProps) {
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const { theme, setTheme, hideValues, toggleHideValues } = useUiPreferences();
  const queryClient = useQueryClient();

  const healthQuery = useQuery({
    queryKey: ["health"],
    queryFn: api.getHealth,
    refetchInterval: 30_000,
    retry: 1,
  });

  const logoutMutation = useMutation({
    mutationFn: api.logout,
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["session"] });
    },
  });

  const cycleTheme = () => {
    if (theme === "light") setTheme("dark");
    else if (theme === "dark") setTheme("system");
    else setTheme("light");
  };

  const isOnline = healthQuery.isSuccess && healthQuery.data.service === "financas";

  const renderNav = (onSelect?: () => void, isCollapsed = false) => (
    <nav className="flex-1 space-y-4 overflow-y-auto p-3" aria-label="Menu financeiro">
      {NAV_GROUPS.map((group) => (
        <div key={group.title} className="space-y-1">
          {!isCollapsed && (
            <p className="px-3 text-[11px] font-semibold uppercase tracking-wider text-slate-400 dark:text-slate-500">
              {group.title}
            </p>
          )}
          {group.items.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              onClick={onSelect}
              title={isCollapsed ? label : undefined}
              className={({ isActive }) =>
                `flex items-center gap-3 rounded-xl px-3 py-2 text-sm font-medium transition-colors ${
                  isActive
                    ? "bg-brand-50 text-brand-700 dark:bg-brand-900/40 dark:text-brand-100"
                    : "text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-white"
                }`
              }
            >
              <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
              {!isCollapsed && <span className="truncate">{label}</span>}
            </NavLink>
          ))}
        </div>
      ))}
    </nav>
  );

  return (
    <div className="flex min-h-screen bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      {/* Desktop sidebar */}
      <aside
        className={`hidden border-r border-slate-200 bg-white transition-all dark:border-slate-800 dark:bg-slate-900 md:flex md:flex-col ${
          collapsed ? "w-20" : "w-68"
        }`}
        aria-label="Navegação principal"
      >
        <div className="flex h-16 items-center justify-between border-b border-slate-200 px-4 dark:border-slate-800">
          <div className="flex items-center gap-2.5 overflow-hidden">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-brand-600 text-white">
              <ShieldCheck className="h-5 w-5" aria-hidden="true" />
            </div>
            {!collapsed && (
              <div className="truncate">
                <p className="truncate text-sm font-semibold">Finanças Local</p>
                <p className="truncate text-xs text-slate-500 dark:text-slate-400">
                  Sync LAN v1 · #{session.dataset?.currentCursor ?? "0"}
                </p>
              </div>
            )}
          </div>
          <button
            type="button"
            onClick={() => setCollapsed((v) => !v)}
            className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-100"
            aria-label={collapsed ? "Expandir barra lateral" : "Recolher barra lateral"}
          >
            {collapsed ? <PanelLeftOpen className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
          </button>
        </div>

        {renderNav(undefined, collapsed)}

        <div className="border-t border-slate-200 p-3 dark:border-slate-800">
          <button
            type="button"
            onClick={() => logoutMutation.mutate()}
            disabled={logoutMutation.isPending}
            className="flex w-full items-center gap-3 rounded-xl px-3 py-2 text-sm font-medium text-slate-600 hover:bg-rose-50 hover:text-rose-700 dark:text-slate-300 dark:hover:bg-rose-950/50 dark:hover:text-rose-300"
          >
            <LogOut className="h-4 w-4 shrink-0" aria-hidden="true" />
            {!collapsed && <span>Sair</span>}
          </button>
        </div>
      </aside>

      {/* Mobile drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-40 flex md:hidden" role="dialog" aria-modal="true" aria-label="Menu">
          <div className="fixed inset-0 bg-slate-950/50" onClick={() => setMobileOpen(false)} />
          <div className="relative z-10 flex w-72 flex-col bg-white shadow-xl dark:bg-slate-900">
            <div className="flex h-16 items-center justify-between border-b border-slate-200 px-4 dark:border-slate-800">
              <span className="font-semibold">Finanças Local</span>
              <button
                type="button"
                onClick={() => setMobileOpen(false)}
                className="rounded-lg p-1.5 text-slate-500"
                aria-label="Fechar menu"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            {renderNav(() => setMobileOpen(false), false)}
            <div className="border-t border-slate-200 p-3 dark:border-slate-800">
              <button
                type="button"
                onClick={() => logoutMutation.mutate()}
                className="flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium text-rose-700 hover:bg-rose-50 dark:text-rose-300 dark:hover:bg-rose-950/50"
              >
                <LogOut className="h-4 w-4" />
                <span>Sair</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Main area */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex h-16 items-center justify-between border-b border-slate-200 bg-white/90 px-4 backdrop-blur dark:border-slate-800 dark:bg-slate-900/90 md:px-6">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              className="rounded-lg p-2 text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800 md:hidden"
              aria-label="Abrir menu"
            >
              <Menu className="h-5 w-5" />
            </button>
            <div>
              <p className="text-sm font-semibold">{session.owner?.displayName}</p>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Fuso financeiro: {session.owner?.financialTimezone ?? "America/Sao_Paulo"}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <span
              className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium ${
                isOnline
                  ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300"
                  : "bg-amber-50 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300"
              }`}
              role="status"
            >
              {isOnline ? (
                <>
                  <Wifi className="h-3.5 w-3.5" aria-hidden="true" />
                  Servidor local online
                </>
              ) : (
                <>
                  <WifiOff className="h-3.5 w-3.5" aria-hidden="true" />
                  Sem conexão com o servidor
                </>
              )}
            </span>

            <button
              type="button"
              onClick={toggleHideValues}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
              aria-pressed={hideValues}
              title="Preferência local para ocultar valores sensíveis"
            >
              {hideValues ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
              <span className="hidden sm:inline">{hideValues ? "Valores ocultos" : "Ocultar valores"}</span>
            </button>

            <button
              type="button"
              onClick={cycleTheme}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
              aria-label={`Alterar tema (atual: ${theme})`}
            >
              {theme === "dark" ? <Moon className="h-3.5 w-3.5" /> : <Sun className="h-3.5 w-3.5" />}
              <span className="hidden sm:inline">
                {theme === "light" ? "Claro" : theme === "dark" ? "Escuro" : "Sistema"}
              </span>
            </button>
          </div>
        </header>

        <main className="mx-auto w-full max-w-7xl flex-1 p-4 md:p-6">{children}</main>
      </div>
    </div>
  );
}
