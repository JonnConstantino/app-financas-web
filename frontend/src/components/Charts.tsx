import { useState } from "react";

import type { CategoryBreakdownItem, ProjectionResponse } from "../api/financeApi";
import { colorHexToCss, formatCentsBrl, formatYearMonthPt, parseCentsBigInt } from "../lib/money";

export function CategoryBreakdownChart({
  title,
  items,
  hideValues,
}: {
  title: string;
  items: CategoryBreakdownItem[];
  hideValues: boolean;
}) {
  const [activeId, setActiveId] = useState<string | null>(null);
  const positiveItems = items.filter((it) => parseCentsBigInt(it.totalCents) > 0n);
  const totalPositive = positiveItems.reduce((acc, it) => acc + Number(parseCentsBigInt(it.totalCents)), 0);
  const activeItem = items.find((i) => i.categoryId === activeId) ?? positiveItems[0] ?? items[0] ?? null;

  if (items.length === 0) {
    return (
      <div className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
        <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">{title}</h3>
        <p className="mt-4 text-sm text-slate-500 dark:text-slate-400">Sem lançamentos no período selecionado.</p>
      </div>
    );
  }

  // Donut geometry
  const radius = 56;
  const circumference = 2 * Math.PI * radius;
  let accumulated = 0;

  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">{title}</h3>
        {activeItem && (
          <span className="text-xs font-medium text-slate-600 dark:text-slate-300" aria-live="polite">
            {activeItem.categoryName}: {formatCentsBrl(activeItem.totalCents, hideValues)} ({activeItem.percentage.toFixed(1)}%)
          </span>
        )}
      </div>

      <div className="mt-4 grid gap-5 lg:grid-cols-[160px_1fr] lg:items-center">
        <div className="flex justify-center">
          <svg
            viewBox="0 0 160 160"
            className="h-40 w-40"
            role="img"
            aria-label={`${title}: ${positiveItems.length} categorias`}
          >
            <circle
              cx="80"
              cy="80"
              r={radius}
              fill="none"
              className="stroke-slate-100 dark:stroke-slate-800"
              strokeWidth="22"
            />
            {totalPositive > 0 &&
              positiveItems.map((it) => {
                const value = Number(parseCentsBigInt(it.totalCents));
                const frac = value / totalPositive;
                const dashLen = frac * circumference;
                const dashOffset = -accumulated * circumference;
                accumulated += frac;
                const isSelected = activeItem?.categoryId === it.categoryId;
                return (
                  <circle
                    key={it.categoryId}
                    cx="80"
                    cy="80"
                    r={radius}
                    fill="none"
                    stroke={colorHexToCss(it.colorHex)}
                    strokeWidth={isSelected ? 26 : 22}
                    strokeDasharray={`${dashLen} ${circumference}`}
                    strokeDashoffset={dashOffset}
                    transform="rotate(-90 80 80)"
                    className="cursor-pointer transition-all"
                    tabIndex={0}
                    aria-label={`${it.categoryName}: ${formatCentsBrl(it.totalCents, hideValues)}`}
                    onMouseEnter={() => setActiveId(it.categoryId)}
                    onFocus={() => setActiveId(it.categoryId)}
                  />
                );
              })}
            <text
              x="80"
              y="76"
              textAnchor="middle"
              className="fill-slate-500 text-[10px] font-medium dark:fill-slate-400"
            >
              {activeItem ? activeItem.categoryName.slice(0, 14) : "Total"}
            </text>
            <text
              x="80"
              y="93"
              textAnchor="middle"
              className="fill-slate-900 text-xs font-bold dark:fill-slate-100"
            >
              {activeItem ? `${activeItem.percentage.toFixed(1)}%` : "—"}
            </text>
          </svg>
        </div>

        <ul className="space-y-2.5">
          {items.map((it) => {
            const pct = Math.max(0, Math.min(100, it.percentage));
            const isSelected = activeItem?.categoryId === it.categoryId;
            return (
              <li key={it.categoryId}>
                <button
                  type="button"
                  onMouseEnter={() => setActiveId(it.categoryId)}
                  onFocus={() => setActiveId(it.categoryId)}
                  onClick={() => setActiveId(it.categoryId)}
                  className={`w-full rounded-xl p-2 text-left transition ${
                    isSelected ? "bg-slate-100 dark:bg-slate-800/80" : "hover:bg-slate-50 dark:hover:bg-slate-800/40"
                  }`}
                >
                  <div className="flex items-center justify-between text-xs">
                    <span className="flex items-center gap-2 font-medium text-slate-800 dark:text-slate-100">
                      <span
                        className="h-2.5 w-2.5 shrink-0 rounded-full"
                        style={{ backgroundColor: colorHexToCss(it.colorHex) }}
                      />
                      {it.categoryName}
                      <span className="text-slate-400">({it.itemCount})</span>
                    </span>
                    <span className="font-semibold tabular-nums text-slate-900 dark:text-slate-50">
                      {formatCentsBrl(it.totalCents, hideValues)} · {it.percentage.toFixed(1)}%
                    </span>
                  </div>
                  <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
                    <div
                      className="h-full rounded-full transition-all"
                      style={{ width: `${pct}%`, backgroundColor: colorHexToCss(it.colorHex) }}
                    />
                  </div>
                </button>
              </li>
            );
          })}
        </ul>
      </div>
    </div>
  );
}

