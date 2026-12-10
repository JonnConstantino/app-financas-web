# Relatório de Auditoria Técnica Pós-Implementação — Personalização de Parcelas de Cartão de Crédito

**Data:** 2026-12-10  
**Repositório:** `MyFinanceApp_web`  
**Parecer Final:** **APROVADO COM RESSALVAS** *(zero achados P0/P1/P2 em aberto após correções; ressalva apenas pela não execução neste ambiente dos testes dependentes de infraestrutura externa — PostgreSQL real, Playwright E2E e linters Python ausentes do `.venv`)*

---

## 1. Resumo Executivo

Foi conduzida uma auditoria técnica, funcional, financeira, contratual e de interface sobre a implementação da personalização dos valores individuais das parcelas de compras no cartão de crédito, comparando o código atual com o commit de referência `59195d5`, o relatório `INSTALLMENT_CUSTOMIZATION_REPORT.md`, os contratos congelados do Sync LAN v1 e os requisitos originais da funcionalidade.

A arquitetura central — reutilização de `CreditInstallment` / `CreditInstallmentRecord` sem migrations, atualização in-place em alterações não estruturais, aritmética exata em centavos inteiros (`int` / `BigInt`), proteção contra sobrescrita silenciosa por clientes antigos (`CUSTOM_INSTALLMENTS_REQUIRED`) e integração com todos os motores financeiros — mostrou-se sólida e sem falhas críticas (P0).

Durante a auditoria foram identificados **1 achado Alto (P1)**, **4 achados Médios (P2)** e **1 achado Baixo (P3)**, além de uma duplicação de exemplo detectada durante a atualização de `contracts/command-catalog-v1.md`. **Todos os problemas identificados foram corrigidos, testados com regressões automatizadas e revalidados** nas suítes completas de backend e frontend.

---

## 2. Escopo e Metodologia

A auditoria cobriu os seguintes eixos:
1. **Arquitetura e Persistência:** inspeção de modelos de domínio e ORM, `command_executor.py`, `snapshot_mapper.py`, `backup_codec.py`, `alembic/versions/` e isolamento transacional por savepoint.
2. **Criação e Edição (`creditPurchase.create` / `creditPurchase.update`):** separação entre alterações de valores e alterações estruturais, preservação de UUIDs/faturas/`createdAt` e ausência de tombstones desnecessários.
3. **Caso Real Obrigatório (R$ 4.118,90 em 21x):** validação ponta a ponta incluindo criação direta, conversão de compra automática, correção de compra originalmente cadastrada com R$ 4.119,00, persistência após reinicialização de app/engine e reflexo nas 21 faturas.
4. **Integridade Financeira:** parcelas historicamente pagas (`historical_paid_cents`), pagamentos efetivos (`InvoicePaymentRecord` / `InvoiceAllocationRecord`), faturas compartilhadas entre múltiplas compras, estornos (`CreditAdjustmentRecord`) e faturas com fechamento temporal já ocorrido (`closing_date <= today`).
5. **Contrato Sync LAN v1:** verificação cruzada entre implementação, `command-catalog-v1.md`, `command-catalog-v1.json`, `openapi-v1.yaml`, `CONTRACT_FREEZE_V1.md` e `credit_installment_customization_v1.json`.
6. **Consumidores e Interface Web:** busca exaustiva por usos de `split_installments` / `installmentCount`, inspeção de `CreditCardsPage.tsx` e `InstallmentCustomizationPanel.tsx` e validação de UX/guardas de submissão.

---

## 3. Commit Utilizado como Referência Inicial

- **Base Git (`HEAD`):** `59195d58ec6871b8c4a0fb0469538057889fb485` (`fix(recurrences): implement automatic generation and lifecycle management`)
- **Commit anterior:** `4fb8042` (`initial commit`)
- **Referência Android congelada nos contratos:** `JonnConstantino/app-financas-android` @ `82578f4c3efba87484865dfa2739691d165bf4f6`

---

## 4. Arquivos Analisados

