# Relatório Final — Correção Consolidada da Auditoria de Antecipação de Parcelas (Web)

**Data:** 2026-12-15  
**Escopo:** Correção integral dos achados `AUD-ANT-001`..`012`, `AUD-AND-008` (aplicável à Web) e `CROSS-001`..`006` em `app-financas-web`, com atualização dos contratos V1, especificação canônica para Android e ampliação de testes automatizados.

---

## 1. Resumo executivo

As vulnerabilidades financeiras, de idempotência, de relatórios contábeis, de validação de domínio e de compatibilidade de sincronização identificadas nas auditorias da funcionalidade de antecipação de parcelas (`AUD-ANT-001` a `AUD-ANT-012`, `AUD-AND-008` aplicável à Web e `CROSS-001` a `CROSS-006`) foram corrigidas no código do backend, frontend, migrations e contratos compartilhados.

Em destaque:
- **Idempotência ponta a ponta (`AUD-ANT-001`, `CROSS-001`, `CROSS-002`):** implementado `GET /api/v1/commands/{operationId}` no backend, parsing JSON seguro no cliente HTTP (`INVALID_RESPONSE`) e `useIdempotentCommandRegistry` (`FrozenCommandSubmission`) fora do ciclo de abertura/fechamento dos modais, congelando `operationId`, `id`, `targetInvoiceCandidateId`, `expectedRevisions` e payload completo até confirmação definitiva.
- **Relatórios financeiros canônicos (`AUD-ANT-002`, `CROSS-003`, `CROSS-004`):** descontos de antecipação e reduções de dívida foram separados estritamente de `refundsCents` em `LoanEngine`, `FinancialReportEngine`, `report_exporter` (XLSX), API `/reports/period`/`/dashboard`/`/calendar` e componentes UI (`DashboardPage`, `ReportsPage`, `Charts`). No modo `PURCHASES`, descontos de antecipação de cartão abatem o período de aquisição (`purchase.date`) respeitando `adj.date <= as_of_date`, sem gerar despesas negativas espúrias no mês da operação.
- **Integridade de domínio e reversão (`AUD-ANT-003`..`007`, `AUD-AND-008`, `CROSS-006`):** cartões arquivados bloqueiam antecipação e reversão; reversão de cartão executa simulação canônica via `CreditCardEngine._allocate_adjustments_to_invoice_installments`; faturas fechadas não instanciadas usam `effectiveClosingDate = existingTargetInvoice.closingDate ?? computedWindow.closingDate`; `loanPayment.delete` e `loan.anticipateInstallments` protegem pagamentos prévios e bloqueiam segunda antecipação ativa (`409 INSTALLMENT_ALREADY_ANTICIPATED`); `loan.settleEarly` grava `settlementGroupId` aditivo para bloquear reversão de antecipação anterior mesmo offline (`ANTICIPATION_REVERSAL_BLOCKED_SUBSEQUENT_ACTIVITY`); `loan.delete` avalia `LOAN_HAS_ACTIVE_ANTICIPATION` antes de `LOAN_HAS_PAYMENTS`.
- **Sincronização segura com clientes Android legados (`AUD-ANT-012`, `CROSS-005`):** `/devices/pair`, `/sync/bootstrap`, `/sync/push` e `/sync/pull` suportam `clientCapabilities` / `X-Client-Capabilities`; `/sync/status` anuncia `requiredCapabilities`; clientes legados sem as capabilities necessárias são bloqueados com `409 CLIENT_UPGRADE_REQUIRED` sem avançar `device.last_cursor`.

Todas as validações disponíveis no ambiente (Alembic, suíte completa do backend em SQLite + contenção multi-conexão, contratos/fixtures, `tsc --noEmit`, Vitest e build de produção Vite) passaram com código de saída `0`. A aprovação irrestrita para produção segue condicionada à execução real em PostgreSQL 16 (Docker daemon indisponível no sandbox), E2E Playwright contra a stack HTTPS isolada e implementação equivalente no `app-financas-android`.

---

## 2. Branch e commit de referência

- **Repositório:** `/home/jhonatan/Documents/Projects/MyFinanceApp_web`
- **Branch:** `main`
- **Commit base (checkpoint auditado):** `91f29eb62b22883fd1114ec55e69adf416ea438d`
- **Estado Git ao término:** alterações não commitadas e não enviadas (`git commit` e `git push` não executados); `INSTALLMENT_ANTICIPATION_WEB_AUDIT.md` preservado integralmente sem modificações; repositório `MyFinanceApp_Android` intacto.

---

## 3. Baseline inicial

Coletado antes da primeira modificação:
- **Working tree:** limpo (`git status --short` vazio).
- **`backend/.venv/bin/pytest -q backend/tests`:** `100 passed, 2 skipped` (`59 warnings`, `124,09s`). Os 2 skips correspondem aos testes exclusivos de PostgreSQL (`TEST_POSTGRES_URL` não definido / Docker daemon inacessível).
- **`npm --prefix frontend run typecheck`:** `0` erros TypeScript.
- **`npm --prefix frontend run test`:** `8` arquivos de teste, `27 passed` (`0 failed`, `0 skipped`).
- **Infraestrutura do ambiente:** binário `docker` presente, porém daemon Docker indisponível (`unix:///var/run/docker.sock: connect: no such file or directory`); `psql` e `pg_ctl` ausentes.

