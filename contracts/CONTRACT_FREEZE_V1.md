# Congelamento de Contrato v1.0.0 — `app-financas-web` ↔ `app-financas-android`

**Data de congelamento:** 2026-12-09  
**Protocolo:** `protocolVersion = 1` (`schemaVersion = 1`, `commandVersion = 1`)  
**Referência Android auditada:** `JonnConstantino/app-financas-android` @ `82578f4c3efba87484865dfa2739691d165bf4f6`  
**Artefatos congelados:**
- [`openapi-v1.yaml`](openapi-v1.yaml) (`version: 1.0.0`, `x-contract-frozen: true`)
- [`command-catalog-v1.json`](command-catalog-v1.json) & [`command-catalog-v1.md`](command-catalog-v1.md) (46 comandos)
- [`fixtures/financial_parity_v1.json`](fixtures/financial_parity_v1.json) & [`fixtures/sync_contract_v1.json`](fixtures/sync_contract_v1.json)

## Divergências e Observações Documentadas (Sem Alteração Unilateral de `CONTRATO_SYNC_V1.md`)

1. **IDs de `reminder_preferences` no Android V1:**
   - Em `DefaultSeeds.kt`, os 5 registros padrão usam strings fixas (`"rem_invoice_due"`, etc.) em vez de UUID v4.
   - O backend aceita IDs de até 36 caracteres para `reminder_preference` e usa `type` como chave natural única, evitando rejeição no bootstrap `seed` vindo do Android V1 existente sem alterar unilateralmente o contrato de UUIDs das 20 entidades financeiras.
2. **Alocações de fatura (`invoice_allocations`):**
   - `CreditCardEngine.computeDeterministicAllocations` no Android gera UUIDs novos a cada recomputação. No contrato v1, o servidor recomputa deterministicamente na mesma transação e devolve os tombstones das alocações antigas + upserts canônicos das novas em `changes`. Clientes Android devem aceitar os IDs canônicos devolvidos no commit de `invoice.pay`, `invoicePayment.delete` e `creditAdjustment.create`.
3. **Valores de `realizedSourceType` em `RecurringOccurrence`:**
   - `FinanceRepository.kt` grava `"TRANSACTION"` ou `"CREDIT_PURCHASE"` (enquanto uma fixture unitária antiga em `PlanningAndGoalsEngineTest.kt` usava `"DIRECT_EXPENSE"`). O contrato v1 fixa os valores reais de produção do repositório (`"TRANSACTION"` | `"CREDIT_PURCHASE"`).
4. **Representação monetária em Backup V1 vs. API Sync V1:**
   - O codec portável `MY_FINANCE_BACKUP` v1 preserva números inteiros JSON (`Long`) e `epochMillis` exatamente como `BackupCodecImpl.kt` no Android, garantindo compatibilidade de arquivo.
   - Todos os endpoints `/api/v1` (web e sync) seguem estritamente `CONTRATO_SYNC_V1.md`: dinheiro como string decimal inteira assinada, datas `YYYY-MM-DD`, competências `YYYY-MM`, timestamps UTC RFC3339 e revisões/cursores como strings decimais.
5. **Restore autoritativo e cursor:**
   - Conforme `CONTRATO_SYNC_V1.md`, `POST /api/v1/backup/restore` gera um novo `epoch` e reinicia o journal do novo epoch em `currentCursor = "0"`. Dispositivos com o `epoch` anterior recebem `409 EPOCH_MISMATCH` até realizarem `join` explícito (ou revogação opcional imediata via `revokeAllDevices=true`).
