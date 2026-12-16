# Catálogo de Comandos Semânticos — Sync v1

**Versão do protocolo:** `1` (`commandVersion = 1`)  
**Origem normativa:** `FinanceRepository.kt` em `JonnConstantino/app-financas-android` @ `82578f4c3efba87484865dfa2739691d165bf4f6` + `CONTRATO_SYNC_V1.md`  
**Representação legível por máquina:** [`command-catalog-v1.json`](command-catalog-v1.json)

---

## 1. Regras Globais de Execução, Dependências e Revisões

1. **Identidade estável gerada pelo cliente para fatos novos:**
   - Todo comando que cria fatos novos (inclusive efeitos colaterais como `outTransactionId`, `inTransactionId`, `cashTransactionId`, `disbursementTransactionId`, `installmentIds`, `invoiceRefs`, `promotedCategoryId`, `reservationEventIds`, `adjustmentIds`) recebe UUIDs estáveis no payload (ou mapa explícito de IDs) para que o Android offline e o servidor cheguem exatamente aos mesmos IDs canônicos sem recriação.
   - Para faturas que podem ou não existir previamente (`creditPurchase.create` / `recurringOccurrence.confirm` em cartão): o cliente informa `invoiceCandidates: [{cycle, id}]`. Se já existir fatura para `(cardId, cycle)`, o servidor reutiliza o `id` canônico já persistido e devolve o estado canônico em `changes`; caso contrário, cria a fatura com o `id` informado.
   - Para `invoice_allocations` (derivadas deterministicamente de pagamentos, parcelas e estornos da fatura): o servidor recomputa a alocação determinística da fatura na mesma transação e retorna os tombstones das alocações antigas e upserts das novas em `changes`. O cliente pode fornecer `allocationIds` ou aceitar os IDs canônicos devolvidos pelo servidor no commit.
2. **Revisões esperadas (`expectedRevisions`) e resolução causal (`$ref`):**
   - Cada operação declara `expectedRevisions: [{type, id, revision}]` para todo agregado existente lido/modificado pela operação.
   - Para criação de novo ID ainda inexistente, ou não se lista o novo ID ou informa-se `"revision": "0"`.
   - **Operações dependentes offline (`dependsOn`):** nunca adivinhar a revisão produzida por uma operação anterior no lote! Referenciar explicitamente:
     ```text
     "$ref:<predecessorOperationId>:<entityType>:<entityId>"
     ```
   - O servidor resolve `$ref:...` usando a revisão realmente produzida pela operação predecessora (do mesmo lote ou já confirmada em `sync_operations`). Se qualquer `operationId` em `dependsOn` tiver status `conflict`, `rejected` ou `dependency_failed`, a operação dependente **não é executada** e recebe `status: "dependency_failed"` (e o restante do lote não relacionado continua normalmente).
3. **Idempotência:**
   - O servidor calcula `payloadHash = SHA-256(canonical_json(command, commandVersion, dependsOn, expectedRevisions, payload))`.
   - Reenvio do mesmo `operationId` com mesmo `payloadHash` retorna o resultado persistido original com `duplicate: true` sem reexecutar.
   - Reenvio do mesmo `operationId` com `payloadHash` distinto retorna `status: "rejected"`, `error.code = "OPERATION_ID_PAYLOAD_MISMATCH"`.
4. **Representação de tipos:**
   - Dinheiro: string decimal inteira assinada dentro de `[-99999999999, +99999999999]`.
   - Datas: `YYYY-MM-DD`; competências: `YYYY-MM`; horas: `HH:mm` / `HH:mm:ss` / `null`.
   - Enums: exatamente os identificadores de `DomainModels.kt`.

---

## 2. Catálogo Completo de Comandos (`commandVersion = 1`)

