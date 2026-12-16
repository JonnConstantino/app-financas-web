import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Download, FileSpreadsheet } from "lucide-react";

import { financeApi, triggerBrowserDownload, type FinancialMode } from "../../api/financeApi";
import { CategoryBreakdownChart, IncomeVsExpenseChart } from "../../components/Charts";
import { ErrorBanner, KpiCard, PageHeader, SuccessBanner, btnPrimary, btnSecondary, inputCls, labelCls } from "../../components/ui";
import { useUiPreferences } from "../../components/UiPreferencesContext";
import { currentYearMonth, formatCentsBrl, parseCentsBigInt } from "../../lib/money";

export function ReportsPage() {
  const { hideValues } = useUiPreferences();
  const ym = currentYearMonth();
  const [startDate, setStartDate] = useState(`${ym}-01`);
  const [endDate, setEndDate] = useState(() => {
    const [y, m] = ym.split("-").map((v) => Number.parseInt(v, 10));
    const last = new Date(y ?? 2026, m ?? 1, 0).getDate();
    return `${ym}-${String(last).padStart(2, "0")}`;
  });
  const [mode, setMode] = useState<FinancialMode>("BUDGET");
  const [accountId, setAccountId] = useState("");
  const [cardId, setCardId] = useState("");
  const [exportErr, setExportErr] = useState<unknown>(null);
  const [exportMsg, setExportMsg] = useState<string | null>(null);
  const [downloading, setDownloading] = useState(false);

  const accQuery = useQuery({ queryKey: ["accounts"], queryFn: () => financeApi.listAccounts(true) });
  const cardQuery = useQuery({ queryKey: ["credit-cards"], queryFn: financeApi.listCreditCards });
  const reportQuery = useQuery({
    queryKey: ["period-report", startDate, endDate, mode, accountId, cardId],
    queryFn: () =>
      financeApi.getPeriodReport({
        startDate,
        endDate,
        mode,
        accountId: accountId || undefined,
        cardId: cardId || undefined,
      }),
  });

  const handleDownload = async (format: "xlsx" | "csv", scope: "COMPLETE" | "PERIOD") => {
    setDownloading(true);
    setExportErr(null);
    setExportMsg(null);
    try {
      const res =
        format === "xlsx"
          ? await financeApi.downloadXlsx({ scope, mode, startDate, endDate })
          : await financeApi.downloadCsv({ scope, startDate, endDate });
      triggerBrowserDownload(res.blob, res.filename ?? `financas.${format}`);
      setExportMsg(`Arquivo ${format.toUpperCase()} (${scope === "COMPLETE" ? "completo" : "período"}) baixado com sucesso.`);
    } catch (err) {
      setExportErr(err);
    } finally {
      setDownloading(false);
    }
  };

  const report = reportQuery.data;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Relatórios e Exportação"
        subtitle="Análise por período com paridade Android e exportação OpenXML XLSX (20 abas) / CSV seguro"
        actions={
          <>
            <button type="button" disabled={downloading} onClick={() => handleDownload("csv", "PERIOD")} className={btnSecondary}>
              <Download className="h-4 w-4" /> CSV (Período)
            </button>
            <button type="button" disabled={downloading} onClick={() => handleDownload("xlsx", "PERIOD")} className={btnSecondary}>
              <FileSpreadsheet className="h-4 w-4" /> XLSX (Período)
            </button>
            <button type="button" disabled={downloading} onClick={() => handleDownload("xlsx", "COMPLETE")} className={btnPrimary}>
              <FileSpreadsheet className="h-4 w-4" /> XLSX Completo (20 abas)
            </button>
          </>
        }
      />

      <ErrorBanner error={exportErr ?? reportQuery.error} onDismiss={() => setExportErr(null)} onReload={() => reportQuery.refetch()} />
      <SuccessBanner message={exportMsg} onDismiss={() => setExportMsg(null)} />

      <div className="grid gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900 sm:grid-cols-2 lg:grid-cols-5">
        <div>
          <label htmlFor="rp-start" className={labelCls}>Data inicial</label>
          <input id="rp-start" type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} className={inputCls} />
        </div>
        <div>
          <label htmlFor="rp-end" className={labelCls}>Data final</label>
          <input id="rp-end" type="date" value={endDate} onChange={(e) => setEndDate(e.target.value)} className={inputCls} />
        </div>
        <div>
          <label htmlFor="rp-mode" className={labelCls}>Modo financeiro</label>
          <select id="rp-mode" value={mode} onChange={(e) => setMode(e.target.value as FinancialMode)} className={inputCls}>
            <option value="BUDGET">Orçamento (competência)</option>
            <option value="CASH">Caixa (pagamentos)</option>
            <option value="PURCHASES">Compras (data compra)</option>
          </select>
        </div>
        <div>
          <label htmlFor="rp-acc" className={labelCls}>Conta</label>
          <select id="rp-acc" value={accountId} onChange={(e) => setAccountId(e.target.value)} className={inputCls}>
            <option value="">Todas</option>
            {(accQuery.data?.items ?? []).map((a) => (
              <option key={a.id} value={a.id}>{a.name}</option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor="rp-card" className={labelCls}>Cartão</label>
          <select id="rp-card" value={cardId} onChange={(e) => setCardId(e.target.value)} className={inputCls}>
            <option value="">Todos</option>
            {(cardQuery.data?.items ?? []).map((c) => (
              <option key={c.id} value={c.id}>{c.name}</option>
            ))}
          </select>
        </div>
      </div>

      {report && (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <KpiCard label="Receitas" value={formatCentsBrl(report.incomeCents, hideValues)} tone="positive" />
            <KpiCard
              label="Despesas líquidas"
              value={formatCentsBrl(report.expenseCents, hideValues)}
              sublabel={[
                `Bruto: ${formatCentsBrl(report.grossExpenseCents, hideValues)}`,
                `Estornos: ${formatCentsBrl(report.refundsCents, hideValues)}`,
                ...(parseCentsBigInt(report.anticipationDiscountsCents ?? "0") > 0n
                  ? [`Desc. antecipação: ${formatCentsBrl(report.anticipationDiscountsCents ?? "0", hideValues)}`]
                  : []),
                ...(parseCentsBigInt(report.otherDebtReductionsCents ?? "0") > 0n
                  ? [`Reduções dívida: ${formatCentsBrl(report.otherDebtReductionsCents ?? "0", hideValues)}`]
                  : []),
              ].join(" · ")}
              tone="negative"
            />
            <KpiCard
              label="Resultado"
              value={formatCentsBrl(report.resultCents, hideValues)}
              tone={parseCentsBigInt(report.resultCents) >= 0n ? "positive" : "negative"}
            />
            <KpiCard
              label="Entradas de empréstimo"
              value={formatCentsBrl(report.loanDisbursementCents, hideValues)}
              sublabel="Exibidas à parte (não somam em receitas)"
            />
          </div>

          <IncomeVsExpenseChart
            incomeCents={report.incomeCents}
            expenseCents={report.expenseCents}
            refundsCents={report.refundsCents}
            anticipationDiscountsCents={report.anticipationDiscountsCents}
            otherDebtReductionsCents={report.otherDebtReductionsCents}
            resultCents={report.resultCents}
            hideValues={hideValues}
          />

          <div className="grid gap-6 lg:grid-cols-2">
            <CategoryBreakdownChart title="Detalhamento de despesas" items={report.expenseBreakdown} hideValues={hideValues} />
            <CategoryBreakdownChart title="Detalhamento de receitas" items={report.incomeBreakdown} hideValues={hideValues} />
          </div>
        </>
      )}
    </div>
  );
}
