import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Bell, CheckCircle2, Key, LogOut, User } from "lucide-react";

import { ApiError } from "../../api/client";
import { api, type SessionStatusResponse } from "../../api/endpoints";
import {
  financeApi,
  invalidateAllFinancialQueries,
  type ReminderPreferenceItem,
} from "../../api/financeApi";

interface SettingsPageProps {
  session: SessionStatusResponse;
}

const BRAZIL_TIMEZONES = [
  "America/Sao_Paulo",
  "America/Manaus",
  "America/Cuiaba",
  "America/Campo_Grande",
  "America/Fortaleza",
  "America/Recife",
  "America/Belem",
  "America/Rio_Branco",
  "America/Noronha",
];

export function SettingsPage({ session }: SettingsPageProps) {
  const queryClient = useQueryClient();
  const [displayName, setDisplayName] = useState(session.owner?.displayName ?? "");
  const [timezone, setTimezone] = useState(session.owner?.financialTimezone ?? "America/Sao_Paulo");
  const [profileSaved, setProfileSaved] = useState(false);

  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [passwordSaved, setPasswordSaved] = useState(false);
  const [localPwdError, setLocalPwdError] = useState<string | null>(null);

  const profileMutation = useMutation({
    mutationFn: () =>
      api.updateProfile({
        displayName: displayName.trim(),
        financialTimezone: timezone,
      }),
    onSuccess: async () => {
      setProfileSaved(true);
      await queryClient.invalidateQueries({ queryKey: ["session"] });
    },
  });

  const passwordMutation = useMutation({
    mutationFn: () => api.changePassword(currentPassword, newPassword),
    onSuccess: () => {
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      setLocalPwdError(null);
      setPasswordSaved(true);
    },
  });

  const logoutAllMutation = useMutation({
    mutationFn: api.logoutAll,
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["session"] });
    },
  });

  const remPrefsQuery = useQuery({
    queryKey: ["reminder-preferences"],
    queryFn: financeApi.listReminderPreferences,
  });

  const remMutation = useMutation({
    mutationFn: (pref: {
      id: string;
      type: ReminderPreferenceItem["type"];
      enabled: boolean;
      daysBefore: number;
      preferredHour: number;
      preferredMinute: number;
      revision?: string;
    }) =>
      financeApi.executeCommand(
        "reminderPreference.upsert",
        {
          id: pref.id,
          type: pref.type,
          enabled: pref.enabled,
          daysBefore: pref.daysBefore,
          preferredHour: pref.preferredHour,
          preferredMinute: pref.preferredMinute,
        },
        pref.revision ? [{ type: "reminder_preference", id: pref.id, revision: pref.revision }] : [],
      ),
    onSuccess: async () => {
      await invalidateAllFinancialQueries(queryClient);
    },
  });

  const REMINDER_DEFAULTS: Array<{ id: string; type: ReminderPreferenceItem["type"]; label: string; days: number }> = [
    { id: "rem_invoice_due", type: "INVOICE_DUE", label: "Vencimento de fatura", days: 3 },
    { id: "rem_loan_due", type: "LOAN_DUE", label: "Parcela de empréstimo", days: 3 },
    { id: "rem_recurring_due", type: "RECURRING_DUE", label: "Recorrências previstas", days: 2 },
    { id: "rem_budget_alert", type: "BUDGET_ALERT", label: "Alerta de orçamento", days: 0 },
    { id: "rem_goal_deadline", type: "GOAL_DEADLINE", label: "Prazo de metas", days: 7 },
  ];
  const remMap = new Map((remPrefsQuery.data?.items ?? []).map((p) => [p.type, p]));

  const handleProfileSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setProfileSaved(false);
    profileMutation.mutate();
  };

  const handlePasswordSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setPasswordSaved(false);
    setLocalPwdError(null);
    if (newPassword.length < 12) {
      setLocalPwdError("A nova senha deve ter pelo menos 12 caracteres.");
      return;
    }
    if (newPassword !== confirmPassword) {
      setLocalPwdError("A confirmação da nova senha não coincide.");
      return;
    }
    passwordMutation.mutate();
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Configurações e Segurança</h1>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
          Perfil local do proprietário, fuso horário financeiro, troca de senha e controle de sessões web.
        </p>
      </div>

      {/* Owner profile */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
        <div className="flex items-center gap-2">
          <User className="h-5 w-5 text-brand-600" aria-hidden="true" />
          <h2 className="text-base font-semibold">Perfil local</h2>
        </div>

        <form onSubmit={handleProfileSubmit} className="mt-4 max-w-lg space-y-4">
          <div className="space-y-1">
            <label htmlFor="profile-username" className="block text-xs font-medium text-slate-600 dark:text-slate-300">
              Usuário
            </label>
            <input
              id="profile-username"
              type="text"
              value={session.owner?.username ?? ""}
              disabled
              className="w-full rounded-xl border border-slate-200 bg-slate-100 px-3.5 py-2 text-sm text-slate-500 dark:border-slate-800 dark:bg-slate-950"
            />
          </div>

          <div className="space-y-1">
            <label htmlFor="profile-display" className="block text-xs font-medium text-slate-600 dark:text-slate-300">
              Nome de exibição
            </label>
            <input
              id="profile-display"
              type="text"
              required
              maxLength={100}
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
              className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
            />
          </div>

          <div className="space-y-1">
            <label htmlFor="profile-tz" className="block text-xs font-medium text-slate-600 dark:text-slate-300">
              Fuso horário financeiro
            </label>
            <select
              id="profile-tz"
              value={timezone}
              onChange={(e) => setTimezone(e.target.value)}
              className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
            >
              {BRAZIL_TIMEZONES.map((tz) => (
                <option key={tz} value={tz}>
                  {tz}
                </option>
              ))}
            </select>
          </div>

          {profileMutation.error && (
            <p className="text-sm text-rose-600" role="alert">
              {profileMutation.error instanceof ApiError
                ? profileMutation.error.message
                : "Erro ao atualizar perfil."}
            </p>
          )}
          {profileSaved && (
            <p className="inline-flex items-center gap-1.5 text-sm text-emerald-700 dark:text-emerald-300" role="status">
              <CheckCircle2 className="h-4 w-4" /> Perfil salvo com sucesso.
            </p>
          )}

          <button
            type="submit"
            disabled={profileMutation.isPending}
            className="rounded-xl bg-brand-600 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-700 disabled:opacity-60"
          >
            {profileMutation.isPending ? "Salvando..." : "Salvar perfil"}
          </button>
        </form>
      </section>

      {/* Change password */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
        <div className="flex items-center gap-2">
          <Key className="h-5 w-5 text-brand-600" aria-hidden="true" />
          <h2 className="text-base font-semibold">Alterar senha</h2>
        </div>

        <form onSubmit={handlePasswordSubmit} className="mt-4 max-w-lg space-y-4">
          <div className="space-y-1">
            <label htmlFor="pwd-current" className="block text-xs font-medium text-slate-600 dark:text-slate-300">
              Senha atual
            </label>
            <input
              id="pwd-current"
              type="password"
              required
              autoComplete="current-password"
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
              className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
            />
          </div>

          <div className="space-y-1">
            <label htmlFor="pwd-new" className="block text-xs font-medium text-slate-600 dark:text-slate-300">
              Nova senha (mínimo 12 caracteres)
            </label>
            <input
              id="pwd-new"
              type="password"
              required
              minLength={12}
              autoComplete="new-password"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
            />
          </div>

          <div className="space-y-1">
            <label htmlFor="pwd-confirm" className="block text-xs font-medium text-slate-600 dark:text-slate-300">
              Confirmar nova senha
            </label>
            <input
              id="pwd-confirm"
              type="password"
              required
              minLength={12}
              autoComplete="new-password"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
            />
          </div>

          {(localPwdError || passwordMutation.error) && (
            <div className="flex items-center gap-2 text-sm text-rose-600" role="alert">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              <span>
                {localPwdError ??
                  (passwordMutation.error instanceof ApiError
                    ? passwordMutation.error.message
                    : "Erro ao alterar senha.")}
              </span>
            </div>
          )}

          {passwordSaved && (
            <p className="inline-flex items-center gap-1.5 text-sm text-emerald-700 dark:text-emerald-300" role="status">
              <CheckCircle2 className="h-4 w-4" /> Senha atualizada. Outras sessões web foram encerradas.
            </p>
          )}

          <button
            type="submit"
            disabled={passwordMutation.isPending}
            className="rounded-xl bg-brand-600 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-700 disabled:opacity-60"
          >
            {passwordMutation.isPending ? "Atualizando..." : "Atualizar senha"}
          </button>
        </form>
      </section>

      {/* Reminder Preferences */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
        <div className="flex items-center gap-2">
          <Bell className="h-5 w-5 text-brand-600" aria-hidden="true" />
          <h2 className="text-base font-semibold">Preferências de lembretes</h2>
        </div>
        <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
          Sincronizadas no journal para avaliação determinística no resumo web e no backup portável.
        </p>
        <div className="mt-4 divide-y divide-slate-100 dark:divide-slate-800">
          {REMINDER_DEFAULTS.map((def) => {
            const current = remMap.get(def.type);
            const enabled = current ? current.enabled : true;
            const daysBefore = current ? current.daysBefore : def.days;
            return (
              <div key={def.type} className="flex flex-wrap items-center justify-between gap-3 py-3 text-sm">
                <div>
                  <p className="font-medium text-slate-900 dark:text-slate-100">{def.label}</p>
                  <p className="text-xs text-slate-500">Antecedência: {daysBefore} dia(s)</p>
                </div>
                <button
                  type="button"
                  disabled={remMutation.isPending}
                  onClick={() =>
                    remMutation.mutate({
                      id: current?.id ?? def.id,
                      type: def.type,
                      enabled: !enabled,
                      daysBefore,
                      preferredHour: current?.preferredHour ?? 9,
                      preferredMinute: current?.preferredMinute ?? 0,
                      revision: current?.revision,
                    })
                  }
                  className={`rounded-xl px-3 py-1.5 text-xs font-semibold ${
                    enabled
                      ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300"
                      : "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300"
                  }`}
                >
                  {enabled ? "Ativado" : "Desativado"}
                </button>
              </div>
            );
          })}
        </div>
      </section>

      {/* Sessions */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
        <h2 className="text-base font-semibold">Sessões web</h2>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
          Encerre imediatamente todas as sessões abertas em navegadores da rede doméstica (dispositivos Android
          pareados continuam gerenciados separadamente).
        </p>
        <button
          type="button"
          onClick={() => logoutAllMutation.mutate()}
          disabled={logoutAllMutation.isPending}
          className="mt-4 inline-flex items-center gap-2 rounded-xl border border-rose-200 px-4 py-2 text-sm font-semibold text-rose-700 hover:bg-rose-50 dark:border-rose-900/60 dark:text-rose-300 dark:hover:bg-rose-950/40"
        >
          <LogOut className="h-4 w-4" aria-hidden="true" />
          Encerrar todas as sessões web
        </button>
      </section>
    </div>
  );
}
