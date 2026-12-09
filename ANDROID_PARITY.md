# Inventário de Paridade Android — `app-financas-web`

**Data:** 2026-12-09  
**Repositório de referência (somente leitura):** `JonnConstantino/app-financas-android` (checkout irmão `/home/jhonatan/Documents/Projects/MyFinanceApp_Android`)  
**SHA de referência fixado:** `82578f4c3efba87484865dfa2739691d165bf4f6`  
**Versão Android auditada:** `1.0.0` (`versionCode = 1`, Room `version = 1`, `BackupSchemaVersion = 1`)  
**Documentos normativos lidos:** `ESPECIFICACAO_FINANCAS_WEB.md`, `CONTRATO_SYNC_V1.md`, `ESPECIFICACAO_APP_FINANCAS_V2.md`, `ARCHITECTURE.md`, `README.md`, `REVIEW_REPORT.md`, `ESPECIFICACAO_SYNC_ANDROID.md`.

> Nenhuma alteração foi feita no repositório Android. Todos os nomes de entidades, campos, enums, FKs, índices, regras financeiras e comandos abaixo foram extraídos diretamente do código-fonte Kotlin no SHA fixado.

---

## 1. Achados Críticos de Identidade, Esquema e Sincronização

1. **IDs primários já são UUID v4 (`String`) em quase todas as tabelas:**
   - Em `Entities.kt` e `FinanceRepository.kt`, todas as 20 entidades financeiras criam IDs com `UUID.randomUUID().toString()`.
   - **Exceção encontrada em `DefaultSeeds.kt`:** `ReminderPreferenceEntity` utiliza IDs literais fixos (`"rem_invoice_due"`, `"rem_loan_due"`, `"rem_recurring_due"`, `"rem_budget_alert"`, `"rem_backup"`) e possui índice único em `type`.
   - **Implicação para `CONTRATO_SYNC_V1.md`:** as 20 tabelas de fatos financeiros já possuem UUIDs estáveis e não exigem tabela de mapeamento de chave primária (apenas validação de formato UUID no bootstrap/sync; para registros de testes/legado com IDs não-UUID, o contrato prevê mapeamento bijetivo persistente se ocorrerem). Já `reminder_preferences` usa `type` como chave natural única; se for sincronizada, deve mapear ou padronizar UUID determinístico (UUIDv5) ou permanecer configuração por dispositivo (ver seção 2.1).
2. **Escopo de entidades sincronizadas vs. locais ao dispositivo:**
   - **20 entidades financeiras compartilhadas (sincronizadas):** `accounts`, `credit_cards`, `categories`, `transactions`, `transfers`, `credit_purchases`, `invoices`, `credit_installments`, `invoice_payments`, `invoice_allocations`, `credit_adjustments`, `loans`, `loan_installments`, `loan_payments`, `loan_adjustments`, `recurring_rules`, `recurring_occurrences`, `budgets`, `goals`, `goal_reservation_events`.
   - **1 entidade de configuração de lembretes (`reminder_preferences`):** incluída no backup JSON do Android (`BackupPayloadV1.reminderPreferences`), mas notificações locais Android (`WorkManager`) e lembretes de interface web são específicos de canal. **Decisão documentada:** persistir `reminder_preferences` no PostgreSQL (para permitir compatibilidade integral com `BackupPayloadV1` e lembretes na web), mantendo `reminder_deliveries` **estritamente local** ao dispositivo (nunca sincronizada nem incluída em `BackupPayloadV1`).
   - **Excluídos da sincronização:** `reminder_deliveries`, `AppPreferences` (`DataStore`: `onboardingCompleted`, `hideValues`, `themeMode`, `defaultFinancialMode`, `biometricLockEnabled`, `lockTimeoutSeconds`, `preventScreenshots`, `showSensitiveOnLockScreen`, `lastManualBackupTimestamp`, `backupReminderDays`, `categoriesSeeded`), caches, relatórios calculados, sessão/tokens e arquivos temporários.
3. **Diferença de representação JSON entre Backup V1 e Sync V1:**
   - Em `BackupEnvelopeModels.kt` (Android V1), valores monetários são `Long` JSON numbers e timestamps são `epochMillis: Long`.
   - Em `CONTRATO_SYNC_V1.md`, **normativo para a API `/api/v1` e sync**, dinheiro é **string decimal inteira assinada** (ex.: `"1250"`, `"-5000"`), revisões/cursores são strings decimais (ex.: `"7"`), datas são ISO `YYYY-MM-DD`, competências `YYYY-MM`, horas `HH:mm[:ss]` anuláveis e timestamps técnicos são **UTC RFC3339** (ex.: `"2026-12-09T12:00:00Z"`).
   - O codec de backup portável no servidor (Fase 4) deverá preservar compatibilidade exata com `BackupContainerDto`/`BackupPayloadV1` (incluindo `PBKDF2WithHmacSHA256` 120.000 iterações + `AES-256-GCM` + `payloadSha256`) somente após teste cruzado com bytes reais gerados pelo Android.
