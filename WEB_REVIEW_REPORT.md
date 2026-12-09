# Relatório de Revisão Independente — `app-financas-web` (Cross-Repo com `app-financas-android`)

**Data:** 2026-12-09  
**Escopo auditado:** Revisão independente ponta a ponta de `app-financas-web` (FastAPI + PostgreSQL 16 + Alembic + React/TypeScript + Caddy/Docker) em integração real via HTTPS com `app-financas-android` (Kotlin + Compose + Room v2 + OkHttp + Android Keystore + WorkManager).  
**Contrato auditado:** `CONTRATO_SYNC_V1.md`, `contracts/openapi-v1.yaml` (`1.0.0`, congelado), `contracts/command-catalog-v1.json` (46 comandos), `ANDROID_PARITY.md`, `contracts/fixtures/financial_parity_v1.json`, `contracts/fixtures/sync_contract_v1.json`.  
**Dados utilizados:** Exclusivamente dados sintéticos (nenhum dado pessoal real; servidor jamais publicado na internet, vinculado estritamente a `127.0.0.1` durante os testes).

---

## 1. Veredito Executivo

Após auditoria estática, verificação cruzada de fixtures em centavos, testes ponta a ponta reais entre **Android (Room + OkHttp + SyncCoordinator + BackupCodecImpl) ↔ FastAPI + PostgreSQL 16 sobre HTTPS** e validação em dispositivo físico **Moto G84 5G (Android 15)** via `adb reverse`:

- **Paridade de entidades, comandos e cálculos em centavos:** **100% confirmada** nos 21 tipos sincronizáveis, nos 46 comandos semânticos e nos cenários de `financial_parity_v1.json`, incluindo round-trip real de backup criptografado (`AES-256-GCM` + `PBKDF2`) e plano entre Android e Web com saldo consolidado idêntico ao centavo.
- **Defeitos confirmados e corrigidos nesta revisão:** **3 defeitos em `app-financas-web`** (1 Alto, 2 Médios) e **2 defeitos + 1 limpeza de lint em `app-financas-android`** (1 Crítico, 1 Alto, 1 Baixo) — todos corrigidos com testes de regressão e zero quebra de contrato.

---

## 2. Matriz de Paridade (`app-financas-web` ↔ `app-financas-android`)

### 2.1 Entidades e Armazenamento (21 compartilhadas + locais)
| Grupo | Android (Room v2) | Web (PostgreSQL 16 / Alembic `20261209_0001`) | Tipo Sync (`entityType`) | Paridade |
|---|---|---|---|---|
| Contas e Cartões | `accounts`, `credit_cards` | `accounts`, `credit_cards` | `account`, `credit_card` | 1:1 (UUID, `openingBalanceCents` string, `colorHex` int64) |
| Categorias | `categories` | `categories` | `category` | 1:1 (unicidade ativa case-insensitive por `type`) |
| Lançamentos e Transferências | `transactions`, `transfers` | `transactions`, `transfers` | `transaction`, `transfer` | 1:1 (`outTransactionId`, `inTransactionId`, `time` anulável) |
| Ledger de Cartão | `credit_purchases`, `invoices`, `credit_installments`, `invoice_payments`, `invoice_allocations`, `credit_adjustments` | Mesmas 6 tabelas | `credit_purchase`, `invoice`, `credit_installment`, `invoice_payment`, `invoice_allocation`, `credit_adjustment` | 1:1 (alocações canônicas determinísticas, limpeza explícita sem perder tombstones) |
| Empréstimos | `loans`, `loan_installments`, `loan_payments`, `loan_adjustments` | Mesmas 4 tabelas | `loan`, `loan_installment`, `loan_payment`, `loan_adjustment` | 1:1 (principal/desconto fora de receita) |
| Planejamento | `recurring_rules`, `recurring_occurrences`, `budgets`, `goals`, `goal_reservation_events` | Mesmas 5 tabelas | `recurring_rule`, `recurring_occurrence`, `budget`, `goal`, `goal_reservation_event` | 1:1 (âncora dia 29–31, reservas por conta) |
| Lembretes | `reminder_preferences` (mapeada via UUIDv5 para IDs legados) | `reminder_preferences` | `reminder_preference` | 1:1 (incluída em sync opcional e backup v1) |
| Estritamente Local | `reminder_deliveries`, `DataStore` (`AppPreferences`, `SyncSettings`), Keystore | `owner_accounts`, `web_sessions`, `pairing_codes`, `devices` | Não sincronizadas | Isoladas por canal |
| Metadados Sync | `sync_metadata`, `sync_id_mappings`, `sync_entity_revisions`, `sync_shadow_entities`, `sync_outbox`, `sync_conflicts`, `sync_bootstrap_staging` | `dataset_state`, `entity_revisions`, `sync_operations`, `sync_commits`, `sync_commit_changes`, `reported_conflicts` | Infraestrutura Sync V1 | Compatíveis com `openapi-v1.yaml` |

