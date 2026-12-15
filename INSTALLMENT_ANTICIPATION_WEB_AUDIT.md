# Auditoria Técnica, Funcional e Financeira — Antecipação de Parcelas Web

**Data da auditoria:** 2026-12-15  
**Repositório auditado:** `/home/jhonatan/Documents/Projects/MyFinanceApp_web`  
**Natureza:** Auditoria independente, exclusivamente de leitura/diagnóstico (nenhum arquivo de código-fonte, contrato, migration ou teste versionado foi alterado).  
**Parecer Técnico Final:** **REPROVADO** (para liberação imediata em produção sem correção prévia dos 2 achados **P1** confirmados e validação em PostgreSQL 16).

---

## 1. Resumo executivo

A implementação de antecipação de parcelas de cartão de crédito e antecipação parcial de empréstimos no `app-financas-web` apresenta uma **base arquitetural e contábil sólida no núcleo de domínio e persistência** (zero achados **P0**): aritmética inteira em centavos sem ponto flutuante, distribuição proporcional determinística (`Hamilton` / maiores restos com `int`/`BigInt`/`BigInteger`), motor de cartão em 2 passagens, migration Alembic não destrutiva sem divergência de metadados (`compare_metadata == []`), execução atômica via savepoint, idempotência por `operationId` no `CommandExecutor`, histórico não destrutivo e preservação das funcionalidades preexistentes (100 testes backend aprovados, 27 testes frontend aprovados, `tsc --noEmit` limpo e build de produção funcional).

Contudo, a auditoria independente do código-fonte e os testes diagnósticos isolados identificaram **12 achados confirmados** — sendo **0 P0**, **2 P1 (Alto)**, **6 P2 (Médio)** e **4 P3 (Baixo)** — que impedem a aprovação irrestrita antes de correções pontuais:

- **P1 (`AUD-ANT-001`):** Nos dois modais Web (`CreditAnticipationModal.tsx` e `LoanAnticipationModal.tsx`), o `operationId` (`submitOpId`) é fixado na abertura do modal e **nunca é renovado após erro ou edição**, enquanto `payload.id` é regerado (`newClientUuid()`) a cada envio. Qualquer rejeição/conflito do backend deixa o usuário permanentemente travado em `422 OPERATION_ID_PAYLOAD_MISMATCH` até fechar e reabrir o modal — agravado pelo fato de o `ErrorBanner` ser renderizado na página atrás do overlay do modal.
- **P1 (`AUD-ANT-002`):** `FinancialReportEngine` acumula `ANTICIPATION_DISCOUNT` dentro de `refunds_cents` (exibido como `"Estornos"` no Dashboard e Relatórios) e, no modo `PURCHASES`, contabiliza descontos na data da antecipação gerando **despesa negativa** em meses distintos do mês da compra, violando o requisito de não confundir desconto de antecipação com estorno de compra.
- **P2 (`AUD-ANT-003` a `AUD-ANT-008`):** ausência de bloqueio em cartão arquivado; possibilidade de duas antecipações ativas simultâneas na mesma parcela de empréstimo após exclusão de pagamento parcial prévio; falha na proteção de reversão de cartão com estorno não direcionado sobre parcela historicamente paga; falsa classificação de fatura fechada não instanciada como "aberta" na UI do cartão; reversão de antecipação parcial de empréstimo permitida após quitação integral (`loan.settleEarly`); e inconsistências documentais em `INSTALLMENT_ANTICIPATION_IMPLEMENTATION_REPORT.md`.
- **Limitações de ambiente:** PostgreSQL 16 (2 testes pulados), Playwright E2E e camada de rede/outbox `data/sync` do Android não puderam ser executados/inspecionados neste ambiente.

---

## 2. Escopo e metodologia

A auditoria tomou o **código-fonte efetivamente implementado** como fonte primária de verdade, sem presumir conformidade a partir de relatórios anteriores ou de testes existentes. Foram executadas quatro frentes:

1. **Inspeção de estado Git:** verificação de branch, commit HEAD, `git status`, `git diff`, `git diff --cached` e arquivos não rastreados.
2. **Revisão estática linha a linha:** backend (domínio, motores financeiros, handlers, executor de comandos, ORM, migration Alembic, snapshot mapper, backup codec, exportador XLSX, rotas REST/Sync), contratos (`command-catalog-v1.json`, `command-catalog-v1.md`, `openapi-v1.yaml`, `CONTRACT_FREEZE_V1.md`, fixtures), frontend (páginas, modais, API client, utilitários monetários, relatórios/dashboard) e módulos disponíveis do repositório Android (`/home/jhonatan/Documents/Projects/MyFinanceApp_Android`).
3. **Validações obrigatórias:** execução integral da suíte `pytest`, `tsc --noEmit`, `vitest run`, `vite build`, `alembic heads` e verificação de disponibilidade de linters.
4. **Testes diagnósticos isolados (fora do repositório versionado):** execução de script diagnóstico em banco SQLite temporário e isolado (`audit_diagnostics.py` em diretório scratch, sem tocar dados reais ou código versionado) cobrindo `alembic.autogenerate.compare_metadata`, compra personalizada de R\$ 4.118,90 (21x), cartão arquivado, desconto 100%, virada de ano/mudança de ciclo, estornos não direcionados em parcelas historicamente pagas, empréstimo com valor pago 0, parcelas parcialmente pagas + exclusão de pagamento prévio, parcelas vencidas, interação com `loan.settleEarly`, reutilização de `operationId` e encadeamento causal `$ref`.

---

## 3. Branch, commit e estado do Git

- **Branch atual:** `main`
- **Commit HEAD:** `714b3e3b0f2472034217cbad1a1d067594d7195a` (`fix(web): align previous month filter with backend period enum`)
- **Commits anteriores recentes:**
  - `b22de39` — `feat(credit-card): customize installment amounts with financial integrity`
  - `59195d5` — `fix(recurrences): implement automatic generation and lifecycle management`
  - `4fb8042` — `initial commit`
- **Estado do índice (`git diff --cached`):** vazio (0 arquivos staged).
- **Alterações auditadas:** integralmente presentes no **working tree local não commitado**:
  - **24 arquivos rastreados modificados** (`+3171 / -81` linhas).
  - **7 arquivos novos não rastreados** (migration, fixture, testes backend/frontend, 2 modais frontend e `INSTALLMENT_ANTICIPATION_IMPLEMENTATION_REPORT.md`).
- **Alterações não relacionadas à antecipação:** nenhuma identificada no diff local; todas as modificações nos 24 arquivos rastreados e 7 novos arquivos pertencem ao escopo da funcionalidade auditada.

---

## 4. Arquivos e componentes auditados

### Backend (Web)
- `backend/app/domain/enums.py`, `backend/app/domain/money.py`
- `backend/app/domain/finance/models.py`, `credit_card_engine.py`, `loan_engine.py`, `financial_report_engine.py`, `planning_engine.py`, `backup_codec.py`, `report_exporter.py`
- `backend/app/infrastructure/db/models/finance.py`, `backend/app/infrastructure/db/models/__init__.py`
- `backend/alembic/versions/20261211_0003_installment_anticipation.py`
- `backend/app/application/command_handlers.py`, `command_executor.py`, `snapshot_mapper.py`
- `backend/app/core/config.py`
- `backend/app/api/routes/finance.py`, `sync.py`

### Contratos e Fixtures
- `contracts/command-catalog-v1.json`, `contracts/command-catalog-v1.md`
- `contracts/openapi-v1.yaml`, `contracts/CONTRACT_FREEZE_V1.md`
- `contracts/fixtures/installment_anticipation_v1.json`

### Frontend (Web)
- `frontend/src/lib/money.ts`, `frontend/src/api/financeApi.ts`
- `frontend/src/features/cards/CreditAnticipationModal.tsx`, `CreditCardsPage.tsx`, `InstallmentCustomizationPanel.tsx`
- `frontend/src/features/loans/LoanAnticipationModal.tsx`, `LoansPage.tsx`
- `frontend/src/features/dashboard/DashboardPage.tsx`, `frontend/src/features/reports/ReportsPage.tsx`, `frontend/src/components/Charts.tsx`

### Testes e Documentação
- `backend/tests/test_installment_anticipation.py`, `backend/tests/test_contracts_and_fixtures.py`
- `frontend/src/test/InstallmentAnticipation.test.tsx`, `frontend/src/test/money.test.ts`
- `INSTALLMENT_ANTICIPATION_IMPLEMENTATION_REPORT.md`

### Repositório Android (subconjunto disponível em `/home/jhonatan/Documents/Projects/MyFinanceApp_Android`)
- `CreditCardEngine.kt`, `LoanEngine.kt`, `MoneyFormatter.kt`, `BackupEnvelopeModels.kt`, `BackupCodecImpl.kt`, `FinanceRepository.kt` (inspeção de referências). Os pacotes `data/sync/*` e `domain/sync/*` não estavam presentes no diretório montado.

