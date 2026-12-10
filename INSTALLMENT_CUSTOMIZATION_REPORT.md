# Relatório de Implementação — Personalização dos Valores de Parcelas no Cartão de Crédito

**Data:** 2026-12-10  
**Escopo:** `MyFinanceApp_web` (Domínio Financeiro, Comandos Sync LAN v1, API Web FastAPI, Contratos/Fixtures e Interface React/TypeScript)  
**Compatibilidade alvo:** Protocolo Sync LAN v1 (`protocolVersion = 1`, `schemaVersion = 1`, `commandVersion = 1`) com `app-financas-android`

---

## 1. Auditoria Realizada

Durante a auditoria pré-implementação dos módulos do repositório, foram verificados os seguintes pontos:

1. **Persistência e Domínio (`backend/app/domain/finance/models.py`, `backend/app/infrastructure/db/models/finance.py`):**
   - `CreditInstallment` e `CreditInstallmentRecord` já possuem persistência individual por parcela (`id`, `purchase_id`, `invoice_id`, `sequence`, `amount_cents`, `historical_paid_cents`, `created_at`, `updated_at`), além de `CHECK (amount_cents BETWEEN 1 AND 99999999999)` e `CHECK (historical_paid_cents >= 0 AND historical_paid_cents <= amount_cents)`.
   - Não foi necessária nenhuma nova tabela nem alteração de schema/migração Alembic.
2. **Motor e Consumidores (`credit_card_engine.py`, `financial_report_engine.py`, `planning_engine.py`, `reminder_evaluator.py`, `report_exporter.py`, `backup_codec.py`, `snapshot_mapper.py`):**
   - Todos os consumidores de leitura e relatórios (faturas, limites disponíveis, relatórios em modos `BUDGET`, `CASH` e `PURCHASES`, projeção de caixa, calendário, orçamentos, dashboard, lembretes, exportação XLSX e backup portável) já leem `CreditInstallment.amount_cents` e `historical_paid_cents` diretamente, sem recalcular `split_installments`.
   - Apenas `CreditCardEngine.preview_installments` e `_create_installments_and_invoices` assumiam obrigatoriamente `split_installments(total_cents, installment_count)`.
3. **Comandos e Edição (`command_handlers.py`, `command_executor.py`):**
   - `creditPurchase.create` e `creditPurchase.update` não aceitavam lista explícita de parcelas.
   - `creditPurchase.update` tratava qualquer alteração de `total_cents` como mudança estrutural, deletando e recriando todas as parcelas (emitindo tombstones e gerando novos UUIDs), e bloqueava toda a compra com `PURCHASE_HAS_PAYMENTS` mesmo quando havia apenas necessidade de ajustar parcelas futuras não pagas.
4. **API Web e Frontend (`routes/finance.py`, `financeApi.ts`, `CreditCardsPage.tsx`):**
   - `GET /api/v1/credit-purchases` retornava apenas os cabeçalhos das compras sem as parcelas nem metadados de proteção/fechamento.
   - Não havia endpoints REST `POST /api/v1/credit-purchases`, `PUT /api/v1/credit-purchases/{purchase_id}` nem `GET /api/v1/credit-purchases/{purchase_id}`.
   - `CreditCardsPage.tsx` possuía apenas cadastro simples com prévia limitada a 12 parcelas e sem fluxo de edição nem personalização de parcelas.

---

## 2. Arquivos Modificados e Criados

### Arquivos modificados
- `backend/app/domain/money.py`
- `backend/app/domain/finance/credit_card_engine.py`
- `backend/app/application/command_handlers.py`
- `backend/app/core/config.py`
- `backend/app/api/schemas.py`
- `backend/app/api/routes/sync.py`
- `backend/app/api/routes/devices.py`
- `backend/app/api/routes/auth.py`
- `backend/app/api/routes/finance.py`
- `backend/tests/test_contracts_and_fixtures.py`
- `frontend/src/lib/money.ts`
- `frontend/src/api/financeApi.ts`
- `frontend/src/features/cards/CreditCardsPage.tsx`
- `frontend/src/test/money.test.ts`
- `contracts/command-catalog-v1.json`
- `contracts/command-catalog-v1.md`
- `contracts/openapi-v1.yaml`
- `contracts/CONTRACT_FREEZE_V1.md`

### Arquivos criados
- `frontend/src/features/cards/InstallmentCustomizationPanel.tsx`
- `contracts/fixtures/credit_installment_customization_v1.json`
- `backend/tests/test_installment_customization.py`
- `frontend/src/test/CreditCardsPage.test.tsx`
- `INSTALLMENT_CUSTOMIZATION_REPORT.md`

