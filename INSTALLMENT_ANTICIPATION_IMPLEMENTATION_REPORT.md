# Relatório de Implementação — Antecipação de Parcelas (Cartão de Crédito e Empréstimos)

**Data:** 2026-12-11  
**Escopo:** Implementação ponta a ponta na plataforma Web (`app-financas-web`: backend FastAPI/SQLAlchemy/Alembic, frontend React/TypeScript, contratos Sync V1 e fixtures compartilhadas para paridade Android).

---

## 1. Resumo da implementação

Foi implementada a funcionalidade completa de **antecipação de parcelas** para:

1. **Compras parceladas no cartão de crédito**:
   - Transferência de parcelas futuras elegíveis (todas, últimas N ou seleção manual) para uma fatura de destino anterior (com sugestão automática da próxima fatura elegível e suporte à política existente de confirmação de fatura fechada).
   - Desconto opcional concedido pela instituição financeira registrado como `CreditAdjustment` tipado (`kind = ANTICIPATION_DISCOUNT`) vinculado diretamente à parcela (`installment_id`) e à operação de antecipação (`anticipation_id`), sem alterar o valor original da compra, sem gerar receita, sem duplicar despesas e sem gerar saída de caixa até o pagamento efetivo da fatura.
   - Histórico auditável não destrutivo e reversão segura bloqueada automaticamente quando há pagamentos, ajustes posteriores ou inconsistências.
2. **Empréstimos (antecipação parcial de parcelas)**:
   - Quitação antecipada exclusiva das parcelas selecionadas (quantidade, últimas N, primeiras N futuras ou seleção manual), com conta pagadora, data efetiva, valor efetivamente pago (inicialmente igual à soma nominal selecionada), observação e cálculo automático do desconto.
   - Agrupamento lógico de pagamentos (`loan_payments`), transações bancárias (`transactions`) e descontos (`loan_adjustments`) sob a mesma operação auditável (`loan_installment_anticipation` + itens).
   - Preservação integral da quitação antecipada total existente (`loan.settleEarly`) e do pagamento individual (`loanInstallment.pay`), além de reversão agrupada atômica e bloqueio de exclusão individual de parcelas/pagamentos vinculados a antecipação ativa.
3. **Sincronização, persistência, backup e relatórios**:
   - Quatro comandos semânticos adicionados ao Sync V1 (`creditPurchase.anticipateInstallments`, `creditPurchase.reverseAnticipation`, `loan.anticipateInstallments`, `loan.reverseAnticipation`), capabilities negociáveis (`credit_purchase.installment_anticipation.v1`, `loan.partial_anticipation.v1`), migration Alembic não destrutiva (`20261211_0003`), compatibilidade total com backup JSON V1 (legado e novo), exportação XLSX mantendo exatamente as 20 abas contratuais e fixtures determinísticas compartilháveis para implementação Android.

---

## 2. Arquitetura adotada

A solução segue integralmente a arquitetura em camadas já existente no repositório, sem refatorações fora de escopo:

- **Domínio puro (`backend/app/domain/`)**:
  - Aritmética inteira em centavos em `money.py` (`distribute_proportional_cents`), sem uso de `float`.
  - Enums de domínio (`CreditAdjustmentKind`, `AnticipationStatus`) em `enums.py`.
  - Modelos imutáveis (`dataclass(frozen=True)`) em `finance/models.py`.
  - Planejamento determinístico e motor de alocação em 2 passagens em `finance/credit_card_engine.py`.
  - Planejamento determinístico de antecipação parcial em `finance/loan_engine.py`.
  - Codec de backup retrocompatível em `finance/backup_codec.py` e exportação em `finance/report_exporter.py`.
- **Persistência (`backend/app/infrastructure/db/` e `backend/alembic/`)**:
  - 4 novas tabelas normalizadas de cabeçalho e itens de antecipação + extensões opcionais/padrão em `credit_adjustments`, `loan_payments` e `loan_adjustments`.
  - Migration Alembic `20261211_0003_installment_anticipation.py` compatível com SQLite (`batch_alter_table`) e PostgreSQL.
- **Aplicação e Sync (`backend/app/application/`)**:
  - Todos os fluxos de escrita passam pelo `CommandExecutor` com idempotência por `(device_id, command_id)`, checagem de `expectedRevisions`, registro no `sync_journal` e geração de tombstones apenas para efeitos financeiros removidos.
  - `snapshot_mapper.py` garante leitura consistente, serialização de sync snapshot, restauração transacional respeitando a ordem topológica de FKs e resolução de entidades.
- **API REST (`backend/app/api/routes/finance.py`)**:
  - Novos endpoints delegando diretamente aos comandos semânticos via `execute_command`, além de enriquecimento dos payloads de leitura (`/invoices`, `/credit-purchases`, `/credit-purchases/{purchase_id}`, `/loans`, `/calendar`) com metadados de antecipação e histórico.
- **Interface Web (`frontend/src/`)**:
  - Modais dedicados (`CreditAnticipationModal.tsx` e `LoanAnticipationModal.tsx`) integrados às páginas existentes (`CreditCardsPage.tsx`, `LoansPage.tsx`, `InstallmentCustomizationPanel.tsx`), reutilizando máscaras monetárias (`MoneyInput`), cálculo determinístico em `BigInt` (`frontend/src/lib/money.ts`) e invalidação de cache via TanStack Query.

---

## 3. Arquivos criados e modificados

### Arquivos criados (7)
1. `backend/alembic/versions/20261211_0003_installment_anticipation.py` — Migration Alembic não destrutiva (upgrade e downgrade).
2. `contracts/fixtures/installment_anticipation_v1.json` — Fixtures determinísticas compartilhadas Web/Android.
3. `backend/tests/test_installment_anticipation.py` — Suíte de integração, regras de negócio, migração, sync, backup e regressão.
4. `frontend/src/features/cards/CreditAnticipationModal.tsx` — Modal de antecipação de parcelas de cartão (prévia completa + aba de histórico/reversão).
5. `frontend/src/features/loans/LoanAnticipationModal.tsx` — Modal de antecipação parcial de parcelas de empréstimo (modos de seleção + prévia).
6. `frontend/src/test/InstallmentAnticipation.test.tsx` — Testes automatizados de interface (Vitest + Testing Library).
7. `INSTALLMENT_ANTICIPATION_IMPLEMENTATION_REPORT.md` — Este relatório técnico.