---

## 5. Matriz de conformidade com os requisitos

| # | Requisito | Classificação | Evidência / Observação |
|---|---|---|---|
| 1 | Cartão: antecipar 1 parcela, últimas N, manual e todas elegíveis | Conforme e validado | Validado em `CreditAnticipationModal.tsx`, `command_handlers.py`, `test_installment_anticipation.py` e `InstallmentAnticipation.test.tsx`. |
| 2 | Cartão: escolha da fatura de destino + sugestão automática | Parcialmente conforme | Funciona para faturas já existentes; ciclo destino ainda sem `Invoice` criado é tratado como aberto na UI mesmo se já fechado (`AUD-ANT-006`). |
| 3 | Cartão: desconto opcional, observação e prévia completa | Parcialmente conforme | 10 itens da prévia implementados e validados no cenário obrigatório; ressalvas menores para desconto 100% e máscara `R$ 0,00` (`AUD-ANT-009`). |
| 4 | Cartão: integridade da compra (IDs, numeração, valor original, valores personalizados) | Conforme e validado | `credit_installments.invoice_id` atualizado in-place; validado inclusive em compra 21x R\$ 4.118,90 (`196,30 + 20x 196,13`) no diagnóstico. |
| 5 | Cartão: cenário obrigatório R\$ 1.200 6x (sem e com desconto R\$ 20) + pagamento + limite | Conforme e validado | Validado fim a fim em `test_cc_mandatory_example_without_and_with_discount_payment_limit_and_reports`. |
| 6 | Cartão: desconto não é receita nem confundido com estorno | **Não conforme** | Desconto não é receita (conforme), porém `FinancialReportEngine` soma `ANTICIPATION_DISCOUNT` em `refunds_cents` (rotulado `"Estornos"` no Dashboard/Relatórios) e gera despesa negativa em `PURCHASES` em mês distinto (`AUD-ANT-002`). |
| 7 | Cartão: validações de casos excepcionais no backend | Parcialmente conforme | Parcelas pagas/parciais/ajustadas, ciclos inválidos, fatura destino quitada/com pagamento, descontos inválidos, duplicidade e conflitos validados. **Falha:** cartão arquivado não bloqueado (`AUD-ANT-003`) e janela de ciclo usa `compute_cycle_window` em vez da `Invoice` existente (`AUD-ANT-006`). |
| 8 | Cartão: histórico não destrutivo e reversão segura | Parcialmente conforme | Histórico `ACTIVE -> REVERSED` preserva itens; bloqueia pagamento/movimento/ajuste direcionado. **Falha:** estorno não direcionado sobre fatura com parcela historicamente paga permite reversão indevida (`AUD-ANT-005`). |
| 9 | Empréstimo: seleção qtd., últimas N, primeiras N futuras e manual | Conforme e validado | Validado em `LoanAnticipationModal.tsx`, `LoanEngine.plan_partial_anticipation` e `test_installment_anticipation.py`. |
| 10 | Empréstimo: cenário obrigatório 10x R\$ 300 (3 últimas = R\$ 900, pago R\$ 750, desc. R\$ 150) | Conforme e validado | Saldo R\$ 2.100,00, 7 parcelas intactas, débito exato R\$ 750,00, distribuição 250/50 validados em backend e UI. |
| 11 | Empréstimo: distribuição determinística exata em centavos | Conforme e validado | `distribute_proportional_cents` idêntico em Python, TypeScript (`BigInt`) e Kotlin (`BigInteger`), validado contra 7 vetores em `installment_anticipation_v1.json`. |
| 12 | Empréstimo: preservação de quitação integral e pagamento individual | Conforme e validado | `loan.settleEarly` e `loanInstallment.pay` preservados e testados sem regressão. |
| 13 | Empréstimo: integridade de agrupamento e reversão segura | Parcialmente conforme | `loanPayment.delete` e `loanInstallment.update` bloqueiam itens de antecipação ativa; porém exclusão de pagamento prévio não-agrupado permite segunda antecipação ativa na mesma parcela (`AUD-ANT-004`) e `reverseAnticipation` não bloqueia após `loan.settleEarly` posterior (`AUD-ANT-007`). |
| 14 | Persistência, atomicidade e migrations não destrutivas | Conforme e validado | Migration `20261211_0003` validada (upgrade de `0002` com dados, downgrade/upgrade e `compare_metadata == []`). Rollback via savepoint validado. Validação em PostgreSQL 16 real pendente. |
| 15 | Sincronização V1, idempotência, conflitos e tombstones | Conforme e validado (servidor) / Não verificado (transporte Android) | Comandos, catálogo JSON/MD, OpenAPI, `$ref`, idempotência, `OPERATION_ID_PAYLOAD_MISMATCH` e tombstones validados no backend. Camada `data/sync` do Android ausente no workspace (`AUD-ANT-012`). |
| 16 | Frontend: tratamento de erros, retentativa e prevenção de falsos sucessos | **Não conforme** | Não exibe falso sucesso quando backend rejeita, mas trava o usuário em `OPERATION_ID_PAYLOAD_MISMATCH` em qualquer retentativa/correção após erro e oculta o `ErrorBanner` atrás do modal (`AUD-ANT-001`). |
| 17 | Backup, restauração e relatórios XLSX | Conforme e validado | Round-trip de backup criptografado/legado e 20 abas XLSX validados; atenção à rejeição controlada em versões antigas do Android com `ignoreUnknownKeys = false` (`AUD-ANT-012`). |

---

## 6. Auditoria financeira de cartões

### Pontos validados com sucesso
- **Integridade da compra e das parcelas:** `creditPurchase.anticipateInstallments` move exclusivamente `credit_installments.invoice_id` para a fatura de destino, sem excluir, recriar, renumerar ou redistribuir valores. `purchase.id`, `installment.id`, `sequence`, `total_cents`, categoria e valores personalizados permanecem idênticos.
- **Alocação de ajustes em 2 passagens (`CreditCardEngine._allocate_adjustments_to_invoice_installments`):** descontos com `installment_id != None` são aplicados exclusivamente à parcela antecipada (Passagem 1), evitando contaminar parcelas anteriores da mesma compra na fatura de destino (Passagem 2 atende estornos legados com `installment_id == None`).
- **Cenário obrigatório (R\$ 1.200,00 em 6x de R\$ 200,00):**
  - Sem desconto: Jan R\$ 600,00; Fev/Mar/Abr R\$ 200,00; Mai/Jun R\$ 0,00; compra original R\$ 1.200,00; caixa R\$ 0,00; limite comprometido R\$ 1.200,00.
  - Com desconto R\$ 20,00: nominal R\$ 400,00; líquido antecipado R\$ 380,00; Jan R\$ 580,00; obrigação total R\$ 1.180,00; compra original R\$ 1.200,00; caixa R\$ 0,00 até pagamento; limite comprometido reduzido exatamente em R\$ 20,00; pagamento de Jan debita R\$ 580,00 da conta e libera R\$ 580,00 de limite.
- **Parcelas personalizadas (R\$ 4.118,90 = R\$ 196,30 + 20x R\$ 196,13):** verificado via diagnóstico isolado que a antecipação das 3 últimas com desconto de R\$ 5,00 preserva `19630` na 1ª e `19613` nas 20 demais, mantendo `total_cents = 411890` e `net_total_cents = 411390`.
- **Virada de ano e mudança de ciclo:** verificado em diagnóstico que antecipar de `2027-04` para `2026-12` após `creditCard.update(closingDay=22, updateFutureUnpaidInvoices=True)` funciona sem erro.
- **Desconto de 100% (`discount_cents == nominal_total`):** permitido pelo backend (`0 <= discount_cents <= nominal_total`), zera `remaining_cents` da parcela sem gerar saída bancária e permite reversão normal antes de pagamentos na fatura.

### Defeitos e lacunas identificados em cartões
1. **`AUD-ANT-002` (P1):** Em `FinancialReportEngine.compute_period_report`:
   - Modo `BUDGET` (`financial_report_engine.py:220-230`): soma `item.adjusted_cents` (`refund_cents + anticipation_discount_cents`) em `refunds_cents`, exibido como `"Estornos"` em `DashboardPage.tsx:142` e `ReportsPage.tsx:128`.
   - Modo `PURCHASES` (`financial_report_engine.py:352-369`): inclui todo `CreditAdjustment` pela `adj.date` sem distinguir `kind == ANTICIPATION_DISCOUNT`. Se a compra foi em Novembro e a antecipação com desconto em Dezembro, Dezembro apresenta `grossExpenseCents = 0`, `refundsCents = 20000` e `expenseCents = -20000`.