export function IncomeVsExpenseChart({
  incomeCents,
  expenseCents,
  refundsCents,
  anticipationDiscountsCents,
  otherDebtReductionsCents,
  resultCents,
  hideValues,
}: {
  incomeCents: string;
  expenseCents: string;
  refundsCents: string;
  anticipationDiscountsCents?: string;
  otherDebtReductionsCents?: string;
  resultCents: string;
  hideValues: boolean;
}) {
  const discCents = parseCentsBigInt(anticipationDiscountsCents ?? "0");
  const otherRedCents = parseCentsBigInt(otherDebtReductionsCents ?? "0");
  const rows = [
    { label: "Receitas", cents: parseCentsBigInt(incomeCents), color: "#10b981" },
    { label: "Despesas líquidas", cents: parseCentsBigInt(expenseCents), color: "#f43f5e" },
    { label: "Estornos", cents: parseCentsBigInt(refundsCents), color: "#0ea5e9" },
    ...(discCents > 0n
      ? [{ label: "Desc. antecipação", cents: discCents, color: "#059669" }]
      : []),
    ...(otherRedCents > 0n
      ? [{ label: "Outras reduções dívida", cents: otherRedCents, color: "#6366f1" }]
      : []),
    {
      label: "Resultado",
      cents: parseCentsBigInt(resultCents),
      color: parseCentsBigInt(resultCents) >= 0n ? "#0d6e5b" : "#be123c",
    },
  ];
  const maxAbs = Math.max(
    1,
    ...rows.map((r) => Number(r.cents < 0n ? -r.cents : r.cents)),
  );

  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
      <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">Comparativo do período</h3>
      <div className="mt-4 space-y-3" role="img" aria-label="Gráfico comparativo de receitas, despesas, estornos e resultado">
        {rows.map((row) => {
          const abs = Number(row.cents < 0n ? -row.cents : row.cents);
          const width = Math.min(100, Math.round((abs / maxAbs) * 100));
          return (
            <div key={row.label}>
              <div className="mb-1 flex items-center justify-between text-xs">
                <span className="font-medium text-slate-700 dark:text-slate-300">{row.label}</span>
                <span className="font-semibold tabular-nums text-slate-900 dark:text-slate-100">
                  {formatCentsBrl(row.cents, hideValues)}
                </span>
              </div>
              <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
                <div
                  className="h-full rounded-full transition-all"
                  style={{ width: `${width}%`, backgroundColor: row.color }}
                />
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

export function CashflowProjectionChart({
  projection,
  hideValues,
}: {
  projection: ProjectionResponse;
  hideValues: boolean;
}) {
  const [selectedIdx, setSelectedIdx] = useState(0);
  const months = projection.months;
  if (months.length === 0) return null;

  const closingVals = months.map((m) => Number(parseCentsBigInt(m.closingBalanceCents)));
  const lowestVals = months.map((m) => Number(parseCentsBigInt(m.lowestProjectedBalanceCents)));
  const allVals = [0, ...closingVals, ...lowestVals];
  const minVal = Math.min(...allVals);
  const maxVal = Math.max(...allVals);
  const span = Math.max(1, maxVal - minVal);

  const W = 640;
  const H = 220;
  const padX = 36;
  const padY = 24;
  const xFor = (i: number) =>
    months.length === 1 ? W / 2 : padX + (i / (months.length - 1)) * (W - padX * 2);
  const yFor = (v: number) => H - padY - ((v - minVal) / span) * (H - padY * 2);

  const linePoints = months.map((m, i) => `${xFor(i)},${yFor(Number(parseCentsBigInt(m.closingBalanceCents)))}`).join(" ");
  const lowestPoints = months
    .map((m, i) => `${xFor(i)},${yFor(Number(parseCentsBigInt(m.lowestProjectedBalanceCents)))}`)
    .join(" ");
  const zeroY = yFor(0);
  const selected = months[Math.min(selectedIdx, months.length - 1)]!;

  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
            Curva de projeção de saldo (fechamento vs. menor saldo intra-mês)
          </h3>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Passe o mouse ou navegue via teclado nos pontos para inspecionar cada mês.
          </p>
        </div>
        <div className="rounded-xl bg-slate-100 px-3 py-1.5 text-xs dark:bg-slate-800" aria-live="polite">
          <span className="font-semibold">{formatYearMonthPt(selected.yearMonth)}:</span> Fechamento{" "}
          <span className="font-bold tabular-nums">{formatCentsBrl(selected.closingBalanceCents, hideValues)}</span> · Mínimo{" "}
          <span
            className={`font-bold tabular-nums ${
              selected.hasIntraMonthNegativeBalance ? "text-rose-600 dark:text-rose-400" : ""
            }`}
          >
            {formatCentsBrl(selected.lowestProjectedBalanceCents, hideValues)}
          </span>
        </div>
      </div>

      <div className="mt-4 overflow-x-auto">
        <svg
          viewBox={`0 0 ${W} ${H}`}
          className="h-56 w-full min-w-[460px]"
          role="img"
          aria-label={`Gráfico de projeção de fluxo de caixa para ${months.length} meses`}
        >
          {/* Zero baseline */}
          <line
            x1={padX}
            y1={zeroY}
            x2={W - padX}
            y2={zeroY}
            stroke="currentColor"
            strokeDasharray="4 4"
            className="text-slate-300 dark:text-slate-700"
          />
          {/* Lowest intra-month dashed curve */}
          <polyline
            fill="none"
            stroke="#f59e0b"
            strokeWidth="2"
            strokeDasharray="5 4"
            points={lowestPoints}
          />
          {/* Closing balance main curve */}
          <polyline fill="none" stroke="#0d6e5b" strokeWidth="3" points={linePoints} />

          {months.map((m, i) => {
            const cx = xFor(i);
            const cy = yFor(Number(parseCentsBigInt(m.closingBalanceCents)));
            const isActive = i === selectedIdx;
            return (
              <g key={m.yearMonth}>
                <circle
                  cx={cx}
                  cy={cy}
                  r={isActive ? 7 : 5}
                  fill={m.hasNegativeBalanceRisk ? "#e11d48" : "#0d6e5b"}
                  stroke="#ffffff"
                  strokeWidth="2"
                  className="cursor-pointer"
                  tabIndex={0}
                  aria-label={`${formatYearMonthPt(m.yearMonth)}: fechamento ${formatCentsBrl(m.closingBalanceCents, hideValues)}`}
                  onMouseEnter={() => setSelectedIdx(i)}
                  onFocus={() => setSelectedIdx(i)}
                  onClick={() => setSelectedIdx(i)}
                />
                <text
                  x={cx}
                  y={H - 4}
                  textAnchor="middle"
                  className="fill-slate-500 text-[11px] dark:fill-slate-400"
                >
                  {formatYearMonthPt(m.yearMonth)}
                </text>
              </g>
            );
          })}
        </svg>
      </div>
    </div>
  );
}