### 2.2 Catálogo de Comandos (46/46 verificados)
Auditoria automatizada + E2E real confirmou **46/46 comandos** presentes em `contracts/command-catalog-v1.json`, `backend/app/application/command_handlers.py`, `FinanceRepository.kt` e `LocalOverlayCommandExecutor.kt`:
- **Contas (5):** `account.create`, `account.update`, `account.archive`, `account.unarchive`, `account.reconcile`
- **Categorias (6):** `category.create`, `category.update`, `category.archive`, `category.unarchive`, `category.delete`, `category.reassignAndDelete`
- **Lançamentos diretos (3):** `directTransaction.create`, `directTransaction.update`, `directTransaction.delete`
- **Transferências (3):** `transfer.create`, `transfer.update`, `transfer.delete`
- **Cartões, compras, faturas, pagamentos e estornos (9):** `creditCard.create`, `creditCard.update`, `creditCard.setArchived`, `creditPurchase.create`, `creditPurchase.update`, `creditPurchase.delete`, `invoice.pay`, `invoicePayment.delete`, `creditAdjustment.create`
- **Empréstimos (6):** `loan.create`, `loanInstallment.update`, `loanInstallment.pay`, `loanPayment.delete`, `loan.settleEarly`, `loan.delete`
- **Recorrências (7):** `recurringRule.create`, `recurringRule.update`, `recurringRule.setActive`, `recurringOccurrence.generate`, `recurringOccurrence.confirm`, `recurringOccurrence.linkExisting`, `recurringOccurrence.update`
- **Orçamentos (2):** `budget.upsert`, `budget.delete`
- **Metas e caixinhas (4):** `goal.create`, `goal.update`, `goal.reserve`, `goal.release`
- **Lembretes (1):** `reminderPreference.upsert`

### 2.3 Cálculos Financeiros e Fixtures em Centavos (Kotlin vs Python)
| Cenário (`financial_parity_v1.json` + E2E ao vivo) | Esperado (centavos) | Kotlin (Android) | Python (Web) | Status |
|---|---:|---:|---:|---|
| Divisão de parcelas `10000 / 3` | `[3334, 3333, 3333]` | `[3334, 3333, 3333]` | `[3334, 3333, 3333]` | Exato |
| Fechamento dia 31 (fev/2026, fev/2028, mar/2026) | `02-28`, `02-29`, `03-31` | Exato | Exato | Exato |
| Exemplo oficial Seção 12 (antes / depois 1ª fatura) | `140000` / `130000`; Orç `20000`, Compras `40000`, Caixa `20000` | Exato | Exato | Exato |
| Empréstimo novo + quitação antecipada com desconto | Caixa `200000 -> 95000`, Desconto `15000`, Receita `0` | Exato | Exato | Exato |
| Estorno de período anterior (`PURCHASES`) | Bruto `0`, Estorno `20000`, Líquido `-20000`, Result `120000` | Exato | Exato | Exato |
| Estorno excedendo categoria (`breakdown` sem clamp) | Mercado `30000` (100%), Saúde `-5000` (0%), Soma `25000` | Exato | Exato | Exato |
| Pagamento parcial de fatura + estorno | Líquido `15000`, Pago `12000`, Restante `3000` | Exato | Exato | Exato |
| Projeção intramês negativa + cenário de orçamento | Mínimo `-30000` em `2026-12-10`; extra orç `60000`, fim `10000` | Exato | Exato | Exato |
| E2E ao vivo (Seed + Transfer + Fatura + Estorno + Quitação Empréstimo) | Saldo consolidado & livre idênticos | `AccountBalanceEngine` | `GET /api/v1/dashboard` | Exato ao centavo |
| Backup cruzado Android ↔ Web (AES-256-GCM e Plano) | Saldo consolidado idêntico | `BackupCodecImpl` | `BackupCodec` / `/backup/*` | Exato ao centavo |

