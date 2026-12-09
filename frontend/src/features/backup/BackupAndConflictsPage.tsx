import { useState, type ChangeEvent, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Download, ShieldAlert, Upload } from "lucide-react";

import {
  financeApi,
  invalidateAllFinancialQueries,
  triggerBrowserDownload,
  type BackupPreviewResponse,
  type BackupRestoreResponse,
} from "../../api/financeApi";
import {
  Badge,
  ErrorBanner,
  PageHeader,
  SuccessBanner,
  btnDanger,
  btnPrimary,
  btnSecondary,
  inputCls,
  labelCls,
} from "../../components/ui";
import { useUiPreferences } from "../../components/UiPreferencesContext";
import { formatCentsBrl } from "../../lib/money";

function arrayBufferToBase64(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  let binary = "";
  for (let i = 0; i < bytes.byteLength; i += 1) {
    binary += String.fromCharCode(bytes[i]!);
  }
  return btoa(binary);
}

export function BackupAndConflictsPage() {
  const { hideValues } = useUiPreferences();
  const queryClient = useQueryClient();
  const [error, setError] = useState<unknown>(null);
  const [success, setSuccess] = useState<string | null>(null);

  // Export state
  const [expPassword, setExpPassword] = useState("");
  const [allowUnencrypted, setAllowUnencrypted] = useState(false);

  // Restore state
  const [fileBase64, setFileBase64] = useState<string | null>(null);
  const [fileName, setFileName] = useState<string | null>(null);
  const [restPassword, setRestPassword] = useState("");
  const [preview, setPreview] = useState<BackupPreviewResponse | null>(null);
  const [confirmReplace, setConfirmReplace] = useState(false);
  const [revokeAllDevices, setRevokeAllDevices] = useState(false);
  const [restoreResult, setRestoreResult] = useState<BackupRestoreResponse | null>(null);

  const [includeResolved, setIncludeResolved] = useState(false);
  const conflictsQuery = useQuery({
    queryKey: ["conflicts", includeResolved],
    queryFn: () => financeApi.listConflicts(includeResolved),
  });

  const exportMutation = useMutation({
    mutationFn: () =>
      financeApi.exportBackup({
        password: expPassword.trim() || null,
        allowUnencrypted,
      }),
    onSuccess: (res) => {
      setError(null);
      triggerBrowserDownload(res.blob, res.filename ?? "financas-backup-v1.json");
      setSuccess("Backup portável compatível com Android (MY_FINANCE_BACKUP v1) exportado com sucesso.");
      setExpPassword("");
    },
    onError: (err) => {
      setSuccess(null);
      setError(err);
    },
  });

  const previewMutation = useMutation({
    mutationFn: () => {
      if (!fileBase64) throw new Error("Selecione um arquivo de backup primeiro.");
      return financeApi.previewBackup({
        backupContentBase64: fileBase64,
        password: restPassword.trim() || null,
      });
    },
    onSuccess: (data) => {
      setError(null);
      setPreview(data);
      setRestoreResult(null);
    },
    onError: (err) => {
      setPreview(null);
      setError(err);
    },
  });

  const restoreMutation = useMutation({
    mutationFn: () => {
      if (!fileBase64) throw new Error("Selecione um arquivo de backup.");
      return financeApi.restoreBackup({
        backupContentBase64: fileBase64,
        password: restPassword.trim() || null,
        confirmReplace,
        revokeAllDevices,
      });
    },
    onSuccess: async (res) => {
      setError(null);
      setRestoreResult(res);
      setConfirmReplace(false);
      await invalidateAllFinancialQueries(queryClient);
      setSuccess(`Backup restaurado com novo epoch (${res.newEpoch}).`);
    },
    onError: (err) => {
      setSuccess(null);
      setError(err);
    },
  });

  const handleFileChange = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const buf = await file.arrayBuffer();
    setFileBase64(arrayBufferToBase64(buf));
    setFileName(file.name);
    setPreview(null);
    setRestoreResult(null);
  };

  const submitExport = (e: FormEvent) => {
    e.preventDefault();
    exportMutation.mutate();
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Backup, Restauração e Conflitos"
        subtitle="Backup criptografado compatível com Android (AES-256-GCM), restauração autoritativa com novo epoch e auditoria de conflitos"
      />

      <ErrorBanner
        error={error ?? conflictsQuery.error}
        onDismiss={() => setError(null)}
        onReload={() => invalidateAllFinancialQueries(queryClient)}
      />
      <SuccessBanner message={success} onDismiss={() => setSuccess(null)} />

      <div className="grid gap-6 lg:grid-cols-2">
        {/* Export card */}
        <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
          <h2 className="flex items-center gap-2 text-base font-semibold">
            <Download className="h-4 w-4 text-brand-600" /> Exportar Backup Portável
          </h2>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            Gera envelope <code>MY_FINANCE_BACKUP</code> v1 (PBKDF2-HMAC-SHA256 120.000 iterações + AES-256-GCM + SHA-256).
          </p>
          <form onSubmit={submitExport} className="mt-4 space-y-4">
            <div>
              <label htmlFor="bk-exp-pwd" className={labelCls}>Senha de criptografia (recomendado)</label>
              <input
                id="bk-exp-pwd"
                type="password"
                value={expPassword}
                onChange={(e) => setExpPassword(e.target.value)}
                disabled={allowUnencrypted}
                placeholder="Mínimo 8 caracteres"
                className={inputCls}
              />
            </div>
            <label className="flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300">
              <input
                type="checkbox"
                checked={allowUnencrypted}
                onChange={(e) => setAllowUnencrypted(e.target.checked)}
              />
              Exportar sem senha (apenas se o destino já estiver criptografado)
            </label>
            <button type="submit" disabled={exportMutation.isPending} className={btnPrimary}>
              <Download className="h-4 w-4" />
              {exportMutation.isPending ? "Gerando..." : "Baixar arquivo de backup"}
            </button>
          </form>
        </section>

        {/* Restore card */}
        <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
          <h2 className="flex items-center gap-2 text-base font-semibold">
            <Upload className="h-4 w-4 text-amber-600" /> Prévia e Restauração Autoritativa
          </h2>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            Substitui todo o dataset do servidor de forma atômica, gera um <strong>novo epoch</strong> e obriga dispositivos sincronizados a fazer <code>join</code> explícito.
          </p>
          <div className="mt-4 space-y-3">
            <div>
              <label htmlFor="bk-file" className={labelCls}>Arquivo de backup (.json / .myfinance)</label>
              <input id="bk-file" type="file" accept=".json,.myfinance,application/json" onChange={handleFileChange} className={inputCls} />
              {fileName && <p className="mt-1 text-xs text-slate-500">Selecionado: {fileName}</p>}
            </div>
            <div>
              <label htmlFor="bk-rest-pwd" className={labelCls}>Senha do backup (se criptografado)</label>
              <input id="bk-rest-pwd" type="password" value={restPassword} onChange={(e) => setRestPassword(e.target.value)} className={inputCls} />
            </div>
            <button
              type="button"
              disabled={!fileBase64 || previewMutation.isPending}
              onClick={() => previewMutation.mutate()}
              className={btnSecondary}
            >
              {previewMutation.isPending ? "Validando integridade..." : "Validar e ver prévia"}
            </button>

            {preview && (
              <div className="space-y-3 rounded-xl border border-amber-300 bg-amber-50 p-4 text-xs dark:border-amber-800 dark:bg-amber-950/30">
                <p className="font-semibold text-amber-950 dark:text-amber-200">
                  Prévia validada ({preview.encrypted ? "Criptografado" : "Sem criptografia"} · Schema v{preview.schemaVersion}):
                </p>
                <div className="grid grid-cols-2 gap-1.5">
                  <span>Contas: <strong>{preview.accountCount}</strong></span>
                  <span>Categorias: <strong>{preview.categoryCount}</strong></span>
                  <span>Lançamentos: <strong>{preview.transactionCount}</strong></span>
                  <span>Cartões: <strong>{preview.creditCardCount}</strong></span>
                  <span>Empréstimos: <strong>{preview.loanCount}</strong></span>
                  <span>Metas: <strong>{preview.goalCount}</strong></span>
                </div>
                <p>
                  Saldo consolidado no arquivo:{" "}
                  <strong className="tabular-nums">{formatCentsBrl(preview.consolidatedBalanceCents, hideValues)}</strong>
                </p>

                <label className="flex items-start gap-2">
                  <input
                    type="checkbox"
                    checked={confirmReplace}
                    onChange={(e) => setConfirmReplace(e.target.checked)}
                    className="mt-0.5"
                  />
                  <span>Confirmo substituir integralmente os dados atuais do servidor e rotacionar o <code>epoch</code>.</span>
                </label>
                <label className="flex items-start gap-2">
                  <input
                    type="checkbox"
                    checked={revokeAllDevices}
                    onChange={(e) => setRevokeAllDevices(e.target.checked)}
                    className="mt-0.5"
                  />
                  <span>Revogar imediatamente todos os dispositivos Android pareados (exigirá novo pareamento).</span>
                </label>

                <button
                  type="button"
                  disabled={!confirmReplace || restoreMutation.isPending}
                  onClick={() => restoreMutation.mutate()}
                  className={btnDanger}
                >
                  <AlertTriangle className="h-4 w-4" />
                  {restoreMutation.isPending ? "Restaurando..." : "Executar restauração definitiva"}
                </button>
              </div>
            )}

            {restoreResult && (
              <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-xs dark:border-emerald-900 dark:bg-emerald-950/30">
                <p className="font-semibold">Restauração concluída!</p>
                <p className="font-mono">Epoch anterior: {restoreResult.previousEpoch}</p>
                <p className="font-mono">Novo epoch: {restoreResult.newEpoch}</p>
                <p>Dispositivos revogados: {restoreResult.revokedDevicesCount}</p>
              </div>
            )}
          </div>
        </section>
      </div>

      {/* Sync Conflicts section */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h2 className="flex items-center gap-2 text-base font-semibold">
            <ShieldAlert className="h-4 w-4 text-amber-600" /> Conflitos de Sincronização Reportados
          </h2>
          <label className="flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300">
            <input type="checkbox" checked={includeResolved} onChange={(e) => setIncludeResolved(e.target.checked)} />
            Mostrar resolvidos
          </label>
        </div>

        {(conflictsQuery.data?.items.length ?? 0) === 0 ? (
          <p className="text-sm text-slate-500 dark:text-slate-400">
            Nenhum conflito pendente registrado pelos dispositivos.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 text-slate-500 dark:border-slate-800">
                <tr>
                  <th className="py-2">Entidade</th>
                  <th className="py-2">Comando</th>
                  <th className="py-2">Revisão (esp. → serv.)</th>
                  <th className="py-2">Resumo</th>
                  <th className="py-2">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {(conflictsQuery.data?.items ?? []).map((c) => (
                  <tr key={c.id}>
                    <td className="py-2 font-mono">{c.entityType}:{c.entityId.slice(0, 8)}</td>
                    <td className="py-2 font-mono">{c.command}</td>
                    <td className="py-2 font-mono">{c.expectedRevision ?? "—"} → {c.serverRevision ?? "—"}</td>
                    <td className="py-2">{c.summary}</td>
                    <td className="py-2">
                      <Badge tone={c.resolved ? "success" : "warning"}>{c.resolved ? "Resolvido" : "Pendente"}</Badge>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
