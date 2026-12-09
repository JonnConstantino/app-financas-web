import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Archive, ArrowLeftRight, Edit2, Plus, RotateCcw, Scale, Trash2 } from "lucide-react";

import {
  financeApi,
  invalidateAllFinancialQueries,
  type AccountItem,
  type TransferItem,
} from "../../api/financeApi";
import {
  Badge,
  ColorPicker,
  EmptyState,
  ErrorBanner,
  KpiCard,
  Modal,
  PageHeader,
  SuccessBanner,
  btnDanger,
  btnPrimary,
  btnSecondary,
  inputCls,
  labelCls,
} from "../../components/ui";
import { useUiPreferences } from "../../components/UiPreferencesContext";
import {
  centsToInputValue,
  colorHexToCss,
  cssToColorHex,
  formatCentsBrl,
  formatDateBr,
  newClientUuid,
  parseBrlToCentsString,
  todayIsoLocal,
} from "../../lib/money";

const ACCOUNT_TYPES: Array<{ value: AccountItem["type"]; label: string }> = [
  { value: "BANK", label: "Conta bancária" },
  { value: "CASH", label: "Dinheiro" },
  { value: "WALLET", label: "Carteira digital" },
  { value: "SAVINGS", label: "Poupança / Reserva" },
  { value: "OTHER", label: "Outra" },
];