### 2.4 Matriz de Telas
| Funcionalidade | Android (`feature/*`) | Web (`frontend/src/features/*`) |
|---|---|---|
| Resumo / Dashboard | `HomeScreen` (+ `SyncDashboardIndicator`) | `DashboardPage` (`/`) |
| Movimentações & Transferências | `TransactionsScreen`, `DirectTransactionFormScreen`, `TransferFormScreen` | `TransactionsPage` (`/lancamentos`) |
| Contas & Conciliação | `AccountsScreen`, `ReconciliationScreen` | `AccountsPage` (`/contas`) |
| Categorias & Análise | `CategoriesScreen`, `CategoryAnalysisScreen` | `CategoriesPage` (`/categorias`) |
| Cartões & Faturas | `CardsScreen`, `InvoiceDetailScreen`, `PurchaseDetailScreen`, `CreditPurchaseFormScreen` | `CreditCardsPage` (`/cartoes`) |
| Empréstimos & Compromissos | `CommitmentsScreen`, `LoanDetailScreen`, `LoanFormScreen` | `LoansPage` (`/emprestimos`) |
| Recorrências / Planejamento / Metas | `PlanningScreen`, `GoalsScreen` | `RecurringPage` (`/recorrencias`), `PlanningPage` (`/planejamento`) |
| Calendário | `CalendarScreen` | `CalendarPage` (`/calendario`) |
| Exportação & Backup | `BackupScreen` (XLSX, CSV, JSON/AES-256-GCM) | `ReportsPage` (`/relatorios`), `BackupAndConflictsPage` (`/backup`) |
| Sincronização, Dispositivos e Conflitos | `SyncSettingsScreen`, `SyncConflictsScreen` | `DevicesPage` (`/dispositivos`), `OverviewPage` (`/servidor`), `BackupAndConflictsPage` (`/backup`) |
| Configurações & Autenticação | `SettingsScreen` (tema, biometria, `FLAG_SECURE`, lembretes) | `SettingsPage` (`/configuracoes`), `LoginPage` |

---

## 3. Defeitos Confirmados e Corrigidos em `app-financas-web`

| ID | Severidade | Arquivo(s) | Problema Encontrado | Correção Aplicada e Regressão |
|---|---|---|---|---|
| **WEB-01** | **ALTA** | `backend/app/application/sync_service.py` (`get_persisted_operation`) | Para `sync.bootstrap.seed`, `SyncOperation.response_json` guarda `SyncBootstrapResponse` (sem `operationId` nem `status`). Ao consultar `GET /api/v1/sync/operations/{seedOpId}` após timeout de seed, o servidor violava o schema `SyncOperationResult` definido em `contracts/openapi-v1.yaml`. | Normalizado o retorno de `get_persisted_operation` para sempre emitir `SyncOperationResult` válido (`operationId`, `status`, `commitCursor`, `changes`, `error`, `currentStates`) mantendo o replay idempotente de `POST /api/v1/sync/bootstrap` inalterado. Teste adicionado em `test_sync_journal_and_business_api.py`. |
| **WEB-02** | **MÉDIA** | `backend/app/api/deps.py` (`get_client_ip`) | `get_client_ip` usava o primeiro IP (`split(",")[0]`) de `X-Forwarded-For`, permitindo que um cliente na LAN forjasse cabeçalhos `X-Forwarded-For` rotativos para contornar o rate-limit de login/pareamento atrás do Caddy. | Alterado para usar o último hop não vazio (`hops[-1]`) inserido pelo proxy reverso confiável (Caddy). Teste de regressão `test_login_rate_limiting_cannot_be_bypassed_by_spoofed_xff_leftmost_ip` adicionado em `test_auth_and_csrf.py`. |
| **WEB-03** | **MÉDIA** | `frontend/vitest.config.ts` | `npm --prefix frontend run test` falhava (`1 failed | 5 passed`) porque Vitest coletava `e2e/financas-p0.spec.ts` (Playwright). | Adicionado `exclude: ["**/node_modules/**", "**/dist/**", "e2e/**"]` em `vitest.config.ts`. `npm run test` agora passa `5/5` arquivos (`13/13` testes). |

### Mudanças de Contrato
- **Nenhuma mudança incompatível de contrato:** a correção **WEB-01** apenas colocou a resposta real de `GET /api/v1/sync/operations/{operationId}` em conformidade estrita com o schema `SyncOperationResult` já congelado em `contracts/openapi-v1.yaml`.

