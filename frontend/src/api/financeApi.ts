import type { QueryClient } from "@tanstack/react-query";

import { apiFetch, apiFetchBlob } from "./client";
import { newClientUuid } from "../lib/money";

export type FinancialMode = "BUDGET" | "CASH" | "PURCHASES";
export type PeriodPreset =
  | "TODAY"
  | "YESTERDAY"
  | "THIS_WEEK"
  | "LAST_7_DAYS"
  | "THIS_MONTH"
  | "PREVIOUS_MONTH"
  | "LAST_30_DAYS"
  | "THIS_SEMESTER"
  | "THIS_YEAR"
  | "ALL_TIME"
  | "LAST_N_DAYS"
  | "CUSTOM";

export interface ExpectedRevision {
  type: string;
  id: string;
  revision: string;
}

export interface CommandExecutionResult {
  operationId: string;
  status: "applied" | "conflict" | "rejected" | "dependency_failed";
  duplicate: boolean;
  commitCursor: string | null;
  changes: Array<{
    type: string;
    id: string;
    revision: string;
    deleted: boolean;
    data: Record<string, unknown> | null;
  }>;
  error: { code: string; message: string; details: unknown } | null;
  currentStates: Array<{
    type: string;
    id: string;
    revision: string;
    deleted: boolean;
    data: Record<string, unknown> | null;
  }>;
}

export interface CategoryBreakdownItem {
  categoryId: string;
  categoryName: string;
  colorHex: number;
  archived: boolean;
  grossCents: string;
  refundCents: string;
  anticipationDiscountCents?: string;
  otherDebtReductionCents?: string;
  totalCents: string;
  percentage: number;
  itemCount: number;
}

export interface PeriodReportResponse {
  mode: FinancialMode;
  startDate: string;
  endDate: string;
  incomeCents: string;
  grossExpenseCents: string;
  refundsCents: string;
  anticipationDiscountsCents?: string;
  otherDebtReductionsCents?: string;
  expenseCents: string;
  realizedExpenseCents: string;
  pendingExpenseCents: string;
  loanDisbursementCents: string;
  resultCents: string;
  totalCreditCardDebtCents: string;
  totalLoanDebtCents: string;
  totalDebtRemainingCents: string;
  expenseBreakdown: CategoryBreakdownItem[];
  incomeBreakdown: CategoryBreakdownItem[];
}

export interface UpcomingCommitmentItem {
  id: string;
  kind: "INVOICE" | "LOAN_INSTALLMENT" | "RECURRING_EXPENSE" | "RECURRING_INCOME";
  title: string;
  subtitle: string;
  dueDate: string;
  amountCents: string;
  isOverdue: boolean;
  isIncome: boolean;
  referenceId: string;
}

export interface DashboardResponse {
  asOfDate: string;
  currentCursor: string;
  period: { preset: PeriodPreset; mode: FinancialMode; startDate: string; endDate: string };
  balances: {
    totalBalanceCents: string;
    totalReservedCents: string;
    totalFreeBalanceCents: string;
    accounts: Array<{
      id: string;
      name: string;
      type: string;
      archived: boolean;
      currentBalanceCents: string;
      reservedCents: string;
      freeBalanceCents: string;
      hasNegativeFreeBalanceWarning: boolean;
    }>;
  };
  report: PeriodReportResponse;
  comparison: {
    previousStartDate: string;
    previousEndDate: string;
    incomeDeltaCents: string;
    incomeDeltaPercent: number | null;
    incomeHasBaseline: boolean;
    expenseDeltaCents: string;
    expenseDeltaPercent: number | null;
    expenseHasBaseline: boolean;
  } | null;
  upcomingCommitmentsCount: number;
  upcomingCommitments: UpcomingCommitmentItem[];
  budgetsSummaryCount: number;
  goalsTotalReservedCents: string;
}

export interface AccountItem {
  id: string;
  revision: string;
  name: string;
  type: "CASH" | "BANK" | "WALLET" | "SAVINGS" | "OTHER";
  openingBalanceCents: string;
  openingDate: string;
  colorHex: number;
  iconName: string;
  archived: boolean;
  currentBalanceCents: string;
  reservedCents: string;
  freeBalanceCents: string;
  hasNegativeFreeBalanceWarning: boolean;
}

