# Relatório de Auditoria e Correções — Módulo de Recorrências e Compromissos

**Data:** 2026-12-10  
**Escopo:** `MyFinanceApp_web` (Backend FastAPI/SQLAlchemy, Motor de Domínio, Migrações Alembic, Contrato Sync LAN v1 e Frontend React/TypeScript)  
**Compatibilidade alvo:** Protocolo Sync LAN v1 (`protocolVersion = 1`, `commandVersion = 1`) com `app-financas-android`

---

## 1. Problemas Identificados

### Problemas reportados (REC-001 a REC-007)

| Código | Descrição reportada | Status |
|---|---|---|
| **REC-001** | Ao cadastrar uma recorrência pela interface Web, suas ocorrências não eram geradas automaticamente. | Corrigido |
| **REC-002** | A interface exigia clique manual em `"Gerar próximas 3"`, enquanto o Android gera automaticamente ocorrências para diversos meses consecutivos. | Corrigido |
| **REC-003** | Não existia opção para excluir uma regra de recorrência (apenas pausar). | Corrigido |
| **REC-004** | Ocorrências ignoradas (`SKIPPED`) não podiam ser restauradas para previstas (`PLANNED`). | Corrigido |
| **REC-005** | Inconsistências funcionais entre o gerenciamento de recorrências no Android e na Web. | Corrigido |
| **REC-006** | A interface Web não apresentava opção para editar uma regra de recorrência existente. | Corrigido |
| **REC-007** | Cálculo das datas efetivas apresentava ocorrência salarial em `03/01/2027` (domingo), sem suporte a ajuste por dias úteis e feriados. | Corrigido |

### Achados adicionais encontrados durante a auditoria

1. **Frequência inválida no formulário Web (`BIWEEKLY`):** `RecurringPage.tsx` oferecia `<option value="BIWEEKLY">Quinzenal</option>`, valor inexistente no enum `RecurringFrequency` (`WEEKLY`, `MONTHLY`, `YEARLY`, `CUSTOM_DAYS`) do backend e do Android, causando erro 422 ao salvar; além disso, `intervalValue` era fixo em `1` e não havia campos para `endDate`, `detail` ou `note`.
2. **Perda silenciosa de `overrideDescription` e `overrideNote` ao pular ocorrência:** `recurringOccurrence.update` sobrescrevia `occ.override_description = _opt_str(payload, "overrideDescription")` mesmo quando a chave não era enviada no payload (por exemplo, ao apenas mudar `status` para `SKIPPED`), e ignorava `overrideNote`.
3. **Ausência de reversão atômica de confirmação (`REALIZED → PLANNED`):** Não havia comando dedicado nem ação na interface para reverter uma ocorrência confirmada estornando o lançamento financeiro associado.
4. **Edição de regra retroativa não atualizava pendências anteriores a `today`:** `recurringRule.update` usava `regenerateFromDate = today` e apenas excluía futuras `PLANNED` sem regenerá-las, deixando pendências retroativas desatualizadas e exigindo geração manual posterior.
5. **Ausência de renovação automática do horizonte móvel:** Nenhuma rotina renovava automaticamente os 12 meses futuros quando o mês virava ou quando regras chegavam via sincronização com horizonte menor.

---

## 2. Causas Raiz

1. **REC-001 / REC-002:**
   - Em `backend/app/application/command_handlers.py`, `recurringRule.create` inseria somente `RecurringRuleRecord` e não invocava o motor de geração de ocorrências; `recurringRule.update` e `recurringRule.setActive` também não regeneravam ocorrências.
   - Em `frontend/src/features/recurring/RecurringPage.tsx`, a função `generateNext3Occurrences` calculava no cliente apenas `[0, 1, 2].map(i => addMonthsClamp(rule.startDate, i))` — sempre 3 meses fixos a partir de `startDate`, ignorando `frequency`, `intervalValue`, `endDate`, data atual e horizonte móvel.
