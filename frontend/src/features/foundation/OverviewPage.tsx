import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight, CheckCircle2, Clock, Database, Shield, Smartphone } from "lucide-react";

import { api, type SessionStatusResponse } from "../../api/endpoints";

interface OverviewPageProps {
  session: SessionStatusResponse;
}

export function OverviewPage({ session }: OverviewPageProps) {
  const devicesQuery = useQuery({
    queryKey: ["devices"],
    queryFn: api.listDevices,
  });

  const activeDevices = (devicesQuery.data?.items ?? []).filter((d) => d.status === "active").length;
  const dataset = session.dataset;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Fundação do Servidor Local</h1>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
          Estado real da instância local, identidade do conjunto de sincronização e módulos ativos desta fase.
        </p>
      </div>

      {/* Real foundation metrics */}
      <div className="grid gap-4 md:grid-cols-3">
        <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-medium text-slate-500 dark:text-slate-400">Protocolo e Esquema</h2>
            <Shield className="h-4 w-4 text-brand-600" aria-hidden="true" />
          </div>
          <p className="mt-2 text-2xl font-bold">
            v{dataset?.protocolVersion ?? 1} / schema v{dataset?.schemaVersion ?? 1}
          </p>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            Contrato Sync LAN v1 • Referência Android 82578f4
          </p>
        </section>

        <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-medium text-slate-500 dark:text-slate-400">Dataset Compartilhado</h2>
            <Database className="h-4 w-4 text-brand-600" aria-hidden="true" />
          </div>
          <p className="mt-2 text-2xl font-bold">
            {dataset?.initialized ? "Inicializado" : "Aguardando bootstrap"}
          </p>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            Cursor global atual: <span className="font-mono font-semibold">{dataset?.currentCursor ?? "0"}</span>
          </p>
        </section>

        <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-medium text-slate-500 dark:text-slate-400">Dispositivos Ativos</h2>
            <Smartphone className="h-4 w-4 text-brand-600" aria-hidden="true" />
          </div>
          <p className="mt-2 text-2xl font-bold">{devicesQuery.isLoading ? "—" : activeDevices}</p>
          <Link
            to="/dispositivos"
            className="mt-1 inline-flex items-center gap-1 text-xs font-medium text-brand-600 hover:underline dark:text-brand-100"
          >
            Gerenciar pareamento e revogação <ArrowRight className="h-3 w-3" />
          </Link>
        </section>
      </div>

      {/* Dataset identity details */}
      {dataset && (
        <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
          <h2 className="text-base font-semibold">Identidade do Dataset</h2>
          <dl className="mt-3 grid gap-3 text-sm sm:grid-cols-2">
            <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-950">
              <dt className="text-xs font-medium text-slate-500 dark:text-slate-400">datasetId</dt>
              <dd className="mt-1 break-all font-mono text-xs">{dataset.datasetId}</dd>
            </div>
            <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-950">
              <dt className="text-xs font-medium text-slate-500 dark:text-slate-400">epoch</dt>
              <dd className="mt-1 break-all font-mono text-xs">{dataset.epoch}</dd>
            </div>
          </dl>
        </section>
      )}

      {/* Honest delivery boundary — NO fake financial screens */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
        <h2 className="text-base font-semibold">Escopo Executável por Fase</h2>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
          Nenhuma tela financeira fictícia ou dado simulado é exibido nesta etapa. Os módulos financeiros serão
          liberados somente quando os motores Python de paridade e a API de comandos estiverem integrados.
        </p>
        <ul className="mt-4 space-y-2.5 text-sm">
          <li className="flex items-start gap-2.5">
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" aria-hidden="true" />
            <span>
              <strong>Fase 1 (Ativa):</strong> Autenticação Argon2id + cookies HttpOnly/CSRF, pareamento de
              dispositivos com código temporário, revogação imediata, `GET /api/v1/health`, `GET /api/v1/sync/status`,
              esquema PostgreSQL completo (21 tabelas financeiras + sync/journal/tombstones) e HTTPS local via Caddy.
            </span>
          </li>
          <li className="flex items-start gap-2.5 text-slate-600 dark:text-slate-400">
            <Clock className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <span>
              <strong>Fase 2 (Próxima):</strong> Port dos motores financeiros (`AccountBalanceEngine`,
              `CreditCardEngine`, `LoanEngine`, `FinancialReportEngine`, `PlanningEngine`), executor unificado de
              comandos e endpoints `/sync/bootstrap`, `/sync/push`, `/sync/pull`, `/sync/operations`.
            </span>
          </li>
          <li className="flex items-start gap-2.5 text-slate-600 dark:text-slate-400">
            <Clock className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <span>
              <strong>Fases 3–5 (Planejadas):</strong> Telas financeiras completas (Início, Contas, Lançamentos,
              Cartões, Empréstimos, Calendário, Planejamento, Metas), XLSX/CSV + backup portável AES-256-GCM e
              integração real em LAN com Android.
            </span>
          </li>
        </ul>
      </section>
    </div>
  );
}