export interface AccountsResponse {
  asOfDate: string;
  totalBalanceCents: string;
  totalReservedCents: string;
  totalFreeBalanceCents: string;
  items: AccountItem[];
}

export interface CategoryItem {
  id: string;
  revision: string;
  type: "INCOME" | "EXPENSE";
  name: string;
  colorHex: number;
  iconName: string;
  archived: boolean;
}

export interface TransactionItem {
  id: string;
  revision: string;
  type:
    | "RECEIPT"
    | "DIRECT_EXPENSE"
    | "TRANSFER_OUT"
    | "TRANSFER_IN"
    | "INVOICE_PAYMENT"
    | "LOAN_DISBURSEMENT"
    | "LOAN_PAYMENT"
    | "BALANCE_ADJUSTMENT";
  direction: "IN" | "OUT";
  description: string;
  amountCents: string;
  categoryId: string | null;
  detail: string | null;
  date: string;
  time: string | null;
  note: string | null;
  accountId: string;
  sourceType: string | null;
  sourceId: string | null;
}

export interface TransactionsResponse {
  totalCount: number;
  totalAmountCents: string;
  limit: number;
  offset: number;
  items: TransactionItem[];
}

export interface TransferItem {
  id: string;
  revision: string;
  fromAccountId: string;
  toAccountId: string;
  amountCents: string;
  date: string;
  time: string | null;
  note: string | null;
  outTransactionId: string;
  inTransactionId: string;
}

export interface CreditCardItem {
  id: string;
  revision: string;
  accountId: string;
  name: string;
  limitCents: string | null;
  closingDay: number;
  dueDay: number;
  colorHex: number;
  archived: boolean;
  openDebtCents: string;
  estimatedAvailableLimitCents: string | null;
}

export interface InvoiceItemDetail {
  installmentId: string;
  purchaseId: string;
  purchaseRevision: string;
  description: string;
  categoryId: string;
  purchaseDate: string;
  sequence: number;
  installmentCount: number;
  amountCents: string;
  refundCents?: string;
  anticipationDiscountCents?: string;
  adjustedCents: string;
  netAmountCents: string;
  totalPaidCents: string;
  remainingCents: string;
  isAnticipated?: boolean;
  originalInvoiceCycle?: string | null;
}

export interface InvoicePaymentDetail {
  id: string;
  revision: string;
  accountId: string;
  amountCents: string;
  date: string;
  note: string | null;
}

export interface InvoiceAdjustmentDetail {
  id: string;
  purchaseId: string;
  installmentId?: string | null;
  anticipationId?: string | null;
  kind?: "REFUND" | "ANTICIPATION_DISCOUNT";
  amountCents: string;
  date: string;
  reason: string;
}

export interface InvoiceSummaryItem {
  id: string;
  revision: string;
  cardId: string;
  cardName: string;
  cycle: string;
  closingDate: string;
  dueDate: string;
  grossCents: string;
  refundCents?: string;
  anticipationDiscountCents?: string;
  adjustmentCents: string;
  netTotalCents: string;
  historicalPaidCents: string;
  cashPaidCents: string;
  totalPaidCents: string;
  remainingCents: string;
  status: "OPEN" | "CLOSED" | "PARTIALLY_PAID" | "PAID" | "OVERDUE";
  hasPartialPayment: boolean;
  items: InvoiceItemDetail[];
  payments: InvoicePaymentDetail[];
  adjustments: InvoiceAdjustmentDetail[];
}

export interface CreditAnticipationItemDetail {
  id: string;
  installmentId: string;
  sequence: number;
  fromInvoiceId: string;
  fromCycle: string;
  toInvoiceId: string;
  toCycle: string;
  nominalAmountCents: string;
  discountAllocatedCents: string;
  netAmountCents: string;
}

export interface CreditAnticipationRecordItem {
  id: string;
  revision: string;
  purchaseId: string;
  cardId: string;
  targetInvoiceId: string;
  targetCycle: string;
  date: string;
  nominalTotalCents: string;
  discountCents: string;
  netTotalCents: string;
  note: string | null;
  status: "ACTIVE" | "REVERSED";
  reversedAt: string | null;
  reversalReason: string | null;
  createdAt: string;
  canReverse: boolean;
  reverseBlockedReason: string | null;
  items: CreditAnticipationItemDetail[];
}