| Comando | `expectedRevisions` obrigatórias | Campos principais do `payload` | Mudanças no commit (`changes`) |
|---|---|---|---|
| `account.create` | `[]` | `id`, `name`, `type`, `openingBalanceCents`, `openingDate`, `colorHex`, `iconName` | `account` (upsert) |
| `account.update` | `account(id)` | `id`, `name`, `type`, `openingBalanceCents`, `openingDate`, `colorHex`, `iconName` | `account` (upsert) |
| `account.archive` | `account(id)` | `id` | `account` (`archived=true`) |
| `account.unarchive` | `account(id)` | `id` | `account` (`archived=false`) |
| `account.reconcile` | `account(id)` | `accountId`, `adjustmentTransactionId`, `informedBalanceCents`, `date`, `justification` | `transaction` (`BALANCE_ADJUSTMENT`) se `diff != 0` |
| `category.create` | `[]` | `id`, `type`, `name`, `colorHex`, `iconName` | `category` (upsert) |
| `category.update` | `category(id)` | `id`, `name`, `colorHex`, `iconName` | `category` (upsert) |
| `category.archive` | `category(id)` | `id` | `category` (`archived=true`) |
| `category.unarchive` | `category(id)` | `id` | `category` (`archived=false`) |
| `category.delete` | `category(id)` | `id` | `category` (tombstone) |
| `category.reassignAndDelete` | `category(id)`, `category(reassignToCategoryId)` | `id`, `reassignToCategoryId` | `transaction[]`, `credit_purchase[]`, `recurring_rule[]`, `budget[]` (upserts + tombstones em colisão), `category` (tombstone) |
| `directTransaction.create` | `account(accountId)`, `category(categoryId)` | `id`, `type` (`RECEIPT`\|`DIRECT_EXPENSE`), `description`, `amountCents`, `categoryId`, `detail?`, `promoteDetailToCategory`, `promotedCategoryId?`, `date`, `time?`, `accountId`, `note?` | `category?` (upsert), `transaction` (upsert) |
| `directTransaction.update` | `transaction(id)`, `account(accountId)`, `category(categoryId)` | mesmos campos de create | `category?`, `transaction` (upsert) |
| `directTransaction.delete` | `transaction(id)` | `id` | `recurring_occurrence[]` (revertidas p/ `PLANNED`), `transaction` (tombstone) |
| `transfer.create` | `account(fromAccountId)`, `account(toAccountId)` | `id`, `outTransactionId`, `inTransactionId`, `fromAccountId`, `toAccountId`, `amountCents`, `date`, `time?`, `note?`, `reallocateReservationsIfNeeded`, `reservationReallocations?: [{goalId, outEventId, inEventId, amountCents}]` | `transaction` out+in, `transfer`, `goal_reservation_event[]` |
| `transfer.update` | `transfer(id)`, `account(fromAccountId)`, `account(toAccountId)` | `id`, `fromAccountId`, `toAccountId`, `amountCents`, `date`, `time?`, `note?`, `reallocateReservationsIfNeeded`, `reservationReallocations?` | `goal_reservation_event[]` (tombstones antigos + novos), `transaction` out+in, `transfer` |
| `transfer.delete` | `transfer(id)` | `id` | `goal_reservation_event[]` (tombstones), `transfer` (tombstone), `transaction` out+in (tombstones) |
| `creditCard.create` | `account(accountId)` | `id`, `accountId`, `name`, `limitCents?`, `closingDay`, `dueDay`, `colorHex` | `credit_card` (upsert) |
| `creditCard.update` | `credit_card(id)`, `account(accountId)` | mesmos campos + `updateFutureUnpaidInvoices` | `credit_card`, `invoice[]` abertas futuras afetadas |
| `creditCard.setArchived` | `credit_card(id)` | `id`, `archived` | `credit_card` (upsert) |
| `creditPurchase.create` | `credit_card(cardId)`, `category(categoryId)` | `id`, `cardId`, `categoryId`, `description`, `detail?`, `promoteDetailToCategory`, `promotedCategoryId?`, `totalCents`, `date`, `time?`, `installmentCount`, `firstCycle`, `historicalPaidCount`, `note?`, `installmentIds: [uuid...]`, `invoiceCandidates: [{cycle, id}]`, `installmentAmountsCents?: [positiveCentsStr...]` | `category?`, `credit_purchase`, `invoice[]`, `credit_installment[]` |
| `creditPurchase.update` | `credit_purchase(id)`, `credit_card(cardId)`, `category(categoryId)`, `credit_installment(id)?...` | mesmos campos (`installmentAmountsCents?`, `confirmHistoricalPaidAdjustment?`, `confirmClosedInvoiceAdjustment?`; novos `installmentIds` e `invoiceCandidates` quando estrutural; omitir `installmentAmountsCents` em edição apenas de metadados preserva parcelas) | `category?`, `credit_purchase`, `credit_installment[]` (upserts in-place em alteração apenas de valores; tombstones + novos apenas se estrutural), `invoice[]` |
| `creditPurchase.delete` | `credit_purchase(id)` | `id` | `recurring_occurrence[]` (revertidas p/ `PLANNED`), `credit_adjustment[]` (tombstones), `credit_installment_anticipation_item[]` + `credit_installment_anticipation[]` (somente `REVERSED`), `credit_installment[]` (tombstones), `credit_purchase` (tombstone) |
| `creditPurchase.anticipateInstallments` | `credit_purchase(purchaseId)` (+ recomendadas `credit_card`, `credit_installment[]`, `invoice?`) | `id`, `purchaseId`, `installmentIds: [uuid...]`, `targetCycle` (`YYYY-MM`), `date`, `targetInvoiceCandidateId?`, `discountCents?` (padrão `"0"`), `note?`, `confirmClosedInvoiceAdjustment?`, `items?: [{installmentId, id?, adjustmentId?}]` | `invoice?` (se criada), `credit_installment_anticipation` (`ACTIVE`), `credit_installment[]` (in-place com novo `invoiceId`), `credit_installment_anticipation_item[]`, `credit_adjustment[]` (`kind=ANTICIPATION_DISCOUNT`, somente quando `discountAllocatedCents > 0`) |
| `creditPurchase.reverseAnticipation` | `credit_installment_anticipation(anticipationId)` (+ recomendadas `credit_purchase`, `credit_installment[]`) | `anticipationId`, `purchaseId?`, `reason?`, `confirmClosedInvoiceAdjustment?` | `credit_adjustment[]` (tombstones dos descontos desta antecipação), `credit_installment[]` (restaurados p/ `fromInvoiceId`), `credit_installment_anticipation` (`status=REVERSED`, histórico preservado) |
| `invoice.pay` | `invoice(invoiceId)`, `account(accountId)` | `paymentId`, `cashTransactionId`, `invoiceId`, `accountId`, `amountCents`, `date`, `time?`, `note?` | `transaction` (`INVOICE_PAYMENT`), `invoice_payment`, `invoice_allocation[]` (tombstones antigas + novas canônicas) |
| `invoicePayment.delete` | `invoice_payment(paymentId)`, `invoice(invoiceId)` | `paymentId` | `invoice_allocation[]` (tombstones + recomputadas), `invoice_payment` (tombstone), `transaction` (tombstone) |
| `creditAdjustment.create` | `credit_purchase(purchaseId)`, `invoice(invoiceId)` | `id`, `purchaseId`, `invoiceId`, `amountCents`, `date`, `reason` | `credit_adjustment` (upsert), `invoice_allocation[]` (recomputadas) |
| `loan.create` | `account(receivedAccountId)?`, `account(defaultPayerAccountId)?` | `id`, `lender`, `name`, `principalCents?`, `totalContractedCents`, `interestAndFeesCents?`, `date`, `time?`, `receivedAccountId?`, `defaultPayerAccountId?`, `isPreexisting`, `note?`, `disbursementTransactionId?`, `installments: [{id, sequence, dueDate, amountCents, isHistoricalPaid}]` | `transaction?` (`LOAN_DISBURSEMENT`), `loan`, `loan_installment[]` |
| `loanInstallment.update` | `loan(loanId)`, `loan_installment(installmentId)` | `installmentId`, `dueDate`, `amountCents` | `loan_installment`, `loan` (`totalContractedCents`) |
| `loanInstallment.pay` | `loan_installment(installmentId)`, `account(accountId)` | `paymentId`, `cashTransactionId`, `installmentId`, `accountId`, `amountCents`, `date`, `time?`, `note?` | `transaction` (`LOAN_PAYMENT`), `loan_payment` |
| `loanPayment.delete` | `loan_payment(paymentId)` | `paymentId` | `loan_payment` (tombstone), `transaction` (tombstone) |
| `loan.settleEarly` | `loan(loanId)`, `account(accountId)`, `loan_installment(id)...` | `loanId`, `accountId`, `actualPayCents`, `date`, `time?`, `reason`, `payments: [{installmentId, paymentId, cashTransactionId}]`, `adjustments: [{installmentId, adjustmentId}]` | `transaction[]`, `loan_payment[]`, `loan_adjustment[]` |
| `loan.anticipateInstallments` | `loan(loanId)`, `account(accountId)` (+ recomendadas `loan_installment[]`) | `id`, `loanId`, `accountId`, `installmentIds: [uuid...]`, `actualPayCents`, `date`, `time?`, `note?`, `items?: [{installmentId, id?, paymentId?, cashTransactionId?, adjustmentId?}]` | `loan_installment_anticipation` (`ACTIVE`), `transaction[]` (`LOAN_PAYMENT`), `loan_payment[]` (`anticipationId`), `loan_adjustment[]` (`anticipationId`), `loan_installment_anticipation_item[]` |
| `loan.reverseAnticipation` | `loan_installment_anticipation(anticipationId)` (+ recomendada `loan`) | `anticipationId`, `loanId?`, `reason?` | `loan_payment[]` (tombstones), `transaction[]` (tombstones), `loan_adjustment[]` (tombstones), `loan_installment_anticipation` (`status=REVERSED`, histórico preservado) |
| `loan.delete` | `loan(loanId)` | `loanId` | `loan_adjustment[]`, `loan_installment_anticipation_item[]` + `loan_installment_anticipation[]` (somente `REVERSED`), `loan_installment[]`, `loan`, `transaction?` (todos tombstones) |
| `recurringRule.create` | `category(categoryId)`, `account(accountId)?` ou `credit_card(cardId)?` | `id`, `type`, `paymentMethod`, `description`, `expectedAmountCents`, `categoryId`, `detail?`, `accountId?`, `cardId?`, `frequency`, `intervalValue`, `startDate`, `endDate?`, `active`, `note?`, `scheduleMode?`, `businessDayAdjustment?`, `businessDayIndex?`, `holidayCalendar?`, `autoGenerateOccurrences?`, `horizonMonths?`, `occurrences?` | `recurring_rule`, `recurring_occurrence[]` (auto-geradas em horizonte móvel de 12 meses quando `autoGenerateOccurrences=true` ou via Web) |
| `recurringRule.update` | `recurring_rule(id)`, `category(categoryId)` | mesmos campos de create + `regenerateFromDate?`, `applyToAllPending?` | `recurring_rule`, `recurring_occurrence[]` (atualiza `PLANNED` em vigor, emite tombstones para `PLANNED` obsoletas, gera novas `PLANNED`; preserva `REALIZED`/`SKIPPED`/`CANCELLED`) |
| `recurringRule.setActive` | `recurring_rule(id)` | `id`, `active`, `autoGenerateOccurrences?`, `horizonMonths?` | `recurring_rule`, `recurring_occurrence[]` (pausa preserva ocorrências sem ignorar; retomada renova horizonte) |
| `recurringRule.delete` | `recurring_rule(id)` | `id`, `mode?` (`KEEP_HISTORY` padrão \| `DELETE_ALL_HISTORY`), `confirmDeleteHistory?` (obrigatório `true` para `DELETE_ALL_HISTORY`) | `KEEP_HISTORY`: desvincula `transaction[]` (`sourceType=null, sourceId=null`), tombstones de `recurring_occurrence[]` e `recurring_rule`; `DELETE_ALL_HISTORY`: tombstones de `recurring_occurrence[]`, `recurring_rule`, `transaction[]`, `credit_adjustment[]`, `credit_installment[]`, `credit_purchase[]` |
| `recurringOccurrence.generate` | `recurring_rule(ruleId)` | `ruleId`, `occurrences?: [{id, plannedDate, effectiveDate?, plannedAmountCents}]`, `horizonMonths?` | `recurring_occurrence[]` (idempotente por `(ruleId, plannedDate)`; se `occurrences` omitido, gera no servidor até o horizonte móvel) |
| `recurringOccurrence.confirm` | `recurring_occurrence(occurrenceId)`, `recurring_rule(ruleId)`, `account` ou `credit_card` | `occurrenceId`, `actualAmountCents`, `actualDate`, `actualTime?`, `overrideDescription?`, `createdTransactionId?`, `createdPurchaseId?`, `createdInstallmentId?`, `invoiceCandidate?: {cycle, id}` | `transaction` ou (`credit_purchase` + `invoice` + `credit_installment`), `recurring_occurrence` (`REALIZED`) |
| `recurringOccurrence.revert` | `recurring_occurrence(occurrenceId)` | `occurrenceId`, `deleteLinkedSource?` | `recurring_occurrence` (`PLANNED`, limpa `realizedSource*`) + tombstone atômico do lançamento financeiro associado (`transaction` ou `credit_purchase` sem pagamentos de fatura) |
| `recurringOccurrence.linkExisting` | `recurring_occurrence(occurrenceId)` | `occurrenceId`, `sourceType` (`TRANSACTION`\|`CREDIT_PURCHASE`), `sourceId` | `recurring_occurrence` (`REALIZED`) |
| `recurringOccurrence.update` | `recurring_occurrence(occurrenceId)` | `occurrenceId`, `effectiveDate`, `plannedAmountCents`, `status` (`PLANNED`\|`SKIPPED`\|`CANCELLED`), `overrideDescription?`, `overrideNote?` | `recurring_occurrence` (suporta edição individual e restauração `SKIPPED`/`CANCELLED` → `PLANNED`, preservando `override*` omitidos) |
| `budget.upsert` | `category(categoryId)`, `budget(id)?` | `id`, `categoryId`, `yearMonth`, `limitCents`, `warningThresholdPercent`, `exceededThresholdPercent`, `repeatFollowingMonths` | `budget` (upsert) |
| `budget.delete` | `budget(id)` | `id` | `budget` (tombstone) |
| `goal.create` | `[]` | `id`, `name`, `targetCents`, `deadline?`, `colorHex`, `iconName`, `state`, `note?` | `goal` |
| `goal.update` | `goal(id)` | mesmos campos de create | `goal` |
| `goal.reserve` | `goal(goalId)`, `account(accountId)` | `eventId`, `goalId`, `accountId`, `amountCents`, `date`, `note?` | `goal_reservation_event` (`+amountCents`) |
| `goal.release` | `goal(goalId)`, `account(accountId)` | `eventId`, `goalId`, `accountId`, `amountCents`, `date`, `note?` | `goal_reservation_event` (`-amountCents`) |
| `reminderPreference.upsert` | `reminder_preference(id)?` | `id`, `type`, `enabled`, `daysBefore`, `preferredHour`, `preferredMinute` | `reminder_preference` |