4. **Lacuna encontrada em `FinanceRepository.kt` (para coordenar antes da Fase 2/Android Sync):**
   - Em `FinanceRepository.kt`, os métodos `createCategory`, `updateCategory`, `deleteOrArchiveCategory` e `unarchiveCategory` **não** estão protegidos pelo `writeMutex` (ao contrário das demais escritas) e `deleteOrArchiveCategory` realiza exclusão/reassociação em massa. No backend Python, **todas** as mutações (inclusive categorias) rodarão sob transação PostgreSQL + lock de dataset/agregados e registrarão todas as entidades afetadas no journal.
   - Em `FinanceRepository.kt`, `updateLoanInstallment` permite alterar `dueDate` e `amountCents` recalculando `loan.totalContractedCents`, mas não verifica `loanAdjustments` já aplicadas; no backend validaremos `newAmountCents >= paid + adjustments` e manteremos paridade estrita.
   - Em `Entities.kt`, `invoice_allocations.paymentId` usa `ForeignKey.CASCADE` e `goal_reservation_events.linkedTransferId` usa `ForeignKey.SET_NULL`. No backend PostgreSQL, conforme `CONTRATO_SYNC_V1.md` ("evitar cascade destrutivo que perca tombstones"), toda exclusão ou recomputação de `invoice_allocations` e `goal_reservation_events` será executada **explicitamente** na transação de serviço, emitindo tombstones/upserts individuais no journal para cada linha afetada.
   - Em `FinanceRepository.kt` (linhas 605 e 1859 vs. `PlanningAndGoalsEngineTest.kt` linha 242): `confirmRecurringOccurrence` grava `realizedSourceType = "TRANSACTION"` ou `"CREDIT_PURCHASE"` e na transação grava `sourceType = "RECURRING"`. No teste unitário há fixture com `"DIRECT_EXPENSE"`. No contrato v1 padronizamos os valores reais produzidos pelo repositório: `realizedSourceType in {"TRANSACTION", "CREDIT_PURCHASE"}` e `Transaction.sourceType in {"TRANSFER", "INVOICE_PAYMENT", "LOAN_DISBURSEMENT", "LOAN_PAYMENT", "RECONCILIATION", "RECURRING"}`.

---

## 2. Inventário Completo de Enums (1:1 com `DomainModels.kt` e `DateUtils.kt`)

| Enum Kotlin | Valores persistidos/JSON (exatos) | Uso | Sincronizado? |
|---|---|---|---|
| `AccountType` | `BANK`, `CASH` | `accounts.type` | Sim |
| `CategoryType` | `EXPENSE`, `INCOME` | `categories.type`, `recurring_rules.type` | Sim |
| `TransactionType` | `RECEIPT`, `DIRECT_EXPENSE`, `TRANSFER_IN`, `TRANSFER_OUT`, `INVOICE_PAYMENT`, `LOAN_DISBURSEMENT`, `LOAN_PAYMENT`, `BALANCE_ADJUSTMENT` | `transactions.type` | Sim |
| `CashFlowDirection` | `IN`, `OUT` | `transactions.direction` | Sim |
| `RecurringFrequency` | `WEEKLY`, `MONTHLY`, `YEARLY`, `CUSTOM_DAYS` | `recurring_rules.frequency` | Sim |
| `RecurringPaymentMethod` | `ACCOUNT`, `CREDIT_CARD` | `recurring_rules.payment_method` | Sim |
| `OccurrenceStatus` | `PLANNED`, `REALIZED`, `SKIPPED`, `CANCELLED` | `recurring_occurrences.status` | Sim |
| `GoalState` | `ACTIVE`, `COMPLETED`, `ARCHIVED` | `goals.state` | Sim |
| `ReminderType` | `INVOICE_DUE`, `LOAN_DUE`, `RECURRING_DUE`, `BUDGET_ALERT`, `BACKUP_REMINDER` | `reminder_preferences.type` | Opcional / Backup |
| `FinancialMode` | `BUDGET`, `CASH`, `PURCHASES` | Consultas de relatório/calendário | Apenas consulta/UI |
| `InvoiceStatus` | `OPEN`, `CLOSED`, `PARTIALLY_PAID`, `PAID`, `OVERDUE` | Derivado em `CreditCardEngine` | Não persistido |
| `LoanInstallmentState` | `PENDING`, `PARTIALLY_PAID`, `PAID`, `OVERDUE` | Derivado em `LoanEngine` | Não persistido |
| `BudgetAlertLevel` | `OK`, `WARNING`, `EXCEEDED` | Derivado em `PlanningEngine` | Não persistido |
| `CommitmentKind` | `INVOICE`, `LOAN_INSTALLMENT`, `RECURRING_EXPENSE`, `RECURRING_INCOME` | Derivado em `FinancialReportEngine` | Não persistido |
| `PeriodPreset` | `TODAY`, `YESTERDAY`, `THIS_WEEK`, `LAST_7_DAYS`, `THIS_MONTH`, `PREVIOUS_MONTH`, `LAST_30_DAYS`, `THIS_SEMESTER`, `THIS_YEAR`, `ALL_TIME`, `LAST_N_DAYS`, `CUSTOM` | Filtros de período | Apenas consulta/UI |
| `TransactionSortOrder` | `DATE_DESC`, `DATE_ASC`, `AMOUNT_DESC`, `AMOUNT_ASC` | Ordenação de listagem | Apenas consulta/UI |
| `ThemeMode` | `SYSTEM`, `LIGHT`, `DARK` | Preferência cosmética local | Não sincronizado |

