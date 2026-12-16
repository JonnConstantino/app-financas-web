# Especificação Canônica de Correções — Antecipação de Parcelas (Web ↔ Android)

**Data de referência:** 2026-12-15  
**Protocolo base:** `protocolVersion = 1`, `schemaVersion = 1`, `commandVersion = 1`  
**Alvo:** Paridade financeira, de domínio e de sincronização entre `app-financas-web` e `app-financas-android` após auditoria consolidada (`AUD-ANT-001`..`012`, `AUD-AND-008`, `CROSS-001`..`006`).

---

## 1. Regras Financeiras dos Três Modos de Relatório

Todos os cálculos monetários usam **inteiros em centavos** (`Int64` / `Long` / `BigInteger` para produtos intermediários), sem ponto flutuante e sem truncamento artificial de despesas líquidas negativas decorrentes de estornos reais legítimos.

### 1.1 Fórmula Canônica nos Modos de Competência (`BUDGET` e `PURCHASES`)

Para cada período `[startDate, endDate]` (e agrupado por categoria):

```text
expenseCents = grossExpenseCents - refundsCents - anticipationDiscountsCents - otherDebtReductionsCents
```

Regra fundamental: **`refundsCents`, `anticipationDiscountsCents` e `otherDebtReductionsCents` são semanticamente disjuntos e nunca são somados no mesmo acumulador.** Descontos nunca entram em `incomeCents` nem em `refundsCents`.

### 1.2 Modo `PURCHASES` (Competência da Compra Original)

1. A compra no cartão permanece contabilizada pelo seu **valor bruto original** (`purchase.totalCents`) na data `purchase.date`.
2. Todo `CreditAdjustment` com `kind == "ANTICIPATION_DISCOUNT"` reduz `anticipationDiscountsCents` (e consequentemente `expenseCents`) **no período da data original da compra (`purchase.date`)**, e **não** no mês calendário em que a antecipação foi clicada (`adj.date`).
3. **Filtro causal temporal (`as_of_date`):** só incluir o `ANTICIPATION_DISCOUNT` no relatório `PURCHASES` quando **`adj.date <= as_of_date`** (para evitar vazamento de eventos futuros ao consultar snapshots históricos com `as_of_date` anterior à antecipação). Na UI normal (`as_of_date == hoje`), o desconto efetivado hoje já satisfaz `adj.date <= as_of_date`.
4. **`CreditAdjustment` com `kind == "REFUND"`** preserva sua semântica preexistente por competência do ajuste (`adj.date`), acumulado exclusivamente em `refundsCents`.
5. **Calendário em modo `PURCHASES`:** cada `ANTICIPATION_DISCOUNT` aparece na data `purchase.date` (quando `adj.date <= as_of_date`), registrando no título/detalhe a data efetiva da operação para trilha de auditoria.
6. **Exemplo canônico obrigatório:**
   - Compra de `R$ 600,00` (`60000`) em `2026-11-10`; antecipação em `2026-12-05` com desconto de `R$ 20,00` (`2000`).
   - Relatório `PURCHASES` de Novembro (`2026-11-01`..`2026-11-30`, `as_of_date = 2026-12-10`):
     - `grossExpenseCents = "60000"`, `refundsCents = "0"`, `anticipationDiscountsCents = "2000"`, `otherDebtReductionsCents = "0"`, `expenseCents = "58000"`.
   - Relatório `PURCHASES` de Dezembro (`2026-12-01`..`2026-12-31`, `as_of_date = 2026-12-10`):
     - Nenhuma despesa negativa gerada pelo desconto de antecipação (`anticipationDiscountsCents = "0"`, `expenseCents = "0"`).
   - Consultando Novembro com `as_of_date = 2026-11-30` (antes da antecipação): `anticipationDiscountsCents = "0"`, `expenseCents = "60000"`.
   - Ao reverter a antecipação, o `CreditAdjustment(ANTICIPATION_DISCOUNT)` é removido e Novembro volta para `expenseCents = "60000"`.

### 1.3 Modo `BUDGET` (Orçamento / Vencimentos)