---

## 3. Exemplos Exatos de Requisição e Resposta

### 3.1 Cadeia causal offline (`account.create` -> `directTransaction.create` com `$ref`)

**Requisição `POST /api/v1/sync/push`:**
```json
{
  "protocolVersion": 1,
  "datasetId": "11111111-1111-4111-8111-111111111111",
  "epoch": "22222222-2222-4222-8222-222222222222",
  "deviceId": "33333333-3333-4333-8333-333333333333",
  "operations": [
    {
      "operationId": "aaaa0001-0000-4000-8000-000000000001",
      "commandVersion": 1,
      "command": "account.create",
      "dependsOn": [],
      "expectedRevisions": [],
      "payload": {
        "id": "acc00001-0000-4000-8000-000000000001",
        "name": "Nubank",
        "type": "BANK",
        "openingBalanceCents": "100000",
        "openingDate": "2026-12-01",
        "colorHex": 4286331629,
        "iconName": "account_balance"
      }
    },
    {
      "operationId": "aaaa0002-0000-4000-8000-000000000002",
      "commandVersion": 1,
      "command": "directTransaction.create",
      "dependsOn": ["aaaa0001-0000-4000-8000-000000000001"],
      "expectedRevisions": [
        {
          "type": "account",
          "id": "acc00001-0000-4000-8000-000000000001",
          "revision": "$ref:aaaa0001-0000-4000-8000-000000000001:account:acc00001-0000-4000-8000-000000000001"
        },
        {
          "type": "category",
          "id": "cat00001-0000-4000-8000-000000000001",
          "revision": "1"
        }
      ],
      "payload": {
        "id": "tx000001-0000-4000-8000-000000000001",
        "type": "DIRECT_EXPENSE",
        "description": "Supermercado",
        "amountCents": "10000",
        "categoryId": "cat00001-0000-4000-8000-000000000001",
        "detail": null,
        "promoteDetailToCategory": false,
        "date": "2026-12-09",
        "time": "10:15",
        "accountId": "acc00001-0000-4000-8000-000000000001",
        "note": null
      }
    }
  ]
}
```