2. **REC-003:** Não existia o comando semântico `recurringRule.delete` no catálogo v1 nem em `command_handlers.py`, nem endpoint ou modal de exclusão no frontend.
3. **REC-004:** O backend (`recurringOccurrence.update`) já aceitava `SKIPPED → PLANNED`, porém `RecurringPage.tsx` só renderizava botões de ação quando `occ.status === "PLANNED"`.
4. **REC-005 / REC-006:** `RecurringPage.tsx` implementava apenas um formulário mínimo de criação (sem edição de regra, sem edição individual de ocorrência, sem filtro por regra/status, sem reversão e com enum `BIWEEKLY` incompatível).
5. **REC-007:** O modelo `RecurringRule` e o `PlanningEngine` não possuíam política de calendário/dias úteis (`scheduleMode`, `businessDayAdjustment`, `businessDayIndex`, `holidayCalendar`), definindo sempre `effective_date = planned_date = clamp_day_of_month(ym, start_date.day)`. Para `startDate = 2026-08-03`, janeiro de 2027 resultava em `2027-01-03` (domingo).

---

## 3. Alterações Implementadas

### 3.1 Motor de Datas, Feriados e Dias Úteis (Backend Domain)
- Adicionados enums em `backend/app/domain/enums.py`:
  - `RecurringScheduleMode`: `FIXED_DAY`, `NTH_BUSINESS_DAY`, `LAST_BUSINESS_DAY`
  - `BusinessDayAdjustment`: `NONE`, `NEXT_BUSINESS_DAY`, `PREVIOUS_BUSINESS_DAY`
  - `HolidayCalendar`: `BR_NATIONAL`, `BR_BANKING`, `NONE`
- Implementadas funções determinísticas (aritmética inteira pura, sem dependências externas) em `backend/app/domain/dates.py`:
  - `easter_sunday(year)` (algoritmo gregoriano de Meeus/Jones/Butcher)
  - `brazilian_holidays_for_year(year, calendar_kind)` (`BR_NATIONAL`: 8 feriados fixos + Consciência Negra a partir de 2024 + Sexta-feira Santa; `BR_BANKING`: adiciona segunda/terça de Carnaval e Corpus Christi; `NONE`: apenas sábados e domingos)
  - `is_business_day`, `adjust_business_day` (trata viradas de mês e ano, ex.: `2027-01-03` → `2027-01-04` em `NEXT_BUSINESS_DAY` ou `2026-12-31` em `PREVIOUS_BUSINESS_DAY`), `nth_business_day_of_month`, `last_business_day_of_month` e `rolling_horizon_end(today, horizon_months=12)`.
- Atualizado `PlanningEngine` (`backend/app/domain/finance/planning_engine.py`):
  - `generate_planned_occurrences_in_range` retorna pares `(planned_date, effective_date)` preservando `planned_date` como chave única estável `(rule_id, planned_date)` e aplicando a política de dias úteis em `effective_date`.
  - `_resolve_active_planned_recurrences` (usado em projeção de caixa e orçamentos) passa a usar o mesmo cálculo de `effective_date`.
  - Constantes `DEFAULT_HORIZON_MONTHS = 12` e `MAX_MATERIALIZED_OCCURRENCES = 1_500`.

### 3.2 Geração Automática, Edição, Pausa, Exclusão e Reversão (Application & API)
- **Geração automática e horizonte móvel de 12 meses:**
  - `recurringRule.create` gera automaticamente todas as ocorrências do início (inclusive retroativo) até `rolling_horizon_end(today, 12)` na mesma transação atômica e commit do journal quando executado via Web (ou com `autoGenerateOccurrences: true`), preservando a compatibilidade com cadeias causais offline do Android (`device_id != None` sem `autoGenerateOccurrences` mantém criação explícita via `recurringOccurrence.generate` + `$ref`).
  - `GET /api/v1/recurring-rules` (com `ensureHorizon=true`, padrão) e `POST /api/v1/recurring-rules/ensure-horizon` verificam regras ativas e, somente quando há datas ausentes no horizonte móvel de 12 meses, emitem commit idempotente no journal via `execute_operation`, garantindo propagação automática para o Android sem gerar commits desnecessários em leituras já atualizadas.
  - Geração idempotente por `(rule_id, planned_date)` abrangendo todos os status (`PLANNED`, `REALIZED`, `SKIPPED`, `CANCELLED`), impedindo duplicidade inclusive quando Android e Web geram ocorrências de forma independente.
  - Ocorrências `PLANNED` nunca criam `transactions` e não alteram o saldo real até confirmação.