1. Cartão de crédito: o desconto (`CreditAdjustment.kind == "ANTICIPATION_DISCOUNT"`) incide sobre a **fatura de destino (`invoice.dueDate`)** na categoria da compra, reduzindo `anticipationDiscountsCents` e `expenseCents` no mês do vencimento da fatura de destino, separado de `refundsCents` (`CreditAdjustment.kind == "REFUND"`).
2. Empréstimo: as obrigações das parcelas preservam suas `dueDate` originais (sem alteração retroativa de vencimento):
   - `LoanAdjustment` com `anticipationId != null` -> acumulado em **`anticipationDiscountsCents`** na data de vencimento da parcela (`installment.dueDate`).
   - `LoanAdjustment` com `anticipationId == null` (ex.: `loan.settleEarly` com `settlementGroupId != null` ou ajuste legado) -> acumulado em **`otherDebtReductionsCents`** na data `installment.dueDate`.
3. O bruto realizado/pendente é preservado com separação explícita de realizações vs. pendências.

### 1.4 Modo `CASH` (Regime de Caixa)

1. Considerar **exclusivamente** movimentações bancárias reais em `transactions` dentro de `[startDate, endDate]`.
2. Antecipação de cartão **não** gera saída bancária; a saída só ocorre quando `invoice.pay` é pago no banco.
3. Antecipação parcial e quitação integral de empréstimo geram `Transaction(EXPENSE)` pelo **valor líquido efetivamente desembolsado** (`actualPayCents`).
4. **Proibida dupla dedução:** em `CASH`, `anticipationDiscountsCents` e `otherDebtReductionsCents` permanecem `"0"` (ou apenas informativos sem abater `expenseCents`), garantindo que um pagamento de `R$ 750,00` sobre nominal `R$ 900,00` apareça exatamente como `expenseCents = "75000"`, nunca `75000 - 15000`.
5. `incomeCents` em hipótese alguma inclui descontos de cartão ou empréstimo.

---

## 2. Novos Campos em Relatórios e Evolução Semântica

Em `PeriodReportResponse`:
- `grossExpenseCents`: soma bruta de despesas antes de reduções.
- `refundsCents`: soma exclusiva de **estornos reais** (`CreditAdjustmentKind.REFUND` em `BUDGET`/`PURCHASES`; `"0"` em `CASH`). **Não inclui mais descontos de antecipação ou reduções de empréstimo.**
- `anticipationDiscountsCents`: descontos de antecipação de cartão (`ANTICIPATION_DISCOUNT`) e de antecipação parcial de empréstimo (`LoanAdjustment.anticipationId != null`), respeitando o regime do modo (`PURCHASES`, `BUDGET`; `"0"` em `CASH`).
- `otherDebtReductionsCents`: reduções de dívida de empréstimo oriundas de `loan.settleEarly` ou ajustes avulsos legados (`LoanAdjustment.anticipationId == null`).
- `expenseCents`: valor líquido resultante; concilia **exatamente ao centavo** com a soma de `expenseBreakdown[*].totalCents` (e equivalentes por categoria: `grossCents`, `refundCents`, `anticipationDiscountCents`, `otherDebtReductionCents`, `totalCents`).

Regra de compatibilidade com consumidores antigos: clientes ou testes que ainda leem apenas `grossExpenseCents`, `refundsCents` e `expenseCents` continuam recebendo campos numéricos string válidos; clientes atualizados devem consumir os novos campos explícitos. Nunca identificar natureza contábil por texto de descrição/motivo — usar `CreditAdjustment.kind`, `LoanAdjustment.anticipationId` e `LoanAdjustment.settlementGroupId`.

---

## 3. Códigos de Erro Exatos e Política Monetária de Empréstimo

Regra obrigatória preservada em Web e Android para `loan.anticipateInstallments`:

```text
1 <= actualPayCents <= nominalTotalCents
```

(`actualPayCents == 0` não é permitido no contrato V1; pagamento zero de empréstimo é rejeitado com `INVALID_AMOUNT` / `INVALID_DISCOUNT`).

Mapeamento canônico de erros:

| Código | HTTP | Sync Status | Condição exata |
|---|---|---|---|
| `CLIENT_UPGRADE_REQUIRED` | `409` | — | Dispositivo sem capability requerida em `bootstrap`, `pull` ou `push`. |
| `CARD_ARCHIVED` | `422` | `rejected` | Tentativa de antecipar compra de cartão com `archived == true`. |
| `ANTICIPATION_REVERSAL_BLOCKED_CARD_ARCHIVED` | `409` | `conflict` | Tentativa de desfazer antecipação com cartão `archived == true`. |
| `INSTALLMENT_ALREADY_ANTICIPATED` | `409` | `conflict` | Parcela de **cartão ou empréstimo** vinculada a antecipação com `status == "ACTIVE"`, independentemente do saldo em aberto. |
| `PAYMENT_BELONGS_TO_ANTICIPATION` | `409` | `conflict` | `loanPayment.delete` sobre pagamento pertencente diretamente à antecipação agrupada (`payment.anticipationId != null`). |
| `INSTALLMENT_BELONGS_TO_ANTICIPATION` | `409` | `conflict` | `loanPayment.delete` sobre pagamento prévio de parcela vinculada a uma antecipação `ACTIVE` ou `loanInstallment.update` em parcela antecipada. |
| `INSTALLMENT_ALREADY_PAID` | `422` | `rejected` | Parcela já quitada sem vínculo com antecipação ativa. |
| `INVALID_DISCOUNT` | `422` | `rejected` | Desconto `< 0` ou `> nominalTotalCents`, ou `actualPayCents > nominalTotalCents`. |
| `CONFIRMATION_REQUIRED_CLOSED_INVOICE` | `422` | `rejected` | Fatura de destino (persistida ou calculada) com `effectiveClosingDate <= today` sem `confirmClosedInvoiceAdjustment == true`. |
| `ANTICIPATION_REVERSAL_BLOCKED_SUBSEQUENT_ADJUSTMENTS` | `409` | `conflict` | Simulação canônica de alocação pós-reversão indica falta de capacidade para absorver estornos na fatura de destino sem ferir pagamentos históricos. |
| `ANTICIPATION_REVERSAL_BLOCKED_SUBSEQUENT_ACTIVITY` | `409` | `conflict` | Empréstimo possui `loan.settleEarly` posterior (`settlementGroupId != null` ou ajuste legado `settlement_group_id == null && anticipation_id == null` posterior) ou pagamento/ajuste posterior nas parcelas antecipadas. |
| `LOAN_HAS_ACTIVE_ANTICIPATION` | `409` | `conflict` | `loan.delete` avaliado **antes** de `LOAN_HAS_PAYMENTS` quando existe antecipação `ACTIVE`. |
| `LOAN_HAS_PAYMENTS` | `409` | `conflict` | `loan.delete` quando não há antecipação ativa, mas há pagamentos. |

---

## 4. Regras de Elegibilidade (Domínio e UI)

1. Cartão deve estar ativo (`!card.archived`). Em cartão arquivado, consulta ao histórico permanece liberada; ações de antecipar e reverter ficam bloqueadas.
2. Para qualquer ciclo candidato `targetCycle`:
   ```kotlin
   val effectiveClosingDate = existingTargetInvoice?.closingDate
       ?: CreditCardEngine.computeCycleWindow(targetCycle, card.closingDay, card.dueDay).closingDate
   ```
   - Exigir `effectiveClosingDate >= purchase.date` (`TARGET_INVOICE_BEFORE_PURCHASE` caso contrário).
   - Ciclo considerado fechado quando `effectiveClosingDate <= asOfDate` (mesma regra para elegibilidade, prévia, confirmação na UI e validação no backend/repositório).
   - Nunca reescrever retroativamente `closingDate` de uma fatura já persistida apenas porque `card.closingDay` foi alterado posteriormente.
3. Elegibilidade da compra (`canPurchaseAnticipate`): verdadeira somente quando `!card.archived`, `installmentCount > 1`, existe pelo menos uma parcela elegível aberta (`!isAnticipated && remaining > 0 && historicalPaid == 0 && allocatedPaid == 0 && adjusted == 0 && !invoiceHasCashPayments`), existe pelo menos um ciclo de destino não quitado/não pago depois de `purchase.date`, e existe parcela elegível com `invoiceCycle > earliestAllowedTargetCycle`.

---

## 5. Proteções de Exclusão e Mutação

1. **`loanPayment.delete`:** bloqueia com `PAYMENT_BELONGS_TO_ANTICIPATION` quando `payment.anticipationId` aponta para antecipação `ACTIVE`, e bloqueia com `INSTALLMENT_BELONGS_TO_ANTICIPATION` quando `payment.installmentId` pertence a qualquer item de uma `LoanInstallmentAnticipation` com `status == "ACTIVE"` (evita reabrir saldo de pagamento prévio enquanto a antecipação estiver ativa).
2. **`loan.anticipateInstallments`:** verificar explicitamente `installmentId in activeAnticipatedInstallmentIds` **antes** de verificar `remaining == 0`, retornando `409 INSTALLMENT_ALREADY_ANTICIPATED`. Após `loan.reverseAnticipation`, a parcela sai do conjunto `ACTIVE` e pode ser legitimamente antecipada de novo (sem restrição de unicidade `UNIQUE(installment_id)` permanente no banco!).
3. **`loan.delete`:** checar `LOAN_HAS_ACTIVE_ANTICIPATION` **antes** de `LOAN_HAS_PAYMENTS` para não orientar o usuário a excluir pagamentos individuais bloqueados.