---

## 4. Arquivos criados e modificados

### Criados
- `backend/alembic/versions/20261215_0004_anticipation_audit_fixes.py`
- `contracts/INSTALLMENT_ANTICIPATION_CORRECTION_SPEC.md`
- `frontend/src/lib/idempotentCommand.ts`
- `frontend/src/features/cards/creditAnticipationEligibility.ts`
- `INSTALLMENT_ANTICIPATION_WEB_FIX_PROGRESS.md`
- `INSTALLMENT_ANTICIPATION_WEB_FIX_REPORT.md`

### Modificados
- **Backend — Domínio & Persistência:**
  - `backend/app/domain/finance/models.py`
  - `backend/app/domain/finance/loan_engine.py`
  - `backend/app/domain/finance/financial_report_engine.py`
  - `backend/app/domain/finance/report_exporter.py`
  - `backend/app/domain/finance/backup_codec.py`
  - `backend/app/infrastructure/db/models/finance.py`
  - `backend/app/infrastructure/db/models/auth.py`
- **Backend — Aplicação & API:**
  - `backend/app/application/command_handlers.py`
  - `backend/app/application/snapshot_mapper.py`
  - `backend/app/application/device_service.py`
  - `backend/app/application/sync_service.py`
  - `backend/app/api/schemas.py`
  - `backend/app/api/routes/finance.py`
  - `backend/app/api/routes/devices.py`
  - `backend/app/api/routes/sync.py`
- **Frontend:**
  - `frontend/src/api/client.ts`
  - `frontend/src/api/financeApi.ts`
  - `frontend/src/lib/money.ts`
  - `frontend/src/components/Charts.tsx`
  - `frontend/src/features/dashboard/DashboardPage.tsx`
  - `frontend/src/features/reports/ReportsPage.tsx`
  - `frontend/src/features/cards/CreditAnticipationModal.tsx`
  - `frontend/src/features/cards/CreditCardsPage.tsx`
  - `frontend/src/features/loans/LoanAnticipationModal.tsx`
  - `frontend/src/features/loans/LoansPage.tsx`
- **Contratos & Documentação:**
  - `contracts/command-catalog-v1.json`
  - `contracts/command-catalog-v1.md`
  - `contracts/openapi-v1.yaml`
  - `contracts/CONTRACT_FREEZE_V1.md`
  - `contracts/fixtures/installment_anticipation_v1.json`
  - `INSTALLMENT_ANTICIPATION_IMPLEMENTATION_REPORT.md`
- **Testes:**
  - `backend/tests/test_contracts_and_fixtures.py`
  - `backend/tests/test_installment_anticipation.py`
  - `frontend/src/test/money.test.ts`
  - `frontend/src/test/InstallmentAnticipation.test.tsx`

---

## 5. Decisões arquiteturais

1. **Canal idempotente fora dos modais (`useIdempotentCommandRegistry`):** em vez de armazenar `operationId` em estado local destruído no `unmount`/fechamento ou de regenerar UUIDs (`id`, `targetInvoiceCandidateId`) dentro do handler `onSubmit`, o registro por `scopeKey` (`cc-anticipate:<purchaseId>`, `cc-reverse:<purchaseId>:<antId>`, `loan-anticipate:<loanId>`, `loan-reverse:<loanId>:<antId>`) reside na página pai (`CreditCardsPage`/`LoansPage`) com metadados mínimos não sensíveis em `sessionStorage` para reconciliação após recarregamento via `GET /api/v1/commands/{operationId}`.
2. **Separação explícita de reduções contábeis:** `PeriodFinancialReport`, `CategoryBreakdownItem`, `LoanInstallmentSummary` e `report_exporter` passaram a distinguir `refund_cents` (`CreditAdjustmentKind.REFUND`), `anticipation_discount_cents` (`CreditAdjustmentKind.ANTICIPATION_DISCOUNT` e `LoanAdjustment` com `anticipation_id`) e `other_debt_reduction_cents` (`LoanAdjustment` sem `anticipation_id`, como `loan.settleEarly`).
3. **Simulação canônica em vez de heurística paralela na reversão de cartão:** `evaluate_credit_anticipation_reversal_block` constrói o estado simulado pós-reversão na fatura de destino e invoca diretamente `CreditCardEngine._allocate_adjustments_to_invoice_installments`, evitando divergência algorítmica com o motor principal.
4. **Identificação causal estrutural de `loan.settleEarly` (`settlementGroupId`):** evitou-se qualquer inferência frágil por texto de motivo/descrição ou saldo zero. A coluna opcional `settlement_group_id` em `loan_payments` e `loan_adjustments` (propagada em `SyncCommit` e backup v1) funciona online e offline; registros legados sem `settlement_group_id` continuam tratados de forma conservadora quando `LoanAdjustment` sem `anticipation_id` é posterior à antecipação.
5. **Compatibilidade por capability explícita sem quebrar `protocolVersion = 1`:** `Device.capabilities_json` persiste as capabilities declaradas em `/devices/pair`, `/sync/bootstrap`, `/sync/push` ou `X-Client-Capabilities`; quando o dataset ou a página de `pull` contém entidades de antecipação ou `settlementGroupId`, clientes antigos sem a capability recebem `409 CLIENT_UPGRADE_REQUIRED` antes de qualquer avanço de cursor.