---

## 3. Decisões Arquiteturais

1. **Reutilização integral da estrutura existente (zero migrations):** os valores personalizados são armazenados diretamente em `credit_installments.amount_cents` e `credit_installments.historical_paid_cents`, sem coluna redundante e sem segunda tabela. A condição de "parcelas personalizadas" é derivada deterministicamente por `is_custom_installment_distribution(total_cents, amounts_cents)` (`amounts_cents != split_installments(total_cents, count)`).
2. **Separação estrita entre alteração de valores e alteração estrutural:**
   - Alteração estrutural ocorre apenas quando muda `cardId`, `installmentCount`, `firstCycle`, `historicalPaidCount` ou integridade de quantidade de registros.
   - Alteração apenas de valores das parcelas e/ou `totalCents` **não** é estrutural: atualiza somente as parcelas alteradas **in-place** na mesma transação atômica, preservando `id`, `sequence`, `invoiceId`, `createdAt`, sem tombstones e sem recriar faturas.
3. **Redistribuição determinística com aritmética inteira pura:** `redistribute_installments` (Python) e `redistributeInstallmentsCents` (TypeScript/`BigInt`) fixam as parcelas bloqueadas/pinadas, subtraem do total e distribuem o restante entre as parcelas livres com `split_installments`, garantindo soma exata em centavos.
4. **Proteção contra clientes legados:** clientes que não anunciam/enviam `installmentAmountsCents` são impedidos de sobrescrever silenciosamente compras personalizadas ao alterar `totalCents` ou estrutura (`409` / `CUSTOM_INSTALLMENTS_REQUIRED`).

---

## 4. Contrato Final Completo

### Comandos estendidos (`commandVersion = 1`)

#### `creditPurchase.create`
- **Campos obrigatórios no `payload`:** `id`, `cardId`, `categoryId`, `description`, `totalCents`, `date`, `installmentCount`, `firstCycle`, `historicalPaidCount`, `installmentIds`, `invoiceCandidates`.
- **Campos opcionais no `payload`:** `detail`, `promoteDetailToCategory`, `promotedCategoryId`, `time`, `note`, `installmentAmountsCents?: string[]`.
- **Regras para `installmentAmountsCents`:**
  - Lista ordenada onde índice `0` corresponde à parcela de `sequence = 1`.
  - Comprimento exatamente igual a `installmentCount` (`INVALID_INSTALLMENT_AMOUNTS_COUNT`).
  - Cada item deve ser string decimal inteira estritamente positiva dentro de `[1, 99999999999]`, sem zeros à esquerda, frações, `null`, `bool` ou `number` (`INVALID_INSTALLMENT_AMOUNT`), validada por `parse_cents_string(..., require_positive=True)`.
  - `sum(installmentAmountsCents) == totalCents` (`INSTALLMENT_SUM_MISMATCH`).
  - Quando ausente na criação, aplica `split_installments(totalCents, installmentCount)`.
  - Para parcelas com `sequence <= historicalPaidCount`, `historical_paid_cents` recebe o valor da respectiva parcela em `installmentAmountsCents`.

#### `creditPurchase.update`
- **`expectedRevisions`:** `credit_purchase(id)`, `credit_card(cardId)`, `category(categoryId)` e, opcionalmente/recomendado, `credit_installment(id)` para cada parcela alterada (ou todas em mudança estrutural).
- **Campos opcionais adicionados ao `payload`:**
  - `installmentAmountsCents?: string[]`
  - `confirmHistoricalPaidAdjustment?: boolean`
  - `confirmClosedInvoiceAdjustment?: boolean`
- **Comportamento quando `installmentAmountsCents` é omitido:**
  - Edição apenas de metadados (`description`, `categoryId`, `detail`, `date`, `time`, `note`): **preserva integralmente** as parcelas persistidas, não emite mudanças nem tombstones de `credit_installment`.
  - Alteração de `totalCents` ou estrutura em compra que já possui parcelas personalizadas: **rejeitada com conflito semântico `CUSTOM_INSTALLMENTS_REQUIRED`** (`status: "conflict"`, HTTP `409`), retornando `credit_purchase` e todas as `credit_installment` em `currentStates`.
  - Alteração de `totalCents` ou estrutura em compra com distribuição automática padrão: recalcula via `split_installments`.

