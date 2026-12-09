import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Archive, Edit2, Plus, Repeat, RotateCcw, Trash2 } from "lucide-react";

import { financeApi, invalidateAllFinancialQueries, type CategoryItem } from "../../api/financeApi";
import {
  Badge,
  ColorPicker,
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
import { colorHexToCss, cssToColorHex, newClientUuid } from "../../lib/money";

export function CategoriesPage() {
  const queryClient = useQueryClient();
  const [filterType, setFilterType] = useState<"EXPENSE" | "INCOME">("EXPENSE");
  const [error, setError] = useState<unknown>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<CategoryItem | null>(null);
  const [name, setName] = useState("");
  const [catType, setCatType] = useState<"EXPENSE" | "INCOME">("EXPENSE");
  const [color, setColor] = useState("#16a34a");

  const [reassignSource, setReassignSource] = useState<CategoryItem | null>(null);
  const [reassignTargetId, setReassignTargetId] = useState("");

  const catsQuery = useQuery({
    queryKey: ["categories"],
    queryFn: financeApi.listCategories,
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
      setSuccess(`Categoria atualizada (commit #${res.commitCursor ?? "—"}).`);
    },
    onError: (err) => {
      setSuccess(null);
      setError(err);
    },
  });

  const allCategories = catsQuery.data?.items ?? [];
  const filtered = allCategories.filter((c) => c.type === filterType);

  const openNew = () => {
    setEditing(null);
    setName("");
    setCatType(filterType);
    setColor(filterType === "INCOME" ? "#0d6e5b" : "#16a34a");
    setModalOpen(true);
  };

  const openEdit = (cat: CategoryItem) => {
    setEditing(cat);
    setName(cat.name);
    setCatType(cat.type);
    setColor(colorHexToCss(cat.colorHex));
    setModalOpen(true);
  };

  const submitForm = (e: FormEvent) => {
    e.preventDefault();
    commandMutation.mutate(
      {
        command: editing ? "category.update" : "category.create",
        payload: {
          id: editing ? editing.id : newClientUuid(),
          type: catType,
          name: name.trim(),
          colorHex: cssToColorHex(color),
          iconName: "category",
        },
        revs: editing ? [{ type: "category", id: editing.id, revision: editing.revision }] : [],
      },
      { onSuccess: () => setModalOpen(false) },
    );
  };

  const submitReassign = (e: FormEvent) => {
    e.preventDefault();
    if (!reassignSource || !reassignTargetId) return;
    const target = allCategories.find((c) => c.id === reassignTargetId);
    commandMutation.mutate(
      {
        command: "category.reassignAndDelete",
        payload: { id: reassignSource.id, reassignToCategoryId: reassignTargetId },
        revs: [
          { type: "category", id: reassignSource.id, revision: reassignSource.revision },
          ...(target ? [{ type: "category", id: target.id, revision: target.revision }] : []),
        ],
      },
      { onSuccess: () => setReassignSource(null) },
    );
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Categorias"
        subtitle="Classificação de receitas e despesas com proteção contra exclusão de categorias em uso"
        actions={
          <button type="button" onClick={openNew} className={btnPrimary}>
            <Plus className="h-4 w-4" aria-hidden="true" />
            Nova categoria
          </button>
        }
      />

      <ErrorBanner
        error={error ?? catsQuery.error}
        onDismiss={() => setError(null)}
        onReload={() => invalidateAllFinancialQueries(queryClient)}
      />
      <SuccessBanner message={success} onDismiss={() => setSuccess(null)} />

      <div className="flex gap-2 border-b border-slate-200 dark:border-slate-800" role="tablist">
        {(["EXPENSE", "INCOME"] as const).map((t) => (
          <button
            key={t}
            type="button"
            role="tab"
            aria-selected={filterType === t}
            onClick={() => setFilterType(t)}
            className={`border-b-2 px-4 py-2 text-sm font-semibold ${
              filterType === t
                ? "border-brand-600 text-brand-700 dark:text-brand-300"
                : "border-transparent text-slate-500 hover:text-slate-900 dark:text-slate-400"
            }`}
          >
            {t === "EXPENSE" ? "Despesas" : "Receitas"} ({allCategories.filter((c) => c.type === t).length})
          </button>
        ))}
      </div>

      {filtered.length === 0 ? (
        <EmptyState
          title="Nenhuma categoria deste tipo"
          description="Crie categorias para organizar seus lançamentos, compras no cartão e orçamentos."
          action={
            <button type="button" onClick={openNew} className={btnPrimary}>
              Criar categoria
            </button>
          }
        />
      ) : (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {filtered.map((cat) => {
            const otherActive = allCategories.filter((c) => c.type === cat.type && !c.archived && c.id !== cat.id);
            return (
              <div
                key={cat.id}
                className="flex flex-col justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900"
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2.5">
                    <span
                      className="h-4 w-4 rounded-full"
                      style={{ backgroundColor: colorHexToCss(cat.colorHex) }}
                      aria-hidden="true"
                    />
                    <span className="font-semibold text-slate-900 dark:text-slate-100">{cat.name}</span>
                  </div>
                  {cat.archived ? <Badge>Arquivada</Badge> : <Badge tone="success">Ativa</Badge>}
                </div>

                <div className="flex flex-wrap gap-1.5">
                  <button type="button" onClick={() => openEdit(cat)} className={btnSecondary}>
                    <Edit2 className="h-3.5 w-3.5" /> Editar
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      commandMutation.mutate({
                        command: cat.archived ? "category.unarchive" : "category.archive",
                        payload: { id: cat.id },
                        revs: [{ type: "category", id: cat.id, revision: cat.revision }],
                      })
                    }
                    className={btnSecondary}
                  >
                    {cat.archived ? <RotateCcw className="h-3.5 w-3.5" /> : <Archive className="h-3.5 w-3.5" />}
                    {cat.archived ? "Ativar" : "Arquivar"}
                  </button>
                  {otherActive.length > 0 && (
                    <button
                      type="button"
                      onClick={() => {
                        setReassignSource(cat);
                        setReassignTargetId(otherActive[0]?.id ?? "");
                      }}
                      className={btnSecondary}
                      title="Reassociar lançamentos para outra categoria e excluir"
                    >
                      <Repeat className="h-3.5 w-3.5" />
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() =>
                      commandMutation.mutate({
                        command: "category.delete",
                        payload: { id: cat.id },
                        revs: [{ type: "category", id: cat.id, revision: cat.revision }],
                      })
                    }
                    className={btnDanger}
                    aria-label={`Excluir categoria ${cat.name}`}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}

      <Modal open={modalOpen} title={editing ? "Editar categoria" : "Nova categoria"} onClose={() => setModalOpen(false)}>
        <form onSubmit={submitForm} className="space-y-4">
          {!editing && (
            <div>
              <label htmlFor="cat-type" className={labelCls}>Tipo</label>
              <select id="cat-type" value={catType} onChange={(e) => setCatType(e.target.value as "EXPENSE" | "INCOME")} className={inputCls}>
                <option value="EXPENSE">Despesa</option>
                <option value="INCOME">Receita</option>
              </select>
            </div>
          )}
          <div>
            <label htmlFor="cat-name" className={labelCls}>Nome</label>
            <input id="cat-name" required value={name} onChange={(e) => setName(e.target.value)} className={inputCls} placeholder="Ex.: Mercado, Salário" />
          </div>
          <div>
            <span className={labelCls}>Cor</span>
            <ColorPicker value={color} onChange={setColor} />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setModalOpen(false)} className={btnSecondary}>Cancelar</button>
            <button type="submit" disabled={commandMutation.isPending} className={btnPrimary}>Salvar categoria</button>
          </div>
        </form>
      </Modal>

      <Modal
        open={Boolean(reassignSource)}
        title={`Reassociar e excluir "${reassignSource?.name ?? ""}"`}
        onClose={() => setReassignSource(null)}
      >
        <form onSubmit={submitReassign} className="space-y-4">
          <p className="text-xs text-slate-600 dark:text-slate-400">
            Todos os lançamentos, compras no cartão, recorrências e orçamentos vinculados serão movidos atomicamente para a categoria selecionada antes da exclusão.
          </p>
          <div>
            <label htmlFor="re-target" className={labelCls}>Categoria de destino</label>
            <select id="re-target" required value={reassignTargetId} onChange={(e) => setReassignTargetId(e.target.value)} className={inputCls}>
              {allCategories
                .filter((c) => reassignSource && c.type === reassignSource.type && !c.archived && c.id !== reassignSource.id)
                .map((c) => (
                  <option key={c.id} value={c.id}>{c.name}</option>
                ))}
            </select>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setReassignSource(null)} className={btnSecondary}>Cancelar</button>
            <button type="submit" disabled={commandMutation.isPending} className={btnDanger}>Reassociar e excluir</button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
