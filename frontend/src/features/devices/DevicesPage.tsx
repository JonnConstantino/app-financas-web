import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Check, Copy, KeyRound, Plus, ShieldOff, Smartphone, Trash2 } from "lucide-react";

import { ApiError } from "../../api/client";
import { api, type DeviceSummary, type PairingCodeCreated } from "../../api/endpoints";

function formatDateTimePtBr(iso: string | null): string {
  if (!iso) return "Nunca";
  return new Intl.DateTimeFormat("pt-BR", {
    dateStyle: "short",
    timeStyle: "short",
  }).format(new Date(iso));
}

export function DevicesPage() {
  const queryClient = useQueryClient();
  const [label, setLabel] = useState("");
  const [ttlSeconds, setTtlSeconds] = useState(300);
  const [createdCode, setCreatedCode] = useState<PairingCodeCreated | null>(null);
  const [copied, setCopied] = useState(false);
  const [deviceToRevoke, setDeviceToRevoke] = useState<DeviceSummary | null>(null);

  const devicesQuery = useQuery({
    queryKey: ["devices"],
    queryFn: api.listDevices,
  });

  const codesQuery = useQuery({
    queryKey: ["pairing-codes"],
    queryFn: api.listPairingCodes,
  });

  const createCodeMutation = useMutation({
    mutationFn: () =>
      api.createPairingCode({
        label: label.trim() || null,
        ttlSeconds,
      }),
    onSuccess: async (data) => {
      setCreatedCode(data);
      setLabel("");
      setCopied(false);
      await queryClient.invalidateQueries({ queryKey: ["pairing-codes"] });
    },
  });

  const revokeCodeMutation = useMutation({
    mutationFn: (codeId: string) => api.revokePairingCode(codeId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["pairing-codes"] });
    },
  });

  const revokeDeviceMutation = useMutation({
    mutationFn: (deviceId: string) => api.revokeDevice(deviceId),
    onSuccess: async () => {
      setDeviceToRevoke(null);
      await queryClient.invalidateQueries({ queryKey: ["devices"] });
    },
  });

  const handleGenerate = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    createCodeMutation.mutate();
  };

  const handleCopy = async () => {
    if (!createdCode) return;
    try {
      await navigator.clipboard.writeText(createdCode.code);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  };

  const actionError =
    createCodeMutation.error ?? revokeCodeMutation.error ?? revokeDeviceMutation.error;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Dispositivos e Pareamento</h1>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
          Gere códigos temporários de uso único para autorizar o aplicativo Android na rede doméstica e revogue tokens
          quando necessário.
        </p>
      </div>

      {actionError && (
        <div
          className="flex items-start gap-2.5 rounded-xl border border-rose-200 bg-rose-50 p-3.5 text-sm text-rose-800 dark:border-rose-900/60 dark:bg-rose-950/40 dark:text-rose-200"
          role="alert"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{actionError instanceof ApiError ? actionError.message : "Erro ao processar solicitação."}</span>
        </div>
      )}

      {/* Generate pairing code */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
        <div className="flex items-center gap-2">
          <KeyRound className="h-5 w-5 text-brand-600" aria-hidden="true" />
          <h2 className="text-base font-semibold">Gerar código de pareamento</h2>
        </div>

        <form onSubmit={handleGenerate} className="mt-4 grid gap-4 sm:grid-cols-3">
          <div className="space-y-1">
            <label htmlFor="pairing-label" className="block text-xs font-medium text-slate-600 dark:text-slate-300">
              Identificação opcional do aparelho
            </label>
            <input
              id="pairing-label"
              type="text"
              maxLength={80}
              value={label}
              onChange={(e) => setLabel(e.target.value)}
              placeholder="ex.: Moto G84 5G"
              className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
            />
          </div>

          <div className="space-y-1">
            <label htmlFor="pairing-ttl" className="block text-xs font-medium text-slate-600 dark:text-slate-300">
              Validade
            </label>
            <select
              id="pairing-ttl"
              value={ttlSeconds}
              onChange={(e) => setTtlSeconds(Number(e.target.value))}
              className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
            >
              <option value={180}>3 minutos</option>
              <option value={300}>5 minutos (padrão)</option>
              <option value={600}>10 minutos</option>
              <option value={900}>15 minutos</option>
            </select>
          </div>

          <div className="flex items-end">
            <button
              type="submit"
              disabled={createCodeMutation.isPending}
              className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-brand-600 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-700 disabled:opacity-60"
            >
              <Plus className="h-4 w-4" aria-hidden="true" />
              {createCodeMutation.isPending ? "Gerando..." : "Gerar código"}
            </button>
          </div>
        </form>

        {createdCode && (
          <div
            className="mt-4 rounded-xl border border-emerald-200 bg-emerald-50 p-4 dark:border-emerald-900/60 dark:bg-emerald-950/40"
            role="status"
          >
            <p className="text-xs font-medium text-emerald-900 dark:text-emerald-200">
              Código temporário de uso único (exibido apenas agora — expira em {formatDateTimePtBr(createdCode.expiresAt)}):
            </p>
            <div className="mt-2 flex flex-wrap items-center justify-between gap-3">
              <code className="rounded-lg bg-white px-4 py-2 font-mono text-xl font-bold tracking-wider text-slate-900 shadow-sm dark:bg-slate-950 dark:text-white">
                {createdCode.code}
              </code>
              <button
                type="button"
                onClick={handleCopy}
                className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-300 bg-white px-3 py-2 text-xs font-semibold text-emerald-800 hover:bg-emerald-100 dark:border-emerald-800 dark:bg-slate-900 dark:text-emerald-200"
              >
                {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                {copied ? "Copiado" : "Copiar código"}
              </button>
            </div>
          </div>
        )}
      </section>

      {/* Paired devices table */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
        <div className="flex items-center gap-2">
          <Smartphone className="h-5 w-5 text-brand-600" aria-hidden="true" />
          <h2 className="text-base font-semibold">Dispositivos autorizados</h2>
        </div>

        {devicesQuery.isLoading ? (
          <p className="mt-4 text-sm text-slate-500">Carregando dispositivos...</p>
        ) : (devicesQuery.data?.items.length ?? 0) === 0 ? (
          <p className="mt-4 rounded-xl border border-dashed border-slate-200 p-6 text-center text-sm text-slate-500 dark:border-slate-700">
            Nenhum dispositivo pareado ainda. Gere um código acima e informe-o nas configurações de sincronização local
            do Android.
          </p>
        ) : (
          <div className="mt-4 overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200 text-xs uppercase text-slate-500 dark:border-slate-800">
                <tr>
                  <th className="py-2.5 pr-4">Dispositivo</th>
                  <th className="py-2.5 pr-4">Estado</th>
                  <th className="py-2.5 pr-4">Pareado em</th>
                  <th className="py-2.5 pr-4">Último acesso</th>
                  <th className="py-2.5 pr-4">Última sync</th>
                  <th className="py-2.5 text-right">Ações</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {devicesQuery.data?.items.map((device) => (
                  <tr key={device.id}>
                    <td className="py-3 pr-4">
                      <p className="font-medium">{device.name}</p>
                      <p className="font-mono text-xs text-slate-500">{device.id}</p>
                    </td>
                    <td className="py-3 pr-4">
                      <span
                        className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-medium ${
                          device.status === "active"
                            ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300"
                            : "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-400"
                        }`}
                      >
                        {device.status === "active" ? "Ativo" : "Revogado"}
                      </span>
                    </td>
                    <td className="py-3 pr-4 text-xs text-slate-600 dark:text-slate-300">
                      {formatDateTimePtBr(device.pairedAt)}
                    </td>
                    <td className="py-3 pr-4 text-xs text-slate-600 dark:text-slate-300">
                      {formatDateTimePtBr(device.lastSeenAt)}
                    </td>
                    <td className="py-3 pr-4 text-xs text-slate-600 dark:text-slate-300">
                      {formatDateTimePtBr(device.lastSyncAt)}
                    </td>
                    <td className="py-3 text-right">
                      {device.status === "active" ? (
                        <button
                          type="button"
                          onClick={() => setDeviceToRevoke(device)}
                          className="inline-flex items-center gap-1 rounded-lg border border-rose-200 px-2.5 py-1.5 text-xs font-medium text-rose-700 hover:bg-rose-50 dark:border-rose-900/60 dark:text-rose-300 dark:hover:bg-rose-950/40"
                        >
                          <ShieldOff className="h-3.5 w-3.5" aria-hidden="true" />
                          Revogar
                        </button>
                      ) : (
                        <span className="text-xs text-slate-400">
                          Revogado em {formatDateTimePtBr(device.revokedAt)}
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Recent pairing codes history */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
        <h2 className="text-base font-semibold">Códigos recentes</h2>
        {(codesQuery.data?.items.length ?? 0) === 0 ? (
          <p className="mt-3 text-sm text-slate-500">Nenhum código gerado recentemente.</p>
        ) : (
          <ul className="mt-3 divide-y divide-slate-100 text-sm dark:divide-slate-800">
            {codesQuery.data?.items.map((item) => (
              <li key={item.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
                <div>
                  <p className="font-medium">{item.label ?? "Sem rótulo"}</p>
                  <p className="text-xs text-slate-500">
                    Criado em {formatDateTimePtBr(item.createdAt)} • Expira em {formatDateTimePtBr(item.expiresAt)}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                    {item.status === "active"
                      ? "Ativo"
                      : item.status === "consumed"
                        ? "Utilizado"
                        : item.status === "revoked"
                          ? "Revogado"
                          : "Expirado"}
                  </span>
                  {item.status === "active" && (
                    <button
                      type="button"
                      onClick={() => revokeCodeMutation.mutate(item.id)}
                      className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs text-rose-700 hover:bg-rose-50 dark:text-rose-300 dark:hover:bg-rose-950/40"
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                      Cancelar
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* Confirmation dialog for irreversible device revocation */}
      {deviceToRevoke && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4"
          role="dialog"
          aria-modal="true"
          aria-labelledby="revoke-title"
        >
          <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-6 shadow-xl dark:border-slate-800 dark:bg-slate-900">
            <h3 id="revoke-title" className="text-lg font-bold">
              Revogar acesso de {deviceToRevoke.name}?
            </h3>
            <p className="mt-2 text-sm text-slate-600 dark:text-slate-300">
              O token deste dispositivo deixará de funcionar imediatamente. Nenhum dado financeiro salvo no servidor ou
              no aparelho será apagado. Para voltar a sincronizar, será necessário parear novamente.
            </p>
            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setDeviceToRevoke(null)}
                className="rounded-xl border border-slate-300 px-4 py-2 text-sm font-medium hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
              >
                Cancelar
              </button>
              <button
                type="button"
                disabled={revokeDeviceMutation.isPending}
                onClick={() => revokeDeviceMutation.mutate(deviceToRevoke.id)}
                className="rounded-xl bg-rose-600 px-4 py-2 text-sm font-semibold text-white hover:bg-rose-700 disabled:opacity-60"
              >
                {revokeDeviceMutation.isPending ? "Revogando..." : "Confirmar revogação"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