- **Edição de regra (`recurringRule.update`):**
  - Atualiza atributos da regra (valor, datas, categoria, conta/cartão, frequência, intervalo, política de dias úteis).
  - Atualiza ocorrências `PLANNED` correspondentes in-place (preservando UUID e evitando colisões de tombstone), remove com tombstone apenas `PLANNED` que saíram da nova agenda e gera novas `PLANNED` faltantes no horizonte.
  - Preserva integralmente ocorrências `REALIZED`, `SKIPPED` e `CANCELLED`.
- **Pausa e retomada (`recurringRule.setActive`):**
  - Pausar altera apenas `active = false`, preservando ocorrências pendentes sem convertê-las em `SKIPPED`/`CANCELLED` (regras pausadas já ficam fora de projeções, compromissos futuros, calendário e lembretes).
  - Retomar (`active = true`) renova automaticamente o horizonte de 12 meses.
- **Exclusão de regra (`recurringRule.delete`):**
  - Modo padrão `KEEP_HISTORY`: desvincula transações realizadas (`source_type = null, source_id = null`), mantém lançamentos e saldos intactos, e emite tombstones em ordem topológica (filhos `recurring_occurrence` antes do pai `recurring_rule`).
  - Modo `DELETE_ALL_HISTORY`: exige `confirmDeleteHistory: true` (caso contrário retorna `422 CONFIRMATION_REQUIRED`), pré-valida todos os vínculos financeiros (bloqueia com `409 PURCHASE_HAS_PAYMENTS` se compra em cartão vinculada já possui pagamento de fatura), e remove atomicamente ocorrências, regra e lançamentos financeiros vinculados com tombstones completos no journal.
- **Gestão de ocorrências (`recurringOccurrence.update` e `recurringOccurrence.revert`):**
  - `recurringOccurrence.update` preserva `overrideDescription`/`overrideNote` quando omitidos, suporta edição individual (`effectiveDate`, `plannedAmountCents`, `overrideDescription`, `overrideNote`) e transições `PLANNED ↔ SKIPPED` e `CANCELLED → PLANNED`.
  - `recurringOccurrence.revert` reverte atomicamente `REALIZED → PLANNED`, limpa `realizedSource*` e remove com tombstone a transação criada pela recorrência (ou compra de cartão sem pagamento de fatura), restaurando o saldo da conta com atomicidade garantida por savepoint.
- **Endpoints REST adicionados em `backend/app/api/routes/finance.py`:**
  - `POST /api/v1/recurring-rules`
  - `PUT /api/v1/recurring-rules/{rule_id}`
  - `DELETE /api/v1/recurring-rules/{rule_id}`
  - `POST /api/v1/recurring-rules/ensure-horizon`
  - `POST /api/v1/recurring-occurrences/{occurrence_id}/revert`
  - `GET /api/v1/recurring-rules` enriquecido com `asOfDate` (`America/Sao_Paulo`), `horizonMonths`, `horizonEndDate` e `generatedCount`.

### 3.3 Interface Web (`RecurringPage.tsx`)
- Removido completamente o botão manual `"Gerar próximas 3"`; exibida faixa informativa do horizonte móvel automático de 12 meses e data de referência (`America/Sao_Paulo`).
- Corrigidas as frequências para paridade exata com Android (`MONTHLY`, `WEEKLY`, `YEARLY`, `CUSTOM_DAYS` + `intervalValue`), com suporte a `endDate`, `detail`, `note` e configuração completa de dias úteis (`scheduleMode`, `businessDayAdjustment`, `businessDayIndex`, `holidayCalendar`).
- Adicionadas ações completas nas regras: **Ocorrências (N)** (filtra a aba de ocorrências), **Editar**, **Pausar / Retomar** e **Excluir** (modal com as 2 modalidades e checkbox de confirmação explícita para exclusão de histórico).
- Adicionadas ações completas nas ocorrências: filtros por regra e status, exibição de dia da semana e data-base quando ajustada (`04/01/2027 (Seg)` / `Base: 03/01/2027 (Dom)`), **Confirmar**, **Editar** individual, **Ignorar**, **Restaurar** (para `SKIPPED`/`CANCELLED`) e **Reverter** (modal de confirmação para `REALIZED`).