2. **`AUD-ANT-003` (P2):** Cartão arquivado (`card.archived == True`) não impede `creditPurchase.anticipateInstallments`.
3. **`AUD-ANT-005` (P2):** Reversão após estorno não direcionado na fatura de destino quando outra parcela da compra está historicamente quitada (ver Seção 8).
4. **`AUD-ANT-006` (P2):** `command_handlers.py:2265` valida `TARGET_INVOICE_BEFORE_PURCHASE` usando `compute_cycle_window(target_cycle, card.closing_day, card.due_day)` em vez da `closing_date` persistida de `existing_target_inv` quando esta já existe.

---

## 7. Auditoria financeira de empréstimos

### Pontos validados com sucesso
- **Integridade financeira:** `loan.anticipateInstallments` quita exclusivamente as parcelas selecionadas usando o `remaining_cents` de cada uma, sem invocar `plan_early_full_settlement`, preservando `total_contracted_cents` e mantendo intactos valores e vencimentos das parcelas não selecionadas.
- **Cenário obrigatório (10x R\$ 300,00 -> 3 últimas = R\$ 900,00, pago R\$ 750,00, desc. R\$ 150,00):** saldo final R\$ 2.100,00; 7 parcelas restantes; débito bancário exato de R\$ 750,00 (3x R\$ 250,00); desconto de R\$ 150,00 (3x R\$ 50,00) via `LoanAdjustment` nunca contabilizado como receita.
- **Distribuição determinística:** `distribute_proportional_cents` garante `sum(paid_cents) == actual_pay_cents` e `sum(discount_cents) == total_discount_cents` com zero ponto flutuante.
- **Proteções de agrupamento:** `loanPayment.delete` bloqueia pagamento com `anticipation_id` ativo (`PAYMENT_BELONGS_TO_ANTICIPATION`), `loanInstallment.update` bloqueia parcela vinculada (`INSTALLMENT_BELONGS_TO_ANTICIPATION`), `loan.delete` bloqueia empréstimo com antecipação ativa (`LOAN_HAS_ACTIVE_ANTICIPATION`), e conta arquivada bloqueia tanto a antecipação (`ACCOUNT_ARCHIVED`) quanto a reversão (`ANTICIPATION_REVERSAL_BLOCKED_ACCOUNT_ARCHIVED`).
- **Casos excepcionais validados:** `actualPayCents == 0` é rejeitado (`VALIDATION_ERROR`, alinhado à constraint `actual_pay_cents BETWEEN 1 AND 99999999999` e a `loan.settleEarly`); parcelas vencidas e antecipação de todas as parcelas em aberto funcionam sem erro; `loan.settleEarly` e `loanInstallment.pay` permanecem operacionais.

### Defeitos e lacunas identificados em empréstimos
1. **`AUD-ANT-004` (P2):** Em parcela parcialmente paga anteriormente (`pay1`, sem `anticipation_id`), após antecipar o restante (`ant1`), `loanPayment.delete` permite excluir `pay1`, reabrindo saldo em uma parcela já pertencente a `ant1` (`ACTIVE`), e `loan.anticipateInstallments` permite criar uma **segunda antecipação ativa simultânea** (`ant2`) sobre a mesma parcela (confirmado no diagnóstico).
2. **`AUD-ANT-007` (P2):** Após antecipação parcial seguida de `loan.settleEarly` (quitando o restante do empréstimo), `loan.reverseAnticipation` ainda é aceita, pois `evaluate_loan_anticipation_reversal_block` checa atividade posterior apenas nas parcelas da própria antecipação — reabrindo um contrato já quitado integralmente (confirmado no diagnóstico).
3. **`AUD-ANT-008` (P2):** O relatório anterior `INSTALLMENT_ANTICIPATION_IMPLEMENTATION_REPORT.md` afirma `0 <= actualPayCents <= nominalTotalCents`, contradizendo o código e a migration que exigem `actualPayCents >= 1`.

---

## 8. Histórico e reversão

### Pontos validados com sucesso
- **Rastreabilidade completa:** tanto `credit_installment_anticipations` quanto `loan_installment_anticipations` (e suas tabelas `*_items`) registram UUID único, `created_at`, `date`, parcelas afetadas com `sequence`, faturas/ciclos de origem e destino (ou `due_date`), valores nominais, descontos alocados, líquidos/pagos, vínculos de pagamento/transação/ajuste, `status` (`ACTIVE`/`REVERSED`), `reversed_at` e `reversal_reason`.
- **Não destrutividade:** reversões mudam `status` para `REVERSED` e preservam cabeçalho + itens, emitindo tombstones exclusivamente para os efeitos financeiros criados pela operação (`credit_adjustment` no cartão; `loan_payment`, `transaction`, `loan_adjustment` no empréstimo).
- **Reversões bloqueadas corretamente:** reversão repetida (`ANTICIPATION_ALREADY_REVERSED`), fatura de destino ou origem com pagamento no cartão, parcela movida, ajuste direcionado posterior, fatura fechada sem confirmação, conta de empréstimo arquivada, e pagamento/ajuste posterior na mesma parcela de empréstimo.

### Defeitos identificados em histórico/reversão
- **`AUD-ANT-005` (P2):** Em `evaluate_credit_anticipation_reversal_block` (`command_handlers.py:728-744`), o cálculo `remaining_in_target = sum(i.amount_cents for i in ... if i.id not in anticipated_inst_ids)` soma o valor bruto das demais parcelas da compra na fatura de destino, ignorando `historical_paid_cents` e ajustes prévios dessas parcelas. Confirmado empiricamente: com #1 historicamente paga (R\$ 200,00), #4 antecipada (R\$ 200,00) e estorno não direcionado de R\$ 150,00 adicionado depois, a reversão de #4 foi permitida (`applied`) mesmo o estorno dependendo do saldo de #4.
- **`AUD-ANT-007` (P2):** `evaluate_loan_anticipation_reversal_block` não verifica se houve `loan.settleEarly` posterior no mesmo empréstimo.
- **Observação sobre `evaluate_loan_anticipation_reversal_block` (`command_handlers.py:807, 815`):** a checagem de atividade posterior usa `ensure_utc(other_pay.created_at) >= ant_created` (comparação de timestamp), o que é suficiente na maioria dos casos, mas em testes/operações muito rápidas no mesmo microsegundo (ou em caso de relógio ajustado) seria mais robusto comparar também cursor/ID ou ordem de revisão.

---

## 9. Persistência e migrations

- **Schema e constraints (`backend/app/infrastructure/db/models/finance.py` e `20261211_0003_installment_anticipation.py`):**
  - 4 novas tabelas com chaves primárias, FKs `ON DELETE RESTRICT`, índices nas colunas de busca/FK, restrições de unicidade `(anticipation_id, installment_id)` e `CHECK` constraints exatas para limites monetários, não negatividade, igualdade aritmética (`net_total_cents = nominal_total_cents - discount_cents` e `paid_cents + discount_cents = nominal_remaining_cents`) e enum de status.
  - 3 tabelas existentes alteradas de forma aditiva via `batch_alter_table` (`credit_adjustments.kind` com `server_default="REFUND"`, `installment_id`, `anticipation_id`; `loan_payments.anticipation_id`; `loan_adjustments.anticipation_id`).
- **Aderência ORM <-> Migration:** `alembic.autogenerate.compare_metadata` executado contra banco recém-migrado retornou `[]` (**zero divergências**).
- **Head único:** `alembic heads` retornou `20261211_0003 (head)`.
- **Preservação de dados preexistentes:** `test_alembic_migration_from_0002_preserves_existing_records_and_enables_anticipation` comprovou migração de `20261210_0002` populado para `head` com dados preservados e antecipação operacional imediatamente após.
- **Atomicidade e rollback:** `execute_operation` envolve `dispatch_command` em `db.begin_nested()` (savepoint); falha intermediária (`DUPLICATE_ID` no meio do loop de itens) comprovadamente reverte todas as alterações financeiras sem deixar parcelas movidas ou órfãos.
- **Ordem topológica de backup/restore (`snapshot_mapper.py:1353-1752`):** exclusão e reinserção respeitam todas as FKs (`credit_adjustment` antes de `credit_installment_anticipation*` na deleção; antecipações antes de ajustes/pagamentos na inserção).
- **Limitação crítica de ambiente:** `alembic check` / testes PostgreSQL 16 não puderam conectar (`127.0.0.1:5432 Connection refused`), portanto a execução real da migration em PostgreSQL 16 não foi verificada neste ambiente.

---

## 10. Sincronização e compatibilidade