---

## 6. Correções de todos os achados `AUD-ANT-001` a `AUD-ANT-012`

- **`AUD-ANT-001` (P1 — Idempotência e tratamento de erros na UI):** Implementado `GET /api/v1/commands/{operationId}` no backend (`routes/finance.py`), JSON parse seguro com `INVALID_RESPONSE` (`client.ts`) e `useIdempotentCommandRegistry` (`idempotentCommand.ts`) integrado a `CreditCardsPage`, `CreditAnticipationModal`, `LoansPage` e `LoanAnticipationModal`. Erros `422`, `409 REVISION_CONFLICT` e `unknown_outcome` (`0`/`5xx`/rede/`INVALID_RESPONSE`/`401`) são renderizados dentro dos modais/caixas inline com trava de campos/botões e botão de verificação/reenvio idêntico.
- **`AUD-ANT-002` (P1 — Separação de descontos vs. estornos e modo `PURCHASES`):** `FinancialReportEngine`, `LoanEngine`, `report_exporter`, `routes/finance.py`, `DashboardPage`, `ReportsPage` e `Charts` separam `refundsCents`, `anticipationDiscountsCents` e `otherDebtReductionsCents`. Em `PURCHASES`, descontos de cartão reduzem `purchase.date` respeitando `adj.date <= as_of_date`.
- **`AUD-ANT-003` (P2 — Cartão arquivado):** `creditPurchase.anticipateInstallments` bloqueia com `422 CARD_ARCHIVED`, reversão bloqueia com `409 ANTICIPATION_REVERSAL_BLOCKED_CARD_ARCHIVED`, e frontend oculta botão de antecipar/reverter em cartão arquivado preservando leitura do histórico.
- **`AUD-ANT-004` (P2 — Exclusão de pagamento prévio e dupla antecipação no empréstimo):** `loanPayment.delete` bloqueia pagamento pertencente a parcela com antecipação ativa (`409 INSTALLMENT_BELONGS_TO_ANTICIPATION`) e pagamento agrupado (`409 PAYMENT_BELONGS_TO_ANTICIPATION`); `loan.anticipateInstallments` checa vínculo ativo antes de saldo zerado (`409 INSTALLMENT_ALREADY_ANTICIPATED`), mantendo permissível nova antecipação após reversão. `LoansPage` oculta `Estornar pag.` quando `inst.isAnticipated`.
- **`AUD-ANT-005` (P2 — Reversão de cartão com estorno externo):** `evaluate_credit_anticipation_reversal_block` executa simulação canônica via `_allocate_adjustments_to_invoice_installments`, bloqueando com `ANTICIPATION_REVERSAL_BLOCKED_SUBSEQUENT_ADJUSTMENTS` quando parcelas remanescentes (ex.: historicamente quitadas) não absorvem estorno não direcionado posterior.
- **`AUD-ANT-006` (P2 — Fatura fechada em ciclo não criado):** backend e `creditAnticipationEligibility.ts` + `computeCycleWindowIso` calculam `effectiveClosingDate = existingTargetInvoice.closingDate ?? computedWindow.closingDate`, garantindo paridade entre elegibilidade, prévia, confirmação na UI e validação no backend.
- **`AUD-ANT-007` (P2 — Reversão de empréstimo após `loan.settleEarly` posterior):** implementado `settlementGroupId` em `loan.settleEarly`, DB, ORM, migration, sync e backup, e validação causal em `evaluate_loan_anticipation_reversal_block` retornando `ANTICIPATION_REVERSAL_BLOCKED_SUBSEQUENT_ACTIVITY`, sem bloquear reversões após pagamentos normais independentes.
- **`AUD-ANT-008` (P2 — Divergência documental em `INSTALLMENT_ANTICIPATION_IMPLEMENTATION_REPORT.md`):** relatório atualizado para `1 <= actualPayCents <= nominalTotalCents`, chaveamento global por `operationId`, códigos reais de erro e estratégia real de bloqueio legado `409 CLIENT_UPGRADE_REQUIRED`.
- **`AUD-ANT-009` (P3 — `hideValues` e previsão de término `"Quitada"`):** corrigido `formatCentsBrl("0", hideValues)` na opção de nova fatura e cálculo pós-antecipação de `endCycleAfter` para exibir `"Quitada"` em desconto 100%.
- **`AUD-ANT-010` (P3 — Elegibilidade do botão "Antecipar parcelas"):** extraída regra única em `creditAnticipationEligibility.ts` (`canPurchaseAnticipate`), considerando cartão ativo, faturas de destino disponíveis após data da compra e preservação de acesso quando houver `unknown_outcome` pendente.
- **`AUD-ANT-011` (P3 — Cobertura automatizada ampliada):** adicionados 7 testes abrangentes no backend, asserções estendidas de contrato/fixture e testes UI/unitários cobrindo compra customizada 21x R\$ 4.118,90, todos os casos de erro/reversão/relatório, idempotência 422/409/500/404 e compatibilidade sync.
- **`AUD-ANT-012` (P3 — Compatibilidade Android legado & backup):** implementada persistência de `capabilities_json` por dispositivo e bloqueio `409 CLIENT_UPGRADE_REQUIRED` com preservação de cursor em `/sync/pull`, `/sync/bootstrap` e `/sync/push`, além de preservação de `settlementGroupId` em backup V1.