export interface CreditPurchaseInstallmentItem {
  id: string;
  revision: string;
  sequence: number;
  invoiceId: string;
  invoiceCycle: string;
  closingDate: string;
  dueDate: string;
  invoiceStatus: "OPEN" | "CLOSED" | "PARTIALLY_PAID" | "PAID" | "OVERDUE";
  isInvoiceClosed: boolean;
  amountCents: string;
  historicalPaidCents: string;
  isHistoricalPaid: boolean;
  refundCents?: string;
  anticipationDiscountCents?: string;
  adjustedCents: string;
  netAmountCents: string;
  allocatedPaidCents: string;
  totalPaidCents: string;
  remainingCents: string;
  hasCashPayments: boolean;
  hasAdjustments: boolean;
  invoiceHasCashPayments: boolean;
  isAnticipated?: boolean;
  activeAnticipationId?: string | null;
  originalInvoiceCycle?: string | null;
  anticipatedToCycle?: string | null;
  canAnticipate?: boolean;
  anticipationIneligibleReason?: string | null;
}

export interface CreditPurchaseItem {
  id: string;
  revision: string;
  cardId: string;
  categoryId: string;
  description: string;
  detail: string | null;
  totalCents: string;
  date: string;
  time: string | null;
  installmentCount: number;
  firstCycle: string;
  historicalPaidCount: number;
  note: string | null;
  refundCents?: string;
  anticipationDiscountCents?: string;
  adjustmentCents: string;
  netTotalCents: string;
  paidCents: string;
  remainingCents: string;
  paidInstallmentCount: number;
  hasCashPayments: boolean;
  hasCustomInstallments: boolean;
  hasActiveAnticipations?: boolean;
  anticipations?: CreditAnticipationRecordItem[];
  installments: CreditPurchaseInstallmentItem[];
}

export interface LoanAnticipationItemDetail {
  id: string;
  installmentId: string;
  sequence: number;
  dueDate: string;
  nominalRemainingCents: string;
  paidCents: string;
  discountCents: string;
  paymentId: string | null;
  cashTransactionId: string | null;
  adjustmentId: string | null;
}

export interface LoanAnticipationRecordItem {
  id: string;
  revision: string;
  loanId: string;
  accountId: string;
  date: string;
  time: string | null;
  nominalTotalCents: string;
  actualPayCents: string;
  discountCents: string;
  note: string | null;
  status: "ACTIVE" | "REVERSED";
  reversedAt: string | null;
  reversalReason: string | null;
  createdAt: string;
  canReverse: boolean;
  reverseBlockedReason: string | null;
  items: LoanAnticipationItemDetail[];
}

export interface LoanInstallmentItem {
  id: string;
  revision: string;
  sequence: number;
  dueDate: string;
  amountCents: string;
  adjustedReductionCents: string;
  netAmountCents: string;
  totalPaidCents: string;
  remainingCents: string;
  state: "PENDING" | "PARTIALLY_PAID" | "PAID" | "OVERDUE";
  isAnticipated?: boolean;
  activeAnticipationId?: string | null;
  payments: Array<{
    id: string;
    revision: string;
    accountId: string;
    amountCents: string;
    date: string;
    note: string | null;
    anticipationId?: string | null;
  }>;
}

export interface LoanSummaryItem {
  id: string;
  revision: string;
  lender: string;
  name: string;
  principalCents: string | null;
  interestAndFeesCents: string | null;
  date: string;
  receivedAccountId: string | null;
  defaultPayerAccountId: string | null;
  isPreexisting: boolean;
  note: string | null;
  totalContractedCents: string;
  totalDiscountedCents: string;
  netObligationCents: string;
  totalPaidCents: string;
  remainingCents: string;
  paidInstallmentCount: number;
  totalInstallmentCount: number;
  monetaryProgressPercent: number;
  isPaidOff: boolean;
  hasOverdue: boolean;
  hasActiveAnticipations?: boolean;
  anticipations?: LoanAnticipationRecordItem[];
  installments: LoanInstallmentItem[];
}

