# Plano de Implementação — `app-financas-web`

**Data:** 2026-12-09  
**Referência Android fixada:** `JonnConstantino/app-financas-android` @ `82578f4c3efba87484865dfa2739691d165bf4f6`  
**Contrato normativo:** [`CONTRATO_SYNC_V1.md`](CONTRATO_SYNC_V1.md)  
**Especificação web:** [`ESPECIFICACAO_FINANCAS_WEB.md`](ESPECIFICACAO_FINANCAS_WEB.md)

---

## Fase 1 — Inventário, Contratos, Infraestrutura Local e Fundação Executável *(Escopo desta entrega)*

### Objetivos
- Auditar integralmente o Android existente (somente leitura) e fixar SHA de referência em `ANDROID_PARITY.md`.
- Publicar OpenAPI v1 (`contracts/openapi-v1.yaml`), catálogo completo de comandos semânticos (`contracts/command-catalog-v1.md` e `.json`) e fixtures de paridade financeira/sync (`contracts/fixtures/*.json`).
- Construir monorepo real e executável:
  - **Backend (`backend/`):** Python + FastAPI + Pydantic v2 + SQLAlchemy 2 + Alembic + PostgreSQL, separando `domain/`, `application/`, `infrastructure/` e `api/`.
  - **Migrations Alembic (`backend/alembic/`):** tabelas de autenticação/sessão/dispositivos/pareamento, metadados de sync/journal/tombstones/idempotência/conflitos e todas as 21 tabelas financeiras normalizadas em paridade 1:1 com o Android (`BIGINT` centavos, FKs `RESTRICT`, índices e unicidades).
  - **Autenticação e segurança:** criação segura de proprietário via CLI (`python -m app.cli init-owner`), Argon2id, sessões em cookie `HttpOnly` + `Secure` (configurável em testes HTTP locais) + `SameSite=Lax`, proteção CSRF (double-submit token + validação estrita de `Origin`), rate limit em login e pareamento, cabeçalhos de segurança + CSP, sem segredos no git e sem payloads/tokens em logs.
  - **Dispositivos e pareamento:** geração de código temporário de uso único pela web autenticada, troca em `POST /api/v1/devices/pair` por token Bearer forte (armazenado apenas como hash SHA-256), listagem e revogação imediata, `GET /api/v1/health` mínimo e `GET /api/v1/sync/status` autenticado por dispositivo.
  - **Frontend (`frontend/`):** React + TypeScript estrito + Vite + Tailwind CSS + TanStack Query, em pt-BR, tema claro/escuro, login real, visão de status/fundação do servidor (sem telas financeiras fictícias), gestão completa de dispositivos/pareamento e configurações de perfil/senha.
  - **Infraestrutura local (`docker-compose.yml`, `infra/caddy/Caddyfile`, `infra/scripts/`):** PostgreSQL 16, API FastAPI, Caddy HTTPS local (CA interna, proxy `/api` e estáticos no mesmo origin, binding restrito ao IP LAN configurado), `.env.example`, scripts de backup/restore criptografado e `README.md` operacional completo.

### Critérios Verificáveis de Aceite (Fase 1)
- `ANDROID_PARITY.md`, `IMPLEMENTATION_PLAN.md`, `contracts/openapi-v1.yaml`, `contracts/command-catalog-v1.md`, `contracts/command-catalog-v1.json` e `contracts/fixtures/*.json` versionados e validados por teste automatizado.
- `pytest` (backend): health mínimo, login/logout/sessão/CSRF/rate-limit/troca de senha, fluxo completo de pareamento/revogação/sync-status, domínio de dinheiro/datas e validação estrutural dos contratos e fixtures passam 100%.
- `alembic upgrade head` (validado contra SQLite/PostgreSQL conforme ambiente disponível; documentado explicitamente em `IMPLEMENTATION_STATUS.md`).
- `npm run typecheck`, `npm run test` (Vitest) e `npm run build` (Vite) passam sem erros.
- `docker compose config` valida a definição de infraestrutura sem erros.

---

## Fase 2 — Motores Financeiros em Python, Serviços de Negócio, API CRUD/Consultas e Sync V1 Completo

### Objetivos
- Portar 100% dos motores Kotlin para Python puro em `backend/app/domain/finance/`:
  - `account_balance_engine.py`
  - `credit_card_engine.py`
  - `loan_engine.py`
  - `financial_report_engine.py`
  - `planning_engine.py`
  - `reminder_evaluator.py`
- Implementar executor unificado de comandos (`CommandBus` / `FinanceCommandService`) em `backend/app/application/`:
  - Mesma transação PostgreSQL para mutações vindas da web e de `POST /api/v1/sync/push`.
  - Lock transacional no `dataset_state` para alocação monotônica de `cursor` sem buracos.
  - Validação de `expectedRevisions`, resolução de referências causais `$ref:<opId>:<type>:<id>`, registro de `SyncOperation` (idempotência estrita com rejeição de payload divergente), `SyncCommit` e `SyncCommitChange` (upserts completos e tombstones `data: null`).
- Implementar endpoints de sincronização completos conforme `CONTRATO_SYNC_V1.md`:
  - `POST /api/v1/sync/bootstrap` (modos explícitos `seed` e `join`, validação integral do snapshot, idempotência e proteção contra sobrescrita de servidor inicializado).
  - `POST /api/v1/sync/push` (processamento operação a operação com HTTP 200 e status individual `applied | conflict | rejected | dependency_failed`).
  - `GET /api/v1/sync/pull?cursor=...&limit=...` (páginas de commits atômicos completos, nunca dividindo operações).
  - `GET /api/v1/sync/operations/{operationId}` (resolução de ACK perdido).
  - `POST/GET /api/v1/sync/conflicts` (metadados mínimos de conflitos reportados pelo Android para visibilidade na web).