### Arquivos modificados (24)
- **Backend — Domínio:**
  - `backend/app/domain/enums.py`
  - `backend/app/domain/money.py`
  - `backend/app/domain/finance/models.py`
  - `backend/app/domain/finance/credit_card_engine.py`
  - `backend/app/domain/finance/loan_engine.py`
  - `backend/app/domain/finance/backup_codec.py`
  - `backend/app/domain/finance/report_exporter.py`
- **Backend — Persistência, Aplicação, Config e API:**
  - `backend/app/infrastructure/db/models/finance.py`
  - `backend/app/infrastructure/db/models/__init__.py`
  - `backend/app/application/snapshot_mapper.py`
  - `backend/app/application/command_handlers.py`
  - `backend/app/core/config.py`
  - `backend/app/api/routes/finance.py`
- **Contratos:**
  - `contracts/command-catalog-v1.json`
  - `contracts/command-catalog-v1.md`
  - `contracts/openapi-v1.yaml`
  - `contracts/CONTRACT_FREEZE_V1.md`
- **Frontend:**
  - `frontend/src/lib/money.ts`
  - `frontend/src/api/financeApi.ts`
  - `frontend/src/features/cards/InstallmentCustomizationPanel.tsx`
  - `frontend/src/features/cards/CreditCardsPage.tsx`
  - `frontend/src/features/loans/LoansPage.tsx`
- **Testes existentes estendidos:**
  - `backend/tests/test_contracts_and_fixtures.py`
  - `frontend/src/test/money.test.ts`

---

## 4. Decisões técnicas

1. **Alocação de ajustes de cartão em 2 passagens (`installment_id` direcionado + pool legado):**
   - Anteriormente, `CreditAdjustment` era agrupado apenas por `(purchase_id, invoice_id)`. Ao antecipar as parcelas #5 e #6 para janeiro — onde a parcela #1 da mesma compra já reside — um ajuste sem direcionamento poderia ser abatido da parcela #1 (inclusive distorcendo o cálculo caso a #1 já estivesse paga).
   - Com `kind = ANTICIPATION_DISCOUNT`, `installment_id` e `anticipation_id` em `credit_adjustments`, o motor executa:
     - **Passagem 1:** aplica ajustes com `installment_id != None` diretamente à parcela alvo (limitado ao valor da parcela).
     - **Passagem 2:** aplica ajustes legados (`installment_id == None`, ex.: estornos de compra) em ordem de `sequence ASC, id ASC` sobre o restante da fatura.
   - Resultado: estornos antigos permanecem 100% compatíveis e descontos de antecipação ficam vinculados exatamente às parcelas antecipadas.
2. **Histórico não destrutivo na reversão:**
   - Ao reverter uma antecipação (cartão ou empréstimo), o registro de cabeçalho tem `status` alterado de `ACTIVE` para `REVERSED`, gravando `reversed_at` e `reversal_reason`. Os itens de auditoria (`*_anticipation_items`) são mantidos intactos.
   - Apenas os efeitos financeiros gerados pela antecipação sofrem remoção lógica/tombstone (`credit_adjustment` no cartão; `loan_payment`, `transaction` e `loan_adjustment` no empréstimo).
3. **Aritmética exata e proteção contra overflow de 64 bits:**
   - `distribute_proportional_cents` usa `int` arbitrário no Python e `BigInt` no TypeScript (`frontend/src/lib/money.ts`), pois `total_discount * weight_cents` pode atingir ordens de `10^22` próximo a `MAX_CENTS` (`99_999_999_999`), o que ultrapassaria `Long.MAX_VALUE` (`9.22 × 10^18`) no Android/JVM se não usar `java.math.BigInteger`.
4. **Sem novos nomes de abas no XLSX:**
   - O contrato existente (`test_report_exporter.py`) valida exatamente as 20 abas (`EXPECTED_20_SHEETS`). Os descontos de antecipação são discriminados na aba 19 (`Ajustes`) com `tipo = CARTAO_DESCONTO_ANTECIPACAO` e `EMPRESTIMO_DESCONTO_ANTECIPACAO`.
5. **Reaproveitamento da política de fatura fechada:**
   - Se a fatura de destino ou de origem (em caso de reversão) estiver fechada e sem pagamentos, aplica-se a mesma salvaguarda já usada em `creditPurchase.update`: exige-se `confirmClosedInvoiceAdjustment = true`, retornando erro estruturado `CLOSED_INVOICE_ADJUSTMENT_CONFIRMATION_REQUIRED` caso ausente. Faturas com pagamentos bloqueiam a operação se comprometerem alocações ou se estiverem integralmente quitadas.

---

## 5. Regras de negócio implementadas

### 5.1. Cartão de crédito
- **Elegibilidade da parcela:** pertence à compra, sem antecipação ativa prévia, `paidCents == 0` e `remainingCents > 0`, ciclo de origem estritamente posterior ao ciclo de destino (`source_cycle > target_cycle`), fatura de origem sem pagamentos que comprometam alocações, e fatura de destino não integralmente quitada (e com confirmação explícita caso esteja fechada).
- **Transferência in-place:** altera apenas `credit_installments.invoice_id` para a fatura de destino (criada automaticamente caso ainda não exista para o ciclo escolhido). Preserva integralmente `purchase.id`, `installment.id`, `sequence`, `purchase.total_cents`, valores personalizados (`installment.amount_cents`), categoria, metadados e histórico de pagamentos anteriores.
- **Desconto:** opcional (`0 <= discountCents <= nominalAnticipatedCents`), distribuído proporcionalmente entre as parcelas selecionadas e registrado como `CreditAdjustment(kind=ANTICIPATION_DISCOUNT, installment_id=..., anticipation_id=...)`. Não cria `Transaction` de receita nem saída bancária.
- **Exemplo obrigatório verificado (compra R\$ 1.200,00 em 6x de R\$ 200,00 — Jan a Jun):**
  - **Sem desconto (2 últimas para Jan):** Jan = R\$ 600,00; Fev/Mar/Abr = R\$ 200,00; Mai/Jun = R\$ 0,00; valor original = R\$ 1.200,00; saldo bancário inalterado; limite comprometido = R\$ 1.200,00.
  - **Com desconto de R\$ 20,00:** nominal antecipado = R\$ 400,00; líquido antecipado = R\$ 380,00; Jan = R\$ 580,00; obrigação total resultante = R\$ 1.180,00; valor original = R\$ 1.200,00; limite comprometido reduzido exatamente em R\$ 20,00; saída bancária ocorre somente quando a fatura de Jan é paga (R\$ 580,00).