---

## 7. Correção do achado `AUD-AND-008` aplicável à Web

- **`loan.delete` (`backend/app/application/command_handlers.py`):** a checagem de antecipações ativas (`LOAN_HAS_ACTIVE_ANTICIPATION`) foi movida para antes da checagem de pagamentos individuais (`LOAN_HAS_PAYMENTS`), evitando orientar o usuário a excluir pagamentos que estão protegidos por `PAYMENT_BELONGS_TO_ANTICIPATION` / `INSTALLMENT_BELONGS_TO_ANTICIPATION`. Coberto pelo teste `test_aud_ant_004_loan_locks_aud_ant_007_settle_early_and_aud_and_008_delete_order`.

---

## 8. Tratamento dos itens `CROSS-001` a `CROSS-006`

- **`CROSS-001` (Consistência do envelope idempotente):** solicitação completa (`operationId`, `id`, `targetInvoiceCandidateId`, `expectedRevisions`, `payload`) congelada em memória na página durante falha/incerteza e reenviada bit a bit em `404` de `GET /commands/{operationId}` (ou reconciliada sem duplicação caso o servidor já tenha aplicado). Validado em `InstallmentAnticipation.test.tsx`.
- **`CROSS-002` (Classificação de erros HTTP/rede/gateway):** `classifySubmissionError` trata `REVISION_CONFLICT` (`409` -> atualização + reconfirmação), rejeições negociais (`400/403/404/422` e `409` semânticos -> feedback no modal + novo `operationId`), `401` e `0/408/429/5xx/INVALID_RESPONSE` (`unknown_outcome` -> trava formulário e preserva envelope).
- **`CROSS-003` (Semântica canônica `PURCHASES` + `as_of_date`):** desconto de antecipação no cartão reduz exclusivamente a competência de `purchase.date` quando `adj.date <= as_of_date`, validado no cenário Nov R\$ 600 / Dez R\$ 20 (relatório e calendário).
- **`CROSS-004` (Separação `BUDGET`/`CASH` e reconciliação em centavos):** `BUDGET` separa estorno real, desconto de antecipação e `settleEarly`/outros ajustes; `CASH` não deduz novamente descontos já descontados do caixa; totais reconciliam com `expenseBreakdown`.
- **`CROSS-005` (Gating bidirecional com Android antigo):** Web atualizada não entrega entidades/campos de antecipação nem avança cursor de clientes antigos sem capabilities (`409 CLIENT_UPGRADE_REQUIRED`), enquanto clientes com `clientCapabilities` atualizados sincronizam normalmente.
- **`CROSS-006` (Causalidade offline-ready de quitação integral):** `settlementGroupId` persistido em `loan_payments` e `loan_adjustments` e serializado em Sync (`SyncCommit` + `bootstrap`) e backup V1, com regra explícita documentada para registros legados.

---

## 9. Matriz de rastreabilidade entre achados e correções