**Resposta HTTP `200 OK`:**
```json
{
  "protocolVersion": 1,
  "datasetId": "11111111-1111-4111-8111-111111111111",
  "epoch": "22222222-2222-4222-8222-222222222222",
  "currentCursor": "12",
  "results": [
    {
      "operationId": "aaaa0001-0000-4000-8000-000000000001",
      "status": "applied",
      "duplicate": false,
      "commitCursor": "11",
      "changes": [
        {
          "type": "account",
          "id": "acc00001-0000-4000-8000-000000000001",
          "revision": "1",
          "deleted": false,
          "data": {
            "id": "acc00001-0000-4000-8000-000000000001",
            "name": "Nubank",
            "type": "BANK",
            "openingBalanceCents": "100000",
            "openingDate": "2026-12-01",
            "colorHex": 4286331629,
            "iconName": "account_balance",
            "archived": false,
            "createdAt": "2026-12-09T12:00:00Z",
            "updatedAt": "2026-12-09T12:00:00Z"
          }
        }
      ],
      "error": null,
      "currentStates": []
    },
    {
      "operationId": "aaaa0002-0000-4000-8000-000000000002",
      "status": "applied",
      "duplicate": false,
      "commitCursor": "12",
      "changes": [
        {
          "type": "transaction",
          "id": "tx000001-0000-4000-8000-000000000001",
          "revision": "1",
          "deleted": false,
          "data": {
            "id": "tx000001-0000-4000-8000-000000000001",
            "type": "DIRECT_EXPENSE",
            "direction": "OUT",
            "description": "Supermercado",
            "amountCents": "10000",
            "categoryId": "cat00001-0000-4000-8000-000000000001",
            "detail": null,
            "date": "2026-12-09",
            "time": "10:15",
            "note": null,
            "accountId": "acc00001-0000-4000-8000-000000000001",
            "sourceType": null,
            "sourceId": null,
            "createdAt": "2026-12-09T12:00:01Z",
            "updatedAt": "2026-12-09T12:00:01Z"
          }
        }
      ],
      "error": null,
      "currentStates": []
    }
  ]
}
```