- **Reversão segura:** bloqueada quando a antecipação já está `REVERSED`, quando qualquer parcela antecipada foi movida posteriormente, quando há pagamento na fatura de destino (ou alocação paga nas parcelas antecipadas), quando existem ajustes posteriores vinculados às parcelas antecipadas ou quando a fatura de destino/origem fechada não possui confirmação. Ao reverter, restaura o `invoice_id` original de cada parcela, remove exclusivamente os `credit_adjustments` da antecipação e marca o registro como `REVERSED`.
- **Proteções contra mutação inconsistente:** `creditPurchase.update` e `creditPurchase.delete` retornam `PURCHASE_HAS_ACTIVE_ANTICIPATION` se houver antecipação ativa; edição individual de parcela antecipada é bloqueada na UI e no backend (`INSTALLMENT_ANTICIPATED_LOCKED`).

### 5.2. Empréstimos (antecipação parcial)
- **Elegibilidade da parcela:** pertence ao empréstimo, `remainingCents > 0`, e não vinculada a outra antecipação ativa.
- **Cálculo:**
  - `nominalTotalCents` = soma dos saldos pendentes (`remainingCents`) das parcelas selecionadas.
  - `actualPayCents` obrigatório (`1 <= actualPayCents <= nominalTotalCents`; interface inicia igual a `nominalTotalCents`; pagamento igual a zero não é suportado pelo domínio V1).
  - `discountTotalCents = nominalTotalCents - actualPayCents`.
  - Novo saldo devedor = saldo devedor anterior - `nominalTotalCents`.
- **Distribuição determinística em centavos:**
  - `discountTotalCents` é distribuído proporcionalmente pelo peso `remainingCents` de cada parcela selecionada (`distribute_proportional_cents`).
  - `paidCents[i] = remainingCents[i] - discountCents[i]`.
  - Invariantes garantidos: `sum(discountCents) == discountTotalCents` e `sum(paidCents) == actualPayCents`.
- **Registros gerados:** para cada parcela selecionada, cria-se `LoanInstallmentAnticipationItem`, um `Transaction(type=EXPENSE, source_type=LOAN_PAYMENT)` e `LoanPayment(anticipation_id=...)` quando `paidCents > 0`, e um `LoanAdjustment(anticipation_id=...)` quando `discountCents > 0`. Todos agrupados sob `LoanInstallmentAnticipation(status=ACTIVE)`.
- **Exemplo obrigatório verificado (10 parcelas de R\$ 300,00 = R\$ 3.000,00):**
  - Antecipação das 3 últimas (nominal R\$ 900,00), valor pago R\$ 750,00, desconto R\$ 150,00 (R\$ 50,00 por parcela; R\$ 250,00 pagos por parcela):
  - Novo saldo devedor = R\$ 2.100,00; 7 parcelas restantes preservadas com seus valores e vencimentos originais; saída efetiva da conta bancária = R\$ 750,00; valor contratado preservado em R\$ 3.000,00; desconto não contabilizado como receita.
- **Reversão agrupada e integridade:**
  - `loanPayment.delete` bloqueia exclusão individual de pagamento pertencente a antecipação ativa (`PAYMENT_BELONGS_TO_ANTICIPATION`).
  - `loanInstallment.update` bloqueia edição de parcela pertencente a antecipação ativa (`INSTALLMENT_BELONGS_TO_ANTICIPATION`).
  - `loan.delete` bloqueia exclusão de empréstimo com antecipação ativa (`LOAN_HAS_ACTIVE_ANTICIPATION`).
  - `loan.reverseAnticipation` valida ausência de movimentações posteriores incompatíveis nas parcelas antecipadas, remove atomicamente todos os `loan_payments`, `transactions` e `loan_adjustments` daquela antecipação (emitindo tombstones) e atualiza a antecipação para `REVERSED`.
- **Preservação de funcionalidades legadas:** `loan.settleEarly` (quitação integral) e `loanInstallment.pay` (pagamento individual) continuam operando sem alteração de semântica.

---

## 6. Estrutura de persistência

### Novas tabelas (4)
1. `credit_installment_anticipations`:
   - `id`, `purchase_id` (FK `credit_purchases.id`), `card_id` (FK `credit_cards.id`), `target_invoice_id` (FK `invoices.id`), `target_cycle` (`YYYY-MM`), `date` (`YYYY-MM-DD`), `nominal_total_cents`, `discount_cents`, `net_total_cents`, `note`, `status` (`ACTIVE` | `REVERSED`), `reversed_at`, `reversal_reason`, `revision`, `updated_at`.
   - Check constraints: `nominal_total_cents > 0`, `discount_cents >= 0`, `discount_cents <= nominal_total_cents`, `net_total_cents = nominal_total_cents - discount_cents`, `status IN ('ACTIVE', 'REVERSED')`.
2. `credit_installment_anticipation_items`:
   - `id`, `anticipation_id` (FK `credit_installment_anticipations.id`), `installment_id` (FK `credit_installments.id`), `sequence`, `source_invoice_id` (FK `invoices.id`), `source_cycle`, `nominal_amount_cents`, `discount_cents`, `net_amount_cents`, `adjustment_id` (FK `credit_adjustments.id`, nullable), `revision`, `updated_at`.
   - Unique constraint: `(anticipation_id, installment_id)`.