---

## 6. Simulação Canônica de Reversão no Cartão

Em `evaluateCreditAnticipationReversalBlock`:
1. Bloquear se `card.archived == true` (`ANTICIPATION_REVERSAL_BLOCKED_CARD_ARCHIVED`).
2. Bloquear se fatura de destino ou qualquer fatura de origem tiver `cash_paid_cents > 0`.
3. Se houver outros ajustes externos na fatura de destino (`adj.invoiceId == targetInvoice.id && adj.anticipationId != ant.id`):
   - **Simular o estado pós-reversão** retirando desta fatura as parcelas pertencentes a `ant` (voltando para `fromInvoiceId`) e os `credit_adjustment` com `anticipationId == ant.id`.
   - Executar o alocador determinístico oficial `CreditCardEngine.allocateAdjustmentsToInvoiceInstallments` sobre os créditos remanescentes na fatura de destino:
     - Se falhar (`ValueError`) por excesso de estorno direcionado ou não direcionado frente à capacidade efetiva restante (descontando pagamentos históricos/alocações das parcelas restantes), bloquear com **`ANTICIPATION_REVERSAL_BLOCKED_SUBSEQUENT_ADJUSTMENTS`**.
   - Caso exista capacidade suficiente nas parcelas remanescentes para absorver todos os estornos existentes sem ferir pagamentos históricos, permitir a reversão.

---

## 7. Identificação Causal de Quitação Integral (`settlementGroupId`)

Para resolver `AUD-ANT-007` e `CROSS-006` offline sem depender de texto ou saldo zerado:
1. `LoanPayment` e `LoanAdjustment` possuem campo opcional `settlementGroupId: String?` (`VARCHAR(36)` indexado no servidor, coluna SQL nullable no Android).
2. Ao executar `loan.settleEarly`, todos os `LoanPayment` e `LoanAdjustment` gerados naquela quitação integral recebem o **mesmo `settlementGroupId`** (gerado pelo cliente no payload se informado, ou UUID determinístico gerado no servidor na execução).
3. Em `evaluateLoanAnticipationReversalBlock`:
   - Bloqueia se conta pagadora estiver arquivada (`ANTICIPATION_REVERSAL_BLOCKED_ACCOUNT_ARCHIVED`).
   - Bloqueia se existir `LoanInstallmentAnticipation` `ACTIVE` posterior (`createdAt > ant.createdAt` ou sobre parcelas posteriores).
   - Bloqueia se houver pagamento/ajuste posterior (`createdAt > ant.createdAt` ou revisão/ordem causal posterior) em qualquer parcela da antecipação `ant`.
   - **Bloqueio causal de `loan.settleEarly` posterior no empréstimo:** para qualquer pagamento ou ajuste no empréstimo com **`settlementGroupId != null`** cujo momento lógico/criação seja posterior ou igual (`createdAt >= ant.createdAt` e não pertencente a `ant`), desde que pertença a uma quitação distinta de `ant`, bloquear com **`ANTICIPATION_REVERSAL_BLOCKED_SUBSEQUENT_ACTIVITY`**.
   - **Fallback conservador para registros legados:** se existir `LoanAdjustment` com `anticipationId == null && settlementGroupId == null` para o empréstimo com `createdAt > ant.createdAt` (quitação/desconto legado criado antes da coluna `settlementGroupId`), também bloquear conservadoramente com `ANTICIPATION_REVERSAL_BLOCKED_SUBSEQUENT_ACTIVITY`.
   - **Pagamentos individuais independentes** (`settlementGroupId == null && anticipationId == null`) em *outras* parcelas não afetadas por `ant` **não** bloqueiam a reversão legítima de `ant`.

---

## 8. Compatibilidade de Versões e Estratégia de Sincronização

1. **Capacidades do cliente (`clientCapabilities`):**
   - Android atualizado envia `clientCapabilities` em `POST /api/v1/devices/pair`, `POST /api/v1/sync/bootstrap`, `POST /api/v1/sync/push` e cabeçalho `X-Client-Capabilities` (lista separada por vírgula) em `/sync/status` e `/sync/pull`.
   - O servidor persiste em `devices.capabilities_json` (migration `20261215_0004`).