| Achado | Severidade | Classificação oficial | Evidência principal |
|---|---|---|---|
| `AUD-ANT-001` | P1 | **Corrigido, mas não integralmente validado** *(validado em backend + Vitest/jsdom; pendente Playwright E2E com Nginx/Caddy)* | `idempotentCommand.ts`, `GET /commands/{opId}`, `InstallmentAnticipation.test.tsx` |
| `AUD-ANT-002` | P1 | **Corrigido e validado** | `financial_report_engine.py`, `loan_engine.py`, `report_exporter.py`, `Charts.tsx`, `test_canonical_financial_reports...` |
| `AUD-ANT-003` | P2 | **Corrigido e validado** | `command_handlers.py`, `creditAnticipationEligibility.ts`, `test_aud_ant_003...`, `InstallmentAnticipation.test.tsx` |
| `AUD-ANT-004` | P2 | **Corrigido, mas não integralmente validado** *(validado em SQLite multi-thread; pendente concorrência PostgreSQL 16)* | `command_handlers.py`, `LoansPage.tsx`, `test_aud_ant_004...`, `test_migration_0003_to_0004...` |
| `AUD-ANT-005` | P2 | **Corrigido e validado** | `evaluate_credit_anticipation_reversal_block`, `test_aud_ant_005...` |
| `AUD-ANT-006` | P2 | **Corrigido e validado** | `command_handlers.py`, `money.ts` (`computeCycleWindowIso`), `creditAnticipationEligibility.ts`, `money.test.ts`, `test_aud_ant_003...` |
| `AUD-ANT-007` | P2 | **Corrigido e validado** | `settlementGroupId` + `evaluate_loan_anticipation_reversal_block`, `test_aud_ant_004...` |
| `AUD-ANT-008` | P2 | **Corrigido e validado** | `INSTALLMENT_ANTICIPATION_IMPLEMENTATION_REPORT.md` + `test_contracts_and_fixtures.py` |
| `AUD-ANT-009` | P3 | **Corrigido e validado** | `CreditAnticipationModal.tsx`, `InstallmentAnticipation.test.tsx` |
| `AUD-ANT-010` | P3 | **Corrigido e validado** | `creditAnticipationEligibility.ts`, `CreditCardsPage.tsx`, `InstallmentAnticipation.test.tsx` |
| `AUD-ANT-011` | P3 | **Corrigido e validado** | `test_installment_anticipation.py`, `test_contracts_and_fixtures.py`, `InstallmentAnticipation.test.tsx`, `money.test.ts` |
| `AUD-ANT-012` | P3 | **Corrigido, mas não integralmente validado** *(servidor Web validado com simulação de cliente legado/atualizado; falta teste integrado real com APK Android)* | `sync_service.py`, `device_service.py`, `20261215_0004`, `test_get_command_operation_endpoint_and_sync_legacy_client_gating...` |
| `AUD-AND-008` | P2 | **Corrigido e validado** | `command_handlers.py` (`loan.delete`), `test_aud_ant_004...` |
| `CROSS-001` | P1 | **Corrigido, mas não integralmente validado** *(validado na Web; pendente implementação Android)* | `idempotentCommand.ts`, `InstallmentAnticipation.test.tsx` |
| `CROSS-002` | P1 | **Corrigido, mas não integralmente validado** *(validado na Web; pendente implementação Android)* | `client.ts`, `idempotentCommand.ts`, `InstallmentAnticipation.test.tsx` |
| `CROSS-003` | P1 | **Corrigido e validado (Web; spec pronta p/ Android)** | `financial_report_engine.py`, `routes/finance.py`, `test_canonical_financial_reports...` |
| `CROSS-004` | P1 | **Corrigido e validado (Web; spec pronta p/ Android)** | `financial_report_engine.py`, `loan_engine.py`, `DashboardPage.tsx`, `ReportsPage.tsx`, `Charts.tsx` |
| `CROSS-005` | P2 | **Corrigido, mas não integralmente validado** *(gating no servidor validado; pendente cliente Android real)* | `sync_service.py`, `routes/sync.py`, `routes/devices.py`, `test_get_command_operation_endpoint_and_sync_legacy_client_gating...` |
| `CROSS-006` | P2 | **Corrigido, mas não integralmente validado** *(persistido e testado na Web/backup/sync; pendente consumo offline Android)* | `settlementGroupId` em models/ORM/migration/backup/sync, `contracts/INSTALLMENT_ANTICIPATION_CORRECTION_SPEC.md` |

---

## 10. Evidências de resolução

- Backend integral aprovado (`107 passed, 2 skipped`, sendo `19/19` em `test_contracts_and_fixtures.py` + `test_installment_anticipation.py`).
- Migration `20261211_0003 -> 20261215_0004` executada com registros prévios preservados e `alembic.autogenerate.compare_metadata` sem divergências contra ORM.
- Frontend `tsc --noEmit` aprovado (`0` erros), Vitest aprovado (`8 files / 33 passed`) e Vite build de produção aprovado (`dist/assets/index-mfYBf3Au.js 577.59 kB`, `✓ built in 6.47s`).

---

## 11. Regras financeiras canônicas

Documentadas integralmente em `contracts/INSTALLMENT_ANTICIPATION_CORRECTION_SPEC.md`:
- `PURCHASES`: compra pelo valor bruto em `purchase.date`; `ANTICIPATION_DISCOUNT` abate `purchase.date` quando `adj.date <= as_of_date`; `REFUND` segue `adj.date`; sem truncamento a zero de estornos reais.
- `BUDGET`: `ANTICIPATION_DISCOUNT` do cartão incide no vencimento da fatura de destino; empréstimo separa `LoanAdjustment(anticipation_id != null)` em `anticipationDiscountsCents` e `LoanAdjustment(anticipation_id == null)` em `otherDebtReductionsCents` sobre `installment.dueDate`.
- `CASH`: exclusivamente caixa efetivo (`actualPayCents` em empréstimo e `invoice.pay` em cartão); `anticipationDiscountsCents = "0"` e `otherDebtReductionsCents = "0"` para evitar dupla dedução.
- `loan.anticipateInstallments`: `1 <= actualPayCents <= nominalTotalCents`.