---

## 3. Mapeamento de Entidades, Campos, Tipos, FKs e Constraints

Convenção de tipos PostgreSQL / API v1:
- **UUID:** `VARCHAR(36)` / `UUID` no banco; string UUID no JSON.
- **Dinheiro:** `BIGINT` em PostgreSQL (centavos inteiros, sempre validados dentro de `[-99_999_999_999, +99_999_999_999]`, i.e., `MAX_CENTS = 999_999_999_99`); string decimal inteira assinada no JSON da API v1.
- **Cor (`colorHex`):** `BIGINT` (ARGB 32-bit unsigned armazenado como inteiro 64-bit, ex.: `0xFF7C3AED` = `4286331629`, preservando paridade exata com Kotlin `Long`).
- **Datas financeiras:** `DATE` no PostgreSQL; `YYYY-MM-DD` no JSON.
- **Hora opcional:** `TIME` anulável no PostgreSQL; `HH:mm` ou `HH:mm:ss` ou `null` no JSON (nunca inventar `00:00`).
- **Competência (`YearMonth`):** `VARCHAR(7)` (`YYYY-MM`) com check regex `^\d{4}-(0[1-9]|1[0-2])$`.
- **Timestamps técnicos:** `TIMESTAMPTZ` (UTC) no PostgreSQL; RFC3339 UTC no JSON.

### 3.1 Tabela de Entidades Persistidas (22 tabelas Room -> PostgreSQL)