### 3.2 Conflito de revisão (sem sobrescrever) + falha em cascata de dependente

Quando `op1` espera `revision: "3"` em `recurring_occurrence`, mas o servidor já está na `revision: "4"` (`status: "REALIZED"`), e `op2` declara `dependsOn: [op1]`:
```json
{
  "protocolVersion": 1,
  "datasetId": "11111111-1111-4111-8111-111111111111",
  "epoch": "22222222-2222-4222-8222-222222222222",
  "currentCursor": "25",
  "results": [
    {
      "operationId": "bbbb0001-0000-4000-8000-000000000001",
      "status": "conflict",
      "duplicate": false,
      "commitCursor": null,
      "changes": [],
      "error": {
        "code": "REVISION_CONFLICT",
        "message": "A ocorrência já foi alterada ou confirmada no servidor.",
        "details": {
          "entityType": "recurring_occurrence",
          "entityId": "occ00001-0000-4000-8000-000000000001",
          "expectedRevision": "3",
          "actualRevision": "4"
        },
        "requestId": "req_987654"
      },
      "currentStates": [
        {
          "type": "recurring_occurrence",
          "id": "occ00001-0000-4000-8000-000000000001",
          "revision": "4",
          "deleted": false,
          "data": {
            "id": "occ00001-0000-4000-8000-000000000001",
            "status": "REALIZED"
          }
        }
      ]
    },
    {
      "operationId": "bbbb0002-0000-4000-8000-000000000002",
      "status": "dependency_failed",
      "duplicate": false,
      "commitCursor": null,
      "changes": [],
      "error": {
        "code": "DEPENDENCY_FAILED",
        "message": "Operação não executada porque a dependência falhou.",
        "details": {
          "failedDependencies": ["bbbb0001-0000-4000-8000-000000000001"]
        },
        "requestId": "req_987654"
      },
      "currentStates": []
    }
  ]
}
```

### 3.3 Personalização de parcelas (`creditPurchase.create` / `creditPurchase.update`) e proteção contra cliente legado