---

## 12. Alterações de persistência

Migration aditiva e reversível `backend/alembic/versions/20261215_0004_anticipation_audit_fixes.py` (`down_revision = "20261211_0003"`, `alembic heads` = `20261215_0004`):
- `loan_payments.settlement_group_id`: `VARCHAR(36)`, nullable, com índice `ix_loan_payments_settlement_group_id`.
- `loan_adjustments.settlement_group_id`: `VARCHAR(36)`, nullable, com índice `ix_loan_adjustments_settlement_group_id`.
- `devices.capabilities_json`: `JSON`, nullable.
Nenhum dado preexistente é descartado ou sobrescrito; `downgrade()` remove apenas as colunas e índices adicionados.

---

## 13. Contratos atualizados

- `contracts/command-catalog-v1.json`: adicionado `settlementGroupId` opcional em `loan.settleEarly` e `credit_card:cardId` recomendado em `creditPurchase.reverseAnticipation`.
- `contracts/command-catalog-v1.md`: atualizada Seção 3.4 com `CLIENT_UPGRADE_REQUIRED`, `settlementGroupId`, `GET /api/v1/commands/{operationId}` e tabela completa de erros.
- `contracts/openapi-v1.yaml`: adicionados `clientCapabilities`, `requiredCapabilities`, `X-Client-Capabilities`, `GET /commands/{operationId}`, listas de antecipação opcionais em `SyncSnapshotPayload` e semântica canônica de `/reports/period`.
- `contracts/CONTRACT_FREEZE_V1.md`: adicionado item 9 com o endurecimento pós-auditoria de 2026-12-15.
- `contracts/INSTALLMENT_ANTICIPATION_CORRECTION_SPEC.md`: criado documento normativo completo para paridade Android.

---

## 14. Fixtures compartilhadas

`contracts/fixtures/installment_anticipation_v1.json` expandido preservando os casos anteriores e incluindo:
- `customInstallmentPurchase21xExample`: R\$ 4.118,90 (`1x 19630 + 20x 19613`), antecipação `#19-#21` com R\$ 10,00 desconto (`333/333/334`).
- `financialReportCanonicalCases`: cenários cross-month `PURCHASES` (Nov/Dez + `as_of_date`), `BUDGET`, e empréstimo `CASH` vs `BUDGET`.
- `reversalAndValidationCases`: mapeamento canônico de erros `AUD-ANT-003`..`007` e `AUD-AND-008`.
- `syncCapabilityCompatibilityMatrix`: matriz cliente legado (`409 CLIENT_UPGRADE_REQUIRED`, cursor preservado) vs cliente atualizado (`200`).

---

## 15. Compatibilidade de versões

- Mantidos `protocolVersion = 1`, `schemaVersion = 1`, `commandVersion = 1` e `/api/v1/health`.
- Clientes antigos sem antecipações continuam sincronizando datasets sem antecipações normalmente (`requiredCapabilities == []`).
- Assim que existir antecipação de cartão/empréstimo ou `settlementGroupId`, clientes antigos sem a capability declarada são bloqueados explicitamente com `409 CLIENT_UPGRADE_REQUIRED` sem avanço de cursor em `/sync/pull`, `/sync/bootstrap` e `/sync/push`.
- Backup V1 continua importando backups legados sem `settlementGroupId` nem listas de antecipação (defaults seguros `null` / `[]`) e exporta/restaura integralmente `settlementGroupId`.

---

## 16. Testes adicionados

### Backend (`backend/tests/`)
- `test_contracts_and_fixtures.py`: validação dos novos campos/rotas OpenAPI, `settlementGroupId`, existência de `INSTALLMENT_ANTICIPATION_CORRECTION_SPEC.md`, distribuição R\$ 4.118,90 21x e presença das novas seções de fixtures.
- `test_installment_anticipation.py`:
  1. `test_custom_21x_4118_90_anticipate_pay_sync_and_reverse`
  2. `test_canonical_financial_reports_three_modes_reconciliation_calendar_and_xlsx`
  3. `test_aud_ant_003_archived_card_and_aud_ant_006_uncreated_closed_invoice`
  4. `test_aud_ant_005_card_reversal_external_undirected_refund_simulation`
  5. `test_aud_ant_004_loan_locks_aud_ant_007_settle_early_and_aud_and_008_delete_order`
  6. `test_get_command_operation_endpoint_and_sync_legacy_client_gating_and_backup_settlement_group`
  7. `test_migration_0003_to_0004_preserves_records_and_sqlite_thread_contention`

