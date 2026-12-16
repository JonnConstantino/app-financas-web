# Progresso — Correção Consolidada da Auditoria de Antecipação de Parcelas (Web)

**Última atualização:** 2026-12-15 (CONCLUÍDO)  
**Branch / Commit de referência:** `main` @ `91f29eb62b22883fd1114ec55e69adf416ea438d`  
**Working tree inicial:** limpo (0 modificações locais pré-existentes).  
**Status atual:** Concluído na Web. Etapas 1 a 7 finalizadas: `alembic heads` = `20261215_0004 (head)`, `pytest -v backend/tests` = `107 passed, 2 skipped` (PG 16 indisponível no sandbox), `tsc --noEmit` = `0` erros, `vitest run` = `8 files / 33 passed`, `vite build` = `dist/ built in 6.47s`, relatório `INSTALLMENT_ANTICIPATION_WEB_FIX_REPORT.md` gerado.

---

## Baseline Inicial Observada

- **Git:** `main` @ `91f29eb62b22883fd1114ec55e69adf416ea438d` (`feat: implement installment anticipation with initial audit report`), working tree limpo.
- **Frontend (`tsc --noEmit` + `vitest run`):** `0` erros TypeScript; `8` arquivos de teste, `27 passed` (`0 failed`, `0 skipped`).
- **Backend (`backend/.venv/bin/pytest -q backend/tests`):** **`100 passed, 2 skipped`** (59 warnings, 124,09s; 2 testes PostgreSQL 16 pulados por ausência de `TEST_POSTGRES_URL` / Docker daemon).
- **Docker / PostgreSQL 16 no ambiente:** `docker` instalado, porém `/var/run/docker.sock` indisponível (`connect: no such file or directory`), `psql`/`pg_ctl` não instalados neste sandbox.

---

## Rastreabilidade de Achados

| ID | Severidade | Escopo | Status | Observação |
|---|---|---|---|---|
| `AUD-ANT-001` | P1 | Frontend + `GET /api/v1/commands/{operationId}` | Corrigido, mas não integralmente validado | `idempotentCommand.ts` + `GET /commands/{opId}` + erro/recuperação nos modais (`vitest` ok; Playwright pendente) |
| `CROSS-001` | P1 | Idempotência completa (`operationId` + `targetInvoiceCandidateId` + `expectedRevisions`) | Corrigido, mas não integralmente validado | Validado na Web (`FrozenCommandSubmission` + `vitest`); implementação Android pendente |
| `CROSS-002` | P1 | Tratamento de erros / 409 / 422 / 5xx / rede / resposta inválida | Corrigido, mas não integralmente validado | Validado na Web (`classifySubmissionError` + `vitest`); implementação Android pendente |
| `AUD-ANT-002` | P1 | Relatórios: separação de desconto vs estorno e modo `PURCHASES` | Corrigido e validado | `107 passed` backend + `DashboardPage`/`ReportsPage`/`Charts` + `vitest` |
| `CROSS-003` | P1 | Semântica canônica `PURCHASES` (período da compra + `as_of_date`) | Corrigido e validado (Web) | `test_canonical_financial_reports...` + fixtures + `INSTALLMENT_ANTICIPATION_CORRECTION_SPEC.md` |
| `CROSS-004` | P1 | Semântica canônica `BUDGET` e `CASH` + campos separados + reconciliação | Corrigido e validado (Web) | Backend + `_serialize_report` + UI + fixtures |
| `AUD-ANT-003` | P2 | Cartão arquivado bloqueado em antecipação e reversão | Corrigido e validado | `CARD_ARCHIVED` (`422`), `ANTICIPATION_REVERSAL_BLOCKED_CARD_ARCHIVED` (`409`), UI |
| `AUD-ANT-004` | P2 | Empréstimo: exclusão pagamento prévio e dupla antecipação ativa | Corrigido, mas não integralmente validado | SQLite multi-thread validado; PG 16 pendente |
| `AUD-ANT-005` | P2 | Reversão cartão com estorno externo via simulação canônica | Corrigido e validado | `test_aud_ant_005_card_reversal_external_undirected_refund_simulation` |
| `AUD-ANT-006` | P2 | `effectiveClosingDate = existingTargetInvoice.closingDate ?? computedWindow.closingDate` | Corrigido e validado | Backend + `computeCycleWindowIso` + `creditAnticipationEligibility.ts` + testes |
| `AUD-ANT-007` | P2 | Empréstimo: bloqueio de reversão após `loan.settleEarly` posterior | Corrigido e validado | `settlementGroupId` em DB/ORM/migration/backup/sync + teste integral |
| `CROSS-006` | P2 | Identificação causal offline-ready de quitação integral (`settlementGroupId`) | Corrigido, mas não integralmente validado | Web/sync/backup validados; consumo Android pendente |
| `AUD-AND-008` | P2 | Ordem de validação `loan.delete` (`LOAN_HAS_ACTIVE_ANTICIPATION` antes de `LOAN_HAS_PAYMENTS`) | Corrigido e validado | `test_aud_ant_004_loan_locks_aud_ant_007_settle_early_and_aud_and_008_delete_order` |
| `AUD-ANT-008` | P2 | Alinhamento documental `INSTALLMENT_ANTICIPATION_IMPLEMENTATION_REPORT.md` | Corrigido e validado | `1 <= actualPayCents <= nominalTotalCents`, códigos reais, `operationId` global |
| `AUD-ANT-009` | P3 | `hideValues` na string nova fatura e término em desconto 100% ("Quitada") | Corrigido e validado | `CreditAnticipationModal.tsx` + `InstallmentAnticipation.test.tsx` |
| `AUD-ANT-010` | P3 | Elegibilidade compartilhada do botão "Antecipar parcelas" | Corrigido e validado | `creditAnticipationEligibility.ts` + `CreditCardsPage.tsx` + `InstallmentAnticipation.test.tsx` |
| `AUD-ANT-011` | P3 | Ampliação de testes backend, frontend, contratos e fixtures | Corrigido e validado | Inclui compra R\$ 4.118,90 (21x) + 7 testes backend + 5 testes UI + `money.test.ts` |
| `AUD-ANT-012` / `CROSS-005` | P2/P3 | Compatibilidade segura com Android antigo + backup | Corrigido, mas não integralmente validado | `409 CLIENT_UPGRADE_REQUIRED` sem avanço de cursor testado no servidor; cliente Android real pendente |