### Endpoints REST adicionados/atualizados
- `GET /api/v1/credit-purchases?cardId=...&asOfDate=...`
- `GET /api/v1/credit-purchases/{purchase_id}?asOfDate=...`
- `POST /api/v1/credit-purchases`
- `PUT /api/v1/credit-purchases/{purchase_id}`

---

## 5. Versionamento e Capacidades Adotadas

- Mantidos `protocolVersion = 1`, `schemaVersion = 1`, `commandVersion = 1` e `GET /api/v1/health` inalterado (`{"service": "financas", "protocolVersion": 1}`).
- Adicionada lista `capabilities` (`SERVER_CAPABILITIES`) em:
  - `GET /api/v1/sync/status` (`SyncStatusResponse`)
  - `POST /api/v1/devices/pair` (`PairDeviceResponse`)
  - `GET /api/v1/auth/session` (`DatasetSummaryResponse`)
- Capacidades anunciadas atualmente:
  ```json
  [
    "credit_purchase.custom_installments.v1",
    "recurring.calendar_policy.v1"
  ]
  ```

---

## 6. Exemplos Válidos de Comandos e Respostas

### 6.1 Criação personalizada de R$ 4.118,90 em 21x (1ª R$ 196,30 + 20x R$ 196,13)
```json
{
  "operationId": "11111111-1111-4111-8111-111111111111",
  "commandVersion": 1,
  "command": "creditPurchase.create",
  "dependsOn": [],
  "expectedRevisions": [
    {"type": "credit_card", "id": "card-uuid", "revision": "1"},
    {"type": "category", "id": "cat-uuid", "revision": "1"}
  ],
  "payload": {
    "id": "purchase-uuid",
    "cardId": "card-uuid",
    "categoryId": "cat-uuid",
    "description": "Notebook Banco",
    "totalCents": "411890",
    "date": "2026-12-08",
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

### 6.2 Rejeição por divergência de soma (total R$ 4.119,00 vs soma R$ 4.118,90)
```json
{
  "operationId": "22222222-2222-4222-8222-222222222222",
  "status": "rejected",
  "duplicate": false,
  "commitCursor": null,
  "changes": [],
  "error": {
    "code": "INSTALLMENT_SUM_MISMATCH",
    "message": "A soma dos valores das parcelas deve ser exatamente igual a totalCents.",
    "details": {
      "totalCents": "411900",
      "installmentsSumCents": "411890",
      "differenceCents": "-10"
    },
    "requestId": "req_..."
  },
  "currentStates": []
}
```

### 6.3 Edição in-place de valores (apenas parcelas alteradas emitidas em `changes`, sem tombstones)
```json
{
  "operationId": "33333333-3333-4333-8333-333333333333",
  "status": "applied",
  "duplicate": false,
  "commitCursor": "15",
  "changes": [
    {"type": "credit_purchase", "id": "purchase-uuid", "revision": "2", "deleted": false, "data": {"...": "..."}},
    {"type": "credit_installment", "id": "inst-1-uuid", "revision": "2", "deleted": false, "data": {"amountCents": "13000", "...": "..."}}
  ],
  "error": null,
  "currentStates": []
}
```

---

## 7. Regras de Pagamentos Históricos, Pagamentos Efetivos, Estornos e Faturas Fechadas

1. **Parcelas historicamente pagas (`historical_paid_cents > 0`, sem `InvoicePaymentRecord` / `InvoiceAllocationRecord`):**
   - Alteração permitida somente mediante `confirmHistoricalPaidAdjustment: true` (senão retorna `422 CONFIRMATION_REQUIRED_HISTORICAL_PAID`).
   - Quando a parcela estava integralmente quitada historicamente (`historical_paid_cents == old_amount_cents`), `historical_paid_cents` é ajustado automaticamente ao novo `amount_cents`, preservando quitação histórica integral sem criar transações retroativas no caixa.
2. **Parcelas com pagamentos efetivos / compras parcialmente quitadas:**
   - Mudanças estruturais com qualquer pagamento vinculado permanecem estritamente bloqueadas com `PURCHASE_HAS_PAYMENTS`.
   - Em alterações não estruturais: parcelas com `InvoiceAllocationRecord` vinculado ou pertencentes a faturas com `InvoicePaymentRecord` permanecem bloqueadas com `PURCHASE_HAS_PAYMENTS`.
   - Parcelas em aberto da mesma compra em faturas sem pagamento podem ser ajustadas com segurança, garantindo invariância das alocações, pagamentos e transações de caixa existentes.
3. **Estornos (`CreditAdjustmentRecord`):**
   - Nenhuma parcela pode ser reduzida abaixo dos estornos já registrados na fatura para a compra (`INSTALLMENT_BELOW_ADJUSTMENTS`).
   - Mudanças estruturais incompatíveis com estornos existentes são bloqueadas (`PURCHASE_HAS_ADJUSTMENTS`).
4. **Faturas com fechamento temporal (`closing_date <= today`):**
   - Como o domínio deriva fechamento pela data (`closing_date <= as_of_date`) sem flag persistida separada, a edição de parcela em aberto em fatura fechada exibe alerta na UI e exige `confirmClosedInvoiceAdjustment: true` (`CONFIRMATION_REQUIRED_CLOSED_INVOICE`).

---

## 8. Comportamento em Clientes Antigos

- Clientes Android que ainda não suportam `credit_purchase.custom_installments.v1`:
  - Continuam criando compras automáticas normalmente (sem `installmentAmountsCents`).
  - Continuam recebendo parcelas personalizadas via `sync/pull` e `sync/bootstrap` (`join`), pois `credit_installment.amountCents` já faz parte do schema v1.
  - Podem editar metadados (`description`, `categoryId`, `note`) de compras personalizadas sem sobrescrever as parcelas.
  - Caso tentem editar `totalCents` ou a estrutura de uma compra personalizada sem enviar `installmentAmountsCents`, o servidor bloqueia a operação com conflito explícito `CUSTOM_INSTALLMENTS_REQUIRED` e envia o estado atual completo (`credit_purchase` + `credit_installment[]`), evitando perda silenciosa de dados.

---

## 9. Resultados dos Testes

- **Backend (`cd backend && .venv/bin/pytest -v`):**
  - **61 passed, 2 skipped** (os 2 testes skipados são os testes específicos de PostgreSQL real que exigem instância PostgreSQL ativa em `TEST_DATABASE_URL`).
  - Todos os 17 cenários obrigatórios cobertos em `backend/tests/test_installment_customization.py` e `backend/tests/test_contracts_and_fixtures.py` (incluindo criação automática, 21x R$ 4.118,90, rejeição R$ 4.119,00, correção de total, edição in-place, preservação por metadados, ajuste histórico, proteção de pagamentos, parcialmente quitadas, validações de formato/limites, redistribuição determinística, atomicidade, conflito concorrente e legado, idempotência, snapshot/backup/restore e regressão).
- **Frontend (`cd frontend && npm run typecheck && npm test -- --run && npm run build`):**
  - `tsc --noEmit`: **0 erros**.
  - `vitest run --run`: **7 arquivos de teste, 20 testes passando** (incluindo `src/test/money.test.ts` e `src/test/CreditCardsPage.test.tsx`).
  - `vite build`: **build de produção concluído com sucesso**.

---

## 10. Instruções Específicas de Integração para o Android

1. **Detecção de capacidade:** ler `capabilities` em `GET /api/v1/sync/status` (ou `POST /api/v1/devices/pair`) e verificar a presença de `"credit_purchase.custom_installments.v1"`.
2. **Fixtures de paridade:** validar os vetores de `contracts/fixtures/credit_installment_customization_v1.json` no módulo de testes unitários Kotlin (`MoneyFormatter` / `CreditCardEngine` / `SyncPush`).
3. **Domínio e Motor Kotlin:**
   - Estender `CreditCardEngine.previewInstallments` com `installmentAmountsCents: List<Long>? = null`.
   - Implementar `validateInstallmentAmounts` e `redistributeInstallments` com aritmética inteira `Long` idêntica ao `money.py`.
   - Ao salvar compra com parcelas personalizadas localmente, persistir os `CreditInstallmentEntity` com os valores exatos e enfileirar na outbox `creditPurchase.create` / `creditPurchase.update` com `installmentAmountsCents: List<String>`.
4. **Edição offline-first:**
   - Ao abrir edição no Room, carregar `CreditInstallmentEntity` ordenados por `sequence` sem recalcular automaticamente.
   - Em edição apenas de metadados, **omitir** `installmentAmountsCents` do comando enfileirado.
   - Em alteração de valores sem mudança estrutural, atualizar `CreditInstallmentEntity` in-place preservando `id`, `sequence`, `invoiceId` e `createdAt`, e declarar revisões esperadas das `credit_installment` alteradas em `expectedRevisions`.
   - Tratar o código de conflito `CUSTOM_INSTALLMENTS_REQUIRED` exibindo o estado canônico retornado em `currentStates` sem sobrescrever a base local.