### Backend
- `backend/app/domain/money.py`
- `backend/app/domain/finance/models.py`
- `backend/app/domain/finance/credit_card_engine.py`
- `backend/app/domain/finance/financial_report_engine.py`
- `backend/app/domain/finance/planning_engine.py`
- `backend/app/domain/finance/reminder_evaluator.py`
- `backend/app/domain/finance/report_exporter.py`
- `backend/app/domain/finance/backup_codec.py`
- `backend/app/infrastructure/db/models/finance.py`
- `backend/app/application/command_handlers.py`
- `backend/app/application/command_executor.py`
- `backend/app/application/snapshot_mapper.py`
- `backend/app/core/config.py`
- `backend/app/api/schemas.py`
- `backend/app/api/routes/auth.py`
- `backend/app/api/routes/devices.py`
- `backend/app/api/routes/sync.py`
- `backend/app/api/routes/finance.py`
- `backend/alembic/versions/*`

### Contratos e Fixtures
- `contracts/CONTRACT_FREEZE_V1.md`
- `contracts/command-catalog-v1.md`
- `contracts/command-catalog-v1.json`
- `contracts/openapi-v1.yaml`
- `contracts/fixtures/credit_installment_customization_v1.json`

### Frontend e Testes
- `frontend/src/lib/money.ts`
- `frontend/src/api/financeApi.ts`
- `frontend/src/features/cards/CreditCardsPage.tsx`
- `frontend/src/features/cards/InstallmentCustomizationPanel.tsx`
- `frontend/src/features/loans/LoansPage.tsx`
- `frontend/e2e/financas-p0.spec.ts`
- `backend/tests/test_installment_customization.py`
- `backend/tests/test_contracts_and_fixtures.py`
- `frontend/src/test/money.test.ts`
- `frontend/src/test/CreditCardsPage.test.tsx`
- `INSTALLMENT_CUSTOMIZATION_REPORT.md`

---

## 5. Problemas Encontrados e Respectivas Severidades

| ID | Severidade | Título | Estado |
|---|---|---|---|
| **AUD-001** | **P1 — Alto** | Bypass parcial de proteções financeiras no ramo `structural` de `creditPurchase.update` | **Corrigido** |
| **AUD-002** | **P2 — Médio** | Coerção frouxa de booleanos/inteiros/listas em `creditPurchase.create` / `creditPurchase.update` (ex.: `"false"` tratado como `True` e `TypeError` em listas malformadas) | **Corrigido** |
| **AUD-003** | **P2 — Médio** | Modo simples de edição na Web exibia prévia desatualizada ao alterar o total, não exibia confirmações históricas/fechadas e desabilitava campos estruturais apenas por `hasCashPayments` da compra | **Corrigido** |
| **AUD-004** | **P2 — Médio** | Edição estrutural/total de compra personalizada com personalização desmarcada na Web causava `409 CUSTOM_INSTALLMENTS_REQUIRED` e omitia revisões de parcelas no modo simples | **Corrigido** |
| **AUD-005** | **P2 — Médio** | Ausência de guarda contra submissão duplicada em voo nos handlers de `CreditCardsPage` e retenção de índices fora do intervalo/silêncio em `InstallmentCustomizationPanel` | **Corrigido** |
| **AUD-006** | **P3 — Baixo** | Tabela de códigos de erro ausente de `command-catalog-v1.md` (e seção 3.3 duplicada momentaneamente ao editar o arquivo) + cobertura explícita incompleta de todos os subcasos do cenário 4.118,90 em `test_installment_customization.py` | **Corrigido** |

---

## 6. Evidências Técnicas

