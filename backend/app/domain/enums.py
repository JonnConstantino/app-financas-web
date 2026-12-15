from __future__ import annotations

from enum import StrEnum


class AccountType(StrEnum):
    BANK = "BANK"
    CASH = "CASH"


class CategoryType(StrEnum):
    EXPENSE = "EXPENSE"
    INCOME = "INCOME"


class TransactionType(StrEnum):
    RECEIPT = "RECEIPT"
    DIRECT_EXPENSE = "DIRECT_EXPENSE"
    TRANSFER_IN = "TRANSFER_IN"
    TRANSFER_OUT = "TRANSFER_OUT"
    INVOICE_PAYMENT = "INVOICE_PAYMENT"
    LOAN_DISBURSEMENT = "LOAN_DISBURSEMENT"
    LOAN_PAYMENT = "LOAN_PAYMENT"
    BALANCE_ADJUSTMENT = "BALANCE_ADJUSTMENT"


class CashFlowDirection(StrEnum):
    IN = "IN"
    OUT = "OUT"


class FinancialMode(StrEnum):
    BUDGET = "BUDGET"
    CASH = "CASH"
    PURCHASES = "PURCHASES"


class InvoiceStatus(StrEnum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"
    PARTIALLY_PAID = "PARTIALLY_PAID"
    PAID = "PAID"
    OVERDUE = "OVERDUE"


class CreditAdjustmentKind(StrEnum):
    REFUND = "REFUND"
    ANTICIPATION_DISCOUNT = "ANTICIPATION_DISCOUNT"


class AnticipationStatus(StrEnum):
    ACTIVE = "ACTIVE"
    REVERSED = "REVERSED"


class RecurringFrequency(StrEnum):
    WEEKLY = "WEEKLY"
    MONTHLY = "MONTHLY"
    YEARLY = "YEARLY"
    CUSTOM_DAYS = "CUSTOM_DAYS"


class RecurringScheduleMode(StrEnum):
    FIXED_DAY = "FIXED_DAY"
    NTH_BUSINESS_DAY = "NTH_BUSINESS_DAY"
    LAST_BUSINESS_DAY = "LAST_BUSINESS_DAY"


class BusinessDayAdjustment(StrEnum):
    NONE = "NONE"
    NEXT_BUSINESS_DAY = "NEXT_BUSINESS_DAY"
    PREVIOUS_BUSINESS_DAY = "PREVIOUS_BUSINESS_DAY"


class HolidayCalendar(StrEnum):
    BR_NATIONAL = "BR_NATIONAL"
    BR_BANKING = "BR_BANKING"
    NONE = "NONE"


class RecurringPaymentMethod(StrEnum):
    ACCOUNT = "ACCOUNT"
    CREDIT_CARD = "CREDIT_CARD"


class OccurrenceStatus(StrEnum):
    PLANNED = "PLANNED"
    REALIZED = "REALIZED"
    SKIPPED = "SKIPPED"
    CANCELLED = "CANCELLED"


class GoalState(StrEnum):
    ACTIVE = "ACTIVE"
    COMPLETED = "COMPLETED"
    ARCHIVED = "ARCHIVED"


class ReminderType(StrEnum):
    INVOICE_DUE = "INVOICE_DUE"
    LOAN_DUE = "LOAN_DUE"
    RECURRING_DUE = "RECURRING_DUE"
    BUDGET_ALERT = "BUDGET_ALERT"
    BACKUP_REMINDER = "BACKUP_REMINDER"


class PeriodPreset(StrEnum):
    TODAY = "TODAY"
    YESTERDAY = "YESTERDAY"
    THIS_WEEK = "THIS_WEEK"
    LAST_7_DAYS = "LAST_7_DAYS"
    THIS_MONTH = "THIS_MONTH"
    PREVIOUS_MONTH = "PREVIOUS_MONTH"
    LAST_30_DAYS = "LAST_30_DAYS"
    THIS_SEMESTER = "THIS_SEMESTER"
    THIS_YEAR = "THIS_YEAR"
    ALL_TIME = "ALL_TIME"
    LAST_N_DAYS = "LAST_N_DAYS"
    CUSTOM = "CUSTOM"
