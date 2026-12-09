import { useMemo, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Calendar,
  Check,
  Edit3,
  Eye,
  Pause,
  Play,
  Plus,
  RotateCcw,
  SkipForward,
  Trash2,
  Undo2,
} from "lucide-react";

import {
  financeApi,
  invalidateAllFinancialQueries,
  type BusinessDayAdjustment,
  type HolidayCalendar,
  type RecurringFrequency,
  type RecurringOccurrenceItem,
  type RecurringRuleItem,
  type RecurringScheduleMode,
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

const WEEKDAY_SHORT_PT = ["Dom", "Seg", "Ter", "Qua", "Qui", "Sex", "Sáb"];

function weekdayShortPt(iso: string): string {
  const parts = iso.slice(0, 10).split("-").map((v) => Number.parseInt(v, 10));
  if (parts.length !== 3 || parts.some((n) => Number.isNaN(n))) return "";
  const [y, m, d] = parts;
  const idx = new Date(Date.UTC(y!, m! - 1, d!)).getUTCDay();
  return WEEKDAY_SHORT_PT[idx] ?? "";
}

function isWeekendIso(iso: string): boolean {
  const parts = iso.slice(0, 10).split("-").map((v) => Number.parseInt(v, 10));
  if (parts.length !== 3 || parts.some((n) => Number.isNaN(n))) return false;
  const [y, m, d] = parts;
  const dow = new Date(Date.UTC(y!, m! - 1, d!)).getUTCDay();
  return dow === 0 || dow === 6;
}

function formatFrequencyLabel(rule: RecurringRuleItem): string {
  const n = rule.intervalValue;
  if (rule.frequency === "MONTHLY") return n === 1 ? "Mensal" : `A cada ${n} meses`;
  if (rule.frequency === "WEEKLY") return n === 1 ? "Semanal" : `A cada ${n} semanas`;
  if (rule.frequency === "YEARLY") return n === 1 ? "Anual" : `A cada ${n} anos`;
  return n === 1 ? "Diária" : `A cada ${n} dias`;
}

function formatSchedulePolicyLabel(rule: RecurringRuleItem): string {
  const mode = rule.scheduleMode ?? "FIXED_DAY";
  const adj = rule.businessDayAdjustment ?? "NONE";
  const cal = rule.holidayCalendar ?? "BR_NATIONAL";
  const calSuffix =
    cal === "BR_BANKING" ? " (FEBRABAN)" : cal === "NONE" ? " (seg–sex)" : " (feriados BR)";
  if (mode === "NTH_BUSINESS_DAY") {
    return `${rule.businessDayIndex ?? 1}º dia útil${calSuffix}`;
  }
  if (mode === "LAST_BUSINESS_DAY") {
    return `Último dia útil${calSuffix}`;
  }
  if (adj === "NEXT_BUSINESS_DAY") return `Dia fixo → próximo dia útil${calSuffix}`;
  if (adj === "PREVIOUS_BUSINESS_DAY") return `Dia fixo → dia útil anterior${calSuffix}`;
  return "Dia fixo";
}

export function RecurringPage() {
  const { hideValues } = useUiPreferences();
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<"occurrences" | "rules">("occurrences");
  const [error, setError] = useState<unknown>(null);
  const [success, setSuccess] = useState<string | null>(null);

  // Filters on Occurrences tab
  const [filterRuleId, setFilterRuleId] = useState<string>("ALL");
  const [filterStatus, setFilterStatus] = useState<"ALL" | "PLANNED" | "REALIZED" | "IGNORED">("ALL");

  // Create / Edit rule modal
  const [ruleModalOpen, setRuleModalOpen] = useState(false);
  const [editingRule, setEditingRule] = useState<RecurringRuleItem | null>(null);
  const [rType, setRType] = useState<"EXPENSE" | "INCOME">("EXPENSE");
  const [rMethod, setRMethod] = useState<"ACCOUNT" | "CREDIT_CARD">("ACCOUNT");
  const [rDesc, setRDesc] = useState("");
  const [rAmt, setRAmt] = useState("");
  const [rCatId, setRCatId] = useState("");
  const [rAccId, setRAccId] = useState("");
  const [rCardId, setRCardId] = useState("");
  const [rFreq, setRFreq] = useState<RecurringFrequency>("MONTHLY");
  const [rInterval, setRInterval] = useState("1");
  const [rStart, setRStart] = useState(todayIsoLocal());
  const [rEnd, setREnd] = useState("");
  const [rDetail, setRDetail] = useState("");
  const [rNote, setRNote] = useState("");
  const [rScheduleMode, setRScheduleMode] = useState<RecurringScheduleMode>("FIXED_DAY");
  const [rBdAdjustment, setRBdAdjustment] = useState<BusinessDayAdjustment>("NONE");
  const [rBdIndex, setRBdIndex] = useState("5");
  const [rHolidayCal, setRHolidayCal] = useState<HolidayCalendar>("BR_NATIONAL");

  // Delete rule modal (2 modes)
  const [deleteRuleTarget, setDeleteRuleTarget] = useState<RecurringRuleItem | null>(null);
  const [deleteMode, setDeleteMode] = useState<"KEEP_HISTORY" | "DELETE_ALL_HISTORY">("KEEP_HISTORY");
  const [confirmDeleteHistory, setConfirmDeleteHistory] = useState(false);

  // Confirm occurrence modal
  const [confirmOcc, setConfirmOcc] = useState<RecurringOccurrenceItem | null>(null);
  const [confAmt, setConfAmt] = useState("");
  const [confDate, setConfDate] = useState(todayIsoLocal());
  const [confDesc, setConfDesc] = useState("");

  // Edit single occurrence modal
  const [editOcc, setEditOcc] = useState<RecurringOccurrenceItem | null>(null);
  const [editOccAmt, setEditOccAmt] = useState("");
  const [editOccDate, setEditOccDate] = useState("");
  const [editOccDesc, setEditOccDesc] = useState("");
  const [editOccNote, setEditOccNote] = useState("");

  // Revert confirmed occurrence modal
  const [revertOccTarget, setRevertOccTarget] = useState<RecurringOccurrenceItem | null>(null);

  const recQuery = useQuery({ queryKey: ["recurring-rules"], queryFn: financeApi.listRecurringRules });
  const accQuery = useQuery({ queryKey: ["accounts"], queryFn: () => financeApi.listAccounts(true) });
  const catQuery = useQuery({ queryKey: ["categories"], queryFn: financeApi.listCategories });
  const cardQuery = useQuery({ queryKey: ["credit-cards"], queryFn: financeApi.listCreditCards });

  const serverToday = recQuery.data?.asOfDate ?? todayIsoLocal();
  const horizonEndDate = recQuery.data?.horizonEndDate ?? null;
  const horizonMonths = recQuery.data?.horizonMonths ?? 12;

  const commandMutation = useMutation({
    mutationFn: ({
      command,
      payload,
      revs,
    }: {
      command: string;
      payload: Record<string, unknown>;
      revs?: Array<{ type: string; id: string; revision: string }>;
      successMessage?: string;
    }) => financeApi.executeCommand(command, payload, revs ?? []),
    onSuccess: async (res, vars) => {
      setError(null);
      await invalidateAllFinancialQueries(queryClient);
      const occChanges = res.changes.filter((c) => c.type === "recurring_occurrence" && !c.deleted).length;
      if (vars.successMessage) {
        setSuccess(`${vars.successMessage} (commit #${res.commitCursor ?? "—"}).`);
      } else if (vars.command === "recurringRule.create" && occChanges > 0) {
        setSuccess(
          `Recorrência criada e ${occChanges} ocorrência(s) gerada(s) automaticamente (commit #${res.commitCursor ?? "—"}).`,
        );
      } else {
        setSuccess(`Recorrência atualizada (commit #${res.commitCursor ?? "—"}).`);
      }
    },
    onError: (err) => {
      setSuccess(null);
      setError(err);
    },
  });

  const rules = recQuery.data?.rules ?? [];
  const occurrences = recQuery.data?.occurrences ?? [];
  const ruleMap = useMemo(() => new Map(rules.map((r) => [r.id, r])), [rules]);
  const activeAccounts = (accQuery.data?.items ?? []).filter((a) => !a.archived);
  const allAccountsById = useMemo(
    () => new Map((accQuery.data?.items ?? []).map((a) => [a.id, a])),
    [accQuery.data?.items],
  );
  const activeCards = (cardQuery.data?.items ?? []).filter((c) => !c.archived);
  const allCardsById = useMemo(
    () => new Map((cardQuery.data?.items ?? []).map((c) => [c.id, c])),
    [cardQuery.data?.items],
  );
  const categories = (catQuery.data?.items ?? []).filter((c) => !c.archived);
  const allCategoriesById = useMemo(
    () => new Map((catQuery.data?.items ?? []).map((c) => [c.id, c])),
    [catQuery.data?.items],
  );
  const matchingCats = categories.filter((c) => c.type === rType);

  const occStatsByRule = useMemo(() => {
    const map = new Map<string, { planned: number; realized: number; ignored: number; total: number }>();
    for (const o of occurrences) {
      const cur = map.get(o.ruleId) ?? { planned: 0, realized: 0, ignored: 0, total: 0 };
      cur.total += 1;
      if (o.status === "PLANNED") cur.planned += 1;
      else if (o.status === "REALIZED") cur.realized += 1;
      else cur.ignored += 1;
      map.set(o.ruleId, cur);
    }
    return map;
  }, [occurrences]);

  const filteredOccurrences = useMemo(() => {
    return occurrences.filter((occ) => {
      if (filterRuleId !== "ALL" && occ.ruleId !== filterRuleId) return false;
      if (filterStatus === "PLANNED" && occ.status !== "PLANNED") return false;
      if (filterStatus === "REALIZED" && occ.status !== "REALIZED") return false;
      if (filterStatus === "IGNORED" && occ.status !== "SKIPPED" && occ.status !== "CANCELLED") return false;
      return true;
    });
  }, [occurrences, filterRuleId, filterStatus]);

  const supportsBusinessDayMode = rFreq === "MONTHLY" || rFreq === "YEARLY";

  const openNewRule = () => {
    setEditingRule(null);
    setRType("EXPENSE");
    setRMethod("ACCOUNT");
    setRDesc("");
    setRAmt("");
    setRCatId(categories.find((c) => c.type === "EXPENSE")?.id ?? "");
    setRAccId(activeAccounts[0]?.id ?? "");
    setRCardId(activeCards[0]?.id ?? "");
    setRFreq("MONTHLY");
    setRInterval("1");
    setRStart(serverToday);
    setREnd("");
    setRDetail("");
    setRNote("");
    setRScheduleMode("FIXED_DAY");
    setRBdAdjustment("NONE");
    setRBdIndex("5");
    setRHolidayCal("BR_NATIONAL");
    setRuleModalOpen(true);
  };

  const openEditRule = (rule: RecurringRuleItem) => {
    setEditingRule(rule);
    setRType(rule.type);
    setRMethod(rule.paymentMethod);
    setRDesc(rule.description);
    setRAmt(centsToInputValue(rule.expectedAmountCents));
    setRCatId(rule.categoryId);
    setRAccId(rule.accountId ?? activeAccounts[0]?.id ?? "");
    setRCardId(rule.cardId ?? activeCards[0]?.id ?? "");
    setRFreq(rule.frequency);
    setRInterval(String(rule.intervalValue));
    setRStart(rule.startDate);
    setREnd(rule.endDate ?? "");
    setRDetail(rule.detail ?? "");
    setRNote(rule.note ?? "");
    setRScheduleMode(rule.scheduleMode ?? "FIXED_DAY");
    setRBdAdjustment(rule.businessDayAdjustment ?? "NONE");
    setRBdIndex(String(rule.businessDayIndex ?? 5));
    setRHolidayCal(rule.holidayCalendar ?? "BR_NATIONAL");
    setRuleModalOpen(true);
  };

  const submitRule = (e: FormEvent) => {
    e.preventDefault();
    const cents = parseBrlToCentsString(rAmt, { allowNegative: false, allowZero: false });
    if (!cents) {
      setError(new Error("Informe um valor previsto positivo."));
      return;
    }
    const parsedInterval = Number.parseInt(rInterval, 10);
    if (!Number.isFinite(parsedInterval) || parsedInterval < 1) {
      setError(new Error("O intervalo deve ser um número inteiro maior ou igual a 1."));
      return;
    }
    const effectiveMode: RecurringScheduleMode = supportsBusinessDayMode ? rScheduleMode : "FIXED_DAY";
    const parsedBdIndex =
      effectiveMode === "NTH_BUSINESS_DAY" ? Number.parseInt(rBdIndex, 10) : null;
    if (effectiveMode === "NTH_BUSINESS_DAY" && (!parsedBdIndex || parsedBdIndex < 1 || parsedBdIndex > 23)) {
      setError(new Error("Informe o dia útil entre 1 e 23."));
      return;
    }

    const basePayload: Record<string, unknown> = {
      id: editingRule ? editingRule.id : newClientUuid(),
      type: rType,
      paymentMethod: rMethod,
      description: rDesc.trim(),
      expectedAmountCents: cents,
      categoryId: rCatId,
      detail: rDetail.trim() || null,
      accountId: rMethod === "ACCOUNT" ? rAccId : null,
      cardId: rMethod === "CREDIT_CARD" ? rCardId : null,
      frequency: rFreq,
      intervalValue: parsedInterval,
      startDate: rStart,
      endDate: rEnd.trim() || null,
      active: editingRule ? editingRule.active : true,
      note: rNote.trim() || null,
      scheduleMode: effectiveMode,
      businessDayAdjustment: effectiveMode === "FIXED_DAY" ? rBdAdjustment : "NONE",
      businessDayIndex: parsedBdIndex,
      holidayCalendar: rHolidayCal,
      autoGenerateOccurrences: true,
      horizonMonths: 12,
    };

    if (editingRule) {
      basePayload.applyToAllPending = true;
      const cat = allCategoriesById.get(rCatId);
      const revs: Array<{ type: string; id: string; revision: string }> = [
        { type: "recurring_rule", id: editingRule.id, revision: editingRule.revision },
      ];
      if (cat) revs.push({ type: "category", id: cat.id, revision: cat.revision });
      commandMutation.mutate(
        {
          command: "recurringRule.update",
          payload: basePayload,
          revs,
          successMessage: "Regra atualizada e ocorrências pendentes sincronizadas",
        },
        { onSuccess: () => setRuleModalOpen(false) },
      );
    } else {
      commandMutation.mutate(
        {
          command: "recurringRule.create",
          payload: basePayload,
        },
        {
          onSuccess: () => {
            setRuleModalOpen(false);
            setTab("occurrences");
          },
        },
      );
    }
  };

  const openDeleteRule = (rule: RecurringRuleItem) => {
    setDeleteRuleTarget(rule);
    setDeleteMode("KEEP_HISTORY");
    setConfirmDeleteHistory(false);
  };

  const submitDeleteRule = (e: FormEvent) => {
    e.preventDefault();
    if (!deleteRuleTarget) return;
    if (deleteMode === "DELETE_ALL_HISTORY" && !confirmDeleteHistory) {
      setError(new Error("Confirme explicitamente a exclusão do histórico financeiro."));
      return;
    }
    commandMutation.mutate(
      {
        command: "recurringRule.delete",
        payload: {
          id: deleteRuleTarget.id,
          mode: deleteMode,
          confirmDeleteHistory: deleteMode === "DELETE_ALL_HISTORY" ? confirmDeleteHistory : false,
        },
        revs: [{ type: "recurring_rule", id: deleteRuleTarget.id, revision: deleteRuleTarget.revision }],
        successMessage:
          deleteMode === "DELETE_ALL_HISTORY"
            ? "Regra e histórico financeiro excluídos com segurança"
            : "Regra e ocorrências pendentes excluídas (histórico confirmado preservado)",
      },
      {
        onSuccess: () => {
          if (filterRuleId === deleteRuleTarget.id) setFilterRuleId("ALL");
          setDeleteRuleTarget(null);
        },
      },
    );
  };

  const submitConfirm = (e: FormEvent) => {
    e.preventDefault();
    if (!confirmOcc) return;
    const rule = ruleMap.get(confirmOcc.ruleId);
    const cents = parseBrlToCentsString(confAmt, { allowNegative: false, allowZero: false });
    if (!cents) {
      setError(new Error("Valor inválido."));
      return;
    }
    commandMutation.mutate(
      {
        command: "recurringOccurrence.confirm",
        payload: {
          occurrenceId: confirmOcc.id,
          ruleId: confirmOcc.ruleId,
          actualAmountCents: cents,
          actualDate: confDate,
          overrideDescription: confDesc.trim() || undefined,
          createdTransactionId: rule?.paymentMethod === "ACCOUNT" ? newClientUuid() : undefined,
          createdPurchaseId: rule?.paymentMethod === "CREDIT_CARD" ? newClientUuid() : undefined,
          createdInstallmentId: rule?.paymentMethod === "CREDIT_CARD" ? newClientUuid() : undefined,
        },
        revs: [
          { type: "recurring_occurrence", id: confirmOcc.id, revision: confirmOcc.revision },
          ...(rule ? [{ type: "recurring_rule", id: rule.id, revision: rule.revision }] : []),
        ],
        successMessage: "Ocorrência confirmada e lançamento registrado",
      },
      { onSuccess: () => setConfirmOcc(null) },
    );
  };

  const openEditOccurrence = (occ: RecurringOccurrenceItem) => {
    const rule = ruleMap.get(occ.ruleId);
    setEditOcc(occ);
    setEditOccAmt(centsToInputValue(occ.plannedAmountCents));
    setEditOccDate(occ.effectiveDate);
    setEditOccDesc(occ.overrideDescription ?? rule?.description ?? "");
    setEditOccNote(occ.overrideNote ?? "");
  };

  const submitEditOccurrence = (e: FormEvent) => {
    e.preventDefault();
    if (!editOcc) return;
    const rule = ruleMap.get(editOcc.ruleId);
    const cents = parseBrlToCentsString(editOccAmt, { allowNegative: false, allowZero: false });
    if (!cents) {
      setError(new Error("Informe um valor previsto positivo."));
      return;
    }
    const cleanDesc = editOccDesc.trim();
    const overrideDesc = rule && cleanDesc === rule.description ? null : cleanDesc || null;
    commandMutation.mutate(
      {
        command: "recurringOccurrence.update",
        payload: {
          occurrenceId: editOcc.id,
          effectiveDate: editOccDate,
          plannedAmountCents: cents,
          status: editOcc.status,
          overrideDescription: overrideDesc,
          overrideNote: editOccNote.trim() || null,
        },
        revs: [{ type: "recurring_occurrence", id: editOcc.id, revision: editOcc.revision }],
        successMessage: "Ocorrência individual atualizada",
      },
      { onSuccess: () => setEditOcc(null) },
    );
  };

  const updateOccurrenceStatus = (
    occ: RecurringOccurrenceItem,
    nextStatus: "PLANNED" | "SKIPPED",
    label: string,
  ) => {
    commandMutation.mutate({
      command: "recurringOccurrence.update",
      payload: {
        occurrenceId: occ.id,
        effectiveDate: occ.effectiveDate,
        plannedAmountCents: occ.plannedAmountCents,
        status: nextStatus,
      },
      revs: [{ type: "recurring_occurrence", id: occ.id, revision: occ.revision }],
      successMessage: label,
    });
  };

  const submitRevertOccurrence = (e: FormEvent) => {
    e.preventDefault();
    if (!revertOccTarget) return;
    commandMutation.mutate(
      {
        command: "recurringOccurrence.revert",
        payload: { occurrenceId: revertOccTarget.id },
        revs: [{ type: "recurring_occurrence", id: revertOccTarget.id, revision: revertOccTarget.revision }],
        successMessage: "Confirmação revertida e lançamento financeiro estornado com segurança",
      },
      { onSuccess: () => setRevertOccTarget(null) },
    );
  };

  const deleteTargetStats = deleteRuleTarget ? occStatsByRule.get(deleteRuleTarget.id) : undefined;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Recorrências e Compromissos"
        subtitle="Geração automática em horizonte móvel de 12 meses, dias úteis, confirmação atômica e reversão segura"
        actions={
          <button
            type="button"
            onClick={openNewRule}
            disabled={activeAccounts.length === 0 || categories.length === 0}
            className={btnPrimary}
          >
            <Plus className="h-4 w-4" aria-hidden="true" />
            Nova recorrência
          </button>
        }
      />

      {horizonEndDate && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-slate-200 bg-slate-50/80 px-4 py-2.5 text-xs text-slate-600 dark:border-slate-800 dark:bg-slate-900/60 dark:text-slate-300">
          <span className="inline-flex items-center gap-2">
            <Calendar className="h-4 w-4 text-brand-600 dark:text-brand-400" aria-hidden="true" />
            Horizonte móvel automático ativo ({horizonMonths} meses futuros, até{" "}
            <strong className="font-semibold">{formatDateBr(horizonEndDate)}</strong>) · Data de referência:{" "}
            {formatDateBr(serverToday)} (America/Sao_Paulo)
          </span>
          <span className="text-slate-500 dark:text-slate-400">
            Ocorrências previstas não alteram o saldo real até serem confirmadas.
          </span>
        </div>
      )}

      <ErrorBanner
        error={error ?? recQuery.error}
        onDismiss={() => setError(null)}
        onReload={() => invalidateAllFinancialQueries(queryClient)}
      />
      <SuccessBanner message={success} onDismiss={() => setSuccess(null)} />

      <div className="flex gap-2 border-b border-slate-200 dark:border-slate-800" role="tablist">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "occurrences"}
          onClick={() => setTab("occurrences")}
          className={`border-b-2 px-4 py-2 text-sm font-semibold ${
            tab === "occurrences"
              ? "border-brand-600 text-brand-700 dark:text-brand-300"
              : "border-transparent text-slate-500"
          }`}
        >
          Ocorrências ({occurrences.length})
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "rules"}
          onClick={() => setTab("rules")}
          className={`border-b-2 px-4 py-2 text-sm font-semibold ${
            tab === "rules"
              ? "border-brand-600 text-brand-700 dark:text-brand-300"
              : "border-transparent text-slate-500"
          }`}
        >
          Regras ({rules.length})
        </button>
      </div>

      {tab === "occurrences" ? (
        <div className="space-y-4">
          {rules.length > 0 && (
            <div className="flex flex-wrap items-end gap-3 rounded-2xl border border-slate-200 bg-white p-3.5 dark:border-slate-800 dark:bg-slate-900">
              <div className="min-w-[200px] flex-1">
                <label htmlFor="occ-filter-rule" className={labelCls}>
                  Filtrar por regra
                </label>
                <select
                  id="occ-filter-rule"
                  value={filterRuleId}
                  onChange={(e) => setFilterRuleId(e.target.value)}
                  className={inputCls}
                >
                  <option value="ALL">Todas as regras ({rules.length})</option>
                  {rules.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.description} {!r.active ? "(Pausada)" : ""}
                    </option>
                  ))}
                </select>
              </div>
              <div className="min-w-[180px]">
                <label htmlFor="occ-filter-status" className={labelCls}>
                  Status
                </label>
                <select
                  id="occ-filter-status"
                  value={filterStatus}
                  onChange={(e) =>
                    setFilterStatus(e.target.value as "ALL" | "PLANNED" | "REALIZED" | "IGNORED")
                  }
                  className={inputCls}
                >
                  <option value="ALL">Todos os status</option>
                  <option value="PLANNED">Previstas</option>
                  <option value="REALIZED">Confirmadas</option>
                  <option value="IGNORED">Ignoradas / Canceladas</option>
                </select>
              </div>
              {(filterRuleId !== "ALL" || filterStatus !== "ALL") && (
                <button
                  type="button"
                  onClick={() => {
                    setFilterRuleId("ALL");
                    setFilterStatus("ALL");
                  }}
                  className={btnSecondary}
                >
                  Limpar filtros
                </button>
              )}
            </div>
          )}

          {filteredOccurrences.length === 0 ? (
            <EmptyState
              title={occurrences.length === 0 ? "Nenhuma ocorrência gerada" : "Nenhuma ocorrência neste filtro"}
              description={
                occurrences.length === 0
                  ? "Crie uma regra recorrente para gerar automaticamente as ocorrências dos próximos 12 meses."
                  : "Ajuste os filtros de regra ou status para visualizar outras ocorrências."
              }
            />
          ) : (
            <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-slate-200 bg-slate-50 text-xs uppercase text-slate-500 dark:border-slate-800 dark:bg-slate-800/60">
                  <tr>
                    <th className="px-4 py-3">Data efetiva</th>
                    <th className="px-4 py-3">Descrição</th>
                    <th className="px-4 py-3">Status</th>
                    <th className="px-4 py-3 text-right">Valor</th>
                    <th className="px-4 py-3 text-right">Ações</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {filteredOccurrences.map((occ) => {
                    const rule = ruleMap.get(occ.ruleId);
                    const effWeekday = weekdayShortPt(occ.effectiveDate);
                    const wasAdjusted = occ.effectiveDate !== occ.plannedDate;
                    const isOverdue = occ.status === "PLANNED" && occ.effectiveDate < serverToday;
                    const effIsWeekend = isWeekendIso(occ.effectiveDate);
                    return (
                      <tr key={occ.id} className={!rule?.active ? "opacity-75" : undefined}>
                        <td className="px-4 py-3 tabular-nums">
                          <div className="flex items-center gap-1.5 font-medium">
                            <span>{formatDateBr(occ.effectiveDate)}</span>
                            <span
                              className={`text-xs ${
                                effIsWeekend
                                  ? "text-amber-600 dark:text-amber-400"
                                  : "text-slate-500 dark:text-slate-400"
                              }`}
                            >
                              ({effWeekday})
                            </span>
                          </div>
                          {wasAdjusted && (
                            <p className="text-xs text-slate-500 dark:text-slate-400">
                              Base: {formatDateBr(occ.plannedDate)} ({weekdayShortPt(occ.plannedDate)})
                            </p>
                          )}
                        </td>
                        <td className="px-4 py-3">
                          <div className="flex flex-wrap items-center gap-1.5 font-medium">
                            <span>{occ.overrideDescription ?? rule?.description ?? "Recorrência"}</span>
                            {rule && !rule.active && <Badge tone="neutral">Regra pausada</Badge>}
                            {isOverdue && <Badge tone="danger">Atrasada</Badge>}
                          </div>
                          {rule && (
                            <p className="text-xs text-slate-500 dark:text-slate-400">
                              {rule.type === "INCOME" ? "Receita" : "Despesa"} ·{" "}
                              {rule.paymentMethod === "CREDIT_CARD"
                                ? allCardsById.get(rule.cardId ?? "")?.name ?? "Cartão"
                                : allAccountsById.get(rule.accountId ?? "")?.name ?? "Conta"}
                              {occ.overrideNote ? ` · ${occ.overrideNote}` : ""}
                            </p>
                          )}
                        </td>
                        <td className="px-4 py-3">
                          <Badge
                            tone={
                              occ.status === "REALIZED"
                                ? "success"
                                : occ.status === "PLANNED"
                                  ? "warning"
                                  : "neutral"
                            }
                          >
                            {occ.status === "REALIZED"
                              ? "Confirmada"
                              : occ.status === "PLANNED"
                                ? "Prevista"
                                : occ.status === "SKIPPED"
                                  ? "Ignorada"
                                  : "Cancelada"}
                          </Badge>
                        </td>
                        <td className="px-4 py-3 text-right font-semibold tabular-nums">
                          <span
                            className={
                              rule?.type === "INCOME"
                                ? "text-emerald-700 dark:text-emerald-400"
                                : "text-slate-900 dark:text-slate-100"
                            }
                          >
                            {formatCentsBrl(occ.plannedAmountCents, hideValues)}
                          </span>
                        </td>
                        <td className="px-4 py-3 text-right">
                          {occ.status === "PLANNED" && (
                            <div className="inline-flex flex-wrap justify-end gap-1.5">
                              <button
                                type="button"
                                onClick={() => {
                                  setConfirmOcc(occ);
                                  setConfAmt(centsToInputValue(occ.plannedAmountCents));
                                  setConfDate(occ.effectiveDate <= serverToday ? occ.effectiveDate : serverToday);
                                  setConfDesc(occ.overrideDescription ?? rule?.description ?? "");
                                }}
                                className={btnPrimary}
                              >
                                <Check className="h-3.5 w-3.5" aria-hidden="true" /> Confirmar
                              </button>
                              <button
                                type="button"
                                onClick={() => openEditOccurrence(occ)}
                                className={btnSecondary}
                                aria-label={`Editar ocorrência ${formatDateBr(occ.effectiveDate)}`}
                              >
                                <Edit3 className="h-3.5 w-3.5" aria-hidden="true" /> Editar
                              </button>
                              <button
                                type="button"
                                onClick={() =>
                                  updateOccurrenceStatus(occ, "SKIPPED", "Ocorrência marcada como ignorada")
                                }
                                className={btnSecondary}
                              >
                                <SkipForward className="h-3.5 w-3.5" aria-hidden="true" /> Ignorar
                              </button>
                            </div>
                          )}
                          {(occ.status === "SKIPPED" || occ.status === "CANCELLED") && (
                            <button
                              type="button"
                              onClick={() =>
                                updateOccurrenceStatus(occ, "PLANNED", "Ocorrência restaurada para prevista")
                              }
                              className={btnSecondary}
                            >
                              <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" /> Restaurar
                            </button>
                          )}
                          {occ.status === "REALIZED" && (
                            <button
                              type="button"
                              onClick={() => setRevertOccTarget(occ)}
                              className={btnSecondary}
                            >
                              <Undo2 className="h-3.5 w-3.5" aria-hidden="true" /> Reverter
                            </button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      ) : rules.length === 0 ? (
        <EmptyState
          title="Nenhuma regra recorrente"
          description="Crie regras para contas fixas mensais, assinaturas ou salário. As ocorrências dos próximos 12 meses serão geradas automaticamente."
        />
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {rules.map((r) => {
            const stats = occStatsByRule.get(r.id) ?? { planned: 0, realized: 0, ignored: 0, total: 0 };
            const cat = allCategoriesById.get(r.categoryId);
            const sourceLabel =
              r.paymentMethod === "CREDIT_CARD"
                ? allCardsById.get(r.cardId ?? "")?.name ?? "Cartão"
                : allAccountsById.get(r.accountId ?? "")?.name ?? "Conta";
            return (
              <div
                key={r.id}
                className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900"
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <h3 className="font-semibold text-slate-900 dark:text-slate-100">{r.description}</h3>
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                      {r.type === "INCOME" ? "Receita" : "Despesa"} · {sourceLabel}
                      {cat ? ` · ${cat.name}` : ""}
                    </p>
                    <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                      {formatFrequencyLabel(r)} · {formatSchedulePolicyLabel(r)} · Início {formatDateBr(r.startDate)}
                      {r.endDate ? ` · Fim ${formatDateBr(r.endDate)}` : ""}
                    </p>
                  </div>
                  <Badge tone={r.active ? "success" : "neutral"}>{r.active ? "Ativa" : "Pausada"}</Badge>
                </div>

                <div className="mt-2 flex items-baseline justify-between gap-2">
                  <p className="text-lg font-bold tabular-nums">
                    {formatCentsBrl(r.expectedAmountCents, hideValues)}
                  </p>
                  <p className="text-xs text-slate-500 dark:text-slate-400">
                    {stats.planned} prevista(s) · {stats.realized} confirmada(s)
                    {stats.ignored > 0 ? ` · ${stats.ignored} ignorada(s)` : ""}
                  </p>
                </div>

                <div className="mt-3 flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      setFilterRuleId(r.id);
                      setFilterStatus("ALL");
                      setTab("occurrences");
                    }}
                    className={btnSecondary}
                  >
                    <Eye className="h-3.5 w-3.5" aria-hidden="true" /> Ocorrências ({stats.total})
                  </button>
                  <button type="button" onClick={() => openEditRule(r)} className={btnSecondary}>
                    <Edit3 className="h-3.5 w-3.5" aria-hidden="true" /> Editar
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      commandMutation.mutate({
                        command: "recurringRule.setActive",
                        payload: {
                          id: r.id,
                          active: !r.active,
                          autoGenerateOccurrences: !r.active,
                          horizonMonths: 12,
                        },
                        revs: [{ type: "recurring_rule", id: r.id, revision: r.revision }],
                        successMessage: r.active
                          ? "Regra pausada (ocorrências preservadas)"
                          : "Regra retomada e horizonte renovado",
                      })
                    }
                    className={btnSecondary}
                  >
                    {r.active ? (
                      <Pause className="h-3.5 w-3.5" aria-hidden="true" />
                    ) : (
                      <Play className="h-3.5 w-3.5" aria-hidden="true" />
                    )}
                    {r.active ? "Pausar" : "Retomar"}
                  </button>
                  <button
                    type="button"
                    onClick={() => openDeleteRule(r)}
                    className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-sm font-medium text-rose-700 transition hover:bg-rose-100 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300 dark:hover:bg-rose-950/70"
                  >
                    <Trash2 className="h-3.5 w-3.5" aria-hidden="true" /> Excluir
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Create / Edit Rule Modal */}
      <Modal
        open={ruleModalOpen}
        wide
        title={editingRule ? "Editar regra recorrente" : "Nova regra recorrente"}
        onClose={() => setRuleModalOpen(false)}
      >
        <form onSubmit={submitRule} className="space-y-4">
          {editingRule && (
            <p className="rounded-xl border border-sky-200 bg-sky-50 px-3 py-2 text-xs text-sky-900 dark:border-sky-900 dark:bg-sky-950/40 dark:text-sky-200">
              Alterações em valor, datas, categoria ou conta serão aplicadas às ocorrências <strong>previstas</strong>.
              Ocorrências já confirmadas e ignoradas serão preservadas.
            </p>
          )}
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="rr-type" className={labelCls}>
                Tipo
              </label>
              <select
                id="rr-type"
                value={rType}
                onChange={(e) => {
                  const v = e.target.value as "EXPENSE" | "INCOME";
                  setRType(v);
                  if (v === "INCOME") setRMethod("ACCOUNT");
                  setRCatId(categories.find((c) => c.type === v)?.id ?? "");
                }}
                className={inputCls}
              >
                <option value="EXPENSE">Despesa</option>
                <option value="INCOME">Receita</option>
              </select>
            </div>
            <div>
              <label htmlFor="rr-method" className={labelCls}>
                Meio
              </label>
              <select
                id="rr-method"
                value={rMethod}
                disabled={rType === "INCOME"}
                onChange={(e) => setRMethod(e.target.value as "ACCOUNT" | "CREDIT_CARD")}
                className={inputCls}
              >
                <option value="ACCOUNT">Conta</option>
                <option value="CREDIT_CARD">Cartão de crédito</option>
              </select>
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-3">
            <div className="sm:col-span-2">
              <label htmlFor="rr-desc" className={labelCls}>
                Descrição
              </label>
              <input
                id="rr-desc"
                required
                value={rDesc}
                onChange={(e) => setRDesc(e.target.value)}
                className={inputCls}
                placeholder="Ex.: Salário, Internet Fibra"
              />
            </div>
            <div>
              <label htmlFor="rr-amt" className={labelCls}>
                Valor previsto (R$)
              </label>
              <input
                id="rr-amt"
                required
                value={rAmt}
                onChange={(e) => setRAmt(e.target.value)}
                className={inputCls}
                placeholder="5.881,78"
              />
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-4">
            <div>
              <label htmlFor="rr-freq" className={labelCls}>
                Frequência
              </label>
              <select
                id="rr-freq"
                value={rFreq}
                onChange={(e) => {
                  const next = e.target.value as RecurringFrequency;
                  setRFreq(next);
                  if (next !== "MONTHLY" && next !== "YEARLY") {
                    setRScheduleMode("FIXED_DAY");
                  }
                }}
                className={inputCls}
              >
                <option value="MONTHLY">Mensal</option>
                <option value="WEEKLY">Semanal</option>
                <option value="YEARLY">Anual</option>
                <option value="CUSTOM_DAYS">Dias personalizados</option>
              </select>
            </div>
            <div>
              <label htmlFor="rr-interval" className={labelCls}>
                Intervalo
              </label>
              <input
                id="rr-interval"
                type="number"
                min={1}
                max={365}
                required
                value={rInterval}
                onChange={(e) => setRInterval(e.target.value)}
                className={inputCls}
              />
            </div>
            <div>
              <label htmlFor="rr-start" className={labelCls}>
                Data inicial
              </label>
              <input
                id="rr-start"
                type="date"
                required
                value={rStart}
                onChange={(e) => setRStart(e.target.value)}
                className={inputCls}
              />
            </div>
            <div>
              <label htmlFor="rr-end" className={labelCls}>
                Data final (opcional)
              </label>
              <input
                id="rr-end"
                type="date"
                value={rEnd}
                onChange={(e) => setREnd(e.target.value)}
                className={inputCls}
              />
            </div>
          </div>

          {/* Calendar & business day rules */}
          <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3 dark:border-slate-800 dark:bg-slate-800/30">
            <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-600 dark:text-slate-300">
              Regra de datas e dias úteis
            </p>
            <div className="grid gap-3 sm:grid-cols-3">
              <div>
                <label htmlFor="rr-schedule-mode" className={labelCls}>
                  Modo de cálculo
                </label>
                <select
                  id="rr-schedule-mode"
                  value={supportsBusinessDayMode ? rScheduleMode : "FIXED_DAY"}
                  disabled={!supportsBusinessDayMode}
                  onChange={(e) => setRScheduleMode(e.target.value as RecurringScheduleMode)}
                  className={inputCls}
                >
                  <option value="FIXED_DAY">Dia fixo (data inicial)</option>
                  {supportsBusinessDayMode && <option value="NTH_BUSINESS_DAY">N-ésimo dia útil</option>}
                  {supportsBusinessDayMode && <option value="LAST_BUSINESS_DAY">Último dia útil</option>}
                </select>
              </div>

              {(!supportsBusinessDayMode || rScheduleMode === "FIXED_DAY") ? (
                <div>
                  <label htmlFor="rr-bd-adj" className={labelCls}>
                    Se cair em fim de semana / feriado
                  </label>
                  <select
                    id="rr-bd-adj"
                    value={rBdAdjustment}
                    onChange={(e) => setRBdAdjustment(e.target.value as BusinessDayAdjustment)}
                    className={inputCls}
                  >
                    <option value="NONE">Manter data exata</option>
                    <option value="NEXT_BUSINESS_DAY">Postergar p/ próximo dia útil</option>
                    <option value="PREVIOUS_BUSINESS_DAY">Antecipar p/ dia útil anterior</option>
                  </select>
                </div>
              ) : rScheduleMode === "NTH_BUSINESS_DAY" ? (
                <div>
                  <label htmlFor="rr-bd-index" className={labelCls}>
                    Nº do dia útil (1–23)
                  </label>
                  <input
                    id="rr-bd-index"
                    type="number"
                    min={1}
                    max={23}
                    required
                    value={rBdIndex}
                    onChange={(e) => setRBdIndex(e.target.value)}
                    className={inputCls}
                  />
                </div>
              ) : (
                <div className="flex items-end pb-2 text-xs text-slate-500 dark:text-slate-400">
                  Ajustado automaticamente para o último dia útil do mês.
                </div>
              )}

              <div>
                <label htmlFor="rr-holiday-cal" className={labelCls}>
                  Calendário de feriados
                </label>
                <select
                  id="rr-holiday-cal"
                  value={rHolidayCal}
                  onChange={(e) => setRHolidayCal(e.target.value as HolidayCalendar)}
                  className={inputCls}
                >
                  <option value="BR_NATIONAL">Feriados nacionais (BR)</option>
                  <option value="BR_BANKING">Feriados bancários (FEBRABAN)</option>
                  <option value="NONE">Apenas fins de semana</option>
                </select>
              </div>
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="rr-cat" className={labelCls}>
                Categoria
              </label>
              <select
                id="rr-cat"
                required
                value={rCatId}
                onChange={(e) => setRCatId(e.target.value)}
                className={inputCls}
              >
                {matchingCats.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
            </div>
            {rMethod === "ACCOUNT" ? (
              <div>
                <label htmlFor="rr-acc" className={labelCls}>
                  Conta
                </label>
                <select
                  id="rr-acc"
                  required
                  value={rAccId}
                  onChange={(e) => setRAccId(e.target.value)}
                  className={inputCls}
                >
                  {activeAccounts.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name}
                    </option>
                  ))}
                </select>
              </div>
            ) : (
              <div>
                <label htmlFor="rr-card" className={labelCls}>
                  Cartão
                </label>
                <select
                  id="rr-card"
                  required
                  value={rCardId}
                  onChange={(e) => setRCardId(e.target.value)}
                  className={inputCls}
                >
                  {activeCards.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
              </div>
            )}
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="rr-detail" className={labelCls}>
                Detalhe (opcional)
              </label>
              <input
                id="rr-detail"
                value={rDetail}
                onChange={(e) => setRDetail(e.target.value)}
                className={inputCls}
                placeholder="Ex.: Empresa, provedor..."
              />
            </div>
            <div>
              <label htmlFor="rr-note" className={labelCls}>
                Observação (opcional)
              </label>
              <input
                id="rr-note"
                value={rNote}
                onChange={(e) => setRNote(e.target.value)}
                className={inputCls}
                placeholder="Notas sobre esta recorrência"
              />
            </div>
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setRuleModalOpen(false)} className={btnSecondary}>
              Cancelar
            </button>
            <button type="submit" disabled={commandMutation.isPending} className={btnPrimary}>
              {editingRule ? "Salvar alterações" : "Salvar recorrência"}
            </button>
          </div>
        </form>
      </Modal>

      {/* Delete Rule Modal (2 explicit modes) */}
      <Modal
        open={Boolean(deleteRuleTarget)}
        title="Excluir regra recorrente"
        onClose={() => setDeleteRuleTarget(null)}
      >
        <form onSubmit={submitDeleteRule} className="space-y-4">
          {deleteRuleTarget && (
            <>
              <p className="text-sm text-slate-700 dark:text-slate-300">
                Você está excluindo a recorrência <strong>{deleteRuleTarget.description}</strong> (
                {deleteTargetStats?.planned ?? 0} prevista(s), {deleteTargetStats?.realized ?? 0} confirmada(s),{" "}
                {deleteTargetStats?.ignored ?? 0} ignorada(s)). A exclusão será sincronizada com os dispositivos
                pareados.
              </p>

              <div className="space-y-2.5">
                <label className="flex cursor-pointer items-start gap-2.5 rounded-xl border border-slate-200 p-3 dark:border-slate-700">
                  <input
                    type="radio"
                    name="delete-mode"
                    value="KEEP_HISTORY"
                    checked={deleteMode === "KEEP_HISTORY"}
                    onChange={() => {
                      setDeleteMode("KEEP_HISTORY");
                      setConfirmDeleteHistory(false);
                    }}
                    className="mt-1"
                  />
                  <div>
                    <p className="text-sm font-semibold text-slate-900 dark:text-slate-100">
                      Excluir regra e ocorrências pendentes (padrão)
                    </p>
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                      Remove a regra e todas as ocorrências futuras/pendentes. Lançamentos financeiros já confirmados e
                      saldos atuais permanecem intactos.
                    </p>
                  </div>
                </label>

                <label className="flex cursor-pointer items-start gap-2.5 rounded-xl border border-rose-200 bg-rose-50/50 p-3 dark:border-rose-900 dark:bg-rose-950/20">
                  <input
                    type="radio"
                    name="delete-mode"
                    value="DELETE_ALL_HISTORY"
                    checked={deleteMode === "DELETE_ALL_HISTORY"}
                    onChange={() => setDeleteMode("DELETE_ALL_HISTORY")}
                    className="mt-1"
                  />
                  <div>
                    <p className="text-sm font-semibold text-rose-800 dark:text-rose-200">
                      Excluir regra e todo o histórico financeiro associado
                    </p>
                    <p className="text-xs text-rose-700 dark:text-rose-300">
                      Remove a regra, todas as ocorrências e também exclui os lançamentos financeiros já confirmados
                      vinculados a ela, recalculando os saldos.
                    </p>
                  </div>
                </label>
              </div>

              {deleteMode === "DELETE_ALL_HISTORY" && (
                <label className="flex cursor-pointer items-start gap-2 rounded-xl border border-rose-300 bg-rose-50 p-3 text-xs text-rose-900 dark:border-rose-800 dark:bg-rose-950/40 dark:text-rose-100">
                  <input
                    type="checkbox"
                    checked={confirmDeleteHistory}
                    onChange={(e) => setConfirmDeleteHistory(e.target.checked)}
                    className="mt-0.5"
                  />
                  <span>
                    Confirmo que desejo excluir permanentemente esta regra e todos os{" "}
                    <strong>{deleteTargetStats?.realized ?? 0}</strong> lançamento(s) confirmado(s) vinculados.
                  </span>
                </label>
              )}

              <div className="flex justify-end gap-2 pt-2">
                <button type="button" onClick={() => setDeleteRuleTarget(null)} className={btnSecondary}>
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={
                    commandMutation.isPending ||
                    (deleteMode === "DELETE_ALL_HISTORY" && !confirmDeleteHistory)
                  }
                  className={btnDanger}
                >
                  <Trash2 className="h-4 w-4" aria-hidden="true" /> Confirmar exclusão
                </button>
              </div>
            </>
          )}
        </form>
      </Modal>

      {/* Confirm Occurrence Modal */}
      <Modal
        open={Boolean(confirmOcc)}
        title="Confirmar ocorrência recorrente"
        onClose={() => setConfirmOcc(null)}
      >
        <form onSubmit={submitConfirm} className="space-y-4">
          <div>
            <label htmlFor="co-desc" className={labelCls}>
              Descrição do lançamento
            </label>
            <input
              id="co-desc"
              value={confDesc}
              onChange={(e) => setConfDesc(e.target.value)}
              className={inputCls}
            />
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="co-amt" className={labelCls}>
                Valor efetivo (R$)
              </label>
              <input
                id="co-amt"
                required
                value={confAmt}
                onChange={(e) => setConfAmt(e.target.value)}
                className={inputCls}
              />
            </div>
            <div>
              <label htmlFor="co-date" className={labelCls}>
                Data efetiva
              </label>
              <input
                id="co-date"
                type="date"
                max={serverToday}
                required
                value={confDate}
                onChange={(e) => setConfDate(e.target.value)}
                className={inputCls}
              />
            </div>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setConfirmOcc(null)} className={btnSecondary}>
              Cancelar
            </button>
            <button type="submit" disabled={commandMutation.isPending} className={btnPrimary}>
              Confirmar e lançar
            </button>
          </div>
        </form>
      </Modal>

      {/* Edit Individual Occurrence Modal */}
      <Modal
        open={Boolean(editOcc)}
        title="Editar ocorrência individual"
        onClose={() => setEditOcc(null)}
      >
        <form onSubmit={submitEditOccurrence} className="space-y-4">
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Altera somente esta ocorrência prevista sem modificar a regra de recorrência original.
          </p>
          <div>
            <label htmlFor="eo-desc" className={labelCls}>
              Descrição
            </label>
            <input
              id="eo-desc"
              value={editOccDesc}
              onChange={(e) => setEditOccDesc(e.target.value)}
              className={inputCls}
            />
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="eo-amt" className={labelCls}>
                Valor previsto (R$)
              </label>
              <input
                id="eo-amt"
                required
                value={editOccAmt}
                onChange={(e) => setEditOccAmt(e.target.value)}
                className={inputCls}
              />
            </div>
            <div>
              <label htmlFor="eo-date" className={labelCls}>
                Data efetiva
              </label>
              <input
                id="eo-date"
                type="date"
                required
                value={editOccDate}
                onChange={(e) => setEditOccDate(e.target.value)}
                className={inputCls}
              />
            </div>
          </div>
          <div>
            <label htmlFor="eo-note" className={labelCls}>
              Observação individual (opcional)
            </label>
            <input
              id="eo-note"
              value={editOccNote}
              onChange={(e) => setEditOccNote(e.target.value)}
              className={inputCls}
              placeholder="Ex.: Ajuste de reajuste anual ou feriado local"
            />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setEditOcc(null)} className={btnSecondary}>
              Cancelar
            </button>
            <button type="submit" disabled={commandMutation.isPending} className={btnPrimary}>
              Salvar ocorrência
            </button>
          </div>
        </form>
      </Modal>

      {/* Revert Confirmed Occurrence Modal */}
      <Modal
        open={Boolean(revertOccTarget)}
        title="Reverter confirmação de ocorrência"
        onClose={() => setRevertOccTarget(null)}
      >
        <form onSubmit={submitRevertOccurrence} className="space-y-4">
          {revertOccTarget && (
            <>
              <p className="text-sm text-slate-700 dark:text-slate-300">
                A ocorrência de{" "}
                <strong>{formatDateBr(revertOccTarget.effectiveDate)}</strong> no valor de{" "}
                <strong>{formatCentsBrl(revertOccTarget.plannedAmountCents, hideValues)}</strong> voltará para o status{" "}
                <strong>Prevista</strong> e o lançamento financeiro criado por ela será removido atomicamente,
                revertendo o impacto no saldo.
              </p>
              <div className="flex justify-end gap-2 pt-2">
                <button type="button" onClick={() => setRevertOccTarget(null)} className={btnSecondary}>
                  Cancelar
                </button>
                <button type="submit" disabled={commandMutation.isPending} className={btnDanger}>
                  <Undo2 className="h-4 w-4" aria-hidden="true" /> Reverter confirmação
                </button>
              </div>
            </>
          )}
        </form>
      </Modal>
    </div>
  );
}