1. **AUD-001 (`backend/app/application/command_handlers.py`, `dispatch_command`, bloco `creditPurchase.update`):**
   - Antes da correção, o ramo `if structural:` verificava apenas `if has_any_payments:` (alocações em `InvoiceAllocationRecord` ligadas às parcelas da própria compra).
   - **Risco 1 (Faturas compartilhadas):** se a Fatura `2027-01` contém a Compra A (paga) e a Compra B (sem alocação direta para B, mas `2027-01 in paid_invoice_ids`), uma alteração estrutural na Compra B deletaria e recriaria a parcela da Compra B em `2027-01` sem exigir o estorno do pagamento da fatura — divergindo do ramo não estrutural que bloqueia alterações em `paid_invoice_ids` para manter a invariância determinística da alocação da fatura.
   - **Risco 2 (Histórico/Fatura fechada):** alterações estruturais (ex.: alterar `totalCents` + `installmentCount`) em compras com parcelas historicamente pagas (`historical_paid_cents > 0`) ou em faturas fechadas (`closing_date <= today`) recriavam as parcelas sem exigir `confirmHistoricalPaidAdjustment` / `confirmClosedInvoiceAdjustment`.
2. **AUD-002 (`backend/app/application/command_handlers.py`):**
   - `bool(payload.get("confirmHistoricalPaidAdjustment", False))` retornava `True` para qualquer string não vazia (incluindo `"false"`).
   - `int(payload["installmentCount"])` e `int(payload.get("historicalPaidCount", 0))` aceitavam `True`/`False` (pois `isinstance(True, int)` é `True` em Python) e `float`.
   - `payload.get("installmentIds")` e `payload.get("invoiceCandidates")` não validavam tipo `list` / `dict` antes de iterar ou indexar `item["cycle"]`, podendo lançar `TypeError` (HTTP 500 em vez de `422 VALIDATION_ERROR`).
3. **AUD-003 e AUD-004 (`frontend/src/features/cards/CreditCardsPage.tsx`):**
   - Na prévia simples, `editingPurchase && !isStructuralEdit` ignorava alterações em `pTotal`, exibindo os valores antigos enquanto o payload enviaria novo total.
   - Ao comparar `inst.historicalPaidCents > 0`, o compilador `tsc` também confirmou que `historicalPaidCents` é `string` (`CreditPurchaseInstallmentItem`), devendo ser comparado via `parseCentsBigInt(inst.historicalPaidCents) > 0n`.
   - Quando `editingPurchase.hasCustomInstallments` era `true` e o usuário alterava `total` ou estrutura após desmarcar/restaurar sem manter `customizeInstallments = true`, `shouldSendCustomAmounts` ficava `false`, omitindo `installmentAmountsCents` e acionando `409 CUSTOM_INSTALLMENTS_REQUIRED` no servidor.
4. **AUD-005 (`CreditCardsPage.tsx` e `InstallmentCustomizationPanel.tsx`):**
   - `submitCard`, `submitPurchase`, `submitPayInvoice` e `submitRefund` dependiam apenas do atributo `disabled` do botão, sem guarda `if (commandMutation.isPending) return;` nem `operationId` estável por rascunho.
   - `selectedIndexes` em `InstallmentCustomizationPanel.tsx` mantinha índices maiores que `count` ou protegidos na contagem `Valor p/ selecionadas (N)`.
5. **AUD-006 (`contracts/command-catalog-v1.md` e `test_installment_customization.py`):**
   - O arquivo `command-catalog-v1.md` recebeu uma duplicação acidental da seção `3.3` durante o ajuste de documentação e não possuía a tabela consolidada de códigos de erro; ambos foram corrigidos e validados.

---

## 7. Correções Realizadas

1. **Backend (`backend/app/application/command_handlers.py`):**
   - Adicionados validadores estritos `_req_strict_int`, `_opt_strict_int`, `_opt_strict_bool`, `_opt_uuid_list` e `_opt_invoice_candidates`.
   - Endurecido o ramo `if structural:` de `creditPurchase.update`:
     - Bloqueia `has_any_payments or bool(paid_invoice_ids)` com `PURCHASE_HAS_PAYMENTS`.
     - Exige `confirm_hist` (`CONFIRMATION_REQUIRED_HISTORICAL_PAID`) quando `prev_insts` possui parcelas com `historical_paid_cents > 0`.
     - Exige `confirm_closed` (`CONFIRMATION_REQUIRED_CLOSED_INVOICE`) quando `prev_insts` possui parcelas em aberto em faturas com `closing_date <= today`.