| # | Tabela Room / PG | Tipo no Sync (`entityType`) | Campos (Nome JSON camelCase : Tipo / Nulabilidade) | FKs e Ação | Índices e Unicidades |
|---|---|---|---|---|---|
| 1 | `accounts` | `account` | `id` (UUID), `name` (str), `type` (`AccountType`), `openingBalanceCents` (cents), `openingDate` (date), `colorHex` (int64), `iconName` (str), `archived` (bool), `createdAt`, `updatedAt` | — | `idx(archived)` |
| 2 | `credit_cards` | `credit_card` | `id` (UUID), `accountId` (UUID), `name` (str), `limitCents` (cents?), `closingDay` (int 1..31), `dueDay` (int 1..31), `colorHex` (int64), `archived` (bool), `createdAt`, `updatedAt` | `accountId -> accounts.id` RESTRICT | `idx(accountId)`, `idx(archived)` |
| 3 | `categories` | `category` | `id` (UUID), `type` (`CategoryType`), `name` (str), `colorHex` (int64), `iconName` (str), `archived` (bool), `createdAt`, `updatedAt` | — | `idx(type, archived)`; unicidade funcional case-insensitive trim em categorias ativas do mesmo `type` (partial unique index PG `WHERE NOT archived`) |
| 4 | `transactions` | `transaction` | `id` (UUID), `type` (`TransactionType`), `direction` (`CashFlowDirection`), `description` (str), `amountCents` (cents > 0), `categoryId` (UUID?), `detail` (str?), `date` (date), `time` (time?), `note` (str?), `accountId` (UUID), `sourceType` (str?), `sourceId` (UUID?), `createdAt`, `updatedAt` | `accountId -> accounts.id` RESTRICT; `categoryId -> categories.id` RESTRICT | `idx(accountId)`, `idx(categoryId)`, `idx(date)`, `idx(type)`, `idx(sourceType, sourceId)` |
| 5 | `transfers` | `transfer` | `id` (UUID), `fromAccountId` (UUID), `toAccountId` (UUID), `amountCents` (cents > 0), `date` (date), `time` (time?), `note` (str?), `outTransactionId` (UUID), `inTransactionId` (UUID), `createdAt`, `updatedAt` | `fromAccountId`, `toAccountId -> accounts.id` RESTRICT; `outTransactionId`, `inTransactionId -> transactions.id` RESTRICT | `UNIQUE(outTransactionId)`, `UNIQUE(inTransactionId)`, `CHECK(fromAccountId <> toAccountId)`, `idx(fromAccountId)`, `idx(toAccountId)`, `idx(date)` |
| 6 | `credit_purchases` | `credit_purchase` | `id` (UUID), `cardId` (UUID), `categoryId` (UUID), `description` (str), `detail` (str?), `totalCents` (cents > 0), `date` (date), `time` (time?), `installmentCount` (int 1..120), `firstCycle` (YYYY-MM), `historicalPaidCount` (int 0..installmentCount), `note` (str?), `createdAt`, `updatedAt` | `cardId -> credit_cards.id` RESTRICT; `categoryId -> categories.id` RESTRICT | `idx(cardId)`, `idx(categoryId)`, `idx(date)` |
| 7 | `invoices` | `invoice` | `id` (UUID), `cardId` (UUID), `cycle` (YYYY-MM), `closingDate` (date), `dueDate` (date), `createdAt`, `updatedAt` | `cardId -> credit_cards.id` RESTRICT | `UNIQUE(cardId, cycle)`, `idx(dueDate)`, `idx(closingDate)` |
| 8 | `credit_installments` | `credit_installment` | `id` (UUID), `purchaseId` (UUID), `invoiceId` (UUID), `sequence` (int >= 1), `amountCents` (cents > 0), `historicalPaidCents` (cents 0..amountCents), `createdAt`, `updatedAt` | `purchaseId -> credit_purchases.id` RESTRICT; `invoiceId -> invoices.id` RESTRICT | `UNIQUE(purchaseId, sequence)`, `idx(invoiceId)` |
| 9 | `invoice_payments` | `invoice_payment` | `id` (UUID), `invoiceId` (UUID), `accountId` (UUID), `amountCents` (cents > 0), `date` (date), `time` (time?), `cashTransactionId` (UUID), `note` (str?), `createdAt`, `updatedAt` | `invoiceId -> invoices.id`, `accountId -> accounts.id`, `cashTransactionId -> transactions.id` RESTRICT | `UNIQUE(cashTransactionId)`, `idx(invoiceId)`, `idx(accountId)`, `idx(date)` |
| 10 | `invoice_allocations` | `invoice_allocation` | `id` (UUID), `paymentId` (UUID), `installmentId` (UUID), `amountCents` (cents > 0), `createdAt` | `paymentId -> invoice_payments.id` RESTRICT (PG, limpeza explícita na transação p/ tombstones), `installmentId -> credit_installments.id` RESTRICT | `idx(paymentId)`, `idx(installmentId)` |
| 11 | `credit_adjustments` | `credit_adjustment` | `id` (UUID), `purchaseId` (UUID), `invoiceId` (UUID), `amountCents` (cents > 0), `date` (date), `reason` (str), `createdAt`, `updatedAt` | `purchaseId -> credit_purchases.id`, `invoiceId -> invoices.id` RESTRICT | `idx(purchaseId)`, `idx(invoiceId)`, `idx(date)` |
| 12 | `loans` | `loan` | `id` (UUID), `lender` (str), `name` (str), `principalCents` (cents?), `totalContractedCents` (cents > 0), `interestAndFeesCents` (cents?), `date` (date), `time` (time?), `receivedAccountId` (UUID?), `defaultPayerAccountId` (UUID?), `installmentCount` (int >= 1), `historicalPaidCount` (int >= 0), `isPreexisting` (bool), `note` (str?), `disbursementTransactionId` (UUID?), `createdAt`, `updatedAt` | `receivedAccountId`, `defaultPayerAccountId -> accounts.id` RESTRICT; `disbursementTransactionId -> transactions.id` RESTRICT | `UNIQUE(disbursementTransactionId)`, `idx(receivedAccountId)`, `idx(defaultPayerAccountId)` |
| 13 | `loan_installments` | `loan_installment` | `id` (UUID), `loanId` (UUID), `sequence` (int >= 1), `dueDate` (date), `amountCents` (cents > 0), `historicalPaidCents` (cents 0..amountCents), `createdAt`, `updatedAt` | `loanId -> loans.id` RESTRICT | `UNIQUE(loanId, sequence)`, `idx(dueDate)` |
| 14 | `loan_payments` | `loan_payment` | `id` (UUID), `installmentId` (UUID), `accountId` (UUID), `amountCents` (cents > 0), `date` (date), `time` (time?), `cashTransactionId` (UUID), `note` (str?), `createdAt`, `updatedAt` | `installmentId -> loan_installments.id`, `accountId -> accounts.id`, `cashTransactionId -> transactions.id` RESTRICT | `UNIQUE(cashTransactionId)`, `idx(installmentId)`, `idx(accountId)`, `idx(date)` |
| 15 | `loan_adjustments` | `loan_adjustment` | `id` (UUID), `loanId` (UUID), `installmentId` (UUID), `reductionCents` (cents > 0), `date` (date), `reason` (str), `createdAt`, `updatedAt` | `loanId -> loans.id`, `installmentId -> loan_installments.id` RESTRICT | `idx(loanId)`, `idx(installmentId)`, `idx(date)` |
| 16 | `recurring_rules` | `recurring_rule` | `id` (UUID), `type` (`CategoryType`), `paymentMethod` (`RecurringPaymentMethod`), `description` (str), `expectedAmountCents` (cents > 0), `categoryId` (UUID), `detail` (str?), `accountId` (UUID?), `cardId` (UUID?), `frequency` (`RecurringFrequency`), `intervalValue` (int >= 1), `startDate` (date), `endDate` (date?), `active` (bool), `note` (str?), `createdAt`, `updatedAt` | `categoryId -> categories.id`, `accountId -> accounts.id`, `cardId -> credit_cards.id` RESTRICT | `idx(categoryId)`, `idx(accountId)`, `idx(cardId)`, `idx(active)` |
| 17 | `recurring_occurrences` | `recurring_occurrence` | `id` (UUID), `ruleId` (UUID), `plannedDate` (date), `effectiveDate` (date), `plannedAmountCents` (cents > 0), `status` (`OccurrenceStatus`), `realizedSourceType` (str?), `realizedSourceId` (UUID?), `overrideDescription` (str?), `overrideNote` (str?), `createdAt`, `updatedAt` | `ruleId -> recurring_rules.id` RESTRICT | `UNIQUE(ruleId, plannedDate)`, `idx(effectiveDate)`, `idx(status)` |
| 18 | `budgets` | `budget` | `id` (UUID), `categoryId` (UUID), `yearMonth` (YYYY-MM), `limitCents` (cents > 0), `warningThresholdPercent` (int 1..100), `exceededThresholdPercent` (int >= warning), `repeatFollowingMonths` (bool), `createdAt`, `updatedAt` | `categoryId -> categories.id` RESTRICT | `UNIQUE(categoryId, yearMonth)`, `idx(yearMonth)` |
| 19 | `goals` | `goal` | `id` (UUID), `name` (str), `targetCents` (cents > 0), `deadline` (date?), `colorHex` (int64), `iconName` (str), `state` (`GoalState`), `note` (str?), `createdAt`, `updatedAt` | — | `idx(state)` |
| 20 | `goal_reservation_events` | `goal_reservation_event` | `id` (UUID), `goalId` (UUID), `accountId` (UUID), `signedAmountCents` (cents != 0), `date` (date), `note` (str?), `linkedTransferId` (UUID?), `createdAt` | `goalId -> goals.id`, `accountId -> accounts.id` RESTRICT; `linkedTransferId -> transfers.id` RESTRICT (limpeza explícita na transação p/ tombstones) | `idx(goalId)`, `idx(accountId)`, `idx(linkedTransferId)`, `idx(date)` |
| 21 | `reminder_preferences` | `reminder_preference` *(opcional/backup)* | `id` (str/UUID), `type` (`ReminderType`), `enabled` (bool), `daysBefore` (int 0..60), `preferredHour` (int 0..23), `preferredMinute` (int 0..59), `updatedAt` | — | `UNIQUE(type)` |
| 22 | `reminder_deliveries` | **NÃO SINCRONIZADA** | Local ao dispositivo Android (deduplicação `WorkManager`) | — | Fora do banco compartilhado de sync |