- Implementar endpoints REST de consulta e negócio web (`/api/v1/dashboard`, `/accounts`, `/categories`, `/transactions`, `/transfers`, `/credit-cards`, `/invoices`, `/credit-purchases`, `/loans`, `/calendar`, `/planning/*`, `/goals/*`) delegando mutações ao mesmo executor de comandos.

### Critérios Verificáveis de Aceite (Fase 2)
- Suíte de paridade Python executa 100% das fixtures em `contracts/fixtures/financial_parity_v1.json` (incluindo todos os cenários do `REVIEW_REPORT.md`) com 0 centavos de divergência.
- Testes de integração em PostgreSQL cobrem: seed/reseed/join, concorrência de commits e ordenação de cursor, idempotência após timeout, payload divergente com mesmo `operationId`, cadeia causal com `$ref`, delete vs edit, confirmação duplicada de recorrência, estorno dentro dos limites V1 e rollback atômico em erro.

---

## Fase 3 — Interface Web Financeira Completa (Todos os Módulos P0)

### Objetivos
- Implementar todas as telas reais definidas na tabela da Seção 4 de `ESPECIFICACAO_FINANCAS_WEB.md` consumindo a API real da Fase 2 (nunca lógica financeira autoritativa em React):
  - **Início (Dashboard):** cartões de saldo por conta/consolidado/livre/reservado, receitas, despesas brutas/estornos/líquido, resultado, modos `Orçamento/Caixa/Compras`, filtros e presets, gráficos Recharts com alternativa tabular acessível, próximos compromissos e atalhos.
  - **Contas e Conciliação:** CRUD, saldo inicial com data, conciliação auditável, arquivamento condicionado, transferências atômicas (com aviso/realocação de reservas).
  - **Lançamentos e Categorias:** receitas/despesas diretas, busca/filtros/ordenação, detalhe livre e promoção a categoria, CRUD de categorias com arquivamento/reassociação explícita.
  - **Cartões, Compras e Faturas:** cadastro, ciclos, compra à vista/parcelada/preexistente com prévia exata, faturas com status derivado, pagamento total/parcial, alocação reversível e estorno V1.
  - **Empréstimos:** novos/preexistentes, cronograma editável, pagamento total/parcial e quitação antecipada com desconto.
  - **Calendário:** heatmap mensal acessível, alternância despesas/receitas, modos `BUDGET`/`PURCHASES`, painel diário.
  - **Planejamento e Metas:** recorrências + confirmação única + vínculo a lançamento existente, orçamento mensal com alertas 80%/100%, projeções 1/3/6/12 meses (alerta de mínimo intramês e cenário de orçamento opcional) e caixinhas virtuais.
  - **Conflitos e Lembretes:** painel de conflitos reportados e agenda interna de lembretes.
- Tratamento de concorrência otimista (`expectedRevisions` + `Idempotency-Key`), preservação de formulário em erro e refresh ao focar / polling moderado.

### Critérios Verificáveis de Aceite (Fase 3)
- Testes Vitest de componentes/hooks + suíte E2E Playwright cobrindo fluxos críticos (login, conta, transferência, compra parcelada + pagamento de fatura + estorno, empréstimo + quitação, recorrência + confirmação única, orçamento, meta, conflito otimista).
- Auditoria de acessibilidade por teclado, foco visível, contraste claro/escuro e alternativa tabular em todos os gráficos.

---

## Fase 4 — Exportação XLSX/CSV, Backup Portável e Restauração com Novo Epoch

### Objetivos
- Exportação `.xlsx` real (20 abas idênticas ao Android, tipos numéricos/datas reais, proteção contra injeção de fórmulas) e `.csv` UTF-8 seguro.
- Backup completo versionado e criptografado compatível com o codec Android (`MY_FINANCE_BACKUP`, `schemaVersion=1`, `PBKDF2WithHmacSHA256` 120.000 iterações, `AES-256-GCM`, `payloadSha256`), validado por teste de round-trip cruzado entre Python e Android.
- Fluxo administrativo/web de restauração atômica com prévia, validação integral, backup prévio obrigatório e **rotação automática de `epoch`** (bloqueando sync antigo até rejoin explícito dos dispositivos, sem propagar deleções implícitas).

### Critérios Verificáveis de Aceite (Fase 4)
- Testes automatizados de XLSX/CSV (injeção de fórmulas, 20 abas, totais de estorno) e round-trip de backup criptografado/corrompido/senha incorreta.
- Teste comprovando que restore gera novo `epoch` e que dispositivos com `epoch` anterior recebem `409 EPOCH_MISMATCH`.

---

## Fase 5 — Integração Real LAN com Android, Segurança de Rede e Revisão Final

### Objetivos
- Validar em LAN doméstica real com `app-financas-android` (após implementação de sync no Android):
  - Seed de base existente, join de segundo dispositivo, edição bidirecional, queda de rede durante upload/pull, timeout pós-commit, conflito, revogação de token, rotação de epoch e restauração.
  - Verificação TLS com CA interna instalada (sem bypass), firewall LAN-only (teste real fora da LAN comprovando bloqueio) e implantação reproduzível em host limpo via Docker Compose.
- Publicar `WEB_REVIEW_REPORT.md` e atualizar `IMPLEMENTATION_STATUS.md` com evidências reais de cada verificação.

### Critérios Verificáveis de Aceite (Fase 5)
- Zero perda ou duplicação em cenários multi-dispositivo; paridade numérica exata confirmada; todos os testes aplicáveis aprovados e evidenciados.