2. **Frontend (`CreditCardsPage.tsx` e `InstallmentCustomizationPanel.tsx`):**
   - Adicionado `purchaseHasLockedInvoices` cobrindo `hasCashPayments` da compra e `invoiceHasCashPayments` das faturas vinculadas.
   - Corrigida prévia simples para recalcular `installmentPreview` sempre que `parsedPTotal !== editingPurchase.totalCents` ou `isStructuralEdit` for verdadeiro.
   - Estendido `customValidation` para validar confirmações históricas/fechadas também no modo simples, com renderização das respectivas checkboxes.
   - Garantido envio explícito de `installmentAmountsCents` ao sair de distribuição custom via alteração estrutural/total e inclusão de `credit_installment` em `expectedRevisions`.
   - Adicionada guarda `if (commandMutation.isPending) return;` nos submits e `purchaseSubmitOpId` estável por rascunho em voo (regenerado em abertura de modal ou erro).
   - Em `InstallmentCustomizationPanel.tsx`: filtrados índices válidos/editáveis via `validSelectedIndexes` e exibida mensagem informativa `toolInfo` quando `applyFirstAndRest` preserva parcelas protegidas.
   - Adicionada `key={editingPurchase?.id ?? "new"}` ao painel para evitar vazamento de estado local entre compras distintas.
3. **Contrato e Testes:**
   - Limpeza da seção duplicada e inclusão da tabela normativa de códigos de erro em `contracts/command-catalog-v1.md`.
   - Adicionados testes em `backend/tests/test_installment_customization.py` (`test_real_case_4118_90_21x_full_acceptance_and_restart_persistence` e `test_audit_structural_protections_and_strict_payload_types`) e em `frontend/src/test/CreditCardsPage.test.tsx`.

---

## 8. Arquivos Modificados (Escopo Completo Pós-Auditoria)

### Modificados (rastreados pelo Git)
- `backend/app/api/routes/auth.py`
- `backend/app/api/routes/devices.py`
- `backend/app/api/routes/finance.py`
- `backend/app/api/routes/sync.py`
- `backend/app/api/schemas.py`
- `backend/app/application/command_handlers.py`
- `backend/app/core/config.py`
- `backend/app/domain/finance/credit_card_engine.py`
- `backend/app/domain/money.py`
- `backend/tests/test_contracts_and_fixtures.py`
- `contracts/CONTRACT_FREEZE_V1.md`
- `contracts/command-catalog-v1.json`
- `contracts/command-catalog-v1.md`
- `contracts/openapi-v1.yaml`
- `frontend/src/api/financeApi.ts`
- `frontend/src/features/cards/CreditCardsPage.tsx`
- `frontend/src/lib/money.ts`
- `frontend/src/test/money.test.ts`

### Criados (novos arquivos)
- `backend/tests/test_installment_customization.py`
- `contracts/fixtures/credit_installment_customization_v1.json`
- `frontend/src/features/cards/InstallmentCustomizationPanel.tsx`
- `frontend/src/test/CreditCardsPage.test.tsx`
- `INSTALLMENT_CUSTOMIZATION_REPORT.md`
- `INSTALLMENT_CUSTOMIZATION_AUDIT_REPORT.md`

*Nota:* Nenhuma migration Alembic foi adicionada (`backend/alembic/versions/` permanece com os 2 arquivos pré-existentes `20261209_0001` e `20261210_0002`).

---

## 9. Resultado do Caso Real de R$ 4.118,90 em 21 Parcelas

Todos os 8 critérios de aceitação da Seção 4 foram verificados em testes automatizados (`test_create_auto_and_custom_21x_4118_90_and_all_consumers`, `test_real_case_4118_90_21x_full_acceptance_and_restart_persistence` e `CreditCardsPage.test.tsx`):