---

## 4. Arquivos Modificados e Criados

### Arquivos modificados
- `backend/app/domain/enums.py`
- `backend/app/domain/dates.py`
- `backend/app/domain/finance/models.py`
- `backend/app/domain/finance/planning_engine.py`
- `backend/app/domain/finance/backup_codec.py`
- `backend/app/infrastructure/db/models/finance.py`
- `backend/app/application/snapshot_mapper.py`
- `backend/app/application/command_executor.py`
- `backend/app/application/command_handlers.py`
- `backend/app/api/routes/finance.py`
- `frontend/src/api/financeApi.ts`
- `frontend/src/features/recurring/RecurringPage.tsx`
- `frontend/e2e/financas-p0.spec.ts`
- `contracts/command-catalog-v1.json`
- `contracts/command-catalog-v1.md`
- `contracts/openapi-v1.yaml`
- `contracts/CONTRACT_FREEZE_V1.md`

### Arquivos criados
- `backend/alembic/versions/20261210_0002_recurring_calendar_policy.py`
- `backend/tests/test_recurrences_audit_and_sync.py`
- `frontend/src/test/RecurringPage.test.tsx`
- `RECURRENCE_FIX_REPORT.md`

---

## 5. Migrações Realizadas

- **Migração:** `backend/alembic/versions/20261210_0002_recurring_calendar_policy.py`
  - `revision = "20261210_0002"`, `down_revision = "20261209_0001"`.
  - Adiciona em `recurring_rules` (via `batch_alter_table`, compatível com SQLite e PostgreSQL):
    - `schedule_mode VARCHAR(24) NOT NULL DEFAULT 'FIXED_DAY'`
    - `business_day_adjustment VARCHAR(24) NOT NULL DEFAULT 'NONE'`
    - `business_day_index INTEGER NULL` com `CHECK (business_day_index IS NULL OR (business_day_index BETWEEN 1 AND 23))`
    - `holiday_calendar VARCHAR(24) NOT NULL DEFAULT 'BR_NATIONAL'`
  - Dados existentes são preservados 100% sem perda e assumem automaticamente o comportamento legado (`FIXED_DAY` + `NONE`).
  - Ciclo completo `upgrade head -> downgrade base -> upgrade head` validado pelo teste automatizado `test_alembic_upgrade_downgrade_upgrade_cycle`.

---

## 6. Alterações no Contrato de Sincronização (Sync LAN v1)

Todas as alterações são **aditivas e retrocompatíveis** dentro de `protocolVersion = 1` e `commandVersion = 1`.

### 6.1 Novos atributos opcionais na entidade `recurring_rule` (Sync JSON & Backup V1)

```json
{
  "scheduleMode": "FIXED_DAY | NTH_BUSINESS_DAY | LAST_BUSINESS_DAY",
  "businessDayAdjustment": "NONE | NEXT_BUSINESS_DAY | PREVIOUS_BUSINESS_DAY",
  "businessDayIndex": 5,
  "holidayCalendar": "BR_NATIONAL | BR_BANKING | NONE"
}
```

- **Valores padrão quando omitidos (clientes Android v1 legados):**
  - `scheduleMode = "FIXED_DAY"`
  - `businessDayAdjustment = "NONE"`
  - `businessDayIndex = null`
  - `holidayCalendar = "BR_NATIONAL"`
- **Regra de validação compartilhada:**
  - `NTH_BUSINESS_DAY` e `LAST_BUSINESS_DAY` só são válidos para `frequency in {"MONTHLY", "YEARLY"}`.
  - `businessDayIndex` é obrigatório (`1..23`) apenas quando `scheduleMode == "NTH_BUSINESS_DAY"` (`null` nos demais modos).
  - Quando `scheduleMode != "FIXED_DAY"`, `businessDayAdjustment` é normalizado para `"NONE"`.

### 6.2 Novos comandos semânticos (`commandVersion = 1`)

#### 1) `recurringRule.delete`
- `expectedRevisions`: `[{ "type": "recurring_rule", "id": "<ruleId>", "revision": "<rev>" }]`
- `payload`:
  ```json
  {
    "id": "uuid",
    "mode": "KEEP_HISTORY",
    "confirmDeleteHistory": false
  }
  ```