2. **Descoberta (`GET /api/v1/sync/status`):**
   - Retorna `capabilities` (do servidor) e `requiredCapabilities` dinâmico com base no dataset atual.
3. **Bloqueio de cliente legado (`409 CLIENT_UPGRADE_REQUIRED`):**
   - **`/sync/bootstrap` (`join`):** se o dataset possuir entidades de antecipação ou `settlementGroupId`, e o dispositivo não declarar as capabilities correspondentes (`credit_purchase.installment_anticipation.v1`, `loan.partial_anticipation.v1`), retorna **`409 CLIENT_UPGRADE_REQUIRED`**.
   - **`/sync/bootstrap` (`seed`):** se o snapshot enviado contiver entidades de antecipação/settlement sem capability declarada, retorna **`409 CLIENT_UPGRADE_REQUIRED`**.
   - **`/sync/pull`:** se qualquer commit da página possuir mudança em entidade de antecipação, `CreditAdjustment(ANTICIPATION_DISCOUNT)` ou `LoanPayment`/`LoanAdjustment` com `settlementGroupId`, e o dispositivo não declarar a capability requerida, retorna **`409 CLIENT_UPGRADE_REQUIRED`** **sem avançar `device.last_cursor`** e sem entregar entidades parciais.
   - **`/sync/push`:** rejeita comandos de antecipação de dispositivo sem a capability declarada. Comandos antigos sobre compras/empréstimos bloqueados seguem protegidos pelos conflitos semânticos (`PURCHASE_HAS_ACTIVE_ANTICIPATION`, `LOAN_HAS_ACTIVE_ANTICIPATION`, `INSTALLMENT_BELONGS_TO_ANTICIPATION`, etc.).
4. **Reconciliação idempotente no cliente:**
   - Congelar envelope completo (`operationId`, `id`, `targetInvoiceCandidateId`, `expectedRevisions`, `payload`) enquanto o resultado não for definitivamente conhecido.
   - Android utiliza `GET /api/v1/sync/operations/{operationId}`; Web utiliza `GET /api/v1/commands/{operationId}`. Somente em `404` reenviar exatamente o mesmo envelope congelado.

---

## 9. Compatibilidade de Backup

- Formato portátil `MY_FINANCE_BACKUP` v1 preserva `creditInstallmentAnticipations`, `creditInstallmentAnticipationItems`, `loanInstallmentAnticipations`, `loanInstallmentAnticipationItems` e `settlementGroupId` opcional em `loanPayments` e `loanAdjustments`.
- Backups antigos sem essas chaves são importados com defaults seguros (`[]` e `null`).
- Clientes Android que ainda não suportam antecipações **não** devem importar backups com arrays de antecipação não vazios usando `ignoreUnknownKeys` silencioso; exigir versão mínima compatível com `credit_purchase.installment_anticipation.v1` + `loan.partial_anticipation.v1` quando esses arrays existirem no backup.

---

## 10. Distribuição Monetária Determinística e Fixtures Compartilhadas

Algoritmo `distribute_proportional_cents` permanece inalterado (com aritmética `BigInt` / `BigInteger`), desempate `(-rem_i, -sequence_i, installmentId ASC)`. Todas as fixtures canônicas (21x customizada, relatórios nos 3 modos, simulações de estorno, `settleEarly`, cliente legado vs atualizado) residem em:
- `contracts/fixtures/installment_anticipation_v1.json`

---

## 11. Alterações de Persistência (`20261215_0004`)

Migration aditiva não destrutiva `20261215_0004_anticipation_audit_fixes.py`:
- `loan_payments.settlement_group_id` (`VARCHAR(36)`, nullable, indexado).
- `loan_adjustments.settlement_group_id` (`VARCHAR(36)`, nullable, indexado).
- `devices.capabilities_json` (`JSON`, nullable).

---

## 12. Ordem Recomendada de Atualização

1. Atualizar e migrar `app-financas-web` (`alembic upgrade head` -> `20261215_0004`).
2. Atualizar `app-financas-android` com suporte a `clientCapabilities`, `settlementGroupId`, relatórios canônicos nos 3 modos, validações locais e reconciliação de timeout.
3. Dispositivos Android não atualizados permanecem sincronizando datasets sem antecipações e recebem bloqueio explícito (`409 CLIENT_UPGRADE_REQUIRED`) caso sejam criadas antecipações na Web antes da atualização do app mobile.