### 3.2 Ordem Topológica (DAG de Inserção / Exclusão)
- **Inserção (pais -> filhos):** `accounts` -> `categories` -> `credit_cards` -> `transactions` -> `transfers` -> `credit_purchases` -> `invoices` -> `credit_installments` -> `invoice_payments` -> `invoice_allocations` -> `credit_adjustments` -> `loans` -> `loan_installments` -> `loan_payments` -> `loan_adjustments` -> `recurring_rules` -> `recurring_occurrences` -> `budgets` -> `goals` -> `goal_reservation_events` -> `reminder_preferences`.
- **Exclusão (filhos -> pais):** exatamente inversa.

---

## 4. Mapeamento de Operações `FinanceRepository` -> Catálogo de Comandos v1

Todos os 35 métodos mutáveis públicos de `FinanceRepository.kt` foram mapeados para comandos semânticos versionados em `contracts/command-catalog-v1.md` e `contracts/command-catalog-v1.json`:

| Domínio | Método em `FinanceRepository.kt` | Comando v1 | Entidades criadas/modificadas/removidas na mesma transação |
|---|---|---|---|
| Contas | `createAccount` | `account.create` | `account` (upsert) |
| Contas | `updateAccount` | `account.update` | `account` (upsert); valida `openingDate <= earliestTx.date` |
| Contas | `archiveAccount` | `account.archive` | `account` (upsert `archived=true`); valida saldo == 0, reservado == 0, 0 cartões ativos, 0 regras ativas |
| Contas | `unarchiveAccount` | `account.unarchive` | `account` (upsert `archived=false`) |
| Contas | `reconcileAccountBalance` | `account.reconcile` | `transaction` (`BALANCE_ADJUSTMENT`, `sourceType="RECONCILIATION"`) se `diff != 0`; no-op se `diff == 0` |
| Categorias | `createCategory` | `category.create` | `category` (upsert); unicidade case-insensitive ativa por `type` |
| Categorias | `updateCategory` | `category.update` | `category` (upsert) |
| Categorias | `deleteOrArchiveCategory` (sem uso) | `category.delete` | `category` (tombstone) se sem referências |
| Categorias | `deleteOrArchiveCategory` (com reassociação) | `category.reassignAndDelete` | `transaction[]`, `credit_purchase[]`, `recurring_rule[]`, `budget[]` (upsert/tombstone se colisão de mês), `category` (tombstone) |
| Categorias | `deleteOrArchiveCategory` (arquivar) | `category.archive` | `category` (upsert `archived=true`) |
| Categorias | `unarchiveCategory` | `category.unarchive` | `category` (upsert `archived=false`) |
| Lançamentos | `saveDirectTransaction` (novo) | `directTransaction.create` | `category` opcional (se `promoteDetailToCategory`), `transaction` (`RECEIPT` ou `DIRECT_EXPENSE`) |
| Lançamentos | `saveDirectTransaction` (editar) | `directTransaction.update` | `category` opcional, `transaction`; bloqueia se `sourceType` não for `null` nem `"RECURRING"` |
| Lançamentos | `deleteDirectTransaction` | `directTransaction.delete` | `recurring_occurrence[]` (reverte para `PLANNED`), `transaction` (tombstone); bloqueia tipos vinculados |
| Transferências | `saveTransfer` (novo) | `transfer.create` | `transaction` (`TRANSFER_OUT`), `transaction` (`TRANSFER_IN`), `transfer`, `goal_reservation_event[]` (pares `-moveAmt/+moveAmt` se `reallocateReservationsIfNeeded`) |
| Transferências | `saveTransfer` (editar) | `transfer.update` | `goal_reservation_event[]` (tombstones antigos + novos se realocação), `transaction` (out+in), `transfer` |
| Transferências | `deleteTransfer` | `transfer.delete` | `goal_reservation_event[]` (tombstones), `transfer` (tombstone), `transaction` out+in (tombstones) |
| Cartões | `saveCreditCard` (novo) | `creditCard.create` | `credit_card` (upsert); valida `account.type == BANK` |
| Cartões | `saveCreditCard` (editar) | `creditCard.update` | `credit_card` (upsert) + `invoice[]` abertas futuras sem pagamento/histórico se `updateFutureUnpaidInvoices=true` |
| Cartões | `setCreditCardArchived` | `creditCard.setArchived` | `credit_card` (upsert) |
| Cartões | `saveCreditPurchase` (novo) | `creditPurchase.create` | `category` opcional, `credit_purchase`, `invoice[]` (cria se ciclo inexistente), `credit_installment[]` |
| Cartões | `saveCreditPurchase` (editar) | `creditPurchase.update` | `category` opcional, `credit_purchase`; se mudança estrutural (bloqueada se há alocações), recria `credit_installment[]` + `invoice[]` necessárias |
| Cartões | `deleteCreditPurchase` | `creditPurchase.delete` | `recurring_occurrence[]` (reverte p/ `PLANNED`), `credit_adjustment[]` (tombstones), `credit_installment[]` (tombstones), `credit_purchase` (tombstone) |
| Cartões | `payInvoice` | `invoice.pay` | `transaction` (`INVOICE_PAYMENT`), `invoice_payment`, recomputação completa `invoice_allocation[]` da fatura (tombstones + upserts) |
| Cartões | `deleteInvoicePayment` | `invoicePayment.delete` | `invoice_allocation[]` (tombstones + recomputação dos demais pagamentos), `invoice_payment` (tombstone), `transaction` (tombstone) |
| Cartões | `addCreditAdjustment` | `creditAdjustment.create` | `credit_adjustment` (upsert; limite `min(invoice.remaining, purchaseInInvoice.remaining)`), recomputação `invoice_allocation[]` da fatura |
| Empréstimos | `createLoan` | `loan.create` | `transaction` opcional (`LOAN_DISBURSEMENT` se novo com conta e principal), `loan`, `loan_installment[]` |
| Empréstimos | `updateLoanInstallment` | `loanInstallment.update` | `loan_installment` (upsert), `loan` (atualiza `totalContractedCents`) |
| Empréstimos | `payLoanInstallment` | `loanInstallment.pay` | `transaction` (`LOAN_PAYMENT`), `loan_payment` |
| Empréstimos | `deleteLoanPayment` | `loanPayment.delete` | `loan_payment` (tombstone), `transaction` (tombstone) |
| Empréstimos | `settleLoanEarlyWithDiscount` | `loan.settleEarly` | `transaction[]` (`LOAN_PAYMENT`), `loan_payment[]`, `loan_adjustment[]` |
| Empréstimos | `deleteLoan` | `loan.delete` | bloqueia se houver pagamentos; `loan_adjustment[]`, `loan_installment[]`, `loan`, `transaction` (desembolso opcional) todos tombstones |
| Recorrências | `saveRecurringRule` (novo) | `recurringRule.create` | `recurring_rule` + geração opcional de `recurring_occurrence[]` (`PLANNED`) |
| Recorrências | `saveRecurringRule` (editar) | `recurringRule.update` | `recurring_rule` + tombstones de futuras `PLANNED` + geração de novas `PLANNED` |
| Recorrências | `toggleRecurringRuleActive` | `recurringRule.setActive` | `recurring_rule` + geração de `PLANNED` se reativada |
| Recorrências | `ensureRecurringOccurrencesGenerated` | `recurringOccurrence.generate` | `recurring_occurrence[]` (`PLANNED`, idempotente por `(ruleId, plannedDate)`) |
| Recorrências | `confirmRecurringOccurrence` | `recurringOccurrence.confirm` | `transaction` ou (`credit_purchase` + `invoice` + `credit_installment`) + `recurring_occurrence` (`status=REALIZED`); falha com conflito se já não `PLANNED` |
| Recorrências | `linkOccurrenceToExisting` | `recurringOccurrence.linkExisting` | `recurring_occurrence` (`status=REALIZED`, `realizedSourceType`, `realizedSourceId`) |
| Recorrências | `updateSingleOccurrence` | `recurringOccurrence.update` | `recurring_occurrence` (bloqueia se já `REALIZED`) |
| Orçamentos | `saveBudget` | `budget.upsert` | `budget` (upsert por `(categoryId, yearMonth)`) |
| Orçamentos | `deleteBudget` | `budget.delete` | `budget` (tombstone) |
| Metas | `saveGoal` (novo/editar) | `goal.create` / `goal.update` | `goal` (upsert) |
| Metas | `reserveToGoal` | `goal.reserve` | `goal_reservation_event` (`signedAmountCents > 0`); valida `amount <= freeBalanceCents` |
| Metas | `releaseFromGoal` | `goal.release` | `goal_reservation_event` (`signedAmountCents < 0`); valida `amount <= reservedInAccountForGoal` |
| Lembretes | `updateReminderPreference` | `reminderPreference.upsert` *(opcional)* | `reminder_preference` |