- **Semântica e `changes` no commit:**
  - `mode = "KEEP_HISTORY"` (padrão):
    1. Para cada `transaction` vinculada com `sourceType == "RECURRING"` e `sourceId == occ.id`: atualiza `sourceType = null, sourceId = null` (`deleted: false`).
    2. Emite tombstones (`deleted: true, data: null`) para cada `recurring_occurrence` da regra.
    3. Emite tombstone (`deleted: true, data: null`) para `recurring_rule`.
  - `mode = "DELETE_ALL_HISTORY"` (exige `confirmDeleteHistory: true`):
    1. Rejeita (`422 CONFIRMATION_REQUIRED`) se `confirmDeleteHistory !== true`.
    2. Bloqueia com conflito (`409 PURCHASE_HAS_PAYMENTS`) se qualquer `credit_purchase` vinculada já tiver `invoice_allocation`.
    3. Emite tombstones em ordem estrita filhos → pais: `recurring_occurrence[]`, `recurring_rule`, `transaction[]`, `credit_adjustment[]`, `credit_installment[]`, `credit_purchase[]`.

#### 2) `recurringOccurrence.revert`
- `expectedRevisions`: `[{ "type": "recurring_occurrence", "id": "<occurrenceId>", "revision": "<rev>" }]`
- `payload`:
  ```json
  {
    "occurrenceId": "uuid",
    "deleteLinkedSource": false
  }
  ```
- **Semântica e `changes` no commit:**
  - Exige `occ.status == "REALIZED"` (senão `409 OCCURRENCE_NOT_REALIZED`).
  - Se vinculada a `CREDIT_PURCHASE` com `invoice_allocation`, bloqueia com `409 PURCHASE_HAS_PAYMENTS`.
  - Atualiza `recurring_occurrence` para `status = "PLANNED"`, `realizedSourceType = null`, `realizedSourceId = null` (`deleted: false`).
  - Emite tombstone (`deleted: true, data: null`) para a `transaction` criada pela recorrência (`sourceType == "RECURRING" && sourceId == occ.id`, ou externa se `deleteLinkedSource = true`) ou para `credit_adjustment[]` → `credit_installment[]` → `credit_purchase`.

### 6.3 Extensões retrocompatíveis em comandos existentes
- `recurringRule.create`: aceita os 4 campos de calendário opcionais + `autoGenerateOccurrences?`, `horizonMonths?` (1..36, padrão 12) e `occurrences?`. Para `device_id != null` (push Android) com `autoGenerateOccurrences` omitido, o padrão permanece `false` para não quebrar lotes offline `create → generate → confirm` com `$ref`.
- `recurringRule.update`: aceita os 4 campos de calendário + `applyToAllPending?`, `regenerateFromDate?`, `autoGenerateOccurrences?`, `horizonMonths?`.
- `recurringRule.setActive`: aceita `autoGenerateOccurrences?` e `horizonMonths?`.
- `recurringOccurrence.generate`: `occurrences` passa a ser opcional; se omitido, o servidor gera idempotentemente o horizonte móvel (`horizonMonths`, padrão 12).
- `recurringOccurrence.update`: suporta `overrideNote?` e preserva `overrideDescription`/`overrideNote` quando omitidos no payload.

---

## 7. Impactos na Aplicação Android (Guia para Reprodução)

### Compatibilidade imediata (Android v1 sem atualização)
- **Sem quebra:** Clientes Android v1 existentes continuam sincronizando sem erros:
  - Comandos v1 enviados sem os 4 novos campos de calendário recebem os padrões exatos do Android v1 (`FIXED_DAY`, `NONE`, `null`, `BR_NATIONAL`).
  - Ocorrências geradas/ajustadas na Web chegam ao Android via `sync/pull` com o campo padrão `effectiveDate` já ajustado (ex.: `2027-01-04`), exibindo a data correta no calendário e na lista do Android.
  - Tombstones emitidos por `recurringRule.delete` e `recurringOccurrence.revert` seguem estritamente a ordem topológica filhos → pais e o formato padrão `SyncCommitChange(type, id, revision, deleted=true, data=null)`.