export type RecurringFrequency = "WEEKLY" | "MONTHLY" | "YEARLY" | "CUSTOM_DAYS";
export type RecurringScheduleMode = "FIXED_DAY" | "NTH_BUSINESS_DAY" | "LAST_BUSINESS_DAY";
export type BusinessDayAdjustment = "NONE" | "NEXT_BUSINESS_DAY" | "PREVIOUS_BUSINESS_DAY";
export type HolidayCalendar = "BR_NATIONAL" | "BR_BANKING" | "NONE";

export interface RecurringRuleItem {
  id: string;
  revision: string;
  type: "INCOME" | "EXPENSE";
  paymentMethod: "ACCOUNT" | "CREDIT_CARD";
  description: string;
  expectedAmountCents: string;
  categoryId: string;
  detail: string | null;
  accountId: string | null;
  cardId: string | null;
  frequency: RecurringFrequency;
  intervalValue: number;
  startDate: string;
  endDate: string | null;
  active: boolean;
  note: string | null;
  scheduleMode: RecurringScheduleMode;
  businessDayAdjustment: BusinessDayAdjustment;
  businessDayIndex: number | null;
  holidayCalendar: HolidayCalendar;
}

export interface RecurringRulesResponse {
  asOfDate: string;
  horizonMonths: number;
  horizonEndDate: string;
  generatedCount: number;
  rules: RecurringRuleItem[];
  occurrences: RecurringOccurrenceItem[];
}

export interface RecurringOccurrenceItem {
  id: string;
  revision: string;
  ruleId: string;
  plannedDate: string;
  effectiveDate: string;
  plannedAmountCents: string;
  status: "PLANNED" | "REALIZED" | "SKIPPED" | "CANCELLED";
  realizedSourceType: string | null;
  realizedSourceId: string | null;
  overrideDescription: string | null;
  overrideNote: string | null;
}

export interface BudgetSummaryItem {
  budgetId: string;
  revision: string;
  isInheritedFromPreviousMonth: boolean;
  categoryId: string;
  categoryName: string;
  limitCents: string;
  realizedCents: string;
  committedPendingCents: string;
  recurringPlannedCents: string;
  totalConsumedCents: string;
  remainingCents: string;
  exceededCents: string;
  usagePercent: number;
  alertLevel: "OK" | "WARNING" | "EXCEEDED";
}

export interface ProjectionResponse {
  asOfDate: string;
  horizonMonths: number;
  accountId: string | null;
  includeBudgetScenario: boolean;
  startingRealBalanceCents: string;
  overdueIncludedCount: number;
  overdueNetCents: string;
  hasAnyNegativeBalance: boolean;
  months: Array<{
    yearMonth: string;
    openingBalanceCents: string;
    expectedInflowsCents: string;
    expectedOutflowsCents: string;
    budgetScenarioExtraOutflowCents: string;
    netResultCents: string;
    closingBalanceCents: string;
    lowestProjectedBalanceCents: string;
    lowestBalanceDate: string | null;
    hasIntraMonthNegativeBalance: boolean;
    hasNegativeBalanceRisk: boolean;
    items: Array<{
      id: string;
      title: string;
      subtitle: string;
      date: string;
      signedAmountCents: string;
      isOverdueAssumedToday: boolean;
      isVirtualCardCycle: boolean;
      isBudgetScenarioItem: boolean;
      isNonIncomeInflow: boolean;
      isTransferItem: boolean;
      accountId: string | null;
    }>;
  }>;
}

export interface GoalSummaryItem {
  id: string;
  revision: string;
  name: string;
  targetCents: string;
  totalReservedCents: string;
  remainingToTargetCents: string;
  progressPercent: number;
  state: "ACTIVE" | "PAUSED" | "COMPLETED" | "ARCHIVED";
  deadline: string | null;
  allocationsByAccount: Array<{
    accountId: string;
    accountName: string;
    reservedCents: string;
  }>;
}

export interface CalendarResponse {
  yearMonth: string;
  mode: FinancialMode;
  showIncomeHeatmap: boolean;
  totalRealizedExpenseCents: string;
  totalPendingExpenseCents: string;
  totalRealizedIncomeCents: string;
  totalPendingIncomeCents: string;
  totalTransferCents: string;
  days: Array<{
    date: string;
    realizedExpenseCents: string;
    pendingExpenseCents: string;
    realizedIncomeCents: string;
    pendingIncomeCents: string;
    transferCents: string;
    hasFutureCommitment: boolean;
    hasOverdueCommitment: boolean;
    intensityLevel: number;
    itemCount: number;
    events: Array<{
      id: string;
      kind: string;
      title: string;
      amountCents: string;
      isIncome: boolean;
      isPending: boolean;
    }>;
  }>;
}