1. **Cadastro de nova compra com `411890`, 21x, 1ª `19630` e 20x `19613`:** **APROVADO** — persistido exatamente na ordem `1..21` com soma `411890`.
2. **Edição de compra existente cadastrada com distribuição automática (`17x 19614 + 4x 19613`) para custom `19630 + 20x 19613`:** **APROVADO** — atualização in-place preservando todos os 21 IDs de parcela, IDs de fatura e sem tombstones.
3. **Edição de compra cadastrada incorretamente com R$ 4.119,00 (`411900`) mantendo total 411900 e parcelas somando 411890:** **APROVADO (rejeição correta)** — backend rejeitou com `422 INSTALLMENT_SUM_MISMATCH` e frontend manteve o botão de salvar desabilitado com diferença `-R$ 0,10`.
4. **Correção explícita do total para R$ 4.118,90 (`411890`):** **APROVADO** — tanto via confirmação explícita na UI quanto via `PUT /api/v1/credit-purchases/{id}`.
5. **Persistência após reinicialização:** **APROVADO** — nova instância `create_app` + `build_engine` sobre o mesmo banco SQLite retornou `totalCents = "411890"`, `hasCustomInstallments = true` e as 21 parcelas intactas.
6. **Reflexo nas 21 faturas:** **APROVADO** — `2027-01` refletiu `19630` por compra e `2027-02..2028-09` refletiram `19613` por compra em `/api/v1/invoices`.
7. **Preservação após edição de metadados:** **APROVADO** — alteração de descrição, categoria e observação sem `installmentAmountsCents` manteve `19630 + 20x 19613` intactas e não emitiu eventos de `credit_installment`.
8. **Rejeição em divergência não confirmada:** **APROVADO** — bloqueado tanto na UI (`disabled` + alerta) quanto no backend (`422 INSTALLMENT_SUM_MISMATCH`).

---

## 10. Resultado da Auditoria de Integridad Financeira

- **Parcelas historicamente pagas (`historical_paid_cents > 0`):** exigem `confirmHistoricalPaidAdjustment: true` tanto em edição de valores quanto em alteração estrutural; quando quitadas integralmente (`historical_paid_cents == old_amount_cents`), permanecem integralmente quitadas com o novo `amount_cents` sem gerar lançamentos artificiais no caixa.
- **Parcelas com pagamentos efetivos / faturas com pagamento:**
  - Alterações estruturais bloqueadas com `PURCHASE_HAS_PAYMENTS` sempre que houver alocação na compra **ou** pagamento em qualquer fatura compartilhada pela compra (`has_any_payments or bool(paid_invoice_ids)`).
  - Alterações in-place bloqueadas por parcela com `PURCHASE_HAS_PAYMENTS` se a parcela possui `InvoiceAllocationRecord` ou pertence a uma fatura com `InvoicePaymentRecord`.
  - Compras parcialmente quitadas permitem ajustar apenas parcelas em aberto em faturas sem pagamento, mantendo invariantes os pagamentos, transações de caixa e alocações existentes.
- **Estornos (`CreditAdjustmentRecord`):** impedem redução de parcela abaixo dos estornos registrados na fatura (`INSTALLMENT_BELOW_ADJUSTMENTS`) e impedem alterações estruturais incompatíveis (`PURCHASE_HAS_ADJUSTMENTS`).
- **Faturas fechadas (`closing_date <= today`):** derivadas temporalmente pelo motor (sem criação de coluna/status persistido artificial) e protegidas por alerta + `confirmClosedInvoiceAdjustment: true`.
- **Consumidores financeiros auditados:** `CreditCardEngine`, `FinancialReportEngine`, `PlanningEngine`, `ReminderEvaluator`, `report_exporter`, `backup_codec` e `snapshot_mapper` leem diretamente `CreditInstallment.amount_cents` e `historical_paid_cents`. Não foi encontrado nenhum consumidor recalculando valor de parcela a partir de `total_cents / installment_count`. Empréstimos (`LoansPage.tsx`, `loan_engine.py`), recorrências, transações e transferências não sofreram regressão.

---

## 11. Contrato Sync LAN Definitivo