### Alterações recomendadas no repositório Android para paridade completa
1. **Room migration (`version 1 -> 2`):** adicionar `schedule_mode`, `business_day_adjustment`, `business_day_index`, `holiday_calendar` em `recurring_rules` com os mesmos valores default da migração Alembic `20261210_0002`.
2. **Domain / `PlanningEngine.kt`:** portar `easterSunday`, `brazilianHolidaysForYear` (`BR_NATIONAL`, `BR_BANKING`, `NONE`), `adjustBusinessDay`, `nthBusinessDayOfMonth`, `lastBusinessDayOfMonth` e `generatePlannedOccurrencesInRange` usando exatamente o algoritmo de Meeus/Jones/Butcher e horizonte móvel de 12 meses (`YearMonth.from(today).plusMonths(12).atEndOfMonth()`).
3. **`FinanceRepository.kt` e Outbox:**
   - Implementar `deleteRecurringRule(ruleId, mode, confirmDeleteHistory)` enfileirando `recurringRule.delete`.
   - Implementar `revertRecurringOccurrence(occurrenceId)` enfileirando `recurringOccurrence.revert`.
   - Atualizar `updateSingleOccurrence` para preservar `overrideDescription`/`overrideNote` quando não alterados e permitir restaurar `SKIPPED`/`CANCELLED → PLANNED` na UI.
   - Garantir que `kotlinx.serialization` mantenha `ignoreUnknownKeys = true` ao desserializar `recurring_rule`.
4. **UI Android:** expor seleção de dias úteis/feriados no formulário de recorrência, ação de exclusão nas 2 modalidades, restauração de ignoradas e reversão de confirmadas.

---

## 8. Testes Executados e Resultados

### Backend (`cd backend && .venv/bin/pytest -v`)
- **Resultado:** **46 passed, 2 skipped** (0 falhas) em 19,34s.
- Os 2 testes pulados (`test_real_postgresql_*`) exigem variável `TEST_POSTGRES_URL` apontando para PostgreSQL 16 externo.
- Nova suíte `backend/tests/test_recurrences_audit_and_sync.py` (6 testes abrangentes cobrindo todos os 13 cenários obrigatórios):
  - `test_brazilian_holidays_easter_business_days_and_rec007_sunday_case` — **PASSED** (Páscoa 2026–2028, feriados nacionais e bancários, `2027-01-03` domingo → `2027-01-04` segunda / `2026-12-31` quinta, 1º e 5º dia útil, último dia útil em ano bissexto 2028, `America/Sao_Paulo`).
  - `test_retroactive_creation_auto_generates_12m_horizon_idempotently_without_touching_balance` — **PASSED** (cenário real Salário R$ 5.881,78 em `2026-08-03`, geração automática retroativa + 12 meses futuros, saldo inalterado, idempotência sem duplicidade, renovação automática ao avançar data).
  - `test_edit_rule_pause_resume_skip_restore_individual_edit_and_atomic_confirm_revert` — **PASSED** (confirmação alterando saldo, edição individual com `overrideDescription`/`overrideNote`, ignorar preservando overrides, restaurar `SKIPPED → PLANNED`, edição de regra preservando confirmadas e ignoradas, pausa sem converter em ignoradas, retomada, reversão atômica `REALIZED → PLANNED` estornando saldo).
  - `test_delete_rule_keep_history_and_full_delete_with_sync_tombstones` — **PASSED** (exclusão `KEEP_HISTORY` preservando transação/saldo + tombstones ordenados + bloqueio anti-ressurreição no `sync/push`; exclusão `DELETE_ALL_HISTORY` exigindo confirmação explícita e estornando saldo).
  - `test_credit_card_recurring_revert_and_delete_blocked_when_invoice_paid` — **PASSED** (proteção `409 PURCHASE_HAS_PAYMENTS` em reversão e exclusão completa quando fatura já foi paga; `KEEP_HISTORY` preservando compra paga).
  - `test_concurrent_android_web_confirmation_and_offline_reconnection_without_duplicates` — **PASSED** (confirmação concorrente Web vs Android retornando `conflict` sem cobrança dupla, geração independente Android + Web sem duplicidade, cadeia causal offline com `$ref`, replay idempotente após perda de ACK e renovação posterior do horizonte).