6. **Extensões aditivas e retrocompatíveis do módulo de Recorrências (Protocolo v1, 2026-12-10):**
   - Novos comandos semânticos adicionados ao catálogo v1 (`commandVersion = 1`): `recurringRule.delete` (`KEEP_HISTORY` | `DELETE_ALL_HISTORY`) e `recurringOccurrence.revert` (`REALIZED` → `PLANNED` com estorno atômico).
   - Novos atributos opcionais em `recurring_rule` com valores padrão retrocompatíveis com Android v1 (`scheduleMode = "FIXED_DAY"`, `businessDayAdjustment = "NONE"`, `businessDayIndex = null`, `holidayCalendar = "BR_NATIONAL"`). Clientes Android v1 continuam aceitos sem alteração obrigatória imediata e recebem o `effectiveDate` já ajustado nos commits de `recurring_occurrence`. Detalhes completos em `RECURRENCE_FIX_REPORT.md`.
7. **Extensão aditiva de Personalização de Parcelas de Cartão de Crédito (Protocolo v1, 2026-12-10):**
   - Mantém `protocolVersion = 1`, `schemaVersion = 1`, `commandVersion = 1` e `/api/v1/health` intacto, anunciando capacidades aditivas em `capabilities` (`["credit_purchase.custom_installments.v1", "recurring.calendar_policy.v1"]`) nos endpoints `/api/v1/sync/status`, `/api/v1/devices/pair` e `/api/v1/auth/session`.
   - `creditPurchase.create` e `creditPurchase.update` passam a aceitar `installmentAmountsCents?: string[]` (centavos inteiros positivos, tamanho igual a `installmentCount`, soma exata `totalCents`) e confirmações explícitas opcionais `confirmHistoricalPaidAdjustment?: boolean` e `confirmClosedInvoiceAdjustment?: boolean` em `creditPurchase.update`.
   - **Proteção contra sobrescrita silenciosa por clientes antigos:** se a compra persistida possui parcelas personalizadas e um `creditPurchase.update` que altera `totalCents` ou a estrutura omite `installmentAmountsCents`, o servidor rejeita com conflito explícito `CUSTOM_INSTALLMENTS_REQUIRED` (`409` / `status: "conflict"`) devolvendo `credit_purchase` e todas as `credit_installment` em `currentStates`. Edições apenas de metadados sem `installmentAmountsCents` preservam as parcelas intactas. Detalhes em `INSTALLMENT_CUSTOMIZATION_REPORT.md`.
8. **Extensão aditiva de Antecipação de Parcelas de Cartão de Crédito e Empréstimos (Protocolo v1, 2026-12-11):**
   - Mantém `protocolVersion = 1`, `schemaVersion = 1`, `commandVersion = 1` e `/api/v1/health` inalterados, anunciando as capacidades aditivas `"credit_purchase.installment_anticipation.v1"` e `"loan.partial_anticipation.v1"` em `capabilities`.
   - Adiciona 4 comandos semânticos ao catálogo v1 (`creditPurchase.anticipateInstallments`, `creditPurchase.reverseAnticipation`, `loan.anticipateInstallments`, `loan.reverseAnticipation`), 4 entidades de auditoria/reversão (`credit_installment_anticipation`, `credit_installment_anticipation_item`, `loan_installment_anticipation`, `loan_installment_anticipation_item`) e campos opcionais retrocompatíveis em `credit_adjustment` (`kind = "REFUND" | "ANTICIPATION_DISCOUNT"`, `installmentId?`, `anticipationId?`), `loan_payment` (`anticipationId?`) e `loan_adjustment` (`anticipationId?`).
   - **Proteção contra sobrescrita silenciosa por clientes antigos:** bloqueia edição estrutural/exclusão de compra com antecipação ativa (`PURCHASE_HAS_ACTIVE_ANTICIPATION`), edição de parcela antecipada (`INSTALLMENT_ANTICIPATED_LOCKED`), exclusão isolada de pagamento agrupado de empréstimo (`PAYMENT_BELONGS_TO_ANTICIPATION`) e edição de parcela de empréstimo antecipada (`INSTALLMENT_BELONGS_TO_ANTICIPATION`). Fixtures determinísticas em `contracts/fixtures/installment_anticipation_v1.json`. Detalhes em `INSTALLMENT_ANTICIPATION_IMPLEMENTATION_REPORT.md`.