---

## 5. Regras Financeiras Obrigatórias (Pós-Auditoria `REVIEW_REPORT.md`)

Todas as regras abaixo serão portadas para Python puro em `backend/app/domain/` (Fase 2) com 100% de paridade sobre `contracts/fixtures/financial_parity_v1.json`:

1. **Limites monetários (`MoneyFormatter.kt`):**
   - `MAX_CENTS = 99_999_999_999` (R$ 999.999.999,99).
   - `isWithinMonetaryBounds(c)` exige `-MAX_CENTS <= c <= MAX_CENTS`.
   - `splitInstallments(totalCents, count)`: base `total // count`, resto `total % count` distribuído `+1` centavo às primeiras `remainder` parcelas (`10000 / 3 -> [3334, 3333, 3333]`). Rejeita `total <= 0`, `total > MAX_CENTS`, `count < 1`.
   - Nunca usar `float` para dinheiro; `formatCentsAsPlainDecimal` usa aritmética inteira pura.
2. **Datas e âncoras (`DateUtils.kt`):**
   - `clampDayOfMonth(ym, day)`: `day.coerceIn(1, ym.lengthOfMonth())`, sempre a partir do dia configurado original (29–31 não sofrem deriva após fevereiro).
   - 12 presets temporais inclusivos (`LAST_N_DAYS` com `N=3` inclui hoje e 2 dias anteriores); `previousEquivalentRange` preserva equivalência civil para mês/semestre/ano e contagem de dias para os demais.
   - `time` é opcional (`null` nunca vira `00:00`).