---

## Decisões Arquiteturais Registradas

1. **Identificação de quitação integral (`settlementGroupId`):** adição de coluna opcional `settlement_group_id` (`VARCHAR(36)`, nullable) em `loan_payments` e `loan_adjustments` (preenchida em `loan.settleEarly`). Evita inferência frágil por texto/saldo zero e é serializada em sync/backup para disponibilidade offline no Android. Registros legados `LoanAdjustment(anticipation_id IS NULL, settlement_group_id IS NULL)` posteriores a `ant.created_at` mantêm bloqueio seguro.
2. **Relatórios financeiros canônicos:** `PeriodFinancialReport` e `CategoryBreakdownItem` mantêm campos existentes (`grossExpenseCents`, `refundsCents`, `expenseCents`) e adicionam `anticipationDiscountsCents` / `anticipationDiscountCents` e `otherDebtReductionsCents` / `otherDebtReductionCents`. No modo `PURCHASES`, descontos de cartão reduzem o período da compra original respeitando `as_of_date`.
3. **Submissão idempotente Web (`FrozenCommandSubmission`):** estado da solicitação congelado fora do ciclo de abertura/fechamento do modal (por `scopeKey`), com metadados mínimos em `sessionStorage` para reconciliação após refresh via `GET /api/v1/commands/{operationId}`.
4. **Proteção de clientes Android legados:** `pull_commits` e `bootstrap(join)` bloqueiam com `409 CLIENT_UPGRADE_REQUIRED` (sem avançar cursor) quando o dataset/commits contêm antecipações e o dispositivo não declara as capabilities necessárias.

---

## Arquivos Alterados / Criados

- **Criados (Etapa 1):**
  - `INSTALLMENT_ANTICIPATION_WEB_FIX_PROGRESS.md`
  - `backend/alembic/versions/20261215_0004_anticipation_audit_fixes.py`
- **Modificados (Etapas 1, 2 e 3):**
  - `backend/app/domain/finance/models.py`
  - `backend/app/infrastructure/db/models/finance.py`
  - `backend/app/infrastructure/db/models/auth.py`
  - `backend/app/application/snapshot_mapper.py`
  - `backend/app/domain/finance/backup_codec.py`
  - `backend/app/domain/finance/loan_engine.py`
  - `backend/app/domain/finance/financial_report_engine.py`
  - `backend/app/domain/finance/report_exporter.py`
  - `backend/app/application/command_handlers.py`
  - `backend/app/api/routes/finance.py`
  - `backend/app/api/schemas.py`
  - `backend/app/application/device_service.py`
  - `backend/app/application/sync_service.py`
  - `backend/app/api/routes/devices.py`
  - `backend/app/api/routes/sync.py`
- **Criados (Etapa 5):**
  - `contracts/INSTALLMENT_ANTICIPATION_CORRECTION_SPEC.md`
- **Modificados (Etapa 5):**
  - `contracts/command-catalog-v1.json`
  - `contracts/command-catalog-v1.md`
  - `contracts/openapi-v1.yaml`
  - `contracts/CONTRACT_FREEZE_V1.md`
  - `contracts/fixtures/installment_anticipation_v1.json`
  - `INSTALLMENT_ANTICIPATION_IMPLEMENTATION_REPORT.md`
- **Modificados (Etapa 6):**
  - `backend/tests/test_contracts_and_fixtures.py`
  - `backend/tests/test_installment_anticipation.py`
  - `frontend/src/test/money.test.ts`
  - `frontend/src/test/InstallmentAnticipation.test.tsx`
- **Criados (Etapa 4):**
  - `frontend/src/lib/idempotentCommand.ts`
  - `frontend/src/features/cards/creditAnticipationEligibility.ts`
- **Modificados (Etapa 4 completa):**
  - `frontend/src/api/client.ts`
  - `frontend/src/api/financeApi.ts`
  - `frontend/src/lib/money.ts`
  - `frontend/src/features/cards/CreditAnticipationModal.tsx`
  - `frontend/src/features/cards/CreditCardsPage.tsx`
  - `frontend/src/features/loans/LoanAnticipationModal.tsx`
  - `frontend/src/features/loans/LoansPage.tsx`
  - `frontend/src/components/Charts.tsx`
  - `frontend/src/features/dashboard/DashboardPage.tsx`
  - `frontend/src/features/reports/ReportsPage.tsx`

- **Criados (Etapa 7):**
  - `INSTALLMENT_ANTICIPATION_WEB_FIX_REPORT.md`

---

## Status Final de Conclusão

Todas as etapas Web foram implementadas e verificadas; alterações deixadas disponíveis no working tree sem `git commit` ou `git push`. Pendências exclusivas de ambiente externo: execução em PostgreSQL 16 (Docker daemon ausente), Playwright E2E contra stack HTTPS isolada e implementação equivalente no repositório Android.