export function AccountsPage() {
  const { hideValues } = useUiPreferences();
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<"accounts" | "transfers">("accounts");
  const [error, setError] = useState<unknown>(null);
  const [success, setSuccess] = useState<string | null>(null);

  // Account modal state
  const [accModalOpen, setAccModalOpen] = useState(false);
  const [editingAcc, setEditingAcc] = useState<AccountItem | null>(null);
  const [accName, setAccName] = useState("");
  const [accType, setAccType] = useState<AccountItem["type"]>("BANK");
  const [accOpening, setAccOpening] = useState("0,00");
  const [accOpeningDate, setAccOpeningDate] = useState(todayIsoLocal());
  const [accColor, setAccColor] = useState("#0d6e5b");

  // Reconcile modal state
  const [reconcileAcc, setReconcileAcc] = useState<AccountItem | null>(null);
  const [recBalance, setRecBalance] = useState("");
  const [recDate, setRecDate] = useState(todayIsoLocal());
  const [recJustification, setRecJustification] = useState("");

  // Transfer modal state
  const [trModalOpen, setTrModalOpen] = useState(false);
  const [trFrom, setTrFrom] = useState("");
  const [trTo, setTrTo] = useState("");
  const [trAmount, setTrAmount] = useState("");
  const [trDate, setTrDate] = useState(todayIsoLocal());
  const [trNote, setTrNote] = useState("");
  const [trReallocate, setTrReallocate] = useState(false);

  const accountsQuery = useQuery({
    queryKey: ["accounts"],
    queryFn: () => financeApi.listAccounts(true),
  });

  const transfersQuery = useQuery({
    queryKey: ["transfers"],
    queryFn: financeApi.listTransfers,
  });

  const commandMutation = useMutation({
    mutationFn: ({
      command,
      payload,
      revs,
    }: {
      command: string;
      payload: Record<string, unknown>;
      revs?: Array<{ type: string; id: string; revision: string }>;
    }) => financeApi.executeCommand(command, payload, revs ?? []),
    onSuccess: async (res) => {
      setError(null);
      await invalidateAllFinancialQueries(queryClient);
      setSuccess(`Operação gravada no servidor (commit #${res.commitCursor ?? "—"}).`);
    },
    onError: (err) => {
      setSuccess(null);
      setError(err);
    },
  });

  const accounts = accountsQuery.data?.items ?? [];
  const activeAccounts = accounts.filter((a) => !a.archived);
  const accMap = new Map(accounts.map((a) => [a.id, a]));

  const openNewAccount = () => {
    setEditingAcc(null);
    setAccName("");
    setAccType("BANK");
    setAccOpening("0,00");
    setAccOpeningDate(todayIsoLocal());
    setAccColor("#0d6e5b");
    setAccModalOpen(true);
  };

  const openEditAccount = (acc: AccountItem) => {
    setEditingAcc(acc);
    setAccName(acc.name);
    setAccType(acc.type);
    setAccOpening(centsToInputValue(acc.openingBalanceCents));
    setAccOpeningDate(acc.openingDate);
    setAccColor(colorHexToCss(acc.colorHex));
    setAccModalOpen(true);
  };

  const submitAccount = (e: FormEvent) => {
    e.preventDefault();
    const cents = parseBrlToCentsString(accOpening, { allowNegative: true, allowZero: true });
    if (cents === null) {
      setError(new Error("Informe um saldo inicial válido (ex.: 1.250,00)."));
      return;
    }
    const payload = {
      id: editingAcc ? editingAcc.id : newClientUuid(),
      name: accName.trim(),
      type: accType,
      openingBalanceCents: cents,
      openingDate: accOpeningDate,
      colorHex: cssToColorHex(accColor),
      iconName: accType === "CASH" ? "wallet" : "account_balance",
    };
    const revs = editingAcc ? [{ type: "account", id: editingAcc.id, revision: editingAcc.revision }] : [];
    commandMutation.mutate(
      { command: editingAcc ? "account.update" : "account.create", payload, revs },
      { onSuccess: () => setAccModalOpen(false) },
    );
  };

  const submitReconcile = (e: FormEvent) => {
    e.preventDefault();
    if (!reconcileAcc) return;
    const cents = parseBrlToCentsString(recBalance, { allowNegative: true, allowZero: true });
    if (cents === null) {
      setError(new Error("Informe um saldo real válido."));
      return;
    }
    commandMutation.mutate(
      {
        command: "account.reconcile",
        payload: {
          accountId: reconcileAcc.id,
          adjustmentTransactionId: newClientUuid(),
          informedBalanceCents: cents,
          date: recDate,
          justification: recJustification.trim(),
        },
        revs: [{ type: "account", id: reconcileAcc.id, revision: reconcileAcc.revision }],
      },
      { onSuccess: () => setReconcileAcc(null) },
    );
  };

  const openNewTransfer = () => {
    setTrFrom(activeAccounts[0]?.id ?? "");
    setTrTo(activeAccounts[1]?.id ?? "");
    setTrAmount("");
    setTrDate(todayIsoLocal());
    setTrNote("");
    setTrReallocate(false);
    setTrModalOpen(true);
  };

  const submitTransfer = (e: FormEvent) => {
    e.preventDefault();
    const cents = parseBrlToCentsString(trAmount, { allowNegative: false, allowZero: false });
    if (cents === null) {
      setError(new Error("Informe um valor positivo para a transferência."));
      return;
    }
    const fromAcc = accMap.get(trFrom);
    const toAcc = accMap.get(trTo);
    const revs = [
      ...(fromAcc ? [{ type: "account", id: fromAcc.id, revision: fromAcc.revision }] : []),
      ...(toAcc ? [{ type: "account", id: toAcc.id, revision: toAcc.revision }] : []),
    ];
    commandMutation.mutate(
      {
        command: "transfer.create",
        payload: {
          id: newClientUuid(),
          outTransactionId: newClientUuid(),
          inTransactionId: newClientUuid(),
          fromAccountId: trFrom,
          toAccountId: trTo,
          amountCents: cents,
          date: trDate,
          note: trNote.trim() || null,
          reallocateReservationsIfNeeded: trReallocate,
        },
        revs,
      },
      { onSuccess: () => setTrModalOpen(false) },
    );
  };

  const deleteTransfer = (tr: TransferItem) => {
    commandMutation.mutate({
      command: "transfer.delete",
      payload: { id: tr.id },
      revs: [{ type: "transfer", id: tr.id, revision: tr.revision }],
    });
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Contas e Transferências"
        subtitle="Saldos reais, conciliação auditável e transferências neutras entre contas"
        actions={
          <>
            <button type="button" onClick={openNewTransfer} disabled={activeAccounts.length < 2} className={btnSecondary}>
              <ArrowLeftRight className="h-4 w-4" aria-hidden="true" />
              Nova transferência
            </button>
            <button type="button" onClick={openNewAccount} className={btnPrimary}>
              <Plus className="h-4 w-4" aria-hidden="true" />
              Nova conta
            </button>
          </>
        }
      />

      <ErrorBanner
        error={error ?? accountsQuery.error ?? transfersQuery.error}
        onDismiss={() => setError(null)}
        onReload={() => invalidateAllFinancialQueries(queryClient)}
      />
      <SuccessBanner message={success} onDismiss={() => setSuccess(null)} />

      {accountsQuery.data && (
        <div className="grid gap-4 sm:grid-cols-3">
          <KpiCard label="Saldo consolidado" value={formatCentsBrl(accountsQuery.data.totalBalanceCents, hideValues)} tone="brand" />
          <KpiCard label="Reservado em metas" value={formatCentsBrl(accountsQuery.data.totalReservedCents, hideValues)} />
          <KpiCard label="Saldo livre total" value={formatCentsBrl(accountsQuery.data.totalFreeBalanceCents, hideValues)} tone="positive" />
        </div>
      )}

      <div className="flex gap-2 border-b border-slate-200 dark:border-slate-800" role="tablist">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "accounts"}
          onClick={() => setTab("accounts")}
          className={`border-b-2 px-4 py-2 text-sm font-semibold ${
            tab === "accounts"
              ? "border-brand-600 text-brand-700 dark:text-brand-300"
              : "border-transparent text-slate-500 hover:text-slate-900 dark:text-slate-400"
          }`}
        >
          Contas ({accounts.length})
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "transfers"}
          onClick={() => setTab("transfers")}
          className={`border-b-2 px-4 py-2 text-sm font-semibold ${
            tab === "transfers"
              ? "border-brand-600 text-brand-700 dark:text-brand-300"
              : "border-transparent text-slate-500 hover:text-slate-900 dark:text-slate-400"
          }`}
        >
          Transferências ({transfersQuery.data?.items.length ?? 0})
        </button>
      </div>

      {tab === "accounts" ? (
        accounts.length === 0 ? (
          <EmptyState
            title="Nenhuma conta cadastrada"
            description="Cadastre suas contas bancárias, carteiras ou dinheiro para acompanhar saldos e lançamentos."
            action={
              <button type="button" onClick={openNewAccount} className={btnPrimary}>
                Criar primeira conta
              </button>
            }
          />
        ) : (
          <div className="grid gap-4 md:grid-cols-2">
            {accounts.map((acc) => (
              <article
                key={acc.id}
                className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900"
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="flex items-center gap-3">
                    <span
                      className="h-10 w-2 rounded-full"
                      style={{ backgroundColor: colorHexToCss(acc.colorHex) }}
                      aria-hidden="true"
                    />
                    <div>
                      <div className="flex items-center gap-2">
                        <h3 className="font-semibold text-slate-900 dark:text-slate-100">{acc.name}</h3>
                        {acc.archived && <Badge>Arquivada</Badge>}
                        {acc.hasNegativeFreeBalanceWarning && <Badge tone="warning">Livre negativo</Badge>}
                      </div>
                      <p className="text-xs text-slate-500 dark:text-slate-400">
                        {ACCOUNT_TYPES.find((t) => t.value === acc.type)?.label ?? acc.type} · Início{" "}
                        {formatDateBr(acc.openingDate)}
                      </p>
                    </div>
                  </div>
                  <p className="text-lg font-bold tabular-nums text-slate-900 dark:text-slate-50">
                    {formatCentsBrl(acc.currentBalanceCents, hideValues)}
                  </p>
                </div>

                <div className="mt-4 grid grid-cols-3 gap-2 rounded-xl bg-slate-50 p-3 text-xs dark:bg-slate-800/60">
                  <div>
                    <p className="text-slate-500 dark:text-slate-400">Inicial</p>
                    <p className="font-semibold tabular-nums">{formatCentsBrl(acc.openingBalanceCents, hideValues)}</p>
                  </div>
                  <div>
                    <p className="text-slate-500 dark:text-slate-400">Reservado</p>
                    <p className="font-semibold tabular-nums">{formatCentsBrl(acc.reservedCents, hideValues)}</p>
                  </div>
                  <div>
                    <p className="text-slate-500 dark:text-slate-400">Saldo livre</p>
                    <p className="font-semibold tabular-nums">{formatCentsBrl(acc.freeBalanceCents, hideValues)}</p>
                  </div>
                </div>

                <div className="mt-4 flex flex-wrap gap-2">
                  <button type="button" onClick={() => openEditAccount(acc)} className={btnSecondary}>
                    <Edit2 className="h-3.5 w-3.5" /> Editar
                  </button>
                  {!acc.archived && (
                    <button
                      type="button"
                      onClick={() => {
                        setReconcileAcc(acc);
                        setRecBalance(centsToInputValue(acc.currentBalanceCents));
                        setRecDate(todayIsoLocal());
                        setRecJustification("");
                      }}
                      className={btnSecondary}
                    >
                      <Scale className="h-3.5 w-3.5" /> Conciliar
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() =>
                      commandMutation.mutate({
                        command: acc.archived ? "account.unarchive" : "account.archive",
                        payload: { id: acc.id },
                        revs: [{ type: "account", id: acc.id, revision: acc.revision }],
                      })
                    }
                    className={btnSecondary}
                  >
                    {acc.archived ? <RotateCcw className="h-3.5 w-3.5" /> : <Archive className="h-3.5 w-3.5" />}
                    {acc.archived ? "Desarquivar" : "Arquivar"}
                  </button>
                </div>
              </article>
            ))}
          </div>
        )
      ) : (transfersQuery.data?.items.length ?? 0) === 0 ? (
        <EmptyState
          title="Nenhuma transferência registrada"
          description="Transferências movimentam saldo entre contas sem distorcer receitas ou despesas."
        />
      ) : (
        <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-200 bg-slate-50 text-xs uppercase text-slate-500 dark:border-slate-800 dark:bg-slate-800/60">
              <tr>
                <th className="px-4 py-3">Data</th>
                <th className="px-4 py-3">Origem → Destino</th>
                <th className="px-4 py-3">Observação</th>
                <th className="px-4 py-3 text-right">Valor</th>
                <th className="px-4 py-3 text-right">Ações</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {(transfersQuery.data?.items ?? []).map((tr) => (
                <tr key={tr.id}>
                  <td className="px-4 py-3 tabular-nums">{formatDateBr(tr.date)}</td>
                  <td className="px-4 py-3 font-medium">
                    {accMap.get(tr.fromAccountId)?.name ?? tr.fromAccountId} →{" "}
                    {accMap.get(tr.toAccountId)?.name ?? tr.toAccountId}
                  </td>
                  <td className="px-4 py-3 text-slate-500">{tr.note ?? "—"}</td>
                  <td className="px-4 py-3 text-right font-semibold tabular-nums">
                    {formatCentsBrl(tr.amountCents, hideValues)}
                  </td>
                  <td className="px-4 py-3 text-right">
                    <button
                      type="button"
                      onClick={() => deleteTransfer(tr)}
                      className={btnDanger}
                      aria-label={`Excluir transferência de ${formatCentsBrl(tr.amountCents)}`}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Account create/edit modal */}
      <Modal
        open={accModalOpen}
        title={editingAcc ? "Editar conta" : "Nova conta"}
        onClose={() => setAccModalOpen(false)}
      >
        <form onSubmit={submitAccount} className="space-y-4">
          <div>
            <label htmlFor="acc-name" className={labelCls}>Nome da conta</label>
            <input id="acc-name" required value={accName} onChange={(e) => setAccName(e.target.value)} className={inputCls} placeholder="Ex.: Nubank, Carteira" />
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="acc-type" className={labelCls}>Tipo</label>
              <select id="acc-type" value={accType} onChange={(e) => setAccType(e.target.value as AccountItem["type"])} className={inputCls}>
                {ACCOUNT_TYPES.map((t) => (
                  <option key={t.value} value={t.value}>{t.label}</option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="acc-open-date" className={labelCls}>Data do saldo inicial</label>
              <input id="acc-open-date" type="date" required value={accOpeningDate} onChange={(e) => setAccOpeningDate(e.target.value)} className={inputCls} />
            </div>
          </div>
          <div>
            <label htmlFor="acc-open-val" className={labelCls}>Saldo inicial (R$)</label>
            <input id="acc-open-val" required value={accOpening} onChange={(e) => setAccOpening(e.target.value)} className={inputCls} placeholder="0,00" />
          </div>
          <div>
            <span className={labelCls}>Cor de identificação</span>
            <ColorPicker value={accColor} onChange={setAccColor} />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setAccModalOpen(false)} className={btnSecondary}>Cancelar</button>
            <button type="submit" disabled={commandMutation.isPending} className={btnPrimary}>
              {commandMutation.isPending ? "Salvando..." : "Salvar conta"}
            </button>
          </div>
        </form>
      </Modal>

      {/* Reconcile modal */}
      <Modal
        open={Boolean(reconcileAcc)}
        title={`Conciliar saldo — ${reconcileAcc?.name ?? ""}`}
        onClose={() => setReconcileAcc(null)}
      >
        <form onSubmit={submitReconcile} className="space-y-4">
          <p className="text-xs text-slate-600 dark:text-slate-400">
            Cria um lançamento de ajuste de conciliação (<code>BALANCE_ADJUSTMENT</code>) que corrige o saldo sem distorcer receitas nem despesas.
          </p>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="rec-val" className={labelCls}>Saldo real informado (R$)</label>
              <input id="rec-val" required value={recBalance} onChange={(e) => setRecBalance(e.target.value)} className={inputCls} />
            </div>
            <div>
              <label htmlFor="rec-date" className={labelCls}>Data</label>
              <input id="rec-date" type="date" required value={recDate} onChange={(e) => setRecDate(e.target.value)} className={inputCls} />
            </div>
          </div>
          <div>
            <label htmlFor="rec-just" className={labelCls}>Justificativa obrigatória</label>
            <input id="rec-just" required value={recJustification} onChange={(e) => setRecJustification(e.target.value)} className={inputCls} placeholder="Ex.: Conferência extrato bancário" />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setReconcileAcc(null)} className={btnSecondary}>Cancelar</button>
            <button type="submit" disabled={commandMutation.isPending} className={btnPrimary}>Conciliar saldo</button>
          </div>
        </form>
      </Modal>

      {/* Transfer modal */}
      <Modal open={trModalOpen} title="Nova transferência entre contas" onClose={() => setTrModalOpen(false)}>
        <form onSubmit={submitTransfer} className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="tr-from" className={labelCls}>Conta de origem</label>
              <select id="tr-from" required value={trFrom} onChange={(e) => setTrFrom(e.target.value)} className={inputCls}>
                {activeAccounts.map((a) => (
                  <option key={a.id} value={a.id}>{a.name} ({formatCentsBrl(a.currentBalanceCents, hideValues)})</option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="tr-to" className={labelCls}>Conta de destino</label>
              <select id="tr-to" required value={trTo} onChange={(e) => setTrTo(e.target.value)} className={inputCls}>
                {activeAccounts.map((a) => (
                  <option key={a.id} value={a.id}>{a.name}</option>
                ))}
              </select>
            </div>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="tr-amount" className={labelCls}>Valor (R$)</label>
              <input id="tr-amount" required value={trAmount} onChange={(e) => setTrAmount(e.target.value)} className={inputCls} placeholder="100,00" />
            </div>
            <div>
              <label htmlFor="tr-date" className={labelCls}>Data</label>
              <input id="tr-date" type="date" required value={trDate} onChange={(e) => setTrDate(e.target.value)} className={inputCls} />
            </div>
          </div>
          <div>
            <label htmlFor="tr-note" className={labelCls}>Observação (opcional)</label>
            <input id="tr-note" value={trNote} onChange={(e) => setTrNote(e.target.value)} className={inputCls} />
          </div>
          <label className="flex items-center gap-2 text-xs text-slate-700 dark:text-slate-300">
            <input type="checkbox" checked={trReallocate} onChange={(e) => setTrReallocate(e.target.checked)} />
            Realocar automaticamente reservas de metas caso o saldo livre da conta de origem fique negativo
          </label>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setTrModalOpen(false)} className={btnSecondary}>Cancelar</button>
            <button type="submit" disabled={commandMutation.isPending} className={btnPrimary}>Registrar transferência</button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
