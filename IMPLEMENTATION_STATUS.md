# Status de Implementação — `app-financas-web`

**Data:** 2026-12-09  
**Referência Android auditada (somente leitura):** `JonnConstantino/app-financas-android` @ `82578f4c3efba87484865dfa2739691d165bf4f6` *(inalterada)*

| Fase | Escopo | Status |
|---|---|---|
| **Fase 1** | Inventário de Paridade Android, Contratos v1, Infraestrutura Local e Fundação Executável | **CONCLUÍDA** |
| **Fase 2** | Domínio Financeiro P0 com Paridade Kotlin, Serviços de Aplicação, Journal Global, Sync V1, Backup/Restore e PostgreSQL 16 Real | **CONCLUÍDA** |
| **Fase 3** | Interface Web P0 Completa (14 rotas, gráficos acessíveis, tema claro/escuro, conflitos) + Vitest + Playwright E2E | **CONCLUÍDA** |
| **Fase 4** | Exportação OpenXML XLSX (20 abas) & CSV seguro + Build/Teste Docker Compose + Documentação Operacional e `WEB_REVIEW_REPORT.md` | **CONCLUÍDA** |
| **Fase 5** | Implantação na LAN física do usuário (DNS doméstico, CA Caddy nos aparelhos, firewall) e integração física com `app-financas-android` | **PENDENTE (depende de Android e host físico)** |

---

## 1. Resumo das Entregas Finais no `app-financas-web`

- **Backend (`backend/`):**
  - 6 motores financeiros P0 com paridade 1:1 Kotlin + `REVIEW_REPORT.md` (`AccountBalanceEngine`, `CreditCardEngine`, `LoanEngine`, `FinancialReportEngine`, `PlanningEngine`, `ReminderEvaluator`), codec de backup criptografado `MY_FINANCE_BACKUP` v1 (`AES-256-GCM` + `PBKDF2-HMAC-SHA256` 120k) e exportador OpenXML `.xlsx` (20 abas, sem fórmulas `<f>`) + `.csv` com neutralização de formula injection.
  - 46 comandos semânticos, journal global transacional com lock `SELECT ... FOR UPDATE` no PostgreSQL 16, cursores sem lacunas, idempotência, dependências causais (`dependsOn` + `$ref`), revisões otimistas, tombstones anti-ressurreição, conflitos reportados, backup/restore com novo `epoch` e revogação de dispositivos.
  - Contrato v1.0.0 congelado em [`contracts/openapi-v1.yaml`](contracts/openapi-v1.yaml) e [`contracts/CONTRACT_FREEZE_V1.md`](contracts/CONTRACT_FREEZE_V1.md).
- **Frontend (`frontend/`):**
  - Design desktop-first moderno e responsivo, sidebar agrupada e recolhível, dark/light/system, ocultar valores, status real de conectividade.
  - 14 rotas reais conectadas exclusivamente à API (`/`, `/lancamentos`, `/contas`, `/categorias`, `/cartoes`, `/emprestimos`, `/recorrencias`, `/calendario`, `/planejamento`, `/relatorios`, `/backup`, `/dispositivos`, `/servidor`, `/configuracoes`), gráficos SVG interativos acessíveis, aritmética monetária estritamente em `BigInt`, atualização de cache apenas pós-commit e exibição explícita de conflitos `409` e erros de rede.
- **Operação e Documentação:**
  - [`README.md`](README.md) reproduzível com DNS doméstico, TLS/CA Caddy, firewall LAN-only, backup, restore, atualização e rollback.
  - [`WEB_REVIEW_REPORT.md`](WEB_REVIEW_REPORT.md) com auditoria técnica completa e evidências observadas.

---

## 2. Evidências Reais de Verificação

- **Pytest (PostgreSQL 16 real):** `41 passed, 0 failed, 0 skipped` (13,28s).
- **Vitest (Frontend):** `13 passed, 0 failed` (5 arquivos, 2,79s).
- **TypeScript + Vite build:** `0 erros`, build de produção gerado (`129,40 kB` gzip).
- **Docker Compose (`postgres` + `api` + `caddy`):** build limpo e 3/3 containers `Healthy` em `127.0.0.1` (desmontados com `down -v` ao final).
- **Playwright E2E (Chromium sobre HTTPS Caddy):** `1 passed, 0 failed` (10,9s) cobrindo todos os fluxos P0 e validando saldo consolidado exato `R$ 1.640,00`.
- **Android Referência:** inalterado em `82578f4c3efba87484865dfa2739691d165bf4f6`.

---

## 3. Pendências Dependentes de Android / Rede Física

1. Implementação do cliente Sync V1 no repositório `JonnConstantino/app-financas-android`.
2. Round-trip físico de arquivo `.myfinance` gerado pelo APK Android e restaurado na web (e vice-versa).
3. Configuração de DNS doméstico (`financas.home.arpa`), instalação da CA interna do Caddy nos dispositivos físicos, ativação do firewall LAN-only no host servidor e testes de sincronização bidirecional física Android ↔ Web.