### Consistência entre contratos, handlers e fixtures
- Os 4 comandos (`creditPurchase.anticipateInstallments`, `creditPurchase.reverseAnticipation`, `loan.anticipateInstallments`, `loan.reverseAnticipation`) estão consistentes entre `contracts/command-catalog-v1.json`, `contracts/command-catalog-v1.md`, `contracts/openapi-v1.yaml`, `contracts/CONTRACT_FREEZE_V1.md` e `backend/app/application/command_handlers.py`.
- As capabilities `"credit_purchase.installment_anticipation.v1"` e `"loan.partial_anticipation.v1"` são anunciadas em `SERVER_CAPABILITIES` (`/sync/status`, `/devices/pair`, `/auth/session`) mantendo `protocolVersion = 1`, `schemaVersion = 1`, `commandVersion = 1` e `/api/v1/health` inalterado.
- **Cenários Sync verificados:**
  1. Reenvio do mesmo comando (`operationId` + mesmo payload) → `duplicate: true`, sem reexecução.
  2. Reutilização de `operationId` com payload diferente → rejeitado com `OPERATION_ID_PAYLOAD_MISMATCH`.
  3. Antecipação concorrente da mesma parcela / revisão desatualizada → bloqueado com `REVISION_CONFLICT` (ou `INSTALLMENT_ALREADY_ANTICIPATED`).
  4. Pagamento concorrente / alteração estrutural de cliente antigo → bloqueado com `PURCHASE_HAS_ACTIVE_ANTICIPATION`, `INSTALLMENT_ANTICIPATED_LOCKED`, `PAYMENT_BELONGS_TO_ANTICIPATION`, `INSTALLMENT_BELONGS_TO_ANTICIPATION` retornando `currentStates`.
  5. Encadeamento offline com `dependsOn` e `$ref:<opId>:credit_installment_anticipation:<antId>` → validado no diagnóstico isolado (`status: "applied"`).
  6. `/sync/pull` e `/sync/bootstrap (join)` incluem as 4 novas entidades e os novos campos opcionais.

### Paridade e compatibilidade Android
- **Verificado diretamente no repositório Android (`/home/jhonatan/Documents/Projects/MyFinanceApp_Android`):**
  - `MoneyFormatter.kt`: `distributeProportionalCents` implementado com `java.math.BigInteger`, idêntico ao Python/TS.
  - `CreditCardEngine.kt` e `LoanEngine.kt`: paridade direta em alocação 2 passagens, planejamento e avaliação de bloqueio de reversão (observação: o Android replica o mesmo detalhe de `AUD-ANT-005` em `CreditCardEngine.kt:395-398` e `AUD-ANT-007` em `LoanEngine.kt:271-350`).
  - `BackupEnvelopeModels.kt` e `BackupCodecImpl.kt`: os DTOs atuais do Android já incluem as 4 novas coleções e campos opcionais com defaults.
- **Ponto de atenção para versões antigas do Android (`AUD-ANT-012`):** `BackupCodecImpl.kt:24` utiliza `ignoreUnknownKeys = false`. Consequentemente, **backups gerados pela nova versão Web serão rejeitados** por instalações antigas do Android que ainda não contenham os novos campos no `BackupPayloadV1` (comportamento seguro contra corrupção, porém exige atualização do app para restaurar backups novos).
- **Não verificado:** os arquivos `data/sync/*` e `domain/sync/*` do Android não constam no diretório montado; portanto, a camada de envio/recebimento de comandos outbox e pull incremental do cliente Android é classificada como **não verificada**.

---

## 11. Auditoria do frontend

### Pontos conformes
- Ações bem posicionadas em `CreditCardsPage.tsx` (compras parceladas elegíveis + botão de histórico) e `LoansPage.tsx` (ao lado de `"Quitar antecipado"`, mantendo ambos os fluxos independentes).
- Prévia financeira em `CreditAnticipationModal.tsx` e `LoanAnticipationModal.tsx` utiliza `BigInt` (`distributeProportionalCents`) garantindo correspondência exata em centavos com o backend no caminho feliz.
- Prevenção de múltiplos cliques (`disabled={isPending}` / `!canSubmit`) e invalidação abrangente de caches (`invalidateAllFinancialQueries`).
- Proteção contra falsos sucessos: `apiFetch` lança `ApiError` em respostas HTTP `4xx`/`5xx`, e `_execute_web_command` converte `conflict` em HTTP 409 e `rejected`/`dependency_failed` em HTTP 422; portanto a UI **não** exibe sucesso quando o backend rejeita.
- Padrão visual, responsividade (`grid`, `overflow-x-auto`), `aria-label` nos controles principais e ocultação de valores (`hideValues`) preservados em quase toda a interface.

### Defeitos identificados no frontend
1. **`AUD-ANT-001` (P1):**
   - `CreditAnticipationModal.tsx:71, 376-378` e `LoanAnticipationModal.tsx:53, 202-204`: `submitOpId` não é renovado em `onError` nem quando o usuário edita o formulário, enquanto `payload.id` recebe `newClientUuid()` a cada clique. Qualquer retentativa ou ajuste após erro do backend resulta em `422 OPERATION_ID_PAYLOAD_MISMATCH`.
   - Adicionalmente, `CreditCardsPage.tsx` e `LoansPage.tsx` exibem o `ErrorBanner` fora do modal (atrás do backdrop), sem passar o erro para dentro do `CreditAnticipationModal` / `LoanAnticipationModal`.
2. **`AUD-ANT-006` (P2):** `CreditAnticipationModal.tsx:123` marca ciclos sem registro `Invoice` como `isClosed = false`, mesmo quando `closing_date <= today`, impedindo a marcação do checkbox `confirmClosedInvoiceAdjustment` na UI.
3. **`AUD-ANT-009` (P3):**
   - `CreditAnticipationModal.tsx:513` exibe `" — nova fatura (R$ 0,00)"` mesmo com `hideValues = true`.
   - `CreditAnticipationModal.tsx:302-307` exibe `targetCycle` em `Previsão de término` mesmo quando 100% do saldo restante é quitado por desconto de 100%.
4. **`AUD-ANT-010` (P3):** `CreditCardsPage.tsx:271-289` (`canPurchaseAnticipate`) usa `maxEligibleCycle > p.firstCycle`, o que pode ocultar o botão quando `firstCycle` foi avançado manualmente sobre um ciclo anterior ainda elegível, ou exibir o botão quando todos os ciclos anteriores já estão pagos/bloqueados.

---

## 12. Regressões identificadas

- **Regressão semântica confirmada (`AUD-ANT-002` — P1):** No `DashboardPage` e `ReportsPage`, descontos de antecipação de cartão passaram a inflar o contador `"Estornos"` (`report.refundsCents`) e, no modo `PURCHASES`, a gerar despesa negativa no mês da antecipação quando a compra pertence a mês anterior.
- **Demais módulos existentes sem regressão identificada na suíte e análise estática:**
  - Filtro `"Mês anterior"` e presets de período (`test_dashboard_period_presets.py`: 17 testes aprovados).
  - Saldos bancários, patrimônio, metas e orçamentos (`test_planning_and_goals_parity.py`: 9 testes aprovados; `PlanningEngine` consome faturas e parcelas atualizadas).
  - Personalização individual de parcelas (`test_installment_customization.py`: 26 testes aprovados + `CreditCardsPage.test.tsx`: 5 testes aprovados).
  - Recorrências financeiras (`test_recurrences_audit_and_sync.py`: 6 testes aprovados + `RecurringPage.test.tsx`: 3 testes aprovados).
  - Quitação integral e pagamento individual de empréstimos (validados em `test_installment_anticipation.py`).
  - Exportação XLSX 20 abas (`test_report_exporter.py`: 2 testes aprovados).
  - Backup/restore e sync journal (`test_backup_codec_parity.py`, `test_sync_journal_and_business_api.py`).

---

## 13. Qualidade e cobertura dos testes

### Pontos fortes
- `backend/tests/test_installment_anticipation.py` (7 funções extensas) executa integração real contra FastAPI + SQLAlchemy + Alembic SQLite sem mocks do domínio, cobrindo ambos os cenários obrigatórios, validações de negócio, migração real a partir da revisão `20261210_0002`, savepoint rollback, sync push/pull/bootstrap, backup criptografado/legado, XLSX e projeções.
- `backend/tests/test_contracts_and_fixtures.py` e `frontend/src/test/money.test.ts` validam paridade exata contra todos os 7 vetores de `contracts/fixtures/installment_anticipation_v1.json`.

### Lacunas de cobertura identificadas (`AUD-ANT-011`)
1. **Frontend (`InstallmentAnticipation.test.tsx`):** apenas 3 testes de caminho feliz com `globalThis.fetch` mockado retornando sempre `200 applied`. Não há testes cobrindo:
   - Rejeição/conflito do backend (`422`/`409`) dentro do modal e retentativa subsequente (teria detectado `AUD-ANT-001` imediatamente).
   - Confirmação de fatura fechada no modal de cartão.
   - Seleção manual, "Antecipar todas" e "Primeiras N futuras" no empréstimo.
   - Modo `hideValues = true`.