- **Protocolo:** `protocolVersion = 1`, `schemaVersion = 1`, `commandVersion = 1`.
- **Descoberta de capacidades:** campo `capabilities: ["credit_purchase.custom_installments.v1", "recurring.calendar_policy.v1"]` em `GET /api/v1/sync/status`, `POST /api/v1/devices/pair` e `GET /api/v1/auth/session`. `GET /api/v1/health` permanece estritamente `{"service": "financas", "protocolVersion": 1}`.
- **Comandos estendidos:** `creditPurchase.create` e `creditPurchase.update` aceitam `installmentAmountsCents?: string[]` (centavos inteiros positivos como strings canônicas `^[1-9][0-9]{0,10}$` dentro de `[1, 99999999999]`, tamanho igual a `installmentCount`, soma exata igual a `totalCents`). `creditPurchase.update` aceita também `confirmHistoricalPaidAdjustment?: boolean` e `confirmClosedInvoiceAdjustment?: boolean` (booleanos estritos).
- **Garantias de Sync:** idempotência via `operationId` + `SHA-256` canônico do payload (`OPERATION_ID_PAYLOAD_MISMATCH`), `expectedRevisions` com suporte a `$ref`, atomicidade via savepoint + `EntityRevision` + `SyncCommit` + `SyncCommitChange`, preservação de UUIDs e `createdAt`, e ausência de tombstones em edições não estruturais.

---

## 12. Compatibilidade com Versões Anteriores

- Clientes Android v1 sem suporte a `credit_purchase.custom_installments.v1`:
  - Criam compras automáticas normalmente omitindo `installmentAmountsCents`.
  - Recebem e aplicam parcelas personalizadas via `sync/pull` e `sync/bootstrap` (`join`), pois `credit_installment.amountCents` já integra o schema v1.
  - Podem editar metadados (`description`, `categoryId`, `detail`, `date`, `time`, `note`) de compras personalizadas omitindo `installmentAmountsCents`, preservando as parcelas intactas.
  - **Proteção contra sobrescrita silenciosa:** qualquer tentativa de cliente antigo alterar `totalCents` ou estrutura de compra já personalizada sem enviar `installmentAmountsCents` resulta em `status: "conflict"` / `CUSTOM_INSTALLMENTS_REQUIRED` com envio completo de `credit_purchase` e `credit_installment[]` em `currentStates`.

---

## 13. Testes Executados e Resultados Quantitativos

| Suíte / Comando | Tipo | Resultado Observado |
|---|---|---|
| `cd backend && .venv/bin/python -m compileall -q app tests` | Verificação estática de sintaxe Python | **Sucesso** (exit code 0) |
| `cd backend && .venv/bin/pytest -v` | Domínio, Unidade, Integração, API, Contrato, Sync, Backup/Restore, Regressão | **63 passed, 2 skipped** (total 65 coletados; 15 casos em `test_installment_customization.py` + `test_contracts_and_fixtures.py` incluindo 4/4) |
| `cd frontend && npm run typecheck` (`tsc --noEmit`) | Verificação estática TypeScript | **Sucesso** (0 erros) |
| `cd frontend && npm test -- --run` (Vitest) | Unidade (`money.ts`) + Interface (`CreditCardsPage`, `RecurringPage`, `DevicesPage`, `LoginPage`, `FinancialScreens`, `apiClient`) | **7 arquivos, 22 testes passed** (5 em `money.test.ts`, 5 em `CreditCardsPage.test.tsx`) |
| `cd frontend && npm run build` (`tsc --noEmit && vite build`) | Build de produção | **Sucesso** (`dist/` gerado, 1659 módulos transformados) |

---

## 14. Testes Não Executados e Justificativas

1. **Testes PostgreSQL reais (`test_real_postgresql_migrations_concurrency_single_confirm_and_restore` e `test_real_postgresql_bootstrap_timeout_replay_conflicts_and_fks` — 2 skipped no pytest):** não há instância PostgreSQL/Docker rodando nem `TEST_DATABASE_URL` configurada neste ambiente sandbox; toda a suíte backend foi executada contra SQLite com migrações Alembic aplicadas do zero por teste.
2. **Testes E2E Playwright (`frontend/e2e/financas-p0.spec.ts`):** requerem stack completa em execução (`Caddy + FastAPI + PostgreSQL 16 + Vite preview` + browser Chromium), indisponível no sandbox sem daemon de rede/banco.
3. **Linters Python (`ruff` / `mypy`):** não estão instalados no ambiente virtual `backend/.venv`.