3. `loan_installment_anticipations`:
   - `id`, `loan_id` (FK `loans.id`), `account_id` (FK `accounts.id`), `date`, `time`, `nominal_total_cents`, `actual_pay_cents`, `discount_total_cents`, `note`, `status` (`ACTIVE` | `REVERSED`), `reversed_at`, `reversal_reason`, `revision`, `updated_at`.
   - Check constraints: `nominal_total_cents > 0`, `actual_pay_cents >= 0`, `discount_total_cents >= 0`, `actual_pay_cents + discount_total_cents = nominal_total_cents`, `status IN ('ACTIVE', 'REVERSED')`.
4. `loan_installment_anticipation_items`:
   - `id`, `anticipation_id` (FK `loan_installment_anticipations.id`), `installment_id` (FK `loan_installments.id`), `sequence`, `due_date`, `nominal_amount_cents`, `paid_cents`, `discount_cents`, `payment_id` (nullable), `cash_transaction_id` (nullable), `adjustment_id` (nullable), `revision`, `updated_at`.
   - Unique constraint: `(anticipation_id, installment_id)`.

### Alterações não destrutivas em tabelas existentes (3)
- `credit_adjustments`:
  - `kind` (`VARCHAR(32)`, NOT NULL, `server_default='REFUND'`, CHECK `IN ('REFUND', 'ANTICIPATION_DISCOUNT')`).
  - `installment_id` (`VARCHAR(64)`, nullable, FK `credit_installments.id`, indexada).
  - `anticipation_id` (`VARCHAR(64)`, nullable, FK `credit_installment_anticipations.id`, indexada).
- `loan_payments`:
  - `anticipation_id` (`VARCHAR(64)`, nullable, FK `loan_installment_anticipations.id`, indexada).
- `loan_adjustments`:
  - `anticipation_id` (`VARCHAR(64)`, nullable, FK `loan_installment_anticipations.id`, indexada).

---

## 7. Migrations

- **Arquivo:** `backend/alembic/versions/20261211_0003_installment_anticipation.py`
- **Cadeia:** `revision = "20261211_0003"`, `down_revision = "20261210_0002"` (`alembic heads` confirmado como `20261211_0003 (head)`).
- **Garantias não destrutivas:**
  - Não remove nem recria tabelas existentes.
  - Registros preexistentes em `credit_adjustments` recebem automaticamente `kind = 'REFUND'`, `installment_id = NULL`, `anticipation_id = NULL`.
  - Registros preexistentes em `loan_payments` e `loan_adjustments` recebem `anticipation_id = NULL`.
  - Usa `op.batch_alter_table(...)` para total compatibilidade tanto em SQLite quanto em PostgreSQL.
  - `downgrade()` reverte integralmente colunas, índices, constraints e as 4 tabelas novas.
- **Validação automatizada:**
  - `test_alembic_upgrade_downgrade_upgrade_cycle` (ciclo `upgrade head -> downgrade base -> upgrade head`).
  - `test_alembic_migration_from_0002_preserves_existing_records_and_enables_anticipation` (popula banco na revisão `20261210_0002`, aplica `upgrade head`, verifica preservação integral de todos os registros antigos e executa antecipações de cartão e empréstimo logo após a migração).

---

## 8. Contratos de sincronização completos

Documentados formalmente em `contracts/command-catalog-v1.json`, `contracts/command-catalog-v1.md`, `contracts/openapi-v1.yaml` e `contracts/CONTRACT_FREEZE_V1.md`.

| Comando | `requiredExpectedRevisions` | `recommendedExpectedRevisions` | Campos obrigatórios do payload | Campos opcionais | Entidades afetadas |
|---|---|---|---|---|---|
| `creditPurchase.anticipateInstallments` | `credit_purchase:purchaseId` | `credit_card:cardId`, `credit_installment:installmentId...`, `invoice:targetInvoiceId` | `id`, `purchaseId`, `installmentIds`, `targetCycle`, `date` | `targetInvoiceCandidateId`, `discountCents`, `note`, `confirmClosedInvoiceAdjustment`, `items` | `invoice`, `credit_installment_anticipation`, `credit_installment`, `credit_installment_anticipation_item`, `credit_adjustment` |
| `creditPurchase.reverseAnticipation` | `credit_installment_anticipation:anticipationId` | `credit_purchase:purchaseId`, `credit_installment:installmentId...` | `anticipationId` | `purchaseId`, `reason`, `confirmClosedInvoiceAdjustment` | `credit_adjustment`, `credit_installment`, `credit_installment_anticipation` |
| `loan.anticipateInstallments` | `loan:loanId`, `account:accountId` | `loan_installment:installmentId...` | `id`, `loanId`, `accountId`, `installmentIds`, `actualPayCents`, `date` | `time`, `note`, `items` | `loan_installment_anticipation`, `transaction`, `loan_payment`, `loan_adjustment`, `loan_installment_anticipation_item` |
| `loan.reverseAnticipation` | `loan_installment_anticipation:anticipationId` | `loan:loanId` | `anticipationId` | `loanId`, `reason` | `loan_payment`, `transaction`, `loan_adjustment`, `loan_installment_anticipation` |

### Endpoints REST correspondentes (`/api/v1`)
- `POST /api/v1/credit-purchases/{purchase_id}/anticipations`
- `POST /api/v1/credit-purchases/{purchase_id}/anticipations/{anticipation_id}/reverse`
- `POST /api/v1/loans/{loan_id}/anticipations`
- `POST /api/v1/loans/{loan_id}/anticipations/{anticipation_id}/reverse`