export interface ReminderAlertItem {
  dedupKey: string;
  type: string;
  referenceId: string;
  targetDate: string;
  title: string;
  publicBody: string;
  sensitiveBody: string;
}

export interface ReminderPreferenceItem {
  id: string;
  revision: string;
  type: "INVOICE_DUE" | "LOAN_DUE" | "RECURRING_DUE" | "BUDGET_ALERT" | "GOAL_DEADLINE";
  enabled: boolean;
  daysBefore: number;
  preferredHour: number;
  preferredMinute: number;
}

export interface ReportedConflictItem {
  id: string;
  deviceId: string | null;
  operationId: string;
  entityType: string;
  entityId: string;
  command: string;
  expectedRevision: string | null;
  serverRevision: string | null;
  summary: string;
  resolved: boolean;
  createdAt: string;
}

export interface BackupPreviewResponse {
  encrypted: boolean;
  schemaVersion: number;
  appVersion: string;
  exportedAtUtc: string;
  accountCount: number;
  categoryCount: number;
  transactionCount: number;
  creditCardCount: number;
  loanCount: number;
  recurringRuleCount: number;
  budgetCount: number;
  goalCount: number;
  consolidatedBalanceCents: string;
}

export interface BackupRestoreResponse {
  restored: boolean;
  datasetId: string;
  previousEpoch: string;
  newEpoch: string;
  currentCursor: string;
  revokedDevicesCount: number;
  accountCount: number;
  transactionCount: number;
  consolidatedBalanceCents: string;
}

function buildQuery(params: Record<string, string | number | boolean | null | undefined>): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "") {
      sp.set(k, String(v));
    }
  }
  const qs = sp.toString();
  return qs ? `?${qs}` : "";
}

export function triggerBrowserDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export const FINANCE_QUERY_PREFIXES = [
  "dashboard",
  "accounts",
  "categories",
  "transactions",
  "transfers",
  "credit-cards",
  "invoices",
  "credit-purchases",
  "loans",
  "recurring-rules",
  "planning-budgets",
  "planning-projection",
  "planning-goals",
  "calendar",
  "period-report",
  "reminders",
  "reminder-preferences",
  "conflicts",
  "session",
  "devices",
] as const;

export async function invalidateAllFinancialQueries(queryClient: QueryClient): Promise<void> {
  await Promise.all(
    FINANCE_QUERY_PREFIXES.map((key) => queryClient.invalidateQueries({ queryKey: [key] })),
  );
}