### Frontend (`frontend/src/test/`)
- `money.test.ts`: teste de `computeCycleWindowIso` (ano bissexto/não-bissexto, dia 31, `dueDay <= closingDay`, virada de ano).
- `InstallmentAnticipation.test.tsx`:
  1. Rejeição 422 no modal + correção + novo `operationId`.
  2. Preservação do envelope em HTTP 500 + fechamento/reabertura + reconciliação via `GET /commands/{opId}` (404) mantendo `operationId`, `id`, `targetInvoiceCandidateId` e `expectedRevisions`.
  3. Recuperação de resposta perdida (network error em `POST`, `GET` retorna `applied` sem reenvio duplicado).
  4. Conflito `409 REVISION_CONFLICT` recarregando revisões para nova confirmação.
  5. Cartão arquivado (oculta botão de antecipar, mantém histórico), empréstimo com pagamento prévio em parcela antecipada (oculta `Estornar pag.`), Dashboard/Reports com `Estornos` separado de `Desc. antecipação` e `Reduções dívida`, e previsão `"Quitada"` em desconto 100%.

---

## 17. Comandos executados

| Comando | Código de saída | Observação |
|---|---|---|
| `cd backend && .venv/bin/alembic heads` | `0` | Head único `20261215_0004 (head)` |
| `backend/.venv/bin/pytest -v backend/tests` | `0` | Suíte completa do backend pós-correções |
| `npm --prefix frontend run typecheck` | `0` | `tsc --noEmit` |
| `npm --prefix frontend run test` | `0` | Suíte completa Vitest (`vitest run`) |
| `npm --prefix frontend run build` | `0` | `tsc --noEmit && vite build` |
| `which docker psql pg_ctl ruff mypy eslint playwright npx` / `docker info` | `0` (probe) | `docker` sem daemon; `psql`/`pg_ctl`/`ruff`/`mypy`/`eslint` ausentes |

---

## 18. Resultados reais dos testes

- **Backend (`backend/.venv/bin/pytest -v backend/tests`):** **`107 passed, 2 skipped, 68 warnings in 134.10s (0:02:14)`** (`109` coletados; os 2 skips referem-se aos testes PostgreSQL em `test_sync_journal_and_business_api.py`).
- **Contratos & Antecipação (`test_contracts_and_fixtures.py` + `test_installment_anticipation.py`):** **`19 passed`** (incluídos nos 107 acima).
- **Frontend TypeScript (`npm --prefix frontend run typecheck`):** **`0` erros**.
- **Frontend Vitest (`npm --prefix frontend run test`):** **`8` arquivos, `33 passed` (`0 failed`, `0 skipped`)**, sendo:
  - `src/test/InstallmentAnticipation.test.tsx`: `8 passed`
  - `src/test/CreditCardsPage.test.tsx`: `5 passed`
  - `src/test/FinancialScreens.test.tsx`: `4 passed`
  - `src/test/RecurringPage.test.tsx`: `3 passed`
  - `src/test/money.test.ts`: `7 passed`
  - `src/test/apiClient.test.ts`: `3 passed`
  - `src/test/LoginPage.test.tsx`: `2 passed`
  - `src/test/DevicesPage.test.tsx`: `1 passed`
- **Build de produção (`npm --prefix frontend run build`):** `1663 modules transformed`, saída `dist/index.html` (`0.51 kB`), `dist/assets/index-C8QnL5N1.css` (`32.79 kB`), `dist/assets/index-mfYBf3Au.js` (`577.59 kB`), `built in 6.47s`.

---

## 19. Validação PostgreSQL

**Não executada neste sandbox.** Embora o binário `/usr/bin/docker` (`29.10.0`) exista, o daemon Docker está indisponível (`dial unix /var/run/docker.sock: connect: no such file or directory`), e não há `psql`/`pg_ctl` instalados localmente nem `TEST_POSTGRES_URL` configurado. Consequentemente, os 2 testes de `test_sync_journal_and_business_api.py` marcados para PostgreSQL real foram pulados pelo `pytest`, e `alembic check` + concorrência real com `SELECT FOR UPDATE` no PostgreSQL 16 não puderam ser executados aqui. Em contrapartida, a migration `0003 -> 0004`, o `compare_metadata` ORM/Alembic e um teste de contenção concorrente com múltiplas conexões/threads foram executados e aprovados em SQLite temporário (`test_migration_0003_to_0004_preserves_records_and_sqlite_thread_contention`).

---

## 20. Validação E2E

**Não executada neste sandbox.** O teste Playwright existente (`frontend/e2e/financas-p0.spec.ts`) exige a stack completa isolada em `https://127.0.0.1:18443` (Caddy HTTPS + API + PostgreSQL 16), indisponível sem o daemon Docker. Todos os fluxos principais de interface (antecipação de cartão com desconto, erro 422 e retentativa, falha 500 + fechamento + reconciliação via `GET /commands/{opId}` 404, recuperação lost-ACK, conflito 409, histórico, reversão, cartão arquivado, desconto 100% `"Quitada"` e relatórios separados) foram validados em testes automatizados Vitest + React Testing Library contra mocks HTTP fiéis.

---

## 21. Riscos residuais