### Idempotência, conflitos e tombstones
- **Idempotência:** chaveada globalmente por `operationId` (`sync_operations.operation_id`, UUID v4) associado ao hash canônico (`payload_hash` de comando + versão + dependências + `expectedRevisions` + `payload`) no `CommandExecutor`; reenvio do mesmo comando com mesmo `operationId` e payload idêntico retorna a resposta canônica original sem duplicar descontos, movimentos de parcela ou débitos bancários (`OPERATION_ID_PAYLOAD_MISMATCH` se reutilizado com payload distinto).
- **Conflitos de revisão:** `REVISION_CONFLICT` (HTTP 409) quando qualquer entidade informada em `expectedRevisions` divergir da revisão atual no servidor.
- **Principais códigos de erro reais de domínio e sync:**
  - `CARD_ARCHIVED`, `ANTICIPATION_REVERSAL_BLOCKED_CARD_ARCHIVED`, `EMPTY_INSTALLMENT_SELECTION`, `DUPLICATE_INSTALLMENT_SELECTION`, `INSTALLMENT_NOT_FOUND`, `INSTALLMENT_PURCHASE_MISMATCH`, `INSTALLMENT_LOAN_MISMATCH`, `INSTALLMENT_ALREADY_PAID`, `INSTALLMENT_PARTIALLY_PAID`, `INSTALLMENT_HAS_ADJUSTMENTS`, `INSTALLMENT_ALREADY_ANTICIPATED`, `INVALID_TARGET_CYCLE`, `TARGET_INVOICE_BEFORE_PURCHASE`, `TARGET_INVOICE_ALREADY_PAID`, `TARGET_INVOICE_HAS_PAYMENTS`, `SOURCE_INVOICE_HAS_PAYMENTS`, `CONFIRMATION_REQUIRED_CLOSED_INVOICE`, `INVALID_DISCOUNT`, `INVALID_AMOUNT`, `ANTICIPATION_NOT_FOUND`, `ANTICIPATION_ALREADY_REVERSED`, `ANTICIPATION_REVERSAL_BLOCKED_TARGET_INVOICE_PAID`, `ANTICIPATION_REVERSAL_BLOCKED_ORIGIN_INVOICE_PAID`, `ANTICIPATION_REVERSAL_BLOCKED_SUBSEQUENT_ADJUSTMENTS`, `ANTICIPATION_REVERSAL_BLOCKED_ACCOUNT_ARCHIVED`, `ANTICIPATION_REVERSAL_BLOCKED_SUBSEQUENT_ACTIVITY`, `PURCHASE_HAS_ACTIVE_ANTICIPATION`, `INSTALLMENT_ANTICIPATED_LOCKED`, `PAYMENT_BELONGS_TO_ANTICIPATION`, `INSTALLMENT_BELONGS_TO_ANTICIPATION`, `LOAN_HAS_ACTIVE_ANTICIPATION`, `CLIENT_UPGRADE_REQUIRED`.
- **Tombstones:**
  - `creditPurchase.reverseAnticipation` emite `DELETE` no `sync_journal` para os `credit_adjustment` criados pela antecipação; `credit_installment` e `credit_installment_anticipation` recebem `UPSERT` com revisão incrementada.
  - `loan.reverseAnticipation` emite `DELETE` para `loan_payment`, `transaction` e `loan_adjustment` da antecipação; `loan_installment_anticipation` recebe `UPSERT` (`status = REVERSED`).

---

## 9. Estratégia de compatibilidade

Seguindo o protocolo congelado em `contracts/CONTRACT_FREEZE_V1.md`:
- `protocolVersion = 1`, `schemaVersion = 1`, `commandVersion = 1` e o contrato de `/api/v1/health` foram mantidos intactos (zero quebra silenciosa).
- **Capability negotiation:** o servidor anuncia em `SERVER_CAPABILITIES` (exposto em `/sync/status`, `/devices/pair` e `/auth/session`):
  - `"credit_purchase.installment_anticipation.v1"`
  - `"loan.partial_anticipation.v1"`
- **Proteção para clientes Android antigos (atualizado após auditoria `AUD-ANT-008`/`AUD-ANT-012`/`CROSS-005`):**
  - Clientes atualizados informam `clientCapabilities` em `/devices/pair`, `/sync/bootstrap`, `/sync/push` ou via cabeçalho `X-Client-Capabilities`; `GET /api/v1/sync/status` informa `capabilities` e `requiredCapabilities` dinâmico para o dataset atual.
  - Quando o conjunto de dados ou página de commits contém entidades de antecipação ou `settlementGroupId` e o dispositivo conectado não declara a capacidade requerida, `/sync/bootstrap`, `/sync/push` e `/sync/pull` bloqueiam explicitamente com **HTTP `409 CLIENT_UPGRADE_REQUIRED`** **sem avançar `device.last_cursor`**, impedindo que clientes legados ignorem entidades desconhecidas ou corrompam snapshots.
  - Em datasets sem antecipações, clientes antigos seguem sincronizando normalmente; mutações incompatíveis sobre compras/empréstimos bloqueados continuam retornando conflitos explícitos (`PURCHASE_HAS_ACTIVE_ANTICIPATION`, `INSTALLMENT_ANTICIPATED_LOCKED`, `PAYMENT_BELONGS_TO_ANTICIPATION`, `INSTALLMENT_BELONGS_TO_ANTICIPATION`, `LOAN_HAS_ACTIVE_ANTICIPATION`) com `currentStates`.
  - Backup JSON V1 antigo (sem as novas listas e sem `kind`/`installmentId`/`anticipationId`/`settlementGroupId`) continua sendo restaurado sem erro no servidor/web atualizado, assumindo `kind = REFUND`, `settlementGroupId = null` e listas vazias por padrão. Especificação detalhada em `contracts/INSTALLMENT_ANTICIPATION_CORRECTION_SPEC.md`.

---

## 10. Regras determinísticas de distribuição monetária

Função canônica:
- Backend: `backend/app/domain/money.py` → `distribute_proportional_cents(total_to_distribute_cents, weighted_items)`
- Frontend: `frontend/src/lib/money.ts` → `distributeProportionalCents(totalToDistributeCents, weightedItems)`

### Algoritmo (Método de Hamilton / Maiores Restos, 100% inteiro)
Dado `total = total_to_distribute_cents` (`>= 0`) e uma lista não vazia de itens `(item_id, sequence, weight_cents)` com `weight_cents > 0` e `sum_weights = sum(weight_cents)`:

1. Se `total == 0`, retorna `0` para todos os itens.
2. Para cada item `i`, calcule com precisão arbitrária (sem `float` e sem overflow de `int64`):
   - `numerator[i] = total * weight_cents[i]`
   - `base[i] = numerator[i] // sum_weights`
   - `remainder[i] = numerator[i] % sum_weights`
3. Calcule `leftover = total - sum(base[i])` (sempre `0 <= leftover < len(items)`).
4. Ordene os itens por:
   1. `remainder[i]` **DESC**
   2. `sequence` **DESC** (em empate, favorece a parcela mais distante / última)
   3. `item_id` **ASC** (desempate total determinístico)
5. Some `+1` centavo aos `leftover` primeiros itens nessa ordenação.
6. Retorne o mapa `item_id -> allocated_cents`.

### Invariantes garantidos
- `sum(allocated_cents) == total_to_distribute_cents`
- `0 <= allocated_cents[i] <= weight_cents[i]` sempre que `total_to_distribute_cents <= sum_weights`
- Para empréstimos: `paid_cents[i] = remaining_cents[i] - discount_cents[i]`, garantindo `sum(paid_cents) == actual_pay_cents`.

---

## 11. Fixtures compartilhadas

**Arquivo:** `contracts/fixtures/installment_anticipation_v1.json`

Contém vetores determinísticos verificados simultaneamente pelos testes do backend (`backend/tests/test_contracts_and_fixtures.py`) e do frontend (`frontend/src/test/money.test.ts`), prontos para importação direta nos testes unitários do Android:

1. **`proportionalDistributionCases` (7 vetores):**
   - `equal_two_installments_2000_discount` (2x R\$ 200,00, desc. R\$ 20,00 → 1000 / 1000).
   - `equal_three_installments_1000_discount_tiebreak_highest_seq` (3x R\$ 200,00, desc. R\$ 10,00 → 333 / 333 / 334).
   - `equal_three_installments_1001_discount_tiebreak_highest_seq` (3x R\$ 300,00, desc. R\$ 10,01 → 333 / 334 / 334).
   - `custom_weights_10000_and_30000_discount_1000` (R\$ 100,00 e R\$ 300,00, desc. R\$ 10,00 → 250 / 750).
   - `custom_weights_odd_cents_19630_and_19613_discount_501` (valores ímpares personalizados → 251 / 250).
   - `zero_discount` (desc. 0 → 0 / 0).
   - `near_max_cents_biginteger_overflow_guard` (`total = 33333333333`, `weights = 49999999999` x2 → `16666666666` / `16666666667`, garantindo uso de `BigInteger` no Android).
2. **`creditCardMandatoryExamples` (2 cenários):** compra R\$ 1.200,00 em 6x de R\$ 200,00 antecipando 2 últimas para Jan sem desconto e com R\$ 20,00 de desconto.
3. **`loanMandatoryExample` (1 cenário):** empréstimo 10x de R\$ 300,00 antecipando 3 últimas com pagamento de R\$ 750,00 e desconto de R\$ 150,00.
4. **`syncCompatibility`:** capabilities obrigatórias e matriz de códigos de bloqueio para clientes legados.

---

## 12. Testes implementados

### Backend (`backend/tests/test_installment_anticipation.py` — 7 testes abrangentes + `backend/tests/test_contracts_and_fixtures.py` — 1 teste novo)
1. `test_cc_mandatory_example_without_and_with_discount_payment_limit_and_reports`: valida ambos os exemplos obrigatórios do cartão (sem e com desconto de R\$ 20,00), faturas de origem/destino, ausência de débito bancário antes do pagamento, pagamento posterior da fatura, recálculo de limite comprometido/disponível, relatórios (BUDGET/CASH/PURCHASES) sem dupla contabilização e sem receita falsa.
2. `test_cc_single_manual_all_different_targets_custom_amounts_and_idempotency`: cobre antecipação de 1 parcela, manual, todas as futuras, múltiplos alvos, valores personalizados em centavos ímpares, preservação da numeração/valor original, reversão válida e repetição idempotente.
3. `test_cc_validations_blocks_and_legacy_client_protections`: cobre bloqueio de parcelas pagas/parcialmente pagas, seleção vazia/duplicada, ciclo destino igual/posterior, fatura destino quitada, fatura origem com pagamento, descontos negativos ou acima do nominal, inconsistência de compra/cartão, bloqueio de reversão incompatível após pagamento, e bloqueio de `creditPurchase.update`/`delete` quando há antecipação ativa.
4. `test_loan_mandatory_example_reversal_grouping_and_regressions`: cobre o exemplo obrigatório de empréstimo (10x R\$ 300,00 → 3 últimas por R\$ 750,00, desc. R\$ 150,00, saldo R\$ 2.100,00), antecipação de 1 parcela, primeiras N, manual, sem desconto, centavos exatos, débito bancário exato, preservação de parcelas não selecionadas e valor contratado, bloqueio de exclusão individual (`PAYMENT_BELONGS_TO_ANTICIPATION`) e edição (`INSTALLMENT_BELONGS_TO_ANTICIPATION`), reversão agrupada completa, idempotência, e regressão de `loan.settleEarly` e `loanInstallment.pay`.
5. `test_alembic_migration_from_0002_preserves_existing_records_and_enables_anticipation`: cria banco na revisão `20261210_0002` com dados preexistentes, executa `upgrade head`, verifica integridade 100% dos registros antigos e executa antecipações de cartão e empréstimo.
6. `test_sync_capabilities_pull_backup_restore_xlsx_and_conflicts`: valida capabilities em `/sync/status`, `sync/pull`, conflitos de revisão (`409 REVISION_CONFLICT`), operações concorrentes, exportação/restauração de backup JSON V1 (com round-trip integral de antecipações), exportação XLSX mantendo 20 abas com tipos de ajuste corretos, e ausência de regressão em recorrências financeiras.
7. `test_closed_invoice_policy_rollback_projections_archived_account_and_legacy_backup`: valida política de confirmação de fatura fechada, rollback atômico em falha intermediária, consistência de projeções futuras, conta arquivada e restauração de backup V1 legado (sem campos de antecipação).
8. `test_installment_anticipation_fixtures_and_catalog_contract` (em `test_contracts_and_fixtures.py`): valida todos os 7 vetores de distribuição proporcional, exemplos obrigatórios e consistência do catálogo de comandos V1.