2. **Backend (`test_installment_anticipation.py`):** não testa:
   - Compra personalizada exata de 21x R\$ 4.118,90 (`196,30 + 20x 196,13`) em antecipação (testou 5x R\$ 980,82).
   - Cartão arquivado na antecipação (`AUD-ANT-003`).
   - Modo `PURCHASES` quando antecipação ocorre em mês diferente da compra (`AUD-ANT-002`).
   - Exclusão de pagamento prévio em parcela parcialmente paga de empréstimo após antecipação (`AUD-ANT-004`).
   - Reversão de cartão com estorno não direcionado em parcela historicamente paga (`AUD-ANT-005`).
   - Reversão de antecipação de empréstimo após `loan.settleEarly` posterior (`AUD-ANT-007`).
   - Encadeamento causal `$ref` para `anticipate -> reverse`.
   - Execução em PostgreSQL 16 (os 2 testes PG existentes não incluem comandos de antecipação e foram pulados no sandbox).

---

## 14. Comandos executados e resultados reais

| Comando executado | Código de saída | Resultado observado | Observações / Limitações |
|---|---|---|---|
| `git rev-parse --abbrev-ref HEAD && git rev-parse HEAD && git log -n 10 --oneline && git status --short && git diff --cached --stat && git diff --stat` | `0` | Branch `main`, HEAD `714b3e3b0f2472034217cbad1a1d067594d7195a`, 24 modificados, 7 não rastreados, 0 staged | Estado local íntegro |
| `cd backend && .venv/bin/alembic heads` | `0` | `20261211_0003 (head)` | Head único |
| `cd backend && .venv/bin/alembic check` | Erro de conexão PG | `psycopg.OperationalError: connection to server at "127.0.0.1", port 5432 failed` | PostgreSQL 16 indisponível no sandbox; equivalência validada via `compare_metadata` em SQLite isolado (`[]`) |
| `backend/.venv/bin/pytest -v backend/tests` | `0` | **100 passed, 2 skipped, 59 warnings** (102 coletados, 123,84s) | 2 testes PostgreSQL pulados (`TEST_POSTGRES_URL` não definido); warnings de `anyio.abc.BlockingPortal` (Starlette) e `SAWarning` SQLite reflection em índice de expressão preexistente |
| `npm --prefix frontend run typecheck` | `0` | **0 erros TypeScript** (`tsc --noEmit`) | — |
| `npm --prefix frontend run test` | `0` | **8 arquivos, 27 passed, 0 failed, 0 skipped** (`vitest run`, 16,75s) | — |
| `npm --prefix frontend run build` | `0` | **Build de produção gerado** (`1661 modules transformed`, `dist/assets/index-Cqm-c7CJ.js` 560,47 kB, 7,06s) | Warning padrão Vite sobre chunk > 500 kB |
| `command -v ruff mypy eslint` + verificação em `.venv/bin` e `node_modules/.bin` | `0` (sem saída) | **Não instalados / não configurados** | `pyproject.toml` e `package.json` não possuem lint configurado |
| `backend/.venv/bin/python .../scratch/audit_diagnostics.py` | `0` | Executado em DB SQLite isolado (8 grupos diagnósticos) | Confirmou empiricamente `AUD-ANT-002`, `AUD-ANT-003`, `AUD-ANT-004`, `AUD-ANT-005`, `AUD-ANT-007` e `compare_metadata == []` |
| Playwright E2E (`frontend/e2e/financas-p0.spec.ts`) | **Não executado** | — | Requer stack Docker Compose HTTPS (Caddy + FastAPI + PG 16), indisponível no sandbox |

---

## 15. Problemas classificados por severidade

### P0 — Crítico
*(Nenhum achado P0 identificado.)*

---

### P1 — Alto

#### `AUD-ANT-001` — Reutilização de `operationId` com novo `payload.id` nos modais + erro do servidor oculto atrás do modal
- **Severidade:** P1 (Alto) — **Confirmado**
- **Requisito violado:** Seção 8 (Idempotência / reenvio / reutilização de ID com payload diferente) e Seção 10 (Tratamento de erros na interface).
- **Arquivos e linhas:**
  - `frontend/src/features/cards/CreditAnticipationModal.tsx:71, 374-393`
  - `frontend/src/features/loans/LoanAnticipationModal.tsx:53, 200-217`
  - `frontend/src/features/cards/CreditCardsPage.tsx:141-145, 1468-1482`
  - `frontend/src/features/loans/LoansPage.tsx:110-113, 730-741`
  - `backend/app/application/command_executor.py:212-252`
- **Evidência concreta:** Ambos os modais inicializam `submitOpId` na abertura e enviam `operationId: submitOpId` junto com `payload: { id: newClientUuid(), ... }`. `submitOpId` só é renovado em `onSuccess` (nunca em `onError` nem ao editar campos). Como `CommandExecutor._persist_non_applied` persiste o `operationId` e o `payload_hash` mesmo em respostas `rejected`/`conflict`, qualquer segundo clique gera novo `payload.id` -> novo `payload_hash` -> `422 OPERATION_ID_PAYLOAD_MISMATCH`. Além disso, `ErrorBanner` renderiza apenas na página de fundo, sem ser passado para dentro dos modais.
- **Passos para reprodução:**
  1. Abrir `"Antecipar parcelas"` (cartão ou empréstimo).
  2. Informar data futura ou data anterior à abertura da conta (ou disparar conflito de revisão) e clicar em `"Confirmar antecipação"`.
  3. Observar que o modal permanece aberto sem exibir a mensagem de erro dentro dele.
  4. Corrigir a data para hoje e clicar novamente em `"Confirmar antecipação"`.
- **Resultado esperado:** Erro claro exibido dentro do modal; após corrigir o campo, nova submissão usa novo `operationId` (e retentativa idêntica sem edição reutiliza o mesmo `operationId` **e** o mesmo `payload.id`) e é aplicada com sucesso.
- **Resultado observado:** Backend rejeita permanentemente com `422 OPERATION_ID_PAYLOAD_MISMATCH` até o usuário fechar e reabrir o modal.
- **Impacto:** Travamento funcional na recuperação de qualquer erro ou conflito de antecipação na interface Web.
- **Causa provável:** `submitOpId` mantido no estado do modal sem reset em `onError`/edição, combinado com geração inline de `id: newClientUuid()` no `handleSubmit` e ausência de prop `serverError` nos modais.
- **Correção recomendada:** Manter `(submitOpId, draftEntityId)` em par estável apenas enquanto o formulário não mudar; regenerar ambos em qualquer edição de campo **e** em `onError` quando o erro for resposta HTTP definitiva (`4xx`, preservando o par apenas para retry de falha de rede/timeout); exibir `ErrorBanner` dentro dos dois modais.
- **Teste necessário:** Teste em `InstallmentAnticipation.test.tsx` simulando resposta `422`/`409` seguida de correção e reenvio bem-sucedido, verificando exibição do erro dentro do modal e emissão de novo `operationId`.
- **Confiança:** Alta (100% confirmado por inspeção estática + validação do comportamento `OPERATION_ID_PAYLOAD_MISMATCH` no backend).

---

#### `AUD-ANT-002` — Desconto de antecipação confundido com estorno de compra nos relatórios (`FinancialReportEngine` / Dashboard / Relatórios) e despesa negativa em `PURCHASES`
- **Severidade:** P1 (Alto) — **Confirmado**
- **Requisito violado:** Seção 3.2 / 4.2 ("O desconto de antecipação não é confundido com estorno de compra"; "respeitando a semântica atual de cada relatório").
- **Arquivos e linhas:**
  - `backend/app/domain/finance/financial_report_engine.py:220-230, 352-369`
  - `frontend/src/features/dashboard/DashboardPage.tsx:142`
  - `frontend/src/features/reports/ReportsPage.tsx:128`
- **Evidência concreta:** Reproduzido em `audit_diagnostics.py` (`cc_100pct_discount_and_reports`): compra de R\$ 600,00 em Nov/2026 antecipada em Dez/2026 com desconto de R\$ 200,00 produziu para Dez/2026 em `FinancialMode.PURCHASES`: `gross_expense_cents = 0`, `refunds_cents = 20000`, `expense_cents = -20000`. Em `BUDGET` para Dez/2026: `refunds_cents = 20000`. O frontend exibe `refundsCents` literalmente como `"Estornos: R$ 200,00"` no Dashboard e em Relatórios.
- **Passos para reprodução:**
  1. Criar compra parcelada de R\$ 600,00 em `2026-11-05` (`3x R$ 200,00`, `2026-12`..`2027-02`).
  2. Antecipar parcela #3 para `2026-12` em `2026-12-05` com desconto de R\$ 200,00 (ou R\$ 20,00).
  3. Consultar `GET /api/v1/reports/period?startDate=2026-12-01&endDate=2026-12-31&mode=PURCHASES` e `mode=BUDGET`.