- Migração Alembic: `test_alembic_upgrade_downgrade_upgrade_cycle` — **PASSED**.
- Contratos: `test_openapi_v1_contract_is_valid_and_covers_required_sync_paths`, `test_command_catalog_matches_android_sha_and_has_unique_commands`, `test_financial_parity_fixtures_money_and_date_cases_pass` — **PASSED**.

### Frontend (`cd frontend && npm test -- --run && npm run build`)
- **Vitest:** **6 arquivos, 16 testes passaram** (0 falhas), incluindo `frontend/src/test/RecurringPage.test.tsx` (3 testes cobrindo horizonte automático, ausência de `"Gerar próximas 3"`, ajuste `03/01/2027 (Dom) → 04/01/2027 (Seg)`, restauração de ignorada, reversão de confirmada, edição de regra, criação por 5º dia útil e exclusão nas 2 modalidades com confirmação explícita).
- **TypeScript + Vite Build (`tsc --noEmit && vite build`):** sucesso sem erros (`dist/assets/index-*.js` gerado em 3,58s).

---

## 9. Problemas Remanescentes e Observações

1. **Testes contra PostgreSQL 16 real e E2E Playwright:** Não executados neste ambiente sandbox sem daemon PostgreSQL/Docker rodando (`TEST_POSTGRES_URL` não definido). Recomenda-se rodar `TEST_POSTGRES_URL=... pytest` e `npx playwright test` no ambiente com `docker compose up` ativo após aplicar `alembic upgrade head`.
2. **Paridade completa no aplicativo Android:** Os novos atributos de dias úteis (`scheduleMode`, `businessDayAdjustment`, `businessDayIndex`, `holidayCalendar`) e os novos comandos (`recurringRule.delete`, `recurringOccurrence.revert`) precisam ser portados no repositório Android conforme Seção 7 para que regras criadas/editadas diretamente no celular também ofereçam essas opções na UI mobile. Enquanto isso, a sincronização LAN v1 permanece totalmente funcional e retrocompatível.

---

## 10. Instruções para Validação Manual

1. **Aplicar migração no banco de dados:**
   ```bash
   cd backend && .venv/bin/alembic upgrade head
   ```
2. **Iniciar backend e frontend** (via Docker Compose ou servidores locais) e autenticar na interface Web.
3. **Reproduzir cenário real (REC-001, REC-002, REC-007):**
   - Acesse **Recorrências** → **Nova recorrência**.
   - Cadastre Receita `"Salário"`, valor `5.881,78`, frequência `Mensal`, data inicial `03/08/2026`, modo `Dia fixo`, ajuste `Postergar p/ próximo dia útil`, calendário `Feriados nacionais (BR)`.
   - Salve e verifique que todas as ocorrências de agosto/2026 até 12 meses futuros são geradas imediatamente (sem botão `"Gerar próximas 3"`), que o saldo da conta permanece inalterado e que janeiro/2027 exibe **`04/01/2027 (Seg)`** com indicação `Base: 03/01/2027 (Dom)`.
4. **Validar gestão de ocorrências (REC-004):**
   - Clique em **Editar** em uma ocorrência prevista, altere valor/observação e salve (verifique que a regra não mudou).
   - Clique em **Ignorar** em uma ocorrência e depois em **Restaurar** (verifique retorno a `Prevista` e preservação de descrição/observação individual).
   - Clique em **Confirmar** em uma ocorrência passada/atual, verifique o aumento do saldo em **Contas** e depois clique em **Reverter** para confirmar o estorno atômico do saldo.
5. **Validar gestão de regras e exclusão (REC-003, REC-006):**
   - Na aba **Regras**, clique em **Editar**, altere o valor e verifique que apenas ocorrências `Previstas` foram atualizadas (confirmadas e ignoradas preservadas).
   - Clique em **Pausar** e confirme que as ocorrências continuam listadas com badge `Regra pausada` (não convertidas em ignoradas); clique em **Retomar**.
   - Teste **Excluir** no modo padrão (confirmando preservação do lançamento confirmado) e no modo completo (validando exigência do checkbox de confirmação e estorno do saldo).
6. **Validar sincronização LAN com Android:**
   - Pareie o dispositivo Android, realize `pull` e verifique que criações, edições, confirmações, restaurações, reversões e exclusões (tombstones) convergem sem duplicidade nem ressurreição de registros excluídos.