### Frontend (`frontend/src/test/InstallmentAnticipation.test.tsx` + `frontend/src/test/money.test.ts`)
1. `exibe prévia completa da antecipação no cartão (R$ 1.200 6x -> 2 últimas p/ Jan com R$ 20 desc.) e envia comando`
2. `permite visualizar histórico e desfazer antecipação no cartão`
3. `permite antecipação parcial de empréstimo (3 últimas = R$ 900, pago R$ 750, desc. R$ 150 -> saldo R$ 2.100) e reversão agrupada`
4. Paridade de `distributeProportionalCents` contra todos os 7 vetores de `contracts/fixtures/installment_anticipation_v1.json` em `money.test.ts`.

---

## 13. Comandos executados

### Baseline (antes da implementação)
- `backend/.venv/bin/pytest -v backend/tests`
- `npm --prefix frontend run typecheck`
- `npm --prefix frontend run test`

### Validação final (pós-implementação)
- `backend/.venv/bin/python -m compileall -q backend/app backend/tests`
- `cd backend && .venv/bin/alembic heads`
- `backend/.venv/bin/pytest -v backend/tests`
- `npm --prefix frontend run typecheck`
- `npm --prefix frontend run test`
- `npm --prefix frontend run build`
- `command -v ruff mypy eslint || true; ls backend/.venv/bin/ruff backend/.venv/bin/mypy frontend/node_modules/.bin/eslint 2>/dev/null || true`
- `git status --short && git diff --stat`

---

## 14. Resultados reais dos testes e builds

| Verificação | Resultado observado | Observações |
|---|---|---|
| Baseline backend (`pytest -v backend/tests`) | **92 passed, 2 skipped** | 2 testes PG pulados por ausência de `TEST_POSTGRES_URL` |
| Baseline frontend (`typecheck` / `test`) | **0 erros TS** / **7 arquivos, 23 passed** | — |
| Compilação bytecode Python (`compileall`) | **Exit 0** | Sem erros de sintaxe |
| Alembic head (`cd backend && .venv/bin/alembic heads`) | **`20261211_0003 (head)`** | Head único, sem bifurcação |
| Suíte completa backend (`pytest -v backend/tests`) | **100 passed, 2 skipped** (102 coletados) | Inclui testes novos + ciclo Alembic + todos os testes preexistentes sem alteração |
| Verificação de tipos frontend (`tsc --noEmit`) | **Exit 0** (0 erros) | Strict TypeScript |
| Suíte completa frontend (`vitest run`) | **8 arquivos, 27 passed** | Inclui `InstallmentAnticipation.test.tsx` e paridade de fixtures em `money.test.ts` |
| Build de produção frontend (`npm run build`) | **Exit 0** (`1661 modules transformed`, `dist/` gerado em `4.43s`) | `tsc --noEmit && vite build` |
| Linters (`ruff`, `mypy`, `eslint`) | **Não instalados no ambiente / projeto** | Verificado via `command -v` e diretórios `.venv/bin` e `node_modules/.bin`; `frontend/package.json` não define script `lint` e `backend/pyproject.toml` não inclui `ruff`/`mypy`. |
| Testes PostgreSQL 16 (2 testes em `test_sync_journal_and_business_api.py`) | **Pulados (2 skipped)** | PostgreSQL/Docker indisponíveis no sandbox (`TEST_POSTGRES_URL` não definido). A migration usa `batch_alter_table` e tipos ANSI/SQLAlchemy portáveis para PG 16. |
| Playwright E2E (`frontend/e2e/financas-p0.spec.ts`) | **Não executado** | Exige stack Docker Compose HTTPS ativa (Caddy + FastAPI + PostgreSQL 16), indisponível neste ambiente. Fluxos principais da UI foram validados por testes automatizados com Vitest + React Testing Library. |

---

## 15. Impacto sobre funcionalidades existentes

- **Dashboard e resumos mensais (`BUDGET`, `CASH`, `PURCHASES`):**
  - Cartão: modo `BUDGET` separa `refundsCents`, `anticipationDiscountsCents` e `otherDebtReductionsCents` reduzindo a fatura de destino sem contaminar estornos; modo `CASH` só contabiliza saída quando a fatura é paga; modo `PURCHASES` atribui `ANTICIPATION_DISCOUNT` ao período de `purchase.date` respeitando `adj.date <= as_of_date`, preservando o valor bruto original em `grossExpenseCents`.
  - Empréstimo: modo `CASH` contabiliza exatamente `actualPayCents` na data do pagamento sem deduzir novamente os descontos; modo `BUDGET` separa `anticipationDiscountsCents` (parcelas antecipadas) e `otherDebtReductionsCents` (`loan.settleEarly` e legados), sem jamais contar descontos como receita.
- **Faturas atuais/futuras e limite do cartão:**
  - Faturas de origem têm seus totais líquidos reduzidos; fatura de destino recebe as parcelas antecipadas e o desconto específico. Limite comprometido é recalculado considerando `net_cents - paid_cents`, reduzindo imediatamente apenas pelo desconto efetivo e liberando o restante somente no pagamento da fatura.
- **Projeções financeiras, compromissos futuros e calendário:**
  - Projeções consomem o `CreditCardEngine` e `LoanEngine` atualizados, refletindo automaticamente faturas futuras zeradas/reduzidas e novas previsões de término de compras e empréstimos. O calendário diferencia `CREDIT_ANTICIPATION_DISCOUNT` de `CREDIT_REFUND`.
- **Personalização individual de parcelas:**
  - Totalmente preservada. Parcelas personalizadas antecipadas mantêm seus valores exatos em centavos; parcelas já antecipadas ficam protegidas contra edição individual na UI e no backend enquanto a antecipação estiver ativa.