3. **Saldo de contas e reservas históricas (`AccountBalanceEngine.kt`):**
   - Se `asOfDate < account.openingDate`: saldo da conta = `0` e reservado = `0`.
   - Caso contrário: `openingBalanceCents + sum(IN) - sum(OUT)` para `transactions` com `openingDate <= tx.date <= asOfDate`.
   - `computeReservedForAccount(accountId, asOfDate)`: soma `signedAmountCents` de `goal_reservation_events` com `openingDate <= ev.date <= asOfDate`, truncado no mínimo `0`.
   - `freeBalanceCents = currentBalanceCents - reservedCents` (pode ficar negativo e dispara `hasNegativeFreeBalanceWarning = reservedCents > 0 and freeBalanceCents < 0`).
4. **Cartões, ciclos, faturas e alocações (`CreditCardEngine.kt`):**
   - `computeCycleWindow(cycle, closingDay, dueDay)`: `closingDate = clamp(cycle, closingDay)`; se `dueDay > closingDay`, `dueMonth = cycle`, senão `cycle + 1 mês`.
   - `determineDefaultFirstCycle(purchaseDate, closingDay, dueDay)`: compra **no dia de fechamento ou depois** vai para o próximo ciclo (`sameMonth + 1`).
   - `computeDeterministicAllocations`: ordena parcelas por `(purchase.date ASC, purchase.id ASC, installment.sequence ASC, installment.id ASC)` e pagamentos por `(payment.date ASC, payment.createdAt ASC, payment.id ASC)`. Aplica ajustes por compra na fatura antes de calcular capacidade alocável (`max(0, max(0, amount - appliedAdj) - historicalPaid)`).
   - `deriveInvoiceStatus`: `netTotal == 0` -> `CLOSED` se `asOfDate >= closingDate` senão `OPEN`; `remaining == 0` -> `PAID`; `asOfDate > dueDate` -> `OVERDUE` (prevalece sobre parcial); `totalPaid > 0` -> `PARTIALLY_PAID`; senão `CLOSED`/`OPEN`.
   - Limite de estorno V1: `amountCents <= min(invoice.remainingCents, purchaseRemainingInInvoice)`.
5. **Empréstimos (`LoanEngine.kt`):**
   - Desembolso (`LOAN_DISBURSEMENT`) entra no caixa sem ser receita.
   - Quitação antecipada (`planEarlyFullSettlement`): percorre parcelas pendentes por `sequence ASC`, consome `actualPayCents` como `LoanPayment` + `LOAN_PAYMENT` e o restante vira `LoanAdjustment.reductionCents` (nunca receita).
6. **Relatórios e 3 modos (`FinancialReportEngine.kt`):**
   - Receitas: apenas `TransactionType.RECEIPT` no intervalo.
   - `BUDGET`: despesas diretas na data + parcelas de cartão pelo `invoice.dueDate` + parcelas de empréstimo pelo `dueDate` (categoria sintética `__DEBT_SERVICE__` / `"Dívidas / Empréstimos"` / `0xFFD97706`), mantendo `grossExpenseCents`, `refundsCents`, `expenseCents = gross - refunds` **sem clamp a zero**.
   - `CASH`: `DIRECT_EXPENSE` + `LOAN_PAYMENT` + `invoice_payments` decompostos por categoria via `invoice_allocations` na data do pagamento; exclui transferências internas.
   - `PURCHASES`: `DIRECT_EXPENSE` + valor total de `credit_purchases` na `purchase.date`, menos `credit_adjustments` na `adj.date` **sem clamp a zero** (permite despesa líquida negativa e resultado positivo quando estornos excedem despesas). Exclui pagamentos de fatura e empréstimos.
   - `buildBreakdown`: mantém categorias com `grossCents > 0 || refundCents > 0` para que `sum(breakdown.totalCents) == report.expenseCents`; percentuais sobre o pool positivo (`0.0%` se líquido `<= 0`).