**Exemplo 1 — Criação com valores personalizados (R$ 4.118,90 em 21x: 1ª de R$ 196,30 e 20x de R$ 196,13):**
```json
{
  "operationId": "cccc0001-0000-4000-8000-000000000001",
  "commandVersion": 1,
  "command": "creditPurchase.create",
  "dependsOn": [],
  "expectedRevisions": [
    {"type": "credit_card", "id": "card0001-0000-4000-8000-000000000001", "revision": "1"},
    {"type": "category", "id": "cat00001-0000-4000-8000-000000000001", "revision": "1"}
  ],
  "payload": {
    "id": "pur00001-0000-4000-8000-000000000001",
    "cardId": "card0001-0000-4000-8000-000000000001",
    "categoryId": "cat00001-0000-4000-8000-000000000001",
    "description": "Notebook Banco",
    "totalCents": "411890",
    "date": "2026-12-09",
    "installmentCount": 21,
    "firstCycle": "2027-01",
    "historicalPaidCount": 0,
    "promoteDetailToCategory": false,
    "installmentAmountsCents": [
      "19630",
      "19613", "19613", "19613", "19613", "19613",
      "19613", "19613", "19613", "19613", "19613",
      "19613", "19613", "19613", "19613", "19613",
      "19613", "19613", "19613", "19613", "19613"
    ],
    "installmentIds": ["...21 UUIDs..."],
    "invoiceCandidates": [{"cycle": "2027-01", "id": "..."}]
  }
}
```

**Exemplo 2 — Conflito quando cliente antigo tenta alterar `totalCents` ou estrutura de compra personalizada sem `installmentAmountsCents`:**
```json
{
  "operationId": "cccc0002-0000-4000-8000-000000000002",
  "status": "conflict",
  "duplicate": false,
  "commitCursor": null,
  "changes": [],
  "error": {
    "code": "CUSTOM_INSTALLMENTS_REQUIRED",
    "message": "Esta compra possui valores de parcelas personalizados. Envie installmentAmountsCents explicitamente para alterar total ou estrutura.",
    "details": {"purchaseId": "pur00001-0000-4000-8000-000000000001", "hasCustomInstallments": true},
    "requestId": "req_123456"
  },
  "currentStates": [
    {"type": "credit_purchase", "id": "pur00001-0000-4000-8000-000000000001", "revision": "1", "deleted": false, "data": {}},
    {"type": "credit_installment", "id": "inst0001-...", "revision": "1", "deleted": false, "data": {}}
  ]
}
```

#### Códigos de Erro Normativos (`creditPurchase.create` / `creditPurchase.update`)

| Código | Status Sync / HTTP Web | Motivo |
|---|---|---|
| `INVALID_INSTALLMENT_AMOUNTS` | `rejected` / `422` | `installmentAmountsCents` não é uma lista ordenada de strings monetárias. |
| `INVALID_INSTALLMENT_AMOUNTS_COUNT` | `rejected` / `422` | Quantidade de elementos diferente de `installmentCount`. |
| `INVALID_INSTALLMENT_AMOUNT` | `rejected` / `422` | Elemento nulo, não string, fracionário, com zeros à esquerda, `<= 0` ou `> MAX_CENTS`. |
| `INSTALLMENT_SUM_MISMATCH` | `rejected` / `422` | Soma de `installmentAmountsCents` difere de `totalCents`. |
| `CUSTOM_INSTALLMENTS_REQUIRED` | `conflict` / `409` | Cliente legado omitiu `installmentAmountsCents` ao alterar `totalCents` ou estrutura de compra já personalizada. |
| `CONFIRMATION_REQUIRED_HISTORICAL_PAID` | `rejected` / `422` | Alteração de parcela historicamente paga sem `confirmHistoricalPaidAdjustment: true`. |
| `CONFIRMATION_REQUIRED_CLOSED_INVOICE` | `rejected` / `422` | Alteração de parcela em aberto de fatura fechada (`closingDate <= today`) sem `confirmClosedInvoiceAdjustment: true`. |
| `INSTALLMENT_BELOW_ADJUSTMENTS` | `rejected` / `422` | Novo valor da parcela é inferior aos estornos (`credit_adjustment`) vinculados na fatura. |
| `PURCHASE_HAS_ADJUSTMENTS` | `rejected` / `422` | Alteração estrutural incompatível com estornos existentes. |
| `PURCHASE_HAS_PAYMENTS` | `rejected` / `422` | Parcela ou fatura afetada possui pagamento registrado (`invoice_allocation` / `invoice_payment`). |

---

### 3.4 Antecipação de parcelas de cartão de crédito e empréstimos (`creditPurchase.anticipateInstallments`, `creditPurchase.reverseAnticipation`, `loan.anticipateInstallments`, `loan.reverseAnticipation`)

**Capacidades anunciadas (`capabilities`):**
- `"credit_purchase.installment_anticipation.v1"`
- `"loan.partial_anticipation.v1"`

#### Regra determinística de distribuição monetária (`distribute_proportional_cents`)

Usada tanto para distribuir `discountCents` nas parcelas antecipadas de cartão quanto para distribuir `discountCents = nominalTotalCents - actualPayCents` nas parcelas antecipadas de empréstimo:

1. Ordenar as parcelas selecionadas por `(sequence ASC, installmentId ASC)`.
2. Somar os pesos `totalWeight = sum(weight_i)` (`amountCents` no cartão; `remainingCents` no empréstimo).
3. Para cada parcela `i`, calcular em aritmética inteira de precisão arbitrária (`int` em Python, `BigInt` em TypeScript, `BigInteger` em Kotlin para evitar overflow de `Long` em `totalDiscount * weight_i`):
   - `base_i = (totalDiscount * weight_i) // totalWeight`
   - `rem_i = (totalDiscount * weight_i) % totalWeight`
4. Calcular `leftover = totalDiscount - sum(base_i)`.
5. Ordenar por `(-rem_i, -sequence_i, installmentId_i ASC)` (maior resto primeiro; desempate determinístico pela **maior numeração de parcela** primeiro, depois `installmentId` crescente) e somar `+1` centavo às primeiras `leftover` parcelas com `base_i < weight_i`.
6. No empréstimo, o pagamento efetivo da parcela `i` é `paid_i = remaining_i - discount_i`. Somente parcelas com `paid_i > 0` geram `LoanPayment` + `Transaction`; somente parcelas com `discount_i > 0` geram `LoanAdjustment` (ou `CreditAdjustment` no cartão).
7. **Invariantes garantidas:** `sum(discount_i) == totalDiscount`, `sum(paid_i) == actualPayCents`, zero ponto flutuante, zero perda ou criação de centavos.

#### Estratégia de reversão e tombstones

- Reversões **nunca** excluem destrutivamente o registro de antecipação (`credit_installment_anticipation` ou `loan_installment_anticipation`) nem seus itens (`*_item`); o cabeçalho é atualizado para `status = "REVERSED"`, `reversedAt = <UTC>`, `reversalReason = <motivo?>`.
- No cartão (`creditPurchase.reverseAnticipation`): emite tombstones apenas para os `credit_adjustment` gerados por aquela antecipação (`anticipationId == id`) e upserts das `credit_installment` restauradas para `fromInvoiceId`.
- No empréstimo (`loan.reverseAnticipation`): emite tombstones apenas para os `loan_payment`, `transaction` e `loan_adjustment` gerados por aquela antecipação (`anticipationId == id`).

#### Regras pós-auditoria e compatibilidade com clientes Android legados

- Mantém `protocolVersion = 1`, `schemaVersion = 1`, `commandVersion = 1` e `GET /api/v1/health` inalterado.
- **Negociação e bloqueio explícito (`CLIENT_UPGRADE_REQUIRED`):**
  - `POST /api/v1/devices/pair`, `POST /api/v1/sync/bootstrap`, `POST /api/v1/sync/push` e o cabeçalho `X-Client-Capabilities` permitem que o cliente informe suas capacidades suportadas (`Device.capabilities_json`).
  - `GET /api/v1/sync/status` retorna `requiredCapabilities` dinâmico conforme o conjunto de dados persistido (`credit_purchase.installment_anticipation.v1`, `loan.partial_anticipation.v1`).
  - Se o dataset ou página de `GET /api/v1/sync/pull` contiver entidades de antecipação (ou `settlementGroupId`), e o dispositivo autenticado não declarar a capability requerida, o servidor rejeita explicitamente com **HTTP `409 CLIENT_UPGRADE_REQUIRED`** **sem avançar `device.last_cursor`** e sem entregar entidades parciais/desconhecidas.
- **Identificação causal de quitação integral (`settlementGroupId`):** `loan.settleEarly` aceita/preenche `settlementGroupId` compartilhado em `loan_payment` e `loan_adjustment` (também presente em sync/backup), permitindo validar `ANTICIPATION_REVERSAL_BLOCKED_SUBSEQUENT_ACTIVITY` offline no Android mesmo após outros pagamentos individuais normais.
- **Reconciliação de timeout na Web (`GET /api/v1/commands/{operationId}`):** permite consultar `status` persistido (`applied` / `conflict` / `rejected` / `404 OPERATION_NOT_FOUND`) preservando envelope imutável antes de reenviar exatamente o mesmo `operationId` e payload.
- **Proteções contra mutação/exclusão em entidades antecipadas:**
  - Cartão arquivado bloqueado em antecipação (`CARD_ARCHIVED`) e reversão (`ANTICIPATION_REVERSAL_BLOCKED_CARD_ARCHIVED`).
  - Parcela fechada em ciclo ainda não instanciado avalia `effectiveClosingDate = existingTargetInvoice.closingDate ?? computeCycleWindow(targetCycle, card.closingDay, card.dueDay).closingDate`.
  - Reversão de cartão simula canonicamente `CreditCardEngine._allocate_adjustments_to_invoice_installments` pós-reversão para impedir estornos órfãos sobre parcelas pagas historicamente (`ANTICIPATION_REVERSAL_BLOCKED_SUBSEQUENT_ADJUSTMENTS`).
  - Exclusão de pagamento individual prévio em parcela vinculada a antecipação ativa bloqueada (`PAYMENT_BELONGS_TO_ANTICIPATION`); nova antecipação sobre parcela já pertencente a antecipação `ACTIVE` bloqueada com `409 INSTALLMENT_ALREADY_ANTICIPATED`.
  - Ordem de validação em `loan.delete`: `LOAN_HAS_ACTIVE_ANTICIPATION` é avaliado antes de `LOAN_HAS_PAYMENTS`.