- **Recorrências, compras/empréstimos preexistentes, estornos e pagamentos parciais/integrais:**
  - Sem regressão; validados na suíte completa (`100 passed`).
- **Backup, restauração e exportação XLSX:**
  - Backup JSON V1 suporta round-trip completo de antecipações e restauração de arquivos antigos gerados antes desta versão. XLSX mantém as 20 abas contratuais.

---

## 16. Limitações e riscos conhecidos

1. **Validação em PostgreSQL 16 real e Playwright E2E:** como o sandbox não dispõe de daemon Docker/PostgreSQL, recomenda-se executar `pytest` com `TEST_POSTGRES_URL` apontando para PostgreSQL 16 e a suíte Playwright no ambiente com Compose antes do deploy em produção.
2. **Edição estrutural de compra com antecipação ativa:** por segurança financeira, `creditPurchase.update` e `creditPurchase.delete` são bloqueados enquanto houver antecipação ativa na compra; o usuário deve primeiro reverter a antecipação caso deseje alterar estruturalmente a compra.
3. **Reversão de antecipação de cartão após pagamento na fatura de destino:** caso a fatura de destino já tenha recebido pagamentos após a antecipação, a reversão é bloqueada para evitar corrupção das alocações determinísticas de pagamento; o usuário precisa primeiro remover o pagamento da fatura se desejar desfazer a antecipação.
4. **Clientes Android anteriores à atualização:** exibirão valores líquidos corretos após `sync/pull`, mas não verão o histórico detalhado de antecipações nem poderão acionar novas antecipações até implementarem as capabilities `credit_purchase.installment_anticipation.v1` e `loan.partial_anticipation.v1`.

---

## 17. Instruções específicas para implementação equivalente no Android

Para atingir 100% de paridade com a plataforma Web e sincronização sem conflitos:

1. **Banco Room e Migration não destrutiva:**
   - Criar as 4 entidades Room (`CreditInstallmentAnticipationEntity`, `CreditInstallmentAnticipationItemEntity`, `LoanInstallmentAnticipationEntity`, `LoanInstallmentAnticipationItemEntity`) espelhando exatamente colunas, tipos (`Long` para centavos, `String` ISO para datas/ciclos), FKs, índices e chaves únicas da seção 6.
   - Adicionar via `ALTER TABLE`:
     - `credit_adjustments`: `kind TEXT NOT NULL DEFAULT 'REFUND'`, `installment_id TEXT`, `anticipation_id TEXT`.
     - `loan_payments`: `anticipation_id TEXT`.
     - `loan_adjustments`: `anticipation_id TEXT`.
2. **Distribuição monetária determinística (`BigInteger` obrigatório):**
   - Implementar `distributeProportionalCents(totalToDistributeCents: Long, weightedItems: List<WeightedItem>): Map<String, Long>` usando **`java.math.BigInteger`** para `numerator = BigInteger.valueOf(total).multiply(BigInteger.valueOf(weight))`, `divideAndRemainder(sumWeights)` e ordenação por `(remainder DESC, sequence DESC, id ASC)`.
   - Importar `contracts/fixtures/installment_anticipation_v1.json` nos testes unitários JUnit e validar todos os 7 casos de `proportionalDistributionCases` (especialmente `near_max_cents_biginteger_overflow_guard`).
3. **Motor de cartão (`CreditCardEngine`):**
   - Atualizar a alocação de `CreditAdjustment` para o algoritmo de **2 passagens**: primeiro abater ajustes com `installmentId != null` na parcela correspondente; depois aplicar ajustes legados (`installmentId == null`) no restante das parcelas da mesma compra naquela fatura (`sequence ASC, id ASC`).
   - Separar `refundCents` (`kind == REFUND`) de `anticipationDiscountCents` (`kind == ANTICIPATION_DISCOUNT`) nos resumos de parcela, fatura e compra.
   - Ordenar `nextDueInstallment` por `(invoice.dueDate, installment.sequence)` para refletir parcelas antecipadas corretamente.
4. **Motor de empréstimos (`LoanEngine`):**
   - Implementar `planPartialAnticipation` usando `distributeProportionalCents` sobre os saldos pendentes (`remainingCents`) das parcelas selecionadas, sem alterar `planEarlyFullSettlement`.
   - Bloquear na UI e no repositório a exclusão individual de `LoanPayment` ou edição de `LoanInstallment` que possua vínculo com uma antecipação `ACTIVE`.
5. **Sync Outbox / Pull / Capabilities:**
   - Anunciar e checar `"credit_purchase.installment_anticipation.v1"` e `"loan.partial_anticipation.v1"` na negociação de capabilities (`/sync/status`).
   - Implementar na `FinanceRepository` os 4 métodos e comandos catalogados em `contracts/command-catalog-v1.json`:
     - `anticipateCreditPurchaseInstallments` → `creditPurchase.anticipateInstallments`
     - `reverseCreditPurchaseAnticipation` → `creditPurchase.reverseAnticipation`
     - `anticipateLoanInstallments` → `loan.anticipateInstallments`
     - `reverseLoanAnticipation` → `loan.reverseAnticipation`
   - Enviar sempre `expectedRevisions` requeridos e recomendados, preservar `commandId` estável para retry idempotente e aplicar `UPSERT`/`DELETE` (tombstones) das 4 novas entidades durante o `sync/pull`.
   - Ao tratar `CLOSED_INVOICE_ADJUSTMENT_CONFIRMATION_REQUIRED`, exibir confirmação explícita ao usuário e reenviar com `confirmClosedInvoiceAdjustment = true` sob um novo `commandId`.
6. **Backup JSON V1 no Android:**
   - Atualizar o serializer/deserializer de backup local para incluir os 4 arrays novos (`creditInstallmentAnticipations`, `creditInstallmentAnticipationItems`, `loanInstallmentAnticipations`, `loanInstallmentAnticipationItems`) e os novos campos opcionais em `creditAdjustments`, `loanPayments` e `loanAdjustments`, mantendo defaults retrocompatíveis ao importar backups antigos.