---

## 15. Riscos e Limitações Remanescentes

1. **Testes em PostgreSQL 16 + Playwright E2E:** embora o schema ORM (`CheckConstraint`, `BigInteger`, `with_for_update`) seja compatível com PostgreSQL, a execução da suíte contra PostgreSQL real e Playwright em ambiente Docker completo permanece pendente antes da liberação final.
2. **Paridade do cliente Android:** a especificação e as fixtures (`credit_installment_customization_v1.json`) estão prontas, mas o repositório Android precisa implementar o suporte correspondente para enviar `installmentAmountsCents` ao criar/editar compras personalizadas no dispositivo.
3. **Limitação de alteração de parcelas em faturas com pagamento:** quando uma fatura possui pagamento registrado (mesmo que alocado a outra compra), a edição de parcelas pertencentes àquela fatura é bloqueada com `PURCHASE_HAS_PAYMENTS`, exigindo estorno prévio do pagamento para preservar o determinismo das alocações.

---

## 16. Instruções para a Auditoria de Paridade Android

1. Verificar leitura da capacidade `"credit_purchase.custom_installments.v1"` em `SyncStatusResponse.capabilities` e `PairDeviceResponse.capabilities`.
2. Validar no Android que `MoneyFormatter` / `CreditCardEngine` passam 100% dos vetores em `contracts/fixtures/credit_installment_customization_v1.json` (`distributionCases`, `redistributionCases`, `validationCases`).
3. Confirmar no Android que:
   - `creditPurchase.create` e `creditPurchase.update` enviam `installmentAmountsCents` como lista ordenada de strings decimais inteiras positivas.
   - Edição de metadados sem alteração financeira **omite** `installmentAmountsCents`.
   - Edição de valores sem alteração estrutural atualiza `CreditInstallmentEntity` in-place preservando `id`, `sequence`, `invoiceId`, `createdAt` e declarando revisões das parcelas alteradas em `expectedRevisions`.
   - O código de conflito `CUSTOM_INSTALLMENTS_REQUIRED` é tratado exibindo os `currentStates` sem perda de intenção na outbox.

---

## 17. Checklist de Validação Manual

- [ ] Subir ambiente completo (`docker compose up`) com PostgreSQL 16 e rodar `pytest` com `TEST_DATABASE_URL` apontando para PostgreSQL.
- [ ] Executar `npm run test:e2e` contra a stack completa.
- [ ] Na interface Web, cadastrar compra de **R$ 4.118,90** em **21x** com **1ª parcela R$ 196,30** e **demais R$ 196,13**; confirmar faturas geradas.
- [ ] Tentar cadastrar ou editar com total **R$ 4.119,00** e confirmar bloqueio até usar *"Ajustar total da compra para a soma"* com confirmação.
- [ ] Editar apenas descrição/categoria da compra personalizada e verificar que os valores das 21 parcelas permanecem inalterados.
- [ ] Pagar uma parcela/fatura e verificar na edição que a parcela paga exibe cadeado e bloqueio, enquanto parcelas futuras em aberto continuam editáveis.
- [ ] Testar com dispositivo Android pareado via LAN (`sync/push` e `sync/pull`).

---

## 18. Parecer Final sobre a Estabilidade da Implementação

**Classificação:** **APROVADO COM RESSALVAS**

- **Justificativa:** Após a correção do achado P1 (`AUD-001`) e dos achados P2/P3 (`AUD-002` a `AUD-006`), não restam problemas críticos, altos ou médios de integridade financeira, persistência, sincronização ou UI no código analisado. Todas as suítes executáveis no ambiente passaram integralmente (`63 passed` no backend, `22 passed` no frontend, `tsc --noEmit` e `vite build` com 0 erros). A classificação **APROVADO COM RESSALVAS** reflete estritamente o fato de que os 2 testes de integração contra PostgreSQL real e a suíte Playwright E2E dependem de serviços externos indisponíveis neste sandbox e devem ser executados no ambiente Docker completo antes do deploy/release.