- **Resultado esperado:** Desconto de antecipação contabilizado separadamente de estornos de compra (campo/rótulo distinto, ex.: `anticipationDiscountsCents` ou rótulo explícito `Estornos/Descontos`), e no modo `PURCHASES` sem gerar despesa negativa isolada atribuída como estorno em mês sem compra (ou seguindo regra explícita documentada e consistente entre Web e Android).
- **Resultado observado:** `refundsCents` inclui o desconto de antecipação e é rotulado como `"Estornos"`; modo `PURCHASES` no mês da antecipação retorna `expenseCents = -20000`.
- **Impacto:** Distorção semântica nos KPIs de despesas e estornos do Dashboard e Relatórios; despesa mensal negativa no modo `PURCHASES`.
- **Causa provável:** `FinancialReportEngine` não foi atualizado para diferenciar `CreditAdjustmentKind.ANTICIPATION_DISCOUNT` de `CreditAdjustmentKind.REFUND` após a introdução do campo `kind`.
- **Correção recomendada:** Separar `refunds_cents` e `anticipation_discounts_cents` em `PeriodFinancialReport` e `CategoryBreakdownItem` (mantendo soma líquida `gross - refunds - discounts`), atualizar rótulos em `DashboardPage.tsx` e `ReportsPage.tsx`, e definir explicitamente se no modo `PURCHASES` o desconto reduz o mês da compra ou a data do ajuste (alinhando Web e Android).
- **Teste necessário:** Teste em `test_installment_anticipation.py` verificando compra em mês M1 e antecipação com desconto em mês M2 nos 3 modos (`BUDGET`, `CASH`, `PURCHASES`), validando separação entre `refundsCents` e desconto de antecipação.
- **Confiança:** Alta (reproduzido empiricamente).

---

### P2 — Médio

#### `AUD-ANT-003` — Antecipação permitida em cartão de crédito arquivado
- **Severidade:** P2 (Médio) — **Confirmado**
- **Requisito violado:** Seção 4.5 ("Arquivamento do cartão").
- **Arquivos e linhas:** `backend/app/application/command_handlers.py:2178-2182`, `frontend/src/features/cards/CreditCardsPage.tsx:271-289`
- **Evidência concreta:** Em `audit_diagnostics.py` (`archived_card_anticipation`), após `creditCard.setArchived(archived=true)`, `creditPurchase.anticipateInstallments` retornou `status: "applied"`.
- **Passos para reprodução:** Criar compra parcelada -> arquivar o cartão -> enviar `creditPurchase.anticipateInstallments`.
- **Resultado esperado:** Operação bloqueada com `CARD_ARCHIVED` (ou exigir desarquivamento prévio, alinhado a `creditPurchase.create` e à política de conta arquivada em empréstimos) e botão oculto/desabilitado na UI.
- **Resultado observado:** Antecipação aplicada normalmente em cartão arquivado.
- **Impacto:** Permite mutações financeiras de antecipação e criação de novas faturas em cartão inativo/arquivado.
- **Causa provável:** Ausência de checagem `if card.archived:` no handler `creditPurchase.anticipateInstallments` (e em `evaluate_credit_anticipation_reversal_block`).
- **Correção recomendada:** Validar `if card.archived:` no backend (retornando `CARD_ARCHIVED`) e filtrar em `canPurchaseAnticipate` na UI.
- **Teste necessário:** Teste de backend rejeitando antecipação e reversão quando o cartão estiver arquivado.
- **Confiança:** Alta (reproduzido empiricamente).

---

#### `AUD-ANT-004` — Exclusão de pagamento prévio em parcela parcialmente paga de empréstimo permite duas antecipações ativas na mesma parcela
- **Severidade:** P2 (Médio) — **Confirmado**
- **Requisito violado:** Seção 5.3 (Parcelas parcialmente pagas / exclusão individual de pagamentos / integridade de antecipação agrupada).
- **Arquivos e linhas:** `backend/app/application/command_handlers.py:2888-2913, 3055-3086`, `backend/app/api/routes/finance.py:1968-1970`
- **Evidência concreta:** Em `audit_diagnostics.py` (`loan_edge_cases`): parcela #4 (R\$ 300) recebeu pagamento parcial de R\$ 100 (`pay1`), depois foi antecipada pelo restante de R\$ 200 (`ant1`). `loanPayment.delete(pay1)` retornou `applied`, e em seguida nova `loan.anticipateInstallments` sobre a mesma parcela #4 também retornou `applied` (`second_active_ant_on_same_inst.status == "applied"`).
- **Passos para reprodução:** Pagar parcialmente parcela de empréstimo -> antecipar saldo restante -> excluir pagamento prévio -> antecipar a mesma parcela novamente.
- **Resultado esperado:** Ou bloquear exclusão de pagamento prévio enquanto houver antecipação ativa naquela parcela, ou impedir nova antecipação enquanto já existir `loan_installment_anticipation` com `status = ACTIVE` referenciando a mesma `installment_id`.
- **Resultado observado:** Duas antecipações `ACTIVE` coexistem para a mesma parcela; o dicionário `active_ant_by_inst` em `list_loans_web` sobrescreve o vínculo exibido na API.
- **Impacto:** Estado de auditoria ambíguo (`activeAnticipationId` sobrescrito) e reversão parcial inconsistente se apenas uma das duas antecipações for desfeita.
- **Causa provável:** `loanPayment.delete` checa apenas `pay.anticipation_id is not None` (não checa se a parcela possui outra antecipação ativa) e `loan.anticipateInstallments` não verifica existência de item em antecipação `ACTIVE` para a parcela.
- **Correção recomendada:** Bloquear `loanPayment.delete` se a `installment_id` tiver antecipação `ACTIVE` vinculada, e validar explicitamente ausência de antecipação `ACTIVE` na `installment_id` em `loan.anticipateInstallments` (`INSTALLMENT_ALREADY_ANTICIPATED`).
- **Teste necessário:** Teste reproduzindo pagamento parcial prévio + antecipação + tentativa de exclusão do pagamento prévio (esperando `409`).
- **Confiança:** Alta (reproduzido empiricamente).

---

#### `AUD-ANT-005` — Reversão de antecipação de cartão permitida indevidamente quando há estorno não direcionado em fatura com parcela historicamente paga
- **Severidade:** P2 (Médio) — **Confirmado**
- **Requisito violado:** Seção 3.5 / 6 (Bloquear reversão quando houver ajustes posteriores incompatíveis).
- **Arquivos e linhas:** `backend/app/application/command_handlers.py:728-744` (e `MyFinanceApp_Android/.../CreditCardEngine.kt:393-404`)
- **Evidência concreta:** Em `audit_diagnostics.py` (`hist_paid_and_untargeted_refund_reversal`), com parcela #1 (`20000`, `historical_paid_cents = 20000`) + parcela #4 antecipada (`20000`) na fatura `2027-01` e estorno não direcionado de `15000`, `creditPurchase.reverseAnticipation` retornou `status: "applied"`, deixando o estorno de R\$ 150,00 aplicado sobre uma parcela historicamente quitada (reduzindo `effective_historical` de 20000 para 5000).
- **Passos para reprodução:** Compra com #1 historicamente paga + outra compra em `2027-01` -> antecipar #4 para `2027-01` -> registrar `creditAdjustment.create` sem `installmentId` de R\$ 150,00 -> chamar `creditPurchase.reverseAnticipation`.
- **Resultado esperado:** Reversão bloqueada com `ANTICIPATION_REVERSAL_BLOCKED_SUBSEQUENT_ADJUSTMENTS`.
- **Resultado observado:** Reversão aplicada.
- **Impacto:** Estorno posterior permanece na fatura sem parcela em aberto compatível, distorcendo `historical_paid_cents` efetivo da parcela #1.
- **Causa provável:** `remaining_in_target` soma `i.amount_cents` bruto em vez da capacidade aberta (`i.amount_cents - i.historical_paid_cents - outros_ajustes_direcionados`).
- **Correção recomendada:** Calcular `remaining_in_target` subtraindo `historical_paid_cents` e ajustes externos já direcionados às parcelas remanescentes (tanto no backend Web quanto no `CreditCardEngine.kt` do Android).
- **Teste necessário:** Teste reproduzindo o cenário acima esperando `409 ANTICIPATION_REVERSAL_BLOCKED_SUBSEQUENT_ADJUSTMENTS`.
- **Confiança:** Alta (reproduzido empiricamente).

---