export const financeApi = {
  executeCommand: (
    command: string,
    payload: Record<string, unknown>,
    expectedRevisions: ExpectedRevision[] = [],
    operationId?: string,
  ) => {
    const opId = operationId ?? newClientUuid();
    return apiFetch<CommandExecutionResult>("/api/v1/commands", {
      method: "POST",
      headers: { "Idempotency-Key": opId },
      body: JSON.stringify({
        operationId: opId,
        commandVersion: 1,
        command,
        dependsOn: [],
        expectedRevisions,
        payload,
      }),
    });
  },

  getCommandOperation: (operationId: string) =>
    apiFetch<CommandExecutionResult>(`/api/v1/commands/${encodeURIComponent(operationId)}`),

  getDashboard: (params: {
    mode?: FinancialMode;
    preset?: PeriodPreset;
    lastNDays?: number;
    startDate?: string;
    endDate?: string;
    accountId?: string;
    cardId?: string;
    categoryId?: string;
  }) => apiFetch<DashboardResponse>(`/api/v1/dashboard${buildQuery(params)}`),

  getPeriodReport: (params: {
    startDate: string;
    endDate: string;
    mode?: FinancialMode;
    accountId?: string;
    cardId?: string;
    categoryId?: string;
  }) => apiFetch<PeriodReportResponse>(`/api/v1/reports/period${buildQuery(params)}`),

  getCalendar: (params: {
    yearMonth: string;
    mode?: FinancialMode;
    showIncomeHeatmap?: boolean;
    accountId?: string;
    cardId?: string;
    categoryId?: string;
  }) => apiFetch<CalendarResponse>(`/api/v1/calendar${buildQuery(params)}`),

  listAccounts: (includeArchived = true) =>
    apiFetch<AccountsResponse>(`/api/v1/accounts${buildQuery({ includeArchived })}`),

  listCategories: () => apiFetch<{ items: CategoryItem[] }>("/api/v1/categories"),

  listTransactions: (params: {
    startDate?: string;
    endDate?: string;
    accountId?: string;
    categoryId?: string;
    type?: string;
    q?: string;
    sort?: string;
    limit?: number;
    offset?: number;
  }) => apiFetch<TransactionsResponse>(`/api/v1/transactions${buildQuery(params)}`),

  listTransfers: () => apiFetch<{ items: TransferItem[] }>("/api/v1/transfers"),

  listCreditCards: () => apiFetch<{ items: CreditCardItem[] }>("/api/v1/credit-cards"),

  listInvoices: (cardId?: string) =>
    apiFetch<{ items: InvoiceSummaryItem[] }>(`/api/v1/invoices${buildQuery({ cardId })}`),

  listCreditPurchases: (cardId?: string) =>
    apiFetch<{ items: CreditPurchaseItem[] }>(`/api/v1/credit-purchases${buildQuery({ cardId })}`),

  getCreditPurchase: (purchaseId: string) =>
    apiFetch<CreditPurchaseItem>(`/api/v1/credit-purchases/${purchaseId}`),

  listLoans: () => apiFetch<{ items: LoanSummaryItem[] }>("/api/v1/loans"),

  listRecurringRules: () => apiFetch<RecurringRulesResponse>("/api/v1/recurring-rules"),

  ensureRecurringHorizon: (horizonMonths = 12) =>
    apiFetch<{
      asOfDate: string;
      horizonMonths: number;
      horizonEndDate: string;
      generatedCount: number;
      currentCursor: string;
    }>(`/api/v1/recurring-rules/ensure-horizon${buildQuery({ horizonMonths })}`, {
      method: "POST",
    }),

  getPlanningBudgets: (yearMonth: string) =>
    apiFetch<{ yearMonth: string; items: BudgetSummaryItem[] }>(
      `/api/v1/planning/budgets${buildQuery({ yearMonth })}`,
    ),

  getPlanningProjection: (params: {
    horizonMonths?: number;
    accountId?: string;
    includeBudgetScenario?: boolean;
  }) => apiFetch<ProjectionResponse>(`/api/v1/planning/projection${buildQuery(params)}`),

  getPlanningGoals: () => apiFetch<{ asOfDate: string; items: GoalSummaryItem[] }>("/api/v1/planning/goals"),

  evaluateReminders: () => apiFetch<{ asOfDate: string; items: ReminderAlertItem[] }>("/api/v1/reminders/evaluate"),

  listReminderPreferences: () =>
    apiFetch<{ items: ReminderPreferenceItem[] }>("/api/v1/reminder-preferences"),

  listConflicts: (includeResolved = false) =>
    apiFetch<{ items: ReportedConflictItem[] }>(`/api/v1/conflicts${buildQuery({ includeResolved })}`),

  exportBackup: (payload: { password?: string | null; allowUnencrypted?: boolean }) =>
    apiFetchBlob("/api/v1/backup/export", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  previewBackup: (payload: { backupContentBase64: string; password?: string | null }) =>
    apiFetch<BackupPreviewResponse>("/api/v1/backup/preview", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  restoreBackup: (payload: {
    backupContentBase64: string;
    password?: string | null;
    confirmReplace: boolean;
    revokeAllDevices: boolean;
  }) =>
    apiFetch<BackupRestoreResponse>("/api/v1/backup/restore", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  downloadXlsx: (params: { scope?: "COMPLETE" | "PERIOD"; mode?: FinancialMode; startDate?: string; endDate?: string }) =>
    apiFetchBlob(`/api/v1/exports/xlsx${buildQuery(params)}`),

  downloadCsv: (params: { scope?: "COMPLETE" | "PERIOD"; startDate?: string; endDate?: string }) =>
    apiFetchBlob(`/api/v1/exports/csv${buildQuery(params)}`),
};