### Observações / Limitações Conhecidas (Baixo Risco)
- **Limite de corpo HTTP (`MAX_REQUEST_BODY_BYTES`):** padrão de `10 MB` em `config.py` / `docker-compose.yml`, enquanto `backup_codec.py` aceita até `25 MB` (e base64 aumenta ~33%). Caso o usuário tenha backups grandes (>7,5 MB), basta elevar `MAX_REQUEST_BODY_BYTES` no `.env` (ex.: `36700160`).
- **Requisições chunked sem `Content-Length`:** o middleware de tamanho em `main.py` valida `Content-Length` quando presente; em produção atrás do Caddy LAN o risco é baixo, mas vale adicionar limite de leitura em streaming em endurecimento futuro.

---

## 4. Comandos Executados e Resultados Reais (`app-financas-web`)

| Validação | Comando Exato | Resultado Real |
|---|---|---|
| **Pytest completo (PostgreSQL 16 real)** | `TEST_POSTGRES_URL=postgresql+psycopg://financas_e2e:financas_e2e_pw@127.0.0.1:15433/financas_e2e backend/.venv/bin/pytest -v backend/tests` | **42 passed, 0 failed, 0 skipped** |
| **Vitest (Frontend unit + componentes)** | `npm --prefix frontend run test` | **5/5 arquivos, 13 passed, 0 failed** (2,23s) |
| **TypeScript Estrito + Build Produção** | `npm --prefix frontend run typecheck && npm --prefix frontend run build` | **0 erros TS**, bundle `dist/assets/index-vKyqou6l.js` (`469,86 kB` / `129,40 kB` gzip, 2,84s) |
| **E2E Real Android ↔ FastAPI HTTPS + PostgreSQL 16** | `FINANCAS_E2E_URL=https://localhost:18444 FINANCAS_E2E_CA=/tmp/financas_e2e_tls/ca.pem ./gradlew testDebugUnitTest --rerun-tasks` (no repo Android) | **65/65 passed** (incluindo `SyncRealBackendE2ETest` com todos os fluxos de sync, conflitos, reboot, backup cruzado e revogação) |
| **E2E Físico Moto G84 5G ↔ FastAPI HTTPS + PostgreSQL 16** | `adb reverse tcp:18444 tcp:18444` + `PhysicalDeviceLiveSyncE2ETest` | **PASSOU** — conta `"Conta Moto G84 Fisico"` (`12345` centavos) e dispositivo `"Moto G84 5G Fisico"` confirmados via `psql` no PostgreSQL 16 |
| **Limpeza do ambiente efêmero** | `adb reverse --remove-all && docker rm -f financas-review-pg && rm -rf /tmp/financas_e2e_tls` | Ambiente limpo sem containers ou processos remanescentes |

---

## 5. Checklist Manual para Implantação na LAN Doméstica

1. Configurar `.env` no host Linux com `POSTGRES_PASSWORD` forte, `LAN_BIND_IP=<IP_LAN_DO_SERVIDOR>` (nunca `0.0.0.0` exposto à internet) e `APP_ORIGIN=https://financas.home.arpa`.
2. Configurar DNS local (`financas.home.arpa -> <IP_LAN>`) no roteador/Pi-hole/AdGuard e aplicar firewall (`ufw`/`nftables`) permitindo portas `80/443` apenas da sub-rede LAN privada.
3. Subir `docker compose up -d --build`, aplicar migrações (`alembic upgrade head`) e inicializar o proprietário via `python -m app.cli init-owner`.
4. Extrair o certificado raiz do Caddy (`root.crt`), calcular seu fingerprint SHA-256 no servidor e importá-lo nos navegadores da LAN e na tela **Sincronização local (LAN)** do Android conferindo o fingerprint fora de banda.
5. Fazer login na web, gerar código temporário em `/dispositivos`, parear o Android e concluir `seed` (se servidor vazio) ou `join` (se servidor já inicializado) — sempre mantendo backup criptografado prévio.
6. Testar na prática: edição simultânea Web + Android (conferir conflito em `/backup` e em `Pendências e conflitos`), sair do Wi-Fi para 4G/5G (confirmar zero tráfego e status "Fora do Wi-Fi de casa"), retornar ao Wi-Fi, e testar revogação em `/dispositivos`.