#### `AUD-ANT-006` — Detecção divergente de fatura fechada (UI sem `Invoice` instanciada) e janela de ciclo após edição do cartão (backend)
- **Severidade:** P2 (Médio) — **Confirmado**
- **Requisito violado:** Seção 4.5 (Fatura de destino fechada / Mudança de ciclo de faturamento) e Seção 10 (Correspondência entre prévia e backend).
- **Arquivos e linhas:**
  - `frontend/src/features/cards/CreditAnticipationModal.tsx:123, 386`
  - `backend/app/application/command_handlers.py:2264-2270`
- **Evidência concreta:**
  1. Na UI, `const isClosed = inv ? inv.closingDate <= todayIso : false;` assume `false` quando o ciclo de destino ainda não possui `Invoice` criada no banco, omitindo o checkbox `confirmClosedInvoiceAdjustment` e levando a rejeição `422 CONFIRMATION_REQUIRED_CLOSED_INVOICE` no backend.
  2. No backend (`command_handlers.py:2265`), `TARGET_INVOICE_BEFORE_PURCHASE` compara `target_window.closing_date < purchase.date` usando a configuração atual do cartão em vez de `existing_target_inv.closing_date` quando a fatura já existia com janela anterior a um `creditCard.update`.
- **Passos para reprodução:**
  - (UI): Cartão com `closingDay = 5`, hoje `2026-12-10`, compra iniciando em `2027-01` (sem `Invoice` criada em `2026-12`) -> selecionar `2026-12` como destino -> checkbox de fatura fechada não aparece -> backend retorna `422`.
- **Resultado esperado:** Frontend deriva `closingDate` a partir de `(cycle, card.closingDay, card.dueDay)` quando `inv === null`; backend usa `existing_target_inv.closing_date` quando a fatura de destino já existe.
- **Resultado observado:** Divergência entre UI e backend para ciclos sem `Invoice` prévia.
- **Impacto:** Rejeição inesperada na UI (agravada por `AUD-ANT-001`) e validação potencialmente imprecisa após alteração de `closingDay` do cartão.
- **Causa provável:** Fallback `inv ? ... : false` simplificado na UI e checagem de `target_window` antes da busca de `existing_target_inv` no backend.
- **Correção recomendada:** Calcular `computeCycleWindow(cycle, card.closingDay, card.dueDay)` no frontend quando `inv === null`; no backend, usar `existing_target_inv.closing_date` quando a fatura já existir.
- **Teste necessário:** Teste de UI para ciclo fechado sem `Invoice` prévia exibindo o checkbox obrigatório, e teste backend após `creditCard.update` alterando `closingDay`.
- **Confiança:** Alta (confirmado por leitura direta do código).

---

#### `AUD-ANT-007` — Reversão de antecipação parcial de empréstimo permitida após quitação integral (`loan.settleEarly`) posterior
- **Severidade:** P2 (Médio) — **Confirmado**
- **Requisito violado:** Seção 5.3 ("Interação com quitação integral posterior") e Seção 6 (Bloquear reversão quando houver dependências posteriores incompatíveis).
- **Arquivos e linhas:** `backend/app/application/command_handlers.py:749-821` (e `MyFinanceApp_Android/.../LoanEngine.kt:271-350`)
- **Evidência concreta:** Em `audit_diagnostics.py` (`loan_edge_cases`), após antecipar parcialmente #1 e #5 (`ant_ov_id`), executou-se `loan.settleEarly` quitando o restante do empréstimo (`loan_paid_off_after_settle: true`, `remaining: 0`). Em seguida, `loan.reverseAnticipation(ant_ov_id)` foi aplicada (`reverse_ant_after_settle_status: "applied"`), reabrindo saldo devedor no empréstimo.
- **Passos para reprodução:** Antecipar parcialmente parcelas de empréstimo -> executar `loan.settleEarly` no saldo restante -> executar `loan.reverseAnticipation` na antecipação anterior.
- **Resultado esperado:** Bloquear a reversão enquanto existir quitação antecipada integral posterior (ou exigir estorno da quitação integral primeiro), impedindo que o contrato fique em estado híbrido ("quitado integralmente" mas reaberto).
- **Resultado observado:** Reversão aceita sem bloqueio.
- **Impacto:** Inconsistência operacional/semântica: empréstimo com quitação integral registrada volta a ter parcelas em aberto.
- **Causa provável:** `evaluate_loan_anticipation_reversal_block` inspeciona pagamentos/ajustes posteriores apenas nas parcelas da própria antecipação, ignorando quitação integral posterior em outras parcelas do mesmo empréstimo.
- **Correção recomendada:** Verificar se o empréstimo possui `LoanAdjustment`/`LoanPayment` de quitação integral posteriores a `ant.created_at` (ou `loan.is_paid_off` via `settleEarly` posterior) e bloquear a reversão com motivo explícito.
- **Teste necessário:** Teste em `test_installment_anticipation.py` verificando bloqueio de `loan.reverseAnticipation` após `loan.settleEarly`.
- **Confiança:** Alta (reproduzido empiricamente).

---

#### `AUD-ANT-008` — Inconsistências documentais no relatório de implementação (`INSTALLMENT_ANTICIPATION_IMPLEMENTATION_REPORT.md`)
- **Severidade:** P2 (Médio) — **Confirmado**
- **Requisito violado:** Seção 10 do escopo original (Precisão da documentação de contrato e regras para implementação Android).
- **Arquivos e linhas:** `INSTALLMENT_ANTICIPATION_IMPLEMENTATION_REPORT.md` (seções 4, 5.2 e 8) em comparação com `contracts/command-catalog-v1.md:399-425`, `backend/app/application/command_handlers.py` e `backend/alembic/versions/20261211_0003_installment_anticipation.py:154`.
- **Evidência concreta:**
  - Relatório afirma `0 <= actualPayCents <= nominalTotalCents`, mas código, `LoanEngine` e migration exigem `actualPayCents >= 1`.
  - Relatório lista códigos de erro inexistentes no código/catálogo (`CLOSED_INVOICE_ADJUSTMENT_CONFIRMATION_REQUIRED`, `TARGET_INVOICE_FULLY_PAID`, `INVALID_DISCOUNT_AMOUNT`, `INVALID_ACTUAL_PAY_AMOUNT`, `ANTICIPATION_REVERSAL_BLOCKED`), enquanto o código e `command-catalog-v1.md` usam `CONFIRMATION_REQUIRED_CLOSED_INVOICE`, `TARGET_INVOICE_ALREADY_PAID`, `INVALID_DISCOUNT`, `VALIDATION_ERROR` e códigos específicos `ANTICIPATION_REVERSAL_BLOCKED_*`.
- **Impacto:** Risco de divergência de tratamento de erros em consumidores ou integrações guiadas pelo relatório.
- **Correção recomendada:** Alinhar o relatório de implementação aos códigos normativos exatos de `contracts/command-catalog-v1.md` e à regra `actualPayCents >= 1`.
- **Confiança:** Alta (confirmado por comparação direta).

---

### P3 — Baixo

#### `AUD-ANT-009` — Detalhes de ocultação de valores (`R$ 0,00` literal) e previsão de término com desconto de 100% no modal de cartão
- **Severidade:** P3 (Baixo) — **Confirmado**
- **Arquivos e linhas:** `frontend/src/features/cards/CreditAnticipationModal.tsx:302-307, 513`
- **Evidência concreta:** Linha 513 renderiza `" — nova fatura (R$ 0,00)"` mesmo com `hideValues = true`; linhas 302-307 não excluem parcelas com desconto 100% (`net == 0`) ao calcular `endCycleAfter`.
- **Correção recomendada:** Usar `formatCentsBrl("0", hideValues)` na linha 513 e considerar `netAmount > 0` para `endCycleAfter` (exibindo `"Quitada"` se todas ficarem zeradas).

#### `AUD-ANT-010` — Heurística de visibilidade do botão `"Antecipar parcelas"` na tabela de compras (`canPurchaseAnticipate`)
- **Severidade:** P3 (Baixo) — **Confirmado**
- **Arquivos e linhas:** `frontend/src/features/cards/CreditCardsPage.tsx:271-289`
- **Evidência concreta:** `maxEligibleCycle > p.firstCycle` não considera ciclos válidos anteriores a `p.firstCycle` (quando o usuário adiantou `firstCycle` na criação) nem verifica se existe ao menos um ciclo anterior não quitado/sem pagamentos.
- **Correção recomendada:** Derivar elegibilidade a partir da mesma lista de ciclos-alvo válidos do modal (considerando `closingDate >= purchase.date` e faturas não quitadas/sem pagamento).