7. **Planejamento, recorrências longas e projeções (`PlanningEngine.kt`):**
   - `generatePlannedDatesInRange`: salto inicial `O(1)`, sem teto vitalício de 1.200 ocorrências (teto de janela 100.000), preservando âncora de dia 29–31 em anos comuns e bissextos.
   - `computeMonthlyBudgets`: herda orçamento mais recente anterior com `repeatFollowingMonths = true` sem alterar passado; `totalConsumed = realized + committedPending`, com `recurringPlanned` separado; alertas `WARNING` (`>= warningThresholdPercent`) e `EXCEEDED` (`> limitCents || >= exceededThresholdPercent`).
   - `computeCashflowProjection`: parte do saldo real em `asOfDate`; inclui aberturas futuras (`openingDate > asOfDate`), lançamentos diretos futuros (`date > asOfDate`), transferências futuras (neutras no consolidado, reais por conta), faturas/empréstimos pelo `remainingCents` (atrasados assumidos em `asOfDate`), recorrências ativas não confirmadas (excluindo `REALIZED` para evitar duplicidade; recorrências de cartão projetadas no `dueDate` virtual); cenário opcional de orçamento soma apenas `max(0, limit - realized - committedPending - recurringPlanned)`; simula saldo **diário** intramês para detectar `lowestProjectedBalanceCents`, `lowestBalanceDate` e `hasIntraMonthNegativeBalance`.

---

## 6. Telas Android (Inventário de Referência para Paridade UX Web)

Extraído de `NavRoutes.kt` e `feature/*`:
- **Onboarding** (`onboarding`) — cadastro da primeira conta e seed único de 27 categorias (18 despesas + 9 receitas).
- **Início / Dashboard** (`home`) — saldo consolidado/livre/reservado, receitas, despesas brutas/estornos/líquido, resultado, modos `Orçamento/Caixa/Compras`, filtros, rosca/barras por categoria, compromissos próximos e resumo de planejamento.
- **Movimentações** (`transactions`, `form_transaction`, `form_transfer`) — despesas, receitas, transferências, busca, filtros, ordenação, detalhe livre e promoção a categoria.
- **Calendário** (`calendar`) — heatmap mensal (despesas/receitas), modos `BUDGET`/`PURCHASES`, painel diário e atalho de cadastro na data.
- **Compromissos** (`commitments`, `cards`, `invoice_detail/{id}`, `purchase_detail/{id}`, `form_credit_purchase`, `loan_detail/{id}`, `form_loan`) — cartões, faturas, compras parceladas/preexistentes, pagamentos, estornos, empréstimos e quitação antecipada.
- **Contas e Conciliação** (`accounts`, `reconciliation/{accountId}`) — CRUD, arquivamento condicionado, conciliação auditável.
- **Categorias e Análise** (`categories`, `category_analysis`) — CRUD, arquivamento/reassociação, bruto/estornos/líquido.
- **Planejamento e Metas** (`planning`, `goals`) — recorrências, confirmação única, vínculo a lançamento existente, orçamentos mensais, projeções 1/3/6/12 meses (com mínimo intramês e cenário de orçamento) e caixinhas virtuais.
- **Exportação, Backup e Configurações** (`backup`, `settings`) — XLSX (20 abas), CSV seguro contra fórmulas, backup AES-256-GCM/PBKDF2, preferências e, na web, perfil/senha, dispositivos pareados, status de sync e conflitos reportados.

---

## 7. Fixtures e Cenários de Regressão Inventariados

Todos os cenários críticos de `MoneyAndDateUtilsTest.kt`, `FinancialCoreRulesTest.kt`, `PlanningAndGoalsEngineTest.kt`, `ExportAndBackupTest.kt` e `REVIEW_REPORT.md` foram transcritos para `contracts/fixtures/financial_parity_v1.json` e `contracts/fixtures/sync_contract_v1.json`:
- Exemplo oficial da Seção 12 (antes e depois do pagamento da 1ª fatura, nos 3 modos).
- Clamping de fechamento dia 31 em fevereiro (comum e bissexto) e compra no dia do fechamento.
- Empréstimo novo + quitação antecipada com desconto (desconto não é receita).
- Ajuste de conciliação fora de receita/despesa.
- Estorno de período anterior no modo `PURCHASES` gerando despesa líquida negativa e calendário consistente.
- Estorno excedendo despesa de uma categoria mantendo `sum(breakdown) == expenseCents` e percentuais sobre pool positivo.
- Período contendo somente estornos.
- Pagamento parcial de fatura seguido de estorno com recomputação determinística de alocações.
- Consulta histórica anterior à `openingDate` e reservas filtradas por `asOfDate`.
- Recorrências longas (>5 anos) diárias, semanais e mensais (dia 31 em bissexto 2028) sem truncamento.
- Projeção com lançamentos futuros, transferências por conta vs. consolidado, recorrência futura já realizada sem duplicidade, dívida parcial, cenário de orçamento sem sobreposição e detecção de queda negativa intramês.
- Contrato de sync v1: health, pareamento, status, cadeia causal com `$ref` de revisão, conflito sem overwrite, idempotência e payload divergente.