#### Códigos de Erro Normativos (Antecipação Cartão e Empréstimo)

| Código | Status Sync / HTTP Web | Motivo |
|---|---|---|
| `CLIENT_UPGRADE_REQUIRED` | `409` (sync) | Dispositivo legado sem capability requerida tentando `bootstrap`, `push` ou `pull` com antecipações. |
| `CARD_ARCHIVED` | `rejected` / `422` | Cartão arquivado não permite antecipar parcelas. |
| `ANTICIPATION_REVERSAL_BLOCKED_CARD_ARCHIVED` | `conflict` / `409` | Cartão arquivado não permite desfazer antecipação enquanto permanecer arquivado. |
| `EMPTY_INSTALLMENT_SELECTION` | `rejected` / `422` | `installmentIds` vazio ou ausente. |
| `DUPLICATE_INSTALLMENT_SELECTION` | `rejected` / `422` | `installmentIds` contém UUID repetido. |
| `INSTALLMENT_ALREADY_PAID` | `rejected` / `422` | Parcela selecionada já está quitada. |
| `INSTALLMENT_PARTIALLY_PAID` | `rejected` / `422` | Parcela de cartão parcialmente paga não pode ser antecipada. |
| `INSTALLMENT_HAS_ADJUSTMENTS` | `rejected` / `422` | Parcela de cartão já possui estorno/ajuste vinculado. |
| `INSTALLMENT_ALREADY_ANTICIPATED` | `conflict` / `409` | Parcela (de cartão ou empréstimo) já pertence a uma antecipação `ACTIVE`. |
| `SOURCE_INVOICE_HAS_PAYMENTS` | `rejected` / `422` | Fatura de origem possui pagamento registrado. |
| `INVALID_TARGET_CYCLE` | `rejected` / `422` | `targetCycle` é igual ou posterior à fatura de origem de alguma parcela selecionada. |
| `TARGET_INVOICE_BEFORE_PURCHASE` | `rejected` / `422` | Fatura de destino fechou antes da data da compra. |
| `TARGET_INVOICE_ALREADY_PAID` | `rejected` / `422` | Fatura de destino já está integralmente quitada. |
| `TARGET_INVOICE_HAS_PAYMENTS` | `rejected` / `422` | Fatura de destino possui pagamentos registrados que seriam comprometidos. |
| `CONFIRMATION_REQUIRED_CLOSED_INVOICE` | `rejected` / `422` | Operação envolve fatura fechada sem `confirmClosedInvoiceAdjustment: true`. |
| `INVALID_DISCOUNT` | `rejected` / `422` | Desconto negativo/maior que o nominal ou `actualPayCents` fora de `[1, nominalTotalCents]`. |
| `INSTALLMENT_PURCHASE_MISMATCH` / `INSTALLMENT_LOAN_MISMATCH` | `rejected` / `422` | Parcela não pertence à compra ou empréstimo informado. |
| `ANTICIPATION_NOT_FOUND` | `rejected` / `422` | Antecipação não encontrada. |
| `ANTICIPATION_ALREADY_REVERSED` | `conflict` / `409` | Antecipação já foi revertida anteriormente. |
| `ANTICIPATION_REVERSAL_BLOCKED_TARGET_INVOICE_PAID` | `conflict` / `409` | Fatura de destino já possui pagamentos registrados. |
| `ANTICIPATION_REVERSAL_BLOCKED_ORIGIN_INVOICE_PAID` | `conflict` / `409` | Fatura de origem já possui pagamento ou foi quitada. |
| `ANTICIPATION_REVERSAL_BLOCKED_SUBSEQUENT_ADJUSTMENTS` | `conflict` / `409` | Estornos/ajustes posteriores incompatíveis na fatura de destino após simulação canônica. |
| `ANTICIPATION_REVERSAL_BLOCKED_ACCOUNT_ARCHIVED` | `conflict` / `409` | Conta pagadora do empréstimo está arquivada. |
| `ANTICIPATION_REVERSAL_BLOCKED_SUBSEQUENT_ACTIVITY` | `conflict` / `409` | Empréstimo recebeu `loan.settleEarly` ou pagamento/ajuste posterior incompatível na(s) parcela(s). |
| `PURCHASE_HAS_ACTIVE_ANTICIPATION` | `conflict` / `409` | Compra possui antecipação ativa (bloqueia alteração estrutural ou exclusão). |
| `LOAN_HAS_ACTIVE_ANTICIPATION` | `conflict` / `409` | Empréstimo possui antecipação ativa (avaliado antes de `LOAN_HAS_PAYMENTS` em `loan.delete`). |
| `INSTALLMENT_ANTICIPATED_LOCKED` | `conflict` / `409` | Parcela vinculada a antecipação ativa não pode ter valor editado diretamente. |
| `PAYMENT_BELONGS_TO_ANTICIPATION` | `conflict` / `409` | Pagamento de empréstimo pertence a uma antecipação agrupada ou à mesma parcela; reverta via `loan.reverseAnticipation`. |
| `INSTALLMENT_BELONGS_TO_ANTICIPATION` | `conflict` / `409` | Parcela de empréstimo vinculada a antecipação ativa não pode ser editada individualmente. |
