import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Edit2, Plus, Search, Trash2 } from "lucide-react";

import {
  financeApi,
  invalidateAllFinancialQueries,
  type TransactionItem,
} from "../../api/financeApi";
import {
  Badge,
  EmptyState,
  ErrorBanner,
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
  formatCentsBrl,
  formatDateBr,
  newClientUuid,
  parseBrlToCentsString,
  todayIsoLocal,
} from "../../lib/money";

const TX_TYPE_LABELS: Record<TransactionItem["type"], string> = {
  RECEIPT: "Receita",
  DIRECT_EXPENSE: "Despesa direta",
  TRANSFER_OUT: "Transferência (saída)",
  TRANSFER_IN: "Transferência (entrada)",
  INVOICE_PAYMENT: "Pagamento de fatura",
  LOAN_DISBURSEMENT: "Entrada de empréstimo",
  LOAN_PAYMENT: "Pagamento de empréstimo",
  BALANCE_ADJUSTMENT: "Ajuste de conciliação",
};

export function TransactionsPage() {
  const { hideValues } = useUiPreferences();
  const queryClient = useQueryClient();

  const [q, setQ] = useState("");
  const [accountId, setAccountId] = useState("");
  const [categoryId, setCategoryId] = useState("");
  const [txTypeFilter, setTxTypeFilter] = useState("");
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [sort, setSort] = useState("DATE_DESC");
  const [offset, setOffset] = useState(0);
  const limit = 25;

  const [error, setError] = useState<unknown>(null);
  const [success, setSuccess] = useState<string | null>(null);

  // Create/Edit modal state
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<TransactionItem | null>(null);
  const [formType, setFormType] = useState<"DIRECT_EXPENSE" | "RECEIPT">("DIRECT_EXPENSE");
  const [desc, setDesc] = useState("");
  const [amount, setAmount] = useState("");
  const [formDate, setFormDate] = useState(todayIsoLocal());
  const [formAccId, setFormAccId] = useState("");
  const [formCatId, setFormCatId] = useState("");
  const [detail, setDetail] = useState("");
  const [promoteDetail, setPromoteDetail] = useState(false);
  const [note, setNote] = useState("");

  const accountsQuery = useQuery({ queryKey: ["accounts"], queryFn: () => financeApi.listAccounts(true) });
  const catsQuery = useQuery({ queryKey: ["categories"], queryFn: financeApi.listCategories });
  const txQuery = useQuery({
    queryKey: ["transactions", q, accountId, categoryId, txTypeFilter, startDate, endDate, sort, offset],
    queryFn: () =>
      financeApi.listTransactions({
        q: q || undefined,
        accountId: accountId || undefined,
        categoryId: categoryId || undefined,
        type: txTypeFilter || undefined,
        startDate: startDate || undefined,
        endDate: endDate || undefined,
        sort,
        limit,
        offset,
      }),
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
      setSuccess(`Movimentação salva no journal (commit #${res.commitCursor ?? "—"}).`);
    },
    onError: (err) => {
      setSuccess(null);
      setError(err);
    },
  });

  const accounts = accountsQuery.data?.items ?? [];
  const activeAccounts = accounts.filter((a) => !a.archived);
  const categories = catsQuery.data?.items ?? [];
  const accMap = new Map(accounts.map((a) => [a.id, a]));
  const catMap = new Map(categories.map((c) => [c.id, c]));

  const matchingCats = categories.filter(
    (c) => !c.archived && c.type === (formType === "RECEIPT" ? "INCOME" : "EXPENSE"),
  );

  const openNew = () => {
    setEditing(null);
    setFormType("DIRECT_EXPENSE");
    setDesc("");
    setAmount("");
    setFormDate(todayIsoLocal());
    setFormAccId(activeAccounts[0]?.id ?? "");
    const firstExp = categories.find((c) => !c.archived && c.type === "EXPENSE");
    setFormCatId(firstExp?.id ?? "");
    setDetail("");
    setPromoteDetail(false);
    setNote("");
    setModalOpen(true);
  };

  const openEdit = (tx: TransactionItem) => {
    setEditing(tx);
    setFormType(tx.type === "RECEIPT" ? "RECEIPT" : "DIRECT_EXPENSE");
    setDesc(tx.description);
    setAmount(centsToInputValue(tx.amountCents));
    setFormDate(tx.date);
    setFormAccId(tx.accountId);
    setFormCatId(tx.categoryId ?? "");
    setDetail(tx.detail ?? "");
    setPromoteDetail(false);
    setNote(tx.note ?? "");
    setModalOpen(true);
  };

  const submitForm = (e: FormEvent) => {
    e.preventDefault();
    const cents = parseBrlToCentsString(amount, { allowNegative: false, allowZero: false });
    if (cents === null) {
      setError(new Error("Informe um valor monetário positivo válido (ex.: 45,90)."));
      return;
    }
    const acc = accMap.get(formAccId);
    const cat = catMap.get(formCatId);
    const revs = [
      ...(editing ? [{ type: "transaction", id: editing.id, revision: editing.revision }] : []),
      ...(acc ? [{ type: "account", id: acc.id, revision: acc.revision }] : []),
      ...(cat ? [{ type: "category", id: cat.id, revision: cat.revision }] : []),
    ];
    commandMutation.mutate(
      {
        command: editing ? "directTransaction.update" : "directTransaction.create",
        payload: {
          id: editing ? editing.id : newClientUuid(),
          type: formType,
          description: desc.trim(),
          amountCents: cents,
          categoryId: formCatId,
          detail: detail.trim() || null,
          promoteDetailToCategory: promoteDetail,
          promotedCategoryId: promoteDetail ? newClientUuid() : null,
          date: formDate,
          time: null,
          accountId: formAccId,
          note: note.trim() || null,
        },
        revs,
      },
      { onSuccess: () => setModalOpen(false) },
    );
  };

  const canEditDirect = (tx: TransactionItem) =>
    (tx.type === "RECEIPT" || tx.type === "DIRECT_EXPENSE") && (!tx.sourceType || tx.sourceType === "RECURRING");

  const canDeleteDirect = (tx: TransactionItem) =>
    tx.type === "RECEIPT" || tx.type === "DIRECT_EXPENSE" || tx.type === "BALANCE_ADJUSTMENT";

  const items = txQuery.data?.items ?? [];
  const totalCount = txQuery.data?.totalCount ?? 0;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Lançamentos"
        subtitle="Receitas, despesas diretas e histórico auditável de movimentações em conta"
        actions={
          <button
            type="button"
            onClick={openNew}
            disabled={activeAccounts.length === 0 || categories.filter((c) => !c.archived).length === 0}
            className={btnPrimary}
          >
            <Plus className="h-4 w-4" aria-hidden="true" />
            Novo lançamento
          </button>
        }
      />

      <ErrorBanner
        error={error ?? txQuery.error}
        onDismiss={() => setError(null)}
        onReload={() => invalidateAllFinancialQueries(queryClient)}
      />
      <SuccessBanner message={success} onDismiss={() => setSuccess(null)} />

      {/* Filters */}
      <div className="grid gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900 sm:grid-cols-2 lg:grid-cols-6">
        <div className="relative lg:col-span-2">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
          <input
            aria-label="Buscar lançamentos"
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setOffset(0);
            }}
            placeholder="Buscar descrição, detalhe ou nota..."
            className={`${inputCls} pl-9`}
          />
        </div>
        <select
          aria-label="Filtrar por conta"
          value={accountId}
          onChange={(e) => {
            setAccountId(e.target.value);
            setOffset(0);
          }}
          className={inputCls}
        >
          <option value="">Todas as contas</option>
          {accounts.map((a) => (
            <option key={a.id} value={a.id}>{a.name}</option>
          ))}
        </select>
        <select
          aria-label="Filtrar por categoria"
          value={categoryId}
          onChange={(e) => {
            setCategoryId(e.target.value);
            setOffset(0);
          }}
          className={inputCls}
        >
          <option value="">Todas as categorias</option>
          {categories.map((c) => (
            <option key={c.id} value={c.id}>{c.name}</option>
          ))}
        </select>
        <select
          aria-label="Filtrar por tipo"
          value={txTypeFilter}
          onChange={(e) => {
            setTxTypeFilter(e.target.value);
            setOffset(0);
          }}
          className={inputCls}
        >
          <option value="">Todos os tipos</option>
          {Object.entries(TX_TYPE_LABELS).map(([val, lbl]) => (
            <option key={val} value={val}>{lbl}</option>
          ))}
        </select>
        <select aria-label="Ordenação" value={sort} onChange={(e) => setSort(e.target.value)} className={inputCls}>
          <option value="DATE_DESC">Mais recentes</option>
          <option value="DATE_ASC">Mais antigos</option>
          <option value="AMOUNT_DESC">Maior valor</option>
          <option value="AMOUNT_ASC">Menor valor</option>
        </select>
        <input
          aria-label="Data inicial"
          type="date"
          value={startDate}
          onChange={(e) => {
            setStartDate(e.target.value);
            setOffset(0);
          }}
          className={inputCls}
        />
        <input
          aria-label="Data final"
          type="date"
          value={endDate}
          onChange={(e) => {
            setEndDate(e.target.value);
            setOffset(0);
          }}
          className={inputCls}
        />
        <div className="flex items-center justify-between text-xs text-slate-600 dark:text-slate-400 lg:col-span-4">
          <span>
            {totalCount} registro(s) encontrado(s) · Soma filtrada:{" "}
            <strong className="tabular-nums">{formatCentsBrl(txQuery.data?.totalAmountCents, hideValues)}</strong>
          </span>
        </div>
      </div>

      {items.length === 0 ? (
        <EmptyState
          title="Nenhum lançamento encontrado"
          description="Crie receitas ou despesas diretas ou ajuste os filtros acima."
        />
      ) : (
        <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white shadow-sm dark:border-slate-800 dark:bg-slate-900">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-200 bg-slate-50 text-xs uppercase text-slate-500 dark:border-slate-800 dark:bg-slate-800/60">
              <tr>
                <th className="px-4 py-3">Data</th>
                <th className="px-4 py-3">Descrição</th>
                <th className="px-4 py-3">Conta</th>
                <th className="px-4 py-3">Categoria / Origem</th>
                <th className="px-4 py-3 text-right">Valor</th>
                <th className="px-4 py-3 text-right">Ações</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {items.map((tx) => (
                <tr key={tx.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/30">
                  <td className="whitespace-nowrap px-4 py-3 tabular-nums">{formatDateBr(tx.date)}</td>
                  <td className="px-4 py-3">
                    <p className="font-medium text-slate-900 dark:text-slate-100">{tx.description}</p>
                    {(tx.detail || tx.note) && (
                      <p className="text-xs text-slate-500">{[tx.detail, tx.note].filter(Boolean).join(" · ")}</p>
                    )}
                  </td>
                  <td className="px-4 py-3 text-slate-600 dark:text-slate-300">
                    {accMap.get(tx.accountId)?.name ?? "—"}
                  </td>
                  <td className="px-4 py-3">
                    {tx.categoryId ? (
                      <Badge>{catMap.get(tx.categoryId)?.name ?? "Categoria"}</Badge>
                    ) : (
                      <Badge tone="info">{TX_TYPE_LABELS[tx.type]}</Badge>
                    )}
                  </td>
                  <td
                    className={`whitespace-nowrap px-4 py-3 text-right font-semibold tabular-nums ${
                      tx.direction === "IN"
                        ? "text-emerald-600 dark:text-emerald-400"
                        : "text-rose-600 dark:text-rose-400"
                    }`}
                  >
                    {tx.direction === "IN" ? "+" : "-"}
                    {formatCentsBrl(tx.amountCents, hideValues)}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-right">
                    <div className="inline-flex gap-1.5">
                      {canEditDirect(tx) && (
                        <button type="button" onClick={() => openEdit(tx)} className={btnSecondary} aria-label={`Editar ${tx.description}`}>
                          <Edit2 className="h-3.5 w-3.5" />
                        </button>
                      )}
                      {canDeleteDirect(tx) ? (
                        <button
                          type="button"
                          onClick={() =>
                            commandMutation.mutate({
                              command: "directTransaction.delete",
                              payload: { id: tx.id },
                              revs: [{ type: "transaction", id: tx.id, revision: tx.revision }],
                            })
                          }
                          className={btnDanger}
                          aria-label={`Excluir ${tx.description}`}
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      ) : (
                        <span className="text-xs text-slate-400">Origem</span>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>

          {totalCount > limit && (
            <div className="flex items-center justify-between border-t border-slate-200 px-4 py-3 text-xs dark:border-slate-800">
              <span>
                Mostrando {offset + 1}–{Math.min(offset + limit, totalCount)} de {totalCount}
              </span>
              <div className="flex gap-2">
                <button type="button" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - limit))} className={btnSecondary}>
                  Anterior
                </button>
                <button type="button" disabled={offset + limit >= totalCount} onClick={() => setOffset(offset + limit)} className={btnSecondary}>
                  Próxima
                </button>
              </div>
            </div>
          )}
        </div>
      )}

      <Modal
        open={modalOpen}
        title={editing ? "Editar lançamento direto" : "Novo lançamento direto"}
        onClose={() => setModalOpen(false)}
      >
        <form onSubmit={submitForm} className="space-y-4">
          <div className="grid grid-cols-2 gap-2">
            {(["DIRECT_EXPENSE", "RECEIPT"] as const).map((t) => (
              <button
                key={t}
                type="button"
                onClick={() => {
                  setFormType(t);
                  const first = categories.find((c) => !c.archived && c.type === (t === "RECEIPT" ? "INCOME" : "EXPENSE"));
                  setFormCatId(first?.id ?? "");
                }}
                className={`rounded-xl border py-2 text-sm font-semibold ${
                  formType === t
                    ? "border-brand-600 bg-brand-50 text-brand-700 dark:bg-brand-900/40 dark:text-brand-200"
                    : "border-slate-200 dark:border-slate-700"
                }`}
              >
                {t === "DIRECT_EXPENSE" ? "Despesa" : "Receita"}
              </button>
            ))}
          </div>

          <div>
            <label htmlFor="tx-desc" className={labelCls}>Descrição</label>
            <input id="tx-desc" required value={desc} onChange={(e) => setDesc(e.target.value)} className={inputCls} placeholder="Ex.: Supermercado, Salário" />
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="tx-amount" className={labelCls}>Valor (R$)</label>
              <input id="tx-amount" required value={amount} onChange={(e) => setAmount(e.target.value)} className={inputCls} placeholder="0,00" />
            </div>
            <div>
              <label htmlFor="tx-date" className={labelCls}>Data</label>
              <input id="tx-date" type="date" required value={formDate} onChange={(e) => setFormDate(e.target.value)} className={inputCls} />
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="tx-acc" className={labelCls}>Conta</label>
              <select id="tx-acc" required value={formAccId} onChange={(e) => setFormAccId(e.target.value)} className={inputCls}>
                {activeAccounts.map((a) => (
                  <option key={a.id} value={a.id}>{a.name}</option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="tx-cat" className={labelCls}>Categoria</label>
              <select id="tx-cat" required value={formCatId} onChange={(e) => setFormCatId(e.target.value)} className={inputCls}>
                {matchingCats.map((c) => (
                  <option key={c.id} value={c.id}>{c.name}</option>
                ))}
              </select>
            </div>
          </div>

          <div>
            <label htmlFor="tx-detail" className={labelCls}>Detalhe / Subcategoria (opcional)</label>
            <input id="tx-detail" value={detail} onChange={(e) => setDetail(e.target.value)} className={inputCls} placeholder="Ex.: Hortifruti" />
            {detail.trim().length > 0 && (
              <label className="mt-2 flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300">
                <input type="checkbox" checked={promoteDetail} onChange={(e) => setPromoteDetail(e.target.checked)} />
                Promover este detalhe para uma nova categoria definitiva
              </label>
            )}
          </div>

          <div>
            <label htmlFor="tx-note" className={labelCls}>Observação (opcional)</label>
            <input id="tx-note" value={note} onChange={(e) => setNote(e.target.value)} className={inputCls} />
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setModalOpen(false)} className={btnSecondary}>Cancelar</button>
            <button type="submit" disabled={commandMutation.isPending} className={btnPrimary}>
              {commandMutation.isPending ? "Salvando..." : "Salvar lançamento"}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