1. Concorrência sob isolamento de transação `READ COMMITTED` + `SELECT FOR UPDATE` em PostgreSQL 16 ainda não verificada em instância PG 16 real.
2. Paridade de código no `app-financas-android` (que estava fora do escopo de edição desta tarefa) ainda precisa implementar o espelho de `contracts/INSTALLMENT_ANTICIPATION_CORRECTION_SPEC.md`.
3. Dispositivos Android em campo com build anterior ao envio de `clientCapabilities` serão bloqueados intencionalmente (`409 CLIENT_UPGRADE_REQUIRED`) assim que a Web criar antecipações até serem atualizados.

---

## 22. Limitações

- Sem daemon Docker / PostgreSQL 16 no ambiente de execução atual.
- Sem linters `ruff`/`mypy`/`eslint` configurados no repositório.
- Sem execução de `git commit`/`git push` por restrição explícita da solicitação.
- Repositório Android mantido estritamente inalterado.

---

## 23. Instruções específicas para correção Android

A referência normativa completa encontra-se em `contracts/INSTALLMENT_ANTICIPATION_CORRECTION_SPEC.md` e nas fixtures `contracts/fixtures/installment_anticipation_v1.json`. Passos obrigatórios no `app-financas-android`:
1. **Sync & Capabilities:** enviar `clientCapabilities` atualizado (`["credit_purchase.custom_installments.v1", "credit_purchase.installment_anticipation.v1", "loan.partial_anticipation.v1", "recurring.calendar_policy.v1"]`) em `/devices/pair`, `/sync/bootstrap`, `/sync/push` e cabeçalho `X-Client-Capabilities` em `/sync/status` e `/sync/pull`. Tratar `409 CLIENT_UPGRADE_REQUIRED` exibindo prompt claro de atualização sem perder fila local.
2. **Persistência Room & Backup V1:** adicionar coluna nullable `settlementGroupId` em `loan_payments` e `loan_adjustments` via migration Room aditiva, serializá-la em `SyncCommit` e backup V1, e nunca ignorar silenciosamente arrays de antecipação desconhecidos ao restaurar backups em versões sem suporte.
3. **`settlementGroupId` e proteção de exclusão/reversão:** preencher `settlementGroupId` compartilhado em `settleLoanEarlyWithDiscount`; validar `ANTICIPATION_REVERSAL_BLOCKED_SUBSEQUENT_ACTIVITY` offline via `settlementGroupId` + fallback conservador legado; checar `INSTALLMENT_BELONGS_TO_ANTICIPATION` em `deleteLoanPayment` para pagamentos prévios da mesma parcela e `409 INSTALLMENT_ALREADY_ANTICIPATED` em nova antecipação; avaliar `LOAN_HAS_ACTIVE_ANTICIPATION` antes de `LOAN_HAS_PAYMENTS` em `deleteLoan`.
4. **Relatórios nos 3 modos:** atualizar motor local Android conforme fórmulas exatas de `PURCHASES` (`purchase.date` + `adj.date <= asOfDate`), `BUDGET` (fatura de destino/parcela) e `CASH` (zero dupla dedução), separando `refundsCents`, `anticipationDiscountsCents` e `otherDebtReductionsCents`.
5. **Regras de domínio cartão & UI:** implementar bloqueios `CARD_ARCHIVED` / `ANTICIPATION_REVERSAL_BLOCKED_CARD_ARCHIVED`, simulação canônica na reversão com estorno externo (`ANTICIPATION_REVERSAL_BLOCKED_SUBSEQUENT_ADJUSTMENTS`), `effectiveClosingDate` para ciclos ainda não criados, envelope idempotente congelado com reconciliação via `GET /api/v1/sync/operations/{operationId}`, mascaramento de valores zerados e previsão `"Quitada"` em desconto 100%.

---

## 24. Parecer técnico final

**Classificação:** **APROVADO COM RESSALVAS**

- **Estado funcional na Web:** todos os achados P1 (`AUD-ANT-001`, `AUD-ANT-002`, `CROSS-001`..`004`), P2 (`AUD-ANT-003`..`008`, `AUD-AND-008`, `CROSS-005`, `CROSS-006`) e P3 (`AUD-ANT-009`..`012`) aplicáveis à Web foram corrigidos e validados contra a suíte completa backend SQLite (`107 passed, 2 skipped`), contratos/fixtures (`5/5`), frontend TypeScript (`0` erros), Vitest (`33/33`) e build Vite (`✓ built in 6.47s`), sem regressões nas funcionalidades existentes.
- **Condições para liberação em produção:** antes de disponibilizar em ambiente produtivo com aplicativo Android, executar obrigatoriamente em ambiente alvo: (1) validação das migrations e testes com `TEST_POSTGRES_URL` em **PostgreSQL 16** real; (2) execução dos testes Playwright E2E contra stack isolada; e (3) atualização correspondente no `app-financas-android` seguindo `contracts/INSTALLMENT_ANTICIPATION_CORRECTION_SPEC.md`.