#### `AUD-ANT-011` — Cobertura insuficiente de testes automatizados de UI para cenários de erro, conflito, fatura fechada e `hideValues`
- **Severidade:** P3 (Baixo) — **Confirmado**
- **Arquivos e linhas:** `frontend/src/test/InstallmentAnticipation.test.tsx:276-394`
- **Evidência concreta:** Os 3 testes de UI simulam exclusivamente resposta `200 applied`, deixando sem cobertura os fluxos de erro (`422`/`409`), retentativa, fatura fechada e ocultação de valores.
- **Correção recomendada:** Adicionar testes Vitest cobrindo erro do backend dentro do modal + correção + reenvio, confirmação de fatura fechada, seleção manual/primeiras futuras e `hideValues = true`.

#### `AUD-ANT-012` — Incompatibilidade controlada de backup com versões anteriores do Android (`ignoreUnknownKeys = false`) e camada `data/sync` Android não verificada
- **Severidade:** P3 (Baixo / Risco de transição) — **Confirmado (backup) / Não verificado (sync client Android)**
- **Arquivos e linhas:** `/home/jhonatan/Documents/Projects/MyFinanceApp_Android/.../BackupCodecImpl.kt:24`
- **Evidência concreta:** Clientes Android anteriores à atualização da feature possuem `ignoreUnknownKeys = false` no `BackupCodecImpl`, rejeitando backups exportados pela nova versão Web (sem corrupção, mas exigindo atualização prévia do app). Adicionalmente, os pacotes `data/sync/*` e `domain/sync/*` do Android não estavam presentes no workspace montado.
- **Correção recomendada:** Documentar no fluxo de exportação/notas de versão que backups com antecipações requerem a versão atualizada do app Android; auditar os arquivos `data/sync/*` no repositório Android completo antes do release conjunto.

---

## 16. Recomendações de correção (priorizadas)

1. **[Bloqueante — P1] Corrigir `AUD-ANT-001`:** refatorar gestão de `(submitOpId, draftEntityId)` em `CreditAnticipationModal.tsx` e `LoanAnticipationModal.tsx` (reset em edição e em `onError` HTTP definitivo) e exibir `ErrorBanner` dentro dos dois modais.
2. **[Bloqueante — P1] Corrigir `AUD-ANT-002`:** separar `anticipation_discounts_cents` de `refunds_cents` no `FinancialReportEngine` e na API/UI (`DashboardPage.tsx`, `ReportsPage.tsx`), além de definir semântica consistente para descontos no modo `PURCHASES` em meses distintos da compra (em paridade Web/Android).
3. **[Alta prioridade — P2] Corrigir `AUD-ANT-003` a `AUD-ANT-007`:**
   - Bloquear antecipação/reversão em cartão arquivado (`CARD_ARCHIVED`).
   - Impedir exclusão de pagamento prévio em parcela de empréstimo com antecipação ativa e bloquear dupla antecipação ativa na mesma parcela (`INSTALLMENT_ALREADY_ANTICIPATED`).
   - Subtrair `historical_paid_cents` e ajustes direcionados em `remaining_in_target` na avaliação de reversão de cartão (Web e Android).
   - Calcular `closingDate` via janela de ciclo na UI quando `inv === null` e usar `existing_target_inv.closing_date` no backend quando a fatura existir.
   - Bloquear `loan.reverseAnticipation` após `loan.settleEarly` posterior no mesmo empréstimo (Web e Android).
4. **[Média prioridade — P2/P3] Corrigir `AUD-ANT-008` a `AUD-ANT-011`:** alinhar o relatório de implementação aos códigos reais do catálogo, ajustar `hideValues` na string de nova fatura, refinar `canPurchaseAnticipate` e expandir testes de erro/fatura fechada no frontend e backend.
5. **[Obrigatório pré-deploy]:** executar `pytest` contra PostgreSQL 16 real (`TEST_POSTGRES_URL`), rodar a suíte Playwright E2E e auditar a camada `data/sync/*` completa do repositório Android.

---

## 17. Limitações da auditoria

1. **PostgreSQL 16 indisponível no sandbox:** os 2 testes de integração reais em PostgreSQL (`test_real_postgresql_*`) foram pulados pelo `pytest` e `alembic check` falhou com `Connection refused` na porta `5432`. A validação de migrations e transações ocorreu em SQLite isolado.
2. **Playwright E2E não executado:** a stack Docker Compose HTTPS (`Caddy + FastAPI + PostgreSQL 16`) não está disponível neste ambiente; a validação de interface foi baseada em análise estática e nos testes Vitest + React Testing Library.
3. **Linters ausentes:** `ruff`, `mypy` e `eslint` não estão instalados nem configurados no repositório.
4. **Camada de transporte Sync do Android indisponível:** o diretório `/home/jhonatan/Documents/Projects/MyFinanceApp_Android` acessível no ambiente contém os motores de domínio e backup, mas não contém os arquivos `data/sync/*` e `domain/sync/*`; logo, o envio de comandos, resolução de conflitos e aplicação incremental de `sync/pull` no cliente Android não puderam ser auditados diretamente.

---

## 18. Riscos residuais

- **Comportamento específico de PostgreSQL 16:** bloqueio concorrente `SELECT ... FOR UPDATE` em `DatasetState`, checagem de constraints `CHECK`/`FOREIGN KEY` sob transações paralelas reais e execução de `op.batch_alter_table` na migration `20261211_0003` em PG 16 ainda precisam de confirmação em ambiente real.
- **Concorrência real multi-processo/multi-dispositivo:** os testes automatizados exercitam concorrência de forma sequencial via `TestClient` (revisões obsoletas); recomenda-se validar corrida simultânea real sob PostgreSQL 16.
- **Compatibilidade retroativa de backup:** usuários que exportarem backup no Web atualizado e tentarem restaurar em uma versão desatualizada do Android receberão rejeição de schema (`ignoreUnknownKeys = false`), exigindo comunicação clara de pré-requisito de versão.

---

## 19. Pontos que deverão ser verificados no Android

1. **Camada `data/sync/*` e `domain/sync/*` (não disponível neste workspace):**
   - Conferir se os 4 novos comandos (`creditPurchase.anticipateInstallments`, `creditPurchase.reverseAnticipation`, `loan.anticipateInstallments`, `loan.reverseAnticipation`), `expectedRevisions` e as 4 novas entidades de `SyncEntityType` estão implementados e serializados exatamente conforme `contracts/command-catalog-v1.json`.
   - Conferir tratamento de tombstones na reversão e política de retry/conflito (`OPERATION_ID_PAYLOAD_MISMATCH`, `REVISION_CONFLICT`, `CONFIRMATION_REQUIRED_CLOSED_INVOICE`, `PURCHASE_HAS_ACTIVE_ANTICIPATION`, `PAYMENT_BELONGS_TO_ANTICIPATION`).
   - Conferir negociação das capabilities `"credit_purchase.installment_anticipation.v1"` e `"loan.partial_anticipation.v1"`.
2. **Espelhamento das correções P1/P2 no domínio Kotlin:**
   - Replicar no `FinancialReportEngine.kt` do Android a separação entre estornos e descontos de antecipação (`AUD-ANT-002`) para evitar divergência de relatórios entre plataformas.
   - Corrigir `CreditCardEngine.kt:395-398` (`AUD-ANT-005`) e `LoanEngine.kt:271-350` (`AUD-ANT-007`), que hoje espelham os mesmos dois defeitos de reversão identificados no backend Web.
   - Validar em `FinanceRepository.kt` o bloqueio em cartão arquivado (`AUD-ANT-003`) e a proteção contra exclusão de pagamento prévio / dupla antecipação ativa (`AUD-ANT-004`).
3. **Execução da fixture compartilhada no JUnit:** confirmar que `contracts/fixtures/installment_anticipation_v1.json` (incluindo `near_max_cents_biginteger_overflow_guard`) está sendo executada nos testes automatizados do Android.

---

## 20. Parecer técnico final

**Parecer: REPROVADO**

**Justificativa objetiva:** Embora o núcleo contábil da implementação (cálculos em centavos, distribuição determinística, preservação de parcelas, atomicidade via savepoint, migrations não destrutivas e suíte atual de 100 testes backend + 27 frontend) não apresente defeitos críticos de corrupção de dados (**0 P0**), a auditoria confirmou **2 defeitos P1 (Alto)** — travamento permanente em `OPERATION_ID_PAYLOAD_MISMATCH` com erro oculto atrás do modal em qualquer falha/retentativa nos modais Web (`AUD-ANT-001`) e mistura contábil/visual de desconto de antecipação com estornos de compra gerando despesa negativa no modo `PURCHASES` (`AUD-ANT-002`) — além de **6 defeitos P2 (Médio)** e da impossibilidade de validar PostgreSQL 16 real, Playwright E2E e a camada `data/sync` do Android neste ambiente.

A liberação em produção deve aguardar a correção dos achados **P1** (e prioritariamente dos **P2** listados na Seção 16), seguida de nova rodada de validação incluindo testes em PostgreSQL 16 real e verificação da camada de sincronização Android.
